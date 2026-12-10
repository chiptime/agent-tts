"""Independent security-access regressions for the S11 correction batch
(B2/B3/B4): percent-encoded query-token spellings must be redacted in
the REAL uvicorn access record, the /pair claim budget must key on the
transport peer a client cannot forge, and a refused (429) bootstrap
must leave every pairing file byte-identical even when it carries a
valid bearer. Synthetic data only.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from uvicorn.protocols.utils import get_path_with_query_string

import herdr_brain.server as server_module
from herdr_brain import pairing
from herdr_brain.config import Settings

from tests.conftest import SETTINGS_KWARGS
from tests.test_read_token_gate import pair_device


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return tmp_path / "state"


def make_client(state_dir, monkeypatch, **app_overrides):
    """The test_pairing_api make_client shape: real default gate, tmp
    state dir, optional create_app seams for a finite /events stream."""
    monkeypatch.setattr(server_module, "BrainTools", FakePairTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    app = server_module.create_app(settings=Settings(**kwargs), **app_overrides)
    from fastapi.testclient import TestClient

    return TestClient(app, base_url="http://127.0.0.1:8741")


class FakePairTools:
    """BrainTools double: the /pair path needs none of its surface."""

    def __init__(self, cfg):
        self.cfg = cfg

    def status_payload(self):
        return {"active": False}

    def herd(self):
        return []


# ── B2: accepted encoded spellings never reach the access log ────────────────


def test_an_accepted_encoded_query_token_is_redacted(
    state_dir, monkeypatch
):
    """``device%5Ftoken=`` authenticates on /events (parse_qsl decodes
    the key), so the access-log redaction must catch it too — through
    the REAL uvicorn record shape, not only the pure helper."""
    client = make_client(
        state_dir, monkeypatch, sse_heartbeat_s=0.05, sse_stream_limit=1
    )
    token = pair_device(client, state_dir)

    with client.stream("GET", "/events?device%5Ftoken=" + token) as resp:
        assert resp.status_code == 200

    # The REAL uvicorn h11 scope shape: raw_path is the raw request-target
    # path bytes (pre-unquote) and path is its unquoted str —
    # get_path_with_query_string reads scope["raw_path"] directly.
    scope = {
        "path": "/events",
        "raw_path": b"/events",
        "query_string": ("device%5Ftoken=" + token).encode(),
    }
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:4000", "GET", get_path_with_query_string(scope), "1.1", 200),
        None,
    )
    assert server_module.RedactQueryToken().filter(record) is True
    message = record.getMessage()
    assert token not in message
    assert "device%5Ftoken=" in message
    # No later formatting can re-leak the value either.
    assert record.args is None


# ── B3: the claim budget keys on the transport peer ──────────────────────────


def test_the_pair_budget_counts_the_tcp_peer_not_forwarded_headers(
    state_dir, monkeypatch
):
    """X-Forwarded-For is not identity: <=10 attempts from ONE TCP peer,
    then a 429, whatever forwarded headers the requests forge. (uvicorn
    with its default proxy-header trust would rewrite the ASGI client
    from exactly these headers; the production launch pinned below
    never installs that rewriting.)"""
    client = make_client(state_dir, monkeypatch)
    pairing.PairingStore(state_dir).mint()

    for i in range(10):
        resp = client.post(
            "/pair",
            json={"code": "WRONGWRONG", "label": "x"},
            headers={"X-Forwarded-For": f"192.0.2.{i}"},
        )
        assert resp.status_code == 400

    limited = client.post(
        "/pair",
        json={"code": "WRONGWRONG", "label": "x"},
        headers={"X-Forwarded-For": "198.51.100.7"},
    )
    assert limited.status_code == 429
    assert 0 < int(limited.headers["Retry-After"]) <= 60


def test_the_production_launch_disables_uvicorn_proxy_header_trust():
    """The actual entry point must not let client-controlled
    X-Forwarded-For rewrite scope['client'] (which the limiter keys
    on). Co-located reverse-proxy connections therefore share one
    transport-peer budget unless a separately trusted scheme is
    deliberately supported."""
    settings = Settings(**SETTINGS_KWARGS)
    kwargs = server_module.uvicorn_launch_kwargs("127.0.0.1", settings)
    assert kwargs["proxy_headers"] is False
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["port"] == settings.brain_port
    assert kwargs["log_config"] is None


# ── B4: a refused bootstrap touches no credential ────────────────────────────


def test_an_authenticated_refused_pair_leaves_the_registry_byte_identical(
    state_dir, monkeypatch
):
    """The 429 must fire before ANY credential touch: a valid bearer on
    a budget-exhausted /pair stamps no lastSeenAt (aged here, so a
    stamp would rewrite the bytes) and rewrites no pairing file."""
    client = make_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    pairing.PairingStore(state_dir).mint()

    def pending_bytes():
        path = state_dir / pairing.PENDING_FILENAME
        return path.read_bytes() if path.exists() else None

    for _ in range(10):
        client.post("/pair", json={"code": "WRONGWRONG", "label": "x"})

    registry = state_dir / pairing.DEVICES_FILENAME
    data = json.loads(registry.read_text(encoding="utf-8"))
    data["devices"][0]["lastSeenAt"] = 1
    registry.write_text(json.dumps(data), encoding="utf-8")
    registry_before = registry.read_bytes()
    pending_before = pending_bytes()

    limited = client.post(
        "/pair",
        json={"code": "WRONGWRONG", "label": "x"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert limited.status_code == 429
    assert registry.read_bytes() == registry_before
    assert pending_bytes() == pending_before


# ── PC-04: POST /call/start and /call/end are writes ──────────────────────────


def _gate_client(state_dir, monkeypatch, **setting_overrides):
    """A real-gate client like make_client, with extra Settings overrides
    for the specific gate under test."""
    monkeypatch.setattr(server_module, "BrainTools", FakePairTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
        **setting_overrides,
    }
    app = server_module.create_app(settings=Settings(**kwargs))
    from fastapi.testclient import TestClient

    return TestClient(app, base_url="http://127.0.0.1:8741")


def test_pairing_enforced_refuses_unpaired_call_start_and_end(
    state_dir, monkeypatch
):
    """PC-04: with pairing enforced, a caller with no credential — or a
    bogus one — is refused on both call routes before any handler runs
    (the 403 text is the pairing one, not the route's own 404)."""
    client = _gate_client(state_dir, monkeypatch)
    pair_device(client, state_dir)  # one paired device arms enforcement

    refused_start = client.post("/call/start")
    assert refused_start.status_code == 403
    assert refused_start.json()["detail"] == "dispositivo no emparejado"

    forged = client.post(
        "/call/end", headers={"Authorization": "Bearer NOT-A-DEVICE"}
    )
    assert forged.status_code == 403
    assert forged.json()["detail"] == "dispositivo no emparejado"


def test_paired_device_starts_and_ends_a_call_leaving_the_record(
    state_dir, monkeypatch
):
    """PC-04: a paired device's bearer clears the write gate on both
    routes: the start opens the per-call history record, the end
    finalizes it — the durable trace the call leaves behind."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    started = client.post("/call/start", headers=auth)
    assert started.status_code == 200
    call_id = started.json()["call_id"]

    calls = client.get("/calls", headers=auth).json()["calls"]
    assert [c["call_id"] for c in calls] == [call_id]
    assert calls[0]["status"] == "open"

    ended = client.post("/call/end", headers=auth)
    assert ended.status_code == 200
    finalized = client.get("/calls", headers=auth).json()["calls"][0]
    assert finalized["call_id"] == call_id
    assert finalized["status"] == "ended"
    assert finalized["duration_s"] is not None


def test_call_start_from_a_remote_host_demands_an_origin(state_dir, monkeypatch):
    """PC-04 write classification: from a remote host a /call/start with
    no Origin is not a browser request — refused like every write.
    The same claim WITH the same-origin Origin (the PWA's real shape)
    still succeeds while pairing is not enforced."""
    client = _gate_client(state_dir, monkeypatch)  # empty registry: unenforced

    stripped = client.post("/call/start", headers={"Host": "node.tail1234.ts.net"})
    assert stripped.status_code == 403
    assert stripped.json()["detail"] == "origin requerido"

    browser = client.post(
        "/call/start",
        headers={
            "Host": "node.tail1234.ts.net",
            "Origin": "https://node.tail1234.ts.net",
        },
    )
    assert browser.status_code == 200


def test_configured_device_header_gates_call_start(state_dir, monkeypatch):
    """PC-04 write classification: once HERDR_BRAIN_DEVICE_HEADER is
    configured, writes demand the proxy device header even with pairing
    unenforced — a headerless caller is no longer waved through."""
    client = _gate_client(
        state_dir,
        monkeypatch,
        device_header="x-herdr-device",
        device_allowlist=("phone",),
    )

    headerless = client.post("/call/start")
    assert headerless.status_code == 403
    assert headerless.json()["detail"] == "dispositivo no autorizado"

    unknown = client.post("/call/start", headers={"x-herdr-device": "unknown"})
    assert unknown.status_code == 403

    allowlisted = client.post("/call/start", headers={"x-herdr-device": "phone"})
    assert allowlisted.status_code == 200


def test_call_end_follows_the_same_write_origin_rule_as_start(
    state_dir, monkeypatch
):
    """PC-04 verifier probe: the write Origin rule is symmetric on the
    END route — a remote no-Origin POST /call/end is refused like
    /call/start, the PWA's same-origin shape passes the gate (the
    handler's own 404 for no active call proves it), and under
    enforcement a bearer-less end is refused before any handler runs."""
    client = _gate_client(state_dir, monkeypatch)  # empty registry: unenforced

    stripped = client.post("/call/end", headers={"Host": "node.tail1234.ts.net"})
    assert stripped.status_code == 403
    assert stripped.json()["detail"] == "origin requerido"

    same = client.post(
        "/call/end",
        headers={
            "Host": "node.tail1234.ts.net",
            "Origin": "https://node.tail1234.ts.net",
        },
    )
    # the gate PASSED: the handler's own refusal (no active call) answers
    assert same.status_code == 404
    assert same.json()["detail"].startswith("no active call")

    token = pair_device(client, state_dir)
    assert token
    bearerless = client.post("/call/end")
    assert bearerless.status_code == 403
    assert bearerless.json()["detail"] == "dispositivo no emparejado"
