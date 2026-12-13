# PN-19 — Honest multiselect recipes
Branch: `fix/pn-19-multiselect-digits` · Delivery: local work-unit commit; no push or merge.
Runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain`.

## Specs
- **S1 — Honest multi-digit checkbox rows.** In a Claude multiselect, a row whose printed number has two or more digits never claims a multi-digit key recipe: it is answered by the walk with the recipe the real multiselect grammar already uses to toggle a row, or it is declared untappable. Toggling row 10 of an 11-row multiselect fixture never yields the 422 "Esa opción no está en este diálogo".
- **S2 — Single-digit rows unchanged.** Rows numbered 0 to 9 keep exactly their current recipes, the submit choreography of the multiselect is unchanged, and the `/pane/dialog/answer` contract is unchanged (a test proves it).
- **S3 — Provenance honest.** The fixture that proves S1 is either a real capture or is labeled as synthetic-derived in `tests/fixtures/dialogs/provenance.md`. `tests/test_harness_dialogs.py` stays green (baseline on `main` after PN-13: 245 passed).

## Tasks
- T1 (S1–S3): S2/S3 met in `2ea8fc6` (independently verified). Correction 1 backend in `31aa58c` (log `7f796c4`): ready for lead integration and independent recheck; S1 stays open until the UI consumes the signal. Risk: items 2 and 3 (terminal guard and shared dialog API).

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
- L7: Independent verifier verdict for `beaedca`: S1 UNMET, S2/S3 MET; guards confirmed for both request forms. Lead approved correction 1 backend only: optional display-only unavailability signal and distinct stable API refusal; no static or browser edits. UI implementation and S1 recheck remain pending. Scratch HOME/TMPDIR: `/tmp/opencode/pn19-correction-3Ep06R`.
- L8: Backend contract: unsupported checkbox rows alone carry display-only `unavailable_reason: "unsupported_checkbox"`; recipes remain private. Both answer forms return HTTP 409 with `detail.reason: "unsupported_checkbox"` and an explanatory `detail.message`; stale fingerprints retain their existing 409 string detail. Supported selections and Submit choreography remain unchanged.
- Correction 1 RED: `HOME=/tmp/opencode/pn19-correction-3Ep06R TMPDIR=/tmp/opencode/pn19-correction-3Ep06R uv run --offline --no-sync --extra dev python -m pytest tests/test_harness_dialogs.py tests/test_dialog_button_endpoint.py -q -p no:cacheprovider`: 7 failed, 349 passed (missing payload marker and refusal mapping).
- Correction 1 GREEN: same command: 358 passed. Independent verifier's `test_s1_choices_mixed_refuses_before_any_toggle` and `test_guard_scoped_choices_only_tappable_box_answers` were read from its scratch file and adapted into `tests/test_dialog_button_endpoint.py`. The RED run logged `held-permission socket unavailable — AF_UNIX path too long` (an environment artifact of the long scratch `TMPDIR`, unrelated to this change); reruns with the short scratch path `/tmp/opencode/pn19s` (separate `HOME`/`TMPDIR`) logged nothing.
- Backend candidate ready for lead integration; S1 remains open until UI is proven and independently rechecked. No live probes or external access.
