# P132-17b — `GET /operator/claude-commands` route

- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-17b-claude-commands-route`
- **Branch:** `feat/p132-17b-claude-commands-route` (base `5901e23c`)
- **Lane:** B (`server.py` exclusive — zero `static/` edits)
- **Risk:** `security` (server-side pane resolution, never trust client `cwd`, device-gated read, zero path/secret leakage)

## Specs (quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-17b.md`)

- **S1:** `GET /operator/claude-commands?pane_id=` resuelve `cwd` y `harness` exclusivamente server-side desde el pane vivo (ignora cualquier `cwd` enviado por cliente), devuelve `{commands: [{name, description, argument_hint, scope}], pane_id, truncated}` con override proyecto sobre usuario y campos enmascarados.
- **S2:** `pane_id` desconocido, inválido, con caracteres de control o `>128` devuelve `404` `unknown_pane` sin eco ni lectura de disco; sin `pane_id` y sin pane enfocado (o sin `cwd`) devuelve `200` `commands: []` honesto.
- **S3:** symlinks escapando de `.claude/commands` jamás se listan ni se leen a través de la ruta HTTP; `ClaudeCommandCache` sirve hits dentro de 30 s sin re-caminar disco (thread-safe).
- **S4:** device-gate read idéntico a `/operator/config` y `/herd` (403 sin emparejar cuando enforced, 405 en POST/PUT/DELETE, nunca exempt).
- **S5:** ejecución off-event-loop (`await asyncio.to_thread`), RED → GREEN observado, tests focales (`test_claude_commands_routes.py`, `test_claude_commands.py`, `test_access.py`) y suite Unit/API aislada en verde bajo PN-23 `SANDBOX`.

## Tasks

- [x] Create ODD task file and read brief, `claude_commands.py`, `access.py`, `server.py`.
- [x] Write RED tests (`tests/test_claude_commands_routes.py`, `tests/test_access.py`).
- [x] Observe RED on focused tests (`8 failed` before route existed).
- [x] Implement `GET /operator/claude-commands` in `hosts/herdr/brain/src/herdr_brain/server.py`.
- [x] Verify GREEN on focused tests (`66 passed in 1.49s`).
- [x] Verify GREEN on full Unit/API suite under PN-23 `SANDBOX` (`7368 passed, 2 skipped, 1 warning in 261.95s`).
- [ ] Commit cleanly on `feat/p132-17b-claude-commands-route` (no push/merge/restart).

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all 28 defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Wave 11 kickoff for `P132-17b` on `feat/p132-17b-claude-commands-route` @ `5901e23c`.
- **L3 (2026-12-21):** RED observed on `tests/test_claude_commands_routes.py` (`8 failed in 1.22s`, route missing).
- **L4 (2026-12-21):** Implemented `GET /operator/claude-commands` in `server.py` with `ClaudeCommandCache(ttl_s=30.0)`, `threading.Lock`, `asyncio.to_thread`, strict server-side pane resolution via `tools.pane_info`/`tools.resolve_target(None)`, control/length/unknown-pane `404 unknown_pane` without echo or disk walk, and safe warning without `exc_info=True` or path/secret leakage.
- **L5 (2026-12-21):** GREEN focused (`tests/test_claude_commands_routes.py tests/test_claude_commands.py tests/test_access.py` → `66 passed in 1.49s`) and full Unit/API (`7368 passed, 2 skipped, 1 warning in 261.95s`). Independent verification: verifier pending.
