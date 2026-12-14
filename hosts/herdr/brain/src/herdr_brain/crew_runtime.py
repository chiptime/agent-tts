"""Crew runtime wiring (S7, doc 10): the daemon-side glue.

The crew core (``herdr_brain.crew``) is framework-free on purpose; this
module is the thin adapter that connects it to the running brain:

* ``CrewGateway`` — the LEAD side: pane routing (``<host>:<pane>``),
  the merged herd, and remote gate forwarding through ``GateRouter``.
  It re-reads the roster per use, so rotations, revocations and manual
  promotions land without a restart.
* ``create_crew_app`` — the PEER side: one FastAPI adapter that hands
  every ``/crew/v1/*`` request (method, path, query, body, headers and
  the TLS peer certificate DER) to ``CrewService.handle``.
* ``listener_kwargs`` — the separate TLS listener's uvicorn arguments,
  built ONLY when the roster says this host is in a crew. A solo brain
  starts nothing: zero listeners, zero bytes of crew on the wire.

The crew secret never lives in the roster (only its hash). The daemon
reads it from ``HERDR_BRAIN_CREW_SECRET`` or a 0600
``<state_dir>/crew-secret`` file the operator writes once at
``crew init``/``join``; without it the lead cannot call its peers and
they surface as unreachable — loud, never guessed.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import ssl
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .crew.aggregate import (
    PeerHerd,
    STATE_FRESH,
    STATE_UNREACHABLE,
    merge_herds,
    remote_pane_id,
    split_pane_id,
)
from .crew.client import CrewClient, CrewProtocolMismatch, CrewRemoteRefused, CrewUnreachable
from .crew.gates import GateIndex, GateRouter
from .crew.roster import (
    CREW_FILENAME,
    ROLE_LEAD,
    ROLE_PEER,
    CrewRoster,
    CrewRosterCorrupt,
)
from .crew.service import (
    CREW_PROTOCOL_VERSION,
    PROTOCOL_VERSION_HEADER,
    CrewService,
)
from .crew.tls import ensure_host_certificate
from .secrets_mask import mask_text

logger = logging.getLogger("herdr_brain.crew_runtime")

#: The crew's own TLS port (doc 10 question 2: a dedicated second
#: listener — the pin lives in the TLS layer, not a path prefix).
DEFAULT_CREW_PORT = 8747
ENV_CREW_PORT = "HERDR_BRAIN_CREW_PORT"
ENV_CREW_HOST = "HERDR_BRAIN_CREW_HOST"
#: The crew secret for the DAEMON (the roster stores only its hash).
#: Value form; when unset the 0600 file below is read instead.
ENV_CREW_SECRET = "HERDR_BRAIN_CREW_SECRET"
#: Default bind for the crew listener. Loopback keeps a laptop-safe
#: default; a crew lead/peer sets the tailnet interface explicitly.
DEFAULT_CREW_HOST = "127.0.0.1"

CREW_SECRET_FILENAME = "crew-secret"
CREW_TLS_DIRNAME = "crew-tls"

#: Per-peer ceiling of the WATCHER's herd sweep (PN-11a S2): short on
#: purpose — a hanging peer costs the sweep cycle once, never a phone
#: request; the client's own PeerHealth backoff then skips it.
CREW_SWEEP_TIMEOUT_S = 2.0

#: Verdict for a peer the sweep has not reached yet (PN-11a S2):
#: reported instead of blocking, never mistaken for unreachable.
STATE_PENDING = "pending"

#: Raw-body ceiling of a crew request (PN-11b S1: relay bodies are
#: size-bounded AT THE WIRE, before JSON parsing). Existing crew
#: bodies are tiny; a hostile peer cannot push the parser around.
CREW_MAX_BODY_BYTES = 64 * 1024


# ── the peer→lead event relay (PN-11b S1-S3) ────────────────────────────────


#: The short per-attempt ceiling of a relay call (same family as the
#: sweep's per-peer bound): a hanging lead costs the relay thread once,
#: never the watcher's serial cycle.
CREW_RELAY_TIMEOUT_S = 2.0

#: Pending-event ceiling: a bounded drop-oldest queue, never unbounded
#: memory (S3). Oldest stale news is the least valuable.
CREW_RELAY_MAX_PENDING = 16

#: Bounded attempts per event with exponential backoff; past the last
#: one the event is dropped with ONE warning line (S3).
CREW_RELAY_MAX_ATTEMPTS = 3
CREW_RELAY_BACKOFF_BASE_S = 2.0
CREW_RELAY_BACKOFF_CAP_S = 60.0

#: The statuses a relay event may carry: exactly the transitions the
#: local SSE already announces (watcher.ANNOUNCE_STATUSES).
RELAY_STATUSES = ("done", "blocked", "error")

#: Per-field byte ceilings of a relay body (S1: strictly validated).
RELAY_FIELD_LIMITS = {
    "event_id": 128,
    "pane_id": 200,
    "agent": 120,
    "label": 200,
    "text": 2000,
    "question": 2000,
}

#: Fields a relay body may carry — an unknown key (``host`` included)
#: is a refusal: identity is never client-supplied (S2).
RELAY_FIELDS = ("event_id", "pane_id", "agent", "status", "label", "text",
                "question")


def build_relay_payload(announcement: dict, question: Optional[str] = None) -> dict:
    """The strict relay body for one watcher announcement.

    The stable id is the announcement's brain-minted
    ``speech_request_id`` — the same announcement retried keeps the same
    id, and the lead's dedupe makes that retry idempotent (S1). One is
    minted when the announcement predates the field.
    """
    event_id = announcement.get("speech_request_id")
    if not isinstance(event_id, str) or not event_id:
        event_id = f"relay-{uuid.uuid4()}"
    payload: dict = {
        "event_id": event_id,
        "pane_id": str(announcement.get("pane_id") or ""),
        "agent": str(announcement.get("agent") or ""),
        "status": str(announcement.get("status") or ""),
        "label": str(announcement.get("label") or ""),
        "text": str(announcement.get("text") or ""),
    }
    if question:
        payload["question"] = str(question)
    return payload


def validate_relay_event(payload: object) -> Optional[str]:
    """Strict validation of a relay body: a problem string, or None.

    Every field is typed, bounded (``RELAY_FIELD_LIMITS``) and the key
    set is closed — a body carrying ``host`` (or anything unknown) is
    refused, because the lead's ``host`` is the authenticated member,
    never a client-supplied identity (S1/S2).
    """
    if not isinstance(payload, dict):
        return "event must be a JSON object"
    unknown = sorted(set(payload) - set(RELAY_FIELDS))
    if unknown:
        return f"unknown fields: {unknown}"
    for name in ("event_id", "pane_id", "agent", "label", "text"):
        value = payload.get(name)
        if not isinstance(value, str):
            return f"{name} must be a string"
        if not value and name != "text":
            return f"{name} must not be empty"
        if len(value) > RELAY_FIELD_LIMITS[name]:
            return f"{name} exceeds {RELAY_FIELD_LIMITS[name]} chars"
    if payload.get("status") not in RELAY_STATUSES:
        return f"status must be one of {list(RELAY_STATUSES)}"
    question = payload.get("question")
    if question is not None:
        if not isinstance(question, str):
            return "question must be a string"
        if len(question) > RELAY_FIELD_LIMITS["question"]:
            return f"question exceeds {RELAY_FIELD_LIMITS['question']} chars"
    return None


class CrewEventInbox:
    """The LEAD side of the relay (PN-11b S1/S2): accepts one validated
    event from an authenticated peer and surfaces it locally.

    ``publish`` is the announcement hub's ``publish`` (the SSE seam);
    ``transition`` feeds the push seam (the watcher notifier path). The
    event id dedupes retries through a bounded FIFO registry; peer text
    is masked and bounded BEFORE anything is published or pushed (C4).
    The lead NEVER forwards the event to another host — the inbox only
    publishes locally, so a relay can never loop (S3).
    """

    def __init__(
        self,
        publish: Callable[[dict], None],
        transition: Callable[..., None],
        *,
        mask: Optional[Callable[[str], str]] = None,
        max_seen: int = 2048,
    ):
        self._publish = publish
        self._transition = transition
        self._mask = mask or mask_text
        self._max_seen = max_seen
        self._seen: collections.OrderedDict = collections.OrderedDict()
        self._lock = threading.Lock()

    def accept(self, member: str, payload: object) -> tuple:
        """One relayed event in, one ``(status, body)`` out. ``member``
        is the authenticated peer name from the dispatcher — the ONLY
        identity this inbox trusts."""
        problem = validate_relay_event(payload)
        if problem is not None:
            return 400, {"detail": problem}
        payload = dict(payload)
        event_id = payload["event_id"]
        with self._lock:
            if event_id in self._seen:
                return 200, {"ok": True, "duplicate": True}
            self._seen[event_id] = None
            while len(self._seen) > self._max_seen:
                self._seen.popitem(last=False)

        pane_id = remote_pane_id(member, payload["pane_id"])
        label = self._mask(payload["label"])[: RELAY_FIELD_LIMITS["label"]]
        text = self._mask(payload["text"])[: RELAY_FIELD_LIMITS["text"]]
        question = payload.get("question")
        if question:
            question = self._mask(question)[: RELAY_FIELD_LIMITS["question"]]
        announcement = {
            "type": "transition",
            "pane_id": pane_id,
            "agent": payload["agent"],
            "status": payload["status"],
            "label": label,
            "text": text,
            "audio_url": None,
            "host": member,
        }
        try:
            self._publish(announcement)
        except Exception:  # noqa: BLE001 — the SSE seam is best-effort
            logging.getLogger(__name__).warning(
                "crew relay: hub publish failed", exc_info=True
            )
        try:
            self._transition(
                pane_id=pane_id, label=label, status=payload["status"],
                text=text, question=question, host=member,
            )
        except Exception:  # noqa: BLE001 — push is an advisory channel
            logging.getLogger(__name__).warning(
                "crew relay: push transition failed", exc_info=True
            )
        return 200, {"ok": True}


class _PendingRelayEvent:
    """One queued relay event with its bounded retry state."""

    __slots__ = ("payload", "attempts")

    def __init__(self, payload: dict):
        self.payload = payload
        self.attempts = 0


class CrewEventRelay:
    """The PEER side of the relay (PN-11b S1/S3): forwards the local
    watcher's announcements to the lead over the pinned crew link.

    The watcher only calls :meth:`offer` — non-blocking, bounded, never
    raising — so a hanging or hostile lead can never delay the peer's
    own herd or status updates. Deliveries run on a dedicated daemon
    thread (one bounded send at a time): short per-attempt timeout,
    exponential backoff, at most ``max_attempts`` tries, then the event
    is dropped with ONE warning. The queue is bounded drop-oldest. The
    roster is re-read per attempt (the pairing discipline): a host
    promoted to lead mid-run stops relaying without a restart, and a
    lead NEVER relays in the first place.
    """

    def __init__(
        self,
        gateway: CrewGateway,
        *,
        timeout_s: float = CREW_RELAY_TIMEOUT_S,
        max_pending: int = CREW_RELAY_MAX_PENDING,
        max_attempts: int = CREW_RELAY_MAX_ATTEMPTS,
        backoff_base_s: float = CREW_RELAY_BACKOFF_BASE_S,
        backoff_cap_s: float = CREW_RELAY_BACKOFF_CAP_S,
        clock: Optional[Callable[[], float]] = None,
        start_thread: bool = True,
    ):
        self._gateway = gateway
        self._timeout_s = timeout_s
        self._max_pending = max_pending
        self._max_attempts = max_attempts
        self._backoff_base_s = backoff_base_s
        self._backoff_cap_s = backoff_cap_s
        self._clock = clock or time.monotonic
        self._logger = logging.getLogger(__name__)
        self._pending: collections.deque = collections.deque()
        self._lock = threading.Lock()
        self._retry_at = 0.0
        self._warned_events: set = set()
        self._stop = threading.Event()
        self._work = threading.Condition()
        self._thread: Optional[threading.Thread] = None
        self._thread_enabled = start_thread
        if start_thread:
            self._ensure_thread()

    # -- the watcher seam ---------------------------------------------------

    def offer(self, announcement: dict, question: Optional[str] = None) -> None:
        """Queue one announcement for the lead. Non-blocking and never
        raising: the watcher's poll never depends on this seam."""
        try:
            payload = build_relay_payload(announcement, question)
        except Exception:  # noqa: BLE001 — the poll must never die
            return
        with self._lock:
            if len(self._pending) >= self._max_pending:
                self._pending.popleft()  # drop-oldest: bounded forever
            self._pending.append(_PendingRelayEvent(payload))
        self._ensure_thread()
        with self._work:
            self._work.notify()

    def pending(self) -> int:
        with self._lock:
            return len(self._pending)

    def stop(self) -> None:
        self._stop.set()
        with self._work:
            self._work.notify()

    # -- delivery ------------------------------------------------------------

    def deliver_once(self) -> bool:
        """One bounded delivery step for the head event. Returns True
        when the head event was CONSUMED (sent, refused, dropped, or
        not-relayable), False when it stays queued (backoff pending, or
        the queue is empty)."""
        with self._lock:
            event = self._pending[0] if self._pending else None
        if event is None:
            return False
        if self._clock() < self._retry_at:
            return False

        roster = self._gateway.roster()
        if (
            roster is None
            or roster.role != ROLE_PEER
            or not roster.lead_name
        ):
            self._consume(event)
            return True  # not a peer (solo/promoted): relaying is over

        client = self._gateway.client_for(roster.lead_name)
        if client is None:
            return self._record_failure(event, "no pinned client")
        event.attempts += 1
        try:
            client.relay_event(event.payload, timeout_s=self._timeout_s)
        except CrewRemoteRefused as exc:
            # An answer is final: an old lead's 404 will never learn the
            # route; retrying would only hammer it (S3/S5).
            self._warn_once(event, "lead refused the relay: %s", exc)
            self._consume(event)
            return True
        except (CrewUnreachable, OSError, ValueError) as exc:
            return self._record_failure(event, str(exc))
        except Exception as exc:  # noqa: BLE001 — a broken seam backs off
            return self._record_failure(event, str(exc))
        self._consume(event)
        return True

    # -- internals -------------------------------------------------------------

    def _record_failure(self, event: _PendingRelayEvent, reason: str) -> bool:
        if event.attempts >= self._max_attempts:
            self._warn_once(event, "lead unreachable, event dropped: %s", reason)
            self._consume(event)
            return True
        backoff = min(
            self._backoff_base_s * (2 ** (event.attempts - 1)),
            self._backoff_cap_s,
        )
        self._retry_at = self._clock() + backoff
        return False

    def _warn_once(self, event: _PendingRelayEvent, template: str, detail: str) -> None:
        key = event.payload.get("event_id") or ""
        if key in self._warned_events:
            return
        self._warned_events.add(key)
        while len(self._warned_events) > 256:
            self._warned_events.discard(next(iter(self._warned_events)))
        self._logger.warning(
            "crew relay %s: %s", key, template % detail
        )

    def _consume(self, event: _PendingRelayEvent) -> None:
        with self._lock:
            if self._pending and self._pending[0] is event:
                self._pending.popleft()

    def _ensure_thread(self) -> None:
        if self._thread is not None or self._stop.is_set():
            return
        if not self._thread_enabled:
            return
        self._thread = threading.Thread(
            target=self._run, name="herdr-crew-relay", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            progressed = self.deliver_once()
            remaining = 0.5
            if not progressed and self._pending:
                # backing off: wait out the retry moment (bounded)
                remaining = max(0.05, min(self._retry_at - self._clock(), 1.0))
            with self._work:
                self._work.wait(remaining)


# ── roster + secret plumbing ────────────────────────────────────────────────


def load_roster(state_dir) -> CrewRoster:
    """The roster as it is on disk. An ABSENT file is a fresh solo
    roster; a corrupt one raises (the caller decides how loudly)."""
    return CrewRoster.load(Path(state_dir))


def crew_secret_provider(
    state_dir, environ: Optional[dict] = None
) -> Callable[[], str]:
    """``() -> crew secret``: env value first, then the 0600 file the
    operator wrote at enrolment. An empty secret is honest — the lead
    simply cannot authenticate to its peers."""

    def _provider() -> str:
        env = os.environ if environ is None else environ
        from_env = str(env.get(ENV_CREW_SECRET, "")).strip()
        if from_env:
            return from_env
        path = Path(state_dir) / CREW_SECRET_FILENAME
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    return _provider


# ── the lead-side gateway ───────────────────────────────────────────────────


class CrewGateway:
    """Lead-side crew routing over the enrolled peers.

    Kept deliberately small: it routes pane ids, merges herds (dead
    peers stay EXPLICIT, never silently gone), and forwards remote
    gate decisions through ``GateRouter`` — a remote gate is NEVER
    resolved against the local store.
    """

    def __init__(
        self,
        state_dir,
        secret_provider: Optional[Callable[[], str]] = None,
        transport_factory: Optional[Callable] = None,
        now: Optional[Callable[[], float]] = None,
    ):
        self._state_dir = Path(state_dir)
        self._secret_provider = secret_provider or crew_secret_provider(
            self._state_dir
        )
        # Test seam: (peer_name, url, cert_pem) -> CrewTransport.
        self._transport_factory = transport_factory
        self._now = now or time.time
        self._clients: dict[str, CrewClient] = {}
        self._gate_index = GateIndex()
        # The watcher cycle's latest sweep (PN-11a S2): contributions
        # swapped under a lock, readers copy the reference out and merge
        # outside it — no lock is ever held across network calls.
        self._sweep_lock = threading.Lock()
        self._sweep: Optional[dict] = None

    # -- roster ------------------------------------------------------------

    def roster(self) -> Optional[CrewRoster]:
        """The live roster, or None when unreadable. A corrupt roster
        disables crew ROUTING loudly (the local brain keeps serving);
        the crew LISTENER keeps failing every request closed through
        the service's own roster loader."""
        try:
            return load_roster(self._state_dir)
        except CrewRosterCorrupt as exc:
            logger.error("crew roster unreadable — crew routing off: %s", exc)
            return None

    def self_name(self) -> str:
        roster = self.roster()
        return (roster.self_name if roster is not None else None) or "local"

    def peer_names(self) -> set:
        roster = self.roster()
        return set(roster.peers) if roster is not None else set()

    # -- clients -----------------------------------------------------------

    def client_for(self, peer: str) -> Optional[CrewClient]:
        """The pinned client for an enrolled peer, or None (not
        enrolled / no certificate material / no roster)."""
        roster = self.roster()
        if roster is None:
            return None
        entry = roster.peer(peer)
        if entry is None:
            return None
        cert_pem = roster.peer_cert_pem(peer)
        if not cert_pem:
            logger.error("crew peer %s has no certificate material", peer)
            return None
        client = self._clients.get(peer)
        if client is None:
            kwargs: dict = {"secret_provider": self._secret_provider, "now": self._now}
            # This host's own crew certificate: the peer's listener
            # requires it and its two-factor check reads its pin.
            tls_dir = self._state_dir / CREW_TLS_DIRNAME
            own_cert, own_key = tls_dir / "crew.crt", tls_dir / "crew.key"
            if own_cert.exists() and own_key.exists():
                kwargs["client_cert"] = own_cert
                kwargs["client_key"] = own_key
            if self._transport_factory is not None:
                kwargs["transport"] = self._transport_factory(peer, entry["url"], cert_pem)
            client = CrewClient(peer, entry["url"], cert_pem, **kwargs)
            self._clients[peer] = client
        return client

    # -- pane routing ------------------------------------------------------

    def route_pane(self, pane_id) -> Optional[str]:
        """The enrolled peer a pane id routes to, or None when the id
        is local (bare, or host-shaped but naming no member — the
        caller's local surface then answers it honestly, including its
        unknown-pane 404: the host prefix is NEVER stripped)."""
        roster = self.roster()
        if roster is None:
            return None
        host, _rest = split_pane_id(pane_id)
        if host is not None and roster.peer(host) is not None:
            return host
        return None

    # -- the merged herd ----------------------------------------------------

    def merged_herd(self, local_herd: Optional[list]) -> dict:
        """Local truth plus the peers' herds, probed INLINE (doc 10).

        The interactive variant: every peer is probed on this call with
        the client's own ceiling. The /herd ROUTE no longer rides this
        path (PN-11a S2 — it serves :meth:`cached_herd`); this stays for
        callers that explicitly need fresh-on-the-spot peer herds."""
        roster = self.roster()
        contributions: list = []
        for name in (roster.peers if roster is not None else {}):
            herd = None
            client = self.client_for(name)
            if client is not None and client.health.should_try(self._now()):
                try:
                    herd = client.herd()
                except (CrewUnreachable, CrewRemoteRefused) as exc:
                    logger.warning("crew herd sweep: peer %s unreachable: %s", name, exc)
            contributions.append(PeerHerd(name, herd))
        return merge_herds(local_herd, contributions)

    # -- the watcher-cycle sweep (PN-11a S2) -------------------------------

    def sweep_herd(self) -> None:
        """One herd sweep across the peers — the watcher cycle's job,
        never a request's. Each peer is probed with the SHORT sweep
        ceiling through its own pinned client, whose PeerHealth backoff
        skips peers that just failed. The verdict lands in the cache
        this gateway serves :meth:`cached_herd` from."""
        roster = self.roster()
        if roster is None:
            return
        now = self._now()
        contributions: list = []
        for name in roster.peers:
            herd = None
            client = self.client_for(name)
            if client is not None and client.health.should_try(now):
                try:
                    herd = client.herd(timeout_s=CREW_SWEEP_TIMEOUT_S)
                except CrewProtocolMismatch as exc:
                    # An incompatible peer is an HONEST unreachable for
                    # the herd: reachable, but it cannot contribute.
                    logger.warning(
                        "crew herd sweep: peer %s protocol mismatch: %s",
                        name, exc,
                    )
                except (CrewUnreachable, CrewRemoteRefused) as exc:
                    logger.warning(
                        "crew herd sweep: peer %s unreachable: %s", name, exc
                    )
            contributions.append(PeerHerd(name, herd))
        with self._sweep_lock:
            self._sweep = {"contributions": contributions, "ts": now}

    def cached_herd(self, local_herd: Optional[list]) -> dict:
        """The merged herd from the LATEST cached sweep — never probes.

        ``panes`` keep the merge contract (local first, single-host
        shape, remote tagged, local truth wins duplicates); every peer
        entry states its reachability and the age of the sweep that
        produced it. A peer not yet swept is reported ``pending``
        instead of blocking, and with no sweep at all the local herd
        returns untouched."""
        with self._sweep_lock:
            sweep = self._sweep
        roster = self.roster()
        names = list(roster.peers) if roster is not None else []
        if sweep is None:
            return {
                "panes": list(local_herd or []),
                "peers": [
                    {"name": name, "state": STATE_PENDING, "sweep_age_s": None}
                    for name in names
                ],
            }
        merged = merge_herds(local_herd, sweep["contributions"])
        verdicts = {c.name: c.herd for c in sweep["contributions"]}
        age = max(0.0, self._now() - sweep["ts"])
        peers = []
        for name in names:
            if name not in verdicts:
                peers.append({"name": name, "state": STATE_PENDING, "sweep_age_s": None})
                continue
            peers.append({
                "name": name,
                "state": (
                    STATE_FRESH if verdicts[name] is not None else STATE_UNREACHABLE
                ),
                "sweep_age_s": age,
            })
        return {"panes": merged["panes"], "peers": peers}

    # -- remote gates -------------------------------------------------------

    @property
    def gate_index(self) -> GateIndex:
        return self._gate_index

    def remote_current_gate(self) -> Optional[tuple]:
        """The first fresh peer reporting a live gate:
        ``(approval_payload, host)``. Records ownership in the gate
        index so the decision routes can forward later. Approvals are
        ALWAYS tried (doc 10: they must not be dropped) — backoff does
        not apply to this probe."""
        roster = self.roster()
        if roster is None:
            return None
        for name in roster.peers:
            client = self.client_for(name)
            if client is None:
                continue
            try:
                body = client.approval_current()
            except (CrewUnreachable, CrewRemoteRefused) as exc:
                logger.warning("crew approval probe: peer %s unreachable: %s", name, exc)
                continue
            approval = body.get("approval") if isinstance(body, dict) else None
            if isinstance(approval, dict) and approval.get("gate_id"):
                self._gate_index.record(approval["gate_id"], name)
                return approval, name
        return None

    def forward_gate(self, gate_id: str, decision: str) -> Optional[object]:
        """A known-REMOTE gate decision forwarded to its owner through
        ``GateRouter``, or None when the gate is not a known remote one
        (the caller's LOCAL handling continues untouched). The owner's
        answer travels back verbatim — a 404 from the owner IS the
        answer; nothing is retried, nothing resolves locally."""
        owner = self._gate_index.owner_of(gate_id)
        if owner is None:
            return None

        def _local_resolve(gid: str, _decision: str) -> tuple:
            # A remote gate must never resolve against this store: a
            # store that never held it would "apply" a decision to
            # nothing (gates.py invariant, kept explicit here).
            return 404, {"detail": "gate dead"}

        router = GateRouter(
            this_host=self.self_name(),
            local_resolve=_local_resolve,
            forward=self._forward_decision,
            known_members=lambda: {self.self_name(), *self.peer_names()},
        )
        result = router.resolve(gate_id, decision, owner_host=owner)
        if result.applied:
            self._gate_index.forget(gate_id)
        return result

    def _forward_decision(self, peer: str, gate_id: str, decision: str) -> tuple:
        client = self.client_for(peer)
        if client is None:
            return 503, {"detail": f"crew peer {peer} is not reachable"}
        response = client.approval_resolve(gate_id, decision)
        return response.status, response.body


# ── the peer-side adapter ───────────────────────────────────────────────────


def peer_cert_der(scope: dict) -> Optional[bytes]:
    """The TLS peer certificate's DER bytes from the ASGI scope, or
    None. uvicorn exposes the SSL object under ``scope["ssl_object"]``
    on TLS connections; without it the request simply authenticates as
    nobody and the two-factor check refuses (fail closed)."""
    ssl_obj = scope.get("ssl_object")
    if ssl_obj is None:
        return None
    try:
        der = ssl_obj.getpeercert(binary_form=True)
    except Exception:  # noqa: BLE001 — a broken transport answers nobody
        return None
    return der if der else None


def create_crew_app(
    handlers: dict,
    roster_loader: Callable[[], CrewRoster],
    *,
    join_tokens=None,
    now: Optional[Callable[[], float]] = None,
    service: Optional[CrewService] = None,
) -> FastAPI:
    """The FastAPI adapter over ``CrewService.handle``.

    Mechanical by design (the crew README contract): one catch-all
    route per method extracts the request's five facts — method, path,
    query, JSON body, header getter — plus the peer certificate DER,
    and returns the handler's ``(status, payload)`` as JSON. The
    uniform 401s, the not-found answers and handler errors all come
    from the service; this layer adds only the raw-body size ceiling
    (``CREW_MAX_BODY_BYTES``, PN-11b S1).
    """
    crew_service = service if service is not None else CrewService(
        roster_loader, handlers, join_tokens=join_tokens, now=now
    )
    app = FastAPI(title="herdr-brain-crew", docs_url=None, redoc_url=None)

    @app.api_route(
        "/crew/v1/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    )
    async def crew_route(rest: str, request: Request):  # noqa: ANN202
        body: Optional[dict] = None
        if request.method in ("POST", "PUT", "PATCH"):
            raw = await request.body()
            # PN-11b S1: the wire-level size bound — a hostile or
            # broken peer cannot push bytes past the parser at all.
            if len(raw) > CREW_MAX_BODY_BYTES:
                return JSONResponse(
                    {"detail": "payload too large"},
                    status_code=413,
                    headers={PROTOCOL_VERSION_HEADER: str(CREW_PROTOCOL_VERSION)},
                )
            if raw:
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    parsed = None
                body = parsed if isinstance(parsed, dict) else {}
        status, payload = crew_service.handle(
            request.method,
            request.url.path,
            dict(request.query_params),
            body,
            request.headers.get,
            peer_cert_der(request.scope),
        )
        # PN-11a S3: every /crew/v1/* answer declares the protocol
        # version this host speaks — same-version traffic is unchanged
        # apart from the added header.
        return JSONResponse(
            payload,
            status_code=status,
            headers={PROTOCOL_VERSION_HEADER: str(CREW_PROTOCOL_VERSION)},
        )

    return app


# ── the listener ────────────────────────────────────────────────────────────


def listener_should_start(roster: Optional[CrewRoster]) -> bool:
    """The daemon starts the crew listener ONLY for a roster that
    declares a crew (lead or peer). Solo — the default — starts
    nothing."""
    return roster is not None and roster.has_crew


def _ca_bundle(state_dir: Path, roster: CrewRoster) -> Optional[Path]:
    """The enrolled members' certificates concatenated into one trust
    bundle for the listener (regenerated per boot; public material)."""
    certs_dir = state_dir / "crew-certs"
    pems = []
    for name in roster.peers:
        pem = roster.peer_cert_pem(name)
        if pem:
            pems.append(pem.strip() + "\n")
    if not pems:
        return None
    bundle = state_dir / CREW_TLS_DIRNAME / "ca-bundle.pem"
    bundle.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    bundle.write_text("".join(pems), encoding="utf-8")
    try:
        os.chmod(bundle, 0o600)
    except OSError:
        pass
    return bundle


def listener_kwargs(
    roster: Optional[CrewRoster],
    state_dir,
    host: str = DEFAULT_CREW_HOST,
    port: int = DEFAULT_CREW_PORT,
) -> Optional[dict]:
    """The uvicorn kwargs of the crew listener, or None when it must
    not start (solo, or TLS material the operator must fix first).

    Handshake stance (crew/README): a PEER requires the client
    certificate against the enrolled bundle — the only expected client
    is the lead, pinned at join. The LEAD keeps the enrolment window
    open (CERT_OPTIONAL): a candidate's certificate is by definition
    not enrolled yet, and every route except ``/crew/v1/enrol`` still
    fails closed in the application-layer two-factor check.
    """
    if not listener_should_start(roster):
        return None
    roster = roster  # type: ignore[assignment]
    state_dir = Path(state_dir)
    try:
        cert_path, key_path, _pin = ensure_host_certificate(
            state_dir / CREW_TLS_DIRNAME, roster.self_name or "brain"
        )
    except Exception as exc:  # noqa: BLE001 — CrewTlsError and friends
        logger.error(
            "crew listener OFF — host certificate unavailable (see the "
            "crew CLI for the exact openssl command): %s",
            exc,
        )
        return None
    kwargs: dict = {
        "host": host,
        "port": port,
        "log_config": None,
        "proxy_headers": False,
        "ssl_certfile": str(cert_path),
        "ssl_keyfile": str(key_path),
    }
    bundle = _ca_bundle(state_dir, roster)
    if roster.role == ROLE_PEER and bundle is not None:
        kwargs["ssl_cert_reqs"] = ssl.CERT_REQUIRED
        kwargs["ssl_ca_certs"] = str(bundle)
    else:
        if roster.role == ROLE_PEER:
            logger.warning(
                "crew listener: no enrolled certificates to require — "
                "running the enrolment-window stance (CERT_OPTIONAL)"
            )
        kwargs["ssl_cert_reqs"] = ssl.CERT_OPTIONAL
    return kwargs


def roster_file_exists(state_dir) -> bool:
    """Whether an operator has declared a crew on this host at all."""
    return (Path(state_dir) / CREW_FILENAME).exists()
