"""Pairing endpoints and enforcement through the HTTP surface
(F1 security, device pairing): POST /pair, GET /devices,
POST /devices/revoke, write-gated routes acquiring a bearer
requirement exactly when the registry is non-empty, and the ntfy
action route keeping HERDR_BRAIN_APPROVAL_TOKEN alone.
"""

from __future__ import annotations

import hashlib
import json
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import pairing
from herdr_brain.config import Settings

from tests.conftest import SETTINGS_KWARGS

LOOPBACK = "http://127.0.0.1:8741"
TSNET = "https://node.tail1234.ts.net:8443"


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


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    # NOT created: PairingStore._write_atomic mkdir's it 0700 on the
    # first write, and a pre-created dir would keep the default umask.
    return tmp_path / "state"


def make_client(state_dir, **overrides) -> TestClient:
    """App over a tmp state dir with the REAL default gate on.

    The TestClient base URL is loopback, so the fail-closed defaults
    (loopback + ``*.ts.net`` hosts, Origin required on remote writes)
    are exercised exactly as production answers them. SETTINGS_KWARGS
    rides the allow-any-host opt-out for the legacy suite; these tests
    pin the gate itself, so they opt back in.
    """
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    kwargs.update(overrides)
    cfg = Settings(**kwargs)
    app = server_module.create_app(settings=cfg)
    return TestClient(app, base_url=LOOPBACK)


@pytest.fixture
def client(state_dir, monkeypatch) -> TestClient:
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    return make_client(state_dir)


def pair_device(client, state_dir, label="phone"):
    """Mints a code out-of-band (the operator's shell) and claims it.

    The real-clock store mirrors the real CLI: the SERVER's store also
    reads real time, so a fake-clock pending would read as expired."""
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    resp = client.post("/pair", json={"code": minted["code"], "label": label})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


# ── AC1/S7: empty registry = today's behavior ────────────────────────────────


def test_no_registry_write_routes_behave_exactly_as_today(state_dir, monkeypatch):
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    client = make_client(state_dir)
    assert client.get("/health").status_code == 200
    assert client.get("/herd").json() == []
    resp = client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "pane_id": "w1:p2"}


def test_ts_net_host_keeps_working_with_no_new_configuration(state_dir, monkeypatch):
    """S7: the phone's https://<node>.ts.net:8443 access needs no config."""
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    app = server_module.create_app(settings=Settings(**kwargs))
    client = TestClient(app, base_url=TSNET)
    assert client.get("/health").status_code == 200
    # A same-origin write passes with no bearer while nothing is paired.
    resp = client.post(
        "/pane/reply",
        json={"pane_id": "w1:p2", "text": "go"},
        headers={"Origin": TSNET},
    )
    assert resp.status_code == 200


# ── AC2: the write requirement turns on with the first pairing ───────────────


def test_write_without_bearer_is_refused_once_a_device_is_paired(client, state_dir):
    token = pair_device(client, state_dir)
    assert token

    resp = client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"})
    assert resp.status_code == 403
    assert resp.json()["detail"] == "dispositivo no emparejado"


def test_write_with_a_paired_device_token_passes_like_today(client, state_dir):
    token = pair_device(client, state_dir)

    resp = client.post(
        "/pane/reply",
        json={"pane_id": "w1:p2", "text": "go"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "pane_id": "w1:p2"}


def test_write_with_a_wrong_bearer_is_refused_with_the_same_text(client, state_dir):
    pair_device(client, state_dir)
    resp = client.post(
        "/pane/reply",
        json={"pane_id": "w1:p2", "text": "go"},
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "dispositivo no emparejado"


# ── AC3 (amended by S11): revocation lands without a restart ─────────────────


def test_valid_token_read_works_and_revoked_device_loses_read_and_write(
    client, state_dir
):
    """S11 refocused the F1 stance ("a revoked device keeps read
    access"): once pairing is enforced, reads carry the device
    requirement too, so a revoked device loses BOTH doors — no restart,
    the tablet's pairing keeping enforcement on. POST-11 gives the
    revoked token its OWN 403 text (the tombstone tells it apart from a
    merely unpaired one) carrying the purge directive."""
    phone_token = pair_device(client, state_dir, label="phone")
    pair_device(client, state_dir, label="tablet")  # keeps enforcement on
    auth = {"Authorization": f"Bearer {phone_token}"}
    assert client.get("/herd", headers=auth).status_code == 200

    # The CLI (another process/store) revokes the phone; no restart.
    cli = pairing.PairingStore(state_dir)
    assert cli.revoke("phone") is True
    assert cli.enforced() is True  # the tablet still enforces

    resp = client.get("/herd", headers=auth)
    assert resp.status_code == 403
    assert resp.json() == {"detail": "dispositivo revocado", "purge": True}
    resp = client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"}, headers=auth)
    assert resp.status_code == 403
    assert resp.json() == {"detail": "dispositivo revocado", "purge": True}


# ── AC4: the pairing exchange ────────────────────────────────────────────────


def test_pair_exchange_is_single_use_and_bound_to_the_code(client, state_dir):
    store = pairing.PairingStore(state_dir)
    minted = store.mint()

    ok = client.post("/pair", json={"code": minted["code"].lower(), "label": "móvil"})
    assert ok.status_code == 200
    body = ok.json()
    assert set(body) == {"token", "label"}
    assert body["label"] == "móvil"
    assert body["token"]

    again = client.post("/pair", json={"code": minted["code"], "label": "otro"})
    assert again.status_code == 400
    assert again.json()["detail"] == "no-pending"


def test_pair_response_reports_a_corrupt_registry_recovery(client, state_dir):
    """Parity wave 2 S2 (O2): when the claim rewrote a corrupt registry,
    the response says so additively — the PWA can tell the operator the
    previous devices may be lost and name the backup file."""
    store = pairing.PairingStore(state_dir)
    minted = store.mint(label="phone")
    (state_dir / pairing.DEVICES_FILENAME).write_text("{corrupt", encoding="utf-8")

    resp = client.post("/pair", json={"code": minted["code"], "label": "phone"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["recovered"] is True
    assert body["backup"].startswith("paired-devices.json.corrupt-")
    # The backup holds the ORIGINAL corrupt bytes.
    assert (state_dir / body["backup"]).read_text(encoding="utf-8") == "{corrupt"


def test_pair_five_wrong_codes_destroy_the_pending(client, state_dir):
    store = pairing.PairingStore(state_dir)
    store.mint()
    reasons = []
    for _ in range(5):
        resp = client.post("/pair", json={"code": "WRONGWRONG", "label": "x"})
        assert resp.status_code == 400
        reasons.append(resp.json()["detail"])
    assert reasons == ["bad-code"] * 4 + ["exhausted"]
    # The pending is destroyed with the counter: the file is gone.
    assert not (state_dir / pairing.PENDING_FILENAME).exists()
    # Even a correct code is now useless (nothing to compare against).
    resp = client.post("/pair", json={"code": "AB23CD45", "label": "x"})
    assert resp.json()["detail"] == "no-pending"


def test_pair_expired_code_is_refused(client, state_dir):
    # A pending minted eleven minutes ago: written directly with a
    # backdated clock so the server's real clock sees it expired.
    import time as time_module

    stale = pairing.new_pending(
        "AB23CD45", time_module.time() - pairing.CODE_TTL_S - 1
    )
    state_dir.joinpath(pairing.PENDING_FILENAME).write_text(
        json.dumps(stale), encoding="utf-8"
    )
    resp = client.post("/pair", json={"code": "AB23CD45", "label": "x"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "expired"


def test_pair_failure_body_is_the_bare_reason_word(client, state_dir):
    pairing.PairingStore(state_dir).mint()
    resp = client.post("/pair", json={"code": "WRONGWRONG", "label": "x"})
    assert resp.status_code == 400
    assert resp.json() == {"detail": "bad-code"}


def test_pair_without_pending(client):
    resp = client.post("/pair", json={"code": "AB23CD45", "label": "x"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "no-pending"


def test_pair_bad_label_is_a_validation_error(client, state_dir):
    pairing.PairingStore(state_dir).mint()
    resp = client.post("/pair", json={"code": "AB23CD45", "label": ""})
    assert resp.status_code == 422


# ── PC-03: an expired device frees its label ─────────────────────────────────


def _write_registry(state_dir: Path, devices: list) -> None:
    """Seed the operator-editable registry by hand, 0600 like the
    store's own atomic writes."""
    path = state_dir / pairing.DEVICES_FILENAME
    path.write_text(json.dumps({"devices": devices}), encoding="utf-8")
    path.chmod(0o600)


def _registry_snapshot(state_dir: Path) -> tuple:
    """(sha256, permission bits) of the registry file — a refused claim
    must leave it byte-identical (verifier probes V4/V6)."""
    path = state_dir / pairing.DEVICES_FILENAME
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), stat.S_IMODE(path.stat().st_mode)


def mint_and_post(client, state_dir: Path, label: str, **mint_kwargs):
    """The operator's shell mints out-of-band; the phone claims."""
    store = pairing.PairingStore(state_dir)
    minted = store.mint(**mint_kwargs)
    return client.post("/pair", json={"code": minted["code"], "label": label})


def test_pair_replaces_an_expired_device_label_through_the_route(
    client, state_dir
):
    """PC-03 (D1): claiming a code for the label of an EXPIRED entry
    succeeds — the expired entry is replaced, exactly one entry with
    that label persists, and the new bearer works through the gate."""
    import time as time_module

    stale = {
        "label": "phone",
        "tokenHash": pairing.sha256_hex("stale-token"),
        "createdAt": 1, "lastSeenAt": 1,
        "expiresAt": time_module.time() - 100,  # already passed
    }
    _write_registry(state_dir, [stale])

    store = pairing.PairingStore(state_dir)
    minted = store.mint(label="phone")
    resp = client.post("/pair", json={"code": minted["code"], "label": "phone"})

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"token", "label"}
    assert body["label"] == "phone"

    listed = client.get(
        "/devices", headers={"Authorization": f"Bearer {body['token']}"}
    )
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["enforced"] is True
    assert [d["label"] for d in payload["devices"]] == ["phone"]
    assert payload["current"] == "phone"
    # The replaced credential is gone from the persisted registry.
    assert store.resolve("stale-token") is None


def test_pair_replacement_leaves_other_devices_and_file_mode_untouched(
    client, state_dir,
):
    """Verifier probe V1: the replacement is surgical — every entry
    that does not clash keeps its exact tokenHash/stamps/expiry, and
    the registry file keeps its 0600 mode across the claim."""
    seeded = [
        {"label": "phone", "tokenHash": pairing.sha256_hex("old-expired"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
        {"label": "ghost", "tokenHash": pairing.sha256_hex("expired-ghost"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
        {"label": "tablet", "tokenHash": pairing.sha256_hex("live-tablet"),
         "createdAt": 1, "lastSeenAt": 2},
    ]
    _write_registry(state_dir, seeded)
    before = _registry_snapshot(state_dir)

    resp = mint_and_post(client, state_dir, "phone")

    assert resp.status_code == 200
    after = _registry_snapshot(state_dir)
    assert after[1] == before[1] == 0o600  # file mode unchanged
    devices = json.loads(
        (state_dir / pairing.DEVICES_FILENAME).read_text(encoding="utf-8")
    )["devices"]
    labels = [d["label"] for d in devices]
    assert labels.count("phone") == 1
    new_phone = devices[labels.index("phone")]
    assert new_phone["tokenHash"] == pairing.sha256_hex(resp.json()["token"])
    # The untouched entries survive verbatim.
    assert [d for d in devices if d["label"] == "ghost"] == [seeded[1]]
    assert [d for d in devices if d["label"] == "tablet"] == [seeded[2]]


def test_pair_replacement_is_audited_like_a_fresh_pair(client, state_dir):
    """Verifier probe V2 (D1: "the replacement is audited"): the audit
    trail records the replacement with the SAME pair-line shape as a
    fresh pairing — same keys, label in the detail."""
    seeded = [
        {"label": "phone", "tokenHash": pairing.sha256_hex("old-expired"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
    ]
    _write_registry(state_dir, seeded)
    replaced = mint_and_post(client, state_dir, "phone")
    assert replaced.status_code == 200
    fresh = mint_and_post(client, state_dir, "fresh")
    assert fresh.status_code == 200

    lines = [
        json.loads(line)
        for line in (state_dir / "audit.log").read_text(
            encoding="utf-8"
        ).splitlines()
        if line.strip()
    ]
    pairs = [line for line in lines if line.get("action") == "pair"]
    assert [p["detail"]["label"] for p in pairs] == ["phone", "fresh"]
    assert set(pairs[0]) == set(pairs[1])  # the same line shape


def test_pair_duplicate_of_a_live_label_is_refused_through_the_route(
    client, state_dir
):
    """PC-03 (D1): the label of a LIVE device is still taken — 400
    duplicate-label, the registry unchanged and the pending alive, so a
    retry under a different label succeeds without re-minting."""
    phone_token = pair_device(client, state_dir, label="phone")
    auth = {"Authorization": f"Bearer {phone_token}"}
    before = client.get("/devices", headers=auth).json()["devices"]
    file_before = _registry_snapshot(state_dir)

    # UNPINNED code: the request label decides, so the same pending can
    # be retried under a different label (a pinned label would win).
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    resp = client.post("/pair", json={"code": minted["code"], "label": "phone"})

    assert resp.status_code == 400
    assert resp.json()["detail"] == "duplicate-label"
    after = client.get("/devices", headers=auth).json()["devices"]
    assert after == before  # exactly one "phone" entry, untouched
    assert _registry_snapshot(state_dir) == file_before  # byte-identical
    assert (state_dir / pairing.PENDING_FILENAME).exists()

    retry = client.post(
        "/pair", json={"code": minted["code"], "label": "tablet"}
    )
    assert retry.status_code == 200


def test_pair_duplicate_without_expiry_is_refused_through_the_route(
    client, state_dir,
):
    """Verifier probe V7 (D1, rule c): the F1 shape — an entry without
    an ``expiresAt`` key never expires, so its label stays taken on the
    route too, with the file byte-identical."""
    seeded = [{"label": "phone", "tokenHash": pairing.sha256_hex("forever"),
               "createdAt": 1, "lastSeenAt": 2}]
    _write_registry(state_dir, seeded)
    file_before = _registry_snapshot(state_dir)

    resp = mint_and_post(client, state_dir, "phone")

    assert resp.status_code == 400
    assert resp.json()["detail"] == "duplicate-label"
    assert _registry_snapshot(state_dir) == file_before


def test_pair_duplicate_with_explicit_null_expiry_is_refused(client, state_dir):
    """Verifier probe V7b: a hand-edited ``expiresAt: null`` is the F1
    shape ("never runs out"), not an expiry — the label stays taken."""
    seeded = [{"label": "phone", "tokenHash": pairing.sha256_hex("forever"),
               "createdAt": 1, "lastSeenAt": 2, "expiresAt": None}]
    _write_registry(state_dir, seeded)

    resp = mint_and_post(client, state_dir, "phone")

    assert resp.status_code == 400
    assert resp.json()["detail"] == "duplicate-label"


def test_replaced_credential_writes_and_the_stale_one_is_refused(
    client, state_dir,
):
    """Verifier probe V9: after the replacement the NEW bearer authorizes
    writes through the real gate while the replaced one reads as
    unpaired, and the persisted registry still holds exactly one phone
    entry carrying the new hash."""
    seeded = [
        {"label": "phone", "tokenHash": pairing.sha256_hex("old-expired"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
        {"label": "ghost", "tokenHash": pairing.sha256_hex("expired-ghost"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
        {"label": "tablet", "tokenHash": pairing.sha256_hex("live-tablet"),
         "createdAt": 1, "lastSeenAt": 2},
    ]
    _write_registry(state_dir, seeded)
    resp = mint_and_post(client, state_dir, "phone")
    assert resp.status_code == 200
    new_token = resp.json()["token"]

    stale = client.post(
        "/pane/reply", json={"pane_id": "w1:p2", "text": "go"},
        headers={"Authorization": "Bearer old-expired"},
    )
    assert stale.status_code == 403
    assert stale.json()["detail"] == "dispositivo no emparejado"
    fresh = client.post(
        "/pane/reply", json={"pane_id": "w1:p2", "text": "go"},
        headers={"Authorization": f"Bearer {new_token}"},
    )
    assert fresh.status_code == 200
    assert fresh.json() == {"ok": True, "pane_id": "w1:p2"}

    listed = client.get(
        "/devices", headers={"Authorization": f"Bearer {new_token}"}
    )
    payload = listed.json()
    assert payload["enforced"] is True
    assert payload["current"] == "phone"
    devices = json.loads(
        (state_dir / pairing.DEVICES_FILENAME).read_text(encoding="utf-8")
    )["devices"]
    phones = [d for d in devices if d["label"] == "phone"]
    assert len(phones) == 1
    assert phones[0]["tokenHash"] == pairing.sha256_hex(new_token)


def test_replaced_label_keeps_its_revoke_handle(client, state_dir):
    """Verifier probe V10: labels are the revoke handle — after a
    replacement, revoking the label removes exactly the NEW entry, and
    both the replaced and the stale bearer end refused."""
    seeded = [
        {"label": "phone", "tokenHash": pairing.sha256_hex("old-expired"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
        {"label": "ghost", "tokenHash": pairing.sha256_hex("expired-ghost"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
        {"label": "tablet", "tokenHash": pairing.sha256_hex("live-tablet"),
         "createdAt": 1, "lastSeenAt": 2},
    ]
    _write_registry(state_dir, seeded)
    resp = mint_and_post(client, state_dir, "phone")
    assert resp.status_code == 200
    new_token = resp.json()["token"]

    revoked = client.post(
        "/devices/revoke", json={"label": "phone"},
        headers={"Authorization": f"Bearer {new_token}"},
    )
    assert revoked.status_code == 200
    devices = json.loads(
        (state_dir / pairing.DEVICES_FILENAME).read_text(encoding="utf-8")
    )["devices"]
    assert [d["label"] for d in devices] == ["ghost", "tablet"]
    for bearer in ("old-expired", new_token):
        gate = client.post(
            "/pane/reply", json={"pane_id": "w1:p2", "text": "go"},
            headers={"Authorization": f"Bearer {bearer}"},
        )
        assert gate.status_code == 403


def test_pinned_pending_label_replaces_an_expired_entry(client, state_dir):
    """Verifier probe V11: a PINNED pending label wins over the request
    label, so a claim for any other name still replaces the expired
    entry under the pinned one — no second entry is enrolled."""
    seeded = [
        {"label": "phone", "tokenHash": pairing.sha256_hex("old-expired"),
         "createdAt": 1, "lastSeenAt": 2, "expiresAt": 1_700_000_000.0},
    ]
    _write_registry(state_dir, seeded)
    store = pairing.PairingStore(state_dir)
    minted = store.mint(label="phone")

    resp = client.post("/pair", json={"code": minted["code"], "label": "other"})

    assert resp.status_code == 200
    assert resp.json()["label"] == "phone"
    devices = json.loads(
        (state_dir / pairing.DEVICES_FILENAME).read_text(encoding="utf-8")
    )["devices"]
    labels = [d["label"] for d in devices]
    assert labels.count("phone") == 1
    assert "other" not in labels


# ── GET /devices (read; no hashes on the wire) ───────────────────────────────


def test_devices_read_is_open_and_never_exposes_token_hashes(client, state_dir):
    empty = client.get("/devices")
    assert empty.status_code == 200
    assert empty.json() == {"enforced": False, "current": None, "devices": []}

    token = pair_device(client, state_dir)
    listed = client.get("/devices", headers={"Authorization": f"Bearer {token}"})
    assert listed.status_code == 200
    body = listed.json()
    assert body["enforced"] is True
    assert body["current"] == "phone"
    assert [d["label"] for d in body["devices"]] == ["phone"]
    assert "tokenHash" not in json.dumps(body)


# ── POST /devices/revoke (write-gated; self-revoke allowed) ──────────────────


def test_revoke_is_write_gated_and_allows_self_revocation(client, state_dir):
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    unauthenticated = client.post("/devices/revoke", json={"label": "phone"})
    assert unauthenticated.status_code == 403
    assert unauthenticated.json()["detail"] == "dispositivo no emparejado"

    revoked = client.post("/devices/revoke", json={"label": "phone"}, headers=auth)
    assert revoked.status_code == 200
    body = revoked.json()
    assert body["enforced"] is False  # the last device left: requirement off
    assert body["devices"] == []
    assert body["current"] is None


def test_revoke_unknown_label_is_404(client, state_dir):
    token = pair_device(client, state_dir)
    resp = client.post(
        "/devices/revoke", json={"label": "ghost"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


def test_restored_device_bearer_authenticates_through_the_gate(client, state_dir):
    """Pin (verifier, parity wave 2 S2): after a restore, the restored
    device's OLD token authenticates a WRITE through the real HTTP gate
    — keeping the tokenHash is the whole point — while the corrupt
    state and every unpaired caller stay refused."""
    store = pairing.PairingStore(state_dir)
    minted = store.mint(label="phone")
    _, outcome = store.claim(minted["code"], "phone")
    saved = (state_dir / pairing.DEVICES_FILENAME).read_text(encoding="utf-8")
    (state_dir / "paired-devices.json.corrupt-1").write_text(saved, encoding="utf-8")
    (state_dir / pairing.DEVICES_FILENAME).write_text("{corrupt", encoding="utf-8")
    # Corrupt, fail closed: nobody is authorized, not even our bearer.
    refused = client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"})
    assert refused.status_code == 403
    assert refused.json()["detail"] == "dispositivo no emparejado"

    assert store.restore_backup(state_dir / "paired-devices.json.corrupt-1")

    ok = client.post(
        "/pane/reply", json={"pane_id": "w1:p2", "text": "go"},
        headers={"Authorization": f"Bearer {outcome['token']}"},
    )
    assert ok.status_code == 200
    # An unpaired caller stays refused after the restore.
    assert client.post(
        "/pane/reply", json={"pane_id": "w1:p2", "text": "go"}
    ).status_code == 403


# ── AC8: the ntfy action route keeps its own token only ─────────────────────


def test_approval_action_keeps_the_approval_token_and_refuses_device_bearers(
    state_dir, monkeypatch
):
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
        "approval_token": "ntfy-secret",
    }
    app = server_module.create_app(settings=Settings(**kwargs))
    client = TestClient(app, base_url=LOOPBACK)

    token = pair_device(client, state_dir)

    # A device bearer must NOT open the action route.
    resp = client.post(
        "/approval/gate1/action?decision=approve",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 401

    # The approval token (query form, as ntfy sends it) still works.
    ok = client.post("/approval/gate1/action?decision=approve&token=ntfy-secret")
    assert ok.status_code == 404  # past auth; unknown gate → 404, never 401/403


def test_approval_action_without_any_token_is_still_401(state_dir):
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
        "approval_token": "ntfy-secret",
    }
    app = server_module.create_app(settings=Settings(**kwargs))
    client = TestClient(app, base_url=LOOPBACK)
    resp = client.post("/approval/gate1/action?decision=approve")
    assert resp.status_code == 401


# ── AC10 through the surface: corrupt files never authorize writes ──────────


@pytest.mark.parametrize("raw", ["{", "", '{"devices":[{"label":"incomplete"}]}'])
def test_s1_corrupt_registry_never_opens_writes(client, state_dir, raw):
    """T4 B1 (doc 01 AC10): once a device is paired, a corrupt registry
    never lifts the write requirement — enforcement is OFF only for an
    absent file or a WELL-FORMED zero-device registry. Unparsable,
    truncated or incomplete-entry files keep every write refused with
    nobody authorized, and the service stays up."""
    pair_device(client, state_dir)  # enforcement is on
    (state_dir / pairing.DEVICES_FILENAME).write_text(raw, encoding="utf-8")

    assert client.get("/health").status_code == 200  # the service stays up
    # S11: enforcement on with nobody authorized reads the same on every
    # gated route — GET /devices itself answers the pairing 403 now (the
    # unpaired signal), so the refusal IS the "still enforced" proof.
    resp = client.get("/devices")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "dispositivo no emparejado"
    resp = client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"})
    assert resp.status_code == 403
    assert resp.json()["detail"] == "dispositivo no emparejado"
    # Even a paired device's bearer can no longer be matched: corruption
    # authorizes nobody.
    resp = client.post(
        "/pane/reply",
        json={"pane_id": "w1:p2", "text": "go"},
        headers={"Authorization": "Bearer whatever"},
    )
    assert resp.status_code == 403


def test_valid_empty_registry_keeps_today_open_behavior(client, state_dir):
    """Revoking the last device keeps today's semantics: the well-formed
    zero-device registry (what `revoke` writes) is the one corrupt shape
    that does NOT keep enforcement on."""
    token = pair_device(client, state_dir)
    assert client.post("/devices/revoke", json={"label": "phone"},
                       headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.get("/devices").json()["enforced"] is False
    assert client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"}).status_code == 200


def test_pair_recovers_a_corrupt_registry_over_http(client, state_dir):
    """T4 B1: `pair` via the CLI must still recover — a claim rewrites a
    valid registry, so a corrupt file cannot lock the operator out."""
    pair_device(client, state_dir)
    (state_dir / pairing.DEVICES_FILENAME).write_text("{", encoding="utf-8")
    assert client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"}).status_code == 403

    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    resp = client.post("/pair", json={"code": minted["code"], "label": "tablet"})
    assert resp.status_code == 200
    auth = {"Authorization": f"Bearer {resp.json()['token']}"}
    assert client.post("/pane/reply", json={"pane_id": "w1:p2", "text": "go"},
                       headers=auth).status_code == 200


def test_corrupt_pending_file_still_refuses_cleanly(client, state_dir):
    (state_dir / pairing.PENDING_FILENAME).write_text("nope", encoding="utf-8")
    assert client.get("/health").status_code == 200
    resp = client.post("/pair", json={"code": "AB23CD45", "label": "x"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "no-pending"


# ── file hygiene surfaced through the endpoints ──────────────────────────────


def test_pairing_files_are_owner_only_after_endpoint_claims(client, state_dir):
    pair_device(client, state_dir)
    # The credential files are owner-only, and the state dir is 0700
    # even when audio/ created it first with the default umask (T4 B5:
    # a pre-existing dir is retightened, not just created 0700).
    assert stat.S_IMODE((state_dir / pairing.DEVICES_FILENAME).stat().st_mode) == 0o600
    assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700


def test_state_dir_setting_respected(state_dir, tmp_path):
    custom = tmp_path / "custom-state"
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "a"),
        "allow_any_host": False,
        "state_dir": str(custom),
    }
    app = server_module.create_app(settings=Settings(**kwargs))
    client = TestClient(app, base_url=LOOPBACK)
    store = pairing.PairingStore(custom)
    minted = store.mint()
    assert client.post("/pair", json={"code": minted["code"], "label": "x"}).status_code == 200
    assert (custom / pairing.DEVICES_FILENAME).is_file()


# ── PN-12 S1: the /pair limiter keys on the trusted Tailscale identity ────────

TRUSTED_LOGIN = "op@tailnet.ts.net"
IDENTITY_HEADER = {"Tailscale-User-Login": TRUSTED_LOGIN}


def _shared_app(state_dir: Path, **overrides):
    """One app over a tmp state dir so several TestClients (different
    transport peers) exercise the SAME limiter."""
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    kwargs.update(overrides)
    return server_module.create_app(settings=Settings(**kwargs))


def _exhaust(client, headers=None, start=0):
    """Ten bad-code /pair attempts (each a 400 — the limiter counts the
    attempt, the claim refuses it) from one client."""
    for i in range(start, start + 10):
        resp = client.post(
            "/pair", json={"code": f"NOPE{i:04}", "label": "x"}, headers=headers
        )
        assert resp.status_code == 400, resp.text
    resp = client.post(
        "/pair", json={"code": f"NOPE{start + 10:04}", "label": "x"}, headers=headers
    )
    assert resp.status_code == 429, resp.text
    assert resp.json()["detail"] == "demasiados intentos de emparejamiento"
    assert "Retry-After" in resp.headers


def test_pair_limiter_keys_on_the_trusted_identity_not_the_peer(
    state_dir, monkeypatch
):
    """Behind ``tailscale serve`` every remote phone shares the
    loopback peer, so today one machine of the tailnet can spend the
    operator's own budget. With a trusted identity the bucket is the
    IDENTITY: exhausting it from one peer spends it for the same
    identity from every other peer — and never for a different
    identity's bucket."""
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    app = _shared_app(state_dir, trusted_user=TRUSTED_LOGIN)
    # Strict mode: the gate fail-closes on a missing header, so every
    # caller reaching the limiter carries the trusted identity.
    peer_a = TestClient(app, base_url=LOOPBACK)
    peer_b = TestClient(app, base_url=LOOPBACK, client=("203.0.113.9", 5555))
    _exhaust(peer_a, headers=IDENTITY_HEADER)
    # Same identity, different transport peer → the SAME spent bucket.
    resp = peer_b.post(
        "/pair", json={"code": "NOPE9999", "label": "x"}, headers=IDENTITY_HEADER
    )
    assert resp.status_code == 429


def test_pair_limiter_identity_and_peer_budgets_are_independent(
    state_dir, monkeypatch
):
    """Optional mode: a caller without the header passes the gate and
    keeps today's direct-peer bucket; a trusted identity's exhaustion
    never blocks it, and vice versa."""
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    app = _shared_app(
        state_dir, trusted_user=TRUSTED_LOGIN, trusted_user_optional=True
    )
    identity_peer = TestClient(app, base_url=LOOPBACK)
    headerless_peer = TestClient(app, base_url=LOOPBACK, client=("203.0.113.9", 5555))
    _exhaust(identity_peer, headers=IDENTITY_HEADER)
    # The headerless peer's own bucket is untouched by the identity's
    # 429s: its ten attempts all answer 400 and only its own eleventh
    # refuses.
    _exhaust(headerless_peer)


def test_pair_limiter_without_trusted_user_keeps_todays_peer_budget(
    client, state_dir
):
    """S3 pin: no trusted user configured (today's default) — a
    spurious Tailscale-User-Login splits nothing, widens nothing: all
    attempts land in the same peer bucket, 429 on the 11th."""
    headers_a = {"Tailscale-User-Login": "whoever@tailnet.ts.net"}
    for i in range(5):
        assert client.post(
            "/pair", json={"code": f"NOPE{i:04}", "label": "x"}, headers=headers_a
        ).status_code == 400
    for i in range(5, 10):
        assert client.post(
            "/pair", json={"code": f"NOPE{i:04}", "label": "x"}
        ).status_code == 400
    resp = client.post("/pair", json={"code": "NOPE0010", "label": "x"})
    assert resp.status_code == 429
    assert resp.json()["detail"] == "demasiados intentos de emparejamiento"
    assert "Retry-After" in resp.headers


def test_pair_with_a_trusted_identity_still_pairs_like_today(state_dir, monkeypatch):
    """S3 pin: the success path is byte-identical with the identity
    header present — same 200 shape, same credential files."""
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    app = _shared_app(state_dir, trusted_user=TRUSTED_LOGIN)
    client = TestClient(app, base_url=LOOPBACK)
    minted = pairing.PairingStore(state_dir).mint()
    resp = client.post(
        "/pair", json={"code": minted["code"], "label": "phone"}, headers=IDENTITY_HEADER
    )
    assert resp.status_code == 200
    body = resp.json()
    assert sorted(body) == ["label", "token"]
    assert body["label"] == "phone"
    assert (state_dir / pairing.DEVICES_FILENAME).is_file()
