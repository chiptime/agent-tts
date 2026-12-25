"""Tests for workspace.read_image and GET /workspace/image (P132-26a S1..S5)."""

from __future__ import annotations

import asyncio
import builtins
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from herdr_brain import pairing
from herdr_brain import server as server_module
from herdr_brain import workspace
from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK

# Minimal valid raster magic headers / payloads
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
GIF87A_BYTES = b"GIF87a\x01\x00\x01\x00\x00\x00\x00;"
GIF89A_BYTES = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"
WEBP_BYTES = b"RIFF\x14\x00\x00\x00WEBP" + b"VP8 \x08\x00\x00\x00" + b"\x00" * 8
BMP_BYTES = b"BM\x36\x00\x00\x00\x00\x00\x00\x00\x36\x00\x00\x00"
ICO_BYTES = b"\x00\x00\x01\x00\x01\x00\x10\x10\x00\x00\x01\x00\x20\x00"

EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "content-security-policy": "default-src 'none'; sandbox",
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
}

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
        if self._agent is not None and pane_id == self._agent.pane_id:
            return self._agent
        return None


class RemotePeerGateway:
    """Duck-typed gateway: one pane id routes to an enrolled peer."""

    def route_pane(self, pane_id):
        return "host-b" if pane_id == "other:p1" else None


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
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "shot.png").write_bytes(PNG_BYTES)
    (root / "photo.jpg").write_bytes(JPEG_BYTES)
    (root / "anim87.gif").write_bytes(GIF87A_BYTES)
    (root / "anim89.gif").write_bytes(GIF89A_BYTES)
    (root / "pic.webp").write_bytes(WEBP_BYTES)
    (root / "raw.bmp").write_bytes(BMP_BYTES)
    (root / "fav.ico").write_bytes(ICO_BYTES)
    (root / "fake.png").write_text("<html><script>alert(1)</script></html>", encoding="utf-8")
    (root / "plain.png").write_text("just plain text renamed to png", encoding="utf-8")
    (root / "empty.png").write_bytes(b"")
    (root / "icon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', encoding="utf-8")
    (root / "svg_as_png.png").write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    (root / "sub").mkdir()
    (root / "sub" / "nested.png").write_bytes(PNG_BYTES)
    return root


# ── S1: valid raster formats & security headers ──────────────────────────────


class TestReadImageUnit:
    def test_max_image_bytes_is_16_mib(self):
        assert workspace.MAX_IMAGE_BYTES == 16 * 1024 * 1024

    @pytest.mark.parametrize(
        ("filename", "payload", "expected_mime"),
        [
            ("shot.png", PNG_BYTES, "image/png"),
            ("photo.jpg", JPEG_BYTES, "image/jpeg"),
            ("anim87.gif", GIF87A_BYTES, "image/gif"),
            ("anim89.gif", GIF89A_BYTES, "image/gif"),
            ("pic.webp", WEBP_BYTES, "image/webp"),
            ("raw.bmp", BMP_BYTES, "image/bmp"),
            ("fav.ico", ICO_BYTES, "image/x-icon"),
        ],
    )
    def test_s1_magic_sniff_returns_exact_mime_and_bytes(
        self, ws: Path, filename: str, payload: bytes, expected_mime: str
    ):
        result = workspace.read_image(str(ws), filename)
        assert result["ok"] is True
        assert result["status"] == 200
        assert result["media_type"] == expected_mime
        assert result["data"] == payload
        assert result["size"] == len(payload)

    def test_s1_magic_bytes_win_over_extension(self, ws: Path):
        # PNG payload with a .jpg extension must be served as image/png
        (ws / "actually_png.jpg").write_bytes(PNG_BYTES)
        result = workspace.read_image(str(ws), "actually_png.jpg")
        assert result["ok"] is True
        assert result["media_type"] == "image/png"

    def test_s1_symlink_inside_root_is_allowed(self, ws: Path):
        link = ws / "inside_link.png"
        link.symlink_to(ws / "sub" / "nested.png")
        result = workspace.read_image(str(ws), "inside_link.png")
        assert result["ok"] is True
        assert result["media_type"] == "image/png"
        assert result["data"] == PNG_BYTES

    @pytest.mark.parametrize(
        "filename",
        ["fake.png", "plain.png", "empty.png"],
    )
    def test_s2_non_image_bytes_refused_with_415(self, ws: Path, filename: str):
        result = workspace.read_image(str(ws), filename)
        assert result == {
            "ok": False,
            "status": 415,
            "error": "unsupported image format",
        }

    def test_s2_bad_webp_riff_without_webp_marker_is_415(self, ws: Path):
        (ws / "wav.webp").write_bytes(b"RIFF\x10\x00\x00\x00WAVEfmt ")
        result = workspace.read_image(str(ws), "wav.webp")
        assert result["ok"] is False
        assert result["status"] == 415
        assert result["error"] == "unsupported image format"

    @pytest.mark.parametrize("filename", ["icon.svg", "svg_as_png.png"])
    def test_s4_svg_never_served_as_bytes(self, ws: Path, filename: str):
        result = workspace.read_image(str(ws), filename)
        assert result == {
            "ok": False,
            "status": 415,
            "error": "unsupported image format",
        }

    def test_s3_oversized_file_refused_without_opening(self, ws: Path, monkeypatch):
        big = ws / "huge.png"
        with open(big, "wb") as f:
            f.write(PNG_BYTES)
            f.seek(workspace.MAX_IMAGE_BYTES + 1024 * 1024 - 1)
            f.write(b"\x00")
        assert big.stat().st_size == 17 * 1024 * 1024

        opened: list = []
        real_open = builtins.open

        def spy_open(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", spy_open)
        result = workspace.read_image(str(ws), "huge.png")

        assert result["ok"] is False
        assert result["status"] == 413
        assert result["error"] == "image too large"
        assert result["size"] == 17 * 1024 * 1024
        assert result["limit"] == workspace.MAX_IMAGE_BYTES
        assert not any("huge.png" in p for p in opened), f"open() called on huge.png: {opened}"

    def test_s3_concurrent_growth_caught_on_read(self, ws: Path, monkeypatch):
        growing = ws / "growing.png"
        growing.write_bytes(PNG_BYTES)

        class FakeStat:
            st_mode = stat.S_IFREG | 0o644
            st_size = len(PNG_BYTES)

        class FakeHandle:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, n=-1):
                # Simulate file growing past MAX_IMAGE_BYTES between stat() and read()
                assert n == workspace.MAX_IMAGE_BYTES + 1
                return PNG_BYTES + b"\x00" * (workspace.MAX_IMAGE_BYTES + 1 - len(PNG_BYTES))

        target = growing.resolve()
        real_stat = Path.stat

        def fake_stat(self, *args, **kwargs):
            if self == target:
                return FakeStat()
            return real_stat(self, *args, **kwargs)

        real_open = builtins.open

        def fake_open(file, *args, **kwargs):
            if Path(file) == target:
                return FakeHandle()
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", fake_stat)
        monkeypatch.setattr(builtins, "open", fake_open)
        result = workspace.read_image(str(ws), "growing.png")
        assert result["ok"] is False
        assert result["status"] == 413
        assert result["error"] == "image too large"

    def test_s5_containment_and_missing_return_uniform_404(self, tmp_path: Path, ws: Path):
        outside = tmp_path / "secret.png"
        outside.write_bytes(PNG_BYTES)
        escape = ws / "escape.png"
        escape.symlink_to(outside)

        cases = [
            "escape.png",
            "../secret.png",
            "sub/../../secret.png",
            str(outside),
            "/etc/passwd",
            "shot.png\x00.txt",
            "does-not-exist.png",
            "sub",
            "",
            "   ",
        ]
        for rel in cases:
            result = workspace.read_image(str(ws), rel)
            assert result == {
                "ok": False,
                "status": 404,
                "error": "unknown-path",
            }, f"unexpected result for {rel!r}: {result}"

    def test_s5_fifo_is_refused_without_opening(self, ws: Path, monkeypatch):
        if not hasattr(os, "mkfifo"):
            pytest.skip("mkfifo unavailable")
        fifo = ws / "pipe.png"
        os.mkfifo(fifo)

        opened: list = []
        real_open = builtins.open

        def spy_open(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", spy_open)
        result = workspace.read_image(str(ws), "pipe.png")
        assert result == {"ok": False, "status": 404, "error": "unknown-path"}
        assert not any("pipe.png" in p for p in opened)

    def test_s5_missing_root_returns_uniform_404(self, tmp_path: Path):
        missing = tmp_path / "no-such-dir"
        assert workspace.read_image(str(missing), "shot.png") == {
            "ok": False,
            "status": 404,
            "error": "unknown-path",
        }
        assert workspace.read_image("", "shot.png") == {
            "ok": False,
            "status": 404,
            "error": "unknown-path",
        }


# ── HTTP Route: GET /workspace/image ─────────────────────────────────────────


class TestWorkspaceImageRoute:
    @pytest.mark.parametrize(
        ("filename", "payload", "expected_mime"),
        [
            ("shot.png", PNG_BYTES, "image/png"),
            ("photo.jpg", JPEG_BYTES, "image/jpeg"),
            ("anim89.gif", GIF89A_BYTES, "image/gif"),
            ("pic.webp", WEBP_BYTES, "image/webp"),
            ("raw.bmp", BMP_BYTES, "image/bmp"),
            ("fav.ico", ICO_BYTES, "image/x-icon"),
        ],
    )
    def test_s1_route_serves_raster_with_all_security_headers(
        self, tmp_path, monkeypatch, ws: Path, filename: str, payload: bytes, expected_mime: str
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": filename})
        assert resp.status_code == 200
        assert resp.headers["content-type"].split(";")[0].strip() == expected_mime
        assert resp.content == payload
        for header, expected in EXPECTED_HEADERS.items():
            assert resp.headers.get(header) == expected, f"header {header}: {resp.headers.get(header)!r}"

    def test_s2_route_returns_415_for_text_or_html_renamed_png(
        self, tmp_path, monkeypatch, ws: Path
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        for name in ("fake.png", "plain.png", "empty.png"):
            resp = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": name})
            assert resp.status_code == 415
            assert resp.json() == {"detail": "unsupported image format"}
            assert name not in resp.text

    def test_s3_route_returns_413_without_opening_oversized_file(
        self, tmp_path, monkeypatch, ws: Path
    ):
        big = ws / "huge.png"
        with open(big, "wb") as f:
            f.write(PNG_BYTES)
            f.seek(17 * 1024 * 1024 - 1)
            f.write(b"\x00")

        opened: list = []
        real_open = builtins.open

        def spy_open(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", spy_open)
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": "huge.png"})
        assert resp.status_code == 413
        assert resp.json() == {"detail": "image too large"}
        assert "huge.png" not in resp.text
        assert not any("huge.png" in p for p in opened)

    def test_s4_route_refuses_svg_with_415_and_file_route_still_serves_text(
        self, tmp_path, monkeypatch, ws: Path
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        for name in ("icon.svg", "svg_as_png.png"):
            resp = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": name})
            assert resp.status_code == 415
            assert resp.json() == {"detail": "unsupported image format"}
            assert "<svg" not in resp.text

        # Text still goes through /workspace/file
        file_resp = client.get("/workspace/file", params={"pane_id": "w1:p9", "path": "icon.svg"})
        assert file_resp.status_code == 200
        assert "<svg" in file_resp.json()["content"]

    def test_s5_route_uniform_404_with_zero_path_or_secret_echo(
        self, tmp_path, monkeypatch, ws: Path
    ):
        outside = tmp_path / "sk_secret_token_path.png"
        outside.write_bytes(PNG_BYTES)
        escape = ws / "escape.png"
        escape.symlink_to(outside)

        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        for bad_path in (
            "escape.png",
            "../sk_secret_token_path.png",
            str(outside),
            "missing_secret_xyz.png",
            "sub",
            "a\x00b.png",
        ):
            resp = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": bad_path})
            assert resp.status_code == 404
            assert resp.json() == {"detail": "unknown-path"}
            assert "sk_secret_token_path" not in resp.text
            assert "missing_secret_xyz" not in resp.text

    def test_s5_missing_or_invalid_query_params_have_zero_input_echo(
        self, tmp_path, monkeypatch, ws: Path
    ):
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))

        resp_missing = client.get("/workspace/image", params={"pane_id": "w1:p9"})
        assert resp_missing.status_code == 422
        body = resp_missing.json()
        assert body == {"detail": "missing path"}
        assert "input" not in resp_missing.text

        resp_blank = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": "   "})
        assert resp_blank.status_code == 422
        assert resp_blank.json() == {"detail": "missing path"}

        bad_pane = "secret_pane_\n_value"
        resp_bad_pane = client.get("/workspace/image", params={"pane_id": bad_pane, "path": "shot.png"})
        assert resp_bad_pane.status_code == 422
        assert resp_bad_pane.json() == {"detail": "invalid pane_id"}
        assert "secret_pane" not in resp_bad_pane.text
        assert "shot.png" not in resp_bad_pane.text

    def test_s5_remote_crew_pane_and_unavailable_pane_fail_closed_404(
        self, tmp_path, monkeypatch, ws: Path
    ):
        # Remote crew pane
        client = make_client(
            tmp_path,
            monkeypatch,
            StubTools(make_agent(str(ws))),
            crew=RemotePeerGateway(),
        )
        resp = client.get("/workspace/image", params={"pane_id": "other:p1", "path": "shot.png"})
        assert resp.status_code == 404
        assert resp.json() == {"detail": "unknown-path"}

        # Unavailable pane
        client_none = make_client(tmp_path, monkeypatch, StubTools(agent=None))
        resp_none = client_none.get("/workspace/image", params={"pane_id": "w1:p9", "path": "shot.png"})
        assert resp_none.status_code == 404
        assert resp_none.json() == {"detail": "unknown-path"}

    def test_s5_route_is_device_gated_when_pairing_enforced(
        self, tmp_path, monkeypatch, ws: Path
    ):
        state = tmp_path / "state"
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        store = pairing.PairingStore(state)
        minted = store.mint()
        status, outcome = store.claim(minted["code"], "phone")
        assert status == "ok", outcome
        token = outcome["token"]

        # No bearer -> 403
        unauth = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": "shot.png"})
        assert unauth.status_code == 403
        assert NOT_PAIRED in unauth.text

        # Query token is NOT accepted on /workspace/image
        query_tok = client.get(
            "/workspace/image",
            params={"pane_id": "w1:p9", "path": "shot.png", "device_token": token},
        )
        assert query_tok.status_code == 403

        # Valid bearer -> 200
        ok = client.get(
            "/workspace/image",
            params={"pane_id": "w1:p9", "path": "shot.png"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert ok.status_code == 200
        assert ok.content == PNG_BYTES

    def test_s5_route_offloads_read_image_via_asyncio_to_thread(
        self, tmp_path, monkeypatch, ws: Path
    ):
        calls: list = []
        real_to_thread = asyncio.to_thread

        async def spy_to_thread(func, *args, **kwargs):
            calls.append((func, args))
            return await real_to_thread(func, *args, **kwargs)

        monkeypatch.setattr(server_module.asyncio, "to_thread", spy_to_thread)
        client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(ws))))
        resp = client.get("/workspace/image", params={"pane_id": "w1:p9", "path": "shot.png"})
        assert resp.status_code == 200
        assert any(func is workspace.read_image for func, _ in calls), (
            f"expected asyncio.to_thread(workspace.read_image, ...), got {calls!r}"
        )
