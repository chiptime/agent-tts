# P132-08a — Alert thresholds store: structured read + atomic TOML writer (`loadmon.py`)

Objective: add the data half of `GET/PUT /load/alerts` to `loadmon.py` (routes/audit are P132-08b).
Branch: `feat/p132-08a-alerts-store` (base `main` @ `55f628b4`). Delivery: single work unit, no push.
Test runner: `./.venv/bin/python -m pytest` from `hosts/herdr/brain` under the PN-23 sandbox wrapper.
Risk: item 1 (persisted operator TOML).

## Specs

- **S1:** La lectura devuelve exactamente las filas que `validate_alerts` acepta + issues verbatim + ruta del archivo (test con archivo mixto válido/ inválido).
- **S2:** Escribir con una fila inválida lanza error con el issue del validador y el archivo queda SIN tocar (hash SHA-256 invariante, también sin ficheros temporales residuales).
- **S3:** Escritura válida → archivo reescrito atómicamente (modo 0600, reemplazo en el mismo dir) y `AlertStore` sirve las filas nuevas sin reinicio.
- **S4:** El archivo regenerado solo contiene la tabla `[[alerts]]` documentada con cabecera Q22 visible; un archivo previo con comentarios/otras secciones queda documentado como regenerado (test que lo afirma).
- **S5:** Dos escrituras concurrentes (threads) terminan con un archivo válido y completo de una de las dos (última gana), jamás mezcla/corrupción; y el comportamiento existente de `loadmon` (suite actual) no regresa.

## Tasks

- [x] T1 (S1-S5) — RED observed (23 failed/1 passed), GREEN 24/24 + test_loadmon.py 99 passed; tests `tests/test_loadmon_alerts_store.py` RED, then `read_alert_config`, `write_alert_rows`, `AlertConfigError`, `alerts_path` in `loadmon.py`. Route: inline (≈250 lines, one unit). Commit: pending.
- [x] T2 — full Unit/API suite: 6875 passed, 2 skipped; independent verifier pending (lead).

## Log

- L1 (2026-12-19): operator approved parity-132 plan and Q1-Q28 defaults; Lote 5 authorized 2026-12-20.
