## Context

Verify milestone **PC-07 `single-select`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: other code (dialog detector parsing a real terminal screen), touching one shared seam (`dialogs/numbered.py` `FREE_TEXT_LABELS`).
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-07-single-select`, branch `fix/pc-07-single-select` @ `af2eada` (code in `d9fa4e0`). Baseline: `git merge-base main fix/pc-07-single-select` (compute it).
- Feature document: `odd/tasks/pc-07-single-select.md` (read ALL, including `## Log`, which records the lead's S1 amendment: the dialog title is NOT required). Brief: `odd/roadmaps/parity-close/briefs/PC-07.md` (main checkout, read-only).
- Real capture: `odd/roadmaps/parity-close/briefs/claude-single-v21328.{ansi,txt}` in the worktree; the operator's bug: on baseline `detect("claude", <capture>)` returns `None`.

## What to probe

1. The real capture (both the `.txt` fixture and the `.ansi`, rendered through whatever path the live system uses for ANSI pane reads, if one exists in code) yields: the question, 4 options with correct numbers/labels, each description attached to its option and never an option, option 1 highlighted, option 4 free-text. Baseline: `None`.
2. Adversarial screens derived from the capture: descriptions containing digits/`1.` prefixes, a description that looks like an option row, 2-line and 3-line wrapped descriptions, an option beyond 9, the highlight on another row, missing footer, missing `Ask ·` header, a multiselect checkbox row mixed in, trailing junk after the footer. Expect correct parse or `None` (fail-closed), never a wrong option list.
3. Shared seam: run every fixture in the corpus (all adapters) through detection on baseline and candidate and compare payloads; any difference beyond the 3 new fixtures is a blocker. Check every caller of `is_free_text_label` and what changes for a label starting with "type something else" in other adapters.
4. Answer path: the keys produced for options 1–3 and for the free-text option match the existing single-select answer contract (compare with `claude-select.txt` / `claude-select-freetext.txt`); selecting free-text must not send Enter before text.
5. Scope: diff only within the declared surfaces; `static/` untouched.
