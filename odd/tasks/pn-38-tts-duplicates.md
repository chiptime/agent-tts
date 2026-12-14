# PN-38 — The TTS plugin duplicates announcements: diagnose first, then fix

Objective: find and prove the root cause of duplicated spoken announcements in the TTS plugin, then fix per the S2 decision gate. Branch `fix/pn-38-tts-duplicates`, worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-38-tts-duplicates`, lane `hosts/herdr/tts-plugin/` ONLY.

Test runner: `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh` + plugin pytest (`python -m pytest`) under `_COMMON.md` isolation; scratch under `/dev/shm/pn38*`.

## Specs (verbatim from `odd/roadmaps/parity-next/briefs/PN-38.md`)

- **S1 — Root cause documented with evidence.** The mechanism that produces the duplicate announcement is identified and proven with a reproduction (deterministic test in the plugin's harnesses, or a verbatim live trace against disposable resources). The milestone doc states: trigger, path, why it fires twice, and which layer owns the fix.
- **S2 — Decision gate respected.** If the fix is a mechanical bug (dedupe window, queue replay bug, double-subscription), implement it ODD (RED→GREEN in the plugin harnesses). If it involves a PRODUCT decision (which announcements dedupe, priority, scope), STOP after S1 and report `question` to the lead with options — do not implement a product choice on your own.
- **S3 — The fix holds under the plugin's own battery.** `bash tests/all_bash_harnesses.sh` and the plugin pytest suite pass, with your new regression test failing on the unfixed code first (paste the RED).
- **S4 — Supervisor safety and honesty.** `bin/herdr-tts` is invoked ONLY with arguments verified against `--help` (an unknown argument spawns a rival supervisor — Engram obs 15015); no live calls, no phone, no ntfy sends in tests; if the README's no-duplicates claim needed a change, it is updated.

## Root cause (S1 — PROVEN)

**Trigger**: any audio stop — every announcement playback (`speak_text`, `play_audio_file`) calls `stop_audio()` first.

**Path**: `stop_audio()` ran an "orphan watcher sweep" on every call:
1. `pkill -u "$EUID" -TERM -f "herdr agent wait"` kills only each watcher's current `herdr agent wait` CLI child; the `watch_agent_pane` SUBSHELL survives (its wait failure hits `|| sleep 3; continue` and it re-waits) — evidence `bin/herdr-tts:4221-4224`, `:4397`.
2. `rm -f /tmp/herdr-tts-watcher-*.lock` deleted the liveness locks the `run_daemon` sweep uses for watcher bookkeeping — evidence (pre-fix) `bin/herdr-tts:1966-1968`.
3. Next 4s sweep (`run_daemon`, `bin/herdr-tts:4662-4677`): lock file missing → `watch_agent_pane "$pane_id" &` spawns a SECOND watcher for the same pane.
4. Next `done`/`blocked` event wakes BOTH watchers within milliseconds. `gate_agent_event` (`bin/herdr-tts:3762-3811`) does an unlocked read-modify-write of `snooze_state.json` (debounce keyed `(pane_id,status)`); both watchers read the stale `last_seen` before either writes, both pass the debounce, both render + play → **duplicate spoken announcement** (or the second is admitted to the pending queue → duplicate later on drain).

**Why it fires twice**: double-subscription — two live `watch_agent_pane` subshells per pane after any playback, plus a TOCTOU in the debounce gate.

**Layer owning the fix**: `bin/herdr-tts` CLI layer, `stop_audio()` (audio-stop must never reap the watcher fleet; reaping belongs to the daemon-exit `cleanup` trap which kills CHILD_PIDS alongside the locks — `bin/herdr-tts:4634-4645`).

**Lead's PN-31 daemon idle-exit hypothesis: REFUTED.** `PendingQueue.recover()` (`lib/pending_queue.py:1085-1129`, runs on every construction) moves orphan `announcing` records to `uncertain`, which never auto-replays (`_claim_next_pending` selects only `state='pending'`; `uncertain→pending` needs explicit `retry`). Idle-exit defers/suppresses (busy-lock), never duplicates. Secondary candidate (enqueue reply loss → `_reset_claim` replay, `lib/pending_queue.py:1488-1510,1572-1589`) noted as theoretical; auto-drain is OFF by default and `uncertain` does not auto-replay — not a duplicate source today.

## Tasks

- T1 (S1) map announcement loop + watchers + pending queue lifecycle → root-cause hypothesis list — delegated explore → **done** (root cause confirmed by parent spot-check at the cited lines)
- T2 (S1) deterministic repro in plugin harnesses (RED against current code) — inline → **done** (2 regression cases in `tests/lifecycle_cases.sh`, RED pasted below)
- T3 (S2) decision gate — **mechanical fix implemented ODD** (double-subscription; RED→GREEN)
- T4 (S3) full battery green — **done** (`all_bash_harnesses.sh` exit 0: 221 OK / 0 FAIL; plugin pytest: 198 passed)
- T5 (S4) supervisor safety + README claims — **done** (no new CLI args; `herdr` CLI stubbed in tests, curl stubbed in reminder harness → zero ntfy/network; README "one watcher per agent pane" + "no duplicate TTS synthesis" claims true again — no doc change needed)

## Changes

- `bin/herdr-tts`: removed the watcher reaping (`pkill -f "herdr agent wait"` + watcher-lock `rm`) from `stop_audio()`; added `WATCHER_LOCK_DIR` (`HERDR_TTS_WATCHER_LOCK_DIR`, default `/tmp` — identical production paths) + `watcher_lock_file()` helper used by the `run_daemon` sweep and the exit `cleanup` trap (test-infrastructure plumbing for a hermetic repro; fixture under the real `/tmp` glob could be swept by another instance's stop_audio).
- `tests/lifecycle_cases.sh`: `case__stop_audio_spares_watchers_and_locks` (functional regression), `case__stop_audio_has_no_watcher_cleanup` (structural pin: comment-stripped stop_audio body must not reap watchers; cleanup must), sandbox gains engine/watcher lock overrides.

## Verification evidence

Isolation: `HOME`/`TMPDIR`/`XDG_*`/`HERDR_BRAIN_STATE_DIR` → `/dev/shm/pn38-scratch` (reported scratch path). Playwright not needed (no browser tests).

RED (unfixed code, `TMPDIR=/dev/shm/pn38-scratch bash tests/lifecycle_cases.sh`):
```
CASE stop_audio_has_no_watcher_cleanup START
CASE stop_audio_has_no_watcher_cleanup FAIL
CASE stop_audio_spares_watchers_and_locks START
CASE stop_audio_spares_watchers_and_locks FAIL
```
(existing 4 lifecycle cases stayed green through the no-behavior-change plumbing step)

GREEN after the fix — same command: all 6 cases OK.

- `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh`: **exit 0, 221 OK, 0 FAIL** (battery log `/dev/shm/pn38-scratch/battery.log`)
- plugin pytest (engine venv python, engine `uv sync` done for `agent_tts` import): **198 passed in 2.19s**
- No live calls / phone / ntfy: `herdr` CLI stubbed to no-op in the new case; reminder harness stubs `curl` (`tests/reminder_cases.sh:94`).

## Verifier verdict per S#

- S1: pending (independent verifier)
- S2: pending (mechanical-fix route documented above; no product decision taken)
- S3: pending (independent verifier)
- S4: pending (independent verifier)

## Known gaps / defense-in-depth (not implemented, out of minimal scope)

- `gate_agent_event` debounce is still an unlocked read-modify-write; with the single-watcher invariant restored it has no concurrent writer, but an `flock` would harden it.
- Items dispatched by `pending_queue tick` never receive a `completion` report (stay `announcing` → `uncertain` on next construction); no auto-replay, but wiring arrives with VS3.3 per existing comments.

## Log

- L1: Roadmap `parity-next` approved by the operator on 2026-12-11 (`_COMMON.md`: "The operator approved the roadmap and wave 1 on 2026-12-11: the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab."). Brief dispatched to worker `pn-dupann` 2026-12-14; hypothesis to PROVE (not a fact): announcement/reminders/pending-queue loop in `lib/` interacting with PN-31 daemon idle-exit — a queued announcement surviving an exit/restart cycle could fire twice. Golden rule: `bin/herdr-tts` only with `--help`-verified args; no live calls/phone/ntfy in tests.
- L2 (2026-12-14): Brief `PN-38.md` was absent from the worktree (branch point `189bd59` predates `1231ffc` which adds it); read verbatim from the main checkout read-only. No edits outside the worktree.
- L3 (2026-12-14): Root cause proven (stop_audio watcher reaping → duplicate watchers → debounce TOCTOU); PN-31 hypothesis refuted (recover() → uncertain, no auto-replay). S2 route: mechanical (double-subscription) → implemented RED→GREEN.
- L4 (2026-12-14): Session runs inside the operator's working window (Mon 09:00-19:00): work left COMMITTED-READY but UNCOMMITTED per `_COMMON.md`; the lead commits when the window closes.
