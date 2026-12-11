"""Read side of the audit trail (PN-02 S3): ``herdr-brain audit tail``.

The write side (``audit.AuditLog``) appends 0600 JSONL. This module is
the operator's window onto it: the last N lines, in file order, each
re-masked on read with the shared ``secrets_mask`` pass, so lines
persisted before PN-02 (which stored raw strings) never leak on
display. Reading changes nothing: a plain read-only open, no permission
change, no copy, no rewrite.

Filters are exact matches on the entry's ``action`` and ``device``
fields. With a filter active only parseable matching entries count
toward N; without one every line — malformed ones included — is shown
honestly, masked.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from .secrets_mask import mask_text

DEFAULT_TAIL = 20


def tail_lines(path: Path, n: int) -> List[str]:
    """The last ``n`` lines of a file, without loading it whole."""
    if n <= 0:
        return []
    lines: List[str] = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            lines.append(line.rstrip("\n"))
            if len(lines) > n:
                lines.pop(0)
    return lines


def parse_entry(line: str) -> Optional[dict]:
    """One JSONL line as a dict, or None when it is not one — or when
    it carries no ``action`` to filter on (S4: old-format lines only
    need their stable field shape to read)."""
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict) or not isinstance(entry.get("action"), str):
        return None
    return entry


def entry_matches(entry: dict, action: Optional[str], device: Optional[str]) -> bool:
    """Exact-match verdict against the requested action/device. An
    entry without a ``device`` (server-internal actions) never matches
    a ``--device`` filter — absence is not anonymity."""
    if action is not None and entry.get("action") != action:
        return False
    if device is not None and entry.get("device") != device:
        return False
    return True


def tail(
    path: Path,
    n: int,
    action: Optional[str] = None,
    device: Optional[str] = None,
) -> List[str]:
    """The last ``n`` lines, masked, optionally filtered. With a filter
    the limit applies AFTER it: the operator wants the last N matching
    actions, not the last N raw lines filtered down."""
    if n <= 0:
        return []
    if action is None and device is None:
        return [mask_text(line) for line in tail_lines(path, n)]
    matches: List[str] = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            stripped = line.rstrip("\n")
            entry = parse_entry(stripped)
            if entry is not None and entry_matches(entry, action, device):
                matches.append(stripped)
                if len(matches) > n:
                    matches.pop(0)
    return [mask_text(line) for line in matches]
