# P132-33a — Motor puro de Git Worktrees (`worktree_service.py`: plan read-only + create endurecido)

Objective: new self-contained hardened module `hosts/herdr/brain/src/herdr_brain/worktree_service.py` implementing approved Q18 — read-only `plan_worktree()` and hardened `create_worktree()` — with ZERO changes in `server.py` or `static/` (route wiring lands in Carril B `P132-33b`).
Branch: `feat/p132-33a-worktree-core` (base `main` @ post-Lote-1) · Delivery: work-unit commits on branch · Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` with PN-23 SANDBOX isolation (`mktemp -d` + `trap rm -rf`, never real HOME, never main checkout `.venv`).

## Specs (verbatim from brief P132-33a)

- **S1:** `plan_worktree` is 100% read-only (verified on real tmp git repo: zero files/dirs/branches created) and returns repo metadata, valid target path under `(a)` roots or `(b)` `<repo-parent>/<repo-name>-worktrees/<slug>`, or typed refusal reason.
- **S2:** Both `plan_worktree` and `create_worktree` reject with typed reasons: `..` in input, symlink escape, path outside `(a)∪(b)`, `/tmp`, path inside the repo itself, dot-segment under base, invalid branch name, and dangling symlink / foreign existing directory at target.
- **S3:** `create_worktree` creates a real git worktree on a new branch (argv-only, zero `shell=True`), and calling it a second time for the same already-finished target+branch returns `existed=True` without re-running `git worktree add`.
- **S4:** Simulated timeout / failure during `git worktree add` cleans up the partial checkout and newly created branch ONLY if created by this call (never deletes a pre-existing directory or branch).
- **S5:** Per-target in-flight lock rejects/serializes concurrent creates on the same target cleanly; all `test_worktree_service.py` and full unit/API tests pass in isolated `SANDBOX`.

Goal detail (from brief): plan resolves git repo (`git rev-parse --show-toplevel`, `default_branch`, `current_branch`, argv-only, `shell=False`, bounded timeout), validates branch via `git check-ref-format --branch`, computes target enforcing the Q18 Brain-native folder policy: allowed ONLY under (a) an existing configured root in `roots`, OR (b) `<repo-parent>/<repo-name>-worktrees/<slug>` where `<repo-parent>` is inside a configured root (CodeGraph sibling pattern). Hard refusals with typed error codes; existing children checked via `os.lstat` (dangling symlink counts as existing). `plan_worktree` NEVER creates directories, branches, or git state. `create_worktree` re-runs ALL validation before `git worktree add` (argv-only), holds a per-target in-flight lock, recovers half-done creates (`existed: True` when `git worktree list --porcelain` lists that exact finished worktree for this repo on that branch, via no symlink) without re-running add, and auto-cleans a timed-out/failed add (only the checkout/branch this call created: `git worktree remove --force --force` + `git branch -D` if created here). Collie oracle (read-only): `bridge/worktree-folder.ts`, `bridge/worktree-add.ts`.

## Allowed Edit Surface
- `hosts/herdr/brain/src/herdr_brain/worktree_service.py` (NEW)
- `hosts/herdr/brain/tests/test_worktree_service.py` (NEW)
- `odd/tasks/p132-33a-worktree-core.md`

## Tasks
- T1 (S1-S5, inline): RED — write `tests/test_worktree_service.py` (real tmp git repos in `tmp_path`); observe RED (module missing).
- T2 (S1-S5, inline): GREEN — implement `worktree_service.py`; observe GREEN on the new suite.
- T3 (S5, inline): Full Unit/API suite green with PN-23 SANDBOX isolation; lint n/a (ruff is engine-only).
- T4 (all, inline): Work-unit commits on `feat/p132-33a-worktree-core`; verifier verdict recorded here.

## Log
- L1: Operator approved `parity-132` and all 28 defaults (Q1–Q28) on 2026-12-19; briefs ARE the approved plan (source: `_COMMON.md`).
- L2 (2026-12-19): Design decisions (in-scope technical details, resolved from brief + Collie oracle):
  - Typed refusal codes: `worktree.repo_unavailable`, `worktree.invalid_branch`, `worktree.invalid_base`, `worktree.folder_invalid` (control chars / `..` / not absolute), `worktree.folder_missing`, `worktree.folder_link` (symlink in parent chain / link at target), `worktree.folder_tmp` (`/tmp`, `/var/tmp`), `worktree.folder_hidden` (dot-segment below base), `worktree.folder_in_repo`, `worktree.folder_outside_roots` (outside `(a)∪(b)`), `worktree.target_exists`, `worktree.create_failed`.
  - Git hardening argv-only: `-c core.hooksPath=/dev/null`, `-c credential.helper=`, `-c gc.auto=0`; env strips `GIT_*`, sets `GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0`; `--` before paths; `--no-track` on add; `shell=False` everywhere; bounded timeouts.
  - `create_worktree` mirrors Collie `worktree-add.ts`: per-target in-flight slot (wait → re-check → first outcome), half-done `existed: True` (same finished worktree via no symlink), timeout cleanup only when target was absent before this call.
  - Default target (no `parent`): `<repo-parent>/<repo-name>-worktrees/<slug>`; requires resolved repo-parent inside a configured root. Explicit `parent`: target `<parent>/<slug>`; requires resolved target inside a configured root (rule a). `slug` = Collie `branchSlug`.
  - `TMP_FORBIDDEN` constant (default `("/tmp", "/var/tmp")`, refused unconditionally). pytest's own `tmp_path` lives under `/tmp`, so the suite runs with an autouse fixture pointing `TMP_FORBIDDEN` at a sandbox prefix; `test_real_tmp_prefix_refused` pins the production default. Production semantics unchanged: `/tmp` is never a worktree home.
- L3 (2026-12-19): RED observed — `tests/test_worktree_service.py` fails with `ImportError: cannot import name 'worktree_service'` (T1, before implementation; 64 tests written first).
- L4 (2026-12-19): GREEN — `worktree_service.py` implemented (932 lines: plan read-only, hardened create, per-target `_Slot` in-flight lock, half-done `existed` recovery, timeout/half-registered cleanup, argv-only hardened git, typed refusal codes). 2 test-setup bugs fixed (bare repo init cwd, missing `extras/` dir). T2 done.
- L5 (2026-12-19): Refactor — empty-string roots guarded in `_containing_root` (would resolve to process cwd); `create_worktree` passes `target` through on plan refusals. Still green.
- L6 (2026-12-19): Verification evidence (all with PN-23 SANDBOX isolation, `mktemp -d` + trap, never real HOME, never main checkout `.venv`):
  - `tests/test_worktree_service.py`: 64 passed (RED→GREEN→refactor green).
  - Full Unit/API suite (`tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`): 6344 passed, 2 skipped in 221 s.
  - JS suite: not applicable (no JS/static change). Browser suite: not applicable (no served `static/` change). Lint: `ruff` is engine-only (brain `pyproject.toml` has no ruff dep/config).
  - Size note: module+tests ≈1750 lines — one coherent behavior (S1–S5 interlock: the same validation serves plan and create); splitting tests from code would break the test-with-behavior unit. The ~400-line guideline is advisory; kept as one atomic work unit plus the task-doc commit.
- L7 (2026-12-19): Verifier pending — to be recorded by lead's independent verifier.
