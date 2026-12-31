# P132-64 — Cache watch UI: toggle por pane + lista en Ajustes

- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-64-cache-watch-ui`
- **Branch:** `feat/p132-64-cache-watch-ui`
- **Base:** `main` @ `5380b8e0`
- **Lane:** S (`static/` exclusive; ZERO edits to `server.py`, `sw.js`, `tests/browser/conftest.py`, `ROADMAP.md`)

## Specs
- **S1:** (Playwright) toggle de cache watch visible SOLO con pane vivo (oculto sin pane activo); tap envía `POST /push/cache-watch` y actualiza `aria-pressed`.
- **S2:** estado correcto tras recargar (persistencia server-side vía `GET /push/cache-watch`, sin `localStorage` como fuente de verdad).
- **S3:** lista de panes vigilados visible en la tarjeta push de Ajustes (`textContent`-only) con botón quitar funcional y estado vacío/error honesto.
- **S4:** cero tráfico en boot (`blocked_requests` limpio), targets `>= 44px` y sin overflow en `390×844` y `1280×800`, y `EXPECTED_DIGESTS` re-pineados.

## On-demand sync note (S2 + S4)
To preserve ZERO boot-time traffic (`blocked_requests` clean in `tests/browser/conftest.py`), `/push/cache-watch` is NEVER fetched on initial page load. State syncs from the server on demand when:
1. Settings opens (`pushUI.refresh()` calls `GET /push/cache-watch` alongside `GET /push/snooze`), updating both the `#push-box` list and `#cache-watch-btn`'s `aria-pressed` via `onCacheWatchChange`.
2. The user taps `#cache-watch-btn` before Settings has synced: it first fetches `GET /push/cache-watch` to read true server state, then sends `POST /push/cache-watch {"pane_id", "watched": !serverWatched, "label"}`.
No `localStorage` key is used as a source of truth for cache watch state.

## Tasks
- [x] Inspect brief, `_COMMON.md`, research doc, backend contract (`server.py`, `webpush/cache_watch.py`, `webpush/service.py`), and existing tests.
- [x] Write RED tests: `tests/js/push-cache-watch.test.js` and `tests/browser/test_cache_watch_ui.py`.
- [x] Implement cache-watch UI in `static/push.js`, `static/app.js`, `static/index.html`, `static/i18n/{es,en}.js`.
- [x] Update mocks in `tests/browser/test_push_card.py` and `tests/browser/test_push_snooze_ui.py` (and `tests/js/push.test.js` call list assertions).
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Verify GREEN: `node --test tests/js/` and isolated Playwright suite (`test_cache_watch_ui.py`, `test_push_snooze_ui.py`, `test_push_card.py`, `test_settings_ia.py`, `test_karaoke_harness.py`).
- [ ] Commit cleanly on `feat/p132-64-cache-watch-ui`.

## Verification Evidence
- **RED:** `node --test tests/js/push-cache-watch.test.js` → exit 1 (`0 pass / 4 fail`: missing `/push/cache-watch` fetch, missing `.push-watch-label` rows, `ui.setCacheWatch is not a function`, stale GET guard not issued).
- **GREEN (intermediate catch):** `node --test tests/js/` caught `tests/js/static-css-pins.test.js` (`expected 9 var(--panel-2...) usages, found 10`); replaced `var(--panel-2, var(--chip-bg))` with `var(--chip-bg)` on `#cache-watch-btn[aria-pressed="true"]` and re-pinned `/` digest.
- **GREEN (JS):** `node --test tests/js/` → exit 0 (`1440 pass / 0 fail`).
- **GREEN (Playwright, isolated PN-23 `SANDBOX`):**
  `pytest tests/browser/test_cache_watch_ui.py tests/browser/test_push_snooze_ui.py tests/browser/test_push_card.py tests/browser/test_settings_ia.py tests/browser/test_karaoke_harness.py`
  → exit 0 (`43 passed in 33.86s`, `blocked_requests` clean).
- **Verifier:** pending (independent read-only UI/Playwright verification to be run by lead).

## Log
- **L1 (2026-12-19):** Operator approved `parity-132` and all 28 defaults (`Q1–Q28`).
- **L2 (2026-12-31):** Verified backend contract on base `5380b8e0`:
  - `GET /push/cache-watch` → `{"panes": [{"pane_id", "label", "last_seen_ms", "last_sent_ms"}], "global_enabled": bool}`
  - `POST /push/cache-watch` body `{"pane_id", "watched", "label"?}` → `{"pane_id", "watched", "panes", "global_enabled"}`
  - Confirmed `test_settings_ia.py` is unaffected when `conftest.py` keeps `/push/key` `enabled: false` because `pushUI.refresh()` returns early when `!info.enabled`.
- **L3 (2026-12-31):** Implemented `#cache-watch-btn` in `<header>` (hidden unless `viewed && herdEntry(viewed)`), `.push-watch` subsection inside `#push-box` (`textContent`-only, `watchRevision` race guard + busy guard, inline `role="alert"` error preserving state), `i18n/{es,en}.js` keys, and re-pinned `EXPECTED_DIGESTS`. All JS (1440/1440) and Playwright (43/43) tests green.
