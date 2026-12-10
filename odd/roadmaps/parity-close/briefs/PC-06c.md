## 1. Context

Milestone **PC-06c `t4-live`** of roadmap `odd/roadmaps/parity-close/ROADMAP.md` (type: `research`; run live probes, never fix). The operator AUTHORIZED live probes on 2026-12-10 ("autorizo PC-06c") within the limits below.
- Base: `main` (current tip). Branch `research/pc-06c-t4-live`, worktree `/home/bruno/Code/personal/agent-tts-worktrees/pc-06c-t4-live`.
- Your ONLY writable file in git: `odd/roadmaps/parity-close/research/PC-06c-t4-live.md` (one docs-only commit). No product, test or `docs/paridad` edits.

## 2. Boxes to settle (the `SKIPPED (owner)` live rows of `odd/roadmaps/parity-close/research/PC-06b-t4-checks.md`, main checkout, read-only)

Rows 1 (Stop/Steer per harness, isolated probes), 3 (mux live probes), 11 (reproduce live tmux+zellij), 14 (real zellij format: `pane_cwd`, `is_plugin`), 15 (live half of the F7 final review), 16 (zellij simulation vs real reproduction), 29 (behaviour before the first request + SSE propagation, needs a fresh pane), 30 (Steer live per harness). Read each row and its ficha box for the exact expectation.

## 3. Authorized scope (hard limits)

- tmux: ONLY on a dedicated server socket (`tmux -L pc06c-<n>`); zellij: ONLY sessions you create named `pc06c-*`. The live test modules (`tests/test_mux_tmux_live.py`, `tests/test_mux_zellij_live.py`) may run from your worktree (`uv run --extra dev python -m pytest ...` from `hosts/herdr/brain/`); first read them and confirm they only create their own disposable sessions; if any could touch default-socket or existing sessions, do not run it and report a `question`.
- Harness sessions: ONLY in new Herdr tabs YOU create in workspace `w11` labelled `pc06c-<harness>` with `--no-focus`, cwd = your worktree. One trivial prompt per harness (e.g. "reply OK"), never real work; prefer the harnesses installed and already used on this machine (opencode, claude, codex, pi, agy; skip any not installed). Never send input to, read-and-act on, stop or close any pane or session you did not create: list existing ones first, record their ids, and prove at the end they are unchanged.
- Never call the live brain service at `127.0.0.1:8741` and never restart it. If a probe needs a brain, start a temporary one from your worktree on a free port with `HOME`/state in a scratch dir under `/home/bruno/Code/personal/agent-tts-worktrees/pc06c-scratch.*`, and stop it at the end.
- No network beyond what the harness itself does for its one trivial prompt. No phone, no second machine.
- Cleanup is yours here (exception to the scratch rule): at the end close every tab, agent, tmux server and zellij session you created, and list each with proof it is gone (`herdr tab list`, `tmux -L ... ls`, `zellij ls`). Leave scratch dirs for the lead.

## 4. Deliverable

A table, one row per box: probe/command, observed result (excerpt, timings), verdict `PASS` / `DEFECT` (reproduction + `path:line`) / `UNCLEAR` (what is missing). A section "Created and destroyed" with every session/tab/server and proof of cleanup. Commit the report and report `done` with counts per verdict. A confirmed defect becomes a proposed fix unit (title, zone, RED test idea); do not fix it.
