# PN-25 — The wizard stepper never ships a stale answer, and its three smaller defects

Branch `fix/pn-25-wizard-stepper-defects` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-25-wizard-stepper-defects` · Brief `odd/roadmaps/parity-next/briefs/PN-25.md`
Test runner: `node --test tests/js/dialogs.test.js` + `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider` from `hosts/herdr/brain`, with the `_COMMON.md` isolation (fake HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_* under `/tmp/pn25`, real `~/.cache` symlinked for Playwright).

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-25.md)

- **S1 — A stale mark never ships.** When the SAME step comes back with a new fingerprint, the local marks survive only if the operator is still looking at the same options: same number of rows and the same label at every index. If any label changed or a row was added or removed, the step's local marks are cleared (pick, selection marks and the typed text's row binding), the stepper stays on that step, the operator is told in the status line, in the page language, that the options changed and must be marked again, and a Next with nothing marked declines exactly as an empty step does. No POST can carry an index the operator did not pick on the options currently displayed. A re-render with identical options (a pointer move changes the fingerprint) keeps the marks, as today.
- **S2 — A refused step aborts out loud.** When the server refuses a step with the 409 «changed» (the first step included), the machine stays aborted and the abort card and its status are painted; nothing restarts in silence. The stepper restarts only when a fresh step-1 wizard with a fingerprint different from the one that caused the abort is on screen.
- **S3 — Back unlocks as soon as there is something to rewind.** After a local pick, toggle or typed text on the current step, Back becomes enabled at once, without waiting for any read, and its «nothing marked» reason is gone; after Back clears the marks it is disabled again with its reason.
- **S4 — The dead walk-row is honest.** In a wizard multiselect step the walk/submit row (`checked == null`) renders disabled, like the plain card does, keeps its hit area of at least 44×44 CSS px, and a tap never paints `aria-current` on it.
- **S5 — The proof moves with the fix.** The four strict xfails in `tests/browser/test_wizard_stepper.py` lose their marker and pass as ordinary tests; each of S1 to S3 gets its own unit test in `tests/js/dialogs.test.js` against the state machine (first RED on the base, then GREEN); every served file that changed is re-pinned in `EXPECTED_DIGESTS`; the two i18n dictionaries gain the same new keys in Spanish and English; the whole JS suite and the browser harnesses of the dialog area are green. One trap the verifier proved by simulation: the walk-row probe finds its row as `button[data-wizard-index="3"]`. If your fix for S4 removes that row from the DOM, changes its tag or re-keys it, the probe would stay silently xfailed behind an «element not found» error; in that case update the probe in the same change so it still asserts the honest contract (no enabled dead control, 44×44 where a control remains, no `aria-current` from a tap).
- **S6 — Nothing else moves.** The plain dialog cards, the plain multiselect, the free-text editor outside a wizard, the server and the answer bodies (`{pane_id, fingerprint, option}` and `{pane_id, fingerprint, choices}`) are untouched, and every existing test keeps passing unchanged.

## Tasks

- T1 (S1, S2, S3-machine): `dialogs.js` `wizardSession` — same-step refresh resets a changed step through `seedCapture` and signals `optionsChanged`; `abort` records the cause fingerprint and only a different-fingerprint step-1 restarts; `marksRevision` exposes the local-marks revision the paint identity needs; `wizardOptionsChanged()` chrome + the `dialogs.wizard_options_changed` key in both i18n. Unit tests in `tests/js/dialogs.test.js` (RED on base first). Route: inline. Commit: `9f03c41`
- T2 (S3-paint, S4): `app.js` wizard stepper section — Back refreshes in place on a local mutation and the paint identity carries `marksRevision`; `paintWizardCapture` renders the multiselect walk-row disabled (the plain card's checked-null rule) and paints `aria-current` from `pickedIndex()`; `paintStructuredDialog` surfaces the options-changed status. The four PN-14 probes lose `xfail(strict=True)`. Route: inline. Commit: `30e9053`
- T3 (S5): `EXPECTED_DIGESTS` re-pinned from computed sha256 (dialogs.js + both i18n in `9f03c41`, app.js in `30e9053`). Route: inline. Commit: (with T1/T2)
- T4: verification battery per the brief (js suite, wizard browser, neighbors, unit/API once, S4 measured rect at 390×844). Route: inline. Commit: (doc updates)
- T5: milestone doc final + report. Route: inline.

## Verification log (each as `<command>: <observed result>`)

- `uv sync --extra dev --offline` (worktree `hosts/herdr/brain`, fresh venv): completed.
- RED, unit (base, before any src edit): `node --test tests/js/dialogs.test.js`: 3 failed — S1 `actual: undefined, expected: { optionsChanged: true }`; S2 `actual: 'capturing', expected: 'aborted'` (the silent restart); S3 `actual: 'undefined', expected: 'number'` — and the S1 identical-options invariant test passed on base, as it must.
- RED, browser (base, `--runxfail`): `pytest tests/browser/test_wizard_stepper.py --runxfail -k "409_on_the_first_step or back_unlocks or walk_row or same_step_repaint"`: `4 failed, 10 deselected in 17.83s`.
- GREEN, unit: `node --test tests/js/dialogs.test.js`: `tests 64, pass 64, fail 0`.
- `node --test tests/js/`: `tests 976, pass 976, fail 0, skipped 0`.
- `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider`: `14 passed in 50.12s` (0 failed, 0 xfailed — the four former xfails pass as ordinary tests).
- Neighbors, own process: `pytest tests/browser/test_dialog_buttons.py tests/browser/test_pn19b_multiselect.py tests/browser/test_pn05_touch_targets.py tests/browser/test_karaoke_harness.py -q -p no:cacheprovider`: `29 passed in 35.19s` (karaoke harness green with the re-pinned digests).
- Unit/API once: `uv run --offline --no-sync --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q -p no:cacheprovider`: `5864 passed, 2 skipped, 1 warning in 186.75s`.
- S4 measured layout (scratch probe, deleted after): the disabled walk-row `boundingClientRect` at 390×844 = `{x: 10, y: 344.375, width: 370, height: 44}`, `disabled: true` — inside the viewport, 44 px tall, the same full-width row shape PN-14 measured while it was enabled.

## Verifier

Independent verifier: pending — per the fleet dispatch this worker does not spawn `gentle-ai-verify` itself; the lead dispatches verification.

## Scratch paths (lead removes)

- `/tmp/pn25/` — isolation root: `home/` (fake HOME with `~/.cache` symlinked for Playwright), `state/`, `config/`, `xdgstate/` (HERDR_BRAIN_STATE_DIR / XDG_* targets). `TMPDIR=/tmp/pn25`.

## Log

- L1 (2026-12-13, fleet dispatch from lead `parity-next`, worker `pn-wizfix`): «[herdr-fleet parity-next -> pn-wizfix] You own this task in your feature tab end to end … Implement PN-25, a product fix in the wizard stepper of the Herdr Brain PWA: four defects, the first of which can send a WRONG answer without any warning. Work ONLY in your worktree /home/bruno/Code/personal/agent-tts-worktrees/pn-25-wizard-stepper-defects on branch fix/pn-25-wizard-stepper-defects (base main @ efa4155). Deliver on that branch with commits; do NOT merge, do NOT touch the main checkout, do NOT restart any service. The operator approved the roadmap; start now.»
- L2 (2026-12-13): Both RED phases observed on the base exactly as the PN-14 evidence predicted (S2's RED failure mode literally read `actual: 'capturing', expected: 'aborted'`). Implementation: commit `9f03c41` (machine: S1 reset+signal, S2 cause fingerprint, S3 marksRevision, i18n key, unit tests) and `30e9053` (paint: identity+in-place Back, S4 disabled walk-row, picked-index paint, options-changed status, four probes unxfailed). S5's walk-row trap did NOT fire: the fix keeps the row in the DOM as `button[data-wizard-index="3"]` (only `disabled` added), so the probe needed no structural change — its defect branch stays as a loud regression detector.
- L3 (2026-12-13): Full battery green (see Verification log). S6: only the wizard surfaces moved — the plain cards, plain multiselect, free-text editor outside a wizard, server and answer bodies untouched; no new boot-time fetch (the options-changed line rides the existing poll repaint). Note: at commit `9f03c41` alone the four browser probes still carry their strict markers and XPASS (the machine half already fixed) — they went ordinary in `30e9053`; the final tree is fully green.
