# PC-02 e2e-fix — fail fast when the e2e engine interpreter is unusable

Objective: gate the e2e engine subprocesses on a real import probe of
`ENGINE_PY`, failing in seconds with an actionable provisioning message
instead of 45 s timeouts; keep provisioned/CI behaviour unchanged (32/32).
Branch `fix/pc-02-e2e-fix` (base `main` @ `d4672ce`), worktree
`agent-tts-worktrees/pc-02-e2e-fix`. Delivery: single commit, test-harness
only. Test runner: from `hosts/herdr/brain/`,
`uv run --extra dev python -m pytest tests/e2e -q -p no:cacheprovider`.

## Specs

- S1: When the interpreter chosen as `ENGINE_PY` cannot import what the
  e2e tests need (at least `agent_tts.fallback` and the `tts_engine`
  bridge path), the affected e2e tests fail FAST (seconds, not 45 s) with
  one actionable message naming the missing interpreter/modules and the
  exact provisioning command (e.g. `cd engine && uv sync --extra dev`,
  confirm the right extras yourself). No silent fallback to a broken
  interpreter.
- S2: When the interpreter can import them (provisioned `engine/.venv`, or
  CI's active interpreter with the engine installed), behaviour is
  unchanged: the full e2e suite stays 32/32.
- S3: Replace the insufficient `assert ENGINE_PY.exists()`
  (`test_m3_pending.py:949`) by the same probe; share ONE helper between
  both modules (e.g. a `conftest.py` fixture or a small helper module
  inside `tests/e2e/`), never two copies.

## Tasks

- T1 (S1, S3, inline): shared probe helper `tests/e2e/engine_probe.py`
  (ENGINE_PY resolution + two-subprocess import probe + actionable
  AssertionError), session fixture `engine_python` in `tests/e2e/conftest.py`,
  gate on `brain_m4` (covers the 3 m4 tests) and on the kill9 test
  (replaces `assert ENGINE_PY.exists()`); ENGINE_SRC/HOST_LIB_DIR/ENGINE_PY
  deduplicated into the helper. Commit: see Log L3.
- T2 (S1, inline): probe self-tests `tests/e2e/test_engine_probe.py`
  (broken interpreter → actionable failure; working interpreter → passes;
  missing interpreter → failure, not crash), stub-based, deterministic
  without an engine venv. Commit: see Log L3.
- T3 (S2, inline): evidence runs below + provisioning/unprovisioning of the
  worktree engine venv. Commit: see Log L3.

## Log

- L1 (verbatim, operator brief via lead, 2026-12-10): "S1. When the
  interpreter chosen as `ENGINE_PY` cannot import what the e2e tests need
  (at least `agent_tts.fallback` and the `tts_engine` bridge path), the
  affected e2e tests fail FAST (seconds, not 45 s) with one actionable
  message naming the missing interpreter/modules and the exact provisioning
  command (e.g. `cd engine && uv sync --extra dev`, confirm the right
  extras yourself). No silent fallback to a broken interpreter. S2. When
  the interpreter can import them (provisioned `engine/.venv`, or CI's
  active interpreter with the engine installed), behaviour is unchanged:
  the full e2e suite stays 32/32. S3. Replace the insufficient
  `assert ENGINE_PY.exists()` (`test_m3_pending.py:949`) by the same probe;
  share ONE helper between both modules (e.g. a `conftest.py` fixture or a
  small helper module inside `tests/e2e/`), never two copies."
- L2 (evidence, RED baseline, 2026-12-10 12:02 CET, no `engine/.venv`):
  `uv run --extra dev python -m pytest <the 4 tests> -q --durations=8` →
  **4 failed in 125.60 s**: test_fake_providers_e2e 45.04 s (wait_for_function
  timeout), test_cancel_during_fallback_zero_further_attempts 30.06 s,
  test_no_duplicate_submissions 45.03 s, kill9 tripped
  `test_m3_pending.py:1014` ("the tick exited before the claim could be
  observed: rc=1"). Matches PC-01 research exactly.
- L2b (evidence, TDD RED for the probe self-tests): before the helper
  existed, `pytest tests/e2e/test_engine_probe.py` → collection error
  `ModuleNotFoundError: No module named 'tests.e2e.engine_probe'`. After
  implementing the helper: **3 passed in 0.14 s**.
- L3 (implementation, commit `b8178b3`): one commit holding
  T1+T2+T3 (≈90 authored lines): new `engine_probe.py` + `test_engine_probe.py`;
  `conftest.py` gains the session fixture `engine_python` (probe runs once
  per session; the probe does one subprocess per real import path so a
  failed first import cannot poison the second via sys.modules);
  `brain_m4` and the kill9 test take the fixture; m3's
  `assert ENGINE_PY.exists()` removed (S3); `import sys` dropped from both
  test modules (only remaining use was the moved ENGINE_PY resolution).
  Provisioning command confirmed from `engine/pyproject.toml`: edge-tts and
  miniaudio are MAIN dependencies, so `cd engine && uv sync` (no extras)
  suffices for the e2e imports; the message says exactly that.
- L4 (evidence, S1 fast failure, no `engine/.venv`): same 4 tests →
  **4 errors in 0.16 s** (first run) / **0.32 s** (formal run after L5
  removal; wall ≈3 s incl. uv startup). The setup error message names the
  fallback interpreter, both failed import paths with their real errors
  (`ModuleNotFoundError: No module named 'edge_tts'`;
  `Error: Missing agent-tts or required dependencies (No module named
  'agent_tts'). Run scripts/bootstrap.sh`), the consequence, the command
  `cd engine && uv sync`, and the CI note (`pip install -e ../../../engine`
  from hosts/herdr/brain). No browser is launched at all.
- L5 (evidence, S2 provisioned): `cd engine && uv sync` (creates worktree
  `engine/.venv`, agent-tts 0.3.1 editable + edge-tts + miniaudio) → full
  e2e suite `uv run --extra dev python -m pytest tests/e2e -q` →
  **35 passed in 308.30 s** = 32 pre-existing + 3 new probe self-tests
  (the brief's "32/32" refers to the pre-existing set; the suite total
  grows by the 3 required probe self-tests).
- L6 (evidence, S2 CI shape simulated locally): with `engine/.venv` absent,
  `uv pip install --python .venv/bin/python -e ../../../engine` into the
  brain venv (CI's "engine installed into the active interpreter" shape;
  ENGINE_PY falls back to it) → the 4 tests **passed in 28.20 s**.
  Brain venv then restored: `uv pip uninstall agent-tts` +
  `uv sync --extra dev`; verified `import agent_tts` fails again in it.
- L7 (final state): `engine/.venv` re-provisioned; sanity run (3 self-tests
  + kill9) **4 passed in 0.54 s**. Ruff on the five touched files: the only
  finding introduced by this change (E402 mid-file import in conftest.py)
  was fixed by moving the import to the top; the 17 remaining findings are
  pre-existing conftest issues (mid-file imports, unused `dataclasses`,
  unused `socket`) — left untouched, out of scope.
- L8 (scratch/hygiene): test scratch stayed under the pytest default tmp
  dirs (no `mktemp -d` needed). Worktree-local untracked artifacts:
  `hosts/herdr/brain/.venv`, `hosts/herdr/brain/uv.lock`, `engine/.venv`,
  `engine/uv.lock` (all git-ignored). Main checkout untouched (C7);
  no service or file outside the zone touched. No venv deletion besides
  the brief-mandated `engine/.venv` removal in L6 (recreated after).

- L9 (2026-12-10, independent verifier e2efix-v: **PASS on b8178b3**, 0
  blockers; operator errors reproduced at baseline, 4 setup errors in
  0.16 s on the candidate, 35 passed provisioned). Factual correction
  required by the verifier: ``tts_engine.py``'s guarded ``agent_tts``
  import runs at MODULE-IMPORT time, NOT lazily — the pre-existing m3
  docstring said "lazy engine seam"; corrected there (this doc carried no
  such claim; PC-01's research doc still uses the same "lazy" phrasing and
  is the lead's file). Two durable partial-breakage probes added to
  ``test_engine_probe.py`` per the verifier: ``_shim_python_rule`` (shim
  applying a shell rule to ``$2``, the ``-c`` probe code, otherwise execs
  the real python) + ``_stub_trees`` (stub agent_tts/fallback +
  tts_engine, shared with the good-case test via refactor);
  ``test_probe_refuses_bridge_only_breakage`` (exit 3 on the tts_engine
  code → exactly 1 failure naming tts_engine) and
  ``test_probe_refuses_engine_only_breakage`` (exit 4 on the
  agent_tts.fallback code → exactly 1 failure naming agent_tts.fallback).
  Self-tests now 5; e2e suite total 37. Commit:
  `test(brain): pin verifier partial-breakage probes for the e2e engine gate (PC-02)`.

Risk: none — test-harness only, inside `hosts/herdr/brain/tests/e2e/**` +
this doc; the gated tests, their 32 sibling tests, the probe self-tests and
the simulated CI shape were all observed green.
