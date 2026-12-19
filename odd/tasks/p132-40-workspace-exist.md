# P132-40 — `workspace.py::existing_paths` fail-closed (base de `POST /workspace/exist`)

Objective: additive `MAX_EXIST_PATHS` + `existing_paths()` helper in `hosts/herdr/brain/src/herdr_brain/workspace.py`, reusing the existing containment machinery (`_containment_error`, `_realpath_outside_error`), lstat nofollow final check, 0 bytes read. ZERO changes in `server.py` or `static/` (route registration deferred to Carril B).
Branch: `feat/p132-40-workspace-exist` (base `main` @ `e70b670e`) · Delivery: single work-unit commit on branch · Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` with PN-23 sandbox isolation.

## Specs (verbatim from brief P132-40)

- **S1:** Accepts ≤64 paths and returns deduplicated existing paths in requested order; `>64` paths raises `ValueError` (future HTTP 400).
- **S2:** Symlink anywhere in the path escaping the real workspace root returns absent (tested with real symlink outside root).
- **S3:** `..` traversal, absolute paths, empty strings, and NUL bytes return absent without raising.
- **S4:** Missing/non-existent/None workspace root or empty list returns `{"exists": []}` cleanly (never raises).
- **S5:** Only regular files and directories count as existing: a final symlink (`os.lstat` nofollow) or FIFO (`os.mkfifo`) returns absent.
- **S6:** Reads 0 bytes (verified with a spy/guard on `open` or chmod-000 unreadable file still reported as existing), and existing `tests/test_workspace*.py` suites stay 100% green.

Goal detail (from brief): Define `MAX_EXIST_PATHS = 64`; raise `ValueError` if `len(paths) > MAX_EXIST_PATHS`. Reuse `workspace.py`'s existing containment machinery (PN-30/PN-33). Final check via `os.lstat` (nofollow): a final symlink counts as ABSENT; only regular files (`stat.S_ISREG`) or directories (`stat.S_ISDIR`) count as existing (never FIFO/socket/device/symlink). Read 0 bytes (never `open()`). Deduplicate while preserving input order; return `{"exists": [...]}` returning the exact requested relative strings. If `root` is missing/invalid/unavailable or `paths` is empty, return `{"exists": []}` cleanly (never raise 500-style errors).

## Allowed Edit Surface
- `hosts/herdr/brain/src/herdr_brain/workspace.py` (ONLY additive `MAX_EXIST_PATHS` + `existing_paths()` helper; do NOT modify existing functions)
- `hosts/herdr/brain/tests/test_workspace_exist.py` (NEW)
- `odd/tasks/p132-40-workspace-exist.md`

## Tasks
- T1 (S1-S6, inline): RED — write `tests/test_workspace_exist.py` covering S1..S6; observe RED (ImportError/function missing).
- T2 (S1-S6, inline): GREEN — add `MAX_EXIST_PATHS` + `existing_paths()` (+ private `_path_exists_under`) to `workspace.py`; observe GREEN.
- T3 (S6, inline): Full `tests/test_workspace*.py` suites + full Unit/API suite green with PN-23 isolation.
- T4 (all, inline): Work-unit commit on `feat/p132-40-workspace-exist`; independent verifier verdict recorded here.

## Log
- L1: Operator approved `parity-132` and all 28 defaults (Q1–Q28) on 2026-12-19; briefs ARE the approved plan (source: `_COMMON.md`).
- L2 (2026-12-19): RED observed — new suite fails with `ImportError: cannot import name 'existing_paths'` (T1, before implementation).
- L3 (2026-12-19): GREEN — `existing_paths()` + `MAX_EXIST_PATHS` + private `_path_exists_under` added to `workspace.py` (additive only; existing functions untouched; `__all__` extended). T2 done.
- L4 (2026-12-19): Verification evidence (all with PN-23 SANDBOX isolation, `mktemp -d` + trap):
  - `tests/test_workspace_exist.py`: 26 passed (RED→GREEN).
  - `tests/test_workspace*.py` (all 5 files): 101 passed — characterization green, no regression.
  - Full Unit/API suite (`tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`): 6176 passed, 2 skipped in 213 s.
  - JS suite: not applicable (no JS/static change). Browser suite: not applicable (no served `static/` change).
  - Lint: `ruff` is engine-only (brain `pyproject.toml` has no ruff dep/config); not an applicable check.
- L5 (2026-12-19): Verifier pending — to be recorded by lead's independent verifier.
