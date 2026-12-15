# PN-37 — brain CI job runs a real tmux (precompiled 3.8.x, pinned checksum)

Objective: give the `brain-tests` CI job a pinned precompiled tmux ≥ 3.7 so `tests/test_mux_tmux_live.py` really runs (13 passed) instead of skipping on the runner's 3.6a. Branch `fix/pn-37-ci-tmux`, worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-37-ci-tmux`, base `main @ 4d8b7e9`. Runner: `python -m pytest` from `hosts/herdr/brain/` (uv-managed venv), isolation per `_COMMON.md`.

## Specs

- **S1 — The brain CI job gets a real tmux.** The brain job installs a precompiled tmux ≥ 3.7 (target: a known 3.8.x build) from a PINNED URL with a PINNED sha256 checksum, on PATH before the Python tests run. The source and checksum live as comments next to the step.
- **S2 — Supply-chain honesty, fail-closed.** A download or checksum mismatch fails the job loudly (set -e style; no silent fallback to the runner's 3.6). The version the tests actually see is asserted: if tmux < 3.7 still ends up on PATH, the job fails with an explicit message, never skips quietly.
- **S3 — The live suite runs for real.** With that tmux, `tests/test_mux_tmux_live.py` runs its live probes (expected: 13 passed per PN-27's table) — proven LOCALLY first: download the same build into your sandbox, put it on PATH, run the module, and paste the observed output (RED = skips on the runner's tmux; GREEN = 13 pass with the downloaded build).
- **S4 — Nothing else moves.** The engine job untouched; the live modules' version-gating logic untouched (they must keep skipping honestly on tmux < 3.7); no `src/` changes; every file outside the surfaces untouched.

## Tasks

- T1 (S3) — Choose the precompiled tmux 3.8.x build (stable pinned URL + sha256, source documented); download into `/dev/shm/pn37` sandbox and verify it runs. Route: inline. **DONE**
- T2 (S3) — Local RED→GREEN: module under a 3.6a `tmux` stub on PATH → skips (runner status quo); then with the downloaded build on PATH → 13 passed. Route: inline. **DONE**
- T3 (S1, S2) — Edit `.github/workflows/ci.yml` brain job: pinned download step with checksum fail-closed + noisy ≥ 3.7 version assertion, before the Python tests; source/checksum as step comments. Route: inline. **DONE**
- T4 (S1) — Validate workflow YAML (python yaml parse / actionlint) and re-read the diff for step order (install BEFORE tests). Route: inline. **DONE**
- T5 (S1, S2) — Docs: CI/testing section in `hosts/herdr/brain/README.md` or `docs/` notes the pinned tmux install. Route: inline. **DONE**
- T6 (S3, S4) — Focused + unit/API suite + JS tests under `_COMMON.md` isolation; live module run counts as S3 GREEN. Route: inline. **DONE**
- T7 (S1–S4) — Independent verifier over the diff; record verdict per S# here. Route: delegated (gentle-ai-verify, two rounds). **DONE — S1 Pass, S2 Pass, S3 Pass, S4 Met; runner-download/CI-green limits are the lead's**

## Chosen build (T1)

- **Source**: `tmux/tmux-builds` release `v3.8a` — the tmux project's own prebuilt repository, linked from the official tmux wiki ("Prebuilt tmux binaries are available from the tmux-builds repository"); assets built and uploaded by the tmux project's CI (`github-actions[bot]`), static musl linux-x86_64.
- **URL**: `https://github.com/tmux/tmux-builds/releases/download/v3.8a/tmux-3.8a-linux-x86_64.tar.gz` (tag-pinned, immutable release assets).
- **sha256**: `246a351ab97115f5ed73b76e34cf483e7fdfbee36ba0b1d2ccac6b3210b59c20` — computed from my own download and cross-checked byte-for-byte against the digest GitHub's release API reports for the asset. Binary answers `tmux 3.8a`; `file`: statically linked ELF x86-64.
- Rationale: official-source builds (best supply-chain trust), fully static (no glibc/libfus concerns on any runner image), single-binary tarball (trivial extraction), 3.8a is the current stable bug-fix line (2026-12-09) and exactly what PN-27's probe table validated live («3.7, 3.8 y 3.8a corren»).

## Verification log (commands → observed results)

Isolation for every pytest/JS run: `HOME`, `TMPDIR`, `HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` → `/dev/shm/pn37/iso` (scratch root `/dev/shm/pn37`, per dossier + `_COMMON.md`).

1. `curl -o … tmux-3.8a-linux-x86_64.tar.gz && sha256sum` → `246a351ab97115f5ed73b76e34cf483e7fdfbee36ba0b1d2ccac6b3210b59c20` (matches GitHub asset digest).
2. `/dev/shm/pn37/bin/tmux -V` → `tmux 3.8a`; `file` → statically linked.
3. **S3 RED**: with stub `/dev/shm/pn37/red-bin/tmux` (prints `tmux 3.6a`) first on PATH: `uv run --extra dev python -m pytest tests/test_mux_tmux_live.py -q -ra` → **`13 skipped in 0.04s`**, reasons: «tmux 3.6a on this host is older than the supported minimum 3.7: the PN-04 guard refuses every write fail-closed…» — exactly CI's current behavior.
4. **S3 GREEN**: with `/dev/shm/pn37/bin` first on PATH: `uv run --extra dev python -m pytest tests/test_mux_tmux_live.py -q` → **`13 passed in 13.49s`** with the downloaded 3.8a binary.
5. Version-assertion logic (the exact step script, run locally): 3.8a on PATH → exit 0, prints `tmux on PATH: tmux 3.8a`; stub 3.6a on PATH → **exit 1** with `::error::tmux 3.6a on PATH is older than the supported minimum 3.7…` (fail-closed proven in both directions).
6. YAML validation: `uv run --with pyyaml python -c "yaml.safe_load(...)"` → **YAML_OK**; parsed step order for `brain-tests`: Install brain dependencies → Chromium → **Install pinned tmux 3.8a** → **Assert tmux >= 3.7** → JS tests → Python tests → browser → e2e (install strictly BEFORE every test step).
7. `node --test tests/js/` → **1005 pass, 0 fail** (3.1 s).
8. Unit/API suite: `uv run --extra dev python -m pytest tests/ -q --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` → **6020 passed, 2 skipped, 1 warning in 202.15s**.
9. `git status --short` → only `.github/workflows/ci.yml` (M), `hosts/herdr/brain/README.md` (M), `odd/tasks/pn-37-ci-tmux.md` (new, this doc). `git diff --stat` → 41 + 14 insertions, 0 deletions. Engine job, both mux live modules, `src/`, `static/`: untouched (S4).
10. Final CI-green on merged `main` is the lead's confirmation (this worker does not push), per the brief.

## Verifier (T7)

Fleet has no dedicated verifier worker for this milestone (`pn-wizedit-v` was PN-26's, now `identity_replaced`), so per `_COMMON.md` an independent read-only verifier ran in-session (`gentle-ai-verify`, session `ses_d8b743d05ffemfK8IEvNmT6y2q`, two rounds):

- **Round 1**: S4 **Met** (git status/diff confirm only ci.yml, README CI section, task doc; engine job, both live modules, `src/`, `static/` untouched). S1–S3 returned "unmet as verdicts" purely because the verifier's own offline sandbox lacked `setuptools>=68`/`pyyaml` — **no defect in the diff was reproduced**; blockers were environmental.
- **Round 2 (bounded recheck, blockers only)**:
  - **S1 — Pass (structural)**: YAML parses; Install + Assert steps precede all four test steps; sha256 string identical between step comment and `sha256sum` command. The actual GitHub download executes on the runner.
  - **S2 — Pass**: the extracted, unmodified assertion block exits **0** with `tmux 3.8a` on PATH and **1** with an explicit `::error::` for the 3.6a stub; `set -euo pipefail` + `curl -f` + `sha256sum -c` confirmed in the diff. Checksum-failure execution happens on the runner.
  - **S3 — Pass**: independently reproduced with the provisioned venv under isolation: **`13 passed in 13.49s`** with the downloaded 3.8a binary on PATH; **`13 skipped in 0.03s`** with the 3.6a stub, reasons naming both the installed and minimum versions.
- Honest limits (accepted by the brief): the runner's real download/checksum-failure path and the final CI-green on merged `main` are the lead's observation after merge; this worker does not push.
- Verifier scratch (`/tmp/pn37verify.7qNA1n`, `/dev/shm/pn37v-uZJJUv`) removed by the parent after the recheck.
- Follow-up suggestion reported to the lead, NOT implemented (new test file outside this milestone's allowed surfaces): a `tests/test_ci_tmux_assertion.py` that extracts the Assert run-block from `ci.yml` byte-faithfully and pins the version-gate boundary (3.6a→1, 3.7/3.8/3.8a→0).

## Log

- L1 (2026-12-11): Operator approved the `parity-next` roadmap and wave 1 (per `odd/roadmaps/parity-next/briefs/_COMMON.md`): "The operator approved the roadmap and wave 1 on 2026-12-11: the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab." The PN-37 brief (read from `main @ 83dc216` via `git show`, not yet in this worktree's checkout at base `4d8b7e9`) is the approved plan for this milestone.
- L2 (2026-12-14): Implementation complete, all tasks T1–T6 done with observed results above. Working-hours note: Monday 2026-12-14 is inside the 09:00–19:00 window, so the work is left **commit-ready but uncommitted** for the lead to commit when the window closes (per `_COMMON.md` + dossier). Scratch: `/dev/shm/pn37` (sandbox, stub, downloaded binary, isolation state), `/dev/shm/pn37-uv-sync.log` — outside the worktree.
- L3 (2026-12-14): Independent verifier completed in two rounds (see Verifier section): S1–S4 pass; only the runner-side download execution and the merged-main CI-green remain as the lead's confirmation. Worktree state at close: `M .github/workflows/ci.yml`, `M hosts/herdr/brain/README.md`, new `odd/tasks/pn-37-ci-tmux.md` — commit-ready, uncommitted (work window).
