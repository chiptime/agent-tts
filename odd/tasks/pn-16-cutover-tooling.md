# PN-16 — Cutover tooling (launchd válido, filas de corte en doctor, registro front-door, unserve con ownership)

Objective: make the cutover tooling honest and safe — a launchd template launchd actually honors, doctor rows for the two cutover URLs, a non-secret record of what `serve` published, and an `unserve` that refuses to retire a foreign mapping. Branch `fix/pn-16-cutover-tooling` (worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-16-cutover-tooling`). Delivery: work-unit commits on the branch only — no push, no merge, no service restart (C8). Verifier: **pending** (the lead dispatches it; no self-spawned verifier). Real-Mac run is the operator's validation EXT-3 — recorded, not claimed.

Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` (focused files first, then the full unit/API suite once, then `node --test tests/js/`). No browser suite (no `static/` change, C1).

## Specs

- **S1 — A valid launchd template.** The rendered plist contains only documented launchd keys. The brain process receives the variables of the operator's private env file, proven by a test that renders the template and starts the wrapper's command line against a fake env file holding a marker variable, then asserts the marker is visible to the started process. The plist itself contains no secret value, and the install script keeps the env file at mode 600 and sets the plist's permissions explicitly.
- **S2 — `serve` records what it published.** After printing the command, `serve` writes `<state_dir>/front-door.json` (mode 0600) with non-secret facts only: the target port, root or HTTPS port, the URL, a timestamp and the exact command it printed. A later `serve` replaces the record.
- **S3 — `unserve` only removes what is yours.** With `--serve-status` and a record present, `unserve` compares the live mapping with the record: a mapping that points at a different target makes it refuse with a non-zero exit, naming the foreign target; a matching mapping prints the off command as today. Without a record it keeps today's output and states plainly that ownership cannot be proven. Without `--serve-status` it behaves as today plus that same statement.
- **S4 — Cutover rows in the doctor.** Two read-only rows with bounded probes: `approval-url` reports whether the configured ntfy approval URL answers (ok or fail with the reason) and is not a failure when nothing is configured; `web-url` is ok only when the configured `WEB_URL` host equals the brain's remote host as `qr` resolves it, and otherwise fails naming both hosts; it is not a failure when nothing is configured.
- **S5 — No regression.** Without the new conditions the doctor rows and the `serve`, `unserve` and `qr` outputs are unchanged (tests). Help text and the README's CLI block describe the new behavior.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S1 | inline | done (RED→GREEN) | 956c525 |
| T2 | S2 | inline | done (RED→GREEN) | 6bed7a0 |
| T3 | S3 | inline | done + corrected (fail-closed shapes, lead-reported) | 85afd75, b210270 |
| T4 | S4 | inline | done (RED→GREEN) | e85c0ce |
| T5 | S5 | inline | done (RED for help/docs pins, then GREEN) | 1849029 |

## Verification (commands and observed results)

Runner: `hosts/herdr/brain`, always `python -m pytest`.

Post-correction battery (lead's S3 fail-closed fix `b210270`):
- Focused (`uv run --offline --no-sync --extra dev python -m pytest tests/test_cutover.py tests/test_doctor_ops.py tests/test_front_door.py -q -p no:cacheprovider`): **113 passed** (106 + 7 new: A/B/C fail-open shapes on `--root` and `--https`, plus the real wire shape with a readable target still verifying root; the four working S3 cases stay pinned).
- Unit/API once (`uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_zellij_live.py --ignore=tests/test_mux_tmux_live.py -q`): **5730 passed, 1 warning, 185.90 s**.
- JS once (`node --test tests/js/`): **959 pass, 0 fail**.

Pre-correction battery (at 544d1e8):
- Focused (`uv run --extra dev python -m pytest tests/test_cutover.py tests/test_doctor_ops.py tests/test_front_door.py tests/test_ops_qr.py -q`): **219 → 106 per stage, final combined 106 passed** (cutover 55, doctor_ops 40 incl. 16 new, front_door 11, ops_qr untouched green).
- Unit/API suite once (`uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q`): run 1 **5737 passed, 1 warning, 9 ERRORS at setup in `test_mux_zellij_live.py`** (live zellij session creation, unrelated to this diff); run 2 **5746 passed, 1 warning, 189.51 s — fully green** (the same 9 tests pass; transient session-setup contention, not reproducible). Baseline on main was 5466 — the suite grew from sibling merges; no failures.
- JS once (`node --test tests/js/`): **959 pass, 0 fail, ~3.1 s**.
- Browser: **not needed** (no `static/` change, C1 respected).
- CLI smoke (scratch `mktemp -d /tmp/opencode/pn16-smoke-…`, removed after): `serve` prints + writes `front-door.json` (0600, exact non-secret fields); `unserve --serve-status` with a foreign mapping → `exit=1` naming `http://127.0.0.1:8787`; matching mapping → `exit=0` "ownership verified"; without record → today's output + "ownership cannot be proven"; `doctor` shows `approval-url`/`web-url` reading the plugin config (fail rows name reason/both hosts).
- Verifier: **pending** — the lead dispatches it (no self-spawned verifier per the dossier).
- EXT-3: the real-Mac launchd run is the operator's validation session — **not claimed here**.

## Log

- **L1 (2026-12-13, operator kickoff via lead, verbatim):** "[herdr-fleet parity-next -> pn-cutover] Kickoff de tu hito PN-16 (el original se perdio mientras arrancaba la sesion). Lee y ejecuta tu dossier de tarea en /home/bruno/.local/state/herdr-fleet/parity-next/dossiers/pn-cutover.md. Reporta al lead con: herdr-fleet report parity-next pn-cutover --token d93897031b034ea07faf3895 --kind done \"<rama + SHA + estado por S#>\" (o question / blocker)."
- Route declaration: all five tasks inline (small, understood units; no writer reason — no parallel units, context healthy). Risk: item 5 (delivery/installer) → one commit per spec, independent verifier pending (lead-owned).
- Design decisions (in-scope):
  - S1: launchd has no `EnvironmentFile` equivalent, so the plist carries the env file's PATH (`HERDR_BRAIN_ENV_FILE` in `EnvironmentVariables`) and `ProgramArguments` becomes `/bin/sh -c 'set -a; . "$HERDR_BRAIN_ENV_FILE"; exec @PYTHON@ -m herdr_brain.server'`. Secret values stay in the operator's 600 env file; the plist never holds them.
  - S2: new `front_door.py` owns the record (atomic 0600 write, non-secret fields only: version, target, target_port, port, root, url, ts, command). `_remote_url` gains an optional `probe_tailscale` kwarg (default True, unchanged behavior) so `serve` never triggers a tailscale binary lookup; a RECORDED status text is still parsed (it runs nothing).
  - S3: `unserve` gains `--serve-status`; live-mapping lookup lives in `front_door.py` following the same Web/Handlers/Proxy shape `ops_cli._tailscale_serve_url` already parses (no second parser of the root-443 ownership question; `check_root_443` reused untouched). Refusal prints no off command. Nothing-live-on-port → today's command + already-off note.
  - S4: `run_all` grows optional `plugin_values` + `brain_url` params; rows appear only when the caller passes `plugin_values` (existing direct `run_all` callers keep the exact legacy rows — pinned by test). `cmd_doctor` reads the tts-plugin `config.env` (path from `HERDR_TTS_CONFIG_FILE` or `~/.config/herdr-tts/config.env`, env vars take precedence, mirroring the plugin's own precedence) and passes `_remote_url(environ, serve_status)`. `approval-url` probes `{base}/health` (bounded GET, 1 s); any HTTP answer counts as answering.
  - EXT-3: real-Mac validation is the operator's; not claimed here.
- 2026-12-13 — T1..T5 done, commits 956c525 / 6bed7a0 / 85afd75 / e85c0ce / 1849029; full verification battery observed (see above); worktree left clean except this document, committed at close.
- **2026-12-13 — S3 correction (lead-reported defect, one batch, verbatim rule applied):** with a front-door record present, three shapes failed OPEN — printed the off command with "already off?" and exit 0: (A) a port entry whose target is not in the parsed shape, (B) a port entry without a readable target (the real wire shape `{"TCP":{"443":{"HTTPS":true}},"Web":{"<host>.ts.net:443":{"HTTPS":true}}}`), (C) a status that is not JSON. Fix `b210270`: unparseable status refuses exit 1 with the re-run hint (check_root_443's discipline); an entry for the served port with an unreadable target refuses exit 1 saying a mapping exists, ownership cannot be proven, and the operator must run tailscale themselves if they really mean it — the off command is never printed; the "already off?" note now requires a parsed status with NO entry naming the port at all. `front_door.port_entry_exists` walks keys generically (bare port and `<host>:port`, the doctor-443 walk style for every port); only target extraction stays shape-specific. RED observed for all six new shapes (root + https) before the fix; the four working cases stay pinned. Post-correction battery: focused 113, unit/API 5730, JS 959 — all green.
- Gaps: none known in-scope. Out of scope (recorded in the brief): the onboarding-doctor-led output ordering and `--no-first-run doctor` quirk; real-Mac launchd validation (EXT-3).
