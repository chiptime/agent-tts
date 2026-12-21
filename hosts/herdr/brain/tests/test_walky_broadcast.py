"""Broadcast messages across active panes (P132-04): S1–S6.

Covers both solo ``WalkyService.broadcast``, crew-aware
``FederatedWalkyService.broadcast`` (with real CrewService dispatch over
an in-memory wire), and the ``POST /msg/broadcast`` HTTP surface
(manual JSON validation without 422 input echo, ``_WRITE_RULES`` gate,
and ``asyncio.to_thread`` offloading).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import access, pairing
from herdr_brain.audit import AuditLog
from herdr_brain.config import Settings
from herdr_brain.crew.client import CrewHttpResponse, CrewUnreachable
from herdr_brain.crew.roster import CrewRoster, default_self_name
from herdr_brain.crew.service import CrewService
from herdr_brain.crew.tls import ensure_host_certificate, pem_to_der
from herdr_brain.crew_runtime import CrewGateway
from herdr_brain.herdr import AgentInfo
from herdr_brain.walky import MAX_BODY_CHARS, PAIR_MAX, SENDER_MAX, WalkyService
from herdr_brain.walky.errors import WalkyRefusal
from herdr_brain.walky.federation import FederatedWalkyService
from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK
from tests.test_walky_store_cli import Clock, FakeMux, ids, pane

NOT_PAIRED = "dispositivo no emparejado"


def _make_client(state_dir: Path, msg_service) -> TestClient:
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    app = server_module.create_app(
        settings=Settings(**kwargs), msg_service=msg_service
    )
    return TestClient(app, base_url=LOOPBACK)


def _pair_device(state_dir: Path, label: str = "phone") -> str:
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


def _read_audit(state_dir: Path) -> list[dict]:
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _make_agent(pane_id: str, session_value: str, status: str = "idle", title: str = "Agent") -> AgentInfo:
    return AgentInfo(
        pane_id=pane_id,
        agent="claude",
        status=status,
        session_kind="id",
        session_value=session_value,
        cwd="/repo",
        title=title,
        focused=False,
    )


@pytest.fixture
def fleet(tmp_path):
    """Three-node crew star (alpha=lead, beta/gamma=peers) on an in-memory wire."""
    clock = Clock()
    material = {}
    for name in ("alpha", "beta", "gamma"):
        cert, _, _ = ensure_host_certificate(tmp_path / name / "crew-tls", name)
        material[name] = cert.read_text()
    rosters, dispatch, services, muxes = {}, {}, {}, {}
    faults, calls = {}, []

    class Wire:
        def __init__(self, origin, target):
            self.origin, self.target = origin, target

        def request(self, method, url, **kwargs):
            calls.append((self.origin, self.target, url, kwargs["json_body"]))
            if faults.get(self.target) == "down":
                raise CrewUnreachable(self.target, "offline")
            status, payload = dispatch[self.target].handle(
                method,
                urlsplit(url).path,
                body=kwargs["json_body"],
                headers_get=kwargs["headers"].get,
                peer_cert_der=pem_to_der(material[self.origin]),
            )
            return CrewHttpResponse(status, payload)

    for name in material:
        state = tmp_path / name
        roster = CrewRoster.load(state, now=clock)
        if name == "alpha":
            roster.init_lead(name, "test-secret")
            for other in ("beta", "gamma"):
                roster.record_peer(other, f"https://{other}", material[other])
        else:
            roster.join_as_peer(
                self_name=name,
                lead_name="alpha",
                lead_url="https://alpha",
                lead_cert_pem=material["alpha"],
                secret="test-secret",
            )
        roster.persist()
        rosters[name] = roster
        gateway = CrewGateway(
            state,
            secret_provider=lambda: "test-secret",
            transport_factory=lambda target, url, cert, origin=name: Wire(origin, target),
            now=clock,
        )
        mux = FakeMux([pane("w1:p1", f"{name}-session", status="idle")])
        service = FederatedWalkyService(
            state, mux=mux, gateway=gateway, clock=clock, id_factory=ids()
        )
        muxes[name], services[name] = mux, service
        dispatch[name] = CrewService(lambda r=roster: r, service.crew_handlers(), now=clock)
    return services, muxes, faults, calls, clock, rosters, tmp_path


class TestSoloBroadcast:
    """S1, S2, S3, S4, S5 in solo mode (no crew)."""

    def test_s1_broadcast_to_n_panes_emits_n_receipts_and_one_aggregate_audit(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([
            pane("w1:p1", "ses-1", status="idle"),
            pane("w1:p2", "ses-2", status="working"),
            pane("w1:p3", "ses-3", status="idle"),
            # No active session → must NOT be targeted (Q21: no wake).
            AgentInfo("w1:p4", "claude", "idle", "id", "", "/repo", "Empty", False),
        ])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        client = _make_client(state, svc)
        token = _pair_device(state)

        resp = client.post(
            "/msg/broadcast",
            json={"body": "deploy ready"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["target"] == "all"
        assert data["targets"] == 3
        assert data["sent"] == 3
        assert data["delivered"] == 2
        assert data["held"] == 1
        assert data["refused"] == 0
        assert len(data["receipts"]) == 3
        assert {r["address"] for r in data["receipts"]} == {
            "w1:p1#ses-1",
            "w1:p2#ses-2",
            "w1:p3#ses-3",
        }
        assert all(r["id"] for r in data["receipts"])

        audit = _read_audit(state)
        send_lines = [line for line in audit if line["action"] == "msg.send"]
        bcast_lines = [line for line in audit if line["action"] == "msg.broadcast"]
        assert len(send_lines) == 3
        assert len(bcast_lines) == 1
        bcast = bcast_lines[0]
        assert bcast["device"] == "phone"
        assert bcast["detail"]["target"] == "all"
        assert bcast["detail"]["targets"] == 3
        assert bcast["detail"]["sent"] == 3
        assert bcast["detail"]["delivered"] == 2
        assert bcast["detail"]["held"] == 1
        assert bcast["detail"]["refused"] == 0
        assert bcast["detail"]["chars"] == len("deploy ready")

    def test_s1_audit_content_none_keeps_counts_and_scope_only(self, tmp_path):
        state = tmp_path / "state"
        audit_log = AuditLog(state / "audit.log", content="none")
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = WalkyService(state, mux=mux, clock=Clock(), audit=audit_log, id_factory=ids())

        secret_body = "nota confidencial sk-" + "Z" * 48
        result = svc.broadcast("phone", secret_body)
        assert result["targets"] == 1

        audit = _read_audit(state)
        bcast = next(line for line in audit if line["action"] == "msg.broadcast")
        raw = json.dumps(bcast)
        assert "Z" * 48 not in raw
        assert "nota confidencial" not in raw
        assert bcast["detail"]["target"] == "all"
        assert bcast["detail"]["targets"] == 1
        assert bcast["detail"]["chars"] == len(secret_body)

    def test_s2_unknown_host_target_refuses_without_sending_or_leaking_in_audit(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        client = _make_client(state, svc)
        token = _pair_device(state)

        secret_target = "ghp_" + "S" * 36
        resp = client.post(
            "/msg/broadcast",
            json={"body": "hello", "target": secret_target},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 422
        assert secret_target not in resp.text
        assert mux.typed == []
        assert _read_audit(state) == []

    def test_s5_solo_target_matching_default_self_name_targets_local_panes(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([
            pane("w1:p1", "ses-1", status="idle"),
            pane("w1:p2", "ses-2", status="idle"),
        ])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        client = _make_client(state, svc)
        token = _pair_device(state)
        local_name = default_self_name()

        resp = client.post(
            "/msg/broadcast",
            json={"body": "local self", "target": f"  {local_name.upper()}  "},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["target"] == local_name
        assert data["targets"] == 2
        assert data["sent"] == 2
        assert data["delivered"] == 2
        assert len(data["receipts"]) == 2

        audit = _read_audit(state)
        assert len([line for line in audit if line["action"] == "msg.send"]) == 2
        bcast = [line for line in audit if line["action"] == "msg.broadcast"]
        assert len(bcast) == 1
        assert bcast[0]["detail"]["target"] == local_name

    def test_s5_solo_target_none_targets_local_panes_as_all(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())

        result = svc.broadcast("phone", "omitted target", target=None)
        assert result["target"] == "all"
        assert result["targets"] == 1
        assert result["sent"] == 1

    def test_s5_federated_solo_roster_accepts_exposed_self_name(self, tmp_path):
        state = tmp_path / "state"
        clock = Clock()
        roster = CrewRoster.load(state, now=clock)
        assert not roster.has_crew
        local_name = default_self_name()

        gateway = CrewGateway(
            state,
            secret_provider=lambda: "test-secret",
            transport_factory=lambda *args, **kwargs: None,
            now=clock,
        )
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = FederatedWalkyService(
            state, mux=mux, gateway=gateway, clock=clock, id_factory=ids()
        )

        # Exposed local host label targets local panes in solo federated mode.
        result = svc.broadcast("phone", "hello self", target=local_name)
        assert result["target"] == local_name
        assert result["targets"] == 1
        assert result["sent"] == 1
        assert len(mux.typed) == 1

        # Unknown host still refuses with zero extra sends and no audit leak.
        secret_host = "sk-" + "U" * 48
        with pytest.raises(WalkyRefusal) as exc_info:
            svc.broadcast("phone", "blocked", target=secret_host)
        assert secret_host not in str(exc_info.value)
        assert len(mux.typed) == 1
        audit_text = (state / "audit.log").read_text()
        assert secret_host not in audit_text

    def test_s5_lead_without_peers_targets_self_name_only(self, tmp_path):
        state = tmp_path / "state"
        clock = Clock()
        roster = CrewRoster.load(state, now=clock)
        roster.init_lead("solo-box", "test-secret")
        roster.persist()
        assert roster.has_crew

        gateway = CrewGateway(
            state,
            secret_provider=lambda: "test-secret",
            transport_factory=lambda *args, **kwargs: None,
            now=clock,
        )
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = FederatedWalkyService(
            state, mux=mux, gateway=gateway, clock=clock, id_factory=ids()
        )

        result = svc.broadcast("phone", "hello lead", target="solo-box")
        assert result["target"] == "solo-box"
        assert result["targets"] == 1
        assert result["sent"] == 1
        assert len(mux.typed) == 1

    def test_s3_pair_rate_limit_respected_with_verbatim_refusal(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([
            pane("w1:p1", "ses-1", status="idle"),
            pane("w1:p2", "ses-2", status="idle"),
        ])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        for i in range(PAIR_MAX):
            svc.operator_send("phone", "w1:p1#ses-1", f"warmup {i}")

        # Broadcasting to both panes: p1 hits PAIR_MAX verbatim, p2 still succeeds.
        result = svc.broadcast("phone", "after pair limit")
        assert result["targets"] == 2
        assert result["sent"] == 1
        assert result["refused"] == 1
        by_addr = {r["address"]: r for r in result["receipts"]}
        assert by_addr["w1:p1#ses-1"]["state"] == "refused"
        assert "pair rate limit reached: 6 messages per 10 minutes" in by_addr["w1:p1#ses-1"]["reason"]
        assert by_addr["w1:p2#ses-2"]["state"] == "typed"

        # Broadcasting when ONLY p1 is targeted (0 sent) surfaces 422 verbatim.
        mux.panes = [pane("w1:p1", "ses-1", status="idle")]
        client = _make_client(state, svc)
        token = _pair_device(state)
        resp = client.post(
            "/msg/broadcast",
            json={"body": "blocked"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 422
        assert "pair rate limit reached: 6 messages per 10 minutes" in resp.json()["detail"]

    def test_s3_sender_rate_limit_respected_with_verbatim_refusal(self, tmp_path):
        state = tmp_path / "state"
        panes = [pane(f"w1:p{i}", f"ses-{i}", status="working") for i in range(SENDER_MAX + 1)]
        mux = FakeMux(panes)
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        for i in range(SENDER_MAX):
            svc.operator_send("phone", f"w1:p{i}#ses-{i}", f"msg {i}")

        with pytest.raises(
            WalkyRefusal,
            match="sender rate limit reached: 30 messages per 10 minutes",
        ):
            svc.broadcast("phone", "one too many")

    def test_s4_invalid_body_and_malformed_json_return_422_without_secret_echo(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        client = _make_client(state, svc)
        token = _pair_device(state)
        headers = {"Authorization": f"Bearer {token}"}

        for payload in (
            {"body": ""},
            {"body": "   \n\t  "},
            {"body": "sk-" + "X" * (MAX_BODY_CHARS + 10)},
            {"body": 12345},
            ["not", "a", "dict"],
            {},
        ):
            resp = client.post("/msg/broadcast", json=payload, headers=headers)
            assert resp.status_code == 422, f"expected 422 for {type(payload)}"
            body_text = resp.text
            assert '"input"' not in body_text
            assert "X" * 50 not in body_text

        # Malformed raw JSON carrying a secret-like string must never echo it.
        raw_secret = '{"body": "sk-' + "Q" * 48 + '", broken'
        resp = client.post(
            "/msg/broadcast",
            content=raw_secret,
            headers={**headers, "Content-Type": "application/json"},
        )
        assert resp.status_code == 422
        assert "Q" * 48 not in resp.text
        assert '"input"' not in resp.text
        assert mux.typed == []

    def test_s4_unexpected_keys_return_422_without_echo_or_send(self, tmp_path):
        state = tmp_path / "state"
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        client = _make_client(state, svc)
        token = _pair_device(state)
        headers = {"Authorization": f"Bearer {token}"}

        for payload, forbidden in (
            ({"body": "hello", "unexpected": "secret"}, ("unexpected", "secret")),
            (
                {"body": "hello", "target": "all", "sk-key-123": "sk-" + "R" * 40},
                ("sk-key-123", "R" * 40),
            ),
        ):
            resp = client.post("/msg/broadcast", json=payload, headers=headers)
            assert resp.status_code == 422
            for token_str in (*forbidden, '"input"'):
                assert token_str not in resp.text
        assert mux.typed == []
        assert _read_audit(state) == []

    def test_s5_write_gate_and_to_thread_offload(self, tmp_path, monkeypatch):
        state = tmp_path / "state"
        mux = FakeMux([pane("w1:p1", "ses-1", status="idle")])
        svc = WalkyService(state, mux=mux, clock=Clock(), id_factory=ids())
        client = _make_client(state, svc)
        token = _pair_device(state)

        # Without bearer once paired → 403.
        denied = client.post("/msg/broadcast", json={"body": "hi"})
        assert denied.status_code == 403
        assert denied.json()["detail"] == NOT_PAIRED

        # Remote host without Origin → 403 Origin required (write rule).
        cfg = Settings(**{**SETTINGS_KWARGS, "allow_any_host": False})
        assert access.classify("POST", "/msg/broadcast") == "write"
        assert access.check_access({"host": "node.tail1234.ts.net"}, "write", cfg) == access.ORIGIN_REQUIRED

        # Verify server offloads broadcast via asyncio.to_thread (C8).
        called = []
        orig_to_thread = asyncio.to_thread

        async def spy_to_thread(func, *args, **kwargs):
            called.append(getattr(func, "__name__", repr(func)))
            return await orig_to_thread(func, *args, **kwargs)

        monkeypatch.setattr(asyncio, "to_thread", spy_to_thread)
        resp = client.post(
            "/msg/broadcast",
            json={"body": "offloaded"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert "broadcast" in called
        assert resp.json()["targets"] == 1

    def test_unavailable_service_returns_503(self, tmp_path):
        state = tmp_path / "state"
        ledger = state / "messages" / "ledger.json"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text("{corrupt")
        client = _make_client(state, None)
        resp = client.post("/msg/broadcast", json={"body": "hi"})
        assert resp.status_code == 503


class TestFederatedBroadcast:
    """S1, S2, S6 over the authenticated crew star."""

    def test_s1_broadcast_all_reaches_local_and_peers_and_skips_unreachable(self, fleet):
        svc, muxes, faults, _, _, _, tmp_path = fleet
        faults["gamma"] = "down"

        result = svc["alpha"].broadcast("phone", "fleet notice")
        assert result["target"] == "all"
        assert result["targets"] == 2
        assert result["sent"] == 2
        assert result["delivered"] == 2
        assert result["unreachable"] == ["gamma"]
        assert {r["host"] for r in result["receipts"]} == {"alpha", "beta"}
        assert len(muxes["alpha"].typed) == 1
        assert len(muxes["beta"].typed) == 1
        assert len(muxes["gamma"].typed) == 0

        audit = _read_audit(tmp_path / "alpha")
        assert len([line for line in audit if line["action"] == "msg.send"]) == 2
        bcast = [line for line in audit if line["action"] == "msg.broadcast"]
        assert len(bcast) == 1
        assert bcast[0]["detail"]["targets"] == 2
        assert bcast[0]["detail"]["target"] == "all"

    def test_s2_broadcast_target_single_known_host_and_unknown_host(self, fleet):
        svc, muxes, _, _, _, _, tmp_path = fleet

        # Unknown host → 0 sends, no audit line, secret target never leaked.
        secret_host = "sk-" + "H" * 48
        with pytest.raises(WalkyRefusal) as exc_info:
            svc["alpha"].broadcast("phone", "hello", target=secret_host)
        assert secret_host not in str(exc_info.value)
        assert muxes["alpha"].typed == []
        assert muxes["beta"].typed == []
        assert muxes["gamma"].typed == []
        assert _read_audit(tmp_path / "alpha") == []

        # Known single remote host → only beta receives.
        res = svc["alpha"].broadcast("phone", "only beta", target="beta")
        assert res["target"] == "beta"
        assert res["targets"] == 1
        assert res["sent"] == 1
        assert res["receipts"][0]["host"] == "beta"
        assert len(muxes["beta"].typed) == 1
        assert len(muxes["alpha"].typed) == 0
        assert len(muxes["gamma"].typed) == 0

    def test_s3_remote_sender_rate_limit_refused_verbatim(self, fleet):
        svc, muxes, _, _, _, _, _ = fleet
        muxes["beta"].panes = [
            pane(f"w1:p{i}", f"beta-{i}", status="working")
            for i in range(SENDER_MAX + 1)
        ]
        for i in range(SENDER_MAX):
            svc["alpha"].operator_send("phone", f"beta:w1:p{i}#beta-{i}", f"msg {i}")

        typed_before = len(muxes["beta"].typed)
        with pytest.raises(WalkyRefusal) as exc_info:
            svc["alpha"].broadcast("phone", "one too many", target="beta")
        assert str(exc_info.value) == (
            "sender rate limit reached: 30 messages per 10 minutes; "
            "wait before sending more"
        )
        assert len(muxes["beta"].typed) == typed_before
        assert muxes["alpha"].typed == []

    def test_s6_remote_payload_crosses_wire_already_masked(self, fleet):
        svc, _, _, calls, _, _, tmp_path = fleet
        secret = "sk-" + "M" * 48
        body = f"check token {secret}"

        result = svc["alpha"].broadcast("phone", body, target="gamma")
        assert result["sent"] == 1

        send_calls = [payload for _, target, url, payload in calls if target == "gamma" and url.endswith("/send")]
        assert len(send_calls) == 1
        wire_body = send_calls[0]["body"]
        assert secret not in wire_body
        assert "M" * 48 not in wire_body
        assert "[masked]" in wire_body

        # And gamma's inbox holds the masked payload too.
        incoming = svc["gamma"].inbox("w1:p1")
        assert len(incoming) == 1
        assert secret not in incoming[0].body

        # Audit on alpha must not leak the secret either.
        audit_text = (tmp_path / "alpha" / "audit.log").read_text()
        assert secret not in audit_text

    def test_get_msg_who_exposes_fleet_rows_and_unreachable_markers(self, fleet):
        svc, _, faults, _, _, _, tmp_path = fleet
        faults["gamma"] = "down"
        client = _make_client(tmp_path / "alpha", svc["alpha"])

        resp = client.get("/msg/who")
        assert resp.status_code == 200
        rows = resp.json()["rows"]
        assert any(r["address"] == "w1:p1#alpha-session" for r in rows)
        assert any(r["address"] == "beta:w1:p1#beta-session" for r in rows)
        assert any(r["status"] == "unreachable" and "gamma" in r["label"] for r in rows)
