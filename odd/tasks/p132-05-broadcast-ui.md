# P132-05 — Broadcast sheet with count-confirmation step

- **Branch:** `feat/p132-05-broadcast-ui` (base `5377dbdf`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-05-broadcast-ui`
- **Source:** `odd/roadmaps/parity-132/briefs/P132-05.md`, `odd/roadmaps/parity-audit-132/research/A132-06-walky-crew.md` (§C.2 `WalkyBroadcastSheet`, §D U5, Q21)

## Specs
- **S1:** (Playwright) texto + destino → botón dice «Enviar» → tap muestra pregunta con conteo EXACTO del `who` mock («¿Enviar a 3 agentes en 2 máquinas?») → Atrás devuelve sin POST; Enviar POSTea una sola vez.
- **S2:** la línea de alcance está SIEMPRE presente (cambio de `who` o destino no mueve el botón).
- **S3:** recibos por destino visibles con estado legible (`textContent` únicamente, sin HTML injection) + aviso honesto de hosts `unreachable`.
- **S4:** foco inicial en «Atrás» al entrar en el paso de confirmación (teclado).
- **S5:** sin conexión / fallo de red o 4xx/5xx → error honesto con el texto del borrador conservado para reintento; cero tráfico en boot (`blocked_requests` limpio); targets `≥44px` en `390×844` y `1280×800`; `EXPECTED_DIGESTS` re-pineados.

## Tasks
- [x] Add pure broadcast helpers (`parseWho`, `broadcastSummary`, `formatBroadcastCount`, `receiptHostOf`) and `#walky-broadcast` DOM wiring in `static/walky.js`.
- [x] Add `#walky-bcast-open` header trigger and `#walky-broadcast` sheet markup + CSS in `static/index.html`.
- [x] Wire Escape and `popstate` priority for `#walky-broadcast` in `static/app.js`.
- [x] Add synchronized `walky.bcast_*` keys in `static/i18n/es.js` and `static/i18n/en.js`.
- [x] Write RED → GREEN JS unit tests (`tests/js/walky-broadcast.test.js`) and Playwright browser tests (`tests/browser/test_walky_broadcast_ui.py`).
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Verify JS tests and isolated Playwright suites (`test_walky_broadcast_ui.py`, `test_walky_ui.py`, `test_karaoke_harness.py`).

## Log
- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Implementation started on `feat/p132-05-broadcast-ui` from base `5377dbdf`. Inspected `walky.js`, `index.html`, `app.js`, `i18n/{es,en}.js`, `server.py` (`GET /msg/who`, `POST /msg/broadcast`), `walky/service.py`, `walky/federation.py`, `test_walky_ui.py`, `walky-ui.test.js`, and `test_karaoke_harness.py`.
- **L3 (2026-12-21):** RED observed before implementation: `node --test tests/js/walky-broadcast.test.js` → 8 failed / 0 passed; isolated Playwright `test_s1_s4_confirm_exact_count_back_focus_and_single_post` → failed with `TimeoutError` waiting for `#walky-bcast-open`.
- **L4 (2026-12-21):** Implemented `#walky-broadcast` across allowed edit surfaces only (`walky.js`, `index.html`, `app.js`, `i18n/es.js`, `i18n/en.js`), re-pinned `EXPECTED_DIGESTS` in `test_karaoke_harness.py`.
- **L5 (2026-12-21):** GREEN verified under isolated `/tmp/pXXXXXX` sandboxes:
  - `node --test tests/js/` → 1414 passed, 0 failed (3.17s).
  - `./.venv/bin/python -m pytest tests/browser/test_walky_broadcast_ui.py tests/browser/test_walky_ui.py tests/browser/test_karaoke_harness.py` → 48 passed in 54.81s.
  - Independent read-only verifier pending (owned by lead).
