"""Append-only JSONL audit trail of write-level actions (doc 02).

Every write the brain accepts can type into a real terminal or resolve a
frozen gate, so who-did-what-when is recorded as one JSONL line per
action at ``<state_dir>/audit.log`` (created 0600 — it may echo reply
text). Every string a line carries passes through the same
``secrets_mask.mask_text`` pass the outbound surfaces use BEFORE it is
persisted (PN-02 S1), so a credential that wandered into a reply is
never at rest in the trail either. The line format is a pure, tested
function with a frozen field
order (ts, action, pane_id?, session_id?, device?, detail) so lines are
grep/diff-friendly; optional attribution is omitted (not null) when
absent. The writer serializes appends behind a lock, caps the file at
5 MB with exactly one rotated generation, and an audit failure NEVER
fails the user action it records.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import stat
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Union

from .pairing import ensure_private_dir
from .secrets_mask import mask_text

logger = logging.getLogger("herdr_brain.audit")
request_identity: ContextVar[Optional[str]] = ContextVar("audit_request_identity", default=None)

# Cap on any single string value written into a line — a 2 000-char
# reply becomes a 120-char preview (doc 02, L4).
MAX_STR = 120

# How much of a value's CONTENT the trail keeps. "preview" (default): a
# bounded, single-line preview. "none": every string inside ``detail``
# becomes ⟨redacted⟩ unless its key names an action parameter
# (METADATA_KEYS). "none" exists for deployments that want the trail
# but not the message bodies: booleans, numbers and the whole envelope
# (ts, action, pane_id, session_id, device) are untouched either way.
DEFAULT_AUDIT_CONTENT = "preview"
AUDIT_CONTENTS = ("preview", "none")

AuditContent = str  # one of AUDIT_CONTENTS; kept plain for Settings.
AuditValue = Union[None, bool, int, float, str, list, dict]

# The metadata allowlist for "none" mode, matched by key name at ANY
# depth inside ``detail``. A string survives only if its key names an
# action PARAMETER — an id, an enum-ish outcome, a revision, a reply
# word from a closed set, an utterance length, or the action's ATTRIBUTION
# (``by`` — the decision's author: a device label or the verbal path's
# "voice"; ``via`` — the channel that ran the action, a closed set like
# "cli"; attribution is the envelope ``device``'s in-detail twin and
# must survive redaction the same way, T3/S3). The failed-crew-attempt
# line's ``peer`` (a roster member id) and ``op`` (a closed operation
# enum) are the same class of metadata, T3-fu. Anything
# screen- or operator-originated (``text``, ``label``) must not be
# listed. The direction of the default is the whole feature: a detail
# field added later under a new name redacts until someone
# deliberately adds it here. Members of an array inherit the array's
# own key ("keys" carries "enter", not a body).
METADATA_KEYS = frozenset({
    "decision",
    "outcome",
    "revision",
    "keys",
    "reason",
    "count",
    "gate_id",
    "tool",
    "reply",
    "request_id",
    "chars",
    "spoken",
    "by",
    "via",
    "peer",
    "op",
    # P132-14b upload events: ``ext`` / ``mime`` come from the closed
    # allow-list in uploads.py (never the client's filename), so they
    # are metadata like ``outcome``.
    "ext",
    "mime",
    # P132-48b subagent reads: ``agent_id`` is only ever audited AFTER it
    # matched the fixed subagent id shape (``^a[0-9a-f]{6,32}$``), so it is
    # an identifier, not content; an id that failed the shape is never
    # written at all.
    "agent_id",
    # P132-46b pin events: ``kind`` is the closed pin-kind enum and
    # ``pin_id`` the store's minted opaque id — parameters, never the
    # pinned text (which no pin line carries at all).
    "kind",
    "pin_id",
    # P132-33b worktree events: ``harness`` is a closed canonical
    # registry name (never free text).
    "harness",
    # P132-31 mux CRUD events: ``tab_id`` is only ever audited once the
    # mux resolved the target (never on invalid/not_found/error).
    "tab_id",
    # P132-04 broadcast events: ``target`` is strictly ``"all"`` or a
    # validated known roster host name (never unvalidated input).
    "target",
    # P132-57 pair-request events: closed enum
    # (loopback/lan/tailnet/internet/unknown), never raw IP or UA.
    "network_class",
    # P132-38 added-launcher events: ``entry_id`` is the store's minted
    # opaque id (only after it matched the minted shape), and
    # ``label_len`` the label's LENGTH — the label text, the option values
    # and the argv never enter a line.
    "entry_id",
    "label_len",
})

# A constant, never "⟨n chars⟩". An exact length is itself content — a
# 9-character redaction next to a password prompt narrows the secret —
# and "was anything sent" is already answered by the entry existing.
REDACTED = "⟨redacted⟩"

_NEWLINES = re.compile(r"[\r\n]+")

# Sentinel distinguishing "drop this value/key" from a legitimate None.
_DROP = object()


def _sanitize(value: object, content: str, allowed: bool) -> object:
    """Recursive sanitize worker.

    Masks detected secrets (``secrets_mask.mask_text`` — the one shared
    pass), collapses newlines and truncates long strings so every value
    is a single-line, bounded preview; recurses into arrays/objects.
    Masking runs FIRST, on the raw multi-line string, so a PEM block is
    detected whole and a secret spanning the preview cut is replaced
    instead of pasted in half.
    ``allowed`` carries the enclosing key's verdict against
    METADATA_KEYS: an object re-decides per key, an array hands its own
    verdict to every member. It is False at the root, so a ``detail``
    that is somehow a bare string redacts rather than passing through
    unnamed.

    Values that are not JSON-representable (callables, arbitrary
    objects) are DROPPED — in both modes. Copying one through means the
    later json.dumps could call a smuggled ``to_json``/``default``
    hook, re-injecting its return value past the preview cap and past
    every redaction decision made here. In arrays a dropped member
    renders as None (what JSON does with a hole); in objects the key is
    omitted entirely.
    """
    if callable(value):
        return _DROP
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        # NaN/Infinity render as invalid JSON; keep the line parseable.
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        if content == "none" and not allowed:
            return REDACTED
        # Mask BEFORE anything else (PN-02 S1): detection runs on the
        # raw string with its newlines intact, so a PEM block is seen
        # whole, and a secret is replaced whole even when it spans the
        # 120-char cut — the same one pass every outbound surface uses.
        masked = mask_text(value)
        one_line = _NEWLINES.sub(" ", masked)
        if len(one_line) > MAX_STR:
            return one_line[:MAX_STR] + "…"
        return one_line
    if isinstance(value, list):
        members = []
        for member in value:
            cleaned = _sanitize(member, content, allowed)
            members.append(None if cleaned is _DROP else cleaned)
        return members
    if isinstance(value, dict):
        out: dict = {}
        for key, item in value.items():
            if not isinstance(key, str):
                continue  # defensive: non-string keys never enter the line
            cleaned = _sanitize(item, content, key in METADATA_KEYS)
            if cleaned is not _DROP:
                out[key] = cleaned
        return out
    return _DROP


def sanitize(value: object, content: str = DEFAULT_AUDIT_CONTENT) -> AuditValue:
    """Truncated, newline-safe, (optionally) redacted JSON value."""
    cleaned = _sanitize(value, content, allowed=False)
    return None if cleaned is _DROP else cleaned


def format_audit_line(entry: dict, now: float, content: str = DEFAULT_AUDIT_CONTENT) -> str:
    """Render one entry to a single JSONL line (no trailing newline).

    Pure — ``now`` (epoch seconds) is injected so tests are
    deterministic. Stable field order (ts, action, pane_id?, session_id?,
    device?, detail); optional attribution is OMITTED rather than
    written as null, so a line says exactly what is known. ``ts`` is
    ISO 8601 UTC.
    """
    line: dict = {
        "ts": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
        "action": entry["action"],
    }
    if entry.get("pane_id") is not None:
        line["pane_id"] = entry["pane_id"]
    if entry.get("session_id") is not None:
        line["session_id"] = entry["session_id"]
    if entry.get("device") is not None:
        line["device"] = entry["device"]
    identity = entry.get("identity")
    if identity is not None:
        line["identity"] = identity
    line["detail"] = sanitize(entry.get("detail") or {}, content)
    return json.dumps(line, ensure_ascii=False, separators=(",", ":"))


# Cap on the live ``audit.log`` before it rotates. Not an env var and
# not a config key: a knob whose only wrong setting is "unbounded" is
# not a choice worth offering.
AUDIT_MAX_BYTES = 5 * 1024 * 1024


class AuditLog:
    """The write side of the audit trail.

    ``record()`` is fire-and-forget: it formats the line and appends it,
    swallowing any failure (format or disk) so a full disk or a bad
    entry can never break the user action it was auditing. Appends are
    serialized behind a lock because the size is tracked in memory
    (seeded by one stat, incremented per line) — interleaved writes
    would make that counter fiction, so the lock is what keeps the
    rotation decision honest.
    """

    def __init__(
        self,
        path: Union[str, Path],
        content: str = DEFAULT_AUDIT_CONTENT,
        clock: Optional[Callable[[], float]] = None,
        max_bytes: int = AUDIT_MAX_BYTES,
    ):
        self._path = Path(path)
        self._content = content
        self._clock = clock or time.time
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        # None ⇒ unknown (start of process, or a failed rotation left
        # the size in doubt): re-stat on the next write.
        self._bytes: Optional[int] = None

    def record(self, entry: dict) -> None:
        """Append one line for ``entry``; never raises."""
        try:
            identity = request_identity.get()
            if identity is not None:
                entry = {**entry, "identity": identity}
            line = format_audit_line(entry, self._clock(), self._content)
        except Exception as exc:  # noqa: BLE001 — the action must not fail
            logger.warning(
                "audit could not format %s: %s", entry.get("action"), exc
            )
            return
        try:
            self._append(line + "\n")
        except Exception as exc:  # noqa: BLE001 — the action must not fail
            logger.warning("audit write failed: %s", exc)

    def _append(self, line: str) -> None:
        with self._lock:
            if self._bytes is None:
                try:
                    info = os.stat(self._path)
                    self._bytes = info.st_size
                    # 0600 even for a file an older deployment left
                    # looser: the trail may echo reply text (T4 B5).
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
                        "audit could not rotate %s: %s", self._path, exc
                    )
                    # ⛔ A failed rotation still appends. An oversized
                    # trail beats a missing line.
            payload = line.encode("utf-8")
            # 0700 dir / 0600 file: the trail may echo reply text. Both
            # modes carry no group/other bits, and ensure_private_dir
            # RETIGHTENS a dir another feature created with the default
            # umask (audio_dir nests under the state dir — T4 B5).
            ensure_private_dir(self._path.parent)
            fd = os.open(
                self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
            )
            try:
                view = memoryview(payload)
                while view:
                    view = view[os.write(fd, view):]
            finally:
                os.close(fd)
            if self._bytes is not None:
                self._bytes += len(payload)
