## Context

Verify milestone **PC-04b `call-audit`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: other code (access guard + audit trail), HIGH RISK items 2 and 3.
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-04-call-routes`, currently on branch `fix/pc-04b-call-audit` @ `7ec7433`. Baseline: `f35aa22` (tip of the already-verified PC-04 branch `fix/pc-04-call-routes`).
- Feature document: `odd/tasks/pc-04b-call-audit.md` in that worktree. Read ALL of it including `## Log`. Writer's brief: `odd/roadmaps/parity-close/briefs/PC-04b.md` in the main checkout (read-only).
- Operator decisions (verbatim intent): **D7:** `POST /call/start` and `POST /call/end` are recorded in `audit.log` (handler-side, like every other audited write). **D8:** `POST /calls/{call_id}/resume` is classified as a write: it reopens a previous call and makes it the active call. `static/` must not change.

## What to probe (in addition to the shared method)

1. `classify()` vs baseline: only `/calls/{id}/resume` changes (try odd ids: encoded slashes, empty id, trailing slash, `GET` and other methods on the same path).
2. Audit lines: exactly one line per successful start/end/resume with the right action, device attribution (paired device, and unenforced/loopback cases) and detail; none on 404/409 refusals, nor on gate refusals; no secrets or tokens in the line (C1). Compare line shape with sibling handlers' audit records.
3. Failure ordering: if `audit_log.record` raises (e.g. unwritable audit file), what does the client get, and is the call state already mutated? Compare with how sibling write handlers behave at baseline; a behavior identical to siblings is an advisory, not a blocker.
4. Resume through HTTP with pairing enforced: unpaired refused (state unchanged, `call_history.db` byte-identical), paired succeeds; the PWA resume path (browser test) still works and `static/` is byte-identical with digests green.
5. Scratch gotcha: a copied `.venv` has an editable `.pth` pointing at the writer's worktree `src`; set `PYTHONPATH=<scratch>/hosts/herdr/brain/src` for every scratch run.
