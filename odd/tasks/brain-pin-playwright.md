# FIX-PW-PIN — Pin the Playwright version of the Herdr Brain test environment

Objective: stop the Playwright version drift between checkouts (main venv
1.63.0 vs fresh worktrees 1.65.3) by pinning an exact Playwright version in
the `dev` extra of `hosts/herdr/brain/pyproject.toml`, with a fail-closed
regression test asserting both the declaration and the installed version.
Operator request (verbatim, tracker task `74871c40`): «Brain: fijar la
version de playwright entre checkouts (main venv 1.63.0 vs worktrees
frescos 1.65.3; pytest-playwright flota en >=0.5,<0.8)». Branch
`fix/pin-playwright` (base `main` @ `b7ab3d4`). Delivery: work-unit commits
on the branch (no push/PR/merge). Test runner: unit/API, browser and e2e
`uv run --extra dev python -m pytest` in separate processes from
`hosts/herdr/brain/`; JS `node --test tests/js/`.

## Specs

- S1: exact operator request, verbatim: «Brain: fijar la version de
  playwright entre checkouts (main venv 1.63.0 vs worktrees frescos
  1.65.3; pytest-playwright flota en >=0.5,<0.8)».
- S2 (default D1): pin target `playwright==1.65.3` — the version fresh
  checkouts resolved on 2026-12-09 and the one the full browser suite is
  recorded green on in a fresh environment. No other version without
  lead approval.
- S3 (default D2): minimal change — the pin goes into the `dev` extra of
  `hosts/herdr/brain/pyproject.toml`; `pytest-playwright>=0.5,<0.8` and
  every other requirement stay unchanged.
- S4 (default D3): regression test `hosts/herdr/brain/tests/
  test_dependency_pins.py` asserting (a) the `dev` extra declares an
  exact `playwright==X.Y.Z` requirement and (b) the Playwright installed
  in the running test environment equals that version. RED against the
  unmodified `pyproject.toml` (assertion failure, not missing-file) and
  GREEN after the change. Style follows the fail-closed pin pattern of
  `EXPECTED_DIGESTS` + completeness assertion in
  `tests/browser/test_karaoke_harness.py` without importing browser
  harness code into a unit test.
- S5 (default D4): `hosts/herdr/brain/README.md` updated only if setup
  instructions need to mention the pinned version or the browser install
  step.
- S6 (default D5): out of scope — other dependency pins, `engine/`, the
  plugin, CI edits, the main checkout environment.
- S7: differential check — resolved dependency set recorded BEFORE the
  pin (fresh first sync) and AFTER; only `playwright` may differ; any
  other change is explained in `## Log`.

## Tasks

- T0 (docs): this document; decision recorded before implementing.
  Route: inline. Commit: (this commit). ✅
- T1 (S4): RED test `tests/test_dependency_pins.py` against the
  unmodified `pyproject.toml`. Route: inline. RED OBSERVED:
  `test_dev_extra_declares_expected_pins` FAILED with
  `AssertionError: dev extra drifted from EXPECTED_DEV_PINS` (assertion
  failure, not missing-file; 1 failed, 1 passed). Commit: (with T2). ✅
- T2 (S1, S2, S3, S5): pin `playwright==1.65.3` in the `dev` extra
  (multi-line list, `pytest-playwright` range untouched); README setup
  section now documents the browser-install step for browser/e2e tests
  (`bootstrap.sh` installs no browsers and README never did — with a
  hard pin this becomes a real setup step); test GREEN (2 passed).
  Differential freeze before/after: IDENTICAL resolution (the fresh
  environment already resolved playwright 1.65.3; the pin constrains
  future resolutions — no other package changed). Note: `playwright
  install chromium` downloaded headed `chromium-1255` (199.3 MiB, NOT
  cached); `chromium_headless_shell-1255` + `ffmpeg-1013` were already
  cached, and the browser suite runs headless. Route: inline. Commit:
  `7cf40d1`. ✅
- T3: verification suites (all from `hosts/herdr/brain/`, own
  processes): focused pin test → **2 passed** (GREEN); unit/API →
  **5323 passed, 1 warning** (0 failed); JS `node --test tests/js/` →
  **927 pass / 0 fail**; full browser suite → **534 passed, 6 skipped,
  0 failed** in 19:53 (chromium 159.0.8154.6, build 1255); e2e →
  **4 failed, 28 passed** — the 4 failures
  (`test_m4_fallback.py::test_fake_providers_e2e[chromium]`,
  `test_cancel_during_fallback_zero_further_attempts[chromium]`,
  `test_no_duplicate_submissions[chromium]`,
  `test_m3_pending.py::test_kill9_host_pending_recovers_uncertain_no_replay`)
  were REPRODUCED IDENTICALLY on base `b7ab3d4` in a scratch worktree
  (`pwpin-base-verify`, fresh env, unmodified pyproject; removed after)
  → pre-existing environmental, unrelated to the pin; version probe →
  **1.65.3**; `git status --short` → empty. Route: inline. ✅
- T4: independent verifier `pwpin-v` (read-only, dispatched by the
  LEAD) → **VERDICT: PASS**, verified at `14f0d5a`. Per `S#`: S1 PASS
  (operator request byte-compared verbatim), S2 PASS (pin present,
  probe 1.65.3), S3 PASS (single-hunk pyproject diff, other reqs
  unchanged vs base), S4 PASS (RED by assertion, GREEN after pin;
  mutants M1-M4 all caught: base RED 1 failed/1 passed; base+pin 2
  passed; pin mutated to `==1.63.0` → 2 failed; mutated to `>=1.65` →
  1 failed), S5 PASS (README +8 lines justified: bootstrap.sh installs
  no browsers), S6 PASS (ROADMAP/static/ci.yml/engine all 0 changed),
  S7 PASS (freeze diff clean, corroborated by fresh verifier syncs).
  Runs D1-D7 green except e2e **4 failed / 28 passed**; full browser
  **534 passed / 6 skipped / 0 failed**; unit/API 5323; JS 927.
  e2e characterization case (2): the same 4 e2e tests fail on base
  with Playwright 1.65.3 AND with 1.63.0 → NOT caused by the pin.
  Advisory 1 (timestamp/T2 fixed in this commit) applied; advisory 2:
  guard test kept as-is (KEEP). Status: DONE. ✅

## Log

- L1 (2026-12-09, operator, verbatim): «Brain: fijar la version de
  playwright entre checkouts (main venv 1.63.0 vs worktrees frescos
  1.65.3; pytest-playwright flota en >=0.5,<0.8)» — accepted with
  defaults D1-D5; implement and verify without separate approval.
- L2 (2026-12-09 18:59 CET): fresh `uv sync --extra dev` in this worktree
  (branch `fix/pin-playwright` @ `b7ab3d4`, unmodified pyproject)
  resolved `playwright==1.65.3`, `pytest-playwright==0.7.2`,
  `pytest==9.2.0`; full freeze (58 packages) saved to
  `/tmp/opencode/pwpin/freeze-before.txt`. Matches the lead's recorded
  fact (fresh worktrees 1.65.3). Note: pytest resolves 9.2.0 here vs
  9.1.1 in the main venv — pytest is not in this unit's scope (S6).
- L3 (2026-12-09 20:50 CET): verifier `pwpin-v` verdict **PASS** on all
  of S1-S7, verified at `14f0d5a` (full text:
  `/tmp/opencode/pwpin-v/VERDICT.md`, summary in T4). e2e failures are
  version-independent environmental (fail on base with 1.65.3 and with
  1.63.0). Unit closed; follow-up candidates below stay OUT of this
  unit's scope (S6).
- L4 (follow-up candidates, outside scope): (a) pytest drift — fresh
  environments resolve 9.2.0 vs 9.1.1 in the main venv; candidate for a
  wider pin pass. (b) the 4 pre-existing e2e failures
  (test_m4_fallback x3 [chromium], test_m3_pending kill9) fail on base
  regardless of the pinned Playwright version; worth separate
  investigation. Precision note: the worker's T3 "REPRODUCED
  IDENTICALLY on base" holds at TEST-ID level; at assertion level 3 of
  4 show byte-identical signatures across the verifier's three e2e runs
  while `test_kill9_host_pending_recovers_uncertain_no_replay` trips
  EITHER `the tick exited before the claim could be observed`
  (test_m3_pending.py:1014) OR `the tick exited before the enqueue
  landed` (:1026) depending on the run — a kill-race flake stable in
  failing, variable in which guard fires.

Risk: item 5 (dependencies / test environment) — the pin changes the
dev dependency contract every checkout and CI resolves; agreed with the
lead's assessment.

## Signed completion

- Fecha: 2026-12-09 20:50 CET (implementation signed off at commit
  `14f0d5a`, created 2026-12-09 19:41:19 +0100)
- Archivos/Commit: `hosts/herdr/brain/pyproject.toml`,
  `hosts/herdr/brain/tests/test_dependency_pins.py`,
  `hosts/herdr/brain/README.md` → `7cf40d1`; ODD doc → `8e54e30`,
  `14f0d5a` (+ this docs commit with the verifier verdict).
- Verificación: see T3 and T4 — every `## Verification` command has an
  observed result (worker) independently reproduced (verifier D1-D7,
  M1-M4); e2e failures pre-existing and version-independent
  (characterization case 2, scratch worktrees removed).
- Estado/Bloqueos: CLOSED — verifier PASS, no blockers. Known gaps (all
  out of scope per S6): the 4 pre-existing e2e failures and the pytest
  9.2.0/9.1.1 drift (L4 follow-up candidates). Moving tracker task
  `74871c40` to done is the operator's decision.
