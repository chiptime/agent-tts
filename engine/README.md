# agent-tts engine

Lightweight, cross-platform neural TTS engine with an interactive IPC daemon
for AI coding agents and terminal workflows. The user-facing documentation
(including the CLI surface and the wire format) lives in the repository root
[`README.md`](../README.md); this file documents the engine's daemon runtime
behavior introduced by PN-31.

## Providers

Modular providers: `edge` (free default), `openai`, `elevenlabs`, `piper`,
and `kokoro` (local, offline, studio-grade — optional dependency group
`kokoro`, i.e. `pip install 'agent-tts[kokoro]'` plus
`agent-tts voice install kokoro`).

## Daemon runtime behavior

The CLI is always a client: every invocation either reaches the daemon over
the control channel or transparently starts it and delegates. The daemon
owns the channel and the playback state; a crashed daemon is reclaimed
automatically on the next start (flock-based ownership).

### Idle exit is deliberate (PN-31 S4)

An implicitly auto-started daemon exits orderly after 30 minutes without
requests (default; `AGENT_TTS_IDLE_TIMEOUT` in seconds, `0` disables).
The idle exit:

- prints an explicit marker to stderr (which lands in
  `agent-tts-daemon.log` for auto-started daemons):
  `agent-tts: idle exit after <N>s without requests (orderly; a supervisor must not relaunch an idle exit)`;
- exits with code **0** — deliberate — the same shape as an explicit
  `shutdown` or SIGTERM, so a watchdog (or systemd `Restart=on-failure`)
  reads it as *do not relaunch*;
- costs nothing on the next request: the client's `ensure_daemon`
  handshake probes the channel, finds it unreachable, transparently
  spawns a fresh daemon and delegates — the speech backend comes back on
  demand, with no supervisor involved.

Scope note (PN-31 correction 1): the engine daemon is started only by the
engine client's `ensure_daemon`, never by a watchdog. The plugin's
`_daemon-supervised` supervises the plugin's own pane-watcher loop
(`bin/herdr-tts _daemon`), not the engine daemon — the two are
independent processes, and the supervisor's relaunch rule is unaffected
by the engine daemon's idle exit.

### The provider cache lets go (PN-31 S3)

Providers that hold a resident model in the daemon process (kokoro's ONNX
session) are evicted after 600 s of inactivity. The daemon's main loop
sweeps the cache on every 0.1 s poll interval, so a request-less daemon
releases the model even when no request arrives (previously the sweep ran
only inside `get()`). A request arriving after the window pays an explicit
model reload (a few seconds).

### Synthesis thread cap (PN-31 S1)

The kokoro ONNX session caps ONNX Runtime's **intra-op** threads so a
render's thread count and CPU no longer scale with the machine's cores
(uncapped, one thread per core grew per synthesis — about 46 CPU-seconds
for a 2-second render on a 32-core box; capped, 1.6 s wall / 14.7 CPU-s).

- Knob: `AGENT_TTS_KOKORO_THREADS` (a positive integer).
- Default: `8` — measured: renders stay as fast as uncapped while the
  pool and CPU stop scaling with the core count (4 or 6 threads trade
  wall latency for CPU).
- Invalid or non-positive values warn once and keep the default.
- onnxruntime's once-per-process import still parks about one idle thread
  per core; it stays parked (near-zero CPU) and has no documented cap.

## Development

```bash
cd engine
uv sync --extra dev --extra kokoro
uv run --extra dev --extra kokoro python -m pytest   # always via python -m pytest
uv run --extra dev ruff check src/ tests/
```

Run tests with `HOME`, `TMPDIR`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME`
pointed at a short scratch directory outside the workspace, so nothing
touches live state under `~/.local/state`.
