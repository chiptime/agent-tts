## 1. Context

Milestone **PC-06a `t4-docs`** of roadmap `odd/roadmaps/parity-close/ROADMAP.md` (type: `research`; documentation only). Tracker task `c6fea0c2`.
- Base: `main` @ `9156502`. Branch `docs/pc-06a-t4-docs`, worktree `/home/bruno/Code/personal/agent-tts-worktrees/pc-06a-t4-docs` (use it for your report and its commit; run NO tests and NO `uv` anywhere).
- Zone (`owns`):
  - `/home/bruno/Code/personal/agent-tts/docs/paridad/**` — these fichas live ONLY in the main checkout and are excluded from git via `.git/info/exclude` (no history!). Edit them in place by absolute path; touch nothing else in the main checkout.
  - Your report `odd/roadmaps/parity-close/research/PC-06a-t4-docs.md` in your worktree (one docs-only commit on your branch).

## 2. Source of truth

`odd/roadmaps/parity-post/research/FICHA-CHECKLIST-TRIAGE.md` (in your worktree): 148 unchecked boxes classified as 66 `YA_HECHO`, 36 `CHECK_LOCAL`, 35 `EXTERNO`, 8 `OBSOLETO`, 3 `INCLARO`, each with document, line, evidence and action. Revision 2 already corrected the pre-rewrite SHA rule (C8).

## 3. Task

1. BEFORE any edit, back up the whole fichas tree: `tar czf /home/bruno/Code/personal/agent-tts-worktrees/pc-06a-docs-paridad-backup.tgz -C /home/bruno/Code/personal/agent-tts docs/paridad` and record its size and `sha256sum` in your report.
2. For each of the 66 `YA_HECHO` rows: re-check its evidence cheaply against current `main` (the cited `path:line` still says what the row claims; cited SHAs with `git cherry main <sha>` + subject, never `merge-base --is-ancestor`). If it holds, mark the box `- [x]` and append a short English-or-Spanish evidence note matching the ficha's language (keep the ficha's existing language), e.g. `— verificado 2026-12-10: <commit/test>`. If it does not hold, do NOT mark it: list it in your report as a discrepancy.
3. For each of the 8 `OBSOLETO` rows: do not check the box; append a note saying why it no longer applies (operator decision / superseded work), with the reference from the triage.
4. Touch NO `CHECK_LOCAL`, `EXTERNO` or `INCLARO` box. Do not rewrite other prose. Line numbers may have drifted: locate each box by its text.
5. Report: counts (marked, annotated, discrepancies), the per-ficha list of changed boxes, the backup path and hash, and any discrepancy with evidence. Verify after editing with `rg -c -- '- \[ \]'` and `rg -c -- '- \[x\]'` per file versus before, and include both tables.

## 4. Close

Commit the report on `docs/pc-06a-t4-docs` and report `done` with the report path, commit SHA, counts and discrepancies. The lead verifies the fichas from disk.
