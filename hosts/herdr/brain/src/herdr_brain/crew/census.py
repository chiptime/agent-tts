"""The crew census: a read-only, allowlisted projection for ``GET /crew/status``.

The operator's phone wants one honest picture of the crew — who is in
it, who answered the last sweep and how long ago, how many panes each
member holds. This module builds that picture from data the brain
ALREADY has: the persisted roster (``crew.json``) and the herd the
:class:`~herdr_brain.crew_runtime.CrewGateway` cached from its latest
sweep. It never opens a socket and never writes a byte.

Information-disclosure contract (the reason this is its own module):

- every peer row is built key by key from the five-key allowlist
  ``name / state / sweep_age_s / added_at / pane_count``; a roster entry
  or herd verdict is NEVER spread or copied, so ``url``,
  ``cert_sha256_pin`` and the secret hashes cannot ride along even if a
  future roster field or a hostile herd entry carries them;
- free text that reaches the payload (names, the failure reason) goes
  through :func:`~herdr_brain.secrets_mask.mask_text`;
- the failure ``reason`` is a fixed sentence, never the loader's message
  (which embeds the roster path and parser output).

Failure contract: a corrupt or unreadable roster answers
``role == "unknown"`` with no peers — the roster's fail-closed stance,
surfaced honestly. It is never a silent reset to solo (that would hide
a crew that exists) and never an exception (a UI polling this must not
see a 500 loop). Unreachable peers never disappear: they stay in
``peers`` with ``state == "unreachable"`` and ``pane_count == 0``,
the same "explicit, not silent" rule as ``crew/aggregate.py``.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from ..secrets_mask import mask_text
from .roster import (
    ROLE_LEAD,
    ROLE_PEER,
    ROLE_SOLO,
    CrewRoster,
    default_self_name,
)

__all__ = ["build_crew_census"]

logger = logging.getLogger(__name__)

#: Peer reachability verdicts the census may state. These mirror
#: ``aggregate.STATE_FRESH/STATE_UNREACHABLE`` and
#: ``crew_runtime.STATE_PENDING`` (not imported: this module stays free
#: of the runtime and its transport dependencies).
STATE_FRESH = "fresh"
STATE_UNREACHABLE = "unreachable"
STATE_PENDING = "pending"
_STATES = (STATE_FRESH, STATE_UNREACHABLE, STATE_PENDING)

ROLE_UNKNOWN = "unknown"

#: The fixed, honest reason for a roster that cannot be trusted. It names
#: neither the file path nor anything the parser echoed back.
UNKNOWN_REASON = (
    "crew roster is unreadable or corrupt; peers are not listed until the "
    "operator repairs it"
)

_ROLES = (ROLE_SOLO, ROLE_LEAD, ROLE_PEER)


def _number(value: object) -> Optional[float]:
    """A finite real number, or None. Booleans are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _iso_date(epoch: object) -> Optional[str]:
    """The enrolment instant as an ISO-8601 UTC string, or None."""
    seconds = _number(epoch)
    if seconds is None:
        return None
    try:
        moment = datetime.fromtimestamp(seconds, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_text(value: object) -> str:
    return mask_text(value if isinstance(value, str) else "", hinted=False)


def _empty_counts() -> dict:
    return {"total": 0, "fresh": 0, "unreachable": 0, "pending": 0}


def _envelope(self_name: object, role: str, reason: Optional[str],
              peers: list) -> dict:
    counts = _empty_counts()
    for row in peers:
        counts["total"] += 1
        counts[row["state"]] += 1
    return {
        "self_name": _safe_text(self_name),
        "role": role,
        "reason": _safe_text(reason) if reason is not None else None,
        "peers": peers,
        "counts": counts,
    }


def _verdicts(herd: object) -> dict:
    """The herd's per-peer verdict entries by name (untrusted input)."""
    peers = herd.get("peers") if isinstance(herd, dict) else None
    verdicts: dict = {}
    for entry in peers if isinstance(peers, list) else ():
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            verdicts.setdefault(entry["name"], entry)
    return verdicts


def _pane_counts(herd: object) -> dict:
    """Panes per remote host, counted from the merged herd's ``host`` tag."""
    panes = herd.get("panes") if isinstance(herd, dict) else None
    counts: dict = {}
    for pane in panes if isinstance(panes, list) else ():
        host = pane.get("host") if isinstance(pane, dict) else None
        if isinstance(host, str):
            counts[host] = counts.get(host, 0) + 1
    return counts


def _sweep_age(verdict: dict, state: str, now: Callable[[], float]) -> Optional[float]:
    """Seconds since the verdict's sweep, computed HERE (no client clock).

    ``swept_at`` (an epoch timestamp) is aged against the injected clock;
    a ready-made ``sweep_age_s`` from the gateway is accepted as is. Both
    are clamped to ``>= 0`` and a peer that was never swept has no age.
    """
    if state == STATE_PENDING:
        return None
    swept_at = _number(verdict.get("swept_at"))
    if swept_at is not None:
        return max(0.0, now() - swept_at)
    age = _number(verdict.get("sweep_age_s"))
    return max(0.0, age) if age is not None else None


def _peer_row(name: str, entry: object, verdict: Optional[dict],
              pane_counts: dict, now: Callable[[], float]) -> dict:
    state = verdict.get("state") if verdict is not None else None
    if state not in _STATES:
        state = STATE_PENDING
    added_at = entry.get("added_at") if isinstance(entry, dict) else None
    # Explicit keys only — the allowlist. Never ``dict(entry)`` / ``**entry``.
    return {
        "name": _safe_text(name),
        "state": state,
        "sweep_age_s": _sweep_age(verdict or {}, state, now),
        "added_at": _iso_date(added_at),
        "pane_count": pane_counts.get(name, 0) if state == STATE_FRESH else 0,
    }


def _load(state_dir, roster: Optional[CrewRoster]) -> CrewRoster:
    if roster is not None:
        return roster
    if state_dir is None:
        return CrewRoster(None)
    return CrewRoster.load(state_dir)


def build_crew_census(
    state_dir=None,
    *,
    roster: Optional[CrewRoster] = None,
    herd: Optional[dict] = None,
    clock: Optional[Callable[[], float]] = None,
    host_name: Optional[str] = None,
) -> dict:
    """The allowlisted crew census, JSON-serializable and never raising.

    ``state_dir`` is where ``crew.json`` lives (``None``/absent file = a
    solo host); ``roster`` substitutes an already-loaded roster. ``herd``
    is the gateway's ``cached_herd`` result (``{"panes", "peers"}``) —
    with no herd every enrolled peer is honestly ``pending``. ``clock``
    (epoch seconds, default ``time.time``) ages ``swept_at`` verdicts.
    ``host_name`` names this host when the roster does not.
    """
    now = clock or time.time
    fallback_name = host_name or default_self_name()
    try:
        loaded = _load(state_dir, roster)
        role = loaded.role
        self_name = loaded.self_name or fallback_name
        entries = dict(loaded.peers)
        if role not in _ROLES:
            raise ValueError("unknown role")
    except Exception as exc:  # noqa: BLE001 - fail closed on ANY roster trouble
        # Log the class only: the message carries the roster path and
        # parser output, neither of which belongs in a log line either.
        logger.error("crew census: roster unusable (%s)", type(exc).__name__)
        return _envelope(fallback_name, ROLE_UNKNOWN, UNKNOWN_REASON, [])

    verdicts = _verdicts(herd)
    pane_counts = _pane_counts(herd)
    peers = [
        _peer_row(name, entry, verdicts.get(name), pane_counts, now)
        for name, entry in entries.items()
        if isinstance(name, str)
    ]
    peers.sort(key=lambda row: (row["name"].lower(), row["name"]))
    return _envelope(self_name, role, None, peers)
