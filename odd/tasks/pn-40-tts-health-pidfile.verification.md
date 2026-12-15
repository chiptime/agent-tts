# PN-40 — Independent verification (verifier pn-ttshealth-v)

Verified branch `fix/pn-40-tts-health-pidfile` @ `4ea85e5` (fix+test+README) and `48f5886` (doc), in a
detached verifier worktree at `/home/bruno/Code/personal/agent-tts-worktrees/pn-40-ttshealth-v` (checked
out at 16:12:38, before any test run). Read-only: no commits, no merges. Worker's claims re-derived
independently; milestone doc read but not trusted.

## Verdicts

### S1 — Pid-file transition map — **VERIFIED**
Re-checked every file:line claim against the code (not the doc):
- Brain-facing pid file `/tmp/herdr-tts-daemon.pid`: defined `bin/herdr-tts:4441` (`HERDR_TTS_DAEMON_PID_FILE` override); written ONLY by `daemon_takeover` (`:4476`, post-fix via `daemon_wait_gone` `:4473`); deleted ONLY by the daemon EXIT `cleanup` (`:4645`). `daemon_pid()` probe `:4484-4493` (digits + `kill -0` + cmdline mention guard). `daemon_wait_gone` `:4497-4508` (20×0.1s ≈ 2s, zombie-aware via `/proc/<pid>/stat` state Z). Supervisor: `run_daemon_supervised` spawns `"$SCRIPT" _daemon` `:4745`; stop-flag consumed `:4708-4716`; relaunch backoff `:4761`.
- Engine namespace separate: `constants.py:24` (`AGENT_TTS_PID_FILE`), plugin export `bin/herdr-tts:230-234` → `/tmp/herdr-tts-current.pid`; `cleanup_locks()` ownership-aware `audio.py:49-65`; engine shutdown `daemon.py:713`; `_spawn_daemon` `:1717+`. Grep proof: engine has ZERO references to `herdr-tts-daemon.pid`.
- Brain probe reads only: `tts_daemon.py:44,76-86` (`daemon_status`), `_evaluate/_proc_args` `:56-73`, docstring `:11`. `server.py:2408-2414` contract comment intact (frozen).
- Deployed-copy claims re-verified live: `~/.local/share/herdr-tts/` has NO `bin/` (only `venv/`); live watcher daemon 6248 (started 09:40:02) runs from the repo checkout (`HERDR_PLUGIN_ROOT` in `/proc/6248/environ`), env has `AGENT_TTS_PID_FILE=/tmp/herdr-tts-current.pid` and no `HERDR_TTS_DAEMON_PID_FILE`. Temporal skew confirmed; deployment is lead/operador follow-up.
- L7 lead verdict (fallback DECLINED, pid-file-only contract frozen) is consistent with the diff: `git diff 7dcf90a..2087a04` touches ONLY `bin/herdr-tts` (+8/−1), `tests/lifecycle_cases.sh` (+37), `README.md` (+1), milestone doc (new). `server.py` and `tts_daemon.py` untouched → probe signature trivially frozen.

### S2 — RED/GREEN of the takeover ordering fix — **VERIFIED (my own runs)**
- GREEN: `CASES=daemon_takeover_waits_for_old_daemon_exit bash tests/lifecycle_cases.sh` @ 48f5886 → `CASE ... OK`, rc=0 (16:14).
- RED: new test file (48f5886) against base `bin/herdr-tts` (7dcf90a, still `sleep 0.3`): **3/3 deterministic FAIL** (16:14). First attempt with the base's own test file was invalid (case function absent) — discarded; the true RED pairs new test + old bin.
- Harness safety: every path sandboxed (`HERDR_TTS_DAEMON_PID_FILE` → `$SANDBOX/daemon.pid`, lifecycle_cases.sh:34; stub python; XDG redirected). Live `/tmp/herdr-tts-daemon.pid` untouched (still absent before and after all runs).

### S3 — Brain probe matrix — **VERIFIED (my own probe, 8/8)**
Scratch probe `/tmp/pn40v/probe_matrix.py` against worktree source (brain venv, worktree-local):
- present/alive with `herdr-tts` in argv → `up` ✓ (differential: well-formed pid file probes exactly as today)
- env-override path (`HERDR_TTS_DAEMON_PID_FILE`) → `up` ✓
- present/zombie (state Z verified in `/proc/<pid>/stat`) → `down` ✓
- present/dead (nonexistent pid) → `down` ✓
- present/reused (alive process, no mention — PID-reuse guard) → `down` ✓
- absent / garbage / empty → `down` ✓
Stale pid files are demonstrably rejected; combined with the S1 namespace map, engine idle-exit cannot leave a stale brain-facing pid file. `tests/test_tts_daemon.py` (isolated env per _COMMON): 13 passed.

### S4 — Tests pin transitions, nothing existing moved — **VERIFIED**
- Diff adds one case to `lifecycle_cases.sh`; no existing case modified or removed.
- Full bash suite @ fix: **222 cases, 0 fails, exit 0** (16:16, ~31s), including existing differentials `daemon_takeover_spares_unrelated_process`, `daemon_stop_clean`, presets/config/args suites.
- Plugin pytest (engine venv, python -m pytest from `engine/`): **198 passed** (16:17) — matches worker's count.
- Brain focused `test_tts_daemon.py`: 13 passed (16:16).
- Base differential (real git worktree @ 7dcf90a): all pass except the new PN-40 case (expected RED) and one `radio_stop_cancels_playback` FAIL that passed 3/3 on re-run on BOTH base and fix → pre-existing load-dependent flake, unrelated to the diff. (Four doctor/first_run fails seen only in an un-git scratch tree were layout noise, not reproducible in a real worktree.)

### S5 — Live service untouched by MY verification — **VERIFIED for my commands; one concurrent anomaly**
- All bash harness runs sandboxed; brain tests ran with isolated HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_* (short `mktemp -d /tmp/pn40v/bXXXX`).
- No daemon killed, no restart, no `bin/herdr-tts` invocation; watcher 6248 + supervisor 6160 + engine daemon 3730720 ALIVE after all runs; live `/tmp/herdr-tts-daemon.pid` still absent (untouched).
- **Finding (report to lead):** between my baseline (16:13:57, clean) and 16:19, a `uv` provisioning run wrote under the LIVE venv `~/.local/share/herdr-tts/venv` at 16:18:54–58: `pyvenv.cfg`+`.lock` rewritten, installed pytest 9.2.0 / coverage 7.18.0 / pluggy 1.7.0 / iniconfig / packaging 26.4 / pygments 2.21.0 (INSTALLER: uv), recompiled `agent_tts` pycache (cpython-314). **Forensically NOT my session**: my plugin pytest finished 16:17:26 (pycache mtimes 16:17:24.58, cpython-311); my `uv sync` runs targeted worktree-local venvs only (brain 16:14:33, engine 16:17:18-24). The plugin pytest suite itself provably does not touch the live venv (`test_contract_v2` runs the host with isolated XDG + stub python). Likely a concurrent fleet session (worker tab still active per its L5/L7 timeline). Impact assessed: additive dev packages only, no runtime dep visibly upgraded; running daemons unaffected (in-memory); risk only materializes on next daemon restart. Attribution + worker-session audit is the lead's call.

## Commands run (observed results)
1. `CASES=daemon_takeover_waits_for_old_daemon_exit bash hosts/herdr/tts-plugin/tests/lifecycle_cases.sh` → OK (fix), FAIL 3/3 (base bin) — RED/GREEN
2. `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh` → 222 cases, 0 fails, rc 0
3. `.venv/bin/python -m pytest tests/test_tts_daemon.py -q` (brain, isolated) → 13 passed
4. `.venv/bin/python -m pytest ../hosts/herdr/tts-plugin/tests/ -q` (engine venv) → 198 passed
5. `../../.venv/bin/python /tmp/pn40v/probe_matrix.py` → 8/8 PASS (S3 matrix)
6. Base full suite in real git worktree @ 7dcf90a → all pass except new PN-40 case + 1 flaky radio (3/3 OK re-runs both sides)

## Notes
- Worker doc L3/L5 clock timestamps (16:14/16:16/"~16:20") predate the commit's existence at my 16:12:15 checkout — internal timestamp inconsistency in the doc; the underlying results replicate independently, so this does not affect the verdicts.
- Deployment note (lead/operador): restart the watcher daemon (`herdr-tts --restart-daemon` or `R` key) after merge so the fixed `daemon_takeover` runs live; verify `/tmp/herdr-tts-daemon.pid` matches a live pid and `/health` says `tts: ok`. Not executed by this verifier.
- Verifier scratch: `/tmp/pn40v/` (baseline snapshot, probe script, venvs created 16:14-16:17 inside my own worktree at `hosts/herdr/brain/.venv` and `engine/.venv`, gitignored). Scratch trees and the base verify worktree were removed after use.
