"""Shared vocabulary of the transcript connectors.

One ``Turn`` shape, one timestamp dialect family and one capped reverse
scan — every harness module builds on these so a page read by /history
and a tail read by /conversation agree on what a turn IS.
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator, List, Optional, Tuple

# Reverse-scan safety cap shared by every JSONL-style connector: never
# read more than the trailing 8 MB of a session.
SCAN_CAP_BYTES = 8 * 1024 * 1024
_CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class Turn:
    """One user or assistant message from a transcript.

    ``parts`` (P132-42) is the optional additive, structured view of the
    turn's content blocks — ``{"kind": "text"|"thinking"|"tool", ...}``
    dicts — so /history can offer typed tool cards without touching
    ``text``. It is RAW store data: masking and size caps happen at the
    serving edge (history_view), never here. A tuple keeps the frozen
    dataclass honestly immutable.
    """

    role: str
    text: str
    created_at: Optional[datetime] = None
    parts: Optional[Tuple[dict, ...]] = None


# ── structured turn parts (P132-42) ─────────────────────────────────────
#
# Shared vocabulary for the claude and codex extractors: the part schema,
# the tool status mapping and the compact Edit/Write diff. Connectors
# emit RAW parts (the store never rewrites a byte); history_view masks
# and caps everything at the serving edge.

#: Hard cap of diff rows served per tool part (Collie chat-cards.tsx:1145).
TOOL_DIFF_MAX_LINES = 32

#: Hard cap of characters for any single string field of a served part.
PART_MAX_CHARS = 2000

#: Hard cap of parts carried by one turn at the serving edge.
MAX_PARTS_PER_TURN = 40

#: Permission-denial wording a harness writes into a rejected tool
#: result; checked before the plain ``is_error`` failure so a refusal
#: never reads as a crash.
_TOOL_DENIAL_RE = re.compile(
    r"user doesn'?t want to (take this action|proceed|use this tool)"
    r"|permission (was |is )?denied"
    r"|denied by (the )?user",
    re.IGNORECASE,
)

#: Tool-input keys whose value best describes what the tool will do.
_SUMMARY_KEYS = ("command", "file_path", "path", "url", "pattern", "query", "description")

_PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Update|Add) File: (.+)$")


def tool_status(matched: bool, is_error: bool, result_text: str) -> str:
    """The one status mapping for a tool part: running / denied / failed /
    done. A result never seen (window cut or call still in flight) is
    ``running`` — the honest unknown, not a guess."""
    if not matched:
        return "running"
    if _TOOL_DENIAL_RE.search(result_text or ""):
        return "denied"
    if is_error:
        return "failed"
    return "done"


def tool_summary(input_data: dict) -> Optional[str]:
    """The most descriptive scalar of a tool input, as its summary."""
    for key in _SUMMARY_KEYS:
        value = input_data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    command = input_data.get("command")
    if isinstance(command, list) and command:
        joined = " ".join(str(piece) for piece in command if piece)
        return joined.strip() or None
    return None


def _capped_diff(rows: List[dict], added: int, removed: int) -> Tuple[Tuple[dict, ...], int, int, int]:
    """Rows bounded at ``TOOL_DIFF_MAX_LINES`` with the honest total kept
    for the serving edge's ``truncated`` flag; counts stay full."""
    total = len(rows)
    return tuple(rows[:TOOL_DIFF_MAX_LINES]), added, removed, total


def compute_edit_diff(old_string: str, new_string: str) -> Tuple[Tuple[dict, ...], int, int, int]:
    """Compact ``{sign, text}`` rows + full added/removed counts for an
    Edit's old/new pair. Line-based (difflib) so the rows read like the
    editor's gutter; rows are capped at ``TOOL_DIFF_MAX_LINES`` at build
    time so an oversized edit cannot blow the in-memory turn up."""
    old_lines = old_string.split("\n") if old_string else []
    new_lines = new_string.split("\n") if new_string else []
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    rows: List[dict] = []
    added = removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for text in old_lines[i1:i2]:
                rows.append({"sign": "ctx", "text": text})
        elif tag == "delete":
            for text in old_lines[i1:i2]:
                removed += 1
                rows.append({"sign": "-", "text": text})
        elif tag == "insert":
            for text in new_lines[j1:j2]:
                added += 1
                rows.append({"sign": "+", "text": text})
        else:  # replace: old line out, new line in
            for text in old_lines[i1:i2]:
                removed += 1
                rows.append({"sign": "-", "text": text})
            for text in new_lines[j1:j2]:
                added += 1
                rows.append({"sign": "+", "text": text})
    return _capped_diff(rows, added, removed)


def apply_patch_diff(patch_text: str) -> Tuple[Tuple[dict, ...], int, int, int]:
    """Diff rows from a codex ``apply_patch`` payload: ``+``/``-`` body
    lines become the same ``{sign, text}`` rows an Edit produces; ``***``
    meta lines and ``@@`` hunk headers are skipped."""
    rows: List[dict] = []
    added = removed = 0
    for line in patch_text.split("\n"):
        if not line or line.startswith("***") or line.startswith("@@"):
            continue
        if line.startswith("+"):
            added += 1
            rows.append({"sign": "+", "text": line[1:]})
        elif line.startswith("-"):
            removed += 1
            rows.append({"sign": "-", "text": line[1:]})
        else:
            rows.append({"sign": "ctx", "text": line[1:] if line.startswith(" ") else line})
    return _capped_diff(rows, added, removed)


def patch_file_path(patch_text: str) -> Optional[str]:
    """The file an ``apply_patch`` payload touches, from its meta header."""
    for line in patch_text.split("\n"):
        match = _PATCH_FILE_RE.match(line.strip())
        if match:
            path = match.group(1).strip()
            return path or None
    return None


def build_tool_part(
    name: Optional[str],
    input_data: dict,
    *,
    matched: bool,
    is_error: bool,
    result_text: str = "",
) -> dict:
    """One raw ``tool`` part from a tool call's name and input.

    Shared by claude (``tool_use`` blocks) and codex (``function_call``
    items) so both connectors emit the exact same shape: status via
    :func:`tool_status`, summary/path hints from the input, and diff rows
    for ``Edit``/``Write``/``apply_patch``. Raw, uncapped text — masking
    is the serving edge's duty."""
    part: dict = {
        "kind": "tool",
        "name": str(name or ""),
        "status": tool_status(matched, is_error, result_text),
    }
    summary = tool_summary(input_data)
    if summary:
        part["summary"] = summary
    path = input_data.get("file_path") or input_data.get("path")
    if isinstance(path, str) and path.strip():
        part["path"] = path.strip()

    lower = (name or "").strip().lower()
    diff: Optional[Tuple[Tuple[dict, ...], int, int, int]] = None
    if lower == "edit":
        diff = compute_edit_diff(
            str(input_data.get("old_string") or ""), str(input_data.get("new_string") or "")
        )
    elif lower == "write":
        content = str(input_data.get("content") or "")
        lines = content.split("\n") if content else []
        diff = _capped_diff(
            [{"sign": "+", "text": text} for text in lines], len(lines), 0
        )
    else:
        patch = _apply_patch_payload(input_data)
        if patch:
            diff = apply_patch_diff(patch)
            if not part.get("path"):
                patch_path = patch_file_path(patch)
                if patch_path:
                    part["path"] = patch_path
    if diff is not None:
        rows, added, removed, total = diff
        if rows:
            part["lines"] = list(rows)
        # Both counts always travel for a diff-carrying tool: a Write's
        # removed == 0 is information, not an absence.
        part["added"] = added
        part["removed"] = removed
        if total > len(rows):
            part["truncated"] = True
            part["total_lines"] = total
    return part


def _apply_patch_payload(input_data: dict) -> Optional[str]:
    """The patch body of an ``apply_patch`` tool call, or None."""
    command = input_data.get("command")
    if isinstance(command, str):
        head, _, rest = command.partition(" ")
        if head == "apply_patch" and rest.strip():
            return rest
        return None
    if isinstance(command, list) and command:
        first = command[0]
        if isinstance(first, str) and first.strip() == "apply_patch":
            for piece in command[1:]:
                if isinstance(piece, str) and piece.strip():
                    return piece
    return None


def iso_to_utc(value: object) -> Optional[datetime]:
    """Parses an ISO 8601 event timestamp into an aware UTC datetime.

    A naive value is assumed UTC; an unparseable or missing one yields
    ``None`` — an unknown time is never guessed (a file mtime is not an
    event time).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def epoch_s_to_utc(value: object) -> Optional[datetime]:
    """Parses an epoch-seconds timestamp (Hermes' ``messages.timestamp``).

    ``bool`` is rejected explicitly: it is an ``int`` subclass.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def reverse_tail_lines(path: str, cap_bytes: int) -> Iterator[bytes]:
    """Yields complete lines of a file newest-first, capped to ``cap_bytes``.

    Chunked reverse scan so a caller collecting the newest N turns never
    loads (or even seeks past) the head of a multi-megabyte session.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return

    with open(path, "rb") as fh:
        position = size
        scanned = 0
        remainder = b""
        while position > 0 and scanned < cap_bytes:
            step = min(_CHUNK_SIZE, position, cap_bytes - scanned)
            position -= step
            scanned += step
            fh.seek(position)
            chunk = fh.read(step) + remainder
            lines = chunk.split(b"\n")
            remainder = lines.pop(0) if position > 0 else b""
            for line in reversed(lines):
                yield line


def parse_json_line(raw: bytes) -> Optional[dict]:
    """One JSONL line as a dict, or None for blank/unparseable/scalar lines."""
    line = raw.strip()
    if not line:
        return None
    import json

    try:
        event = json.loads(line)
    except (json.JSONDecodeError, ValueError):
        return None
    return event if isinstance(event, dict) else None
