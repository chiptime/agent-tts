"""Fleet load reporting: peer payload builder and lead census aggregator (P132-10).

Two small, focused jobs live here so the crew load surface stays out of
``server.py`` and never touches ``crew/tls.py``, ``crew/auth.py``, or
``crew/gates.py``:

- ``build_peer_load_payload(loadmon, hours=...)`` builds the peer-side
  ``GET /crew/v1/load`` response from THIS machine's local
  ``loadmon.snapshot()`` and ``loadmon.history_view(hours=...)`` only,
  clamping ``hours`` to ``(0, 6]``, capping ``samples`` to the latest
  360 points, and recursively masking every string value with
  ``mask_text(..., hinted=False)``.
- ``collect_load_census(...)`` builds the lead-side ``GET /load/census``
  response: local row first, then every enrolled peer using the
  existing ``CrewClient.load(...)`` and ``PeerHealth`` backoff.
  Unreachable / refused / 404 / malformed peers are always returned
  explicitly as ``{"name", "state": "unreachable", "snapshot": None,
  "history": None}`` — never silently dropped, never exposing ``url``,
  ``cert_sha256_pin``, or secret hashes. A corrupt roster fails closed
  without resetting the file or leaking exception/path details.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Callable, Optional

from ..secrets_mask import mask_text
from .census import ROLE_UNKNOWN, UNKNOWN_REASON
from .client import CrewProtocolMismatch, CrewRemoteRefused, CrewUnreachable
from .roster import ROLE_SOLO, CrewRoster, default_self_name

__all__ = [
    "DEFAULT_LOAD_HOURS",
    "DEFAULT_LOAD_TIMEOUT_S",
    "MAX_LOAD_HISTORY_POINTS",
    "MAX_LOAD_HOURS",
    "build_peer_load_payload",
    "collect_load_census",
    "mask_load_value",
    "parse_load_hours",
]

logger = logging.getLogger(__name__)

DEFAULT_LOAD_HOURS = 6.0
MAX_LOAD_HOURS = 6.0
MAX_LOAD_HISTORY_POINTS = 360
DEFAULT_LOAD_TIMEOUT_S = 3.0

STATE_FRESH = "fresh"
STATE_UNREACHABLE = "unreachable"


def _safe_text(value: object) -> str:
    return mask_text(value if isinstance(value, str) else "", hinted=False)


def mask_load_value(value: object) -> object:
    """Recursively mask every string in a JSON-like payload."""
    if isinstance(value, str):
        return mask_text(value, hinted=False)
    if isinstance(value, list):
        return [mask_load_value(item) for item in value]
    if isinstance(value, tuple):
        return [mask_load_value(item) for item in value]
    if isinstance(value, dict):
        return {
            (mask_text(k, hinted=False) if isinstance(k, str) else k): mask_load_value(v)
            for k, v in value.items()
        }
    return value


def parse_load_hours(raw: object, *, clamp_max: bool = False) -> float:
    """Parse an optional ``hours`` parameter in ``(0, MAX_LOAD_HOURS]``.

    ``None`` or blank defaults to ``DEFAULT_LOAD_HOURS`` (6h).
    Non-numeric, non-finite, or non-positive values raise ``ValueError``.
    When ``clamp_max=True`` (peer handler), values above 6 are clamped
    to ``MAX_LOAD_HOURS``; otherwise they raise ``ValueError``.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return DEFAULT_LOAD_HOURS
    if isinstance(raw, bool):
        raise ValueError("invalid hours")
    try:
        hours = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid hours") from exc
    if not math.isfinite(hours) or hours <= 0.0:
        raise ValueError("invalid hours")
    if hours > MAX_LOAD_HOURS:
        if clamp_max:
            return MAX_LOAD_HOURS
        raise ValueError("invalid hours")
    return hours


def _clamp_history(history: dict, hours: float) -> dict:
    samples = history.get("samples")
    if isinstance(samples, list) and len(samples) > MAX_LOAD_HISTORY_POINTS:
        samples = samples[-MAX_LOAD_HISTORY_POINTS:]
    else:
        samples = list(samples) if isinstance(samples, list) else []
    masked_history = mask_load_value(history)
    assert isinstance(masked_history, dict)
    masked_history["hours"] = hours
    masked_history["samples"] = mask_load_value(samples)
    masked_history["count"] = len(samples)
    return masked_history


def build_peer_load_payload(loadmon, hours: object = None) -> dict:
    """Local-only snapshot + capped, masked history for ``GET /crew/v1/load``."""
    parsed_hours = parse_load_hours(hours, clamp_max=True)
    snapshot = loadmon.snapshot()
    history = loadmon.history_view(hours=parsed_hours)
    if not isinstance(snapshot, dict):
        snapshot = {"available": False, "reason": "snapshot unavailable"}
    if not isinstance(history, dict):
        history = {"hours": parsed_hours, "samples": [], "count": 0}
    return {
        "snapshot": mask_load_value(snapshot),
        "history": _clamp_history(history, parsed_hours),
    }


def _unreachable_row(name: str) -> dict:
    return {
        "name": _safe_text(name),
        "state": STATE_UNREACHABLE,
        "snapshot": None,
        "history": None,
    }


def _local_row(self_name: str, loadmon, hours: float) -> dict:
    payload = build_peer_load_payload(loadmon, hours=hours)
    return {
        "name": _safe_text(self_name),
        "state": STATE_FRESH,
        "snapshot": payload["snapshot"],
        "history": payload["history"],
    }


def _valid_peer_payload(payload: object) -> Optional[tuple[dict, dict]]:
    if not isinstance(payload, dict):
        return None
    snapshot = payload.get("snapshot")
    history = payload.get("history")
    if not isinstance(snapshot, dict) or not isinstance(history, dict):
        return None
    return snapshot, history


def _probe_peer(name: str, crew_gateway, hours: float, timeout_s: float, now: float) -> dict:
    if crew_gateway is None:
        return _unreachable_row(name)
    client = crew_gateway.client_for(name)
    if client is None:
        return _unreachable_row(name)
    if not client.health.should_try(now):
        return _unreachable_row(name)
    try:
        payload = client.load(hours=hours, timeout_s=timeout_s)
    except CrewUnreachable as exc:
        # CrewClient._request already recorded the failure in PeerHealth.
        logger.warning("crew load census: peer %s unreachable (%s)", name, type(exc).__name__)
        return _unreachable_row(name)
    except (CrewRemoteRefused, CrewProtocolMismatch) as exc:
        # HTTP 404/500 or protocol mismatch reached the peer, so _request
        # recorded success; record failure here so PeerHealth backs off.
        client.health.record_failure(now)
        logger.warning("crew load census: peer %s refused (%s)", name, type(exc).__name__)
        return _unreachable_row(name)
    except Exception as exc:  # noqa: BLE001 — isolate peer failures
        client.health.record_failure(now)
        logger.warning("crew load census: peer %s failed (%s)", name, type(exc).__name__)
        return _unreachable_row(name)

    parsed = _valid_peer_payload(payload)
    if parsed is None:
        client.health.record_failure(now)
        logger.warning("crew load census: peer %s returned malformed payload", name)
        return _unreachable_row(name)
    snapshot, history = parsed
    return {
        "name": _safe_text(name),
        "state": STATE_FRESH,
        "snapshot": mask_load_value(snapshot),
        "history": _clamp_history(history, hours),
    }


def _load_roster(state_dir, roster: Optional[CrewRoster]) -> CrewRoster:
    if roster is not None:
        return roster
    if state_dir is None:
        return CrewRoster(None)
    return CrewRoster.load(state_dir)


def collect_load_census(
    loadmon,
    *,
    state_dir=None,
    roster: Optional[CrewRoster] = None,
    crew_gateway=None,
    hours: float = DEFAULT_LOAD_HOURS,
    clock: Optional[Callable[[], float]] = None,
    timeout_s: float = DEFAULT_LOAD_TIMEOUT_S,
) -> dict:
    """Aggregate local + enrolled peer load metrics into one census dict."""
    now = (clock or time.time)()
    parsed_hours = parse_load_hours(hours, clamp_max=True)
    fallback_name = getattr(loadmon, "hostname", None) or default_self_name()
    try:
        loaded = _load_roster(state_dir, roster)
        role = loaded.role
        self_name = loaded.self_name or fallback_name
        peer_names = sorted(
            name for name in loaded.peers if isinstance(name, str)
        )
    except Exception as exc:  # noqa: BLE001 — corrupt roster fails closed
        logger.error("crew load census: roster unusable (%s)", type(exc).__name__)
        return {
            "self_name": _safe_text(fallback_name),
            "role": ROLE_UNKNOWN,
            "reason": UNKNOWN_REASON,
            "hours": parsed_hours,
            "machines": [_local_row(fallback_name, loadmon, parsed_hours)],
        }

    machines = [_local_row(self_name, loadmon, parsed_hours)]
    if role == ROLE_SOLO or not peer_names:
        return {
            "self_name": _safe_text(self_name),
            "role": role,
            "reason": None,
            "hours": parsed_hours,
            "machines": machines,
        }

    for name in peer_names:
        machines.append(_probe_peer(name, crew_gateway, parsed_hours, timeout_s, now))

    return {
        "self_name": _safe_text(self_name),
        "role": role,
        "reason": None,
        "hours": parsed_hours,
        "machines": machines,
    }
