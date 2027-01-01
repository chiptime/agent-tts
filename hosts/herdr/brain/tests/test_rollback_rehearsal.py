"""EXT-4: the isolated rollback rehearsal, run as the operator runs it.

Hermetic: the script fakes tailscale, herdr and the reference panel and
talks to loopback only.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
SCRIPT = BRAIN / "tools" / "rehearse_rollback.py"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux",
    reason="the rehearsal drives the real herdr-tts (bash 4, Linux paths)",
)


@pytest.fixture
def temp_root():
    """A short temp root: the brain binds a unix socket under it."""
    root = Path(tempfile.mkdtemp(prefix="rrt-"))
    yield root
    shutil.rmtree(root)


def _run(temp_root, *args):
    env = dict(os.environ, TMPDIR=str(temp_root))
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--python", sys.executable, *args],
        cwd=BRAIN, env=env, capture_output=True, text=True, timeout=180,
    )


def _steps(output):
    return dict(
        (name, verdict)
        for verdict, name in re.findall(r"^(PASS|FAIL) ([\w-]+): ", output, re.M)
    )


REQUIRED_STEPS = {
    "coexistence-ownership", "coexistence-front-door",
    "refuse-foreign-root", "refuse-unreadable-status",
    "cutover-ownership", "cutover-front-door", "cutover-health",
    "cutover-pane-redirect", "cutover-open-web",
    "rollback-unserve-root", "rollback-reference-root", "rollback-open-web",
    "rollback-brain-answers", "rollback-state-unchanged",
    "rollback-ownership", "rollback-front-door",
}


def test_the_rehearsal_passes_every_step_and_removes_its_sandbox(temp_root):
    proc = _run(temp_root)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    steps = _steps(proc.stdout)
    assert REQUIRED_STEPS <= set(steps), proc.stdout
    assert set(steps.values()) == {"PASS"}, proc.stdout
    assert list(temp_root.iterdir()) == []


def test_keep_leaves_the_sandbox_and_prints_its_path(temp_root):
    proc = _run(temp_root, "--keep")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    kept = re.search(r"^sandbox kept: (.+)$", proc.stdout, re.M)
    assert kept, proc.stdout
    assert list(temp_root.iterdir()) == [Path(kept.group(1))]


def test_an_ignored_off_command_fails_the_rehearsal(temp_root):
    proc = _run(temp_root, "--inject", "ignore-off")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert _steps(proc.stdout)["rollback-unserve-root"] == "FAIL", proc.stdout
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize(
    "live", [".local/state/herdr-brain", ".local/share/herdr-tts", ".config/herdr-tts"]
)
def test_it_refuses_to_start_inside_live_state(temp_root, live):
    home = temp_root / "home"
    inside = home / live
    inside.mkdir(parents=True)
    proc = _run(inside, "--live-home", str(home))
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "refusing to start" in proc.stderr
    assert _steps(proc.stdout) == {}
    assert list(inside.iterdir()) == []
