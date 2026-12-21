# P132-08b — Alert threshold routes and audit

Objective: `GET/PUT /load/alerts` over the P132-08a store/writer (`loadmon.read_alert_config` / `write_alert_rows`), write-gated and audited.
Branch: `feat/p132-08b-alert-routes` (base `main` @ `65a261d5`) · Delivery: local commits only (C9) · Runner: `./.venv/bin/python -m pytest` from `hosts/herdr/brain` under the PN-23 SANDBOX wrapper.
Brief: `odd/roadmaps/parity-132/briefs/P132-08b.md` (+ `_COMMON.md`). Allowed surface: `server.py`, `access.py`, `audit.py`, `tests/test_load_alert_routes.py`, `tests/test_access.py`, this file.

## Specs

- **S1:** GET = filas de `validate_alerts` + issues verbatim + ruta del archivo.
- **S2:** PUT con fila inválida → 422 con issue, archivo SIN tocar (hash invariante).
- **S3:** PUT válido → reescritura atómica, `AlertStore` sirve sin reinicio (mtime), audit.
- **S4:** regeneración solo tabla `[[alerts]]` documentada (Q22).
- **S5:** CLI concurrente → última escritura gana sin corrupción.

Contracts applied: C2 (additive only, no existing route changes), C5 (write gate in `access.py`, audit lengths/outcome only, `mask_text` on outbound strings), C6 (SANDBOX), C9 (no push/merge/restart).

## Tasks

- [x] T1 (S1) GET `/load/alerts` — route: inline — RED 30 failed/17 passed (404) → GREEN — commit: this feature commit
- [x] T2 (S2, S3, S4) PUT `/load/alerts` + `access.py` write rule + audit `load.alerts.write` — route: inline — RED→GREEN — commit: this feature commit
- [x] T3 (S5) concurrency (PUT vs PUT, CLI-style external replace vs PUT) — route: inline — GREEN (writer lock from P132-08a) — commit: this feature commit

## Log

- **L1 — 2026-12-19 (operator approval):** parity-132 and all 28 defaults (Q1–Q28) approved; Q22 = «Regenerar SOLO la tabla `[[alerts]]` con cabecera documentada».
- **L2 — 2026-12-20 (lead release):** lane B released for P132-08b; historical base in `_COMMON.md` overridden by the brief (`main` @ `65a261d5`).
- **L3 — 2026-12-20 (implementation):** routes in `server.py` next to `/load/history`; `PUT` added to `_WRITE_RULES` (`access.py`). `audit.py` needed no change (`outcome`/`count` already in `METADATA_KEYS`; `issues` is an int). Decisions: file path resolved from the running monitor's `AlertStore` dir (`_dir`) so GET/PUT hit the file the monitor reads, falling back to `alerts_path()`; body `{"rows": [...]}` with `extra="forbid"` and a 100-row cap; 422 `detail = {"message", "issues": [{file,row,reason}]}`; audit `load.alerts.write` detail `{outcome: written|rejected|error, count, issues}` (never row content or path); `OverflowError` from `validate_alerts` on a 400-digit int (pre-existing gap in `loadmon.py`, outside this surface) is mapped to 422 on PUT and a file-level issue on GET instead of a 500.
- **L4 — verification (PN-23 SANDBOX):** `tests/test_load_alert_routes.py tests/test_access.py`: 48 passed (was RED: 30 failed). Full Unit/API (`tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_*_live.py`): 7014 passed, 2 skipped, 1 warning in 224 s. No static files touched, so no JS/browser run. ruff is not installed in the worktree venv (not run).
- **Verdicts per S#:** S1–S5 self-checked by the tests above. Independent verifier: **pending** (Risk: item 1/2 — persisted TOML + auth write gate).

- **L5 — 2026-12-21 (verifier blocker C5, fix):** `p132-alert-v` returned REQUEST CHANGES: `PUT /load/alerts` 422 echoed the raw client value in Pydantic's `detail[].input` (unknown field, `rows` as string, 101 rows with secret paths). Fix, local to this route: `LoadAlertsWriteRequest` replaced by the dependency `load_alerts_rows` in `server.py`, which parses `request.json()` and validates the envelope by hand (dict with exactly `rows`, a list, ≤100); any refusal is ONE fixed 422 `{"message", "issues": []}` with no client value, no `input`/`ctx`. Validator issues from `loadmon` keep their verbatim reason (S2) and stay masked by `_alerts_payload`. No global 422 handler, no other route touched, `loadmon.py` untouched (400-digit int via `AlertStore` 500 on `/load` stays a known pre-existing advisory).
- **L6 — verification (PN-23 SANDBOX):** RED: new `test_c5_*` 6 failed (unknown-field, rows-as-string, too-many-rows, secret-as-key, body-is-a-list, malformed-json) / 37 passed. GREEN: `tests/test_load_alert_routes.py tests/test_access.py` 56 passed. Full Unit/API: 7022 passed, 2 skipped, 1 warning in 193 s. S1–S5, 400-digit-int 422 and unchanged-file-hash-on-rejection tests still pass. Independent recheck: **pending** (limited to C5).

Risk: item 1 (rewrites operator-persisted `load-alerts.toml`) and item 2 (new device-gated write rule/audit); no existing route or payload changed.
