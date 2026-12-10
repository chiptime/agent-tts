# PC-06c — t4-live: live tmux/zellij probes and disposable harness sessions

Milestone PC-06c `t4-live` of `odd/roadmaps/parity-close/ROADMAP.md` (type:
research — run live probes, never fix). Base `main` @ `ff663a7`, branch
`research/pc-06c-t4-live`, worktree
`agent-tts-worktrees/pc-06c-t4-live`. Executed 2026-12-10, 15:29–18:20 CET,
under the operator's live-probe authorization ("autorizo PC-06c"). Settles
the eight `SKIPPED (owner)` live rows of
`odd/roadmaps/parity-close/research/PC-06b-t4-checks.md`. Binaries: tmux
3.8, zellij 0.45.1, opencode 1.19.5, codex-cli 0.175.0, Antigravity CLI
(agy) 1.5.28, pi (broken by a self-update, see R8).

## Verdict

All 8 boxes were settled with live evidence. **8 PASS** (two of them carry
one harness-scoped `UNCLEAR` each, both caused by the same environmental
breakage), **0 DEFECT**. The live mux modules ran green — 23/23 in 14.36s.
Stop and Steer were accredited live per harness: claude, codex and
opencode steer + stop verified with receipts and screen evidence; agy
stop verified and its steer honestly refused (422, by design — agy is not
in `STEER_HARNESSES`); pi could not run a turn (its npx install broke
itself mid-session with a 1.8.0→1.9.0 self-update — environmental, not a
brain defect). Model/context before the first request answered honest
defaults and SSE propagated every transition live, including the
interrupted turn. No product, test or `docs/paridad` file was touched:
this report is the milestone's only commit.

## Method

- Read + safety-audited `tests/test_mux_tmux_live.py` and
  `tests/test_mux_zellij_live.py` first: the tmux module creates ONLY its
  own server on a unique `-L` socket with `-f /dev/null` and scratch
  HOME/TMPDIR/TMUX_TMPDIR (teardown `kill-server` asserts the server is
  gone); the zellij module spawns ONLY its own uniquely named session on
  a private pty with every XDG dir (critically `XDG_RUNTIME_DIR`) pointed
  at pytest scratch, so the operator's runtime dir is never even visible
  to it (teardown `kill-session` + `delete-session --force` asserts an
  empty listing). Both satisfy the brief's isolation criterion; no
  default-socket or pre-existing session can be reached.
- One temporary brain from this worktree on port 8791, `HOME` in a
  scratch dir under `agent-tts-worktrees/pc06c-scratch.brain/` with
  read-only symlinks to the transcript trees (`~/.claude`, `~/.codex`,
  `~/.gemini`, `~/.pi`, `~/.local/share/opencode`,
  `~/.local/share/herdr-tts`), paired scratch device `pc06c-probe`
  (`pairing_cli pair` → `POST /pair`). The live brain at 127.0.0.1:8741
  was never called (its process, PID 1440, was verified untouched at
  cleanup). Engine model probes run read-only (`cache_probe.py` uses
  `mode=ro` for the opencode SQLite DB, plain reads elsewhere).
- Harness sessions: five new herdr tabs created in workspace `w11`,
  labelled `pc06c-claude` / `pc06c-codex` / `pc06c-opencode` /
  `pc06c-pi` / `pc06c-agy`, `--no-focus`, cwd = this worktree, one agent
  each via `herdr agent start`. Pre-existing tabs and agents were
  snapshotted before (`tabs/agents/workspaces-before.json`) and diffed
  after. No input was ever sent to, read-and-acted on, or closed outside
  the five panes I created.
- Stop/Steer went through the brain's own routes (`POST /pane/reply`
  with `steer:true`, `POST /pane/stop`) with the scratch bearer token,
  so the per-harness tables, state gates and receipts were exercised
  end to end. Working turns were produced with long generation tasks
  ("list 1..2000 in words") — see O3 for why `sleep` prompts are
  unreliable with claude.
- SSE: one `curl -N` subscriber on `GET /events` recorded the whole
  battery (`sse-all.log`, 12 data events, operator panes' events also
  visible on the shared hub).

## Results — one row per SKIPPED (owner) box

Verdicts: **PASS** = live probe executed with the ficha's expected
result. **UNCLEAR** = probe could not complete; reason given.

| # | Box (short) | Probe / command | Observed | Verdict |
|---|---|---|---|---|
| 1 | PC-06b L57 — T1·S1 Stop accredited per harness (isolated probes) | `pytest tests/test_mux_tmux_live.py tests/test_mux_zellij_live.py` (23 passed, 14.36s) + `POST /pane/stop` per harness | claude: `{"ok":true,"keys":["esc"]}` → composer cleared, turn gone. codex: `{"ok":true,"keys":["esc"]}` + screen `■ Conversation interrupted`. opencode: `{"ok":true,"keys":["esc","esc"]}` + screen `· interrupted` (list died at "five thousand twenty"). agy: `{"ok":true,"keys":["esc"]}` + the exact live-verified marker `⎿  Interrupted · What should Antigravity CLI do instead?`. A claude variant also demonstrated the fail-closed path: with background-shell bookkeeping pending, the esc really interrupted the 1–2000 list at "one hundred" (claude's own words on screen) yet the verdict was honest `unverified` ("el agente siguió en su turno tras la interrupción") — `stopped` is claimed only when the pane leaves its running state, exactly as pinned by `test_send_receipts.py`. | PASS (pi: see 30) |
| 3 | PC-06b L59 — T3·S3 live mux probes | both live modules run from this worktree | 23/23 passed (13 tmux + 10 zellij). tmux: exact text battery (incl. trailing `;`, shell metacharacters, accents, wide Unicode) arrives verbatim, byte-level hex proof, `send_text` types without Enter, focus counts only real clients, `create_tab` never moves the current window. zellij: probe via binary version, `action list-panes` verb, plugin panes filtered, `write-chars`+`write 10` lands verbatim, silent nonexistent pane → honest `unknown`, `send_keys` to a gone pane refuses. | PASS |
| 11 | ficha 07 L10 — reproduce live tmux+zellij | same run as row 3 | The two live files the ficha names ran green on today's binaries; the 27-11 mise-shim failures did not reproduce. | PASS |
| 14 | ficha 07 L22 — real zellij format (`pane_cwd`, `is_plugin`) | `test_mux_zellij_live.py::TestLiveListing` | Raw `action list-panes --all --json` carries plugin panes (`is_plugin` true, incl. a focusable wizard) and terminal panes; the adapter surfaces exactly the terminal ids (ids repeat across kinds — equality with terminal ids is the filter proof), no agent carries a plugin title, and every agent's `cwd` equals the session scratch dir: the real `pane_cwd` field lands on `AgentInfo.cwd` live. | PASS |
| 15 | ficha 07 L25 — F7 final review, live half | rows 3/11/14/16 + the F7-relevant live facts below | Live half complete: mux suites (334) were already green in PC-06b and the live modules now add 23/23. The three open decisions remain owner-side and are NOT closed by this milestone: (a) tmux <3.7 guard — still no code, this host runs 3.8; (b) `watch` — still the documented honest refusal; (c) formal F7 closure — the owner may now take it with this live evidence in hand. | PASS (live half; decisions stay owner-side) |
| 16 | ficha 07 L33 — zellij simulation vs real reproduction | `test_mux_zellij_live.py` | The three simulation-era claims are all contradicted live: (1) `cwd` is NOT empty (`a.cwd == scratch` for every agent); (2) plugin panes ARE visible raw AND filtered by the adapter; (3) error classification is correct — the silent nonexistent pane receipts `unknown` and `send_keys` to it refuses `gone` instead of claiming ok. | PASS |
| 29 | ficha 15 L13 — behaviour before the first request + SSE propagation | fresh claude pane `w11:p3Y`, `GET /view?pane_id=…` before any prompt; SSE subscriber on `/events`; then one trivial prompt | Before the first request the view is honestly empty: `model: null`, `context: null`, `transcript: null`, status idle with the session id already known. After the first request the model lands on the SECOND poll (background refresh, one-poll lag, `tools.py:370-383`): claude `claude-sonnet-5-5`, codex `gpt-6.1-terra`, opencode `glm-5.3-flash`, agy the human catalog name `Gemini 4 Neon (High)` (POST-09 path), pi `null` (not in `ENGINE_AGENTS`, the honest O2 limit). `context` stayed `null` everywhere — honest: it requires BOTH measured tokens AND a local catalog naming the window, and none did (opencode's models.dev catalog does not name this model). SSE propagated every transition live, e.g. `{"type":"transition","pane_id":"w11:p3Y","agent":"claude","status":"done","text":"claude pc-06c-t4-live terminó: OK"}` and, after the stop, `… terminó: [Request interrupted by user]`; the shared hub also broadcast an unrelated operator pane's event, and codex's death surfaced as `blocked` "Trust this folder" before its agent vanished. | PASS |
| 30 | ficha 16 L12 — Steer accredited live per harness | `POST /pane/reply {steer:true}` mid-turn per harness + receipts + screens | claude: receipt `effective` and the answer `● STEERED` arrived immediately while the turn was still working (a background shell was still running — mid-turn acceptance, not a boundary answer). codex: receipt `effective`, the list visibly cut at "fifty-eight" → `• STEERED`. opencode: receipt `sent — enviado; el agente sigue trabajando`, the message shown as `┃ … ┃ QUEUED` while generation continued, then consumed and answered `STEERED`. agy: honest refusal, HTTP 422 with the canonical `STEER_REFUSAL_DETAIL` ("Ese agente no admite inyectar mensajes en un turno en curso…"), zero bytes written (agy is deliberately not in `STEER_HARNESSES`). | PASS (claude/codex/opencode steer; agy honest refusal) · pi UNCLEAR (R8) |

Per-harness summary for rows 1/30: **Steer** — claude, codex, opencode
accredited; agy refused by design; pi UNCLEAR (environmental). **Stop** —
claude, codex, opencode, agy accredited with clean `stopped` verdicts;
pi UNCLEAR (environmental). The capability flags agreed with every probe:
`can_stop:true` for all five, `can_steer:true` for the four steer-table
harnesses and `can_steer:false` for agy (`/herd`, read live).

## R8 — why pi is UNCLEAR (environmental, not a brain defect)

pi 1.9.0 self-updated over a running 1.8.0 session mid-probe. Its own
banner warns "Features that load code on demand can fail until restart",
and every subsequent turn dies before reaching `working` with
`Cannot find module …/@earendil-works/pi-coding-agent/dist/bundle/chunks/google-generative-ai-KUP4WSYB.js`
(the npx cache holds a 1.8/1.9 mix; even a fresh `herdr agent start`
resumed the same session id and hit the same import chain). The steer
receipt (`effective`) was typed into that broken session and no `STEERED`
answer exists — no reliable running turn ever existed to steer or stop.
Repairing `~/.npm` is outside this milestone's zone, so per the lead's
instruction the probe is recorded UNCLEAR instead of retried. What WAS
verified live for pi: `can_stop`/`can_steer` true (table membership),
`model: null` honest (pi is not wired into `ENGINE_AGENTS` — PC-06b O2).

## Observations (for the lead)

- **O1 — one-poll model lag is by design.** `PaneModelResolver._entry`
  (`pane_model.py:366-383`) returns the known value and refreshes in a
  spawned thread; a fresh model always appears on the next poll. Not a
  defect; worth knowing when reading live `/view` output.
- **O2 — a scratch-HOME brain needs `HERDR_BRAIN_STT_PYTHON`.** The
  tts-plugin bootstrap created a stub `uv` venv at
  `~/.local/share/herdr-tts/venv` inside the scratch HOME;
  `resolve_engine_python` (`stt_engine.py:80-96`) then picks it
  (`is_file` → True) and `agent_tts.cli` is missing there, so model
  lookups silently answered `None` until the env override pointed at the
  real plugin venv. Live brain (real HOME) is unaffected; recorded as a
  gotcha for any future scratch-brain probe.
- **O3 — claude auto-backgrounds `sleep`.** "Run `sleep 45`" never keeps
  the turn `working` (claude backgrounds it and ends the turn), so
  mid-turn instruments must use long generation instead. The brain's
  state gate answered the honest `idle` refusal both times.
- **O4 — opencode `cache-report` returns `model: null` in the newest
  turn while `last-model` finds the model** (`glm-5.3-flash`). The
  context chain (used → limit needs the model) therefore stays honestly
  `null`. Engine-internal inconsistency worth a look someday; no user
  visible wrong value.
- **O5 — codex died once between probes** (`agent_not_found` after its
  first `working` state; SSE showed `blocked` "Trust this folder"). A
  restart in the same pane came up clean and completed the whole
  battery. Treated as session lifecycle, not a defect.

## Created and destroyed

Created (all in workspace `w11`, `--no-focus`, cwd = this worktree):

| Session | Tab | Pane | Agent | Fate |
|---|---|---|---|---|
| pc06c-claude | `w11:t3Y` | `w11:p3Y` | claude | closed via `herdr tab close` → `ok` |
| pc06c-codex | `w11:t3Z` | `w11:p3Z` | codex | closed → `ok` |
| pc06c-opencode | `w11:t30` | `w11:p30` | opencode | closed → `ok` |
| pc06c-pi | `w11:t41` | `w11:p41` | pi | closed → `ok` |
| pc06c-agy | `w11:t42` | `w11:p42` | agy | closed → `ok` |

- Temporary brain (port 8791, uv PIDs 2912298 → restarted 2994027,
  python child 2994035): killed by explicit PID. Proof: port 8791 free
  (`ss -tln` empty); `pgrep herdr_brain.server` shows only the live
  service (PID 1440, `/home/bruno/Code/personal/agent-tts/…`, verified
  running and untouched before and after).
- tmux servers: only the pytest module's own unique `-L` sockets ever
  existed, each destroyed by its teardown with an asserted-empty listing.
  Proof after the run: `tmux ls` → "No such file or directory" (no
  default server) and `pgrep -a tmux` → no processes at all.
- zellij sessions: only the pytest module's own uniquely named session in
  a private `XDG_RUNTIME_DIR`, killed and deleted by its teardown.
  Proof: `zellij ls` → "No active zellij sessions found." No `pc06c-*`
  or `t4-*` session remains anywhere.
- Pre-existing sessions: snapshotted before (`tabs-before.json`: 51
  tabs, 21 agents) and diffed after. All 5 of my tabs/panes are gone and
  none of my identifiers remain (`my pc06c tabs still open: NONE`).
  Three tabs disappeared during the window that I never touched —
  `w4:tA1`, `w4:tA2` (work-ledger / fleet-garantía workers) and
  `wJ:tDD` (cp-recipes worker) — they were other sessions' `working`
  fleet workers that finished on their own; my close commands named
  exactly `w11:t3Y t3Z t30 t41 t42`.

## Hygiene

- Scratch left for the lead (not deleted, per the brief):
  - `/home/bruno/Code/personal/agent-tts-worktrees/pc06c-scratch.brain/`
    — temp brain HOME (symlinked transcript trees, paired device
    registry, the stub venv from O2).
  - `/home/bruno/Code/personal/agent-tts-worktrees/pc06c-scratch.probes/`
    — before/after snapshots (`tabs/agents/workspaces-*.json`), bearer
    token of the SCRATCH brain only (never the live brain's),
    `sse-all.log`, per-harness steer/stop JSON responses, helper
    scripts (`waitstatus.sh`, `steerprobe.sh`, `start-brain.sh`).
  - `/home/bruno/Code/personal/agent-tts-worktrees/pc06c-scratch.home/`
    — early CLI-with-scratch-HOME smoke dir (empty).
- Worktree-local artifacts: `hosts/herdr/brain/.venv` + `uv.lock`
  (uv provisioning, git-ignored per PC-01 precedent).
- The live brain service, its port 8741, `~/.config` and `~/.dotfiles`
  were never written to; the only `~/.config`-adjacent reads were the
  transcript-tree symlinks (read-only) from the scratch HOME.
- Machine: probes ran at 1-min load ≈ 1–2; no suite was run in parallel.

## Count summary

**8 boxes: 8 PASS (rows 1 and 30 each carry one pi-scoped UNCLEAR,
environmental) · 0 DEFECT.** Mux live modules 23/23 green. Stop
accredited live on 4/5 harnesses, Steer on 3/5 with 1 honest design
refusal; pi blocked by its own broken self-update. Model/context
defaults honest pre-request, SSE propagation verified live including
the interrupted turn. Proposed fix units: none (no defect found). The
three F7 decisions (tmux <3.7 guard, `watch`, formal closure) remain
owner-side, now with complete live evidence.
