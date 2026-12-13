"""PN-10: one gate push per opening, retracted when it stops being actionable.

The approval store's observer hands gate lifecycle events to the push
service's serial feed; the watcher poll's tick dispatches them. These
tests pin S1-S5 of odd/roadmaps/parity-next/briefs/PN-10.md: exactly one
push per opening (none on reprompt or patch), retraction on every
terminal path (including hands-off expiry), nothing sent when push is
off, no credentials in the payload, and approval routes identical with
or without a push service attached.
"""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.approval import (
    APPROVED,
    DECISION_APPROVE,
    DECISION_REJECT,
    DECISION_REPROMPT,
    EXPIRED,
    GATE_EVENT_PROPOSED,
    PROPOSED,
    SUPERSEDED,
    ApprovalGateStore,
)
from herdr_brain.config import Settings
from herdr_brain.webpush import WebPushService
from herdr_brain.webpush.coordinator import gate_tag
from herdr_brain.webpush.service import GATE_SUMMARY_MAX_CHARS
from tests.test_approval import FakeClock
from tests.test_server import FakeLLM, FakeTTS, make_replay_tools


class FakeTransport:
    def __init__(self, status=201, fail=False, sleep_s=0.0):
        self.requests = []
        self.status = status
        self.fail = fail
        self.sleep_s = sleep_s

    def __call__(self, request):
        self.requests.append(request)
        if self.sleep_s:
            time.sleep(self.sleep_s)
        if self.fail:
            raise OSError("push service unreachable")
        return type("Resp", (), {"status": self.status})()


@pytest.fixture()
def keys_env(monkeypatch):
    from herdr_brain.webpush import crypto

    _private, public = crypto.generate_keypair()
    monkeypatch.setenv("HERDR_BRAIN_VAPID_PUBLIC", crypto.b64url_encode(public))
    monkeypatch.setenv(
        "HERDR_BRAIN_VAPID_PRIVATE", crypto.b64url_encode(_private.to_bytes(32, "big"))
    )
    monkeypatch.setenv("HERDR_BRAIN_VAPID_SUBJECT", "mailto:ops@example.net")


@pytest.fixture()
def clock():
    return {"now": 5_000_000.0}


@pytest.fixture
def audio_dir(tmp_path):
    return tmp_path / "audio"


def _service(tmp_path, transport, clock):
    import os

    return WebPushService(
        state_dir=tmp_path,
        transport=transport,
        clock=lambda: clock["now"],
        _environ=dict(os.environ),
        coalesce_window_s=0.0,
    )


def _subscribe(service, endpoint="https://push.example/gate/1"):
    """One subscription; returns (receiver_priv, auth_secret) to decrypt."""
    from herdr_brain.webpush import crypto

    receiver_priv, receiver_pub = crypto.generate_keypair()
    auth_secret = b"G" * 16
    service.subscribe(
        {
            "endpoint": endpoint,
            "keys": {
                "p256dh": crypto.b64url_encode(receiver_pub),
                "auth": crypto.b64url_encode(auth_secret),
            },
        }
    )
    return receiver_priv, auth_secret


def _decrypt(request, receiver_priv, auth_secret) -> dict:
    from herdr_brain.webpush import crypto

    body = request["body"]
    delivery_public = body[21:86]
    assert body[20] == 65  # idlen: the uncompressed point length
    salt, sealed = body[:16], body[86:]
    ikm = crypto.hkdf_sha256(
        crypto.ecdh_p256(receiver_priv, delivery_public),
        auth_secret,
        b"WebPush: info\x00"
        + crypto.public_from_private(receiver_priv)
        + delivery_public,
        32,
    )
    cek = crypto.hkdf_sha256(ikm, salt, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = crypto.hkdf_sha256(ikm, salt, b"Content-Encoding: nonce\x00", 12)
    content = crypto.aes128gcm_decrypt(cek, nonce, sealed)
    return json.loads(content[: content.rfind(b"\x02")])


def _wire(store: ApprovalGateStore, service: WebPushService) -> None:
    """The same handoff create_app wires: store events → the serial feed."""
    store.set_observer(
        lambda gate, event: service.notify_gate_event(
            event,
            gate_id=gate.gate_id,
            tool=gate.tool,
            summary=gate.action.text or gate.action.task or "",
            pane_id=gate.action.pane_id,
            agent=gate.action.agent or gate.action.agent_kind,
        )
    )


def _gate_app(settings, audio_dir, monkeypatch, service, tools_cls=None):
    """create_app wired like the approval tests, plus the push service."""
    cfg = Settings(**{**settings.__dict__, "audio_dir": str(audio_dir)})
    tools_cls = tools_cls or make_replay_tools()
    monkeypatch.setattr(server_module, "BrainTools", tools_cls)
    app = server_module.create_app(
        settings=cfg,
        llm_factory=lambda _cfg, _tools: FakeLLM(),
        tts_renderer=FakeTTS(),
        push_service=service,
    )
    app.state.test_tools_cls = tools_cls
    return app


def _propose(app, text="corre los tests"):
    return app.state.approval_store.propose(
        "s1", text=text, timeout_ms=300000, pane_id="w7:p4", agent="opencode"
    )


def _audit_lines(path):
    import os
    import re

    if not os.path.exists(path):
        return []
    lines = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            entry.pop("ts", None)  # wall-clock stamp is the one volatile field
            # Gate ids are per-flow uuids: normalize to compare shapes.
            lines.append(re.sub(r"\b[0-9a-f]{12}\b", "<gate-id>", json.dumps(entry)))
    return lines


class TestOnePushPerOpening:
    """S1: exactly one push per opening; none on reprompt or patch."""

    def test_proposed_gate_enqueues_one_push_dispatched_by_the_tick(
        self, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)

        gate = store.propose("s1", "corre los tests", pane_id="w7:p4", agent="opencode")
        # Enqueued on the transition thread, never dispatched there.
        assert transport.requests == []
        service.tick()  # the serial watcher path drains
        assert len(transport.requests) == 1
        request = transport.requests[0]
        assert request["headers"]["Topic"] == gate_tag(gate.gate_id)
        payload = _decrypt(request, receiver_priv, auth_secret)
        assert payload["kind"] == "gate"
        assert payload["gate_id"] == gate.gate_id
        assert payload["tool"] == "send_to_session"
        assert payload["pane_id"] == "w7:p4"
        assert [a["action"] for a in payload["actions"]] == ["approve", "reject"]
        assert [a["gate"] for a in payload["actions"]] == [gate.gate_id, gate.gate_id]
        service.tick()  # the same gate never re-sends
        assert len(transport.requests) == 1

    def test_reprompt_sends_no_new_push(self, tmp_path, clock, keys_env):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        gate = store.propose("s1", "hola")
        service.tick()
        store.resolve(gate.gate_id, DECISION_REPROMPT)
        service.tick()
        assert len(transport.requests) == 1

    def test_patch_sends_no_new_push(self, tmp_path, clock, keys_env):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        gate = store.propose("s1", "texto original")
        service.tick()
        store.patch(gate.gate_id, "texto editado")
        service.tick()
        assert len(transport.requests) == 1

    def test_superseding_gate_gets_its_own_single_push(self, tmp_path, clock, keys_env):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        first = store.propose("s1", "primero")
        service.tick()
        second = store.propose("s1", "segundo")
        service.tick()
        # proposed(first), closed(first) — its slot retracts — then
        # proposed(second): exactly ONE push for the superseding gate.
        assert len(transport.requests) == 3
        assert transport.requests[0]["headers"]["Topic"] == gate_tag(first.gate_id)
        assert transport.requests[1]["headers"]["Topic"] == gate_tag(first.gate_id)
        assert transport.requests[2]["headers"]["Topic"] == gate_tag(second.gate_id)

    def test_the_transition_thread_never_waits_for_push_network(
        self, tmp_path, clock, keys_env
    ):
        transport = FakeTransport(sleep_s=2.0)
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        started = time.monotonic()
        store.propose("s1", "hola")
        elapsed = time.monotonic() - started
        assert elapsed < 0.5, "the gate transition must not wait on push I/O"
        service.tick()  # the serial path takes the network hit
        assert len(transport.requests) == 1


class TestNothingSentWhenOff:
    """S1: with push off, nothing is sent and nothing fails."""

    def test_soft_off_sends_nothing_and_fails_nothing(
        self, tmp_path, clock, monkeypatch
    ):
        from herdr_brain.webpush import vapid

        def refuse(*args, **kwargs):
            raise OSError("read-only file system")

        monkeypatch.setattr(vapid, "_create_key_file", refuse)
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        assert service.enabled is False
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        gate = store.propose("s1", "hola")
        service.tick()
        assert gate.state == PROPOSED
        assert transport.requests == []

    def test_corrupt_store_sends_nothing_and_fails_nothing(
        self, tmp_path, clock, keys_env
    ):
        (tmp_path / "push-subscriptions.json").write_bytes(b"{{{{")
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        gate = store.propose("s1", "hola")
        service.tick()
        assert gate.state == PROPOSED
        assert transport.requests == []

    def test_no_subscriptions_sends_nothing(self, tmp_path, clock, keys_env):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        store.propose("s1", "hola")
        service.tick()
        assert transport.requests == []


class TestRetraction:
    """S2: every terminal path closes the gate's notification."""

    def test_approve_route_retracts_the_gate_push(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        app = _gate_app(settings, audio_dir, monkeypatch, service)
        gate = _propose(app)
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 1
        resp = TestClient(app).post(f"/approval/{gate.gate_id}/approve")
        assert resp.status_code == 200
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 2
        assert transport.requests[1]["headers"]["Topic"] == gate_tag(gate.gate_id)
        payload = _decrypt(transport.requests[1], receiver_priv, auth_secret)
        assert payload["kind"] == "cleared"
        assert payload["gate_id"] == gate.gate_id

    def test_reject_route_retracts_the_gate_push(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        app = _gate_app(settings, audio_dir, monkeypatch, service)
        gate = _propose(app)
        app.state.herd_notifier.tick()
        resp = TestClient(app).post(f"/approval/{gate.gate_id}/reject")
        assert resp.status_code == 200
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 2
        assert transport.requests[1]["headers"]["Topic"] == gate_tag(gate.gate_id)

    def test_expired_gate_is_retracted_by_the_service_tick_alone(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        cfg = Settings(**{**settings.__dict__, "audio_dir": str(audio_dir), "approval_timeout_s": 1})
        monkeypatch.setattr(server_module, "BrainTools", make_replay_tools())
        app = server_module.create_app(
            settings=cfg,
            llm_factory=lambda _c, _t: FakeLLM(),
            tts_renderer=FakeTTS(),
            push_service=service,
        )
        gate = _propose(app)
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 1
        time.sleep(1.15)  # nobody touches the gate: hands-off expiry
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 2
        assert transport.requests[1]["headers"]["Topic"] == gate_tag(gate.gate_id)
        # The tick — not a client read — is what expired it.
        assert app.state.approval_store.get(gate.gate_id).state == EXPIRED

    def test_new_turn_supersedes_and_retracts(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        app = _gate_app(settings, audio_dir, monkeypatch, service)
        gate = _propose(app)
        app.state.herd_notifier.tick()
        assert app.state.approval_store.begin_turn("s1", False) is None
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 2
        assert transport.requests[1]["headers"]["Topic"] == gate_tag(gate.gate_id)
        assert app.state.approval_store.get(gate.gate_id).state == SUPERSEDED

    def test_cancel_proposed_retracts(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        app = _gate_app(settings, audio_dir, monkeypatch, service)
        gate = _propose(app)
        app.state.herd_notifier.tick()
        app.state.approval_store.cancel_proposed(gate.gate_id)
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 2
        assert transport.requests[1]["headers"]["Topic"] == gate_tag(gate.gate_id)

    def test_reprompt_does_not_retract(self, tmp_path, clock, keys_env):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        gate = store.propose("s1", "hola")
        service.tick()
        store.resolve(gate.gate_id, DECISION_REPROMPT)
        service.tick()
        assert len(transport.requests) == 1
        assert store.get(gate.gate_id).state == PROPOSED

    def test_resolved_before_first_tick_is_sent_then_retracted(
        self, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        store = ApprovalGateStore(clock=FakeClock())
        _wire(store, service)
        gate = store.propose("s1", "hola")
        store.resolve(gate.gate_id, DECISION_APPROVE)
        service.tick()
        assert len(transport.requests) == 2
        assert all(request["headers"]["Topic"] == gate_tag(gate.gate_id)
                   for request in transport.requests)
        assert store.get(gate.gate_id).state == APPROVED


class TestPayloadContract:
    """S3: display facts only; masked at BUILD time, before truncated.

    A push leaves the host and lands on a lock screen, so it must be
    safe regardless of HERDR_BRAIN_SECRET_MASKING: the queued item only
    ever holds the already masked and bounded summary, and with masking
    OFF the action text does not travel at all — the body names only
    the tool and the agent or pane. The sender's wire mask stays as
    defence in depth; nothing relies on it.
    """

    def test_summary_is_masked_before_truncated(self, tmp_path, clock, keys_env, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "on")
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        secret = "sk-ant-" + "a" * 24
        summary = secret + " despliega " + "palabra " * 60
        service.notify_gate_event(
            GATE_EVENT_PROPOSED,
            gate_id="abc123def456",
            tool="send_to_session",
            summary=summary,
            pane_id="w7:p4",
            agent="opencode",
        )
        service.tick()
        assert len(transport.requests) == 1
        payload = _decrypt(transport.requests[0], receiver_priv, auth_secret)
        body = payload["body"]
        assert secret not in body
        assert "[masked]" in body
        assert len(body) < 300  # bounded: mask FIRST, cut second

    def test_the_queue_never_holds_an_unmasked_summary(self, tmp_path, clock, keys_env, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "on")
        service = _service(tmp_path, FakeTransport(), clock)
        _subscribe(service)
        secret = "sk-ant-" + "a" * 24
        service.notify_gate_event(
            GATE_EVENT_PROPOSED,
            gate_id="abc123def456",
            tool="send_to_session",
            summary=f"usar {secret} y " + "palabra " * 100,
            agent="opencode",
        )
        with service._gate_feed._lock:
            queued = [facts for _event, facts in service._gate_feed._events]
        assert queued, "the event must be queued"
        for facts in queued:
            assert secret not in facts["summary"], "nothing unmasked waits in the queue"
            assert len(facts["summary"]) <= GATE_SUMMARY_MAX_CHARS

    def test_masking_off_sends_a_generic_body_without_the_prompt(self, tmp_path, clock, keys_env, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "off")
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        prompt = f"despliega con sk-ant-{'a' * 24} y borra la base"
        service.notify_gate_event(
            GATE_EVENT_PROPOSED,
            gate_id="abc123def456",
            tool="send_to_session",
            summary=prompt,
            pane_id="w7:p4",
            agent="opencode",
        )
        with service._gate_feed._lock:
            queued = [facts for _event, facts in service._gate_feed._events]
        assert all(prompt not in facts["summary"] for facts in queued)
        service.tick()
        payload = _decrypt(transport.requests[0], receiver_priv, auth_secret)
        body = payload["body"]
        assert prompt not in body
        assert "sk-ant" not in body
        assert "despliega" not in body  # no action text at all
        # The display facts and the no-credential rule still hold.
        assert payload["gate_id"] == "abc123def456"
        assert payload["tool"] == "send_to_session"
        assert "opencode" in payload["body"]
        assert [a["action"] for a in payload["actions"]] == ["approve", "reject"]

    def test_pem_block_is_masked_in_the_body(self, tmp_path, clock, keys_env, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "on")
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END PRIVATE KEY-----"
        service.notify_gate_event(
            GATE_EVENT_PROPOSED,
            gate_id="abc123def456",
            tool="send_to_session",
            summary=f"rotar la clave {pem} y seguir",
            agent="opencode",
        )
        service.tick()
        payload = _decrypt(transport.requests[0], receiver_priv, auth_secret)
        body = payload["body"]
        assert "PRIVATE KEY" not in body
        assert "[masked:private-key]" in body

    def test_minimal_facts_without_pane_or_agent(self, tmp_path, clock, keys_env):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        service.notify_gate_event(
            GATE_EVENT_PROPOSED,
            gate_id="abc123def456",
            tool="create_session",
            summary="prepara el release",
        )
        service.tick()
        payload = _decrypt(transport.requests[0], receiver_priv, auth_secret)
        assert payload["pane_id"] is None
        assert payload["tool"] == "create_session"


class TestRoutesUnchanged:
    """S4: routes, audit lines and gate semantics are identical with or
    without a push service attached; push failures change nothing."""

    @staticmethod
    def _run_flow(settings, audio_dir, monkeypatch, service, audit_path):
        tools_cls = make_replay_tools()
        cfg = Settings(**{**settings.__dict__, "audio_dir": str(audio_dir)})
        monkeypatch.setattr(server_module, "BrainTools", tools_cls)
        app = server_module.create_app(
            settings=cfg,
            llm_factory=lambda _c, _t: FakeLLM(),
            tts_renderer=FakeTTS(),
            push_service=service,
        )
        client = TestClient(app)
        audit_before = len(_audit_lines(audit_path))  # the file is shared per flow
        gate = _propose(app, "corre los tests")
        approve = client.post(f"/approval/{gate.gate_id}/approve")
        gate2 = _propose(app, "segundo")
        reject = client.post(f"/approval/{gate2.gate_id}/reject")
        gate3 = _propose(app, "tercero")
        action = client.post(f"/approval/{gate3.gate_id}/action", content=b"approve")

        def normalize(resp):
            body = resp.json()
            if isinstance(body.get("approval"), dict):
                body["approval"].pop("expires_in_s")  # wall-clock countdown
            if "audio_url" in body:
                body["audio_url"] = "<nonce>"  # random per TTS render
            return {"status": resp.status_code, "body": body}

        return {
            "approve": normalize(approve),
            "reject": normalize(reject),
            "action": normalize(action),
            "audit": _audit_lines(audit_path)[audit_before:],
            "dispatches": len(tools_cls.created[0].dispatches)
            if tools_cls.created
            else 0,
        }

    def test_responses_and_audit_lines_identical_with_and_without_push(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        import os

        state_dir = str(settings.__dict__["state_dir"])
        audit_path = os.path.join(state_dir, "audit.log")
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        without = self._run_flow(settings, audio_dir, monkeypatch, None, audit_path)
        with_push = self._run_flow(settings, audio_dir, monkeypatch, service, audit_path)
        assert without["approve"] == with_push["approve"]
        assert without["reject"] == with_push["reject"]
        assert without["action"] == with_push["action"]
        assert without["audit"] == with_push["audit"]
        assert without["dispatches"] == with_push["dispatches"] == 2

    def test_push_failure_leaves_gate_state_and_responses_untouched(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport(fail=True)
        service = _service(tmp_path, transport, clock)
        _subscribe(service)
        app = _gate_app(settings, audio_dir, monkeypatch, service)
        gate = _propose(app)
        app.state.herd_notifier.tick()  # the dispatch attempt fails, swallowed
        assert len(transport.requests) == 1  # attempted, failed, nothing raised
        resp = TestClient(app).post(f"/approval/{gate.gate_id}/approve")
        assert resp.status_code == 200
        assert app.state.approval_store.get(gate.gate_id).state == APPROVED
        app.state.herd_notifier.tick()  # must never raise
        assert len(transport.requests) == 2  # the retraction attempt, also swallowed

    def test_create_app_wires_store_observer_and_serial_tick(
        self, settings, audio_dir, monkeypatch, tmp_path, clock, keys_env
    ):
        transport = FakeTransport()
        service = _service(tmp_path, transport, clock)
        receiver_priv, auth_secret = _subscribe(service)
        app = _gate_app(settings, audio_dir, monkeypatch, service)
        gate = _propose(app, "despliega a produccion")
        assert transport.requests == []  # the wiring queues, never dispatches
        app.state.herd_notifier.tick()
        assert len(transport.requests) == 1
        payload = _decrypt(transport.requests[0], receiver_priv, auth_secret)
        # The REAL closure derives the card facts (approval_payload).
        assert payload["gate_id"] == gate.gate_id
        assert payload["tool"] == "send_to_session"
        assert payload["body"].startswith("opencode")
        assert "despliega a produccion" in payload["body"]
