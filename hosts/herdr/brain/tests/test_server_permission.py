"""The PWA-only opencode permission surface.

GET  /pane/permission        — what the viewed pane's agent is waiting for
POST /pane/permission/reply  — answer it with once|always|reject
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.permissions import OpenCodeError, OpenCodeNotFound, PermissionRequest
from herdr_brain.tools import TOOLS_SCHEMA

PANE = {"pane_id": "w1:p2", "agent": "opencode", "session_id": "ses_abc", "cwd": "/repo"}
PENDING = [
    PermissionRequest(
        request_id="per_1",
        session_id="ses_abc",
        permission="edit",
        patterns=("src/x.py",),
    )
]


class FakeTools:
    pane = PANE

    def __init__(self, cfg):
        self.last_active = None

    def pane_info(self, pane_id):
        return dict(type(self).pane) if pane_id == type(self).pane["pane_id"] else None


class FakePermissions:
    pending = PENDING
    error = None
    replies = []

    def list_pending(self, session_id):
        if type(self).error is not None:
            raise type(self).error
        return [p for p in type(self).pending if p.session_id == session_id]

    def reply(self, request_id, reply, session_id):
        if type(self).error is not None:
            raise type(self).error
        type(self).replies.append((request_id, reply, session_id))
        return True


@pytest.fixture
def client(settings, tmp_path, monkeypatch):
    FakeTools.pane = PANE
    FakePermissions.pending = PENDING
    FakePermissions.error = None
    FakePermissions.replies = []
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    cfg = Settings(**{**settings.__dict__, "audio_dir": str(tmp_path / "audio")})
    return TestClient(server_module.create_app(settings=cfg, permissions=FakePermissions()))


# -- S5: the model must never reach this ------------------------------------


def test_no_llm_tool_can_answer_a_permission():
    """S5: a model able to approve its own request defeats the gate.

    Asserted on tool NAMES, parameter names and the exact reply enum — not
    on prose, where an unrelated "once" already appears.
    """
    for tool in TOOLS_SCHEMA:
        function = tool["function"]
        assert "permission" not in function["name"]
        properties = (function.get("parameters") or {}).get("properties") or {}
        for name, prop in properties.items():
            assert "permission" not in name
            assert prop.get("enum") != ["once", "always", "reject"]


# -- GET /pane/permission ---------------------------------------------------


def test_lists_the_pending_request_of_the_viewed_pane(client):
    resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})

    assert resp.status_code == 200
    pending = resp.json()["pending"]
    assert pending["request_id"] == "per_1"
    assert pending["permission"] == "edit"
    assert pending["patterns"] == ["src/x.py"]


def test_reports_nothing_pending(client):
    FakePermissions.pending = []

    resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})

    assert resp.status_code == 200
    assert resp.json() == {"pending": None}


def test_unknown_pane_is_404_and_never_the_focused_one(client):
    resp = client.get("/pane/permission", params={"pane_id": "w9:p9"})

    assert resp.status_code == 404


def test_pane_without_a_session_reports_nothing_pending(client):
    FakeTools.pane = {**PANE, "session_id": None}

    resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})

    assert resp.status_code == 200
    assert resp.json() == {"pending": None}


def test_unreachable_opencode_is_502_not_a_silent_no(client):
    FakePermissions.error = OpenCodeError("connection refused")

    resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})

    assert resp.status_code == 502
    assert resp.json()["detail"]


# -- POST /pane/permission/reply --------------------------------------------


@pytest.mark.parametrize("reply", ["once", "always", "reject"])
def test_forwards_the_exact_contract_value_with_the_panes_session(client, reply):
    resp = client.post(
        "/pane/permission/reply",
        json={"pane_id": "w1:p2", "request_id": "per_1", "reply": reply},
    )

    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert FakePermissions.replies == [("per_1", reply, "ses_abc")]


def test_an_invented_answer_never_reaches_opencode(client):
    resp = client.post(
        "/pane/permission/reply",
        json={"pane_id": "w1:p2", "request_id": "per_1", "reply": "yes"},
    )

    assert resp.status_code == 422
    assert FakePermissions.replies == []


def test_reply_to_an_unknown_pane_is_404_and_never_the_focused_one(client):
    resp = client.post(
        "/pane/permission/reply",
        json={"pane_id": "w9:p9", "request_id": "per_1", "reply": "once"},
    )

    assert resp.status_code == 404
    assert FakePermissions.replies == []


def test_reply_to_a_pane_without_a_session_is_409(client):
    FakeTools.pane = {**PANE, "session_id": None}

    resp = client.post(
        "/pane/permission/reply",
        json={"pane_id": "w1:p2", "request_id": "per_1", "reply": "once"},
    )

    assert resp.status_code == 409
    assert FakePermissions.replies == []


def test_a_vanished_request_is_404(client):
    FakePermissions.error = OpenCodeNotFound("permission not found")

    resp = client.post(
        "/pane/permission/reply",
        json={"pane_id": "w1:p2", "request_id": "per_1", "reply": "once"},
    )

    assert resp.status_code == 404


def test_unreachable_opencode_on_reply_is_502(client):
    FakePermissions.error = OpenCodeError("connection refused")

    resp = client.post(
        "/pane/permission/reply",
        json={"pane_id": "w1:p2", "request_id": "per_1", "reply": "once"},
    )

    assert resp.status_code == 502


# -- oc2p M4a: per-origin boot wiring -----------------------------------------
#
# Without HERDR_BRAIN_OPENCODE2_URL the boot builds the single v1 client it
# always built (S5: exactly-today behavior). With it, the client is chosen
# per call by ORIGIN EVIDENCE — which DB holds the session id (S2) — and
# ambiguous evidence sends NOTHING and answers 422 (S4). Routed errors carry
# an "origin[<name>]:" prefix (new v2-enabled surface only), which makes the
# chosen origin observable without depending on httpx message wording.

import sqlite3


def make_origin_db(path, table, ids):
    conn = sqlite3.connect(path)
    conn.execute(f"create table {table} (id text)")
    for sid in ids:
        conn.execute(f"insert into {table} (id) values (?)", (sid,))
    conn.commit()
    conn.close()


@pytest.fixture
def boot_client(settings, tmp_path, monkeypatch):
    """create_app WITHOUT an injected permissions client: the boot wiring
    builds the real one from cfg (routes still ride FakeTools)."""
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)

    def build(**overrides):
        cfg = Settings(**{
            **settings.__dict__,
            "audio_dir": str(tmp_path / "audio"),
            **overrides,
        })
        return TestClient(server_module.create_app(settings=cfg))

    return build


class TestV2DisabledBoot:
    def test_single_origin_boot_stays_exactly_today(self, boot_client):
        """No opencode2_url: no DB evidence is read at all; the permission
        calls go to the one v1 server exactly as before M4a (an unreachable
        v1 stays a 502, never a 422 — evidence is never consulted)."""
        client = boot_client(opencode_url="http://127.0.0.1:1")
        resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 502

    def test_injected_permissions_win_even_with_v2_configured(self, settings, tmp_path, monkeypatch):
        """The injection seam stays: a caller-provided client is used as-is
        even when a v2 URL is configured (no resolver, no DB reads)."""
        FakeTools.pane = PANE
        FakePermissions.pending = PENDING
        FakePermissions.error = None
        FakePermissions.replies = []
        monkeypatch.setattr(server_module, "BrainTools", FakeTools)
        cfg = Settings(**{
            **settings.__dict__,
            "audio_dir": str(tmp_path / "audio"),
            "opencode_url": "http://127.0.0.1:1",
            "opencode2_url": "http://127.0.0.1:2",
        })
        client = TestClient(server_module.create_app(settings=cfg, permissions=FakePermissions()))
        resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 200
        assert resp.json()["pending"]["request_id"] == "per_1"


class TestV2EnabledBoot:
    def _with_dbs(self, monkeypatch, tmp_path, v1_ids=(), v2_ids=(), garbage_v1=False):
        # With v2 configured BOTH stores must exist and be readable (m4a-fix):
        # an absent one is now a refusal, so every routing test creates both.
        v1 = tmp_path / "v1.db"
        if garbage_v1:
            v1.write_text("not a database")
        else:
            make_origin_db(v1, "session", v1_ids)
        v2 = tmp_path / "v2.db"
        make_origin_db(v2, "session_v2", v2_ids)
        monkeypatch.setenv("OPENCODE2_DB", str(v2))
        return str(v1)

    def _boot(self, boot_client, v1_db):
        return boot_client(
            opencode_url="http://127.0.0.1:1",
            opencode2_url="http://127.0.0.1:2",
            opencode_db=v1_db,
        )

    def test_v1_origin_routes_to_the_v1_server(self, boot_client, tmp_path, monkeypatch):
        v1_db = self._with_dbs(monkeypatch, tmp_path, v1_ids=[PANE["session_id"]])
        resp = self._boot(boot_client, v1_db).get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 502
        assert resp.json()["detail"].startswith("origin[opencode]:")

    def test_v2_origin_routes_to_the_v2_server(self, boot_client, tmp_path, monkeypatch):
        v1_db = self._with_dbs(
            monkeypatch, tmp_path, v1_ids=["ses_other"], v2_ids=[PANE["session_id"]]
        )
        resp = self._boot(boot_client, v1_db).get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 502
        assert resp.json()["detail"].startswith("origin[opencode2]:")

    def test_reply_follows_the_same_evidence(self, boot_client, tmp_path, monkeypatch):
        v1_db = self._with_dbs(monkeypatch, tmp_path, v2_ids=[PANE["session_id"]])
        resp = self._boot(boot_client, v1_db).post("/pane/permission/reply", json={
            "pane_id": "w1:p2", "request_id": "per_1", "reply": "once",
        })
        assert resp.status_code == 502
        assert resp.json()["detail"].startswith("origin[opencode2]:")

    def test_session_in_both_origins_is_422_and_sends_nothing(self, boot_client, tmp_path, monkeypatch):
        sid = PANE["session_id"]
        v1_db = self._with_dbs(monkeypatch, tmp_path, v1_ids=[sid], v2_ids=[sid])
        client = self._boot(boot_client, v1_db)
        resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 422
        assert resp.json()["detail"]
        resp = client.post("/pane/permission/reply", json={
            "pane_id": "w1:p2", "request_id": "per_1", "reply": "once",
        })
        assert resp.status_code == 422

    def test_session_in_neither_origin_is_422(self, boot_client, tmp_path, monkeypatch):
        v1_db = self._with_dbs(monkeypatch, tmp_path, v1_ids=["ses_other"], v2_ids=["ses_other2"])
        resp = self._boot(boot_client, v1_db).get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 422

    def test_unreadable_v1_db_is_422_when_v2_enabled(self, boot_client, tmp_path, monkeypatch):
        v1_db = self._with_dbs(monkeypatch, tmp_path, v2_ids=["ses_other"], garbage_v1=True)
        resp = self._boot(boot_client, v1_db).get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 422
        assert "unreadable" in resp.json()["detail"]

    def test_missing_v2_store_refuses_when_v2_configured(self, boot_client, tmp_path, monkeypatch):
        """m4a-fix: with a v2 URL configured, an ABSENT v2 store does not
        prove the id is absent from v2 — evidence incomplete, 422, nothing
        is sent to either server."""
        v1_db = self._with_dbs(monkeypatch, tmp_path, v1_ids=[PANE["session_id"]])
        monkeypatch.setenv("OPENCODE2_DB", str(tmp_path / "absent-v2.db"))
        client = self._boot(boot_client, v1_db)
        resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 422
        assert "missing" in resp.json()["detail"]

    def test_missing_v1_store_refuses_symmetrically(self, boot_client, tmp_path, monkeypatch):
        """m4a-fix: with v2 configured, a missing v1 store is equally
        incomplete even when the id clearly lives in v2 — zero sends."""
        v2 = tmp_path / "v2.db"
        make_origin_db(v2, "session_v2", [PANE["session_id"]])
        monkeypatch.setenv("OPENCODE2_DB", str(v2))
        client = self._boot(boot_client, str(tmp_path / "absent-v1.db"))
        resp = client.get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 422
        assert "missing" in resp.json()["detail"]

    def test_url_userinfo_never_reaches_detail_or_logs(self, settings, tmp_path, monkeypatch, caplog):
        """m4a-fix: a credential-bearing v2 URL (http://opencode:<pw>@host)
        must never leak the password into an HTTP detail, a log line or any
        captured exception — raw or base64."""
        import base64 as b64

        v1_db = self._with_dbs(monkeypatch, tmp_path, v1_ids=["ses_other"], v2_ids=[PANE["session_id"]])
        monkeypatch.setattr(server_module, "BrainTools", FakeTools)
        cfg = Settings(**{
            **settings.__dict__,
            "audio_dir": str(tmp_path / "audio"),
            "opencode_url": "http://127.0.0.1:1",
            "opencode2_url": "http://opencode:SECRETPW@127.0.0.1:2",
            "opencode_db": v1_db,
        })
        app_client = TestClient(server_module.create_app(settings=cfg))
        with caplog.at_level("DEBUG"):
            resp = app_client.get("/pane/permission", params={"pane_id": "w1:p2"})
        assert resp.status_code == 502
        assert resp.json()["detail"].startswith("origin[opencode2]:")
        detail = resp.json()["detail"]
        assert "SECRETPW" not in detail
        assert b64.b64encode(b"opencode:SECRETPW").decode() not in detail
        assert "SECRETPW" not in caplog.text
        assert b64.b64encode(b"opencode:SECRETPW").decode() not in caplog.text
