# P132-09b — Crew census route

Objective: expose the integrated census (`crew/census.py`, P132-09a) at `GET /crew/status` using only in-memory and roster data; no network from the request path.
Branch: `feat/p132-09b-crew-route` (base `main` @ `e0e9ab1d`) · Delivery: local commits only (C9) · Runner: `./.venv/bin/python -m pytest` from `hosts/herdr/brain` under the PN-23 SANDBOX wrapper.
Brief: `odd/roadmaps/parity-132/briefs/P132-09b.md` (+ `_COMMON.md`). Allowed surface: `server.py`, `access.py`, `tests/test_crew_status_routes.py`, `tests/test_access.py`, this file.

## Specs

- **S1:** payload SOLO contiene `{name,state,sweep_age_s,added_at,pane_count}` por peer — asserts negativos: sin `url`, sin pin, sin hash.
- **S2:** roster corrupto → `role:"unknown"` + razón, HTTP 200 honesto (jamás 500 en bucle de UI).
- **S3:** solo-host = `{role:"solo", peers:[]}`.
- **S4:** device-gate read como `/herd`.

Contracts applied: no static edits (no `static/`, no digest re-pin), no boot fetch, no network from the route (it reads `crew.json` + `CrewGateway.cached_herd([])`), C9 (no push/merge/restart).

## Tasks

- [x] T1 (S1, S3) `GET /crew/status` in `server.py` projecting `build_crew_census(cfg.state_dir, herd=gateway.cached_herd([]))` — route: inline — RED: 404 on first test (`1 failed`) → GREEN 18 passed — commit: see Log
- [x] T2 (S2) corrupt roster / unexpected census failure / failing sweep cache → 200 `unknown` or `pending`, file byte-identical — route: inline — GREEN with T1 (route built with the guards) — commit: see Log
- [x] T3 (S4) device gate: `access.py` needs NO change (GET is already a device-gated read, not exempt); pinned in `tests/test_access.py` and by paired/enforced/revoked HTTP tests that compare against `/herd` — route: inline — commit: see Log

## Evidence per S

- **S1:** `test_s1_cold_lead_lists_every_peer_pending_with_only_allowed_keys`, `test_s1_swept_peers_report_state_age_and_pane_count_without_leaks`, `test_s1_a_hostile_roster_field_never_rides_along` — every row `set(row) == {name,state,sweep_age_s,added_at,pane_count}`; body lowercased contains none of `url`, `https://`, peer hostnames, `BEGIN CERTIFICATE`, `cert_sha256_pin`, `pin`, `secret`, the crew secret, `token`, `bearer`, `password`.
- **S2:** `test_s2_corrupt_roster_is_unknown_with_a_reason_and_http_200` (4 corruptions: syntax, empty, bad role, bad peers; body has no state path / `crew.json` / traceback; file sha256 unchanged), `..._next_to_a_live_gateway_...`, `test_s2_an_unexpected_census_failure_is_still_a_200`, `test_a_failing_herd_cache_degrades_to_pending_never_a_500`.
- **S3:** `test_s3_solo_host_is_solo_with_no_peers` → `role solo`, `reason None`, `peers []`, zero counts.
- **S4:** `test_crew_status_is_a_device_gated_read_like_herd` (access) + `test_s4_open_until_pairing_is_enforced_like_herd`, `test_s4_enforced_pairing_gates_it_exactly_like_herd` (403 body equal to `/herd`'s, no census in refusal), `test_s4_a_revoked_device_loses_the_read_like_herd`.
- **No network / `/herd` untouched:** `test_the_route_never_probes_a_peer` (transport request count unchanged across 3 calls), `test_herd_is_unchanged_by_the_new_route`, `test_solo_herd_keeps_its_exact_list_shape`, `test_the_route_is_read_only` (POST/PUT/DELETE/PATCH → 405).

## Verification (observed)

- `tests/test_crew_status_routes.py` first run before the route: `1 failed` (404, `-x`) → after: `18 passed`.
- `tests/test_access.py tests/test_crew_status_routes.py tests/test_crew_census.py tests/test_crew_sweep.py tests/test_crew_integration.py`: `150 passed`.
- Full Unit/API suite (isolated SANDBOX, ignoring browser/e2e/live mux): `7276 passed, 2 skipped, 1 warning in 227.77s`.
- JS / browser suites: not run — no `static/` or JS file touched (C-rule: no static edits).
- `ruff`: not installed in the brain venv; not run.

## Notes for the lead

- `static/sw.js` has a network-only list (`/herd`, `/view`, …) that does not include `/crew/status`; the CrewUI milestone (P132-11) must decide how the service worker treats it (static edits are out of this brief).
- `Risk: item 2 (new device-gated read surface disclosing crew membership; mitigated by the 5-key allowlist projection and negative leak assertions)`. Independent read-only security verification is mandatory: **verifier pending**.

## Log

- **L1 — 2026-12-19 (operator approval):** parity-132 and all 28 defaults (Q1–Q28) approved.
- **L2 — dossier:** "Work only in your worktree and exact brief surfaces. … Respect C1-C9, especially no static edits."
- **L3 — 2026-12-21 security correction:** Cache failures retain HTTP 200 lead/pending behavior; logs contain only the exception class, not exception messages or tracebacks. The enhanced cache failure test was RED (secret, state path and traceback leaked) then GREEN; isolated focused suite: 150 passed in 13.41s. Independent security verifier pending.
- **Signed completion:** Fecha 2026-12-21 · Commit/Archivos: branch `feat/p132-09b-crew-route` (`server.py`, `tests/test_crew_status_routes.py`, `tests/test_access.py`, this file) · Verificación: counts above; independent verifier pending.
