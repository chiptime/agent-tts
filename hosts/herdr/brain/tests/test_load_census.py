"""P132-10: peer-side ``GET /crew/v1/load`` and lead-side ``GET /load/census``.

Covers S1..S6 from ``odd/roadmaps/parity-132/briefs/P132-10.md``:
- S1: peer handler returns local snapshot + history only, behind mTLS + crew secret fail-closed.
- S2: unreachable/refused/404/malformed peers become explicit ``{state: "unreachable"}`` with zero leaks.
- S3: ``PeerHealth`` backoff skips network calls during ``retry_after`` window.
- S4: all string values (host, mount, iface, reason, remote strings) are masked with ``mask_text``.
- S5: solo host returns single local row; ``GET /load/census`` is device-gated and offloaded via ``asyncio.to_thread``.
- S6: isolated ``load`` handler failure never degrades ``/herd`` or other ``/crew/v1/*`` routes.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import server as server_module
from herdr_brain.config import Settings
from herdr_brain.crew.client import CrewClient, CrewHttpResponse
from herdr_brain.crew.roster import CrewRoster
from herdr_brain.crew.service import CrewService
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_crew_integration import (
    PEER_PEM,
    StubTransport,
    make_client,
    make_gateway,
    write_lead_roster,
)
from tests.test_crew_service import LEAD_DER, PEER_DER, SECRET, getter, headers
from tests.test_pairing_api import FakeTools, LOOPBACK, pair_device

FORBIDDEN_LEAKS = (
    "https://",
    ".example",
    "cert_sha256_pin",
    "crew-secret-1",
    "BEGIN CERTIFICATE",
    "sk-ant-",
    "sk-proj-",
)


class FakeLoadMon:
    def __init__(self, host="local-host", *, samples=None, reason=None, available=True):
        self.host = host
        self.hostname = host
        self.samples = list(samples) if samples is not None else [
            {"ts": 100.0 + i, "cpu_percent": 10.0 + i, "ram_percent": 20.0}
            for i in range(3)
        ]
        self.reason = reason
        self.available = available
        self.snapshot_calls = 0
        self.history_calls = []

    def snapshot(self) -> dict:
        self.snapshot_calls += 1
        if not self.available:
            return {
                "host": self.host,
                "available": False,
                "reason": self.reason or "unavailable",
                "alerts": {"configured": 0, "active": 0},
            }
        return {
            "host": self.host,
            "available": True,
            "ts": 102.0,
            "cpu_percent": 12.5,
            "ram_percent": 40.0,
            "disk_percent": 55.0,
            "net_rx_bps": 1024.0,
            "net_tx_bps": 512.0,
            "alerts": {"configured": 1, "active": 0},
        }

    def history_view(self, host=None, hours: float = 24.0) -> dict:
        self.history_calls.append({"host": host, "hours": hours})
        return {
            "host": host or self.host,
            "hours": hours,
            "samples": list(self.samples),
            "count": len(self.samples),
        }

    def stop(self):
        pass


def _make_peer_app_client(tmp_path, monkeypatch, *, loadmon=None):
    state = tmp_path / "state"
    roster = CrewRoster.load(state, now=lambda: 1000.0)
    roster.init_lead("host-a", SECRET, now=1.0)
    roster.record_peer("host-b", "https://host-b.example:8747", PEER_PEM, now=1.0)
    roster.persist()
    (state / "crew-secret").write_text(f"{SECRET}\n")
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(state),
        "allow_any_host": False,
    })
    app = create_app(settings=settings, loadmon=loadmon or FakeLoadMon("host-a"))
    return app, state


def _make_service(tmp_path, handlers, *, corrupt=False):
    state = tmp_path / "svc-state"
    roster = CrewRoster.load(state, now=lambda: 1000.0)
    roster.init_lead("host-a", SECRET, now=1.0)
    roster.record_peer("host-b", "https://host-b.example:8747", PEER_PEM, now=1.0)
    roster.persist()
    if corrupt:
        (state / "crew.json").write_text("{corrupt")

    def loader():
        return CrewRoster.load(state, now=lambda: 1000.0)

    return CrewService(loader, handlers, now=lambda: 1000.0)


# ── S1: peer-side GET /crew/v1/load ──────────────────────────────────────────


def test_s1_crew_v1_load_requires_mtls_and_secret_fail_closed(tmp_path):
    lm = FakeLoadMon("peer-b")
    called = []

    def _h_load(hours=None):
        called.append(hours)
        return {"snapshot": lm.snapshot(), "history": lm.history_view(hours=6.0)}

    svc = _make_service(tmp_path, {"load": _h_load})

    # No auth
    status, body = svc.handle("GET", "/crew/v1/load")
    assert status == 401
    assert called == []

    # Secret without peer cert
    status, _ = svc.handle("GET", "/crew/v1/load", headers_get=getter(headers(SECRET)))
    assert status == 401
    assert called == []

    # Valid cert without secret
    status, _ = svc.handle("GET", "/crew/v1/load", peer_cert_der=PEER_DER)
    assert status == 401
    assert called == []

    # Wrong cert with valid secret
    status, _ = svc.handle(
        "GET", "/crew/v1/load",
        headers_get=getter(headers(SECRET)),
        peer_cert_der=LEAD_DER,
    )
    assert status == 401
    assert called == []

    # Corrupt roster fails closed with 401
    corrupt_svc = _make_service(tmp_path / "corrupt", {"load": _h_load}, corrupt=True)
    status, _ = corrupt_svc.handle(
        "GET", "/crew/v1/load",
        headers_get=getter(headers(SECRET)),
        peer_cert_der=PEER_DER,
    )
    assert status == 401
    assert called == []


def test_s1_crew_v1_load_returns_local_snapshot_and_history_only(tmp_path, monkeypatch):
    peer_lm = FakeLoadMon(
        "peer-b",
        samples=[{"ts": float(i), "cpu_percent": float(i % 100)} for i in range(400)],
    )
    app, _state = _make_peer_app_client(tmp_path, monkeypatch, loadmon=peer_lm)
    # Invoke through crew_app dispatcher handler directly with CrewService
    svc = _make_service(tmp_path / "svc", {"load": app.state.crew_handlers["load"]})
    code, payload = svc.handle(
        "GET",
        "/crew/v1/load",
        query={"hours": "3"},
        headers_get=getter(headers(SECRET)),
        peer_cert_der=PEER_DER,
    )
    assert code == 200
    assert payload["snapshot"]["host"] == "peer-b"
    assert payload["snapshot"]["cpu_percent"] == 12.5
    assert payload["history"]["hours"] == 3.0
    # Clamped to <= 360 points
    assert len(payload["history"]["samples"]) == 360
    assert payload["history"]["count"] == 360
    # Clamped hours > 6 to 6.0
    code2, payload2 = svc.handle(
        "GET",
        "/crew/v1/load",
        query={"hours": "24"},
        headers_get=getter(headers(SECRET)),
        peer_cert_der=PEER_DER,
    )
    assert code2 == 200
    assert payload2["history"]["hours"] == 6.0
    # Invalid hours -> 400 with zero echo
    code3, payload3 = svc.handle(
        "GET",
        "/crew/v1/load",
        query={"hours": "not-a-number-secret"},
        headers_get=getter(headers(SECRET)),
        peer_cert_der=PEER_DER,
    )
    assert code3 == 400
    assert "not-a-number-secret" not in json.dumps(payload3)


def test_s1_crew_client_load_calls_expected_endpoint():
    transport = StubTransport(responses={
        "/crew/v1/load": (200, {
            "snapshot": {"host": "host-b", "available": True, "cpu_percent": 5.0},
            "history": {"host": "host-b", "hours": 4.0, "samples": [], "count": 0},
        }),
    })
    client = CrewClient(
        "host-b",
        "https://host-b.example:8747",
        PEER_PEM,
        lambda: SECRET,
        transport=transport,
    )
    body = client.load(hours=4.0, timeout_s=2.5)
    assert body["snapshot"]["host"] == "host-b"
    assert len(transport.requests) == 1
    assert transport.requests[0]["method"] == "GET"
    assert "/crew/v1/load?hours=4.0" in transport.requests[0]["url"]


# ── S2: unreachable/refused/404/malformed peers explicit, no leaks ──────────


@pytest.mark.parametrize(
    "transport_factory",
    [
        lambda: StubTransport(fail_all=True),
        lambda: StubTransport(responses={"/crew/v1/load": (404, {"detail": "not found"})}),
        lambda: StubTransport(responses={"/crew/v1/load": (500, {"detail": "boom"})}),
        lambda: StubTransport(responses={"/crew/v1/load": (200, {"bad": "shape"})}),
    ],
    ids=["network-down", "peer-404", "peer-500", "malformed-payload"],
)
def test_s2_lead_reports_explicit_unreachable_peer_without_leaks(
    tmp_path, monkeypatch, transport_factory
):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    gateway = make_gateway(state, {"host-b": transport_factory()})
    lm = FakeLoadMon("host-a")
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(state),
        "allow_any_host": False,
    })
    app = create_app(settings=settings, loadmon=lm, crew=gateway)
    client = TestClient(app, base_url=LOOPBACK)

    resp = client.get("/load/census")
    assert resp.status_code == 200
    body = resp.json()
    machines = body["machines"]
    assert len(machines) == 2
    assert machines[0]["name"] == "host-a"
    assert machines[0]["state"] == "fresh"
    assert machines[1] == {
        "name": "host-b",
        "state": "unreachable",
        "snapshot": None,
        "history": None,
    }
    raw = resp.text
    for needle in FORBIDDEN_LEAKS:
        assert needle not in raw, needle


def test_s2_corrupt_roster_fails_closed_without_leaks(tmp_path, monkeypatch, caplog):
    state = tmp_path / "state"
    state.mkdir(parents=True)
    roster_file = state / "crew.json"
    roster_file.write_text("{corrupt-roster-data")
    before = roster_file.read_bytes()
    lm = FakeLoadMon("host-a")
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(state),
        "allow_any_host": False,
    })
    app = create_app(settings=settings, loadmon=lm)
    client = TestClient(app, base_url=LOOPBACK)

    resp = client.get("/load/census")
    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "unknown"
    assert isinstance(body["reason"], str) and body["reason"]
    assert len(body["machines"]) == 1
    assert body["machines"][0]["state"] == "fresh"
    assert str(state) not in resp.text
    assert "crew.json" not in resp.text
    assert "Traceback" not in caplog.text
    assert roster_file.read_bytes() == before


# ── S3: PeerHealth backoff respected ─────────────────────────────────────────


def test_s3_peer_health_backoff_skips_network_within_retry_after(tmp_path):
    from herdr_brain.crew.load_surface import collect_load_census

    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    dead = StubTransport(fail_all=True)
    clock = [1000.0]
    gateway = make_gateway(state, {"host-b": dead})
    # Ensure client uses our fake clock
    peer_client = gateway.client_for("host-b")
    peer_client._now = lambda: clock[0]

    lm = FakeLoadMon("host-a")
    first = collect_load_census(lm, state_dir=state, crew_gateway=gateway, clock=lambda: clock[0])
    assert first["machines"][1]["state"] == "unreachable"
    assert len(dead.requests) == 1

    # Second call inside backoff window (5s base): ZERO new network calls
    clock[0] = 1002.0
    second = collect_load_census(lm, state_dir=state, crew_gateway=gateway, clock=lambda: clock[0])
    assert second["machines"][1]["state"] == "unreachable"
    assert len(dead.requests) == 1

    # After backoff window elapses: retries
    clock[0] = 1010.0
    third = collect_load_census(lm, state_dir=state, crew_gateway=gateway, clock=lambda: clock[0])
    assert third["machines"][1]["state"] == "unreachable"
    assert len(dead.requests) == 2


def test_s3_peer_health_backoff_also_applies_to_404_and_malformed(tmp_path):
    from herdr_brain.crew.load_surface import collect_load_census

    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    old_peer = StubTransport(responses={"/crew/v1/load": (404, {"detail": "not found"})})
    clock = [1000.0]
    gateway = make_gateway(state, {"host-b": old_peer})
    gateway.client_for("host-b")._now = lambda: clock[0]
    lm = FakeLoadMon("host-a")

    first = collect_load_census(lm, state_dir=state, crew_gateway=gateway, clock=lambda: clock[0])
    assert first["machines"][1]["state"] == "unreachable"
    assert len(old_peer.requests) == 1

    clock[0] = 1002.0
    second = collect_load_census(lm, state_dir=state, crew_gateway=gateway, clock=lambda: clock[0])
    assert second["machines"][1]["state"] == "unreachable"
    assert len(old_peer.requests) == 1


# ── S4: secrets_mask applied recursively ─────────────────────────────────────


def test_s4_peer_load_strings_masked_recursively(tmp_path):
    from herdr_brain.crew.load_surface import collect_load_census

    secret_key = "sk-ant-api03-1234567890abcdefghijklmnop"
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    leaky = StubTransport(responses={
        "/crew/v1/load": (200, {
            "snapshot": {
                "host": f"node-{secret_key}",
                "available": False,
                "reason": f"mount=/mnt/{secret_key} iface=eth0-{secret_key}",
                "alerts": {"configured": 0, "active": 0},
            },
            "history": {
                "host": f"node-{secret_key}",
                "hours": 6.0,
                "samples": [{"ts": 1.0, "note": secret_key}],
                "count": 1,
            },
        }),
    })
    gateway = make_gateway(state, {"host-b": leaky})
    lm = FakeLoadMon("host-a")

    census = collect_load_census(lm, state_dir=state, crew_gateway=gateway)
    raw = json.dumps(census)
    assert secret_key not in raw
    assert "[masked]" in raw


# ── S5: solo host, device gate, asyncio.to_thread, hours validation ──────────


def test_s5_solo_host_returns_single_local_row(tmp_path, monkeypatch):
    lm = FakeLoadMon("solo-box")
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(tmp_path / "state"),
        "allow_any_host": False,
    })
    app = create_app(settings=settings, loadmon=lm)
    client = TestClient(app, base_url=LOOPBACK)

    resp = client.get("/load/census")
    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "solo"
    assert len(body["machines"]) == 1
    assert body["machines"][0]["name"] == "solo-box"
    assert body["machines"][0]["state"] == "fresh"
    assert body["machines"][0]["snapshot"]["cpu_percent"] == 12.5


def test_s5_load_census_is_device_gated(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(state),
        "allow_any_host": False,
    })
    app = create_app(settings=settings, loadmon=FakeLoadMon("host-a"))
    client = TestClient(app, base_url=LOOPBACK)
    token = pair_device(client, state, label="phone")
    auth = {"Authorization": f"Bearer {token}"}

    denied = client.get("/load/census")
    assert denied.status_code == 403
    assert "machines" not in denied.text

    ok = client.get("/load/census", headers=auth)
    assert ok.status_code == 200


@pytest.mark.parametrize("bad_hours", ["0", "-1", "7", "25", "abc-secret", "nan", "inf"])
def test_s5_load_census_rejects_invalid_hours_without_echo(tmp_path, monkeypatch, bad_hours):
    client = make_client(tmp_path, monkeypatch)
    resp = client.get("/load/census", params={"hours": bad_hours})
    assert resp.status_code == 422
    assert bad_hours not in resp.text


def test_s5_load_census_offloads_via_asyncio_to_thread(tmp_path, monkeypatch):
    offloaded = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, *args, **kwargs):
        offloaded.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(server_module.asyncio, "to_thread", spy_to_thread)
    client = make_client(tmp_path, monkeypatch)

    resp = client.get("/load/census")
    assert resp.status_code == 200
    assert offloaded, "GET /load/census must offload blocking aggregation via asyncio.to_thread"


# ── S6: isolated load handler failure never degrades /herd or /crew/v1/* ────


def test_s6_load_handler_failure_does_not_degrade_herd_or_other_routes(tmp_path):
    def boom(hours=None):
        raise RuntimeError("disk exploded secret=/etc/shadow")

    def herd():
        return [{"pane_id": "p1", "agent": "claude", "status": "idle"}]

    svc = _make_service(tmp_path, {"load": boom, "herd": herd})
    auth_hdr = getter(headers(SECRET))

    # Failing load handler returns clean 500 with zero leak
    code, body = svc.handle("GET", "/crew/v1/load", headers_get=auth_hdr, peer_cert_der=PEER_DER)
    assert code == 500
    assert body == {"detail": "error"}
    assert "shadow" not in json.dumps(body)

    # /crew/v1/herd continues working untouched
    h_code, h_body = svc.handle("GET", "/crew/v1/herd", headers_get=auth_hdr, peer_cert_der=PEER_DER)
    assert h_code == 200
    assert h_body == [{"pane_id": "p1", "agent": "claude", "status": "idle"}]
