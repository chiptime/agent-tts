# P132-14b — `POST /pane/upload` route (wires `uploads.py`, P132-14a integrated)

- Objective: expose `uploads.py` over HTTP (route + access rule + audit + TTL sweep), no duplicated logic.
- Branch: `feat/p132-14b-upload-route` (base `main` @ `55f628b4`) · delivery: single branch, no push/merge.
- Test runner: `cd hosts/herdr/brain && ./.venv/bin/python -m pytest` under the PN-23 `SANDBOX` wrapper.
- Surface: `server.py` (route + sweep wiring only), `access.py` (one `_WRITE_RULES` entry), `audit.py` (closed-set metadata keys only), `tests/test_pane_upload_route.py` (new), `tests/test_access.py` (additive).

## Specs

- **S1:** Un body >10 MB (o el tope configurado) produce 413 ANTES de bufferar (test con `Content-Length` declarado; el handler no lee el cuerpo).
- **S2:** Los magic bytes mandan sobre el `Content-Type`/nombre del cliente (png renombrado `.txt` se guarda `.png`; texto con nombre `.png` se rechaza) — verificado a través de la ruta.
- **S3:** El fichero cae en `<state_dir>/uploads` con modo 0700 y nombre saneado construido por el servidor (sin caracteres del pane/cliente); la respuesta devuelve esa ruta; el guardado se ejecuta en un thread (test que lo observa).
- **S4:** Sin dispositivo emparejado / sin Origin la ruta es 401/403 (test de ruta + `access.py`).
- **S5:** Cada subida deja evento `upload` en la auditoría, sin nombre original ni contenido.
- **S6:** El sweep borra un fichero con mtime > TTL (reloj/fs inyectados) y un fallo del sweep no tumba el servidor; rutas existentes sin regresión (`tests/test_access.py` + `tests/test_pane_*` verdes).

Brief extras (Goal 1-7) folded into the specs above: multipart field `file` + form field `pane_id`; no-`Content-Length` bodies are cut at the cap (`HERDR_BRAIN_MAX_UPLOAD_MB` reused from `uploads.max_upload_bytes`); typed `UploadError` -> honest HTTP with fixed messages (no echo of client filename, content or server paths).

## Decisions (in-scope, mine)

- D1: `pane_id` is a multipart form field (the existing `/pane/*` writes carry it in the body). The handler declares NO `File(...)` parameter: FastAPI would parse (spool) the whole body before the handler runs, defeating S1. The handler checks `Content-Length` first, then streams the body through Starlette's `MultiPartParser` over a byte-capped stream.
- D2: Wire cap = file cap + `MULTIPART_OVERHEAD_BYTES` (64 KiB framing slack, the module's documented opt-in). The hard file cap stays in `save_upload` (413).
- D3: Remote crew panes (`<host>:<pane>` routed to a peer) -> 422: the file would land on the lead, where the remote agent cannot read it. Honest refusal, nothing saved.
- D4: Audit detail = `{outcome, bytes, ext, mime}`; `ext`/`mime` (closed allow-list sets) added to `METADATA_KEYS` so they survive `audit_content=none`. Refusals are audited too (`outcome` = too_large / unsupported_type / invalid / unknown_pane / remote_pane / error).
- D5: Sweep = boot pass in `create_app` + a throttled (1 h) watcher cycle job (existing `attach_cycle_job` pattern); failure is logged, never raised.

## Tasks

- [x] T1 (S1,S2,S3,S5) route + tests · route: inline · RED observed (29 failed/5 passed: route 405) -> GREEN (34 passed) · commit: see below
- [x] T2 (S4) `access.py` rule + `test_access.py` cases · route: inline · commit: same unit as T1/T3
- [x] T3 (S6) sweep wiring + tests · route: inline · commit: same unit as T1/T2
- [x] T4 verification · inline: focused 34 route + access + audit green; Unit/API full 6886 passed / 2 skipped; differential vs `main` @ 55f628b4 (reply, keys, stop, receipts, GET/DELETE /sent, /transcribe) byte-identical

Route declaration: all inline (no Writer trigger: one unit, ~700 lines incl. tests, no parallel units). Verifier: pending (independent verifier worker to be dispatched by the lead). Risk: item 2 (security: new write route behind device+Origin gate), item 1 (persisted files in state dir).

## Log

- L1 (2026-12-19): operator approved `parity-132` and all 28 defaults Q1-Q28; Lote 5 authorized 2026-12-20 (start now, no plan approval in the tab).
