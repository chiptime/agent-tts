"""PN-11a S2: the herd sweep leaves the request path.

``GET /herd`` answers from the latest watcher-cycle sweep: a peer that
hangs can never delay the route, a peer not yet swept is reported
``pending`` instead of blocking, and a dead peer shows ``unreachable``
within two watcher cycles. The sweep rides the watcher's serial cycle
with a short per-peer ceiling and reuses the crew client's own
PeerHealth backoff. Solo (no crew declared) stays byte-identical.

No network: peers speak through injected in-process transports.
"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from herdr_brain.crew_runtime import CREW_SWEEP_TIMEOUT_S, CrewGateway
from herdr_brain.config import Settings
from herdr_brain.watcher import AgentWatcher

from tests.conftest import SETTINGS_KWARGS
from tests.test_crew_integration import (
    StubTransport,
    make_client,
    make_gateway,
    write_lead_roster,
)

LOCAL_HERD = [{"pane_id": "w1:p9", "agent": "opencode", "status": "working"}]
ROUTE_BOUND_S = 1.0  # the stated bound: /herd never waits on a peer


class HangingTransport:
    """A peer stub that never answers: it blocks, then times out."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def request(self, method, url, *, headers, json_body=None, timeout_s=None):
        self.calls.append(float(timeout_s or 30.0))
        # The sweep honors its short ceiling; the ROUTE never gets here.
        time.sleep(min(float(timeout_s or 30.0), CREW_SWEEP_TIMEOUT_S))
        raise TimeoutError("peer hung past its ceiling")


def crew_client(tmp_path, monkeypatch, gateway) -> TestClient:
    return make_client(tmp_path, monkeypatch, crew=gateway)


def live_transport() -> StubTransport:
    return StubTransport(responses={
        "/crew/v1/herd": (200, [{"pane_id": "p-b1", "agent": "claude", "status": "idle"}]),
    })


# ── the route answers from the cache, never from the wire ────────────────────


def test_route_serves_the_cached_sweep_and_never_probes(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    transport = live_transport()
    gateway = make_gateway(state, {"host-b": transport})
    client = crew_client(tmp_path, monkeypatch, gateway)

    gateway.sweep_herd()  # the watcher cycle's job, driven by hand
    warm_calls = len(transport.requests)
    body = client.get("/herd").json()

    assert len(transport.requests) == warm_calls  # the route probed nobody
    assert body["panes"][0] == LOCAL_HERD[0]  # local first, single-host shape
    assert body["panes"][1]["host"] == "host-b"  # remote tagged, merge intact
    assert body["peers"] == [
        {"name": "host-b", "state": "fresh", "sweep_age_s": 0.0}
    ]


def test_cold_cache_reports_pending_instead_of_blocking(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    transport = live_transport()
    gateway = make_gateway(state, {"host-b": transport})
    client = crew_client(tmp_path, monkeypatch, gateway)

    start = time.monotonic()
    body = client.get("/herd").json()
    elapsed = time.monotonic() - start

    assert elapsed < ROUTE_BOUND_S  # cold: the route still does not wait
    assert transport.requests == []  # nothing was probed on the request path
    assert body["panes"] == LOCAL_HERD  # the local herd, byte-identical entries
    assert body["peers"] == [
        {"name": "host-b", "state": "pending", "sweep_age_s": None}
    ]


def test_peer_that_never_answers_never_delays_the_route(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    hanging = HangingTransport()
    gateway = make_gateway(state, {"host-b": hanging})
    client = crew_client(tmp_path, monkeypatch, gateway)

    # Cold cache: the route answers inside the bound with the stub hung.
    start = time.monotonic()
    cold = client.get("/herd").json()
    assert time.monotonic() - start < ROUTE_BOUND_S
    assert hanging.calls == []
    assert cold["peers"] == [{"name": "host-b", "state": "pending", "sweep_age_s": None}]

    # One watcher cycle sweeps (the cycle pays the short ceiling, not
    # the phone); after it, the route answers instantly and the peer
    # shows unreachable.
    gateway.sweep_herd()
    assert hanging.calls == [CREW_SWEEP_TIMEOUT_S]  # short per-peer ceiling
    warm_calls = len(hanging.calls)
    start = time.monotonic()
    body = client.get("/herd").json()
    assert time.monotonic() - start < ROUTE_BOUND_S
    assert len(hanging.calls) == warm_calls  # the route never touched the wire
    assert body["peers"] == [{"name": "host-b", "state": "unreachable", "sweep_age_s": 0.0}]


def test_dead_peer_is_unreachable_within_two_watcher_cycles(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    dead = StubTransport(fail_all=True)
    gateway = make_gateway(state, {"host-b": dead})
    client = crew_client(tmp_path, monkeypatch, gateway)

    class NoListings:
        def list_agents(self):
            return []

    watcher = AgentWatcher(
        Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(tmp_path / "watcher-state"),
            "audio_dir": str(tmp_path / "audio"),
        }),
        herdr=NoListings(),
    )
    watcher.attach_cycle_job(gateway.sweep_herd)

    watcher.run_cycle_jobs()  # cycle 1
    body = client.get("/herd").json()
    assert body["peers"] == [{"name": "host-b", "state": "unreachable", "sweep_age_s": 0.0}]

    watcher.run_cycle_jobs()  # cycle 2: still unreachable, NOT re-probed
    body = client.get("/herd").json()
    assert body["peers"][0]["state"] == "unreachable"
    assert len(dead.requests) == 1  # the client's own backoff skipped the retry


def test_sweep_reuses_the_client_backoff_and_keeps_the_verdict(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b", "host-live"))
    dead = StubTransport(fail_all=True)
    live = live_transport()
    gateway = make_gateway(state, {"host-b": dead, "host-live": live})
    client = crew_client(tmp_path, monkeypatch, gateway)

    gateway.sweep_herd()
    gateway.sweep_herd()  # inside the backoff window: no second dead probe

    assert len(dead.requests) == 1
    assert len(live.requests) >= 1  # the healthy peer keeps sweeping
    body = client.get("/herd").json()
    states = {p["name"]: p["state"] for p in body["peers"]}
    assert states == {"host-b": "unreachable", "host-live": "fresh"}


# ── solo stays byte-identical ─────────────────────────────────────────────────


def test_solo_herd_is_byte_identical_to_the_base(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)  # no crew declared
    assert client.get("/herd").json() == LOCAL_HERD


def test_sweep_without_a_roster_is_a_no_op(tmp_path, monkeypatch):
    state = tmp_path / "state"  # no roster written: solo dir
    gateway = CrewGateway(
        state, secret_provider=lambda: "crew-secret-1",
        transport_factory=lambda *a: StubTransport(), now=lambda: 1_000.0,
    )
    gateway.sweep_herd()  # must not raise, must not touch the wire
    body = gateway.cached_herd(list(LOCAL_HERD))
    assert body == {"panes": LOCAL_HERD, "peers": []}
