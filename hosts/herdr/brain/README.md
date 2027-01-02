# herdr-brain

> [!IMPORTANT]
> **Repository Moved to Monorepo**  
> `herdr-brain` has moved to the unified ecosystem monorepo at [`chiptime/agent-tts`](https://github.com/chiptime/agent-tts).  
> All active development, issues, and PRs continue in [`hosts/herdr/brain/`](https://github.com/chiptime/agent-tts/tree/main/hosts/herdr/brain).  
> This standalone repository is now archived and read-only.

Conversational brain service that lets a user talk to AI coding agents
managed by [Herdr](https://herdr.dev). The brain is fully usable over HTTP
and CLI, and ships a thin installable PWA (one-tap call: browser-side speech
recognition → /ask → text + spoken mp3 on the phone).

```
voice (later PWA) ──►  herdr-brain  ──►  herdr CLI  ──►  agent pane (opencode/claude/…)
                          │  ▲
                          │  └── transcript stores (SQLite/JSONL, read-only)
                          └───── herdr-tts CLI surface (mp3 synthesis, contract v1)
```

The brain is the **only** component allowed to write to Herdr, through a
single tool: `send_to_session`.

## Safety model

- Secrets never enter the repo. LLM access uses the OpenAI-compatible client
  with `GLM_API_KEY` / `GLM_BASE_URL` / `GLM_MODEL` environment variables.
- `send_to_session` (→ `herdr agent prompt --wait`) writes into **real live
  agent sessions owned by the user**. Every unit test mocks subprocess for
  all write paths; only read-only checks run live (`scripts/smoke_readonly.sh`).
- Newlines are stripped from prompt text before sending: a literal `\n` is a
  real Enter in the target pane.
- Screen reads are clamped to 60 lines: reading beyond the viewport scrolls
  the operator's real screen on alt-screen agents.
- Audio is synthesized with `--no-play`; playback happens on the client
  (phone/PC browser), never on PC speakers.

## Setup

```bash
cd <repo>/hosts/herdr/brain    # <repo> = your agent-tts checkout
scripts/bootstrap.sh          # creates .venv, installs deps, runs tests
```

Browser and e2e tests also need the Playwright browser build (its version
is pinned to `playwright==1.65.3` in the `pyproject.toml` `dev` extra and
asserted by `tests/test_dependency_pins.py` — a stale venv fails loudly):

```bash
.venv/bin/python -m playwright install chromium
```

### Environment variables

Put your key in `~/.config/herdr-brain/env` (outside the repo, mode 600 —
never commit it). `bin/herdr-brain` reads it from there when `GLM_API_KEY`
is not already exported:

```bash
mkdir -p ~/.config/herdr-brain && chmod 700 ~/.config/herdr-brain
printf 'GLM_API_KEY=%s\n' "<your key>" > ~/.config/herdr-brain/env
chmod 600 ~/.config/herdr-brain/env
```

Interactive shell dotfiles are never scraped: systemd and plugin-launched
daemons do not source them, so the env file is the single stable contract.

| Variable | Default | Purpose |
|---|---|---|
| `GLM_API_KEY` | *(required)* | LLM key (OpenAI-compatible endpoint) |
| `GLM_BASE_URL` | `https://api.z.ai/api/paas/v4/` | LLM base URL |
| `GLM_MODEL` | `glm-5` | LLM model |
| `HERDR_BIN` | *(discovered)* | herdr CLI path; discovery order: `HERDR_BIN` → `herdr` on `PATH` → `$HOMEBREW_PREFIX/bin/herdr` → `brew --prefix`/bin/herdr → `~/.local/bin/herdr` → bare `herdr` |
| `HERDR_TTS_HOME` | sibling `../tts-plugin` of the brain root | herdr-tts root (speech backend; the surface CLI `<home>/bin/herdr-tts` derives from it). An exported, existing directory wins over the sibling default |
| `HERDR_BRAIN_PORT` | `8741` | listen port; order: env → `~/.config/herdr-brain/config.env` → default |
| `HERDR_BRAIN_REMOTE_URL` | *(unset)* | optional remote URL printed by `bin/herdr-brain url`; env or `config.env` only, never inferred |
| `HERDR_BRAIN_VOICE` / `HERDR_BRAIN_RATE` / `HERDR_BRAIN_MAX_CHARS` | `elvira` / `+0%` / `300` | synthesis knobs |
| `HERDR_BRAIN_TTS_ARGS` | *(empty)* | extra engine flags (e.g. `--piper`, `--tldr`) |
| `HERDR_BRAIN_AUDIO_DIR` | `~/.local/state/herdr-brain/audio` | rendered mp3 directory |
| `HERDR_BRAIN_STT_BACKEND` | `hub` | `hub` delegates batch and live STT; `engine` retains the external worker for batch; `builtin` explicitly enables in-process models |
| `HERDR_BRAIN_WHISPER_WS_URL` | `ws://127.0.0.1:8765/ws/transcribe` | llm-hub-whisper transcription WebSocket |
| `HERDR_BRAIN_WHISPER_HEALTH_URL` | `http://127.0.0.1:8766/health` | llm-hub-whisper health endpoint |
| `HERDR_BRAIN_LIVE_STT_MODEL` / `DEVICE` / `COMPUTE` / `FALLBACK_MODEL` | `large-v3` / `cuda` / `int8_float16` / `small` | Local live-model settings used only when `HERDR_BRAIN_STT_BACKEND=builtin` |
| `HERDR_BRAIN_LIVE_STT_VOCABULARY` | `commit, push, PR, rama, herdr, opencode` | technical-vocabulary recognition hint for live transcription (D8/PN-32): the terms ride inside the natural-sentence prompt (default, per-locale); comma/space separated, whitespace-only disables the hint; bounded to 60 terms / 40 chars per term / 300 characters |
| `HERDR_BRAIN_LIVE_STT_PROMPT_STYLE` | *(unset; natural)* | prompt shape for localized live STT (`es`/`en`): unset or `natural` — the default (PN-32) — sends `"Conversación técnica en español: …."` / `"Technical conversation in English: …."`; `legacy` or any other value keeps the old `"También hablamos de …"` / `"We discuss …"` phrasing (unsupported/unset locales always use the bare term list). Rollback: set `legacy` and restart |
| `HERDR_BRAIN_PROMPT_TIMEOUT_MS` | `180000` | default wait for `send_to_session` |
| `HERDR_BRAIN_MAX_TOOL_ROUNDS` | `4` | LLM tool-loop guard |
| `HERDR_BRAIN_SCREEN_LINES` | `40` | default visible lines for `read_screen` |
| `OPENCODE_DB` / `CLAUDE_PROJECTS_ROOT` / `ANTIGRAVITY_ROOT` | store defaults | transcript store overrides (tests) |
| `CODEX_ROOT` | `~/.codex/sessions` | codex rollout transcripts root |
| `GROK_ROOT` | `~/.grok/sessions` | grok Build chat-history root |
| `PI_ROOTS` | `~/.pi/agent/sessions:~/.omp/agent/sessions` | pi/omp session roots (colon-separated list; first root holding the session wins) |
| `HERMES_ROOT` | `~/.hermes` | hermes root (`state.db` plus `profiles/*/state.db`) |
| `CURSOR_ROOT` | `~/.cursor/projects` | Cursor CLI agent-transcript root (`<root>/<project>/agent-transcripts/<sid>/<sid>.jsonl`) |
| `KIRO_ROOT` | `~/.kiro/sessions` | Kiro V3 sessions root (`<root>/<bucket>/<sess_id>/messages.jsonl`) |
| `MUSE_ROOT` | `~/.local/share/muse/sessions` | Muse sessions root (date-partitioned `session.jsonl`) |
| `OPENCODE2_DB` | `~/.local/share/opencode/opencode.db` | OpenCode 2 transcript store (`session_v2`/`session_message`; same physical db as 1.x) |
| `HERDR_BRAIN_OPENCODE_URL` | `http://127.0.0.1:4096` | local opencode server; the PWA answers an agent's approval dialog through its permission API |
| `HERDR_BRAIN_APPROVAL_TOKEN` | *(empty = no auth)* | shared secret for `POST /approval/{id}/action` (ntfy action buttons), as `Authorization: Bearer` or `?token=`. Empty leaves that route as open as the PWA routes |
| `HERDR_BRAIN_STATE_DIR` | `~/.local/state/herdr-brain` | device-pairing state and the audit log (`pairing-pending.json`, `paired-devices.json`, `audit.log`; dir 0700, files 0600, only SHA-256 hashes of credentials on disk) |
| `HERDR_BRAIN_ALLOWED_HOSTS` | *(empty)* | extra allowed `Host` headers beyond loopback and `*.ts.net` (anti DNS-rebinding; see [Device pairing and the access gate](#device-pairing-and-the-access-gate)) |
| `HERDR_BRAIN_ALLOWED_ORIGINS` | *(empty)* | extra allowed `Origin` values (each one's host also joins the Host allowlist) |
| `HERDR_BRAIN_ALLOW_ANY_HOST` | *(empty)* | `1` turns Host validation OFF — the DNS-rebinding hole; warned opt-out for exotic proxies |
| `HERDR_BRAIN_TRUSTED_USER` | *(empty)* | under `tailscale serve`, require a matching `Tailscale-User-Login`; a missing header is rejected too (fail-closed). `HERDR_BRAIN_TRUSTED_USER_OPTIONAL=1` tolerates the missing header |
| `HERDR_BRAIN_DEVICE_HEADER` / `HERDR_BRAIN_DEVICE_ALLOWLIST` | *(empty)* | reverse-proxy device gate: when the header name is set, writes require an allowlisted value in it (absent header ⇒ read-only) |
| `HERDR_BRAIN_AUDIT_CONTENT` | `preview` | audit-log content mode: `preview` keeps a 120-char single-line preview of reply text; `none` redacts every content string to the constant `⟨redacted⟩` (metadata such as outcomes, keys and revisions survives) — see [Audit log](#audit-log) |
| `HERDR_BRAIN_MUX` | `herdr` | terminal multiplexer the brain drives: `herdr`, `tmux` or `zellij` (see [Multiplexers](#multiplexers)) |
| `HERDR_BRAIN_CREW_PORT` | `8747` | the crew listener's own TLS port (S7; bound only when the roster declares a crew — see [Crew federation](#crew-federation-s7-one-lead-peers-over-pinned-mtls)) |
| `HERDR_BRAIN_CREW_HOST` | `127.0.0.1` | the crew listener's bind; set it to the tailnet interface on crew hosts |
| `HERDR_BRAIN_CREW_SECRET` | *(empty)* | the crew secret for the DAEMON (the roster stores only its hash); alternatively write it once to `<state>/crew-secret` (mode 600) |
| `HERDR_BRAIN_PANE_MODEL` | *(on)* | model per pane: `/state`, `/view` and `/herd` carry `model`, the model of the pane session's last assistant request, resolved in the background with the engine CLI `agent-tts last-model` (engine python as for STT: `HERDR_BRAIN_STT_PYTHON`, else the herdr-tts plugin venv) and cached 60 s. Claude, OpenCode, Codex and Antigravity only; every other harness, a missing session or an engine failure is `null`. The PWA shows it in the herd row sub-line. The same payloads carry `context: {used, limit}` (parity F7d, only when known) from the harness's OWN local catalog — OpenCode's `~/.cache/opencode/models.json`, pi's `models-store.json`, omp's `models.db`; `used` comes from the read-only `agent-tts cache-report --json` probe of the last request. No catalog ⇒ the key is absent (the null); a window is never guessed. Set to `off` to never run the CLI |
| `HERDR_BRAIN_SECRET_MASKING` | *(on)* | secret masking on outgoing text (S14): provider API keys, JWTs, PEM private-key blocks, `Authorization: Bearer` tokens, URL credentials and secret-named `KEY=value` assignments are replaced with hint placeholders (`sk-ant-…[masked]`, `[masked:jwt]`; spoken as "clave oculta") in the pane mirror, history pages, reading views, SSE announcements, the LLM live context and speech renders. Set to `off` (also `0`/`false`/`no`) to serve text verbatim; stored data is never rewritten |

### Empty agent reader

If **Vista del agente** has no conversation, it shows an explanation and points
to **Pantalla** for the terminal snapshot. A missing session identifier is
reported separately from a session with no conversation yet. Terminal output
does not hide this notice, and the notice disappears when messages arrive.
The notice does not repair the agent integration or infer a session identity.

## Speech backend contract (surface v1)

**herdr-tts is the brain's official speech backend** — a designed
dependency, not an accidental borrow. herdr-tts is the TUI-native voice
layer *and* the engine that renders every answer and announcement the PWA
plays. herdr-brain requires **herdr-tts with surface contract v1** and
consumes ONLY its versioned CLI surface — everything underneath (engine,
venv, provider flags) is herdr-tts's private detail:

```bash
<HERDR_TTS_HOME>/bin/herdr-tts --contract-version   # must print >= 1
<HERDR_TTS_HOME>/bin/herdr-tts --render-text OUT.mp3 TEXT [--voice V] [--rate R]
```

`HERDR_TTS_HOME` names the herdr-tts repo
root; the CLI is self-sufficient and bootstraps its own environment. The
default is DERIVED from the installation location (`config.py`
`_default_tts_home`): the brain ascends from its own package directory
— up to 6 levels — and takes the first `hosts/herdr/tts-plugin`
sibling directory it finds, so no machine path is embedded. An exported,
existing `HERDR_TTS_HOME` always wins; when the sibling cannot be
derived (a standalone brain install), startup fails loudly with an
actionable error naming `HERDR_TTS_HOME`. The contract is verified once
at boot and surfaced in `/health` as
`"tts": "ok" | "degraded" | "missing"` (`degraded` = contract present but
the herdr-tts daemon is down — PC-speaker channel dead, phone channel
alive). When the surface is unmet the server does NOT crash: text answers
keep working (`/ask` degrades to `audio_url: null`, which the PWA already
tolerates), announcements are skipped, and failures log an explicit error
naming the required surface version.

> The retired `HERDR_TTS_VENV` / `HERDR_TTS_PYTHON` / `HERDR_TTS_ENGINE`
> overrides no longer exist: the brain never touches the venv or the
> engine anymore.

## Deployment (the way to run it)

### Option 1: Native Herdr Plugin (Recommended, cross-platform)

Herdr can manage `herdr-brain` natively as a workflow plugin with supervised lifecycle (Linux & macOS):

```bash
# Link the plugin in Herdr
herdr plugin link .

# When Herdr starts, herdr-brain starts automatically via [[startup]].
# Control and inspect it via plugin actions:
herdr plugin action invoke status --plugin herdr.brain
herdr plugin action invoke restart --plugin herdr.brain
herdr plugin action invoke url --plugin herdr.brain
herdr plugin action invoke call --plugin herdr.brain

# Or directly via the CLI launcher:
bin/herdr-brain status
bin/herdr-brain url
bin/herdr-brain call
bin/herdr-brain restart
bin/herdr-brain stop
```

### Desktop voice call (`herdr brain call`)


`bin/herdr-brain call` opens the voice-call UI — the SAME PWA the
phone uses — in your desktop browser. It is another interface to one
call, not a second voice stack: desktop and mobile share the same
conversation, the same agent inventory and the same pending approvals,
so you can hand over mid-call between phone and laptop.


| Aspect | Behavior |
|---|---|
| Service gate | The command health-checks `localhost:$HERDR_BRAIN_PORT` first; if the service is down it errors honestly and never opens a dead page (and never starts/restarts the service for you). |
| Browser opener | `HERDR_BRAIN_BROWSER` wins if set; otherwise `xdg-open`, then `open` (macOS). A missing or failing opener is an error, not a silent no-op. |
| Microphone consent | The browser's own permission prompt IS the consent gate. The command never bypasses it; a blocked mic falls back to the in-page keyboard. |
| Shared context | Every client adopts the shared call identity from `GET /call/context` at boot AND before every voice utterance routes, and publishes its explicit agent selection via `POST /call/context` (last writer wins, monotonic revision — a stale snapshot can never overwrite a newer selection). The same routing barrier recovers a gate the other device opened, and the server guards the `/ask` supersession boundary: a spoken gate decision («adelante», «no»…) re-explains a pending gate instead of discarding it, while deliberate new work supersedes as always. A failed live-context check drops the utterance with a visible notice rather than sending it to a stale target. |

### Option 2: systemd user unit (optional, Linux daemon mode)

The service can alternatively run as a persistent **systemd user unit** — independent of Herdr lifecycle. This route is optional; the plugin startup route above needs no systemd.

```bash id=install-brain-systemd
export GLM_API_KEY="…"        # optional here; or add it to ~/.config/herdr-brain/env
deploy/install.sh              # idempotent: env file + generated unit + linger + health gate
deploy/install.sh --generate-only   # only render the unit; no systemctl, no env file
```

Run `bin/herdr-brain doctor` for a read-only diagnosis (CLI, audio backend, credentials, daemon, surface contract, STT cache); `bin/herdr-brain doctor --fix-credentials` re-runs only the credential capture.

The unit is **generated**, never committed: the installer discovers the
install location, the venv python, the `herdr` binary
(`HERDR_BIN` → `PATH` → `$HOMEBREW_PREFIX/bin/herdr` → `brew --prefix` →
`~/.local/bin/herdr`; an unresolved binary is a hard failure), the
tts-plugin home, the port and the env file, substitutes them into
`deploy/herdr-brain.service.tmpl`, and writes
`~/.config/systemd/user/herdr-brain.service`. Any placeholder left
unsubstituted aborts the install before anything is changed. `deploy/*.service`
is git-ignored.

What the installer does (safe to re-run):

- reads `GLM_API_KEY` from the installer's own environment (never from
  dotfiles) and merges it into `~/.config/herdr-brain/env` (outside the
  repo, mode 600; the value is never printed; other lines are preserved),
- stops a stray manual herdr-brain instance on the port only when it is
  provably ours (pidfile or the unit's `MainPID`); a foreign listener aborts
  the install untouched (see *Port conflicts* below),
- on upgrade replaces only the unit it generated (stop → regenerate →
  reload → restart); a unit file it did not generate is never overwritten,
- enables linger, starts the unit (`Restart=on-failure`, `RestartSec=3`),
  polls `/health` for up to 10s and prints the journal on failure.

```bash
systemctl --user status herdr-brain     # state + recent log lines
journalctl --user -u herdr-brain -f     # follow
systemctl --user restart herdr-brain    # bounces in ~3s, config included
```

### Port conflicts

The launcher and the installer never signal a process they do not own. If
the port (default `8741`) is held by anything else, they exit with code `98`
and print the PID, the process name, the port and two remedies: pick another
port (`export HERDR_BRAIN_PORT=<free port>`, or persist it in
`~/.config/herdr-brain/config.env`) or stop that process yourself. Our own
previous instance (pidfile) is stopped normally, and a unit-owned listener
is managed through `systemctl --user`, never `kill`.

### Manual run (debugging ONLY)

```bash
# Requires the key in THIS shell, or /ask will 503:
set -a; . ~/.config/herdr-brain/env; set +a
HERDR_BRAIN_HOST=0.0.0.0 .venv/bin/python -m herdr_brain.server
```

> **Warning:** manual `nohup` restarts from tool shells lose
> `GLM_API_KEY` (a key exported only in an interactive shell never reaches
> them) and `/ask` fails with 503 while `/health` stays green. Use
> `bin/herdr-brain` or `deploy/install.sh` to run the server with proper environment discovery.

### Upgrading the herdr-tts renderer (reader cache release step)

Upgrading `herdr-tts` (or changing the reader profile/contract) REQUIRES
bumping `READER_PROFILE_VERSION` in `src/herdr_brain/reader.py`. The
binary's mtime/size is a **false signal** — `bin/herdr-tts` is a thin
entry script whose mtime does not move when the engine underneath
changes — so the version bump is deliberate and is the only cache
invalidation trigger. Without it, the reader serves HTML/anchor maps
produced by the OLD renderer against the NEW speech indices (stale
anchors). Bumping the constant orphans the old
`reader_cache/<old-version>/` tree, which the disk sweep reclaims;
deleting `reader_cache/` by hand is always safe too (it is disposable
and never touches `audio_dir` or transcript stores).

### CLI ask

```bash
# CLI ask — no mic needed; --no-audio skips TTS entirely
.venv/bin/python -m herdr_brain.ask "dime en que estas trabajando" --no-audio
.venv/bin/python -m herdr_brain.ask "resume what you just did"
```

### HTTP surface

```bash
curl -s localhost:8741/health
curl -s localhost:8741/state
# → {"active":true,"pane_id":"w7:p4","agent":"opencode","agent_status":"working",
#     "title":"OpenCode","cwd":"/repo","session_id":"ses_…"}

curl -s localhost:8741/herd
# → [{"pane_id":"w7:p4","agent":"opencode","agent_status":"working","title":"OpenCode",
#     "cwd":"/repo","session_id":"ses_…","focused":true,
#     "last_turn":{"role":"assistant","text":"…"},"last_turn_age_s":12.5,
#     "agent_error":null}, …]
# agent_error is {"name":…,"message":…} when the pane's session stopped on an
# error (usage limit, provider failure, context overflow), read from the
# OpenCode, Claude Code, pi/omp and Antigravity stores; the PWA shows such a
# pane under "Con error" and web push announces it.

# AI provider usage quotas (POST-02): the cached snapshot of the host's
# external `ai-quotas` CLI (5 min TTL, background refresh — never a fresh
# subprocess per request). String fields leave masked; the PWA keys on
# `provider`. Until the first background read lands, the answer is
# available:false + reason:"not-ready". The voice twin is the `check_quotas`
# LLM tool ("¿cuánto me queda de cuota?").
curl -s localhost:8741/quotas
# → {"available":true,"reason":"","stale":false,"fetched_at":"2026-11-26T18:00:00+00:00",
#     "providers":[{"provider":"claude","display_name":"Anthropic Claude","kind":"window",
#     "label":"5h window","used_percent":34.0,"resets_at":"2026-11-26T18:59:59+00:00",
#     "state":"ok","status_indicator":null,"status_summary":null,"detail":null,
#     "cost_today_usd":null,"cost_month_to_date_usd":null}, …]}

# live announcements (SSE) and web push: transitions into done/blocked/error
curl -N localhost:8741/events
# → : connected
# → data: {"type":"transition","pane_id":"w1:p2","agent":"opencode","status":"done",
#          "label":"opencode repo","text":"opencode repo terminó: Migración aplicada",
#          "audio_url":"/audio/ann-<hex>.mp3"}

# web push (S5): the public key the PWA subscribes with (null = soft-off)
curl -s localhost:8741/push/key
# → {"enabled":true,"public_key":"BJyWsP1x…"}
# writes (device-gated + audited): POST /push/subscribe {endpoint,keys,…},
# POST /push/unsubscribe {endpoint}, POST /push/test

# brain messages (S13): operator send + one pane's inbox
curl -s localhost:8741/msg/send -H 'content-type: application/json' \
     -d '{"address":"w1:p2#ses_…","body":"¿cómo va?"}'
# → {"id":"bm_ab12…","state":"typed","reason":""}
curl -s "localhost:8741/msg/inbox?pane_id=w1:p2"


curl -s "localhost:8741/view?pane_id=w1:p2"   # any herd member (default: focused)

curl -s "localhost:8741/conversation?pane_id=w1:p2"
# → {"pane_id":"w1:p2","agent":"opencode","session_id":"ses_…",
#     "turns":[{"role":"user","text":"…full text…"},…],"window":20}
# Last 20 turns, full text (capped at 4000 chars/turn as a token guard).
# The transcript readers have no cursor, so there is no older-page fetch.

curl -s "localhost:8741/history?pane_id=w1:p2&limit=60"
# → {"pane_id":"w1:p2","agent":"opencode","session_id":"ses_…","title":"…",
#     "turns":[{"role":"user","text":"…UNCLIPPED…","created_at":"…"},…],
#     "reason":null,"cursor":"<opaque>","has_more":true,"limit":60}
# The WHOLE transcript, one page at a time: newest-first windows walking
# older via the opaque cursor (each page is chronological inside). The
# cursor keys each page on the served-turn boundary (a content digest
# plus the served count, PN-21): a transcript that GROWS between page
# fetches never re-serves boundary turns, server-side — no reliance on
# any client trim. Turns arrive unclipped; limit is bounded to [1,200];
# a malformed or legacy cursor pages by its offset arithmetic today and
# a vanished boundary degrades to the newest page. An agent with no
# readable history answers {"turns":[],"reason":"no-session"} — never a
# 500.

curl -s "localhost:8741/pane/w1:p2/mirror?lines=40"
# → {"pane_id":"w1:p2","agent":"opencode","status":"working",
#     "runs":[[{"t":"OK","b":true,"fg":"#00cd00"},…],…],"text":"OK build passed…"}
# The visible window as faithful ANSI runs (same parser as the blocked
# dialog path) plus escape-stripped text. No terminal emulation: herdr
# already rendered the grid. lines clamps to [1,60]; an unknown pane is
# a 404; a failed read degrades to empty runs.

curl -s "localhost:8741/screen?pane_id=w1:p2"
# → {"pane_id":"w1:p2","agent":"opencode","screen":"…last ~120 scrollback lines…"}
# Reading view of what scrolled past, masked (S14). The PWA Terminal tab
# consumes it through the "↑ scrollback" button — user-invoked, never a
# boot-time fetch; the tail is kept across tab switches until the pane
# changes. (No JS consumed this endpoint before PN-07.)
# → {"status": {…same as /state…},
#     "transcript": [{"role":"user","text":"…"},{"role":"assistant","text":"…"}],
#     "screen": "…last ~12 visible lines…",
#     "pending": {"detected":true,"kind":"permission","excerpt":"…allow? (y/n)"}}

curl -s localhost:8741/ask -H 'content-type: application/json' \
     -d '{"text":"en que estas trabajando?","session_id":"phone-abc"}'
# → {"answer":"…","pane_id":"w7:p4","agent":"opencode","session_id":"phone-abc",
#     "audio_url":"/audio/<hex>.mp3"}

# start a fresh conversation for one session (also: {"reset":true} on /ask)
curl -s localhost:8741/reset -H 'content-type: application/json' \
     -d '{"session_id":"phone-abc"}'

curl -s localhost:8741/tts -H 'content-type: application/json' \
     -d '{"text":"eco local del PWA"}'
curl -sO localhost:8741/audio/<hex>.mp3    # play on the CLIENT
```

### Conversation memory

`/ask` keeps the last 16 user/assistant turns per `session_id` (in process,
each message clipped at 4000 chars). Omitting `session_id` uses the `default`
session, so old callers keep working. The system message is rebuilt on every
request: static identity/policy text plus a **live context block** (active
agent kind and status, terminal title, cwd, pane id, session id, local time)
that is refreshed each turn and never stored in history. When the pending
detector fires, the block ends with an `ATTENTION: …` line. Follow-ups like
"¿y qué más?" resolve against prior turns; `POST /reset` (or `reset: true`
on `/ask`) starts fresh.

### Announcements ("the call tells you when an agent finishes or needs you")

A background watcher polls the agent list every ~4s and announces
**transitions into `done` or `blocked`** over `GET /events` (Server-Sent
Events). Design choices:

- **Digests, not streaming**: template-based text (no LLM call — instant and
  free), at most two short speakable sentences. `done` uses the first
  sentence of the agent's latest transcript turn (or first screen line);
  `blocked` prefers the pending excerpt. Fallback: "sin detalle disponible".
- **Boot silence**: the first poll snapshots state as a baseline —
  pre-existing agents are never announced.
- **Adaptive cadence**: one loop, one decision site. The baseline poll
  runs every ~4 s; while an SSE subscriber was seen inside the 10 s
  attention window AND some pane is blocked, the next wait shortens to
  ~1.5 s (a dialog worth catching within seconds). Attention decays by
  itself — no per-client timer exists.
- **Debounce**: the same pane+status is not re-announced within 60 s.
- **Text never blocks on TTS**: the mp3 renders best-effort; on failure the
  event still arrives with `audio_url: null`. Announcement files (`ann-*.mp3`)
  are garbage-collected after ~1 h.
- Transitions into `idle` are intentionally not announced in v1.

On the PWA, the **Call tap** opens the EventSource (the user gesture unlocks
autoplay); announcements queue behind any in-flight audio and play through
the same element with a toast showing the digest. The speaker toggle mutes
announcement audio only (a silent toast still appears); chat answers always
play. Install note: if the phone never plays announcements, tap Call once
after reload — browsers require one gesture per session before autoplay.

#### Spoken locale (S4): `es` default, `en` added

Everything the brain SPEAKS is assembled from templates — the watcher
digests («necesita tu atención», «terminó») and the deterministic gate
closers («¿Se envía?», «¿Sí o no?») — and those templates live in
`spoken_lexicon.py` per locale. The call's locale is published once
through the shared context and read by every spoken surface:

```text
POST /call/context {"locale": "en"}    # es (default) | en; anything else is IGNORED
GET  /call/context                     # → …, "locale": "en"
```

Spanish stays byte-identical by default (installed phones and the whole
pre-existing suite pin those exact strings); only an explicit `en`
switches the wording («needs your attention», «finished», "Send it?",
"Yes or no?"). The spoken clarify restate (S14) keeps its Spanish
wording in v1 — it is long product copy, not a closer.

### Web Push (avisos push)

The same watcher that feeds SSE also feeds **Web Push** (VAPID, S5): when
the call is closed and the phone is idle, blocked/done transitions still
reach the lock screen. ntfy stays as it is (its approval action buttons
keep `HERDR_BRAIN_APPROVAL_TOKEN`); Web Push is the brain's own channel,
end-to-end encrypted to each subscribed phone (RFC 8291 payloads and RFC
8292 VAPID signatures, built on the `cryptography` package).

- **Keys**: one VAPID pair per brain, in `<state-dir>/vapid.json` (0600) or
  the `HERDR_BRAIN_VAPID_*` environment (which wins). **No setup step**: the
  service generates its pair on first start and keeps it. Only if the
  state dir cannot be written does push stay **soft-off** (every route
  works, nothing sends). Reusing a pair you already hold is optional —
  `herdr-brain push import <dotenv-path>` replaces it (restart afterwards)
  and prints **only the public key** (the private half never crosses a
  terminal). Each browser still enables notifications explicitly. On
  **Activar**, the PWA registers its subscription with the brain and
  replaces one bound to a different application-server key;
  `herdr-brain push list` shows subscribed endpoints and
  `herdr-brain push test` sends one round-trip notification per device.
- **Coalescing and retraction**: transitions inside a ~2 s window collapse
  into one summary per kind (one agent is named, several are counted). A
  pane handled inside the window never reaches the phone; once delivered,
  the slot retracts (`Resuelto`) or is replaced by whoever still needs you.
  A blocked notification carries the **blocking question** as its body.
- **Visible tab, no toast (PN-08)**: while a PWA window is visible AND
  focused, the service worker skips the system notification — the in-app
  UI already shows the event one screen away from where you are looking
  (Chrome's `userVisibleOnly` fallback never fires while a visible page
  exists). Hidden, unfocused or absent windows get the notification
  exactly as before; both states are pinned by tests.
- **Per-kind mutes (PN-08)**: Ajustes → **Avisos push → Qué notificar**
  has one switch per notification kind (blocked / error / finished /
  resolved / approvals / context cache / the three send trackers), all
  ON by default — a device that never touches them behaves exactly as
  before. Mutes live in the page's localStorage and ride a
  `push-prefs` message to the service worker, which keeps them in its
  own `brain-push-prefs` cache across worker restarts and applies them
  **without any credential**. Unknown kinds and corrupt preferences
  degrade to visible, never to silence.
- **Delivery health at a glance (PN-08)**: the card shows the last
  `Probar` round trip («Última prueba: llegó a N dispositivos · hace
  Xs») — the existing `POST /push/test → {sent}` contract is the only
  measurement of real end-to-end delivery, so the result persists on
  the card (localStorage) instead of vanishing with the toast. No new
  server field, no new endpoint; no test yet renders honest absence.
- **Prompt-cache warning**: a pane idle too long gets one heads-up before
  its hot context dies (5 min TTL, 1 min margin), once per idle period.
  The watcher's poll supplies the activity estimate — no second timer.
- **PWA**: Ajustes → **Avisos push** (Activar / Probar / Desactivar).
  Subscribing uses the service worker's PushManager with the brain's
  public key and the device bearer, so the server attributes the
  subscription to the paired device (write-gated, audited).
- **Gate buttons focus, never approve**: a blocked notification may carry
  Aprobar/Rechazar actions, but the service worker deliberately **never
  answers them itself** — it holds no credential (the device bearer lives
  in the page's localStorage; shipping the server's approval token inside
  a payload would put a write secret on a weaker surface). Every tap only
  focuses or opens the PWA on that gate; the decision then happens in the
  approval card, behind the access gate, like every other write. The gate
  tap lands on `/?gate=<id>` (PN-08): a cold start opens THE approval card
  for that live gate — resolved via the existing `GET /approval/current`
  contract, arms only when the id matches — while an unknown, resolved or
  expired gate gets an honest "ya no está activa" message and an
  already-open window receives the gate as a `brain-open-gate` message
  instead of a reload. The URL parameter is consumed once; the tap itself
  never approves anything.
- **Fail-closed store**: a corrupt `push-subscriptions.json` is never
  reset — subscribe answers a 500 and not one byte changes until the
  operator repairs it (the file holds per-device delivery keys).

### Pending-action detection (heuristic)

`/view.pending` and the LLM hint come from `detect_pending`, which is
**explicitly a heuristic**: it matches the bottom of the visible screen for
permission markers (`y/n`, `allow`, `deny`, `permit`, `approve`,
`confirm`…), error markers (`error`, `failed`, `traceback`) and question
shapes (a line ending in `?`, "press enter"); a `blocked` agent status is a
strong signal by itself. It can false-positive on ordinary output — treat
it as a hint, not ground truth. The brain's prompt enforces the safety
rule that matters: to answer a pending prompt on the user's behalf it must
first `read_screen` and state what would be confirmed — never a blind yes.

### Typed reply to the waiting agent

When the pane you are viewing is showing a prompt, the PWA offers a text
input that delivers **your own words** straight to that exact pane
(`POST /pane/reply` with `{pane_id, text}`): no LLM turn and no approval
gate, because the text comes from the keyboard rather than from speech or
the model. The target must exist — an unknown `pane_id` is a `404` and is
never redirected to the focused pane (a reply silently landing in the wrong
agent would be hard to undo), and any herdr failure is a `502`. `text` is
required, must not be blank, and is capped at 8000 chars.

The input is **not** offered for a pane with `blocked` status, and a `409`
says why: `herdr agent prompt` refuses an agent already waiting at an
approval or question dialog (`agent_blocked`) *before writing any input*, so
text sent there would never arrive. An opencode dialog is answered with the
buttons below instead.

### Destructive-command confirmation (typed replies)

A typed reply goes straight into a real terminal, so the PWA runs a
destructive-command guard before sending it: `static/destructive.js`
(a pure module, unit-tested with `node:test`) flags a small, reviewed set
of **7 patterns from a guard design proven in practice** — recursive `rm`, force-push,
`sudo`, `--force`, `dd if=`, `mkfs`, and a redirect onto a system path.
When the typed text matches, the send requires a **second tap** through a
confirm dialog that names the pattern before `POST /pane/reply` leaves the
phone; the key pad (`/pane/keys`) is unaffected, and a pattern that does
not match sends on the first tap as always. The guard is deliberately
conservative (word-boundary anchored, no false positives on look-alikes
such as "assume"): a false positive costs one extra tap, a false negative
costs a shell.

Since PN-35 the guard **normalizes before classifying**, always in the
direction of flagging more (an extra flag costs one tap; a missed evasion
costs a terminal): the text is classified three times — raw, then with
tag-like markup (`<img …>rm -rf build`, `x <b>rm</b> -rf build`) replaced
by spaces, then with it removed — and any view firing flags the send, so
stripping can only ever add flags; quotes glued inside a word are dropped,
so
`rm '-r'f /tmp/x` reads as the `rm -rf` the shell would run; and Cyrillic
look-alike letters are mapped to their Latin equivalents after lowercasing,
so `sudо reboot` (Cyrillic «о») reads `sudo`. Comparisons (`si a < b`,
`x>y`), arrows (`<-`) and an unclosed `<` never match the tag pattern at
all, and a matched generic like `List<String>` leaves no command behind
once removed, so none of these get flagged; exact word matching keeps
look-alikes like `sudoku` and `ѕudoku` clean, and path operands in a
redirect keep their case (`/DEV/NULL` is not the `/dev/null` silencer).
The server-side
twin (`approval_lexicon.destructive_text_reason`, which refuses — never
censors — a matching voice answer) runs the same normalization and stays in
lockstep through the shared parity corpus
(`tests/fixtures/destructive_parity_cases.json`).

### Verified sends, receipts, Stop and Steer (S12)

A typed reply is no longer a blind send. Before `POST /pane/reply` types
your text, the brain reads the pane screen; after the send it reads it
again on a bounded short poll; and what the terminal actually did comes
back as a **receipt** with a closed outcome set:

| Outcome | Meaning |
|---|---|
| `effective` | the agent visibly took the turn (the send waited to completion) |
| `sent` | submitted, no confirmation yet (the wait expired while the agent works) |
| `typed_not_submitted` | the text sits **typed in the input line** and was never submitted |
| `discarded` | the typed draft was cleared through its receipt |
| `refused` | nothing was written (a blocked agent, or a multiplexer refusal) |
| `unknown` | could not tell — the PWA says so explicitly, never guesses |

The receipt (`{id, outcome, detail}` — detail masked by the secret
masker, never carrying the text) rides the `200` response and is kept in
a bounded in-memory store listed by `GET /pane/receipts?pane_id=`. **Text
is never re-sent automatically**: a `typed_not_submitted` draft is
finished by you, through `POST /pane/receipt/{id}/submit` (presses Enter
— nothing else) or `POST /pane/receipt/{id}/discard` (clears the draft
with `esc`, a key that never types a character and never executes
anything). Both act only while the receipt is still
`typed_not_submitted` (a `409` otherwise), both are write-classified
behind the access gate and audited (`pane.receipt.submit` /
`pane.receipt.discard`). A receipt whose echo survives the follow-up
stays `typed_not_submitted` and re-offers the buttons — the read-back
always wins over the claim.

The PWA shows the outcome in Spanish next to the composer (text nodes
only), and the spoken confirmation says «enviado» **only** for
`effective`/`sent`; `unknown` says so out loud.

**Stop** — interrupt a running turn with `POST /pane/stop {pane_id}`.
The interrupt key comes from a per-harness table of **verified
recipes** (see `send_receipts.py`): `esc` ×1 for claude, codex, pi and
agy/antigravity, `esc` ×2 for opencode (one `esc` only arms on 1.19.5
— its own footer says "esc again to interrupt"), plus the reference
product's verified `esc` rows for kiro, muse and omp. A harness
outside the table is refused with a `422` — the brain will not guess
an interrupt into a terminal it cannot reason about. Every `/herd`
entry carries the additive `can_stop`/`can_steer` flags so the PWA
knows the capability per pane: for a pane that cannot stop, the Stop
button renders **disabled** with the explanation «Este agente no tiene
un Stop verificado». In the PWA the Stop button arms with a
**double tap**: the first tap arms for ~3 s (the button says so), only
the second tap inside the window sends. **Stop also works by voice**
(«para al agente» / «stop»): the `stop_agent` tool is advertised to the
model as a **gated** action — the spoken path proposes the SAME approval
gate a send uses (never bypassing the verbal binding), and the user's
confirmation executes the frozen interrupt through the approve replay.
Voice and button read the SAME per-harness table.

**Steer** — inject a message into a RUNNING turn with
`POST /pane/reply` plus `steer: true`. Accepted only for harnesses the
steer table names (claude, opencode, codex, pi — live-verified mid-turn
acceptance — plus the reference-verified kiro, muse, omp); anything
else is a `422` with the alternative spelled out. The PWA
exposes steer **only** as a deliberate secondary action — press and
hold Enviar (~0.6 s); a normal tap never steers — and there is no
visible steer control.

Compatibility: the pre-S12 mapping is unchanged — `delivered` stays
`200 {ok: true, pane_id}` (plus the receipt), `blocked` 409,
`unknown_pane` 404, herdr failures 502. The one honest refinement: a
draft the terminal never took now answers `ok: false` with its receipt
instead of pretending it was delivered.

### Send tracking: every send reaches a visible outcome (parity-f7g)

A receipt says what the terminal did **at send time**; the tracker
follows the turn **after** it. Every `POST /pane/reply` whose receipt
outcome is `sent`, `effective` or `unknown` starts one bounded
in-memory tracker keyed by the receipt id, fed by the watcher's
EXISTING poll (no second herdr timer; while any tracker is
non-terminal the watcher rides its fast 1.5 s cadence).

States: `sent` → `started` (pane seen `working`) → `working` → one
terminal `done` | `blocked` | `error` | `no_start` | `pane_gone` |
`superseded` | `expired`. `effective` receipts (the turn completed
inside the 3 s send window) are born terminal `done`. A newer send to
the same pane supersedes the older tracker. `stalled` is a
NON-terminal flag that clears when activity resumes. Thresholds
(accepted defaults): `no_start` after **15 s** without the pane ever
working and without completion evidence; `stalled` (opencode only)
after **3 min** of `working` with no new store activity; every
tracker ends after a hard cap of **30 min** as `expired` — nothing
leaks.

A status the pane **already had when the send started is not
completion evidence** (herdr keeps `done` until the pane is viewed, so
a pane that never picked the send up still reports its pre-existing
`done` on the next poll). The tracker pins the pane's send-time status
— the watcher's last-known baseline when `/pane/reply` has it, else
its own first observation — and `done` requires one of: work seen
after the send, a status the pane **reached after leaving** its start
status, or harness evidence. A pane stuck at its pre-existing
`done`/`idle` therefore surfaces `no_start` at 15 s.

For **opencode** panes the tracker also reads the local store
(read-only SQLite, `mode=ro`, never raises): activity is the newest
`time_updated` of the session's rows after the send; an assistant
error row after the send ends the tracker `error` **even while herdr
still says `working`** (a deliberate exception to `read_session_error`
— same `MessageAbortedError` filter); an assistant message completed
after the send while the pane rests means `done`. Other harnesses
track on herdr status alone. Error text is masked by the secret masker
before it leaves the server.

**Transport (the PWA contract).** Every state change publishes one
SSE event on the existing hub:

```json
{"type": "send.track", "receipt_id": "rct-…", "pane_id": "w1:p2",
 "seq": 4, "state": "working", "elapsed_s": 12.3,
 "last_activity_at": 1732000012.4, "stalled": true,
 "error": {"name": "APIError", "message": "…"}}
```

(`last_activity_at` only when known, `stalled` only when true, `error`
only on `error` — epoch seconds, wall clock.) `working` is announced
once; `elapsed_s`/`last_activity_at` keep advancing in the receipts
listing, which every receipt gains **additively**:

```json
GET /pane/receipts?pane_id=w1:p2  →  {"receipts": [{"id": "rct-…", …,
  "track": {"state": "working", "seq": 4, "sent_at": 1732000000.0,
            "elapsed_s": 12.3, "stalled": false}}]}
```

Every payload and the `track` snapshot carry `seq`, a per-receipt
monotonically increasing counter bumped on each state/flag change.
Delivery is order-preserving server-side (events are computed under
the tracker lock and delivered through a single emitter condition, so
a later `seq` is never published before an earlier one — a blocking
publish callback parks the chain, bounded, but never the state
machine), and the PWA ignores any update whose `seq` is lower than the
one it already holds for that receipt, so a late poll response can
never roll the card back. Receipts without trackers (everything
pre-f7g, and legacy tool doubles) serialize exactly as before — no
`track` key at all.

**Push.** `no_start`, `stalled` episodes and opencode errors caught
while herdr says `working` dispatch a WebPush through the push
coordinator's tracked-send slot (one collapse key per pane, Spanish
copy: «El envío a … falló / no arrancó / parece colgado»). `done`,
`blocked` and herdr-derived errors never push from the tracker — the
watcher's announcements already cover them; nothing double-notifies.

**Watcher fixes that came with it (S6).** The 60 s debounce no longer
swallows a NEW turn's done/error (a pane that went back to `working`
announces again; idle-flapping stays debounced), and a pane that
vanishes while a send is still in flight ends its tracker `pane_gone`
instead of being retracted as «Resuelto: ya no necesita tu atención».

**The PWA tracker card (S5).** The phone does not stop at the receipt:
a tracked outcome paints a persistent card under the composer — one
per pane, in `send-track.js` (pure model) + `app.js` (DOM, text nodes
only) — that follows the send to its outcome: «Enviado», «Empezó»,
«Trabajando · 1:23» (the elapsed ticks locally every second from
`sent_at`, in an `aria-hidden` span so the card's `aria-live` region
announces state changes, not seconds), «Parece colgado (3 min sin
actividad)» while `stalled`, and one terminal line («Terminó», «Te
espera en un diálogo», «Error: …» with the masked message, «No arrancó
en 15 s — revisa el agente», «El pane se cerró», «Reemplazado por un
envío nuevo», «Sin noticias tras 30 min») with a ✕ dismiss. State
arrives from BOTH feeds — `send.track` SSE events and the `track`
object on `GET /pane/receipts` — whichever lands first wins, so the
card converges even with the event stream down. The card never
regresses: a terminal state is final, a start for a receipt the map
already knows never regresses it (the terminal event may beat the POST
response), a lower `seq` than the one held is ignored, and a dismissed
receipt id stays dismissed (bounded per-pane memory) — only a NEW
receipt id can show a card again. For the first ~12 s
after a send the receipts poll rides a 1.5 s hot cadence (gated inside
the app's existing 1 s tick — no second interval), then returns to the
normal 5 s. A new send to the pane replaces the card; switching panes
repaints that pane's own tracker from the per-pane map; the submit/
discard follow-ups (untracked outcomes server-side) never start one.

### Key pad: answering a blocked agent's dialog

That dialog is answered with **keys** instead, through `POST /pane/keys`
with `{pane_id, keys}` — the one surface herdr documents for it
(`herdr agent send-keys`, which validates every key before writing a byte).
When the viewed pane is `blocked`, the PWA swaps the text input for a key
pad: `←` `→` `↑` `↓` `Tab` `Esc` `Enter`, one deliberate key per tap. The
pad never auto-selects an option, so choosing and confirming stay your
decision — it will not answer a permission prompt for you.

The key pad answers nothing blind: while the viewed pane is `blocked`, `/view`
also carries **`screen_runs`** — the same screen WITH its colour and weight,
read through `herdr agent read --format ansi` and emitted as plain JSON runs
(`{t, fg?, bg?, b?}`). "Which option of the dialog is selected" exists ONLY in
that styling, so reading the plain text threw the signal away and left you
pressing keys without knowing what they would confirm. The PWA paints the runs
with `createElement` + `textContent`: a faithful mirror that interprets
nothing, and that cannot let terminal output inject markup.

`keys` is a **closed set** (`up`, `down`, `left`, `right`, `enter`, `esc`,
`tab`, `ctrl+u`, `ctrl+k`, and the digits `0`–`9` — the dialogs that print
numbered options commit on the digit); anything else, an empty list, or more
than 8 keys is a `422` before any CLI work. The harness grammar PN-20 probed
(`shift+tab`, `f1`–`f12`, `alt+f1`–`alt+f12`) rides the **preset door**
(`POST /operator/preset`) only — this dialog route stays exactly as closed as
it ever was. An unknown `pane_id` is a `404` and is never
redirected — answering the *wrong* agent's permission dialog would be silent
and hard to undo. Any herdr failure is a `502`.

### Dialogs by harness: recognized options as buttons

When the viewed pane is blocked, the brain tries to READ its dialog with a
per-harness recognizer (`src/herdr_brain/dialogs/`). A recognized dialog
turns each option into a **native button** above the key pad; `/view` carries
it as the `structured` field (question, options with label and description,
kind, and a `fingerprint` — never the key recipes, which stay server-side):

```json
"structured": {
  "unread": false, "agent": "claude", "kind": "select",
  "question": "Which fruit do you want?",
  "options": [{"label": "Manzana", "description": "", "checked": null}],
  "fingerprint": "…", "recipe": "keys"
}
```

A tap posts `POST /pane/dialog/answer {pane_id, fingerprint, option}`. The
server **re-reads the pane** and re-derives the dialog: a screen whose
fingerprint moved under the tap is a `409` and nothing is sent. Options whose
screen prints a number are answered with that digit (plus `enter` where the
dialog's footer says so); dialogs without digits are answered by the guard's
pointer walk (one arrow, a re-read, only then the commit). Every attempt is
audited as `pane.dialog.answer`, and the route is device-gated like every
other write.

Dialogs the recognizers deliberately do NOT trust — a parked card that
swallows digits, pi's multi-select — come back as `"unread": true` and the
PWA shows the explicit **"No puedo leer este diálogo"** card with the manual
key pad as the way out. A notes field that owns the keyboard rides the
additive **`feedback.focused`** state instead (PN-21): the dialog stays
readable, the payload states the cause (`"feedback":{"focused":true,
"cause":"notes_own_keyboard"}`) and carries NO answer recipes, so the PWA
renders every option **disabled** under the stated cause line and the
answer endpoint's own refusal keeps it unanswerable server-side — close the
notes field in the terminal and the same dialog turns answerable again. A
state the recognizer cannot classify keeps the unread card. A blocked
screen no recognizer claimed at all keeps the pre-existing state (the
legacy preview or the plain blocked/unknown pending notice, always the key
pad) and `/view` carries no `structured` field for it: the field is
additive, so every pane without a recognized dialog keeps its exact
previous shape. Nothing is ever guessed.

Support matrix (recognizers fail closed: anything unrecognized stays on the
key pad):

| Harness | Recognized dialogs | Recipe |
|---|---|---|
| claude | select, permission, trust, wizard steps | digit (+`enter` on select family) |
| codex | folder trust, exec approval, `request_user_input` | digit alone (notes state → focused) |
| grok | radio ask, permission card | digit alone (parked → unread) |
| pi / omp | the Ask box (single select) | pointer walk (multi-select → unread) |
| opencode (1.x) | question bar, permission pill | digit alone / walk |
| opencode2 (2.x) | question bar (session_v2 generation) | digit alone |
| antigravity (agy) | pointed numbered lists | pointer walk (no digit verified) |
| kiro | approval panel, workspace trust | pointer walk (`Always …` rows never buttons) |
| muse | approval, single/multi select, trust | digit (jump) + `enter`; trust digit alone (open note row → focused) |
| cursor | none (dialogs replace the input box and no recipe is verified) | unread card + key pad |

Rows that PERSIST a rule (codex/grok "don't ask again", kiro "Always
allow/deny", muse "Always allow") are never buttons: the one-shot and reject
rows are, so a tap can never change a session's approval rules by accident.

The spoken path gains the same reading: when the generic heuristic cannot
parse a screen but the pane's harness has a recognizer, the structured
options shape what the voice reads (labels, descriptions, selection).
Answering by voice stays under the existing S8/S9 binding — the user's
explicit words, the dialog's known selection, arrow-walked within the key
budget, with every refusal pressing nothing. Multi-select and free-text
questions are answered by voice through the SAME guarded choreography a
tap uses: a spoken set ("marca la uno y la tres" with the model's
`choices`) resolves from the user's words into the verified
toggle-and-submit recipe, and a spoken free-text answer ("responde: …"
with the row's `option` and `text`) is typed through the verified
clear-type-verify recipe — a text matching the destructive analyzer is
refused outright, because voice has no second tap.

### Answering an opencode approval dialog

A blocked pane whose agent is opencode gets **three buttons** instead of the
key pad: `Permitir una vez`, `Permitir siempre` and `Rechazar`. They map
one-to-one onto opencode's own permission contract — `once`, `always`,
`reject` — and travel through its local API:

```text
GET  /pane/permission?pane_id=…   -> {pending: {request_id, permission, patterns} | null}
POST /pane/permission/reply       -> {"request_id", "reply", "message"?} -> {ok}
```

The pane is matched to its request by the opencode session id herdr already
reports for that pane; an unknown pane is a `404` and is never redirected to
the focused one. A request already gone (answered elsewhere, or expired) is a
`404`, and an unreachable opencode server is a `502` — never a silent
"nothing pending", which would read as "there is nothing to answer". `reply`
is validated at the edge, so an invented answer is a `422` and never reaches
opencode as a guess.

These two routes are **PWA-only and deliberately absent from the LLM tool
schema**: the same capability in the model's hands would let an agent approve
its own request, which is exactly what the dialog exists to prevent.

`Permitir siempre` writes a persisted rule — `GET /api/permission/saved` on
the opencode server lists them as `{id, projectID, action, resource}` — so it
is the least prominent of the three. The PWA cannot yet list or remove those
rules.

A blocked pane whose dialog is **not** opencode's — claude, codex, agy —
keeps the key pad above: those dialogs are answered with deliberate key
presses, one tap at a time, never auto-answered.

### Held Claude permissions (`herdr-brain hooks`, parity-f7e S3)

Claude Code can hand its permission prompts to the brain instead of the
terminal: a `PreToolUse` hook blocks on a local brain unix socket and the
decision comes from the PWA card or your voice — no screen reading, no
keys. Installing is explicit and reversible:

```bash
bin/herdr-brain hooks install    # adds ONE marked hook entry to ~/.claude/settings.json
bin/herdr-brain hooks status     # read-only report
bin/herdr-brain hooks uninstall  # removes exactly that entry
```

`install` defaults to the user's `~/.claude/settings.json` (`--settings
<path>` overrides, `--matcher` and `--timeout-s` tune the tool pattern and
the deny deadline). It is idempotent — never a duplicate entry — and
preserves every other key and hook in the file as JSON. The installed
command pins the venv python, the package `src` and the brain state dir, so
it resolves identically from any cwd; it carries no credential.

With the hook installed, Claude's gated tool calls surface as a global
**Permiso de Claude pendiente** card in the PWA (any Claude pane, not just
the viewed one) and as a web push. Answer from the PWA:

```text
GET  /hook/permissions                    -> {pending: [{request_id, tool_name, summary, …}]}
POST /hook/permissions/{request_id}/answer -> {"decision": "allow" | "deny"} -> {ok}
```

…or by voice: the live context speaks the held request and `answer_hold`
resolves your exact words through the approval lexicon («dale»/«sí» allows,
«no»/«cancela» denies). A decision applies exactly once; a second answer is
a `409`, an unknown id a `404`.

**Deny by default, everywhere**: no answer before the timeout, the brain
being down, a missing socket, malformed input or reply, or any error — the
hook always prints Claude's decision contract with `permissionDecision:
"deny"` (a hook that dies without JSON would be non-blocking in Claude
Code, so the deny always lands first; Claude's own `timeout` is the deny
deadline plus a margin). The socket is `0600` under the brain's state dir
(same user only) and needs no device bearer. `tool_input` is masked before
it is truncated for the card, the push and the spoken context, and push
payloads never carry approval tokens — a tap only wakes the PWA. Every hold
and every decision lands in the audit log (`hook.hold`,
`hook.permission.answer`). The voice tool is advertised only when the broker
is wired, and — like the opencode surface above — the PWA routes are never
in the model's tool schema.

### Brain messages (`herdr-brain msg`, S13)

Short messages between agent panes, and from the operator, delivered by
typing one header line into the **idle** receiver's pane. An address is
`<pane>#<session-token>` — the token pins which conversation was meant,
so a replaced agent refuses the message instead of a stranger reading it.
Messages never confer authority: the header always says who spoke.

- **From the PWA**: the cockpit's **✉ Mensaje** button (shown when the
  viewed pane has a live agent session) sends through `POST /msg/send`
  with the device's label as the sender — write-gated and audited, with
  the walky service owning delivery. A busy receiver is **held**, not
  dropped: the message types itself when the pane goes idle, up to 60
  minutes, then waits in the receiver's inbox. The toast speaks that
  honestly (delivered / held / refused with the server's reason).
- **From a pane**: `herdr-brain msg who|send|reply|inbox|status|cancel`
  (run inside a herdr pane — the pane environment is the identity).
- **Anti-loop rails**: 4000-char cap, 30 messages per sender and 6 per
  pair per 10 minutes, a 4-hop reply-chain limit, and no self-sends.
- **Delivery**: the running server's watcher poll drives the delivery
  tick (no second timer); the CLI also ticks on send.

#### Across crew machines

With an enrolled crew, `herdr-brain msg who` also lists remote panes as
`<host>:<pane>#<session-token>`, and explicitly lists unreachable hosts.
Copy the complete address, including the session token:

```bash
herdr-brain msg who
herdr-brain msg send 'host-b:w1:p2#session-token' 'The API change is ready.'
herdr-brain msg status 'host-b:bm_messageid'
```

Peers communicate through the lead, using the existing pinned mTLS and
crew secret. The owner host stores and delivers the message; its inbox
header includes the origin host so `reply` returns to the right machine.
The PWA's `POST /msg/send` accepts the same remote addresses without
changing its device authentication. Local addresses and solo CLI output
keep their previous meaning.

- `status` and `cancel` ask the owner; a lost answer is **uncertain**,
  never proof of delivery or cancellation. Do not resend blindly.
- A read-only destination check refuses an offline or replaced pane
  before recording a message. Once dispatch begins, a lost outcome
  leaves an uncertain receipt; no automatic retry is performed.
- Sender and pair limits cover incoming and outgoing messages, keyed
  by host to distinguish identically named panes. Only an authenticated
  lead can relay another member's origin. Crew hosts are trusted to
  attest their own local panes; this is not a multi-tenant boundary.
- Private receipts use `<state_dir>/crew-outbox/messages/ledger.json`
  (0600), separate from the unchanged local inbox format. The owner's
  admission/cancel/delivery transitions share a cross-process lock;
  network calls do not hold that lock. Audit previews are masked on
  the origin, relay and owner; message text is masked before dispatch.

Validation with in-memory crew transports and loopback TLS is not a
live deployment test. Before cutover, exercise send, reply, hold, status
and cancel on two enrolled machines, including an unavailable peer.

### Operator surfaces: replies, commands, key presets, launchers (S3)

Four TOML files under the brain's config dir (`~/.config/herdr-brain/`,
overridable via `HERDR_BRAIN_CONFIG_DIR`) turn the operator's habits
into panel surfaces. Validation is row by row: a malformed row is
**skipped** with one logged reason while its healthy siblings keep
serving, and files reload by mtime on the next request — no restart.
If a file cannot be parsed, the running server logs a warning once for
that version and keeps serving that file's last valid rows — except the
launchers file, which is an execution allowlist and fails closed: a
broken `launchers.toml` serves no launchers, so a removal edit the
reload never observed cannot be outlived by a stale authorization. A
file that has never parsed serves no rows, and a parseable edit
replaces the catalog even if every row fails validation. `roots.toml`
is not a dock catalog and fails closed as well.

| File | Rows | Serves |
|---|---|---|
| `quick-replies.toml` | `[[replies]]` `label`+`text` (+`scope`) | the PWA reply dock (sent via `POST /pane/reply`) |
| `commands.toml` | `[[commands]]` `label`+`command` (starts `/`) (+`confirm`) | the slash palette (a trailing space leaves the composer open) |
| `keys.toml` | `[[keys]]` `label`+`keys` (send-key allowlist only) (+`danger`) | labelled key presets |
| `launchers.toml` | `[[launchers]]` `label`+`argv` (+`cwd`,`no_prompts`) | the launch allowlist — shells only |

Rows are identified by `id` (explicit) or a slug of the label, and
`scope = "<agent-family>"` makes the row REPLACE the global catalog for
that family (substitution, not fusion).

Preset key names are normalized at load time (for example, `Down` →
`down` and `Escape` → `esc`), still subject to the existing eight-key
limit and send-key allowlist. The preset grammar is the harness grammar
probed live against herdr (PN-20): arrows, `enter`/`esc`/`tab`,
`ctrl+u`/`ctrl+k`, digits `0`–`9`, plus `shift+tab` (the harness chord),
`f1`–`f12` and `alt+f1`–`alt+f12`. A name the live dialect rejects
never enters the allowlist — admission is the dialect's decision, not
the catalog's. A failed preset request shows a localized
error in the PWA without retrying automatically. Launcher arguments
containing control characters (including bidi controls), line separators
or paragraph separators cause the whole row to be skipped, not rewritten.

**Operator markings (PN-20).** A `[[commands]]` row may set
`confirm = true`: the dock then sends it ONLY through the confirmation
card — every send gets the deliberate second tap, even when the
destructive lexicon would pass the text (the lexicon still runs on the
verified reply path; both guards stand). A `[[keys]]` row may set
`danger = true`: the dock arms it on the first tap and sends on the
second, and a server `409 confirmation_required` re-arms it. Rows
without the markings load and behave exactly as before, and the dock
renders marked rows with an honest badge and title.

**Command palette (PN-21).** Typing `/` as the first character of the
composer opens the palette over the SAME rows the dock renders — it
reads the dock's own model (the boot `/operator/config` fetch stays the
only source; never a second fetch) — each entry showing its description
(a quick reply's text, a command's line, a preset's keys). Typing
filters (accent- and case-insensitive), ↑/↓ move, Enter picks, and a
pick dispatches through the dock's own paths: a complete command sends
through the verified reply path (destructive guard and markings
included), an argument-hint command (trailing space) only fills the
composer. Escape, the transparent backdrop, or erasing the leading `/`
dismiss it with ZERO sends; entries are TEXT nodes with honest ≥44 px
touch targets, and every chrome string exists in `es` and `en`.

Routes (the launcher/key shapes are a frozen contract for the PWA):

```text
GET  /operator/config?agent=<family>
#  → {"quick_replies":[{"id","label","text"}],
#      "commands":[{"id","label","command","confirm"}],
#      "key_presets":[{"id","label","keys","danger"}],
#      "launchers":[{"id","label","no_prompts"}]}   ← argv NEVER crosses
POST /operator/launch  {"id", "confirm"?}
#  names a launcher row by id — 404 unknown, 409 "confirmation_required"
#  (a no_prompts row without confirm) or "cwd_missing"; executes via
#  mux create_tab + pane_run(plan.command_line); audited operator.launch
POST /operator/preset  {"pane_id", "id"}
#  keys resolved SERVER-side by the pane's agent family, sent through
#  the /pane/keys path; audited operator.preset
```

Both writes are classified writes (device gate + audit) and neither is
exposed to the LLM. A client can never supply a command line or a key
sequence — only the id of a row the operator authored.

```bash
bin/herdr-brain config check     # validates files on disk; exit 1 on any issue
```

Brain and Collie use the same four filenames but different schemas.
See [the Collie compatibility report](operator-toml-compatibility.md)
before copying a catalog between them.

## Device pairing and the access gate

Every route runs behind a fail-closed access gate (device pairing, F1), and
once at least one device is paired, **every write AND every read** requires
that device's bearer token (S11) — except the surfaces that must answer
before any credential can exist: `/health`, the PWA shell and its static
assets (`/`, `*.js`, `*.css`, icons, the manifest, the service worker),
`POST /pair` (the bootstrap itself), `POST /approval/{id}/action` (keeps
`HERDR_BRAIN_APPROVAL_TOKEN`, because ntfy cannot attach a device bearer),
the `/speech/{id}/*` transport (job-token bound, unchanged) and the
tts-plugin notification deep link `GET /pane/<pane_id>` (PN-34): a
notification tap is a top-level navigation that carries no device bearer
(the PWA keeps its token in `localStorage` and the service worker passes
`/pane/` to the network), and the route is a pure redirect to this same
shell — the same 302 whether or not the pane exists — so it reveals
nothing the shell would not answer anyway. The exemption is bound to the
route's own validation: one path segment, at most 128 characters, no
CR/LF, GET only; every other read under `/pane/` (`/pane/receipts`,
`/pane/models`, `/pane/permission`, `GET /pane/<id>/mirror`) and every
non-GET method on `/pane/<id>` keep demanding the credential:

- **Host allowlist (always on)** — the request's `Host` must be a loopback
  form, any `*.ts.net` name (so the phone's
  `https://<machine>.<tailnet>.ts.net:8443` access keeps working with no
  new configuration), a `HERDR_BRAIN_ALLOWED_HOSTS` entry, or the host of a
  `HERDR_BRAIN_ALLOWED_ORIGINS` origin. Anything else is a 403 before
  any other logic (anti DNS-rebinding). `HERDR_BRAIN_ALLOW_ANY_HOST=1` is
  the warned opt-out.
- **Origin/CSRF** — an `Origin`, when present, must be same-origin with
  the Host (or explicitly allowed); a write — or `POST /pair`, which
  mints a write credential — with no `Origin` from a non-loopback Host
  is rejected (browsers always send `Origin` on POSTs, so the PWA is
  unaffected). Reads never require `Origin`.
- **Optional identity/device gates** — `HERDR_BRAIN_TRUSTED_USER`
  (Tailscale-User-Login under `tailscale serve`, fail-closed) and
  `HERDR_BRAIN_DEVICE_HEADER`/`HERDR_BRAIN_DEVICE_ALLOWLIST` for reverse
  proxies.
- **Device pairing** — `bin/herdr-brain pair` mints a one-time 8-character
  code (10 min TTL, 5 attempts, only its hash on disk). The phone spends
  it in **Ajustes → Emparejar** and receives a 256-bit bearer token shown
  exactly once; the PWA stores it in `localStorage` and attaches
  `Authorization: Bearer` on every fetch (reads included). `bin/herdr-brain
  devices list` / `devices revoke <label>` manage the registry; a
  revocation or an expiry change applies on the device's next request, no
  restart. These CLI verbs — and every `pair` mint — land in the audit
  trail like their HTTP twins (`device.revoke` / `pair.mint` with
  `via: "cli"`; the pairing code itself never does).
- **`/pair` rate limit** — at most 10 claim attempts per client address
  per minute, then a 429 with a `Retry-After`; a refused attempt consumes
  nothing (in-process budget, the pairing files stay untouched).
  The service disables proxy-header rewriting so a caller cannot change
  its limiter identity with `X-Forwarded-For`. Connections from a
  co-located reverse proxy share that proxy's transport-peer budget.
- **Token expiry (optional, per device)** — `bin/herdr-brain pair
  --expires <dur>` enrols the claiming device with a deadline (counted
  from pairing; `30d`, `12h`, `45m`, `90s` — one value, one unit),
  `devices set-expiry <label> <dur>` arms or re-arms it and
  `devices clear-expiry <label>` removes it (`devices list` shows the
  deadline). An expired token answers 403 `dispositivo caducado` and the
  PWA offers re-pairing; a registry entry from before the feature (no
  `expiresAt`) never expires.

**With no device paired, every route behaves exactly as before** — the
requirement turns on with the first pairing. **Migration note:** pairing
the first device removes access from every unpaired client (the PWA
offers the pairing flow on the "not paired" 403 — on reads too).
`POST /approval/{id}/action` keeps `HERDR_BRAIN_APPROVAL_TOKEN` alone,
because ntfy cannot attach a device bearer (and sends no `Origin`);
write-gated routes are `/pane/reply`,
`/pane/keys`, `/pane/permission/reply`, `/approval/{id}/approve|reject|resolve`,
`PATCH /approval/{id}`, `/ask`, `/transcribe`, `/reset` and
`/devices/revoke`.

**EventSource and `<audio src>` cannot send headers**, so exactly
`GET /events` and `GET /audio/{name}` also accept the credential as a
`?device_token=` query parameter; the PWA appends it on those two
transports only, and the gate ignores the parameter everywhere else —
never on a write. The parameter never reaches the logs this project
controls: the uvicorn access log runs through a redaction filter that
rewrites any `device_token=` value out of the line (`log_config=None`
keeps uvicorn from installing its own unfiltered access handler).
Encoded parameter names and repeated token parameters are redacted too.
After pairing or revocation, the PWA replaces its single event stream
with one using the current credential; queued media uses the current
credential when playback actually begins.

The requirement fails CLOSED: a corrupt, truncated or entry-incomplete
`paired-devices.json` keeps every write refused with no device
authorized — only an absent file or a well-formed zero-device registry
(the file revoking the last device writes) leaves writes open, and
`herdr-brain pair` always recovers the state (a claim rewrites a valid
registry). When that claim replaces a CORRUPT file, it first copies the
original bytes to `paired-devices.json.corrupt-<unix-timestamp>` in the
state dir (0600, never overwriting an earlier backup) and says so — the
`POST /pair` answer carries additive `recovered`/`backup` fields the
PWA shows as a note, `devices list` names any `.corrupt-*` backup on
disk (and says when the live registry is corrupt), and
`devices restore <backup>` (CLI-only, audited, `device.restore`) puts a
backup's devices back with their `tokenHash` intact — the phones
holding those tokens work again with no re-pairing. A backup that
coerces to zero usable devices is refused: a restore can never un-arm
the gate. A present-but-unusable `expiresAt` drops the entry (it never
widens into "never expires"). `pair --label` refuses an unusable label
(empty after trimming, or over 48 characters) instead of silently letting
the phone choose one; the state directory is retightened to `0700`
(files `0600`) even when the nested audio directory created it first
with the default umask.

Routes on a blocked device answer 403 `dispositivo no emparejado` (or
`dispositivo caducado`); a revoked or expired device loses reads and
writes alike — the recovery is the pairing flow.

Both permission routes above are PWA-only and carry the device bearer like
every other write. `HERDR_BRAIN_APPROVAL_TOKEN` protects only the ntfy
action route, because ntfy is a third party that cannot send headers.

The brain also serves its mobile PWA same-origin at `/` (static assets in
`src/herdr_brain/static/`, mounted after the API routes): no CORS anywhere.

#### PWA shell modules (PN-22, phase 1 of the `app.js` partition)

The page is plain `<script>` tags, no bundler: each module is an IIFE that
exposes a `window.X` factory (`module.exports` for `node --test`) and is
loaded BEFORE `app.js`. `app.js` creates them just before boot with every
dependency injected — a module never reaches into `app.js` locals; shared
mutable state crosses the seam through accessor closures, and `app.js`
keeps only same-name glue forwards for the call sites that stayed.

| Module | Global | Owns |
|---|---|---|
| `call-engine.js` | `CallEngine.createCallEngine` | the live call: state machine + pill/strip, drawer, timer, audio queue + karaoke + glance replay state, the three voice engines, barge-in, ask pipeline, voice diagnostics, consult UI |
| `cockpit.js` | `Cockpit.createCockpit` | the cockpit view: agent tabs, glance turn list, terminal mirror, workspace files, Historial, fullscreen |
| `herd-sheet.js` | `HerdSheet.createHerdSheet` | the conversation sheet: herd render + selection, the adaptive left rail (`@rail-pure`), Espacios (`@spaces-pure`) |

Load order in `index.html`: `call-engine.js` → `cockpit.js` → `herd-sheet.js`
→ … → `app.js`; all three are in `sw.js` `SHELL_ASSETS`, in
`tests/browser/pwa_static.py`, and pinned in `EXPECTED_DIGESTS`. The pane
cards (composer, receipts, dialogs, wizard), the events hub, pairing, the
approval gate and the new-session sheets stay in `app.js` (phase 2).
Contracts: `tests/js/pn22-modules.test.js`; base-vs-candidate byte
stability: `tests/browser/test_pn22_differential.py`.

## Multiplexers

`HERDR_BRAIN_MUX` chooses the multiplexer: `herdr` (default), `tmux` or
`zellij`; binaries can be overridden with `HERDR_BIN`, `HERDR_TMUX_BIN` and
`HERDR_ZELLIJ_BIN`. Outside herdr the brain degrades on purpose:

| Capability | herdr | tmux | zellij |
|---|---|---|---|
| Pane list, styled mirror | yes | yes | yes |
| Scrollback | yes | yes | no |
| Keys, typed replies, tabs | yes | yes (no completion wait) | no |
| Agent status, sessions, start agents | yes | no (panes are shells) | no |

Each adapter publishes only capabilities it has evidence for, and anything
it cannot do returns an explicit refusal, never a silent failure. An unknown
`HERDR_BRAIN_MUX` value fails at startup.

## Audit log

Every write the brain accepts can type into a real terminal or resolve a
frozen gate, so each one leaves **one JSONL line** in
`<HERDR_BRAIN_STATE_DIR>/audit.log` (default
`~/.local/state/herdr-brain/audit.log`). The file is created `0600` inside
the `0700` state dir — it may echo reply text — and a line looks like:

```json
{"ts":"2026-10-28T09:16:58+00:00","action":"pane.reply","pane_id":"w1:p2","device":"phone","detail":{"outcome":"delivered","text":"deploy the fix"}}
```

- **What is audited**: `pane.reply`, `pane.keys`,
  `pane.permission.reply`, `approval.approve|reject|resolve|patch` (with
  `gate_id`, `tool` and the revision the decision applied to; a voice
  approval via spoken proof carries `spoken: true`), the ntfy
  `approval.action` plus its `approval.replay` outcome (approve and its
  execution are decoupled in time), `pair`, `device.revoke`, the push
  writes (`push.subscribe`, `push.unsubscribe`, `push.test` — the
  endpoint is metadata; the delivery keys never leave the store), the
  operator message send (`msg.send`, with a masked preview), and one
  `ask` line per turn with `chars` (the utterance **length**, never the
  transcript), `stt.transcribe` with `bytes` and `chars` (sizes, never the
  audio or the text) and `session.reset` with its `session_id`. The `device` field is the paired-device label from the
  access gate and is omitted on channels that carry no identity (ntfy).
  Reads, `/tts` (the PWA's local echo), the speech transport and SSE
  announcements produce no lines.
- **Content modes** (`HERDR_BRAIN_AUDIT_CONTENT`): `preview` (default)
  keeps a bounded, single-line 120-char preview of content fields;
  `none` redacts every content string inside `detail` to the constant
  `⟨redacted⟩` — never a length — while an allowlist of action metadata
  (outcomes, key names, revisions, gate ids, decisions, replies,
  request ids, utterance lengths) survives. The default direction is
  the feature: a detail field added later redacts until it is
  deliberately allowlisted. Choose `none` if replies may contain
  secrets typed by the operator; the trace still answers who-what-when.
- **Rotation**: the live file is capped at 5 MB (fixed, no knob) with
  exactly one rotated generation — at the cap `audit.log` becomes
  `audit.log.1`, replacing any previous one. A failed rotation still
  appends: an oversized trail beats a missing line.
- **Failure isolation**: the audit write is fire-and-forget — a full
  disk or an unwritable path logs a warning and never changes the
  status or body of the action it records.

## Crew federation (S7): one lead, peers over pinned mTLS

A brain starts **solo** — no crew, no listeners, no bytes of overhead.
Federation is operator-driven and manual:

```bash
# on the lead
bin/herdr-brain crew init                      # mints + prints the secret ONCE
bin/herdr-brain crew join-token               # one use, 10 minutes
# save the secret for the daemon (0600) or export HERDR_BRAIN_CREW_SECRET
echo 'the-secret' > ~/.local/state/herdr-brain/crew-secret && chmod 600 $_

# on each peer (secret via stdin '-' or '@file', never argv)
bin/herdr-brain crew join --name <peer> --lead-name <lead> \
  --lead-url https://<lead>:8747 --lead-cert @lead.pem \
  --url https://<peer>:8747 --cert @own.pem --secret - --token <token>

bin/herdr-brain crew list | remove | promote | rotate-secret
```

The roster lives at `<state>/crew.json` (0600, atomic writes); a corrupt
roster fails CLOSED everywhere — the crew routes answer the uniform 401
and the CLI refuses — never a silent reset to solo. Promotion is manual
(`crew promote`), by design.

**What the daemon runs when the roster declares a crew** (role lead or
peer):

- A second TLS listener on `HERDR_BRAIN_CREW_PORT` (default **8747**)
  serving `/crew/v1/*` — this host's panes, gates and writes over the
  pinned link (`CrewService`, two factors: pinned client cert + crew
  secret; enrolment by join token). A peer requires the enrolled
  certificate in the handshake; the lead keeps the enrolment window
  open and every other route still fails closed in the app layer. Solo
  starts none of this.
- **Lead-side routing**: `GET /herd` merges the peers (remote panes
  carry `host`, unreachable peers are listed explicitly); pane ops on
  `<host>:<pane>` ids (`/view`, `/history`, `/pane/{id}/mirror`,
  `/pane/reply|keys|dialog/answer`) proxy through `CrewClient` with the
  host prefix stripped on the wire. A host-shaped prefix naming no
  member is a 422 — never a local fallback that would strip it — unless
  the full id names a real local pane (local ids can look host-shaped:
  `w1:p9`).
- **Gates stay with the owner**: a remote gate surfaced by
  `GET /approval/current` carries its `host`; approving/rejecting it
  (PWA buttons, ntfy actions) forwards the decision to the owner, whose
  answer travels back verbatim. The lead never resolves a remote gate
  locally.
- **Event relay, peer→lead** (PN-11b): on a peer, the watcher offers
  every announced transition (done / blocked / error — the ones the
  local SSE already announces) to the lead over the pinned link
  (`POST /crew/v1/events/relay`, same two factors + protocol version
  header as every crew route). The lead surfaces the event on its own
  SSE stream and push with an additive `host` field naming the
  enrolled peer — local events carry no `host`, so their payloads are
  unchanged byte for byte. The event id is stable, so a retry never
  duplicates on the lead; peer text is masked before it is published,
  pushed or audited; the lead never forwards a relayed event again.
  The peer side can never harm its own watcher: the relay runs on a
  dedicated sender thread with a short per-attempt timeout, bounded
  backoff (3 attempts, then dropped with one warning), a bounded
  drop-oldest queue, and a lead that predates the route (404) is an
  honest permanent drop — a hanging lead costs the relay thread, never
  the watcher's poll. A host promoted to lead mid-run stops relaying
  without a restart; solo hosts never grow the seam at all.

Name discipline: member names are routing prefixes — never name a peer
after a local window prefix (`w1`, `w2`…).

### Secret rotation and the grace window (explicit)

`crew rotate-secret` replaces the crew secret and keeps the PREVIOUS
one valid for a bounded grace window so the operator can walk the new
secret across every member without splitting the crew. The window
length is the named constant `ROTATE_GRACE_S` (600 s) in
`crew/roster.py`; the deadline is stored in the roster
(`previous_secret_deadline`). Behaviour is pinned by tests: inside the
window the previous secret is accepted, after it, refused — nothing
guesses a new semantic. `grace_window_deadline()` answers whether a
window is open right now and until when (epoch seconds); the `crew` row
of `herdr-brain doctor` surfaces it — whether a grace window is open
and until when (a solo host's row stays byte-identical).

## PWA: offline shell, updates, language and settings

In the agent's **History** tab, search the turns already loaded. The count
tracks the selected match, and the arrow buttons (or Enter and Shift+Enter)
wrap through matches. Search reveals loaded turns as needed without fetching
more; scroll to the top or use **Load more** to read older pages.

History turns that match the agent window's rendered snapshot mount as the
same read-only typed cards the glance renders (same server-sanitized route;
a run of consecutive same-role messages matches the glance's coalesced
turn). Anything the route does not recognize keeps the plain-text view, and
a search match temporarily reveals the raw fragment with its marks — cards
interact with nothing: tapping one never sends anything.

In the **Terminal** tab, **↑ scrollback** pulls the pane's ~120 masked
scrollback lines (`GET /screen`) above the live mirror — what scrolled past
is readable even when the mirror itself is blank (alt-screen TUI agents).
The fetch runs only on the button, the live mirror keeps painting, and the
tail stays across tab switches until another pane is selected.

State polls run every 5 seconds in normal use or while the event stream is
unavailable. When the stream is healthy, recent input in the visible agent
view uses a 1.5-second poll for up to 10 seconds, and background tabs use a
10-second safety net. The PWA refreshes state once when the stream reconnects.

- **Offline shell** — the service worker precaches the shell versioned by
  the build stamp (`brain-shell-<build>`) and deletes older brain caches on
  activate. Navigations go to the network first and fall back to the cached
  shell (a «Sin conexión» banner shows while offline). API responses are
  never cached.
- **Updates** — the PWA polls `GET /build` (`{"build": "<stamp>"}`, the
  same stamp as every `?v=` asset ref and the footer) and shows «Nueva
  versión disponible — Recargar» once per build; open tabs agree on one
  reload through `BroadcastChannel`. The stamp is resolved when the server
  starts, so restart the service after a deploy.
- **Language** — Ajustes → Idioma switches `es`/`en` without reloading,
  persists per device and publishes `POST /call/context {"locale"}` so the
  spoken announcements and gate closers follow it (Spanish is the default).
- **Settings** — theme (auto, light, dark), text size, Zen mode and haptics
  (shown only where the browser supports vibration), all per device. Zen
  hides the header; leave it with the floating **✕ Salir Zen** button or
  with Escape (Escape closes an open sheet first).
- **Operator dock** — quick replies, commands, key presets and launchers
  from the operator TOML files (see Operator surfaces); hidden when the
  config route is absent.

## Phone access over Tailscale (PWA)

The brain listens on `127.0.0.1:8741`. To reach it from the phone over your
tailnet (this is documentation, not something the repo runs):

> **IMPORTANT — never use port 443.** The root HTTPS port of this node may
> be owned by another service (an existing Herdr web plugin already serving
> there). Serving the brain on the same port stomps that service for every
> device on the tailnet. The brain gets its own port:

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8741
```

### Cutover tooling (S8)

The live cutover (taking 443, retiring the other service) is the
operator's; the CLI prints — never runs — the exact commands:

```bash
bin/herdr-brain serve                 # prints: tailscale serve --bg --https=8443 http://127.0.0.1:8741
                                      # + records the published mapping in $STATE_DIR/front-door.json
                                      #   (0600: target, ports, URL, timestamp, the exact command — no secrets)
bin/herdr-brain serve --root          # the post-cutover root: tailscale serve --bg http://127.0.0.1:8741
bin/herdr-brain serve --root --serve-status <(tailscale serve status --json)
                                      # + warns when another service owns 443 (read from the RECORDED json)
bin/herdr-brain unserve [--serve-status FILE|-]
                                      # prints the matching off command; with the recorded status it compares
                                      # the live mapping with the front-door record and refuses to retire a
                                      # mapping the brain did not publish (non-zero exit naming the foreign target)
bin/herdr-brain qr                    # prints the PWA's public URL + a scannable QR of it (HERDR_BRAIN_REMOTE_URL / config.env)
bin/herdr-brain logs [-n 50] [-f]     # tail $STATE_DIR/server.log
bin/herdr-brain audit tail [--action X] [--device Y] [-n N]
                                      # tail the audit trail: last N lines (default 20),
                                      # masked on read, filtered by exact action and device
```

`audit tail` reads `audit.log` in place — no permission change, no
copy — and masks every line on the way out, so lines written before the
trail learned to mask never leak on display. With `--action`/`--device`
the limit counts matching entries, not raw lines.

`qr` prints the URL and, under it, a QR code of exactly that URL —
encoded by the standard library alone (`ops_qr.py`, no extra
dependency) and drawn with half-height block characters, forced black
on white in a terminal so a dark theme cannot invert it. Point the
phone's camera at it; the QR carries the URL and nothing else.

Deep links: `GET /pane/{pane_id}` answers **302 → `/?pane_id=<id>`**,
so an already-configured external «Open Web» button
(`${URL}/pane/${pane_id}`) opens the brain's PWA with that pane
preselected.

`python tools/rehearse_rollback.py` rehearses the cutover and its
rollback in a throwaway sandbox (coexistence → brain on 443 → reference
back on 443, brain on 8443), with the real `serve`/`unserve`, brain
server and `herdr-tts --web-url`, and prints one `PASS|FAIL` line per
step (`--keep` leaves the sandbox). It needs the brain's venv and Linux.
Tailscale, herdr, curl and the reference panel are fakes, so it does
**not** prove how the real tailscale behaves, that the real reference
panel comes back, or that a real phone opens the link.

`herdr-brain doctor` now runs a second, brain-side stage after the
onboarding probes: port conflicts (8741 / the crew port 8747), the
root-443 ownership hint from a recorded `tailscale serve status --json`
(`--serve-status FILE|-`), the two cutover URL rows (`approval-url` —
whether the ntfy approval URL configured in the tts-plugin answers;
`web-url` — whether the plugin's `WEB_URL` host is the brain's remote
host as `qr` resolves it; both read `~/.config/herdr-tts/config.env`
read-only and are not failures when nothing is configured), VAPID keys
present, push subscription store health, crew roster health and
operator config health. With `--json` the ops stage's text goes to
stderr so the onboarding JSON stays parseable.

macOS: `deploy/herdr-brain.plist.template` + `deploy/install-launchd.sh`
render a launchd agent (`~/Library/LaunchAgents/dev.herdr.brain.plist`,
KeepAlive + RunAtLoad) mirroring the systemd user unit. launchd has no
`EnvironmentFile` key, so the rendered plist sources the operator's
env file through a `/bin/sh` wrapper in `ProgramArguments`: only the
env file's PATH is baked in (`HERDR_BRAIN_ENV_FILE`), its values — the
model key among them — never reach the plist. The installer keeps the
env file at mode 600 and writes the plist at 0644. The repo never runs
launchctl — the installer prints the bootstrap commands for you. It
warns when the env file has no `GLM_API_KEY` (by name, never the value)
and refuses, before writing anything, a path or port that the plist
cannot carry (`&`, `|`, `<`, `>`, `\`, control characters, or whitespace
and shell metacharacters in the checkout path).

Checks that need a real phone, two machines or a Mac are in
[docs/external-validation.md](docs/external-validation.md).

Open on the phone (note the port):

```text
https://<machine-name>.<tailnet-name>.ts.net:8443/
```

Install to home screen (Android, Chrome):

1. Open the URL above and allow the microphone permission when prompted.
2. Chrome menu (⋮) → **Add to Home screen** / **Install app**.
3. Launch from the home screen — it runs standalone (no browser chrome).
4. Tap **● Call**, speak; the interim transcript shows live, then the answer
   appears as text and the spoken mp3 plays in the earbuds. **■ Stop audio**
   kills playback anytime.

The header polls `/herd` and `/view` every 5s: a scrollable chip strip shows
every agent in the herd (status-colored, tap to select — persisted across
reloads), and the **agent view panel** shows the selected agent's pending
banner (amber = question, red = error, blue = permission), its last
transcript turns and a dimmed screen tail. Questions spoken or typed after
selecting a chip target that agent. Tapping the panel opens a full-screen
sheet with two tabs — **Conversación** (last 20 turns, full text) and
**Pantalla** (~120 scrollback lines) — with a manual refresh button.

### The call is continuous

One tap starts the call; it stays open. The state machine moves between
listening, recording, transcription, thinking and speaking; a pause button
stops the mic without ending the call. During server-engine playback, voice
barge-in is enabled only when the capture track reports echo cancellation;
otherwise the call remains half-duplex. Persistent recognition failure falls
back to keyboard input with a notice.

Voice turns are **self-endpointed**: the call's silence window grows from
3.2 to 4.5 seconds for longer utterances. The server engine transcribes
45-second recorder segments in order and sends one combined turn after the
user finishes; a failed or unrecognized segment prevents sending an
incomplete turn. After a phrase ends, speech that resumes within a
1.5-second continuation window joins the same turn. The live engine
("Dictado: En vivo") extends that idea across the whole pre-answer gap:
its streaming capture stays armed while the turn's transcript is computed
and its `/ask` is in flight, so speech resuming after the close but before
the answer starts rejoins the same turn — the in-flight ask is cancelled
and the whole utterance re-dispatches as one turn (speech during playback
is barge-in, milestone 2). It also asks the brain for speech/silence
framing. The default hub backend uses the client energy fallback without local weights; builtin can use Silero, whose framing can
only defer a silence close, falls back to the energy windows when
unavailable, and the diagnostics overlay reports which VAD is active — the
semantic end-of-turn detector is not installed yet. The engine (Settings →
"Call transcription") stays selectable; on Android the Browser engine
starts Web Speech only when speech begins, so its beep marks a turn instead
of looping while idle. A continuously active turn is capped at 10 minutes with a
visible notice. The standalone endpointing helpers retain their legacy
defaults. See [hands-free details](docs/HANDS-FREE.md) for acoustic and
segment-boundary limitations. Answers are spoken in full — the renderer's
char guard is 4000 chars and digest shortening (`--tldr`) is never applied
to chat answers.

Inside a call you can manage the session by voice: "cámbiate al panel de
pagos" retargets the call through `switch_session` (fail-closed pane ids,
spoken confirmation, other devices follow via the shared call context),
and an approved voice-created panel becomes the call's target. Every call
is recorded (start, end, duration, turns) and browsable in the drawer's
**Llamadas** section, while the LLM's memory stays the single global ring.

Every async surface has Spanish loading/empty/error states, and the agent
sheet shows a diagnostics line (**Última consulta / Último error**) to make
reporting issues easy.

### Build versioning and cache discipline

`GET /` is served with `Cache-Control: no-cache` and every asset reference
carries a build stamp: `/app.js?v=<git short hash>`. The PWA footer shows
the same hash (`v<hash>`) so the phone's loaded build is always verifiable
at a glance. JS/manifest/icon routes also send `no-cache`; the service
worker is a pure pass-through (it never caches anything). Net effect: the
phone always revalidates against the server and runs the deployed build.
`If-None-Match` revalidation still yields 304s (files carry ETags), which
only skips the body download — freshness is enforced on every load. The
hash is resolved once at server startup: restart the server after pulling
a new build.

### Voice diagnostics overlay

Long-press the state pill (~0.6 s) to open **Diagnóstico de voz**: call
state, listening-since, interim char count and the last raw interim text,
endpointing internals (silence/cap remaining), recognition error count +
last error, `/ask` dispatch count + last dispatch text, and the build hash.
It refreshes every 0.5 s while open — include a screenshot when reporting
that "no te oigo". The pill also self-reports: **5 s listening with zero
captured characters** shows "No te oigo — comprueba el micro", and a
blocked microphone raises a red banner (not a silent fallback). `/ask`
itself has a 30 s timeout so a hung request returns the call to listening
instead of wedging it.

Browsers without the Web Speech API (e.g. Firefox) automatically show a text
input with the same ask flow, which also makes desktop testing trivial.

Tool calls the LLM makes during `/ask` are audit-logged to the
`herdr_brain.tool_calls` logger with name + truncated arguments (never full
payloads).

## Tools exposed to the LLM (selected pane by default)

| Tool | Reads/Writes | Purpose |
|---|---|---|
| `get_status` | read | agent kind, status, pane id, session id, cwd, title |
| `list_open_sessions` | read | discover open agent panes and their metadata |
| `read_transcript(n_turns, pane_id?)` | read | recent user/assistant turns from the selected pane or another currently open pane |
| `switch_session(pane_id)` | read (routing) | point the CALL at another open pane by voice; fail-closed ids, no effect on approval gates |
| `read_screen(n_lines)` | read | visible terminal text (fallback) |
| `send_to_session(text, timeout_ms?)` | **write** | forward new work, wait for completion |
| `stop_agent` | **write, gated** | interrupt the selected session's running turn; proposes the approval gate, executes on confirmation |
| `switch_model(model, pane_id?)` | **write, gated** | switch a pane's model through its own `/model` picker (claude, grok, omp); sends the harness's command, picks the option by name walking arrows + Enter (never a digit), proposes the approval gate and executes on confirmation; ambiguous or unknown names refuse with nothing pressed |

Every endpoint and tool is **target-aware**: pass `pane_id` (/view query
param, /ask body field) to operate on any agent in the herd; the default is
the focused pane. The live context block marks the selection explicitly
(`Selected agent: … — focused: yes/no`), and a stale pane_id falls back to
the focused one. Conversation memory stays keyed by the client session id —
selection is per-request. For `read_transcript`, a named pane must resolve
uniquely in the current open-pane list; a stale or unknown ID is refused.
Reading another pane does not change the target of subsequent actions.

The system prompt carries the full harness: the assistant identity, concrete
capabilities, honesty rules (never invent transcript or screen content; a
failed read becomes one plain sentence plus a retry hint), routing policy
(state/history/summary questions are answered from `read_transcript` or
`read_screen`; new work is forwarded with `send_to_session` and then
reported), and the voice-first style cap of three short, speakable
sentences. Tool descriptions encode the economics: `read_transcript` is
cheap and local (use first), `send_to_session` is slow and waits for real
completion, `get_status` is rarely needed because live context is already
injected every turn.

## Transcripts

Harness routing lives in a registry (`transcript_readers/registry.py`):
the agent's own name (or a declared alias — `omp → pi`, `oa →
opencode`, `agy → antigravity`) resolves to one connector; a
session-id shape sniff is the fallback. An agent with no connector is
an ordinary "no session", never an error. Every connector is read-only
and reads whole turns:

- **OpenCode** (`ses_*` ids, agent `opencode`): SQLite at
  `~/.local/share/opencode/opencode.db`, `message`/`part` JSON filtering.
- **Claude Code** (UUID-like ids, agent `claude`): reverse tail scan
  (8 MB cap) of `~/.claude/projects/<munged>/<uuid>.jsonl`.
- **Antigravity** (agent `antigravity`): step JSONL under
  `~/.gemini/antigravity-cli`.
- **Codex** (agent `codex`): rollout JSONL under `~/.codex/sessions`
  (`response_item` rows only — the log double-books every turn).
- **Grok Build** (agent `grok`): `chat_history.jsonl` session folders
  under `~/.grok/sessions` (only real `<user_query>` prompts render).
- **pi / Oh My Pi** (agents `pi`, `omp`): session JSONL under
  `~/.pi/agent/sessions` and `~/.omp/agent/sessions` (first root that
  holds the session wins).
- **Hermes** (agent `hermes`): per-profile SQLite `state.db` under
  `~/.hermes` (root db first, then every `profiles/*/state.db`).
- **Cursor CLI** (agent `cursor`): agent transcripts under
  `~/.cursor/projects/<project>/agent-transcripts/<sid>/<sid>.jsonl`
  (`CURSOR_ROOT` overrides; the row shape is pinned by the synthesized
  fixture pending a live capture — absent root degrades to screen).
- **Kiro V3** (agent `kiro`): `messages.jsonl` under
  `~/.kiro/sessions/<bucket>/<sess_id>/` (`KIRO_ROOT` overrides);
  `user` and `assistant` Say/Summary rows render, synthetic steering
  hand-offs and tool rows do not.
- **Muse** (agent `muse`): `session.jsonl` under
  `~/.local/share/muse/sessions/YYYY/MM/DD/<uuid>/` (`MUSE_ROOT`
  overrides); accepted user intents and committed assistant messages
  render, command and stream rows do not.
- **OpenCode 2** (agent `opencode2`): the `session_v2` store in
  `opencode.db` (`session_message` rows, role in `type`, text inline in
  `data`; `OPENCODE2_DB` overrides).

Anything else: connector returns nothing → screen fallback.

## Tests and smoke

**Isolation rule (PN-23):** before ANY test command, point `HOME`, `TMPDIR`,
`HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME` at a short
`mktemp -d` directory OUTSIDE the workspace (for example `/tmp/pn23`), e.g.:

```bash
export T=$(mktemp -d /tmp/pn23-XXXXXX)
export HOME="$T/home" TMPDIR="$T" HERDR_BRAIN_STATE_DIR="$T/state"
export XDG_CONFIG_HOME="$T/xdg-config" XDG_STATE_HOME="$T/xdg-state"
```

Why: some tests run the server entrypoint for real, and without this
isolation `server.main()` writes its `daemon.pid` into
`~/.local/state/herdr-brain/`, overwriting the live service pidfile with
the pytest PID and producing false `FAIL daemon` reports. Keep the temp
path short: a long `TMPDIR` breaks the hook-permission socket tests
(`AF_UNIX` path limit).

Cleanup belongs to the same command that created the sandbox: `export`
does not survive to the next agent tool call, so a later `rm -rf "$HOME"`
resolves to the real home (on 2026-12-14 that erased `/home/bruno` until
the tool timeout killed it). Remove it with `rm -rf "${T:?}"` in that same
invocation, or with a `trap` inside a script; never `rm -rf` `$HOME` or `~`.

```bash
.venv/bin/python -m pytest -q        # unit tests; ALL herdr/herdr-tts subprocess mocked
scripts/smoke_readonly.sh           # live READ-ONLY checks only, never sends prompts
```

`smoke_readonly.sh` exercises: `herdr agent list` parsing, active pane
detection, a transcript read for the focused session, and `/health` on a
locally started server.

### CI: the brain job runs a real tmux (PN-37)

The `Herdr Brain` CI job installs a pinned precompiled tmux before the
Python tests. The `ubuntu-latest` runner ships tmux 3.6a, on which the
live mux probes (`tests/test_mux_tmux_live.py`) all SKIP honestly — the
PN-04 write guard refuses servers older than the 3.7 minimum. The job
instead downloads the static linux-x86_64 build from the tmux project's
own build repository (`tmux/tmux-builds` release `v3.8a`) behind a pinned
sha256 checksum, and a following step asserts the binary on PATH is
>= 3.7: a failed download, checksum mismatch or old binary fails the job
with an explicit error instead of letting the probes skip quietly. If
GitHub ever ships a runner tmux >= 3.7, the probes reactivate on their
own and the install step stays harmless.

## Verified herdr CLI flags (from `--help`)

```text
herdr agent list
herdr agent read <TARGET> [--source visible|recent|recent-unwrapped|detection]
                   [--lines N] [--format text|ansi] [--ansi]
herdr agent prompt <TARGET> <TEXT> [--wait]
                    [--until idle|working|blocked|done|unknown] [--timeout MS]
```

`agent prompt` rejects submissions when the agent is blocked
(`agent_blocked`), requires an observed working/blocked state within 5 s of
`--wait` (else `agent_prompt_stalled`), and returns `timeout` when the caller
timeout expires first.

## Known limitations (fase 1)

- Active pane only; multi-pane targeting arrives with the PWA phase.
- TTS defaults follow the engine (voice `elvira`); provider flags can be
  injected via `HERDR_BRAIN_TTS_ARGS`.
