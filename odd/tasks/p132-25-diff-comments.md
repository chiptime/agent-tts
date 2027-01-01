# P132-25 — Diff Comments: selección por fila, sheet, chips anclados, canasta sessionStorage, entrega al composer

Branch `feat/p132-25-diff-comments` (base `main` @ `42b01bb3`) · Delivery: work-unit commits on the branch; PR/chain slicing is the lead's integration call (fleet worker tab, dossier `p132-diffcmt`) · Test runner: `node --test tests/js/` and isolated Playwright (`./.venv/bin/python -m pytest`, PN-23 `SANDBOX`) from `hosts/herdr/brain`.

Brief: `odd/roadmaps/parity-132/briefs/P132-25.md` (main checkout, read-only). Research: `A132-04-files-git.md` §C.2 items 2/4/5, §D U3.

## Specs

- **S1:** E2E: tap 2 filas → sheet → guardar → chip anclado bajo la 2ª fila (y chips no anclables visibles arriba si el diff cambió; `textContent` puro, 0 XSS).
- **S2:** cambiar de pestaña dentro del mismo pane y volver → canasta intacta en `sessionStorage`.
- **S3:** «Entregar» → composer contiene la cita vía `ComposerDraft.append`, canasta queda vacía y no reaparece tras recargar.
- **S4:** tope 200 comentarios rechazado (201º no guarda) y textarea vacío/espacios no guarda.
- **S5:** wipe de pairing borra todas las claves `herdr:diff-comments:v1:*` de `sessionStorage`.

Brief details that the specs above quote by reference (P132-25.md §1–§3): store keyed `herdr:diff-comments:v1:<pane-id>` (max 200 per pane; `load`, `save`, `add`, `update`, `remove`, `clear`, `clearAll`, all `try/catch` guarded); reuse `DiffModel.diffRowKey` / `lineLabel` / `formatComment`; rows toggle with highlight + inset side bar and `aria-pressed`, unified AND split; sticky bottom bar «Limpiar (N)» / «Comentar (N)» with `>= 44px` tap targets at `390×844`; sheet = quote `<pre>` + `<textarea rows="4">` + Guardar/Cancelar/Eliminar; `window.ComposerDraft = { append(paneId, text) }` appends with `\n\n` when the composer is non-empty, focuses/switches to the composer view and never auto-sends; register `/diff-comments.js` in `index.html` (before `/attachments.js`), `sw.js` `SHELL_ASSETS`, `tests/browser/pwa_static.py`, `server.py` `_VERSIONED_REFS` (1 line), re-pin `EXPECTED_DIGESTS`.

Assumptions (not in the brief, decided in-tab — reopen here if the lead disagrees):
- Rows keep the existing `div.diff-row` / `div.diff-half` elements and gain `role="button"` + `tabindex="0"` + `aria-pressed` instead of becoming `<button>` (keeps P132-24/27 DOM and tests byte-compatible; 44px floor is NOT forced on rows: the brief only pins the bar's tap targets).
- Selection is per file: tapping a row of another file in the aggregate diff starts a fresh selection (one quote header per comment).
- A comment for another file, or whose last row no longer exists, is unanchored and shows in the top banner — nothing is dropped silently.
- The bar carries a third button «Entregar (M)» (basket size): the brief names «Entregar» in "barra/canasta" (dossier) and the basket has no other UI surface in scope.
- `ComposerDraft.append` returns `false` and touches nothing when the composer shows another pane (a basket never lands on the wrong agent); the basket is kept and the status line says so.

## Tasks

| ID | Spec | Route | Status | Commit / evidence |
|----|------|-------|--------|-------------------|
| T1 | S1–S5 | inline | done | task doc + RED tests: `tests/js/diff-comments.test.js`, `tests/browser/test_diff_comments.py` |
| T2 | S4, S5 | inline | todo | `static/diff-comments.js` pure store (`DiffComments`) → GREEN `diff-comments.test.js` |
| T3 | S5 | inline | todo | pairing wipe hook (`pairing.js` → `DiffComments.clearAll()`) |
| T4 | S3 | inline | todo | `window.ComposerDraft` seam in `app.js` |
| T5 | S1, S2, S4 | inline | todo | cockpit UI: selectable rows, bar, sheet, chips, unanchored banner, deliver (`cockpit.js`, `index.html`, `i18n/{es,en}.js`) |
| T6 | S1 | inline | todo | registration: `index.html` script, `sw.js` `SHELL_ASSETS`, `pwa_static.py`, `server.py` `_VERSIONED_REFS`, `EXPECTED_DIGESTS` re-pin |
| T7 | S1–S5 | inline | todo | verification: JS suite, `test_server.py -k stamp`, isolated Playwright (4 files) |

Route evidence: no parallel independent units (the UI depends on the store API and the seam; the JS test file is one shared surface), so no writer trigger fires; the parent writes inline under the ~150k context backstop.

## Log

- L1 (2026-12-19, operator): approved `parity-132` and all defaults `Q1–Q28` — execute investigation, ODD (RED→GREEN), implementation, verification and commits on the branch without plan approval.
- L2 (2027-01-01, dossier `p132-diffcmt`): commit task doc + RED tests early; compact output via `SANDBOX/out.log` + `tail -n 20`; report `done` with `verifier: pending`.
