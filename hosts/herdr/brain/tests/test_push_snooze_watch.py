"""P132-60a: ``SnoozeStore`` and ``CacheWatchStore`` — persistent push stores.

The two fail-closed stores behind the upcoming snooze/DND and per-pane
cache-watch gates (lane C: pure ``webpush/`` modules, no HTTP wiring).
Contracts under test (brief S1-S5):

- S1: snooze mutes, persists across a fresh reload (0600 atomic), and
  auto-expires; ``None``/past deadline resumes immediately.
- S2: ``should_notify`` enforces ``global_enabled OR is_watched``.
- S3: labels are masked before persisting, the list is bounded by
  ``MAX_WATCHED``, and ``prune_stale`` drops panes unseen past TTL.
- S4: corrupt JSON fails safe (unmuted / empty) without crashing; valid
  files are 0600 inside a 0700 dir.
- S5: covered by the suite runs, not a single assertion here.
"""

from __future__ import annotations

import json
import stat

import pytest

from herdr_brain.secrets_mask import ENV_VAR, mask_text
from herdr_brain.webpush.cache_watch import (
    CACHE_WATCH_FILENAME,
    DEFAULT_MAX_AGE_S,
    MAX_WATCHED,
    CacheWatchStore,
)
from herdr_brain.webpush.snooze import SNOOZE_FILENAME, SnoozeStore

# Synthetic credential (never real), long enough to clear every detector.
SECRET = "sk-ant-api03-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"

THIRTY_MIN_MS = 30 * 60 * 1000


class FixedClock:
    """Deterministic epoch-ms clock the test advances by hand."""

    def __init__(self, now_ms: int = 1_000_000):
        self.now_ms = now_ms

    def __call__(self) -> int:
        return self.now_ms


# ── S1: SnoozeStore ──────────────────────────────────────────────────────────


class TestSnoozeStore:
    def test_set_until_mutes_and_reports_deadline(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        until = clock.now_ms + THIRTY_MIN_MS
        assert store.set_until(until) == until
        assert store.is_muted() is True
        assert store.muted_until_ms() == until

    def test_persists_across_fresh_reload(self, tmp_path):
        clock = FixedClock()
        first = SnoozeStore(tmp_path, clock=clock)
        first.load()
        until = clock.now_ms + THIRTY_MIN_MS
        first.set_until(until)

        fresh = SnoozeStore(tmp_path, clock=clock)
        fresh.load()
        assert fresh.is_muted() is True
        assert fresh.muted_until_ms() == until

    def test_file_is_0600_inside_0700_dir(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        store.set_until(clock.now_ms + THIRTY_MIN_MS)
        path = tmp_path / SNOOZE_FILENAME
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700

    def test_atomic_write_leaves_no_tmp(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        store.set_until(clock.now_ms + THIRTY_MIN_MS)
        assert not (tmp_path / (SNOOZE_FILENAME + ".tmp")).exists()

    def test_auto_expires_once_clock_passes_until(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        until = clock.now_ms + THIRTY_MIN_MS
        store.set_until(until)

        clock.now_ms = until - 1
        assert store.is_muted() is True
        clock.now_ms = until
        assert store.is_muted() is False
        assert store.muted_until_ms() is None

    def test_none_clears_immediately(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        store.set_until(clock.now_ms + THIRTY_MIN_MS)
        assert store.set_until(None) is None
        assert store.is_muted() is False
        # And the cleared state is what is on disk.
        fresh = SnoozeStore(tmp_path, clock=clock)
        fresh.load()
        assert fresh.is_muted() is False

    def test_past_timestamp_resumes_immediately(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        assert store.set_until(clock.now_ms - 1) is None
        assert store.is_muted() is False

    def test_load_without_file_is_unmuted_and_creates_nothing(self, tmp_path):
        store = SnoozeStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.is_muted() is False
        assert store.muted_until_ms() is None
        assert not (tmp_path / SNOOZE_FILENAME).exists()

    def test_muted_until_ms_accepts_explicit_now(self, tmp_path):
        clock = FixedClock()
        store = SnoozeStore(tmp_path, clock=clock)
        store.load()
        until = clock.now_ms + THIRTY_MIN_MS
        store.set_until(until)
        # A past ``now`` still reports the deadline; a future one expires
        # it in memory (so the future probe must come last).
        assert store.muted_until_ms(now_ms=until - 1) == until
        assert store.muted_until_ms(now_ms=until + 1) is None

    def test_corrupt_json_fails_safe_to_unmuted(self, tmp_path):
        path = tmp_path / SNOOZE_FILENAME
        tmp_path.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json at all", encoding="utf-8")
        store = SnoozeStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.is_muted() is False
        # The store recovers: a later set writes a valid file again.
        store.set_until(2_000_000)
        assert json.loads(path.read_text())["muted_until_ms"] == 2_000_000

    @pytest.mark.parametrize(
        "raw",
        [
            "[]",
            '{"muted_until_ms": "soon"}',
            '{"muted_until_ms": true}',
            '{"unrelated": 1}',
        ],
    )
    def test_wrong_shape_json_fails_safe_to_unmuted(self, tmp_path, raw):
        path = tmp_path / SNOOZE_FILENAME
        tmp_path.mkdir(parents=True, exist_ok=True)
        path.write_text(raw, encoding="utf-8")
        store = SnoozeStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.is_muted() is False


# ── S2: should_notify gate ───────────────────────────────────────────────────


class TestShouldNotifyGate:
    def test_empty_list_and_global_false_is_silent(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.should_notify("pane-a", global_enabled=False) is False

    def test_watched_pane_notifies_even_with_global_false(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        store.set_watched("pane-a", True, label="A")
        assert store.should_notify("pane-a", global_enabled=False) is True

    def test_removed_pane_goes_silent_again(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        store.set_watched("pane-a", True, label="A")
        assert store.set_watched("pane-a", False) is False
        assert store.should_notify("pane-a", global_enabled=False) is False

    def test_global_true_notifies_unwatched_panes(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.should_notify("pane-b", global_enabled=True) is True

    def test_gate_persists_across_reload(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        store.set_watched("pane-a", True, label="A")
        fresh = CacheWatchStore(tmp_path, clock=FixedClock())
        fresh.load()
        assert fresh.is_watched("pane-a") is True
        assert fresh.should_notify("pane-a", global_enabled=False) is True


class TestSetWatched:
    def test_returns_watch_state_after_call(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.set_watched("pane-a", True) is True
        assert store.set_watched("pane-a", False) is False

    def test_re_set_updates_label_and_last_seen_without_duplicates(self, tmp_path):
        clock = FixedClock()
        store = CacheWatchStore(tmp_path, clock=clock)
        store.load()
        store.set_watched("pane-a", True, label="old")
        clock.now_ms += 5_000
        store.set_watched("pane-a", True, label="new")
        rows = store.list_watched()
        assert len(rows) == 1
        assert rows[0]["label"] == "new"
        assert rows[0]["last_seen_ms"] == clock.now_ms

    def test_empty_pane_id_is_rejected(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        with pytest.raises(ValueError):
            store.set_watched("", True)

    def test_list_watched_returns_copies(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        store.set_watched("pane-a", True, label="A")
        rows = store.list_watched()
        rows[0]["label"] = "mutated"
        assert store.list_watched()[0]["label"] == "A"

    def test_file_is_0600_inside_0700_dir(self, tmp_path):
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        store.set_watched("pane-a", True)
        path = tmp_path / CACHE_WATCH_FILENAME
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700


# ── S3: masking, bound, prune ────────────────────────────────────────────────


class TestCacheWatchBoundaries:
    def test_label_masked_before_persist(self, tmp_path, monkeypatch):
        monkeypatch.delenv(ENV_VAR, raising=False)  # masking on (default)
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        label = f"deploy {SECRET}"
        store.set_watched("pane-a", True, label=label)

        raw = (tmp_path / CACHE_WATCH_FILENAME).read_text(encoding="utf-8")
        assert SECRET not in raw
        assert mask_text(label) in raw
        assert store.list_watched()[0]["label"] == mask_text(label)

    def test_max_watched_enforced_evicting_least_recently_seen(self, tmp_path):
        clock = FixedClock()
        store = CacheWatchStore(tmp_path, clock=clock)
        store.load()
        assert MAX_WATCHED == 200  # the bound the brief names
        for i in range(MAX_WATCHED + 1):
            clock.now_ms = 1_000_000 + i
            store.set_watched(f"pane-{i}", True, label=str(i))
        rows = store.list_watched()
        assert len(rows) == MAX_WATCHED
        assert store.is_watched("pane-0") is False  # oldest seen goes first
        assert store.is_watched(f"pane-{MAX_WATCHED}") is True

    def test_prune_stale_removes_unseen_keeps_active(self, tmp_path):
        clock = FixedClock()
        store = CacheWatchStore(tmp_path, clock=clock)
        store.load()
        store.set_watched("pane-old", True, label="old")
        clock.now_ms += 2 * 3600 * 1000  # two hours later
        store.set_watched("pane-fresh", True, label="fresh")
        clock.now_ms += 1_000

        removed = store.prune_stale(max_age_s=3600)  # one hour TTL
        assert removed == ["pane-old"]
        assert store.is_watched("pane-old") is False
        assert store.is_watched("pane-fresh") is True

        fresh = CacheWatchStore(tmp_path, clock=clock)
        fresh.load()
        assert fresh.is_watched("pane-old") is False
        assert fresh.is_watched("pane-fresh") is True

    def test_prune_stale_default_ttl_is_one_day(self, tmp_path):
        assert DEFAULT_MAX_AGE_S == 24 * 3600

    def test_prune_stale_with_nothing_stale_writes_nothing(self, tmp_path):
        clock = FixedClock()
        store = CacheWatchStore(tmp_path, clock=clock)
        store.load()
        store.set_watched("pane-a", True, label="A")
        before = (tmp_path / CACHE_WATCH_FILENAME).read_bytes()
        assert store.prune_stale(max_age_s=3600) == []
        assert (tmp_path / CACHE_WATCH_FILENAME).read_bytes() == before

    def test_touch_seen_refreshes_last_seen(self, tmp_path):
        clock = FixedClock()
        store = CacheWatchStore(tmp_path, clock=clock)
        store.load()
        store.set_watched("pane-a", True, label="A")
        clock.now_ms += 60_000
        store.touch_seen(["pane-a", "pane-unknown"])
        assert store.list_watched()[0]["last_seen_ms"] == clock.now_ms

    def test_touch_seen_persists(self, tmp_path):
        clock = FixedClock()
        store = CacheWatchStore(tmp_path, clock=clock)
        store.load()
        store.set_watched("pane-a", True, label="A")
        clock.now_ms += 60_000
        store.touch_seen(["pane-a"])
        fresh = CacheWatchStore(tmp_path, clock=clock)
        fresh.load()
        assert fresh.list_watched()[0]["last_seen_ms"] == clock.now_ms


# ── S4: corrupt cache-watch file fails safe ─────────────────────────────────


class TestCacheWatchCorruption:
    def test_corrupt_json_fails_safe_to_empty(self, tmp_path):
        path = tmp_path / CACHE_WATCH_FILENAME
        tmp_path.mkdir(parents=True, exist_ok=True)
        path.write_text("{{{ nope", encoding="utf-8")
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.list_watched() == []
        assert store.is_watched("pane-a") is False
        # Recovers on the next write.
        store.set_watched("pane-a", True)
        assert json.loads(path.read_text())["panes"][0]["pane_id"] == "pane-a"

    def test_wrong_shape_json_fails_safe_to_empty(self, tmp_path):
        (tmp_path / CACHE_WATCH_FILENAME).write_text('{"panes": 42}', encoding="utf-8")
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        assert store.list_watched() == []

    def test_bad_rows_are_skipped_good_rows_kept(self, tmp_path):
        raw = {
            "version": 1,
            "panes": [
                {"pane_id": "ok", "label": "x", "last_seen_ms": 5},
                {"bogus": True},
                {"pane_id": ""},
                {"pane_id": 7, "label": "x", "last_seen_ms": 5},
            ],
        }
        (tmp_path / CACHE_WATCH_FILENAME).write_text(json.dumps(raw), encoding="utf-8")
        store = CacheWatchStore(tmp_path, clock=FixedClock())
        store.load()
        assert [row["pane_id"] for row in store.list_watched()] == ["ok"]
        assert store.list_watched()[0]["last_seen_ms"] == 5
