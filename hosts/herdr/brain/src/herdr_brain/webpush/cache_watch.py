"""Per-pane cache watch store — one private JSON file (P132-60a).

``<state_dir>/cache-watch.json`` lists the panes the operator asked to
be warned about: ``{pane_id, label, last_seen_ms, last_sent_ms?}`` rows
written atomically (tmp + rename, 0600 file, 0700 dir). The emission
gate it feeds (lane B wires it into the send path) is the Collie rule
``notify-prefs.ts`` spells: warn when the global pref is on **OR** the
pane is on this list — ``should_notify(pane_id, global_enabled=...)``.

The label is display only and is agent-reachable text (a pane's given
name), so it is masked with :func:`secrets_mask.mask_text` BEFORE it is
stored; the file never holds an unmasked label.

Corruption policy: like ``snooze.py`` (and unlike the subscription
store, whose rows are delivery keys), a file that cannot be parsed
reads as EMPTY and the store keeps working — a toggle immediately
rewrites a valid file. Bad rows inside a parsable file are skipped,
good rows kept. Write failures raise :class:`StoreError` loudly.

``clock`` is injected so tests drive expiry without real time.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Optional

from ..pairing import ensure_private_dir
from ..secrets_mask import mask_text
from .errors import StoreError

logger = logging.getLogger(__name__)

#: Store file name inside the state dir; owned here.
CACHE_WATCH_FILENAME = "cache-watch.json"

#: The herd's panes, not a crowd; the least-recently-seen entry goes
#: first once the bound is passed.
MAX_WATCHED = 200

#: Unseen past this TTL an entry is pruned — Collie's day of unseen
#: grace (``watch.ts:232-241``): covers a reboot, a moved laptop, a
#: night, without silently emptying a curated list.
DEFAULT_MAX_AGE_S = 24 * 3600


def _default_clock() -> int:
    """Epoch milliseconds — the unit every timestamp in the file speaks."""
    return int(time.time() * 1000)


@dataclass
class CacheWatchEntry:
    """One watched pane, as stored."""

    pane_id: str
    label: str
    last_seen_ms: int
    last_sent_ms: Optional[int] = None


def _plain_int(value: object) -> Optional[int]:
    """``value`` as an int, or ``None``: bools are not counts."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _row_to_entry(row: object) -> Optional[CacheWatchEntry]:
    """Coerces one untrusted file row; ``None`` skips it."""
    if not isinstance(row, dict):
        return None
    pane_id = row.get("pane_id")
    if not isinstance(pane_id, str) or not pane_id:
        return None
    label = row.get("label")
    last_seen = _plain_int(row.get("last_seen_ms"))
    last_sent = _plain_int(row.get("last_sent_ms"))
    return CacheWatchEntry(
        pane_id=pane_id,
        label=label if isinstance(label, str) else "",
        last_seen_ms=last_seen if last_seen is not None else 0,
        last_sent_ms=last_sent,
    )


class CacheWatchStore:
    """The only code that touches the cache-watch file."""

    def __init__(
        self,
        state_dir: Path,
        clock: Optional[Callable[[], int]] = None,
    ):
        self._dir = Path(state_dir)
        self._path = self._dir / CACHE_WATCH_FILENAME
        self._clock = clock or _default_clock
        self._entries: List[CacheWatchEntry] = []
        self.load()

    # -- read side ----------------------------------------------------------

    def load(self) -> None:
        """Re-reads the file; unreadable means empty, never a crash."""
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._entries = []
            return
        except (OSError, ValueError) as exc:
            logger.warning(
                "cache-watch file unreadable, starting empty (%s)",
                type(exc).__name__,
            )
            self._entries = []
            return
        rows = raw.get("panes") if isinstance(raw, dict) else None
        self._entries = [
            entry
            for row in (rows if isinstance(rows, list) else [])
            if (entry := _row_to_entry(row)) is not None
        ]

    def list_watched(self) -> List[dict]:
        """Copies of the watched rows — never the store's own state."""
        return [
            {
                "pane_id": entry.pane_id,
                "label": entry.label,
                "last_seen_ms": entry.last_seen_ms,
                "last_sent_ms": entry.last_sent_ms,
            }
            for entry in self._entries
        ]

    def is_watched(self, pane_id: str) -> bool:
        return any(entry.pane_id == pane_id for entry in self._entries)

    # -- the gate -----------------------------------------------------------

    def should_notify(self, pane_id: str, *, global_enabled: bool) -> bool:
        """Collie's rule: global pref on OR the pane is watched."""
        if global_enabled:
            return True
        return self.is_watched(pane_id)

    # -- write side ---------------------------------------------------------

    def set_watched(
        self,
        pane_id: str,
        enabled: bool,
        *,
        label: str = "",
    ) -> bool:
        """Adds or removes one pane; returns whether it is watched now.

        The label is taken on every add (a renamed pane's row reads
        correctly without the key moving) and is masked BEFORE it is
        stored — the file never holds raw agent text.
        """
        if not isinstance(pane_id, str) or not pane_id:
            raise ValueError("pane_id must be a non-empty string")
        self._entries = [e for e in self._entries if e.pane_id != pane_id]
        if enabled:
            self._entries.append(
                CacheWatchEntry(
                    pane_id=pane_id,
                    label=mask_text(label),
                    last_seen_ms=self._clock(),
                )
            )
            self._evict_over_bound()
        self._save()
        return self.is_watched(pane_id)

    def touch_seen(self, pane_ids: Iterable[str]) -> None:
        """Refreshes the seen clock of the named panes (unknown ids are
        ignored). Panes not touched keep their last_seen_ms."""
        live = set(pane_ids)
        changed = False
        for entry in self._entries:
            if entry.pane_id in live and entry.last_seen_ms != self._clock():
                entry.last_seen_ms = self._clock()
                changed = True
        if changed:
            self._save()

    def prune_stale(self, max_age_s: Optional[float] = None) -> List[str]:
        """Removes entries unseen past the TTL; returns removed pane ids.

        Mirrors ``collie:bridge/cache/watch.ts:232-241``: the prune
        happens when the store is already writing, not on a timer.
        """
        ttl_ms = (DEFAULT_MAX_AGE_S if max_age_s is None else max_age_s) * 1000
        now = self._clock()
        stale = [
            entry.pane_id
            for entry in self._entries
            if now - entry.last_seen_ms > ttl_ms
        ]
        if stale:
            doomed = set(stale)
            self._entries = [e for e in self._entries if e.pane_id not in doomed]
            self._save()
        return stale

    # -- internals ----------------------------------------------------------

    def _evict_over_bound(self) -> None:
        while len(self._entries) > MAX_WATCHED:
            oldest = min(self._entries, key=lambda e: e.last_seen_ms)
            self._entries.remove(oldest)

    def _save(self) -> None:
        ensure_private_dir(self._dir)
        payload = json.dumps(
            {
                "version": 1,
                "panes": [
                    {
                        "pane_id": entry.pane_id,
                        "label": entry.label,
                        "last_seen_ms": entry.last_seen_ms,
                        "last_sent_ms": entry.last_sent_ms,
                    }
                    for entry in self._entries
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        tmp = self._dir / (CACHE_WATCH_FILENAME + ".tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, payload.encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)  # never leave a partial state
            raise StoreError(f"cannot save {self._path}: {exc}") from exc
