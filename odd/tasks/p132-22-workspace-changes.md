# P132-22 — Backend `/workspace/*`: mask_text security fix, multi-repo discovery, per-file diff, POST /workspace/exist

Objective: close the active security gap (unmasked outbound `/workspace/*` content), add bounded
nested repo discovery, additive per-file/scoped changes params, and wire `POST /workspace/exist`.
Branch: `feat/p132-22-workspace-changes` (base `main` @ post-Lote-1). Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain` with PN-23 SANDBOX isolation.

## Specs (verbatim from odd/roadmaps/parity-132/briefs/P132-22.md)

- **S1:** `workspace.list_repos` finds 3 nested repos, skips a decoy `.git` under `node_modules`, clamps `depth` to 1..4, sets `truncated=True` past 20 repos, and refuses a symlinked repo escaping root (`available: False` / containment error, PN-30/PN-33 intact).
- **S2:** Outbound `diff` from `/workspace/changes`, `content` from `/workspace/file`, and snippets from `/workspace/search` mask secrets (`ghp_...`, `api_key=...`, multiline PEM) **BEFORE** any truncation (tested with a secret placed both early and near/across the cap boundary).
- **S3:** `GET /workspace/changes?path=<file>` returns the diff for ONLY that file (zero hunks from other files); `?repo=<subrepo>` scopes to that contained subrepo; omitting new query params preserves byte-compatible characterization with existing callers.
- **S4:** `POST /workspace/exist` returns `{"exists": [...]}` for valid ≤64 paths, HTTP 400 for >64 paths, HTTP 200 `{"exists": []}` when pane/cwd is unavailable (never 500), and requires device auth (unpaired → same 403 as `/workspace/tree`).
- **S5:** Remote crew panes on `/workspace/*` (including `/workspace/exist`) still refuse honestly (fail-closed until `P132-29`).
- **S6:** All `tests/test_workspace*.py` and full unit/API suite pass in isolated `SANDBOX`.

## Tasks

- T1 — S2 mask-before-truncate in `workspace.py` (read_file content, git_changes diff, search snippets) + route-level tests · route: inline · commit: 9a9189ef ✅
- T2 — S1 `workspace.list_repos` (bounded nested discovery, depth clamp 1..4, MAX_REPOS=20, MAX_WALK_ENTRIES=5000, IGNORED_DIRS skip, rev-parse verify, realpath containment) · route: inline · commit: 0a7b4201 ✅
- T3 — S3 additive `/workspace/changes` params (`repo`, `path`, `view`, `ref`, `depth`, `nested`) + byte-compat characterization · route: inline · commit: b2b043d4 ✅
- T4 — S4+S5 `POST /workspace/exist` route + Pydantic model + device-gate/crew-refusal tests · route: inline · commit: 0c92b216 ✅
- T0 — ReDoS fix (lead-approved surface widening): bound `_KEY_SEP_RE` key length `{0,64}` in `secrets_mask.py` + runtime-bound regression tests · route: inline · commit: 39d2bf37 ✅

## Log

- L1 (2026-12-19): operator approved parity-132 and all defaults (Q1–Q28) on 2026-12-19; fleet worker p132-wschg owns P132-22 per dossier. Security priority: mask BEFORE truncate on /workspace/file, /workspace/changes, /workspace/search + multi-repo list_repos + per-file diff + POST /workspace/exist wiring. Allowed surface: workspace.py, server.py (/workspace/* routes only), tests/test_workspace*.py, this file.
- L1a: Design decision (in-scope technical detail) — masking happens INSIDE workspace.py functions (read_file / git_changes / search_workspace), before each truncation step, because the pre-truncation text only exists there; server.py-side masking would run after truncation and violate the AGENTS.md rule. A bounded mask window (1 MiB) caps regex cost on pathological multi-MB diffs/files while always covering the served portion (≤256 KB diff / ≤64 KB content).
- L1b: Design decision — `list_repos` walks BFS from the pane cwd (root included as `"."` when it verifies as a repo), candidates = real dirs (nofollow) containing a `.git` entry, verified with `git rev-parse --is-inside-work-tree` (GIT_TIMEOUT_S); symlinked dirs are never candidates nor descended (parity with list_tree); the `?repo=` escape refusal rides the shared `_realpath_outside_error` so a symlinked repo named directly answers `available: False` with the containment error.
- L1c: Design decision — byte-compat: a `/workspace/changes` call with NONE of the new params (repo/path/view/depth/nested; `ref` alone is legacy) returns EXACTLY today's key set; `repos` is included only when a new param is used and `nested` is not explicitly false.
- L2 (2026-12-19, lead): surface widened (Option A approved) to `secrets_mask.py` + `tests/test_secrets_mask.py` for the ReDoS one-line bound; fix committed standalone @ 39d2bf37 (RED 42.7s/44.3s observed on 64KB single-line runs → GREEN 99 passed, <2s bound). T1 masking follows in its own work-unit commit.
- L3 (2026-12-19): mask conservativeness note — the provider-key look-behind `(?<![A-Za-z0-9])` deliberately leaves mid-word matches, so a secret GLUED to alnum padding (minified line ending in `ghp_…`) is not masked by design; tests use newline-separated secrets (realistic shape). Cap-boundary test for the diff needed the token INSIDE the served 256 KB window (a giant pad pushes it past the cut — no leak either way, but the placeholder becomes unobservable).
- L4 (2026-12-19): depth semantics adopted from Collie `discoverRepos`: absolute LEVELS below the pane cwd (default 2 = levels 1–2); the brief's 3-repo monorepo case runs at depth=3. `truncated` fires only when a candidate PAST MAX_REPOS verifies (exactly-at-cap walks report every repo, truncated False) — honest "information was cut" semantics.
- L5 (2026-12-19): test-double gotchas — `crew_remote_peer` consults `tools.pane_info` for host-shaped local ids when a gateway exists (StubTools needs pane_info answering the real agent, else the id reads as an unroutable crew host → 422); OpenAPI method keys are lowercase while `access.classify` is case-sensitive.
- L6 (2026-12-19): verification evidence — family suite (test_workspace*.py + test_secrets_mask.py): 270 passed / 0 failed in 4.84s (SANDBOX-isolated). Full unit/API suite: see L7.
- L7: verifier pending — no dedicated verifier inside this session; lead dispatches independent verification.
