"""Append-only JSONL log of the lines sent to panes (doc 13 §13).

Deliberately separate from ``audit.py``: the audit trail previews
who-did-what-when in bounded 120-char detail (optionally redacted);
the sent log keeps the operator's actual line — replies, key recipes,
launch commands, session launches — with its own short lifecycle.

Every line is masked by ``secrets_mask`` BEFORE anything is truncated
or written (C1), stored at ``<state_dir>/sent.jsonl`` (0600), rotated
audit-style with exactly one ``.1`` generation, and purged after a
short retention window (default 7 days) by a lazy rewrite. A failure
of this log never fails the send it records, and a corrupt line is
skipped on read, never an error.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, List, Optional, Union

from .pairing import ensure_private_dir
from .secrets_mask import mask_text

logger = logging.getLogger("herdr_brain.sent_log")

# Cap on the live ``sent.jsonl`` before it rotates — the audit log's
# own discipline: a knob whose only wrong setting is "unbounded" is
# not a choice worth offering.
SENT_MAX_BYTES = 5 * 1024 * 1024

#: How many days a line stays before the lazy purge drops it.
DEFAULT_RETENTION_DAYS = 7

# Cap on any single stored line, applied AFTER masking (C1): the mask
# has already removed every detectable secret, so a cut can never
# leave raw credential bytes behind.
MAX_LINE = 2000

# The lazy purge runs at most once per hour of logged activity —
# rewriting the file on every line would turn a log into a chore.
_PURGE_INTERVAL_S = 3600.0

_NEWLINES = re.compile(r"[\r\n]+")


def format_sent_line(
    kind: str,
    pane_id: Optional[str],
    device: Optional[str],
    line: object,
    now: float,
) -> str:
    """Render one sent line to a single JSONL line (no trailing newline).

    Pure — ``now`` (epoch seconds) is injected so tests are
    deterministic. The line is masked FIRST (multiline-aware, so a PEM
    block is caught whole), then collapsed to one line, then capped.
    Field order is frozen (ts, kind, pane_id, device?, line); an absent
    device is OMITTED rather than written as null, so a line says
    exactly what is known. ``ts`` is ISO 8601 UTC.
    """
    masked = mask_text(line) if isinstance(line, str) else ""
    one_line = _NEWLINES.sub(" ", masked)
    if len(one_line) > MAX_LINE:
        # The ellipsis rides INSIDE the cap: a stored line is at most
        # MAX_LINE characters, ellipsis included.
        one_line = one_line[: MAX_LINE - 1] + "…"
    entry: dict = {
        "ts": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
        "kind": kind,
        "pane_id": pane_id,
    }
    if device is not None:
        entry["device"] = device
    entry["line"] = one_line
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


#: A well-formed entry id: exactly 16 lowercase hex characters. Callers
#: that accept an id from the outside must ``ID_PATTERN.fullmatch`` it —
#: never ``match``/``$``, which would let a trailing newline through.
ID_PATTERN = re.compile(r"[0-9a-f]{16}")


class SentLogError(Exception):
    """A sent-log mutation could not be completed (I/O failure).

    Distinct from "entry not found": the caller must report a storage
    failure honestly instead of pretending the entry never existed."""


def entry_id(pane_id: object, ts: object, line: object) -> str:
    """Stable id of one stored row: first 16 hex of sha256 over the
    canonical encoding of ``[pane_id, ts, line]``.

    ``line`` is the STORED text (masked BEFORE it was written, C1), so
    the digest is one-way and carries no raw secret. The encoding is a
    compact ASCII JSON array: every field is quoted/escaped, so no
    choice of field values can shift a boundary and forge another row's
    id. Rows identical in pane, timestamp and text share an id on
    purpose (no persisted ids, no migration); delete removes one of
    them. Pure and deterministic across reads and restarts (P132-06)."""
    canonical = json.dumps(
        [pane_id, ts, line], ensure_ascii=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _row_id(entry: dict) -> str:
    return entry_id(entry.get("pane_id"), entry.get("ts"), entry["line"])


class SentLog:
    """The write and read side of the sent-line log.

    ``record()`` is fire-and-forget: it formats the line and appends
    it, swallowing any failure (format or disk) so a full disk can
    never break the send it recorded. ``read()`` and ``delete()`` are
    equally non-raising: a broken log degrades to fewer entries, never
    a 500. Appends are serialized behind a lock because the size is
    tracked in memory (seeded by one stat, incremented per line) and
    the purge/rotation decisions read it — the lock keeps them honest.
    """

    def __init__(
        self,
        path: Union[str, Path],
        clock: Optional[Callable[[], float]] = None,
        max_bytes: int = SENT_MAX_BYTES,
        retention_days: int = DEFAULT_RETENTION_DAYS,
    ):
        self._path = Path(path)
        self._clock = clock or time.time
        self._max_bytes = max_bytes
        self._retention_s = retention_days * 24 * 3600
        self._lock = threading.Lock()
        # None ⇒ unknown (start of process, or a failed rotation left
        # the size in doubt): re-stat on the next write.
        self._bytes: Optional[int] = None
        self._last_purge: Optional[float] = None

    # -- write side -------------------------------------------------------

    def record(
        self,
        kind: str,
        pane_id: Optional[str],
        device: Optional[str],
        line: object,
    ) -> None:
        """Append one line for this send; never raises."""
        try:
            payload = format_sent_line(
                kind, pane_id, device, line, self._clock()
            ) + "\n"
        except Exception as exc:
            logger.warning("sent log could not format %s line: %s", kind, exc)
            return
        try:
            self._append(payload)
        except Exception as exc:
            logger.warning("sent log write failed: %s", exc)

    def _append(self, payload: str) -> None:
        with self._lock:
            self._purge_if_due()
            if self._bytes is None:
                try:
                    info = os.stat(self._path)
                    self._bytes = info.st_size
                    # 0600 even for a file an older deployment left
                    # looser: the log carries sent line content.
                    if (
                        info.st_uid == os.geteuid()
                        and stat.S_IMODE(info.st_mode) != 0o600
                    ):
                        os.chmod(self._path, 0o600)
                except OSError:
                    self._bytes = 0  # missing or unreadable — write, don't lose
            if self._bytes >= self._max_bytes:
                try:
                    os.replace(self._path, str(self._path) + ".1")
                    self._bytes = 0
                except OSError as exc:
                    self._bytes = None  # size in doubt: re-stat next line
                    logger.warning(
                        "sent log could not rotate %s: %s", self._path, exc
                    )
                    # ⛔ A failed rotation still appends. An oversized
                    # log beats a missing line.
            ensure_private_dir(self._path.parent)
            data = payload.encode("utf-8")
            fd = os.open(
                self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
            )
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
            finally:
                os.close(fd)
            if self._bytes is not None:
                self._bytes += len(data)

    # -- retention --------------------------------------------------------

    def _purge_if_due(self) -> None:
        """One lazy retention pass per hour of activity (never raises).

        Boot itself touches no disk: the first purge happens on the
        first record/read/delete after process start."""
        now = self._clock()
        if self._last_purge is not None and now - self._last_purge < (
            _PURGE_INTERVAL_S
        ):
            return
        self._last_purge = now
        try:
            self._purge(now - self._retention_s)
        except Exception as exc:
            logger.warning("sent log purge failed: %s", exc)

    def _purge(self, cutoff: float) -> None:
        """Rewrites each generation without expired or malformed lines.

        A row is well-formed only when it parses, carries a parseable
        ``ts`` AND a string ``line``: anything else is junk the purge
        drops (a row that only looks parseable must never survive to
        break a later read)."""
        for path in (self._generation(1), self._path):
            if not path.exists():
                continue
            kept: List[str] = []
            raw = path.read_text(encoding="utf-8")
            changed = False
            for line in raw.splitlines():
                if not line.strip():
                    changed = True  # drop blank junk while we are here
                    continue
                entry = self._parse_row(line)
                if entry is None:
                    changed = True
                    continue
                try:
                    expired = datetime.fromisoformat(entry["ts"]).timestamp() < (
                        cutoff
                    )
                except Exception:
                    changed = True  # a bad ts is junk too
                    continue
                if expired:
                    changed = True
                    continue
                kept.append(line)
            if changed:
                self._rewrite(path, kept)

    @staticmethod
    def _parse_row(line: str) -> Optional[dict]:
        """One well-formed stored row (string ``line`` included), or None."""
        try:
            entry = json.loads(line)
        except Exception:
            return None  # corrupt, skip
        if not isinstance(entry, dict) or not isinstance(entry.get("line"), str):
            return None
        return entry

    def _rewrite(self, path: Path, lines: List[str]) -> None:
        """Replaces ``path`` with ``lines`` (atomic; empty ⇒ unlinked)."""
        if not lines:
            if path.exists():
                os.unlink(path)
            return
        tmp = Path(str(path) + ".purge.tmp")
        payload = ("\n".join(lines) + "\n").encode("utf-8")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            view = memoryview(payload)
            while view:
                view = view[os.write(fd, view):]
        finally:
            os.close(fd)
        os.replace(tmp, path)

    # -- read side --------------------------------------------------------

    def _generation(self, index: int) -> Path:
        return Path(str(self._path) + f".{index}")

    def read(
        self, pane_id: Optional[str] = None, limit: int = 100
    ) -> List[dict]:
        """Up to ``limit`` entries, newest first; never raises.

        Reads the rotated generation (older lines) then the live file.
        Corrupt lines are skipped. Lines are masked again on the way
        out: they left the disk already masked, and re-masking stable
        placeholders is a cheap defence in depth."""
        try:
            with self._lock:
                self._purge_if_due()
            rows: List[dict] = []
            for path in (self._generation(1), self._path):
                if not path.exists():
                    continue
                for line in path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    entry = self._parse_row(line)
                    if entry is None:
                        continue  # corrupt or malformed: skipped, never fatal
                    if pane_id is not None and entry.get("pane_id") != pane_id:
                        continue
                    # Additive, never persisted: GET and DELETE derive it
                    # from the same STORED fields (before the re-mask).
                    entry["id"] = _row_id(entry)
                    entry["line"] = mask_text(entry["line"])
                    rows.append(entry)
            return rows[-limit:][::-1]
        except Exception as exc:
            logger.warning("sent log read failed: %s", exc)
            return []

    # -- explicit wipe ------------------------------------------------------

    def delete(self, pane_id: Optional[str] = None) -> int:
        """Removes every line, or one pane's lines; returns the count.

        Without ``pane_id`` both generations are unlinked; with it, the
        surviving lines of each generation are kept. Idempotent: wiping
        an empty log removes zero lines and stays a success."""
        removed = 0
        try:
            with self._lock:
                for path in (self._generation(1), self._path):
                    if not path.exists():
                        continue
                    raw = path.read_text(encoding="utf-8")
                    if pane_id is None:
                        removed += sum(
                            1 for line in raw.splitlines() if line.strip()
                        )
                        os.unlink(path)
                        continue
                    kept: List[str] = []
                    for line in raw.splitlines():
                        if not line.strip():
                            continue
                        entry = self._parse_row(line)
                        if entry is None:
                            continue  # junk goes with the wipe
                        if entry.get("pane_id") == pane_id:
                            removed += 1
                            continue
                        kept.append(line)
                    self._rewrite(path, kept)
                self._bytes = None  # sizes are fiction until the next stat
        except Exception as exc:
            logger.warning("sent log delete failed: %s", exc)
        return removed

    def _replace_file(self, path: Path, data: bytes) -> None:
        """Durably replaces ``path`` with ``data`` (caller holds the lock).

        0600 temp in the same directory, fsynced BEFORE ``os.replace`` so
        a crash can never leave the log pointing at unwritten data; the
        directory is fsynced after (best effort). On any failure the
        temp is removed and the original file is untouched."""
        tmp = Path(str(path) + ".entry.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            try:
                os.fchmod(fd, 0o600)  # a leftover temp may have been looser
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        try:
            dir_fd = os.open(path.parent, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(dir_fd)
        except OSError:
            pass  # the rename already happened; durability is best effort
        finally:
            os.close(dir_fd)

    def delete_entry(self, entry_id_: str, pane_id: Optional[str] = None) -> bool:
        """Forgets exactly ONE entry by its ``id``; True when it was removed.

        Rows sharing an id (identical pane, timestamp and text) are
        indistinguishable, so the FIRST match in read order (newest
        generation, newest row first) goes and the others stay. ``pane_id``,
        when given, must also match the row's pane. Every other byte of the
        file — blank lines, corrupt rows, the final newline — is preserved
        exactly. The read-modify-write runs under the write lock and lands
        atomically (see ``_replace_file``). False means "not found" and the
        files are untouched; an I/O failure raises ``SentLogError`` so the
        caller never mistakes a broken log for a missing entry."""
        try:
            with self._lock:
                for path in (self._path, self._generation(1)):
                    if not path.exists():
                        continue
                    data = path.read_bytes()
                    # Newline-terminated segments, concatenation == data.
                    segments = re.findall(rb"[^\n]*\n|[^\n]+", data)
                    hit = self._find_segment(segments, entry_id_, pane_id)
                    if hit is None:
                        continue
                    del segments[hit]
                    self._replace_file(path, b"".join(segments))
                    self._bytes = None  # size is fiction until the next stat
                    return True
        except Exception as exc:
            logger.warning("sent log entry delete failed: %s", exc)
            raise SentLogError("sent log entry delete failed") from exc
        return False

    def _find_segment(
        self, segments: List[bytes], entry_id_: str, pane_id: Optional[str]
    ) -> Optional[int]:
        for index in range(len(segments) - 1, -1, -1):
            try:
                text = segments[index].decode("utf-8")
            except UnicodeDecodeError:
                continue  # junk row: never a target, always preserved
            if not text.strip():
                continue
            entry = self._parse_row(text)
            if entry is None or _row_id(entry) != entry_id_:
                continue
            if pane_id is not None and entry.get("pane_id") != pane_id:
                continue
            return index
        return None
