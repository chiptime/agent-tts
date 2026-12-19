"""Persistent pins store (P132-46a): pure, fail-closed, per-session
JSON storage mirroring Collie `bridge/pins/store.ts` — add/list/delete
with traversal-safe session keys, the 100-pin hard cap as a typed
refusal (never a silent drop), mask-BEFORE-truncate persistence, atomic
0600/0700 writes that tolerate corrupt files without touching them, and
the 180-day stale sweep.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from herdr_brain import pins_store
from herdr_brain.pins_store import (
    ANCHOR_CHARS,
    MAX_PIN_CHARS,
    MAX_PINS,
    SWEEP_DAYS,
    VALID_PIN_KINDS,
    PinStoreKeyError,
    PinStoreLimitError,
    PinStoreValueError,
    PinStoreWriteError,
    PinsStore,
)

# ── fixtures ─────────────────────────────────────────────────────────────────


class FrozenClock:
    """Deterministic clock: each call advances one second."""

    def __init__(self, start: float = 1_700_000_000.0):
        self.now = start

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def make_store(tmp_path: Path, **kwargs) -> PinsStore:
    kwargs.setdefault("now", FrozenClock())
    kwargs.setdefault("mint", iter(f"pin{i:03d}" for i in range(10_000)).__next__)
    return PinsStore(tmp_path / "pins", **kwargs)


@pytest.fixture(autouse=True)
def masking_on(monkeypatch):
    """Deterministic masking: the switch carries an explicit on value."""
    monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "1")


def raw_file(pins_dir: Path, session_key: str) -> Path:
    return pins_dir / f"{session_key}.json"


def on_disk_text(pins_dir: Path, session_key: str) -> str:
    payload = json.loads(raw_file(pins_dir, session_key).read_text(encoding="utf-8"))
    return payload["pins"][0]["text"]


PROVIDER_KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2"  # 24 chars after prefix
PEM = (
    "-----BEGIN PRIVATE KEY-----\n"
    + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VfG8xK9m\n" * 4
    + "-----END PRIVATE KEY-----"
)


# ── constants (brief verbatim) ───────────────────────────────────────────────


def test_constants_match_the_brief():
    assert MAX_PINS == 100
    assert MAX_PIN_CHARS == 20_000
    assert ANCHOR_CHARS == 80
    assert SWEEP_DAYS == 180
    assert VALID_PIN_KINDS == ("user", "reply", "thinking", "notice", "tool")


# ── S1: add / list (newest first) / delete, traversal-safe keys ─────────────


def test_add_list_delete_roundtrip(tmp_path):
    store = make_store(tmp_path)
    first = store.add_pin("sess-01", "turn-1", "user", "the IP is 10.0.0.9", ts="2026-12-19T10:00:00Z")
    second = store.add_pin("sess-01", "turn-2", "reply", "done")
    third = store.add_pin("sess-01", "turn-3", "tool", "npm test")

    # Newest first, regardless of pinned_at ordering quirks.
    listed = store.list_pins("sess-01")
    assert [p["item_id"] for p in listed] == ["turn-3", "turn-2", "turn-1"]
    # Full shape, mirroring the store format ({v:1, pins:[...]}).
    assert set(first) == {"id", "item_id", "kind", "text", "ts", "pinned_at", "anchor"}
    assert first["id"] == "pin000"
    assert first["ts"] == "2026-12-19T10:00:00Z"
    assert isinstance(first["pinned_at"], float)
    assert first["anchor"] == "the IP is 10.0.0.9"

    assert store.delete_pin("sess-01", second["id"]) is True
    assert [p["item_id"] for p in store.list_pins("sess-01")] == ["turn-3", "turn-1"]
    # Idempotent: removing an absent pin is False, not an error.
    assert store.delete_pin("sess-01", second["id"]) is False

    # Last pin gone → the session's file goes with it (Collie lifecycle).
    store.delete_pin("sess-01", third["id"])
    store.delete_pin("sess-01", first["id"])
    assert not raw_file(tmp_path / "pins", "sess-01").exists()


def test_safe_session_key_maps_inside_the_pins_dir(tmp_path):
    store = make_store(tmp_path)
    store.add_pin("sess-01_a.b", "t1", "user", "hello")
    assert raw_file(tmp_path / "pins", "sess-01_a.b").exists()


@pytest.mark.parametrize(
    "bad_key",
    [
        "../../etc/passwd",
        "..",
        "../escape",
        "/etc/passwd",
        "a/b",
        "",
        ".hidden",
        "has space",
        "a" * 201,  # > 160 chars
        123,
        None,
    ],
)
def test_traversal_and_malformed_session_keys_are_refused(tmp_path, bad_key):
    store = make_store(tmp_path)
    with pytest.raises(PinStoreKeyError):
        store.add_pin(bad_key, "t1", "user", "hello")
    with pytest.raises(PinStoreKeyError):
        store.list_pins(bad_key)
    with pytest.raises(PinStoreKeyError):
        store.delete_pin(bad_key, "pin000")
    # Nothing was written anywhere: the pins dir stays empty.
    pins_dir = tmp_path / "pins"
    assert not pins_dir.exists() or list(pins_dir.iterdir()) == []


def test_sessions_are_isolated(tmp_path):
    store = make_store(tmp_path)
    store.add_pin("alpha", "t1", "user", "alpha pin")
    store.add_pin("beta", "t1", "user", "beta pin")
    assert [p["text"] for p in store.list_pins("alpha")] == ["alpha pin"]
    assert [p["text"] for p in store.list_pins("beta")] == ["beta pin"]


def test_duplicate_item_id_returns_existing_pin_without_a_new_row(tmp_path):
    store = make_store(tmp_path)
    pin = store.add_pin("sess-01", "turn-1", "user", "original text")
    again = store.add_pin("sess-01", "turn-1", "reply", "different text")
    assert again["id"] == pin["id"]
    assert again["text"] == "original text"  # draft ignored, Collie parity
    assert len(store.list_pins("sess-01")) == 1


def test_invalid_kind_is_refused(tmp_path):
    store = make_store(tmp_path)
    with pytest.raises(PinStoreValueError):
        store.add_pin("sess-01", "t1", "screenshot", "hello")
    assert store.list_pins("sess-01") == []


def test_empty_item_id_is_refused(tmp_path):
    store = make_store(tmp_path)
    with pytest.raises(PinStoreValueError):
        store.add_pin("sess-01", "", "user", "hello")


def test_list_pins_of_unknown_session_is_empty(tmp_path):
    store = make_store(tmp_path)
    assert store.list_pins("never-seen") == []


# ── S2: the 101st pin is a typed refusal, never a silent drop ────────────────


def test_101st_pin_raises_and_existing_pins_survive(tmp_path):
    store = make_store(tmp_path)
    for i in range(MAX_PINS):
        store.add_pin("sess-01", f"turn-{i}", "user", f"text {i}")
    listed = store.list_pins("sess-01")
    with pytest.raises(PinStoreLimitError):
        store.add_pin("sess-01", "turn-101", "user", "one too many")
    after = store.list_pins("sess-01")
    assert len(after) == MAX_PINS
    assert [p["id"] for p in after] == [p["id"] for p in listed]
    assert not any(p["item_id"] == "turn-101" for p in after)


def test_duplicate_add_at_cap_still_answers_the_existing_pin(tmp_path):
    store = make_store(tmp_path)
    for i in range(MAX_PINS):
        store.add_pin("sess-01", f"turn-{i}", "user", f"text {i}")
    pin = store.add_pin("sess-01", "turn-0", "user", "re-pin")
    assert pin["item_id"] == "turn-0"
    assert len(store.list_pins("sess-01")) == MAX_PINS


# ── S3: mask_text BEFORE truncation; zero raw secrets on disk ───────────────


def test_long_text_is_truncated_to_the_cap(tmp_path):
    store = make_store(tmp_path)
    store.add_pin("sess-01", "t1", "user", "x" * (MAX_PIN_CHARS + 5_000))
    stored = on_disk_text(tmp_path / "pins", "sess-01")
    assert len(stored) == MAX_PIN_CHARS


def test_provider_key_early_is_masked_before_truncation(tmp_path):
    store = make_store(tmp_path)
    # A space ends the key match (key charset is [A-Za-z0-9_-]).
    text = "pad-" + PROVIDER_KEY + " " + "y" * (MAX_PIN_CHARS + 2_000)
    store.add_pin("sess-01", "t1", "user", text)
    disk = raw_file(tmp_path / "pins", "sess-01").read_text(encoding="utf-8")
    assert PROVIDER_KEY not in disk
    assert "sk-proj-…[masked]" in disk
    assert len(on_disk_text(tmp_path / "pins", "sess-01")) == MAX_PIN_CHARS


def test_multiline_pem_early_is_masked_on_disk(tmp_path):
    store = make_store(tmp_path)
    text = "prefix " + PEM + " " + "z" * 500
    store.add_pin("sess-01", "t1", "user", text)
    disk = raw_file(tmp_path / "pins", "sess-01").read_text(encoding="utf-8")
    assert "-----BEGIN" not in disk
    assert "MIIEvQ" not in disk
    assert "[masked:private-key]" in disk


def test_pem_straddling_the_cap_never_touches_disk_raw(tmp_path):
    """BEGIN at 19,900, END beyond 20,000: mask-first means the stored
    text holds the placeholder, not a half-PEM and no raw base64."""
    store = make_store(tmp_path)
    text = "w" * 19_900 + PEM + "tail" * 200
    assert len(text) > MAX_PIN_CHARS
    store.add_pin("sess-01", "t1", "user", text)
    disk = raw_file(tmp_path / "pins", "sess-01").read_text(encoding="utf-8")
    assert "-----BEGIN" not in disk
    assert "-----END" not in disk
    assert "MIIEvQ" not in disk
    assert "[masked:private-key]" in disk


def test_anchor_is_first_80_chars_of_masked_truncated_text(tmp_path):
    store = make_store(tmp_path)
    store.add_pin("sess-01", "t1", "user", PROVIDER_KEY + " " + "q" * 500)
    pin = store.list_pins("sess-01")[0]
    assert pin["anchor"] == pin["text"][:ANCHOR_CHARS]
    assert PROVIDER_KEY not in pin["anchor"]
    assert "sk-proj-…[masked]" in pin["anchor"]


def test_short_text_is_kept_verbatim_after_masking(tmp_path):
    store = make_store(tmp_path)
    store.add_pin("sess-01", "t1", "user", "no secrets here")
    assert on_disk_text(tmp_path / "pins", "sess-01") == "no secrets here"


def test_masking_off_leaves_text_as_is_documented_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "off")
    store = make_store(tmp_path)
    store.add_pin("sess-01", "t1", "user", "key " + PROVIDER_KEY)
    stored = on_disk_text(tmp_path / "pins", "sess-01")
    assert stored.startswith("key " + PROVIDER_KEY)


# ── S4: corrupt file reads as [] untouched; atomic 0600/0700 writes ─────────


def test_corrupt_json_reads_as_empty_and_stays_untouched(tmp_path):
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir()
    corrupt = raw_file(pins_dir, "sess-01")
    corrupt.write_bytes(b"{not json at all")
    before = corrupt.read_bytes()

    store = make_store(tmp_path)
    assert store.list_pins("sess-01") == []
    assert corrupt.read_bytes() == before  # read never touched the file

    # The corrupt file stays as it is until the next write replaces it.
    store.add_pin("sess-01", "t1", "user", "after corruption")
    payload = json.loads(corrupt.read_text(encoding="utf-8"))
    assert payload["v"] == 1
    assert [p["text"] for p in payload["pins"]] == ["after corruption"]


def test_wrong_version_reads_as_empty_and_stays_untouched(tmp_path):
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir()
    path = raw_file(pins_dir, "sess-01")
    path.write_text(json.dumps({"v": 2, "pins": []}), encoding="utf-8")
    before = path.read_bytes()

    store = make_store(tmp_path)
    assert store.list_pins("sess-01") == []
    assert path.read_bytes() == before


def test_unreadable_rows_are_dropped_anchor_backfilled(tmp_path):
    """Row validation mirrors the oracle pinOf(): id/item_id/kind/text/
    pinned_at are required, bad kinds drop, missing anchor backfills."""
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir()
    good = {
        "id": "pin001",
        "item_id": "turn-ok",
        "kind": "user",
        "text": "k" * 200,
        "pinned_at": 1_700_000_000.0,
    }
    payload = {
        "v": 1,
        "pins": [
            good,
            {"item_id": "turn-x", "kind": "user", "text": "no id", "pinned_at": 1.0},
            {"id": "pin002", "item_id": "turn-y", "kind": "nope", "text": "bad kind", "pinned_at": 1.0},
            {"id": "pin003", "item_id": "turn-z", "kind": "user", "text": "no pinned_at"},
        ],
    }
    raw_file(pins_dir, "sess-01").write_text(json.dumps(payload), encoding="utf-8")

    store = make_store(tmp_path)
    pins = store.list_pins("sess-01")
    assert [p["item_id"] for p in pins] == ["turn-ok"]
    assert pins[0]["anchor"] == "k" * 80  # backfilled from text


def test_write_uses_0600_file_0700_dir_and_no_tmp_leftover(tmp_path):
    store = make_store(tmp_path)
    store.add_pin("sess-01", "t1", "user", "hello")
    pins_dir = tmp_path / "pins"
    file_path = raw_file(pins_dir, "sess-01")
    assert stat.S_IMODE(file_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(pins_dir.stat().st_mode) == 0o700
    assert list(pins_dir.glob("*.tmp")) == []


def test_dir_mode_is_repaired_when_it_pre_existed(tmp_path):
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir(mode=0o755)
    store = make_store(tmp_path)
    store.add_pin("sess-01", "t1", "user", "hello")
    assert stat.S_IMODE(pins_dir.stat().st_mode) == 0o700


def test_write_failure_raises_and_memory_stays_as_it_was(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    pin = store.add_pin("sess-01", "t1", "user", "survives")

    real_replace = os.replace

    def broken_replace(*args, **kwargs):
        raise OSError("disk on fire")

    monkeypatch.setattr(pins_store.os, "replace", broken_replace)
    with pytest.raises(PinStoreWriteError):
        store.add_pin("sess-01", "t2", "user", "never persisted")
    monkeypatch.setattr(pins_store.os, "replace", real_replace)

    listed = store.list_pins("sess-01")
    assert [p["id"] for p in listed] == [pin["id"]]
    payload = json.loads(raw_file(tmp_path / "pins", "sess-01").read_text(encoding="utf-8"))
    assert len(payload["pins"]) == 1


# ── S5: sweep_stale removes > 180 days, keeps fresh ─────────────────────────


def test_sweep_stale_removes_old_json_and_tmp_keeps_fresh(tmp_path):
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir()
    fixed_now = 1_800_000_000.0
    stale_age = (SWEEP_DAYS + 1) * 86_400
    for name in ("stale.json", "stale.json.tmp"):
        path = pins_dir / name
        path.write_bytes(b"{}")
        os.utime(path, (fixed_now - stale_age, fixed_now - stale_age))
    fresh = pins_dir / "fresh.json"
    fresh.write_bytes(b"{}")

    store = make_store(tmp_path, now=lambda: fixed_now)
    removed = store.sweep_stale()
    assert removed == 2
    assert not (pins_dir / "stale.json").exists()
    assert not (pins_dir / "stale.json.tmp").exists()
    assert fresh.exists()


def test_sweep_boundary_exactly_180_days_is_kept(tmp_path):
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir()
    fixed_now = 1_800_000_000.0
    cutoff = fixed_now - SWEEP_DAYS * 86_400
    at_cutoff = pins_dir / "at-cutoff.json"
    at_cutoff.write_bytes(b"{}")
    os.utime(at_cutoff, (cutoff, cutoff))  # mtime == cutoff → kept
    older = pins_dir / "older.json"
    older.write_bytes(b"{}")
    os.utime(older, (cutoff - 1, cutoff - 1))  # strictly older → gone

    store = make_store(tmp_path, now=lambda: fixed_now)
    assert store.sweep_stale() == 1
    assert at_cutoff.exists()
    assert not older.exists()


def test_sweep_with_explicit_now_argument(tmp_path):
    pins_dir = tmp_path / "pins"
    pins_dir.mkdir()
    path = pins_dir / "old.json"
    path.write_bytes(b"{}")
    os.utime(path, (1_000_000_000.0, 1_000_000_000.0))
    store = make_store(tmp_path)
    assert store.sweep_stale(now=1_000_000_000.0 + SWEEP_DAYS * 86_400 + 60) == 1


def test_sweep_on_missing_dir_is_zero(tmp_path):
    store = make_store(tmp_path)
    assert store.sweep_stale() == 0


# ── module-level convenience functions bound to the state dir ───────────────


def test_module_functions_use_herdr_brain_state_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("HERDR_BRAIN_STATE_DIR", str(tmp_path / "state"))
    pin = pins_store.add_pin("sess-01", "t1", "user", "module level")
    assert pins_store.list_pins("sess-01")[0]["id"] == pin["id"]
    stored = tmp_path / "state" / "pins" / "sess-01.json"
    assert stored.exists()
    assert pins_store.delete_pin("sess-01", pin["id"]) is True
    assert not stored.exists()
