# PN-29 — Why the TTS daemon burned two CPU cores for hours (research, 2026-12-13)

Read-only research by fleet worker `pn-ttsdaemon`; this file is the lead's record of its report plus two facts the lead checked afterwards. No code was changed.

## What was observed
- Process: `/home/bruno/.local/share/herdr-tts/venv/bin/python -m agent_tts.daemon --implicit --socket /tmp/herdr-tts-player.sock --idle-timeout 1800.0`, PID 3112149, started 2026-12-13 16:10:42 (the same second the Herdr Brain service was restarted).
- About 181 % CPU at 20:40; 226 % at 22:24; 235 % at 22:36. 58 threads at 22:24, RSS 716–883 MB. Sampled by the worker between 22:29 and 22:35.

## What the worker found
1. **No busy loop.** The main loop sleeps 0.1 s (`engine/src/agent_tts/daemon.py:634`) and `play()` polls at 0.03 s (`audio.py:725`); the 35 threads created at startup sit near 0 % CPU. The burn is real kokoro ONNX synthesis for silent `--no-play` renders.
2. **Where the CPU went.** `ps` average 227 % equals 14.37 CPU-hours over 6 h 19 min. Each synthesis spawns a fresh ONNX Runtime pool of 23 threads (one per core); a pool born at 22:23 burned about 150 s per thread (roughly 9.5 cores for 6 minutes) and then parked. About 13.4 of the 14.4 CPU-hours sit in threads that are already dead: churned pools. Cause: the `ProviderCache` evicts kokoro after 600 s idle and only sweeps inside `get()` (`daemon.py:229-241`), and every reload creates a new full-core session (`kokoro.py:182-185`).
3. **What the requests were.** Zero queue dispatches all day: every request was a plugin `--no-play` render (`bin/herdr-tts render-text`, `render-pane` or `radio_item` → `daemon.py:845`, direct synthesis). The brain is a `render-text` consumer through surface contract v1.
4. **Why the idle timeout never fired.** `_touch()` (`daemon.py:697`) resets the clock on every command and renders kept arriving; and the plugin's `_daemon-supervised` (`hosts/herdr/tts-plugin/README.md:486`) relaunches the daemon 5 s after ANY unplanned death, idle exit included. The engine's intent (README:261, exit after 30 idle minutes) contradicts the plugin's intent (the backend is always up).
5. The daemon went idle around 22:29; the worker expected an idle exit around 22:59 followed by an instant supervisor respawn.

## Proposed fix (not implemented)
1. Make the idle exit deliberate for the watchdog: the daemon signals the reason, and `_daemon-supervised` relaunches only unplanned deaths (`daemon.py` `run()`/`_shutdown`, `bin/herdr-tts _daemon-supervised`).
2. Bound synthesis CPU: the kokoro session factory sets `intra_op_num_threads` (an env knob such as `AGENT_TTS_KOKORO_THREADS`, 4–8) instead of every core.
3. Vectorize `_floats_to_wav` (`kokoro.py:372-384`, a pure-Python per-sample loop that costs minutes of GIL-bound CPU on long renders).
4. Run the provider cache's idle eviction from the existing 0.1 s loop, so a request-less daemon releases the model (about 800 MB).

Tests to pin them: the session factory honors the thread cap; the idle exit fires with a cached provider and no requests (injected clock); the cache sweep runs without requests; the plugin harness relaunches after a crash but not after an idle exit.

Risks: fewer ONNX threads slows long radio or digest renders; a misclassified death could leave the speech backend down (keep the relaunch on a non-zero exit).

## What could not be determined
- Python stacks (no `py-spy` on the machine).
- Which workflows produced the request volume: the supervisor's logs live outside the research worktree, and the daemon's stderr points to a deleted inode (`daemon.log` was last written at 09:30; `/tmp/agent-tts-daemon.log` was recreated by a client spawn attempt at 22:34).
- A per-request audit, for the same reason.

## Two facts the lead checked afterwards
- **The supervisor is a bash script running from the main checkout**: `bash /home/bruno/Code/personal/agent-tts/hosts/herdr/tts-plugin/bin/herdr-tts _daemon-supervised`, PID 6536, up since 09:30:52. Bash reads a script incrementally, so changing that file on disk while the supervisor runs can corrupt its execution. Any change to `bin/herdr-tts` must be rolled out as: stop the supervisor, merge, start it again, with the operator's authorization.
- **The spoken history of the day** (`~/.local/state/herdr-tts/history.log`, a tab-separated log of time, pane, agent, status and text): 266 entries on 2026-12-13, 7 to 35 per hour, 263 of them for opencode panes; the busiest pane was `w11:p3D` (49 entries), which is this roadmap's own lead session. That volume with renders that each take minutes of CPU explains the burn.

## Correction (2026-12-13 23:45, from the independent verification of PN-31)

Point 4 above is **wrong**, and so was the premise of the fix's fourth part. The verifier `pn-ttsfix-v` proved the process graph with real processes on a scratch socket:

- `_daemon-supervised` does **not** supervise the Python engine daemon. Its child (`$SCRIPT _daemon` → `run_daemon`) is the plugin's **pane-watcher loop** (agent list sweep, announcements, reminders, title sync).
- The engine daemon is only ever started by the engine client's `ensure_daemon`, and after an idle exit the next request restarts it on demand (observed end to end: idle exit with rc 0 and the marker, channel unreachable, `ensure_daemon` alone brought it back).
- So the engine's intent and the plugin's intent do not contradict each other. The daemon simply never went idle: `_touch()` reset its clock on every command, and the renders kept arriving (the watcher's own announcements among them).

What the research observed at 23:19 was therefore this: the old daemon exited, and the next request started a new one through `ensure_daemon`; no supervisor respawn was involved.

Consequence for the fix: a supervisor rule «do not relaunch after a clean exit» would have applied to the watcher, which always exits rc 0 through its cleanup trap; an unplanned watcher death would have ended supervision permanently, where on the base every death self-healed. That part was withdrawn (PN-31, correction 1). The engine parts stand: the thread cap, the vectorized conversion, the cache sweep from the main loop, and the deliberate idle exit.
