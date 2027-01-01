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
- Today's composer is a single-line `<input>` (drops `\n` on assignment): the seam collapses line breaks to one space there and keeps the exact text for a `textarea` (A132-02 lands the multiline composer; `diff-comments.js` does not change).
- `/diff-comments.js` sits right after `/diff-model.js`, not adjacent to `/attachments.js`: `output-zoom.test.js:187` pins `zoom.js` immediately before `attachments.js` (outside this surface).
- The unanchored banner sits BEFORE `#files-diff-notice`: `test_diff_render.py:440` pins the truncation note adjacent to `#files-diff-content`.

## Tasks

| ID | Spec | Route | Status | Commit / evidence |
|----|------|-------|--------|-------------------|
| T1 | S1–S5 | inline | done | `0c313545` — task doc + RED tests: `node --test tests/js/diff-comments.test.js` → 1 failed (module missing); `pytest tests/browser/test_diff_comments.py` → `Locator.is_disabled: Timeout` (`#diff-cmt-add` absent) |
| T2 | S4, S5 | inline | done | `52ab5b13` — `static/diff-comments.js`; `diff-comments.test.js` 13/13 |
| T3 | S5 | inline | done | `52ab5b13` — `pairing.js` purge + self-revoke call `clearDiffComments(sessionStore)` → `DiffComments.clearAll()`; pinned in `diff-comments.test.js` (spy called once per purge and per self-revoke; default hook empties a separate session store) |
| T4 | S3 | inline | done | `52ab5b13` — `window.ComposerDraft.append` in `app.js`; Playwright `test_s3_*` (2) |
| T5 | S1, S2, S4 | inline | done | `52ab5b13` — `cockpit.js` rows/bar/sheet/chips/banner + `index.html` + `i18n/{es,en}.js`; Playwright `test_s1_*` (3), `test_s2_*` (1), `test_s4_*` (2) |
| T6 | S1 | inline | done | `52ab5b13` — `index.html` script, `sw.js` `SHELL_ASSETS`, `pwa_static.py`, `server.py` `_VERSIONED_REFS`, `EXPECTED_DIGESTS` (57 served = 57 pinned, digests verified locally) |
| T7 | S1–S5 | inline | done | see verification below |

Route evidence: no parallel independent units (the UI depends on the store API and the seam; the JS test file is one shared surface), so no writer trigger fires; the parent wrote inline well under the ~150k context backstop. CodeGraph was not initialized in the worktree: `.codegraph/` is not git-ignored here, so an index would have dirtied the worktree; the brief lists the files to read, so the map came from bounded `rg` + reads.

## Verification (T7)

All from `hosts/herdr/brain` under the PN-23 `SANDBOX` wrapper (`mktemp -d /tmp/p132-XXXXXX`, `trap 'rm -rf "${SANDBOX:?}"' EXIT`, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`), logs in `$SANDBOX/out.log`:

- `node --test tests/js/` → exit 0, **1675 passed, 0 failed** (was 1 RED before T2; `output-zoom.test.js` adjacency pin caught a first placement of the script tag — fixed before commit).
- `./.venv/bin/python -m pytest -q tests/test_server.py -k stamp` → **3 passed**, 113 deselected.
- `./.venv/bin/python -m pytest -q tests/browser/test_diff_comments.py tests/browser/test_diff_render.py tests/browser/test_diff_split_syntax.py tests/browser/test_karaoke_harness.py` → **41 passed** in 36 s (`test_diff_comments.py` 9: S1×3, S2×1, S3×2, S4×2, S5×1; `blocked_requests` empty by the harness teardown).
- Unit/API once (Python touched: `server.py` 1 line, `pwa_static.py`, harness digests): `./.venv/bin/python -m pytest -q tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` → **7784 passed, 2 skipped, 0 failed** in 289 s.
- Differential check (existing commands sharing the changed code): `test_diff_render.py` + `test_diff_split_syntax.py` (P132-24/27/28 painters) green byte-for-byte against their existing assertions; `pairing.test.js` green with the purge hook.
- RDD: `gentle-ai review mode status` → `off (decided by clone_local)`; no native review started, nothing toggled.

Risk: item 3 (the pairing purge gains a wipe step and `window.ComposerDraft.append` is a new seam other modules consume; both are additive and pinned by tests).

verifier pending — the lead dispatches the independent read-only UI/Playwright verifier (fleet dossier: the worker does not spawn one).

## Log

- L1 (2026-12-19, operator): approved `parity-132` and all defaults `Q1–Q28` — execute investigation, ODD (RED→GREEN), implementation, verification and commits on the branch without plan approval.
- L2 (2027-01-01, dossier `p132-diffcmt`): commit task doc + RED tests early; compact output via `SANDBOX/out.log` + `tail -n 20`; report `done` with `verifier: pending`.
- L3 (2027-01-01): RED observed for both suites (T1) and committed before any source write. Decisions taken in-tab are the assumptions listed above; three came from the suite itself: `zoom.js` adjacency pin (script placed after `diff-model.js`), `#files-diff-notice` adjacency pin (banner moved before the notice) and the single-line `<input>` composer (seam collapses line breaks to a space instead of letting the browser smash tokens together).
- L4 (2027-01-01): one defect found by the Playwright S1 test during GREEN — chips accumulated under the rows after an edit (`paintCommentChips` only hid the banner); fixed with `removeCommentChips()` before each paint, re-anchoring the whole basket.
- L5 (2027-01-01): implementation committed as one work unit (`52ab5b13`, ~900 authored lines with its tests and digests): the `EXPECTED_DIGESTS` pin makes every intermediate static change red, so a split commit could not be bisect-clean. RDD is off in this clone; verifier pending for the lead.
