# P132-62a + P132-66a — Backend `GET /push/subscriptions` + Hook-Permission Masked `tool_input` & Options

- **Milestone:** `parity-132` / `P132-62a` + `P132-66a` (Lane B — `server.py` exclusive, ZERO edits to `static/`)
- **Branch:** `feat/p132-62a-66a-push-hook-backend` (base `45bc2e9a`) · **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-62a-66a-push-hook-backend`
- **Runner:** `hosts/herdr/brain` → `./.venv/bin/python -m pytest` inside a short PN-23 `SANDBOX` (`/tmp/pXXXXXX`, `trap 'rm -rf "${SANDBOX:?}"' EXIT`)
- **Risk:** `security` (`secrets_mask` mask-before-truncate with multiline PEM; zero push key/token leakage), `devices/auth` (device-gated read surface)

## Specs
- **S1 (`62a`):** un dispositivo emparejado lista suscripciones en `GET /push/subscriptions` (`endpoint_host`, `device`, último status) sin tokens ni claves.
- **S2 (`62a`):** sin emparejar → `403` (lectura device-gated, jamás exenta en `access.py`).
- **S3 (`62a`):** cero secretos por construcción (test explícito de serialización: sin `p256dh`, `auth`, path/token de endpoint ni bearer).
- **S4 (`66a`):** `/hook/permissions` expone `tool_input` capado a 8 líneas + `tool_input_extra_lines` (aditivo, campos existentes intactos).
- **S5 (`66a`):** un secreto (incluyendo PEM multilínea dentro y después de la línea 8) sale enmascarado en `/hook/permissions` (mask ANTES de truncar, outbound-only).
- **S6 (`66a`):** las opciones estructuradas del note se exponen de forma aditiva (`options`) sin romper clientes que usan Allow/Deny binario.

Authorized scope (from `briefs/P132-62a-66a.md`): `GET /push/subscriptions` reads `SubscriptionStore.list()` and returns ONLY `{id, endpoint_host, device, created_at, last_status, last_at}` (or the exact stored fields projected safely); `endpoint_host` is the parsed hostname only; disk reads offload via `asyncio.to_thread`. `/hook/permissions` gains `tool_input` (string representation of the real input, masked via `secrets_mask.mask_text` — unhinted, multiline PEM — BEFORE the 8-line cut, with a per-line/total cap), `tool_input_extra_lines: int` (omitted lines beyond 8; `0` when `<= 8`), and `options` (structured option descriptors when the hook request carries them; binary Allow/Deny untouched). Stored records are never mutated in place.

Assumptions (not in the brief, recorded here):
- `SubscriptionStore` keeps no last HTTP status: `last_status` is derived from the stored `failures`/`last_success` (`ok` / `failing` / `unconfirmed`), and `last_at` is the stored `last_success` epoch; `failures` (consecutive non-gone failures) rides along as a stored field.
- `id` is a one-way SHA-256 fingerprint of the endpoint (16 hex), never the endpoint, so the UI gets a stable per-row key with zero endpoint bytes.
- `WebPushService` exposes no record reader (`subscriptions()` returns endpoints only) and `webpush/*` is outside the allowed surface, so the route reads the store the facade owns (`push._store.list()` via `_push_subscription_rows`), as the brief names `SubscriptionStore.list()` as the source. Follow-up candidate: a public `WebPushService.list_subscriptions()`.
- `options` are an OPTIONAL list on the hook wire request (a string, or `{label, description?, decision?}`); the socket server and the installed hook client forward them only when present (legacy wire payload stays byte-identical); the binary answer contract (`decision: allow|deny`) does not change. At most 8 options; label capped at 120 and description at 240 chars after masking.
- Fail-closed extra: a `PRIVATE KEY` BEGIN fence with no END fence (a body that lost its closing line) masks from the fence to the end — the stock detector needs both fences.
- `HeldPermission.tool_input`/`options` are `repr=False`: a logged or asserted hold never prints the raw input.

## Tasks
- [x] T1 (S1–S3, inline): RED tests in `tests/test_push_subscriptions.py` (NEW) + `tests/test_access.py`
- [x] T2 (S1–S3, inline): `GET /push/subscriptions` in `server.py` (safe projection, `asyncio.to_thread`, 500 on a corrupt store) + `access.py` never-exempt note — commit `3293a372`
- [x] T3 (S4–S6, inline): RED tests in `tests/test_hook_permissions_payload.py` (NEW)
- [x] T4 (S4–S6, inline): `tool_input` projection + `options` in `hook_permissions.py` (`as_payload`, `hold`, socket server, hook client) — commit `03305e8d`
- [x] T5: focused suite + full isolated Unit/API suite GREEN; commits `3293a372` (62a) + `03305e8d` (66a) on the feature branch

Route: inline for every task (worker session, its own feature tab; no parallel units, parent context well under the backstop). Test-first: RED observed for S1–S6 before the implementation, GREEN after.

## Log
- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-31):** Worker `p132-pushhook` started from dossier `parity-132/p132-pushhook`; base `45bc2e9a`, clean tree.
- **L3 (2026-12-31) RED:** `pytest tests/test_push_subscriptions.py tests/test_access.py -q` → `9 failed, 30 passed, 2 errors` (route missing → 404 where 200/500/503 expected; the two `transport` fixtures were undefined in the new module). `pytest tests/test_hook_permissions_payload.py` → collection `ImportError` (new constants/functions absent). The new `test_access.py` pin passed at baseline by construction (default `read` + not exempt) — it is the S2 characterization guard, not the RED signal.
- **L4 (2026-12-31) GREEN (62a) commit `3293a372`:** `pytest tests/test_push_subscriptions.py tests/test_access.py tests/test_access_gate.py -q` → `196 passed in 2.40s`.
- **L5 (2026-12-31) GREEN focused:** `pytest tests/test_push*.py tests/test_hook_permissions*.py tests/test_access.py tests/test_access_gate.py -q` → `358 passed in 14.97s`.
- **L6 (2026-12-31) GREEN full Unit/API (re-run on HEAD `03305e8d`):** `pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q --tb=short` (short PN-23 SANDBOX) → `7766 passed, 2 skipped, 1 warning in 336.48s (0:05:36)`, exit 0.
- **L7 (2026-12-31) Lint:** `uvx ruff check` on the changed files adds only the rules the files already carry (typing generics); the two new test modules are import-sorted. Brain's test commands do not include ruff.
- **L8 (2026-12-31) Verifier:** independent read-only security verification pending (the lead dispatches it after the `done` report). Pre-existing, out of scope, noted for the lead: the legacy `summary` keeps its public provider-prefix hint (`sk_live_…[masked]`) and shares the unterminated-PEM gap; `mask_text` skips a provider key glued to preceding alphanumerics (its documented mid-word exclusion).
- **L9 (2026-12-31) RDD:** `gentle-ai review mode status` → `off (decided by clone_local)`; no native review started, delivery follows ordinary repository policy (no merge, no push).
