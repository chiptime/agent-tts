"""P132-09b: ``GET /crew/status`` — the crew census over HTTP.

The route only wires the pure projection (``crew/census.py``, P132-09a)
to data the brain already holds: the persisted roster and the gateway's
cached sweep. Pinned through the public interface:

- S1: every peer row is exactly ``{name,state,sweep_age_s,added_at,
  pane_count}``; no ``url``, pin, or secret hash anywhere in the body.
- S2: an unreadable roster answers ``role == "unknown"`` + a reason with
  HTTP 200 (never a 500), and the file on disk is untouched.
- S3: a solo host answers ``{role: "solo", peers: []}``.
- S4: the route is a device-gated read, exactly like ``/herd``.
- The route never probes a peer (no network from the request path).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import server as server_module
from herdr_brain.config import Settings
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_crew_integration import (
    CrewTools,
    StubTransport,
    make_client,
    make_gateway,
    write_lead_roster,
)
from tests.test_pairing_api import FakeTools, LOOPBACK, pair_device

PEER_KEYS = {"name", "state", "sweep_age_s", "added_at", "pane_count"}
TOP_KEYS = {"self_name", "role", "reason", "peers", "counts"}
ZERO_COUNTS = {"total": 0, "fresh": 0, "unreachable": 0, "pending": 0}

#: Substrings that must NEVER reach the response body.
FORBIDDEN = (
    "url",
    "https://",
    "example",  # the peers' enrolled hosts are ``<peer>.example``
    "BEGIN CERTIFICATE",
    "cert_sha256_pin",
    "pin",
    "secret",
    "crew-secret-1",
    "token",
    "bearer",
    "password",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def status(client: TestClient):
    return client.get("/crew/status")


def assert_no_leak(response) -> None:
    body = response.text.lower()
    for needle in FORBIDDEN:
        assert needle.lower() not in body, needle


def herd_transport() -> StubTransport:
    return StubTransport(responses={
        "/crew/v1/herd": (200, [{"pane_id": "p-1", "agent": "claude", "status": "idle"}]),
    })


# ── S3: solo host ────────────────────────────────────────────────────────────


def test_s3_solo_host_is_solo_with_no_peers(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)

    resp = status(client)

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == TOP_KEYS
    assert body["role"] == "solo"
    assert body["reason"] is None
    assert body["peers"] == []
    assert body["counts"] == ZERO_COUNTS
    assert isinstance(body["self_name"], str) and body["self_name"]


# ── S1: strict allowlist ─────────────────────────────────────────────────────


def test_s1_cold_lead_lists_every_peer_pending_with_only_allowed_keys(
    tmp_path, monkeypatch
):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b", "host-c"))
    transport = herd_transport()
    gateway = make_gateway(state, {"host-b": transport, "host-c": transport})
    client = make_client(tmp_path, monkeypatch, crew=gateway)

    resp = status(client)

    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "lead"
    assert body["self_name"] == "host-a"
    assert body["reason"] is None
    assert [row["name"] for row in body["peers"]] == ["host-b", "host-c"]
    for row in body["peers"]:
        assert set(row) == PEER_KEYS
        assert row["state"] == "pending"
        assert row["sweep_age_s"] is None
        assert row["pane_count"] == 0
        assert isinstance(row["added_at"], str) and row["added_at"].endswith("Z")
    assert body["counts"] == {"total": 2, "fresh": 0, "unreachable": 0, "pending": 2}
    assert_no_leak(resp)


def test_s1_swept_peers_report_state_age_and_pane_count_without_leaks(
    tmp_path, monkeypatch
):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b", "host-c"))
    live = herd_transport()
    dead = StubTransport(fail_all=True)
    gateway = make_gateway(state, {"host-b": live, "host-c": dead})
    client = make_client(tmp_path, monkeypatch, crew=gateway)
    gateway.sweep_herd()  # the watcher cycle's job, driven by hand

    resp = status(client)

    assert resp.status_code == 200
    by_name = {row["name"]: row for row in resp.json()["peers"]}
    assert set(by_name) == {"host-b", "host-c"}
    for row in by_name.values():
        assert set(row) == PEER_KEYS
        assert row["sweep_age_s"] is not None and row["sweep_age_s"] >= 0.0
    assert by_name["host-b"]["state"] == "fresh"
    assert by_name["host-b"]["pane_count"] == 1
    # An unreachable peer never disappears; it is explicit and holds no panes.
    assert by_name["host-c"]["state"] == "unreachable"
    assert by_name["host-c"]["pane_count"] == 0
    assert resp.json()["counts"] == {
        "total": 2, "fresh": 1, "unreachable": 1, "pending": 0,
    }
    assert_no_leak(resp)


def test_s1_a_hostile_roster_field_never_rides_along(tmp_path, monkeypatch):
    """A roster entry that grows an extra secret-shaped field must not leak:
    the row is built key by key, never copied."""
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    path = state / "crew.json"
    raw = json.loads(path.read_text())
    raw["peers"]["host-b"]["bearer"] = "Bearer sk-live-should-never-appear"
    raw["peers"]["host-b"]["extra"] = {"password": "hunter2"}
    path.write_text(json.dumps(raw))
    gateway = make_gateway(state, {"host-b": herd_transport()})
    client = make_client(tmp_path, monkeypatch, crew=gateway)

    resp = status(client)

    assert resp.status_code == 200
    assert set(resp.json()["peers"][0]) == PEER_KEYS
    assert "hunter2" not in resp.text
    assert "sk-live" not in resp.text


# ── no network from the request path ─────────────────────────────────────────


def test_the_route_never_probes_a_peer(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    transport = herd_transport()
    gateway = make_gateway(state, {"host-b": transport})
    client = make_client(tmp_path, monkeypatch, crew=gateway)
    gateway.sweep_herd()
    warm = len(transport.requests)

    for _ in range(3):
        assert status(client).status_code == 200

    assert len(transport.requests) == warm


def test_a_failing_herd_cache_degrades_to_pending_never_a_500(
    tmp_path, monkeypatch, caplog
):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    gateway = make_gateway(state, {"host-b": herd_transport()})

    def boom(_local):
        raise RuntimeError(f"synthetic-secret-923 {state}")

    monkeypatch.setattr(gateway, "cached_herd", boom)
    client = make_client(tmp_path, monkeypatch, crew=gateway)

    resp = status(client)

    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "lead"
    assert [row["state"] for row in body["peers"]] == ["pending"]
    assert all(value not in caplog.text for value in ("synthetic-secret-923", str(state), "Traceback"))


# ── S2: a corrupt roster is honest, not a 500 ────────────────────────────────


@pytest.mark.parametrize(
    "garbage",
    [
        b"{not json at all",
        b"",
        json.dumps({"version": 1, "role": "warlord", "self": "x", "peers": {}}).encode(),
        json.dumps({"version": 1, "role": "lead", "self": "x", "peers": []}).encode(),
    ],
    ids=["syntax", "empty", "bad-role", "bad-peers"],
)
def test_s2_corrupt_roster_is_unknown_with_a_reason_and_http_200(
    tmp_path, monkeypatch, garbage
):
    state = tmp_path / "state"
    state.mkdir(parents=True)
    roster_file = state / "crew.json"
    roster_file.write_bytes(garbage)
    before = sha(roster_file)
    client = make_client(tmp_path, monkeypatch)

    resp = status(client)

    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "unknown"
    assert body["peers"] == []
    assert body["counts"] == ZERO_COUNTS
    assert isinstance(body["reason"], str) and body["reason"]
    # The reason never echoes the roster path or the parser's complaint.
    assert str(state) not in resp.text
    assert "crew.json" not in resp.text
    assert "Traceback" not in resp.text
    # The failure is surfaced, never repaired: the file is byte-identical.
    assert sha(roster_file) == before


def test_s2_a_corrupt_roster_next_to_a_live_gateway_is_still_unknown(
    tmp_path, monkeypatch
):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    gateway = make_gateway(state, {"host-b": herd_transport()})
    client = make_client(tmp_path, monkeypatch, crew=gateway)
    (state / "crew.json").write_text("{corrupted after boot")

    resp = status(client)

    assert resp.status_code == 200
    assert resp.json()["role"] == "unknown"
    assert resp.json()["peers"] == []


def test_s2_an_unexpected_census_failure_is_still_a_200(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("/home/secret/path leaked in an exception")

    monkeypatch.setattr(server_module, "build_crew_census", boom)
    client = make_client(tmp_path, monkeypatch)

    resp = status(client)

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == TOP_KEYS
    assert body["role"] == "unknown"
    assert body["peers"] == []
    assert body["counts"] == ZERO_COUNTS
    assert "/home/secret" not in resp.text


# ── existing behavior is untouched ───────────────────────────────────────────


def test_herd_is_unchanged_by_the_new_route(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    transport = herd_transport()
    gateway = make_gateway(state, {"host-b": transport})
    client = make_client(tmp_path, monkeypatch, crew=gateway)
    gateway.sweep_herd()

    before = client.get("/herd").json()
    assert status(client).status_code == 200
    after = client.get("/herd").json()

    assert after == before
    assert after["peers"] == [{"name": "host-b", "state": "fresh", "sweep_age_s": 0.0}]


def test_solo_herd_keeps_its_exact_list_shape(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch, tools=CrewTools())
    assert isinstance(client.get("/herd").json(), list)
    assert status(client).status_code == 200
    assert isinstance(client.get("/herd").json(), list)


def test_the_route_is_read_only(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    for method in ("post", "put", "delete", "patch"):
        assert getattr(client, method)("/crew/status").status_code == 405


# ── S4: device gate, read like /herd ─────────────────────────────────────────


@pytest.fixture
def paired_client(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(state),
        "allow_any_host": False,
    })
    app = create_app(settings=settings)
    return TestClient(app, base_url=LOOPBACK), state


def test_s4_open_until_pairing_is_enforced_like_herd(paired_client):
    client, _state = paired_client
    assert client.get("/herd").status_code == 200
    assert client.get("/crew/status").status_code == 200


def test_s4_enforced_pairing_gates_it_exactly_like_herd(paired_client):
    client, state = paired_client
    token = pair_device(client, state, label="phone")
    pair_device(client, state, label="tablet")  # keeps enforcement on after a revoke
    auth = {"Authorization": f"Bearer {token}"}

    unpaired_herd = client.get("/herd")
    unpaired = client.get("/crew/status")
    assert unpaired.status_code == unpaired_herd.status_code == 403
    assert unpaired.json() == unpaired_herd.json()
    assert "peers" not in unpaired.text  # a refusal discloses no census

    wrong = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/crew/status", headers=wrong).status_code == 403
    assert client.get("/herd", headers=wrong).status_code == 403

    ok = client.get("/crew/status", headers=auth)
    assert ok.status_code == 200
    assert ok.json()["role"] == "lead"
    assert [row["name"] for row in ok.json()["peers"]] == ["host-b"]


def test_s4_a_revoked_device_loses_the_read_like_herd(paired_client):
    from herdr_brain import pairing

    client, state = paired_client
    token = pair_device(client, state, label="phone")
    pair_device(client, state, label="tablet")
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/crew/status", headers=auth).status_code == 200

    assert pairing.PairingStore(state).revoke("phone") is True

    herd = client.get("/herd", headers=auth)
    census = client.get("/crew/status", headers=auth)
    assert census.status_code == herd.status_code == 403
    assert census.json() == herd.json()
