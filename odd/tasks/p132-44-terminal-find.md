# P132-44 — Terminal FindBar in `#terminal-panel`

Objective: interactive find bar over the live terminal mirror + scrollback, mirroring `#history-find` (cockpit.js) and Collie `find-bar.tsx`. ZERO `server.py` edits, no new JS file.
Branch: `feat/p132-44-terminal-find` (base `main` @ post-Lote-1) · Delivery: work-unit commits on this branch, no push/merge.
Test runner: `node --test tests/js/` (JS), `python -m pytest` from `hosts/herdr/brain` (browser: `tests/browser/`), strict PN-23 SANDBOX isolation.

## Specs

- **S1:** Playwright: opening FindBar in `#terminal-panel` and typing a query highlights all matches in `<mark>` across ANSI runs, displays accurate `n/m` counter (`0/0` when absent), and preserves exact `textContent` and ANSI classes.
- **S2:** `Enter` advances active match, `Shift+Enter` goes backward (wrapping cleanly), and `Escape` or `✕` closes FindBar and removes all `<mark>` nodes cleanly.
- **S3:** Triggering a live mirror repaint while FindBar is open re-applies highlights cleanly without duplicating `<mark>` elements or clearing the input.
- **S4:** Touch targets on mobile (`390×844`) for toggle, prev, next, close are `≥44px` (`boundingClientRect`), and zero new network fetches occur (`blocked_requests` empty).
- **S5:** `EXPECTED_DIGESTS` re-pinned byte-for-byte, `es.js`/`en.js` in sync, `node --test tests/js/` + `test_terminal_find.py` + `test_karaoke_harness.py` green.

Allowed edit surface (verbatim from brief): `cockpit.js`, `index.html` (only `#terminal-panel` markup + `.term-match`/`#terminal-find-bar` CSS), `i18n/es.js`, `i18n/en.js`, `tests/browser/test_karaoke_harness.py` (digest re-pin), `tests/js/terminal-find.test.js` (new), `tests/browser/test_terminal_find.py` (new), this file. NEVER: `server.py`, `sw.js`, `app.js`, `settings.js`, `call-engine.js`, `#conversation` CSS.

## Tasks

- T1 (S1,S5) `tests/js/terminal-find.test.js` — pure range/plan helpers exposed as `Cockpit.TermFind` — RED (Cockpit.TermFind undefined) → GREEN 7/7. Route: inline. Commit: (this).
- T2 (S1–S4) `tests/browser/test_terminal_find.py` — RED (no `#terminal-find-toggle`) → GREEN 7/7. Route: inline. Commit: (this).
- T3 (S1) `index.html`: `⌕` toggle in first toolbar, `#terminal-find-bar` markup, `.terminal-find-bar` CSS + `mark.term-match(.active)` scoped to `#terminal-panel`. Route: inline. Commit: (this).
- T4 (S1–S3) `cockpit.js`: pure `termFindRanges`/`termFindPlan` (IIFE top scope, before createCockpit), DOM paint/clear/navigate/toggle + `refreshMirror` repaint hook, exports `toggleTerminalFind`/`syncTermFindRepaint` + `api.TermFind`. Route: inline. Commit: (this).
- T5 (S5) `i18n/es.js`+`en.js`: `terminal.find*` keys in sync. Route: inline. Commit: (this).
- T6 (S5) Re-pinned `EXPECTED_DIGESTS`: `/` c192c1b8…, `/cockpit.js` ba490286…, `/i18n/es.js` 1de855bb…, `/i18n/en.js` e3b4dd50…. Route: inline. Commit: (this).

## Log

- L1 (2026-12-19): operator approved parity-132 and all defaults (Q1–Q28) on 2026-12-19; executing per brief.
- In-scope decisions taken: close clears query + marks ("restores clean un-marked DOM"); match search is per-text-node (a query is never split across ANSI run boundaries — pragmatic v1 per research C5); matches ordered backlog-first then mirror (visual order); live repaint keeps the active index without auto-scrolling.
- L2 (2026-12-19) Gotcha: `tests/js/pn22-modules.test.js` parses the module api from the LAST `    return {` (4-space) in cockpit.js — an inner 4-space `return {` in a helper appended after createCockpit breaks the seam-completeness parse. Fixed by placing the pure helpers BEFORE createCockpit.
- L3 (2026-12-19) Verification evidence (all commands with PN-23 SANDBOX, PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright):
  - `node --test tests/js/`: 1245 passed, 0 failed (includes terminal-find.test.js 7/7 + i18n parity).
  - `pytest tests/browser/test_terminal_find.py`: 7 passed (RED observed first: toggle locator timeout + Cockpit.TermFind undefined).
  - `pytest tests/browser/test_terminal_find.py tests/browser/test_karaoke_harness.py tests/browser/test_mirror_view.py`: 27 passed (digests verified byte-for-byte).
  - Full unit/API: `pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`: 6280 passed, 2 skipped, 1 warning.
  - Verifier: pending (no fresh read-only verifier in this session — lead to dispatch).
