# P132-33b — Worktree routes & receipts (`GET /session/worktree/plan` + `POST /session/worktree`)

- **Branch:** `feat/p132-33b-worktree-routes`
- **Base:** `main` @ `9217176c`
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-33b-worktree-routes`
- **Edit surface:** `server.py`, `access.py`, `audit.py`, `tests/test_worktree_routes.py`, `tests/test_access.py`, `odd/tasks/p132-33b-worktree-routes.md` (zero `static/`, zero `worktree_service.py`, zero `ROADMAP.md`).

## Specs

- **S1:** `GET /session/worktree/plan` es 100% read-only (test con repo git fixture: cero dirs/branches creados en disco) y devuelve plan válido o motivo tipado bajo política Q18; protegido por device-gate read.
- **S2:** `POST /session/worktree` rechaza con códigos tipados (422/409): `..` enviado, symlink escape, fuera de `(a)∪(b)`, `/tmp`, dentro del repo, rama inválida, hijo existente ajeno, roots vacíos, `harness`/`workspace_id` desconocidos y cuerpo malformado (422 sin eco de secretos/valores del cliente).
- **S3:** half-done recovery por HTTP: 2ª llamada (sin receipt) sobre el mismo target+branch ya creado responde 200 con `existed: true` sin re-ejecutar `git worktree add`.
- **S4:** `request_id` idempotente vía `launch_receipts.launch_once` (namespaced para no colisionar con `/session/new`): repite la primera respuesta exitosa con una sola creación/sesión/auditoría; un fallo sigue siendo reintentable.
- **S5:** con `harness` opcional, lanza el agente dentro del checkout creado (`cwd == target`) vía `tools.create_session` (cero argv del cliente) y registra auditoría `session.worktree` (device + outcome + longitudes, sin contenido) + write-gate en `access.py`.
- **S6:** RED → GREEN observado, tests focales (`test_worktree_routes.py`, `test_worktree_service.py`, `test_access.py`) y suite Unit/API aislada en verde bajo PN-23 `SANDBOX`.

## Tasks

- [x] Read brief `P132-33b.md`, `_COMMON.md`, `worktree_service.py`, `launch_receipts.py`, `access.py`, `audit.py`, `server.py`.
- [x] Write failing tests (RED) in `tests/test_worktree_routes.py` and `tests/test_access.py`.
- [x] Observe RED (`14 failed, 22 deselected in 2.02s`).
- [x] Implement `access.py` `_WRITE_RULES`, `audit.py` `METADATA_KEYS` (`harness`), `server.py` `GET /session/worktree/plan` and `POST /session/worktree`.
- [x] Run focused tests (`test_worktree_routes.py`, `test_worktree_service.py`, `test_access.py`) → GREEN (`100 passed in 4.03s`).
- [x] Run full isolated Unit/API suite under PN-23 `SANDBOX` → GREEN (`7307 passed, 2 skipped, 1 warning in 262.85s`).
- [x] Commit cleanly on `feat/p132-33b-worktree-routes` (no AI attribution).
- [ ] Report back (`verifier pending`).

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Started `P132-33b` implementation in `/home/bruno/Code/personal/agent-tts-worktrees/p132-33b-worktree-routes` on branch `feat/p132-33b-worktree-routes` (base `9217176c`).
- **L3 (2026-12-21):** Observed RED: `14 failed, 22 deselected in 2.02s` on `tests/test_worktree_routes.py` + `tests/test_access.py -k worktree`.
- **L4 (2026-12-21):** Implemented `GET /session/worktree/plan`, `POST /session/worktree` (manual JSON validation, preflight gates, namespaced `worktree:<id>` receipts, half-done recovery, optional `tools.create_session` launch, `session.worktree` audit), `_WRITE_RULES` entry in `access.py`, and `"harness"` in `audit.py` `METADATA_KEYS`.
- **L5 (2026-12-21):** Focused tests green (`100 passed in 4.03s`); full isolated Unit/API suite green (`7307 passed, 2 skipped, 1 warning in 262.85s`). Independent read-only verifier approved S1–S6 with one C8 advisory: offload sync `worktree_service.create_worktree`, `launch_receipts.launch_once`, `tools.create_session`, and `_known_workspace` off the event loop via `asyncio.to_thread`.
- **L6 (2026-12-21):** Offloaded `_known_workspace`, `do_worktree`, and `launch_receipts.launch_once` in `session_worktree_create` via `await asyncio.to_thread(...)` (matching `save_upload` at `server.py:5209`) and added `test_create_worktree_runs_off_event_loop`.
