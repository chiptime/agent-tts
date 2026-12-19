"""P132-60a: ``SnoozeStore`` — the persistent push snooze/DND store.

Contracts under test (brief S1/S4):

- S1: snooze mutes, persists across a fresh reload (0600 atomic), and
  auto-expires; ``None``/past deadline resumes immediately.
- S4 (snooze half): corrupt JSON fails safe to unmuted without
  crashing; valid files are 0600 inside a 0700 dir.

CacheWatchStore contracts live further down this same file once its
module lands (next work unit).
"""

from __future__ import annotations

import json
import stat

import pytest

from herdr_brain.webpush.snooze import SNOOZE_FILENAME, SnoozeStore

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
