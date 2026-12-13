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

- T1 (S1, S3-pair): `pair_limit_key` in `pairing.py` + `/pair` handler wiring in `server.py`; RED→GREEN in new `tests/test_pair_identity_limit.py` + API pins in `tests/test_pairing_api.py`; route: inline. Commit: `b8c1cfb` (RED observed: AttributeError missing `pair_limit_key`; GREEN: 149 pairing tests + 157 access-gate regression tests pass).
- T2 (S2, S3-stop): per-harness window table `STOP_WINDOWS_MS` + `stop_window_ms` (sole reader; `VERIFIED_STOP_WAIT_MS` is the table default — one source of truth) in `send_receipts.py`; tools wiring = the two lead-approved lines (import + `agent_wait(pane_id, "idle", stop_window_ms(target.agent))`); pin `test_send_receipts.py:622` updated to claude's window; new `tests/test_stop_window.py` proves the lookup AND that `tools.stop_pane` consults the table (claude → 8000, codex → 3000). Route: inline. Commit: `ebd4874` (RED: ImportError missing `STOP_WINDOWS_MS`; GREEN: 123 stop/receipts tests pass).
- T3: full verification (focused, unit/API suite, JS) with the isolation env; close. Commit: `a208955` (doc) + this doc commit. DONE — results below.

## Verification

(all commands run with the `_COMMON.md` isolation env: `HOME`, `TMPDIR`,
`HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` exported to
`mktemp -d /tmp/pn12-XXXX` outside the worktree; the scratch path was
reported to the lead and left for their cleanup)

- `uv run --extra dev python -m pytest tests/test_pair_identity_limit.py tests/test_pairing_api.py tests/test_pairing.py` → **149 passed** (S1 focused).
- `uv run --extra dev python -m pytest tests/test_access_gate.py tests/test_security_access_regressions.py` → **157 passed** (differential: gate suites sharing the /pair trust path).
- `uv run --extra dev python -m pytest tests/test_stop_window.py tests/test_send_receipts.py tests/test_stop_capabilities.py tests/test_pane_stop.py` → **123 passed** (S2 focused).
- `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` → **5825 passed, 2 skipped, 0 failed** in 193.06 s.
- `node --test tests/js/` → **966 pass, 0 fail**.
- Browser suite: not run — no `static/` change (per `_COMMON.md` and the brief).
- `*_live.py` mux tests: never run (invariant). No keys ever sent to a real pane.

## Verifier verdict per S#

- **S1: verifier pending** (self-check: all acceptance rows covered by `test_pair_identity_limit.py` — accepted identity keys the bucket, two identities never share a bucket, absent/untrusted/empty/no-config degrade to the exact peer key, constants 10/60 pinned, identity+peer budgets independent over the unchanged limiter, API-level identity-vs-peer 429s and byte-shaped 429/200 responses pinned).
- **S2: verifier pending** (self-check: table `{"claude": 8000}` in `send_receipts.py` with `stop_window_ms` as sole reader; `stop_window_ms` is the only consumption of the default; tools waits `stop_window_ms(target.agent)`; claude pin 8000, codex pin 3000; outcome set/classification/HTTP mapping untouched — existing outcome pins pass verbatim).
- **S3: verifier pending** (self-check: the pre-existing pairing/stop/audit/receipt pins passed unchanged in the full suite; the ONLY base-behavior test edited is the wait-timeout pin at `test_send_receipts.py:622`, which asserts S2's new claude window — no response, audit line or receipt changed).

## Known gaps

- Independent verifier: pending — the lead dispatches it (dossier forbids spawning one myself).
- The claude window value (8000 ms) is evidence-bounded, not stop-watch measured: PC-06c row 1 only proves the flip exceeded 3000 ms; no measured upper bound exists. Client side: the `/pane/stop` fetch (static/app.js:3532, `withDeviceAuth` merges headers only) declares NO timeout (no AbortController/signal) — the effective bound is the browser's ~300 s give-up, so 8000 ms keeps a wide margin. Numbers for the report: client = no explicit fetch timeout (browser ~300 s), server claude window = 8000 ms.

## Log

- L1 (2026-12-13): Operator approved the parity-next roadmap and wave 1; the briefs ARE the approved plan (dossier PN-12 + _COMMON). Evidence: parity audit AU-02-security B5 (limiter keys on `request.client.host`, `server.py:4798`, constants `pairing.py:75-76`, limiter `pairing.py:1036-1059`; behind `tailscale serve` every remote phone shares loopback's bucket) and AU-06-mux B6 (`VERIFIED_STOP_WAIT_MS = 3_000` at `send_receipts.py:177` serves every harness; `/pane/stop` at `server.py:4290`).
- L2 (2026-12-13): Evidence for the S2 shape: PC-06c-t4-live row 1 (2026-12-10) — a claude turn was verifiably interrupted (claude's own screen words) yet kept `working` past the shared 3 s envelope (pending background-shell bookkeeping) → honest `unverified` for a stop that really happened. Claude is the only harness with observed slowness; codex/opencode/agy were accredited with clean `stopped` inside 3 s. Proposed design: `STOP_WINDOWS_MS = {"claude": 8_000}` in `send_receipts.py`, `stop_window_ms(agent_kind)` defaulting to `VERIFIED_STOP_WAIT_MS`; consumption is `tools.stop_pane`'s `agent_wait` timeout — `tools.py:3704`, outside the surface.
- L3 (2026-12-13): SURFACE BLOCKER on T2 — S2's only consumption point is `tools.py:3704` (`VERIFIED_STOP_WAIT_MS` → `stop_window_ms(target.agent)` + import). `tools.py` is not in the brief's allowed surfaces. Per dossier step 4 and `_COMMON.md` limits, reported `question` to the lead; T2 wiring waits. In-scope work continues with T1 first.
- L4 (2026-12-13): T1 done and committed `b8c1cfb` (S1 + S3 pair pins). Verification (isolation env per `_COMMON.md`, scratch `mktemp -d` recorded in `/tmp/pn12-scratch-path`): `pytest tests/test_pair_identity_limit.py tests/test_pairing_api.py tests/test_pairing.py` → 149 passed; differential gate suites `tests/test_access_gate.py tests/test_security_access_regressions.py` → 157 passed. S3 stop-side pins already exist untouched (`test_send_receipts.py` classify_stop pins incl. the honest `unverified` message; `test_pane_stop.py` HTTP mapping pins) — S2 must not change any of them except the wait-timeout pin at `test_send_receipts.py:622` when claude's window lands.
- L5 (2026-12-13): Lead granted `tools.py` for exactly two lines (import `stop_window_ms`, wait `stop_window_ms(target.agent)`), with four conditions: single source of truth (done — `VERIFIED_STOP_WAIT_MS` is the table's default, `stop_window_ms` the sole reader), bound by the client timeout (done — read static/app.js:3532 + `withDeviceAuth` (app.js:7773): the fetch declares NO timeout/signal, browser gives up ~300 s, so 8000 ms fits with a wide margin; both numbers reported), honest outcomes and HTTP contract untouched (done — no outcome/shape edit), tests updated (done — pin 622 → 8000, new `test_stop_window.py` proves the table lookup AND real `tools.stop_pane` consultation, base behavior pinned per other harness).
- L6 (2026-12-13): T2 committed `ebd4874`; full verification green (5825 passed / 2 skipped unit-API; 966 JS; browser n/a). Worktree clean; verifier pending — reported done to the lead.
