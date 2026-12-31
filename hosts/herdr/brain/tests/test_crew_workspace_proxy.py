"""Tests for crew workspace proxy /crew/v1/workspace/{tree,file,changes,image} (P132-29 S1..S6)."""

from __future__ import annotations

import asyncio
import base64
import ssl
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import server as server_module
from herdr_brain import workspace
from herdr_brain.config import Settings
from herdr_brain.crew.auth import UNAUTHORIZED_BODY, UNAUTHORIZED_STATUS
from herdr_brain.crew.client import CrewHttpResponse
from herdr_brain.crew.roster import CrewRoster, CrewRosterCorrupt
from herdr_brain.crew.service import (
    CREW_PROTOCOL_VERSION,
    PROTOCOL_VERSION_HEADER,
    CrewService,
)
from herdr_brain.crew_runtime import CrewGateway
from herdr_brain.herdr import AgentInfo
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_crew_integration import (
    FIXTURES,
    LEAD_PEM,
    PEER_PEM,
    StubTransport,
    make_gateway,
    write_lead_roster,
)
from tests.test_crew_service import PEER_DER, SECRET, getter, headers

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16
EXPECTED_IMAGE_HEADERS = {
    "x-content-type-options": "nosniff",
    "content-security-policy": "default-src 'none'; sandbox",
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
}

FAKE_PROVIDER_KEY = "sk-ant-" + "A" * 24
FAKE_PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIEowIBAAKCAQEAv3secretKeyBodyLineOne\n"
    "MIIEowIBAAKCAQEAv3secretKeyBodyLineTwo\n"
    "-----END RSA PRIVATE KEY-----"
)
FAKE_PASSWORD_LINE = "db_password=super_secret_value_123"


class LocalWorkspaceTools:
    """Minimal BrainTools double for local workspace resolution."""

    def __init__(self, cwd: str, pane_id: str = "w1:p9"):
        self._agent = AgentInfo(
            pane_id=pane_id,
            agent="opencode",
            status="idle",
            session_kind="id",
            session_value="ses_ws",
            cwd=cwd,
            title="OpenCode",
            focused=True,
        )

    def status_payload(self):
        return {"active": False}

    def herd(self):
        return [{"pane_id": self._agent.pane_id, "agent": "opencode", "status": "idle"}]

    def pane_info(self, pane_id=None):
        if pane_id == self._agent.pane_id:
            return self._agent
        return None

    def resolve_target(self, pane_id=None):
        if pane_id is None or pane_id == self._agent.pane_id:
            return self._agent
        return None


def _init_git_repo(repo: Path) -> None:
    def _git(*args):
        subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )

    _git("init", "-q")
    _git("-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")


def _write_member_roster(state_dir: Path, secret: str = "crew-secret-1") -> None:
    roster = CrewRoster.load(state_dir, now=lambda: 1_000.0)
    roster.join_as_peer("host-b", "host-a", "https://host-a.example:8747", LEAD_PEM, secret, now=1.0)
    roster.persist()
    (state_dir / "crew-secret").write_text(secret + "\n", encoding="utf-8")


def _make_app(tmp_path: Path, monkeypatch, tools, *, crew=None, name: str = "app") -> TestClient:
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / f"state-{name}"),
        "audio_dir": str(tmp_path / f"audio-{name}"),
    })
    app = create_app(settings=settings, crew=crew)
    return TestClient(app)


class OwnerWorkspaceWire:
    """In-process wire: lead's real CrewClient -> member's real CrewService + handlers."""

    def __init__(self, owner_state: Path, owner_handlers: dict, cert_pem: str = LEAD_PEM):
        self.requests: list[dict] = []
        self._cert_der = ssl.PEM_cert_to_DER_cert(cert_pem)
        self._service = CrewService(
            roster_loader=lambda: CrewRoster.load(owner_state, now=lambda: 1_000.0),
            handlers=owner_handlers,
            now=lambda: 1_000.0,
        )

    def request(self, method, url, *, headers, json_body=None, timeout_s=None):
        from urllib.parse import parse_qsl, unquote, urlparse

        parsed = urlparse(url)
        self.requests.append({"method": method, "url": url, "headers": dict(headers)})
        status, payload = self._service.handle(
            method,
            unquote(parsed.path),
            query=dict(parse_qsl(parsed.query)),
            body=json_body,
            headers_get=lambda k: headers.get(k) or headers.get(k.lower()),
            peer_cert_der=self._cert_der,
        )
        return CrewHttpResponse(
            status,
            payload,
            headers={PROTOCOL_VERSION_HEADER: str(CREW_PROTOCOL_VERSION)},
        )


def _two_brain_fixture(tmp_path: Path, monkeypatch, *, lead_secret: str = "crew-secret-1"):
    """Spins up a member brain (with real git repo + png) and a lead brain (different local ws)."""
    peer_ws = tmp_path / "peer-ws"
    peer_ws.mkdir()
    (peer_ws / "remote_only.py").write_text("VALUE = 'from-peer'\n", encoding="utf-8")
    (peer_ws / "shot.png").write_bytes(PNG_BYTES)
    (peer_ws / "icon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    _init_git_repo(peer_ws)
    (peer_ws / "remote_only.py").write_text("VALUE = 'modified-on-peer'\n", encoding="utf-8")

    lead_ws = tmp_path / "lead-ws"
    lead_ws.mkdir()
    (lead_ws / "local_only.py").write_text("VALUE = 'from-lead'\n", encoding="utf-8")
    (lead_ws / "shot.png").write_bytes(PNG_BYTES + b"LEAD")

    peer_state = tmp_path / "state-peer"
    _write_member_roster(peer_state, secret="crew-secret-1")
    peer_client = _make_app(tmp_path, monkeypatch, LocalWorkspaceTools(str(peer_ws), "p1"), name="peer")

    lead_state = tmp_path / "state-lead"
    write_lead_roster(lead_state, peers=("host-b",))
    wire = OwnerWorkspaceWire(peer_state, peer_client.app.state.crew_handlers)
    gateway = CrewGateway(
        lead_state,
        secret_provider=lambda: lead_secret,
        transport_factory=lambda peer, url, cert_pem: wire,
        now=lambda: 1_000.0,
    )
    lead_client = _make_app(
        tmp_path, monkeypatch, LocalWorkspaceTools(str(lead_ws), "w1:p9"), crew=gateway, name="lead"
    )
    return lead_client, lead_state, peer_ws, lead_ws, wire


def _audit_lines(state_dir: Path) -> list[str]:
    audit_path = state_dir / "audit.log"
    if not audit_path.exists():
        return []
    return [line for line in audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── S1: end-to-end two-brain proxy ──────────────────────────────────────────


class TestS1EndToEndProxy:
    def test_s1_lead_proxies_tree_file_changes_image_from_enrolled_peer(
        self, tmp_path, monkeypatch
    ):
        lead_client, _lead_state, _peer_ws, _lead_ws, wire = _two_brain_fixture(
            tmp_path, monkeypatch
        )

        # tree
        tree_resp = lead_client.get("/workspace/tree", params={"pane_id": "host-b:p1"})
        assert tree_resp.status_code == 200
        tree = tree_resp.json()
        assert tree["available"] is True
        assert tree["pane_id"] == "host-b:p1"
        paths = {entry["path"] for entry in tree["entries"]}
        assert "remote_only.py" in paths
        assert "local_only.py" not in paths

        # file
        file_resp = lead_client.get(
            "/workspace/file", params={"pane_id": "host-b:p1", "path": "remote_only.py"}
        )
        assert file_resp.status_code == 200
        file_body = file_resp.json()
        assert file_body["available"] is True
        assert file_body["pane_id"] == "host-b:p1"
        assert "modified-on-peer" in file_body["content"]

        # changes
        changes_resp = lead_client.get(
            "/workspace/changes",
            params={"pane_id": "host-b:p1", "path": "remote_only.py", "nested": "false"},
        )
        assert changes_resp.status_code == 200
        changes = changes_resp.json()
        assert changes["available"] is True
        assert changes["pane_id"] == "host-b:p1"
        assert changes["is_git_repo"] is True
        assert "modified-on-peer" in (changes["diff"] or "")

        # image
        img_resp = lead_client.get(
            "/workspace/image", params={"pane_id": "host-b:p1", "path": "shot.png"}
        )
        assert img_resp.status_code == 200
        assert img_resp.headers["content-type"].split(";")[0].strip() == "image/png"
        assert img_resp.content == PNG_BYTES
        for header, expected in EXPECTED_IMAGE_HEADERS.items():
            assert img_resp.headers.get(header) == expected

        # Verify real wire hits
        urls = [r["url"] for r in wire.requests]
        assert any("/crew/v1/workspace/tree" in u for u in urls)
        assert any("/crew/v1/workspace/file" in u for u in urls)
        assert any("/crew/v1/workspace/changes" in u for u in urls)
        assert any("/crew/v1/workspace/image" in u for u in urls)


# ── S2: fail-closed without roster or enrolled peer ─────────────────────────


class TestS2FailClosedNoRosterOrPeer:
    def test_s2_solo_brain_never_falls_back_to_local_workspace(self, tmp_path, monkeypatch):
        lead_ws = tmp_path / "lead-ws"
        lead_ws.mkdir()
        (lead_ws / "local_only.py").write_text("LOCAL\n", encoding="utf-8")
        (lead_ws / "shot.png").write_bytes(PNG_BYTES)

        solo_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(lead_ws), "w1:p9"), name="solo"
        )
        for route in ("/workspace/tree", "/workspace/file", "/workspace/changes"):
            resp = solo_client.get(route, params={"pane_id": "host-b:p1", "path": "local_only.py"})
            assert resp.status_code == 200
            body = resp.json()
            assert body["available"] is False
            assert "local_only.py" not in str(body.get("entries", []))
            assert body.get("content") is None

        img_resp = solo_client.get(
            "/workspace/image", params={"pane_id": "host-b:p1", "path": "shot.png"}
        )
        assert img_resp.status_code == 404
        assert img_resp.json() == {"detail": "unknown-path"}

    def test_s2_unknown_host_prefix_never_falls_back_to_local(self, tmp_path, monkeypatch):
        lead_client, _lead_state, _peer_ws, _lead_ws, _wire = _two_brain_fixture(
            tmp_path, monkeypatch
        )
        for route in ("/workspace/tree", "/workspace/file", "/workspace/changes", "/workspace/image"):
            resp = lead_client.get(route, params={"pane_id": "unrolled:p1", "path": "local_only.py"})
            assert resp.status_code == 422
            assert "unrolled" in resp.json()["detail"]

    def test_s2_service_corrupt_roster_and_bad_auth_fail_closed_401(self, tmp_path):
        def broken_loader():
            raise CrewRosterCorrupt("corrupt")

        service = CrewService(
            roster_loader=broken_loader,
            handlers={
                "workspace_tree": lambda pane_id=None, **kw: {"ok": True},
                "workspace_file": lambda pane_id=None, **kw: {"ok": True},
                "workspace_changes": lambda pane_id=None, **kw: {"ok": True},
                "workspace_image": lambda pane_id=None, **kw: {"ok": True},
            },
        )
        for path in (
            "/crew/v1/workspace/tree",
            "/crew/v1/workspace/file",
            "/crew/v1/workspace/changes",
            "/crew/v1/workspace/image",
        ):
            status, payload = service.handle(
                "GET", path, {"pane_id": "p1"}, None, getter(headers(SECRET)), PEER_DER
            )
            assert (status, payload) == (UNAUTHORIZED_STATUS, UNAUTHORIZED_BODY)

        # Incompatible protocol version refused with 400
        status, payload = service.handle(
            "GET",
            "/crew/v1/workspace/tree",
            {"pane_id": "p1"},
            None,
            getter({PROTOCOL_VERSION_HEADER: "99"}),
            PEER_DER,
        )
        assert status == 400
        assert payload["error"] == "crew_protocol_mismatch"


# ── S3: wrong secret on member -> 401/403 without leaking secrets ───────────


class TestS3AuthFailureMapping:
    def test_s3_wrong_secret_on_member_maps_to_401_without_leak(self, tmp_path, monkeypatch):
        lead_client, lead_state, _peer_ws, _lead_ws, _wire = _two_brain_fixture(
            tmp_path, monkeypatch, lead_secret="wrong-super-secret-token"
        )
        for route in ("/workspace/tree", "/workspace/file", "/workspace/changes", "/workspace/image"):
            resp = lead_client.get(route, params={"pane_id": "host-b:p1", "path": "remote_only.py"})
            assert resp.status_code in (401, 403, 502)
            assert "wrong-super-secret-token" not in resp.text
            assert "crew-secret-1" not in resp.text
            assert "local_only" not in resp.text
        assert _audit_lines(lead_state) == []

    def test_s3_error_detail_with_secret_is_masked_at_lead(self, tmp_path, monkeypatch):
        lead_state = tmp_path / "state-lead"
        write_lead_roster(lead_state, peers=("host-b",))
        transport = StubTransport(
            responses={
                "/crew/v1/workspace/file": (
                    403,
                    {"detail": f"denied: token {FAKE_PROVIDER_KEY}"},
                )
            }
        )
        gateway = make_gateway(lead_state, {"host-b": transport})
        lead_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=gateway, name="lead"
        )
        resp = lead_client.get("/workspace/file", params={"pane_id": "host-b:p1", "path": "a.py"})
        assert resp.status_code == 403
        assert FAKE_PROVIDER_KEY not in resp.text
        assert "[masked]" in resp.text


# ── S4: lead-side masking defense-in-depth ──────────────────────────────────


class TestS4LeadSideMasking:
    def test_s4_unmasked_peer_file_and_diff_are_masked_by_lead(self, tmp_path, monkeypatch):
        lead_state = tmp_path / "state-lead"
        write_lead_roster(lead_state, peers=("host-b",))
        raw_secret_text = f"key={FAKE_PROVIDER_KEY}\n{FAKE_PASSWORD_LINE}\n{FAKE_PEM}\n"
        transport = StubTransport(
            responses={
                "/crew/v1/workspace/file": (
                    200,
                    {
                        "pane_id": "p1",
                        "available": True,
                        "path": ".env",
                        "content": raw_secret_text,
                        "error": f"warn {FAKE_PROVIDER_KEY}",
                    },
                ),
                "/crew/v1/workspace/changes": (
                    200,
                    {
                        "pane_id": "p1",
                        "available": True,
                        "is_git_repo": True,
                        "entries": [],
                        "commits": [],
                        "diff": f"+++ b/.env\n+{raw_secret_text}",
                        "truncated": False,
                        "ref": None,
                    },
                ),
            }
        )
        gateway = make_gateway(lead_state, {"host-b": transport})
        lead_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=gateway, name="lead"
        )

        f_resp = lead_client.get("/workspace/file", params={"pane_id": "host-b:p1", "path": ".env"})
        assert f_resp.status_code == 200
        f_text = f_resp.text
        assert FAKE_PROVIDER_KEY not in f_text
        assert "sk-ant-" not in f_text  # hinted=False strips prefix too
        assert "super_secret_value_123" not in f_text
        assert "MIIEowIBAAKCAQEAv3secretKeyBodyLineOne" not in f_text
        assert "[masked:private-key]" in f_resp.json()["content"]

        c_resp = lead_client.get("/workspace/changes", params={"pane_id": "host-b:p1"})
        assert c_resp.status_code == 200
        c_text = c_resp.text
        assert FAKE_PROVIDER_KEY not in c_text
        assert "sk-ant-" not in c_text
        assert "super_secret_value_123" not in c_text
        assert "MIIEowIBAAKCAQEAv3secretKeyBodyLineTwo" not in c_text
        assert "[masked:private-key]" in c_resp.json()["diff"]


# ── S5: lead-side image verification & security headers ─────────────────────


class TestS5LeadImageDefenseInDepth:
    def test_s5_lead_resniffs_magic_bytes_and_overrides_peer_media_type(
        self, tmp_path, monkeypatch
    ):
        lead_state = tmp_path / "state-lead"
        write_lead_roster(lead_state, peers=("host-b",))
        transport = StubTransport(
            responses={
                "/crew/v1/workspace/image": (
                    200,
                    {
                        "ok": True,
                        "media_type": "text/html",  # forged by peer
                        "size": len(PNG_BYTES),
                        "data_b64": base64.b64encode(PNG_BYTES).decode("ascii"),
                    },
                )
            }
        )
        gateway = make_gateway(lead_state, {"host-b": transport})
        lead_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=gateway, name="lead"
        )
        resp = lead_client.get("/workspace/image", params={"pane_id": "host-b:p1", "path": "x.png"})
        assert resp.status_code == 200
        assert resp.headers["content-type"].split(";")[0].strip() == "image/png"
        assert resp.content == PNG_BYTES
        for header, expected in EXPECTED_IMAGE_HEADERS.items():
            assert resp.headers.get(header) == expected

    @pytest.mark.parametrize(
        "payload",
        [
            b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
            b"<html><script>alert(1)</script></html>",
            b"not an image",
            b"",
        ],
    )
    def test_s5_lead_rejects_svg_or_non_raster_from_peer_with_415(
        self, tmp_path, monkeypatch, payload
    ):
        lead_state = tmp_path / "state-lead"
        write_lead_roster(lead_state, peers=("host-b",))
        transport = StubTransport(
            responses={
                "/crew/v1/workspace/image": (
                    200,
                    {
                        "ok": True,
                        "media_type": "image/png",  # lying peer
                        "size": len(payload),
                        "data_b64": base64.b64encode(payload).decode("ascii"),
                    },
                )
            }
        )
        gateway = make_gateway(lead_state, {"host-b": transport})
        lead_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=gateway, name="lead"
        )
        resp = lead_client.get("/workspace/image", params={"pane_id": "host-b:p1", "path": "evil.png"})
        assert resp.status_code == 415
        assert resp.json() == {"detail": "unsupported image format"}

    def test_s5_lead_rejects_oversized_base64_with_413(self, tmp_path, monkeypatch):
        lead_state = tmp_path / "state-lead"
        write_lead_roster(lead_state, peers=("host-b",))
        max_b64 = ((workspace.MAX_IMAGE_BYTES + 2) // 3) * 4
        transport = StubTransport(
            responses={
                "/crew/v1/workspace/image": (
                    200,
                    {
                        "ok": True,
                        "media_type": "image/png",
                        "size": workspace.MAX_IMAGE_BYTES + 4,
                        "data_b64": "A" * (max_b64 + 4),
                    },
                )
            }
        )
        gateway = make_gateway(lead_state, {"host-b": transport})
        lead_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=gateway, name="lead"
        )
        resp = lead_client.get("/workspace/image", params={"pane_id": "host-b:p1", "path": "huge.png"})
        assert resp.status_code == 413
        assert resp.json() == {"detail": "image too large"}

    def test_s5_lead_rejects_invalid_base64_with_502(self, tmp_path, monkeypatch):
        lead_state = tmp_path / "state-lead"
        write_lead_roster(lead_state, peers=("host-b",))
        transport = StubTransport(
            responses={
                "/crew/v1/workspace/image": (
                    200,
                    {
                        "ok": True,
                        "media_type": "image/png",
                        "size": 4,
                        "data_b64": "!!!not-base64!!!",
                    },
                )
            }
        )
        gateway = make_gateway(lead_state, {"host-b": transport})
        lead_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=gateway, name="lead"
        )
        resp = lead_client.get("/workspace/image", params={"pane_id": "host-b:p1", "path": "bad.png"})
        assert resp.status_code == 502


# ── S6: zero audit lines, local-only search/exist, asyncio.to_thread ────────


class TestS6AuditAndConcurrencyInvariants:
    def test_s6_proxied_reads_write_zero_audit_lines_on_success_and_failure(
        self, tmp_path, monkeypatch
    ):
        lead_client, lead_state, _peer_ws, _lead_ws, _wire = _two_brain_fixture(
            tmp_path, monkeypatch
        )
        assert lead_client.get("/workspace/tree", params={"pane_id": "host-b:p1"}).status_code == 200
        assert lead_client.get("/workspace/file", params={"pane_id": "host-b:p1", "path": "remote_only.py"}).status_code == 200
        assert lead_client.get("/workspace/changes", params={"pane_id": "host-b:p1"}).status_code == 200
        assert lead_client.get("/workspace/image", params={"pane_id": "host-b:p1", "path": "shot.png"}).status_code == 200
        assert _audit_lines(lead_state) == []

        # Transport failure (CrewUnreachable) also writes zero audit lines
        down_state = tmp_path / "state-down"
        write_lead_roster(down_state, peers=("host-b",))
        down_gw = make_gateway(down_state, {"host-b": StubTransport(fail_all=True)})
        down_client = _make_app(
            tmp_path, monkeypatch, LocalWorkspaceTools(str(tmp_path)), crew=down_gw, name="down"
        )
        for route in ("/workspace/tree", "/workspace/file", "/workspace/changes", "/workspace/image"):
            resp = down_client.get(route, params={"pane_id": "host-b:p1", "path": "a.py"})
            assert resp.status_code == 503
        assert _audit_lines(down_state) == []

    def test_s6_search_and_exist_remain_local_only_on_enrolled_peer(
        self, tmp_path, monkeypatch
    ):
        lead_client, _lead_state, _peer_ws, _lead_ws, wire = _two_brain_fixture(
            tmp_path, monkeypatch
        )
        s_resp = lead_client.get(
            "/workspace/search", params={"pane_id": "host-b:p1", "q": "remote_only"}
        )
        assert s_resp.status_code == 200
        assert s_resp.json()["available"] is False
        assert "local-only" in s_resp.json()["error"]

        e_resp = lead_client.post(
            "/workspace/exist",
            params={"pane_id": "host-b:p1"},
            json={"paths": ["remote_only.py"]},
        )
        assert e_resp.status_code == 200
        assert e_resp.json()["available"] is False
        assert "local-only" in e_resp.json()["error"]

        # Zero wire requests for search or exist
        assert wire.requests == []

    def test_s6_remote_calls_use_asyncio_to_thread(self, tmp_path, monkeypatch):
        lead_client, _lead_state, _peer_ws, _lead_ws, _wire = _two_brain_fixture(
            tmp_path, monkeypatch
        )
        thread_calls: list = []
        real_to_thread = asyncio.to_thread

        async def spy_to_thread(func, *args, **kwargs):
            thread_calls.append(func)
            return await real_to_thread(func, *args, **kwargs)

        monkeypatch.setattr(server_module.asyncio, "to_thread", spy_to_thread)

        assert lead_client.get("/workspace/tree", params={"pane_id": "host-b:p1"}).status_code == 200
        assert lead_client.get("/workspace/file", params={"pane_id": "host-b:p1", "path": "remote_only.py"}).status_code == 200
        assert lead_client.get("/workspace/changes", params={"pane_id": "host-b:p1"}).status_code == 200
        assert lead_client.get("/workspace/image", params={"pane_id": "host-b:p1", "path": "shot.png"}).status_code == 200
        assert len(thread_calls) >= 4
