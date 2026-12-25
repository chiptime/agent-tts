"""The facade the rest of the brain talks to (S5).

``WebPushService`` composes the whole package: key resolution (env →
``vapid.json`` → generate once, soft-off if creation is unavailable), the
subscription store with its audit trail, the coalescing coordinator,
encrypted fan-out with store
accounting (prune on 404/410, witnessed eviction), and the prompt-cache
warning tick. Everything injectable — transport, clock, environ — so
tests and the CLI verbs drive it without a network.

Route wiring, the service worker and watcher hooks live OUTSIDE the
package; this object is the contract between them.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from ..approval import GATE_EVENT_CLOSED, GATE_EVENT_PROPOSED
from ..audit import AuditLog
from ..secrets_mask import mask_text, masking_enabled
from .cache_watch import CacheWatchStore
from .cachewarn import CacheWarnEngine
from .coordinator import (
    HERD_TAG,
    TEST_TAG,
    NotificationCoordinator,
    cache_tag,
    cache_warn_payload,
    gate_closed_payload,
    gate_proposed_payload,
    gate_tag,
)
from .sender import PushSender
from .snooze import SnoozeStore
from .store import SubscriptionStore, push_service_origin
from .vapid import VapidKeys, load_or_create_keys

logger = logging.getLogger(__name__)

#: Collapse tag for held-permission pushes (f7e S3): sendable shape
#: (base64url, <=32 chars, length not ≡ 1 mod 4 — see topic_sendable).
HELD_PERMISSION_TAG = "hookperm"

#: Ceiling of the relayed-pane host registry (PN-11b S2): pane_id →
#: originating peer for transitions that arrived through the crew
#: relay. Bounded FIFO; local panes never enter it, so their payloads
#: stay byte-identical to base.
RELAY_HOST_MAX_ENTRIES = 64

#: A gate push's summary is bounded AFTER masking (PN-10 S3): mask
#: first so a placeholder is never cut in half, then clamp.
GATE_SUMMARY_MAX_CHARS = 200

#: What a caller may pass as ``panes`` to :meth:`WebPushService.tick`.
#: The third element is an idle DELTA in seconds — never an absolute
#: stamp: a monotonic watcher and this service's wall clock cannot be
#: subtracted from each other (they once were; every pane warned with
#: a ~1.79e9 s idle).
PaneActivity = Tuple[str, str, float]  # (pane_id, label, idle_s)


class _GateFeed:
    """Serial handoff between the threads that transition gates and the
    watcher poll that drives pushes (PN-10).

    A gate opens on a /ask request thread; the push service is called
    serially from the watcher poll. Events enqueue here under a small
    lock — never a dispatch, never the store lock — and
    :meth:`WebPushService.tick` drains them in order. A gate resolved
    BEFORE its first drain is sent and then retracted in FIFO order.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._events: List[tuple] = []  # (event, facts) FIFO
        self._pending: set = set()  # gate ids with an undispatched proposed

    def offer(self, event: str, facts: dict) -> None:
        gate_id = str(facts.get("gate_id") or "")
        if not gate_id:
            return
        with self._lock:
            if event == GATE_EVENT_PROPOSED:
                self._pending.add(gate_id)
                self._events.append((event, dict(facts)))
            elif event == GATE_EVENT_CLOSED:
                self._events.append((event, dict(facts)))
            # Unknown events are dropped: no invented kinds.

    def drain(self) -> List[tuple]:
        """FIFO drain for the serial tick; proposed slots leave
        ``pending`` so a later closed event retracts instead of cancel."""
        with self._lock:
            events, self._events = self._events, []
            for event, facts in events:
                if event == GATE_EVENT_PROPOSED:
                    self._pending.discard(str(facts.get("gate_id") or ""))
            return events


class WebPushService:
    """One object per process; safe to call from any thread the
    coordinator and store are called from serially (the watcher poll)."""

    def __init__(
        self,
        state_dir: Path,
        transport: Optional[Callable] = None,
        clock: Optional[Callable[[], float]] = None,
        audit_log: Optional[AuditLog] = None,
        _environ: Optional[Dict[str, str]] = None,
        coalesce_window_s: float = 2.0,
        cachewarn_ttl_s: float = 300.0,
        cachewarn_warn_before_s: float = 60.0,
        cachewarn_global_enabled: bool = True,
    ):
        self._clock = clock or time.time
        self._audit = audit_log
        environ = os.environ if _environ is None else _environ
        try:
            self._keys: Optional[VapidKeys] = load_or_create_keys(
                Path(state_dir), environ=environ
            )
        except OSError as exc:
            # A state dir we cannot write must not take the brain down:
            # push stays off (routes still answer) and the reason is logged.
            logger.error("web push disabled: cannot create VAPID keys: %s", exc)
            self._keys = None
        self._store = SubscriptionStore(Path(state_dir), clock=self._clock)
        self._sender = (
            PushSender(self._keys, transport=transport, clock=self._clock)
            if self._keys is not None
            else None
        )
        self._cache_engine = CacheWarnEngine(
            ttl_s=cachewarn_ttl_s, warn_before_s=cachewarn_warn_before_s
        )
        self._cachewarn_global_enabled = bool(cachewarn_global_enabled)
        self._snooze = SnoozeStore(
            Path(state_dir), clock=lambda: int(self._clock() * 1000)
        )
        self._cache_watch = CacheWatchStore(
            Path(state_dir), clock=lambda: int(self._clock() * 1000)
        )
        self._coordinator = NotificationCoordinator(
            window_s=coalesce_window_s,
            clock=self._clock,
            sink=self._dispatch,
        )
        self._gate_feed = _GateFeed()
        # PN-11b S2: the hosts of relayed panes, recorded at intake and
        # stamped onto the payload at THIS facade's delivery seam. Only
        # herd-slot payloads of relayed panes are ever touched.
        self._relay_hosts_lock = threading.Lock()
        self._relay_hosts: Dict[str, str] = {}
        if self._store.corrupt:
            logger.error(
                "push subscriptions are corrupt; refusing sends until repaired"
            )

    # -- identity -----------------------------------------------------------

    @property
    def enabled(self) -> bool:
        """False ⇒ soft-off: the server runs, nothing sends (doc 08)."""
        return self._keys is not None

    def public_key(self) -> Optional[str]:
        """The base64url ``applicationServerKey`` for the PWA, or None."""
        return self._keys.public_b64url if self._keys is not None else None

    # -- subscriptions ------------------------------------------------------

    def subscribe(self, body: dict, device: Optional[str] = None) -> dict:
        """Validates and persists one browser ``PushSubscription``."""
        endpoint = str(body.get("endpoint") or "").strip()
        keys = body.get("keys") or {}
        p256dh = str(keys.get("p256dh") or "").strip()
        auth = str(keys.get("auth") or "").strip()
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("subscription needs an http(s) endpoint")
        if not p256dh or not auth:
            raise ValueError("subscription needs keys.p256dh and keys.auth")
        record = self._store.add(
            endpoint,
            p256dh,
            auth,
            device=device or "",
            user_agent=str(body.get("user_agent") or "")[:160],
            replaces=body.get("replaces"),
        )
        self._audit_record(
            "push.subscribe",
            record.endpoint,
            record.device,
            {"replaces": body.get("replaces")} if body.get("replaces") else {},
        )
        return {
            "endpoint": record.endpoint,
            "device": record.device,
            "created_at": record.created_at,
        }

    def unsubscribe(self, endpoint: str, device: Optional[str] = None) -> bool:
        removed = self._store.remove(str(endpoint))
        if removed:
            self._audit_record("push.unsubscribe", str(endpoint), device or "")
        return removed

    def revoke_device(self, device: str) -> list:
        """POST-11: prune every subscription attributed to the revoked
        ``device`` label (wired from ``PairingStore.on_revoke``).
        Returns the removed endpoints; a corrupt store answers [] and
        logs — the revocation is authority and must not fail on a push
        bookkeeping error (the rows' sends already refuse loudly while
        the store is corrupt)."""
        try:
            removed = self._store.remove_device(str(device or ""))
        except Exception as exc:  # noqa: BLE001 — StoreError: never fatal here
            logger.error(
                "push prune for revoked device %s failed: %s", device, exc
            )
            return []
        for endpoint in removed:
            self._audit_record("push.revoke_prune", endpoint, str(device or ""))
        return removed

    def subscriptions(self) -> list:
        """Endpoints, oldest first — the ``push list`` view."""
        return [record.endpoint for record in self._store.list()]

    # -- snooze / DND (P132-60b) -------------------------------------------

    def snooze_state(self) -> dict:
        """Current push snooze/DND state (auto-expires on read)."""
        until = self._snooze.muted_until_ms()
        return {
            "muted_until_ms": until,
            "muted": until is not None,
        }

    def set_snooze(
        self, until_ms: Optional[int], *, device: str = ""
    ) -> dict:
        """Persist a snooze/DND deadline; retract live herd slot on mute."""
        stored = self._snooze.set_until(until_ms)
        muted = stored is not None
        if muted:
            self._retract_herd()
        if self._audit is not None:
            self._audit.record({
                "action": "push.snooze",
                "device": device or None,
                "detail": {
                    "muted": muted,
                    "muted_until_ms": stored,
                    "outcome": "muted" if muted else "resumed",
                },
            })
        return {
            "muted_until_ms": stored,
            "muted": muted,
        }

    def _retract_herd(self) -> None:
        """Send a ``cleared`` retraction on ``HERD_TAG`` so active alerts close."""
        payload = {
            "v": 1,
            "kind": "cleared",
            "pane_id": None,
            "title": "No molestar",
            "body": "Notificaciones en pausa.",
            "tag": HERD_TAG,
        }
        self._dispatch(payload, HERD_TAG)

    # -- cache watch (P132-60b) --------------------------------------------

    def list_cache_watch(self) -> dict:
        """Current per-pane cache-watch list and global toggle."""
        return {
            "panes": self._cache_watch.list_watched(),
            "global_enabled": self._cachewarn_global_enabled,
        }

    def set_cache_watch(
        self,
        pane_id: str,
        watched: bool,
        *,
        label: str = "",
        device: str = "",
    ) -> dict:
        """Toggle per-pane cache watching, prune stale rows, and audit."""
        now_watched = self._cache_watch.set_watched(pane_id, watched, label=label)
        self._cache_watch.prune_stale()
        if self._audit is not None:
            self._audit.record({
                "action": "push.cache_watch",
                "pane_id": pane_id,
                "device": device or None,
                "detail": {
                    "watched": bool(now_watched),
                    "outcome": "watched" if now_watched else "unwatched",
                },
            })
        return {
            "pane_id": pane_id,
            "watched": bool(now_watched),
            "panes": self._cache_watch.list_watched(),
            "global_enabled": self._cachewarn_global_enabled,
        }

    # -- notifications ------------------------------------------------------

    def notify_transition(
        self,
        pane_id: str,
        agent: str,
        status: str,
        text: Optional[str] = None,
        question: Optional[str] = None,
        gate_id: Optional[str] = None,
        label: Optional[str] = None,
        host: Optional[str] = None,
    ) -> None:
        """Feeds a watcher transition into the coalescing window.

        ``host`` marks a transition that arrived through the crew relay
        (PN-11b S2): the payload is stamped with the originating peer
        name at dispatch. Local transitions never carry it, so their
        payloads stay byte-identical to base."""
        if host is not None:
            self._record_relay_host(pane_id, host)
        self._coordinator.transition(
            pane_id,
            label or agent,
            status,
            text=text,
            question=question,
            gate_id=gate_id,
        )

    def _record_relay_host(self, pane_id: str, host: str) -> None:
        """One relayed pane's host, FIFO-bounded (defence against a
        pathological churn of remote panes)."""
        with self._relay_hosts_lock:
            self._relay_hosts[str(pane_id)] = str(host)
            while len(self._relay_hosts) > RELAY_HOST_MAX_ENTRIES:
                self._relay_hosts.pop(next(iter(self._relay_hosts)))

    def _stamp_relay_host(self, payload: dict) -> dict:
        """Adds ``host`` to a relayed pane's HERD-slot payload at the
        delivery seam — additive only, and only for panes whose event
        arrived through the crew relay (S2). Every other payload kind
        (gates, tracked sends, cache warnings, test) passes untouched."""
        if payload.get("tag") != HERD_TAG:
            return payload
        pane_id = payload.get("pane_id")
        if not pane_id:
            return payload  # plural summaries carry no single host
        with self._relay_hosts_lock:
            host = self._relay_hosts.pop(str(pane_id), None)
        if host is None:
            return payload
        return {**payload, "host": host}

    def notify_handled(
        self, pane_id: str, agent: Optional[str] = None, label: Optional[str] = None
    ) -> None:
        """The pane no longer needs the operator: cancel or retract."""
        self._coordinator.handled(pane_id, label or agent)

    def notify_held_permission(
        self,
        tool_name: str,
        summary: str,
        pane_id: Optional[str] = None,
        agent: Optional[str] = None,
        expires_in_s: Optional[float] = None,
    ) -> None:
        """One advisory push per held Claude hook permission (f7e S3).

        The payload carries NO approval token and NO request id: the
        Service Worker holds no credentials, so a tap only wakes the PWA,
        which then lists and answers through its own device-gated routes.
        ``summary`` arrives already masked and bounded from the broker;
        the sender masks again on the wire as defence in depth."""
        body = f"{agent or 'claude'} · {tool_name}"
        if summary:
            body += f": {summary}"
        if expires_in_s is not None:
            body += f" ({int(expires_in_s)}s)"
        payload = {
            "v": 1,
            "kind": "hook_permission",
            "pane_id": pane_id,
            "title": "Permiso de Claude pendiente",
            "body": body,
            "tag": HELD_PERMISSION_TAG,
        }
        self._dispatch(payload, HELD_PERMISSION_TAG)

    def notify_gate_event(
        self,
        event: str,
        gate_id: str,
        tool: str,
        summary: str,
        pane_id: Optional[str] = None,
        agent: Optional[str] = None,
    ) -> None:
        """One gate lifecycle event, handed to the serial tick path (PN-10).

        Called from the approval store's observer — ANY thread. It only
        enqueues: the /ask turn that opens a gate never waits for push
        network I/O, and nothing here can fail a gate transition. The
        tick drains the feed and dispatches; a gate that closes before
        its first drain is sent and then retracted on its own slot.

        Masking happens HERE, at BUILD time: the queue never holds an
        unmasked summary. A push lands on a lock screen, so when
        masking is off — nothing can prove the text is free of secrets
        — the action text does not travel at all: the queued summary is
        empty and the push names only the tool and the agent or pane.
        The sender's wire mask stays as defence in depth.
        """
        try:
            if masking_enabled():
                bounded = mask_text(str(summary or ""))[:GATE_SUMMARY_MAX_CHARS]
            else:
                bounded = ""
            self._gate_feed.offer(
                event,
                {
                    "gate_id": str(gate_id or ""),
                    "tool": str(tool or ""),
                    "summary": bounded,
                    "pane_id": pane_id,
                    "agent": agent,
                },
            )
        except Exception:  # noqa: BLE001 — the feed must never break a gate
            logger.warning("gate push feed failed", exc_info=True)

    def _drain_gate_events(self) -> None:
        """Serial-side drain: dispatch what the request threads queued.

        The queued summary was already masked and bounded at BUILD time
        (see :meth:`notify_gate_event`); the payloads carry display
        facts only."""
        for event, facts in self._gate_feed.drain():
            try:
                if event == GATE_EVENT_PROPOSED:
                    payload = gate_proposed_payload(
                        facts["gate_id"],
                        facts["tool"],
                        facts["summary"],
                        pane_id=facts.get("pane_id"),
                        agent=facts.get("agent"),
                    )
                else:
                    payload = gate_closed_payload(facts["gate_id"])
                self._dispatch(payload, payload["tag"])
            except Exception:  # noqa: BLE001 — push is an advisory channel
                logger.warning("gate push dispatch failed", exc_info=True)

    def test_notification(self) -> dict:
        """One round-trip notification per device (``push-test``)."""
        payload = {
            "v": 1,
            "kind": "test",
            "pane_id": None,
            "title": "Web Push operativo",
            "body": "El canal de avisos de tu equipo funciona.",
            "tag": TEST_TAG,
        }
        return {"sent": self._dispatch(payload, TEST_TAG)}

    def tick(
        self,
        now: Optional[float] = None,
        panes: Optional[Iterable[PaneActivity]] = None,
    ) -> None:
        """Flushes elapsed coalescing windows; emits due cache warnings;
        dispatches the queued gate pushes (PN-10)."""
        self._drain_gate_events()
        self._coordinator.tick(now)
        if panes is None:
            return
        pane_list = list(panes)
        if self._cache_watch.list_watched():
            self._cache_watch.touch_seen(
                pane_id for pane_id, _label, _idle_s in pane_list
            )
        for pane_id, label, idle_s in pane_list:
            due = self._cache_engine.observe(pane_id, float(idle_s))
            if due is None:
                continue
            if not self._cache_watch.should_notify(
                pane_id, global_enabled=self._cachewarn_global_enabled
            ):
                continue
            tag = cache_tag(pane_id)
            payload = cache_warn_payload(label, due["idle_s"], due["expires_in_s"])
            payload["pane_id"] = pane_id  # the tap deep-links to this chat
            payload["tag"] = tag
            self._dispatch(payload, tag)

    # -- delivery -----------------------------------------------------------

    def _dispatch(self, payload: dict, topic: str) -> int:
        """Encrypts and sends to every subscription; keeps the store
        honest about who is gone. Sends nothing when soft-off, when
        snoozed (except ``kind == "cleared"`` retractions), when the
        store is corrupt, or on a store read failure — never a guess.
        A relayed pane's payload is host-stamped here, at the facade's
        own delivery seam (PN-11b S2)."""
        if payload.get("kind") != "cleared" and self._snooze.is_muted():
            return 0
        payload = self._stamp_relay_host(payload)
        if self._sender is None:
            return 0
        if self._store.corrupt:
            logger.error(
                "web push skipped: subscription store is corrupt (%s)",
                self._store.corrupt,
            )
            return 0
        try:
            subscriptions = self._store.list()
        except Exception as exc:  # noqa: BLE001 — StoreError: refuse loudly
            logger.error("web push skipped: cannot list subscriptions: %s", exc)
            return 0
        sent = 0
        witnessed: set = set()
        for record in subscriptions:
            try:
                status = self._sender.send(record, payload, topic)
            except Exception as exc:  # noqa: BLE001 — one bad row must not
                # abort the others; it ages out through the failure streak.
                logger.warning(
                    "web push to %s could not be built: %s", record.endpoint, exc
                )
                status = 0
            self._store.record_result(record.endpoint, status)
            if 200 <= status < 300:
                sent += 1
                witnessed.add(push_service_origin(record.endpoint))
        if subscriptions:
            self._store.evict_witnessed(witnessed)
        return sent

    def _audit_record(
        self, action: str, endpoint: str, device: str, detail: Optional[dict] = None
    ) -> None:
        if self._audit is None:
            return
        entry: dict = {"action": action, "device": device or None, "detail": detail or {}}
        entry["detail"] = {**entry["detail"], "endpoint": endpoint}
        self._audit.record(entry)
