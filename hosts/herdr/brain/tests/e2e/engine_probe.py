"""Shared engine-interpreter gate for the voice-stack E2E harness (PC-02).

The E2E engine subprocesses (the M4 double host and the M3 pending CLI tick)
run under ``ENGINE_PY``: the worktree ``engine/.venv`` python when it exists,
otherwise the active interpreter (CI installs the engine into it — see
``.github/workflows/ci.yml``). A checkout whose chosen interpreter cannot
import the engine used to fail SLOWLY and misleadingly: the double host died
on ``import edge_tts`` before the first provider submit (45 s
``wait_for_function`` timeouts on an empty submit log), and the kill9 tick
exited rc=1 right after its claim. The probe below makes that state fail
FAST with one actionable message instead.

Every gated test asks the session ``engine_python`` fixture
(tests/e2e/conftest.py), which runs ``assert_engine_ready()`` once: one
subprocess per real import path, mirroring how each consumer actually
imports:

  1. the engine path: ``sys.path`` + worktree ``engine/src`` ->
     ``import agent_tts.fallback`` — what the M4 double host's
     ``_install_engine_seams()`` does (agent_tts from the WORKTREE source,
     edge_tts from the interpreter);
  2. the bridge path: ``sys.path`` + host ``lib/`` -> ``import tts_engine``
     — what the M3 pending CLI does under ``PYTHONPATH=host lib`` (the
     engine seam must come from the interpreter's OWN environment: the
     engine venv's editable install, or CI's ``pip install -e`` engine).

A passing probe proves both consumers can import; a failing one raises an
``AssertionError`` naming the interpreter, each failed import and the exact
provisioning command. The fallback resolution itself is unchanged — CI's
active-interpreter shape keeps working (S2); the probe only makes a broken
shape loud.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Worktree locations resolved from THIS file so every probe matches the
# REAL production files of this checkout, never an install.
REPO_ROOT = Path(__file__).resolve().parents[5]
ENGINE_SRC = REPO_ROOT / "engine" / "src"
HOST_LIB_DIR = REPO_ROOT / "hosts" / "herdr" / "tts-plugin" / "lib"
_ENGINE_VENV_PY = REPO_ROOT / "engine" / ".venv" / "bin" / "python"
# Local checkouts have the engine venv; CI installs the engine into the
# active interpreter instead (see .github/workflows/ci.yml), so fall back
# to it. The probe is what keeps that fallback from being silent.
ENGINE_PY = _ENGINE_VENV_PY if _ENGINE_VENV_PY.exists() else Path(sys.executable)

#: Local provisioning command for a worktree engine venv. The engine's
#: third-party imports needed here (edge-tts, miniaudio) are MAIN
#: dependencies of the agent-tts project, so plain ``uv sync`` suffices.
ENGINE_SYNC_COMMAND = "cd engine && uv sync"
_CI_INSTALL_NOTE = (
    "CI instead installs the engine into the active interpreter "
    "(pip install -e ../../../engine from hosts/herdr/brain; see "
    ".github/workflows/ci.yml)"
)

_PROBE_TIMEOUT_S = 30.0

# One import per subprocess: a failed first import must never poison the
# second check through partially-initialized modules in sys.modules.
_ENGINE_IMPORT_CODE = (
    "import sys; sys.path.insert(0, {src!r}); import agent_tts.fallback"
)
_BRIDGE_IMPORT_CODE = (
    "import sys; sys.path.insert(0, {lib!r}); import tts_engine"
)


@dataclass(frozen=True)
class EngineProbeOutcome:
    """Result of probing one interpreter against both real import paths."""

    ok: bool
    failures: tuple[str, ...]


def _run_import_probe(python: Path, code: str) -> str | None:
    """Run one ``python -c`` import probe. None = importable, else detail."""
    try:
        proc = subprocess.run(
            [str(python), "-c", code],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_S,
        )
    except OSError as exc:
        return f"the interpreter itself failed to run ({type(exc).__name__}: {exc})"
    except subprocess.TimeoutExpired:
        return f"the interpreter did not answer within {_PROBE_TIMEOUT_S:.0f} s"
    if proc.returncode == 0:
        return None
    lines = [
        line
        for line in (proc.stderr or proc.stdout or "").strip().splitlines()
        if line.strip()
    ]
    detail = lines[-1] if lines else f"exit code {proc.returncode}"
    return f"exit {proc.returncode}: {detail}"


def probe_engine(
    python: Path = ENGINE_PY,
    *,
    engine_src: Path = ENGINE_SRC,
    host_lib: Path = HOST_LIB_DIR,
) -> EngineProbeOutcome:
    """Probe ``python`` against both real engine import paths.

    Returns an ``EngineProbeOutcome``; never raises. ``assert_engine_ready``
    turns a failing outcome into the actionable gate message.
    """
    failures = []
    engine_detail = _run_import_probe(
        python, _ENGINE_IMPORT_CODE.format(src=str(engine_src))
    )
    if engine_detail is not None:
        failures.append(
            "engine import path (sys.path + "
            f"{engine_src} -> import agent_tts.fallback): {engine_detail}"
        )
    bridge_detail = _run_import_probe(
        python, _BRIDGE_IMPORT_CODE.format(lib=str(host_lib))
    )
    if bridge_detail is not None:
        failures.append(
            "host bridge path (sys.path + "
            f"{host_lib} -> import tts_engine): {bridge_detail}"
        )
    return EngineProbeOutcome(ok=not failures, failures=tuple(failures))


def assert_engine_ready(python: Path = ENGINE_PY) -> None:
    """Fail fast with one actionable message when ``python`` cannot import
    what the e2e engine subprocesses need."""
    outcome = probe_engine(python)
    if outcome.ok:
        return
    raise AssertionError(
        "\n".join(
            [
                f"the e2e engine interpreter cannot import the engine: {python}",
                *[f"  - {failure}" for failure in outcome.failures],
                "The engine subprocesses would die on import (45 s"
                " wait_for_function timeouts on an empty submit log; the kill9"
                " tick rc=1 right after its claim).",
                f"Provision a worktree engine venv with:  {ENGINE_SYNC_COMMAND}",
                f"({_CI_INSTALL_NOTE})",
            ]
        )
    )
