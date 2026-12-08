# fix-brain-c4-rawpath-shutdown

Objective: fix two disjoint C4-hygiene bugs — a pre-existing failure in the
C4 security suite (missing uvicorn `raw_path` in the synthetic scope) and the
`hook_socket.stop` shutdown handler that FastAPI silently dropped when it
removed `add_event_handler`.
Branch: `fix/brain-c4-rawpath-shutdown` (base `faeb68a`). Delivery: single
work-unit commits; no push/PR without explicit user instruction.
Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest ...`
(always via `python -m pytest` so `cwd` is on `sys.path`).

## Specs

- **S1** — `tests/test_security_access_regressions.py::test_an_accepted_encoded_query_token_is_redacted`
  must pass. Its synthetic scope (line 77) builds
  `{"path": "/events", "query_string": ...}` without `"raw_path"`, and
  uvicorn 0.56.0 `get_path_with_query_string` reads `scope["raw_path"]`
  (bytes) → `KeyError: 'raw_path'`. Fix the scope to the REAL uvicorn record
  shape (h11: `raw_path` = raw request-target path bytes, `path` = unquoted
  str), respecting the docstring contract: *"through the REAL uvicorn record
  shape, not only the pure helper."* Helper changes only if the scope fix
  alone cannot restore the contract.
- **S2** — Bug 1 verified RED→GREEN: RED observed on base
  (`KeyError: 'raw_path'` at `uvicorn/protocols/utils.py:58`), GREEN after the
  scope fix, with the redaction assertions (token absent, `device%5Ftoken=`
  present, `record.args is None`) intact.
- **S3** — `src/herdr_brain/server.py:1999-2000`
  (`if hook_socket is not None and hasattr(app, "add_event_handler"):
  app.add_event_handler("shutdown", hook_socket.stop)`) never registers
  `hook_socket.stop`: `hasattr(app, "add_event_handler")` is False on the
  pinned FastAPI (0.165.2 removed it), so the unix hook socket leaks its
  accept thread and socket path past shutdown. Migrate to the router-level
  API exactly like `loadmon.stop` (lines 2003-2007):
  `app.router.on_shutdown.append(hook_socket.stop)`. A new lifespan test in
  `tests/` must verify `hook_socket.stop` is invoked when the app shuts down
  (RED without the fix → GREEN with it).
- **S4** — Full C4 unit/API suite
  `cd hosts/herdr/brain && uv run --extra dev python -m pytest tests/
  --ignore=tests/browser --ignore=tests/e2e` shows **0 failures** (baseline
  env-dependent failures allowed only if they fail identically on base, with
  the exact result reported), focused `ruff check` clean, and clean
  work-unit commits on `fix/brain-c4-rawpath-shutdown`.

### Scope guards (owns)

- May modify ONLY: `hosts/herdr/brain/src/herdr_brain/server.py` (only the
  `hook_socket.stop` registration lines ~1999-2007),
  `hosts/herdr/brain/tests/test_security_access_regressions.py`,
  shutdown/lifespan tests for `hook_socket` under `hosts/herdr/brain/tests/`,
  and this document.
- Must NOT touch: `static/`, `ops_cli.py`, `support_report.py`, `pairing.py`,
  `access.py`, `ROADMAP.md`.
- Keep the configured model; never change the model.

## Tasks

- T1 (S1, S2, route: inline): add `"raw_path": b"/events"` to the synthetic
  scope in `test_an_accepted_encoded_query_token_is_redacted`; RED observed on
  base (`1 failed in 0.84s`, `KeyError: 'raw_path'`), GREEN after fix
  (`tests/test_security_access_regressions.py`: 4 passed). DONE.
- T2 (S3, route: inline): migrate `hook_socket.stop` to
  `app.router.on_shutdown.append(...)`; added lifespan shutdown test
  `tests/test_hook_permissions.py::test_app_shutdown_stops_the_hook_socket`
  (spy subclass) — RED before fix (`stop_calls == 0`), GREEN after; both
  files together: 46 passed. DONE.
- T3 (S4, route: inline): full unit/API suite + focused ruff + work-unit
  commits; report exact results. DONE — suite `5291 passed, 1 warning in
  203.82s` (0 failures; Zellij baseline exception not needed); focused ruff
  (latest, via `--with ruff` — the brain component pins no ruff): statistics
  identical base vs. change, zero new findings (149 pre-existing whole-file
  style debt untouched, out of allowed scope). Commits: `8a668de` (T1),
  `53195d8` (T2), `2a1d0f9` (doc).

## Log

- L1 (verbatim user request): "Hito técnico **Pack 1 (Higiene C4 + FastAPI
  shutdown `9b475c84`)** en worktree
  `/home/bruno/Code/personal/agent-tts-worktrees/fix-brain-c4-rawpath-shutdown`,
  rama `fix/brain-c4-rawpath-shutdown` (base `faeb68a`). Dos bugs acotados:
  (1) `test_an_accepted_encoded_query_token_is_redacted` falla con
  `KeyError: 'raw_path'` dentro de `uvicorn/protocols/utils.py` porque el
  scope de la línea 77 solo pasa `{"path": "/events", "query_string": ...}`
  sin `"raw_path": b"/events"`; corrige el test (y/o helper si procede)
  respetando el contrato del docstring ('through the REAL uvicorn record
  shape'). (2) FastAPI eliminó `add_event_handler`, `hasattr` da False y
  `hook_socket.stop` nunca se registra en el shutdown; migra a
  `app.router.on_shutdown.append(hook_socket.stop)` (como `loadmon.stop`) y
  añade un test unitario/de lifespan verificando que se invoca al cerrar la
  app (RED sin el fix → GREEN con el fix)."
- L2 (evidence, investigation): uvicorn 0.56.0
  `get_path_with_query_string` = `scope["raw_path"].decode("latin1")` +
  `"?" + scope["query_string"].decode("ascii")`; RED reproduced:
  `1 failed in 0.84s` (`KeyError: 'raw_path'`). FastAPI 0.165.2 (dossier said
  0.141.1): `hasattr(app, "add_event_handler") == False`,
  `app.router.on_shutdown` exists — bug 2 diagnosis holds on the pinned
  version too. `HookPermissionSocketServer.stop` (hook_permissions.py:392)
  sets `_stopping`, closes socket, joins thread, unlinks path.
- L3 (decision): hook_socket instance is not exposed on `app.state`, so the
  lifespan test monkeypatches `server_module.HookPermissionSocketServer` with
  a spy subclass recording `stop()` invocations (existing repo convention for
  create_app seams), plus real-side assertions (`_stopping` set, socket path
  unlinked). Test home: `tests/test_hook_permissions.py` (owns the socket
  server domain).
- L4 (evidence, final verification): independent verifier `c4fix-v`
  (read-only over `2a1d0f9`) returned global **PASS S1-S4, no blockers** —
  S1 raw_path PASS; S2 hook_socket.stop router.on_shutdown PASS; S3 46
  passed (hook_permissions + security_access_regressions) + test_loadmon 75
  passed + owns respected; S4 full suite 5291 passed / 0 failures, ruff with
  no regressions. One cosmetic non-blocking note (applied): T3 doc commit
  reference updated from the pre-amend `37abf30` to `2a1d0f9`.
