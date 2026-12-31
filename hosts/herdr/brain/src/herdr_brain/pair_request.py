"""In-memory 1-of-3 pair-request / pair-approve challenge store (P132-57).

Lets an unpaired device request enrolment without terminal access on the
host, while requiring an already-paired device to match a 6-char code
among 3 choices (Hamming distance >= 3, Fisher-Yates shuffled).

Security invariants (Collie ADR 0139 + brief S1-S9):
- In-memory only (process restart clears open requests).
- `poll_secret` (128-bit) is returned ONCE on creation and stored ONLY
  as a SHA-256 hex digest. Verification runs `hmac.compare_digest`
  against a dummy digest when `public_id` is absent so wrong secret and
  unknown id are indistinguishable (identical 404, constant time).
- `User-Agent` is reduced to a fixed safe family allowlist
  (`Chrome`/`Firefox`/`Safari` x `Android`/`iOS`/`Linux`/`macOS`/`Windows`,
  or `"Unknown"`). The raw header is never stored or returned.
- IPv6 sources are normalized to `/64` prefixes for per-source rate
  limiting; IPv4-mapped IPv6 unwraps to its IPv4 address.
- Wrong code or `deny` permanently kills the request.
- Approved tokens wait up to `COLLECT_GRACE_S` (30 s); `sweep()` clears
  uncollected tokens and returns their device labels for revocation.
"""

from __future__ import annotations

import hmac
import ipaddress
import math
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from .pairing import CODE_ALPHABET, device_expired, normalize_code, sha256_hex

# Exact Collie contract constants.
REQUEST_TTL_S = 120.0
COLLECT_GRACE_S = 30.0
MAX_OPEN_REQUESTS = 3
SOURCE_LIMIT = 6
SOURCE_WINDOW_S = 600.0
GLOBAL_LIMIT = 30
GLOBAL_WINDOW_S = 600.0

CHALLENGE_CODE_LENGTH = 6
MIN_DECOY_DISTANCE = 3
POLL_HEADER = "x-brain-pair-poll"

# Constant-time dummy digest used when public_id is unknown so the
# compare path mirrors a known-id wrong-secret check.
_DUMMY_SECRET_HASH = sha256_hex("0" * 64)

# Tailscale address ranges (CGNAT + ULA).
_TAILSCALE_V4 = ipaddress.IPv4Network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.IPv6Network("fd7a:115c:a1e0::/48")

# Explicit LAN ranges (RFC 1918, link-local, IPv6 ULA) so reserved or
# documentation ranges (e.g. 2001:db8::/32) are not treated as safe LAN.
_LAN_V4 = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("169.254.0.0/16"),
)
_LAN_V6 = (
    ipaddress.IPv6Network("fc00::/7"),
    ipaddress.IPv6Network("fe80::/10"),
)

_SYSTEM_RANDOM = secrets.SystemRandom()

# Terminal states kept briefly so polling clients see the outcome, then
# pruned after the rate-limit window.
_TERMINAL_RETENTION_S = max(SOURCE_WINDOW_S, GLOBAL_WINDOW_S)


def _random_code(length: int = CHALLENGE_CODE_LENGTH) -> str:
    return "".join(
        CODE_ALPHABET[b % len(CODE_ALPHABET)] for b in secrets.token_bytes(length)
    )


def _hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b))


def make_choices() -> tuple[str, list[str]]:
    """Return ``(real_code, shuffled_choices)`` with 2 decoys at Hamming
    distance >= 3 from ``real_code`` and each other."""
    real = _random_code()
    choices = [real]
    while len(choices) < 3:
        candidate = _random_code()
        if all(_hamming(candidate, existing) >= MIN_DECOY_DISTANCE for existing in choices):
            choices.append(candidate)
    _SYSTEM_RANDOM.shuffle(choices)
    return real, choices


def classify_user_agent(raw: Optional[str]) -> str:
    """Map a raw ``User-Agent`` string into a fixed safe allowlist:
    ``<Browser> on <OS>`` or ``"Unknown"``. Raw text never leaves."""
    if not isinstance(raw, str) or not raw:
        return "Unknown"
    low = raw.lower()

    os_name: Optional[str] = None
    if "android" in low:
        os_name = "Android"
    elif "iphone" in low or "ipad" in low or "ipod" in low:
        os_name = "iOS"
    elif "windows" in low:
        os_name = "Windows"
    elif "macintosh" in low or "mac os x" in low:
        os_name = "macOS"
    elif "linux" in low:
        os_name = "Linux"

    browser: Optional[str] = None
    if "firefox" in low or "fxios" in low:
        browser = "Firefox"
    elif "chrome" in low or "crios" in low or "chromium" in low:
        browser = "Chrome"
    elif "safari" in low:
        browser = "Safari"

    if browser and os_name:
        return f"{browser} on {os_name}"
    return "Unknown"


def _parse_ip(raw: Optional[str]):
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    try:
        addr = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def source_key(raw_ip: Optional[str]) -> str:
    """Normalize a client IP into a rate-limit bucket key. IPv6 is
    collapsed to its ``/64`` prefix so rotating interface identifiers
    cannot bypass the per-source limit."""
    addr = _parse_ip(raw_ip)
    if addr is None:
        return "unknown"
    if isinstance(addr, ipaddress.IPv6Address):
        return str(ipaddress.IPv6Network(f"{addr}/64", strict=False))
    return str(addr)


def classify_network(raw_ip: Optional[str]) -> tuple[str, bool]:
    """Return ``(network_class, caution)`` for a peer address.

    Classes: ``loopback``, ``tailnet``, ``lan``, ``internet``, ``unknown``.
    ``caution`` is True for ``internet`` and ``unknown``.
    """
    addr = _parse_ip(raw_ip)
    if addr is None:
        return "unknown", True
    if addr.is_loopback:
        return "loopback", False
    if isinstance(addr, ipaddress.IPv4Address) and addr in _TAILSCALE_V4:
        return "tailnet", False
    if isinstance(addr, ipaddress.IPv6Address) and addr in _TAILSCALE_V6:
        return "tailnet", False
    if isinstance(addr, ipaddress.IPv4Address) and any(addr in n for n in _LAN_V4):
        return "lan", False
    if isinstance(addr, ipaddress.IPv6Address) and any(addr in n for n in _LAN_V6):
        return "lan", False
    if addr.is_global:
        return "internet", True
    return "unknown", True


def front_door_claim(host: Optional[str]) -> str:
    """Single closed-set word describing how the request reached the host."""
    from .access import is_loopback_host, is_tsnet_host

    if not isinstance(host, str) or not host:
        return "unknown"
    if is_loopback_host(host):
        return "loopback"
    if is_tsnet_host(host):
        return "tailnet"
    return "remote"


def has_live_approver(registry: dict, now: float) -> bool:
    """True iff at least one non-expired paired device exists."""
    devices = registry.get("devices") if isinstance(registry, dict) else None
    if not isinstance(devices, list):
        return False
    return any(not device_expired(d, now) for d in devices if isinstance(d, dict))


def _retry_after(stamps: list[float], now: float, limit: int, window_s: float) -> Optional[int]:
    recent = [t for t in stamps if now - t < window_s]
    if len(recent) < limit:
        return None
    oldest = min(recent)
    wait = window_s - (now - oldest)
    return max(1, math.ceil(wait))


@dataclass
class _PairRequestRecord:
    public_id: str
    poll_secret_hash: str
    code: str
    choices: list[str]
    created_at: float
    expires_at: float
    source: str
    asker: str
    network_class: str
    caution: bool
    claim: str
    status: str = "pending"
    approved_at: Optional[float] = None
    collect_deadline: Optional[float] = None
    enrolled_label: Optional[str] = None
    enrolled_token: Optional[str] = None
    enrolled_expires_at: Optional[float] = None
    terminal_at: Optional[float] = None
    _source_tag: str = field(default="", repr=False)


class PairRequestStore:
    """Thread-safe in-memory lifecycle store for pair-request challenges."""

    def __init__(self, now: Optional[Callable[[], float]] = None):
        self._now = now or time.time
        self._lock = threading.RLock()
        self._requests: dict[str, _PairRequestRecord] = {}
        self._source_stamps: dict[str, list[float]] = {}
        self._global_stamps: list[float] = []

    def _verify_secret(self, public_id: str, poll_secret: Optional[str]) -> Optional[_PairRequestRecord]:
        rec = self._requests.get(public_id)
        expected = rec.poll_secret_hash if rec is not None else _DUMMY_SECRET_HASH
        presented = sha256_hex(poll_secret if isinstance(poll_secret, str) else "")
        ok = hmac.compare_digest(expected.encode("utf-8"), presented.encode("utf-8"))
        if rec is None or not ok:
            return None
        return rec

    def sweep(self, now: Optional[float] = None) -> list[dict]:
        """Expire stale pending requests and collect-window-expired
        approved devices. Returns dicts ``{label, network_class, reason}``
        for each device that the caller must revoke from ``PairingStore``
        and emit as ``pair.request.refused`` (``reason="expired"``)."""
        to_revoke: list[dict] = []
        with self._lock:
            now = self._now() if now is None else now
            # Prune rate-limit timestamps.
            self._global_stamps = [
                t for t in self._global_stamps if now - t < GLOBAL_WINDOW_S
            ]
            for src in list(self._source_stamps):
                kept = [t for t in self._source_stamps[src] if now - t < SOURCE_WINDOW_S]
                if kept:
                    self._source_stamps[src] = kept
                else:
                    del self._source_stamps[src]

            for pub_id in list(self._requests):
                rec = self._requests[pub_id]
                if rec.status == "pending" and now >= rec.expires_at:
                    rec.status = "expired"
                    rec.choices = []
                    rec.terminal_at = now
                elif (
                    rec.status == "approved"
                    and rec.collect_deadline is not None
                    and now >= rec.collect_deadline
                ):
                    label = rec.enrolled_label
                    rec.enrolled_token = None
                    rec.status = "expired"
                    rec.terminal_at = now
                    if label:
                        to_revoke.append({
                            "label": label,
                            "network_class": rec.network_class,
                            "reason": "expired",
                        })

                if (
                    rec.terminal_at is not None
                    and now - rec.terminal_at >= _TERMINAL_RETENTION_S
                ):
                    del self._requests[pub_id]
        return to_revoke

    def create(
        self,
        source_ip: Optional[str],
        user_agent: Optional[str],
        *,
        has_live_approver: bool,
        host_claim: Optional[str] = None,
    ) -> tuple[str, object]:
        """Create a new challenge request.

        Returns:
        - ``("ok", payload_dict)``
        - ``("no-approver", network_class)``
        - ``("rate-source", retry_after_s)``
        - ``("rate-global", retry_after_s)``
        - ``("too-many-open", retry_after_s)``
        """
        with self._lock:
            now = self._now()
            network_class, caution = classify_network(source_ip)
            if not has_live_approver:
                return "no-approver", network_class

            src = source_key(source_ip)
            src_stamps = [
                t for t in self._source_stamps.get(src, ()) if now - t < SOURCE_WINDOW_S
            ]
            wait_src = _retry_after(src_stamps, now, SOURCE_LIMIT, SOURCE_WINDOW_S)
            if wait_src is not None:
                return "rate-source", wait_src

            global_stamps = [
                t for t in self._global_stamps if now - t < GLOBAL_WINDOW_S
            ]
            wait_global = _retry_after(global_stamps, now, GLOBAL_LIMIT, GLOBAL_WINDOW_S)
            if wait_global is not None:
                return "rate-global", wait_global

            open_reqs = [r for r in self._requests.values() if r.status == "pending"]
            if len(open_reqs) >= MAX_OPEN_REQUESTS:
                soonest = min(r.expires_at for r in open_reqs)
                return "too-many-open", max(1, math.ceil(soonest - now))

            # Accepted: record rate-limit timestamps now (refusals never
            # stretch the recovery window).
            src_stamps.append(now)
            self._source_stamps[src] = src_stamps
            global_stamps.append(now)
            self._global_stamps = global_stamps

            public_id = secrets.token_urlsafe(16)
            poll_secret = secrets.token_urlsafe(16)
            code, choices = make_choices()
            rec = _PairRequestRecord(
                public_id=public_id,
                poll_secret_hash=sha256_hex(poll_secret),
                code=code,
                choices=choices,
                created_at=now,
                expires_at=now + REQUEST_TTL_S,
                source=src,
                asker=classify_user_agent(user_agent),
                network_class=network_class,
                caution=caution,
                claim=host_claim or "unknown",
            )
            self._requests[public_id] = rec
            return "ok", {
                "public_id": public_id,
                "poll_secret": poll_secret,
                "code": code,
                "expires_in_s": int(REQUEST_TTL_S),
                "network_class": network_class,
                "caution": caution,
                "asker": rec.asker,
            }

    def get_poll(self, public_id: str, poll_secret: Optional[str]) -> Optional[dict]:
        """Poll request status by ``public_id`` + ``poll_secret``.
        Returns ``None`` on missing/wrong secret OR unknown id."""
        with self._lock:
            now = self._now()
            rec = self._verify_secret(public_id, poll_secret)
            if rec is None:
                return None
            if rec.status == "pending":
                return {
                    "status": "pending",
                    "expires_in_s": max(0, int(math.ceil(rec.expires_at - now))),
                }
            if rec.status == "approved":
                token = rec.enrolled_token
                label = rec.enrolled_label
                expires_at = rec.enrolled_expires_at
                rec.enrolled_token = None
                rec.status = "collected"
                rec.terminal_at = now
                return {
                    "status": "approved",
                    "token": token,
                    "label": label,
                    "expires_at": expires_at,
                }
            return {"status": rec.status}

    def cancel(self, public_id: str, poll_secret: Optional[str]) -> tuple[str, Optional[dict]]:
        """Cancel a request with constant-time secret verification."""
        with self._lock:
            now = self._now()
            rec = self._verify_secret(public_id, poll_secret)
            if rec is None:
                return "not-found", None
            if rec.status == "pending":
                rec.status = "cancelled"
                rec.choices = []
                rec.terminal_at = now
                return "ok", {"network_class": rec.network_class, "reason": "cancelled"}
            if rec.status == "approved":
                label = rec.enrolled_label
                rec.enrolled_token = None
                rec.status = "cancelled"
                rec.terminal_at = now
                return "ok-revoke", {
                    "label": label,
                    "network_class": rec.network_class,
                    "reason": "cancelled",
                }
            return "gone", {"status": rec.status}

    def get_approve_view(self, public_id: str) -> Optional[dict]:
        """Safe approver view for ``GET /pair/approve/{public_id}``.
        Never leaks ``poll_secret``, singular real ``code``, token, or raw UA."""
        with self._lock:
            now = self._now()
            rec = self._requests.get(public_id)
            if rec is None:
                return None
            return {
                "asker": rec.asker,
                "network_class": rec.network_class,
                "caution": rec.caution,
                "claim": rec.claim,
                "expires_in_s": (
                    max(0, int(math.ceil(rec.expires_at - now)))
                    if rec.status == "pending"
                    else 0
                ),
                "choices": list(rec.choices) if rec.status == "pending" else [],
                "status": rec.status,
            }

    def claim_for_answer(
        self,
        public_id: str,
        *,
        decision: str,
        code: Optional[str] = None,
    ) -> tuple[str, Optional[dict]]:
        """Atomically validate and claim a single answer slot under the lock."""
        with self._lock:
            now = self._now()
            rec = self._requests.get(public_id)
            if rec is None:
                return "not-found", None
            if rec.status == "pending" and now >= rec.expires_at:
                rec.status = "expired"
                rec.choices = []
                rec.terminal_at = now
                return "expired", {"network_class": rec.network_class}
            if rec.status == "expired":
                return "expired", {"network_class": rec.network_class}
            if rec.status != "pending":
                return "already-answered", {"network_class": rec.network_class}

            if decision == "deny":
                rec.status = "refused"
                rec.choices = []
                rec.terminal_at = now
                return "refused", {"network_class": rec.network_class, "reason": "denied"}

            presented = normalize_code(code or "")
            if not hmac.compare_digest(
                rec.code.encode("utf-8"), presented.encode("utf-8")
            ):
                rec.status = "refused"
                rec.choices = []
                rec.terminal_at = now
                return "wrong-code", {
                    "network_class": rec.network_class,
                    "reason": "wrong-code",
                }

            rec.status = "answering"
            return "ready-to-enrol", {"network_class": rec.network_class}

    def release_answer(self, public_id: str) -> None:
        """Restore a request to ``pending`` after a non-fatal enrolment
        conflict (e.g., duplicate label)."""
        with self._lock:
            rec = self._requests.get(public_id)
            if rec is not None and rec.status == "answering":
                rec.status = "pending"

    def mark_refused(self, public_id: str) -> None:
        """Permanently terminate an ``answering`` request on hard failure."""
        with self._lock:
            now = self._now()
            rec = self._requests.get(public_id)
            if rec is not None and rec.status == "answering":
                rec.status = "refused"
                rec.choices = []
                rec.terminal_at = now

    def finish_approval(
        self,
        public_id: str,
        *,
        token: str,
        label: str,
        expires_at: Optional[float],
    ) -> dict:
        """Commit an approved enrolment into the grace-window slot."""
        with self._lock:
            now = self._now()
            rec = self._requests[public_id]
            rec.status = "approved"
            rec.approved_at = now
            rec.collect_deadline = now + COLLECT_GRACE_S
            rec.enrolled_label = label
            rec.enrolled_token = token
            rec.enrolled_expires_at = expires_at
            rec.choices = []
            return {
                "status": "approved",
                "label": label,
                "expires_at": expires_at,
                "collect_grace_s": int(COLLECT_GRACE_S),
                "network_class": rec.network_class,
            }
