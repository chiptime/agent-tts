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

- T1 (S1) — watcher cycle cache + `attach_cycle_job` seam; `CompositeMux.child_probes()` (declared mux/ deviation, see Log L2); `_mux_state_snapshot` in server.py; `/state` gains additive `mux` key from the cache; RED→GREEN in `tests/test_mux_state.py` + `tests/test_mux_composite.py`. Route: inline. Commit: feat(mux).
- T2 (S2) — `CrewGateway.sweep_herd()` (short per-peer timeout) + `cached_herd()` (pending/fresh/unreachable + sweep age); `CrewClient.herd(timeout_s=...)`; `/herd` serves the cache; sweep attached as a watcher cycle job only when crew exists; hang-proof bound test; solo byte-identical pin. Route: inline. Commit: feat(crew).
- T3 (S3) — `CREW_PROTOCOL_VERSION = 1` + `x-crew-protocol-version`; service refuses present-mismatch (typed 400 naming both versions, before routing incl. enrol); client sends the header and refuses mismatched answers (`CrewProtocolMismatch`); response header added in `create_crew_app`; `crew_call` maps the mismatch to a legible 502. Route: inline. Commit: feat(crew).
- T4 (S4) — pins: solo `/herd` byte-identical (existing + explicit), existing `/state` fields pinned, watcher duties unchanged; focused suites; full unit/API suite; JS suite. Route: inline. No separate commit (pins live inside T1–T3 commits); evidence recorded here.

## Verification (commands + observed results, appended as run)

(to be appended)

## Verifier verdict per S#

- S1: pending (verifier pending — lead dispatches)
- S2: pending (verifier pending — lead dispatches)
- S3: pending (verifier pending — lead dispatches)
- S4: pending (verifier pending — lead dispatches)

## Log

- L1 (2026-12-11, operator): roadmap parity-next approved with wave 1; "los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningun plan en esta pestana." Milestone dispatched by the lead via herdr-fleet dossier (worker pn-muxcrew): contracts C1 (no `static/`), C2 (only worker touching `server.py`, limited to `/state`, `/herd`, watcher-cycle wiring), C4 fail-closed, C5 payloads additive only, C6 one commit per spec + independent verifier, C7 ODD mandatory, C8 no push/merge/restart. EXT-2 (two real machines) is the operator's validation session — not claimed here.
- L2 (2026-12-13, worker): declared mux/ deviation for S1 — per-child reachability cannot be obtained from the public port without re-running probes or parsing the composite's human-readable `probe().detail`; added `CompositeMux.child_probes()` (one pass, reusing each child's own `probe()`; `probe()` now derives from it — no second probe run). This is the brief's allowed exception: "change them only if a fact cannot be obtained otherwise, and say so".
