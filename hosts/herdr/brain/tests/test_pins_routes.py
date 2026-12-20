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
- S6: POST/DELETE ride the write gate (Origin + device), GET the gated
  read, and every mutation leaves one audit line WITHOUT the pin content.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import pairing
from herdr_brain import pins_store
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
