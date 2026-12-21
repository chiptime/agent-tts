"""Tests for P132-31 mux CRUD HTTP routes (tab/pane close & rename).

Covers:
- S1: all 4 routes require write-level access (Origin + paired device);
  missing token/Origin -> 401/403; GET/PUT/DELETE -> 405 and never execute.
- S2: audit entries (tab.close, tab.rename, pane.close, pane.rename) record
  outcome, device, and label length (chars), NEVER raw label content and
  NEVER unresolved secret-shaped IDs (verified under audit_content="none").
- S3: POST /tab/{id}/rename rejects empty/whitespace/null/control/oversized
  labels with 422 and zero input echo; POST /pane/{id}/rename accepts
  label: null to clear and rejects invalid types/control chars with 422.
- S4: closing a nonexistent tab or pane returns idempotent 404; unsupported
  mux capability returns honest 501 (no 500, no traceback); unreachable /
  mux failure returns 502 without exc_info leak.
- S5: after close, the row disappears immediately from the next GET /herd;
  mux calls run off the event loop via asyncio.to_thread.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo, HerdrError
from herdr_brain.mux import MuxRefusal
from herdr_brain.operator_config import OperatorConfig
from herdr_brain.server import create_app
from herdr_brain.tools import BrainTools
from tests.conftest import SETTINGS_KWARGS
from tests.test_session_routes import pair_device


class _FakeMux:
    """In-memory mux double implementing the P132-30 CRUD surface."""

    def __init__(self, *, panes=None, tabs=None, unsupported=(), fail_with=None, accept_clear=False):
        self.panes = dict(panes or {})
        self.tabs = dict(tabs or {})
        self.unsupported = set(unsupported)
        self.fail_with = fail_with
        self.accept_clear = accept_clear
        self.calls: list[tuple] = []

    def list_agents(self) -> list[AgentInfo]:
        return list(self.panes.values())

    def active_agent(self):
        return next(iter(self.panes.values()), None)

    def _maybe_raise(self, op: str):
        if op in self.unsupported:
            raise MuxRefusal("unsupported", op, f"{op} is not supported by fake mux")
        if self.fail_with is not None:
            raise self.fail_with

    def rename_tab(self, tab_id: str, label: str) -> None:
        self.calls.append(("rename_tab", tab_id, label))
        self._maybe_raise("rename_tab")
        if tab_id not in self.tabs:
            raise MuxRefusal("gone", "rename_tab", f"tab {tab_id} not found")
        self.tabs[tab_id] = label

    def close_tab(self, tab_id: str) -> None:
        self.calls.append(("close_tab", tab_id))
        self._maybe_raise("close_tab")
        if tab_id not in self.tabs:
            raise MuxRefusal("gone", "close_tab", f"tab {tab_id} not found")
        del self.tabs[tab_id]
        for pid in [k for k, v in self.panes.items() if v.title == f"tab:{tab_id}"]:
            del self.panes[pid]

    def rename_pane(self, pane_id: str, label: str) -> None:
        self.calls.append(("rename_pane", pane_id, label))
        self._maybe_raise("rename_pane")
        if pane_id not in self.panes:
            raise MuxRefusal("gone", "rename_pane", f"pane {pane_id} not found")
        if not label and not self.accept_clear:
            raise MuxRefusal("refused", "rename_pane", "refusing an empty label")
        agent = self.panes[pane_id]
        self.panes[pane_id] = AgentInfo(
            pane_id=agent.pane_id,
            agent=agent.agent,
            status=agent.status,
            session_kind=agent.session_kind,
            session_value=agent.session_value,
            cwd=agent.cwd,
            title=label,
            focused=agent.focused,
        )

    def close_pane(self, pane_id: str) -> None:
        self.calls.append(("close_pane", pane_id))
        self._maybe_raise("close_pane")
        if pane_id not in self.panes:
            raise MuxRefusal("gone", "close_pane", f"pane {pane_id} not found")
        del self.panes[pane_id]


def _agent(pane_id: str, title: str = "work") -> AgentInfo:
    return AgentInfo(
        pane_id=pane_id,
        agent="claude",
        status="idle",
        session_kind="",
        session_value="",
        cwd="/tmp/repo",
        title=title,
        focused=False,
    )


def _make_app(
    tmp_path: Path,
    monkeypatch,
    *,
    mux=None,
    audit_content: str = "none",
    allow_any_host: bool = False,
):
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir(exist_ok=True)
    state_dir = tmp_path / "state"
    state_dir.mkdir(exist_ok=True)
    settings = Settings(
        **{
            **SETTINGS_KWARGS,
            "state_dir": state_dir,
            "audio_dir": tmp_path / "audio",
            "audit_content": audit_content,
            "allow_any_host": allow_any_host,
        }
    )
    fake_mux = mux if mux is not None else _FakeMux(
        panes={"pane-1": _agent("pane-1", title="tab:tab-1")},
        tabs={"tab-1": "Tab One"},
    )
    tools = BrainTools(settings, herdr=fake_mux)
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    app = create_app(
        settings=settings,
        operator_config=OperatorConfig(config_dir=cfg_dir),
    )
    return app, state_dir, fake_mux


def _audit_lines(state_dir: Path) -> list[dict]:
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# ── S1: Auth gate & HTTP methods ─────────────────────────────────────────────


class TestMuxCrudAuthAndMethods:
    @pytest.mark.parametrize(
        "path,body",
        [
            ("/tab/tab-1/close", None),
            ("/tab/tab-1/rename", {"label": "Renamed"}),
            ("/pane/pane-1/close", None),
            ("/pane/pane-1/rename", {"label": "Renamed"}),
        ],
    )
    def test_requires_device_token_when_pairing_enforced(self, tmp_path, monkeypatch, path, body):
        app, state_dir, mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app, base_url="http://localhost")
        token = pair_device(client, state_dir, "phone-a")

        # No token -> 403
        resp = client.post(
            path,
            json=body,
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code in (401, 403)
        assert mux.calls == []

        # Remote host without Origin -> 403 even with valid token
        resp = client.post(
            path,
            json=body,
            headers={
                "host": "node.tail1234.ts.net",
                "authorization": f"Bearer {token}",
            },
        )
        assert resp.status_code == 403
        assert mux.calls == []

        # Valid token + same-origin -> 200
        resp = client.post(
            path,
            json=body,
            headers={
                "host": "node.tail1234.ts.net",
                "origin": "https://node.tail1234.ts.net",
                "authorization": f"Bearer {token}",
            },
        )
        assert resp.status_code == 200

    @pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
    @pytest.mark.parametrize(
        "path",
        [
            "/tab/tab-1/close",
            "/tab/tab-1/rename",
            "/pane/pane-1/close",
            "/pane/pane-1/rename",
        ],
    )
    def test_disallowed_methods_return_405_and_never_execute(self, tmp_path, monkeypatch, method, path):
        app, _state_dir, mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app, base_url="http://localhost")
        resp = client.request(method, path)
        # GET falls through to the root StaticFiles mount (404); PUT/DELETE hit 405.
        assert resp.status_code == (404 if method == "GET" else 405)
        assert mux.calls == []


# ── S2: Audit (no raw label, no unresolved secret IDs) ───────────────────────


class TestMuxCrudAudit:
    def test_audit_records_outcome_device_chars_and_resolved_id_under_none(self, tmp_path, monkeypatch):
        secret_label = "sk-ant-api03-SUPERSECRETVALUE123456"
        app, state_dir, _mux = _make_app(tmp_path, monkeypatch, audit_content="none")
        client = TestClient(app, base_url="http://localhost")
        token = pair_device(client, state_dir, "my-phone")
        headers = {
            "host": "localhost",
            "origin": "http://localhost",
            "authorization": f"Bearer {token}",
        }

        assert client.post("/tab/tab-1/rename", json={"label": secret_label}, headers=headers).status_code == 200
        assert client.post("/pane/pane-1/rename", json={"label": secret_label}, headers=headers).status_code == 200
        assert client.post("/pane/pane-1/close", headers=headers).status_code == 200
        assert client.post("/tab/tab-1/close", headers=headers).status_code == 200

        raw = (state_dir / "audit.log").read_text(encoding="utf-8")
        assert secret_label not in raw

        lines = [
            line for line in _audit_lines(state_dir)
            if line["action"].startswith(("tab.", "pane."))
        ]
        by_action = {line["action"]: line for line in lines}
        assert set(by_action) == {"tab.rename", "pane.rename", "pane.close", "tab.close"}

        for action, line in by_action.items():
            assert line["device"] == "my-phone"
            assert line["detail"]["outcome"] == "ok"

        assert by_action["tab.rename"]["detail"]["chars"] == len(secret_label)
        assert by_action["tab.rename"]["detail"]["tab_id"] == "tab-1"
        assert by_action["tab.close"]["detail"]["tab_id"] == "tab-1"
        assert by_action["pane.rename"]["detail"]["chars"] == len(secret_label)
        assert by_action["pane.rename"]["pane_id"] == "pane-1"
        assert by_action["pane.close"]["pane_id"] == "pane-1"

    def test_audit_omits_unresolved_secret_shaped_ids(self, tmp_path, monkeypatch):
        bogus_tab = "ghp_BOGUSTABSECRET999999999"
        bogus_pane = "sk-ant-BOGUSPANESECRET888888"
        app, state_dir, _mux = _make_app(tmp_path, monkeypatch, audit_content="none")
        client = TestClient(app)
        headers = {"host": "localhost", "origin": "http://localhost"}

        assert client.post(f"/tab/{bogus_tab}/close", headers=headers).status_code == 404
        assert client.post(f"/tab/{bogus_tab}/rename", json={"label": "ok"}, headers=headers).status_code == 404
        assert client.post(f"/pane/{bogus_pane}/close", headers=headers).status_code == 404
        assert client.post(f"/pane/{bogus_pane}/rename", json={"label": "ok"}, headers=headers).status_code == 404

        # Invalid body with secret-shaped IDs too
        assert client.post(f"/tab/{bogus_tab}/rename", json={"label": ""}, headers=headers).status_code == 422
        assert client.post(f"/pane/{bogus_pane}/rename", json={"label": 123}, headers=headers).status_code == 422

        raw = (state_dir / "audit.log").read_text(encoding="utf-8")
        assert bogus_tab not in raw
        assert bogus_pane not in raw


# ── S3: Validation & C5 no-echo ──────────────────────────────────────────────


class TestMuxCrudValidation:
    @pytest.mark.parametrize(
        "bad_body",
        [
            {"label": ""},
            {"label": "   \t "},
            {"label": None},
            {"label": 123},
            {"label": True},
            {"label": ["a"]},
            {"label": "bad\x00name"},
            {"label": "bad\nname"},
            {"label": "x" * 201},
            {"label": "ok", "extra": "sk-secret-extra"},
            {},
        ],
    )
    def test_tab_rename_rejects_invalid_label_without_echo(self, tmp_path, monkeypatch, bad_body):
        app, _state_dir, mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app)
        resp = client.post(
            "/tab/tab-1/rename",
            json=bad_body,
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 422
        assert mux.calls == []
        body_text = resp.text
        assert "sk-secret-extra" not in body_text
        assert "bad\\nname" not in body_text
        assert "input" not in resp.json()

    def test_tab_rename_rejects_malformed_json_without_echo(self, tmp_path, monkeypatch):
        app, _state_dir, mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app)
        secret = "sk-ant-raw-broken-json"
        resp = client.post(
            "/tab/tab-1/rename",
            content=f"{{\"label\": \"{secret}",
            headers={"host": "localhost", "origin": "http://localhost", "content-type": "application/json"},
        )
        assert resp.status_code == 422
        assert mux.calls == []
        assert secret not in resp.text

    def test_pane_rename_accepts_null_to_clear_when_mux_supports_it(self, tmp_path, monkeypatch):
        mux = _FakeMux(panes={"pane-1": _agent("pane-1", title="Old")}, accept_clear=True)
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux, audit_content="none")
        client = TestClient(app)
        resp = client.post(
            "/pane/pane-1/rename",
            json={"label": None},
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "pane_id": "pane-1", "label": None}
        assert mux.calls == [("rename_pane", "pane-1", "")]
        line = _audit_lines(state_dir)[-1]
        assert line["action"] == "pane.rename"
        assert line["detail"]["outcome"] == "ok"
        assert line["detail"]["chars"] == 0
        assert line["pane_id"] == "pane-1"

    def test_pane_rename_null_returns_honest_501_when_adapter_refuses_clear(self, tmp_path, monkeypatch):
        mux = _FakeMux(panes={"pane-1": _agent("pane-1", title="Old")}, accept_clear=False)
        app, _state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux)
        client = TestClient(app)
        resp = client.post(
            "/pane/pane-1/rename",
            json={"label": None},
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 501
        assert resp.json()["detail"] == "clear_unsupported"

    @pytest.mark.parametrize(
        "bad_body",
        [
            {"label": ""},
            {"label": "   "},
            {"label": 42},
            {"label": False},
            {"label": "bad\x1bname"},
            {"label": "y" * 201},
            {},
        ],
    )
    def test_pane_rename_rejects_invalid_types_and_control_chars(self, tmp_path, monkeypatch, bad_body):
        app, _state_dir, mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app)
        resp = client.post(
            "/pane/pane-1/rename",
            json=bad_body,
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 422
        assert mux.calls == []

    def test_oversized_or_control_id_rejected_without_echo(self, tmp_path, monkeypatch):
        app, state_dir, mux = _make_app(tmp_path, monkeypatch, audit_content="none")
        client = TestClient(app)
        long_id = "sk-long-" + "a" * 130
        resp = client.post(
            f"/tab/{long_id}/close",
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 422
        assert long_id not in resp.text
        assert long_id not in (state_dir / "audit.log").read_text(encoding="utf-8")
        assert mux.calls == []


# ── S4: Idempotent 404, unsupported 501, mux error 502 ──────────────────────


class TestMuxCrudErrors:
    def test_close_nonexistent_tab_and_pane_return_idempotent_404(self, tmp_path, monkeypatch):
        app, _state_dir, _mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app)
        headers = {"host": "localhost", "origin": "http://localhost"}

        # First close succeeds, second close is idempotent 404
        assert client.post("/pane/pane-1/close", headers=headers).status_code == 200
        assert client.post("/pane/pane-1/close", headers=headers).status_code == 404

        assert client.post("/tab/tab-1/close", headers=headers).status_code == 200
        assert client.post("/tab/tab-1/close", headers=headers).status_code == 404

    @pytest.mark.parametrize(
        "op,path,body",
        [
            ("close_tab", "/tab/tab-1/close", None),
            ("rename_tab", "/tab/tab-1/rename", {"label": "X"}),
            ("close_pane", "/pane/pane-1/close", None),
            ("rename_pane", "/pane/pane-1/rename", {"label": "X"}),
        ],
    )
    def test_unsupported_capability_returns_honest_501(self, tmp_path, monkeypatch, op, path, body):
        mux = _FakeMux(
            panes={"pane-1": _agent("pane-1")},
            tabs={"tab-1": "Tab"},
            unsupported=(op,),
        )
        app, _state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux)
        client = TestClient(app)
        resp = client.post(
            path,
            json=body,
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 501
        assert "Traceback" not in resp.text

    def test_mux_unreachable_returns_502_without_traceback(self, tmp_path, monkeypatch):
        mux = _FakeMux(
            panes={"pane-1": _agent("pane-1")},
            tabs={"tab-1": "Tab"},
            fail_with=MuxRefusal("unreachable", "close_tab", "socket down"),
        )
        app, _state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux)
        client = TestClient(app)
        resp = client.post(
            "/tab/tab-1/close",
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 502
        assert "Traceback" not in resp.text

    def test_plain_herdr_error_not_found_maps_to_404(self, tmp_path, monkeypatch):
        mux = _FakeMux(
            panes={"pane-1": _agent("pane-1")},
            tabs={"tab-1": "Tab"},
            fail_with=HerdrError("tab not found: tab-1"),
        )
        app, _state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux)
        client = TestClient(app)
        resp = client.post(
            "/tab/tab-1/close",
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 404


# ── S5: Immediate GET /herd reflection & off-event-loop execution ────────────


class TestMuxCrudHerdAndOffload:
    def test_close_pane_immediately_removes_row_from_next_herd(self, tmp_path, monkeypatch):
        mux = _FakeMux(
            panes={"pane-1": _agent("pane-1"), "pane-2": _agent("pane-2")},
            tabs={"tab-1": "Tab"},
        )
        app, _state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux)
        client = TestClient(app, base_url="http://localhost")
        headers = {"host": "localhost", "origin": "http://localhost"}

        before_ids = [row["pane_id"] for row in client.get("/herd").json()]
        assert set(before_ids) == {"pane-1", "pane-2"}

        assert client.post("/pane/pane-1/close", headers=headers).status_code == 200

        after_ids = [row["pane_id"] for row in client.get("/herd").json()]
        assert after_ids == ["pane-2"]

    def test_close_tab_immediately_removes_its_panes_from_next_herd(self, tmp_path, monkeypatch):
        mux = _FakeMux(
            panes={"pane-1": _agent("pane-1", title="tab:tab-1"), "pane-2": _agent("pane-2", title="tab:tab-2")},
            tabs={"tab-1": "One", "tab-2": "Two"},
        )
        app, _state_dir, _ = _make_app(tmp_path, monkeypatch, mux=mux)
        client = TestClient(app, base_url="http://localhost")
        headers = {"host": "localhost", "origin": "http://localhost"}

        assert client.post("/tab/tab-1/close", headers=headers).status_code == 200
        after_ids = [row["pane_id"] for row in client.get("/herd").json()]
        assert after_ids == ["pane-2"]

    def test_mux_calls_are_offloaded_via_asyncio_to_thread(self, tmp_path, monkeypatch):
        app, _state_dir, _mux = _make_app(tmp_path, monkeypatch)
        client = TestClient(app)
        real_to_thread = asyncio.to_thread
        offloaded: list[str] = []

        async def _spy(func, /, *args, **kwargs):
            offloaded.append(getattr(func, "__name__", repr(func)))
            return await real_to_thread(func, *args, **kwargs)

        with patch("herdr_brain.server.asyncio.to_thread", side_effect=_spy):
            resp = client.post(
                "/tab/tab-1/rename",
                json={"label": "Next"},
                headers={"host": "localhost", "origin": "http://localhost"},
            )
        assert resp.status_code == 200
        assert "rename_tab" in offloaded
