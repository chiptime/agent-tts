"""PN-11b: crew peer→lead event relay (S1-S3, S5) with ``host`` in the
lead's SSE and push, plus the explicit rotation grace window (S4).

The core promise (AC6): a pane on the OTHER machine flipping to
``blocked`` produces a host-tagged SSE event and a host-tagged push on
the lead. Everything is proven in-process: the peer's REAL ``CrewClient``
speaks to the lead's REAL ``CrewService`` dispatcher (both wire factors
travel for real); only the socket is replaced. Local payloads stay
byte-identical (S2 differential), a hanging lead never harms the peer's
watcher (S3), and solo hosts never grow the seam (S5).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.crew.roster import CrewRoster
from herdr_brain.crew.service import CrewService
from herdr_brain.crew_runtime import (
    CREW_MAX_BODY_BYTES,
    CREW_RELAY_TIMEOUT_S,
    CrewEventInbox,
    CrewEventRelay,
    CrewGateway,
    build_relay_payload,
    create_crew_app,
    validate_relay_event,
)
from herdr_brain.server import announcement_event_payload, create_app
from herdr_brain.webpush.service import WebPushService
from herdr_brain.watcher import AgentWatcher

from tests.conftest import SETTINGS_KWARGS
from tests.test_crew_integration import (
    LEAD_PEM,
    PEER_PEM,
    StubTransport,
    CrewTools,
    write_lead_roster,
)
from tests.test_crew_service import LEAD_DER, PEER_DER, SECRET, getter, headers
from tests.test_send_receipts import ScriptedMux, _agent

SECRET_MASKED_SAMPLE = "sk-abcdef0123456789abcd"  # a fake OpenAI-shaped key


# ── shared doubles ───────────────────────────────────────────────────────────


class RelayHandlerSpy:
    """A relay handler that records what the dispatcher handed it."""

    def __init__(self):
        self.calls: list = []

    def __call__(self, member, payload):
        self.calls.append((member, payload))
        return 200, {"ok": True}


def make_lead_roster_state(state: Path) -> None:
    write_lead_roster(state, peers=("host-b",))


def make_peer_roster_state(state: Path) -> None:
    roster = CrewRoster.load(state, now=lambda: 1_000.0)
    roster.join_as_peer(
        "host-b", "host-a", "https://a.example:8747", LEAD_PEM,
        "crew-secret-1", now=1.0,
    )
    roster.persist()


def make_gateway(state: Path, transports: dict) -> CrewGateway:
    return CrewGateway(
        state, secret_provider=lambda: "crew-secret-1",
        transport_factory=lambda peer, url, cert: transports[peer],
        now=lambda: 1_000.0,
    )


def relay_service(state: Path, handlers: dict) -> CrewService:
    """The lead's dispatcher with the real roster loader and handlers."""
    return CrewService(
        roster_loader=lambda: CrewRoster.load(state, now=lambda: 1_000.0),
        handlers=handlers,
        now=lambda: 1_000.0,
    )


class LeadWire:
    """The peer→lead doubled wire: the peer's REAL CrewClient speaks to
    the lead's REAL dispatcher; the peer's certificate DER and bearer
    authenticate for real. Records every request's wire facts."""

    def __init__(self, lead_state: Path, lead_handlers: dict):
        self.requests: list = []
        self._service = relay_service(lead_state, lead_handlers)

    def request(self, method, url, *, headers, json_body=None, timeout_s=None):
        from urllib.parse import urlparse

        from herdr_brain.crew.client import CrewHttpResponse

        parsed = urlparse(url)
        self.requests.append({
            "method": method,
            "url": url,
            "body": json_body,
            "headers": dict(headers),
            "timeout_s": timeout_s,
        })
        status, payload = self._service.handle(
            method, parsed.path, body=json_body,
            headers_get=getter(headers),
            peer_cert_der=PEER_DER,
        )
        return CrewHttpResponse(status, payload)


class HeaderSpyTransport:
    """Records the full outgoing wire facts (StubTransport keeps only
    the bearer), answering canned responses by path prefix."""

    def __init__(self, responses=None):
        self.responses = responses or {}
        self.requests: list = []

    def request(self, method, url, *, headers, json_body=None, timeout_s=None):
        from herdr_brain.crew.client import CrewHttpResponse

        self.requests.append({
            "method": method, "url": url, "body": json_body,
            "headers": dict(headers),
            "bearer": headers.get("authorization", ""),
            "timeout_s": timeout_s,
        })
        for prefix, response in self.responses.items():
            if prefix in url:
                return CrewHttpResponse(*response)
        return CrewHttpResponse(404, {"detail": "not found"})


ANNOUNCEMENT = {
    "type": "transition",
    "pane_id": "p9",
    "agent": "claude",
    "status": "blocked",
    "label": "claude the pane",
    "text": "claude the pane está bloqueado: ¿Continuar?",
    "audio_url": None,
    "speech_request_id": "ann-fixed-id-1",
}


# ── S1: the relay route sits behind both wire factors ────────────────────────


class TestRelayRouteAuth:
    HANDLERS = {"event_relay": None}

    def _service(self, tmp_path, handler):
        state = tmp_path / "lead-state"
        make_lead_roster_state(state)
        return relay_service(state, {"event_relay": handler})

    def test_wrong_factors_answer_the_uniform_401(self, tmp_path):
        spy = RelayHandlerSpy()
        service = self._service(tmp_path, spy)
        wrong_factors = [
            (headers("wrong"), PEER_DER),
            ({}, PEER_DER),
            (headers(SECRET), LEAD_DER),  # the lead's cert is not enrolled
            (headers(SECRET), None),
            ({}, None),
        ]
        for h, cert in wrong_factors:
            answer = service.handle(
                "POST", "/crew/v1/events/relay", {}, {"event_id": "e"},
                getter(h), cert,
            )
            assert answer == (401, {"detail": "unauthorized"})
        assert spy.calls == []  # nothing was emitted

    def test_mismatched_protocol_version_refused_before_anything(
        self, tmp_path,
    ):
        spy = RelayHandlerSpy()
        service = self._service(tmp_path, spy)
        h = headers(SECRET)
        h["x-crew-protocol-version"] = "99"
        answer = service.handle(
            "POST", "/crew/v1/events/relay", {}, {"event_id": "e"},
            getter(h), PEER_DER,
        )
        assert answer[0] == 400
        assert answer[1]["error"] == "crew_protocol_mismatch"
        assert spy.calls == []

    def test_the_route_dispatches_member_and_payload(self, tmp_path):
        spy = RelayHandlerSpy()
        service = self._service(tmp_path, spy)
        body = dict(build_relay_payload(ANNOUNCEMENT))
        status, payload = service.handle(
            "POST", "/crew/v1/events/relay", {}, body,
            getter(headers(SECRET)), PEER_DER,
        )
        assert (status, payload) == (200, {"ok": True})
        # identity comes from the WIRE (the pinned cert), never the body
        assert spy.calls == [("host-b", body)]


# ── S1: strict validation, size bound, stable-id dedupe ──────────────────────


class TestRelayValidation:
    def test_happy_payload_has_no_problems(self):
        assert validate_relay_event(build_relay_payload(ANNOUNCEMENT)) is None

    @pytest.mark.parametrize("mutate,fragment", [
        (lambda p: p.update({"extra": 1}), "unknown"),
        (lambda p: p.pop("event_id"), "event_id"),
        (lambda p: p.pop("pane_id"), "pane_id"),
        (lambda p: p.pop("label"), "label"),
        (lambda p: p.update({"event_id": ""}), "event_id"),
        (lambda p: p.update({"pane_id": 7}), "pane_id"),
        (lambda p: p.update({"status": "idle"}), "status"),
        (lambda p: p.update({"label": "x" * 500}), "label"),
        (lambda p: p.update({"text": "x" * 5000}), "text"),
        (lambda p: p.update({"question": 3}), "question"),
    ])
    def test_mutations_are_refused_with_a_reason(self, mutate, fragment):
        payload = build_relay_payload(ANNOUNCEMENT)
        mutate(payload)
        problem = validate_relay_event(payload)
        assert problem is not None
        assert fragment in problem

    def test_question_may_be_absent_or_none(self):
        payload = build_relay_payload(ANNOUNCEMENT)
        payload.pop("question", None)
        assert validate_relay_event(payload) is None
        payload["question"] = None
        assert validate_relay_event(payload) is None

    def test_non_dict_is_refused(self):
        assert validate_relay_event(["nope"]) is not None

    def test_oversized_raw_body_is_413_and_never_dispatched(self):
        seen: list = []

        def handler(member, payload):
            seen.append(payload)
            return 200, {"ok": True}

        app = create_crew_app(
            {"event_relay": handler},
            lambda: CrewRoster.load("/nonexistent-crew-state"),
        )
        client = TestClient(app)
        big = {"event_id": "e", "pane_id": "p", "agent": "a", "status": "done",
               "label": "l", "text": "x" * (CREW_MAX_BODY_BYTES + 10)}
        resp = client.post(
            "/crew/v1/events/relay", json=big,
            headers={**headers(SECRET), "x-crew-protocol-version": "1"},
        )
        assert resp.status_code == 413
        assert seen == []
        # a normal body still passes the ceiling
        ok = client.post(
            "/crew/v1/events/relay", json=build_relay_payload(ANNOUNCEMENT),
            headers={**headers(SECRET), "x-crew-protocol-version": "1"},
        )
        assert ok.status_code in (200, 401)  # 401: the loader fails closed here

    def test_body_cannot_spoof_the_host_field(self, tmp_path):
        """``host`` is never client-supplied: the strict validator refuses
        a body that even carries the key."""
        assert validate_relay_event(
            {**build_relay_payload(ANNOUNCEMENT), "host": "ghost"}
        ) is not None


class TestLeadInbox:
    def _inbox(self, max_seen=2048):
        published: list = []
        transitions: list = []

        def publish(announcement):
            published.append(announcement)

        def transition(**facts):
            transitions.append(facts)

        inbox = CrewEventInbox(publish, transition, max_seen=max_seen)
        return inbox, published, transitions

    def test_accept_publishes_host_tagged_additive_event(self):
        inbox, published, transitions = self._inbox()
        status, body = inbox.accept(
            "host-b", build_relay_payload(ANNOUNCEMENT, question="¿Continuar?")
        )
        assert (status, body) == (200, {"ok": True})
        assert len(published) == 1
        event = published[0]
        # the lead's announcement: peer's local pane id QUALIFIED, host added
        assert event["pane_id"] == "host-b:p9"
        assert event["host"] == "host-b"
        assert event["status"] == "blocked"
        assert event["audio_url"] is None
        # the peer's speech id does not leak onto the lead's stream
        assert "speech_request_id" not in event
        assert transitions == [{
            "pane_id": "host-b:p9", "label": event["label"],
            "status": "blocked", "text": event["text"],
            "question": "¿Continuar?", "host": "host-b",
        }]

    def test_retry_of_the_same_event_id_never_duplicates(self):
        inbox, published, _ = self._inbox()
        payload = build_relay_payload(ANNOUNCEMENT)
        assert inbox.accept("host-b", payload)[0] == 200
        status, body = inbox.accept("host-b", dict(payload))
        assert (status, body) == (200, {"ok": True, "duplicate": True})
        assert len(published) == 1  # nothing was re-emitted

    def test_seen_ids_are_bounded_and_the_oldest_is_forgotten(self):
        inbox, published, _ = self._inbox(max_seen=2)
        for n in range(3):
            payload = build_relay_payload(ANNOUNCEMENT)
            payload["event_id"] = f"ann-{n}"
            inbox.accept("host-b", payload)
        assert len(published) == 3
        payload = build_relay_payload(ANNOUNCEMENT)
        payload["event_id"] = "ann-0"  # evicted: accepted as new again
        inbox.accept("host-b", payload)
        assert len(published) == 4

    def test_peer_text_is_masked_before_it_is_sent(self):
        inbox, published, transitions = self._inbox()
        payload = build_relay_payload(ANNOUNCEMENT)
        payload["text"] = f"token {SECRET_MASKED_SAMPLE} in the middle"
        payload["question"] = f"key {SECRET_MASKED_SAMPLE}?"
        payload["label"] = f"agent {SECRET_MASKED_SAMPLE}"
        inbox.accept("host-b", payload)
        event = published[0]
        assert SECRET_MASKED_SAMPLE not in event["text"]
        assert "[masked]" in event["text"]
        assert SECRET_MASKED_SAMPLE not in transitions[0]["question"]
        assert SECRET_MASKED_SAMPLE not in event["label"]

    def test_invalid_payload_answers_400_and_emits_nothing(self):
        inbox, published, transitions = self._inbox()
        status, body = inbox.accept("host-b", {"event_id": ""})
        assert status == 400
        assert body["detail"]
        assert published == [] and transitions == []


# ── S1/S3: the peer side ─────────────────────────────────────────────────────


class TestPeerPayload:
    def test_payload_is_strict_and_stable(self):
        payload = build_relay_payload(ANNOUNCEMENT, question="¿y ahora?")
        assert payload == {
            "event_id": "ann-fixed-id-1",
            "pane_id": "p9",
            "agent": "claude",
            "status": "blocked",
            "label": "claude the pane",
            "text": ANNOUNCEMENT["text"],
            "question": "¿y ahora?",
        }

    def test_no_question_no_key_and_ids_are_minted_when_absent(self):
        announcement = dict(ANNOUNCEMENT)
        announcement.pop("speech_request_id")
        payload = build_relay_payload(announcement)
        assert "question" not in payload
        assert payload["event_id"].startswith("relay-")
        again = build_relay_payload(dict(announcement))
        assert again["event_id"] != payload["event_id"]


class TestPeerRelay:
    def _peer_setup(self, tmp_path, transport, **relay_kwargs):
        state = tmp_path / "peer-state"
        make_peer_roster_state(state)
        gateway = make_gateway(state, {"host-a": transport})
        relay_kwargs.setdefault("clock", lambda: 1_000.0)
        relay_kwargs.setdefault("start_thread", False)
        return CrewEventRelay(gateway, **relay_kwargs), gateway

    def test_delivery_posts_bearer_protocol_header_and_short_timeout(
        self, tmp_path,
    ):
        transport = HeaderSpyTransport(responses={
            "/crew/v1/events/relay": (200, {"ok": True}),
        })
        relay, _ = self._peer_setup(tmp_path, transport)
        relay.offer(ANNOUNCEMENT, question="¿Continuar?")
        assert relay.pending() == 1
        assert relay.deliver_once() is True
        assert relay.pending() == 0
        (record,) = transport.requests
        assert record["method"] == "POST"
        assert "/crew/v1/events/relay" in record["url"]
        assert record["bearer"] == "Bearer crew-secret-1"
        assert record["headers"]["x-crew-protocol-version"] == "1"
        assert record["timeout_s"] == CREW_RELAY_TIMEOUT_S
        assert record["body"]["event_id"] == "ann-fixed-id-1"

    def test_unreachable_lead_backs_off_bounded_then_drops_once(
        self, tmp_path, caplog,
    ):
        transport = StubTransport(fail_all=True)
        ticks = [1_000.0]
        state = tmp_path / "peer-state"
        make_peer_roster_state(state)
        gateway = make_gateway(state, {"host-a": transport})
        relay = CrewEventRelay(
            gateway, clock=lambda: ticks[0], start_thread=False,
            backoff_base_s=2.0, max_attempts=3,
        )
        relay.offer(ANNOUNCEMENT)
        # attempt 1 fails → bounded backoff
        assert relay.deliver_once() is False
        assert len(transport.requests) == 1
        ticks[0] += 100.0  # past the backoff
        assert relay.deliver_once() is False  # attempt 2 → backoff again
        assert len(transport.requests) == 2
        ticks[0] += 100.0
        assert relay.deliver_once() is True  # attempt 3 → dropped (bounded)
        assert len(transport.requests) == 3  # bounded attempts, never a 4th
        assert relay.pending() == 0
        ticks[0] += 100.0
        assert relay.deliver_once() is False  # queue empty: no work, no wire
        assert len(transport.requests) == 3
        warnings = [r for r in caplog.records if r.levelname == "WARNING"]
        assert len(warnings) == 1  # logged once, not per attempt

    def test_old_lead_404_is_a_permanent_honest_drop(self, tmp_path):
        transport = StubTransport()  # every unknown path answers 404
        relay, gateway = self._peer_setup(tmp_path, transport)
        relay.offer(ANNOUNCEMENT)
        assert relay.deliver_once() is True
        assert relay.pending() == 0
        assert len(transport.requests) == 1  # never retried
        # a 404 is an ANSWER: the client's health stays fresh, so the
        # herd sweep through the same client is unaffected (S5)
        client = gateway.client_for("host-a")
        assert client.health.state == "fresh"

    def test_queue_is_bounded_and_drops_the_oldest(self, tmp_path):
        transport = StubTransport(responses={
            "/crew/v1/events/relay": (200, {"ok": True}),
        })
        state = tmp_path / "peer-state"
        make_peer_roster_state(state)
        gateway = make_gateway(state, {"host-a": transport})
        relay = CrewEventRelay(gateway, start_thread=False, max_pending=3)
        for n in range(5):
            announcement = dict(ANNOUNCEMENT)
            announcement["speech_request_id"] = f"ann-{n}"
            relay.offer(announcement)
        assert relay.pending() == 3
        while relay.deliver_once():
            pass
        ids = [r["body"]["event_id"] for r in transport.requests]
        assert ids == ["ann-2", "ann-3", "ann-4"]  # newest kept, order kept

    def test_a_host_that_is_not_a_peer_never_relays(self, tmp_path):
        transport = StubTransport(responses={
            "/crew/v1/events/relay": (200, {"ok": True}),
        })
        state = tmp_path / "lead-state"
        make_lead_roster_state(state)  # THIS host is the lead
        gateway = make_gateway(state, {"host-b": transport})
        relay = CrewEventRelay(gateway, start_thread=False)
        relay.offer(ANNOUNCEMENT)
        assert relay.deliver_once() is True  # consumed…
        assert transport.requests == []  # …dropped, nothing sent

    def test_hanging_lead_never_delays_the_watcher(self, tmp_path):
        delays: list = []

        class HangingLead:
            def request(self, method, url, *, headers, json_body=None,
                        timeout_s=None):
                delays.append(timeout_s)
                time.sleep(0.3)  # far past a polite answer
                raise TimeoutError("lead hung")

        state = tmp_path / "peer-state"
        make_peer_roster_state(state)
        gateway = make_gateway(state, {"host-a": HangingLead()})
        relay = CrewEventRelay(
            gateway, start_thread=False, max_attempts=1,
            clock=lambda: 1_000.0,
        )
        mux = ScriptedMux(
            [_agent(pane_id="p9", status="working")],
            ["> prompt"],
            statuses=["working"],
        )
        watcher = AgentWatcher(
            Settings(**{
                **SETTINGS_KWARGS,
                "state_dir": str(tmp_path / "w-state"),
                "audio_dir": str(tmp_path / "audio"),
            }),
            herdr=mux,
        )
        watcher.attach_relay(relay)

        watcher.poll_once()  # baseline
        mux._statuses = ["blocked"]
        start = time.monotonic()
        produced = watcher.poll_once()  # announces + offers the relay
        poll_elapsed = time.monotonic() - start
        assert [a["status"] for a in produced] == ["blocked"]
        assert poll_elapsed < 0.25  # the watcher never waited on the lead

        start = time.monotonic()
        relay.deliver_once()  # the send pays the short ceiling alone
        deliver_elapsed = time.monotonic() - start
        assert deliver_elapsed < 0.6
        assert delays and max(delays) <= CREW_RELAY_TIMEOUT_S


# ── the watcher seam ─────────────────────────────────────────────────────────


class TestWatcherRelaySeam:
    def _watcher(self, tmp_path, statuses):
        mux = ScriptedMux(
            [_agent(pane_id="p9", status="working")],
            ["> the question?"],
            statuses=list(statuses),
        )
        watcher = AgentWatcher(
            Settings(**{
                **SETTINGS_KWARGS,
                "state_dir": str(tmp_path / "w-state"),
                "audio_dir": str(tmp_path / "audio"),
            }),
            herdr=mux,
        )
        return watcher, mux

    def test_each_announced_transition_is_offered_to_the_relay(
        self, tmp_path,
    ):
        watcher, mux = self._watcher(tmp_path, ["working"])
        offered: list = []

        class RelayFake:
            def offer(self, announcement, question=None):
                offered.append((announcement, question))

        watcher.attach_relay(RelayFake())
        watcher.poll_once()  # baseline
        assert offered == []
        mux._statuses = ["blocked"]
        produced = watcher.poll_once()
        assert len(produced) == 1
        (announcement, question), = offered
        assert announcement is produced[0]
        assert question  # the blocking question travels for the push body

    def test_a_broken_relay_never_breaks_the_poll(self, tmp_path):
        watcher, mux = self._watcher(tmp_path, ["working"])

        class BrokenRelay:
            def offer(self, announcement, question=None):
                raise RuntimeError("relay exploded")

        watcher.attach_relay(BrokenRelay())
        watcher.poll_once()
        mux._statuses = ["blocked"]
        produced = watcher.poll_once()
        assert [a["status"] for a in produced] == ["blocked"]

    def test_without_a_relay_everything_is_exactly_as_before(
        self, tmp_path,
    ):
        watcher, mux = self._watcher(tmp_path, ["working"])
        watcher.poll_once()
        mux._statuses = ["blocked"]
        assert [a["status"] for a in watcher.poll_once()] == ["blocked"]


# ── S1+S2 acceptance: two brains, one loopback wire ──────────────────────────


class FakeSender:
    """Captures the payload at the delivery seam (post host-stamp)."""

    def __init__(self):
        self.sent: list = []

    def send(self, record, payload, topic):
        self.sent.append((payload, topic))
        return 200


class TestTwoBrainsEndToEnd:
    def _lead_app(self, tmp_path, lead_mux):
        lead_state = tmp_path / "lead-state"
        make_lead_roster_state(lead_state)
        lead_peer_transport = StubTransport()  # counts ANY lead→peer call
        lead_gateway = make_gateway(lead_state, {"host-b": lead_peer_transport})
        lead_watcher = AgentWatcher(
            Settings(**{
                **SETTINGS_KWARGS,
                "state_dir": str(tmp_path / "lead-w"),
                "audio_dir": str(tmp_path / "audio"),
            }),
            herdr=lead_mux,
        )
        push = WebPushService(lead_state / "push")
        sender = FakeSender()
        push._sender = sender
        push.subscribe({
            "endpoint": "https://push.example/endpoint-1",
            "keys": {"p256dh": "k" * 20, "auth": "a" * 20},
        })
        monkey_settings = Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(lead_state),
            "audio_dir": str(tmp_path / "audio"),
        })
        monkey_settings  # (state_dir is the lead's own; tools double below)
        app = create_app(
            settings=monkey_settings,
            crew=lead_gateway,
            watcher=lead_watcher,
            push_service=push,
        )
        # Production wires the notifier at watcher construction; an
        # injected test watcher keeps its constructor stance, so the
        # local-poll→push path is attached here explicitly.
        lead_watcher._notifier = app.state.herd_notifier
        return app, lead_watcher, push, sender, lead_peer_transport, lead_state

    def test_peer_blocked_reaches_lead_sse_and_push_with_host(
        self, tmp_path, monkeypatch,
    ):
        tools = CrewTools()
        monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
        lead_mux = ScriptedMux(
            [_agent(pane_id="w1:p1", status="working")],
            ["> local"],
            statuses=["working"],
        )
        app, lead_watcher, push, sender, lead_peer_transport, lead_state = (
            self._lead_app(tmp_path, lead_mux)
        )
        lead_handlers = app.state.crew_handlers
        assert "event_relay" in lead_handlers
        sub_id, events = lead_watcher.hub.subscribe()

        # the PEER brain: its gateway's host-a transport is the lead wire
        wire = LeadWire(lead_state, lead_handlers)
        peer_state = tmp_path / "peer-state"
        make_peer_roster_state(peer_state)
        peer_gateway = CrewGateway(
            peer_state, secret_provider=lambda: "crew-secret-1",
            transport_factory=lambda peer, url, cert: wire,
            now=lambda: 1_000.0,
        )
        relay = CrewEventRelay(peer_gateway, start_thread=False)
        peer_mux = ScriptedMux(
            [_agent(pane_id="p9", status="working")],
            ["> ¿Continuar?"],
            statuses=["working"],
        )
        peer_watcher = AgentWatcher(
            Settings(**{
                **SETTINGS_KWARGS,
                "state_dir": str(tmp_path / "peer-w"),
                "audio_dir": str(tmp_path / "audio"),
            }),
            herdr=peer_mux,
        )
        peer_watcher.attach_relay(relay)

        # 1. peer baseline, then the pane flips to blocked
        peer_watcher.poll_once()
        peer_mux._statuses = ["blocked"]
        produced = peer_watcher.poll_once()
        assert [a["status"] for a in produced] == ["blocked"]
        assert relay.deliver_once() is True

        # 2. the lead's SSE stream carries the host-tagged event
        event = events.get(timeout=5)
        assert event["host"] == "host-b"
        assert event["pane_id"] == "host-b:p9"
        assert event["status"] == "blocked"
        assert event["audio_url"] is None
        # the serialized SSE payload is exactly this dict (verbatim seam)
        assert announcement_event_payload(event) == event

        # 3. the lead's push carries host too, with no credential
        push.tick(now=time.time() + 30)
        assert sender.sent, "the relayed transition reached the push seam"
        payload, topic = sender.sent[0]
        assert payload["kind"] == "blocked"
        assert payload["pane_id"] == "host-b:p9"
        assert payload["host"] == "host-b"
        blob = json.dumps(payload)
        assert "crew-secret" not in blob and "Bearer" not in blob

        # 4. no re-relay: the lead never called its peer back
        assert lead_peer_transport.requests == []

        # 5. the wire carried both factors and the protocol header
        (record,) = wire.requests
        assert record["headers"]["x-crew-protocol-version"] == "1"
        assert record["headers"]["authorization"] == "Bearer crew-secret-1"

    def test_local_events_stay_byte_identical_to_base(self, tmp_path, monkeypatch):
        tools = CrewTools()
        monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
        lead_mux = ScriptedMux(
            [_agent(pane_id="w1:p1", status="working")],
            ["> local question?"],
            statuses=["working"],
        )
        app, lead_watcher, push, sender, _, _ = self._lead_app(tmp_path, lead_mux)
        sub_id, events = lead_watcher.hub.subscribe()

        lead_watcher.poll_once()  # baseline
        lead_mux._statuses = ["blocked"]
        produced = lead_watcher.poll_once()
        assert len(produced) == 1
        event = events.get(timeout=5)
        # the base watcher key set, nothing added — no `host`
        assert set(event) == {
            "type", "pane_id", "agent", "status", "label", "text",
            "audio_url", "speech_request_id",
        }
        push.tick(now=time.time() + 30)
        assert sender.sent, "local transitions still push"
        payload, _ = sender.sent[0]
        # the base blocked push shape (v1) — byte-identical keys, no host
        assert set(payload) == {"v", "kind", "pane_id", "title", "body",
                                "tag", "question"}
        assert "host" not in payload

    def test_solo_and_lead_hosts_never_grow_a_relay(self, tmp_path, monkeypatch):
        tools = CrewTools()
        monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
        solo_settings = Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(tmp_path / "solo-state"),
            "audio_dir": str(tmp_path / "audio"),
        })
        solo = create_app(settings=solo_settings)
        assert getattr(solo.state, "crew_event_relay", None) is None

        lead_state = tmp_path / "lead2"
        make_lead_roster_state(lead_state)
        lead_settings = Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(lead_state),
            "audio_dir": str(tmp_path / "audio"),
        })
        lead_app = create_app(
            settings=lead_settings,
            crew=make_gateway(lead_state, {"host-b": StubTransport()}),
        )
        assert getattr(lead_app.state, "crew_event_relay", None) is None
