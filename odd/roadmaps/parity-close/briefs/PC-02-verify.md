## Context

Verify milestone **PC-02 `e2e-fix`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: a fix for a failure the operator reported (test harness only).
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-02-e2e-fix`, branch `fix/pc-02-e2e-fix` @ `b8178b3`. Baseline: `55a6519`.
- Feature document: `odd/tasks/pc-02-e2e-fix.md` (read ALL, including `## Log`). Writer's brief: `odd/roadmaps/parity-close/briefs/PC-02.md`; root cause: `odd/roadmaps/parity-close/research/PC-01-e2e.md` (main checkout, read-only).
- Operator's failing command (authorized for you, verbatim tests): from `hosts/herdr/brain/`, `uv run --extra dev python -m pytest "tests/e2e/test_m4_fallback.py::test_fake_providers_e2e[chromium]" "tests/e2e/test_m4_fallback.py::test_cancel_during_fallback_zero_further_attempts[chromium]" "tests/e2e/test_m4_fallback.py::test_no_duplicate_submissions[chromium]" tests/e2e/test_m3_pending.py::test_kill9_host_pending_recovers_uncertain_no_replay`. Operator's error text: `Page.wait_for_function: Timeout 45000ms exceeded`, `submit evidence never satisfied`; kill9 trips `test_m3_pending.py:1014` or `:1026`.

## What to probe

1. In a baseline scratch WITHOUT `engine/.venv`: the operator's command reproduces the operator's errors (slow failure). In a candidate scratch WITHOUT `engine/.venv`: the same command fails in seconds with an actionable message (interpreter, failed imports, provisioning command).
2. Candidate WITH an engine interpreter: copy `engine/.venv` from the writer's worktree into your candidate scratch (its editable `.pth` points at the writer's `engine/src`, unchanged by this change; set `PYTHONPATH` for brain src as usual): the 4 tests pass, and the full e2e suite passes (35 = 32 + 3 probe self-tests).
3. The probe really detects breakage: an interpreter that imports `agent_tts` but not `edge_tts`, or one missing only the `tts_engine` bridge path, is refused (use stub interpreters/sys.path tricks in scratch, no installs).
4. CI shape: with `engine/.venv` absent, `ENGINE_PY` still falls back to `sys.executable` and passes when that interpreter can import the engine (reason from `.github/workflows/ci.yml` + code; run it only if you can without installs, else mark unverified with the exact command).
5. Only one shared helper (no duplicated probe logic); zone respected (`tests/e2e/**` + its ODD doc only).
