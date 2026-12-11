# PN-13 — Diálogos: recetas multi-dígito honestas, footer del menú genérico anclado, pane fresco pineado

Branch `fix/pn-13-dialogs` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-13-dialogs` · Runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` (separate processes for browser/e2e; none needed here). Delivery: work-unit commits on the branch; no push, no merge (C8).

## Specs (acceptance, verbatim from odd/roadmaps/parity-next/briefs/PN-13.md)

- **S1 — Honest multi-digit options.** An option whose printed number has two or more digits never claims a multi-digit key recipe: it declares `keys=()` so the server answers it by the walk, or an explicit untappable state. Tapping option 10 of the 11-option fixture never yields the 422 "Esa opción no está en este diálogo".
- **S2 — Tail-anchored generic menu.** The generic menu declines to `None` when printable junk sits below the hint footer (a negative test reproduces the PC-07 advisory); the family menus do not change.
- **S3 — Fresh-pane pin.** A test pins the current behavior of a pane before its first request: the payload carries no `model` / `context` keys (or carries them honestly absent). Production behavior does not change in this spec.
- **S4 — Dialog suite green.** `tests/test_harness_dialogs.py` passes (baseline on `main`: 243 passed), including the corpus rows that today pin the multi-digit recipes, which must be re-pinned to the honest contract.

Invariants (verbatim from the brief): fail-closed recognition (`dialogs/registry.py`): a dialog that cannot be answered safely becomes `unread`, never a guessed button. The guarded answer contract (`/pane/dialog/answer`) stays unchanged: same request shape, same 409/422/502 mapping. S1 must be solved WITHOUT editing `static/` or `tools.py`.

Risk (brief): `Risk: item 3 (the answer contract is consumed by the installed PWA)`: add a test proving the contract for single-digit options is unchanged. One commit per spec, and an independent verifier is required before acceptance.

Allowed edit surfaces: `hosts/herdr/brain/src/herdr_brain/dialogs/adapters/claude.py`, `hosts/herdr/brain/src/herdr_brain/dialogs/numbered.py`, `hosts/herdr/brain/tests/fixtures/dialogs/`, `hosts/herdr/brain/tests/test_harness_dialogs.py`, `hosts/herdr/brain/tests/test_session_routes.py`, `odd/tasks/pn-13-dialogs.md`.

## Tasks

- T1 (S1, S4 re-pin) — route: inline — Honest multi-digit recipes: `_row_recipe` helper in `claude.py`; `keys=()` for 2+ digit numbers in the legacy family select path and `_select_v2`; `nav_keys=("up","down")`/`commit_keys=("enter",)` on the select-family dialogs (the screen's own footer names them) so the walk can answer keys-less options; update the v2 single-select pin (nav/commit) and re-pin the 11-option corpus row to the honest contract; route-level tests in `test_session_routes.py`: tapping option 10 walks (never the 422) and a single-digit tap keeps the exact `["N","enter"]` recipe (Risk item 3). Status: done. Commit: `5a1a86f`. RED observed first: corpus honest-recipes assertion (`('10','enter') != ()`), the v2 walk-facts pin, and the route tap reproducing the 422 lie verbatim; then GREEN.
- T2 (S2) — route: inline — Tail-anchored generic menu: in `_generic_menu`, when the tail hint-footer group would claim, re-read the footer WITHOUT the group's last row; if a shorter footer still parses, the extent is ambiguous (wrap row vs junk below the true footer) → decline to `None`. Negative tests reproduce the PC-07 advisory (junk row glued below the rewind menu's footer; the claimed menu carried the junk buttons "Go back"/"Quit"). Status: done. Commit: `49c5417`. RED observed first; corpus (incl. the 2 wrapped-footers fixtures) stayed green.
- T3 (S3) — route: inline — Fresh-pane pin (test-only): in `test_session_routes.py`, a real `BrainTools.herd()` entry for a pane with a session id and no first request carries `model: None` and NO `context` key (tools.py:747-754 — propagation rides the /herd poll, not SSE). Status: done. Commit: `7c20457`. Pin passed as written (existing behavior, no production change).
- T4 (S4) — route: inline — Verification gate: focused dialog tests, unit/API suite once, JS suite once; record observed results; independent verifier verdict per S# (or "verifier pending" in the report). Status: done (verifier verdict pending — lead dispatches). Commit: n/a (verification).

## Log

- L1 (2026-12-11) — Operator approval, verbatim from the brief: "El operador aprobó el roadmap y la oleada 1 el 2026-12-11: los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningún plan en esta pestaña."
- L1a (2026-12-11) — Lead kickoff: "Hito **PN-13 (Diálogos: recetas multi-dígito honestas, footer del menú genérico anclado, pane fresco pineado)** del roadmap odd/roadmaps/parity-next/ROADMAP.md (tipo bug)." Contratos: C1 un solo worker toca static/; C2 un solo worker toca server.py (este worker no lo toca); C4 fail-closed y enmascarado antes de persistir; C5 payloads aditivos; C6 riesgo alto = un commit por unidad más verificador independiente; C7 ODD obligatorio; C8 sin push, sin merge, sin reinicio de servicio.
- L2 (2026-12-11) — Scope decision (in-scope, recorded here): the multi-digit honesty rule is applied to the SELECT paths (legacy family select/wizard_step + `_select_v2`), where the walk can genuinely answer a keys-less option. Multiselect box rows keep their digit-toggle keys: their choreography (`_answer_multiselect`) is digit-toggle based and a keys-less box would silently break the pinned toggle contract; Claude's AskUserQuestion boxes are single-digit in practice. Recorded as a known gap for the lead, not silently expanded.
- L3 (2026-12-11) — Verification evidence (from `hosts/herdr/brain/`, `uv run --extra dev python -m pytest`, never bare `pytest`):
  - `pytest tests/test_harness_dialogs.py` → **245 passed** (baseline 243 + 2 new S2 tests; the 11-option row re-pinned in place, no count loss).
  - `pytest tests/test_harness_dialogs.py::TestClaudeSingleV2 tests/test_harness_dialogs.py::TestClaude tests/test_session_routes.py::TestDialogAnswerWalkRecipes tests/test_session_routes.py::TestHerdFreshPanePayload` → **24 passed** (focused, post-S1).
  - `pytest tests/ --ignore=tests/browser --ignore=tests/e2e` → **5471 passed, 1 warning in 240.33s** (baseline on main: 5466; delta is exactly the 5 added tests — 2 route S1 + 2 S2 + 1 S3 — so 0 regressions; this doubles as the differential check over every existing behavior sharing the changed code: recognizer corpus, route mappings, herd payload).
  - `node --test tests/js/` → **927 passed, 0 fail** (3.4s).
  - Browser suite: not run — no `static/` change (per _COMMON.md; lead runs the full browser suite at integration).
- L4 (2026-12-11) — Independent verifier: **pending, lead-dispatched** (lead instruction 2026-12-11: "No lances verificador: el lead lo lanza con tu reporte"). No self-review is presented as the independent verdict.
- L5 (2026-12-11) — Known gaps / notes for the lead:
  - Multiselect rows with 10+ boxes would still carry digit-toggle keys that the dialect refuses (same lie class, different choreography) — out of scope per L2; flagged, not fixed.
  - Permission/confirm kinds with a multi-digit row now carry `keys=()` and the walk refuses them with `no_commit_key` (an honest refusal; the route maps it outside `invalid_target`). No corpus fixture exercises it (all permission rows are single-digit).
  - The S2 ambiguity rule can decline a footer whose wrap point falls exactly between `·` segments (fail-closed decline, never a lie); the two wrapped-footer corpus fixtures break without their last row and stay claimed.
  - No scratch dirs were created (tests are hermetic; no differential script needed — the suite delta is the differential).
