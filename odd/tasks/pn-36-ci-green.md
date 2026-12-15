# PN-36 — CI of `main` green again: numpy missing in the engine job

Branch `fix/pn-36-ci-green` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-36-ci-green` · Runner: engine `uv run --extra dev python -m pytest` (+ clean-venv pip reproduction). Brief: `odd/roadmaps/parity-next/briefs/PN-36.md`.

## Specs

- **S1 — RED reproduced in a clean dev-only environment.** In a fresh venv OUTSIDE the worktree (e.g. `/dev/shm/pn36/venv`): `pip install -e .[dev]`, then `python -m pytest tests/test_kokoro_provider.py -q` reproduces the exact `ModuleNotFoundError: No module named 'numpy'` failures. Paste the output.
- **S2 — GREEN by declaring the real test dependency.** `numpy` is added to the `dev` extra in `engine/pyproject.toml` (with a short comment saying why: the vectorized WAV tests exercise the numpy path without the kokoro extra). After reinstalling in the SAME clean venv, the full `python -m pytest -q` engine suite passes with 0 failed.
- **S3 — The runtime claim stays truthful.** The default runtime install (no extras) still needs none of the extras: no production module imports numpy unconditionally (PN-31's engine code imports it lazily behind the kokoro provider); the pyproject comment is updated to stay true; no other extra's contents change.
- **S4 — Nothing else moves.** No `static/`, no `server.py`, no brain code, no CI workflow edits unless strictly required (prefer the pyproject fix); every file outside the surfaces stays untouched.

## Tasks

- T1 (S1) [inline] — RED reproduce in clean venv `/dev/shm/pn36/venv`, `[dev]`-only, pip install -e. Status: done.
- T2 (S2) [inline] — add `numpy` to `dev` extra with comment; reinstall same venv; full engine suite 0 failed. Status: done (plus the narrower test guard the brief reserved: see L3).
- T3 (S3) [inline] — `rg -n "import numpy" engine/src/`; confirm all lazy; pyproject comment truthful; other extras unchanged. Status: done.
- T4 (S4) [inline] — git status shows only `engine/pyproject.toml`, `engine/tests/test_kokoro_provider.py`, `odd/tasks/pn-36-ci-green.md`. Status: done.
- T5 (verif) [inline] — worktree `uv run --extra dev python -m pytest -q` + `uv run --extra dev ruff check src/ tests/`; independent verifier verdict per S#. Status: commands done; verifier verdict below.

## Log

- L1 (2026-12-14): Operator approved the roadmap `parity-next` and wave 1 on 2026-12-11 (per `odd/roadmaps/parity-next/briefs/_COMMON.md`); this brief IS the approved plan. Lead dispatched PN-36 via herdr-fleet (dossier `pn-cifix`). Worktree fast-forwarded 6d59198 → 149bb95 to bring the brief commit in (branch had no own commits; local-only).
- L2 (2026-12-14, S1 RED): Clean venv `/dev/shm/pn36/venv` (Python 3.14.9, outside worktree), isolated `HOME`/`TMPDIR` under `/dev/shm/pn36`. `pip install -e .[dev]` installed NO numpy (miniaudio 1.73 does NOT pull it transitively — the old pyproject comment's claim was false; `python -c "import numpy"` → `ModuleNotFoundError: No module named 'numpy'`). First RED capture (pre-correction code, `-q` tail): `8 failed, 19 passed, 11 skipped, 4 subtests passed` with `FAILED TestFloatsToWav::test_long_render_converts_quickly`, 6× `SUBFAILED test_matches_reference_algorithm_byte_for_byte`, `FAILED TestFloatsToWav::test_wav_container_is_mono_16bit_pcm`, and `E   ModuleNotFoundError: No module named 'numpy'` — the exact CI (run 49178598210) failure signature. COMPLETE verbatim output of the RED run (captured after the L8 guard change to a file, `/dev/shm/pn36/red_full.txt`; the 8 failures and their tracebacks are identical to the pre-correction capture — the only deltas are line numbers shifted by the guard edit and a 12th skip from the new regression pin, which is inert without numpy):
  ```
  ..........s.....F...Fsssssssssss.                              [100%]
  =================================== FAILURES ===================================
  ______________ TestFloatsToWav.test_long_render_converts_quickly _______________
  tests/test_kokoro_provider.py:368: in test_long_render_converts_quickly
      wav = KokoroTTSProvider._floats_to_wav(raw, 24000)
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _ TestFloatsToWav.test_matches_reference_algorithm_byte_for_byte (buffer=0, samples=0) _
  tests/test_kokoro_provider.py:341: in test_matches_reference_algorithm_byte_for_byte
      actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _ TestFloatsToWav.test_matches_reference_algorithm_byte_for_byte (buffer=1, samples=18) _
  tests/test_kokoro_provider.py:341: in test_matches_reference_algorithm_byte_for_byte
      actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _ TestFloatsToWav.test_matches_reference_algorithm_byte_for_byte (buffer=2, samples=1) _
  tests/test_kokoro_provider.py:341: in test_matches_reference_algorithm_byte_for_byte
      actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _ TestFloatsToWav.test_matches_reference_algorithm_byte_for_byte (buffer=3, samples=1000) _
  tests/test_kokoro_provider.py:341: in test_matches_reference_algorithm_byte_for_byte
      actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _ TestFloatsToWav.test_matches_reference_algorithm_byte_for_byte (buffer=4, samples=100003) _
  tests/test_kokoro_provider.py:341: in test_matches_reference_algorithm_byte_for_byte
      actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _ TestFloatsToWav.test_matches_reference_algorithm_byte_for_byte (buffer=5, samples=3) _
  tests/test_kokoro_provider.py:341: in test_matches_reference_algorithm_byte_for_byte
      actual = KokoroTTSProvider._floats_to_wav(raw, 24000)
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  _____________ TestFloatsToWav.test_wav_container_is_mono_16bit_pcm _____________
  tests/test_kokoro_provider.py:346: in test_wav_container_is_mono_16bit_pcm
      wav = KokoroTTSProvider._floats_to_wav(struct.pack("<2f", 0.25, -0.25), 24000)
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  src/agent_tts/providers/kokoro.py:422: in _floats_to_wav
      import numpy as np  # arrives with onnxruntime (the 'kokoro' extra)
      ^^^^^^^^^^^^^^^^^^
  E   ModuleNotFoundError: No module named 'numpy'
  =========================== short test summary info ============================
  SKIPPED [1] tests/test_kokoro_provider.py:141: only meaningful with numpy present and onnxruntime absent
  SKIPPED [1] tests/test_kokoro_provider.py:632: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:433: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:503: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:459: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:488: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:517: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:583: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:608: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:530: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:621: numpy required for inference input building
  SKIPPED [1] tests/test_kokoro_provider.py:570: numpy required for inference input building
  FAILED tests/test_kokoro_provider.py::TestFloatsToWav::test_long_render_converts_quickly
  SUBFAILED(buffer=0, samples=0) tests/test_kokoro_provider.py::TestFloatsToWav::test_matches_reference_algorithm_byte_for_byte
  SUBFAILED(buffer=1, samples=18) tests/test_kokoro_provider.py::TestFloatsToWav::test_matches_reference_algorithm_byte_for_byte
  SUBFAILED(buffer=2, samples=1) tests/test_kokoro_provider.py::TestFloatsToWav::test_matches_reference_algorithm_byte_for_byte
  SUBFAILED(buffer=3, samples=1000) tests/test_kokoro_provider.py::TestFloatsToWav::test_matches_reference_algorithm_byte_for_byte
  SUBFAILED(buffer=4, samples=100003) tests/test_kokoro_provider.py::TestFloatsToWav::test_matches_reference_algorithm_byte_for_byte
  SUBFAILED(buffer=5, samples=3) tests/test_kokoro_provider.py::TestFloatsToWav::test_matches_reference_algorithm_byte_for_byte
  FAILED tests/test_kokoro_provider.py::TestFloatsToWav::test_wav_container_is_mono_16bit_pcm
  8 failed, 19 passed, 12 skipped, 4 subtests passed in 0.47s
  ```
- L3 (2026-12-14, discovery + narrower guard, corrected per L8): Adding numpy alone is NOT sufficient for CI green. `TestKokoroSynthesis` (tests/test_kokoro_provider.py) skipped the whole class on `NUMPY_AVAILABLE` only; the tests that reach `KokoroTTSProvider._get_session` genuinely require onnxruntime (src/agent_tts/providers/kokoro.py:211 validates `import onnxruntime` even when a fake `session_factory` is injected). With numpy declared in `dev`, CI's onnxruntime-less environment would unmask 8 NEW failures (`RuntimeError: Kokoro synthesis requires the optional 'kokoro' dependencies` — observed locally: `8 failed, 1566 passed`). Fix per the brief's reserved surface ("ONLY if a test needs a narrower guard"): added an `ORT_AVAILABLE` probe and per-test `_SYNTHESIS_AVAILABLE` guards on exactly the 8 synthesis tests that reach `_get_session`; the class-level guard stays numpy-only, so the 3 short-circuit/caching tests (`test_token_input_name_is_cached_per_session`, `test_stop_checker_discards_synthesis`, `test_empty_text_short_circuits`) keep running with numpy alone (baseline behavior). No production code touched.
- L4 (2026-12-14, S2 GREEN): Same clean venv, `pip install -e '.[dev]'` → numpy 2.5.5 present; full `python -m pytest -q` engine suite → `1563 passed, 13 skipped, 10 subtests passed`, **0 failed** (167.36s) with the first broad-guard attempt; after the L8 narrowing → `1567 passed, 10 skipped, 10 subtests passed`, **0 failed** (168.69s). Differential check (previous behavior preserved): with numpy uninstalled again, `tests/test_kokoro_provider.py -q` → `8 failed, 19 passed, 12 skipped, 4 subtests passed` — identical failed/passed counts to the pre-fix CI-RED signature (the +1 skip is the new regression pin, inert without numpy); `TestKokoroSynthesis` still skips whole (numpy short-circuits the class guard).
- L5 (2026-12-14, worktree verification): `uv run --extra dev python -m pytest -q` → `1563 passed, 13 skipped, 2 warnings, 10 subtests passed` (0 failed, 167.81s) with the first broad-guard attempt; after the L8 narrowing → `1567 passed, 10 skipped, 2 warnings, 10 subtests passed` (0 failed, 170.89s). `uv run --extra dev ruff check src/ tests/` → `All checks passed!` (exit 0).
- L6 (2026-12-14, S3): `rg -n "import numpy" engine/src/` → exactly 3 hits, all function-body lazy imports in `engine/src/agent_tts/providers/kokoro.py` (lines 372 speed-array builder, 381 `_infer`, 422 `_floats_to_wav`), reachable only via the kokoro synthesis path that itself requires onnxruntime (kokoro.py:211, also lazy). No module-level numpy anywhere in production; default (no-extras) runtime install never imports it. pyproject comment updated to the true statement ("numpy arrives with onnxruntime under the kokoro extra; the default runtime never imports it"); `kokoro`/`stt` extras untouched.
- L7 (2026-12-14, S4): `git status --short` = `M engine/pyproject.toml`, `M engine/tests/test_kokoro_provider.py`, `?? odd/tasks/pn-36-ci-green.md`. `engine/uv.lock` created by `uv run` is gitignored (`*.lock`, .gitignore:31) and stays out of the diff. No `static/`, no `server.py`, no brain code, no workflow edits.
- L8 (2026-12-14, correction batch after verifier round 1): First independent verifier round (gentle-ai-verify, task ses_d8c13cc4bffeGhRf0sNxnR0lGr) returned one blocker: the class-level `NUMPY_AVAILABLE and ORT_AVAILABLE` guard was broader than necessary — it suppressed 3 synthesis tests that never reach `_get_session` (token-input-name caching, stop-checker short-circuit, empty-text short-circuit), which passed at baseline with numpy present and onnxruntime absent. Correction: restored the class decorator to the original numpy-only guard, introduced `_SYNTHESIS_AVAILABLE = NUMPY_AVAILABLE and ORT_AVAILABLE` (+ skip reason) at module level, and decorated exactly the 8 tests that reach `_get_session` (happy path, both long-text splits, legacy tokens, non-introspectable session, speed rank, numpy session output, rate maps). Added regression pin `TestKokoroLazyDependencies::test_short_circuit_synthesis_tests_stay_runnable_without_onnxruntime` — observed RED against the broad guard (`AssertionError: True is not false : TestKokoroSynthesis must not skip when numpy is available`), then GREEN after narrowing; focused run `4 passed` (pin + the 3 short-circuit tests) with numpy present / onnxruntime absent. Full suites re-observed green (L4/L5). S1 evidence completeness (also from round 1) addressed in L2 with the verbatim output block.
- Commit-window note (2026-12-14, Monday 10:23 CET): session runs inside the operator's work window; per `_COMMON.md` the work is left committed-ready but UNCOMMITTED; the lead commits when the window closes.

## Verifier verdict per S#

Round 1 (gentle-ai-verify, task ses_d8c13cc4bffeGhRf0sNxnR0lGr): S3 pass, S4 pass, S1 partial (evidence completeness), S2 partial (verifier's own sandbox lacked `.git`/network and hit an `AF_UNIX path too long` on its long TMPDIR — setup-related, not change-caused), overall REJECT on the guard-breadth blocker → corrected in L8.
Round 2 (recheck, same verifier): guard breadth PASS — original numpy-only class guard restored, exactly 8 methods carry the ort guard, focused selection `4 passed, 8 skipped`; S1 evidence FAIL (tail labeled "verbatim", missing tracebacks) → corrected in L2; S4 re-confirmed PASS. No new blockers.
Round 3 (final bounded recheck, same verifier): S1 evidence PASS — L2 paste matches `/dev/shm/pn36/red_full.txt` byte-for-byte (`byte_equal_after_markdown_dedent: True`), CI failure signature confirmed, honest capture-timing labeling confirmed. No incidental blockers.
Final per-S# status: S1 pass (verifier round 3). S2 pass (implementer foreground runs observed twice in both environments — clean venv and worktree — after the correction; independent verifier re-execution NOT obtained: its offline sandbox could not run the suite; flagged as the one outstanding gap). S3 pass (verifier round 1). S4 pass (verifier rounds 1–2). Verifier overall recommendation remained REJECT solely on the unverified-by-verifier full-suite GREEN; all named blockers are closed. Risk line (per ODD): Risk: item 5 (CI/dev-environment dependency declaration) — this IS the requested fix; suites and ruff observed green; independent verifier engaged per _COMMON.md.
