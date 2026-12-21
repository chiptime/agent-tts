# P132-32 — Sheet de acciones pane/tab en la PWA (`static/pane-actions.js`)

- **Branch:** `feat/p132-32-pane-actions-ui` (base `5901e23c`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-32-pane-actions-ui`
- **Lane:** S (`static/` only; `server.py` untouched pending Lane B release for `_VERSIONED_REFS`)
- **Date:** 2026-12-21

## Specs

- **S1:** sheet capabilitado (fila ausente si el mux no declara la capability — nunca disabled sin motivo).
- **S2:** close = arm + 2.º tap; cancelar/Escape/backdrop NO cierra nada (0 POSTs).
- **S3:** rename con input ≥44px; vacío no guarda en tab (0 POSTs); pane permite limpiar (`null`) o renombrar y refresca el listing.
- **S4:** cero fetch en boot (`blocked_requests` limpio); tras close, la fila desaparece del listing sin recargar.
- **S5:** targets ≥44px a `390×844` + sheet limpio en desktop `1280×800`, `textContent` seguro (XSS).
- **S6:** `sw.js` actualizado, `EXPECTED_DIGESTS` re-pineados y suites JS + Playwright focal en verde.

## Decisions Taken

- Keep `.conv-row` as `<div class="conv-row" data-pane="...">` containing `<button type="button" class="cr-select">` and `<button type="button" class="cr-actions-btn">⋯</button>` so existing Playwright selectors (`.conv-row[data-pane="..."]`, `.conv-row[aria-current="true"]`, `.conv-row .cr-sub`) stay compatible while avoiding invalid nested `<button>` elements.
- Space rows in `#conv-spaces` only show a `⋯` tab-actions button when `space.tab_id` is present on `/session/roots`, keeping the existing 14-space phone layout (`spacesHeight <= 110`, `rows == 1`) unchanged.
- `server.py` is intentionally NOT edited in this commit (Lane B occupied by `P132-17b`). Required seam: `('src="/pane-actions.js"', 'src="/pane-actions.js?v={v}"')` in `_VERSIONED_REFS`.

## Tasks

- [x] Read brief, `_COMMON.md`, and P132-31 API contract.
- [x] Write RED tests (`tests/js/pane-actions.test.js`, `tests/browser/test_pane_actions_ui.py`).
- [x] Implement `static/pane-actions.js`, `static/i18n/{es,en}.js`, `static/index.html`, `static/herd-sheet.js`, `static/app.js`, `static/sw.js`.
- [x] Update `tests/browser/pwa_static.py` and re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Run `node --test tests/js/` and isolated Playwright suites.
- [x] Commit cleanly on `feat/p132-32-pane-actions-ui` and report.

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` roadmap and Q1–Q28 defaults.
- **L2 (2026-12-21):** Worktree inspected at `5901e23c`; P132-31 routes verified (`POST /tab/{id}/{close,rename}`, `POST /pane/{id}/{close,rename}`).
- **L3 (2026-12-21):** RED observed on `tests/js/pane-actions.test.js` (0/7 passing before implementation).
- **L4 (2026-12-21):** Implemented `pane-actions.js` and wired `index.html`, `herd-sheet.js`, `app.js`, `i18n/{es,en}.js`, `sw.js`, `pwa_static.py`, `test_karaoke_harness.py`. Fixed whitespace-only validation ordering (`"empty"` before `"invalid_chars"`) and omitted empty `tab_id` from `spacesSwitchModel().section` rows to preserve existing `spaces-switch.test.js` contract.
- **L5 (2026-12-21):** Isolated Playwright run: `test_pane_actions_ui.py` 8/8 passed (`11.90s`); `test_karaoke_harness.py`, `test_pwa_shell.py`, `test_conv_sheet_spaces_layout.py` 39/39 passed in prior combined run (`task-86`, zero changes to production files since). Verifier pending.
- **L6 (2026-12-21):** Lane B (`server.py`) released for the single `_VERSIONED_REFS` entry. Observed RED on `test_index_stamps_every_local_ref_from_source` (`['src="/pane-actions.js"']`), added `('src="/pane-actions.js"', 'src="/pane-actions.js?v={v}"'),`, then verified GREEN:
  - `tests/test_server.py -q -k "test_index_stamps_every_local_ref_from_source"` → 1 passed, 115 deselected (`1.18s`).
  - `node --test tests/js/` → 1402 passed, 0 failed (`3.10s`).
  - Focused Playwright (`test_pane_actions_ui.py`, `test_karaoke_harness.py`, `test_pwa_shell.py`, `test_conv_sheet_spaces_layout.py`) → 47 passed, 0 failed (`38.48s`).
  - Verifier pending.
