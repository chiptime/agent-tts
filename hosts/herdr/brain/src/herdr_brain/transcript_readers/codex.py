"""Codex connector: rollout JSONL transcripts under ``$CODEX_ROOT``.

On-disk shape (learned from real rollouts, kept here so the parser is
readable against its source):

    <root>/YYYY/MM/DD/rollout-<ISO-ts>-<session-uuid>.jsonl
    {"timestamp":"…","type":"session_meta","payload":{"id":"<uuid>",…}}
    {"timestamp":"…","type":"response_item","payload":{"type":"message",
     "role":"user"|"assistant","content":[{"type":"input_text"|"output_text",
     "text":"…"}]}}
    {"timestamp":"…","type":"response_item","payload":{"type":"reasoning",
     "summary":[{"type":"summary_text","text":"…"}],…}}
    {"timestamp":"…","type":"response_item","payload":{"type":"function_call",
     "call_id":"call_1","name":"shell","arguments":"{…}"}}
    {"timestamp":"…","type":"response_item","payload":{"type":"function_call_output",
     "call_id":"call_1","output":"{…}"}}
    {"timestamp":"…","type":"event_msg","payload":{…}}

Every turn is written TWICE — once as ``response_item`` (the API-shaped
record) and once as ``event_msg`` (the UI event stream) — so only
``response_item`` rows are read; the event stream would double-book each
turn. The ``developer`` role is not a conversation turn and is skipped.

Structured parts (P132-42): the harness writes ``reasoning``,
``function_call`` and ``function_call_output`` as their own
``response_item`` rows BETWEEN messages; this connector groups each run
of them into the FOLLOWING assistant message — the turn that closes the
exchange — so thinking blocks and tool calls (status matched by
``call_id`` against the collected outputs) travel with that turn's
``Turn.parts``, raw, exactly as the claude connector emits them. A group
closed by anything else (a user or ``developer`` message) belongs to an
older exchange and is dropped.

A rewind writes a NEW segment file (``rollout-…-<uuid>_<segment>.jsonl``)
for the same session id; this connector reads the newest file of the
session — the segment that holds the conversation as it stands now.
"""

from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

from .base import (
    Turn,
    build_tool_part,
    iso_to_utc,
    parse_json_line,
    reverse_tail_lines,
    SCAN_CAP_BYTES,
)

DEFAULT_CODEX_ROOT = "~/.codex/sessions"
ENV_CODEX_ROOT = "CODEX_ROOT"

CODEX_SESSION_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)


def _block_text(content) -> Optional[str]:
    """Flattens a content list of ``{type, text}`` blocks into text."""
    if isinstance(content, str):
        return content.strip() or None
    if not isinstance(content, list):
        return None
    pieces = [
        str(block.get("text", "")).strip()
        for block in content
        if isinstance(block, dict) and isinstance(block.get("text"), str)
    ]
    text = "\n".join(piece for piece in pieces if piece)
    return text or None


def _reasoning_text(payload: dict) -> Optional[str]:
    """A reasoning row's text: ``content`` blocks first, then ``summary``."""
    pieces: List[str] = []
    for key in ("content", "summary"):
        blocks = payload.get(key)
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                text = block["text"].strip()
                if text:
                    pieces.append(text)
    text = "\n".join(pieces)
    return text or None


def _output_is_error(output_text: str) -> bool:
    """A codex output shaped ``{"error": …}`` marks a failed call."""
    try:
        parsed = json.loads(output_text)
    except (json.JSONDecodeError, ValueError):
        return False
    return isinstance(parsed, dict) and bool(parsed.get("error"))


def _codex_turn_parts(
    group: List[dict], message_payload: dict, outputs_by_call_id: dict
) -> Tuple[dict, ...]:
    """One assistant turn's raw parts: the grouped reasoning/tool rows in
    order, then the message's own text as the closing ``text`` part."""
    parts: List[dict] = []
    for payload in group:
        payload_type = payload.get("type")
        if payload_type == "reasoning":
            text = _reasoning_text(payload)
            if text:
                parts.append({"kind": "thinking", "text": text})
        elif payload_type == "function_call":
            call_id = payload.get("call_id")
            matched = isinstance(call_id, str) and call_id in outputs_by_call_id
            output_text = ""
            is_error = False
            if matched:
                output = outputs_by_call_id[call_id].get("output")
                output_text = output if isinstance(output, str) else ""
                is_error = _output_is_error(output_text)
            try:
                arguments = json.loads(payload.get("arguments"))
            except (json.JSONDecodeError, ValueError, TypeError):
                arguments = None
            parts.append(
                build_tool_part(
                    payload.get("name") if isinstance(payload.get("name"), str) else None,
                    arguments if isinstance(arguments, dict) else {},
                    matched=matched,
                    is_error=is_error,
                    result_text=output_text,
                )
            )
    text = _block_text(message_payload.get("content"))
    if text:
        parts.append({"kind": "text", "text": text})
    return tuple(parts)


class CodexTranscript:
    """Read-only connector over Codex rollout transcripts."""

    name = "codex"

    def __init__(self, root: Optional[str] = None, scan_cap: int = SCAN_CAP_BYTES):
        resolved = root or os.environ.get(ENV_CODEX_ROOT) or DEFAULT_CODEX_ROOT
        self.root = str(Path(resolved).expanduser())
        self.scan_cap = scan_cap

    def _newest_file(self, session_id: str) -> Optional[str]:
        """Newest rollout file naming this session (segments included)."""
        pattern = os.path.join(self.root, "**", f"rollout-*{session_id}*.jsonl")
        matches = glob.glob(pattern, recursive=True)
        if not matches:
            return None
        return max(matches, key=lambda p: (os.path.getmtime(p), p) if os.path.exists(p) else (0, p))

    def read(
        self, session_id: str, n_turns: int = 10, skip_newest: int = 0
    ) -> List[Turn]:
        if not session_id or not CODEX_SESSION_RE.match(session_id):
            return []
        path = self._newest_file(session_id)
        if path is None:
            return []

        # Phase 1 — reverse scan of the bounded window: response_item
        # payloads newest-first until the message quota (the turns this
        # read must answer, skipped ones included) is met. Non-message
        # rows ride along because the grouping below needs them.
        quota = max(0, skip_newest) + max(1, n_turns)
        seen_messages = 0
        items_newest_first: List[Tuple[Optional[str], dict]] = []
        for raw_line in reverse_tail_lines(path, self.scan_cap):
            event = parse_json_line(raw_line)
            if event is None or event.get("type") != "response_item":
                continue
            payload = event.get("payload")
            if not isinstance(payload, dict):
                continue
            items_newest_first.append(
                (event.get("timestamp") if isinstance(event.get("timestamp"), str) else None, payload)
            )
            if payload.get("type") == "message":
                role = payload.get("role")
                if role in ("user", "assistant") and _block_text(payload.get("content")):
                    seen_messages += 1
                    if seen_messages >= quota:
                        break
        items = list(reversed(items_newest_first))

        # Phase 2 — chronological walk: group the reasoning/tool rows and
        # hand each group to the assistant message that closes the
        # exchange; outputs are indexed across the whole window so a
        # call_id matches wherever its result landed.
        outputs_by_call_id = {
            payload["call_id"]: payload
            for _ts, payload in items
            if payload.get("type") == "function_call_output"
            and isinstance(payload.get("call_id"), str)
        }

        turns: List[Turn] = []
        skipped = 0
        group: List[dict] = []
        for timestamp, payload in items:
            if len(turns) >= n_turns:
                break
            payload_type = payload.get("type")
            if payload_type == "message":
                role = payload.get("role")
                text = _block_text(payload.get("content"))
                if role not in ("user", "assistant") or not text:
                    # developer rows and textless messages are not turns;
                    # either way the pending group belongs to a different
                    # exchange and must not leak into a later turn.
                    group = []
                    continue
                parts = (
                    _codex_turn_parts(group, payload, outputs_by_call_id)
                    if role == "assistant"
                    else None
                )
                group = []
                if skipped < skip_newest:
                    skipped += 1
                    continue
                turns.append(
                    Turn(role=role, text=text, created_at=iso_to_utc(timestamp), parts=parts)
                )
            elif payload_type in ("reasoning", "function_call", "function_call_output"):
                group.append(payload)
        # The chronological walk above already appended oldest-first —
        # the window ships in chronological order, like every connector.
        return turns

    def read_title(self, session_id: str) -> Optional[str]:
        return None
