# P132-12 — Sparkline 24h + editor visual de reglas + censo de carga de flota

- **Branch:** `feat/p132-12-sparkline-alerts-ui` (base `main` @ `261c976c`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-12-sparkline-alerts-ui`
- **Lane:** S (`static/` exclusive — `server.py` untouched pending Lane B release for `_VERSIONED_REFS`)
- **ODD:** `odd/tasks/p132-12-sparkline-alerts-ui.md`

## Specs

Verbatim from `odd/roadmaps/parity-132/briefs/P132-12.md`:

- **S1:** (Playwright) sparkline SVG dibuja `>= 1` `polyline` con puntos del mock de `/load/history`; `aria-label` contiene último/promedio/pico.
- **S2:** umbral activo dibuja línea dashed (`stroke-dasharray`) + valor en leyenda textual.
- **S3:** ventana vacía → placeholder con la misma altura que el gráfico (sin salto de layout).
- **S4:** editor de reglas carga filas de `GET /load/alerts`, muestra `issues` inline en 422, y `PUT /load/alerts` exitoso re-renderiza contador `{active}/{configured}`.
- **S5:** censo de carga de flota (`/load/census`) pinta fila por máquina con sparkline compacto y peer `unreachable` honesto (nunca desaparece).
- **S6:** `EXPECTED_DIGESTS` re-pineado (incluido `/sparkline.js`), `/sparkline.js` en `sw.js` `SHELL_ASSETS`, cero fetches en boot (`blocked_requests` limpio), targets `>= 44px` en `390×844` y `1280×800`, y `test_settings_ia.py`/`test_status_cards.py`/`test_karaoke_harness.py` verdes.

## Tasks

- [x] RED: Create `tests/js/sparkline.test.js` and `tests/browser/test_load_sparkline_ui.py` and confirm failing run.
- [x] Implement `static/sparkline.js` (pure SVG via `createElementNS`, zero `innerHTML`).
- [x] Extend `#load-box` in `static/settings.js`, `static/index.html`, `static/app.js`, and `static/i18n/{es,en}.js` with on-demand `Ahora` / `24h` / `Flota` / `Reglas` views (`>= 44px` tap targets, `textContent`-only, async epoch guard).
- [x] Add `"/sparkline.js"` to `static/sw.js` `SHELL_ASSETS` and `"/load"` to `API_DENYLIST`; load `<script src="/sparkline.js"></script>` before `/settings.js` in `static/index.html`.
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py` and add `"sparkline.js"` to `tests/browser/pwa_static.py`.
- [x] GREEN: Verify `node --test tests/js/` and isolated Playwright suite (`test_load_sparkline_ui.py`, `test_settings_ia.py`, `test_status_cards.py`, `test_karaoke_harness.py`).
- [x] Commit cleanly on `feat/p132-12-sparkline-alerts-ui` (no edits to `server.py` or `conftest.py`).

## Verification Evidence

- **RED JS:** `node --test tests/js/sparkline.test.js` → failed (`MODULE_NOT_FOUND` for `static/sparkline.js`, 0/1 passed).
- **RED Playwright:** `pytest tests/browser/test_load_sparkline_ui.py` → failed (`4 failed, 1 passed, 1 error in 62.87s`; missing mode buttons + `/sparkline.js` blocked).
- **GREEN JS:**
  - `node --test tests/js/` → 1423/1424 passed before fixing `sw.js` `self` mock in `sparkline.test.js`
  - `node --test tests/js/sparkline.test.js` → **6 passed, 0 failed** (40.21ms)
- **GREEN Playwright (PN-23 sandbox):**
  - `pytest tests/browser/test_load_sparkline_ui.py tests/browser/test_settings_ia.py tests/browser/test_status_cards.py tests/browser/test_karaoke_harness.py` → **35 passed in 19.89s** (`blocked_requests` clean).

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-25):** Started Lane S implementation inside sibling worktree from `261c976c`. C2 hard rule active: do NOT edit `server.py` until lead releases Lane B for the single `_VERSIONED_REFS` line.
- **L3 (2026-12-25):** Added `"sparkline.js"` to `tests/browser/pwa_static.py` (shared harness allowlist; `conftest.py` untouched). All 35 Playwright checks passed in 19.89s. Ready for Lane B release to add `('src="/sparkline.js"', 'src="/sparkline.js?v={v}"')` to `server.py` `_VERSIONED_REFS`.
