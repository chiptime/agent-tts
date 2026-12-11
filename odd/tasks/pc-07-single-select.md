# PC-07 `single-select` — real Claude Code v2.1.328 single-select, own-row descriptions

Objective: recognize the operator's real single-select capture (Claude Code v2.1.341
`AskUserQuestion`, single) as a `select` dialog, reusing the multiselect-v21328 (POST-06)
parsing approach — header row, rule line, own-row descriptions, footer. Branch
`fix/pc-07-single-select`; delivery: work-unit commit on the branch; runner:
`cd hosts/herdr/brain && uv run --extra dev python -m pytest tests/test_harness_dialogs.py`.

## Specs

S1. The real single-select capture is detected as a single-select dialog with: question
`¿Qué quieres hacer a continuación con agent-tts?`, 4 options with their numbers and
labels (`Revisar tests (Recomendado)`, `Cerrar roadmap parity-close`, `Otra cosa`,
`Type something else`), each description attached to ITS option (never parsed as an
option), option 1 highlighted, and the free-text option recognised as free-text the same
way `claude-select-freetext.txt` is.
[S1 amended by lead 2026-12-11: title dropped for parity with multi-v21328; adding it
would change the shared payload contract. The `Ask · <title>` header row remains the
grammar's frame discriminator, but its text is not carried by the model.]

S2. Description rows never become options, including wrapped descriptions (build a second
fixture variant derived from the real capture with a description wrapped over two lines,
and one without descriptions); state it as derived in the fixture header/comment if the
fixture format allows, else in the ODD doc.
[Recorded here per the else-branch: the fixtures are plain `.txt` screen bytes — a comment
line would alter the screen the parser reads. Derivations: `claude-single-v21328.txt` is
the LIVE capture kept byte-exact from the rule to the footer;
`claude-single-v21328-wrapped-desc.txt` DERIVES from it with option 1's description wrapped
over two rows; `claude-single-v21328-no-desc.txt` DERIVES from it with the three
description rows removed.]

S3. Every existing Claude fixture keeps its exact current result (old boxed select,
freetext, multi, multi-v21328, permission, trust, menus, wizard, model pickers): no
regression. Add the new fixtures to the corpus pin list in `test_harness_dialogs.py`.

S4. Answering: the payload's option values map to the keys the existing single-select
answer path sends (check how `claude-select.txt` answers are sent and keep the same
contract).

## Tasks

- T1 [S1] RED: real-fixture detection test fails on base. Route: inline.
  DONE — 4 new tests RED on base (detection ×3, free-text literal ×1); the 4 fail-closed
  negatives already pass on base (pinned). Evidence: L6 (fixed in d9fa4e0).
- T2 [S1,S4] Implement the v2 single-select grammar in `dialogs/adapters/claude.py`
  (select footer gate, `Ask · ` header discriminator — header text NOT carried (L4),
  no checkbox rows, no submit tail, same keys contract as the legacy select) plus the one
  `numbered.py` `FREE_TEXT_LABELS` entry. Route: inline.
  DONE — `_select_v2` + `_ask_header_above`; commit d9fa4e0.
- T3 [S2] Wrapped-description and no-description variant tests. Route: inline.
  DONE — both variants read as select; descriptions never options. Evidence: L6.
- T4 [S3] Corpus pin list entries; full existing-corpus regression (all dialog test
  modules matching `rg -l claude tests/test_*dialog*.py`). Route: inline.
  DONE — 3 pins; test_harness_dialogs 238 passed; voice_dialog + dialog_button_endpoint
  250 passed; corpus differential 0 differences (L6).
- T5 Full unit/API suite once; Risk line; commit; report `done`. Route: inline.
  DONE — 5461 passed, 0 failed; Risk: none; commit d9fa4e0.

## Log

- L1 (2026-12-11) Fleet kickoff `parity-close → singlesel` (verbatim objective): "S1. The
  real single-select capture is detected as a single-select dialog with: title `Siguiente
  paso`, question `¿Qué quieres hacer a continuación con agent-tts?`, 4 options with their
  numbers and labels (`Revisar tests (Recomendado)`, `Cerrar roadmap parity-close`, `Otra
  cosa`, `Type something else`), each description attached to ITS option (never parsed as
  an option), option 1 highlighted, and the free-text option recognised as free-text the
  same way `claude-select-freetext.txt` is. S2. Description rows never become options,
  including wrapped descriptions (build a second fixture variant derived from the real
  capture with a description wrapped over two lines, and one without descriptions); state
  it as derived in the fixture header/comment if the fixture format allows, else in the
  ODD doc. S3. Every existing Claude fixture keeps its exact current result (old boxed
  select, freetext, multi, multi-v21328, permission, trust, menus, wizard, model pickers):
  no regression. Add the new fixtures to the corpus pin list in `test_harness_dialogs.py`.
  S4. Answering: the payload's option values map to the keys the existing single-select
  answer path sends (check how `claude-select.txt` answers are sent and keep the same
  contract). Checks (C4): tests/test_harness_dialogs.py and the other dialog test modules
  (rg -l claude tests/test_*dialog*.py), full unit/API once. RED first: the real fixture
  test fails on base. Close with a `Risk:` line, commit, report done."
- L2 (2026-12-11) Exploration findings (code trace on base 6b0fd36): `detect` returns None
  because own-row descriptions break the default numbered block, and `_multiselect_v2`
  declines the boxless screen (a numbered row without a box → None). The multiselect
  sibling (POST-06, `claude-multi-v21328.txt`) is the parsing template: header row, rule,
  own-row descriptions via `collect_numbered_block(..., keep_descriptions=True)`. The
  capture's free-text literal is `Type something else` (NO period);
  `is_free_text_label` misses it (`FREE_TEXT_LABELS` carries `type something.`). The
  neutral `StructuredDialog` carries NO title field; the multi precedent drops its header
  title (`Pruebas` tab chip). Legacy `claude-select.txt` shares the footer phrase with the
  v2 shape — the `Ask · <title>` header is the only safe discriminator, so the v2 grammar
  must sit BEFORE the legacy select fallback inside the select-footer branch.
  Real capture files were already copied in, untracked:
  `odd/roadmaps/parity-close/briefs/claude-single-v21328.{ansi,txt}` (commit as evidence).
- L3 (2026-12-11) Questions sent to the lead, batched: Q1 title modeling (recommends an
  additive `title` field on the shared `dialogs/model.py` + payload — outside zone);
  Q2 free-text label home (recommends `numbered.py` `FREE_TEXT_LABELS` += the literal
  `type something else`; fallback adapter-local); Q3 authorization for one
  `fixtures/dialogs/provenance.md` row. T2/T3 assertions blocked on Q1/Q2; fixtures
  created (all three `claude-single*`).
- L4 (2026-12-11) Lead decisions, adjudicated: Q1 NO model.py change — option (b), drop
  the `Ask · <title>` header exactly like multi-v21328 ("S1 amended by lead 2026-12-11:
  title dropped for parity with multi-v21328; adding it would change the shared payload
  contract"). Q2 YES — exactly one entry `type something else` in `numbered.py`
  `FREE_TEXT_LABELS`, no other change there; REQUIRED: a unit test for
  `is_free_text_label("Type something else")` and a corpus differential (every existing
  fixture across ALL adapters yields the identical payload before and after; command and
  count recorded in this Log). Q3 YES — provenance.md rows for the real capture and the 2
  derived fixtures (marked derived). Edit surfaces updated accordingly (numbered.py,
  provenance.md, the two brief capture files added).
- L5 (2026-12-11) Differential baseline captured BEFORE any src change:
  `uv run --extra dev python <scratch>/dump.py` iterating CORPUS+UNREAD_CORPUS via
  `herdr_brain.dialogs.recognize` → 42 fixtures, 0 None-detections, JSON at
  `<scratch>/payloads-before.json` (scratch dir reported at close; outside the worktree).
- L6 (2026-12-11) Implementation evidence (GREEN):
  - `numbered.py`: one entry `type something else` in `FREE_TEXT_LABELS` (lead-authorized
    Q2, no other change).
  - `claude.py`: `_select_v2` (footer gate, `Ask · ` header frame via `_ask_header_above`
    with rule/box-border stop, block starts at row 1, submit_tail consumed then declined,
    blanks-only between block and footer, no box rows) wired BEFORE the legacy select
    fallback and in the block-None path; module docstring updated.
  - RED observed: `pytest tests/test_harness_dialogs.py -k "SingleV2 or free_text_literal"`
    → 4 failed / 4 passed on base (legacy fallback gave `('4', 'enter')` and
    `free_text=False` on `Type something else` — exactly the defect). One intermediate
    GREEN failure (the collector consumed a `Submit` straggler as option 4's description)
    fixed by consuming the tail with `submit_tail=True` and declining it explicitly.
  - GREEN: test_harness_dialogs.py → 238 passed, 0 failed (8 new tests).
  - Corpus differential AFTER: same dump command → 45 fixtures enumerated (42 baseline +
    3 new pins), **0 payload differences on the 42 baseline fixtures across ALL
    adapters** (lead's required proof, Q2).
  - `tests/test_voice_dialog.py tests/test_dialog_button_endpoint.py` → 250 passed.
  - Full unit/API: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser
    --ignore=tests/e2e -q` → **5461 passed, 0 failed, 1 warning** in 185.57s.
  - provenance.md: one row for the real capture + 2 derived (lead-authorized Q3).
  - Risk: none — the diff adds a new strictly-gated grammar behind two existing fail-closed
    gates (multi-v2 first, header frame), touches no stored data, no auth/permissions, no
    public API or payload contract (the `select` payload shape is unchanged; the new kind
    is the existing `select`), no concurrency, and the whole existing corpus is pinned
    byte-identical by the differential. The shared `numbered.py` change is one
    registry entry proven inert by the same differential.
  - Known gaps: browser/e2e/JS suites not run (task checks C4 scope is unit/API; no
    static/ or server-route change). Scratch dir `/tmp/opencode/pc07-diff-5uqU98`
    (dumps + script) left in place, not deleted, per governance.
- L7 (2026-12-11) Independent verifier singlesel-v: PASS S1-S4 on af2eada, 0 blockers
  (real capture .txt and ANSI-stripped .ansi identical payloads; corpus 42/0 diffs;
  answer contract identical to legacy). Folded the verifier's 5 durable probes verbatim
  into `TestClaudeSingleV2` (all uncovered: description-as-option-row decline,
  `1.`-prefixed description decline, inline digits stay prose, 11-option numbering with
  full recipes, pointer on another row moves `selected` only) → test_harness_dialogs.py
  243 passed, 0 failed. Advisories recorded by the lead, no action taken: junk below the
  footer claims a generic menu on both trees (pre-existing); the default collector now
  drops `Type something else` rows (no corpus payload change).
