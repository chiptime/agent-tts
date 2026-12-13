# PN-11a — Mux y crew locales: capacidades en `/state`, barrido de peers fuera de la petición y versión de protocolo

Branch `feat/pn-11a-mux-crew-local` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-11a-mux-crew-local` · Milestone doc `odd/tasks/pn-11a-mux-crew-local.md` · Read `briefs/_COMMON.md` first.

## Evidence (parity audit of 2026-12-11, reports `odd/roadmaps/parity-audit/research/AU-06-mux.md` finding B1 and `AU-08-crew.md` findings B5 and B4; re-read on `main` @ `b7c87b1`)
- **The mux capability matrix never reaches the phone.** `_mux_summary` (`src/herdr_brain/server.py:1154`) exposes only `{name, children}` and rides only `/session/roots` (`server.py:5057`, field at `5087`). `/state` (`server.py:2603`) carries no mux field. The composite already knows the truth: `probe()` (`mux/composite.py:312`) and `capabilities()` (`mux/composite.py:326`, cells declared per child through `mux/capabilities.py`). Nothing calls the probe at runtime, so the PWA cannot say "history is not available in tmux" before something fails, and a dead child is indistinguishable in the state payload.
- **The first herd sweep against a dead peer stalls the phone.** `/herd` calls `crew_gateway.merged_herd(local)` inline (`server.py:2757`), and `merged_herd` (`src/herdr_brain/crew_runtime.py:196`) probes every peer on each request with `DEFAULT_TIMEOUT_S = 8.0` (`crew/client.py:28`); the backoff (`crew/client.py:132-157`, cap 300 s) only engages after a first failure and its window resets, so a switched-off peer costs up to 8 s of herd latency again and again. The ficha's design had the sweep ride the watcher poll.
- **No protocol version on `/crew/v1/*`.** The client sends only the bearer (`crew/client.py:222`) and the service routes (`crew/service.py`, handlers around lines 180–225) carry no version; two machines updated at different times can exchange incompatible payloads with only generic 400 or 404 answers. Collie has a `CREW_PROTOCOL_VERSION` and a hello.
- On the operator's machine today `doctor` reports `crew: solo (no crew declared)`: the peer path is not in use there yet, so the solo shapes are the ones that must not change.

## Specs (acceptance; quote them verbatim in your milestone doc)
- **S1 — Mux capabilities on `/state`, additive.** `/state` gains a `mux` object built from the composite's own facts: the mux name, one entry per child with its name and whether the last probe reached it, the declared capability cells and facts, and the time of the last probe. The probe never runs inline on a request: it runs off the request path and its result is cached, so `/state` answers from the cache and never waits for a multiplexer binary. Every existing field of `/state` keeps its exact shape and value.
- **S2 — The herd sweep leaves the request path.** `GET /herd` no longer probes peers: it returns the local herd merged with the latest cached sweep, and each peer entry states its reachability and the age of that sweep. The sweep runs on the watcher's serial cycle with a short per-peer timeout. A peer that hangs never delays `/herd` (prove it with a peer stub that never answers: the route answers within a bound you state, with the cache warm and also cold, where a peer not yet swept is reported as not yet swept instead of blocking). A dead peer shows as unreachable within two watcher cycles. With no crew declared the response is byte-identical to the base.
- **S3 — A crew protocol version, fail-closed on mismatch.** `/crew/v1/*` requests and responses carry a protocol version header. The client sends it and checks the peer's answer; a present header with a different version is refused with a legible typed error that names both versions, before any call proceeds. Lead ruling for mixed-version fleets: an absent header means the protocol as it is today, which is version 1, so it proceeds. Same-version traffic is unchanged apart from the added header.
- **S4 — No regression.** The existing crew and mux suites stay green; the solo `/herd` shape and every existing `/state` field are pinned by tests against the base; the watcher cycle stays serial and its existing duties are unchanged.

## Allowed edit surfaces
- `hosts/herdr/brain/src/herdr_brain/mux/` (read-only use of the existing helpers; change them only if a fact cannot be obtained otherwise, and say so)
- `hosts/herdr/brain/src/herdr_brain/crew/client.py`
- `hosts/herdr/brain/src/herdr_brain/crew/service.py`
- `hosts/herdr/brain/src/herdr_brain/crew_runtime.py`
- `hosts/herdr/brain/src/herdr_brain/watcher.py`
- `hosts/herdr/brain/src/herdr_brain/server.py`
- `hosts/herdr/brain/tests/test_crew_client.py`
- `hosts/herdr/brain/tests/test_crew_service.py`
- `hosts/herdr/brain/tests/test_crew_integration.py`
- `hosts/herdr/brain/tests/test_crew_aggregate.py`
- `hosts/herdr/brain/tests/test_mux_composite.py`
- `hosts/herdr/brain/tests/test_server.py`
- `hosts/herdr/brain/tests/test_mux_state.py` (new)
- `hosts/herdr/brain/tests/test_crew_protocol.py` (new)
- `hosts/herdr/brain/tests/test_crew_sweep.py` (new)
- `hosts/herdr/brain/docs/`
- `odd/tasks/pn-11a-mux-crew-local.md`

`static/`, `doctor.py`, `ops_cli.py`, `deploy/`, `approval.py` and `webpush/` are out of scope (other workers own them or they are unaffected). The crew event relay, the `host` field in SSE and push, and the secret rotation window belong to PN-11b: do not start them. If you need another path, stop and report `question` to the lead with the evidence.

## Invariants to reuse and keep
- Additive payloads only: an installed PWA and an older peer must keep working unchanged (contract C5).
- The watcher cycle is the one serial path: the sweep joins it, it never creates a second thread pool or a timer of its own.
- Reads of the cached sweep and of the cached probe must be safe from request threads while the watcher refreshes them: no partially updated structures, no lock held across network or subprocess calls.
- Reuse `probe()`, `capabilities()`, `merged_herd`, the crew client's backoff and `PeerHealth`; do not write a second probe or a second merge.
- The bearer, the mTLS pinning and the crew secret are untouched by the version header.
- Never run the `*_live.py` mux tests (they drive real tmux and zellij sessions).

## Risk
`Risk: item 3 (payload contracts consumed by installed PWAs and by peers: additive only)`, `Risk: item 4 (the sweep refreshes on the watcher cycle while request threads read the cache)` and `Risk: item 2 (crew authentication stays exactly as it is; the version header is not a credential)`. One commit per spec, and an independent verifier is required before acceptance.

## Verification
Commands are in `briefs/_COMMON.md`. No browser suite is needed (no `static/` change). Two real machines are the operator's validation session EXT-2; say so in the milestone doc instead of claiming it.
