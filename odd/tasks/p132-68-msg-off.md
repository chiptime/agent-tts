# P132-68 — `POST /msg/off`: per-pane walky silencing

- **Milestone:** `P132-68`
- **Branch:** `feat/p132-68-msg-off` (base `main` @ `5377dbdf`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-68-msg-off`
- **Risk:** `persisted data` (`off.json`), `audit`, `security`
- **Source:** `odd/roadmaps/parity-audit-132/research/A132-06-walky-crew.md` (§C.1 `POST /msg/off`, §D U6)

## Specs

- **S1:** `off` activo → `tick()` NO tipa mensajes de agente (`mock mux` assert 0 llamadas `pane_run`) y los mueve a `waiting_in_inbox`; mensajes del operador (`from_kind="operator"`) SÍ se tipan.
- **S2:** `off` desactivado (`off=False`) restaura el tipado con comportamiento base idéntico byte a byte (test diferencial con/sin `off.json`).
- **S3:** archivo `off.json` corrupto → warning honesto en log (sin `exc_info=True` ni fuga de secretos/rutas), comportamiento = `on` en lectura (sin sobrescribir el archivo), y escritura `POST /msg/off` rechaza con 500 sin borrarlo.
- **S4:** el flag sobrevive reinicio del servicio (persistencia real en `<state_dir>/messages/off.json` con permisos `0600` y reemplazo atómico).
- **S5:** audit `msg.off` con `device` y `pane_id` validado (sobrevive `audit_content="none"`), `_WRITE_RULES` (Origin + device gate), validación JSON manual sin eco 422 (incluidas claves extra y `off` no-booleano), y ejecución con `asyncio.to_thread`.

## Tasks

- [x] Write failing tests (RED) in `hosts/herdr/brain/tests/test_walky_off.py` and `hosts/herdr/brain/tests/test_access.py`
- [x] Implement `OffStore` in `hosts/herdr/brain/src/herdr_brain/walky/off.py` (`0700` dir, `0600` file, `flock`, atomic replace, stat refresh, fail-honest corrupt handling)
- [x] Implement `is_off`, `set_off`, and `_tick_locked` silencing gate in `hosts/herdr/brain/src/herdr_brain/walky/service.py`
- [x] Register `POST /msg/off` in `hosts/herdr/brain/src/herdr_brain/access.py` `_WRITE_RULES`
- [x] Add `POST /msg/off` (manual JSON validation, C5 zero echo, C8 `asyncio.to_thread`) and read-only device-gated `GET /msg/off?pane_id=...` (manual validation, C5 zero echo, no mutation of `off.json`/`ledger.json`) in `hosts/herdr/brain/src/herdr_brain/server.py`, leaving `GET /msg/pane` and `GET /msg/inbox` response shapes untouched
- [x] Verify focused tests and full isolated Unit/API suite (`143 passed` focused; `7446 passed, 2 skipped, 2 warnings` full Unit/API)

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all 28 defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Task file created before source changes. Identified exact-dict assertion in `hosts/herdr/brain/tests/test_msg_routes.py:295` (`assert resp.json() == {"pane_id": "w9:nobody", "messages": []}`), which is outside the Allowed Edit Surface and conflicts with adding `"off"` to `GET /msg/pane`. Preserved `tests/test_msg_routes.py` untouched.
- **L3 (2026-12-21):** RED observed (`ModuleNotFoundError: No module named 'herdr_brain.walky.off'`). Implemented `walky/off.py`, `walky/service.py`, `access.py`, and `server.py`. `tests/test_walky_off.py`: 27 passed in 2.20s. Focused suite: 136 passed, 1 failed (`tests/test_msg_routes.py::TestPaneLog::test_unknown_pane_is_an_honest_empty_list`). Full Unit/API suite: 7439 passed, 2 skipped, 1 warning, 1 failed (same single assertion) in 364.80s.
- **L4 (2026-12-21):** Decision approved — reverted additive `"off"` from both `GET /msg/pane` and `GET /msg/inbox` so existing exact-dict assertions (`tests/test_msg_routes.py:295`) stay untouched and green; exposed dedicated read-only device-gated `GET /msg/off?pane_id=...` returning `{"pane_id": pane_id, "off": msg_service_.is_off(pane_id)}` with manual validation (422 fixed detail `"invalid pane_id"`, zero echo, no `max_length` Pydantic echo), 503 if `msg_service_` unavailable, and zero disk mutation. Added `("GET", "/msg/off")` exemption assertion in `tests/test_access.py` and updated `tests/test_walky_off.py` (33 tests).
- **L5 (2026-12-21):** Final GREEN verification under PN-23 `SANDBOX` (`setsid -w`): focused suite `143 passed in 8.40s` (`test_walky_off.py`, `test_msg_routes.py`, `test_walky_delivery.py`, `test_walky_pane_log.py`, `test_walky_broadcast.py`, `test_walky_federation.py`, `test_access.py`); full Unit/API suite `7446 passed, 2 skipped, 2 warnings in 374.03s (0:06:14)` — 0 failures.
