# P132-55 — Tamaños de texto independientes (chat / terminal / composer)

Objective: replace the single global `--font-scale` setting with three independent font-size rows (Chat / Terminal / Composer) in Ajustes, each cycling small/normal/large and affecting ONLY its zone, with an additive, reversible migration from the legacy `font` preference.
Branch: `feat/p132-55-independent-fonts` (base `main` @ `bdcc71cb`) · Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-55-independent-fonts`
Delivery: work-unit commits on the feature branch (lead-owned merge/PR; this worker never pushes) · Test runners: `node --test tests/js/` (unit) + `./.venv/bin/python -m pytest tests/browser/<files>` (Playwright, PN-23 sandbox isolation, separate process).

## Specs (S1..S3 verbatim from `odd/roadmaps/parity-132/briefs/P132-55.md`)

- **S1:** 3 filas (chat / terminal / composer) en Ajustes afectan SOLO su zona (`getComputedStyle(...).fontSize` independiente en glance/mirror/composer en Playwright).
- **S2:** clave vieja `font: large` migra a `fonts.chat = "large"` con `terminal` y `composer` en `"normal"` (test Node + reload).
- **S3:** `--font-scale` general desaparece sin romper reader/karaoke (`test_karaoke_harness.py` + `node --test tests/js/` verdes, `EXPECTED_DIGESTS` re-pineados).

## Constraints (from `_COMMON.md`, the brief and A132-01 §C.5/§D U5)

- Allowed edit surface ONLY: `static/settings.js`, `static/index.html`, `static/i18n/es.js`, `static/i18n/en.js`, `tests/browser/test_karaoke_harness.py` (digests only), `tests/js/independent-fonts.test.js` (new) or `tests/js/settings.test.js`, `tests/browser/test_independent_fonts.py` (new), this file.
- MUST NOT touch: `server.py`, `sw.js`, `tests/browser/conftest.py`, `app.js`, `ROADMAP.md`, main checkout. No merge, push, or service restart.
- `app.js` is outside the surface and wires `rows.font = $("font-btn")` + `labels.font = key => t(key)` → `#font-btn` becomes the Chat row unchanged; `settings.js` resolves the Terminal/Composer buttons itself through the already-injected `deps.doc`, and reuses `labels.font` for all three.
- Zones (brief): chat → `#conversation`, `#glance-turns`, `#history-turns`, `.reader-content` (via the `--fs-*` type scale); terminal → `.view-screen` (`#mirror-screen`, `#screen-backlog-text`); composer → `#pane-reply-input` only.
- CSS variables (A132-01 §C.5): `--font-scale-chat`, `--font-scale-term`, `--font-scale-composer` on `document.documentElement`, defaults `1` in `:root`. The legacy `--font-scale` is removed from `:root` AND from `settings.js`.
- Storage: `herdr-brain-settings-v1` gains `fonts: { chat, terminal, composer }`; the legacy `font` key is PRESERVED as a mirror of `fonts.chat` on every save so an older build still reads the operator's choice (additive + reversible). All `localStorage` access stays inside `try/catch`.
- `tests/js/static-css-pins.test.js` pins EXACTLY 9 `var(--panel-2` usages → new CSS must not add one. Direct-child `#conversation .turn.has-rendered > span:not(.who)`, `#call-drawer`, karaoke, reader.js untouched. Zero new boot fetches. 0 new `innerHTML` sinks.
- Filter: the Settings quick filter matches block text + `data-settings-keywords` (NFD fold, token AND) → the three rows carry keywords so "texto"/"terminal"/"composer" find them in both locales.
- Out-of-surface dependency AUTHORIZED by the lead (L4): `tests/browser/test_pwa_shell.py::test_text_size_walks_three_css_steps` (L219-228) asserts `--font-scale`; ONLY its two `--font-scale` reads (L222, L227) may change to `--font-scale-chat`, and `test_pwa_shell.py` joins the Playwright verification. Nothing else in that file is touched.

## Tasks

| ID | S# | Route | Status | Commit / evidence |
|----|----|-------|--------|-------------------|
| T1 | — | inline | done | ODD task file (this) |
| T2 | S1,S2,S3 | inline | in_progress | RED: `tests/js/independent-fonts.test.js` (new) + `tests/js/settings.test.js` assertions moved to `--font-scale-chat` + `tests/browser/test_independent_fonts.py` (new) |
| T3 | S1,S2 | inline | pending | `settings.js`: `migrateFonts` pure helper (exported), `fonts` model, 3 CSS variables, 3 row wiring |
| T4 | S1,S3 | inline | pending | `index.html`: `:root` 3 vars, `--fs-*` on chat, `.view-screen` on term, `#pane-reply-input` on composer, 3 Ajustes rows |
| T5 | S1 | inline | pending | `i18n/es.js` + `i18n/en.js`: `settings.font_{chat,terminal,composer}` + `_small/_normal/_large` |
| T6 | S3 | inline | pending | `EXPECTED_DIGESTS` re-pinned; `node --test tests/js/`; Playwright `test_independent_fonts.py` + `test_settings_ia.py` + `test_karaoke_harness.py` |

## Log

- L1 (2026-12-19): operator approved parity-132 + all 28 defaults (`Q1–Q28`); worker `p132-fontsui` dispatched via herdr-fleet. Executing P132-55 per brief; RED→GREEN; PN-23 sandbox isolation for every browser run.
- L2 (2027-01-01): exploration — `--font-scale` lives only in `:root` (index.html:15) feeding `--fs-{lg,md,sm,xs}` (142 usages) and in `settings.js:115` (`applyFont`). `app.js` (outside surface) wires `rows.font`/`labels.font`; `#pane-reply-input` has no font-size rule of its own (`#pane-reply textarea { font: inherit }`, and the expanded composer moves the node under `#composer-expanded-slot`, also `font: inherit`). `.view-screen` rides `--fs-xs` (12px).
- L3 (2027-01-01): scope conflict reported to lead (note m143): `tests/browser/test_pwa_shell.py::test_text_size_walks_three_css_steps` asserts `--font-scale`; outside surface; left untouched pending the lead's answer.
- L4 (2027-01-01): lead's answer (verbatim): "AUTORIZADO por el lead (superficie actualizada en briefs/P132-55.md): puedes actualizar únicamente las 2 líneas de tests/browser/test_pwa_shell.py::test_text_size_walks_three_css_steps (L219–228) de --font-scale a --font-scale-chat (y correr test_pwa_shell.py en tu verificación Playwright). Continúa y reporta --kind done con worktree limpio y verifier: pending." → T2 includes the two-line rename (RED on base: `--font-scale-chat` is unset there); T6 runs `test_pwa_shell.py` too.
- L5 (2027-01-01): RED observed (Node): `node --test tests/js/independent-fonts.test.js tests/js/settings.test.js` → 31 tests, 12 pass, 19 fail (`--font-scale-chat` undefined, `migrateFonts` not a function) on base `bdcc71cb`.
- L6 (2027-01-01): worker `p132-fontsui2` resumed from the 5 uncommitted files (nothing discarded). RED re-observed on base `bdcc71cb`: Node 31 tests / 12 pass / 19 fail; Playwright `tests/browser/test_independent_fonts.py` → 8 failed in 45.10s (rows `#font-terminal-btn` / `#font-composer-btn` missing, `--font-scale` still global). RED committed before any source edit.
