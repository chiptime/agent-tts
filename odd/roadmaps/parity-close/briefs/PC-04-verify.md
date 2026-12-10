## Context

Verify milestone **PC-04 `call-routes`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: other code (access guard), HIGH RISK items 2 and 3.
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-04-call-routes`, branch `fix/pc-04-call-routes` @ `ea2358d`. Baseline: `6895daf`.
- Feature document: `odd/tasks/pc-04-call-routes.md` in that worktree. Read ALL of it, including `## Log`. The writer's dossier is `odd/roadmaps/parity-close/briefs/PC-04.md` in the main checkout (read-only).
- Operator decision D2 (verbatim intent): both `POST /call/start` and `POST /call/end` are classified as writes; `POST /call/context` stays a read; condition: a browser test with pairing enforced is green for start and end of a call, and NO file under `static/` changes.

## What to probe (in addition to the shared method)

1. `classify()` for every route/method in `_WRITE_RULES` and a broad sample of read routes: identical to baseline except the two intended changes (include `/calls/{id}/resume`, `/call/context`, `/call/stream`).
2. Through HTTP with pairing enforced: unpaired / revoked / expired device refused on both routes; paired device succeeds; with pairing NOT enforced, legitimate callers (same-origin PWA, loopback) behave as at baseline. Probe the write-level Host/Origin rule: missing Origin, foreign Origin, same Origin.
3. All callers of `/call/start` and `/call/end` (PWA `app.js`, CLI/SDK, crew, voice, other server code): confirm none breaks.
4. `static/` byte-identical to baseline; `test_karaoke_harness.py` digests green.
5. Writer's claim: "audit.log lines for these handlers would require server.py" — confirm or refute with `path:line` (does any write route get audited automatically by the gate?).
