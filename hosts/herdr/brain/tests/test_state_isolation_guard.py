"""PN-23/S3: the repair-and-fail-loud guard for the operator's daemon.pid.

Unit tests cover the guard object's snapshot/restore semantics; subprocess
integration covers the session hooks end to end: a leaking session must
restore the pid file (bytes and mtime) and fail loudly naming the guard, a
clean session must leave it untouched, and a session that starts with no
pid file must never create or remove one (the live service may legitimately
start mid-run and the guard must never damage live state).

Correction 1 (verifier blocker): the guard repairs ONLY changes made by the
test session itself. A change whose PID belongs to a live process outside
the session (the real service restarting mid-run) is left untouched with a
warning — a repair that can overwrite a legitimate newer PID file is the
exact corruption this milestone exists to fix.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import RealStatePidGuard

BRAIN_ROOT = Path(__file__).resolve().parents[1]
PID_REL = Path(".local") / "state" / "herdr-brain" / "daemon.pid"


def _fake_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / PID_REL).parent.mkdir(parents=True)
    return home


def _write_pid(home: Path, pid: str = "1021947") -> Path:
    path = home / PID_REL
    path.write_text(f"{pid}\n", encoding="utf-8")
    return path


class TestGuardSemantics:
    def test_unchanged_file_is_left_untouched(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        path = _write_pid(home)
        before_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        assert guard.check_and_restore() is None
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == before_mtime

    def test_changed_file_is_restored_bytes_and_mtime(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        # A leaking test rewrites the pid and shifts the mtime.
        path.write_text("999999\n", encoding="utf-8")
        os.utime(path, ns=(original_mtime + 5_000, original_mtime + 5_000))
        result = guard.check_and_restore()
        assert result is not None and result[0] == "leak"
        assert "daemon.pid" in result[1]
        assert "HERDR_BRAIN_STATE_DIR" in result[1]
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == original_mtime

    def test_deleted_file_is_recreated_with_original_content(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        path.unlink()
        result = guard.check_and_restore()
        assert result is not None and result[0] == "leak"
        assert "daemon.pid" in result[1]
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == original_mtime

    def test_never_creates_or_removes_when_absent_at_start(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        # A test creates the operator pid file mid-session: the guard stays
        # inert (it cannot tell a test-created file from the live service
        # starting mid-run, and must never damage live state).
        path = _write_pid(home, "555555")
        assert guard.check_and_restore() is None
        assert path.read_text() == "555555\n"


class TestAttributionRule:
    """Correction 1: repair only session-made changes; leave external ones."""

    def test_external_live_pid_is_left_alone_with_warning(self, tmp_path, monkeypatch):
        # PID 1 is alive and never a descendant of the test process: the
        # exact shape of the real service restarting mid-run.
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        path.write_text("1\n", encoding="utf-8")
        os.utime(path, ns=(original_mtime + 9_000, original_mtime + 9_000))
        result = guard.check_and_restore()
        assert result is not None and result[0] == "warning"
        assert "external" in result[1]
        assert path.read_text() == "1\n", "guard must never clobber a live external PID"
        assert path.stat().st_mtime_ns == original_mtime + 9_000

    def test_live_descendant_pid_is_a_leak(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        child = subprocess.Popen(["sleep", "30"])
        try:
            path.write_text(f"{child.pid}\n", encoding="utf-8")
            result = guard.check_and_restore()
            assert result is not None and result[0] == "leak"
            assert "HERDR_BRAIN_STATE_DIR" in result[1]
        finally:
            child.kill()
            child.wait()
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == original_mtime

    def test_own_session_pid_is_a_leak(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        path.write_text(f"{os.getpid()}\n", encoding="utf-8")
        result = guard.check_and_restore()
        assert result is not None and result[0] == "leak"
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == original_mtime

    def test_unreadable_file_fails_clearly_without_writing(self, tmp_path, monkeypatch):
        if os.geteuid() == 0:  # chmod 000 does not stop root from reading
            pytest.skip("unreadable-file probe needs a non-root runner")
        home = _fake_home(tmp_path)
        path = _write_pid(home, "999999\n".strip())
        before_mtime = path.stat().st_mtime_ns
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        path.write_text("123456\n", encoding="utf-8")
        os.utime(path, ns=(before_mtime + 9_000, before_mtime + 9_000))
        path.chmod(0o000)
        try:
            result = guard.check_and_restore()
        finally:
            path.chmod(0o644)
        assert result is not None and result[0] == "leak"
        assert "could not be read" in result[1]
        assert "no repair" in result[1]

    def test_race_between_check_and_repair_does_not_clobber(self, tmp_path, monkeypatch):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        monkeypatch.setenv("HOME", str(home))
        guard = RealStatePidGuard()
        guard.snapshot()
        # The guard classifies a dead-pid leak from a stale read, but between
        # that check and the repair the real service (live PID 1) rewrites
        # the file: the compare inside the repair must see the new content
        # and refuse to write.
        path.write_text("999999\n", encoding="utf-8")
        race_bytes = b"1\n"
        stale_reads = [b"999999\n"]

        def racing_read_current():
            if stale_reads:
                return stale_reads.pop(0), None
            return race_bytes, None

        monkeypatch.setattr(guard, "_read_current", racing_read_current)
        path.write_bytes(race_bytes)  # the race lands before the repair runs
        raced_mtime = path.stat().st_mtime_ns
        result = guard.check_and_restore()
        assert result is not None and result[0] == "warning"
        assert path.read_bytes() == race_bytes, "repair clobbered an external write"
        assert path.stat().st_mtime_ns == raced_mtime, "guard must not touch the file"


# -- session hooks end to end (subprocess: a fresh pytest session) ----------

NESTED_CONFTEST = """\\
import sys

sys.path.insert(0, {brain_root!r})

# Re-export the real PN-23 guard hooks so the nested session runs the very
# same implementations the suite ships (no copy, no drift).
from tests.conftest import pytest_sessionfinish, pytest_sessionstart  # noqa: F401,E501
"""

LEAKING_TEST = """\\
from pathlib import Path


def test_leaks_the_pid_file():
    pid = Path.home() / ".local" / "state" / "herdr-brain" / "daemon.pid"
    pid.write_text("123456\\n", encoding="utf-8")
"""

OWN_PID_LEAK_TEST = """\\
import os
from pathlib import Path


def test_leaks_with_the_session_pid():
    pid = Path.home() / ".local" / "state" / "herdr-brain" / "daemon.pid"
    pid.write_text(f"{os.getpid()}\\n", encoding="utf-8")
"""

EXTERNAL_PID_TEST = """\\
import os
from pathlib import Path


def test_writes_an_external_live_pid():
    pid = Path.home() / ".local" / "state" / "herdr-brain" / "daemon.pid"
    # PID 1: alive, never a descendant of this session (real-service shape).
    pid.write_text(os.environ["PN23_EXTERNAL_PID"] + "\\n", encoding="utf-8")
"""

CLEAN_TEST = """\\
def test_clean():
    assert True
"""


def _run_nested(
    tmp_path: Path, home: Path, test_source: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "conftest.py").write_text(
        NESTED_CONFTEST.format(brain_root=str(BRAIN_ROOT)), encoding="utf-8"
    )
    (run_dir / "test_leak_probe.py").write_text(test_source, encoding="utf-8")
    env = {
        "HOME": str(home),
        "TMPDIR": str(tmp_path),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg-config"),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
        "PATH": os.environ["PATH"],
        "PYTEST_ADDOPTS": "",
    }
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test_leak_probe.py"],
        cwd=run_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


class TestSessionHooks:
    def test_leaking_session_is_repaired_and_fails_loudly(self, tmp_path):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        proc = _run_nested(tmp_path, home, LEAKING_TEST)
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "test-state-isolation-guard" in proc.stderr
        assert path.read_text() == "1021947\n", "guard must restore the original pid"
        assert path.stat().st_mtime_ns == original_mtime

    def test_clean_session_passes_and_leaves_pidfile_untouched(self, tmp_path):
        home = _fake_home(tmp_path)
        path = _write_pid(home)
        original_mtime = path.stat().st_mtime_ns
        proc = _run_nested(tmp_path, home, CLEAN_TEST)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "guard" not in proc.stderr
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == original_mtime

    def test_absent_pidfile_session_stays_inert(self, tmp_path):
        home = _fake_home(tmp_path)  # no daemon.pid at session start
        proc = _run_nested(tmp_path, home, LEAKING_TEST)
        # Per S3 the guard never creates the file and never fails a session
        # for an appearance it cannot attribute to a test (the live service
        # may start mid-run); the created file is left alone.
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert (home / PID_REL).read_text() == "123456\n"

    def test_external_write_mid_session_warns_and_stays_green(self, tmp_path):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        external_mtime = None
        proc = _run_nested(tmp_path, home, EXTERNAL_PID_TEST, {"PN23_EXTERNAL_PID": "1"})
        assert proc.returncode == 0, proc.stdout + proc.stderr
        combined = proc.stdout + proc.stderr
        assert "test-state-isolation-guard" in combined, combined
        assert "external" in combined
        assert path.read_text() == "1\n", "external write must be left untouched"

    def test_session_pid_leak_fails_and_restores(self, tmp_path):
        home = _fake_home(tmp_path)
        path = _write_pid(home, "1021947")
        original_mtime = path.stat().st_mtime_ns
        proc = _run_nested(tmp_path, home, OWN_PID_LEAK_TEST)
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "test-state-isolation-guard" in proc.stderr
        assert path.read_text() == "1021947\n"
        assert path.stat().st_mtime_ns == original_mtime
