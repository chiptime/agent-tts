# parity-next — common brief for implementation workers (read fully before your milestone brief)

Roadmap: `odd/roadmaps/parity-next/ROADMAP.md`. The operator approved the roadmap and wave 1 on 2026-12-11: the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab. If a REAL product ambiguity appears, stop and report `question` to the lead.

## Your environment
- You work ONLY inside your own worktree on your own branch (both named in your milestone brief), based on `main` @ `684d16a`. Never touch the main checkout `/home/bruno/Code/personal/agent-tts`: its `hosts/herdr/brain/.venv` runs the live `herdr-brain.service`, so never run `uv sync` or `uv run` there.
- First run inside your worktree: `cd hosts/herdr/brain && uv sync --extra dev` (a fresh worktree has no venv). If a test needs the engine: `cd engine && uv sync`.
- CodeGraph: if you use it, initialize your worktree's own index with `gentle-ai codegraph init --cwd <your worktree>`; never copy or link another checkout's `.codegraph/`.
- Test scratch (temp dirs, caches, `HOME`/`TMPDIR` overrides) stays outside the worktree in a `mktemp -d` directory. Report that path to the lead; never leave scratch inside the worktree.

## Method (mandatory)
- ODD: create `odd/tasks/<milestone-slug>.md` in your worktree (a two or three line header; `## Specs` with numbered `S#` quoting the acceptance checks of your brief verbatim; `## Tasks`; `## Log` with the operator's approval as L1). Test-first: for each behavior you add or change, write one failing test first and observe RED, implement GREEN, then refactor with the tests green. For every existing command, option or route that shares the code you change, add one test proving its previous behavior still holds.
- Work-unit commits on your branch, about 400 authored changed lines each, Conventional Commit messages, tests and docs together with the behavior. No AI attribution in commits. Each unit that names a high-risk item gets its own commit.
- When you add or change a command, option, message or user-facing string, update the help text and docs, and keep `es` and `en` in sync.
- If your change edits any served file under `hosts/herdr/brain/src/herdr_brain/static/` (except `sw.js`), update its SHA-256 in `hosts/herdr/brain/tests/browser/test_karaoke_harness.py` (`EXPECTED_DIGESTS`). Any new boot-time fetch needs a default route in `tests/browser/conftest.py` (the harness fails closed on undeclared traffic).
- Verify CSS or layout changes in a real browser with Playwright (measure `boundingClientRect` at 390×844 inside a browser harness); reading CSS alone proves nothing.

## Verification (run in the foreground before reporting; report each as `<command>: <observed result>`)
**Isolation rule (mandatory since 2026-12-13):** before ANY test command, export `HOME`, `TMPDIR`, `HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME` to a short `mktemp -d` directory outside the worktree (for example under `/tmp/pnXX`, not under the workspace: a long temp path breaks the hook-permission socket tests). Reason: some existing tests run the server entrypoint and, without an isolated state directory, overwrite the operator's live `~/.local/state/herdr-brain/daemon.pid`; that produced a false `FAIL daemon` in the live doctor on 2026-12-13. An isolated `HOME` also hides the Playwright browser cache (`~/.cache/ms-playwright`), so browser and e2e tests fail at setup with a missing Chromium unless you either symlink the real `~/.cache` into your fake `HOME` (`ln -s "$REAL_HOME/.cache" "$FAKE_HOME/.cache"`) or export `PLAYWRIGHT_BROWSERS_PATH=<real home>/.cache/ms-playwright`; do one of the two from the start and keep every isolation variable set.

From `hosts/herdr/brain/` in your worktree, always `python -m pytest`, never bare `pytest`:
1. Focused: the test files of your change (pytest and/or `node --test`).
2. Unit/API suite once: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` (the mux live modules drive real tmux and zellij sessions and are never run by workers).
3. JS once: `node --test tests/js/` (baseline on `main`: all green).
4. Browser, only when your milestone touches `static/`: just the harness files your change touches, in a separate process: `uv run --extra dev python -m pytest tests/browser/<file>`. Never mix browser and unit/API in one process. The lead runs the full browser suite once at integration.
Never hide a failing required command: report `partial` with the exact failure.

## Limits and governance
- **Allowed edit surfaces**: exactly the paths listed in your milestone brief. If you need another path, stop and report `question` to the lead with the exact path and the reason; never widen your surface on your own.
- Never edit `odd/roadmaps/parity-next/ROADMAP.md`, and never edit files outside your worktree. No merge to `main`, no push, no service restart, no `tailscale`, never trigger a live call.
- Commit only OUTSIDE the operator's working hours (Mon-Thu 09:00-19:00, Fri 08:00-16:00; weekends and the rest have no window). The repository is public and the lead pushes `main` as milestones land: a commit dated inside the window forces a history rewrite before the push. If your session runs inside the window on a weekday, leave your work committed-ready but uncommitted, say so in your report, and the lead commits it when the window closes.
- Keep the configured model of your session; ask the lead for any escalation.

## Independent verifier
Your milestone needs an independent verification before it can be accepted. If you can run a fresh read-only verifier over your diff inside your own session, do it and record its verdict per `S#` in `odd/tasks/<milestone-slug>.md`. If no independent agent is available to you, say so explicitly in your report ("verifier pending"): the lead spawns a separate verifier worker. Never present your own self-check as the independent verdict.

## Close and report
- Leave the worktree clean (everything committed on your branch) and `odd/tasks/<milestone-slug>.md` complete: commits, commands run with observed results, verifier verdict per `S#` (or "pending"), known gaps.
- `herdr-fleet report parity-next <worker> --token <token> --kind done "<branch + commit SHA + worktree path + S# status + gaps>"` (≤ 600 chars). Use `--kind blocker` or `--kind question` when you cannot finish.
