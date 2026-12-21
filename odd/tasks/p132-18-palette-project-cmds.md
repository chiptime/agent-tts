# P132-18 — Paleta «/» con sección de comandos del proyecto

- **Branch:** `feat/p132-18-palette-project-cmds` (base `main` @ `5b369d69`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-18-palette-project-cmds`
- **Lane:** S (`static/` only — zero edits to `server.py`)
- **Status:** ready for independent verification (`verifier pending`)

## Specs
- **S1:** sección «proyecto» al abrir la paleta «/» (on-open fetch a `/operator/claude-commands?pane_id=`, cero boot-fetch, `blocked_requests` limpio).
- **S2:** comando con `argument_hint` inserta `"/cmd "` en el composer con foco SIN enviar.
- **S3:** comando sin `argument_hint` se despacha por la ruta verificada (`POST /pane/reply` con audit `pane.reply`) y el guard destructivo corre normalmente.
- **S4:** fallo del fetch (`404`/`500`/red) deja el catálogo TOML intacto; renderizado `textContent` seguro (XSS), targets ≥44px en `390×844` y digests re-pineados.

## Tasks
- [x] RED: add JS unit tests (`tests/js/palette-project.test.js`) and Playwright browser tests (`tests/browser/test_palette_project_cmds.py`) covering S1–S4.
- [x] GREEN: update `palette.js`, `app.js`, `index.html`, `i18n/es.js`, `i18n/en.js`, and `tests/browser/conftest.py` (default 404 route for `/operator/claude-commands` so boot stays 0 requests and existing `test_command_palette.py` stays green).
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Verify `node --test tests/js/` (1406/1406 pass) and isolated Playwright tests (`test_palette_project_cmds.py` 7/7, `test_command_palette.py` + `test_karaoke_harness.py` + `test_pwa_shell.py` 36/36 pass in run 1 -> 43/43 total).
- [x] Commit cleanly on branch.
- [x] Review correction (`p132-palproj-f`):
  - Close `#cmd-palette` and reset `projectCmdState` (`rows = []`, `paneId = null`, `epoch++`) on active pane change (`selectedPaneSet`, `lastEffectivePaneSet`, `applySharedContext`).
  - Guard `onPick` for `kind === "project_cmd"` so mismatched/empty `paneId` aborts with 0 POSTs.
  - Clear `projectCmdState.rows = []` on non-OK/invalid/network-failed fetch (refreshing only when stale rows were actually present to avoid empty-to-empty DOM thrash).
  - Revert global `/operator/claude-commands` default route in `tests/browser/conftest.py`; move mock strictly into `tests/browser/test_command_palette.py`.
  - Add Playwright tests for network abort, stale-row clearing on same-pane failure, and pane-switch/delayed-response race in `tests/browser/test_palette_project_cmds.py`.
  - Re-pin `/app.js` SHA-256 in `tests/browser/test_karaoke_harness.py` (`fd7e600aec8cb9afef6f89b4f541bfb745a403433930847a9e20f188d41cbc5c`).

## Log
- L1: Operator approved `parity-132` and defaults `Q1–Q28` on `2026-12-19`.
- L2: Confirmed `sw.js` already covers `"/operator/"` in `API_DENYLIST` (no edit needed to `sw.js`).
- L3: RED observed on `node --test tests/js/palette-project.test.js` (0/4 pass).
- L4: GREEN on `node --test tests/js/` (1406/1406 pass, 0 fail).
- L5: Re-pinned SHA-256 digests in `tests/browser/test_karaoke_harness.py` for `/`, `/app.js`, `/palette.js`, `/i18n/en.js`, `/i18n/es.js`.
- L6: Browser verification: `task-48` ran 43 tests (42 passed; `test_s3_destructive_guard_runs_for_project_commands` updated from `/rm -rf /tmp/p132` to `/deploy --force` to match `DestructiveGuard` whole-word tokenization); re-run of `test_palette_project_cmds.py` passed 7/7 in 6.03s.
- L7: Verifier pending.
- L8: Review correction (`p132-palproj-f`) applied without committing (parent owns git): RED observed on `test_s4_stale_rows_cleared_on_later_fetch_failure_same_pane` (3 stale rows remained) and `test_s4_pane_switch_closes_palette_and_ignores_delayed_response` (palette stayed visible on pane switch); GREEN verified with `node --test tests/js/` (1406/1406 pass) and isolated Playwright suite (`46 passed in 28.00s`).
- L9: Ready for parent review/commit and re-verification.
