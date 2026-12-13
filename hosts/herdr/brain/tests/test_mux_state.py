"""PN-11a S1: the mux capability matrix reaches ``/state`` — additively,
and only from the cache the watcher cycle refreshes.

The probe NEVER runs on a request path: before the first cycle ``/state``
has no ``mux`` key at all (absence IS the null), and once the cycle has
probed, the payload carries the composite's own facts — mux name, one
reachability entry per child, the declared capability cells and facts,
and the epoch time of the last probe. Every pre-existing ``/state``
field keeps its exact shape and value.

Safety: the mux is an in-process CompositeMux over fake children; no
test here ever spawns a real tmux/zellij/herdr binary.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.mux import Capabilities, CompositeMux, MuxProbe
from herdr_brain.watcher import AgentWatcher, CycleCache


def caps_of(cells, latency: str = "push", spaces: str = "many") -> Capabilities:
    return Capabilities(
        supported=frozenset(cells),
        evidence={cell: f"evidence {cell}" for cell in cells},
        facts={"topology_latency": latency, "spaces": spaces},
    )


class ProbeCountingChild:
    """A port-shaped child double whose probe() counts its own calls."""

    def __init__(self, probe: MuxProbe, caps: Capabilities):
        self._probe = probe
        self._caps = caps
        self.probe_calls = 0

    def probe(self) -> MuxProbe:
        self.probe_calls += 1
        return self._probe

    def capabilities(self) -> Capabilities:
        return self._caps


class FakeTools:
    """Server tools double bound to an injected mux (or none)."""

    def __init__(self, cfg=None, mux=None):
        self._herdr = mux
        self.last_active = None

    def status_payload(self):
        from herdr_brain.tools import status_payload

        return status_payload(None)


def make_app(settings, tools: FakeTools):
    """An app whose BrainTools is bound to the given tools double."""
    original = server_module.BrainTools

    def tools_cls(_cfg):
        return tools

    server_module.BrainTools = tools_cls
    try:
        return server_module.create_app(settings=settings)
    finally:
        server_module.BrainTools = original


def refresh_with(app, tools: FakeTools) -> None:
    """One watcher-cycle refresh, driven deterministically."""
    app.state.mux_state_cache.refresh(
        lambda: server_module._mux_state_snapshot(tools)
    )


@pytest.fixture
def composite():
    up = ProbeCountingChild(
        MuxProbe(True, "herdr CLI answered --help", "herdr=2.1"),
        caps_of(["pane_grid", "ansi_screen"]),
    )
    down = ProbeCountingChild(
        MuxProbe(False, "tmux did not answer: boom"),
        caps_of(["keys"]),
    )
    mux = CompositeMux({"herdr": up, "tmux": down})
    return mux, up, down


# ── /state: additive mux key, cache only ─────────────────────────────────────


def test_state_has_no_mux_key_before_the_first_cycle(settings):
    """Cold cache: /state answers exactly the base shape — no mux key."""
    client = TestClient(make_app(settings, FakeTools(mux=None)))
    body = client.get("/state").json()
    assert "mux" not in body
    assert body == {
        "active": False,
        "pane_id": None,
        "agent": None,
        "agent_status": None,
        "title": None,
        "cwd": None,
        "session_id": None,
        "model": None,
    }


def test_state_carries_mux_facts_from_the_cache(settings, composite):
    """One watcher-cycle refresh later, /state names the mux's own facts."""
    mux, _up, _down = composite
    tools = FakeTools(mux=mux)
    app = make_app(settings, tools)
    refresh_with(app, tools)
    body = TestClient(app).get("/state").json()
    mux_state = body["mux"]
    assert mux_state["name"] == "composite"
    assert mux_state["children"] == [
        {"name": "herdr", "reachable": True},
        {"name": "tmux", "reachable": False},
    ]
    assert mux_state["reachable"] is True  # the aggregate: at least one child answered
    assert "herdr: yes" in mux_state["detail"] and "tmux: no" in mux_state["detail"]
    assert mux_state["capabilities"]["supported"] == ["ansi_screen", "keys", "pane_grid"]
    assert mux_state["capabilities"]["facts"]["children"] == "herdr, tmux"
    assert isinstance(mux_state["last_probe_ts"], float)
    assert mux_state["last_probe_ts"] > 0
    # Existing fields keep their exact shape and value.
    assert body["active"] is False and body["pane_id"] is None and body["model"] is None


def test_request_never_runs_the_probe(settings, composite):
    """The route answers from the cache: reads do not probe the mux."""
    mux, up, down = composite
    tools = FakeTools(mux=mux)
    app = make_app(settings, tools)
    refresh_with(app, tools)
    after_refresh = up.probe_calls + down.probe_calls
    client = TestClient(app)
    for _ in range(3):
        assert client.get("/state").status_code == 200
    assert up.probe_calls + down.probe_calls == after_refresh


# ── the snapshot builder itself ───────────────────────────────────────────────


def test_snapshot_builds_per_child_reachability_and_caps(composite):
    mux, _up, _down = composite
    snap = server_module._mux_state_snapshot(FakeTools(mux=mux))
    assert snap["name"] == "composite"
    assert [child["name"] for child in snap["children"]] == ["herdr", "tmux"]
    assert [child["reachable"] for child in snap["children"]] == [True, False]
    assert snap["capabilities"]["facts"]["origins:pane_grid"] == "herdr"


def test_snapshot_of_a_single_adapter_names_it():
    class PlainAdapter:
        def probe(self):
            return MuxProbe(True, "answered")

        def capabilities(self):
            return caps_of(["keys"], spaces="one")

    snap = server_module._mux_state_snapshot(FakeTools(mux=PlainAdapter()))
    assert snap["name"] == "herdr"  # structural default for a port-shaped double
    assert snap["children"] == [{"name": "herdr", "reachable": True}]
    assert snap["reachable"] is True
    assert snap["capabilities"]["supported"] == ["keys"]


def test_snapshot_builds_nothing_without_mux_or_port():
    assert server_module._mux_state_snapshot(FakeTools(mux=None)) is None
    assert server_module._mux_state_snapshot(FakeTools()) is None

    class HalfPort:  # capabilities without a probe: no fabricated state
        def capabilities(self):
            return caps_of(["keys"])

    assert server_module._mux_state_snapshot(FakeTools(mux=HalfPort())) is None


# ── the watcher cycle owns the refresh ────────────────────────────────────────


def test_watcher_cycle_job_refreshes_the_cache(settings, composite):
    mux, _up, _down = composite
    watcher = AgentWatcher(settings)
    cache = CycleCache()
    watcher.attach_cycle_job(
        lambda: cache.refresh(
            lambda: server_module._mux_state_snapshot(FakeTools(mux=mux))
        )
    )
    watcher.run_cycle_jobs()
    value, stamp = cache.snapshot()
    assert value is not None and value["name"] == "composite"
    assert stamp is not None and stamp > 0


def test_raising_cycle_job_never_breaks_the_others(settings):
    watcher = AgentWatcher(settings)
    seen = []
    watcher.attach_cycle_job(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    watcher.attach_cycle_job(lambda: seen.append(1))
    watcher.run_cycle_jobs()  # must not raise
    assert seen == [1]


def test_cycle_cache_stores_only_dict_results():
    cache = CycleCache()
    assert cache.refresh(lambda: {"ok": True}) is True
    assert cache.refresh(lambda: None) is False  # a builder with nothing to say
    assert cache.refresh(lambda: "not a dict") is False
    assert cache.refresh(lambda: (_ for _ in ()).throw(ValueError("x"))) is False
    value, stamp = cache.snapshot()
    assert value == {"ok": True} and stamp is not None


def test_cycle_cache_snapshot_is_a_consistent_pair():
    cache = CycleCache()
    cache.refresh(lambda: {"n": 1})
    value, stamp = cache.snapshot()
    assert value == {"n": 1} and stamp is not None
