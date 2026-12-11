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
From `hosts/herdr/brain/` in your worktree, always `python -m pytest`, never bare `pytest`:
1. Focused: the test files of your change (pytest and/or `node --test`).
2. Unit/API suite once: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e` (baseline on `main`: 5466 passed, 1 warning, about 195 s).
3. JS once: `node --test tests/js/` (baseline on `main`: all green).
4. Browser, only when your milestone touches `static/`: just the harness files your change touches, in a separate process: `uv run --extra dev python -m pytest tests/browser/<file>`. Never mix browser and unit/API in one process. The lead runs the full browser suite once at integration.
Never hide a failing required command: report `partial` with the exact failure.

## Limits and governance
- **Allowed edit surfaces**: exactly the paths listed in your milestone brief. If you need another path, stop and report `question` to the lead with the exact path and the reason; never widen your surface on your own.
- Never edit `odd/roadmaps/parity-next/ROADMAP.md`, and never edit files outside your worktree. No merge to `main`, no push, no service restart, no `tailscale`, never trigger a live call.
- Keep the configured model of your session; ask the lead for any escalation.

## Independent verifier
Your milestone needs an independent verification before it can be accepted. If you can run a fresh read-only verifier over your diff inside your own session, do it and record its verdict per `S#` in `odd/tasks/<milestone-slug>.md`. If no independent agent is available to you, say so explicitly in your report ("verifier pending"): the lead spawns a separate verifier worker. Never present your own self-check as the independent verdict.

## Close and report
- Leave the worktree clean (everything committed on your branch) and `odd/tasks/<milestone-slug>.md` complete: commits, commands run with observed results, verifier verdict per `S#` (or "pending"), known gaps.
- `herdr-fleet report parity-next <worker> --token <token> --kind done "<branch + commit SHA + worktree path + S# status + gaps>"` (≤ 600 chars). Use `--kind blocker` or `--kind question` when you cannot finish.
