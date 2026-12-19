# P132-01 — Walky lectura operador: `GET /msg/who` + `GET /msg/pane` no-mutante

Objective: expose two read-only, device-gated operator endpoints for Walky-Talky
without mutating agent inbox state.
Branch: `feat/p132-01-walky-read` (base `main` @ `e70b670e`) · Worktree:
`/home/bruno/Code/personal/agent-tts-worktrees/p132-01-walky-read`
Delivery: work-unit commits on the branch; no push, no merge.
Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` with PN-23
sandbox isolation (`SANDBOX=$(mktemp -d /tmp/p132-XXXXXX)`, trap rm, never real HOME).

## Specs (verbatim from briefs/P132-01.md)

- **S1:** `GET /msg/pane?pane_id=<id>` returns bidirectional messages for that pane (received + operator-sent), newest first, and leaves the `read` field of EVERY message and the ledger file hash **byte-identical** before and after the call.
- **S2:** `GET /msg/pane` for an unknown pane returns HTTP 200 with an honest empty list (`{"pane_id": ..., "messages": []}`), never 404 or 500; `limit` is clamped cleanly (1..200).
- **S3:** `GET /msg/who` without crew returns local rows; with a mocked crew peer unreachable, includes the `[host] unreachable` row; `label` strings pass through `mask_text` before returning.
- **S4:** Both `GET /msg/who` and `GET /msg/pane` sit behind the ordinary device read gate (no device-exempt entry): without a paired device token they return the exact same 401/403 denial as `GET /load`.
- **S5:** Existing `GET /msg/inbox` and `POST /msg/send` behavior is unchanged (characterization test passing).

Allowed edit surface: `walky/service.py`, `walky/federation.py` (only if pass-through
needed), `server.py` (ONLY the two new GET routes + minimal wiring), `tests/test_walky_*.py`
/ `tests/test_msg_routes.py`, this file. No `static/`, no `access.py`, no `/msg/inbox` changes.

Assumptions (marked, from source spec A132-06 §C.1): bodies stay in clear in the
response (they are already in clear in the 0600 ledger; the route inherits the device
gate, never exempt). Empty `pane_id` → 422 like `GET /msg/inbox` (missing parameter,
distinct from an unknown pane which is 200/empty). `WalkyRefusal` from `who()` (mux
down) → 422 verbatim, same as `POST /msg/send`.

## Tasks

- T1 [x] [S1,S2] `WalkyService.list_for_pane(pane_id, limit)`: read-only filter over
  `MessageStore.all()` (`to_pane == pane_id or from_key == pane_id`), newest first,
  limit clamped 1..200 default 50. Route: inline. RED (11 failing) → GREEN
  (commit a75152d5).
- T2 [x] [S1] Federation pass-through via `_pane_log_rows` hook: crew-outbox receipts
  merged, still read-only (commit a75152d5).
- T3 [x] [S2,S4] `GET /msg/pane` route: device-gated read, 200 empty unknown pane,
  422 empty `pane_id`, limit clamp proven at HTTP level (commit b92ab7f0).
- T4 [x] [S3,S4] `GET /msg/who` route: wraps `who()`, `mask_text` on labels, crew
  `[host] unreachable` row proven with stub gateway; mux-down → 422 verbatim
  (commit b92ab7f0).
- T5 [x] [S5] Characterization: pane log leaves `/msg/inbox` intact; existing
  TestSend/TestInbox suites green (part of commits a75152d5 + b92ab7f0).
- T6 [x] Focused suites green; full unit/API suite green once; commits + mirror done.

## Verification (observed)

- `tests/test_walky_pane_log.py` + `tests/test_msg_routes.py` + all walky/federation/
  crew-msg suites: **102 passed**.
- Full unit/API suite (PN-23 sandbox isolation, separate invocation per command):
  `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e
  --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`:
  **6171 passed, 2 skipped, 1 warning in 216.20s** — 0 failures.
- No `static/` change → JS and browser suites not applicable.
- Differential: all changed code paths are additive (new method, new routes, one
  export); existing `/msg/*` behavior pinned by the pre-existing TestSend/TestInbox
  suites, still green.
- verifier: pending (lead dispatches the independent verifier).

## Log

- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults (`Q1–Q28`) on
  2026-12-19; briefs are the approved plan. Work started in this tab.
- L2 (2026-12-19): Implementation notes. Test-side fixes during RED: local `env()`
  helper (store_cli's has a different signature), a two-pane mux seed (self-send is
  refused by the service), and a clock advance so the operator note is genuinely
  newer than the agent question (tie order is ledger insertion order). Route-level
  ledger immutability proven by sha256 of `messages/ledger.json` before/after the
  call (S1); `read` fields asserted unchanged in both suites. Decision: empty
  `pane_id` → 422 (missing parameter, consistent with `/msg/inbox`), unknown pane →
  200 empty (S2); `who()` mux-down refusal → 422 verbatim, same mapping as
  `POST /msg/send`. Outbox receipts (id `host:bm_…`) join the log when the pane
  matches `to_pane`/`from_key`, so federated conversations stay bidirectional.
