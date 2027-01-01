"""Cursor-paginated full history for one pane.

The conversation window (/conversation) answers "the newest 20 turns";
this module answers "the WHOLE transcript, one bounded page at a time".
Each page is a window of turns counted from the newest: the cursor is
an opaque token carrying how many turns the client has already seen, so
the next page starts exactly at the boundary turn — no skips, no
duplicates while the transcript is at rest. Full turn text travels
unclipped (the 2.000-char clip is an LLM-budget concern, not a reading
one).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from typing import List, Optional, Tuple

from .secrets_mask import mask_runs, mask_text
from .subagents import is_valid_agent_id
from .transcript_readers.base import (
    MAX_PARTS_PER_TURN,
    PART_MAX_CHARS,
    TOOL_DIFF_MAX_LINES,
)
from .transcripts import Turn

#: Page size the PWA history view asks for first (matches its initial
#: render window, doc 05 §Diseño propuesto).
HISTORY_DEFAULT_LIMIT = 60
#: Hard page ceiling — one request never materialises an unbounded page.
HISTORY_MAX_LIMIT = 200


def clamp_limit(raw: int) -> int:
    """Page size bounded to [1, HISTORY_MAX_LIMIT]."""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return HISTORY_DEFAULT_LIMIT
    return max(1, min(value, HISTORY_MAX_LIMIT))


def _boundary_hash(turn: Turn) -> str:
    """The served-edge digest (PN-21 S3): role, text and the turn's own
    millisecond timestamp — content, not position, so a transcript that
    grows at the newest end never moves the edge. Two turns of the same
    shape can only collide inside one millisecond."""
    created = turn.created_at.isoformat() if turn.created_at else ""
    material = "\0".join((turn.role, turn.text, created)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:16]


def encode_cursor(offset: int, boundary: Optional[Turn] = None) -> str:
    """Opaque cursor. Without a boundary: the v1 token — turns already
    served, newest-first. With one (PN-21 S3): the v2 token — the same
    served count plus the OLDEST-served turn's digest, so the next
    fetch locates the served edge by content and a transcript that
    grew re-serves nothing. The token stays opaque and versioned."""
    if boundary is None:
        payload = json.dumps({"v": 1, "o": max(0, int(offset))}, separators=(",", ":"))
    else:
        payload = json.dumps(
            {"v": 2, "o": max(0, int(offset)), "h": _boundary_hash(boundary)},
            separators=(",", ":"),
        )
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor_kind(token: Optional[str]) -> Tuple[str, ...]:
    """The cursor's kind for routing: ``("v1", offset)``, ``("v2",
    offset, digest)`` or ``("bad", 0)``. Absent, malformed, wrong
    version or a negative/non-int offset all degrade to ``bad`` — the
    caller serves the newest page, exactly today's behavior."""
    if not token:
        return ("bad", 0)
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, binascii.Error, json.JSONDecodeError):
        return ("bad", 0)
    if not isinstance(payload, dict):
        return ("bad", 0)
    offset = payload.get("o")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return ("bad", 0)
    version = payload.get("v")
    if version == 1:
        return ("v1", offset)
    if version == 2:
        digest = payload.get("h")
        if not isinstance(digest, str) or not digest:
            return ("bad", 0)
        return ("v2", offset, digest)
    return ("bad", 0)


def decode_cursor(token: Optional[str]) -> int:
    """Turn offset carried by a LEGACY v1 ``token``; 0 for absent,
    malformed or non-v1 tokens.

    A malformed cursor degrades to the newest page rather than erroring:
    the miss costs one re-render, never a dead history view. v1 tokens
    keep answering today's exact arithmetic (PN-21 S3 differential)."""
    kind = decode_cursor_kind(token)
    return kind[1] if kind[0] == "v1" else 0


def _turn_dict(turn: Turn) -> dict:
    payload = {
        "role": turn.role,
        # Output concern only (S14): the page masks, the store never
        # rewrites a byte.
        "text": mask_text(turn.text),
        "created_at": turn.created_at.isoformat() if turn.created_at else None,
    }
    # P132-42: ``parts`` rides ONLY when the turn carries structured
    # content — plain-prose turns serialize byte-identically to before.
    parts = _parts_payload(getattr(turn, "parts", None))
    if parts is not None:
        payload["parts"] = parts
    return payload


# ── structured parts at the serving edge (P132-42) ──────────────────────

#: The only part keys a served payload may carry; anything else a store
#: put on a part is dropped, never echoed out. (``agent_id`` is the one
#: conditional extra: a validated subagent id on a tool part, P132-49.)
_PART_STRING_KEYS = ("name", "summary", "path")

#: The only ``kind`` values the schema defines; anything else is not a
#: part this contract describes.
_PART_KINDS = ("text", "thinking", "tool")

#: The only tool statuses the schema defines.
_PART_STATUSES = ("running", "done", "failed", "denied")


def _mask_lines(texts: List[str]) -> List[str]:
    """Per-line masking that also catches secrets crossing line breaks.

    Detection runs on the JOINED text (mask_runs), so a PEM block split
    across diff rows — or a long key straddling a truncation boundary —
    is caught; when no span crosses a boundary each line is masked on
    its own and untouched lines stay byte-stable."""
    if not texts:
        return []
    masked = mask_runs([[{"t": text}] for text in texts])
    return ["".join(run.get("t", "") for run in line) for line in masked]


def _masked_cap(value: str) -> str:
    """Mask first, cap after (Q10): a secret straddling the cap boundary
    can only be caught while the whole string is still on the table."""
    return mask_text(value)[:PART_MAX_CHARS]


def _parts_lines_payload(raw_lines) -> Tuple[Tuple[dict, ...], int]:
    """Served diff rows: mask EVERY row (before any capping), then cap at
    ``TOOL_DIFF_MAX_LINES`` and bound each row's text. Returns the rows
    and the raw total so clipping can be flagged."""
    rows = [line for line in (raw_lines or ()) if isinstance(line, dict)]
    total = len(rows)
    texts = _mask_lines([str(row.get("text") or "") for row in rows])
    served = tuple(
        {
            "sign": sign if sign in ("+", "-") else "ctx",
            "text": text[:PART_MAX_CHARS],
        }
        for sign, text in (
            (str(row.get("sign") or ""), masked)
            for row, masked in zip(rows, texts)
        )
    )[:TOOL_DIFF_MAX_LINES]
    return served, total


def _parts_payload(parts) -> Optional[Tuple[dict, ...]]:
    """The served shape of a turn's raw parts: strict key allowlist, every
    string masked BEFORE its char cap (Q10), diff rows capped at 32 with
    an honest ``truncated``/``total_lines`` flag, and the whole list
    bounded at ``MAX_PARTS_PER_TURN``. Empty or absent → ``None`` so the
    ``"parts"`` key never appears on turns without structured content."""
    if not parts:
        return None
    served: List[dict] = []
    for raw in list(parts)[:MAX_PARTS_PER_TURN]:
        if not isinstance(raw, dict):
            continue
        part: dict = {}
        kind = raw.get("kind")
        part["kind"] = kind if kind in _PART_KINDS else "text"
        for key in _PART_STRING_KEYS:
            value = raw.get(key)
            if isinstance(value, str) and value:
                part[key] = _masked_cap(value)
        name = raw.get("name")
        if isinstance(name, str) and name:
            part["name"] = _masked_cap(name)
        text = raw.get("text")
        if isinstance(text, str) and text:
            part["text"] = _masked_cap(text)
        status = raw.get("status")
        if status in _PART_STATUSES:
            part["status"] = str(status)
        # P132-49: the subagent a task card opens in the SubagentSheet. Only
        # a tool part may name one, and only in the subagent id shape
        # subagents.py validates (the gate that guards its file paths too),
        # so nothing else a store puts there is echoed out.
        if kind == "tool":
            agent_id = raw.get("agent_id")
            if is_valid_agent_id(agent_id):
                part["agent_id"] = agent_id
        for key in ("added", "removed"):
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                part[key] = value
        lines, total = _parts_lines_payload(raw.get("lines"))
        if lines:
            part["lines"] = list(lines)
            if total > len(lines):
                part["truncated"] = True
                part["total_lines"] = total
            elif raw.get("truncated") is True:
                # the builder clipped an oversized diff before serving
                part["truncated"] = True
                raw_total = raw.get("total_lines")
                if isinstance(raw_total, int) and not isinstance(raw_total, bool):
                    part["total_lines"] = raw_total
        served.append(part)
    return tuple(served) or None


def _read_boundary_page(
    reader: object,
    session_id: str,
    bounded: int,
    offset: int,
    digest: str,
) -> Optional[dict]:
    """The boundary-keyed page (PN-21 S3): locate the served edge BY
    CONTENT and serve strictly older turns.

    ``offset`` is the served count at issue time — the probe HINT. One
    probe read of ``2*bounded+1`` turns, positioned one page below the
    hint, brackets the stable edge (one page below and one above it),
    so the at-rest case costs ONE read: the extra turn answers
    ``has_more`` without a second pass. Growth since the last page
    shifts the edge toward the newest end by the same amount, still
    inside the window; a bigger shift, a compacted store or a vanished
    turn answers ``None`` — the caller degrades to the newest page.

    First match wins scanning newest-first: the ms timestamps keep a
    same-text twin from matching twice, so the first match IS the edge.
    """
    probe_skip = max(0, offset - bounded)
    window: List[Turn] = reader.read(session_id, 2 * bounded + 1, skip_newest=probe_skip)
    if not window:
        return None

    edge_at = None
    for index in range(len(window) - 1, -1, -1):
        if _boundary_hash(window[index]) == digest:
            edge_at = index
            break
    if edge_at is None:
        return None

    # The page: the bounded turns immediately OLDER than the edge, in
    # chronological order (the window is chronological; its tail is the
    # newest turn — the edge itself).
    page_start = max(0, edge_at - bounded)
    if edge_at >= bounded:
        page = window[page_start:edge_at]
        below = window[:page_start]
        if below:
            has_more = True
        else:
            # The window cannot see past its own oldest turn: one tiny
            # read settles whether anything lives below the page.
            rest = reader.read(session_id, 1, skip_newest=probe_skip + len(window))
            has_more = bool(rest)
    else:
        # Growth since the last page lifted the edge toward the newest
        # end, so the window holds FEWER older turns than one page: one
        # positioned re-read fetches the edge, the full page below it
        # and one extra turn for ``has_more``.
        edge_depth = probe_skip + len(window) - 1 - edge_at
        re_read = reader.read(session_id, bounded + 2, skip_newest=edge_depth)
        # The window's tail is its NEWEST turn: the re-read spans the
        # edge's depth and older, so the edge itself sits at the tail.
        if not re_read or re_read[-1] != window[edge_at]:
            return None
        # The re-read's tail is the edge; the page is the bounded turns
        # immediately OLDER than it (the head is the probe turn only
        # when the full span exists).
        page = re_read[max(0, len(re_read) - 1 - bounded):len(re_read) - 1]
        # The full request coming back is the probe turn's existence —
        # anything shorter means the transcript ended below the page.
        has_more = len(re_read) >= bounded + 2
    if not page:
        # The edge sits at the window's very bottom and nothing older
        # is visible: serve the newest page instead of a stale empty
        # page that would re-issue the same cursor forever.
        return None
    served = offset + len(page)
    return {
        "turns": [_turn_dict(turn) for turn in page],
        "reason": None,
        "cursor": encode_cursor(served, boundary=page[0]) if has_more else None,
        "has_more": has_more,
        "limit": bounded,
    }


def read_history_page(
    reader: Optional[object],
    session_id: Optional[str],
    cursor: Optional[str] = None,
    limit: int = HISTORY_DEFAULT_LIMIT,
) -> dict:
    """One page of the transcript served newest-first by cursor.

    ``reader`` is a registry connector (or None: an agent with no
    readable history — an ordinary ``no-session``, never an error). The
    page itself arrives in chronological order so a client prepends it
    under what it already holds. One extra turn is read past the page to
    answer ``has_more`` without a second pass.

    The cursor the server ISSUES is always the v2 boundary token: the
    next page locates the served edge by content, so a transcript that
    grows between fetches re-serves nothing server-side (PN-21 S3) —
    no reliance on any client trim. Tokens the server did not issue
    keep today's exact behavior: a legacy v1 token pages by its offset
    arithmetic; an absent or malformed one degrades to the newest page.
    """
    bounded = clamp_limit(limit)
    if reader is None or not session_id:
        return {
            "turns": [],
            "reason": "no-session",
            "cursor": None,
            "has_more": False,
            "limit": bounded,
        }

    kind = decode_cursor_kind(cursor)
    if kind[0] == "v2":
        page = _read_boundary_page(reader, session_id, bounded, kind[1], kind[2])
        if page is not None:
            return page
        # Vanished or out-of-reach boundary: the newest page, one honest
        # re-render, and the next cursor re-keys from it.
        kind = ("v1", 0)

    offset = kind[1] if kind[0] == "v1" else 0
    turns: List[Turn] = reader.read(session_id, bounded + 1, skip_newest=offset)
    has_more = len(turns) > bounded
    # The connector returns the window in chronological order, so the
    # NEWEST ``bounded`` turns are the tail: slicing the head would hand
    # the client the window's oldest turn AND re-serve it on the next
    # page (the probe read is one turn longer for exactly this reason).
    page = turns[-bounded:] if has_more else turns
    return {
        "turns": [_turn_dict(turn) for turn in page],
        "reason": None,
        "cursor": (
            encode_cursor(offset + len(page), boundary=page[0])
            if has_more and page
            else None
        ),
        "has_more": has_more,
        "limit": bounded,
    }
