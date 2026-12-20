"""P132-08a: structured read + atomic writer for ``load-alerts.toml``.

Covers S1..S5 of the milestone: the read returns exactly what
``validate_alerts`` accepts, the writer re-validates with the same
function and never touches the file on a rejected payload, writes are
atomic/private/serialised, and ``AlertStore`` serves the new rows
without a restart.
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
from pathlib import Path

import pytest

import herdr_brain.loadmon as loadmon

MIXED = (
    "# operator comment\n"
    '[[alerts]]\nmetric = "cpu"\nthreshold = 95\n'
    '[[alerts]]\nmetric = "bogus"\nthreshold = 1\n'
    '[[alerts]]\nmetric = "disk"\nthreshold = 90\npath = "/data"\n'
    '[[alerts]]\nmetric = "ram"\nthreshold = 90\nsurprise = true\n'
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def alerts_file(tmp_path: Path, text: str | None = None) -> Path:
    path = tmp_path / loadmon.FILE_ALERTS
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return path


# ── S1: structured read ──────────────────────────────────────────────────


class TestReadAlertConfig:
    def test_mixed_file_returns_exactly_the_validated_rows(self, tmp_path):
        path = alerts_file(tmp_path, MIXED)
        config = loadmon.read_alert_config(path)

        import tomllib

        expected_rows, expected_issues = loadmon.validate_alerts(
            tomllib.loads(MIXED), file_name=loadmon.FILE_ALERTS
        )
        assert config.rows == expected_rows
        assert [r.metric for r in config.rows] == ["cpu", "disk"]
        assert config.issues == expected_issues
        assert [i.row for i in config.issues] == [2, 4]
        assert config.issues[0].reason.startswith("metric must be one of")
        assert config.issues[1].reason == "unknown field 'surprise'"
        assert config.path == str(path)

    def test_missing_file_is_empty_without_error(self, tmp_path):
        path = alerts_file(tmp_path)
        config = loadmon.read_alert_config(path)
        assert config.rows == ()
        assert config.issues == ()
        assert config.path == str(path)
        assert not path.exists()

    def test_unparsable_file_reports_one_file_level_issue(self, tmp_path):
        path = alerts_file(tmp_path, "this is [[ not toml")
        config = loadmon.read_alert_config(path)
        assert config.rows == ()
        assert len(config.issues) == 1
        assert config.issues[0].row == 0
        assert config.issues[0].reason.startswith("invalid TOML")

    def test_alerts_path_follows_config_dir_resolution(self, tmp_path):
        assert loadmon.alerts_path(tmp_path) == tmp_path / loadmon.FILE_ALERTS
        env = {"HERDR_BRAIN_CONFIG_DIR": str(tmp_path / "cfg")}
        assert loadmon.alerts_path(environ=env) == tmp_path / "cfg" / loadmon.FILE_ALERTS


# ── S2: rejected writes leave the file untouched ─────────────────────────


class TestInvalidWriteIsRejected:
    @pytest.mark.parametrize(
        "bad_row, reason",
        [
            ({"metric": "bogus", "threshold": 1}, "metric must be one of"),
            ({"metric": "cpu", "threshold": -5}, "threshold must be positive"),
            ({"metric": "cpu", "threshold": 90, "typo": 1}, "unknown field 'typo'"),
            ({"metric": "cpu", "threshold": 90, "path": "/x"}, "path only applies to disk rows"),
            ({"metric": "cpu", "threshold": 90, "enabled": "yes"}, "enabled must be a boolean"),
        ],
    )
    def test_invalid_row_raises_with_validator_issue_and_file_is_unchanged(
        self, tmp_path, bad_row, reason
    ):
        path = alerts_file(tmp_path, MIXED)
        before = sha(path)
        before_listing = sorted(os.listdir(tmp_path))

        good = {"metric": "ram", "threshold": 80}
        with pytest.raises(loadmon.AlertConfigError) as excinfo:
            loadmon.write_alert_rows(path, [good, bad_row])

        issues = excinfo.value.issues
        assert len(issues) == 1
        assert issues[0].row == 2
        assert issues[0].reason.startswith(reason)
        assert reason in str(excinfo.value)
        assert sha(path) == before
        assert sorted(os.listdir(tmp_path)) == before_listing

    def test_invalid_write_does_not_create_a_missing_file(self, tmp_path):
        path = alerts_file(tmp_path)
        with pytest.raises(loadmon.AlertConfigError):
            loadmon.write_alert_rows(path, [{"metric": "nope", "threshold": 1}])
        assert os.listdir(tmp_path) == []

    def test_non_list_payload_is_rejected(self, tmp_path):
        path = alerts_file(tmp_path, MIXED)
        before = sha(path)
        with pytest.raises(loadmon.AlertConfigError):
            loadmon.write_alert_rows(path, {"metric": "cpu", "threshold": 1})
        assert sha(path) == before


# ── S3: atomic private write, AlertStore sees it without restart ─────────


class TestAtomicWrite:
    def test_write_is_private_and_roundtrips(self, tmp_path):
        path = alerts_file(tmp_path)
        rows = [
            {"metric": "cpu", "threshold": 95},
            {"metric": "disk", "threshold": 90, "path": "/data", "reannounce_s": 60},
            {"metric": "net_rx", "threshold": 1_000_000, "iface": "eth0", "enabled": False},
        ]
        returned = loadmon.write_alert_rows(path, rows)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

        config = loadmon.read_alert_config(path)
        assert config.issues == ()
        assert config.rows == returned
        assert config.rows == (
            loadmon.AlertRow("cpu", 95.0),
            loadmon.AlertRow("disk", 90.0, path="/data", reannounce_s=60.0),
            loadmon.AlertRow("net_rx", 1_000_000.0, iface="eth0", enabled=False),
        )
        # no temp residue
        assert os.listdir(tmp_path) == [loadmon.FILE_ALERTS]

    def test_accepts_alert_row_objects_and_roundtrips_equal(self, tmp_path):
        path = alerts_file(tmp_path)
        rows = (
            loadmon.AlertRow("ram", 88.5, reannounce_s=120.0),
            loadmon.AlertRow("disk", 70.0, path="/mnt/with \"quotes\" and \\ slash"),
            loadmon.AlertRow("net_tx", 5e6, iface="wlan0"),
        )
        loadmon.write_alert_rows(path, rows)
        assert loadmon.read_alert_config(path).rows == rows

    def test_creates_missing_config_dir(self, tmp_path):
        path = tmp_path / "nested" / "cfg" / loadmon.FILE_ALERTS
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 90}])
        assert loadmon.read_alert_config(path).rows == (loadmon.AlertRow("cpu", 90.0),)

    def test_empty_row_list_is_valid_and_clears_alerts(self, tmp_path):
        path = alerts_file(tmp_path, MIXED)
        loadmon.write_alert_rows(path, [])
        config = loadmon.read_alert_config(path)
        assert config.rows == () and config.issues == ()

    def test_replace_happens_in_same_directory(self, tmp_path, monkeypatch):
        path = alerts_file(tmp_path, MIXED)
        seen = []
        real_replace = os.replace

        def spy(src, dst):
            seen.append((Path(src).parent, Path(dst)))
            return real_replace(src, dst)

        monkeypatch.setattr(loadmon.os, "replace", spy)
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 90}])
        assert seen == [(tmp_path, path)]

    def test_failed_replace_cleans_up_its_temp_and_keeps_the_old_file(
        self, tmp_path, monkeypatch
    ):
        path = alerts_file(tmp_path, MIXED)
        before = sha(path)

        def boom(src, dst):
            raise OSError("disk on fire")

        monkeypatch.setattr(loadmon.os, "replace", boom)
        with pytest.raises(OSError):
            loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 90}])
        assert sha(path) == before
        assert os.listdir(tmp_path) == [loadmon.FILE_ALERTS]

    def test_alert_store_serves_new_rows_without_restart(self, tmp_path):
        path = alerts_file(tmp_path)
        store = loadmon.AlertStore(tmp_path)
        assert store.rows() == ()
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 91}])
        assert [r.threshold for r in store.rows()] == [91.0]
        loadmon.write_alert_rows(path, [{"metric": "ram", "threshold": 77}])
        assert [(r.metric, r.threshold) for r in store.rows()] == [("ram", 77.0)]

    def test_replace_reloads_even_with_identical_mtime_and_size(self, tmp_path):
        """Coarse-mtime guard: the atomic replace swaps the inode, so the
        (mtime_ns, size, ino) signature still changes."""
        path = alerts_file(tmp_path)
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 91}])
        store = loadmon.AlertStore(tmp_path)
        assert store.rows()[0].threshold == 91.0
        first = path.stat()

        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 92}])
        os.utime(path, ns=(first.st_atime_ns, first.st_mtime_ns))
        second = path.stat()
        assert second.st_size == first.st_size
        assert second.st_mtime_ns == first.st_mtime_ns
        assert second.st_ino != first.st_ino
        assert store.rows()[0].threshold == 92.0


# ── S4: regenerated file carries only the documented [[alerts]] table ────


class TestRegeneratedFile:
    def test_previous_comments_and_sections_are_dropped_and_header_is_visible(
        self, tmp_path
    ):
        original = (
            "# my precious comment\n"
            "[other]\nkey = 1\n"
            '[[alerts]]\nmetric = "cpu"\nthreshold = 95\n'
        )
        path = alerts_file(tmp_path, original)
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 95}])
        text = path.read_text(encoding="utf-8")

        assert "my precious comment" not in text
        assert "[other]" not in text
        first_lines = text.splitlines()[:4]
        header = " ".join(first_lines).lower()
        assert all(line.startswith("#") for line in first_lines[:2])
        assert "regenerated by brain" in header
        assert "outside [[alerts]]" in header
        assert "not preserved" in header

        import tomllib

        doc = tomllib.loads(text)
        assert list(doc) == ["alerts"]
        tables = [line for line in text.splitlines() if line.startswith("[")]
        assert tables == ["[[alerts]]"]

    def test_header_is_stable_across_rewrites(self, tmp_path):
        path = alerts_file(tmp_path)
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 95}])
        first = path.read_text(encoding="utf-8")
        loadmon.write_alert_rows(path, [{"metric": "cpu", "threshold": 95}])
        assert path.read_text(encoding="utf-8") == first


# ── S5: concurrency + existing behaviour ─────────────────────────────────


class TestConcurrentWrites:
    def test_concurrent_writers_never_corrupt_the_file(self, tmp_path):
        path = alerts_file(tmp_path)
        set_a = [{"metric": "cpu", "threshold": 90 + i % 5} for i in range(40)]
        set_b = [{"metric": "ram", "threshold": 70 + i % 5} for i in range(60)]
        expected = {
            loadmon.write_alert_rows(path, set_a),
            loadmon.write_alert_rows(path, set_b),
        }
        errors: list[BaseException] = []
        stop = threading.Event()
        barrier = threading.Barrier(3)

        def writer(rows):
            try:
                barrier.wait()
                for _ in range(25):
                    loadmon.write_alert_rows(path, rows)
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        def reader():
            try:
                barrier.wait()
                while not stop.is_set():
                    config = loadmon.read_alert_config(path)
                    assert config.issues == ()
                    assert config.rows in expected
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [
            threading.Thread(target=writer, args=(set_a,)),
            threading.Thread(target=writer, args=(set_b,)),
        ]
        watcher = threading.Thread(target=reader)
        for thread in (*threads, watcher):
            thread.start()
        for thread in threads:
            thread.join()
        stop.set()
        watcher.join()

        assert errors == []
        final = loadmon.read_alert_config(path)
        assert final.issues == ()
        assert final.rows in expected
        assert os.listdir(tmp_path) == [loadmon.FILE_ALERTS]

    def test_writes_are_serialised_by_a_lock(self, tmp_path, monkeypatch):
        """Two writers never sit inside the critical section together."""
        path = alerts_file(tmp_path)
        inside = 0
        overlap = []
        guard = threading.Lock()
        real_replace = os.replace

        def slow_replace(src, dst):
            nonlocal inside
            with guard:
                inside += 1
                overlap.append(inside)
            threading.Event().wait(0.02)
            try:
                return real_replace(src, dst)
            finally:
                with guard:
                    inside -= 1

        monkeypatch.setattr(loadmon.os, "replace", slow_replace)
        threads = [
            threading.Thread(
                target=loadmon.write_alert_rows,
                args=(path, [{"metric": "cpu", "threshold": 90 + n}]),
            )
            for n in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert max(overlap) == 1


class TestEngineUnchangedForHandWrittenFiles:
    def test_hand_written_file_still_loads_through_alert_store(self, tmp_path):
        alerts_file(tmp_path, MIXED)
        rows = loadmon.AlertStore(tmp_path).rows()
        assert [(r.metric, r.threshold, r.path) for r in rows] == [
            ("cpu", 95.0, "/"),
            ("disk", 90.0, "/data"),
        ]
