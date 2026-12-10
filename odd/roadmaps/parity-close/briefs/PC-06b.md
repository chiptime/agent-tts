## 1. Context

Milestone **PC-06b `t4-checks`** of roadmap `odd/roadmaps/parity-close/ROADMAP.md` (type: `research`; run checks, never fix; tracker `c6fea0c2`).
- Base: `main` @ `ae885fb`. Branch `research/pc-06b-t4-checks`, worktree `/home/bruno/Code/personal/agent-tts-worktrees/pc-06b-t4-checks`.
- Your ONLY writable file in git: `odd/roadmaps/parity-close/research/PC-06b-t4-checks.md` (one docs-only commit). No product or test edits. No edits to `docs/paridad/` (the lead marks boxes after reviewing your evidence).

## 2. Source

`odd/roadmaps/parity-post/research/FICHA-CHECKLIST-TRIAGE.md`: every row classified `CHECK_LOCAL` (36), with its command and expected result, and the section "Plan propuesto ... T4".

## 3. Scope

- IN: every `CHECK_LOCAL` row that can run in isolation in your worktree: suites (brain unit/API, browser, e2e, JS, plugin bash, engine), focused pytest groups, and read-only code/document comparisons (including reading the local Collie source under `~/.config/herdr/plugins/github/herdr.collie-*` READ-ONLY).
- OUT (record as `SKIPPED (owner)` with the reason, do not run): pairing expiry (PC-03), `/call/*` classification and audit (PC-04/PC-04b), anything that starts live tmux/zellij sessions (`test_mux_*_live.py`), real harness sessions, or touches the operator's tmux/herdr/zellij sessions (PC-06c, needs operator authorization), anything needing a phone, second machine, macOS or network.
- e2e needs `engine/.venv` (see `odd/roadmaps/parity-close/research/PC-01-e2e.md`): provision it in YOUR worktree with `cd engine && uv sync --extra dev` (and the extras the engine suite needs).
- The full browser suite takes ~20 min: run it detached with a log and wait with `wait-until`.

## 4. Deliverable

A table, one row per `CHECK_LOCAL` box: ficha + line + box text (short), command run, observed result (counts / excerpt), verdict `PASS` (box can be marked) / `DEFECT` (with reproduction and `path:line`) / `SKIPPED (owner)` / `UNCLEAR`. Then a list of confirmed defects, each phrased as a proposed fix unit (title, zone, RED test idea). Record timestamps (`date`) and machine load (`uptime`) for the suites. Commit and report `done` with counts per verdict.
