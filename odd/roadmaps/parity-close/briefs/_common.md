## Cross-cutting contracts (from odd/roadmaps/parity-close/ROADMAP.md, read-only for you)

- C1 Secret masking: HTTP/SSE output and LLM requests are masked by `secrets_mask.py` BEFORE truncation; never persist or log credentials.
- C2 PWA digests: any byte change under `hosts/herdr/brain/src/herdr_brain/static/` (except `sw.js`) must re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`. `static/` is NOT in your zone: if you need it, stop and report a `question` to the lead.
- C3 Fail-closed boot traffic: no new boot-time `fetch()` in the PWA without a default route in `tests/browser/conftest.py`.
- C4 Separate suites, always from `hosts/herdr/brain/` via `uv run --extra dev python -m pytest`, each in its own process: unit/API `tests/ --ignore=tests/browser --ignore=tests/e2e`; browser `tests/browser`; e2e `tests/e2e`; JS `node --test tests/js/`. The full browser suite takes ~20 min: run it detached with a log file and wait with `wait-until` (set your tool timeout above it); never sleep-poll.
- C5 Work only in your sibling worktree under `/home/bruno/Code/personal/agent-tts-worktrees/`; never `/tmp` for worktrees or large scratch. Use your own `.codegraph/` if you need CodeGraph.
- C6 Keep the configured model; never switch models yourself; ask the lead if you think you need an upgrade.
- C7 The main checkout `/home/bruno/Code/personal/agent-tts` runs the live `herdr-brain.service` from `hosts/herdr/brain/.venv`. NEVER run `uv run`, `uv sync`, `pip` or tests in the main checkout. Never restart `herdr-brain.service`, never touch `~/.config` or `~/.dotfiles`.
- C8 Old SHAs: history was rewritten; `git merge-base --is-ancestor` does not prove "not integrated". Use `git cherry main <sha>` plus the commit subject.

## Governance

- Do NOT edit any `ROADMAP.md` (single writer: the lead). Record your execution only in your own `odd/tasks/<slug>.md` or research report, inside your branch.
- Authorized: local edits inside your zone, local tests in your worktree, local commits on your branch (Conventional Commits, no AI attribution). NOT authorized: merge, push, force-push, remote access, service restarts, touching files outside your zone. A needed path outside your zone: report a `question` with the exact path and reason, and wait.
- Generated artifacts (code, comments, tests, docs in the repo, commit messages) are in English. Your messages to the lead may be in Spanish.
- Test scratch (temp dirs, HOME, TMPDIR, caches) goes in `mktemp -d` outside the worktree; report its exact paths at the end, do not delete them yourself.
- Product decisions already taken by the operator are stated in your task. If a genuinely new product decision appears, stop and report a `question`; do not guess.
- Do not self-certify. When your work is committed and your own checks are green, report `done` with: branch, commit SHA(s), path of your ODD doc or report, commands run with observed results, and known gaps. The lead then launches an independent verifier on your branch; you may receive its blockers for one correction batch.
- If you make important discoveries or fix bugs, save them to engram via `mem_save` with project `agent-tts`.
