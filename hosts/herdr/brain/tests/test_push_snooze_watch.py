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


# ── P132-60b: WebPushService gates + HTTP routes + audit + C5/C8 ─────────────


def _make_push_service(state_dir, *, clock=None, transport=None, audit_content="preview", cachewarn_global_enabled=True):
    from herdr_brain.audit import AuditLog
    from herdr_brain.webpush import WebPushService
    from herdr_brain.webpush.vapid import generate_keys, save_keys

    save_keys(state_dir, generate_keys())
    audit = AuditLog(state_dir / "audit.log", content=audit_content)
    return WebPushService(
        state_dir,
        transport=transport,
        clock=clock,
        audit_log=audit,
        cachewarn_ttl_s=300.0,
        cachewarn_warn_before_s=60.0,
        cachewarn_global_enabled=cachewarn_global_enabled,
    )


def _valid_subscription():
    import os
    from herdr_brain.webpush import crypto

    _priv, pub = crypto.generate_keypair()
    return {
        "endpoint": "https://push.example.invalid/f/snooze-test",
        "keys": {
            "p256dh": crypto.b64url_encode(pub),
            "auth": crypto.b64url_encode(os.urandom(16)),
        },
    }


def _make_client(state_dir, push_service=None):
    from fastapi.testclient import TestClient
    import herdr_brain.server as server_module
    from herdr_brain.config import Settings
    from tests.conftest import SETTINGS_KWARGS
    from tests.test_pairing_api import LOOPBACK

    cfg = Settings(
        **{
            **SETTINGS_KWARGS,
            "audio_dir": str(state_dir / "audio"),
            "state_dir": str(state_dir),
            "allow_any_host": False,
        }
    )
    app = server_module.create_app(settings=cfg, push_service=push_service)
    return TestClient(app, base_url=LOOPBACK)


def _pair(state_dir, label="phone") -> str:
    from herdr_brain import pairing

    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


def _read_audit(state_dir):
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


class _FakeTransport:
    def __init__(self, status=201):
        self.status = status
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return type("Response", (), {"status": self.status})()


class _FloatClock:
    def __init__(self, now_s: float = 1_000.0):
        self.now_s = now_s

    def __call__(self) -> float:
        return self.now_s


class TestServiceSnoozeGate:
    def test_snooze_suppresses_pushes_and_retracts_live_herd(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(1_000.0)
        transport = _FakeTransport()
        push = _make_push_service(state_dir, clock=clock, transport=transport)
        push.subscribe(_valid_subscription(), device="phone")

        # Activate snooze for 30 min -> sends exactly 1 retraction push.
        sent_payloads = []
        orig_dispatch = push._dispatch

        def capture(payload, topic):
            sent_payloads.append((dict(payload), topic))
            return orig_dispatch(payload, topic)

        push._dispatch = capture  # type: ignore[method-assign]

        until_ms = int((clock.now_s + 1800) * 1000)
        state = push.set_snooze(until_ms, device="phone")
        assert state == {"muted_until_ms": until_ms, "muted": True}
        assert len(sent_payloads) == 1
        assert sent_payloads[0][0]["kind"] == "cleared"
        assert sent_payloads[0][1] == "brain-herd"
        assert len(transport.requests) == 1

        # Subsequent non-retraction pushes are suppressed.
        transport.requests.clear()
        res = push.test_notification()
        assert res == {"sent": 0}
        assert transport.requests == []

        push.notify_held_permission("Bash", "ls", pane_id="w1:p1")
        assert transport.requests == []

        # Once deadline passes, pushes flow automatically (S2).
        clock.now_s += 1801.0
        res = push.test_notification()
        assert res == {"sent": 1}
        assert len(transport.requests) == 1
        assert push.snooze_state() == {"muted_until_ms": None, "muted": False}

    def test_snooze_survives_service_restart_and_null_resumes(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(2_000.0)
        transport = _FakeTransport()
        first = _make_push_service(state_dir, clock=clock, transport=transport)
        until_ms = int((clock.now_s + 1800) * 1000)
        first.set_snooze(until_ms, device="phone")

        path = state_dir / SNOOZE_FILENAME
        assert path.exists()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

        restarted = _make_push_service(state_dir, clock=clock, transport=transport)
        restarted.subscribe(_valid_subscription(), device="phone")
        assert restarted.snooze_state() == {"muted_until_ms": until_ms, "muted": True}
        assert restarted.test_notification() == {"sent": 0}

        # Setting None resumes immediately.
        assert restarted.set_snooze(None, device="phone") == {
            "muted_until_ms": None,
            "muted": False,
        }
        assert restarted.test_notification() == {"sent": 1}

    def test_snooze_audit_survives_content_none(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(3_000.0)
        push = _make_push_service(state_dir, clock=clock, audit_content="none")
        until_ms = int((clock.now_s + 600) * 1000)
        push.set_snooze(until_ms, device="tablet")
        push.set_snooze(None, device="tablet")

        lines = [line for line in _read_audit(state_dir) if line["action"] == "push.snooze"]
        assert len(lines) == 2
        assert lines[0]["device"] == "tablet"
        assert lines[0]["detail"] == {
            "muted": True,
            "muted_until_ms": until_ms,
            "outcome": "muted",
        }
        assert lines[1]["device"] == "tablet"
        assert lines[1]["detail"] == {
            "muted": False,
            "muted_until_ms": None,
            "outcome": "resumed",
        }


class TestServiceCacheWatchGate:
    def test_empty_list_and_global_false_sends_zero_warnings(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(1_000.0)
        transport = _FakeTransport()
        push = _make_push_service(
            state_dir,
            clock=clock,
            transport=transport,
            cachewarn_global_enabled=False,
        )
        push.subscribe(_valid_subscription(), device="phone")
        push.tick(now=clock.now_s, panes=[("w1:p1", "worker", 250.0)])
        assert transport.requests == []

    def test_watched_pane_warns_once_per_period_and_stops_when_removed(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(1_000.0)
        transport = _FakeTransport()
        push = _make_push_service(
            state_dir,
            clock=clock,
            transport=transport,
            cachewarn_global_enabled=False,
        )
        push.subscribe(_valid_subscription(), device="phone")
        push.set_cache_watch("w1:p1", True, label=f"ops {SECRET}", device="phone")

        # First crossing inside warn window emits 1 warning.
        push.tick(now=clock.now_s, panes=[("w1:p1", "ops", 250.0)])
        assert len(transport.requests) == 1

        # Same idle period: dedupe suppresses repeat warning.
        push.tick(now=clock.now_s + 5.0, panes=[("w1:p1", "ops", 255.0)])
        assert len(transport.requests) == 1

        # Unwatched pane stays silent while global_enabled=False.
        push.tick(now=clock.now_s + 10.0, panes=[("w1:p2", "other", 250.0)])
        assert len(transport.requests) == 1

        # Removing w1:p1 stops warnings even for a new idle cycle.
        push.set_cache_watch("w1:p1", False, device="phone")
        push.tick(now=clock.now_s + 15.0, panes=[("w1:p1", "ops", 10.0)])
        push.tick(now=clock.now_s + 20.0, panes=[("w1:p1", "ops", 260.0)])
        assert len(transport.requests) == 1

        # Persisted label is masked; audit has no raw label and survives content=none.
        raw_watch = (state_dir / CACHE_WATCH_FILENAME).read_text(encoding="utf-8")
        assert SECRET not in raw_watch

    def test_global_enabled_true_preserves_default_warnings(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(1_000.0)
        transport = _FakeTransport()
        push = _make_push_service(
            state_dir,
            clock=clock,
            transport=transport,
            cachewarn_global_enabled=True,
        )
        push.subscribe(_valid_subscription(), device="phone")
        push.tick(now=clock.now_s, panes=[("w1:p9", "default", 250.0)])
        assert len(transport.requests) == 1

    def test_cache_watch_audit_survives_content_none_and_hides_label(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(1_000.0)
        push = _make_push_service(state_dir, clock=clock, audit_content="none")
        push.set_cache_watch("w1:p1", True, label=f"secret {SECRET}", device="phone")

        lines = [line for line in _read_audit(state_dir) if line["action"] == "push.cache_watch"]
        assert len(lines) == 1
        assert lines[0]["device"] == "phone"
        assert lines[0]["pane_id"] == "w1:p1"
        assert lines[0]["detail"] == {"watched": True, "outcome": "watched"}
        assert SECRET not in json.dumps(lines[0])


class TestPushSnoozeAndWatchRoutes:
    def test_snooze_routes_roundtrip_and_auth_gate(self, tmp_path):
        state_dir = tmp_path / "state"
        clock = _FloatClock(5_000.0)
        transport = _FakeTransport()
        push = _make_push_service(state_dir, clock=clock, transport=transport)
        client = _make_client(state_dir, push_service=push)
        token = _pair(state_dir, label="phone")
        auth = {"Authorization": f"Bearer {token}"}

        # Unpaired GET & POST both refused (403).
        assert client.get("/push/snooze").status_code == 403
        assert client.post("/push/snooze", json={"until": None}).status_code == 403

        # Paired GET initially unmuted.
        r = client.get("/push/snooze", headers=auth)
        assert r.status_code == 200
        assert r.json() == {"muted_until_ms": None, "muted": False}

        # Paired POST activates snooze.
        until_ms = int((clock.now_s + 1800) * 1000)
        r = client.post("/push/snooze", json={"until": until_ms}, headers=auth)
        assert r.status_code == 200
        assert r.json() == {"muted_until_ms": until_ms, "muted": True}

        # Paired POST null resumes.
        r = client.post("/push/snooze", json={"until": None}, headers=auth)
        assert r.status_code == 200
        assert r.json() == {"muted_until_ms": None, "muted": False}

    @pytest.mark.parametrize(
        "body_kwargs",
        [
            {"content": "{bad json", "headers": {"Content-Type": "application/json"}},
            {"json": ["not", "a", "dict"]},
            {"json": {"until": None, "extra": SECRET}},
            {"json": {"until": True}},
            {"json": {"until": "soon"}},
            {"content": '{"until": NaN}', "headers": {"Content-Type": "application/json"}},
            {"content": '{"until": Infinity}', "headers": {"Content-Type": "application/json"}},
        ],
    )
    def test_snooze_rejects_invalid_payloads_with_fixed_422_and_zero_echo(
        self, tmp_path, body_kwargs
    ):
        state_dir = tmp_path / "state"
        push = _make_push_service(state_dir)
        client = _make_client(state_dir, push_service=push)
        token = _pair(state_dir)
        headers = {"Authorization": f"Bearer {token}", **body_kwargs.pop("headers", {})}
        resp = client.post("/push/snooze", headers=headers, **body_kwargs)
        assert resp.status_code == 422
        assert isinstance(resp.json().get("detail"), str)
        assert SECRET not in resp.text

    def test_cache_watch_routes_roundtrip_and_auth_gate(self, tmp_path):
        state_dir = tmp_path / "state"
        push = _make_push_service(state_dir, cachewarn_global_enabled=False)
        client = _make_client(state_dir, push_service=push)
        token = _pair(state_dir, label="phone")
        auth = {"Authorization": f"Bearer {token}"}

        assert client.get("/push/cache-watch").status_code == 403
        assert client.post(
            "/push/cache-watch", json={"pane_id": "w1:p1", "watched": True}
        ).status_code == 403

        r = client.get("/push/cache-watch", headers=auth)
        assert r.status_code == 200
        assert r.json() == {"panes": [], "global_enabled": False}

        r = client.post(
            "/push/cache-watch",
            json={"pane_id": "w1:p1", "watched": True, "label": f"ops {SECRET}"},
            headers=auth,
        )
        assert r.status_code == 200
        data = r.json()
        assert data["pane_id"] == "w1:p1"
        assert data["watched"] is True
        assert data["global_enabled"] is False
        assert SECRET not in r.text

        r = client.post(
            "/push/cache-watch",
            json={"pane_id": "w1:p1", "watched": False},
            headers=auth,
        )
        assert r.status_code == 200
        assert r.json()["watched"] is False
        assert r.json()["panes"] == []

    @pytest.mark.parametrize(
        "body_kwargs",
        [
            {"content": "{bad json", "headers": {"Content-Type": "application/json"}},
            {"json": ["nope"]},
            {"json": {"pane_id": "w1:p1", "watched": True, "extra": SECRET}},
            {"json": {"pane_id": "", "watched": True}},
            {"json": {"pane_id": "   ", "watched": True}},
            {"json": {"pane_id": "w1:p1\n" + SECRET, "watched": True}},
            {"json": {"pane_id": "x" * 129, "watched": True}},
            {"json": {"pane_id": "w1:p1", "watched": 1}},
            {"json": {"pane_id": "w1:p1", "watched": "true"}},
            {"json": {"pane_id": "w1:p1", "watched": True, "label": 123}},
        ],
    )
    def test_cache_watch_rejects_invalid_payloads_with_fixed_422_zero_echo_zero_audit(
        self, tmp_path, body_kwargs
    ):
        state_dir = tmp_path / "state"
        push = _make_push_service(state_dir)
        client = _make_client(state_dir, push_service=push)
        token = _pair(state_dir)
        headers = {"Authorization": f"Bearer {token}", **body_kwargs.pop("headers", {})}
        resp = client.post("/push/cache-watch", headers=headers, **body_kwargs)
        assert resp.status_code == 422
        assert isinstance(resp.json().get("detail"), str)
        assert SECRET not in resp.text
        assert [
            line for line in _read_audit(state_dir) if line["action"] == "push.cache_watch"
        ] == []

    def test_store_error_maps_to_500_fixed_detail_without_leak(self, tmp_path, monkeypatch):
        from herdr_brain.webpush import StoreError

        state_dir = tmp_path / "state"
        push = _make_push_service(state_dir)
        client = _make_client(state_dir, push_service=push)

        def boom(*_args, **_kwargs):
            raise StoreError(f"disk failed {SECRET}")

        monkeypatch.setattr(push, "set_snooze", boom)
        monkeypatch.setattr(push, "set_cache_watch", boom)

        r1 = client.post("/push/snooze", json={"until": None})
        assert r1.status_code == 500
        assert SECRET not in r1.text

        r2 = client.post(
            "/push/cache-watch", json={"pane_id": "w1:p1", "watched": True}
        )
        assert r2.status_code == 500
        assert SECRET not in r2.text

    def test_corrupt_files_warn_without_path_or_secret_leak(self, tmp_path, caplog):
        import logging

        caplog.set_level(logging.WARNING)
        snooze_path = tmp_path / SNOOZE_FILENAME
        watch_path = tmp_path / CACHE_WATCH_FILENAME
        snooze_path.write_text("{bad " + SECRET, encoding="utf-8")
        watch_path.write_text("{bad " + SECRET, encoding="utf-8")

        SnoozeStore(tmp_path, clock=FixedClock())
        CacheWatchStore(tmp_path, clock=FixedClock())

        combined = "\n".join(rec.getMessage() for rec in caplog.records)
        assert SECRET not in combined
        assert str(tmp_path) not in combined
        assert all(rec.exc_info is None for rec in caplog.records)

