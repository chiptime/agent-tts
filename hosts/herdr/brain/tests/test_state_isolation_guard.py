"""PN-23/S3: the repair-and-fail-loud guard for the operator's daemon.pid.

Unit tests cover the guard object's snapshot/restore semantics; subprocess
integration covers the session hooks end to end: a leaking session must
restore the pid file (bytes and mtime) and fail loudly naming the guard, a
clean session must leave it untouched, and a session that starts with no
pid file must never create or remove one (the live service may legitimately
start mid-run and the guard must never damage live state).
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
        leak = guard.check_and_restore()
        assert leak is not None
        assert "daemon.pid" in leak
        assert "HERDR_BRAIN_STATE_DIR" in leak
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
        leak = guard.check_and_restore()
        assert leak is not None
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

CLEAN_TEST = """\\
def test_clean():
    assert True
"""


def _run_nested(tmp_path: Path, home: Path, test_source: str) -> subprocess.CompletedProcess:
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
