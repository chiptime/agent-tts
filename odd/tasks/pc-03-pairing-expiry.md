# PC-03 pairing-expiry

Objective: an expired device frees its label — re-pairing with an expired
entry's label replaces it atomically; live/no-expiry duplicates stay rejected.
Branch: `fix/pc-03-pairing-expiry` (base `main` @ `6895daf`). Delivery: single
work-unit commit on this branch (fleet; lead integrates). Test runner:
`cd hosts/herdr/brain && uv run --extra dev python -m pytest` (each suite in
its own process).

## Specs

- S1 (operator decision D1, verbatim): "An expired device frees its label:
  when a new device is added with the label of an EXPIRED entry, that expired
  entry is replaced atomically (exactly one entry with that label remains: the
  new one), and the replacement is audited. A duplicate label of a NON-expired
  (live or no-`expiresAt`) device is still rejected exactly as today."
- S2 (rule a): re-pair with an expired device's label succeeds and leaves
  exactly one entry, the new one.
- S3 (rules b+c): duplicate of a live device is still rejected; duplicate of a
  device without `expiresAt` is still rejected.
- S4 (rule d): the expiry boundary `now == expiresAt` counts as expired
  (matches `device_expired`).
- S5 (rule e): the API path (`test_pairing_api.py`) shows the same through the
  public route, including status codes and persisted registry.
- S6 (audit): the replacement is audited by reusing the existing audit path.
  Assumption (verified by reading, no test): the existing `pair` audit line in
  `server.py` fires on every successful `claim`, which now covers the
  replacement; no change outside the zone is needed. The CLI `pair` verb only
  mints codes; the claim happens via POST /pair.
- S7 (risk line, dossier): "Close every code change with `Risk: item 2 (auth:
  device label reuse)` in your doc."

Risk: item 2 (auth: device label reuse) — HIGH RISK milestone PC-03; independent
verifier is the lead's call.

## Tasks

- T1 (S2-S5): RED tests — `tests/test_pairing.py`: (a) expired-label
  replacement leaves exactly one entry; (b) live duplicate rejected;
  (c) no-expiry duplicate rejected (pinned by the existing roundtrip test,
  kept); (d) `now == expiresAt` boundary replaces; store-level `claim`
  replacement persists one entry. `tests/test_pairing_api.py`: (e) POST /pair
  over an expired label → 200 + one entry on disk; live duplicate → 400
  `duplicate-label`, registry unchanged. Route: inline. Status: DONE.
- T2 (S1): GREEN — `add_device` uses `device_expired(existing, device["now"])`
  for the label clash and replaces expired clashes atomically. Route: inline.
  Status: DONE.
- T3 (S2-S5, S7): checks — focused pair suites, full unit/API suite (C4),
  ruff (or documented skip), differential check base-vs-change for shared
  commands (`devices list|revoke|restore`, POST /pair), work-unit commit with
  `Risk: item 2 (auth: device label reuse)` recorded here. Route: inline.
  Status: DONE.

## Log

- L1 (D1 verbatim, operator decision, from the fleet dossier): "An expired
  device frees its label: when a new device is added with the label of an
  EXPIRED entry, that expired entry is replaced atomically (exactly one entry
  with that label remains: the new one), and the replacement is audited. A
  duplicate label of a NON-expired (live or no-`expiresAt`) device is still
  rejected exactly as today."
- L2 (S6 audit resolution): callers mapped. `PairingStore.claim` (pairing.py)
  is the only production caller of `add_device`; the HTTP route POST /pair
  (server.py) wraps `claim` and already audits EVERY successful claim with the
  `pair` audit line (`action: "pair"`, detail label, device attribution) — the
  CLI `pair` verb only mints pending codes, the claim itself always goes
  through the route. So the replacement is audited by the existing line with
  NO change outside the zone (server.py, audit.py untouched).
- L3 (RED observed, before the implementation): 4 failed / 2 passed —
  FAILED `test_add_device_replaces_an_expired_entry_sharing_the_label`,
  `test_add_device_counts_the_expiry_boundary_as_expired`,
  `test_claim_replaces_an_expired_device_with_the_same_label`,
  `test_pair_replaces_an_expired_device_label_through_the_route`;
  PASSED (base-behavior pins, stay green):
  `test_add_device_still_refuses_a_live_device_label_duplicate`,
  `test_pair_duplicate_of_a_live_label_is_refused_through_the_route`;
  rule (c) is pinned by the pre-existing
  `test_add_and_remove_device_roundtrip` duplicate assertion. Two test-harness
  corrections during RED setup (not behavior changes): GET /devices needs the
  bearer once enforcement is on; the duplicate-retry mints UNPINNED so the
  request label decides (a pinned pending label would win over "tablet").
- L4 (GREEN): `add_device` now refuses only LIVE label clashes
  (`not device_expired(existing, device["now"])`) and filters out every
  same-label survivor before appending the new entry — exactly one entry with
  the label remains, atomic in the single returned registry `claim` persists.
  Focused suites after: `tests/test_pairing.py tests/test_pairing_api.py` →
  126 passed.
- L5 (checks): full unit/API suite C4
  (`uv run --extra dev python -m pytest tests/ --ignore=tests/browser
  --ignore=tests/e2e`) → 5329 passed, 0 failed (the 14 documented
  environment-dependent baseline failures all pass in this environment).
  Ruff: SKIPPED — no `[tool.ruff]` section in `hosts/herdr/brain/pyproject.toml`
  (ruff is configured for `engine/` only), per the dossier's skip clause.
- L6 (differential, base `main` @ 6895daf vs change, scratch
  `/tmp/opencode/pc03-diff`): scripted probe ran identical steps on both
  packages (CLI subprocesses + FastAPI TestClient route), timestamps scrubbed.
  ONLY differences = the authorized D1 delta: `pair.expired.status` 400→200;
  the replaced registry (`["phone","tablet","laptop"]` →
  `["tablet","laptop","phone"]`, new entry last); the stale bearer now answers
  `dispositivo no emparejado` instead of `dispositivo caducado` (the expired
  entry is gone). IDENTICAL: `devices list` before/after revoke, `devices
  restore`, duplicate-live 400 `duplicate-label` + unchanged registry + alive
  pending + retry 200. Probe script: `/tmp/opencode/pc03-diff/diff_probe.py`;
  transcripts `base.json` / `changed.json`. Scratch dirs kept for the
  verifier: `/tmp/opencode/pc03-diff/{arch,state-base,state-changed}` (C5
  exception noted: the dossier prescribed `mktemp -d` scratch).
- L7 (commit): work-unit commit on `fix/pc-03-pairing-expiry` — see git log;
  contains pairing.py + both test files + this doc.
- L8 (verifier probes folded, post-verification unit): independent verifier
  pairexp-v returned PASS S1-S7 / 0 blockers on the L7 commit; its 11 probe
  file (read-only scratch, not committed) was mapped against our tests and
  every probe not already covered was folded into the two zonal test files —
  10 new tests + 2 extended (V5 refusal side into the boundary test; V6's
  file-bytes+mode assertion into the existing duplicate-route test; V1's
  neighbor/mode assertions, V2 audit parity, V3/V4 store-level boundary pair,
  V7/V7b no-expiry + explicit-null route refusals, V8 hand-edited duplicate
  expired entries, V9 gate old/new bearer, V10 revoke handle, V11 pinned
  label) + `_write_registry` now seeds 0600 and a `_registry_snapshot`
  (sha256, S_IMODE) helper per file. Probe coverage is now complete: V1-V11.
  Result: `uv run --extra dev python -m pytest tests/test_pairing.py
  tests/test_pairing_api.py` → 136 passed (was 126). Committed as
  `test(brain): ...` on the same branch. Lead advisory (no action): the
  replacement audits as a plain pair line; a marker would need server.py.
  Risk: item 2 (auth: device label reuse) — tests only, production code
  unchanged in this unit.
