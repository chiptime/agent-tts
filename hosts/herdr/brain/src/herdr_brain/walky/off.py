"""Per-pane walky silencing store: ``<state_dir>/messages/off.json``.

Follows :class:`MessageStore`'s exact durability and privacy discipline:
the directory is ``0700``, the file is ``0600``, writes take an
exclusive ``flock`` on ``off.lock`` and replace through a uniquely named
temporary file with :func:`os.fsync` and :func:`os.replace`.

A missing file means no pane is silenced (the existing default behavior).
A corrupt file fails honestly:

* reads log ONE warning with a fixed message and exception class name
  only (never ``exc_info=True``, never raw contents, secrets, or paths),
  treat all panes as ON (unsilenced) so delivery keeps running, and
  NEVER delete or overwrite the corrupt file;
* writes refuse loudly with :class:`StoreError` so a corrupt store is
  never silently reset.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import secrets
import threading
from pathlib import Path
from typing import FrozenSet, Optional, Set

from ..pairing import ensure_private_dir
from .errors import StoreError
from .store import MESSAGES_DIRNAME

logger = logging.getLogger("herdr_brain.walky.off")

OFF_FILENAME = "off.json"
OFF_LOCK_FILENAME = "off.lock"
OFF_VERSION = 1


def _decode(raw_text: str) -> Set[str]:
    try:
        payload = json.loads(raw_text)
    except ValueError as exc:
        raise StoreError(f"invalid json ({type(exc).__name__})") from None
    if not isinstance(payload, dict):
        raise StoreError("unexpected shape (not an object)")
    if payload.get("version", OFF_VERSION) != OFF_VERSION:
        raise StoreError("unsupported version")
    panes = payload.get("panes")
    if not isinstance(panes, list) or not all(
        isinstance(item, str) and bool(item.strip()) for item in panes
    ):
        raise StoreError("unexpected shape (invalid panes list)")
    return set(panes)


class OffStore:
    """Thread- and process-safe store of silenced pane IDs."""

    def __init__(self, state_dir: Path) -> None:
        self._dir = Path(state_dir) / MESSAGES_DIRNAME
        self._path = self._dir / OFF_FILENAME
        self._lock_path = self._dir / OFF_LOCK_FILENAME
        self._panes: Set[str] = set()
        self._disk_key: Optional[tuple] = None
        self._corrupt = False
        self._corrupt_warned_key: Optional[tuple] = None
        self._thread_lock = threading.Lock()
        self._refresh()

    def _stat_key(self) -> Optional[tuple]:
        try:
            st = self._path.stat()
        except FileNotFoundError:
            return None
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _warn_corrupt_once(self, key: Optional[tuple], reason: str) -> None:
        if self._corrupt_warned_key == key and key is not None:
            return
        self._corrupt_warned_key = key
        # Fixed message + class/category only: never exc_info, contents, or paths.
        logger.warning(
            "walky off store is corrupt (%s); treating panes as unsilenced",
            reason,
        )

    def _read_disk_strict(self) -> Set[str]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return set()
        except (OSError, UnicodeDecodeError) as exc:
            raise StoreError(f"unreadable ({type(exc).__name__})") from None
        return _decode(raw)

    def _refresh(self) -> None:
        try:
            key = self._stat_key()
        except OSError as exc:
            self._corrupt = True
            self._panes = set()
            self._disk_key = None
            self._warn_corrupt_once(("oserror", type(exc).__name__), type(exc).__name__)
            return
        if key == self._disk_key and (self._disk_key is not None or not self._corrupt):
            return
        try:
            disk = self._read_disk_strict()
        except StoreError as exc:
            self._corrupt = True
            self._panes = set()
            self._disk_key = key
            self._warn_corrupt_once(key, type(exc).__name__)
            return
        self._corrupt = False
        self._corrupt_warned_key = None
        self._disk_key = key
        self._panes = disk

    def is_off(self, pane_id: str) -> bool:
        """Return True if agent walky typing is silenced for ``pane_id``."""
        with self._thread_lock:
            self._refresh()
            return pane_id in self._panes

    def off_panes(self) -> FrozenSet[str]:
        """Return the current set of silenced pane IDs (empty if corrupt)."""
        with self._thread_lock:
            self._refresh()
            return frozenset(self._panes)

    def set_off(self, pane_id: str, off: bool) -> bool:
        """Persist ``off`` for ``pane_id``; raise :class:`StoreError` if corrupt."""
        with self._thread_lock:
            ensure_private_dir(self._dir)
            lock_fd = os.open(self._lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX)
                # Strict read: refuse loudly instead of resetting a corrupt file.
                current = self._read_disk_strict()
                if off:
                    current.add(pane_id)
                else:
                    current.discard(pane_id)
                payload = json.dumps(
                    {"version": OFF_VERSION, "panes": sorted(current)},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                tmp = self._dir / f"{OFF_FILENAME}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    try:
                        view = memoryview(payload.encode("utf-8"))
                        while view:
                            view = view[os.write(fd, view):]
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                    os.replace(tmp, self._path)
                except BaseException:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                    raise
                self._panes = current
                self._corrupt = False
                self._corrupt_warned_key = None
                self._disk_key = self._stat_key()
            finally:
                os.close(lock_fd)
        return bool(off)
