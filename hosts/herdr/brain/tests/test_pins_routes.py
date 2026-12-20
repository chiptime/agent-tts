"""Pins routes (P132-46b): the HTTP + audit wiring of ``pins_store.py``.

The pure store (P132-46a) decides what a pin IS and where it lives; these
routes only expose it. Pinned here, through the public interface:

- S1: pin / list (newest first) / unpin per SESSION key — the pane only
  resolves to its session, so two panes of one session share their pins.
- S2: the 101st pin is a 409 refusal, never a silent drop of the oldest.
- S3: text over 20,000 chars is masked and THEN truncated before it is
  saved, and what the route answers is the stored (masked) text.
- S4: a corrupt pins file lists as empty and is not touched by the read.
- S5: ``<state_dir>/pins`` is 0700 and each file 0600.
- S3b (operator-authorised over-redaction, pins only): an INCOMPLETE private-key
  fence is hidden from the fence to the end of the text, and delimiter-free
  runs over 1024 chars that name a secret are replaced, BEFORE the store
  masks and truncates — so neither persists nor answers, and the masking
  work an adversarial body can demand is bounded. No claim to detect
  every secret.
- S3c (masking switch): an incomplete private-key fence is hidden ALWAYS (a
  fail-closed floor, also with ``HERDR_BRAIN_SECRET_MASKING=off``); the
  long-run replacement only runs while masking is on, so with the switch off
  the text is what the masker leaves — raw, like the 46a store.
- S6b: refusals for a pane that never resolved leave NO ``pane_id`` in the
  audit trail (the 48b pattern); resolved panes keep ``pane_id`` + session.
- S6: POST/DELETE ride the write gate (Origin + device), GET the gated
  read, and every mutation leaves one audit line WITHOUT the pin content.
"""

from __future__ import annotations

import json
import os
import random
import re
import stat
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import pairing
from herdr_brain import pins_store
from herdr_brain import secrets_mask
from herdr_brain import server as server_module
from herdr_brain.config import Settings
from herdr_brain.pins_store import MAX_PIN_CHARS, MAX_PINS
from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK, TSNET, FakeTools

PANE = "w1:p9"
SESSION = "ses_abc123"
PROVIDER_KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
PEM = (
    "-----BEGIN PRIVATE KEY-----\n"
    + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VfG8xK9m\n" * 4
    + "-----END PRIVATE KEY-----"
)


class PinTools(FakeTools):
    """BrainTools double: exact pane lookup, no focused fallback."""

    panes: dict = {}

    def pane_info(self, pane_id=None):
        if pane_id in type(self).panes:
            return {
                "pane_id": pane_id,
                "agent": "claude",
                "cwd": "/x",
                "session_id": type(self).panes[pane_id],
            }
        return None


class RemotePeerGateway:
    """Duck-typed crew gateway: one pane id routes to an enrolled peer."""

    def route_pane(self, pane_id):
        return "host-b" if pane_id == "other:p1" else None


def make_app(tmp_path, monkeypatch, *, crew=None, panes=None, **overrides):
    PinTools.panes = dict(panes if panes is not None else {PANE: SESSION})
    monkeypatch.setattr(server_module, "BrainTools", PinTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(tmp_path / "state"),
    }
    kwargs.update(overrides)
    return server_module.create_app(settings=Settings(**kwargs), crew=crew)


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def app(tmp_path, monkeypatch):
    return make_app(tmp_path, monkeypatch)


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, base_url=LOOPBACK)


def pin(client, item_id="turn-1", kind="reply", text="hello", pane=PANE, **extra):
    body = {"item_id": item_id, "kind": kind, "text": text, **extra}
    return client.post(f"/pane/{pane}/pins", json=body)


def listed(client, pane=PANE) -> list:
    resp = client.get(f"/pane/{pane}/pins")
    assert resp.status_code == 200
    return resp.json()["pins"]


def pins_file(state: Path, session=SESSION) -> Path:
    return state / "pins" / f"{session}.json"


def audit_lines(state: Path) -> list:
    path = state / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def pin_events(state: Path) -> list:
    return [e for e in audit_lines(state) if e["action"].startswith("pin.")]


# ── S1: pin / list / unpin per session ───────────────────────────────────────


class TestLifecycle:
    def test_s1_pin_list_unpin_roundtrip(self, client):
        assert listed(client) == []
        first = pin(client, "turn-1", "user", "first").json()["pin"]
        second = pin(client, "turn-2", "reply", "second", ts="2026-12-20T10:00:00Z").json()["pin"]
        assert first["item_id"] == "turn-1" and first["kind"] == "user"
        assert second["ts"] == "2026-12-20T10:00:00Z"
        assert {"id", "item_id", "kind", "text", "pinned_at", "anchor"} <= set(second)

        pins = listed(client)
        assert [p["item_id"] for p in pins] == ["turn-2", "turn-1"]  # newest first
        assert [p["text"] for p in pins] == ["second", "first"]

        resp = client.delete(f"/pane/{PANE}/pins/{second['id']}")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "removed": True}
        assert [p["item_id"] for p in listed(client)] == ["turn-1"]

    def test_s1_unpin_is_idempotent(self, client):
        pid = pin(client).json()["pin"]["id"]
        assert client.delete(f"/pane/{PANE}/pins/{pid}").json()["removed"] is True
        again = client.delete(f"/pane/{PANE}/pins/{pid}")
        assert again.status_code == 200
        assert again.json() == {"ok": True, "removed": False}

    def test_s1_pinning_the_same_item_answers_the_existing_pin(self, client):
        one = pin(client, "turn-1", text="same").json()["pin"]
        two = pin(client, "turn-1", text="same").json()["pin"]
        assert one["id"] == two["id"]
        assert len(listed(client)) == 1

    def test_s1_the_session_not_the_pane_owns_the_pins(self, tmp_path, monkeypatch):
        app = make_app(
            tmp_path,
            monkeypatch,
            panes={"w1:p9": SESSION, "w2:p1": SESSION, "w3:p1": "ses_other"},
        )
        client = TestClient(app, base_url=LOOPBACK)
        pin(client, "turn-1", pane="w1:p9")
        # a reopened session in ANOTHER pane shows the same pins
        assert [p["item_id"] for p in listed(client, "w2:p1")] == ["turn-1"]
        # a different session sees none
        assert listed(client, "w3:p1") == []

    def test_s1_pins_survive_a_brain_restart(self, tmp_path, monkeypatch):
        client = TestClient(make_app(tmp_path, monkeypatch), base_url=LOOPBACK)
        pin(client, "turn-1", text="kept")
        again = TestClient(make_app(tmp_path, monkeypatch), base_url=LOOPBACK)
        assert [p["text"] for p in listed(again)] == ["kept"]

    def test_s1_last_unpin_removes_the_session_file(self, client, state):
        pid = pin(client).json()["pin"]["id"]
        assert pins_file(state).exists()
        client.delete(f"/pane/{PANE}/pins/{pid}")
        assert not pins_file(state).exists()

    def test_s1_list_reports_the_cap(self, client):
        assert client.get(f"/pane/{PANE}/pins").json()["max_pins"] == MAX_PINS


class TestPaneResolution:
    def test_unknown_pane_is_404_on_every_verb(self, client, state):
        assert client.get("/pane/nope/pins").status_code == 404
        assert pin(client, pane="nope").status_code == 404
        assert client.delete("/pane/nope/pins/abc").status_code == 404
        assert not (state / "pins").exists()
        assert pin_events(state)[0]["detail"]["outcome"] == "unknown_pane"

    def test_a_pane_with_no_session_id_is_409_and_writes_nothing(
        self, tmp_path, monkeypatch
    ):
        app = make_app(tmp_path, monkeypatch, panes={PANE: None})
        client = TestClient(app, base_url=LOOPBACK)
        assert client.get(f"/pane/{PANE}/pins").status_code == 409
        assert pin(client).status_code == 409
        assert client.delete(f"/pane/{PANE}/pins/abc").status_code == 409
        assert not (tmp_path / "state" / "pins").exists()

    def test_a_session_id_that_cannot_be_a_file_name_is_refused(
        self, tmp_path, monkeypatch
    ):
        app = make_app(tmp_path, monkeypatch, panes={PANE: "../../etc/passwd"})
        client = TestClient(app, base_url=LOOPBACK)
        assert pin(client).status_code == 409
        assert not (tmp_path / "state" / "pins").exists()

    def test_a_remote_crew_pane_is_refused_not_pinned_locally(
        self, tmp_path, monkeypatch
    ):
        app = make_app(tmp_path, monkeypatch, crew=RemotePeerGateway())
        client = TestClient(app, base_url=LOOPBACK)
        assert pin(client, pane="other:p1").status_code == 422
        assert client.get("/pane/other:p1/pins").status_code == 422
        assert client.delete("/pane/other:p1/pins/abc").status_code == 422
        assert not (tmp_path / "state" / "pins").exists()
        # a local pane keeps working next to the gateway
        assert pin(client).status_code == 200


class TestValidation:
    @pytest.mark.parametrize(
        "body",
        [
            {"item_id": "t", "kind": "bogus", "text": "x"},
            {"item_id": "", "kind": "user", "text": "x"},
            {"item_id": "t", "kind": "user"},
            {"kind": "user", "text": "x"},
            {"item_id": "t", "kind": "user", "text": "x", "ts": 5},
        ],
    )
    def test_malformed_bodies_are_422_and_write_nothing(self, client, state, body):
        resp = client.post(f"/pane/{PANE}/pins", json=body)
        assert resp.status_code == 422
        assert not (state / "pins").exists()

    def test_a_non_object_body_is_422(self, client):
        assert client.post(f"/pane/{PANE}/pins", json=["x"]).status_code == 422


# ── S2: the 101st pin is a refusal ───────────────────────────────────────────


class TestCap:
    def fill(self, client):
        for i in range(MAX_PINS):
            assert pin(client, f"turn-{i}", text=f"t{i}").status_code == 200

    def test_s2_the_101st_pin_is_a_409_refusal_and_nothing_is_dropped(
        self, client, state
    ):
        self.fill(client)
        resp = pin(client, "turn-extra", text="one too many")
        assert resp.status_code == 409
        assert "pin" in resp.json()["detail"].lower()
        pins = listed(client)
        assert len(pins) == MAX_PINS
        assert "turn-0" in {p["item_id"] for p in pins}  # the oldest survives
        assert "turn-extra" not in {p["item_id"] for p in pins}
        outcomes = [e["detail"]["outcome"] for e in pin_events(state)]
        assert outcomes[-1] == "limit"

    def test_s2_re_pinning_at_the_cap_still_answers_the_existing_pin(self, client):
        self.fill(client)
        assert pin(client, "turn-0", text="t0").status_code == 200

    def test_s2_unpinning_frees_room(self, client):
        self.fill(client)
        pid = listed(client)[0]["id"]
        client.delete(f"/pane/{PANE}/pins/{pid}")
        assert pin(client, "turn-extra").status_code == 200


# ── S3: masked, then truncated, before it is saved ───────────────────────────


class TestMaskAndTruncate:
    def test_s3_over_20k_text_is_truncated_before_saving(self, client, state):
        resp = pin(client, text="x" * (MAX_PIN_CHARS + 5_000))
        assert resp.status_code == 200
        assert len(resp.json()["pin"]["text"]) == MAX_PIN_CHARS
        stored = json.loads(pins_file(state).read_text("utf-8"))["pins"][0]["text"]
        assert len(stored) == MAX_PIN_CHARS

    def test_s3_a_secret_is_saved_masked_and_answered_masked(self, client, state):
        resp = pin(client, text="key " + PROVIDER_KEY + " tail")
        assert PROVIDER_KEY not in resp.text
        assert PROVIDER_KEY not in pins_file(state).read_text("utf-8")
        assert "sk-proj-…[masked]" in resp.json()["pin"]["text"]
        assert PROVIDER_KEY not in client.get(f"/pane/{PANE}/pins").text

    def test_s3_a_pem_straddling_the_cap_never_reaches_disk_raw(self, client, state):
        text = "w" * 19_900 + PEM + "tail" * 200
        assert len(text) > MAX_PIN_CHARS
        assert pin(client, text=text).status_code == 200
        disk = pins_file(state).read_text("utf-8")
        assert "-----BEGIN" not in disk and "MIIEvQ" not in disk
        assert "[masked:private-key]" in disk

    def test_s3_the_anchor_is_masked_too(self, client):
        body = pin(client, text=PROVIDER_KEY + " " + "q" * 200).json()["pin"]
        assert PROVIDER_KEY not in body["anchor"]

    def test_a_request_body_far_over_the_cap_is_refused_unread(self, client, state):
        resp = pin(client, text="x" * 200_001)
        assert resp.status_code == 422
        assert not (state / "pins").exists()


# ── S4: corrupt file lists empty and is not touched ──────────────────────────


class TestCorruptFile:
    def test_s4_a_corrupt_file_lists_empty_and_the_read_leaves_it_alone(
        self, client, state
    ):
        path = pins_file(state)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"{not json at all")
        before = path.read_bytes()
        assert listed(client) == []
        assert path.read_bytes() == before

    def test_s4_the_next_write_supersedes_the_corrupt_file(self, client, state):
        path = pins_file(state)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"{not json at all")
        assert pin(client, text="fresh").status_code == 200
        assert json.loads(path.read_text("utf-8"))["pins"][0]["text"] == "fresh"

    def test_s4_a_failed_write_is_a_500_and_leaves_memory_as_it_was(
        self, app, client, state, monkeypatch
    ):
        pin(client, "turn-1", text="kept")
        monkeypatch.setattr(
            pins_store.PinsStore, "_write", lambda self, key, pins: False
        )
        resp = pin(client, "turn-2", text="lost")
        assert resp.status_code == 500
        assert "lost" not in resp.text
        assert [p["item_id"] for p in listed(client)] == ["turn-1"]
        assert pin_events(state)[-1]["detail"]["outcome"] == "error"


# ── S5: permissions ──────────────────────────────────────────────────────────


class TestPermissions:
    def test_s5_dir_is_0700_and_file_0600(self, client, state):
        pin(client)
        assert stat.S_IMODE(os.stat(state / "pins").st_mode) == 0o700
        assert stat.S_IMODE(os.stat(pins_file(state)).st_mode) == 0o600


# ── S6: device gate ──────────────────────────────────────────────────────────


def pair_device(state_dir, label="phone"):
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


class TestGate:
    def make(self, tmp_path, monkeypatch, base_url):
        app = make_app(tmp_path, monkeypatch, allow_any_host=False)
        return TestClient(app, base_url=base_url)

    def test_s6_unpaired_client_is_403_on_every_verb_once_pairing_is_enforced(
        self, tmp_path, monkeypatch, state
    ):
        client = self.make(tmp_path, monkeypatch, LOOPBACK)
        pair_device(state)
        for resp in (
            client.get(f"/pane/{PANE}/pins"),
            pin(client),
            client.delete(f"/pane/{PANE}/pins/abc"),
        ):
            assert resp.status_code == 403
            assert resp.json()["detail"] == "dispositivo no emparejado"
        assert not (state / "pins").exists()
        assert pin_events(state) == []

    def test_s6_remote_write_without_origin_is_403_but_a_read_passes(
        self, tmp_path, monkeypatch, state
    ):
        client = self.make(tmp_path, monkeypatch, TSNET)
        auth = {"Authorization": f"Bearer {pair_device(state)}"}
        assert pin_post(client, auth).status_code == 403
        assert client.delete(f"/pane/{PANE}/pins/abc", headers=auth).status_code == 403
        assert client.get(f"/pane/{PANE}/pins", headers=auth).status_code == 200
        assert not (state / "pins").exists()

    def test_s6_cross_origin_write_is_refused(self, tmp_path, monkeypatch, state):
        client = self.make(tmp_path, monkeypatch, TSNET)
        auth = {
            "Authorization": f"Bearer {pair_device(state)}",
            "Origin": "https://evil.example",
        }
        assert pin_post(client, auth).status_code == 403
        assert not (state / "pins").exists()

    def test_s6_paired_device_with_origin_passes_and_is_attributed(
        self, tmp_path, monkeypatch, state
    ):
        client = self.make(tmp_path, monkeypatch, TSNET)
        auth = {"Authorization": f"Bearer {pair_device(state, 'phone-7')}", "Origin": TSNET}
        created = pin_post(client, auth)
        assert created.status_code == 200
        pid = created.json()["pin"]["id"]
        assert client.delete(f"/pane/{PANE}/pins/{pid}", headers=auth).status_code == 200
        assert [e["device"] for e in pin_events(state)] == ["phone-7", "phone-7"]


def pin_post(client, headers):
    return client.post(
        f"/pane/{PANE}/pins",
        json={"item_id": "turn-1", "kind": "reply", "text": "hello"},
        headers=headers,
    )


# ── S6: audit without content ────────────────────────────────────────────────


class TestAudit:
    MARKER = "PRIVATE-PIN-MARKER-Δ"

    def test_s6_pin_and_unpin_each_leave_one_line_without_the_content(
        self, client, state
    ):
        created = pin(client, "item-xyz", "thinking", self.MARKER + " " + PROVIDER_KEY)
        pid = created.json()["pin"]["id"]
        client.delete(f"/pane/{PANE}/pins/{pid}")

        events = pin_events(state)
        assert [e["action"] for e in events] == ["pin.add", "pin.remove"]
        add, remove = events
        assert add["pane_id"] == PANE and add["session_id"] == SESSION
        assert add["detail"] == {"outcome": "added", "kind": "thinking", "pin_id": pid}
        assert remove["detail"] == {"outcome": "removed", "pin_id": pid}
        raw = (state / "audit.log").read_text("utf-8")
        assert self.MARKER not in raw
        assert PROVIDER_KEY not in raw
        assert "item-xyz" not in raw

    def test_s6_a_repeat_pin_and_an_absent_unpin_say_so(self, client, state):
        pin(client, "turn-1")
        pin(client, "turn-1")
        client.delete(f"/pane/{PANE}/pins/ghost")
        outcomes = [e["detail"]["outcome"] for e in pin_events(state)]
        assert outcomes == ["added", "exists", "absent"]

    def test_s6_reads_are_not_audited(self, client, state):
        listed(client)
        assert pin_events(state) == []

    def test_s6_metadata_survives_content_none_mode(self, tmp_path, monkeypatch, state):
        client = TestClient(
            make_app(tmp_path, monkeypatch, audit_content="none"), base_url=LOOPBACK
        )
        pid = pin(client, kind="notice", text=self.MARKER).json()["pin"]["id"]
        add = pin_events(state)[0]["detail"]
        assert add == {"outcome": "added", "kind": "notice", "pin_id": pid}
        assert self.MARKER not in (state / "audit.log").read_text("utf-8")

    def test_s6_refusals_are_audited_without_the_content(self, client, state):
        for i in range(MAX_PINS):
            pin(client, f"turn-{i}")
        pin(client, "turn-extra", text=self.MARKER)
        last = pin_events(state)[-1]
        assert last["action"] == "pin.add"
        assert last["detail"] == {"outcome": "limit", "kind": "reply"}
        assert self.MARKER not in (state / "audit.log").read_text("utf-8")


# ── characterization: the neighbours keep answering as before ────────────────


class TestNeighbours:
    def test_the_pane_deep_link_still_redirects(self, client):
        resp = client.get(f"/pane/{PANE}", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/?pane_id=")

    def test_pane_reply_still_delivers(self, client):
        resp = client.post("/pane/reply", json={"pane_id": PANE, "text": "hi"})
        assert resp.status_code == 200


# ── S3b: the local pins guard (incomplete PEM + bounded masking work) ────────
#
# Everything below is SYNTHETIC: fence lines wrapped around obviously fake
# filler. The guard is an over-redaction by operator decision, scoped to
# pins; it does not claim to find every secret.

FAKE = "NOT-A-REAL-KEY-LINE"
PH_PEM = "[masked:private-key]"
PH_RUN = "[masked:long-token]"


def fence(kind="PRIVATE KEY", *, end=True, lines=3) -> str:
    out = f"-----BEGIN {kind}-----\n"
    out += "".join(f"{FAKE}-{i}-AAAA\n" for i in range(lines))
    return out + (f"-----END {kind}-----" if end else "")


def everything_the_pin_touched(client, state) -> str:
    """Every byte a pin can reach: its file, the list answer, the audit."""
    disk = pins_file(state).read_text("utf-8") if pins_file(state).exists() else ""
    audit = (state / "audit.log").read_text("utf-8") if (state / "audit.log").exists() else ""
    return disk + client.get(f"/pane/{PANE}/pins").text + audit


class TestIncompletePem:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("see:\n" + fence(end=False), "see:\n" + PH_PEM),
            (fence("OPENSSH PRIVATE KEY", end=False), PH_PEM),
            (fence("RSA PRIVATE KEY", end=False) + "\n(the rest was cut off)", PH_PEM),
            (fence("ENCRYPTED PRIVATE KEY", end=False), PH_PEM),
            (fence("PGP PRIVATE KEY BLOCK", end=False), PH_PEM),
            ("-----BEGIN PRIVATE KEY\n" + FAKE + "-1\n", PH_PEM),
            ("-----BEGIN PRIVATE KEY-----\n" + FAKE + "\n-----END CERTIFICATE-----", PH_PEM),
            ("-----END PRIVATE KEY-----\n" + fence(end=False), "-----END PRIVATE KEY-----\n" + PH_PEM),
        ],
        ids=[
            "prefix-then-open", "openssh", "rsa-with-prose", "encrypted", "pgp-block",
            "no-closing-dashes", "mismatched-end", "end-before-begin",
        ],
    )
    def test_s3b_an_incomplete_fence_is_hidden_to_the_end_and_never_persists(
        self, client, state, raw, expected
    ):
        resp = pin(client, text=raw)
        assert resp.status_code == 200
        pin_body = resp.json()["pin"]
        assert pin_body["text"] == expected
        assert pin_body["anchor"] == expected[:80]
        assert FAKE not in resp.text
        assert FAKE not in everything_the_pin_touched(client, state)

    def test_s3b_a_complete_block_keeps_the_text_around_it(self, client, state):
        raw = "before " + fence() + " after"
        resp = pin(client, text=raw)
        assert resp.json()["pin"]["text"] == "before " + PH_PEM + " after"
        # the same bytes the masker alone answers (the guard adds nothing here)
        assert resp.json()["pin"]["text"] == secrets_mask.mask_text(raw)
        assert FAKE not in everything_the_pin_touched(client, state)

    def test_s3b_complete_blocks_then_an_open_tail(self, client, state):
        raw = fence() + "\nmid\n" + fence("RSA PRIVATE KEY") + "\nmid2\n" + fence(end=False) + "\ntail"
        text = pin(client, text=raw).json()["pin"]["text"]
        assert text == PH_PEM + "\nmid\n" + PH_PEM + "\nmid2\n" + PH_PEM
        assert FAKE not in everything_the_pin_touched(client, state)

    def test_s3b_public_fences_are_untouched(self, client):
        raw = "-----BEGIN CERTIFICATE-----\nAAAA\n-----BEGIN PUBLIC KEY-----\nBBBB"
        assert pin(client, text=raw).json()["pin"]["text"] == raw

    def test_s3b_an_open_fence_straddling_the_cap_is_hidden_before_truncation(
        self, client, state
    ):
        raw = "w" * 19_900 + fence(end=False, lines=40)
        assert len(raw) > MAX_PIN_CHARS
        text = pin(client, text=raw).json()["pin"]["text"]
        assert text == "w" * 19_900 + PH_PEM  # mask first, THEN the cap
        assert FAKE not in everything_the_pin_touched(client, state)

    def test_s3b_a_complete_block_straddling_the_cap_still_masks_whole(
        self, client, state
    ):
        raw = "w" * 19_900 + fence(lines=40) + "tail" * 200
        text = pin(client, text=raw).json()["pin"]["text"]
        assert text == secrets_mask.mask_text(raw)[:MAX_PIN_CHARS]
        assert PH_PEM in text and FAKE not in everything_the_pin_touched(client, state)

    def test_s3b_item_id_and_ts_are_never_rewritten(self, client):
        weird = "-----BEGIN PRIVATE KEY-----" + "t" * 200  # fence-like, near the id cap
        resp = client.post(
            f"/pane/{PANE}/pins",
            json={"item_id": weird, "kind": "reply", "text": "plain", "ts": weird[:60]},
        )
        assert resp.status_code == 200
        assert resp.json()["pin"]["item_id"] == weird
        assert resp.json()["pin"]["ts"] == weird[:60]


class TestGuardFunction:
    """The guard on its own: bounds, delimiters, words, drift against the
    masker whose behaviour it must stay in step with."""

    def guard(self, text):
        return server_module.scrub_pin_text(text)

    @pytest.mark.parametrize("length", [1023, 1024, 1025])
    def test_run_length_boundary_1023_1024_1025(self, length):
        run = "token=" + "A" * (length - 6)
        assert len(run) == length
        out = self.guard(run)
        if length <= server_module.PIN_RUN_MAX:
            assert out == run  # left to the masker
        else:
            assert out == PH_RUN

    @pytest.mark.parametrize("length", [1023, 1024, 1025])
    def test_run_boundary_holds_with_the_word_in_the_middle_and_at_the_end(self, length):
        for build in (
            lambda n: "A" * (n // 2) + "password" + "A" * (n - n // 2 - 8),
            lambda n: "A" * (n - 6) + "secret",
        ):
            run = build(length)
            assert len(run) == length
            out = self.guard(run)
            assert (out == run) if length <= 1024 else (out == PH_RUN)

    def test_a_long_run_without_a_secret_word_is_untouched(self):
        for length in (1025, 5_000, 100_000):
            run = "x" * length
            assert self.guard(run) == run

    def test_only_the_run_is_replaced_not_its_neighbours(self):
        run = "token=" + "A" * 1100
        assert self.guard(f"keep this {run} and this") == f"keep this {PH_RUN} and this"

    @pytest.mark.parametrize("delim", [" ", "\t", "\n", '"', "'", "(", ")", "{", "}", "[", "]", ";", ",", "<", ">", "&", "|"])
    def test_every_masker_delimiter_ends_a_run(self, delim):
        text = "A" * 600 + "token" + delim + "A" * 600
        assert self.guard(text) == text  # two runs under the bound

    @pytest.mark.parametrize("joiner", [".", "-", "_", "/", ":", "=", "\\", "%", "@", "+", "~", "!", "#", "$", "*", "?"])
    def test_every_non_delimiter_keeps_one_run(self, joiner):
        text = "A" * 600 + "token" + joiner + "A" * 600
        assert self.guard(text) == PH_RUN

    def test_delimiter_class_is_the_maskers_value_class(self):
        """Drift guard: the run delimiters are the masker's own unquoted
        value class — if secrets_mask changes it, this fails and the
        guard must be re-derived."""
        assert server_module._PIN_RUN_CLASS + "{6,}" in secrets_mask._VALUE_RE.pattern

    def test_secret_words_cover_every_masker_key_name(self):
        """Drift guard: every key shape the masker treats as secret-bearing
        contains a word the guard looks for."""
        names = set(secrets_mask._SECRET_KEY_SEGMENTS)
        for compound in secrets_mask._SECRET_KEY_COMPOUNDS:
            for sep in ("_", "-", ".", "__", "--"):
                names.add(compound.replace("_", sep))
        for name in sorted(names):
            for variant in (name, name.upper(), name.title()):
                assert server_module._PIN_SECRET_WORD.search("x" + variant + "x"), variant

    def test_a_long_run_matching_the_maskers_own_assignment_shapes_is_replaced(self):
        for key in ("password", "PASSWD", "a.secret", "api-key", "API_KEY", "private_key", "access--key", "client_secret", "apikey"):
            run = key + "=" + "Z" * 1100
            assert self.guard(run) == PH_RUN, key

    def test_benign_text_is_returned_unchanged(self):
        samples = [
            "plain prose with a token of appreciation. " * 50,
            "def f(x):\n    return x + 1\n" * 200,
            json_blob(2_000),
            "https://example.test/a/b?token=abc&x=1 " * 30,
            "A" * 5_000,
            "ünïcödé — ✓ " * 300,
            "",
        ]
        for text in samples:
            assert self.guard(text) == text

    def test_the_guard_is_idempotent_and_leaves_no_open_fence(self):
        rnd = random.Random(132)
        atoms = [
            "password=", "token: ", "a=", "x" * 30, " ", "\n", "eyJ", "sk-",
            "-----BEGIN PRIVATE KEY-----", "-----END PRIVATE KEY-----",
            "-----BEGIN ", "PRIVATE KEY", FAKE, '"', "'", "Authorization: Bearer ",
            "api-key=", "-----END RSA PRIVATE KEY-----",
        ]
        for _ in range(1500):
            text = "".join(rnd.choice(atoms) for _ in range(rnd.randint(1, 300)))
            out = self.guard(text)
            assert self.guard(out) == out
            assert re.search(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY", out) is None
            runs = re.findall(r"[^\s\"'(){}\[\];,<>&|]+", out)
            assert not any(
                len(r) > server_module.PIN_RUN_MAX and server_module._PIN_SECRET_WORD.search(r)
                for r in runs
            )
            # with no END anywhere, the first fence hides everything after it
            if "-----BEGIN PRIVATE KEY-----" in text and "-----END" not in text:
                assert out.endswith(PH_PEM)


def json_blob(n: int) -> str:
    return ",".join('{"id":%d,"token_count":%d,"name":"item-%d"}' % (i, i * 3, i) for i in range(n))


def rep(unit: str, n: int) -> str:
    return (unit * (n // len(unit) + 1))[:n]


# Adversarial shapes MEASURED against the masker (see the task log). They
# are evidence for these shapes only — NOT a general bound.
ADVERSARIAL = {
    "password= repeated": lambda n: rep("password=", n),
    "open fence repeated": lambda n: rep("-----BEGIN PRIVATE KEY-----\n", n),
    "loose fence repeated": lambda n: rep("-----BEGIN PRIVATE KEY ", n),
    "fence header junk": lambda n: "-----BEGIN " + "A " * (n // 2),
    "a= repeated": lambda n: rep("a=", n),
    "a_token= repeated": lambda n: rep("a_token=", n),
    "password=value spaced": lambda n: rep("password=abcdefgh1 ", n),
    "run of 1024 full of password=": lambda n: rep(rep("password=", 1024) + " ", n),
    "run of 1025 full of password=": lambda n: rep(rep("password=", 1025) + " ", n),
    "run of 1023 full of password=": lambda n: rep(rep("password=", 1023) + " ", n),
    "token= then one long run": lambda n: "token=" + "A" * (n - 6),
    "unclosed double quotes": lambda n: rep('password="', n),
    "unclosed single quotes": lambda n: rep("password='", n),
    "alternating quotes": lambda n: rep("password=\"x password='y ", n),
    "password= newline separated": lambda n: rep("password=\n", n),
    "password= x50 per line": lambda n: rep("password=" * 50 + "\n", n),
    "api-key= repeated": lambda n: rep("api-key=", n),
    "authorization spaces": lambda n: rep("authorization:" + " " * 60, n),
    "bearer repeated": lambda n: rep("Authorization: Bearer ", n),
    "eyJ repeated": lambda n: rep("eyJ", n),
    "sk- repeated": lambda n: rep("sk-", n),
    "url credentials": lambda n: rep("http://u:p@h ", n),
    "minified json": lambda n: rep('{"token":"abcdefghij","password":"hunter2hunter2","n":1},', n),
    "x only": lambda n: "x" * n,
    "key of 60 chars": lambda n: rep("k" * 60 + "_password=", n),
    "open then closed fences": lambda n: rep(fence() + "\n" + fence(end=False) + "\n", n),
    "end fences only": lambda n: rep("-----END PRIVATE KEY-----", n),
}

#: Generous: the slowest shape measured ~0.3 s after the guard; the
#: unguarded masker needed 16 s. A margin this wide only fails on a real
#: regression of the bound, not on a loaded CI box.
WORK_BUDGET_S = 3.0


class TestBoundedWork:
    @pytest.mark.parametrize("scale", [100_000, 200_000])
    @pytest.mark.parametrize("name", sorted(ADVERSARIAL))
    def test_guard_then_masker_stays_within_budget(self, name, scale):
        text = ADVERSARIAL[name](scale)
        start = time.perf_counter()
        guarded = server_module.scrub_pin_text(text)
        guard_s = time.perf_counter() - start
        secrets_mask.mask_text(guarded)
        total_s = time.perf_counter() - start
        assert guard_s < 1.0, f"guard alone: {guard_s:.2f}s"
        assert total_s < WORK_BUDGET_S, f"{name}@{scale}: {total_s:.2f}s"

    @pytest.mark.parametrize("name", ["password= repeated", "open fence repeated", "run of 1024 full of password="])
    def test_route_answers_adversarial_200k_inside_the_budget(self, client, name):
        start = time.perf_counter()
        resp = pin(client, text=ADVERSARIAL[name](200_000))
        assert resp.status_code == 200
        assert time.perf_counter() - start < WORK_BUDGET_S

    def test_another_session_is_not_held_behind_an_adversarial_pin(
        self, tmp_path, monkeypatch
    ):
        app = make_app(tmp_path, monkeypatch, panes={"w1:p1": "ses_slow", "w2:p1": "ses_other"})
        c_slow = TestClient(app, base_url=LOOPBACK)
        c_other = TestClient(app, base_url=LOOPBACK)
        pin(c_other, "o1", text="other", pane="w2:p1")
        worst = {"s": 0.0}

        def slow():
            pin(c_slow, "x", text=ADVERSARIAL["password= repeated"](200_000), pane="w1:p1")

        thread = threading.Thread(target=slow)
        thread.start()
        while thread.is_alive():
            t0 = time.perf_counter()
            assert c_other.get("/pane/w2:p1/pins").status_code == 200
            worst["s"] = max(worst["s"], time.perf_counter() - t0)
        thread.join()
        assert worst["s"] < WORK_BUDGET_S

    def test_the_request_cap_and_the_20k_truncation_are_unchanged(self, client):
        assert pin(client, text="x" * 200_001).status_code == 422
        resp = pin(client, text="x" * 150_000)
        assert resp.status_code == 200
        assert len(resp.json()["pin"]["text"]) == MAX_PIN_CHARS


# ── S3c: the masking switch (HERDR_BRAIN_SECRET_MASKING) ─────────────────────


@pytest.fixture(params=["on", "off"])
def masking(request, monkeypatch):
    if request.param == "off":
        monkeypatch.setenv(secrets_mask.ENV_VAR, "off")
    else:
        monkeypatch.delenv(secrets_mask.ENV_VAR, raising=False)
    assert secrets_mask.masking_enabled() is (request.param == "on")
    return request.param


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setenv(secrets_mask.ENV_VAR, "off")
    assert secrets_mask.masking_enabled() is False


def core_add(tmp_path, text, kind="reply"):
    """What the 46a store alone keeps for ``text`` (no route, no guard)."""
    store = pins_store.PinsStore(tmp_path / "core-pins")
    return store.add_pin("core-session", "core-item", kind, text)["text"]


class TestMaskingSwitch:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("see:\n" + fence(end=False), "see:\n" + PH_PEM),
            (fence("OPENSSH PRIVATE KEY", end=False) + "\nprose after", PH_PEM),
            ("-----BEGIN PRIVATE KEY\n" + FAKE, PH_PEM),
            ("-----BEGIN PRIVATE KEY-----\n" + FAKE + "\n-----END CERTIFICATE-----", PH_PEM),
        ],
        ids=["open", "openssh-prose", "no-dashes", "mismatched-end"],
    )
    def test_s3c_an_incomplete_fence_is_hidden_with_masking_on_or_off(
        self, client, state, masking, raw, expected
    ):
        resp = pin(client, text=raw)
        assert resp.json()["pin"]["text"] == expected
        assert FAKE not in resp.text
        assert FAKE not in everything_the_pin_touched(client, state)

    def test_s3c_a_long_secret_run_is_replaced_only_while_masking_is_on(
        self, client, masking
    ):
        run = "token=" + "Z" * 1100
        stored = pin(client, text=run).json()["pin"]["text"]
        if masking == "on":
            assert stored == PH_RUN
        else:
            assert stored == run  # untouched: the masker is off, so is the run rule

    def test_s3c_with_masking_off_the_text_is_what_the_46a_core_keeps(
        self, tmp_path, monkeypatch, off
    ):
        client = TestClient(make_app(tmp_path, monkeypatch), base_url=LOOPBACK)
        samples = {
            "provider key": "key " + PROVIDER_KEY + " tail",
            "assignment": "password=SYNTHETICvalue99 and more",
            "long secret run": "token=" + "Z" * 1100,
            "huge secret run": rep("password=", 150_000),
            "benign": "plain prose, nothing to hide",
            "complete block": "a " + fence() + " b",
            "past the cap": "q" * (MAX_PIN_CHARS + 500),
        }
        for i, (name, raw) in enumerate(samples.items()):
            routed = pin(client, f"item-{i}", text=raw).json()["pin"]["text"]
            assert routed == core_add(tmp_path / name.replace(" ", "-"), raw), name

    def test_s3c_with_masking_off_the_route_differs_from_the_core_only_on_incomplete_fences(
        self, tmp_path, monkeypatch, off
    ):
        client = TestClient(make_app(tmp_path, monkeypatch), base_url=LOOPBACK)
        raw = "keep " + fence(end=False)
        core = core_add(tmp_path, raw)
        routed = pin(client, text=raw).json()["pin"]["text"]
        assert FAKE in core and FAKE not in routed  # the floor is the ONLY difference
        assert routed == "keep " + PH_PEM

    def test_s3c_a_complete_block_then_an_open_tail_with_masking_off(self, client, off):
        raw = "a " + fence() + " mid " + fence(end=False) + " tail"
        stored = pin(client, text=raw).json()["pin"]["text"]
        # the complete block is the masker's business (raw while off)...
        assert stored.startswith("a " + fence() + " mid ")
        # ...the open one is hidden to the end
        assert stored.endswith(PH_PEM) and stored.count(FAKE) == 3  # only the complete block's lines

    def test_s3c_the_switch_is_read_at_call_time(self, client, monkeypatch):
        run = "token=" + "Z" * 1100
        monkeypatch.setenv(secrets_mask.ENV_VAR, "off")
        assert pin(client, "a", text=run).json()["pin"]["text"] == run
        monkeypatch.delenv(secrets_mask.ENV_VAR)
        assert pin(client, "b", text=run).json()["pin"]["text"] == PH_RUN

    def test_s3c_guard_function_follows_the_same_rules(self, monkeypatch):
        run = "password=" + "Z" * 1100
        open_fence = "x " + fence(end=False)
        monkeypatch.delenv(secrets_mask.ENV_VAR, raising=False)
        assert server_module.scrub_pin_text(run) == PH_RUN
        assert server_module.scrub_pin_text(open_fence) == "x " + PH_PEM
        monkeypatch.setenv(secrets_mask.ENV_VAR, "off")
        assert server_module.scrub_pin_text(run) == run
        assert server_module.scrub_pin_text(open_fence) == "x " + PH_PEM

    @pytest.mark.parametrize("name", ["password= repeated", "open fence repeated", "fence header junk"])
    def test_s3c_adversarial_200k_with_masking_off_stays_fast(self, client, off, name):
        text = ADVERSARIAL[name](199_000)  # under the 200k request cap for every shape
        start = time.perf_counter()
        resp = pin(client, text=text)
        assert resp.status_code == 200
        assert time.perf_counter() - start < WORK_BUDGET_S
        assert FAKE not in resp.text


# ── S6b: no unresolved pane id in the audit trail ────────────────────────────


class TestUnresolvedPaneAudit:
    SENTINEL = "SYNTHETICPANESENTINEL"
    BAD_PANE = "sk-proj-" + SENTINEL + "0123456789ab"

    def test_s6b_an_unknown_pane_never_reaches_the_audit_log(self, client, state):
        assert pin(client, pane=self.BAD_PANE).status_code == 404
        assert client.get(f"/pane/{self.BAD_PANE}/pins").status_code == 404
        assert client.delete(f"/pane/{self.BAD_PANE}/pins/abc").status_code == 404
        events = pin_events(state)
        # the refusals ARE audited — as events with no pane
        assert [(e["action"], e["detail"]["outcome"]) for e in events] == [
            ("pin.add", "unknown_pane"),
            ("pin.remove", "unknown_pane"),
        ]
        assert all("pane_id" not in e and "session_id" not in e for e in events)
        assert self.SENTINEL not in (state / "audit.log").read_text("utf-8")

    def test_s6b_a_remote_crew_pane_is_not_audited_by_id_either(
        self, tmp_path, monkeypatch, state
    ):
        client = TestClient(
            make_app(tmp_path, monkeypatch, crew=RemotePeerGateway()), base_url=LOOPBACK
        )
        assert pin(client, pane="other:p1").status_code == 422
        event = pin_events(state)[0]
        assert event["detail"]["outcome"] == "remote_pane" and "pane_id" not in event

    def test_s6b_a_resolved_pane_keeps_pane_id_and_session(self, client, state):
        pid = pin(client).json()["pin"]["id"]
        client.delete(f"/pane/{PANE}/pins/{pid}")
        for event in pin_events(state):
            assert event["pane_id"] == PANE and event["session_id"] == SESSION

    def test_s6b_a_resolved_pane_without_a_session_keeps_pane_id_only(
        self, tmp_path, monkeypatch, state
    ):
        client = TestClient(make_app(tmp_path, monkeypatch, panes={PANE: None}), base_url=LOOPBACK)
        assert pin(client).status_code == 409
        event = pin_events(state)[0]
        assert event["detail"]["outcome"] == "no_session"
        assert event["pane_id"] == PANE and "session_id" not in event

    def test_s6b_a_limit_refusal_on_a_resolved_pane_keeps_both(self, client, state):
        for i in range(MAX_PINS):
            pin(client, f"turn-{i}")
        pin(client, "turn-extra")
        event = pin_events(state)[-1]
        assert event["detail"]["outcome"] == "limit"
        assert event["pane_id"] == PANE and event["session_id"] == SESSION


# ── item_id / ts contract (documented, not altered) ──────────────────────────


class TestItemIdAndTsAreVerbatim:
    def test_item_id_and_ts_are_kept_as_the_store_contract_says_the_text_is_masked(
        self, client, state
    ):
        """46a contract: ``item_id`` / ``ts`` are stored as given (the reader's
        turn id and an ISO time); only the pin ``text`` is masked."""
        item = "turn-" + PROVIDER_KEY
        resp = client.post(
            f"/pane/{PANE}/pins",
            json={"item_id": item, "kind": "reply", "text": "key " + PROVIDER_KEY, "ts": "2026-12-20T10:00:00Z"},
        )
        body = resp.json()["pin"]
        assert body["item_id"] == item and body["ts"] == "2026-12-20T10:00:00Z"
        assert PROVIDER_KEY not in body["text"] and "sk-proj-…[masked]" in body["text"]
        assert PROVIDER_KEY not in (state / "audit.log").read_text("utf-8")  # never audited
