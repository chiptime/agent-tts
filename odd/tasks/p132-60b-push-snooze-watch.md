# P132-60b — Rutas Snooze/DND y Cache Watch + gates en `WebPushService`

- **Milestone:** `parity-132` / `P132-60b` (Lane B — `server.py` exclusive, ZERO edits to `static/`)
- **Branch:** `feat/p132-60b-push-snooze-watch` (base `261c976c`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-60b-push-snooze-watch`

## Specs
- **S1 (Snooze):** `POST /push/snooze {"until": now+30m}` suprime todo push siguiente y retracta la notificación viva (`kind: "cleared"`).
- **S2 (Auto-resume & restart):** pasado `until`, los pushes fluyen sin intervención; `until: null` o pasado reanuda al instante; el snooze sobrevive reinicio del servicio (`push-snooze.json` `0600`).
- **S3 (Cache Watch gate):** con lista vacía y `global_enabled=False` → 0 avisos; pane en lista → aviso único por periodo (dedupe de `CacheWarnEngine` intacto); quitar de la lista cesa los avisos; gate `global_enabled OR pane_in_list` verificado.
- **S4 (Prune & masking):** `prune_stale` elimina entradas no vistas expiradas; `label` guardado enmascarado con `mask_text`.
- **S5 (Auth & C5):** `POST /push/snooze` y `POST /push/cache-watch` en `_WRITE_RULES` (Origin + device gate, 403 sin emparejar); `GET` device-gated (nunca exempt); validación JSON manual sin eco 422 (claves extra, `watched` no-bool, `until` inválido, `pane_id` inválido); sin `exc_info=True` ni fugas en logs.
- **S6 (Audit & C8):** líneas audit `push.snooze` y `push.cache_watch` con `device` (sobreviven `audit_content="none"`, nunca auditan `pane_id` inválido ni `label` crudo) y ejecución de escrituras vía `asyncio.to_thread`.

## Tasks
- [x] Add RED tests for S1–S6 in `tests/test_push_snooze_watch.py` and `tests/test_access.py`
- [x] Wire `SnoozeStore` and `CacheWatchStore` into `WebPushService` (`service.py`)
- [x] Harden corrupt-file warnings (no path/secret leak) and non-finite `until_ms` guard in `snooze.py` / `cache_watch.py`
- [x] Register `POST /push/snooze` and `POST /push/cache-watch` in `access.py` `_WRITE_RULES`
- [x] Add `GET/POST /push/snooze` and `GET/POST /push/cache-watch` with manual C5 validation and `asyncio.to_thread` C8 offload in `server.py`
- [x] Verify focused tests GREEN and full isolated Unit/API suite GREEN
- [x] Commit cleanly on `feat/p132-60b-push-snooze-watch`

## Log
- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-25) RED:** `pytest tests/test_push_snooze_watch.py tests/test_access.py -q` → `28 failed, 60 passed in 1.39s` (`cachewarn_global_enabled` missing on `WebPushService`, `POST /push/snooze` & `POST /push/cache-watch` classified as `read` in `access.py`).
- **L3 (2026-12-25) GREEN focused:** `pytest tests/test_push_snooze_watch.py tests/test_push_routes.py tests/test_webpush*.py tests/test_access.py -q` → `208 passed in 2.90s`.
- **L4 (2026-12-25) GREEN full Unit/API:** `pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q` (short PN-23 SANDBOX) → `7498 passed, 2 skipped, 1 warning in 283.20s (0:04:43)`.
- **L5 (2026-12-25) Verifier:** independent verifier pending (lead runs read-only security verification after delivery).
