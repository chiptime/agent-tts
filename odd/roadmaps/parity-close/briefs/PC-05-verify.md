## Context

Verify milestone **PC-05 `deps-dev`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: external tool or environment (dependency pins), HIGH RISK item 5.
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-05-deps-dev`, branch `chore/pc-05-deps-dev` @ `17d639e`. Baseline: `d4672ce`.
- Feature document: `odd/tasks/pc-05-deps-dev.md` (read ALL, including `## Log`). Brief: `odd/roadmaps/parity-close/briefs/PC-05.md`; research: `odd/roadmaps/parity-close/research/PC-01-e2e.md` (main checkout, read-only).
- Operator decisions: **D3** exact pins (`==`) for `pytest`, `pytest-playwright`, `coverage` at proven-green versions (lead chose the main-venv set 9.1.1 / 0.7.2 / 7.16.2); `uv.lock` stays unversioned. **D4** `av>=18.1.1` runtime floor (18.1.0 yanked); upgrading the service venv + restart is the operator's step.

## What to probe

1. Resolution: in a scratch copy, a fresh resolve of the brain project with `--extra dev` yields exactly the pinned dev versions and `av>=18.1.1` (you may use the writer worktree's already-synced `.venv` read-only via `uv pip list --python <worktree>/hosts/herdr/brain/.venv/bin/python`; no installs, no network: if a fresh resolve needs network, mark it unverified with the exact command).
2. Guards: `test_dependency_pins.py` fails on drift in each direction (edit a scratch copy of `pyproject.toml`: loosen a pin, change a version, drop `av`, add an undeclared dev requirement) and passes on the real file.
3. **Main service venv compatibility (critical, read-only):** list the main venv with `uv pip list --python /home/bruno/Code/personal/agent-tts/hosts/herdr/brain/.venv/bin/python` (read-only; never run tests or `uv sync`/`uv run` with or in the main checkout). Which of the new guard tests would fail there after integration (expect: av 18.1.0 if any guard checks the installed av)? Does the main venv contain packages NOT declared by the brain project (e.g. extra STT/CUDA libs)? If yes, the writer's proposed operator step `uv sync --extra dev` would REMOVE them from the live service venv: evaluate that and propose the minimal safe operator command (e.g. `uv pip install --python <venv> 'av==18.1.1'`), the post-checks, and a rollback. Note the service is a user unit (`systemctl --user`), not `sudo systemctl`.
4. Live STT decode path with av 18.1.1: confirm from the writer's evidence and your own focused run in a scratch copy of the writer's venv which STT/decoding tests exercise `av` (`path:line`).
