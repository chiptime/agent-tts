# P132-29 — Proxy Crew de workspace (`/crew/v1/workspace/{tree,file,changes,image}`)

- **Lane:** B (`server.py` exclusive — zero edits to `static/`, `crew/tls.py`, `crew/auth.py`, `crew/gates.py`)
- **Branch:** `feat/p132-29-crew-workspace-proxy` (base `59691a8d`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-29-crew-workspace-proxy`
- **Status:** done

## Specs
(Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-29.md`.)

- **S1:** lead con peer enrolado → `/workspace/{tree,file,changes,image}?pane_id=<host>:<pane>` devuelve el árbol/fichero/diff/imagen REAL del miembro (fixture de dos brains en proceso).
- **S2:** sin roster o peer no enrolado → rechazo fail-closed actual (nunca fallback al workspace local).
- **S3:** secreto incorrecto en el miembro → 401/403 y el lead lo mapea a error 4xx/502 coherente sin filtrar secretos ni caer a local.
- **S4:** diff y contenido de fichero proxificados salen enmascarados por el lead (`mask_text` incluyendo PEM multilínea incluso si el miembro no enmascaró).
- **S5:** imagen proxificada re-verificada (magic bytes, no SVG, cap 16 MiB) y servida con los 5 headers de seguridad fijados por el lead.
- **S6:** lectura proxificada (éxito o fallo de transporte) NO escribe ninguna línea en `audit.log` (`T3-fu` intacto); `/workspace/search` y `/workspace/exist` siguen local-only (Q15); llamadas remotas corren con `asyncio.to_thread`.

## Tasks
- [x] Read brief, `_COMMON.md`, `A132-04-files-git.md`, and existing crew/workspace code.
- [x] Write `tests/test_crew_workspace_proxy.py` covering `S1..S6` and verify RED.
- [x] Extend `crew/service.py` with `workspace_{tree,file,changes,image}` routes and `HANDLER_KEYS`.
- [x] Extend `crew/client.py` with `workspace_{tree,file,changes,image}` client methods.
- [x] Wire peer-side local-only handlers and lead-side defense-in-depth proxying in `server.py`.
- [x] Verify GREEN on focused tests and full isolated Unit/API suite.
- [x] Commit cleanly on `feat/p132-29-crew-workspace-proxy`.

## Verification Evidence
- **Focused suite:** `188 passed in 8.99s` (`test_crew_workspace_proxy.py`, `test_crew_service.py`, `test_crew_integration.py`, `test_workspace_image.py`, `test_workspace_routes.py`, `test_workspace_exist_route.py`, `test_access.py`).
- **Full isolated Unit/API suite (PN-23 SANDBOX):** `3 failed, 7548 passed, 2 skipped, 2 warnings in 276.14s (0:04:36)`.
  - All 3 failures are pre-existing date-sensitivity in `tests/test_sent_log.py` (`TS = "2026-12-19T10:00:00+00:00"` pruned by 7-day retention on `2026-12-31`): `TestEntryIdEncoding::test_read_ids_follow_the_encoding_of_the_stored_fields`, `TestSentLogDuplicatesAndPreservation::test_identical_rows_share_an_id_and_delete_removes_exactly_one`, `TestSentEntryRoutes::test_duplicate_rows_delete_one_per_request`. Unrelated to P132-29.

## Log
- L1 (2026-12-19): Operator approved `parity-132` and defaults `Q1–Q28` (including Q15: no `/workspace/search` in v1 crew proxy).
- L2 (2026-12-26): Starting P132-29 implementation on `feat/p132-29-crew-workspace-proxy` from `59691a8d`.
- L3 (2026-12-31): Resumed after restart; verified all 5 files inside Allowed Edit Surface (`crew/client.py`, `crew/service.py`, `server.py`, `tests/test_crew_workspace_proxy.py`, `odd/tasks/p132-29-crew-workspace-proxy.md`). Focused suite green (188/188). Full Unit/API suite 7548 passed, 3 pre-existing `test_sent_log.py` retention-date failures. Committed on `feat/p132-29-crew-workspace-proxy`.
