"""Route-level symlink-escape pins for the /workspace/* routes (PN-30).

The workspace module refuses symlink escapes at the module layer, and
tests/test_workspace.py pins that guard directly — but PN-30's tracker
task (c0f9d115, 2026-12-13) notes no test ever drove an escape attempt
through the HTTP routes, so a regression in the route layer would have
gone unnoticed. These tests drive the app's test client exactly the way
tests/test_workspace_routes.py does and pin the status and body the
implementation gives TODAY (S4: no src/ change backs these pins).

S2 discipline: if a probe below ever shows a route letting a symlink
escape the pane root, it stays in this file as xfail(strict=True)
naming the finding — PN-30 is test-only and never patches src/.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import server as server_module
from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS


class StubTools:
    """BrainTools double exposing just resolve_target."""

    def __init__(self, agent=None, error=None):
        self._agent = agent
        self._error = error

    def resolve_target(self, pane_id=None):
        if self._error is not None:
            raise self._error
        return self._agent


def make_agent(cwd: str, pane_id: str = "w1:p9") -> AgentInfo:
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


def make_client(tmp_path: Path, monkeypatch, tools) -> TestClient:
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / "state"),
        "audio_dir": str(tmp_path / "audio"),
    })
    return TestClient(create_app(settings=settings))


@pytest.fixture
def escape_ws(tmp_path):
    """A pane workspace with a secret OUTSIDE its root and the two
    symlinks that try to reach it: a file link and a directory link."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("print('app')\n", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret\n", encoding="utf-8")
    os.symlink(secret, root / "steal.txt")  # file symlink -> outside
    os.symlink(tmp_path, root / "out")  # directory symlink -> outside
    return root


@pytest.fixture
def search_escape_ws(tmp_path):
    """A NON-git pane workspace whose links reach outside files.

    ``steal.txt -> chain1 -> chain2 -> outside/nested.txt`` is the exact
    chain shape the verifier proved leaks content through
    ``/workspace/search?mode=content``; ``steal2.txt -> outside/vault.txt``
    carries a distinctive size/mtime for the filename-search stat leak.
    """
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("print('app')\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    nested = outside / "nested.txt"
    nested.write_text("top secret\n", encoding="utf-8")
    os.symlink("chain1", root / "steal.txt")
    os.symlink("chain2", root / "chain1")
    os.symlink(nested, root / "chain2")
    vault = outside / "vault.txt"
    vault.write_bytes(b"V" * 1234)
    os.utime(vault, (1_700_000_000.0, 1_700_000_000.0))
    os.symlink(vault, root / "steal2.txt")
    return root


def symlink_client(tmp_path, monkeypatch, escape_ws) -> TestClient:
    tools = StubTools(make_agent(str(escape_ws)))
    return make_client(tmp_path, monkeypatch, tools)


class TestFileRouteSymlinkEscape:
    """GET /workspace/file must refuse names that resolve outside the
    pane root THROUGH a symlink: the route's answer is the module's
    refusal payload, never the linked file's content."""

    def test_file_symlink_pointing_outside_is_refused(
        self, tmp_path, monkeypatch, escape_ws
    ):
        client = symlink_client(tmp_path, monkeypatch, escape_ws)
        resp = client.get(
            "/workspace/file",
            params={"pane_id": "w1:p9", "path": "steal.txt"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert body["content"] is None
        assert body["error"] == (
            "path escapes the workspace (symlink or traversal)"
        )
        assert "top secret" not in resp.text

    def test_escape_through_symlinked_dir_is_refused(
        self, tmp_path, monkeypatch, escape_ws
    ):
        client = symlink_client(tmp_path, monkeypatch, escape_ws)
        resp = client.get(
            "/workspace/file",
            params={"pane_id": "w1:p9", "path": "out/secret.txt"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert body["content"] is None
        assert body["error"] == (
            "path escapes the workspace (symlink or traversal)"
        )
        assert "top secret" not in resp.text


class TestTreeRouteSymlinkEscape:
    """GET /workspace/tree shows a symlinked directory entry but never
    descends into it, and refuses a subpath that resolves outside the
    pane root through one."""

    def test_symlinked_dir_is_listed_but_not_descended(
        self, tmp_path, monkeypatch, escape_ws
    ):
        client = symlink_client(tmp_path, monkeypatch, escape_ws)
        resp = client.get("/workspace/tree", params={"pane_id": "w1:p9"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is True
        entries = {e["path"]: e for e in body["entries"]}
        # The link's entry is shown with the shape the implementation
        # gives today (a symlinked dir is listed as a plain entry, not
        # followed); what the pin holds is the NO-DESCEND invariant.
        assert "out" in entries
        assert "out/secret.txt" not in entries
        assert "top secret" not in resp.text

    def test_tree_subpath_escape_through_symlinked_dir_is_refused(
        self, tmp_path, monkeypatch, escape_ws
    ):
        client = symlink_client(tmp_path, monkeypatch, escape_ws)
        resp = client.get(
            "/workspace/tree",
            params={"pane_id": "w1:p9", "path": "out"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert body["entries"] == []
        assert body["error"] == "directory not found or outside workspace"


def _body_properties(openapi: dict, path: str, method: str) -> set:
    """Request-body property names of one operation, $refs resolved."""
    op = openapi["paths"][path][method]
    schema = op["requestBody"]["content"]["application/json"]["schema"]
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        schema = openapi["components"]["schemas"][name]
    return set(schema.get("properties", {}))


def _query_params(openapi: dict, path: str, method: str) -> set:
    op = openapi["paths"][path][method]
    return {p["name"] for p in op.get("parameters", [])}


class TestFocusRouteTakesNoPath:
    """S1, write/focus clause. POST /workspace/focus is the only
    non-read route under /workspace/*: it takes a herdr workspace id —
    never a filesystem path — and fail-closes on any id the live
    listing did not name, so a symlink-escape-shaped id targets
    nothing. The OpenAPI pin holds that surface in place: if a write
    route under /workspace/* ever grows a path parameter, these pins
    fail and a symlink probe for it becomes mandatory (S2)."""

    def test_path_escape_shaped_workspace_id_is_fail_closed(
        self, tmp_path, monkeypatch
    ):
        tools = StubTools(make_agent(str(tmp_path)))
        client = make_client(tmp_path, monkeypatch, tools)
        resp = client.post(
            "/workspace/focus", json={"workspace_id": "../../secret"}
        )
        assert resp.status_code == 422
        assert resp.json() == {"detail": "unknown_workspace"}

    def test_write_surface_under_workspace_takes_no_filesystem_path(
        self, tmp_path, monkeypatch
    ):
        tools = StubTools(make_agent(str(tmp_path)))
        client = make_client(tmp_path, monkeypatch, tools)
        openapi = client.app.openapi()
        ops = {
            (path, method)
            for path, item in openapi["paths"].items()
            if path.startswith("/workspace")
            for method in item
            if method in {"get", "post", "put", "patch", "delete"}
        }
        # Writes by ACCESS CLASS, not raw method: P132-22 S4 adds
        # POST /workspace/exist — a read-class POST (batch existence,
        # device-gated, no device-exempt entry) — alongside focus, the
        # only true write under /workspace/*. OpenAPI keys are
        # lowercase; classify is case-sensitive.
        from herdr_brain.access import classify

        writes = {op for op in ops if classify(op[1].upper(), op[0]) == "write"}
        assert writes == {("/workspace/focus", "post")}
        assert _body_properties(openapi, "/workspace/focus", "post") == {
            "workspace_id"
        }
        path_takers = {
            op for op in ops if "path" in _query_params(openapi, *op)
        }
        # P132-22 S3: /workspace/changes now also takes `path` (the
        # per-file diff) — a read scoped to one workspace-relative file,
        # same containment as tree/file.
        assert path_takers == {
            ("/workspace/tree", "get"),
            ("/workspace/file", "get"),
            ("/workspace/changes", "get"),
        }


class TestSearchRouteSymlinkEscape:
    """PN-30 correction (verifier finding), fixed in PN-33.

    The independent verifier proved a REAL, pre-existing escape the six
    pins above omit: on a NON-git pane the ``/workspace/search?mode=content``
    fallback opened every entry ``list_tree`` types as ``file`` — which
    includes file symlinks and symlinked directories — with no realpath
    containment, so a chain of links inside the workspace surfaced
    OUTSIDE content as snippets; the filename search additionally
    stat-followed links, leaking outside size and mtime. These probes
    pinned that honest contract as strict xfails until PN-33 fixed the
    module (``workspace.py`` now rides the ONE shared realpath
    containment, answers lstat in the filename search, and types a
    symlinked directory as ``dir``); the markers are gone and the
    probes pass as ordinary tests.
    """

    def test_content_search_returns_no_result_outside_the_root(
        self, tmp_path, monkeypatch, search_escape_ws
    ):
        client = symlink_client(tmp_path, monkeypatch, search_escape_ws)
        resp = client.get(
            "/workspace/search",
            params={
                "pane_id": "w1:p9",
                "q": "top secret",
                "mode": "content",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is True
        root_real = search_escape_ws.resolve()
        for result in body["results"]:
            real = (search_escape_ws / result["path"]).resolve()
            assert real == root_real or root_real in real.parents
        assert not any(
            "top secret" in (result.get("snippet") or "")
            for result in body["results"]
        )

    def test_filename_search_leaks_no_outside_size_or_mtime(
        self, tmp_path, monkeypatch, search_escape_ws
    ):
        client = symlink_client(tmp_path, monkeypatch, search_escape_ws)
        resp = client.get(
            "/workspace/search",
            params={"pane_id": "w1:p9", "q": "steal", "mode": "filename"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is True
        entry = next(
            r for r in body["results"] if r["path"] == "steal2.txt"
        )
        # The distinctive size/mtime of the OUTSIDE vault must never
        # surface through the link.
        assert entry["size"] != 1234
        assert entry["mtime"] != 1_700_000_000.0

    def test_tree_types_a_symlinked_directory_as_a_directory(
        self, tmp_path, monkeypatch, escape_ws
    ):
        # The module docstring of ``list_tree`` IS the contract:
        # "Symlinked directories are listed (type ``dir``) but never
        # descended into". Docstring and implementation disagree (the
        # implementation answers "file") — this probe pins the
        # DOCSTRING's contract, and says so.
        client = symlink_client(tmp_path, monkeypatch, escape_ws)
        resp = client.get("/workspace/tree", params={"pane_id": "w1:p9"})
        assert resp.status_code == 200
        body = resp.json()
        entries = {e["path"]: e for e in body["entries"]}
        assert entries["out"]["type"] == "dir"
