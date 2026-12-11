# PN-19 — Honest multiselect recipes
Branch: `fix/pn-19-multiselect-digits` · Delivery: local work-unit commit; no push or merge.
Runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain`.

## Specs
- **S1 — Honest multi-digit checkbox rows.** In a Claude multiselect, a row whose printed number has two or more digits never claims a multi-digit key recipe: it is answered by the walk with the recipe the real multiselect grammar already uses to toggle a row, or it is declared untappable. Toggling row 10 of an 11-row multiselect fixture never yields the 422 "Esa opción no está en este diálogo".
- **S2 — Single-digit rows unchanged.** Rows numbered 0 to 9 keep exactly their current recipes, the submit choreography of the multiselect is unchanged, and the `/pane/dialog/answer` contract is unchanged (a test proves it).
- **S3 — Provenance honest.** The fixture that proves S1 is either a real capture or is labeled as synthetic-derived in `tests/fixtures/dialogs/provenance.md`. `tests/test_harness_dialogs.py` stays green (baseline on `main` after PN-13: 245 passed).

## Tasks
- T1 (S1–S3): inline implementation and tests in `5c81d93`; verification by lead pending. Risk: items 2 and 3 (terminal guard and shared choices contract).

## Log
- L1: Operator approved the parity-next roadmap and wave 1 on 2026-12-11, according to `briefs/_COMMON.md`; the brief is the approved plan.
- L2: Lead granted exclusive ownership of `tools.py` for PN-19, limited to `_answer_multiselect` checkbox-toggle path and strictly necessary helpers, plus `tests/test_dialog_button_endpoint.py`. PN-17 waits for ownership release. Do not edit `server.py` or `static/`.
- L3: Existing choices path rejects empty or multi-digit recipes as `invalid_target`, mapped to the misleading 422. Do not guess toggle semantics; unsupported requests must fail safely before any partial writes.
- L4: Scope question sent to lead: `option` requests bypass `_answer_multiselect`; a checkbox with `keys=()` reaches the generic walk and sends the dialog's submit `enter` key on that checkbox. The permitted edit scope excludes this dispatch path. Existing evidence confirms digit toggles and Enter on Submit, not Enter on a focused checkbox. No source changes made; independent verifier remains pending.
- L5: Lead approved a localized option guard and endpoint regression test. Reject unsupported checkbox options before sending any key; preserve the route's existing request and status mapping. No `server.py`, `dialog.py`, or `static/` edits. No live probes or external access.
- L6: No evidence establishes the actual toggle for a focused multi-digit checkbox. The adapter exposes no digit recipe; unsupported changed boxes are refused before any key on both answer paths. The current 502 mapping carries the explicit English detail, but its status does not distinguish an unsupported action and the existing PWA still presents checkbox rows as selectable; UI/API follow-up is outside the authorized surface. No walk is claimed or tested as a toggle.
- RED: focused command reported 3 failed, 347 passed: dishonest recipes, partial choices attempt, and option 422.
- GREEN: `uv run --extra dev python -m pytest tests/test_harness_dialogs.py tests/test_dialog_button_endpoint.py -q`: 354 passed.
- Suite: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: 5496 passed, 1 getpass warning.
- JS: `node --test tests/js/`: 927 passed, 0 failed.
- Independent verifier: pending lead dispatch. Browser, live panes and services not exercised. Tests used pytest's default OS temporary directory; no dedicated scratch path was created.
