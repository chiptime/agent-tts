# PN-28 — The engine's queue milestone test passes on macOS too

Branch `fix/pn-28-queue-milestone-macos` (base `main` @ `9b937c5`) · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-28-queue-milestone-macos` · Test runner `cd engine && uv run --extra dev --extra kokoro python -m pytest` · Delivery strategy: ask-on-risk (lead pushes; worker never merges or pushes).

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-28.md)
- **S1 — The root cause is named with evidence.** Say why the macOS run gets `completed_count` 1 instead of 2 and where the `None` server socket comes from; say whether the fault is in the test harness or in the product (the queue's coalescing of done announcements), with file and line.
- **S2 — The fix is at the root.** No skip, no retry-until-green, no timeout inflation, no loosened assertion: the test keeps pinning its contract (a burst of ten done items is announced once; the two milestone groups both complete). If the product is at fault, fix the product and add the test that would have caught it.
- **S3 — The engine suite is green on Linux, and the macOS reasoning is written down.** `cd engine && uv run --extra dev --extra kokoro python -m pytest` passes in your worktree. You cannot run macOS here: explain from the code and the CI log why the fix holds there; the proof on macOS is the CI run the lead triggers after pushing (say so in your report).
- **S4 — Nothing else moves.** No other test, module or workflow file changes.

## Tasks
- T1 (S1) [inline] Root cause named with CI-log + code evidence. Status: done.
- T2 (S2) [inline] Harness fix in engine/tests/test_queue_milestone.py: observe the manager's accounting, not the play seam, before the snapshot asserts. Status: done.
- T3 (S3) [inline] Full engine suite green on Linux + macOS reasoning in this doc. Status: done.
- T4 (S4) [inline] Scope guard: only engine/tests/test_queue_milestone.py + this doc changed. Status: done.

## Log

### L1 — Operator kickoff (verbatim, 2026-12-13)
"Implement PN-28, an engine fix: one test of the TTS engine fails on the macOS runner of GitHub CI and the green badge hides it. Work ONLY in your worktree /home/bruno/Code/personal/agent-tts-worktrees/pn-28-queue-milestone-macos on branch fix/pn-28-queue-milestone-macos (base main @ 9b937c5). Deliver on that branch with commits; do NOT merge, do NOT push, do NOT touch the main checkout. The operator approved the roadmap; start now."

### L2 — S1 root cause (harness race, product correct)
- **Fault: the test harness, not the product.** The play seam (the stubbed `AudioSession.play` in `engine/tests/test_queue_milestone.py:172-190`) records each item's `end` event *inside* play, but the manager raises `completed_count` only when the playback worker unwinds: `Daemon._queue_runner`'s `worker()` runs `asyncio.run(cli._play_speech(...))` (`engine/src/agent_tts/daemon.py:1100`), unmounts the session, and only then calls `on_finished(outcome, error)` in its `finally` (`engine/src/agent_tts/daemon.py:1131-1151`), which finalizes via `_finalize_active_locked` → `self._completed_count += 1` (`engine/src/agent_tts/queue_manager.py:996`). So the manager's counter lags the play seam by a few milliseconds — the `asyncio.run` teardown window.
- **CI evidence (run 49161606296, captured stderr of the failed test):** `finalize item=1 outcome=completed t=255.090137416` / `dispatch item=2 label='C01' coalesced=10 t=255.090308083` / `finalize item=2 outcome=completed t=255.139771000`. BOTH items were accounted completed by the product; item 2's finalize lands ~9.5 ms after its play-seam end. The test observed the 2 play-seam ends, did two cheap in-memory asserts, and its single `snapshot = _queue_payload(_status(sock))` read was served *inside* that gap → `completed_count == 1` → `assert 1 == 2`. The macOS runner is slow enough (and the two asserts cheap enough) that the IPC status read wins the race there; on Linux it consistently loses.
- **The `AttributeError: 'NoneType' object has no attribute 'accept'` is a red herring:** it comes from `engine/src/agent_tts/winhost.py:404` — `serve_forever`'s `self.server_sock.accept()` racing `stop()`/`shutdown()`, which set `server_sock = None` (`engine/src/agent_tts/winhost.py:364,386`) between the loop pass and the attribute load; `except OSError` does not catch `AttributeError`. The threads (`Thread-840/849 (serve_forever)`) belong to `tests/test_winhost.py` (its `PytestUnhandledThreadExceptionWarning`s in the same log, warnings-only, attributed to `test_winhost.py::test_windows_target_streams_over_winhost_when_reachable` and `::test_windows_target_ipc_controls_act_on_local_session_after_fallback`). Unrelated to `completed_count`; left untouched per S4 (latent, warnings-only — a candidate follow-up ticket for the lead).

### L3 — S2 the fix (harness observes the manager, contract unchanged)
- Added `_completed_count(sock)` (`engine/tests/test_queue_milestone.py`, after `_queue_len`): a `_queue_len`-style None-tolerant transient read that parses `completed_count` out of the status reply's `queue={json}` token.
- In `test_coalesce_burst_of_10_done_is_one_announcement`, after the play-seam ends are observed, `_wait_until(lambda: _completed_count(sock) == 2, ...)` (bounded, 10 s, loud AssertionError) precedes the unchanged snapshot asserts `completed_count == 2` / `failed_count == 0`. No skip, no retry-until-green masking, no timeout inflation (10 s default reused), no loosened assertion: the burst contract (coalesced=1..10, one item id, `pending[0].coalesced == 10`, announcement text, `burst_starts == ["C01"]`, engine text) stays pinned exactly as before; only the observation point moved from the play seam to the manager's own accounting — the state the contract actually pins.
- Guaranteed arrival: `on_finished` runs in the worker's `finally` and `_on_finished` accepts the first report for the active item id (queue_manager.py:950-962), so the counter reaching 2 is deterministic; only its timing was racy.

### L4 — Mechanism reproduced on Linux (RED), fix GREEN
- Scratch repro `/tmp/pn28/repro/test_pn28_repro.py` (NOT committed): delays the worker's `on_finished` by 150 ms (queue_manager `_on_finished` wrapped), i.e. forces the macOS gap on Linux.
- Result: `test_a_original_single_read_hits_macos_branch` FAILED with `assert 1 == 2` (snapshot read 1 while `finalize item=2 outcome=completed` traced after — the CI shape); `test_b_fixed_harness_waits_for_manager_accounting` PASSED; `test_c_shipped_helper_under_forced_delay` PASSED (the shipped `_completed_count` under the same forced delay). Summary: `1 failed, 2 passed in 2.36s` — the 1 failed IS the reproduced macOS branch, by design of the repro.

### L5 — S3 verification (Linux, isolated)
- Isolation for every command: `HOME=TMPDIR=XDG_CONFIG_HOME=XDG_STATE_HOME=HERDR_BRAIN_STATE_DIR=/tmp/pn28/tmp` (mktemp-style scratch outside the worktree). Live daemon untouched; no network beyond the single `gh run view 49161606296 --log` read allowed by the brief (saved at `/tmp/pn28-ci-macos.log`).
- `uv sync --extra dev --extra kokoro`: ok.
- Focused baseline (before edit): `tests/test_queue_milestone.py::test_coalesce_burst_of_10_done_is_one_announcement` → `1 passed in 1.05s`.
- `uv run --extra dev ruff check src/ tests/` → `All checks passed!`
- Focused file (after edit): `uv run --extra dev --extra kokoro python -m pytest tests/test_queue_milestone.py -q` → `4 passed, 1 skipped in 4.34s` (the wsl-ps leg skips off-Linux-targets by design).
- Full suite once: `uv run --extra dev --extra kokoro python -m pytest` → `1561 passed, 2 skipped in 172.21s (0:02:52)` — green.

### L6 — S3 macOS reasoning (why the fix holds there; proof is the lead's CI run)
- The product never mis-accounted on macOS (both finalizes traced completed) — the harness read a racy single snapshot. The fix removes the race by polling the manager's accounting with a 20 ms tick inside a 10 s budget; the macOS unwind gap observed in CI (~9.5 ms) is a fraction of one tick, so the poll resolves within 1-2 ticks even at macOS runner speeds. The assertions themselves are byte-for-byte unchanged, so a genuine product regression (lost completion, failed announcement, split coalesce window) still fails the test — on any OS.
- Cannot run macOS in this worktree: the proof is the CI run the lead triggers after pushing (the job's `continue-on-error` will then have nothing to hide — the test must pass, not just be tolerated).

### L7 — Status
- All tasks done; verifier pending (the fleet's dedicated verify worker is dispatched by the lead; none spawned by this tab, per the dossier).
- Scratch paths for the lead to remove: `/tmp/pn28/tmp`, `/tmp/pn28/repro`, `/tmp/pn28-ci-macos.log`.
