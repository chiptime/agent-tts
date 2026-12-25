# P132-61 — Tarjeta «No molestar» (Snooze/DND) en Ajustes

- **Branch:** `feat/p132-61-snooze-ui` (base `main` @ `970587fa`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-61-snooze-ui`
- **Lane:** S (`static/` exclusive; ZERO edits to `server.py`, `sw.js`, `tests/browser/conftest.py`, `ROADMAP.md`)

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-61.md`:

- **S1:** (Playwright) presets 30 m / 1 h / 4 h envían `POST /push/snooze`, muestran deadline visible (`role="status"`) y el control pasa a «Reanudar».
- **S2:** «Reanudar» envía `POST /push/snooze {"until": null}` y vuelve a presets.
- **S3:** deadline visible tras recargar la página y reabrir Ajustes (persistencia server-side vía `GET /push/snooze`, no `localStorage`).
- **S4:** fallo de red o HTTP error deja el estado anterior intacto con mensaje de error honesto inline (sin falso OK).
- **S5:** cero tráfico en boot (`blocked_requests` limpio), targets `>= 44px` en `390×844` y `1280×800`, `textContent`-only, y `EXPECTED_DIGESTS` re-pineados.

## Tasks

- [x] Read brief, `_COMMON.md`, `A132-07-auth-push.md`, `push.js`, `index.html`, `i18n/{es,en}.js`, `server.py` (`/push/snooze`), `service.py`, `test_push_card.py`, `test_settings_ia.py`, `test_karaoke_harness.py`.
- [x] Write RED tests: `tests/js/push.test.js` snooze cases + `tests/browser/test_push_snooze_ui.py` (S1..S5).
- [x] Implement GREEN: `static/push.js`, `static/index.html`, `static/i18n/{es,en}.js`.
- [x] Update `tests/browser/test_push_card.py` mock for `/push/snooze` (`test_settings_ia.py` needed zero edits).
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Run `node --test tests/js/` and isolated Playwright suite (`test_push_snooze_ui.py`, `test_push_card.py`, `test_settings_ia.py`, `test_karaoke_harness.py`).
- [x] Commit cleanly on `feat/p132-61-snooze-ui`.

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-25):** Confirmed backend contract in `server.py:6134-6186` and `webpush/service.py:240-269`: `GET /push/snooze` and `POST /push/snooze` (`{"until": int | null}`) return `{"muted_until_ms": int | null, "muted": bool}`. `pushUI.refresh()` runs ONLY inside `openSettings()` (`app.js:601`), never at boot. Fetching `GET /push/snooze` only when `GET /push/key` returns `enabled: true` avoids unnecessary traffic on bare installs without push keys (including `test_settings_ia.py`).
- **L3 (2026-12-25) RED evidence:** `node --test tests/js/push.test.js` failed all new snooze assertions (presets missing, no `GET /push/snooze`, no `POST /push/snooze`, no inline alert) before implementation.
- **L4 (2026-12-25) GREEN evidence:**
  - `node --test tests/js/`: **1434/1434 passed, 0 failed**.
  - Re-pinned `EXPECTED_DIGESTS` for `/` (`8706d263...`), `/push.js` (`ee007767...`), `/i18n/es.js` (`e5518400...`), `/i18n/en.js` (`5ba84ce2...`).
  - Isolated Playwright run: `test_push_card.py` 11/11, `test_settings_ia.py` 9/9 (zero edits to `test_settings_ia.py` or `conftest.py`), `test_karaoke_harness.py` 12/12; `test_push_snooze_ui.py` had 5/6 on first run due to `route.continue_()` instead of `route.fallback()` in `test_s4_network_abort_preserves_active_snooze_state`, fixed and re-run **6/6 passed in 6.86s** (total 38/38 green).
  - Independent verifier: **pending**.
