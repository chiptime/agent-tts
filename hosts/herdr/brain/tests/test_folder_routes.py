"""Tests for P132-35b folder favourites, complete & browse HTTP routes.

Covers:
- S1: POST /session/folders/star only stars offered paths (roots ∪ recents);
  13th -> 409 favourites_full; unknown -> 422 folders.unknown; write-gate
  (access.py) + audit (session.folders.star) without leaking raw secrets.
- S2: GET /session/folders/complete & /session/folders/browse bounded to
  the union of roots; missing, outside roots, .., control chars, empty
  roots, and escaping symlinks all return uniform 404 unknown-path.
- S3: GET /session/roots (additive favourites) & GET /session/folders are
  strings-only (zero stat/exists calls on stored favourite paths).
- S4: atomic 0600 persistence via FolderFavouritesStore; corrupt file
  reads empty without rewriting on disk; device-gate on reads & write.
- S5: caps 30 (complete) / 200 (browse) + truncated preserved over HTTP.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import folder_store
from herdr_brain.config import Settings
from herdr_brain.operator_config import OperatorConfig
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_session_routes import (
    SessionTools,
    herd_entry,
    pair_device,
    roots_toml,
)


def _make_app(
    tmp_path: Path,
    monkeypatch,
    *,
    roots: list[Path] | None = None,
    herd: list[dict] | None = None,
    audit_content: str = "preview",
    allow_any_host: bool = True,
):
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir(exist_ok=True)
    if roots is not None:
        (cfg_dir / "roots.toml").write_text(roots_toml(*roots), encoding="utf-8")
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
    tools = SessionTools(herd_entries=herd or [])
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
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# ── S1: POST /session/folders/star ───────────────────────────────────────────


class TestFolderStar:
    def test_star_and_unstar_offered_root(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)

        resp = client.post(
            "/session/folders/star",
            json={"path": str(root), "starred": True},
        )
        assert resp.status_code == 200
        assert resp.json() == {"favourites": [str(root)], "starred": True}

        # Atomic 0600 persisted file (S4)
        fav_file = state_dir / folder_store.FAVOURITES_FILE
        assert fav_file.exists()
        assert stat.S_IMODE(fav_file.stat().st_mode) == 0o600
        assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700

        # Unstar
        resp2 = client.post(
            "/session/folders/star",
            json={"path": str(root), "starred": False},
        )
        assert resp2.status_code == 200
        assert resp2.json() == {"favourites": [], "starred": False}

    def test_star_offered_recent_succeeds(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        proj = root / "proj"
        proj.mkdir(parents=True)
        app, _, _ = _make_app(
            tmp_path,
            monkeypatch,
            roots=[root],
            herd=[herd_entry(proj, age_s=1.0, pane_id="w1:p1")],
        )
        client = TestClient(app)

        resp = client.post(
            "/session/folders/star",
            json={"path": str(proj), "starred": True},
        )
        assert resp.status_code == 200
        assert resp.json() == {"favourites": [str(proj)], "starred": True}

    def test_star_unknown_returns_422_and_does_not_echo_secret(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)
        secret = "sk-supersecret-not-offered-path-999"

        resp = client.post(
            "/session/folders/star",
            json={"path": f"/etc/{secret}", "starred": True},
        )
        assert resp.status_code == 422
        assert resp.json()["detail"] == "folders.unknown"
        assert secret not in resp.text

        lines = _audit_lines(state_dir)
        assert len(lines) == 1
        assert lines[0]["action"] == "session.folders.star"
        assert lines[0]["detail"]["outcome"] == "folders.unknown"
        assert lines[0]["detail"]["starred"] is True
        assert lines[0]["detail"]["chars"] == len(f"/etc/{secret}")
        assert secret not in json.dumps(lines[0])

    def test_malformed_body_returns_422_without_echoing_input(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)
        secret = "ghp_secretTokenValueMustNeverEcho123456"

        for body in (
            {"path": secret, "starred": "yes"},
            {"path": 123, "starred": True},
            {"path": str(root), "starred": True, "extra": secret},
            {"path": str(root)},
        ):
            resp = client.post("/session/folders/star", json=body)
            assert resp.status_code == 422
            assert secret not in resp.text
            assert "input" not in str(resp.json())

        # Invalid JSON raw payload
        resp = client.post(
            "/session/folders/star",
            content=f'{{"broken": "{secret}',
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 422
        assert secret not in resp.text

        lines = _audit_lines(state_dir)
        assert len(lines) == 5
        for line in lines:
            assert line["action"] == "session.folders.star"
            assert line["detail"]["outcome"] == "invalid_body"
            assert secret not in json.dumps(line)

    def test_thirteenth_favourite_returns_409(self, tmp_path, monkeypatch):
        roots = []
        for i in range(folder_store.MAX_FAVOURITES + 1):
            d = (tmp_path / f"r{i:02d}").resolve()
            d.mkdir()
            roots.append(d)
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=roots)
        client = TestClient(app)

        for i in range(folder_store.MAX_FAVOURITES):
            resp = client.post(
                "/session/folders/star",
                json={"path": str(roots[i]), "starred": True},
            )
            assert resp.status_code == 200

        resp13 = client.post(
            "/session/folders/star",
            json={"path": str(roots[folder_store.MAX_FAVOURITES]), "starred": True},
        )
        assert resp13.status_code == 409
        assert resp13.json()["detail"] == "favourites_full"

        lines = _audit_lines(state_dir)
        assert lines[-1]["action"] == "session.folders.star"
        assert lines[-1]["detail"]["outcome"] == "favourites_full"

    def test_write_error_returns_500_fixed_message(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)

        with patch.object(
            folder_store.FolderFavouritesStore,
            "_write",
            side_effect=folder_store.FolderWriteError("disk full at /secret/path"),
        ):
            resp = client.post(
                "/session/folders/star",
                json={"path": str(root), "starred": True},
            )
        assert resp.status_code == 500
        assert "/secret/path" not in resp.text
        lines = _audit_lines(state_dir)
        assert lines[-1]["action"] == "session.folders.star"
        assert lines[-1]["detail"]["outcome"] == "write_failed"

    def test_audit_survives_content_none_mode(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root], audit_content="none")
        client = TestClient(app)

        resp = client.post(
            "/session/folders/star",
            json={"path": str(root), "starred": True},
        )
        assert resp.status_code == 200
        line = _audit_lines(state_dir)[0]
        assert line["detail"] == {
            "outcome": "starred",
            "starred": True,
            "chars": len(str(root)),
        }


# ── S2: complete & browse bounded to union of roots ──────────────────────────


class TestFolderCompleteAndBrowse:
    def test_complete_and_browse_inside_roots(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        alpha = root / "alpha"
        alpha.mkdir(parents=True)
        (alpha / ".git").mkdir()
        beta = root / "beta"
        beta.mkdir()
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)

        comp = client.get("/session/folders/complete", params={"path": f"{root}/al"})
        assert comp.status_code == 200
        assert comp.json() == {
            "folders": [{"name": "alpha", "path": str(alpha)}],
            "truncated": False,
        }

        br = client.get("/session/folders/browse", params={"path": str(root)})
        assert br.status_code == 200
        body = br.json()
        assert body["path"] == str(root)
        assert body["parent"] is None
        assert body["truncated"] is False
        assert body["folders"] == [
            {"name": "alpha", "path": str(alpha), "is_git": True},
            {"name": "beta", "path": str(beta), "is_git": False},
        ]

    @pytest.mark.parametrize("endpoint", ["/session/folders/complete", "/session/folders/browse"])
    def test_uniform_404_oracle_free_refusals(self, tmp_path, monkeypatch, endpoint):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        outside = (tmp_path / "outside").resolve()
        outside.mkdir()
        escape_link = root / "escape"
        escape_link.symlink_to(outside)

        app, _, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)

        if endpoint.endswith("/complete"):
            bad_paths = [
                "",
                str(root / "does-not-exist") + "/",
                str(root / "does-not-exist" / "sub"),
                str(outside),
                f"{root}/../outside",
                f"{root}/bad\x00name",
                f"{root}/bad\nname",
                f"{escape_link}/",
                "relative/path",
            ]
        else:
            bad_paths = [
                "",
                str(root / "does-not-exist"),
                str(outside),
                f"{root}/../outside",
                f"{root}/bad\x00name",
                f"{root}/bad\nname",
                str(escape_link),
                "relative/path",
            ]

        responses = []
        for p in bad_paths:
            resp = client.get(endpoint, params={"path": p})
            assert resp.status_code == 404, f"{endpoint} path={p!r} -> {resp.status_code}"
            assert resp.json() == {"detail": "unknown-path"}
            responses.append(resp.text)

        assert len(set(responses)) == 1

    @pytest.mark.parametrize("endpoint", ["/session/folders/complete", "/session/folders/browse"])
    def test_empty_roots_always_404(self, tmp_path, monkeypatch, endpoint):
        existing = (tmp_path / "anywhere").resolve()
        existing.mkdir()
        app, _, _ = _make_app(tmp_path, monkeypatch, roots=[])
        client = TestClient(app)

        resp = client.get(endpoint, params={"path": str(existing)})
        assert resp.status_code == 404
        assert resp.json() == {"detail": "unknown-path"}


# ── S3: strings-only reads & /session/roots compatibility ────────────────────


class TestFolderReadsStringsOnly:
    def test_roots_and_folders_return_favourites_without_stat_on_stored_paths(
        self, tmp_path, monkeypatch
    ):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        ghost = "/nonexistent/deleted/folder-should-not-be-statted"
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        fav_file = state_dir / folder_store.FAVOURITES_FILE
        fav_file.write_text(
            json.dumps({"v": 1, "favourites": [ghost]}), encoding="utf-8"
        )
        client = TestClient(app)

        real_stat = os.stat
        real_lstat = os.lstat
        checked_paths: list[str] = []

        def spy_stat(p, *args, **kwargs):
            checked_paths.append(str(p))
            return real_stat(p, *args, **kwargs)

        def spy_lstat(p, *args, **kwargs):
            checked_paths.append(str(p))
            return real_lstat(p, *args, **kwargs)

        with (
            patch("os.stat", side_effect=spy_stat),
            patch("os.lstat", side_effect=spy_lstat),
        ):
            r_roots = client.get("/session/roots")
            r_folders = client.get("/session/folders")

        assert r_roots.status_code == 200
        roots_body = r_roots.json()
        assert roots_body["favourites"] == [ghost]
        assert set(roots_body.keys()) >= {
            "roots",
            "spaces",
            "recents",
            "harnesses",
            "mux",
            "favourites",
        }

        assert r_folders.status_code == 200
        assert r_folders.json() == {
            "roots": [{"path": str(root), "label": ""}],
            "recents": [],
            "favourites": [ghost],
        }
        assert all(ghost not in p for p in checked_paths)


# ── S4: corrupt file & device gate over HTTP ─────────────────────────────────


class TestCorruptFileAndAuthGate:
    def test_corrupt_favourites_reads_empty_without_rewriting(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        fav_file = state_dir / folder_store.FAVOURITES_FILE
        corrupt = "{not valid json!!!"
        fav_file.write_text(corrupt, encoding="utf-8")
        client = TestClient(app)

        resp = client.get("/session/folders")
        assert resp.status_code == 200
        assert resp.json()["favourites"] == []
        assert fav_file.read_text(encoding="utf-8") == corrupt

    def test_enforced_pairing_gates_all_reads_and_star_write(self, tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        root.mkdir()
        app, state_dir, _ = _make_app(tmp_path, monkeypatch, roots=[root], allow_any_host=False)
        client = TestClient(app, base_url="http://127.0.0.1")
        base_headers = {"host": "127.0.0.1"}
        token = pair_device(client, state_dir, "pixel")

        # Unauthenticated -> 403 device not paired
        for path, params in (
            ("/session/roots", None),
            ("/session/folders", None),
            ("/session/folders/complete", {"path": f"{root}/"}),
            ("/session/folders/browse", {"path": str(root)}),
        ):
            r = client.get(path, params=params, headers=base_headers)
            assert r.status_code == 403
            assert r.json()["detail"] == "dispositivo no emparejado"

        r = client.post(
            "/session/folders/star",
            json={"path": str(root), "starred": True},
            headers=base_headers,
        )
        assert r.status_code == 403
        assert r.json()["detail"] == "dispositivo no emparejado"

        # Authenticated -> 200 + audit attributed to device
        auth_headers = {**base_headers, "authorization": f"Bearer {token}"}
        assert client.get("/session/folders", headers=auth_headers).status_code == 200
        assert (
            client.post(
                "/session/folders/star",
                json={"path": str(root), "starred": True},
                headers=auth_headers,
            ).status_code
            == 200
        )
        line = _audit_lines(state_dir)[-1]
        assert line["device"] == "pixel"


# ── S5: caps 30 / 200 + truncated ────────────────────────────────────────────


class TestFolderCaps:
    def test_complete_cap_30_and_browse_cap_200_with_truncated(self, tmp_path, monkeypatch):
        root = (tmp_path / "many").resolve()
        root.mkdir()
        for i in range(205):
            (root / f"dir-{i:03d}").mkdir()

        app, _, _ = _make_app(tmp_path, monkeypatch, roots=[root])
        client = TestClient(app)

        comp = client.get("/session/folders/complete", params={"path": f"{root}/"})
        assert comp.status_code == 200
        comp_body = comp.json()
        assert len(comp_body["folders"]) == 30
        assert comp_body["truncated"] is True

        br = client.get("/session/folders/browse", params={"path": str(root)})
        assert br.status_code == 200
        br_body = br.json()
        assert len(br_body["folders"]) == 200
        assert br_body["truncated"] is True
