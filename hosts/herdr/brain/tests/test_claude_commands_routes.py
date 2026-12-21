"""HTTP route tests for GET /operator/claude-commands (P132-17b)."""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest
from fastapi.testclient import TestClient

import herdr_brain.claude_commands as cc_module
import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.pairing import PairingStore
from herdr_brain.server import create_app

from tests.conftest import SETTINGS_KWARGS


class _StubWatcher:
    hub = None

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass


class _StubLLM:
    def ask(self, *args, **kwargs):
        return {"text": "ok", "approvals": []}


class _FakeTools:
    def __init__(
        self,
        panes: Optional[dict[str, dict]] = None,
        focused: Optional[SimpleNamespace] = None,
        info_hook=None,
    ) -> None:
        self._panes = panes or {}
        self._focused = focused
        self._info_hook = info_hook
        self.info_calls: list[str] = []
        self.resolve_calls: list[Optional[str]] = []

    def pane_info(self, pane_id: str) -> Optional[dict]:
        self.info_calls.append(pane_id)
        if self._info_hook is not None:
            self._info_hook(pane_id)
        return self._panes.get(pane_id)

    def resolve_target(self, pane_id: Optional[str] = None) -> Optional[SimpleNamespace]:
        self.resolve_calls.append(pane_id)
        if pane_id is None:
            return self._focused
        info = self._panes.get(pane_id)
        if info is None:
            return None
        return SimpleNamespace(
            pane_id=info["pane_id"],
            agent=info.get("agent"),
            cwd=info.get("cwd"),
            session_value=info.get("session_id") or "",
        )


def _write_cmd(root: Path, rel: str, description: str = "", hint: str = "", body: str = "Do it.") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---"]
    if description:
        lines.append(f"description: {description}")
    if hint:
        lines.append(f"argument-hint: {hint}")
    lines.append("---")
    lines.append(body)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _make_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tools: _FakeTools,
    *,
    home_dir: Optional[Path] = None,
):
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    if home_dir is not None:
        monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    settings = Settings(**{**SETTINGS_KWARGS, "state_dir": str(state_dir)})
    app = create_app(
        settings=settings,
        llm_factory=lambda *a, **k: _StubLLM(),
        watcher=_StubWatcher(),
        tts_renderer=lambda *a, **k: b"",
        transcriber=object(),
    )
    return app, state_dir


def test_s1_resolves_cwd_and_harness_server_side_and_ignores_client_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("HERDR_BRAIN_MASK_SECRETS", "1")
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    attacker = tmp_path / "attacker"
    _write_cmd(repo / ".claude" / "commands", "deploy.md", description="Project deploy", hint="<env>")
    _write_cmd(repo / ".claude" / "commands", "leak.md", description="token sk-ant-api03-1234567890abcdefghijklmnop")
    _write_cmd(home / ".claude" / "commands", "deploy.md", description="User deploy", hint="<old>")
    _write_cmd(home / ".claude" / "commands", "shared.md", description="User shared")
    _write_cmd(home / ".codex" / "commands", "codexcmd.md", description="Codex only")
    _write_cmd(attacker / ".claude" / "commands", "evil.md", description="Must never appear")

    tools = _FakeTools(
        panes={
            "w1:p1": {"pane_id": "w1:p1", "agent": "codex", "session_id": "s1", "cwd": str(repo)},
        }
    )
    app, _ = _make_app(tmp_path, monkeypatch, tools, home_dir=home)
    client = TestClient(app)

    res = client.get("/operator/claude-commands", params={"pane_id": "w1:p1", "cwd": str(attacker)})
    assert res.status_code == 200
    body = res.json()
    assert body["pane_id"] == "w1:p1"
    assert body["truncated"] is False
    by_name = {row["name"]: row for row in body["commands"]}
    assert set(by_name.keys()) == {"codexcmd", "deploy", "leak", "shared"}
    assert "evil" not in by_name
    for row in body["commands"]:
        assert set(row.keys()) == {"name", "description", "argument_hint", "scope"}
    assert by_name["deploy"] == {
        "name": "deploy",
        "description": "Project deploy",
        "argument_hint": "<env>",
        "scope": "project",
    }
    assert by_name["shared"]["scope"] == "user"
    assert by_name["codexcmd"]["scope"] == "user"
    assert "sk-ant-api03-" not in by_name["leak"]["description"]
    assert tools.info_calls == ["w1:p1"]


def test_s1_truncated_true_when_hitting_max_commands(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    cmd_root = repo / ".claude" / "commands"
    for i in range(cc_module.MAX_COMMANDS + 5):
        _write_cmd(cmd_root, f"cmd-{i:03d}.md", description=f"d{i}")

    tools = _FakeTools(
        panes={"w1:p1": {"pane_id": "w1:p1", "agent": "claude", "cwd": str(repo)}}
    )
    app, _ = _make_app(tmp_path, monkeypatch, tools, home_dir=home)
    client = TestClient(app)

    res = client.get("/operator/claude-commands", params={"pane_id": "w1:p1"})
    assert res.status_code == 200
    body = res.json()
    assert len(body["commands"]) == cc_module.MAX_COMMANDS
    assert body["truncated"] is True


def test_s2_invalid_control_oversized_or_unknown_pane_id_returns_404_no_echo_no_disk(tmp_path, monkeypatch):
    home = tmp_path / "home"
    discover_calls = []

    def spy_discover(*args, **kwargs):
        discover_calls.append((args, kwargs))
        return []

    monkeypatch.setattr(server_module, "discover_claude_commands", spy_discover)
    tools = _FakeTools(panes={})
    app, _ = _make_app(tmp_path, monkeypatch, tools, home_dir=home)
    client = TestClient(app)

    bad_ids = [
        "nonexistent-secret-pane-xyz",
        "w1:p1\nInjected",
        "w1:p1\x00null",
        "w1:p1\x7fdel",
        "p" * 129,
    ]
    for bad in bad_ids:
        res = client.get("/operator/claude-commands", params={"pane_id": bad})
        assert res.status_code == 404, f"expected 404 for {bad!r}, got {res.status_code}"
        assert res.json().get("detail") == "unknown_pane"
        assert bad not in res.text
    assert discover_calls == []


def test_s2_omitted_pane_id_no_focused_or_empty_cwd_returns_200_empty(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    tools_none = _FakeTools(panes={}, focused=None)
    app_none, _ = _make_app(tmp_path / "a", monkeypatch, tools_none, home_dir=home)
    res_none = TestClient(app_none).get("/operator/claude-commands")
    assert res_none.status_code == 200
    assert res_none.json() == {"commands": [], "pane_id": None, "truncated": False}

    tools_empty_cwd = _FakeTools(
        panes={"w1:p2": {"pane_id": "w1:p2", "agent": "claude", "cwd": None}},
        focused=SimpleNamespace(pane_id="w1:p2", agent="claude", cwd=""),
    )
    app_empty, _ = _make_app(tmp_path / "b", monkeypatch, tools_empty_cwd, home_dir=home)
    c_empty = TestClient(app_empty)
    r1 = c_empty.get("/operator/claude-commands", params={"pane_id": "w1:p2"})
    assert r1.status_code == 200
    assert r1.json() == {"commands": [], "pane_id": "w1:p2", "truncated": False}
    r2 = c_empty.get("/operator/claude-commands", params={"pane_id": ""})
    assert r2.status_code == 200
    assert r2.json() == {"commands": [], "pane_id": "w1:p2", "truncated": False}


def test_s2_unexpected_exception_returns_safe_200_without_leaking_paths(tmp_path, monkeypatch, caplog):
    home = tmp_path / "home"
    repo = tmp_path / "secret-project-path"
    repo.mkdir(parents=True, exist_ok=True)

    def boom(**kwargs):
        raise RuntimeError(f"boom at {repo} with sk-secret-123")

    monkeypatch.setattr(server_module, "discover_claude_commands", boom)
    tools = _FakeTools(
        panes={"w1:p1": {"pane_id": "w1:p1", "agent": "claude", "cwd": str(repo)}}
    )
    app, _ = _make_app(tmp_path, monkeypatch, tools, home_dir=home)
    res = TestClient(app).get("/operator/claude-commands", params={"pane_id": "w1:p1"})
    assert res.status_code == 200
    assert res.json() == {"commands": [], "pane_id": None, "truncated": False}
    assert str(repo) not in res.text
    assert "sk-secret-123" not in res.text
    assert str(repo) not in caplog.text
    assert "sk-secret-123" not in caplog.text


def test_s3_symlink_escape_not_listed_and_cache_reused_thread_safely(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    outside = tmp_path / "outside.md"
    outside.write_text("---\ndescription: SECRET OUTSIDE\n---\nsecret\n", encoding="utf-8")
    cmd_root = repo / ".claude" / "commands"
    _write_cmd(cmd_root, "safe.md", description="Safe command")
    (cmd_root / "escape.md").symlink_to(outside)

    calls = 0
    call_lock = threading.Lock()
    real_discover = cc_module.discover_commands

    def counting_discover(*args, **kwargs):
        nonlocal calls
        with call_lock:
            calls += 1
        return real_discover(*args, **kwargs)

    monkeypatch.setattr(server_module, "discover_claude_commands", counting_discover)
    tools = _FakeTools(
        panes={"w1:p1": {"pane_id": "w1:p1", "agent": "claude", "cwd": str(repo)}}
    )
    app, _ = _make_app(tmp_path, monkeypatch, tools, home_dir=home)
    client = TestClient(app)

    def fetch(_i: int):
        r = client.get("/operator/claude-commands", params={"pane_id": "w1:p1"})
        assert r.status_code == 200
        return r.json()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch, range(8)))

    assert calls == 1
    for body in results:
        names = [row["name"] for row in body["commands"]]
        assert names == ["safe"]
        assert "SECRET OUTSIDE" not in str(body)


def test_s4_device_gate_and_write_methods(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    _write_cmd(repo / ".claude" / "commands", "ping.md", description="Ping")
    tools = _FakeTools(
        panes={"w1:p1": {"pane_id": "w1:p1", "agent": "claude", "cwd": str(repo)}}
    )
    app, state_dir = _make_app(tmp_path, monkeypatch, tools, home_dir=home)
    store = PairingStore(state_dir)
    minted = store.mint()
    status, claimed = store.claim(minted["code"], "phone")
    assert status == "ok"
    token = claimed["token"]

    client = TestClient(app)
    r_unpaired = client.get("/operator/claude-commands", params={"pane_id": "w1:p1"})
    assert r_unpaired.status_code == 403
    assert r_unpaired.json().get("detail") == "dispositivo no emparejado"

    r_ok = client.get(
        "/operator/claude-commands",
        params={"pane_id": "w1:p1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_ok.status_code == 200
    assert [row["name"] for row in r_ok.json()["commands"]] == ["ping"]

    headers = {"Authorization": f"Bearer {token}", "Origin": "http://testserver"}
    for method in ("POST", "PUT", "DELETE"):
        r_method = client.request(method, "/operator/claude-commands", headers=headers)
        assert r_method.status_code == 405


def test_s5_runs_off_event_loop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    _write_cmd(repo / ".claude" / "commands", "ok.md", description="Ok")
    loop_thread_id = None
    worker_thread_ids: list[int] = []

    def hook(_pane_id: str) -> None:
        worker_thread_ids.append(threading.get_ident())
        time.sleep(0.05)

    tools = _FakeTools(
        panes={"w1:p1": {"pane_id": "w1:p1", "agent": "claude", "cwd": str(repo)}},
        info_hook=hook,
    )
    app, _ = _make_app(tmp_path, monkeypatch, tools, home_dir=home)

    async def probe():
        nonlocal loop_thread_id
        loop_thread_id = threading.get_ident()
        route = next(
            r for r in app.routes if getattr(r, "path", None) == "/operator/claude-commands"
        )
        return await route.endpoint(pane_id="w1:p1")

    res = asyncio.run(probe())
    assert [row["name"] for row in res["commands"]] == ["ok"]
    assert worker_thread_ids
    assert loop_thread_id not in worker_thread_ids
