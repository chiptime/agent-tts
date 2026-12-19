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

- T1 (S1,S2,S6) inline — service: refactor `cancel` → `_cancel_as`, add `operator_cancel`; RED tests in `tests/test_walky_inbox.py`. Route: inline. ✅ commit 000dda51 (RED observed: 10 AttributeError; GREEN: 68 passed incl. delivery/store_cli/b2/federated).
- T2 (S3,S4,S6) inline — service: add `drop`; RED tests in `tests/test_walky_inbox.py`. Route: inline. ✅ commit 000dda51 (same RED/GREEN cycle).
- T3 (S1..S4,S6) inline — server: `MsgCancelRequest`/`MsgDropRequest` models + `POST /msg/cancel` + `POST /msg/drop` routes (MessageNotFound→404, WalkyRefusal→422, MsgStoreError→500); route tests in `tests/test_msg_routes.py`. ✅ commit c76d8dda (RED: 10 route failures; GREEN: 59 passed).
- T4 (S5) inline — access: register both routes in `_WRITE_RULES`; classify assertions in `tests/test_access.py`; unpaired-denial route tests. ✅ commit c76d8dda (RED: classify assertion; GREEN included above).
- T5 — full unit/API suite (PN-23 sandbox), work-unit commits, close-out. Before the locking correction: 6543 passed / 2 skipped / 0 failed in 197.56s. After the correction: focused suite 157 passed. Independent verifier pending.
- T6 (S1,S3,S6) delegated — serialize hold exits against delivery; `bc62c383`. RED: 6 failed, 6 passed; GREEN: 12 passed. Solo cross-process CLI cancellation remains a pre-existing, out-of-scope limitation.

## Verification evidence

- Author (foreground, PN-23 SANDBOX wrapper, observed): focused 59 passed
  (`test_walky_inbox.py` + `test_msg_routes.py` + `test_access.py`); compat set 68 passed
  (`test_walky_delivery.py` `test_walky_store_cli.py` `test_b2_recheck.py`
  `test_federated_msg_entrypoints.py` `test_walky_federation.py`); full unit/API suite
  `python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e
  --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`
  → 6543 passed, 2 skipped, 0 failed in 197.56s, before the locking correction.
- After locking correction `bc62c383`, PN-23 isolated `uv run --extra dev python -m pytest
  tests/test_walky*.py tests/test_msg_routes.py tests/test_access.py -q` → 157 passed in
  124.93s. A post-correction full unit/API suite was not run.
- Independent verifier (gentle-ai-verify, 2 attempts): attempt 1 = structural-only —
  scope confined to allowed surface (`git diff --name-only 8016d5e9..HEAD`: exactly the 6
  brain files + task doc), code paths inspected clean, probes declined (wrapper policy
  conflict). Attempt 2 (corrected wrapper, fresh scratch copy) = both suites green, exit 0
  (59 + 33 passed), worktree clean before/after; its taxonomy keeps per-S# "independent
  spec closure" open (probes were the writer's tests; no baseline differential authored).
  Recorded verdict: **functional evidence observed by an independent process; independent
  probe authorship pending** → lead may dispatch its own verifier for full S# closure.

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
- L3 2026-12-19: completed. S1 ✅ (route+service: cancel own held → canceled, reason
  recorded, audit msg.cancel with device, body never in audit — asserted). S2 ✅ (other
  device + agent message → 422 verbatim "you can only cancel your own messages", ledger
  digest byte-identical). S3 ✅ (drop held → waiting_in_inbox, reason "dropped by the
  operator", audit msg.drop device/pane/id/outcome, service.inbox (agent CLI surface) still
  lists it, tick never types it). S4 ✅ (typed/mismatched pane/other states → 422, unknown
  id → 404, digests invariant). S5 ✅ (both in _WRITE_RULES; classify write + check_access
  ORIGIN_REQUIRED + device_exempt False; unpaired route 403 identical to /msg/send). S6 ✅
  (typed refused by both verbatim; all pre-existing msg tests green in full suite).
  Commits: 000dda51 (service, 195+), c76d8dda (routes+gate, 384+), 2b94d9e4 + this commit
  (docs). Deliver-now intentionally omitted (Q20).
- L4: The initial hold exits did not share the delivery operation lock. The correction
  uses a reentrant in-process lock for the solo server and the existing federated
  operation lock for crew, covering HTTP operator cancel/drop against server tick. The
  pre-existing solo CLI-cancel versus server-tick cross-process boundary remains: the
  solo lock is process-local, and no new ledger lock file was introduced. The lead
  approved that boundary as outside P132-02. Independent verification is pending.
