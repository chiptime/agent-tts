"""Persistent message-pins store (P132-46a): a pure, fail-closed mirror
of Collie ``bridge/pins/store.ts``.

A pin is a COPY of one block of the conversation (the operator's own
message, an agent reply, a thinking block, a notice or a tool card),
kept on the machine that owns the session, keyed on the session and not
on the pane. It outlives the pane, a brain restart and the journal's
paging; a reopened session shows its pins again.

    <state_dir>/pins/<session_key>.json
    {"v": 1, "pins": [{"id", "item_id", "kind", "text", "ts"?,
                       "pinned_at", "anchor"}]}

Oldest first on disk; :meth:`PinsStore.list_pins` answers newest first.
The folder is 0700 and each file 0600. A file that does not parse, or
carries another version, reads as no pins and stays as it is until the
next write (the oracle's fail-closed contract): a read never destroys
pinned data, and the next atomic ``os.replace`` write simply supersedes
it. Every persisted ``text`` runs through :func:`secrets_mask.mask_text`
BEFORE the 20,000-char truncation, so a secret — including a multiline
PEM straddling the cap — never reaches disk raw.

The 100-pin cap is a typed refusal (:class:`PinStoreLimitError`), never
a silent drop of the oldest pin. Pinning an item that is already pinned
answers the existing pin (a double tap neither doubles the row nor
spends the cap). When the last pin of a session is removed, the
session's file goes with it.

ONE WRITER: like the oracle, the process that owns the store is the
only writer; every mutation re-reads the session once (cached), writes
the new list synchronously and only then updates the cache, so a failed
write leaves memory exactly as it was and the caller can answer 500
instead of pretending the pin exists.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .secrets_mask import mask_text
#: Most pins one session keeps. The next one is refused, never a silent
#: drop of the oldest.
MAX_PINS = 100

#: Longest pinned text (the cap Chat puts on a text part).
MAX_PIN_CHARS = 20_000

#: A pin file nobody wrote for this many days is removed by the sweep.
SWEEP_DAYS = 180

#: How much of a pin's text its ``anchor`` keeps: enough to find the
#: block again when its id changed.
ANCHOR_CHARS = 80

#: Kinds a pin may carry (one block of the conversation).
VALID_PIN_KINDS = ("user", "reply", "thinking", "notice", "tool")

#: Persisted file version.
_FILE_VERSION = 1

_SECONDS_PER_DAY = 86_400


class PinStoreError(Exception):
    """Base class for pins-store refusals."""


class PinStoreKeyError(PinStoreError):
    """A ``session_key`` that must never become a file name."""


class PinStoreValueError(PinStoreError):
    """A pin draft that violates the store contract (kind, item_id...)."""


class PinStoreLimitError(PinStoreError):
    """The session already holds MAX_PINS pins; the add is refused."""


class PinStoreWriteError(PinStoreError):
    """The atomic write failed; memory is left exactly as it was."""


#: A session key the store may turn into a file name: it starts with a
#: letter or digit and holds only letters, digits, ``.``, ``_`` and
#: ``-``. With no path separator a key can never escape ``<pins_dir>/``.
SESSION_KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}\Z")


def _mint_pin_id() -> str:
    return secrets.token_urlsafe(6)


def _pin_of(value: object) -> Optional[dict]:
    """Validate one persisted row, mirroring the oracle's ``pinOf``:
    unreadable rows are dropped, a missing ``anchor`` backfills from the
    text."""
    if not isinstance(value, dict):
        return None
    pin_id = value.get("id")
    item_id = value.get("item_id")
    kind = value.get("kind")
    text = value.get("text")
    pinned_at = value.get("pinned_at")
    if not isinstance(pin_id, str):
        return None
    if not isinstance(item_id, str):
        return None
    if kind not in VALID_PIN_KINDS:
        return None
    if not isinstance(text, str):
        return None
    if not isinstance(pinned_at, (int, float)) or isinstance(pinned_at, bool):
        return None
    pin = {
        "id": pin_id,
        "item_id": item_id,
        "kind": kind,
        "text": text,
        "pinned_at": float(pinned_at),
        "anchor": text[:ANCHOR_CHARS],
    }
    ts = value.get("ts")
    if isinstance(ts, str):
        pin["ts"] = ts
    anchor = value.get("anchor")
    if isinstance(anchor, str):
        pin["anchor"] = anchor
    return pin


class PinsStore:
    """Per-session persistent pins under ``pins_dir``.

    ``now`` and ``mint`` are injectable for deterministic tests, as in
    the oracle.
    """

    def __init__(
        self,
        pins_dir: Path,
        *,
        now: Callable[[], float] = time.time,
        mint: Callable[[], str] = _mint_pin_id,
    ) -> None:
        self.pins_dir = Path(pins_dir)
        self._now = now
        self._mint = mint
        self._sessions: Dict[str, List[dict]] = {}
        self._lock = threading.Lock()

    # -- paths ----------------------------------------------------------------

    def _path_of(self, session_key: str) -> Path:
        if not isinstance(session_key, str) or SESSION_KEY_RE.fullmatch(
            session_key
        ) is None:
            raise PinStoreKeyError(f"not a pin session key: {session_key!r}")
        return self.pins_dir / f"{session_key}.json"

    # -- reads ----------------------------------------------------------------

    def _read(self, path: Path) -> List[dict]:
        """Fail-closed read: unreadable, unparseable or foreign-version
        files read as no pins and are NOT touched."""
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []
        try:
            file = json.loads(raw)
        except ValueError:
            return []
        if not isinstance(file, dict) or file.get("v") != _FILE_VERSION:
            return []
        rows = file.get("pins")
        if not isinstance(rows, list):
            return []
        pins = []
        for row in rows:
            pin = _pin_of(row)
            if pin is not None:
                pins.append(pin)
        return pins[-MAX_PINS:]

    def _held(self, session_key: str) -> List[dict]:
        known = self._sessions.get(session_key)
        if known is not None:
            return known
        pins = self._read(self._path_of(session_key))
        self._sessions[session_key] = pins
        return pins

    # -- lifecycle ------------------------------------------------------------

    def add_pin(
        self,
        session_key: str,
        item_id: str,
        kind: str,
        text: str,
        ts: Optional[str] = None,
    ) -> dict:
        """Keep a copy of one block. Masking runs BEFORE truncation."""
        with self._lock:
            pins = self._held(session_key)
            if not isinstance(kind, str) or kind not in VALID_PIN_KINDS:
                raise PinStoreValueError(f"not a pin kind: {kind!r}")
            if not isinstance(item_id, str) or not item_id:
                raise PinStoreValueError("item_id must be a non-empty string")
            if not isinstance(text, str):
                raise PinStoreValueError("text must be a string")
            if ts is not None and not isinstance(ts, str):
                raise PinStoreValueError("ts must be an ISO string or None")
            existing = next((p for p in pins if p["item_id"] == item_id), None)
            if existing is not None:
                return dict(existing)
            if len(pins) >= MAX_PINS:
                raise PinStoreLimitError(
                    f"session holds MAX_PINS pins ({MAX_PINS}); refusing to add"
                )
            # Mask BEFORE truncate: a secret straddling the cap must never
            # leave raw bytes on disk.
            masked = mask_text(text)
            stored = masked[:MAX_PIN_CHARS]
            pin = {
                "id": self._mint(),
                "item_id": item_id,
                "kind": kind,
                "text": stored,
                "pinned_at": float(self._now()),
                "anchor": stored[:ANCHOR_CHARS],
            }
            if ts is not None:
                pin["ts"] = ts
            updated = [*pins, pin]
            if not self._write(session_key, updated):
                raise PinStoreWriteError("pins write failed; memory left as it was")
            self._sessions[session_key] = updated
            return dict(pin)

    def list_pins(self, session_key: str) -> List[dict]:
        """The session's pins, newest first."""
        with self._lock:
            pins = self._held(session_key)
            return [dict(pin) for pin in reversed(pins)]

    def delete_pin(self, session_key: str, pin_id: str) -> bool:
        """Drop one pin. Idempotent: an absent pin answers False."""
        if not isinstance(pin_id, str) or not pin_id:
            raise PinStoreValueError("pin_id must be a non-empty string")
        with self._lock:
            pins = self._held(session_key)
            if not any(pin["id"] == pin_id for pin in pins):
                return False
            rest = [pin for pin in pins if pin["id"] != pin_id]
            if not self._write(session_key, rest):
                raise PinStoreWriteError("pins write failed; memory left as it was")
            self._sessions[session_key] = rest
            return True

    def sweep_stale(self, *, now: Optional[float] = None) -> int:
        """Remove pin files nobody wrote for SWEEP_DAYS days, and any
        temp file a crash left. Answers how many went."""
        moment = self._now() if now is None else float(now)
        cutoff = moment - SWEEP_DAYS * _SECONDS_PER_DAY
        try:
            entries = list(self.pins_dir.iterdir())
        except OSError:
            return 0
        removed = 0
        for entry in entries:
            name = entry.name
            if not name.endswith(".json") and not name.endswith(".json.tmp"):
                continue
            try:
                if entry.stat().st_mtime >= cutoff:
                    continue
                entry.unlink()
                removed += 1
            except OSError:
                # A file that vanished or cannot be removed stays for the
                # next sweep.
                pass
        return removed

    # -- writes ---------------------------------------------------------------

    def _write(self, session_key: str, pins: List[dict]) -> bool:
        path = self._path_of(session_key)
        try:
            if not pins:
                # The last pin gone: the session's file goes with it.
                path.unlink(missing_ok=True)
                return True
            self.pins_dir.mkdir(0o700, parents=True, exist_ok=True)
            os.chmod(self.pins_dir, 0o700)
            tmp = path.with_name(path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"v": _FILE_VERSION, "pins": pins}, fh, ensure_ascii=False)
                fh.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
            return True
        except OSError:
            return False


# -- module-level convenience functions -----------------------------------------

#: One store per resolved pins directory for the process lifetime,
#: mirroring the oracle's single-writer store instance.
_default_stores: Dict[str, PinsStore] = {}
_default_lock = threading.Lock()


def _default_store() -> PinsStore:
    from .config import load_settings

    pins_dir = load_settings().state_dir / "pins"
    key = str(pins_dir)
    with _default_lock:
        store = _default_stores.get(key)
        if store is None:
            store = PinsStore(pins_dir)
            _default_stores[key] = store
        return store


def add_pin(
    session_key: str,
    item_id: str,
    kind: str,
    text: str,
    ts: Optional[str] = None,
) -> dict:
    """Add a pin to ``<state_dir>/pins/<session_key>.json``."""
    return _default_store().add_pin(session_key, item_id, kind, text, ts=ts)


def list_pins(session_key: str) -> List[dict]:
    """The session's pins, newest first."""
    return _default_store().list_pins(session_key)


def delete_pin(session_key: str, pin_id: str) -> bool:
    """Drop one pin; False when it was not there."""
    return _default_store().delete_pin(session_key, pin_id)


def sweep_stale(*, now: Optional[float] = None) -> int:
    """Remove pin files untouched for more than SWEEP_DAYS days."""
    return _default_store().sweep_stale(now=now)
