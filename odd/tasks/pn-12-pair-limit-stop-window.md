# PN-12 — Límite de /pair por identidad Tailscale y ventana de verificación de Stop por harness

Objetivo: key the `/pair` limiter on the Tailscale identity the access gate already
trusts (else today's direct-peer key), and give each harness its own stop
verification window (default 3000 ms) in one table in `send_receipts.py`.
Branch `fix/pn-12-pair-limit-stop-window` · Runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` (with the `_COMMON.md` isolation env).

## Specs

- **S1 — The pairing limiter keys on the Tailscale identity.** When a `/pair` request carries a Tailscale identity that the existing trust rules accept, the limiter keys on that identity; two clients with different identities have independent budgets. A request without an accepted identity keeps exactly today's behavior keyed by the direct peer. The constants (10 per 60 seconds), the 429 response shape and the per-code brute-force cap are unchanged. An identity that is present but untrusted or unparseable never grants a wider budget than today and never blocks pairing more than today.
- **S2 — The Stop verdict is honest and per harness.** Each harness has its own verification window, declared in one table in `send_receipts.py` with today's 3000 ms as the default. A harness that flips within its window is reported as stopped. A harness that provably keeps running is reported as not stopped. A harness whose state could not be confirmed within its window is reported with the existing honest `unverified` outcome and a message that says so, never as «no se pudo detener». The HTTP status codes and the response shape of `/pane/stop` stay as they are for every case that works today; if the honest outcome cannot be expressed inside the existing envelope, stop and report `question` to the lead.
- **S3 — No regression.** Pairing with and without the identity header, the brute-force cap and every existing Stop outcome keep their current responses, audit lines and receipts (pinned by tests against the base). The receipt records and the audit trail are unchanged.

Invariants (brief): reuse the access gate's own trust rules for
`Tailscale-User-Login` (no second parser, never trust the header from an
untrusted peer); fail closed on integrity, never on availability (an identity
problem degrades to today's behavior); the receipts outcome set stays closed;
mask before persisting (no identity value in clear in audit/receipts — none is
recorded at all); never run the `*_live.py` mux tests.

## Tasks

- T1 (S1, S3-pair): `pair_limit_key` in `pairing.py` + `/pair` handler wiring in `server.py`; RED→GREEN in new `tests/test_pair_identity_limit.py` + API pins in `tests/test_pairing_api.py`; route: inline. Commit: `0f83e04` (RED observed: AttributeError missing `pair_limit_key`; GREEN: 149 pairing tests + 157 access-gate regression tests pass).
- T2 (S2, S3-stop): per-harness window table + `stop_window_ms` lookup in `send_receipts.py`, consumed by `tools.stop_pane` — **BLOCKED: consumption line is `tools.py:3704`, outside the allowed surface; question sent to the lead**. Table+lookup+pure tests are in-surface; wiring waits for the lead. Commit: (pending)
- T3: full verification (focused, unit/API suite, JS) with the isolation env; close. Commit: (pending)

## Verification

(required commands and observed results — filled at T3)

## Log

- L1 (2026-12-13): Operator approved the parity-next roadmap and wave 1; the briefs ARE the approved plan (dossier PN-12 + _COMMON). Evidence: parity audit AU-02-security B5 (limiter keys on `request.client.host`, `server.py:4798`, constants `pairing.py:75-76`, limiter `pairing.py:1036-1059`; behind `tailscale serve` every remote phone shares loopback's bucket) and AU-06-mux B6 (`VERIFIED_STOP_WAIT_MS = 3_000` at `send_receipts.py:177` serves every harness; `/pane/stop` at `server.py:4290`).
- L2 (2026-12-13): Evidence for the S2 shape: PC-06c-t4-live row 1 (2026-12-10) — a claude turn was verifiably interrupted (claude's own screen words) yet kept `working` past the shared 3 s envelope (pending background-shell bookkeeping) → honest `unverified` for a stop that really happened. Claude is the only harness with observed slowness; codex/opencode/agy were accredited with clean `stopped` inside 3 s. Proposed design: `STOP_WINDOWS_MS = {"claude": 8_000}` in `send_receipts.py`, `stop_window_ms(agent_kind)` defaulting to `VERIFIED_STOP_WAIT_MS`; consumption is `tools.stop_pane`'s `agent_wait` timeout — `tools.py:3704`, outside the surface.
- L3 (2026-12-13): SURFACE BLOCKER on T2 — S2's only consumption point is `tools.py:3704` (`VERIFIED_STOP_WAIT_MS` → `stop_window_ms(target.agent)` + import). `tools.py` is not in the brief's allowed surfaces. Per dossier step 4 and `_COMMON.md` limits, reported `question` to the lead; T2 wiring waits. In-scope work continues with T1 first.
- L4 (2026-12-13): T1 done and committed `0f83e04` (S1 + S3 pair pins). Verification (isolation env per `_COMMON.md`, scratch `mktemp -d` recorded in `/tmp/pn12-scratch-path`): `pytest tests/test_pair_identity_limit.py tests/test_pairing_api.py tests/test_pairing.py` → 149 passed; differential gate suites `tests/test_access_gate.py tests/test_security_access_regressions.py` → 157 passed. S3 stop-side pins already exist untouched (`test_send_receipts.py` classify_stop pins incl. the honest `unverified` message; `test_pane_stop.py` HTTP mapping pins) — S2 must not change any of them except the wait-timeout pin at `test_send_receipts.py:622` when claude's window lands.
