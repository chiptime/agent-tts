"""Tests for P132-33b worktree HTTP routes & receipts (Q18).

Covers:
- S1: GET /session/worktree/plan is 100% read-only (zero dirs/branches
  created on disk), returns valid plan or typed Q18 refusal reason on
  HTTP 200, and is device-gated as a read.
- S2: POST /session/worktree refuses with typed status codes (422/409):
  sent ``..``, symlink escape, outside (a)∪(b), ``/tmp``, inside repo,
  invalid branch, existing foreign folder, empty roots, unknown
  harness/workspace_id, and malformed JSON bodies (422 with zero echo of
  raw client values/secrets).
- S3: half-done recovery over HTTP: 2nd POST (no receipt) for the same
  target+branch returns 200 with ``existed: true`` without re-running
  ``git worktree add``.
- S4: idempotent ``request_id`` via ``launch_receipts.launch_once``
  (namespaced ``worktree:<id>`` so it never collides with
  ``/session/new``): replays the first successful response with one
  creation/session/audit line; a failure remains retryable.
- S5: optional ``harness`` launches the agent inside the created
  worktree (``cwd == target``) via ``tools.create_session`` (zero client
  argv), records ``sent_log``, returns 502 on launch error, and audits
  ``session.worktree`` (device, outcome, existed, harness, pane_id,
  chars lengths only — surviving ``audit_content="none"``).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import worktree_service as wts
from herdr_brain.config import Settings
from herdr_brain.herdr import WorkspaceInfo
from herdr_brain.operator_config import OperatorConfig
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_session_routes import SessionTools, pair_device, roots_toml


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "git",
            "-c", "user.email=test@example.com",
            "-c", "user.name=test",
            *args,
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def rr(tmp_path: Path) -> SimpleNamespace:
    root = (tmp_path / "roots" / "main").resolve()
    root.mkdir(parents=True)
    repo = root / "proj"
    repo.mkdir()
    assert _git("init", "-b", "main", cwd=repo).returncode == 0
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    assert _git("add", ".", cwd=repo).returncode == 0
    assert _git("commit", "-m", "init", cwd=repo).returncode == 0
    return SimpleNamespace(root=root, repo=repo, roots=[root])


@pytest.fixture
def sandbox_tmp_prefix(tmp_path: Path, monkeypatch):
    """Point TMP_FORBIDDEN at a sentinel so pytest's tmp_path works for
    happy-path tests while test_real_tmp_refused pins the real default."""
    monkeypatch.setattr(wts, "TMP_FORBIDDEN", (str(tmp_path / "forbidden-tmp"),))


def _make_app(
    tmp_path: Path,
    monkeypatch,
    *,
    roots: list[Path] | None = None,
    workspaces: list[WorkspaceInfo] | None = None,
    audit_content: str = "preview",
    allow_any_host: bool = True,
):
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    if roots is not None:
        (cfg_dir / "roots.toml").write_text(roots_toml(*roots), encoding="utf-8")
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        **{
            **SETTINGS_KWARGS,
            "state_dir": state_dir,
            "audio_dir": tmp_path / "audio",
            "audit_content": audit_content,
            "allow_any_host": allow_any_host,
        }
    )
    tools = SessionTools(workspaces=workspaces or [])
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    app = create_app(
        settings=settings,
        operator_config=OperatorConfig(config_dir=cfg_dir),
    )
    return app, state_dir, tools


def _audit_lines(state_dir: Path) -> list[dict]:
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def _refs_snapshot(repo: Path) -> str:
    return _git("for-each-ref", cwd=repo).stdout


def _worktrees_snapshot(repo: Path) -> str:
    return _git("worktree", "list", "--porcelain", cwd=repo).stdout


# ── S1: GET /session/worktree/plan ───────────────────────────────────────────


class TestWorktreePlanRoute:
    def test_plan_is_read_only_and_returns_sibling_target(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        refs_before = _refs_snapshot(rr.repo)
        wt_before = _worktrees_snapshot(rr.repo)
        sibling_dir = rr.root / "proj-worktrees"
        assert not sibling_dir.exists()

        resp = client.get(
            "/session/worktree/plan",
            params={"cwd": str(rr.repo), "branch": "feat/demo"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["repo_root"] == str(rr.repo)
        assert body["default_branch"] == "main"
        assert body["current_branch"] == "main"
        assert body["branch"] == "feat/demo"
        assert body["target"] == str(sibling_dir / "feat-demo")
        assert body["reason"] is None
        assert body["detail"] is None

        # Strictly read-only on disk and in git refs.
        assert not sibling_dir.exists()
        assert _refs_snapshot(rr.repo) == refs_before
        assert _worktrees_snapshot(rr.repo) == wt_before

    def test_plan_accepts_parent_and_folder_alias(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        explicit = rr.root / "custom"
        explicit.mkdir()
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        for key in ("parent", "folder"):
            resp = client.get(
                "/session/worktree/plan",
                params={"cwd": str(rr.repo), "branch": "feat/x", key: str(explicit)},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["ok"] is True
            assert body["target"] == str(explicit / "feat-x")

    def test_plan_returns_200_typed_refusal_never_500(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        resp = client.get(
            "/session/worktree/plan",
            params={"cwd": str(rr.repo), "branch": "bad branch name"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is False
        assert body["reason"] == wts.INVALID_BRANCH
        assert "Traceback" not in resp.text

    def test_plan_requires_paired_device_when_enforced(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)
        token = pair_device(client, state_dir, "phone-a")

        denied = client.get(
            "/session/worktree/plan",
            params={"cwd": str(rr.repo), "branch": "feat/demo"},
        )
        assert denied.status_code == 403

        allowed = client.get(
            "/session/worktree/plan",
            params={"cwd": str(rr.repo), "branch": "feat/demo"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["ok"] is True


# ── S2: POST /session/worktree typed refusals & no secret echo ───────────────


class TestWorktreeRefusals:
    def test_refuses_dotdot_symlink_outside_tmp_in_repo_branch_foreign(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        outside = (tmp_path / "outside").resolve()
        outside.mkdir()
        link = rr.root / "escape"
        link.symlink_to(outside)

        foreign = rr.root / "proj-worktrees" / "feat-foreign"
        foreign.mkdir(parents=True)

        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        cases = [
            (
                {"cwd": str(rr.repo), "branch": "feat/dotdot", "parent": str(rr.root / "a" / ".." / "b")},
                422,
                wts.FOLDER_INVALID,
            ),
            (
                {"cwd": str(rr.repo), "branch": "feat/link", "parent": str(link)},
                422,
                wts.FOLDER_LINK,
            ),
            (
                {"cwd": str(rr.repo), "branch": "feat/out", "parent": str(outside)},
                422,
                wts.FOLDER_OUTSIDE_ROOTS,
            ),
            (
                {"cwd": str(rr.repo), "branch": "feat/inrepo", "parent": str(rr.repo)},
                422,
                wts.FOLDER_IN_REPO,
            ),
            (
                {"cwd": str(rr.repo), "branch": "bad branch"},
                422,
                wts.INVALID_BRANCH,
            ),
            (
                {"cwd": str(rr.repo), "branch": "feat/foreign"},
                409,
                wts.TARGET_EXISTS,
            ),
        ]
        for payload, expected_status, expected_reason in cases:
            resp = client.post("/session/worktree", json=payload)
            assert resp.status_code == expected_status, (payload, resp.text)
            assert resp.json()["detail"] == expected_reason

        # Every refusal was audited as session.worktree.
        lines = _audit_lines(state_dir)
        assert len(lines) == len(cases)
        assert all(row["action"] == "session.worktree" for row in lines)

    def test_real_tmp_refused_with_default_policy(self, tmp_path, monkeypatch, rr):
        # Production TMP_FORBIDDEN is intact (no sandbox_tmp_prefix fixture).
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=[Path("/tmp"), rr.root])
        client = TestClient(app)

        resp = client.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/tmp", "parent": "/tmp"},
        )
        assert resp.status_code == 422
        assert resp.json()["detail"] == wts.FOLDER_TMP

    def test_preflight_refuses_empty_roots_unknown_harness_and_workspace(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        # Empty roots
        app_empty, state_empty, tools_empty = _make_app(tmp_path / "e", monkeypatch, roots=None)
        c_empty = TestClient(app_empty)
        r_empty = c_empty.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/no-roots"},
        )
        assert r_empty.status_code == 422
        assert r_empty.json()["detail"] == "roots_unconfigured"
        assert not (rr.root / "proj-worktrees").exists()
        assert tools_empty.calls == []
        assert _audit_lines(state_empty)[-1]["detail"]["outcome"] == "roots_unconfigured"

        # Unknown harness & unknown workspace — neither creates a worktree on disk!
        ws = WorkspaceInfo(workspace_id="ws-1", label="Main", number=1, focused=True)
        app, state_dir, tools = _make_app(
            tmp_path / "w", monkeypatch, roots=rr.roots, workspaces=[ws]
        )
        client = TestClient(app)

        r_h = client.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/bad-h", "harness": "nope-cli"},
        )
        assert r_h.status_code == 422
        assert r_h.json()["detail"] == "unknown_harness"
        assert not (rr.root / "proj-worktrees").exists()
        assert tools.calls == []

        r_ws = client.post(
            "/session/worktree",
            json={
                "cwd": str(rr.repo),
                "branch": "feat/bad-ws",
                "harness": "claude",
                "workspace_id": "ws-missing",
            },
        )
        assert r_ws.status_code == 422
        assert r_ws.json()["detail"] == "unknown_workspace"
        assert not (rr.root / "proj-worktrees").exists()
        assert tools.calls == []
        assert [row["detail"]["outcome"] for row in _audit_lines(state_dir)] == [
            "unknown_harness",
            "unknown_workspace",
        ]

    def test_malformed_body_422_never_echoes_secrets(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        secret = "sk-SUPER-SECRET-TOKEN-999999"
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        bad_payloads = [
            {"raw": f'{{"cwd": "{secret}"'},  # invalid JSON
            {"json": [secret]},  # non-dict
            {"json": {"cwd": secret}},  # missing branch
            {"json": {"cwd": str(rr.repo), "branch": "feat/x", "extra_argv": [secret]}},  # unknown key
            {"json": {"cwd": str(rr.repo), "branch": "feat/x", "parent": secret, "folder": "/other"}},  # conflicting
            {"json": {"cwd": 123, "branch": "feat/x", "task": secret}},  # wrong type
        ]
        for case in bad_payloads:
            if "raw" in case:
                resp = client.post(
                    "/session/worktree",
                    content=case["raw"],
                    headers={"Content-Type": "application/json"},
                )
            else:
                resp = client.post("/session/worktree", json=case["json"])
            assert resp.status_code == 422
            assert secret not in resp.text

        audit_text = (state_dir / "audit.log").read_text(encoding="utf-8")
        assert secret not in audit_text
        assert all(
            row["detail"]["outcome"] == "invalid_body"
            for row in _audit_lines(state_dir)
        )


# ── S3: half-done recovery ───────────────────────────────────────────────────


class TestWorktreeRecoveryAndReceipts:
    def test_second_call_without_receipt_recovers_with_existed_true(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        r1 = client.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/recover"},
        )
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["ok"] is True
        assert b1["existed"] is False
        assert Path(b1["target"]).is_dir()

        # Spy on subprocess.run to prove `git worktree add` is NOT re-run.
        orig_run = subprocess.run
        add_calls: list[list[str]] = []

        def spy_run(argv, *args, **kwargs):
            if isinstance(argv, (list, tuple)) and "add" in argv and "worktree" in argv:
                add_calls.append(list(argv))
            return orig_run(argv, *args, **kwargs)

        monkeypatch.setattr(subprocess, "run", spy_run)

        r2 = client.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/recover"},
        )
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["ok"] is True
        assert b2["target"] == b1["target"]
        assert b2["branch"] == "feat/recover"
        assert b2["existed"] is True
        assert add_calls == []

    # ── S4: namespaced receipt idempotency ───────────────────────────────────

    def test_request_id_replays_once_and_does_not_collide_with_session_new(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, state_dir, tools = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        shared_id = "req-shared-123"
        # First call hits /session/new with shared_id.
        new_resp = client.post(
            "/session/new",
            json={"harness": "claude", "cwd": str(rr.repo), "title": "t", "request_id": shared_id},
        )
        assert new_resp.status_code == 200
        assert len(tools.calls) == 1

        # Same request_id on /session/worktree MUST NOT replay /session/new's receipt.
        wt1 = client.post(
            "/session/worktree",
            json={
                "cwd": str(rr.repo),
                "branch": "feat/idem",
                "harness": "claude",
                "task": "build it",
                "request_id": shared_id,
            },
        )
        assert wt1.status_code == 200
        b1 = wt1.json()
        assert b1["ok"] is True
        assert b1["existed"] is False
        assert b1["branch"] == "feat/idem"
        assert len(tools.calls) == 2

        # Repeating /session/worktree with the same request_id replays the cached response:
        # still 1 worktree creation, 1 session launch for worktree, 1 audit line.
        wt2 = client.post(
            "/session/worktree",
            json={
                "cwd": str(rr.repo),
                "branch": "feat/idem",
                "harness": "claude",
                "task": "build it",
                "request_id": shared_id,
            },
        )
        assert wt2.status_code == 200
        assert wt2.json() == b1
        assert len(tools.calls) == 2
        wt_audits = [row for row in _audit_lines(state_dir) if row["action"] == "session.worktree"]
        assert len(wt_audits) == 1

    def test_failed_request_id_remains_retryable(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, state_dir, tools = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        tools.create_result = "error: mux unavailable"
        r1 = client.post(
            "/session/worktree",
            json={
                "cwd": str(rr.repo),
                "branch": "feat/retry",
                "harness": "claude",
                "request_id": "req-retry-1",
            },
        )
        assert r1.status_code == 502

        tools.create_result = "Panel creado: tab=t-2 pane=w4:p2 agente=x (claude)."
        r2 = client.post(
            "/session/worktree",
            json={
                "cwd": str(rr.repo),
                "branch": "feat/retry",
                "harness": "claude",
                "request_id": "req-retry-1",
            },
        )
        assert r2.status_code == 200
        assert r2.json()["ok"] is True
        assert r2.json()["existed"] is True
        outcomes = [
            row["detail"]["outcome"]
            for row in _audit_lines(state_dir)
            if row["action"] == "session.worktree"
        ]
        assert outcomes == ["error", "executed"]


# ── S5: optional harness launch, audit_content=none, sent_log ────────────────


class TestWorktreeHarnessAndAudit:
    def test_harness_launches_inside_target_and_audits_without_content(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        secret_task = "deploy using sk-SECRET-TASK-XYZ-123456"
        app, state_dir, tools = _make_app(
            tmp_path, monkeypatch, roots=rr.roots, audit_content="none"
        )
        client = TestClient(app)
        token = pair_device(client, state_dir, "phone-ops")

        resp = client.post(
            "/session/worktree",
            json={
                "cwd": str(rr.repo),
                "branch": "feat/agent",
                "harness": "claude",
                "task": secret_task,
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["existed"] is False
        assert body["pane_id"] == "w3:p1"
        assert len(tools.calls) == 1
        assert tools.calls[0]["cwd"] == body["target"]
        assert tools.calls[0]["agent_kind"] == "claude"

        # Audit preserves metadata even under audit_content="none", never raw task.
        audit_text = (state_dir / "audit.log").read_text(encoding="utf-8")
        assert secret_task not in audit_text
        assert "sk-SECRET" not in audit_text
        row = _audit_lines(state_dir)[-1]
        assert row["action"] == "session.worktree"
        assert row["device"] == "phone-ops"
        assert row["pane_id"] == "w3:p1"
        assert row["detail"]["outcome"] == "executed"
        assert row["detail"]["existed"] is False
        assert row["detail"]["harness"] == "claude"
        assert row["detail"]["chars"]["task"] == len(secret_task)

        # sent_log recorded for executed session launch.
        sent = client.get(
            "/sent",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert sent.status_code == 200
        entries = sent.json().get("entries", [])
        assert len(entries) == 1
        assert entries[0]["pane_id"] == "w3:p1"

    def test_create_failed_maps_to_502(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        monkeypatch.setattr(
            wts,
            "create_worktree",
            lambda *a, **kw: {
                "ok": False,
                "reason": wts.CREATE_FAILED,
                "detail": "git failed",
            },
        )
        resp = client.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/boom"},
        )
        assert resp.status_code == 502
        assert resp.json()["detail"] == wts.CREATE_FAILED
        assert _audit_lines(state_dir)[-1]["detail"]["outcome"] == wts.CREATE_FAILED

    def test_create_worktree_runs_off_event_loop(
        self, tmp_path, monkeypatch, rr, sandbox_tmp_prefix
    ):
        import asyncio
        import threading

        app, _, _ = _make_app(tmp_path, monkeypatch, roots=rr.roots)
        client = TestClient(app)

        observed: list[tuple[int, bool]] = []
        orig_to_thread = asyncio.to_thread

        def spy_create(*args, **kwargs):
            # Inside asyncio.to_thread, there is no running event loop on this thread.
            has_loop = True
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                has_loop = False
            observed.append((threading.get_ident(), has_loop))
            return {
                "ok": True,
                "target": str(rr.root / "proj-worktrees" / "feat-bg"),
                "branch": "feat/bg",
                "existed": False,
            }

        to_thread_calls = 0

        async def spy_to_thread(func, /, *args, **kwargs):
            nonlocal to_thread_calls
            to_thread_calls += 1
            return await orig_to_thread(func, *args, **kwargs)

        monkeypatch.setattr(wts, "create_worktree", spy_create)
        monkeypatch.setattr(asyncio, "to_thread", spy_to_thread)

        resp = client.post(
            "/session/worktree",
            json={"cwd": str(rr.repo), "branch": "feat/bg"},
        )
        assert resp.status_code == 200
        assert to_thread_calls >= 1
        assert len(observed) == 1
        assert observed[0][1] is False
