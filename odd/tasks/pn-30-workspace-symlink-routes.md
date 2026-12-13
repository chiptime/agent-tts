# PN-30 — The `/workspace/*` routes refuse symlink escapes, and a test proves it

Objective: pin the symlink-escape refusals of the `/workspace/*` HTTP routes with route-level tests (test-only milestone, lane C: no `src/` change). Branch `test/pn-30-workspace-symlink-routes` · worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-30-workspace-symlink-routes` (base `main` @ `9b937c5`) · delivery: work-unit commits on the branch, no push/merge · test runner: `uv run --offline --no-sync --extra dev python -m pytest` from `hosts/herdr/brain`.

Allowed edit surfaces (brief): `hosts/herdr/brain/tests/test_workspace_symlink_routes.py` (new), `hosts/herdr/brain/docs/` (unused: no doc lists these guarantees), `odd/tasks/pn-30-workspace-symlink-routes.md` (this doc).

## Specs

- **S1 — Route-level tests pin the refusal.** Through the public HTTP interface (the app's test client, the way `tests/test_workspace_routes.py` already drives the routes): a read of a file that is a symlink pointing outside the pane root is refused; a listing that contains a symlinked directory shows the entry and does not descend into it; every write or focus route under `/workspace/*` that takes a path refuses a path that escapes through a symlink. Each test pins the status and body the implementation gives today.
- **S2 — A test that finds a real escape stops the milestone.** If any probe shows that a route lets a symlink escape the root, do NOT fix it here: report it in your report as a security finding with the request and the response that prove it, and leave the failing probe in the file as `xfail(strict=True)` with a reason naming the finding.
- **S3 — Each new test is live.** Prove it: with the guard neutralized in a scratch copy of the module (never in the worktree), each test fails. Paste the output.
- **S4 — Nothing else moves.** No file under `src/` changes; every existing test keeps passing unchanged.

## Tasks

- T1 — S1 — inline — new `tests/test_workspace_symlink_routes.py`, 6 pins: file-symlink read refused and symlinked-dir escape refused (`GET /workspace/file`); symlinked dir listed-not-descended and subpath escape refused (`GET /workspace/tree`); path-shaped `workspace_id` fail-closed 422 plus an OpenAPI surface pin for the write/focus class (`POST /workspace/focus`). GREEN vs the real guard: 6 passed. Commit: `4be50d5`
- T2 — S2 — inline — no probe found an escape: no `xfail(strict=True)` entry, no security finding (evidence: the GREEN run of T1 against the real guard). No diff.
- T3 — S3 — inline — RED-A (scratch `/tmp/pn30-red-ySQd/pkg`: `workspace.py` realpath containment neutralized, `is_dir` made to follow symlinks plus descent guard dropped, `server.py` unknown-id fail-close fail-open): **5 failed, 1 passed**; RED-B (scratch `/tmp/pn30-redb-9ksE/pkg`: `WorkspaceFocusRequest` grows a `path` field): **1 failed, 5 passed**. Every test has an observed RED condition. No diff.
- T4 — S4 — inline — `git diff --stat main...HEAD` lists only the test file and this doc, nothing under `src/`; focused 4-file suite 67 passed; unit/API suite 5871 passed, 2 skipped, 0 failed. Commit: `4be50d5` (test evidence); doc commit: `15b52b0`.
- V — independent verifier — pending: the lead dispatches verification (no dedicated verifier in this tab; self-checks are recorded in L4 but are NOT the independent verdict).

## Log

- L1 (2026-12-13, verbatim operator approval): «The operator approved the roadmap and wave 1 on 2026-12-11: the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab.» Tracker task c0f9d115 (verbatim): «Brain: pinear con test el rechazo de symlinks fuera del workspace en /workspace/* (implementado, sin test)».
- L2 (2026-12-13): Environment: `uv sync --extra dev` run once in THIS worktree's `hosts/herdr/brain` (never the main checkout). Every test command ran with isolation `HOME`/`TMPDIR`/`HERDR_BRAIN_STATE_DIR`/`XDG_CONFIG_HOME`/`XDG_STATE_HOME` = `/tmp/pn30-dX5E` (plus the real `~/.cache` symlinked into the fake HOME). Scratch trees for the RED runs: `/tmp/pn30-red-ySQd`, `/tmp/pn30-redb-9ksE` (also stale first-try `/tmp/pn30-red-pNJb`; removal left to the lead).
- L3 (2026-12-13, discovery, informational — no `src/` change per S4): the module docstring of `workspace.py::list_tree` says symlinked directories are «listed (type ``dir``)», but the implementation lists them as `type: 'file'` (`item.is_dir(follow_symlinks=False)` is False for a symlink, so the entry lands in the files list). The NO-DESCEND guarantee holds today THROUGH that classification; the explicit `if not is_symlink:` descent guard in `list_tree` is currently unreachable (its `is_symlink` arm can never be True for a `subdirs` entry) and exists only as a second line of defense. The route pin asserts entry membership, not the type, so it holds under either shape. Aligning docstring/type is a `src/` change outside this milestone — reported, not done.
- L4 (2026-12-13, verification evidence, all observed):
  - GREEN (real guard): `tests/test_workspace_symlink_routes.py` — 6 passed.
  - Focused (dossier command 3): `tests/test_workspace.py tests/test_workspace_routes.py tests/test_workspace_tool.py tests/test_workspace_symlink_routes.py` — 67 passed.
  - Unit/API (dossier command 4): 5871 passed, 2 skipped, 0 failed, 1 warning, 179.64 s.
  - RED-A (first attempt with only the `if not is_symlink` descent neutralized): 4 failed, 2 passed — which exposed L3: that guard alone cannot make the tree probe red, so the neutralization also follows symlinks in `is_dir` (simulating a regression of BOTH lines of defense) and the corrected run gives 5 failed, 1 passed.
  - RED-B: 1 failed, 5 passed — only the OpenAPI surface pin goes red, exactly when a write route grows a `path` field.
- L5 (2026-12-13, S1c reading): no write or focus route under `/workspace/*` takes a filesystem path today. The only non-read route is `POST /workspace/focus`; its request body is exactly `{workspace_id}` (fail-closed 422 `unknown_workspace` on a symlink-escape-shaped id, never resolved against the filesystem). `TestFocusRouteTakesNoPath` pins both that HTTP refusal and the OpenAPI surface (writes = focus only; body properties = `{workspace_id}`; the `path`-taking operations are exactly the two GET reads the file/tree probes drive).
