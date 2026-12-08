"""POST-11 — local purge on device revocation.

Tombstones by hash in ``PairingStore.revoke`` (never the bearer in the
clear), the ``("revoked", None)`` resolution state, the bounded
retention of ``revoked-tokens.json``, the optional ``on_revoke`` hook
the server wires to push pruning, and the 403 purge directive
(``access.py`` DEVICE_REVOKED + middleware body/header) plus the
per-device WebPush prune (``webpush`` store/service).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import access
from herdr_brain import pairing
from herdr_brain import server as server_module
from herdr_brain.audit import AuditLog
from herdr_brain.config import Settings
from herdr_brain.webpush.service import WebPushService
from herdr_brain.webpush.store import SubscriptionStore

from tests.conftest import SETTINGS_KWARGS

LOOPBACK = "http://127.0.0.1:8741"


class FakeClock:
    def __init__(self, start=1_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def paired_store(tmp_path: Path, clock=None, **kwargs):
    """A store with one enrolled device; returns (store, token, clock)."""
    clock = clock or FakeClock()
    store = pairing.PairingStore(tmp_path, now=clock, **kwargs)
    minted = store.mint(label="phone")
    _status, outcome = store.claim(minted["code"], "phone")
    assert _status == "ok"
    return store, outcome["token"], clock


def gate_settings(**overrides) -> Settings:
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": "/tmp/herdr-test-audio",
        "state_dir": "/tmp/herdr-test-state",
        "allow_any_host": False,
    }
    kwargs.update(overrides)
    return Settings(**kwargs)


def headers(host="127.0.0.1", origin=None, **extra):
    value = {"host": host}
    if origin:
        value["origin"] = origin
    value.update(extra)
    return value


class FakeTools:
    """BrainTools double: /pane/reply always delivers."""

    def __init__(self, cfg):
        self.last_active = None

    def reply_to_pane(self, pane_id, text):
        return {"outcome": "delivered", "pane_id": pane_id, "status": "done", "detail": ""}

    def status_payload(self):
        return {"active": False}

    def herd(self):
        return []


def make_client(state_dir, push_service=None, monkeypatch=None):
    """App over a tmp state dir with the REAL default gate on (the
    TestClient base URL is loopback, so the fail-closed defaults answer
    exactly as production does)."""
    if monkeypatch is not None:
        monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(Path(state_dir) / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    app = server_module.create_app(
        settings=Settings(**kwargs), push_service=push_service
    )
    return TestClient(app, base_url=LOOPBACK)


def pair_over_http(client, state_dir, label="phone"):
    """The real-clock mirror of the CLI: mint with a server-side store
    (real time on both sides), claim over HTTP."""
    store = pairing.PairingStore(state_dir)
    minted = store.mint(label=label)
    resp = client.post("/pair", json={"code": minted["code"], "label": label})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def push_row(endpoint, device):
    """A minimal valid browser PushSubscription body."""
    return {
        "endpoint": endpoint,
        "keys": {"p256dh": "p256dh-" + device, "auth": "auth-" + device},
        "user_agent": "pytest",
        "replaces": None,
    }


# ── T1: tombstones (pairing.py) ──────────────────────────────────────────────


def test_revoke_writes_a_hash_only_tombstone(tmp_path: Path):
    store, token, clock = paired_store(tmp_path)
    assert store.revoke("phone") is True
    raw = json.loads((tmp_path / pairing.TOMBSTONES_FILENAME).read_text())
    entries = raw["revocations"]
    assert len(entries) == 1
    assert entries[0]["tokenHash"] == pairing.sha256_hex(token)
    assert entries[0]["revokedAt"] == clock()
    assert entries[0]["label"] == "phone"
    # C1: the bearer itself never reaches the file.
    assert token not in (tmp_path / pairing.TOMBSTONES_FILENAME).read_text()


def test_resolve_status_returns_revoked_for_a_tombstoned_token(tmp_path: Path):
    store, token, _clock = paired_store(tmp_path)
    assert store.resolve_status(token)[0] == "ok"
    store.revoke("phone")
    assert store.resolve_status(token) == ("revoked", None)
    # The F1 contract stays: resolve keeps answering None for the dead token.
    assert store.resolve(token) is None


def test_never_paired_token_stays_invalid_despite_tombstones(tmp_path: Path):
    store, _token, _clock = paired_store(tmp_path)
    store.revoke("phone")
    assert store.resolve_status("a-token-that-was-never-paired") == ("invalid", None)


def test_expired_precedes_revoked_while_the_entry_remains(tmp_path: Path):
    clock = FakeClock()
    store = pairing.PairingStore(tmp_path, now=clock)
    minted = store.mint(label="phone", expires_in_s=100)
    _status, outcome = store.claim(minted["code"], "phone")
    token = outcome["token"]
    clock.advance(101)
    assert store.resolve_status(token)[0] == "expired"
    store.revoke("phone")
    assert store.resolve_status(token) == ("revoked", None)


def test_tombstone_pure_helpers_prune_by_ttl_and_cap():
    entries = [
        {"tokenHash": pairing.sha256_hex(f"tok-{i}"), "revokedAt": i, "label": f"d{i}"}
        for i in range(10)
    ]
    # TTL: entries older than the window drop.
    pruned = pairing.prune_tombstones(entries, now=10_000, ttl_s=5_000, cap=64)
    assert all(e["revokedAt"] >= 5_000 for e in pruned)
    # Cap: only the newest `cap` entries survive.
    pruned = pairing.prune_tombstones(entries, now=10_000, ttl_s=10_000, cap=3)
    assert [e["label"] for e in pruned] == ["d9", "d8", "d7"]
    # record = newest first + prune.
    recorded = pairing.record_tombstone(
        entries, pairing.sha256_hex("new"), now=10_100, label="new"
    )
    assert recorded[0]["tokenHash"] == pairing.sha256_hex("new")
    assert len(recorded) <= 11


def test_coerce_tombstones_drops_garbage_entries():
    raw = {
        "revocations": [
            {"tokenHash": pairing.sha256_hex("ok"), "revokedAt": 5, "label": "ok"},
            {"tokenHash": "nothex", "revokedAt": 5},
            {"tokenHash": "a" * 64},
            {"tokenHash": "b" * 64, "revokedAt": "soon"},
            "garbage",
        ]
    }
    entries = pairing.coerce_tombstones(raw)
    assert len(entries) == 1
    assert entries[0]["tokenHash"] == pairing.sha256_hex("ok")
    assert pairing.coerce_tombstones(None) == []
    assert pairing.coerce_tombstones({"revocations": "no"}) == []


def test_tombstone_file_stays_bounded_by_cap(tmp_path: Path):
    clock = FakeClock()
    store = pairing.PairingStore(tmp_path, now=clock)
    for i in range(pairing.TOMBSTONE_CAP + 3):
        minted = store.mint(label=f"dev-{i}")
        _status, outcome = store.claim(minted["code"], f"dev-{i}")
        store.revoke(f"dev-{i}")
        clock.advance(1)
    raw = json.loads((tmp_path / pairing.TOMBSTONES_FILENAME).read_text())
    assert len(raw["revocations"]) == pairing.TOMBSTONE_CAP
    # The oldest revocation fell out of the bounded window.
    hashes = {e["label"] for e in raw["revocations"]}
    assert "dev-0" not in hashes and "dev-2" not in hashes


def test_tombstone_expires_after_the_retention_window(tmp_path: Path):
    clock = FakeClock()
    store, token, clock = paired_store(tmp_path, clock=clock)
    store.revoke("phone")
    clock.advance(pairing.TOMBSTONE_TTL_S + 1)
    assert store.resolve_status(token) == ("invalid", None)


def test_corrupt_tombstone_file_degrades_to_invalid(tmp_path: Path):
    store, token, _clock = paired_store(tmp_path)
    assert store.revoke("phone") is True
    (tmp_path / pairing.TOMBSTONES_FILENAME).write_text("{not json")
    assert store.resolve_status(token) == ("invalid", None)


def test_on_revoke_callback_fires_with_the_label(tmp_path: Path):
    seen: list = []
    store, _token, _clock = paired_store(
        tmp_path, on_revoke=seen.append
    )
    assert store.revoke("phone") is True
    assert seen == ["phone"]
    assert store.revoke("no-such-label") is False
    assert seen == ["phone"]


def test_on_revoke_callback_failure_does_not_break_revocation(tmp_path: Path):
    def boom(label):
        raise RuntimeError("push store corrupt")

    store, token, _clock = paired_store(tmp_path, on_revoke=boom)
    assert store.revoke("phone") is True
    assert store.resolve_status(token) == ("revoked", None)
    assert store.registry()["devices"] == []


# ── T2: the 403 purge directive (access.py + middleware) ─────────────────────


def test_purge_refusals_names_only_the_revoked_text():
    assert access.DEVICE_REVOKED == "dispositivo revocado"
    assert access.DEVICE_REVOKED in access.PURGE_REFUSALS
    assert access.DEVICE_NOT_PAIRED not in access.PURGE_REFUSALS
    assert access.DEVICE_EXPIRED not in access.PURGE_REFUSALS


def test_guard_answers_revoked_for_a_tombstoned_token(tmp_path: Path):
    """A revoked token only gets its own refusal while enforcement is
    on: revoking the LAST device lifts enforcement entirely (S7), so
    this scenario keeps a second device paired."""
    cfg = gate_settings()
    clock = FakeClock()
    store, token, _clock = paired_store(tmp_path, clock=clock)
    minted = store.mint(label="tablet")
    _status, _outcome = store.claim(minted["code"], "tablet")
    assert store.revoke("phone") is True
    label, refusal = access.guard(
        headers(authorization=f"Bearer {token}"),
        "POST", "/pane/reply", cfg, store,
    )
    assert refusal == access.DEVICE_REVOKED
    assert label is None


def test_middleware_403_for_a_revoked_token_carries_the_purge_directive(
    tmp_path, monkeypatch
):
    state = tmp_path / "state"
    client = make_client(state, monkeypatch=monkeypatch)
    token = pair_over_http(client, state)
    pair_over_http(client, state, label="tablet")  # enforcement stays on
    # Simulate the operator's CLI revoking this device.
    assert pairing.PairingStore(state).revoke("phone") is True

    resp = client.get(
        "/herd", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 403
    body = resp.json()
    assert body == {"detail": "dispositivo revocado", "purge": True}
    assert resp.headers.get("x-herdr-purge") == "revoked"


def test_middleware_403_for_an_unpaired_token_carries_no_purge_directive(
    tmp_path, monkeypatch
):
    state = tmp_path / "state"
    client = make_client(state, monkeypatch=monkeypatch)
    pair_over_http(client, state)  # enforcement on, but no tombstones yet

    resp = client.get("/herd", headers={"Authorization": "Bearer some-unknown"})
    assert resp.status_code == 403
    body = resp.json()
    assert body == {"detail": "dispositivo no emparejado"}
    assert "x-herdr-purge" not in resp.headers


def test_middleware_403_for_an_expired_token_carries_no_purge_directive(
    tmp_path, monkeypatch
):
    """Expired keeps its own text (S11.3) and never asks for a purge:
    the fix is re-pairing or extending the deadline, not wiping."""
    state = tmp_path / "state"
    client = make_client(state, monkeypatch=monkeypatch)
    token = pair_over_http(client, state)
    store = pairing.PairingStore(state)
    assert store.set_expiry("phone", 1) is True
    import time as _time

    _time.sleep(1.1)
    resp = client.get(
        "/herd", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "dispositivo caducado"}
    assert "x-herdr-purge" not in resp.headers


# ── T3: per-device WebPush prune (webpush store/service + server) ────────────


def _service_with_rows(tmp_path, **kwargs):
    service = WebPushService(tmp_path, **kwargs)
    service.subscribe(push_row("https://push.example/ep-phone-1", "phone"), device="phone")
    service.subscribe(push_row("https://push.example/ep-phone-2", "phone"), device="phone")
    service.subscribe(push_row("https://push.example/ep-tablet", "tablet"), device="tablet")
    return service


def test_store_remove_device_prunes_only_that_devices_rows(tmp_path):
    store = SubscriptionStore(tmp_path)
    store.add("https://push.example/ep-phone-1", "k1", "a1", device="phone")
    store.add("https://push.example/ep-phone-2", "k2", "a2", device="phone")
    store.add("https://push.example/ep-tablet", "k3", "a3", device="tablet")

    removed = store.remove_device("phone")
    assert sorted(removed) == [
        "https://push.example/ep-phone-1",
        "https://push.example/ep-phone-2",
    ]
    assert [r.endpoint for r in store.list()] == ["https://push.example/ep-tablet"]
    # Idempotent: nothing left for that device.
    assert store.remove_device("phone") == []


def test_service_revoke_device_prunes_and_audits(tmp_path):
    audit_path = tmp_path / "audit.jsonl"
    service = _service_with_rows(tmp_path, audit_log=AuditLog(audit_path))

    removed = service.revoke_device("phone")
    assert sorted(removed) == [
        "https://push.example/ep-phone-1",
        "https://push.example/ep-phone-2",
    ]
    assert service.subscriptions() == ["https://push.example/ep-tablet"]
    line = audit_path.read_text()
    assert "push.revoke_prune" in line
    assert "ep-phone-1" in line


def test_service_revoke_device_survives_a_corrupt_store(tmp_path):
    service = WebPushService(tmp_path)
    (tmp_path / "push-subscriptions.json").write_text("{broken")
    service._store = SubscriptionStore(tmp_path)  # reload -> corrupt flag

    assert service.revoke_device("phone") == []  # no raise, nothing pruned


def test_devices_revoke_endpoint_prunes_push_and_directs_the_purge(
    tmp_path, monkeypatch
):
    state = tmp_path / "state"
    push = WebPushService(state)
    client = make_client(state, push_service=push, monkeypatch=monkeypatch)
    phone_token = pair_over_http(client, state, label="phone")
    tablet_token = pair_over_http(client, state, label="tablet")

    # Each device subscribes its own push endpoint.
    resp = client.post(
        "/push/subscribe",
        json=push_row("https://push.example/ep-phone", "phone"),
        headers={"Authorization": f"Bearer {phone_token}"},
    )
    assert resp.status_code == 200, resp.text
    resp = client.post(
        "/push/subscribe",
        json=push_row("https://push.example/ep-tablet", "tablet"),
        headers={"Authorization": f"Bearer {tablet_token}"},
    )
    assert resp.status_code == 200, resp.text

    # The tablet revokes the phone.
    resp = client.post(
        "/devices/revoke",
        json={"label": "phone"},
        headers={"Authorization": f"Bearer {tablet_token}", "Origin": LOOPBACK},
    )
    assert resp.status_code == 200, resp.text

    # S1: only the phone's push rows are gone; the tablet keeps its own.
    assert push.subscriptions() == ["https://push.example/ep-tablet"]

    # S2: the phone's next request gets the purge directive.
    resp = client.get(
        "/herd", headers={"Authorization": f"Bearer {phone_token}"}
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "dispositivo revocado", "purge": True}
    assert resp.headers.get("x-herdr-purge") == "revoked"

    # The tablet is untouched.
    resp = client.get(
        "/herd", headers={"Authorization": f"Bearer {tablet_token}"}
    )
    assert resp.status_code == 200
