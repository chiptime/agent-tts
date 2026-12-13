# PN-31 — TTS daemon stops burning every core, releases its model when idle, idle exit honored

Branch `fix/pn-31-tts-daemon-cpu` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-31-tts-daemon-cpu` · Test runner: engine `cd engine && uv run --extra dev --extra kokoro python -m pytest` (isolation env); plugin `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh` + `python -m pytest` under `hosts/herdr/tts-plugin/tests/`. Delivery: work-unit commits on the branch, no merge, no push.

## Specs

Verbatim from `odd/roadmaps/parity-next/briefs/PN-31.md`:

- **S1 — Synthesis no longer grabs every core.** The kokoro session factory caps ONNX Runtime's intra-op threads: configurable through one environment variable with a documented name, default a small number (4 to 8; measure and justify the default), so a render's thread count and CPU no longer scale with the machine's cores. A test pins that the factory honors the cap.
- **S2 — The float-to-WAV conversion is fast.** `_floats_to_wav` (or whatever the per-sample loop is called today) no longer costs minutes of CPU on a long render; its output is byte-identical to today's for fixed inputs (pin with a golden test over a few buffers, including edge values), or, if byte identity is impossible, say exactly how the bytes differ and why that is safe.
- **S3 — A request-less daemon lets go.** The provider cache's idle eviction runs from the main loop even when no request arrives, and the idle timeout fires when nothing arrives for its duration (tests with an injected clock: the sweep runs with zero requests; the exit fires with a cached provider).
- **S4 — The idle exit is deliberate and the supervisor respects it.** The daemon says why it exited (a distinct exit code or an explicit marker), and `_daemon-supervised` relaunches only after an unplanned death (a crash, a non-zero exit), never after an idle exit. After an idle exit the speech backend must still come back on the next request: find and test the on-demand start path first; if a request cannot bring the daemon back by itself, STOP and report it instead of changing the supervisor.
- **S5 — The proof moves with the change.** A test per spec; the whole engine suite; the plugin's Bash harness `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh` and its Python tests; `ruff` clean on both; the two READMEs state the new behavior (thread knob, idle exit, supervisor rule).
- **S6 — Nothing else moves.** No change to what is spoken, to the announcement policy, to the brain, or to the socket protocol.

## Tasks

- T1 (S1): thread-cap env knob in the kokoro session factory + factory test — inline
- T2 (S2): vectorized `_floats_to_wav` + golden byte-identity test + bounded perf test — inline
- T3 (S3): ProviderCache sweep from main loop + injected-clock tests (sweep with zero requests; idle exit fires with cached provider) — inline
- T4 (S4): idle-exit explicit marker (engine) + supervisor relaunch rule (plugin) + on-demand start path test — inline
- T5 (S5): full verification battery + both READMEs — inline
- T6 (S6): diff audit (no speech/announcement/brain/protocol change) — inline

## Log

- L1 (2026-12-13, operator kickoff via fleet dossier): "Implement PN-31, an engine and TTS-plugin fix: the TTS daemon burns every CPU core on each synthesis, never releases its model when idle, and its idle exit is undone by the plugin's supervisor. Work ONLY in your worktree /home/bruno/Code/personal/agent-tts-worktrees/pn-31-tts-daemon-cpu on branch fix/pn-31-tts-daemon-cpu (base main @ 6a671da). Deliver on that branch with commits; do NOT merge, do NOT push, do NOT touch the main checkout, do NOT stop or restart anything. The operator approved the roadmap; start now."
- L2: Investigation notes (2026-12-13): the live Python daemon (PID ~3112149, PPID 1425) is NOT a child of the bash `_daemon-supervised` (PID ~6536 → child 6647 = the bash `_daemon` pane watcher). The plugin never spawns the Python daemon; the engine's `ensure_daemon()` (`daemon.py:1714`) transparently auto-starts it on the next request (probe unreachable → `_spawn_daemon` → wait pong) — the on-demand path required by S4 exists and is testable in isolation. Supervisor change per spec: relaunch only non-zero/crash deaths; rc=0 without the stop flag = deliberate (idle exit shape), no relaunch. Engine idle exit: orderly rc=0 + explicit stderr marker (lands in daemon log); a non-zero idle code would fight the rc-based rule and the documented systemd `Restart=on-failure` pattern.
- L3: `engine/README.md` never existed in git history although `engine/pyproject.toml` points `readme` at it; the daemon lifecycle docs live in the ROOT README.md (outside the allowed surface). S5 therefore creates `engine/README.md` (explicitly allowed surface) documenting the thread knob, the idle exit marker and the supervisor rule.
