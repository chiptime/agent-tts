"""Push snooze/DND store — one private JSON file, self-expiring (P132-60a).

``<state_dir>/push-snooze.json`` holds ``muted_until_ms`` (epoch ms):
the global "do not disturb" deadline for push. While a future deadline
stands the bridge sends no notifications; the deadline auto-expires on
query, so a snooze resumes by itself with no timer — and a past
timestamp or ``None`` resumes immediately. The file is written
atomically (tmp + rename, 0600 file, 0700 dir) so a snooze survives the
``systemctl --user restart`` backend changes require.

Corruption policy — deliberately different from
:class:`~herdr_brain.webpush.store.SubscriptionStore`: this file holds
a convenience deadline, not delivery keys, so a file that cannot be
parsed fails SAFE to unmuted (the same reading Collie's
``bridge/snooze.ts`` gives a missing one) instead of refusing to send
push forever. Write failures still raise :class:`StoreError` loudly —
a store that cannot persist its state must not pretend it did.

``clock`` is injected so tests drive expiry without real time.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from pathlib import Path
from typing import Callable, Optional

from ..pairing import ensure_private_dir
from .errors import StoreError

logger = logging.getLogger(__name__)

#: Store file name inside the state dir; owned here.
SNOOZE_FILENAME = "push-snooze.json"


def _default_clock() -> int:
    """Epoch milliseconds — the unit every snooze deadline speaks."""
    return int(time.time() * 1000)


def _plain_int(value: object) -> Optional[int]:
    """``value`` as an int, or ``None``: bools are not counts."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


class SnoozeStore:
    """The only code that touches the snooze file."""

    def __init__(
        self,
        state_dir: Path,
        clock: Optional[Callable[[], int]] = None,
    ):
        self._dir = Path(state_dir)
        self._path = self._dir / SNOOZE_FILENAME
        self._clock = clock or _default_clock
        self._muted_until_ms: Optional[int] = None
        self.load()

    # -- read side ----------------------------------------------------------

    def load(self) -> None:
        """Re-reads the file; missing or unreadable means unmuted.

        Asking the question never creates the file, and a stale value
        on disk is harmless: every query re-expires it (see below).
        """
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._muted_until_ms = None
            return
        except (OSError, ValueError) as exc:
            logger.warning(
                "push snooze file unreadable, staying unmuted (%s)",
                type(exc).__name__,
            )
            self._muted_until_ms = None
            return
        value = raw.get("muted_until_ms") if isinstance(raw, dict) else None
        self._muted_until_ms = _plain_int(value)

    def muted_until_ms(self, now_ms: Optional[int] = None) -> Optional[int]:
        """The active snooze deadline (epoch ms), or ``None``.

        A deadline at or before ``now`` auto-expires: it is dropped in
        memory and ``None`` returned. The file keeps the stale value
        until the next set — every read re-expires it, so nothing
        resumes late.
        """
        if self._muted_until_ms is None:
            return None
        now = self._clock() if now_ms is None else now_ms
        if self._muted_until_ms <= now:
            self._muted_until_ms = None
            return None
        return self._muted_until_ms

    def is_muted(self, now_ms: Optional[int] = None) -> bool:
        """True while a future snooze deadline stands."""
        return self.muted_until_ms(now_ms) is not None

    # -- write side ---------------------------------------------------------

    def set_until(self, until_ms: Optional[int]) -> Optional[int]:
        """Snooze until ``until_ms`` (epoch ms); past or ``None`` resumes.

        A past deadline never stores: it clears at once, the way
        ``collie:snooze.ts`` treats ``mutedUntil <= now``. Returns the
        deadline now in force (the stored value, or ``None``).
        """
        if until_ms is not None:
            if isinstance(until_ms, bool) or not isinstance(
                until_ms, (int, float)
            ):
                raise TypeError("until_ms must be epoch milliseconds or None")
            if isinstance(until_ms, float) and not math.isfinite(until_ms):
                raise ValueError("until_ms must be finite")
            until_ms = int(until_ms)
            if until_ms <= self._clock():
                until_ms = None
        self._muted_until_ms = until_ms
        self._save()
        return until_ms

    # -- internals ----------------------------------------------------------

    def _save(self) -> None:
        ensure_private_dir(self._dir)
        payload = json.dumps(
            {"version": 1, "muted_until_ms": self._muted_until_ms},
            ensure_ascii=False,
            indent=2,
        )
        tmp = self._dir / (SNOOZE_FILENAME + ".tmp")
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
