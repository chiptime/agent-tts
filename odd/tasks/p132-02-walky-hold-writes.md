# P132-02 — Salidas del hold de Walky: `POST /msg/cancel` (operador) y `POST /msg/drop`

Objective: expose the two operator hold-exit writes (operator cancel + drop) behind the
write gate with audit, so WalkyUI (P132-03) can let the operator take back their own held
message or drop any held message for a pane into the agent's inbox (Q20: deliver-now
intentionally omitted in v1).
Branch: `feat/p132-02-walky-hold-writes` · Delivery: single feature branch, work-unit commits.
Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` (PN-23 SANDBOX
isolation wrapper on every run).

## Specs (verbatim from briefs/P132-02.md)

- **S1:** `POST /msg/cancel` on an operator's own `held` message transitions it to `canceled`, keeps/records reason cleanly, and emits audit event `msg.cancel` (with device, without raw body).
- **S2:** `POST /msg/cancel` on another sender's message (agent or different operator device) returns HTTP 422 with verbatim refusal and leaves the ledger byte-identical.
- **S3:** `POST /msg/drop` on a `held` message targeting `pane_id` transitions it to `waiting_in_inbox` with `reason == "dropped by the operator"`, emits audit `msg.drop`, and the agent still sees the message in its CLI/inbox read.
- **S4:** `POST /msg/drop` on a non-`held` message (or mismatched `pane_id` / unknown `id`) returns HTTP 422/404 honestly and leaves the ledger untouched.
- **S5:** Both `POST /msg/cancel` and `POST /msg/drop` are in `access.py` `_WRITE_RULES`: missing Origin or unpaired device produces the ordinary write denial (401/403), verified by route + access-class tests.
- **S6:** Messages already `typed` are rejected by BOTH `cancel` and `drop` with `"already typed"` refusal and untouched ledger; existing `GET /msg/who`, `GET /msg/pane`, `GET /msg/inbox`, `POST /msg/send` tests remain green.

Brief notes verbatim: cancel applies to the operator's own `held` (or `queued`, cancelable
in existing semantics — `IN_FLIGHT = ("queued", "held")` confirmed); drop releases ANY
`held` message targeting `pane_id`; operator identity is `from_key == f"operator:{device}"`
resolved via `audit_device(request)` (existing `operator_send` pattern). Allowed edit
surface: `walky/service.py` (+ `walky/federation.py` only if needed — NOT needed, parent
methods inherit), `server.py` (2 routes + minimal Pydantic models), `access.py` (the 2
write rules), additive tests in `tests/test_walky*.py` / `test_msg*.py` / `test_access*.py`.

## Tasks

- T1 (S1,S2,S6) inline — service: refactor `cancel` → `_cancel_as`, add `operator_cancel`; RED tests in `tests/test_walky_inbox.py`. Route: inline.
- T2 (S3,S4,S6) inline — service: add `drop`; RED tests in `tests/test_walky_inbox.py`. Route: inline.
- T3 (S1..S4,S6) inline — server: `MsgCancelRequest`/`MsgDropRequest` models + `POST /msg/cancel` + `POST /msg/drop` routes (MessageNotFound→404, WalkyRefusal→422, MsgStoreError→500); route tests in `tests/test_msg_routes.py`.
- T4 (S5) inline — access: register both routes in `_WRITE_RULES`; classify assertions in `tests/test_access.py`; unpaired-denial route tests.
- T5 — full unit/API suite (PN-23 sandbox), work-unit commits, close-out.

## Log

- L1 2026-12-19: operator approved `parity-132` and all 28 defaults (Q1–Q28); briefs are the
  approved plan. Working in worktree `p132-02-walky-hold-writes`, branch
  `feat/p132-02-walky-hold-writes` (base `main` @ `8016d5e9` post-Lote-2).
- L2 2026-12-19: exploration — `WalkyService.cancel` exists for agent panes only
  (`from_key != sender_pane` → "you can only cancel your own messages"; typed → "already
  typed, nothing to take back"; IN_FLIGHT → canceled, read=True, audit `msg.cancel` without
  device key). `drop` does not exist. `GET /msg/who` + `GET /msg/pane` (P132-01) already in
  base. `FederatedWalkyService` inherits `cancel` and will inherit the new methods — local
  ledger only, correct for v1 (crew receipts are `uncertain`, never `held`). Audit shape
  follows `msg.send` (always carries `device`, None for agents). Route refusals: 422
  verbatim; `MessageNotFound` (subclass of `WalkyRefusal`) caught first → 404.
