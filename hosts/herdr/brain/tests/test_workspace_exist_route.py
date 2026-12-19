"""POST /workspace/exist route (P132-22 S4/S5).

The REST wiring of the P132-40 fail-closed helper: which of ≤64
requested relative paths name a real file/dir under one pane's
workspace root. Nothing is ever opened; more than MAX_EXIST_PATHS is
HTTP 400; an unavailable pane answers {"exists": []} with HTTP 200,
never a 500; the route rides the ordinary device-gated READ class (no
device-exempt entry) and remote crew panes refuse honestly like every
other /workspace/* surface (fail-closed until P132-29).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from herdr_brain import pairing
from herdr_brain import server as server_module
from herdr_brain.config import Settings
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK, FakeTools

NOT_PAIRED = "dispositivo no emparejado"


class StubTools:
    def __init__(self, agent=None, error=None):
        self._agent = agent
        self._error = error

    def resolve_target(self, pane_id=None):
        if self._error is not None:
            raise self._error
        return self._agent

    def pane_info(self, pane_id=None):
        # crew_remote_peer consults this for host-shaped local ids
        # (w1:p9): a REAL local pane answers its AgentInfo ("genuinely
        # local", no crew routing); an unknown id answers None, which
        # the peer resolver treats as an unroutable crew host.
        if self._agent is not None and pane_id == self._agent.pane_id:
            return self._agent
        return None


def make_agent(cwd, pane_id="w1:p9"):
    from herdr_brain.herdr import AgentInfo

    return AgentInfo(
        pane_id=pane_id,
        agent="opencode",
        status="idle",
        session_kind="id",
        session_value="ses_x",
        cwd=cwd,
        title="OpenCode",
        focused=True,
    )


def make_client(tmp_path, monkeypatch, tools, *, crew=None, allow_any_host=True):
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    kwargs = {
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / "state"),
        "audio_dir": str(tmp_path / "audio"),
        "allow_any_host": allow_any_host,
    }
    app = create_app(settings=Settings(**kwargs), crew=crew)
    return TestClient(app, base_url=LOOPBACK)


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    (root / "b.txt").write_text("b\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    return root


class RemotePeerGateway:
    """Duck-typed gateway: one pane id routes to an enrolled peer."""

    def route_pane(self, pane_id):
        return "host-b" if pane_id == "other:p1" else None


# ── S4: the happy paths ──────────────────────────────────────────────────────


class TestExistRoute:
    def test_s4_returns_existing_paths_in_requested_order(
        self, tmp_path, monkeypatch, ws
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.post(
            "/workspace/exist",
            params={"pane_id": "w1:p9"},
            json={"paths": ["b.txt", "missing.txt", "b.txt", "src", "src/main.py"]},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is True
        assert body["pane_id"] == "w1:p9"
        assert body["exists"] == ["b.txt", "src", "src/main.py"]

    def test_s4_empty_paths_is_a_clean_empty_answer(
        self, tmp_path, monkeypatch, ws
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.post(
            "/workspace/exist", params={"pane_id": "w1:p9"}, json={"paths": []}
        )
        assert resp.status_code == 200
        assert resp.json()["exists"] == []

    def test_s4_over_64_paths_is_http_400(self, tmp_path, monkeypatch, ws):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.post(
            "/workspace/exist",
            params={"pane_id": "w1:p9"},
            json={"paths": [f"f_{i}.txt" for i in range(65)]},
        )
        assert resp.status_code == 400

    def test_s4_exactly_64_paths_is_http_200(self, tmp_path, monkeypatch, ws):
        (ws / "f_0.txt").write_text("x", encoding="utf-8")
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.post(
            "/workspace/exist",
            params={"pane_id": "w1:p9"},
            json={"paths": [f"f_{i}.txt" for i in range(64)]},
        )
        assert resp.status_code == 200
        assert resp.json()["exists"] == ["f_0.txt"]

    def test_s4_paths_must_be_a_list_of_strings(
        self, tmp_path, monkeypatch, ws
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.post(
            "/workspace/exist", params={"pane_id": "w1:p9"}, json={"paths": "b.txt"}
        )
        assert resp.status_code == 422

    def test_s4_unavailable_pane_is_200_with_empty_exists_never_500(
        self, tmp_path, monkeypatch
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(None))
        resp = client.post(
            "/workspace/exist",
            params={"pane_id": "gone:p1"},
            json={"paths": ["b.txt"]},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert body["exists"] == []

    def test_s4_pane_without_cwd_is_200_with_empty_exists(
        self, tmp_path, monkeypatch
    ):
        client = make_client(
            tmp_path, monkeypatch, StubTools(make_agent("", pane_id="w2:p1"))
        )
        resp = client.post(
            "/workspace/exist", params={"pane_id": "w2:p1"}, json={"paths": ["b.txt"]}
        )
        assert resp.status_code == 200
        assert resp.json()["exists"] == []


# ── S4: device auth ──────────────────────────────────────────────────────────


def pair_device(client, state_dir, label="phone"):
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


class TestExistDeviceGate:
    def test_s4_unpaired_client_gets_the_same_403_as_workspace_tree(
        self, tmp_path, monkeypatch
    ):
        client = make_client(
            tmp_path, monkeypatch, FakeTools, allow_any_host=False
        )
        token = pair_device(client, tmp_path / "state")
        assert token
        exist = client.post("/workspace/exist", json={"paths": ["b.txt"]})
        tree = client.get("/workspace/tree")
        assert exist.status_code == 403
        assert tree.status_code == 403
        assert exist.json()["detail"] == NOT_PAIRED == tree.json()["detail"]

    def test_s4_paired_device_token_passes(self, tmp_path, monkeypatch, ws):
        tools = StubTools(make_agent(str(ws)))
        client = make_client(tmp_path, monkeypatch, tools, allow_any_host=False)
        token = pair_device(client, tmp_path / "state")
        resp = client.post(
            "/workspace/exist",
            params={"pane_id": "w1:p9"},
            json={"paths": ["b.txt"]},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["exists"] == ["b.txt"]

    def test_s4_route_classifies_as_a_device_gated_read(self):
        from herdr_brain.access import classify, is_device_exempt

        assert classify("POST", "/workspace/exist") == "read"
        assert not is_device_exempt("POST", "/workspace/exist")


# ── S5: remote crew panes refuse honestly (fail-closed) ──────────────────────


class TestRemoteCrewRefusal:
    def test_s5_remote_pane_refuses_on_exist_and_every_workspace_read(
        self, tmp_path, monkeypatch, ws
    ):
        client = make_client(
            tmp_path,
            monkeypatch,
            StubTools(make_agent(str(ws))),
            crew=RemotePeerGateway(),
        )
        exist = client.post(
            "/workspace/exist",
            params={"pane_id": "other:p1"},
            json={"paths": ["b.txt"]},
        )
        assert exist.status_code == 200
        body = exist.json()
        assert body["available"] is False
        assert body["exists"] == []
        assert "local-only" in body["error"]
        for route in ("/workspace/tree", "/workspace/file", "/workspace/changes"):
            resp = client.get(route, params={"pane_id": "other:p1"})
            assert resp.status_code == 200
            assert resp.json()["available"] is False
            assert "local-only" in resp.json()["error"]

    def test_s5_local_panes_still_work_alongside_a_crew_gateway(
        self, tmp_path, monkeypatch, ws
    ):
        client = make_client(
            tmp_path,
            monkeypatch,
            StubTools(make_agent(str(ws))),
            crew=RemotePeerGateway(),
        )
        resp = client.post(
            "/workspace/exist",
            params={"pane_id": "w1:p9"},
            json={"paths": ["b.txt"]},
        )
        assert resp.status_code == 200
        assert resp.json()["exists"] == ["b.txt"]
