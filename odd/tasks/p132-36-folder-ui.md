# P132-36 — Carpeta UX: favoritas + typeahead en `#new-sheet`

- **Milestone:** `P132-36` (`parity-132` Wave 9)
- **Branch:** `feat/p132-36-folder-ui` (base `9217176c`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-36-folder-ui`
- **Lane:** S (`static/` only — ZERO edits to `server.py`)

## Specs
- **S1:** sección Favoritas con botón star visible solo en filas elegibles; un-star devuelve a Recientes (y maneja `favourites_full`/error honestamente).
- **S2:** input combobox con `aria-expanded`/lista; el completado (`/session/folders/complete`) solo tras tipeo del operador (nunca en boot ni al abrir el sheet).
- **S3:** un `cwd` que desaparece de la oferta se limpia al refrescar `#new-sheet`.
- **S4:** cada botón/fila interactivo ≥44px en `390×844` (y layout limpio en `1280×800`), `textContent` seguro, digests re-pineados y `blocked_requests` limpio.

## Tasks
- [x] RED: write `hosts/herdr/brain/tests/js/folder-ui.test.js` and `hosts/herdr/brain/tests/browser/test_folder_ui.py` covering S1–S4.
- [x] GREEN: add pure helpers (`folderSections`, `parseStarOutcome`, `completeRows`, `isCwdStillOffered`) and DOM wiring in `app.js` (`#new-sheet` zone only).
- [x] GREEN: add combobox markup and scoped `.ns-*` CSS in `index.html`.
- [x] GREEN: add synced i18n keys in `i18n/es.js` and `i18n/en.js`.
- [x] GREEN: add `"/session/folders"` to `API_DENYLIST` in `sw.js`.
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Verify: `node --test tests/js/` + isolated Playwright (`test_folder_ui.py`, `test_karaoke_harness.py`, `test_pwa_shell.py`, `test_launch_retry.py`, `test_pn06_confirm_card.py`, `test_resume_sheet_safety.py`).
- [x] Commit cleanly on `feat/p132-36-folder-ui` (zero AI attribution).

## Log
- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults (`Q1–Q28`).
- L2 (2026-12-21): Work started on `feat/p132-36-folder-ui` from `9217176c`.
- L3 (2026-12-21): RED observed on `node --test tests/js/folder-ui.test.js` (9 failed, 1 passed).
- L4 (2026-12-21): GREEN implemented across `app.js`, `index.html`, `i18n/{es,en}.js`, `sw.js`; kept `renderNewFolders(body.roots || [], body.recents || [], body.spaces || [])` call shape to preserve existing `tests/js/new-session.test.js` characterization pin.
- L5 (2026-12-21): `node --test tests/js/`: 1385 passed, 0 failed.
- L6 (2026-12-21): Isolated Playwright browser tests (`test_folder_ui.py`, `test_karaoke_harness.py`, `test_pwa_shell.py`, `test_launch_retry.py`, `test_pn06_confirm_card.py`, `test_resume_sheet_safety.py`): initial run 46 passed / 1 failed (`test_s3` waited for old root button before second `/session/roots` completed); fixed wait with `expect_response` + `detached`; re-ran `test_folder_ui.py`: 5 passed in 7.06s.
- L7 (2026-12-21): Independent verifier pending.
