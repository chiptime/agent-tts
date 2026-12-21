# P132-34 — Worktree UI en `#new-sheet`

- **Branch:** `feat/p132-34-worktree-ui`
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-34-worktree-ui`
- **Base:** `main` @ `b71c1590`
- **Lane:** S (`static/` only — zero edits to `server.py`)
- **Status:** done (verifier pending)

## Specs
- **S1:** switch Worktree + plan en vivo (`>=250 ms` debounce) muestra ruta absoluta o rechazo honesto en `data-testid="new-wt-target"`.
- **S2:** botón Start (`#new-launch`) deshabilitado mientras el plan está pendiente o rechaza (jamás POSTea `/session/worktree` sabiéndolo).
- **S3:** success (`200` con `pane_id`) cierra `#new-sheet` y abre la conversación del nuevo pane (y error muestra fallo honesto conservando el texto).
- **S4:** móvil `390×844` y desktop `1280×800` sin overflow, targets interactivos ≥44px (`boundingClientRect`), `textContent` seguro, digests re-pineados y cero fetches de boot (`blocked_requests` limpio).
- **S5:** Playwright E2E del flujo completo (switch → branch → plan OK → Start → POST `/session/worktree` → nueva conversación abierta; y flujo con plan rechazado → Start bloqueado).

## Tasks
- [x] Read brief `P132-34.md`, `_COMMON.md`, and inspect `server.py` / `worktree_service.py` / `#new-sheet` code.
- [x] Write RED JS unit tests (`tests/js/worktree-ui.test.js`) and Playwright browser tests (`tests/browser/test_worktree_ui.py`).
- [x] Confirm RED on JS suite (`0/10` pass, `10` fail).
- [x] Implement Worktree UI in `static/index.html`, `static/app.js`, `static/i18n/{es,en}.js`, `static/sw.js`.
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Run full verification: `node --test tests/js/` (`1395 passed, 0 failed`) and isolated Playwright browser tests (`36 passed in 35.08s`).
- [x] Commit cleanly on `feat/p132-34-worktree-ui` (zero AI attribution).

## Log
- **L1 (2026-12-19):** Operator approved `parity-132` and all 28 defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Inspected `server.py` `GET /session/worktree/plan` and `POST /session/worktree` contracts plus `worktree_service.py` return shapes; wrote RED tests.
- **L3 (2026-12-21):** Observed RED (`node --test tests/js/worktree-ui.test.js`: 0 pass, 10 fail). Implemented Worktree UI in `static/index.html`, `static/app.js`, `static/i18n/{es,en}.js`, `static/sw.js` and re-pinned `EXPECTED_DIGESTS`.
- **L4 (2026-12-21):** GREEN: `node --test tests/js/` -> `1395 passed, 0 failed`; isolated Playwright (`test_worktree_ui.py`, `test_folder_ui.py`, `test_karaoke_harness.py`, `test_pwa_shell.py`, `test_launch_retry.py`) -> `36 passed in 35.08s`. Verifier pending.
