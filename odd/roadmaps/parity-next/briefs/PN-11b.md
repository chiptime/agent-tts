# PN-11b — Crew between machines: peer→lead event relay with `host` in SSE and push, and an explicit secret-rotation grace window

Branch `feat/pn-11b-crew-event-relay` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-11b-crew-relay` · Milestone doc `odd/tasks/pn-11b-crew-event-relay.md`

Lane B (`server.py`, YOURS alone: C2; no `static/`: PN-22 owns it, C1). Follow `odd/roadmaps/parity-next/briefs/_COMMON.md`. Risk: item 2 (crew auth: bearer + pinned mTLS + secrets), item 3 (SSE and push payloads consumed by installed PWAs) and item 4 (watcher cycle, retries, concurrency). Each unit that names a risk item gets its OWN commit.

## Evidence (lead, from `odd/roadmaps/parity-audit/research/AU-08-crew.md` B5/B4/AC6 and the integrated PN-11a)
- «Remote crew events never reach the phone — Ficha 10 Fase 2's `POST /crew/v1/events/relay`, the `host` field in SSE/push, and the `?h=` deep link were never built (`crew/service.py:70-87` routes; `webpush/service.py:214-253`). A pane on the OTHER machine flipping to `blocked` produces no SSE and no push on the lead».
- PN-11a (integrated) gave `/crew/v1/*` a protocol version header, moved the peer sweep onto the watcher's serial cycle with a short per-peer timeout and made `/herd` read a cache. The watcher cycle must stay serial and its duties unchanged.
- «Crew secret rotation keeps a grace window (`crew/roster.py:290-307,428-441`) … the ficha said no grace window»: the row asks to make it EXPLICIT, not to guess a new semantic.
- The `?h=` deep link and any PWA rendering of `host` are PN-09 (`static/`): NOT yours.
- NO second machine is available to you. You must not contact any other host, probe the network or use any credential: everything is proven with in-process brains and local peer stubs (loopback), exactly like PN-11a. Real two-machine validation is the operator's EXT-2.

## Specs (acceptance; quote them verbatim in your milestone doc)
- **S1 — A peer relays status changes to the lead.** A peer's watcher, on a local pane status change that the lead should surface (at least `blocked`, plus the transitions the local SSE already announces), sends one event to the lead through `POST /crew/v1/events/relay`. The route is authenticated exactly like the other `/crew/v1/*` routes (bearer + pinned mTLS + the protocol version header; an unauthenticated, mismatched-version or unknown-peer call is refused and nothing is emitted), the body is strictly validated and size-bounded, and the event carries a stable id so a retry never duplicates it on the lead.
- **S2 — The lead emits `host`-tagged SSE and push.** A relayed event reaches the lead's own SSE stream and the push seam with the originating `host` (the enrolled peer name, never a client-supplied identity). The `host` field is additive and omitted for local events, so every existing local SSE/push payload is byte-identical to base (differential). Text that came from a peer is masked before it is persisted or sent (C4); the push payload still carries no credential.
- **S3 — The peer side never harms the watcher.** Relay calls leave the watcher's serial cycle bounded: short timeout, bounded retry/backoff, dropped (and logged once) when the lead is unreachable, no unbounded queue, no re-relay loops (the lead never forwards a relayed event again). A hanging or hostile lead never delays the peer's own herd or status updates (prove with a lead stub that never answers).
- **S4 — The rotation grace window is explicit.** The existing behaviour of `crew/roster.py` (the previous secret hash accepted until a deadline) stays EXACTLY as it is, but the window is named (one constant or documented setting), documented in the README and surfaced where the operator looks (the crew status/doctor output states whether a grace window is currently open and until when), with tests pinning acceptance inside the window and refusal after it. Removing the window is a product decision: report `question` instead.
- **S5 — Solo and old peers unchanged.** With no crew declared, every existing route and shape is unchanged (pinned against base); a peer that does not know the relay route (older build) degrades honestly (404 handled, no crash, the lead's herd sweep unaffected); the protocol version header rides the new route.
- **S6 — Docs and nothing else.** README crew section updated; no `static/` change; every file outside the surfaces untouched; the in-process two-brain test is the acceptance evidence, with the EXT-2 gap stated plainly.

## Allowed edit surfaces
- `hosts/herdr/brain/src/herdr_brain/crew/` (`client.py`, `service.py`, `roster.py`), `crew_runtime.py`, `watcher.py`, `server.py`, `webpush/service.py`
- `hosts/herdr/brain/tests/` (crew, watcher, webpush, server tests; new `tests/test_crew_event_relay.py`)
- `hosts/herdr/brain/README.md`, `hosts/herdr/brain/docs/` (crew sections only)
- `odd/tasks/pn-11b-crew-event-relay.md`

## Verification (from `hosts/herdr/brain` of your worktree, with the `_COMMON.md` isolation)
- `uv sync --extra dev` once in that worktree. RED first per spec, then GREEN: focused crew/watcher/webpush/server files, then the unit/API suite once at the end (`_COMMON.md` command, mux-live files excluded). Loopback only.
- Differential: existing SSE and push payload tests unchanged and green; a local-only event and a solo `/herd` are byte-identical to base.
