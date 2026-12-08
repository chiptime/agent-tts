# POST-09 fix — agy `/model` picker detector & walk across 1.5.20 frames

**Objective:** fix the live-reproduced bug (agy 1.5.20, 2026-11-30): walking the
`Switch Model` picker onto `Orchestrator` (Planner/Executor section + different
footer), onto single-effort `GPT-OSS 120B (Medium)` (no section, no slider hint),
or a filtered Search view (1 row, one-space `(current)`, `esc Clear search`)
made `_detect_model_picker()` return `None` and `dialog_guard.answer_dialog`
abort with `changed`, leaving `/model` open on `Orchestrator`.
**Branch:** `fix/post-09-agy-picker` (base `main` @ `c3225fd`), worktree
`/home/bruno/Code/personal/agent-tts-worktrees/post-09-agy-picker-fix`.
**Test runner:** from `hosts/herdr/brain/`, `uv run --extra dev python -m pytest
tests/test_harness_dialogs.py` etc. (unit/API suite: `tests/ --ignore=tests/browser
--ignore=tests/e2e`; baseline failure `test_an_accepted_encoded_query_token_is_redacted`
`KeyError: raw_path` pre-exists on `main`).

## Specs

- **S1** Footers: `_PICKER_FOOTER` accepts the 4 REAL `Switch Model` footers of
  agy 1.5.20 — (1) `Keyboard: ↑/↓ Navigate  ←/→ Effort  enter Select  esc Go Back`,
  (2) `Keyboard: ↑/↓ Navigate  ←/→ Planner  tab Next Field  enter Select  esc Go Back`,
  (3) `Keyboard: ↑/↓ Navigate  enter Select  esc Go Back` (no slider),
  (4) `Keyboard: ↑/↓ Navigate  ←/→ Effort  enter Select  esc Clear search` —
  keeping the claim strict (fail-closed on any other wording).
- **S2** Search row: accept `Search:` empty (`^\s*Search:\s*$`) or with a query
  (`^\s*Search:\s+...`), always followed by the `─+` rule line.
- **S3** Model block: the contiguous run of `_PICKER_ROW` rows after the rule,
  until the first blank line — NO `Effort` row required. `>= 1` row when Search
  has a query, `>= 2` rows when Search is empty. A non-blank non-row line inside
  the run fails closed.
- **S4** `_PICKER_ROW` accepts ` +` (1 or more spaces) before `(current)`
  (the filtered capture paints one space; the unfiltered one paints many).
- **S5** `fingerprint` is computed ONLY over the title line + the block's row
  lines — no `Effort`/`Planner` section, no footer, no statusline — so the
  identity stays stable while the cursor crosses `Orchestrator` and
  `GPT-OSS 120B (Medium)` (the pointer glyph stays INSIDE, so a moved pointer
  still changes the signature).
- **S6** `dialog_guard.answer_dialog` end-to-end: walking from `Gemini 3.8 Flash`
  up through `Orchestrator` to `Gemini 4 Hydrogen`, and descending to
  `GPT-OSS 120B (Medium)`, succeeds against simulated real 1.5.20 frames
  (footer + bottom section follow the highlighted row); `tools.py` untouched.
- **S7** Regression fixtures under `tests/fixtures/dialogs/` + tests in
  `tests/test_harness_dialogs.py` cover the 4 real screens, the full walk,
  and fail-closed on broken/foreign screens (exact-footer wording, pointer
  invariants, blank-run rule, row-count rule, esc-tail ↔ search consistency).
- **S8** Suites: `tests/test_harness_dialogs.py`, `tests/test_dialog*.py`,
  `tests/test_tools.py`, then the full unit/API suite. Zone: ONLY
  `adapters/antigravity.py`, dialog fixtures + provenance, dialog tests, this
  doc. NO `static/`, `ops_cli.py`, `pairing.py`, `access.py`, `webpush/`,
  `server.py`, `ROADMAP.md`. No merge, no push.

## Tasks

- **T1** [S1-S5] Rewrite `_detect_model_picker` (footers, Search, block run,
  `(current)` gap, fingerprint scope) — route: inline — **commit `1921f6c`**.
- **T2** [S7] Fixtures `agy-model-picker-orchestrator.txt`,
  `agy-model-picker-single-effort.txt`, `agy-model-picker-search-filtered.txt`
  + provenance rows — route: inline (with T1, same commit) — **commit `1921f6c`**.
- **T3** [S6,S7] Tests: 4 screens, fingerprint stability, identity across
  frames, Orchestrator walk up/down via `answer_dialog`, fail-closed cases;
  update the two tests whose premise the fix intentionally overturns
  (Effort-row-required, no-slider-footer-broken) — route: inline (RED first:
  11 failed / 11 passed before the fix; 22 passed after) — **commit `1921f6c`**.
- **T4** [S8] Suites + full unit/API — route: inline — evidence below.

## Verification evidence (T4, 2026-12-08)

- `tests/test_harness_dialogs.py -k AntigravityModelPicker` — **22 passed**
  (RED observed first: 11 failed against the old detector).
- Focused: `test_harness_dialogs.py + test_dialog_answer.py +
  test_dialog_guard.py + test_dialog_button_endpoint.py + test_dialog_opencode.py
  + test_tools.py` — **434 passed, 0 failed**.
- Full unit/API: `tests/ --ignore=tests/browser --ignore=tests/e2e` —
  **5237 passed, 1 failed**; the failure is
  `test_an_accepted_encoded_query_token_is_redacted` (`KeyError: raw_path`),
  verified to fail IDENTICALLY on the base commit (stash-verified) — the
  documented pre-existing baseline.
- Browser/E2E not run: no `static/` byte touched (no digest re-pin needed);
  zone respected (adapter + fixtures + tests + this doc only).

## Log

- L1 (2026-12-08, verbatim): fleet dossier agyfix — "Fix de bug reproducido en
  vivo de POST-09 (`agy` `/model` picker detector y walk) del roadmap
  `odd/roadmaps/parity-post/ROADMAP.md` (tipo: `bug`, causa raíz ya verificada
  en vivo el 2026-11-30 en `agy 1.5.20`)". Live facts captured in the dossier:
  Orchestrator paints two `Planner`/`Executor` rows instead of `Effort` and
  footer `←/→ Planner  tab Next Field`; `GPT-OSS 120B (Medium)` paints no
  section and footer without slider; filtered view paints `Search: Hydrogen`,
  one row `> Gemini 4 Hydrogen (current)` (ONE space before `(current)` while
  `_PICKER_ROW` required ` {2,}`), footer `esc Clear search`, and
  `len(block) == 1` while the code demanded `>= 2`; the old fingerprint
  included the dynamic section + footer, destabilizing identity on walk.
- L2 (2026-12-08): in-scope design decisions: (a) footer claim = exactly the 4
  observed wordings (`←/→ Effort` must be followed by `enter Select`;
  `←/→ Planner` must be followed by `tab Next Field`); (b) esc-tail ↔ search
  consistency pinned: `esc Clear search` ⇔ query present, `esc Go Back` ⇔
  empty Search (all 4 observed screens satisfy it; hybrids fail closed);
  (c) the region BETWEEN the row block and the footer is not inspected (same
  trust model as the statusline below the footer) — this consciously overturns
  `test_a_picker_without_the_effort_row_fails_closed` and the broken-footer
  case `Keyboard: ↑/↓ Navigate  enter Select  esc Go Back`, both re-pinned in
  their new honest form; (d) fixtures for the 3 new shapes are faithful
  reconstructions of the live 2026-11-30 observations (exact raw bytes
  unavailable); walk frames for pointer-only moves repaint the base fixture
  in-test.
- L3 (2026-12-08, implemented + verified): commit `1921f6c` on
  `fix/post-09-agy-picker`. RED→GREEN observed (11 RED → 22 green). Two
  verifier-facing notes: (a) the region between the row block and the footer
  is deliberately NOT inspected (Log L2c) — pinned by
  `test_the_no_slider_wording_claims_without_inspecting_below`; (b) test-only
  helper `_agy_point` preserves every row's own bytes and moves only the
  2-char glyph prefix. Pending: independent verifier verdict; then `done`.
- L4 (2026-12-08, verifier R1 FAIL -> fixed, commit `3e5564b`): blocker real
  en S5 — `block` guarda índices RELATIVOS a `window` pero el fingerprint leía
  `texts[row]` (absoluto): con `footer_at >= 40` (`start > 0`, el caso normal
  con `SCREEN_FULL_LINES`) se hasheaban líneas del transcript en vez de las
  filas (fp variaba con churn y NO cambiaba al mover el puntero). Fix exacto:
  `fingerprint_region([window[title_at]] + [window[row] for row in block])`
  (todo window-relativo, `title_abs` eliminado). Regresión RED→GREEN:
  `test_the_fingerprint_covers_only_the_panel_even_with_history` (60 líneas de
  transcript sobre el fixture; fp == bare, estable ante churn, sensible al
  puntero). Re-ejecutado: picker 23 passed; focused 435 passed; unit/API
  completa 5238 passed + el mismo baseline preexistente
  (`test_an_accepted_encoded_query_token_is_redacted`). Pendiente: recheck R2.
- L5 (2026-12-08, FINAL — verifier R2 PASS sobre `4b0c7c4`): veredicto
  independiente PASS S1-S8 sin bloqueantes. agyfix-v: S1-S4 y S6-S8 PASS;
  recheck S5 PASS con 312 passed en
  test_harness_dialogs+test_dialog_guard+test_tools y los 3 probes propios:
  P2 padded==bare, P3 puntero cambia fp, P5 churn de transcript estable
  (70 líneas arriba). Feature CERRADA en `fix/post-09-agy-picker`
  (`1921f6c`, `3e5564b` + docs `c132af9`, `4b0c7c4`, este commit). Pendiente
  para el lead/integración: merge a `main` y push quedan FUERA de esta tarea
  (decisión del operador).
