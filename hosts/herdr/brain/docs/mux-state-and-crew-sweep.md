# Mux facts on `/state` and the crew herd sweep — off the request path

Maintainer-facing summary of PN-11a (2026-12-13). One principle runs
through all three changes: the phone's polling routes answer from a
cache the watcher's ONE serial cycle refreshes — a request never waits
on a multiplexer binary or a possibly-dead peer — and every payload
change is additive, so an installed PWA and an older peer keep working
unchanged.

## `/state` carries the mux capability matrix (additive)

Once the watcher cycle has probed the mux, `/state` gains a `mux`
object built from the adapter's own facts: the mux `name`
(`composite`/`herdr`/`tmux`/`zellij`), one `children` entry per child
with its `reachable` verdict, the aggregate `reachable` and probe
`detail`, the declared capability `capabilities` (sorted cells + facts),
and `last_probe_ts` (epoch seconds of that refresh). Before the first
cycle there is NO `mux` key — absence IS the null, and the route never
probes inline (a request never waits for a mux binary).

The refresh rides `AgentWatcher.attach_cycle_job` — the same serial
loop as the poll, no second thread or timer — into a `CycleCache`
(`herdr_brain.watcher`): one lock around a swapped `(value, stamp)`
pair, never held across the build. The composite exposes
`child_probes()` (one probe pass per child; the aggregate `probe()`
derives from it — no caller runs a second probe). Doubles without the
port's `probe`/`capabilities` pair build nothing.

## `/herd` serves the watcher's cached crew sweep

The route NEVER probes peers. The watcher cycle runs
`CrewGateway.sweep_herd()` — each peer probed once per cycle through
its own pinned client with a 2.0 s ceiling (`CREW_SWEEP_TIMEOUT_S`);
the client's `PeerHealth` exponential backoff then skips a peer that
just failed. `/herd` returns the local herd merged with the latest
cached sweep (`cached_herd`), still via `merge_herds` (local first,
single-host shape, remote panes tagged with `host`, local truth wins
duplicates). Each `peers` entry states `state` (`fresh` /
`unreachable` / `pending`) and `sweep_age_s` (seconds since that sweep;
`None` while `pending` — the peer has not been swept yet, so the route
answers instead of blocking). A dead peer shows `unreachable` within
two watcher cycles; a peer that hangs costs the sweep cycle once,
never a phone request. Solo (no crew declared) keeps the exact
pre-crew list, byte-identical.

`CrewGateway.merged_herd()` remains the interactive variant (inline
probes) for callers that explicitly need fresh-on-the-spot herds.

## Crew protocol version, fail-closed on mismatch

Every `/crew/v1/*` request and response carries
`x-crew-protocol-version` (`CREW_PROTOCOL_VERSION = 1` — version 1 IS
the protocol as it is today). The lead ruling: an ABSENT header means
version 1 and proceeds, so mixed-version fleets keep working; a PRESENT
header naming another version is refused with ONE typed 400
(`error: crew_protocol_mismatch`, `expected`, `received`, and a detail
naming both versions) — before routing, auth and enrolment, so a join
token is never burned by an incompatible peer. The lead-side client
sends the header on every call and refuses a mismatched ANSWER with
`CrewProtocolMismatch` (naming both versions) before any payload is
processed; reachability stays honest (the peer did answer, so health
records the success). Proxied brain routes surface the mismatch as a
legible 502. The bearer, the mTLS pin and the crew secret are
untouched — the version header is a compatibility declaration, not a
credential.

Verification note: two real machines (EXT-2) are the operator's
validation session; this milestone ships the wire contract and its
hermetic tests only.
