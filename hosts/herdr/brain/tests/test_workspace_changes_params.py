"""Additive /workspace/changes query params (P132-22 S3).

`repo`, `path`, `view`, `depth`, `nested` extend the changes read: a
per-file diff, a scoped subrepo, and clean multi-repo discovery. A call
with NONE of the new params (ref alone is legacy) must keep the exact
legacy payload — existing cockpit.js callers and tests are the
contract. Every refusal is an ordinary available:False payload, never a
500; a repo that resolves outside the pane root (symlink or traversal)
rides the shared containment and is refused (S1, PN-30/33).
"""

from __future__ import annotations

import subprocess

import pytest

from herdr_brain.workspace import git_changes

# The MODULE payload keys (the route adds ``pane_id`` on top).
LEGACY_KEYS = {
    "cwd", "available", "is_git_repo", "entries",
    "commits", "diff", "truncated", "ref", "error",
}
ROUTE_LEGACY_KEYS = LEGACY_KEYS | {"pane_id"}


def _run_git(path, *args):
    subprocess.run(
        ["git", *args], cwd=path, capture_output=True, text=True, check=True
    )


def _commit_all(path, msg="n"):
    _run_git(path, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _run_git(path, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", msg)


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-q"], cwd=path, capture_output=True, text=True, check=True
    )
    (path / "seed.txt").write_text("seed\n", encoding="utf-8")
    _commit_all(path)


@pytest.fixture
def monorepo(tmp_path):
    """Container root (not a repo) holding two subrepos."""
    _init_repo(tmp_path / "engine")
    _init_repo(tmp_path / "tools")
    (tmp_path / "engine" / "app.py").write_text("one\n", encoding="utf-8")
    _commit_all(tmp_path / "engine", "app")
    (tmp_path / "tools" / "cli.py").write_text("cli\n", encoding="utf-8")
    _commit_all(tmp_path / "tools", "cli")
    return tmp_path


def _dirty(path, name, text):
    (path / name).write_text(text, encoding="utf-8")


# ── module level: git_changes params ─────────────────────────────────────────


class TestPerFileDiff:
    def test_s3_path_returns_only_that_files_diff(self, monorepo):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        _dirty(monorepo / "engine", "other.py", "other\n")
        out = git_changes(str(monorepo / "engine"), path="app.py")
        assert out["available"] is True
        assert out["diff"] is not None
        assert "b/app.py" in out["diff"]
        assert "changed" in out["diff"]
        assert "b/other.py" not in out["diff"]
        assert "other" not in out["diff"].split("b/app.py", 1)[1]
        assert out["path"] == "app.py"

    def test_s3_path_with_no_changes_is_empty_diff(self, monorepo):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        out = git_changes(str(monorepo / "engine"), path="seed.txt")
        assert out["available"] is True
        assert out["diff"] == ""

    def test_s3_path_refuses_traversal(self, monorepo):
        out = git_changes(str(monorepo / "engine"), path="../tools/cli.py")
        assert out["available"] is False
        assert "traversal" in out["error"]
        assert out["diff"] is None

    def test_s3_path_refuses_absolute(self, monorepo):
        out = git_changes(str(monorepo / "engine"), path="/etc/passwd")
        assert out["available"] is False
        assert out["diff"] is None


class TestRepoScoping:
    def test_s3_repo_scopes_to_a_contained_subrepo(self, monorepo):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        out = git_changes(str(monorepo), repo="engine")
        assert out["available"] is True
        assert out["is_git_repo"] is True
        assert out["cwd"] == str(monorepo / "engine")
        assert any(e["path"] == "app.py" for e in out["entries"])
        assert "b/app.py" in out["diff"]
        # The other subrepo's files are invisible from here.
        assert "cli.py" not in out["diff"]

    def test_s3_repo_dot_is_the_pane_root_itself(self, tmp_path):
        _init_repo(tmp_path)
        _dirty(tmp_path, "seed.txt", "dirty\n")
        out = git_changes(str(tmp_path), repo=".")
        assert out["available"] is True
        assert out["cwd"] == str(tmp_path)
        assert "dirty" in out["diff"]

    def test_s3_repo_and_path_combine(self, monorepo):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        out = git_changes(str(monorepo), repo="engine", path="app.py")
        assert out["available"] is True
        assert "b/app.py" in out["diff"]
        assert "seed.txt" not in out["diff"]

    def test_s1_symlinked_repo_escaping_root_is_refused(
        self, monorepo, tmp_path_factory
    ):
        import os

        outside = tmp_path_factory.mktemp("outside")
        _init_repo(outside / "hidden")
        (outside / "hidden" / "f.txt").write_text("x\n", encoding="utf-8")
        os.symlink(outside / "hidden", monorepo / "escape")
        out = git_changes(str(monorepo), repo="escape")
        assert out["available"] is False
        assert out["diff"] is None
        assert "escapes the workspace" in out["error"]

    def test_s3_repo_traversal_is_refused(self, monorepo):
        out = git_changes(str(monorepo), repo="../elsewhere")
        assert out["available"] is False
        assert "traversal" in out["error"]

    def test_s3_repo_that_is_not_a_directory_is_refused(self, monorepo):
        out = git_changes(str(monorepo), repo="engine/app.py")
        assert out["available"] is False
        assert out["diff"] is None

    def test_s3_repo_that_is_not_a_repo_is_honest(self, monorepo):
        (monorepo / "plain").mkdir()
        out = git_changes(str(monorepo), repo="plain")
        assert out["available"] is True
        assert out["is_git_repo"] is False


class TestCommitView:
    def test_s3_view_commit_serves_the_ref_diff(self, monorepo):
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=monorepo / "engine", capture_output=True, text=True, check=True,
        ).stdout.strip()
        out = git_changes(str(monorepo), repo="engine", view="commit", ref=head)
        assert out["available"] is True
        assert out["ref"] == head
        assert "b/app.py" in out["diff"]

    def test_s3_view_commit_per_file(self, monorepo):
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=monorepo / "engine", capture_output=True, text=True, check=True,
        ).stdout.strip()
        out = git_changes(
            str(monorepo), repo="engine", view="commit", ref=head, path="app.py"
        )
        assert "b/app.py" in out["diff"]
        assert "b/seed.txt" not in out["diff"]

    def test_s3_view_commit_without_ref_is_refused(self, monorepo):
        out = git_changes(str(monorepo), view="commit")
        assert out["available"] is False
        assert "ref" in out["error"]

    def test_s3_unknown_view_is_refused(self, monorepo):
        out = git_changes(str(monorepo), view="blame")
        assert out["available"] is False
        assert "view" in out["error"]

    def test_s3_ref_without_view_stays_legacy(self, monorepo):
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=monorepo / "engine", capture_output=True, text=True, check=True,
        ).stdout.strip()
        out = git_changes(str(monorepo / "engine"), ref=head)
        assert out["available"] is True
        assert sorted(out.keys()) == sorted(LEGACY_KEYS)


class TestByteCompat:
    def test_s3_no_new_params_is_the_exact_legacy_payload(self, tmp_path):
        _init_repo(tmp_path)
        _dirty(tmp_path, "seed.txt", "dirty\n")
        out = git_changes(str(tmp_path))
        assert sorted(out.keys()) == sorted(LEGACY_KEYS)
        assert out["diff"] is not None
        assert "dirty" in out["diff"]

    def test_s3_legacy_keys_survive_new_params(self, monorepo):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        out = git_changes(str(monorepo), repo="engine", path="app.py")
        assert LEGACY_KEYS <= set(out.keys())
        # The only additive key on a path request is the echo itself.
        assert set(out.keys()) - LEGACY_KEYS == {"path"}


# ── route level ──────────────────────────────────────────────────────────────


class StubTools:
    def __init__(self, agent=None, error=None):
        self._agent = agent
        self._error = error

    def resolve_target(self, pane_id=None):
        if self._error is not None:
            raise self._error
        return self._agent


def make_client(tmp_path, monkeypatch, tools):
    from fastapi.testclient import TestClient

    from herdr_brain import server as server_module
    from herdr_brain.config import Settings
    from herdr_brain.server import create_app
    from tests.conftest import SETTINGS_KWARGS

    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / "state"),
        "audio_dir": str(tmp_path / "audio"),
    })
    return TestClient(create_app(settings=settings))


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


class TestChangesRoute:
    def test_s3_route_without_params_is_byte_compatible(
        self, tmp_path, monkeypatch, monorepo
    ):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(monorepo))))
        resp = client.get("/workspace/changes", params={"pane_id": "w1:p9"})
        assert resp.status_code == 200
        assert sorted(resp.json().keys()) == sorted(ROUTE_LEGACY_KEYS)

    def test_s3_route_with_only_ref_is_byte_compatible(
        self, tmp_path, monkeypatch, monorepo
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(monorepo))))
        resp = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "ref": "abc123"},
        )
        assert resp.status_code == 200
        assert sorted(resp.json().keys()) == sorted(ROUTE_LEGACY_KEYS)

    def test_s3_route_per_file_diff(self, tmp_path, monkeypatch, monorepo):
        _dirty(monorepo / "engine", "app.py", "changed\n")
        _dirty(monorepo / "engine", "other.py", "other\n")
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(monorepo))))
        resp = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "repo": "engine", "path": "app.py"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert "b/app.py" in body["diff"]
        assert "b/other.py" not in body["diff"]
        assert body["path"] == "app.py"

    def test_s3_route_nested_includes_discovered_repos(
        self, tmp_path, monkeypatch, monorepo
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(monorepo))))
        resp = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "nested": "true"},
        )
        assert resp.status_code == 200
        repos = resp.json()["repos"]
        assert [r["path"] for r in repos] == ["engine", "tools"]
        # Legacy keys stay present for mixed clients.
        assert LEGACY_KEYS <= set(resp.json().keys())

    def test_s3_route_nested_false_omits_repos(
        self, tmp_path, monkeypatch, monorepo
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(monorepo))))
        resp = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "repo": "engine", "nested": "false"},
        )
        assert resp.status_code == 200
        assert "repos" not in resp.json()
        assert resp.json()["cwd"] == str(monorepo / "engine")

    def test_s3_route_depth_limits_discovery(
        self, tmp_path, monkeypatch
    ):
        deep = tmp_path / "a" / "b" / "c" / "deep"
        _init_repo(deep)
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(tmp_path))))
        shallow = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "nested": "true", "depth": "1"},
        )
        assert [r["path"] for r in shallow.json()["repos"]] == []
        deep_resp = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "nested": "true", "depth": "9"},
        )
        assert [r["path"] for r in deep_resp.json()["repos"]] == ["a/b/c/deep"]

    def test_s3_route_repo_refusal_is_ordinary_payload(
        self, tmp_path, monkeypatch, monorepo, tmp_path_factory
    ):
        import os

        outside = tmp_path_factory.mktemp("outside")
        _init_repo(outside / "hidden")
        os.symlink(outside / "hidden", monorepo / "escape")
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(monorepo))))
        resp = client.get(
            "/workspace/changes",
            params={"pane_id": "w1:p9", "repo": "escape"},
        )
        assert resp.status_code == 200  # never a 500
        body = resp.json()
        assert body["available"] is False
        assert "escapes the workspace" in body["error"]

    def test_s3_route_unavailable_pane_with_new_params_stays_ordinary(
        self, tmp_path, monkeypatch
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(None))
        resp = client.get(
            "/workspace/changes",
            params={"pane_id": "gone:p1", "repo": "engine", "nested": "true"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert body["repos"] == []
        assert body["diff"] is None
