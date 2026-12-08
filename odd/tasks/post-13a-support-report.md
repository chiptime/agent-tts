# POST-13 Fase A — Backend de reporte de problemas (`GET /support/report`)

**Objective:** compose a local, ready-to-copy problem report (build stamp, herd/pane
status, recent errors/failed receipts/audit events) behind a read-gated
`GET /support/report?pane_id=` route, everything masked (C1) before truncating and
before returning. Nothing ever leaves the machine. Doc 13 §12, fleet `parity-post`
worker `supreport`.
**Branch:** `feat/post-13a-support-report` (base `c3225fd`) · **Delivery:** one
work-unit commit, then lead launches the independent verifier — **verified**:
supreport-v **PASS S1-S5** (2026-12-08, see L4).
**Test runner:** from `hosts/herdr/brain/`: `uv run --extra dev python -m pytest
tests/test_support_report.py` (focused), C4 = `uv run --extra dev python -m pytest
tests/ --ignore=tests/browser --ignore=tests/e2e` + `uv run --extra dev ruff check
src/ tests/` (separate processes; known baseline: 14 env-dependent failures in
doctor/launcher/resolve/systemd tests).

## Specs

- **S1** — "Nuevo `hosts/herdr/brain/src/herdr_brain/support_report.py` + ruta
  `GET /support/report` (opcional `?pane_id=`) en `server.py` (ruta read protegida
  por pairing existente, sin tocar `access.py`)."
- **S2** — "Compone informe local listo para copiar manualmente a un issue (JAMAIS
  envia/publica nada por red): build-stamp/version/timestamp/plataforma, resumen
  del herd/panes (sin transcripts enteros), ultimos errores/recibos fallidos/
  eventos audit del pane (acotado), y bloque texto/markdown copiable."
- **S3** — "TODO pasado por `secrets_mask.py` ANTES de truncar y ANTES de devolver
  (C1, incluyendo PEM multilinea)."
- **S4** — Approved operator defaults (2026-12-08, "dale"): (a) honor the global
  `HERDR_BRAIN_SECRET_MASKING=off` opt-out but expose `"masking_active": false`
  visibly in the report; (b) unknown `pane_id` → 200 with empty sections, never
  404; (c) the "3 failed sends" counter is PWA-side (Fase B), NOT in this backend;
  (d) no `tasks`/Notion local task — the fleet ROADMAP is the tracker.
- **S5** — Owns zone: "`support_report.py`, enganche minimo `GET /support/report`
  en `server.py` (sin tocar `devices_revoke`, `pairing` ni middleware),
  `odd/tasks/post-13a-support-report.md`, `tests/test_support_report.py`.
  PROHIBIDO editar `ROADMAP.md`, `static/`, `access.py`, `pairing.py`, `webpush/`,
  `ops_cli.py`, `dialogs/`."

## Tasks

- **T1** — Feature document + Engram mirror · S5 · inline · ✅ (doc committed with the feature)
- **T2** — `tests/test_support_report.py` RED → `support_report.py` +
  `server.py` hook GREEN (masking C1, bounds, empty sections, gate) ·
  S1-S4 · inline · ✅ RED observed (collection ImportError) → GREEN
  **25/25** (`uv run --extra dev python -m pytest
  tests/test_support_report.py -q`)
- **T3** — C4 separate: full unit/API suite + ruff clean · S1-S5 · inline ·
  ✅ suite **5245 passed / 1 failed** (the 1 failure,
  `test_an_accepted_encoded_query_token_is_redacted`, is pre-existing on
  base `c3225fd` — verified via `git stash` differential, root cause
  `KeyError: 'raw_path'` in `uvicorn/protocols/utils.py`, unrelated to
  this diff); ruff advisory (E4/E7/E9/F on the two new files) **All
  checks passed**
- **T4** — Clean work-unit commit + fleet report to lead · S5 · inline ·
  ✅ commit recorded below

## Log

- **L1** (2026-12-08, verbatim): "[herdr-fleet parity-post -> supreport] Hito
  **POST-13 Fase A (Backend de reporte de problemas — `GET /support/report?pane_id=`,
  doc 13 `#12`)** en worktree `/home/bruno/Code/personal/agent-tts-worktrees/
  post-13a-support-report`, rama `feat/post-13a-support-report` (base `c3225fd`).
  Alcance (100% backend — Fase B PWA ira tras POST-11, NO toques `static/`)...
  Flujo: 1) Investiga primero en solo lectura y presenta al operador... 2) Tras
  aprobacion del operador, implementa con ODD/TDD, corre C4 separado y reporta
  `--kind blocker` con tu commit limpio para que el lead lance `verifier`."
- **L2** (2026-12-08): Operator approved the compact proposal and all four
  defaults with "dale" (S4 records them). Design confirmed against read-only
  investigation: data sources `receipt_store.list()` (already masks detail),
  `send_tracker.snapshot()` (state/elapsed/error), `tools.herd()` (never raises,
  already masks title/cwd), `audit.log` JSONL tail filtered by pane (AuditLog has
  no read API — file tail read, corrupt lines skipped), `build` from
  `resolve_version()`.
- **L3** (2026-12-08, verification evidence): focused 25/25; full unit/API
  suite 5245 passed / 1 pre-existing failure (not in this diff, fails
  identically on stashed base); ruff advisory clean. Owned-zone check:
  only `support_report.py` (new), `server.py` (import + one GET route,
  nothing else touched), `tests/test_support_report.py` (new),
  `odd/tasks/post-13a-support-report.md` (new). No edits to `access.py`,
  `pairing.py`, `static/`, `webpush/`, `ops_cli.py`, `dialogs/`,
  `ROADMAP.md`.
- **L4** (2026-12-08, final verdict — lead's independent verifier
  `supreport-v`, read-only on `8ee661b`): **PASS S1-S5, zero blockers**
  (48/48 in test_support_report + test_access + test_audit_routes +
  16/16 adversarial probes: poisoned-socket 0 egress, PEM crossing the
  200/12k cuts with 0 leaked bytes, ruff E4/E7/E9/F clean). Non-blocking
  advisory, kept for Fase B: the JSON `pane_id` field echoes the raw
  query param while `report_md` masks it (ids stay exact by design, like
  the herd; a Fase B card may want the echoed id masked too). Feature
  closed as `ready` for integration; Fase B (PWA card + 3-failure
  counter) remains for the post-POST-11 PWA batch.
