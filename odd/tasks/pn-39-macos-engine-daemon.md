# PN-39 — Diagnose the intermittent macOS engine CI failure in `test_daemon.py` (diagnosis first)

Objective: rank candidate causes for the macOS-only intermittent `test_daemon.py` failure (1-in-10, job 15m1s, log expired), prove what is provable on Linux, and bound the test-side paths that can hang forever — without changing engine behaviour (S4).
Branch `fix/pn-39-macos-engine-daemon` · Delivery strategy: single work-unit commits on this branch · Test runner: from `engine/`, `uv run --extra dev python -m pytest` (+ `ruff check src/ tests/`).

## Specs (verbatim from `odd/roadmaps/parity-next/briefs/PN-39.md`)

- **S1 — Candidate mechanisms with evidence.** Read `test_daemon.py` and the daemon code it drives (idle exit, socket path length, `AF_UNIX` 104-byte limit on macOS temp dirs, thread/process timing, subprocess spawn, the PN-31 cache sweep and idle-exit paths) and list candidate causes for a 15-minute hang or timeout on macOS only, ranked, with file:line evidence and what each predicts in a log.
- **S2 — Local proof where possible.** For each candidate that can be exercised on Linux (long socket path simulation, forced slow `on_finished`, missing wakeups, unbounded waits without timeout), write a deterministic test or probe: RED, then GREEN with the smallest fix. Never skip, loosen, retry or inflate timeouts to hide a defect.
- **S3 — If no candidate is provable: no speculative change.** Deliver the ranked diagnosis, bounded timeouts with loud failure messages only where the test currently can hang forever (and say so), and the exact data to capture on the next macOS failure.
- **S4 — Nothing else moves.** Engine behaviour and the existing suite unchanged (full engine suite and ruff green before/after); the workflow file is NOT yours.

## Tasks

- T1 (S1) — Ranked diagnosis with file:line evidence and per-candidate log predictions → in this doc, `## Diagnosis (S1)`.
- T2 (S2/S3) — Linux probes for the exercisable candidates in `engine/tests/test_daemon_pn39.py` (pin the fail-fast/bounded contracts; state the RED exception).
- T3 (S3) — Bound the test-side paths that can hang forever in `engine/tests/test_daemon.py` with loud failure messages (direct main-thread plays + `send_play` call sites).
- T4 (S4) — Focused suite repeated, full engine suite + ruff green before/after; close-out and signed check.

## Diagnosis (S1)

Framing fact: the engine suite has NO per-test timeout (no pytest-timeout in `engine/pyproject.toml` dev extras; `[tool.pytest.ini_options]` has none), and `.github/workflows/ci.yml` sets no `timeout-minutes` (GitHub default 360). A true forever-hang would therefore run the job to 360 minutes, not 15m1s. Linux full suite baseline: 171 s (2026-12-15, this worktree) — a macOS green run (slow runner + cold pip) plausibly sits in the 8-15 min band, so 15m1s is consistent with EITHER a fast flaky failure near the natural end of a slow run, OR a minutes-scale wedge that some bound eventually released. Prior art in-repo: `test_queue_milestone.py:282-295` documents a real macOS flake (run 49161606296) of exactly the timing-race class — a snapshot read landing inside a millisecond-scale accounting gap on the slow macOS runner.

Ranked candidates:

1. **C1 — Timing-race flaky failures on the slow macOS runner (most likely; a fast failure, not a hang).** Polling deadlines in `test_daemon.py` are 5 s (`_wait_for_ping` :74-82, `_wait_session_registered` :137-143, status polls :196-208/:444-450/:651-658/:704-713, `play_thread.join(timeout=5.0)` at :214/:453/:465/:484) and the PN-31 injected-clock spin deadline is 10 s (`test_daemon_main_loop_sweeps_cache_and_exits_on_idle_without_requests` :1062-1067, `test_idle_exit_logs_an_explicit_marker` :1109-1114). A multi-second VM/GIL stall under a loaded 2-vCPU macOS runner trips one and the job fails fast at its natural end. Predicted log: exactly ONE `FAILED tests/test_daemon.py::test_...` line with `--tb=short` assertion text ("daemon did not idle out on the injected clock" for the PN-31 zone), suite summary present, job duration ≈ green duration.
2. **C2 — `waiter.event.wait()` with no timeout (`daemon.py:866`) reached on the pytest MAIN thread** by direct `d.handle_command("play ...")` calls (test_daemon.py :226, :277, :307, :356, :379, :801-804, :1196-1197) and via `send_play`'s timeout-less read (`daemon.py:1822-1825`, test_daemon.py :397). It cannot hang in-process today because every finalize path releases the waiter (worker finally `daemon.py:1187-1188`; runner build failure :1103-1107; watchdog cut `queue_manager.py:554-589` at 30 s default; shutdown `daemon.py:698-702`) — but a kernel-level stall (wedged dylib/CoreAudio syscall, starved runner) on macOS would hang the test FOREVER with no diagnostic. Predicted log if it fires: NO pytest summary line at all (process killed at the job level), last-progress line inside a `test_daemon.py` play test.
3. **C3 — AF_UNIX 104-byte sun_path limit on macOS default temp dirs.** `ipc.py:231-233` binds the socket path; macOS raises when the path exceeds 104 bytes. Already mitigated in CI (`ci.yml:48-52` sets `TMPDIR=/tmp`); with the mitigation the longest test socket (`/tmp/pytest-of-runner/pytest-<N>/test_play_file_with_unavail0/player.sock`, ~64 bytes) is safe. If it ever regressed, `server_socket` fails LOUD and FAST (warning `ipc.py:246-250`, daemon exits rc 1 `daemon.py:640-646`, `_start_daemon`'s `_wait_for_ping` fails its 5 s assert with the reply) — a fast ERROR, never a hang. Predicted log: `ipc: cannot bind control socket ...` + `daemon never answered ping` assertion.
4. **C4 — `uptime` uses wall-clock `time.time` (`daemon.py:458`) and `test_ping_uptime_grows` (test_daemon.py:162-172) asserts strictly-growing integer uptime across a 1.2 s sleep.** An NTP step-back between the two pings on a macOS VM makes `up2 <= up1` fail. Predicted log: `assert up2 > up1` with equal or reversed integers; not in the PN-31 zone, so only plausible if the roadmap's zone note was imprecise.
5. **C5 — Subprocess spawn identity probe (`daemon.py:1643-1655` `ps -o command=` with timeout=2).** Only reachable from the wedge-kill path, which `test_daemon.py` never exercises (in-process daemons only). Not a candidate for THIS file; noted for completeness.

Conclusion: no provable defect exists on Linux (suite green, all in-file waits bounded except C2's test-side main-thread reads). Per S3: no speculative change — `daemon.py` untouched. Actions taken: S2 probes pin the fail-fast/bounded contracts (T2), and S3 bounds the only test-side paths that can hang forever with loud diagnostics (T3). Capture plan for the next macOS failure: see `## Capture plan` below.

## Log

- L1 (2026-12-15): Dossier task (verbatim): "Read and execute your task dossier ... You are a fresh worker that OWNS milestone PN-39 end to end. Spec and brief: odd/roadmaps/parity-next/briefs/PN-39.md ... plus odd/roadmaps/parity-next/briefs/_COMMON.md. Read both fully, create odd/tasks/pn-39-macos-engine-daemon.md (header, ## Specs quoting the S# verbatim, ## Tasks, ## Log with this dossier's task as L1), and execute with ODD and test-first (observed RED then GREEN then refactor where deterministic; otherwise state the exception). Report which S# you covered."

## Verification evidence

- Baseline (before changes): `python -m pytest tests/test_daemon.py -q` → `49 passed in 41.54s`; full `python -m pytest tests/ -q` → `1567 passed, 10 skipped, 1 warning, 10 subtests passed in 171.12s`; `ruff check src/ tests/` → `All checks passed!`.
- Probes first run (T2): `python -m pytest tests/test_daemon_pn39.py -q` → first run exposed the known cli-signal-import constraint in the long-path probe (fixed by importing `agent_tts.cli` in the main thread, same pattern as `test_daemon.py:1012-1016`), then `4 passed in 2.55s`. RED/GREEN exception stated in the file docstring: no deterministic RED exists on Linux (no defect reproduces), so these are pinning probes GREEN by construction (S3 branch — no speculative engine change).
- Focused after changes (repeated): `python -m pytest tests/test_daemon.py tests/test_daemon_pn39.py -q` → `53 passed in 43.27s`, repeat `53 passed in 43.49s`.
- Full suite + ruff after changes: `python -m pytest tests/ -q` → `1571 passed, 10 skipped, 2 warnings, 10 subtests passed in 171.26s`; `ruff check src/ tests/` → `All checks passed!`. Duration identical to baseline (171.26s vs 171.12s) — engine behaviour untouched (S4).

## Per-S# status

- **S1 — done.** Ranked diagnosis with file:line evidence and per-candidate log predictions in `## Diagnosis (S1)`: C1 timing-race flaky failures (most likely, fast failure), C2 unbounded test-side main-thread waits (`waiter.event.wait()` / `send_play`) protected in-process by the watchdog but hang-forever under a kernel-level stall, C3 AF_UNIX 104-byte bind failure (already fail-fast + CI-mitigated), C4 wall-clock uptime NTP step-back, C5 subprocess identity probe (not reachable from this file).
- **S2 — done, with the stated exception.** All four Linux-exercisable candidates probed in `engine/tests/test_daemon_pn39.py`: overlong socket path (fail-fast + loud), wedged worker (watchdog cut releases the blocking play), forced late `on_finished` (id guard ignores, session freed), stranded queued play at shutdown (released with typed refusal). No RED exists because no defect reproduces on Linux — stated in the file docstring; contracts pinned GREEN.
- **S3 — done.** No speculative change: `engine/src/agent_tts/daemon.py` untouched. Bounded timeouts with loud failure messages added ONLY where the test currently can hang forever: `_handle_command_bounded` / `_send_play_bounded` (60 s true-hang budget, >2x the 30 s watchdog, message embeds the queue snapshot) applied to every direct main-thread blocking play / `send_play` call site in `test_daemon.py`; sites that cannot hang (local error replies, local frame-cap check, already-threaded joins) deliberately left untouched and listed in the diagnosis. Capture plan for the next macOS failure in `## Capture plan`.
- **S4 — done.** Full engine suite + ruff green before AND after; focused suite repeated; suite duration unchanged; `.github/workflows/ci.yml` and `engine/src/` untouched (`git diff` shows only the two test files + this doc).

## Commits

- `a5b90fe` — test(engine): pin PN-39 macOS hang-candidate contracts with Linux probes (`engine/tests/test_daemon_pn39.py`).
- `267987c` — test(engine): bound daemon tests' main-thread blocking plays with loud true-hang failures (`engine/tests/test_daemon.py`, +90/−19).
- this doc — docs(tasks): PN-39 diagnosis, verification evidence and capture plan (`odd/tasks/pn-39-macos-engine-daemon.md`).

## Capture plan (next macOS failure)

1. In the failing job's log, keep: the full `=== FAILURES ===` block, the `short test summary` lines, and the `== X failed, Y passed in Zs ==` line. A MISSING summary line means a true wedge (C2 class) — then the last log line before the kill names the wedged test.
2. Re-run the macOS job's suite step with `python -m pytest tests/test_daemon.py -q --tb=long -rfE` (lead decision; ci.yml is not this milestone's file) — the long traceback pins the exact assert and local variables.
3. Recommended (lead decision, needs `engine/pyproject.toml` — outside this milestone's surfaces): add `pytest-timeout` to dev extras with a generous per-test timeout (e.g. `--timeout=120 --timeout-method=thread`) so a true C2 wedge fails with a thread-dump instead of eating the job.

## Signed check

- Date: 2026-12-15 02:26 CET (Tuesday, inside the authorized commit window).
- Commits/Files: `a5b90fe` engine/tests/test_daemon_pn39.py (new, 4 probes) · `267987c` engine/tests/test_daemon.py (+90/−19, bounded main-thread plays) · `5802d68` + this commit odd/tasks/pn-39-macos-engine-daemon.md. Worktree clean, branch fix/pn-39-macos-engine-daemon, base 8f946d8.
- Verification: baseline focused `49 passed in 41.54s` / full `1567 passed, 10 skipped in 171.12s` / ruff clean; after: probes `4 passed in 2.55s`, focused repeated `53 passed in 43.27s` and `53 passed in 43.49s`, full `1571 passed, 10 skipped, 2 warnings, 10 subtests in 171.26s`, ruff `All checks passed!`. All commands run in the foreground with an isolated short `mktemp -d` sandbox under /tmp (same-invocation create/use/remove); scratch path pattern `/tmp/p39.XXXXXX`, removed via trap; no scratch left inside the worktree.
- Status: implemented, all four S# covered, verifier pending (dispatched by the lead). Blockers: none. Gaps: the expired CI log could not be fetched (no network authorization), so the macOS-specific root cause remains ranked-diagnosis-only; capture plan for the next failure is in this doc. `engine/src/agent_tts/daemon.py` untouched (no proven defect — S3 branch).
