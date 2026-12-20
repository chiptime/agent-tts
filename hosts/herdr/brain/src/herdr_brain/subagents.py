"""Pure discovery + masked reads of a session's subagents (P132-48a).

Claude Code keeps one folder per session beside its log,
``<session>/subagents/``, with two files per subagent:
``agent-<id>.jsonl`` (the subagent's own transcript) and
``agent-<id>.meta.json`` (who it is; ``"finished": true`` once it ended).
This module lists those subagents and reads one of them back as a
bounded, masked ``{prompt, steps[], report?, status}`` payload.

It knows nothing about HTTP, panes or connectors: the session folder and
the clock are PARAMETERS, so the future route layer (P132-48b) resolves
the session from the connector and maps the typed errors to 404, and a
test injects a fixture folder and a fixed ``now``.

Safety contract (security-reviewed surface):

* ``agent_id`` is validated against :data:`AGENT_ID_PATTERN` BEFORE any
  path exists; an invalid id raises :class:`InvalidAgentId` with zero
  filesystem access.
* Paths are built only from validated segments and every file is
  resolved with ``realpath`` and must sit DIRECTLY inside the real
  ``<session>/subagents`` folder, itself required to be a real child of
  the real session folder. A symlink that escapes is "not found",
  never a read.
* Every outgoing string is masked with :mod:`secrets_mask` on the JOINED
  payload (so a PEM block spread across steps is one block), unhinted,
  and only THEN truncated per field with an explicit flag.
* Torn or corrupt files never raise to the caller: a bad meta is
  ignored, a bad line is skipped and counted.
"""

from __future__ import annotations

import json
import os
import re
import stat as stat_module
import time
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import secrets_mask

#: The only shape of agent id that ever becomes part of a path.
AGENT_ID_PATTERN = r"^a[0-9a-f]{6,32}$"
_AGENT_ID_RE = re.compile(r"a[0-9a-f]{6,32}")  # used with fullmatch: `$` would pass "\n"
_AGENT_FILE_RE = re.compile(r"agent-(.+)\.(jsonl|meta\.json)")

#: An unfinished subagent counts as running only while its log was
#: written in the last 30 minutes (anti-ghost window, Collie parity). A
#: live subagent writes on every step but may go quiet through a long
#: tool call; a ghost (killed terminal) leaves the list's "running" set
#: this long after its last line.
QUIET_RUNNING_SECONDS = 30 * 60

#: Rows listed at most (the most recently written logs win).
MAX_SUBAGENTS = 50
#: Steps served at most (the newest win).
MAX_STEPS = 200

#: Per-field caps, applied AFTER masking (an ellipsis marks the cut).
MAX_DESCRIPTION_CHARS = 200
MAX_PROMPT_CHARS = 8_000
MAX_REPORT_CHARS = 16_000
MAX_FIELD_CHARS = 2_000
MAX_NAME_CHARS = 80
#: Tool input is rendered as at most this many ``key: value`` lines.
MAX_INPUT_KEYS = 20

#: A log up to this size is read whole; a bigger one is read as its head
#: (for the prompt) plus its tail (the newest steps).
MAX_WHOLE_READ_BYTES = 1024 * 1024
MAX_HEAD_BYTES = 256 * 1024
MAX_TAIL_BYTES = MAX_WHOLE_READ_BYTES - MAX_HEAD_BYTES
#: A single log line above this is skipped (and counted), never parsed.
MAX_LINE_BYTES = MAX_HEAD_BYTES
MAX_META_BYTES = 16 * 1024
_HEAD_TIMESTAMP_BYTES = 16 * 1024
_HEAD_TIMESTAMP_LINES = 5

ELLIPSIS = "…"

STATUS_RUNNING = "running"
STATUS_FINISHED = "finished"
STATUS_STALE = "stale"


class SubagentError(Exception):
    """Base of every typed error this module raises."""


class InvalidAgentId(SubagentError, ValueError):
    """``agent_id`` does not match :data:`AGENT_ID_PATTERN` (route: 404)."""


class SubagentNotFound(SubagentError, LookupError):
    """No such subagent under this session, or it is not safely readable."""


# -- validation + containment -------------------------------------------------


def is_valid_agent_id(agent_id: Any) -> bool:
    """True only for a ``str`` that fully matches the agent-id shape."""
    return isinstance(agent_id, str) and _AGENT_ID_RE.fullmatch(agent_id) is not None


def _session_root(session_dir: Any) -> Optional[str]:
    """Real ``<session>/subagents`` folder, or None when it is unusable.

    The folder must be a real directory whose real parent is the real
    session folder: a ``subagents`` symlink pointing elsewhere is an
    escape, not a folder.
    """
    if not isinstance(session_dir, (str, os.PathLike)):
        return None
    try:
        raw = os.fspath(session_dir)
        if not isinstance(raw, str) or not raw:
            return None
        session_real = os.path.realpath(raw)
        root = os.path.realpath(os.path.join(session_real, "subagents"))
        if root != os.path.join(session_real, "subagents"):
            return None
        return root if os.path.isdir(root) else None
    except (OSError, ValueError):
        return None


def _contained_file(root: str, name: str) -> Optional[str]:
    """Real path of regular file ``name`` DIRECTLY inside ``root``, or None."""
    try:
        real = os.path.realpath(os.path.join(root, name))
        if os.path.dirname(real) != root:
            return None
        return real if os.path.isfile(real) else None
    except (OSError, ValueError):
        return None


def _read_prefix(real: str, limit: int) -> Optional[bytes]:
    """Up to ``limit`` bytes of an already-contained regular file."""
    try:
        fd = os.open(real, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            return handle.read(limit)
    except OSError:
        return None


# -- masking + truncation -----------------------------------------------------


def _mask_fields(texts: List[str]) -> List[str]:
    """Masks ``texts`` as ONE payload, keeping the field boundaries.

    A secret that spans fields (a PEM block over several steps) is
    detected on the joined text; a span's replacement lands in the field
    where it starts and the covered tail inside later fields is removed.
    Unhinted: no provider prefix survives in these derived excerpts.
    """
    if not texts:
        return []
    joined = "\n".join(texts)
    spans = sorted(secrets_mask.mask_spans(joined, hinted=False))
    if not spans:
        return list(texts)
    out: List[str] = []
    position = 0
    first = 0
    for text in texts:
        start, end = position, position + len(text)
        position = end + 1
        while first < len(spans) and spans[first][1] <= start:
            first += 1
        pieces: List[str] = []
        cursor = start
        for span_start, span_end, replacement in spans[first:]:
            if span_start >= end:
                break
            seg_start = max(span_start, start)
            pieces.append(joined[cursor:seg_start])
            if span_start >= start:
                pieces.append(replacement)
            cursor = min(span_end, end)
        pieces.append(joined[cursor:end])
        out.append("".join(pieces))
    return out


def _clip(text: str, cap: int) -> Tuple[str, bool]:
    """``text`` cut to ``cap`` characters (ellipsis included) + flag."""
    if len(text) <= cap:
        return text, False
    return text[: cap - len(ELLIPSIS)] + ELLIPSIS, True


def _one_line(text: str) -> str:
    return " ".join(text.split())


# -- meta + status ------------------------------------------------------------


def _parse_meta(raw: Optional[bytes]) -> Tuple[bool, str]:
    """``(finished, description)`` of a meta file; ``(False, "")`` if unusable."""
    if not raw:
        return False, ""
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return False, ""
    if not isinstance(data, dict):
        return False, ""
    description = data.get("description")
    return data.get("finished") is True, description if isinstance(description, str) else ""


def _status(finished: bool, log_mtime: float, now: float) -> str:
    if finished:
        return STATUS_FINISHED
    return STATUS_RUNNING if now - log_mtime < QUIET_RUNNING_SECONDS else STATUS_STALE


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _first_timestamp(head: bytes) -> Optional[str]:
    """ISO UTC of the first complete head line carrying a ``timestamp``."""
    lines = head.split(b"\n")[:-1]  # the last element is an incomplete line
    for raw in lines[:_HEAD_TIMESTAMP_LINES]:
        try:
            event = json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, RecursionError):
            continue
        stamp = event.get("timestamp") if isinstance(event, dict) else None
        if not isinstance(stamp, str):
            continue
        try:
            parsed = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


# -- discovery ----------------------------------------------------------------


def list_subagents(session_dir: Any, now: Optional[float] = None) -> List[Dict[str, str]]:
    """Subagents of one session: ``{agent_id, description, status, started_at}``.

    Newest-started first, at most :data:`MAX_SUBAGENTS` (the most
    recently written logs). A log with no meta file is listed with an
    empty description and never ``finished``. Never raises: a missing or
    unreadable folder is an empty list.
    """
    clock = time.time() if now is None else now
    root = _session_root(session_dir)
    if root is None:
        return []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    ids = set()
    for name in names:
        match = _AGENT_FILE_RE.fullmatch(name)
        if match is not None and match.group(2) == "jsonl" and is_valid_agent_id(match.group(1)):
            ids.add(match.group(1))

    candidates: List[Tuple[float, str, str]] = []
    for agent_id in ids:
        log = _contained_file(root, f"agent-{agent_id}.jsonl")
        if log is None:
            continue
        try:
            candidates.append((os.stat(log).st_mtime, agent_id, log))
        except OSError:
            continue
    candidates.sort(key=lambda item: (-item[0], item[1]))
    candidates = candidates[:MAX_SUBAGENTS]

    rows: List[Dict[str, str]] = []
    descriptions: List[str] = []
    for mtime, agent_id, log in candidates:
        meta_path = _contained_file(root, f"agent-{agent_id}.meta.json")
        finished, description = _parse_meta(
            _read_prefix(meta_path, MAX_META_BYTES) if meta_path else None
        )
        head = _read_prefix(log, _HEAD_TIMESTAMP_BYTES) or b""
        rows.append(
            {
                "agent_id": agent_id,
                "description": "",
                "status": _status(finished, mtime, clock),
                "started_at": _first_timestamp(head) or _iso(mtime),
            }
        )
        descriptions.append(description)
    for row, text in zip(rows, _mask_fields(descriptions)):
        row["description"] = _clip(_one_line(text), MAX_DESCRIPTION_CHARS)[0]
    rows.sort(key=lambda row: (row["started_at"], row["agent_id"]), reverse=True)
    return rows


# -- reading ------------------------------------------------------------------


def _split_lines(chunk: bytes, drop_first: bool = False, drop_last_partial: bool = False) -> List[bytes]:
    lines = chunk.split(b"\n")
    if drop_first and lines:
        lines = lines[1:]
    if drop_last_partial and lines:
        lines = lines[:-1]
    return lines


def _read_window(real: str) -> Optional[Tuple[List[bytes], List[bytes], bool]]:
    """``(head_lines, body_lines, windowed)`` of a log; None if unreadable.

    A log within :data:`MAX_WHOLE_READ_BYTES` is read whole (``head`` is
    empty). A bigger one yields its head (first complete lines, to find
    the prompt) and its tail (newest lines, first partial line dropped).
    """
    try:
        fd = os.open(real, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat_module.S_ISREG(info.st_mode):
                return None
            if info.st_size <= MAX_WHOLE_READ_BYTES:
                return [], _split_lines(handle.read(MAX_WHOLE_READ_BYTES)), False
            head = handle.read(MAX_HEAD_BYTES)
            handle.seek(info.st_size - MAX_TAIL_BYTES)
            tail = handle.read(MAX_TAIL_BYTES)
    except OSError:
        return None
    return (
        _split_lines(head, drop_last_partial=True),
        _split_lines(tail, drop_first=True),
        True,
    )


def _decode(lines: Iterable[bytes]) -> Tuple[List[dict], int]:
    """Parsed event dicts of ``lines`` and how many non-blank lines failed."""
    events: List[dict] = []
    skipped = 0
    for raw in lines:
        if not raw.strip():
            continue
        if len(raw) > MAX_LINE_BYTES:
            skipped += 1
            continue
        try:
            event = json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, RecursionError):
            skipped += 1
            continue
        if isinstance(event, dict):
            events.append(event)
        else:
            skipped += 1
    return events, skipped


def _content_blocks(event: dict) -> Tuple[Optional[str], List[dict]]:
    """``(plain_text, blocks)`` of an event's ``message.content``."""
    message = event.get("message")
    if not isinstance(message, dict):
        return None, []
    content = message.get("content")
    if isinstance(content, str):
        return content, []
    if isinstance(content, list):
        return None, [block for block in content if isinstance(block, dict)]
    return None, []


def _user_text(event: dict) -> str:
    """A user event's own text (tool_result blocks are not text)."""
    plain, blocks = _content_blocks(event)
    if plain is not None:
        return plain.strip()
    pieces = [
        block["text"].strip()
        for block in blocks
        if block.get("type") == "text" and isinstance(block.get("text"), str)
    ]
    return "\n".join(piece for piece in pieces if piece)


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    pieces: List[str] = []
    for piece in content:
        if isinstance(piece, dict) and isinstance(piece.get("text"), str):
            pieces.append(piece["text"])
        elif isinstance(piece, str):
            pieces.append(piece)
    return "\n".join(pieces)


def _render_input(data: Any) -> str:
    """Tool input as ``key: value`` lines.

    Not ``json.dumps`` on purpose: JSON escapes newlines, which would
    hide a multiline PEM block from the masker.
    """
    if not isinstance(data, dict):
        return "" if data is None else str(data)
    lines: List[str] = []
    for key in list(data)[:MAX_INPUT_KEYS]:
        value = data[key]
        rendered = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        lines.append(f"{key}: {rendered}")
    return "\n".join(lines)


def _is_assistant(event: dict) -> bool:
    return event.get("type") == "assistant"


def _is_user(event: dict) -> bool:
    return event.get("type") == "user"


def _harvest_results(events: List[dict]) -> Dict[str, dict]:
    results: Dict[str, dict] = {}
    for event in events:
        if not _is_user(event):
            continue
        for block in _content_blocks(event)[1]:
            tool_use_id = block.get("tool_use_id")
            if block.get("type") == "tool_result" and isinstance(tool_use_id, str) and tool_use_id:
                results[tool_use_id] = block
    return results


def _text_step(kind: str, text: str) -> dict:
    return {"kind": kind, "text": text, "truncated": False}


def _build_steps(events: List[dict], results: Dict[str, dict], prompt_taken: bool) -> Tuple[Optional[str], List[dict]]:
    """``(prompt, steps)``: the prompt is the first user text event."""
    prompt: Optional[str] = None
    steps: List[dict] = []
    for event in events:
        if _is_user(event):
            text = _user_text(event)
            if not text:
                continue
            if prompt is None and not prompt_taken:
                prompt = text
            else:
                steps.append(_text_step("user", text))
        elif _is_assistant(event):
            for block in _content_blocks(event)[1]:
                kind = block.get("type")
                if kind == "thinking" and isinstance(block.get("thinking"), str):
                    if block["thinking"].strip():
                        steps.append(_text_step("thinking", block["thinking"]))
                elif kind == "text" and isinstance(block.get("text"), str):
                    if block["text"].strip():
                        steps.append(_text_step("text", block["text"]))
                elif kind == "tool_use":
                    tool_id = block.get("id")
                    result = results.get(tool_id) if isinstance(tool_id, str) else None
                    name = block.get("name")
                    steps.append(
                        {
                            "kind": "tool",
                            "name": name if isinstance(name, str) else "",
                            "input": _render_input(block.get("input")),
                            "result": _result_text(result) if result else "",
                            "is_error": bool(result and result.get("is_error") is True),
                            "matched": result is not None,
                            "truncated": False,
                        }
                    )
    return prompt, steps


#: (step kind -> the string keys that carry outgoing text).
_STEP_TEXT_KEYS = {
    "text": ("text",),
    "thinking": ("text",),
    "user": ("text",),
    "tool": ("name", "input", "result"),
}


def read_subagent(session_dir: Any, agent_id: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """One subagent as ``{prompt, steps[], report?, status, ...}``.

    ``steps`` are the newest :data:`MAX_STEPS` of the log, oldest first;
    ``report`` is the last assistant text, only when the subagent is
    ``finished`` (and then it is not repeated as a step). Raises
    :class:`InvalidAgentId` (before touching the filesystem) or
    :class:`SubagentNotFound`; anything inside the log is tolerated.
    """
    if not is_valid_agent_id(agent_id):
        raise InvalidAgentId("agent_id does not match the subagent id shape")
    clock = time.time() if now is None else now
    root = _session_root(session_dir)
    if root is None:
        raise SubagentNotFound("no subagents folder for this session")
    log = _contained_file(root, f"agent-{agent_id}.jsonl")
    if log is None:
        raise SubagentNotFound("no such subagent in this session")
    window = _read_window(log)
    if window is None:
        raise SubagentNotFound("subagent log is not readable")
    head_lines, body_lines, windowed = window
    try:
        mtime = os.stat(log).st_mtime
    except OSError as exc:
        raise SubagentNotFound("subagent log is not readable") from exc
    meta_path = _contained_file(root, f"agent-{agent_id}.meta.json")
    finished, _description = _parse_meta(_read_prefix(meta_path, MAX_META_BYTES) if meta_path else None)

    head_events, head_skipped = _decode(head_lines)
    body_events, body_skipped = _decode(body_lines)
    prompt: Optional[str] = None
    if windowed:
        prompt, _ignored = _build_steps(head_events, {}, prompt_taken=False)
    results = _harvest_results(body_events)
    body_prompt, steps = _build_steps(body_events, results, prompt_taken=prompt is not None)
    prompt = prompt if prompt is not None else body_prompt

    report: Optional[str] = None
    if finished and steps and steps[-1]["kind"] == "text":
        report = steps.pop()["text"]
    omitted = max(0, len(steps) - MAX_STEPS)
    if omitted:
        steps = steps[-MAX_STEPS:]

    # One masking pass over the whole payload, THEN per-field truncation.
    slots: List[Tuple[dict, str]] = []
    texts: List[str] = []
    envelope: Dict[str, Any] = {"prompt": prompt or "", "report": report}
    slots.append((envelope, "prompt"))
    texts.append(envelope["prompt"])
    for step in steps:
        for field in _STEP_TEXT_KEYS[step["kind"]]:
            slots.append((step, field))
            texts.append(step[field])
    if report is not None:
        slots.append((envelope, "report"))
        texts.append(report)
    for (holder, key), masked in zip(slots, _mask_fields(texts)):
        holder[key] = masked

    prompt_text, prompt_truncated = _clip(envelope["prompt"], MAX_PROMPT_CHARS)
    report_text: Optional[str] = None
    report_truncated = False
    if envelope["report"] is not None:
        report_text, report_truncated = _clip(envelope["report"], MAX_REPORT_CHARS)
    for step in steps:
        for field in _STEP_TEXT_KEYS[step["kind"]]:
            cap = MAX_NAME_CHARS if field == "name" else MAX_FIELD_CHARS
            step[field], cut = _clip(step[field], cap)
            step["truncated"] = step["truncated"] or cut
    return {
        "agent_id": agent_id,
        "status": _status(finished, mtime, clock),
        "prompt": prompt_text,
        "prompt_truncated": prompt_truncated,
        "steps": steps,
        "steps_truncated": bool(omitted) or windowed,
        "steps_omitted": omitted,
        "report": report_text,
        "report_truncated": report_truncated,
        "skipped_lines": head_skipped + body_skipped,
    }
