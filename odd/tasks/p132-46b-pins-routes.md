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
- **S7 (lead L6, operator-authorised over-redaction, pins only):** ocultar desde
  encabezado reconocible de clave incompleto hasta el fin aunque oculte prosa; no
  prometer detectar todos los secretos; sin editar `secrets_mask.py`; acotar el
  trabajo adversarial antes del lock/event loop; conservar mask-before-truncate,
  S3, `item_id`/`ts` y los errores existentes.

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
- L5: first delivery @ 318dbdc3; independent verifier passed S1-S6 but flagged
  two risks.
- L6 (lead, 2026-12-20): both risks reproduced through the routes (200k
  `password=` x22k: POST 15-19 s, pin-store lock blocks every session ~15 s;
  `-----BEGIN PRIVATE KEY-----` x7k: ~5 s in one regex call, event loop stalled
  4.9 s; BEGIN without END stored/answered raw). Operator authorised
  conservative over-redaction in pins only (S7).
- L7: guard `scrub_pin_text` added to `server.py` (no `secrets_mask.py` edit),
  run in the handler BEFORE the store's mask -> truncate and before its lock:
  (1) private-key fences, linear scan, complete block -> `[masked:private-key]`,
  incomplete (no END) -> from the fence to the end of text hidden; (2) a
  delimiter-free run > `PIN_RUN_MAX` (1024) containing a secret word ->
  `[masked:long-token]`. Delimiters/words mirror the masker's `_VALUE_RE` class
  and key names; drift-guard tests fail if they diverge. No new rejection: the
  only 422 stays >200k chars.
- L8: RED first (57 failed over the new tests: leaks + missing guard), then
  GREEN. Focused `test_pins_routes` + `test_access` + `test_pins_store` +
  `test_secrets_mask`: 310 passed. Mutation checks (guard disabled; max
  1024->1023/2048; word `token` dropped; `api[^A-Za-z0-9]*key` -> `?`; END-less
  fence kept) each make a test fail; dropping the run-start lookbehind is NOT
  caught (performance-only optimisation; measured family budget still holds).
- L9: evidence through a real uvicorn server at 200k (loop heartbeat + other
  session list + /health during the POST), after the guard:
  `password=` x22k POST 0.01 s, loop lag 0.6 ms, other session <= 4 ms;
  `BEGIN` x7k POST <0.01 s, lag 1.9 ms, other <= 2.1 ms; open fence + 199k
  filler -> `[masked:private-key]`, lag 0.8 ms (before: 15-19 s / 4.9 s).
- L10: full Unit/API in isolated SANDBOX: 7138 passed, 2 skipped, 0 failed,
  200.94 s. Static files untouched.
- L11: verifier pending (lead dispatches independent re-verification).
- L12 (lead, operator-approved): with masking off, preserve the 46a store's
  raw complete fences and long runs, but always hide incomplete private-key
  fences. Omit unresolved pane IDs from pin audit events; retain resolved
  pane and session attribution. Do not alter `item_id` or `ts`.
- L13: RED: 8 failed, 175 passed. GREEN: focused pins routes, access, pins
  store, secrets masker and audit tests: 353 passed. Six targeted mutations
  were each caught. Isolated full Unit/API: 7162 passed, 2 skipped, 1 warning.
  The 422 echo and `secrets_mask.py` changes remain outside scope. Independent
  verification of this revision is pending.

`item_id` and `ts` are persisted verbatim under the 46a store contract; only
the pin text is subject to masking and the pins-only incomplete-fence guard.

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

- S3b/S7 PASS (self-check) - incomplete fences (private key, OPENSSH, RSA,
  ENCRYPTED, PGP BLOCK, no closing dashes, mismatched END, END-before-BEGIN,
  straddling the 20k cap) never reach disk, POST/GET answer, `anchor` or audit;
  complete blocks keep the text around them and equal the masker's output;
  public fences untouched; `item_id`/`ts` never rewritten. Run bound tested at
  1023/1024/1025 (word at start/middle/end), every masker delimiter ends a run,
  every non-delimiter keeps it; 27 adversarial shapes x 100k/200k each stay
  under a 3 s budget (slowest ~0.3 s; unguarded 16 s). This is evidence for
  those shapes, NOT a general bound or a completeness claim.

Observable contract (over-redaction by design): text after an incomplete
private-key fence is dropped (the pin ends in `[masked:private-key]`); a long
secret-bearing token is replaced whole by `[masked:long-token]`. A key pasted
without its BEGIN line is not detectable. The masker's baseline cost on
`'x' * 200k` (~0.3 s, lock held) remains: fixing it needs `secrets_mask.py`.

Risk: item 2 (auth gate classification) and item 1 (persisted pins data) are
touched additively — new write rules plus a pins-only text guard that can only redact MORE; existing routes' classification is
pinned by characterization tests (`/pane/upload`, `/pane/reply`, deep-link
exemption) and the full suite is green. Independent verifier recommended.
