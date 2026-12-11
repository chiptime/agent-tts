# parity-audit — common brief (read fully before your scope file)

Roadmap: `odd/roadmaps/parity-audit/ROADMAP.md` (milestone type `research`, STRICTLY READ-ONLY on product code).
Repo: `/home/bruno/Code/personal/agent-tts`, branch `main`, HEAD `684d16a`. You run in the MAIN checkout: `hosts/herdr/brain/.venv` runs the live `herdr-brain.service`.

The operator already approved this audit in the lead thread (2026-12-11): start now, no plan approval is needed, and there is nothing to implement.

## Hard rules (contract C1)
- The only file you may create or edit is your own report: `odd/roadmaps/parity-audit/research/<ID>-<slug>.md`. Never edit `ROADMAP.md`, product code, tests or `docs/paridad/`.
- Never run state-changing git commands, installs, builds, `uv run`, `uv sync` or formatters. Never run browser or e2e suites. Never restart services; never run `herdr-brain serve/unserve/qr` or `tailscale`. Never trigger a live call (nothing that touches `#call-btn`). Do not drive a browser against the live service.
- Optional verification, at most 3 short runs (≤60 s each, focused test files only): from `hosts/herdr/brain` run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest <file> -q -p no:cacheprovider`; for JS `node --test <file>`. Never run the `*_live.py` mux tests. Report each run as `<command>: <observed result>`.
- The project skill registry (`.atl/skill-registry.md`) has no skill for this audit; load none.
- Keep the configured model of your session (contract C4); ask the lead for any escalation.

## Background
- `herdr-brain` (hosts/herdr/brain: FastAPI app in `src/herdr_brain/`, vanilla-JS PWA in `src/herdr_brain/static/`, tests in `tests/`, `tests/js/`, `tests/browser/`) is replacing the reference control panel Collie v1.24.2 with FULL parity. Collie source (read-only, contract C5): `/home/bruno/.config/herdr/plugins/github/herdr.collie-1edf0e1e987e/` (see `DESIGN.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, `docs/` and its web UI sources). If reads there are denied, rely on the ficha's section "Cómo lo resuelve la referencia".
- Parity spec: `docs/paridad/` (local, git-excluded). Each ficha `NN-*.md` starts with a dated "Checks actuales" checklist, then: Resumen, Estado actual en brain, Cómo lo resuelve la referencia, Gap, Diseño propuesto para brain, Riesgos, Criterios de aceptación, Preguntas abiertas. Read the WHOLE ficha; acceptance criteria live in the historical part. `[x]` means the described check was observed for the stated base/scope; it does NOT certify the whole feature. Most boxes were marked by workers reading code: treat every box as a claim to verify.
- Prior work: waves F0–F7 + remediation + Ola 2 + Lote 3 (`docs/paridad/ROADMAP.md`), `parity-post` (`odd/roadmaps/parity-post/ROADMAP.md`, `research/FICHA-CHECKLIST-TRIAGE.md`), `parity-close` (`odd/roadmaps/parity-close/ROADMAP.md`; PC-01..PC-09 integrated 2026-12-11). Known today: the live service started at 10:03 and lacks PC-07 (`43edd14`, `dialogs/adapters/claude.py`) until a restart.
- Use the `codegraph_explore` MCP tool first for code-structure questions (Read-equivalent); use grep/glob/read for docs, configs, tests and anything codegraph does not cover.

## Why this audit exists
The operator's complaint: several "done" things look poorly implemented, and in UI/UX something is still missing. Already measured by the lead on the live PWA (unpaired browser, 390x844): 34 console 403s at boot and polling continues while locked; header stuck on "conectando…"; 403s shown as "sin conexión"; pairing buried at the bottom of the catch-all Ajustes sheet (pair button at y=890, footer overlapping the "Bloqueado" label); `herdr-brain qr` prints no QR (`ops_cli.py:257-274`). Do not redo those; find what else is weak.

## Method (in this order)
1. **Status.** For every checklist box of your fichas: confirm `[x]` against code/tests on `main` (open the cited files); for `[ ]` decide the real class: DONE (implemented, box unmarked — give evidence), PARTIAL (say what is missing), NOT_DONE, EXTERNAL (implemented; needs phone / second machine / macOS / live cut), OBSOLETE (superseded by a decision; cite it), UNVERIFIED (say why). Add one row per acceptance criterion that no box covers.
2. **Implementation review of what is DONE.** Read the real code. Judge against the ficha's "Cómo lo resuelve la referencia" and "Criterios de aceptación" and, where useful, the Collie source. Look for: stubs/placeholders, fragile heuristics, hard-coded values, missing error handling or user feedback, behavior that diverges from the reference, thin or missing tests (especially browser tests for PWA flows), dead code, and anything in "Gap" / "Diseño propuesto" that was never built.
3. **UI/UX of your scope as used on a PHONE:** entry points, steps, feedback after each action, loading/empty/error states, touch targets, consistency between modules.

## Report file (your only deliverable on disk; English preferred)
Write the report path named in your scope file with exactly these sections:
- `## A. Status` — table `| # | Item (ficha + short label) | State | Evidence |`, then a final line `Totals: DONE a · PARTIAL b · NOT_DONE c · EXTERNAL d · OBSOLETE e · UNVERIFIED f`.
- `## B. Done but weak` — ranked by operator impact (max 10). Per finding: **Title** — what is wrong; evidence path:line; why it hurts in real use; fix in one line; size S/M/L.
- `## C. Gaps vs Collie not built` — bullets grouped: (1) not implemented, (2) implemented but unvalidated externally, (3) deferred by operator decision (cite it).
- `## D. UI/UX notes` — concrete, evidence-backed; "none found" if none.
- `## E. Proposed next-roadmap units` — each with goal, files likely touched, size S/M/L, risk (auth / devices / audit / persisted data / contracts / none) and acceptance check.

Evidence rule (contract C2): every claim needs `path:line` (or `test file::test name`) that you actually opened; separate observed facts from hypotheses; write UNVERIFIED where you could not verify.

## Close and report
- `herdr-fleet report parity-audit <worker> --token <token> --kind done "<report path> + Totals line + top 3 weak items + decisions needed>"` (≤ 600 chars).
- Use `--kind blocker` or `--kind question` if you cannot finish.
