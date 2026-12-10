"""Self-tests for the e2e engine-interpreter probe (PC-02).

The probe (``tests/e2e/engine_probe.py``) gates every e2e test that spawns
engine subprocesses (the M4 double host and the M3 pending CLI): the chosen
interpreter must really import ``agent_tts.fallback`` (worktree engine src)
and the ``tts_engine`` bridge (host lib), or the gated tests fail in seconds
with one actionable provisioning message instead of 45 s timeouts on an
empty submit log.

These tests exercise the probe ITSELF with synthetic interpreters and stub
trees, so they are deterministic in every environment — no engine venv
required. The probe's judgment about the REAL tree is exercised by the
session ``engine_python`` fixture the gated tests request.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.e2e.engine_probe import (
    ENGINE_SRC,
    HOST_LIB_DIR,
    assert_engine_ready,
    probe_engine,
)


def _shim_python(directory: Path, flag: str) -> Path:
    """A POSIX interpreter shim that execs the real python with one flag.

    ``-S`` (no site-packages) yields an interpreter that runs the stdlib
    fine but cannot import any installed package — the deterministic shape
    of a broken engine environment, whatever is installed on this machine.
    """
    shim = directory / "python"
    shim.write_text(
        '#!/bin/sh\nexec "{}" {} "$@"\n'.format(sys.executable, flag),
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim


def _shim_python_rule(directory: Path, rule: str) -> Path:
    """A POSIX interpreter shim that applies a shell rule to ``$2`` — the
    ``-c`` probe code the probe passes — and otherwise execs the real
    python with all arguments unchanged.

    Deterministic PARTIAL breakage: the rule can fail exactly one of the
    two probe checks (by matching its import target) while the other still
    runs for real through the stub trees.
    """
    shim = directory / "python"
    shim.write_text(
        '#!/bin/sh\n{rule}\nexec "{python}" "$@"\n'.format(
            rule=rule, python=sys.executable
        ),
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim


def _stub_trees(tmp_path: Path) -> tuple[Path, Path]:
    """Stdlib-only stubs standing in for the worktree engine src and the
    host lib: ``agent_tts`` (+ ``fallback``) importable from the stub src
    and a ``tts_engine`` importable from the stub lib, needing no
    third-party package in the real interpreter.
    """
    stub_src = tmp_path / "engine-src"
    (stub_src / "agent_tts").mkdir(parents=True)
    (stub_src / "agent_tts" / "__init__.py").write_text("", encoding="utf-8")
    (stub_src / "agent_tts" / "fallback.py").write_text("", encoding="utf-8")
    stub_lib = tmp_path / "host-lib"
    stub_lib.mkdir()
    (stub_lib / "tts_engine.py").write_text("ready = True\n", encoding="utf-8")
    return stub_src, stub_lib


def test_probe_rejects_interpreter_that_cannot_import_engine(tmp_path):
    """A runnable interpreter without the engine deps fails BOTH paths, and
    the raised message is actionable: interpreter, failed imports, command."""
    shim = _shim_python(tmp_path, "-S")

    outcome = probe_engine(shim, engine_src=ENGINE_SRC, host_lib=HOST_LIB_DIR)
    assert not outcome.ok
    joined = "\n".join(outcome.failures)
    assert "agent_tts.fallback" in joined  # engine path checked and failed
    assert "tts_engine" in joined  # bridge path checked and failed
    assert "edge_tts" in joined or "agent_tts" in joined  # real missing module

    with pytest.raises(AssertionError) as excinfo:
        assert_engine_ready(shim)
    message = str(excinfo.value)
    assert str(shim) in message  # names the offending interpreter
    assert "cd engine && uv sync" in message  # exact provisioning command
    assert "agent_tts" in message  # names the failed imports


def test_probe_accepts_a_working_interpreter(tmp_path):
    """An interpreter that can import both probed modules passes the probe.

    Stdlib-only stub trees stand in for the real engine src and host lib:
    this pins the probe's plumbing (subprocess run, path insertion,
    exit-code judgment) without needing a provisioned engine environment.
    """
    stub_src, stub_lib = _stub_trees(tmp_path)

    shim = _shim_python(tmp_path, "")
    outcome = probe_engine(shim, engine_src=stub_src, host_lib=stub_lib)
    assert outcome.ok, outcome.failures


def test_probe_refuses_bridge_only_breakage(tmp_path):
    """Exactly ONE failure when only the bridge path breaks: the shim fails
    the ``tts_engine`` check with exit 3 while the engine check still runs
    for real through the stub tree — the probe must not blur the two."""
    stub_src, stub_lib = _stub_trees(tmp_path)
    shim = _shim_python_rule(tmp_path, 'case "$2" in *tts_engine*) exit 3;; esac')

    outcome = probe_engine(shim, engine_src=stub_src, host_lib=stub_lib)
    assert not outcome.ok
    assert len(outcome.failures) == 1, outcome.failures
    assert "tts_engine" in outcome.failures[0]


def test_probe_refuses_engine_only_breakage(tmp_path):
    """Mirror image: only the engine path breaks (exit 4) while the bridge
    check still passes, and the probe reports exactly that one failure."""
    stub_src, stub_lib = _stub_trees(tmp_path)
    shim = _shim_python_rule(
        tmp_path, 'case "$2" in *agent_tts.fallback*) exit 4;; esac'
    )

    outcome = probe_engine(shim, engine_src=stub_src, host_lib=stub_lib)
    assert not outcome.ok
    assert len(outcome.failures) == 1, outcome.failures
    assert "agent_tts.fallback" in outcome.failures[0]


def test_probe_rejects_a_missing_interpreter(tmp_path):
    """A nonexistent interpreter binary is a probe failure, not a crash."""
    missing = tmp_path / "nowhere" / "python"
    outcome = probe_engine(missing)
    assert not outcome.ok
    assert "failed to run" in "\n".join(outcome.failures)
