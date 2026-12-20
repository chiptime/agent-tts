"""POST /pane/upload (P132-14b): the HTTP wiring of ``uploads.py``.

The pure module (P132-14a) decides what a file IS and where it lives; this
route only exposes it. Pinned here, through the public interface:

- S1: a declared oversized body is a 413 BEFORE the handler reads a byte,
  and a body with no Content-Length is cut at the cap.
- S2: magic bytes beat the client's name / Content-Type.
- S3: the file lands in ``<state_dir>/uploads`` (0700) under a server-built
  name; the response carries that path; the save runs off the event loop.
- S4: write gate (device + Origin) for the new route.
- S5: one ``upload`` audit event per attempt, never the client filename,
  the content or a server path.
- S6: the TTL sweep wiring (boot pass + throttled cycle job) deletes expired
  files and never takes the server down.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from herdr_brain import pairing
from herdr_brain import server as server_module
from herdr_brain import uploads
from herdr_brain.config import Settings
from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK, TSNET, FakeTools

PANE = "w1:p9"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
MB = 1024 * 1024


class UploadTools(FakeTools):
    """BrainTools double: only ``panes`` exist (exact match, no fallback)."""

    panes = {PANE}

    def pane_info(self, pane_id=None):
        if pane_id in type(self).panes:
            return {"pane_id": pane_id, "agent": "opencode", "cwd": "/x"}
        return None


class RemotePeerGateway:
    """Duck-typed crew gateway: one pane id routes to an enrolled peer."""

    def route_pane(self, pane_id):
        return "host-b" if pane_id == "other:p1" else None


def make_app(tmp_path, monkeypatch, *, crew=None, watcher=None, **overrides):
    UploadTools.panes = {PANE}
    monkeypatch.setattr(server_module, "BrainTools", UploadTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(tmp_path / "state"),
    }
    kwargs.update(overrides)
    return server_module.create_app(
        settings=Settings(**kwargs), crew=crew, watcher=watcher
    )


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def app(tmp_path, monkeypatch):
    return make_app(tmp_path, monkeypatch)


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, base_url=LOOPBACK)


def post_file(client, name="note.png", data=PNG, ctype="image/png", pane=PANE, **kw):
    return client.post(
        "/pane/upload",
        data={"pane_id": pane} if pane is not None else {},
        files={"file": (name, data, ctype)},
        **kw,
    )


def audit_lines(state: Path) -> list:
    path = state / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def upload_events(state: Path) -> list:
    return [line for line in audit_lines(state) if line["action"] == "upload"]


def saved_files(state: Path) -> list:
    directory = state / "uploads"
    return sorted(directory.iterdir()) if directory.exists() else []


# ── raw ASGI driver: observe exactly what the handler reads ──────────────────


def asgi_post(app, headers, receive):
    sent = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/pane/upload",
        "raw_path": b"/pane/upload",
        "root_path": "",
        "query_string": b"",
        "headers": [(k.encode(), v.encode()) for k, v in headers],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8741),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], body


BASE_HEADERS = [
    ("host", "127.0.0.1:8741"),
    ("content-type", "multipart/form-data; boundary=bnd"),
]

MULTIPART_HEAD = (
    b"--bnd\r\n"
    b'Content-Disposition: form-data; name="pane_id"\r\n\r\n'
    + PANE.encode()
    + b"\r\n--bnd\r\n"
    b'Content-Disposition: form-data; name="file"; filename="big.txt"\r\n'
    b"Content-Type: text/plain\r\n\r\n"
)


# ── S1: 413 before buffering ─────────────────────────────────────────────────


class TestOversize:
    def test_s1_declared_oversize_is_413_without_reading_the_body(self, app, state):
        async def receive():
            raise AssertionError("the handler must not read the body")

        status, body = asgi_post(
            app,
            BASE_HEADERS + [("content-length", str(11 * MB))],
            receive,
        )
        assert status == 413
        assert not (state / "uploads").exists()
        events = upload_events(state)
        assert [e["detail"]["outcome"] for e in events] == ["too_large"]

    def test_s1_knob_lowers_the_cap(self, client, state, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_MAX_UPLOAD_MB", "1")
        resp = post_file(client, "big.txt", b"a" * (2 * MB), "text/plain")
        assert resp.status_code == 413
        assert saved_files(state) == []

    def test_s1_body_without_content_length_is_cut_at_the_cap(
        self, app, state, monkeypatch
    ):
        monkeypatch.setenv("HERDR_BRAIN_MAX_UPLOAD_MB", "1")
        chunk = b"A" * 65536
        pulled = {"n": 0}

        async def receive():
            pulled["n"] += 1
            if pulled["n"] == 1:
                return {
                    "type": "http.request",
                    "body": MULTIPART_HEAD + chunk,
                    "more_body": True,
                }
            if pulled["n"] > 200:
                raise AssertionError("the stream was not abandoned at the cap")
            return {"type": "http.request", "body": chunk, "more_body": True}

        status, _ = asgi_post(app, BASE_HEADERS, receive)
        assert status == 413
        # cap (1 MiB) + framing slack (64 KiB) + the chunk that crossed it
        assert pulled["n"] * len(chunk) <= MB + uploads.MULTIPART_OVERHEAD_BYTES + 3 * len(chunk)
        assert saved_files(state) == []

    def test_s1_file_over_the_cap_inside_the_framing_slack_is_still_413(
        self, client, state, monkeypatch
    ):
        monkeypatch.setenv("HERDR_BRAIN_MAX_UPLOAD_MB", "1")
        # The wire body passes the Content-Length pre-check (slack), the
        # hard cap on the FILE bytes still refuses it.
        resp = post_file(client, "edge.txt", b"a" * (MB + 10), "text/plain")
        assert resp.status_code == 413
        assert saved_files(state) == []

    def test_s1_a_file_exactly_at_the_cap_is_accepted(
        self, client, state, monkeypatch
    ):
        monkeypatch.setenv("HERDR_BRAIN_MAX_UPLOAD_MB", "1")
        resp = post_file(client, "edge.txt", b"a" * MB, "text/plain")
        assert resp.status_code == 200
        assert resp.json()["size_bytes"] == MB


# ── S2: bytes beat names ─────────────────────────────────────────────────────


class TestTypeDecision:
    def test_s2_png_named_txt_is_saved_as_png(self, client, state):
        resp = post_file(client, "photo.txt", PNG, "text/plain")
        assert resp.status_code == 200
        body = resp.json()
        assert body["mime"] == "image/png"
        assert body["path"].endswith(".png")
        assert Path(body["path"]).read_bytes() == PNG

    def test_s2_text_named_png_is_refused(self, client, state):
        resp = post_file(client, "fake.png", b"just some notes\n", "image/png")
        assert resp.status_code == 415
        assert saved_files(state) == []

    def test_s2_svg_is_refused_whatever_it_is_called(self, client, state):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>'
        resp = post_file(client, "logo.txt", svg, "text/plain")
        assert resp.status_code == 415
        assert saved_files(state) == []

    def test_s2_plain_text_with_an_allowed_name_is_accepted(self, client, state):
        resp = post_file(client, "notes.md", b"# hi\n", "text/markdown")
        assert resp.status_code == 200
        assert resp.json()["mime"] == "text/markdown"
        assert resp.json()["path"].endswith(".md")

    def test_s2_empty_upload_is_400(self, client, state):
        resp = post_file(client, "empty.txt", b"", "text/plain")
        assert resp.status_code == 400
        assert saved_files(state) == []

    def test_s2_refusals_never_echo_the_client_name_or_server_paths(
        self, client, state
    ):
        resp = post_file(client, "very-secret-name.exe", b"MZ\x90\x00", "application/x-msdownload")
        assert resp.status_code == 415
        text = resp.text
        assert "very-secret-name" not in text
        assert str(state) not in text
        assert ".exe" not in text
        assert "MZ" not in text


# ── S3: storage, response, thread ────────────────────────────────────────────


class TestStorage:
    def test_s3_saves_under_state_uploads_with_a_server_built_name(
        self, client, state
    ):
        resp = post_file(client, "../../etc/passwd.txt", b"hello\n", "text/plain")
        assert resp.status_code == 200
        body = resp.json()
        path = Path(body["path"])
        assert path.is_absolute()
        assert path.parent == (state / "uploads").resolve() or path.parent == state / "uploads"
        assert path.read_bytes() == b"hello\n"
        assert re.fullmatch(r"w1p9-[0-9a-z]+-[0-9a-f]{8}\.txt", path.name)
        assert "passwd" not in str(path)
        assert body["ok"] is True
        assert body["pane_id"] == PANE
        assert body["filename"] == path.name
        assert body["size_bytes"] == 6
        assert len(body["sha256_prefix"]) == 16
        assert stat.S_IMODE(os.stat(state / "uploads").st_mode) == 0o700
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert [p.name for p in saved_files(state)] == [path.name]

    def test_s3_a_hostile_pane_id_cannot_steer_the_path(
        self, tmp_path, monkeypatch, state
    ):
        app = make_app(tmp_path, monkeypatch)
        hostile = "../../evil:p/../1"
        UploadTools.panes = {hostile}
        client = TestClient(app, base_url=LOOPBACK)
        resp = post_file(client, "a.txt", b"x\n", "text/plain", pane=hostile)
        assert resp.status_code == 200
        path = Path(resp.json()["path"])
        assert path.parent.name == "uploads"
        assert path.name.startswith("evilp1-")
        assert not (tmp_path / "evil").exists()

    def test_s3_the_save_runs_off_the_event_loop(self, client, monkeypatch):
        seen = {}
        real = uploads.save_upload

        def spy(**kwargs):
            try:
                asyncio.get_running_loop()
                seen["in_loop"] = True
            except RuntimeError:
                seen["in_loop"] = False
            return real(**kwargs)

        monkeypatch.setattr(uploads, "save_upload", spy)
        resp = post_file(client)
        assert resp.status_code == 200
        assert seen == {"in_loop": False}

    def test_s3_unknown_pane_is_404_and_nothing_is_saved(self, client, state):
        resp = post_file(client, pane="w9:p9")
        assert resp.status_code == 404
        assert saved_files(state) == []
        assert [e["detail"]["outcome"] for e in upload_events(state)] == ["unknown_pane"]

    def test_s3_missing_pane_id_is_422(self, client, state):
        resp = post_file(client, pane=None)
        assert resp.status_code == 422
        assert saved_files(state) == []

    def test_s3_missing_file_is_422(self, client, state):
        resp = client.post(
            "/pane/upload", data={"pane_id": PANE}, files={"other": ("a.txt", b"x", "text/plain")}
        )
        assert resp.status_code == 422
        assert saved_files(state) == []

    def test_s3_non_multipart_body_is_415(self, client, state):
        resp = client.post("/pane/upload", json={"pane_id": PANE})
        assert resp.status_code == 415
        assert saved_files(state) == []

    def test_s3_remote_crew_pane_is_refused_and_nothing_is_saved(
        self, tmp_path, monkeypatch, state
    ):
        app = make_app(tmp_path, monkeypatch, crew=RemotePeerGateway())
        client = TestClient(app, base_url=LOOPBACK)
        resp = post_file(client, pane="other:p1")
        assert resp.status_code == 422
        assert saved_files(state) == []

    def test_s3_a_disk_failure_is_a_generic_500(self, client, state, monkeypatch):
        def boom(**kwargs):
            raise OSError(28, "No space left on device: /secret/path")

        monkeypatch.setattr(uploads, "save_upload", boom)
        resp = post_file(client)
        assert resp.status_code == 500
        assert "/secret/path" not in resp.text
        assert [e["detail"]["outcome"] for e in upload_events(state)] == ["error"]


# ── S4: the write gate ───────────────────────────────────────────────────────


def pair_device(state_dir, label="phone"):
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


class TestWriteGate:
    def make(self, tmp_path, monkeypatch, base_url):
        app = make_app(tmp_path, monkeypatch, allow_any_host=False)
        return TestClient(app, base_url=base_url)

    def test_s4_unpaired_client_is_403_and_nothing_is_saved(
        self, tmp_path, monkeypatch, state
    ):
        client = self.make(tmp_path, monkeypatch, LOOPBACK)
        pair_device(state)  # enforcement is on once a device exists
        resp = post_file(client)
        assert resp.status_code == 403
        assert resp.json()["detail"] == "dispositivo no emparejado"
        assert saved_files(state) == []

    def test_s4_remote_host_without_origin_is_403(
        self, tmp_path, monkeypatch, state
    ):
        client = self.make(tmp_path, monkeypatch, TSNET)
        token = pair_device(state)
        resp = post_file(client, headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403
        assert saved_files(state) == []

    def test_s4_paired_device_with_origin_passes_and_is_attributed(
        self, tmp_path, monkeypatch, state
    ):
        client = self.make(tmp_path, monkeypatch, TSNET)
        token = pair_device(state, label="phone-7")
        resp = post_file(
            client,
            headers={"Authorization": f"Bearer {token}", "Origin": TSNET},
        )
        assert resp.status_code == 200
        assert upload_events(state)[0]["device"] == "phone-7"

    def test_s4_cross_origin_is_refused(self, tmp_path, monkeypatch, state):
        client = self.make(tmp_path, monkeypatch, TSNET)
        token = pair_device(state)
        resp = post_file(
            client,
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "https://evil.example",
            },
        )
        assert resp.status_code == 403
        assert saved_files(state) == []


# ── S5: audit ────────────────────────────────────────────────────────────────


class TestAudit:
    def test_s5_a_saved_upload_leaves_one_upload_event(self, client, state):
        resp = post_file(client, "TOP-SECRET-report.txt", b"PRIVATE-MARKER\n", "text/plain")
        assert resp.status_code == 200
        events = upload_events(state)
        assert len(events) == 1
        event = events[0]
        assert event["pane_id"] == PANE
        assert event["detail"] == {
            "outcome": "saved",
            "bytes": len(b"PRIVATE-MARKER\n"),
            "ext": "txt",
            "mime": "text/plain",
        }
        raw = (state / "audit.log").read_text("utf-8")
        assert "TOP-SECRET" not in raw
        assert "PRIVATE-MARKER" not in raw
        assert str(state) not in raw

    def test_s5_metadata_survives_content_none_mode(self, tmp_path, monkeypatch, state):
        app = make_app(tmp_path, monkeypatch, audit_content="none")
        client = TestClient(app, base_url=LOOPBACK)
        assert post_file(client).status_code == 200
        detail = upload_events(state)[0]["detail"]
        assert detail["ext"] == "png"
        assert detail["mime"] == "image/png"
        assert detail["outcome"] == "saved"

    def test_s5_refusals_are_audited_without_the_client_name(self, client, state):
        post_file(client, "evil-name.png", b"not an image\n", "image/png")
        events = upload_events(state)
        assert [e["detail"]["outcome"] for e in events] == ["unsupported_type"]
        assert "evil-name" not in (state / "audit.log").read_text("utf-8")


# ── S6: TTL sweep wiring ─────────────────────────────────────────────────────


class FakeHub:
    pass


class CycleWatcher:
    """Minimal injected watcher that records the cycle jobs it is given."""

    def __init__(self):
        self.hub = FakeHub()
        self.jobs = []
        self._baseline = None

    def attach_cycle_job(self, job):
        self.jobs.append(job)

    def attach_send_tracker(self, tracker):
        pass

    def last_known_status(self, pane_id):
        return None

    def stop(self):
        pass


def seed_upload(state: Path, name: str, mtime: float) -> Path:
    directory = state / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(b"x")
    os.utime(path, (mtime, mtime))
    return path


class TestSweep:
    def test_s6_boot_sweep_deletes_only_expired_files(self, tmp_path, monkeypatch, state):
        import time

        old = seed_upload(state, "old.txt", time.time() - 49 * 3600)
        fresh = seed_upload(state, "fresh.txt", time.time() - 3600)
        make_app(tmp_path, monkeypatch)
        assert not old.exists()
        assert fresh.exists()

    def test_s6_the_interval_job_sweeps_with_an_injected_clock(
        self, tmp_path, monkeypatch, state
    ):
        watcher = CycleWatcher()
        app = make_app(tmp_path, monkeypatch, watcher=watcher)
        job = app.state.uploads_sweep_job
        assert job in watcher.jobs
        clock = {"now": 1_000_000.0}
        app.state.uploads_clock = lambda: clock["now"]
        target = seed_upload(state, "a.txt", clock["now"] - 47 * 3600)
        job()  # first pass: not yet expired
        assert target.exists()
        clock["now"] += 2 * 3600  # 49 h old now, one throttle window later
        job()
        assert not target.exists()

    def test_s6_the_job_is_throttled_between_windows(self, tmp_path, monkeypatch, state):
        watcher = CycleWatcher()
        app = make_app(tmp_path, monkeypatch, watcher=watcher)
        clock = {"now": 2_000_000.0}
        app.state.uploads_clock = lambda: clock["now"]
        calls = []
        real = uploads.sweep_expired_uploads
        monkeypatch.setattr(
            uploads, "sweep_expired_uploads",
            lambda *a, **k: calls.append(1) or real(*a, **k),
        )
        app.state.uploads_sweep_job()
        app.state.uploads_sweep_job()
        clock["now"] += 60
        app.state.uploads_sweep_job()
        assert len(calls) == 1
        clock["now"] += 3600
        app.state.uploads_sweep_job()
        assert len(calls) == 2

    def test_s6_a_failing_sweep_never_takes_the_server_down(
        self, tmp_path, monkeypatch, state
    ):
        watcher = CycleWatcher()
        app = make_app(tmp_path, monkeypatch, watcher=watcher)

        def boom(*a, **k):
            raise RuntimeError("disk on fire")

        monkeypatch.setattr(uploads, "sweep_expired_uploads", boom)
        app.state.uploads_sweep_job()  # must not raise
        assert app.state.uploads_sweep() == 0
        client = TestClient(app, base_url=LOOPBACK)
        assert client.get("/health").status_code == 200
        assert post_file(client).status_code == 200

    def test_s6_a_boot_sweep_failure_does_not_stop_create_app(
        self, tmp_path, monkeypatch
    ):
        def boom(*a, **k):
            raise RuntimeError("no fs")

        monkeypatch.setattr(uploads, "sweep_expired_uploads", boom)
        app = make_app(tmp_path, monkeypatch)
        assert TestClient(app, base_url=LOOPBACK).get("/health").status_code == 200


# ── regression: the neighbours keep answering ────────────────────────────────


class TestNeighboursUntouched:
    def test_pane_reply_still_delivers(self, client):
        resp = client.post("/pane/reply", json={"pane_id": PANE, "text": "hola"})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_get_sent_still_reads(self, client):
        resp = client.get("/sent")
        assert resp.status_code == 200
