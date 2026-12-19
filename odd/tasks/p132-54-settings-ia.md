# P132-54 — Ajustes: secciones colapsables + filtro rápido + 2 columnas ≥1280px

Objective: upgrade `#settings-sheet` (collapsible sections, client-side quick filter, ≥1280px 2-column layout) with zero new boot fetches, no `server.py`/`app.js` edits.
Branch: `feat/p132-54-settings-ia` (base `main` @ `e70b670e`) · Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-54-settings-ia`
Delivery: work-unit commits on the feature branch · Test runners: `node --test tests/js/` (unit) + `python -m pytest tests/browser` (Playwright, PN-23 sandbox isolation).

## Specs (S1..S5 verbatim from `odd/roadmaps/parity-132/briefs/P132-54.md`)

- **S1:** Typing in the Settings filter hides non-matching rows, auto-expands sections containing matches, displays a localized empty state when 0 rows match, and clearing restores all rows and previous collapsed states.
- **S2:** Toggling a section header updates `aria-expanded`, hides/shows its body, and persists per-device collapse state in `localStorage` across reload.
- **S3:** Opening `#settings-sheet` fires the EXACT same network requests as before (zero new boot fetches; `tests/browser/conftest.py` `blocked_requests` stays empty).
- **S4:** Playwright layout verification: at `1280×720` sections render in 2 columns (verified via `boundingClientRect` / computed grid columns); at `768×900` and `390×844` single-column with interactive filter/section buttons `≥44px`.
- **S5:** `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py` re-pinned byte-for-byte, `es.js`/`en.js` keys in sync, `node --test tests/js/` and browser suites green.

## Constraints (from `_COMMON.md` + source spec A132-01 §C.4/§D U4)

- Allowed edit surface ONLY: `static/index.html` (`#settings-sheet` markup+CSS), `static/settings.js`, `static/i18n/es.js`, `static/i18n/en.js`, `tests/browser/test_karaoke_harness.py` (digests), `tests/js/settings*.test.js`, `tests/browser/test_settings_ia.py` (new), this file.
- MUST NOT touch: `server.py`, `sw.js`, `app.js`, `cockpit.js`, `call-engine.js`, `tts-engine.js`, `karaoke.js`, `reader.js`, `#conversation` CSS, `#call-btn`.
- PN-01 regression guard (outside surface, must keep passing): `tests/browser/test_pn01_identity_first.py` + `test_pn01_locked_state.py` use the DIRECT-child selector `#settings-sheet .s-body > .s-section-title` and expect the first one to read "Identidad"/"Identity" → section titles STAY direct children of `.s-body` (flat structure: title button + `.s-section-body` wrapper for content only).
- `tests/js/static-css-pins.test.js` pins EXACTLY 9 `var(--panel-2` usages, all with fallbacks → new CSS must NOT add `var(--panel-2` (use `var(--chip-bg)`).
- Load discipline: cards fetch ONLY in the app.js:591-598 open seam (untouched); the filter is 100% client-side DOM/localStorage.
- Design: titles become `<button type="button" aria-expanded aria-controls>`; content wrapped in `.s-section-body[data-settings-section]`; collapse state in new localStorage key `herdr-brain-settings-sections-v1`; filter matches normalized (NFD diacritic-fold, token AND, like palette.js) over block text + `data-settings-keywords`.

## Tasks

| ID | S# | Route | Status | Commit / evidence |
|----|----|-------|--------|-------------------|
| T1 | — | inline | done | ODD task file (this) |
| T2 | S1,S2 | inline | done | RED observed: `node --test tests/js/settings-ia.test.js` → 13 fail (`createSettingsSections is not a function`) before implementation |
| T3 | S1,S2 | inline | done | GREEN: settings.js foldText/filterMatches/loadSectionState/saveSectionState/createSettingsSections/collectSections + self-boot (storage: localStorage) · 15/15 unit green · commit 6521c610 |
| T4 | S1,S2,S4 | inline | done | index.html: `.s-filter` bar, section collapse buttons (direct children of .s-body, PN-01 selector preserved), `.s-section-body` wrappers, CSS overrides (`[hidden]!important` for flex title/cards), ≥1280px 920px 2-col dense grid · commit 6521c610 |
| T5 | S5 | inline | done | EXPECTED_DIGESTS re-pinned: `/` 0d6c21b8…, `/settings.js` 3cadd1ba…, `/i18n/es.js` 5098636a…, `/i18n/en.js` 40e0171e… · karaoke harness 20/20 green · commit 6521c610 |
| T6 | S1,S2,S3,S4 | inline | done | tests/browser/test_settings_ia.py 9/9 green (S1 filter+restore, S2 persistence across reload, S3 seam boot/open/close + zero fetch while typing, S4 boundingClientRect 2-col @1280×720 / 1-col+44px @768×900 & 390×844) · commit 17e04a19 |
| T7 | S3,S5 | inline | done | Suites: `node --test tests/js/` 1184/1184; Unit/API `pytest tests/ --ignore=browser,e2e,mux-live` 6150 passed 2 skipped 0 failed (214s); browser: settings_ia 9/9, karaoke_harness+pn01×2+push_card 30/30, pwa_shell+chip_contrast+adaptive_layout 26/26 |

## Log

- L1 (2026-12-19): operator approved parity-132 + all 28 defaults; worker `p132-setia` dispatched via herdr-fleet. Executing P132-54 per brief; RED→GREEN discipline; PN-23 sandbox isolation for every browser run.
- L2 (2026-12-19): design constraint found during exploration — `tests/browser/test_pn01_identity_first.py` + `test_pn01_locked_state.py` (outside edit surface) pin `.s-body > .s-section-title` direct-child with "Identidad" first. Decision: flat structure — titles stay direct children as `<button type="button" aria-expanded>`, only content wrapped in `.s-section-body`. No surface widening needed.
- L3 (2026-12-19): `tests/js/static-css-pins.test.js` pins EXACTLY 9 `var(--panel-2` usages (file outside surface) → new CSS uses `var(--chip-bg)`; pin unchanged (1184/1184 JS suite includes it).
- L4 (2026-12-19): bugs found by the browser suite and fixed: (a) `.s-section-title{display:flex}` beat the `hidden` attribute → added `[hidden]{display:none!important}` override; (b) self-boot passed no `storage` → collapse never persisted in the real browser → `Object.assign({}, wiring, {storage: localStorage})`. Both re-pinned digests after the byte changes.
- L5 (2026-12-19): verifier pending — no independent verifier ran inside this session; lead should dispatch one per `_COMMON.md`.
