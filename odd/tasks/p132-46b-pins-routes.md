# P132-46b — Pins routes and audit

Objective: wire authenticated pin operations (`GET/POST /pane/{pane_id}/pins`,
`DELETE /pane/{pane_id}/pins/{pin_id}`) to the existing `pins_store.py`, with
audit lines that carry no content. Lane B (`server.py`).
Branch: `feat/p132-46b-pins-routes` (base `main` @ `65a261d5`) · Test runner:
`./.venv/bin/python -m pytest` from `hosts/herdr/brain` with PN-23 SANDBOX
isolation. Delivery: single work unit commit on the branch (no push).

Allowed edit surface: `server.py`, `access.py`, `audit.py`,
`tests/test_pins_routes.py`, `tests/test_access.py`, this file.

## Specs

- **S1:** pin/unpin/list/del con session_key.
- **S2:** MAX 100 → el 101 es refusal (no silent-drop).
- **S3:** texto >20k truncado ANTES de guardar y ya enmascarado (secreto en pin → guardado enmascarado).
- **S4:** fichero corrupto → lista vacía, sin tocar el archivo.
- **S5:** permisos 0600/0700.
- **S6:** device-auth owner-only + audit sin contenido.

Design (assumptions, defaults of the brief/research U6):
- A pane resolves to its session through `tools.pane_info(pane_id)["session_id"]`
  (the pins key is the SESSION, not the pane). Unknown pane → 404; remote crew
  pane → 422 (pins live on the owner, fail-closed); pane with no usable session
  id → 409.
- POST/DELETE are `write` class (Origin + device gate); GET is a gated read.
- The store is `PinsStore(cfg.state_dir / "pins")` bound to the app's settings.

- Request-size guard (assumption, not in the brief): a pin body text over
  200,000 chars is a 422 before the masking pass runs; 20,001..200,000 is
  accepted and truncated by the store.
- Pin id in the DELETE path must match `^[A-Za-z0-9_-]{1,64}$` (the store's
  minted shape) so nothing else can reach the audit line.
- Route inline (one coherent unit, ~240 src + ~480 test lines): route `inline`,
  no Writer trigger reason.

## Tasks

- T1 (S6 access): `access.py` write rules `POST /pane/<id>/pins`, `DELETE
  /pane/<id>/pins/<pin>` — inline. DONE (RED: `test_pane_pins_follow_the_write_matrix`).
- T2 (S1-S5): `server.py` routes + `PinCreateRequest` + app-bound `PinsStore`
  — inline. DONE (RED: 37 failed / 16 passed over both files, routes absent).
- T3 (S6 audit): `pin.add` / `pin.remove` lines, `kind` + `pin_id` metadata keys
  in `audit.py` — inline. DONE.
- Commit: see `git log` of branch `feat/p132-46b-pins-routes` (one work unit).

## Log

- L1 (2026-12-19): operator approved `parity-132` and all 28 defaults.
- L2 (2026-12-20): lead released lane B for P132-46b (base `main` @ `65a261d5`).
- L3: RED observed first: `tests/test_pins_routes.py` + `tests/test_access.py`
  → 37 failed, 16 passed (routes 404). GREEN: 111 passed over
  `test_pins_routes`, `test_access`, `test_audit`, `test_pins_store`.
- L4: full Unit/API in isolated SANDBOX (`tests/ --ignore=tests/browser
  --ignore=tests/e2e --ignore=tests/test_mux_*_live.py`): 7019 passed, 2
  skipped, 0 failed, 200.30 s. No static files touched (no digest re-pin, no
  browser/JS run needed).
- L5: verifier pending (lead dispatches independent verification).

## Per-S# status (self-check, NOT an independent verdict)

- S1 PASS — roundtrip, newest first, idempotent unpin, duplicate item answers
  existing, pins keyed on the session (two panes of one session share them),
  survive an app restart, last unpin removes the file; unknown pane 404, no
  session id / unsafe session id 409, remote crew pane 422, nothing written.
- S2 PASS — 101st pin is 409 (`outcome: limit` audited), oldest survives, no
  silent drop; re-pinning an existing item at the cap still answers 200.
- S3 PASS — >20k truncated to 20,000 before saving; provider key and
  PEM straddling the cap saved/answered masked (zero raw on disk), anchor masked.
- S4 PASS — corrupt file lists `[]`, bytes identical after the read, replaced
  only by the next write; failed write is a 500, memory unchanged.
- S5 PASS — `<state_dir>/pins` 0700, file 0600 (asserted through the route).
- S6 PASS — POST/DELETE classified `write` (Origin + device; remote write
  without Origin 403, cross-origin 403), GET gated read once pairing is
  enforced (403 "dispositivo no emparejado"), paired device attributed;
  `pin.add`/`pin.remove` lines carry kind/outcome/pin_id only — pin text,
  secret and item id absent, including `audit_content=none`.

Risk: item 2 (auth gate classification) and item 1 (persisted pins data) are
touched additively — new write rules only; existing routes' classification is
pinned by characterization tests (`/pane/upload`, `/pane/reply`, deep-link
exemption) and the full suite is green. Independent verifier recommended.
