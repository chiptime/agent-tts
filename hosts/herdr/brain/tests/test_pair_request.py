"""Tests for P132-57 pair-request / pair-approve 1-of-3 challenge backend."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from herdr_brain import audit, pair_request
from herdr_brain.config import Settings
from herdr_brain.pairing import CODE_ALPHABET, PairingStore, device_expired
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS

LOOPBACK = "http://127.0.0.1:8741"


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def _make_app(tmp_path, clock=None):
    cfg = Settings(
        **{
            **SETTINGS_KWARGS,
            "audio_dir": str(tmp_path / "audio"),
            "state_dir": str(tmp_path),
            "allow_any_host": False,
        }
    )
    app = create_app(settings=cfg, daemon_probe=lambda: "up")
    if clock is not None:
        app.state.pairing_store._now = clock
        app.state.pair_requests._now = clock
    return app


def _enrol_device(store: PairingStore, label: str = "phone-1", expires_in_s=None) -> dict:
    minted = store.mint(label=label, expires_in_s=expires_in_s)
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome


def _auth(token: str) -> dict:
    return {
        "authorization": f"Bearer {token}",
        "origin": LOOPBACK,
        "host": "127.0.0.1:8741",
    }


def _pair_origin() -> dict:
    return {
        "origin": LOOPBACK,
        "host": "127.0.0.1:8741",
    }


# ── Pure unit tests: UA family, network class, choices, source key ───────────


@pytest.mark.parametrize(
    ("ua", "expected"),
    [
        ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36", "Chrome on Android"),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1", "Safari on iOS"),
        ("Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0", "Firefox on Linux"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0 Safari/537.36", "Chrome on macOS"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0", "Firefox on Windows"),
        ("curl/8.4.0 custom-secret-ua-token", "Unknown"),
        ("", "Unknown"),
        (None, "Unknown"),
    ],
)
def test_classify_user_agent_allowlist(ua, expected):
    assert pair_request.classify_user_agent(ua) == expected


@pytest.mark.parametrize(
    ("ip", "expected_cls", "expected_caution"),
    [
        ("127.0.0.1", "loopback", False),
        ("::1", "loopback", False),
        ("::ffff:127.0.0.1", "loopback", False),
        ("100.64.0.1", "tailnet", False),
        ("100.127.255.254", "tailnet", False),
        ("fd7a:115c:a1e0::1", "tailnet", False),
        ("192.168.1.25", "lan", False),
        ("10.0.0.5", "lan", False),
        ("8.8.8.8", "internet", True),
        ("2001:db8::1", "unknown", True),  # documentation range is not global
        ("1.1.1.1", "internet", True),
        ("not-an-ip", "unknown", True),
        ("", "unknown", True),
    ],
)
def test_classify_network_and_caution(ip, expected_cls, expected_caution):
    cls, caution = pair_request.classify_network(ip)
    assert cls == expected_cls
    assert caution is expected_caution


def test_source_key_normalizes_ipv6_to_64():
    assert pair_request.source_key("2001:db8:abcd:0001::1") == "2001:db8:abcd:1::/64"
    assert pair_request.source_key("2001:db8:abcd:0001:ffff::99") == "2001:db8:abcd:1::/64"
    assert pair_request.source_key("2001:db8:abcd:0002::1") == "2001:db8:abcd:2::/64"
    assert pair_request.source_key("::ffff:192.0.2.1") == "192.0.2.1"
    assert pair_request.source_key("192.0.2.1") == "192.0.2.1"


def test_make_choices_hamming_distance_at_least_3():
    for _ in range(25):
        code, choices = pair_request.make_choices()
        assert len(code) == 6
        assert all(ch in CODE_ALPHABET for ch in code)
        assert len(choices) == 3
        assert code in choices
        assert len(set(choices)) == 3
        for a_idx in range(3):
            for b_idx in range(a_idx + 1, 3):
                dist = sum(x != y for x, y in zip(choices[a_idx], choices[b_idx]))
                assert dist >= 3, f"{choices[a_idx]} vs {choices[b_idx]} dist={dist}"


# ── S1: request sin aprobador vivo -> 409 no-approver ────────────────────────


def test_s1_request_without_live_approver_returns_409(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    with TestClient(app) as client:
        res = client.post("/pair/request", json={}, headers=_pair_origin())
        assert res.status_code == 409
        body = res.json()
        assert body["error"] == "no-approver"


def test_s1_request_with_only_expired_approver_returns_409(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    _enrol_device(app.state.pairing_store, "old-phone", expires_in_s=60)
    clock.advance(61)
    with TestClient(app) as client:
        res = client.post("/pair/request", json={}, headers=_pair_origin())
        assert res.status_code == 409
        assert res.json()["error"] == "no-approver"


# ── S2: TTL 2 min y una sola respuesta (segunda -> 409) ──────────────────────


def test_s2_ttl_and_single_answer(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        req = client.post("/pair/request", json={}, headers=_pair_origin())
        assert req.status_code == 200
        data = req.json()
        assert data["expires_in_s"] == 120
        pub_id = data["public_id"]
        code = data["code"]

        # Approve succeeds once
        ok = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "laptop"},
            headers=_auth(approver["token"]),
        )
        assert ok.status_code == 200
        assert ok.json()["status"] == "approved"

        # Second answer -> 409
        second = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "laptop-2"},
            headers=_auth(approver["token"]),
        )
        assert second.status_code == 409

        # Fresh request expires after 120 s
        req2 = client.post("/pair/request", json={}, headers=_pair_origin())
        assert req2.status_code == 200
        pub_id2 = req2.json()["public_id"]
        code2 = req2.json()["code"]
        clock.advance(121)
        late = client.post(
            f"/pair/approve/{pub_id2}",
            json={"decision": "approve", "code": code2, "label": "late-box"},
            headers=_auth(approver["token"]),
        )
        assert late.status_code == 409


# ── S3: wrong code or deny kills request permanently ─────────────────────────


def test_s3_wrong_code_kills_request_permanently(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        req = client.post("/pair/request", json={}, headers=_pair_origin()).json()
        pub_id = req["public_id"]
        code = req["code"]
        poll_secret = req["poll_secret"]

        view = client.get(f"/pair/approve/{pub_id}", headers=_auth(approver["token"])).json()
        decoy = next(c for c in view["choices"] if c != code)

        bad = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": decoy, "label": "evil"},
            headers=_auth(approver["token"]),
        )
        assert bad.status_code == 409
        assert bad.json()["error"] == "wrong-code"

        # Retrying with the REAL code must fail permanently
        retry = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "good"},
            headers=_auth(approver["token"]),
        )
        assert retry.status_code == 409

        poll = client.get(
            f"/pair/request/{pub_id}",
            headers={"host": "localhost", "x-brain-pair-poll": poll_secret},
        )
        assert poll.status_code == 200
        assert poll.json()["status"] == "refused"
        assert "token" not in poll.json()


def test_s3_deny_kills_request_permanently(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        req = client.post("/pair/request", json={}, headers=_pair_origin()).json()
        pub_id = req["public_id"]
        code = req["code"]

        denied = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "deny"},
            headers=_auth(approver["token"]),
        )
        assert denied.status_code == 200
        assert denied.json()["status"] == "refused"

        retry = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "late"},
            headers=_auth(approver["token"]),
        )
        assert retry.status_code == 409


# ── S4: > 6 requests / 10 min per source (IPv6 /64) -> 429 + Retry-After ────


def test_s4_source_rate_limit_ipv6_64(tmp_path):
    clock = FakeClock()
    store = pair_request.PairRequestStore(now=clock)
    for i in range(6):
        # Different host bits in the SAME /64 prefix
        ip = f"2001:db8:cafe:1::{i + 1}"
        status, payload = store.create(ip, "Chrome", has_live_approver=True)
        assert status == "ok", (i, status)
        # Keep open count under MAX_OPEN_REQUESTS
        store.cancel(payload["public_id"], payload["poll_secret"])

    status, retry_after = store.create(
        "2001:db8:cafe:1:dead:beef::1", "Chrome", has_live_approver=True
    )
    assert status == "rate-source"
    assert isinstance(retry_after, int) and retry_after >= 1

    # Different /64 prefix is unaffected
    ok_other, _ = store.create("2001:db8:cafe:2::1", "Chrome", has_live_approver=True)
    assert ok_other == "ok"


# ── S5: > 3 open OR > 30 / 10 min global -> 429 + Retry-After ────────────────


def test_s5_max_open_requests_and_global_limit(tmp_path):
    clock = FakeClock()
    store = pair_request.PairRequestStore(now=clock)

    for i in range(3):
        st, _ = store.create(f"10.0.0.{i + 1}", "Firefox", has_live_approver=True)
        assert st == "ok"

    st_open, retry_open = store.create("10.0.0.99", "Firefox", has_live_approver=True)
    assert st_open == "too-many-open"
    assert isinstance(retry_open, int) and retry_open >= 1

    # Cancel all and exhaust global limit (30 / 10 min across distinct sources)
    store2 = pair_request.PairRequestStore(now=clock)
    for i in range(30):
        st, payload = store2.create(f"10.1.0.{i + 1}", "Safari", has_live_approver=True)
        assert st == "ok", i
        store2.cancel(payload["public_id"], payload["poll_secret"])

    st_global, retry_global = store2.create("10.2.0.1", "Safari", has_live_approver=True)
    assert st_global == "rate-global"
    assert isinstance(retry_global, int) and retry_global >= 1


# ── S6: poll wrong secret == unknown id (404, header only) ───────────────────


def test_s6_poll_wrong_secret_matches_unknown_id_and_rejects_query_param(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        req = client.post("/pair/request", json={}, headers=_pair_origin()).json()
        pub_id = req["public_id"]
        poll_secret = req["poll_secret"]

        wrong = client.get(
            f"/pair/request/{pub_id}",
            headers={"host": "localhost", "x-brain-pair-poll": "wrong-secret"},
        )
        unknown = client.get(
            "/pair/request/does-not-exist-0000",
            headers={"host": "localhost", "x-brain-pair-poll": "wrong-secret"},
        )
        missing = client.get(
            f"/pair/request/{pub_id}",
            headers={"host": "localhost"},
        )
        assert wrong.status_code == unknown.status_code == missing.status_code == 404
        assert wrong.json() == unknown.json() == missing.json()

        # Query-param secret MUST be rejected
        qp = client.get(
            f"/pair/request/{pub_id}?poll_secret={poll_secret}",
            headers={"host": "localhost"},
        )
        assert qp.status_code == 400

        # Valid cancel via header works
        bad_del = client.delete(
            f"/pair/request/{pub_id}",
            headers={**_pair_origin(), "x-brain-pair-poll": "wrong"},
        )
        assert bad_del.status_code == 404

        good_del = client.delete(
            f"/pair/request/{pub_id}",
            headers={**_pair_origin(), "x-brain-pair-poll": poll_secret},
        )
        assert good_del.status_code == 200


# ── S7: approved and never collected after 30 s -> auto-revoke + audit ───────


def test_s7_uncollected_approved_device_revoked_and_audited(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        req = client.post("/pair/request", json={}, headers=_pair_origin()).json()
        pub_id = req["public_id"]
        code = req["code"]
        poll_secret = req["poll_secret"]

        ok = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "ghost-tablet"},
            headers=_auth(approver["token"]),
        )
        assert ok.status_code == 200

        # Enrolled in registry while inside grace window
        labels = [d["label"] for d in app.state.pairing_store.registry()["devices"]]
        assert "ghost-tablet" in labels

        # Advance past 30 s collect grace and trigger sweep via poll
        clock.advance(31)
        polled = client.get(
            f"/pair/request/{pub_id}",
            headers={"host": "localhost", "x-brain-pair-poll": poll_secret},
        )
        assert polled.status_code == 200
        assert polled.json()["status"] == "expired"
        assert "token" not in polled.json()

        labels_after = [d["label"] for d in app.state.pairing_store.registry()["devices"]]
        assert "ghost-tablet" not in labels_after

        audit_lines = (tmp_path / "audit.log").read_text(encoding="utf-8").strip().splitlines()
        parsed = [json.loads(line) for line in audit_lines]
        refused = [e for e in parsed if e["action"] == "pair.request.refused"]
        assert any(e["detail"].get("reason") == "expired" for e in refused)


# ── S8: new device inherits approver expires_at (Q28) ────────────────────────


def test_s8_new_device_inherits_approver_expiry(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "expiring-phone", expires_in_s=3600)
    approver_entry = next(
        d for d in app.state.pairing_store.registry()["devices"]
        if d["label"] == "expiring-phone"
    )
    expected_exp = approver_entry["expiresAt"]

    with TestClient(app) as client:
        req = client.post("/pair/request", json={}, headers=_pair_origin()).json()
        pub_id = req["public_id"]
        code = req["code"]
        poll_secret = req["poll_secret"]

        clock.advance(10)
        ok = client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "inherited-laptop"},
            headers=_auth(approver["token"]),
        )
        assert ok.status_code == 200

        collected = client.get(
            f"/pair/request/{pub_id}",
            headers={"host": "localhost", "x-brain-pair-poll": poll_secret},
        ).json()
        assert collected["status"] == "approved"
        assert collected["token"]

        new_entry = next(
            d for d in app.state.pairing_store.registry()["devices"]
            if d["label"] == "inherited-laptop"
        )
        assert new_entry["expiresAt"] == expected_exp
        assert not device_expired(new_entry, clock())
        clock.advance(3600)
        assert device_expired(new_entry, clock())


# ── S9: audit sanitization + manual JSON 422 without echo + view leak check ──


def test_s9_audit_never_contains_secrets_under_preview_or_none(tmp_path):
    clock = FakeClock()
    raw_ua = "SuperSecretAgent/9.9 (CustomLeakToken-XYZ123)"
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        req = client.post(
            "/pair/request",
            json={},
            headers={**_pair_origin(), "user-agent": raw_ua},
        ).json()
        pub_id = req["public_id"]
        code = req["code"]
        poll_secret = req["poll_secret"]

        # GET approve view never leaks poll_secret, raw UA, or real code marker
        view = client.get(f"/pair/approve/{pub_id}", headers=_auth(approver["token"])).json()
        assert poll_secret not in json.dumps(view)
        assert "CustomLeakToken-XYZ123" not in json.dumps(view)
        assert "code" not in view
        assert len(view["choices"]) == 3

        client.post(
            f"/pair/approve/{pub_id}",
            json={"decision": "approve", "code": code, "label": "clean-device"},
            headers=_auth(approver["token"]),
        )
        collected = client.get(
            f"/pair/request/{pub_id}",
            headers={"host": "localhost", "x-brain-pair-poll": poll_secret},
        ).json()
        token = collected["token"]

        audit_text = (tmp_path / "audit.log").read_text(encoding="utf-8")
        for forbidden in (code, pub_id, poll_secret, token, "CustomLeakToken-XYZ123"):
            assert forbidden not in audit_text, f"leaked {forbidden!r} in audit.log"

        # Verify sanitize under both "preview" and "none" preserves closed metadata
        for mode in ("preview", "none"):
            cleaned = audit.sanitize(
                {"reason": "expired", "network_class": "tailnet"},
                content=mode,
            )
            assert cleaned == {"reason": "expired", "network_class": "tailnet"}


def test_s9_manual_json_validation_no_422_echo(tmp_path):
    clock = FakeClock()
    app = _make_app(tmp_path, clock)
    approver = _enrol_device(app.state.pairing_store, "approver")
    with TestClient(app) as client:
        sentinel = "CANARY_SECRET_987654"
        r1 = client.post(
            "/pair/request",
            json={sentinel: sentinel},
            headers=_pair_origin(),
        )
        assert r1.status_code == 422
        assert sentinel not in r1.text

        r2 = client.post(
            "/pair/request",
            content=b"{not-json-" + sentinel.encode(),
            headers={**_pair_origin(), "content-type": "application/json"},
        )
        assert r2.status_code == 422
        assert sentinel not in r2.text

        r3 = client.post(
            "/pair/approve/some-id",
            json={"decision": "approve", "code": sentinel, "extra": sentinel},
            headers=_auth(approver["token"]),
        )
        assert r3.status_code == 422
        assert sentinel not in r3.text

        r4 = client.post(
            "/pair/approve/some-id",
            content=b"[" + sentinel.encode() + b"]",
            headers={**_auth(approver["token"]), "content-type": "application/json"},
        )
        assert r4.status_code == 422
        assert sentinel not in r4.text
