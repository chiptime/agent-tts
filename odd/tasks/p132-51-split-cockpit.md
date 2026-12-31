# P132-51 — Split cockpit ↔ panel secundario (Fase A)

- **Lane:** S (`static/` exclusive — zero edits to `server.py`, `sw.js`, or `tests/browser/conftest.py`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-51-split-cockpit`
- **Branch:** `feat/p132-51-split-cockpit` (base `38b77133`)
- **Source:** `odd/roadmaps/parity-132/briefs/P132-51.md`, `odd/roadmaps/parity-audit-132/research/A132-01-layout-nav.md` (§C.1 Fase A, §D U1)

## Specs (quoted verbatim from P132-51.md)

- **S1:** (Playwright a `1280×720`) el toggle `#cockpit-split-toggle` (`>= 44px`) aparece en `.tab-actions`; al activarlo, `#agent-panel` y el panel secundario comparten fila (grid de 2 pistas) y ambos miden `> 300px` de ancho.
- **S2:** a `768×900` y `390×844` el toggle NO aparece y el layout es idéntico al actual (sin solapamiento ni overflow).
- **S3:** `body.rail-collapsed` + split activos conviven sin solapamiento ni overflow horizontal (`scrollWidth <= clientWidth`).
- **S4:** persistencia en `localStorage`: recargar con split activo lo restaura sin ninguna petición de red nueva (`blocked_requests` limpio).
- **S5:** `EXPECTED_DIGESTS` re-pineados, direct-child CSS + karaoke intactos, y `node --test tests/js/` + `test_adaptive_layout.py` + `test_cockpit_dock_layout.py` + `test_karaoke_harness.py` verdes.

## Tasks

- [x] Read `_COMMON.md`, `P132-51.md`, and `A132-01-layout-nav.md`.
- [x] Write RED unit test `tests/js/cockpit-split.test.js` and RED Playwright test `tests/browser/test_cockpit_split.py`.
- [x] Implement `#cockpit-split-toggle`, `#cockpit-panels` wrapper, `@media (min-width: 1280px)` CSS Grid in `static/index.html`.
- [x] Implement pure `Cockpit.Split` helpers + toggle/tab/resize/localStorage wiring in `static/cockpit.js`.
- [x] Add `tabs.split` / `tabs.split_title` keys in `static/i18n/es.js` and `static/i18n/en.js`.
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Run full JS suite and isolated Playwright suite under PN-23 `SANDBOX`.
- [x] Commit cleanly on `feat/p132-51-split-cockpit`.

## Verification

- `node --test tests/js/cockpit-split.test.js` (RED): 6 fail, 0 pass (`Cockpit.Split` absent).
- `node --test tests/js/` (GREEN, after keeping `var api = { createCockpit: ... }` single-line for `pn22-modules.test.js`): **1446 pass, 0 fail**.
- Isolated Playwright (`test_cockpit_split.py`, `test_adaptive_layout.py`, `test_cockpit_dock_layout.py`, `test_karaoke_harness.py`) under PN-23 `SANDBOX`: **28 passed in 13.68s**.
- Independent verifier: pending.

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-31):** Implementation started in isolated worktree `/home/bruno/Code/personal/agent-tts-worktrees/p132-51-split-cockpit` on branch `feat/p132-51-split-cockpit` (base `38b77133`).
- **L3 (2026-12-31):** Fixed single-line `var api = { createCockpit: ... }` export to satisfy `tests/js/pn22-modules.test.js` regex, re-pinned `EXPECTED_DIGESTS`, updated `test_cockpit_split.py` route mocks (`/workspace/tree` + `/pane/w1%3Ap2/mirror`), all JS and Playwright checks green.
