# P132-26b — Viewer de imágenes y SVG sandboxed en `#files-panel`

- **Branch:** `feat/p132-26b-workspace-image-ui` (base `59691a8d`)
- **Lane:** S (`static/` exclusive — zero edits to `server.py`, `sw.js`, `tests/browser/conftest.py`, or `ROADMAP.md`)
- **Risk:** security (SVG XSS prevention: blob → `<img>` only), sw.js digests, zero boot fetches

## Specs
- **S1:** (Playwright) PNG real servido desde `/workspace/image` se pinta en `<img>` (con `naturalWidth > 0`, blob URL), sin `<object>` ni `<embed>` en el DOM.
- **S2:** SVG se lee como texto desde `/workspace/file` (0 peticiones a `/workspace/image`), se pinta como blob `image/svg+xml` en `<img>`, y un `<script>` dentro del SVG NO se ejecuta (`window.__svgXss === undefined`).
- **S3:** errores `413` (demasiado grande), `415` (formato no soportado) y fallo de red muestran mensaje honesto en `textContent` sin `<img>` roto.
- **S4:** cambiar de fichero o de pane revoca el `objectURL` anterior y descarta respuestas en vuelo obsoletas (sin fugas ni carreras).
- **S5:** cero fetches en boot (`blocked_requests` limpio), sin overflow en `390×844` y `1280×800`, y `EXPECTED_DIGESTS` re-pineados.

## Tasks
- [x] Read brief, `_COMMON.md`, `A132-04-files-git.md`, and existing `files.js`, `cockpit.js`, `index.html`, `i18n/{es,en}.js`, `server.py`
- [x] RED: add JS tests (`files.test.js`) and Playwright tests (`test_workspace_image_ui.py`) and observe failure
- [x] GREEN: implement `imageKindOf`/`imageErrorKey` in `files.js`, image/SVG viewer in `cockpit.js`, responsive CSS + toggle button in `index.html`, i18n keys in `es.js`/`en.js`
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`
- [x] Verify JS suite and isolated Playwright suite (`test_workspace_image_ui.py`, `test_diff_render.py`, `test_pathlinks_ui.py`, `test_karaoke_harness.py`)
- [x] Commit cleanly on `feat/p132-26b-workspace-image-ui`

## Verification Evidence
- **RED:**
  - `node --test tests/js/files.test.js`: 19 passed, 2 failed (`TypeError: Files.imageKindOf is not a function`, `TypeError: Files.imageErrorKey is not a function`).
  - Playwright `tests/browser/test_workspace_image_ui.py`: 5 failed, 5 errors (teardown `blocked_requests` due to missing `/conversation/w1%3Ap1/rendered` mock in new test setup; fixed in GREEN).
- **GREEN:**
  - `node --test tests/js/`: **1436 passed, 0 failed** (3.1s).
  - Isolated Playwright (`test_workspace_image_ui.py`, `test_diff_render.py`, `test_pathlinks_ui.py`, `test_karaoke_harness.py`): **36 passed, 0 failed** (16.72s).
- **Verifier:** independent read-only UI/Playwright verifier pending (parent/lead to spawn).

## Log
- L1 (2026-12-19): Operator approved `parity-132` and all defaults (`Q1–Q28`).
- L2 (2026-12-26): Implemented raster blob `<img>` viewer (`/workspace/image`) and sandboxed SVG viewer (`/workspace/file` text → `image/svg+xml` blob `<img>` + optional source/preview toggle) with objectURL revocation, seq guard, honest `textContent` errors, responsive CSS, synchronized i18n, and re-pinned `EXPECTED_DIGESTS`.
