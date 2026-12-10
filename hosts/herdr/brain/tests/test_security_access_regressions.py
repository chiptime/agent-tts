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


# ── PC-04b (D7/D8): call routes audited; /calls/{id}/resume is a write ────────


def audit_lines(state_dir):
    """The parsed JSONL audit trail, or [] when nothing was audited yet
    (a missing OR unreadable trail counts as empty — a probe may turn
    audit.log into a directory to fail the appends deterministically)."""
    path = state_dir / "audit.log"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    return [
        json.loads(line)
        for line in text.splitlines()
        if line.strip()
    ]


def db_digest(state_dir):
    """SHA-256 of the call history DB, or 'absent' before its first write."""
    path = state_dir / "call_history.db"
    if not path.exists():
        return "absent"
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_paired_call_start_and_end_leave_one_audit_line_each(
    state_dir, monkeypatch
):
    """D7: each successful call mutation is recorded handler-side like
    every other audited write — exactly one line per route, attributed
    to the paired device, naming the call it touched."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    started = client.post("/call/start", headers=auth)
    assert started.status_code == 200
    call_id = started.json()["call_id"]

    lines = [l for l in audit_lines(state_dir) if l["action"] == "call.start"]
    assert len(lines) == 1
    assert lines[0]["device"] == "phone"
    assert lines[0]["detail"]["call_id"] == call_id

    ended = client.post("/call/end", headers=auth)
    assert ended.status_code == 200

    end_lines = [l for l in audit_lines(state_dir) if l["action"] == "call.end"]
    assert len(end_lines) == 1
    assert end_lines[0]["device"] == "phone"
    assert end_lines[0]["detail"]["call_id"] == call_id


def test_paired_call_resume_leaves_one_audit_line_and_reopens(
    state_dir, monkeypatch
):
    """D7/D8: resuming a past call reopens it as the ACTIVE call and is
    recorded exactly once, attributed to the paired device."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    call_id = client.post("/call/start", headers=auth).json()["call_id"]
    client.post("/call/end", headers=auth)

    resumed = client.post(f"/calls/{call_id}/resume", headers=auth)
    assert resumed.status_code == 200

    lines = [l for l in audit_lines(state_dir) if l["action"] == "call.resume"]
    assert len(lines) == 1
    assert lines[0]["device"] == "phone"
    assert lines[0]["detail"]["call_id"] == call_id


def test_a_handler_refusal_leaves_no_audit_line(state_dir, monkeypatch):
    """Sibling convention (themes.delete / sent.delete): the audit line
    rides a SUCCESSFUL mutation — the routes' own 404/409 validation
    answers raise before any line exists."""
    client = _gate_client(state_dir, monkeypatch)  # unenforced, empty registry

    assert client.post("/call/end").status_code == 404
    assert client.post("/calls/call-x/resume").status_code == 404
    assert client.post("/call/end", json={"call_id": "call-x"}).status_code == 404

    assert [l for l in audit_lines(state_dir) if l["action"].startswith("call.")] == []


def test_resume_demands_the_write_origin_rule(state_dir, monkeypatch):
    """D8: a remote no-Origin POST /calls/{id}/resume is not a browser
    request — refused like every write; the PWA's same-origin shape
    passes the gate (the handler's own unknown-call 404 proves it)."""
    client = _gate_client(state_dir, monkeypatch)  # unenforced

    stripped = client.post(
        "/calls/call-1/resume", headers={"Host": "node.tail1234.ts.net"}
    )
    assert stripped.status_code == 403
    assert stripped.json()["detail"] == "origin requerido"

    same = client.post(
        "/calls/call-1/resume",
        headers={
            "Host": "node.tail1234.ts.net",
            "Origin": "https://node.tail1234.ts.net",
        },
    )
    assert same.status_code == 404
    assert same.json()["detail"].startswith("call 'call-1' not found")


def test_configured_device_header_gates_call_resume(state_dir, monkeypatch):
    """D8 write matrix: once HERDR_BRAIN_DEVICE_HEADER is configured, a
    headerless resume is no longer waved through, even unenforced."""
    client = _gate_client(
        state_dir,
        monkeypatch,
        device_header="x-herdr-device",
        device_allowlist=("phone",),
    )

    headerless = client.post("/calls/call-1/resume")
    assert headerless.status_code == 403
    assert headerless.json()["detail"] == "dispositivo no autorizado"

    unknown = client.post("/calls/call-1/resume", headers={"x-herdr-device": "unknown"})
    assert unknown.status_code == 403

    allowlisted = client.post("/calls/call-1/resume", headers={"x-herdr-device": "phone"})
    # the gate PASSED: the handler's own unknown-call refusal answers
    assert allowlisted.status_code == 404
    assert allowlisted.json()["detail"].startswith("call 'call-1' not found")


def test_unpaired_resume_is_refused_while_enforced(state_dir, monkeypatch):
    """D8 enforcement pin: with pairing armed, a caller with no
    credential is refused on resume before any handler runs (reads are
    gated under enforcement too, so the refusal itself predates D8 —
    the write classification is what the rest of the matrix pins)."""
    client = _gate_client(state_dir, monkeypatch)
    pair_device(client, state_dir)

    refused = client.post("/calls/call-1/resume")
    assert refused.status_code == 403
    assert refused.json()["detail"] == "dispositivo no emparejado"


# ── PC-04b verifier probes (callaudit-v, PASS on 7ec7433) ────────────────────


def test_one_audit_line_per_call_route_with_sibling_shape_and_no_secrets(
    state_dir, monkeypatch
):
    """Verifier probe: exactly one line per route, in order, with the
    sibling JSONL shape (same key set as a session.reset line) and no
    credential material anywhere in the trail — the registry holds the
    token's SHA-256, so the scan is meaningful, not vacuous."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    call_id = client.post("/call/start", headers=auth).json()["call_id"]
    client.post("/call/end", headers=auth)
    resumed = client.post(f"/calls/{call_id}/resume", headers=auth)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "open"

    assert [l["action"] for l in audit_lines(state_dir)] == [
        "call.start", "call.end", "call.resume",
    ]
    by_action = {l["action"]: l for l in audit_lines(state_dir)}
    assert by_action["call.start"]["device"] == "phone"
    assert by_action["call.start"]["detail"] == {"call_id": call_id}
    assert by_action["call.end"]["device"] == "phone"
    assert by_action["call.end"]["detail"]["call_id"] == call_id
    assert "turn_count" in by_action["call.end"]["detail"]
    assert "duration_s" in by_action["call.end"]["detail"]
    assert by_action["call.resume"]["device"] == "phone"
    assert by_action["call.resume"]["detail"] == {"call_id": call_id, "turns": 0}

    # sibling JSONL shape: same key set as a session.reset line
    client.post("/reset", headers=auth, json={})
    reset_line = [
        l for l in audit_lines(state_dir) if l["action"] == "session.reset"
    ][0]
    for line in audit_lines(state_dir):
        if line["action"].startswith("call."):
            assert set(line.keys()) <= set(reset_line.keys()) | {"detail"}
            assert set(line.keys()) >= {"ts", "action", "device", "detail"}

    # C1: no credential material in the trail
    import hashlib

    text = (state_dir / "audit.log").read_text(encoding="utf-8")
    assert token not in text
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    registry = (state_dir / "paired-devices.json").read_text(encoding="utf-8")
    assert token_hash in registry
    assert token_hash not in text


def test_an_unenforced_start_line_omits_the_device_key(state_dir, monkeypatch):
    """Verifier probe: with an empty registry a successful start still
    leaves its line, but no device identity exists — the key is OMITTED,
    never null (format_audit_line convention)."""
    client = _gate_client(state_dir, monkeypatch)
    assert client.post("/call/start").status_code == 200
    lines = audit_lines(state_dir)
    assert [l["action"] for l in lines] == ["call.start"]
    assert "device" not in lines[0]
    assert lines[0]["detail"]["call_id"]


def test_gate_refusals_write_no_line_and_successes_accumulate_in_order(
    state_dir, monkeypatch
):
    """Verifier probe: beyond the handler's own 404/409, the middleware
    refusals (missing device header, remote no-Origin) never reach a
    handler, so the trail keeps EXACTLY the successful lines."""
    plain = _gate_client(state_dir, monkeypatch)  # no device header configured
    assert plain.post("/call/end").status_code == 404
    assert plain.post("/calls/ghost/resume").status_code == 404
    call_id = plain.post("/call/start").json()["call_id"]
    assert plain.post("/call/end").status_code == 200
    assert plain.post("/call/end", json={"call_id": call_id}).status_code == 409
    assert plain.post(
        f"/calls/{call_id}/resume", headers={"Host": "node.tail1234.ts.net"}
    ).status_code == 403

    gated = _gate_client(
        state_dir, monkeypatch,
        device_header="x-herdr-device",
        device_allowlist=("phone",),
    )
    headers = {"x-herdr-device": "phone"}
    assert gated.post("/call/start", headers=headers).status_code == 200
    assert gated.post("/call/end", headers=headers).status_code == 200
    # gate refusals: no device header (403) and remote no-Origin (403)
    assert gated.post("/calls/x/resume").status_code == 403
    assert gated.post(
        "/calls/x/resume", headers={"Host": "node.tail1234.ts.net"}
    ).status_code == 403
    assert gated.post(
        "/call/start", headers={"Host": "node.tail1234.ts.net"}
    ).status_code == 403
    assert gated.post(
        "/call/end", headers={"Host": "node.tail1234.ts.net"}
    ).status_code == 403

    assert [l["action"] for l in audit_lines(state_dir)] == [
        "call.start", "call.end", "call.start", "call.end",
    ]


def test_a_failed_audit_append_never_breaks_the_call_action(
    state_dir, monkeypatch
):
    """Verifier probe: record() never raises (baseline design, the same
    helper every sibling uses) — a failed append leaves the mutation
    done, the client gets its success response, and the trail simply
    misses the line."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    # make the append fail deterministically: audit.log is a directory
    (state_dir / "audit.log").mkdir()

    started = client.post("/call/start", headers=auth)
    assert started.status_code == 200  # the action survived the audit failure
    assert audit_lines(state_dir) == []

    ended = client.post("/call/end", headers=auth)
    assert ended.status_code == 200  # the action still succeeded
    assert "status" in ended.json()
    # the mutation is durable even though no line exists
    assert db_digest(state_dir) != "absent"


def test_a_refused_resume_leaves_call_history_byte_identical(
    state_dir, monkeypatch
):
    """Verifier probe: under enforced pairing a bearer-less or forged
    resume is refused before the handler; call_history.db stays
    byte-identical across both refusals."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}
    call_id = client.post("/call/start", headers=auth).json()["call_id"]
    client.post("/call/end", headers=auth)
    before = db_digest(state_dir)

    refused = client.post(f"/calls/{call_id}/resume")
    assert refused.status_code == 403
    assert refused.json()["detail"] == "dispositivo no emparejado"
    assert db_digest(state_dir) == before

    forged = client.post(
        f"/calls/{call_id}/resume", headers={"Authorization": "Bearer nope"}
    )
    assert forged.status_code == 403
    assert db_digest(state_dir) == before


def test_a_paired_resume_reopens_reactivates_and_accumulates_lines(
    state_dir, monkeypatch
):
    """Verifier probe: the paired resume reopens the record (status
    open, persisted), makes it the ACTIVE call — a subsequent bodyless
    /call/end finalizes the RESUMED id — and the trail accumulates."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}
    call_id = client.post("/call/start", headers=auth).json()["call_id"]
    client.post("/call/end", headers=auth)
    digest_after_end = db_digest(state_dir)

    resumed = client.post(f"/calls/{call_id}/resume", headers=auth)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "open"
    assert db_digest(state_dir) != digest_after_end  # reopened record persisted

    ended = client.post("/call/end", headers=auth)  # active holder = resumed id
    assert ended.status_code == 200
    assert ended.json()["call_id"] == call_id
    assert [l["action"] for l in audit_lines(state_dir)] == [
        "call.start", "call.end", "call.resume", "call.end",
    ]


def test_reads_under_enforcement_never_demand_the_write_origin_rule(
    state_dir, monkeypatch
):
    """Verifier probe: /call/context and the /calls reads keep read
    semantics — under enforcement they demand only the device
    credential, never the write Origin rule, while resume keeps the
    write matrix; the resume path answers no GET route."""
    client = _gate_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}
    call_id = client.post("/call/start", headers=auth).json()["call_id"]
    client.post("/call/end", headers=auth)

    remote = {"Host": "node.tail1234.ts.net", **auth}
    assert client.get("/call/context", headers=remote).status_code == 200
    assert client.get(f"/calls/{call_id}", headers=remote).status_code == 200
    assert client.post("/call/context", headers=remote, json={}).status_code == 200
    refused = client.post(f"/calls/{call_id}/resume", headers=remote)
    assert refused.status_code == 403
    assert refused.json()["detail"] == "origin requerido"
    method_gate = client.get(f"/calls/{call_id}/resume", headers=remote)
    # the path is served by no GET route (the static mount answers 404;
    # without it Starlette would answer 405) — never the resume handler
    assert method_gate.status_code in (404, 405)
