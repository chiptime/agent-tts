# P132-10 — Carga de flota: handler crew `load` + `GET /load/census`

- **Branch:** `feat/p132-10-load-census` (base `34bb4d77`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-10-load-census`
- **Lane:** B (`server.py` exclusive, ZERO edits to `static/`, `crew/tls.py`, `crew/auth.py`, `crew/gates.py`)

## Specs (quoted verbatim from P132-10 brief)
- **S1:** handler peer `GET /crew/v1/load` responde snapshot + history propios (mock), NO toca nada local del lead, y exige auth mTLS + crew secret fail-closed.
- **S2:** lead agrega con peer caído → `{state: "unreachable"}` explícito (nunca desaparece ni se omite; sin filtrar `url`/`cert_sha256_pin`/hash de secreto).
- **S3:** backoff `PeerHealth` respeta `retry_after` (2.ª llamada dentro de la ventana = 0 intentos de red en mock).
- **S4:** strings de payload enmascarados con `mask_text` (incluyendo host/mount/iface/strings remotos).
- **S5:** solo-host → `machines` contiene la fila local única; `GET /load/census` es device-gated (nunca exempt) y corre fuera del event loop (`asyncio.to_thread`).
- **S6:** fallo aislado del handler `load` NO degrada `/herd` ni `/crew/v1/*` existentes (suite crew verde).

## Tasks
- [x] Write RED tests in `tests/test_load_census.py` and `tests/test_access.py`
- [x] Observe RED (`22 failed in 2.15s`)
- [x] Implement `crew/load_surface.py` (peer payload builder, recursive masking, `collect_load_census`)
- [x] Add `load` handler key and `GET /crew/v1/load` route to `crew/service.py`
- [x] Add `CrewClient.load(...)` to `crew/client.py`
- [x] Wire `_h_load` and `GET /load/census` in `server.py` (device-gated read, manual `hours` 422 validation, `asyncio.to_thread`)
- [x] Verify focused suite + full Unit/API suite GREEN under PN-23 SANDBOX
- [x] Commit cleanly on `feat/p132-10-load-census`

## Verification Evidence
- **RED:** `pytest tests/test_load_census.py -q` → `22 failed in 2.15s`
- **Focused suite (GREEN):** `pytest tests/test_load_census.py tests/test_loadmon.py tests/test_crew_service.py tests/test_crew_census.py tests/test_crew_sweep.py tests/test_crew_integration.py tests/test_crew_status_routes.py tests/test_access.py -q` → `263 passed in 11.61s`
- **Full Unit/API suite (GREEN):** `pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q` → `7469 passed, 2 skipped, 1 warning in 284.55s`

## Log
- L1: Operator approved `parity-132` defaults on 2026-12-19.
- L2: Dispatched P132-10 on `feat/p132-10-load-census` @ `34bb4d77`.
- L3: Initial RED run hit `/tmp` 100% full (16G tmpfs used by stale external dirs); resumed after parent cleared `/tmp`.
- L4: Observed RED (`22 failed in 2.15s`), implemented `crew/load_surface.py`, `crew/service.py`, `crew/client.py`, and `server.py`, fixed two test helper issues in `tests/test_load_census.py`, verified focused (`263 passed`) and full Unit/API (`7469 passed, 2 skipped, 1 warning`) green.
- L5: Verifier pending (independent read-only security verification to be run by lead).
