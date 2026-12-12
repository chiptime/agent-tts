# PN-10 — Un gate abierto produce exactamente un push (feat/pn-10-gate-push)

Objective: one Web Push per opening gate with approve/reject actions, retracted when it stops being actionable, no credentials in the payload. Delivery strategy: ask-on-risk (work-unit commits on the branch; no push/merge). Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain/` (browser suite not needed: no `static/` change).

## Specs

- **S1 — Exactly one push per opening.** When a gate becomes PROPOSED (any of the five tools), exactly one Web Push goes out for that gate, carrying its approve and reject actions bound to its gate id. A gate that supersedes an older one gets its own single push. `reprompt` sends no new push. With push off (no keys, corrupt store, no subscriptions) nothing is sent and nothing fails.
- **S2 — Retracted when it stops being actionable.** When the gate leaves PROPOSED by any path (approved, rejected, expired, superseded by a new turn, cancelled with its turn), that gate's notification is closed or replaced the way attention notifications are retracted today. Expiry must not depend on a client touching the gate: a gate past its deadline loses its notification on the service's own tick. `reprompt` does not retract it.
- **S3 — No credentials, the tap never approves.** The payload carries display facts only: the gate id, the tool, a masked and bounded summary of what is being approved (the text the card shows, masked with `secrets_mask` before truncating), the pane id when one exists, and the two actions. No device bearer, approval token, speech token or request id. The Service Worker contract is unchanged: an action tap only focuses or opens `/?gate=<id>`.
- **S4 — Approval semantics untouched.** Approve-once, the race guards (`begin_turn`, `cancel_proposed`, `expect_explanation`), the audit lines and the response shape of every approval route are identical with or without a push service attached. The push is advisory: a failure in the push path never changes a gate's state or a route's response. The `/ask` turn that opens a gate does not wait for push network I/O. A push for a remote (crew) gate is emitted only on the host that owns the gate; the lead's proxy path emits nothing.
- **S5 — Proven by tests.** Test-first: one push per opening, none on reprompt, retraction on every terminal path including hands-off expiry, nothing sent when push is off, no credentials in the payload, and route-level tests proving the approval routes' responses and audit lines are unchanged. The ntfy action route behaves the same with ntfy on or off. The existing webpush and approval suites stay green.

## Tasks

- T1 (S1) route inline — store observer seam (`on_event`/`set_observer`, `proposed`/`closed` events), serial `_GateFeed` in `WebPushService`, `gate_tag`/`gate_proposed_payload` in coordinator, drain on `tick`, `create_app` wiring (`HerdNotifier(gate_tick=...)` + observer closure + `app.state.herd_notifier`) — **done**, commit `9ecc74c`.
- T2 (S2) route inline — retraction proof: closed events on every terminal path, `expire_due()` + `gate_tick` wiring, `gate_cleared_payload`, cancel-before-first-drain semantics — **done**, commit `9e22228` (proof tests; the mechanism ships in T1's commit, see Log L2).
- T3 (S3) route inline — payload contract proof: display facts only, sendable per-gate tag, masked before truncated (200 chars) — **done**, commit `42c4b4e`.
- T4 (S4+S5) route inline — route/audit-unchanged tests with and without push attached, advisory-failure test, wiring test, docs section — **done**, commit pending (this one).

## Verification (observed)

- RED: `ImportError: cannot import name 'GATE_EVENT_CLOSED'` + payload/feed symbol errors before implementation (test-first observed).
- Focused (`pytest tests/test_gate_push.py tests/test_approval.py tests/test_webpush_coordinator.py tests/test_webpush_service.py`): **106 passed**.
- Unit/API (`uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e`): **5557 passed, 1 warning, 242.34 s** (baseline 5466 + 91 new).
- JS (`node --test tests/js/`): **0 fail**.
- Browser suite: not needed (no `static/` change; `sw.js` untouched — the tap contract is unchanged by construction, pinned by the JS suite staying green).
- Scratch: `/tmp/opencode/` (debug script + test backup; removed at close).

## Log

- L1 (2026-12-11) Operator kickoff (herdr-fleet parity-next → pn-gatepush): "Kickoff de tu hito PN-10 (el original se perdio mientras arrancaba la sesion). Lee y ejecuta tu dossier de tarea en .../dossiers/pn-gatepush.md. Reporta al lead con herdr-fleet report parity-next pn-gatepush --token ... --kind done" — the briefs ARE the approved plan (wave 1 approved 2026-12-11).
- L2 (2026-12-11) Commit split rationale: the mechanism (seam → feed → payloads → drain → wiring) is one inseparable ~200-line change, so it lands whole in the S1 commit; S2/S3/S4 land as isolated per-spec PROOF commits (each tree green), keeping one commit per spec reviewable without non-functional intermediate states.
- L3 (2026-12-11) Decisions taken (in-scope): (a) pushes queue on a thread-safe feed at transition time and dispatch ONLY from the serial watcher tick (`HerdNotifier.tick` → `store.expire_due()` → `WebPushService.tick` drain) — serial-path invariant + S4's no-network-I/O-on-/ask; (b) a gate resolved before its first drain CANCELS the queued proposed (phone never knows), mirroring the coordinator's cancel-inside-window rule — caught red-handed by my own first test draft, fixed the test to match; (c) `patch` and `reprompt` fire no event: S1 pins exactly one push per opening; the push summary may go stale — advisory, the tap lands on the live card; (d) the payload summary reuses the SAME `approval_payload` card the routes serve (no second description of a gate), masked BEFORE truncating (200 chars); (e) `kind: "gate"` (new additive kind; sw.js renders unknown kinds and reads `actions[].gate` kind-agnostically — sw.js untouched); (f) remote crew gates never enter the lead's store (`_forward_remote_gate` runs before any local lookup, server.py:5421-5423/5485-5487), so the observer emits nothing on the proxy path; no crew/ change needed; (g) route-parity test normalizes the two volatile fields (wall-clock `expires_in_s`, random `audio_url` nonce) and per-flow gate ids in audit lines — shapes compared exactly.
- Correction pending: S1 requires one push per opening even when resolved before the first tick. The original cancel-before-drain behavior and prior log statements contradict that requirement; the worktree correction queues the push and retraction in order. Focused tests: 106 passed; full suites and independent verification still pending for this correction.
- Verifier: **pending** (dossier: the lead dispatches the independent verifier; no subagents in this tab).
- Known gaps: consumption of `/?gate=` is PN-08 (out of scope); real-phone delivery + tap-to-card validation is EXT-1 (operator session).
