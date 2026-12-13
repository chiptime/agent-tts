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
| T1 | S1 | inline | pending | — |
| T2 | S2 | inline | pending | — |
| T3 | S3 | inline | pending | — |
| T4 | S4 | inline | pending | — |
| T5 | S5 | inline | pending | — |

## Log

- **L1 (2026-12-13, operator kickoff via lead, verbatim):** "[herdr-fleet parity-next -> pn-cutover] Kickoff de tu hito PN-16 (el original se perdio mientras arrancaba la sesion). Lee y ejecuta tu dossier de tarea en /home/bruno/.local/state/herdr-fleet/parity-next/dossiers/pn-cutover.md. Reporta al lead con: herdr-fleet report parity-next pn-cutover --token d93897031b034ea07faf3895 --kind done \"<rama + SHA + estado por S#>\" (o question / blocker)."
- Route declaration: all five tasks inline (small, understood units; no writer reason — no parallel units, context healthy). Risk: item 5 (delivery/installer) → one commit per spec, independent verifier pending (lead-owned).
- Design decisions (in-scope):
  - S1: launchd has no `EnvironmentFile` equivalent, so the plist carries the env file's PATH (`HERDR_BRAIN_ENV_FILE` in `EnvironmentVariables`) and `ProgramArguments` becomes `/bin/sh -c 'set -a; . "$HERDR_BRAIN_ENV_FILE"; exec @PYTHON@ -m herdr_brain.server'`. Secret values stay in the operator's 600 env file; the plist never holds them.
  - S2: new `front_door.py` owns the record (atomic 0600 write, non-secret fields only: version, target, target_port, port, root, url, ts, command). `_remote_url` gains an optional `probe_tailscale` kwarg (default True, unchanged behavior) so `serve` never triggers a tailscale lookup.
  - S3: `unserve` gains `--serve-status`; live-mapping lookup lives in `front_door.py` following the same Web/Handlers/Proxy shape `ops_cli._tailscale_serve_url` already parses (no second parser of the root-443 ownership question; `check_root_443` reused untouched).
  - S4: `run_all` grows optional `plugin_values` + `brain_remote_url` params; rows appear only when the caller passes `plugin_values` (existing direct `run_all` callers keep the exact legacy rows). `cmd_doctor` reads the tts-plugin `config.env` (path from `HERDR_TTS_CONFIG_FILE` or `~/.config/herdr-tts/config.env`, env vars take precedence, mirroring the plugin's own precedence) and passes `_remote_url(environ, serve_status)`. `approval-url` probes `{base}/health` (bounded GET, ~1 s); any HTTP answer counts as answering.
  - EXT-3: real-Mac validation is the operator's; not claimed here.
