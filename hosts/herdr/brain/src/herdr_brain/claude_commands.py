"""Bounded discovery of Claude-style slash commands (`.claude/commands`).

Read-only Collie parity (P132-17a): the `.md` command files Claude Code
loads for a pane's working directory, with frontmatter `description` and
`argument-hint`, so the palette can offer the commands the agent really
has. A row here proves only that a file exists where Claude Code looks;
the harness's own `/` menu stays the authority.

Security and resource bounds (hard, never optional):

- **Symlink containment** — every scanned directory and every `.md` file
  must resolve (`Path.resolve`) inside its own scan root
  (`<repo>/.claude/commands` or the user roots under the injected
  `home_dir`). Any symlink — file or intermediate directory — that
  escapes its root is silently skipped: never read, never listed, never
  raised. Canonical dirs are visited once, so a contained symlink cycle
  terminates.
- **Hard caps** — `MAX_COMMANDS` (200) commands stop the scan cleanly
  (project commands are scanned first, so they win the budget);
  `MAX_FILE_BYTES` (64 KiB) bounds every file read to a prefix (only the
  frontmatter is needed — a multi-megabyte body is never buffered);
  `MAX_DIR_ENTRIES` (256) entries per directory defeat directory bombs;
  recursion is bounded by `MAX_DEPTH` (4) and never follows symlinked
  directories out of the root.
- **Outbound masking** — `description` and `argument-hint` pass through
  `secrets_mask.mask_text` BEFORE flattening/truncation (the repo's
  mask-before-truncate discipline).
- **Zero writes, fail-soft** — missing dirs, unreadable files
  (`chmod 000`), invalid UTF-8, oversized files and malformed
  frontmatter never raise: the entry is skipped or falls back to empty
  fields.

Deliberate Collie divergences (documented in
`odd/tasks/p132-17a-claude-commands-core.md`):

- Frontmatter is parsed by a bounded, dependency-free line parser (flat
  `key: value`, paired quotes, minimal `|`/`>` block scalars) — PyYAML is
  not a brain dependency and the brief forbids widening the edit surface.
  Unknown frontmatter lines are ignored; a file whose frontmatter block
  never closes within the bounded read is left out (Collie drops
  unparseable frontmatter too). A frontmatter-free `.md` file is an
  ordinary command with empty fields (Collie parity).
- Caps follow this module's brief (200/64 KiB/256/4), not Collie's
  (1000/64 KiB/256/32): the discovery feeds a phone palette, not a
  desktop one. The command cap returns the deduplicated, sorted list
  sliced at `MAX_COMMANDS` (a plain list, `[]` when nothing is found);
  P132-17b can wrap a `truncated` marker at the route layer if needed.
"""

from __future__ import annotations

import itertools
import os
import re
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from herdr_brain import secrets_mask

__all__ = [
    "MAX_COMMANDS",
    "MAX_DEPTH",
    "MAX_DESCRIPTION",
    "MAX_DIR_ENTRIES",
    "MAX_FILE_BYTES",
    "ClaudeCommandCache",
    "cache_key",
    "clean_field",
    "discover_commands",
    "parse_frontmatter",
    "user_command_roots",
]

#: Maximum commands in one response; the scan stops cleanly at the cap.
MAX_COMMANDS = 200
#: Frontmatter sits at the top; a command file is read only this far.
MAX_FILE_BYTES = 64 * 1024
#: Maximum directory entries inspected in a single folder.
MAX_DIR_ENTRIES = 256
#: Maximum recursion depth below the commands root.
MAX_DEPTH = 4
#: Description/argument-hint length cap (Collie parity), applied after masking.
MAX_DESCRIPTION = 200

#: One folder/file name segment: word chars plus `._-` (no colons or separators).
_SEGMENT_RE = re.compile(r"^[\w.-]{1,64}$", re.UNICODE)
#: Full command name: word chars plus `._:-`, up to 120 characters.
_COMMAND_BODY_RE = re.compile(r"^[\w.:-]{1,120}$", re.UNICODE)
#: Harness family names allowed to add `<home>/.<harness>/commands`.
_HARNESS_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")

_FRONT_OPEN_RE = re.compile(r"^---[ \t]*\r?\n")
_FRONT_CLOSE_RE = re.compile(r"\r?\n---[ \t]*(\r?\n|$)")
_KV_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]*):(?:[ \t]+(.*))?$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060\ufeff]+")


# ── frontmatter ──────────────────────────────────────────────────────────────


def _unquote(raw: str) -> str:
    """Strip one paired layer of single/double quotes."""
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        return raw[1:-1]
    return raw


def parse_frontmatter(text: str) -> Optional[Dict[str, str]]:
    """The flat fields of the YAML-ish block at the top of a command file.

    `{}` when there is no frontmatter block (an ordinary command file);
    `None` when a block opens but never closes within the text (the
    caller leaves that command out). Never raises: unknown lines are
    ignored, and only `description` / `argument-hint` are consumed
    downstream.
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    opening = _FRONT_OPEN_RE.match(text)
    if opening is None:
        return {}
    closing = _FRONT_CLOSE_RE.search(text)
    if closing is None:
        return None
    lines = text[opening.end() : closing.start()].splitlines()
    fields: Dict[str, str] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        kv = _KV_RE.match(line)
        if kv is None:
            continue
        key = kv.group(1)
        raw = (kv.group(2) or "").strip()
        if raw in ("|", ">"):
            chunk: List[str] = []
            while index < len(lines):
                nxt = lines[index]
                if not nxt.strip() or nxt[:1] in (" ", "\t"):
                    chunk.append(nxt.strip())
                    index += 1
                else:
                    break
            raw = "\n".join(chunk) if raw == "|" else " ".join(chunk)
        else:
            raw = _unquote(raw)
        if key not in fields:
            fields[key] = raw
    return fields


def clean_field(raw: Optional[str]) -> str:
    """Outbound-safe single-line field: mask BEFORE flatten/truncate."""
    masked = secrets_mask.mask_text(raw or "")
    flat = _CONTROL_RE.sub(" ", masked)
    flat = re.sub(r"\s+", " ", flat).strip()
    if len(flat) > MAX_DESCRIPTION:
        flat = flat[: MAX_DESCRIPTION - 1] + "…"
    return flat


# ── bounded disk access ──────────────────────────────────────────────────────


def _read_bounded(path: Path) -> Optional[str]:
    """At most `MAX_FILE_BYTES` of UTF-8 text; None when unreadable or invalid."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_FILE_BYTES)
    except OSError:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


class _ScanState:
    """Shared scan budget: rows, command count, visited canonical dirs."""

    __slots__ = ("count", "rows", "visited")

    def __init__(self) -> None:
        self.count = 0
        self.rows: List[Dict[str, str]] = []
        self.visited: set = set()


def _contained(candidate: Path, root: Path) -> bool:
    try:
        return candidate.is_relative_to(root)
    except (OSError, ValueError):
        return False


def _add_command(path: Path, base_name: str, prefix: str, scope: str, state: _ScanState) -> None:
    text = _read_bounded(path)
    if text is None:
        return
    front = parse_frontmatter(text)
    if front is None:
        return  # frontmatter opens but never closes: leave the command out
    name = f"{prefix}{base_name[:-3]}"
    if not _COMMAND_BODY_RE.match(name):
        return
    state.rows.append(
        {
            "name": name,
            "description": clean_field(front.get("description")),
            "argument_hint": clean_field(front.get("argument-hint")),
            "scope": scope,
        }
    )
    state.count += 1


def _walk(dir_real: Path, root_real: Path, prefix: str, scope: str, depth: int, state: _ScanState) -> None:
    if depth > MAX_DEPTH or state.count >= MAX_COMMANDS:
        return
    try:
        with os.scandir(dir_real) as it:
            # Bound the iteration itself (never exhaust a directory bomb), then sort.
            entries = sorted(itertools.islice(it, MAX_DIR_ENTRIES), key=lambda entry: entry.name)
    except OSError:
        return
    for entry in entries:
        if state.count >= MAX_COMMANDS:
            return
        name = entry.name
        if not _SEGMENT_RE.match(name):
            continue
        try:
            real = Path(entry.path).resolve()
        except (OSError, RuntimeError):  # RuntimeError: symlink loop
            continue
        if not _contained(real, root_real):
            continue  # symlink (or traversal) escaping the scan root: never read
        if real in state.visited:
            continue  # canonical dir/file already walked: alias or cycle
        if real.is_dir():
            state.visited.add(real)
            _walk(real, root_real, f"{prefix}{name}:", scope, depth + 1, state)
        elif name.endswith(".md") and real.is_file():
            _add_command(real, name, prefix, scope, state)


def _scan_root(root: Path, scope: str, state: _ScanState) -> None:
    try:
        root_real = Path(root).resolve()
    except OSError:
        return
    if not root_real.is_dir():
        return
    state.visited.add(root_real)
    _walk(root_real, root_real, "", scope, 0, state)


# ── discovery ────────────────────────────────────────────────────────────────


def user_command_roots(home_dir: Path, harness: Optional[str] = None) -> List[Path]:
    """The user-scope command roots under an injected home directory.

    `<home>/.claude/commands` always; `<home>/.<harness>/commands` when a
    harness family name (`codex`, `opencode`, …) is supplied. A name that
    is not a plain folder segment is ignored (fail-soft); `claude` never
    duplicates the default root.
    """
    name = str(harness or "").strip().lower()
    roots = [Path(home_dir) / ".claude" / "commands"]
    if name and name != "claude" and _HARNESS_RE.match(name):
        roots.append(Path(home_dir) / f".{name}" / "commands")
    return roots


def discover_commands(
    cwd: Optional[Path] = None,
    harness: Optional[str] = None,
    home_dir: Optional[Path] = None,
) -> List[Dict[str, str]]:
    """Slash commands visible to a pane, `{name, description, argument_hint, scope}` rows.

    Project scope scans `<cwd>/.claude/commands`; user scope scans the
    roots from :func:`user_command_roots` under `home_dir` (the caller
    injects the home — never the real `$HOME` by accident). Project rows
    override user rows on name collision; user roots keep first-root
    precedence. Output is sorted by name and capped at `MAX_COMMANDS`
    (the scan itself stops at the cap, project first so it wins the
    budget). Missing/empty dirs yield `[]`; nothing ever raises.
    """
    home = Path(home_dir) if home_dir is not None else Path.home()
    state = _ScanState()
    roots: List[Tuple[Path, str]] = []
    if cwd is not None:
        roots.append((Path(cwd) / ".claude" / "commands", "project"))
    roots.extend((root, "user") for root in user_command_roots(home, harness))
    for root, scope in roots:
        if state.count >= MAX_COMMANDS:
            break
        _scan_root(root, scope, state)
    by_name: Dict[str, Dict[str, str]] = {}
    for row in state.rows:
        by_name.setdefault(row["name"], row)  # first wins: project over user
    return sorted(by_name.values(), key=lambda row: row["name"])[:MAX_COMMANDS]


# ── 30 s TTL cache ───────────────────────────────────────────────────────────


def cache_key(cwd: Optional[Path], harness: Optional[str], home_dir: Optional[Path]) -> Tuple[str, str, str]:
    """Stable cache key for one discovery scope: `(cwd, harness, home_dir)`."""
    return (
        str(cwd) if cwd is not None else "",
        str(harness or "").strip().lower(),
        str(home_dir) if home_dir is not None else "",
    )


class ClaudeCommandCache:
    """Tiny TTL+LRU memo for :func:`discover_commands` results.

    Keyed by :func:`cache_key` (`(cwd, harness, home_dir)`), so repeated
    palette opens do not re-walk disk every second. `clock` is injectable
    (`time.monotonic` by default) so tests verify hits and the 30 s
    expiry deterministically; at most `max_entries` keys are kept (LRU)
    so per-pane keys cannot grow the cache without bound.
    """

    def __init__(
        self,
        ttl_s: float = 30.0,
        clock: Optional[Callable[[], float]] = None,
        max_entries: int = 64,
    ) -> None:
        import time

        self._ttl_s = float(ttl_s)
        self._clock = clock or time.monotonic
        self._max_entries = max(1, int(max_entries))
        self._store: "OrderedDict[Tuple[str, str, str], Tuple[float, List[Dict[str, str]]]]" = OrderedDict()

    def get_or_load(
        self,
        key: Tuple[str, str, str],
        loader: Callable[[], List[Dict[str, str]]],
    ) -> List[Dict[str, str]]:
        """Cached rows for `key` within the TTL; `loader()` refreshed otherwise."""
        now = self._clock()
        hit = self._store.get(key)
        if hit is not None and now - hit[0] < self._ttl_s:
            self._store.move_to_end(key)  # LRU: a hit refreshes recency
            return hit[1]
        value = loader()
        self._store[key] = (now, value)
        self._store.move_to_end(key)
        while len(self._store) > self._max_entries:
            self._store.popitem(last=False)  # least recently used
        return value
