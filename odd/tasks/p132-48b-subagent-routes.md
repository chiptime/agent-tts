# P132-48b — Subagent read routes and audit
Objective: expose the integrated `subagents.py` core (P132-48a) through device-authenticated history routes whose session comes only from the pane's connector. Branch: `feat/p132-48b-subagent-routes` (base `main` @ `65a261d5`). Delivery: one work-unit commit on the branch, no push/merge. Runner: `python -m pytest` in `hosts/herdr/brain` under the `/tmp` SANDBOX isolation wrapper.

## Specs

- **S1:** `agent_id` inválido → 404 sin construir path.
- **S2:** session SIEMPRE del conector (id ajeno → 404).
- **S3:** campos enmascarados + caps.
- **S4:** meta `finished` + ventana de silencio → estados correctos.
- **S5:** device-auth + audit.

Routes (from the research source A132-03 §C2/U8): `GET /history/{pane_id}/subagents` (list) and `GET /history/{pane_id}/subagent/{agent_id}` (detail). Allowed surface: `server.py`, `access.py`, `audit.py`, `tests/test_subagent_routes.py`, `tests/test_access.py`, this file.

## Tasks

- **T1 | S1–S5 | inline | done (RED observed: 20 failed / 28 passed before the routes existed)** — `tests/test_subagent_routes.py` (36 tests), `tests/test_access.py` (+6: gated-read matrix + plain `/history` classification).
- **T2 | S1–S5 | inline | done (GREEN)** — `GET /history/{pane_id}/subagents` and `GET /history/{pane_id}/subagent/{agent_id}` + `_subagent_session_dir` resolver in `server.py`; `audit.py` allowlists `agent_id` (validated id only) as metadata. `access.py` needed no change: the routes are plain reads, never device-exempt (pinned by tests).
- **T4 | S1, S5 | inline | done (fix round after verifier)** — RED: 7 failed (agent_id 129/500/5000 -> 422; unresolved pane text in audit.log); GREEN: `agent_id` PathParam uncapped, `invalid_id`/`no_pane` audit events omit the unresolved `pane_id`.
- **T3 | all | inline | done** — focused 176 passed; full isolated Unit/API suite 7020 passed, 2 skipped, 0 failed (200.75 s); two mutation probes (drop exact-pane check; drop root containment) each turned a test RED.

Route declaration: inline (single understood unit, ~250 changed lines, one writer would only add reading cost). Risk: items 2 (auth/guards) and 3 (new contract), security-sensitive path construction → independent verifier pending (the lead dispatches it).

## Log

- **L1 — operator approval 2026-12-19:** `parity-132` and all 28 defaults approved.
- **L2 — brief:** "Expose the integrated subagent discovery and detail through device-authenticated history routes, deriving the session exclusively from the connector. Reuse the core, its masking and error handling; audit without sensitive content."
- **L3 — Decisions:** (a) an unknown/foreign `pane_id` is a 404, never the focused-pane fallback of `resolve_target`; (b) crew-remote or host-shaped ids are 404 (local-only, like `/workspace/*`); (c) a non-Claude harness or a pane with no subagents folder lists `[]` (200) and its detail is 404; (d) the session folder must resolve directly under the connector root under its own name, else it is ignored (symlink escape); (e) audit actions `subagents.list` / `subagents.read` carry `outcome`, `count`, validated `agent_id` and never content or an invalid id. `session_id` uses the connector's own value (already served by `/history`).
- **L4 — Signed completion:** Fecha 2026-12-20 · Commit: see branch HEAD (`feat/p132-48b-subagent-routes`) · Verificación: focused `tests/test_subagent_routes.py tests/test_access.py tests/test_subagents.py tests/test_history_page.py tests/test_read_token_gate.py` 176 passed; full Unit/API 7020 passed / 2 skipped. S1–S5 backed by tests (S1 parametrized invalid ids incl. encoded traversal + no-pane-resolve spy; S2 foreign id/session/root params/unknown pane/symlink escape; S3 masking of list+detail incl. PEM and caps; S4 finished/running/stale/no-meta; S5 device gate 403 unpaired+forged, audit lines without content, device attribution, none-mode metadata). Independent verifier: **pending** (lead to dispatch; Risk items 2, 3).
- **L5 — Verifier findings (lead, 2026-12-20):** "S1 dice agent_id inválido → 404 sin excepción y longitud >128 devuelve 422; además pane_id desconocido llega raw al audit". Reproduced read-only at `5a31e733`, then authorized fix: "agent_id inválido largo debe dar 404 sin resolver paths; en eventos invalid_id/no_pane omite pane_id no resuelto". Out of scope (left as is): long `pane_id` 422, uvicorn access log.
- **L6 — Signed fix:** Fecha 2026-12-20 · Commit: branch HEAD after `5a31e733` · Verificación: `test_subagent_routes.py` 44 tests (+8: long invalid ids x6, unresolved-pane audit, resolved-pane attribution); focused 5 files 184 passed; broader `-k "audit or history or pane_id or access or pairing"` 651 passed. Independent recheck of the two blockers: **pending**.
