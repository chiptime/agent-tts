# P132-31 — Rutas CRUD tab/pane close + rename con auditoría y write-gate

- **Branch:** `feat/p132-31-mux-crud-routes` (base `main` @ `b71c1590`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-31-mux-crud-routes`
- **Scope:** `server.py`, `access.py`, `audit.py`, `tools.py`, `tests/test_mux_crud_routes.py`, `tests/test_access.py` (ZERO `static/` edits)

## Specs (verbatim from `briefs/P132-31.md`)

- **S1:** las 4 rutas (`POST /tab/{id}/{close,rename}`, `POST /pane/{id}/{close,rename}`) están en `access.py` `_WRITE_RULES`; sin token/Origin devuelven 401/403 (y métodos GET/PUT/DELETE devuelven 405/no ejecutan).
- **S2:** auditoría (`tab.close`, `tab.rename`, `pane.close`, `pane.rename`) registra `outcome`, `device` y longitudes (`chars`), NUNCA contenido de `label` ni IDs no resueltos con forma de secreto (verificado bajo `audit_content="none"`).
- **S3:** `POST /tab/{id}/rename` rechaza `label` vacío/whitespace/`null` con 422 (sin echo de secretos/input); `POST /pane/{id}/rename` acepta `label: null` para limpiar y rechaza tipos/control chars inválidos con 422.
- **S4:** cerrar tab o pane inexistente devuelve 404 idempotente; capability no soportada por el mux devuelve rechazo honesto (sin 500 ni traceback).
- **S5:** tras `close`, la fila desaparece inmediatamente del siguiente `GET /herd` / listing sin recargar; ejecución off-event-loop (`asyncio.to_thread`); RED → GREEN observado y suite Unit/API aislada en verde bajo PN-23 `SANDBOX`.

## Tasks

- [x] Read brief, `_COMMON.md`, mux protocol/composite/adapters, `server.py`, `access.py`, `audit.py`, `tools.py`
- [x] RED: add failing tests in `tests/test_mux_crud_routes.py` and `tests/test_access.py` (`43 failed, 31 passed`)
- [x] GREEN: update `audit.py`, `access.py`, `tools.py`, `server.py`
- [x] Verify focused suite + full Unit/API suite under PN-23 `SANDBOX`
- [x] Commit cleanly on `feat/p132-31-mux-crud-routes`

## Verification

- **Focused (RED):** `tests/test_mux_crud_routes.py tests/test_access.py` → `43 failed, 31 passed in 4.93s`
- **Focused (GREEN):** `tests/test_mux_crud_routes.py tests/test_mux_crud.py tests/test_access.py` → `147 passed in 5.83s`
- **Full Unit/API (PN-23 SANDBOX):** `tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` → `7359 passed, 2 skipped, 1 warning in 253.37s (0:04:13)`
- **Independent verifier:** verifier pending

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all 28 defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Read `mux/protocol.py` and adapters: `rename_pane(pane_id, label: str)` rejects empty/whitespace label across all three adapters (`herdr.py` raises `HerdrError`, `tmux.py`/`zellij.py` raise `MuxRefusal("refused", ...)`), and passing `None` to tmux/zellij would pass `None` to `subprocess.run`. Therefore `POST /pane/{pane_id}/rename` accepts `{"label": null}` as valid input (not 422), passes `""` to `rename_pane`, returns `200` if the mux accepts it, and maps adapter refusal (`unsupported`/`refused`) to honest HTTP `501` (`detail="clear_unsupported"`) without 500/traceback.
- **L3 (2026-12-21):** Focused suite (`147 passed`) and full isolated Unit/API suite (`7359 passed, 2 skipped, 1 warning`) green under PN-23 `SANDBOX`. Note: on `GET` to `/tab/{id}/{close,rename}` or `/pane/{id}/{close,rename}`, Starlette's root `StaticFiles` mount returns `404` (never executes); `PUT`/`DELETE` return `405`.
