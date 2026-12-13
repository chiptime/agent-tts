# PN-11a — Mux y crew locales: capabilities en /state, barrido de peers en el ciclo del watcher y versión de protocolo de crew

Objective: additive `/state` mux facts, `/herd` served from a watcher-cycle sweep, and a fail-closed crew protocol version — inside worktree `pn-11a-mux-crew-local`, branch `feat/pn-11a-mux-crew-local`. Risk: high (items 2/3/4) → one commit per spec, independent verifier required (verifier pending; the lead dispatches it). Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain`.

## Specs

- **S1 — Mux capabilities on `/state`, additive.** `/state` gains a `mux` object built from the composite's own facts: the mux name, one entry per child with its name and whether the last probe reached it, the declared capability cells and facts, and the time of the last probe. The probe never runs inline on a request: it runs off the request path and its result is cached, so `/state` answers from the cache and never waits for a multiplexer binary. Every existing field of `/state` keeps its exact shape and value.
- **S2 — The herd sweep leaves the request path.** `GET /herd` no longer probes peers: it returns the local herd merged with the latest cached sweep, and each peer entry states its reachability and the age of that sweep. The sweep runs on the watcher's serial cycle with a short per-peer timeout. A peer that hangs never delays `/herd` (prove it with a peer stub that never answers: the route answers within a bound you state, with the cache warm and also cold, where a peer not yet swept is reported as not yet swept instead of blocking). A dead peer shows as unreachable within two watcher cycles. With no crew declared the response is byte-identical to the base.
- **S3 — A crew protocol version, fail-closed on mismatch.** `/crew/v1/*` requests and responses carry a protocol version header. The client sends it and checks the peer's answer; a present header with a different version is refused with a legible typed error that names both versions, before any call proceeds. Lead ruling for mixed-version fleets: an absent header means the protocol as it is today, which is version 1, so it proceeds. Same-version traffic is unchanged apart from the added header.
- **S4 — No regression.** The existing crew and mux suites stay green; the solo `/herd` shape and every existing `/state` field are pinned by tests against the base; the watcher cycle stays serial and its existing duties are unchanged.

## Allowed edit surfaces (from the brief; never widened without a lead `question`)

- `hosts/herdr/brain/src/herdr_brain/mux/` — read-only use of existing helpers; changes only if a fact cannot be obtained otherwise (SAY SO in the Log when it happens)
- `hosts/herdr/brain/src/herdr_brain/crew/client.py`
- `hosts/herdr/brain/src/herdr_brain/crew/service.py`
- `hosts/herdr/brain/src/herdr_brain/crew_runtime.py`
- `hosts/herdr/brain/src/herdr_brain/watcher.py`
- `hosts/herdr/brain/src/herdr_brain/server.py`
- tests: `test_crew_client.py`, `test_crew_service.py`, `test_crew_integration.py`, `test_crew_aggregate.py`, `test_mux_composite.py`, `test_server.py`, `test_mux_state.py` (new), `test_crew_protocol.py` (new), `test_crew_sweep.py` (new)
- `hosts/herdr/brain/docs/`
- `odd/tasks/pn-11a-mux-crew-local.md`

Out of scope: `static/`, `doctor.py`, `ops_cli.py`, `deploy/`, `approval.py`, `webpush/`, crew event relay, `host` field in SSE/push, secret rotation window (PN-11b). Never run `*_live.py` mux tests. No push, no merge, no service restart.

## Tasks

- T1 (S1) — DONE, commit `609df8e`: watcher cycle cache (`CycleCache`) + `attach_cycle_job`/`run_cycle_jobs` seam; `CompositeMux.child_probes()` (declared mux/ deviation, Log L2); `_mux_state_snapshot` in server.py; `/state` additive `mux` key; cache on `app.state.mux_state_cache`. Route: inline. RED observed (ImportError), GREEN observed.
- T2 (S2) — DONE, commit `eaced79`: `CrewGateway.sweep_herd()` (2.0 s per-peer ceiling) + `cached_herd()` (pending/fresh/unreachable + `sweep_age_s`); `CrewClient.herd(timeout_s=...)`; `/herd` serves the cache; sweep attached as a watcher cycle job only when crew exists and offers the seam (hasattr guard, commit `9bedd3b`); hang-proof bound test (<1 s cold+warm); solo byte-identical pin. Route: inline. RED observed, GREEN observed.
- T3 (S3) — DONE, commit `1baa018`: `CREW_PROTOCOL_VERSION = 1` + `x-crew-protocol-version`; typed 400 refusal before routing/enrol; `CrewProtocolMismatch` on the client; response header in `create_crew_app`; `crew_call` 502 mapping; sweep treats mismatch as honest unreachable. Route: inline. RED observed (ImportError + 2 test-factor fixes), GREEN observed.
- T4 (S4) — DONE: focused suites green (321 passed, then 18 more in msg_wire+protocol after the lead-approved pin fix); full unit/API rerun per the lead's conditions `5746 passed, 0 failed, 1 warning in 190.24s` (tests/browser, tests/e2e and the two mux live modules excluded — the live modules never run: they drive real tmux/zellij); JS `node --test tests/js/` `959 pass, 0 fail`. Solo `/herd` byte-identical pinned (test_crew_integration solo class + test_crew_sweep); existing `/state` fields pinned (test_server TestState exact-shape tests + test_mux_state cold-cache exact-body pin); watcher cycle stays serial — jobs ride `_run`'s one loop, pinned by test_watcher (23 passed) + test_mux_state cycle-job tests. Route: inline.

## Verification (commands + observed results, appended as run)

- `uv run --extra dev python -m pytest tests/test_mux_state.py tests/test_mux_composite.py -q`: RED first (ImportError: CycleCache), then `60 passed` (one test-expectation fix: sorted capability cells order).
- `uv run --extra dev python -m pytest tests/test_mux_state.py tests/test_mux_composite.py tests/test_server.py -q`: `175 passed`.
- `uv run --extra dev python -m pytest tests/test_watcher.py -q`: `23 passed`.
- `uv run --extra dev python -m pytest tests/test_crew_sweep.py tests/test_crew_integration.py tests/test_crew_aggregate.py -q`: `90 passed`.
- `uv run --extra dev python -m pytest tests/test_crew_client.py tests/test_server.py -q`: `123 passed`.
- `uv run --extra dev python -m pytest tests/test_crew_protocol.py -q`: RED first (ImportError: CrewProtocolMismatch), then `12 passed` (two tests initially missing the second auth factor — fixed by passing `PEER_DER`).
- Focused set (service/client/integration/aggregate/sweep/protocol/mux_state/server/watcher/mux_composite): `321 passed` after updating the wire-bytes `_Response` stub with the headers attribute (test_crew_integration.py, in surface).
- Full unit/API (first run, pre-fix): `2 failed, 5766 passed, 1 warning in 213.22s`. `test_gate_push` failure fixed in-code (commit `9bedd3b`, hasattr seam guard); `test_crew_msg_wire` failure was the out-of-surface pin — resolved via the lead's approved surface extension (Log L3 → L5).
- Full unit/API (final rerun, per the lead's conditions): `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: `5746 passed, 0 failed, 1 warning in 190.24s`. (The count delta vs the first run is exactly the 22 tests of the two excluded mux live modules.)
- `node --test tests/js/`: `959 pass, 0 fail` (both runs).
- `uv run --extra dev python -m pytest tests/test_crew_msg_wire.py tests/test_crew_protocol.py -q`: `18 passed` after the lead-approved pin fix.
- No browser suite needed (no `static/` change — contract C1 respected).

## Verifier verdict per S#

- S1: pending (verifier pending — the lead dispatches the independent verifier)
- S2: pending (verifier pending — the lead dispatches the independent verifier)
- S3: pending (verifier pending — the lead dispatches the independent verifier)
- S4: pending (verifier pending — the lead dispatches the independent verifier; self-check evidence above: suites fully green)

## Log

- L1 (2026-12-11, operator): roadmap parity-next approved with wave 1; "los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningun plan en esta pestana." Milestone dispatched by the lead via herdr-fleet dossier (worker pn-muxcrew): contracts C1 (no `static/`), C2 (only worker touching `server.py`, limited to `/state`, `/herd`, watcher-cycle wiring), C4 fail-closed, C5 payloads additive only, C6 one commit per spec + independent verifier, C7 ODD mandatory, C8 no push/merge/restart. EXT-2 (two real machines) is the operator's validation session — not claimed here.
- L2 (2026-12-13, worker): declared mux/ deviation for S1 — per-child reachability cannot be obtained from the public port without re-running probes or parsing the composite's human-readable `probe().detail`; added `CompositeMux.child_probes()` (one pass, reusing each child's own `probe()`; `probe()` now derives from it — no second probe run). This is the brief's allowed exception: "change them only if a fact cannot be obtained otherwise, and say so".
- L3 (2026-12-13, worker): SURFACE CONFLICT, question sent to the lead. The full unit/API suite fails exactly one test: `tests/test_crew_msg_wire.py::test_message_client_uses_existing_pinned_transport` (line 42 pins the exact request-header dict `== {"authorization": ...}`), and that file is NOT in this milestone's allowed edit surfaces. S3 (approved brief) mandates the client sends `x-crew-protocol-version` on every `/crew/v1/*` call — the lead ruling itself says "Same-version traffic is unchanged apart from the added header", so this exact-dict pin cannot stay green. Proposed one-line fix (mechanical, preserves the test's purpose that authenticated identity travels outside the body): assert the authorization header instead of the whole dict; the version header is already pinned in `tests/test_crew_protocol.py::test_client_sends_the_version_header_on_every_call`. Waiting for the lead's authorization to touch that path (or for the lead to patch it).
- L4 (2026-12-13, worker): commits on `feat/pn-11a-mux-crew-local`: `609df8e` (S1), `eaced79` (S2), `1baa018` (S3), `9bedd3b` (sweep-attach hasattr guard + maintainer doc `docs/mux-state-and-crew-sweep.md` + service route-table note). EXT-2 (two real machines) NOT executed here — it is the operator's validation session, per the brief.
- L5 (2026-12-13, lead approved + worker executed): the lead extended the surface to `hosts/herdr/brain/tests/test_crew_msg_wire.py` for the invalidated assertion only. Applied the minimal fix (commit `0890f84`): line 42 now asserts the authorization header BY KEY (`== f"Bearer {SECRET}"`), keeping the pin's intent — auth is exactly the bearer, never in the body, pinned transport still used; the test was not deleted or loosened. Audited the whole file: that was the ONLY exact-header/exact-dict pin the added header breaks (the other test in the file is service-side and carries no transport headers). Per condition 3, `tests/test_crew_protocol.py` now pins the header itself: present with value `1` on all 12 `/crew/v1` call kinds, and absent from `/state`, `/herd`, `/health`. Committed on its own (`0890f84`), no amendments; suites rerun in the foreground per condition 4 (see Verification).
