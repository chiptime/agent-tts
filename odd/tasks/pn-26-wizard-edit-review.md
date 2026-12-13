# PN-26 — The wizard's Edit works where it can, the review shows what was really sent, and the abort says why

Branch `fix/pn-26-wizard-edit-review` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-26-wizard-edit-review` · Brief `odd/roadmaps/parity-next/briefs/PN-26.md`
Test runner: `node --test tests/js/dialogs.test.js` + `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider` from `hosts/herdr/brain`, with the `_COMMON.md` isolation (fake HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_* under `/tmp/pn26`, real `~/.cache` symlinked for Playwright).

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-26.md)

- **S1 — Edit works where it can and is honest where it cannot.** In the review sheet, the step that is still on screen and has not been sent offers Edit; tapping it returns to that step's capture with its answer restored (the pick, the marks or the text), nothing is sent in between, and Next brings the review back with the updated answer. A step that was already sent shows no Edit button and says why, in the page language, in the same spirit as Back's rule that a sent step cannot be un-sent. The attribute mismatch is gone: a browser probe proves the tap reaches the machine's `edit`.
- **S2 — The review shows what was really sent.** When the server accepts a step whose capture was re-seeded by a changed-options re-read while the POST was in flight, the step's record is built from what was POSTED (the options, pick, choices and text as they were at send time), so the review sheet shows the answer that actually shipped, with its label taken from the options it was picked on. PN-25 S1 still holds: no stale index ships.
- **S3 — The abort card says why.** An abort caused by the server's refusal or by the stepper's own drift check keeps today's message; an abort caused by a failed send (a network error or a non-409 error status) shows its own message, in the page language, saying that the answer could not be sent and that nothing more was sent; the status line agrees with the card.
- **S4 — The proof moves with the fix.** One unit test per spec in `tests/js/dialogs.test.js` (RED on the base, then GREEN); browser probes at 390×844 in `tests/browser/test_wizard_stepper.py`: Edit then Next returns to the review with the new answer and no POST in between; a sent step shows the note and no button; the raced accept shows the shipped label; a failed send shows the failure message. Every served file that changed is re-pinned in `EXPECTED_DIGESTS`; the new i18n keys exist in Spanish and English; the whole JS suite and the browser harnesses of the dialog area are green.
- **S5 — Nothing else moves.** The plain dialog cards, the plain multiselect, the free-text editor outside a wizard, the server and the answer bodies are untouched, and every existing test keeps passing unchanged.

## Tasks

- T1 (S2, S3-machine, S1-machine): `dialogs.js` `wizardSession` — the record an accepted POST builds comes from a snapshot taken at send time (`captureSnapshot`/`upsertRecord(snapshot, submitted)`); `edit(step)` refuses an already-sent step (the brief's settled fact, now machine-enforced); `wizardSendFailedMessage()` + `wizardAbortMessage(reason)` chrome and the `dialogs.wizard_send_failed` / `dialogs.wizard_edit_sent` keys in both i18n. Unit tests in `tests/js/dialogs.test.js` (RED on base first). Route: inline.
- T2 (S1-paint, S3-paint): `app.js` wizard stepper section — the click delegation reads `data-wizard-edit` (the dead `data-step` read is gone); `paintWizardReview` offers Edit only on the unsubmitted answer and paints the sent note for the submitted ones; the abort card and `runWizardSend` choose the message by the abort's cause (`wizardAbortMessage(view.error)`). Browser probes in `tests/browser/test_wizard_stepper.py`. Route: inline.
- T3 (S4): `EXPECTED_DIGESTS` re-pinned from computed sha256 (dialogs.js + both i18n in T1's commit, app.js in T2's commit). Route: inline.
- T4: verification battery per the brief (js suite, wizard browser, neighbors, unit/API once). Route: inline.
- T5: milestone doc final + report. Route: inline.

## Verification log (each as `<command>: <observed result>`)

- `uv sync --extra dev --offline` (worktree `hosts/herdr/brain`, fresh venv): completed.
- RED, unit (base, before any src edit): `node --test tests/js/dialogs.test.js`: 4 failed — S1 `actual: true, expected: false` (a sent step's `edit(1)` was accepted); S2 `actual: [], expected: ['Pera']` (the record was built from the re-seeded, empty capture); S3 `TypeError: Dialogs.wizardAbortMessage is not a function`; chrome `Dialogs.wizardEditSentNote is not a function`.
- RED, browser (base): `pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider -k "edit_then_next or sent_step_shows_the_note or raced_accept or failed_send or review_shows_the_collected"`: `5 failed, 13 deselected in 41.08s` — the Edit tap did nothing (confirm still visible), the sent step still offered its button, the raced accept's review row was empty («Paso 1 de 2 · …Editar», no label), and the 500 card showed the «cambió» message.
- GREEN, unit: `node --test tests/js/dialogs.test.js`: `tests 67, pass 67, fail 0`.
- GREEN, browser: `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider`: `18 passed in 72.04s` (0 failed, 0 xfailed; the four new probes + the updated review-sheet contract).
- `node --test tests/js/`: `tests 984, pass 984, fail 0, skipped 0`.
- Neighbors, own process: `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_dialog_buttons.py tests/browser/test_pn19b_multiselect.py tests/browser/test_pn05_touch_targets.py tests/browser/test_karaoke_harness.py -q -p no:cacheprovider`: `29 passed in 46.19s` (karaoke harness green with the re-pinned digests).
- Unit/API once: `uv run --offline --no-sync --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q -p no:cacheprovider`: `5865 passed, 2 skipped, 1 warning in 187.91s`.
- EXPECTED_DIGESTS re-pinned from computed sha256 over the final bytes: app.js, dialogs.js, i18n/es.js, i18n/en.js (never hand-edited; sw.js never pinned).

## Verifier

Independent verifier: pending — per the fleet dispatch this worker does not spawn `gentle-ai-verify` itself; the lead dispatches verification.

## Scratch paths (lead removes)

- `/tmp/pn26/` — isolation root: `home/` (fake HOME with `~/.cache` symlinked for Playwright), `state/`, `config/`, `xdgstate/` (HERDR_BRAIN_STATE_DIR / XDG_* targets), `uv-sync.log`. `TMPDIR=/tmp/pn26`.

## Coverage

S1 covered (machine refusal + delegation attr + honest review paint + probes). S2 covered (send-time snapshot records). S3 covered (cause-aware abort card + status). S4 covered (RED→GREEN per spec, 4 browser probes, digests, i18n both languages, suites green). S5 covered (diff touches only the allowed wizard surfaces; plain cards, plain multiselect, free-text editor, server and answer bodies untouched; whole battery green).

## Log

- L1 (2026-12-13, fleet dispatch from lead `parity-next`, worker `pn-wizedit`): «[herdr-fleet parity-next -> pn-wizedit] You own this task in your feature tab end to end … Implement PN-26, a product fix in the wizard stepper of the Herdr Brain PWA: the review sheet's Edit button does nothing today, the review can show a step without the answer that really shipped, and the abort card blames a dialog change when the send simply failed. Work ONLY in your worktree /home/bruno/Code/personal/agent-tts-worktrees/pn-26-wizard-edit-review on branch fix/pn-26-wizard-edit-review (base 7727922: main plus the integration rehearsal of PN-17 and PN-25). Deliver on that branch with commits; do NOT merge, do NOT touch the main checkout, do NOT restart any service. The operator approved the roadmap; start now.»
- L2 (2026-12-13): Both RED phases observed on the base exactly as PN-25's verifier predicted. Implementation in two bisectable slices following PN-25's pattern: machine+chrome+unit tests first (dialogs.js, both i18n, dialogs.js+i18n digests — app.js bytes still old so its old pin stays true), then paint+probes (app.js, browser probes, app.js digest). The one legitimately touched existing contract — `test_review_shows_the_collected_answers_and_confirm_sends_once` asserting an Edit button on the SENT step — was updated to S1's honest contract (note, no button) in the same change; every other existing test passed unchanged (S5).

