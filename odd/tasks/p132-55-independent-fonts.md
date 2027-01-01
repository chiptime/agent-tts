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
| T1 | — | inline | done | ODD task file (this) — `baa0249a` |
| T2 | S1,S2,S3 | inline | done | RED `baa0249a`: Node 31 tests / 12 pass / 19 fail; Playwright `test_independent_fonts.py` 8 failed (L5, L6) |
| T3 | S1,S2 | inline | done | `1dc2ea23` — `settings.js`: `migrateFonts` (pure, exported), `fonts` model + legacy `font` mirror, 3 CSS variables, 3 row wiring; Node 31/31 |
| T4 | S1,S3 | inline | done | `1dc2ea23` — `index.html`: `:root` 3 vars (`--fs-*` = chat, `--fs-term`, `--fs-composer`), `.view-screen` on `--fs-term`, composer textarea (inline + expanded) on `--fs-composer`, 3 rows (keywords) + 44px floor |
| T5 | S1 | inline | done | `1dc2ea23` — `i18n/{es,en}.js`: `settings.font_{chat,terminal,composer}` + 9 `settings.font_<zone>_<step>` labels each (old 4 keys replaced, both locales in sync) |
| T6 | S3 | inline | done | `1dc2ea23` — `EXPECTED_DIGESTS` re-pinned (`/`, `/settings.js`, both i18n); Node 1841/1841; Playwright 43 passed; unit static-touching 397 passed (L7) — verifier pending |

## Log

- L1 (2026-12-19): operator approved parity-132 + all 28 defaults (`Q1–Q28`); worker `p132-fontsui` dispatched via herdr-fleet. Executing P132-55 per brief; RED→GREEN; PN-23 sandbox isolation for every browser run.
- L2 (2027-01-01): exploration — `--font-scale` lives only in `:root` (index.html:15) feeding `--fs-{lg,md,sm,xs}` (142 usages) and in `settings.js:115` (`applyFont`). `app.js` (outside surface) wires `rows.font`/`labels.font`; `#pane-reply-input` has no font-size rule of its own (`#pane-reply textarea { font: inherit }`, and the expanded composer moves the node under `#composer-expanded-slot`, also `font: inherit`). `.view-screen` rides `--fs-xs` (12px).
- L3 (2027-01-01): scope conflict reported to lead (note m143): `tests/browser/test_pwa_shell.py::test_text_size_walks_three_css_steps` asserts `--font-scale`; outside surface; left untouched pending the lead's answer.
- L4 (2027-01-01): lead's answer (verbatim): "AUTORIZADO por el lead (superficie actualizada en briefs/P132-55.md): puedes actualizar únicamente las 2 líneas de tests/browser/test_pwa_shell.py::test_text_size_walks_three_css_steps (L219–228) de --font-scale a --font-scale-chat (y correr test_pwa_shell.py en tu verificación Playwright). Continúa y reporta --kind done con worktree limpio y verifier: pending." → T2 includes the two-line rename (RED on base: `--font-scale-chat` is unset there); T6 runs `test_pwa_shell.py` too.
- L5 (2027-01-01): RED observed (Node): `node --test tests/js/independent-fonts.test.js tests/js/settings.test.js` → 31 tests, 12 pass, 19 fail (`--font-scale-chat` undefined, `migrateFonts` not a function) on base `bdcc71cb`.
- L6 (2027-01-01): worker `p132-fontsui2` resumed from the 5 uncommitted files (nothing discarded). RED re-observed on base `bdcc71cb`: Node 31 tests / 12 pass / 19 fail; Playwright `tests/browser/test_independent_fonts.py` → 8 failed in 45.10s (rows `#font-terminal-btn` / `#font-composer-btn` missing, `--font-scale` still global). RED committed before any source edit.
- L7 (2027-01-01): GREEN `1dc2ea23`. Design kept from L2: `--fs-*` is the chat zone (the old global scale renamed, so reader/karaoke/glance/history keep their behavior), `.view-screen` rides `--fs-term`, `#pane-reply textarea` + `#composer-expanded-slot > textarea` ride `--fs-composer` (both `font: inherit` rules are overridden in place; specificity/order preserved). Stored blob: `{ font, fonts: {chat, terminal, composer}, zen, haptics, sentSuggest }`, `font` mirrors `fonts.chat`; a legacy blob is left untouched on disk until the operator acts. Invariants: `var(--panel-2` count 9; no `--font-scale:` / `var(--font-scale)` in `index.html`; no new `innerHTML`; `server.py`/`sw.js`/`conftest.py`/`app.js` untouched.
- L8 (2027-01-01): test-side correction (in `1dc2ea23`): `test_every_zone_persists_across_reload` expected the sheet to stay open after `page.reload()`; the sheet's open state is not persisted (same sync as `test_settings_ia.py:130-132`) → the test now clicks `#settings-btn` after reload. No implementation change was needed for it.
- L9 (2027-01-01): verification on the final bytes — `node --test tests/js/`: 1841 tests, 1841 pass, 0 fail. Playwright (separate process, PN-23 sandbox): `test_independent_fonts.py test_pwa_shell.py test_settings_ia.py test_karaoke_harness.py` → 43 passed in 52.51s (digests match, `blocked_requests` clean, no page errors). Extra: the 6 unit files that read the served static files (`test_access_gate`, `test_hooks_cli`, `test_pwa_assets_routes`, `test_read_token_gate`, `test_server`, `test_themes`) → 397 passed in 22.95s. Full Unit/API suite not re-run (no Python source change). Independent verifier: pending (lead dispatches).
- L10 (2027-01-01): Risk: item 1 (persisted settings shape: additive `fonts` object + legacy `font` mirror, reversible — the stored blob is only rewritten on the operator's own action). Route: inline for every task (Writer trigger never fired: one unit, ≈160 authored lines, no parallel units). Verifier: pending.
