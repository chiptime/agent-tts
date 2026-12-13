# PN-27 — CI of `main` is green again

Branch `fix/pn-27-ci-green` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-27-ci-green` · Test-first ODD milestone.

## Specs

- **S1 — The launchd deploy tests are hermetic.** The `TestLaunchdDeploy` tests that run the install script no longer depend on a `.venv` under the developer's checkout: they build a scratch install root (a temporary directory with a stand-in interpreter) and point the script at it, or the script takes the interpreter or the root explicitly. They pass where no `.venv` exists, as on the runner, and where one exists. Prove the first case by running them from a copy of the tree without `.venv`.
- **S2 — The tmux live module skips honestly on an unsupported host.** When the host's tmux is older than the supported minimum, or missing, every test in `tests/test_mux_tmux_live.py` is skipped with a reason that names the installed and the minimum version; the minimum is read from the same place the PN-04 guard reads it, never duplicated as a literal. On a supported host (this machine has tmux 3.8) the module runs all its probes exactly as today. Prove the skip with a fake `tmux` on PATH that answers `tmux -V` with 3.6a, in a scratch run.
- **S3 — CI gets a supported tmux, if that is cheap and robust.** Evaluate giving the brain job a tmux of at least the minimum before the Python tests (build it from source, or a package you verify), so the live probes really run on every push. Do it only if you can make it robust and reasonably fast; otherwise do NOT add it: report why and leave S2 as the safety net. State which way you went and why.
- **S4 — The brain job's Python step is green the way CI runs it.** In your worktree, with the isolation below: `python -m pytest tests/ -q --ignore=tests/browser --ignore=tests/e2e` (the mux-live modules INCLUDED), report the summary line. Nothing else in the workflow changes its meaning (the `continue-on-error` of the non-Linux engine jobs stays as it is).
- **S5 — Nothing else moves.** The product code under `src/herdr_brain/` is untouched unless S1 is impossible without a change to the deploy script; in that case change only the script and say so.

## Tasks

- T1 (S1, inline): DONE — `_scratch_install_root()` builds a scratch brain root in `tmp_path` (deploy pair copied in, stand-in interpreter at `.venv/bin/python` exec'ing the real interpreter); both install-script tests run the script from that root. RED: `2 failed` from `/tmp/pn27/copy-base` (no `.venv`) with the runner's exact error; GREEN: `8 passed` from `/tmp/pn27/copy-green` (no `.venv`) and `8 passed` in the worktree (`.venv` present).
- T2 (S2, inline): DONE — `_tmux_skip_reason()` reads `MIN_TMUX_VERSION` + `parse_tmux_version` from `herdr_brain.mux.adapters.tmux` (the guard's own module, no duplicated literal); module-level `pytest.mark.skip(reason=...)` only when unsupported. RED: `10 failed, 3 passed` with the fake 3.6a tmux (CI's exact signature and message); GREEN: `13 skipped in 0.03s` with `tmux 3.6a on this host is older than the supported minimum 3.7...`; real tmux 3.8: `13 passed in 13.88s` (runs exactly as today). Missing-binary and undeterminable-version reasons verified to name the minimum.
- T3 (S3, inline): DECIDED — do NOT add a tmux build to CI. Reasons: (a) no Ubuntu `ubuntu-latest` package provides tmux ≥ 3.7 (runner ships 3.6a) and no package source could be verified from this machine (no network beyond `uv sync`), so the "a package you verify" branch fails; (b) a from-source build needs libevent/ncurses/pkg-config plus an upstream tarball download on every push — an unverifiable external dependency and 2-4 minutes of job time, not robust-and-fast; (c) the guard is fail-closed by design (SEGFAULT trap), so S2's honest skip is the correct safety net: the job stays green and every run documents the runner's tmux capability in the skip reason. The workflow file is untouched; if a future runner image ships tmux ≥ 3.7 the probes start running again with zero CI changes.
- T4 (S4, inline): DONE — `.venv/bin/python -m pytest tests/ -q --ignore=tests/browser --ignore=tests/e2e` (mux-live INCLUDED, verbatim CI command): `5888 passed, 2 skipped, 1 warning in 209.19s` — zero failures in the worktree (tmux-live 13 passed on tmux 3.8; zellij-live ran locally inside its documented scratch isolation and passed; CI skips it for lack of zellij).
- T5 (close, inline): DONE — three work-unit commits: hermetic cutover tests; honest tmux skip; milestone doc + log.

## Log

- L1 (2026-12-13): operator approved the parity-next roadmap and wave 1; PN-27 assigned via herdr-fleet dossier: implement the test/CI fix on `fix/pn-27-ci-green`, deliver with commits, no merge/push, no main-checkout writes, no service restarts. Work ONLY in this worktree.
- L2 (2026-12-13): RED evidence captured on base 8080e92.
  - Cutover pair from a no-`.venv` tree copy (`/tmp/pn27/copy-base`): `2 failed in 0.96s` — both with `AssertionError: ERROR: no venv interpreter at /tmp/pn27/copy-base/.venv/bin/python (run the bootstrap first).` (the runner's exact error).
  - tmux-live module with the fake 3.6a tmux (`/tmp/pn27/fakebin/tmux` on PATH, delegating real ops to `/bin/tmux` so the server lives but `-V` reports 3.6a): `10 failed, 3 passed in 11.75s` — every write-path test with `MuxRefusal: mux refused (...): tmux 3.6a is older than the supported 3.7 minimum` (CI's exact failure class); the read-only focus tests pass, as on the runner.
- L3 (2026-12-13): S3 decision — do NOT add a tmux build to CI. Reasons recorded at T3.
- L4 (2026-12-13): GREEN evidence on the edited tree.
  - Cutover pair, no-`.venv` copy `/tmp/pn27/copy-green`: `.venv/bin/python -m pytest tests/test_cutover.py::TestLaunchdDeploy -q` → `8 passed in 0.91s`.
  - Cutover pair, worktree (`.venv` exists): → `8 passed in 0.43s`.
  - tmux-live, fake 3.6a tmux (`/tmp/pn27/fakebin/tmux` first on PATH; answers `-V` with `tmux 3.6a`, delegates real operations to `/bin/tmux` so the failure mode matches CI): → `13 skipped in 0.03s`, every skip naming installed 3.6a and minimum 3.7.
  - tmux-live, real tmux 3.8: → `13 passed in 13.88s`.
  - S4 CI command, complete: → `5888 passed, 2 skipped, 1 warning in 209.19s`.
- L5 (2026-12-13): scope notes. `tests/test_mux_zellij_live.py` NOT modified: the zellij adapter has no version gate (its `--version` is informational only), so a version-based skip does not belong there; on CI the module already skips honestly for missing zellij. `src/herdr_brain/` untouched (S5); `deploy/` untouched — S1 was fully solvable from the test (scratch install root). `.github/workflows/ci.yml` untouched (S3 decision).
- L6 (2026-12-13): scratch paths created (removal left to the lead): `/tmp/pn27/` (isolation HOME/TMPDIR/state/config, `fakebin/` tmux stand-in, `copy-base/` and `copy-green/` no-`.venv` tree copies). Engine note: `uv sync` ran once in THIS worktree's `hosts/herdr/brain` only; the main checkout was never touched.
- L7 (2026-12-13): verification posture. RED was observed on base 8080e92 for both failure classes before any edit; all GREEN runs observed after the edits. No verifier was available in this session: "verifier pending" — the lead dispatches the dedicated verifier per _COMMON.md.

