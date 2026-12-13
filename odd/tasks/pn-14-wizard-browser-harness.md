# PN-14 — Browser harness for the wizard stepper at phone size (390×844)

Branch `test/pn-14-wizard-browser-harness` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-14-wizard-browser-harness` · Test-only milestone (no file under `src/` in scope).
Test runner: `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider` from `hosts/herdr/brain`, with the `_COMMON.md` isolation (fake HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_*, real `~/.cache` symlinked for Playwright).

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-14.md)

- **S1 — Review then confirm, one answer.** In a real Chromium page at 390×844, with the `/state` payload carrying a wizard dialog (a synthetic fixture is fine) and the dialog routes mocked, walking every step and reaching the review sheet shows the collected answers; confirming posts exactly one answer request whose body is the one the state machine builds for that path, and no further POST follows (no double submit on a double tap).
- **S2 — The abort card on drift.** When the dialog changes underneath the wizard (the server answers the step with the 409 «changed» the code already handles, or a new fingerprint arrives mid-run), the page paints the abort card with its status, sends nothing more for the old dialog, and never retries on its own.
- **S3 — Back with its reasons.** On a step where going back is allowed, Back returns to the previous step with its previous answer kept; where it is not allowed, Back is disabled and the page shows the reason, and no request is sent when it is tapped.
- **S4 — The disabled submit row.** On a step whose answer is still missing or invalid, the submit row is disabled (no POST on tap); once the step has a valid answer it becomes enabled and sends.
- **S5 — Measured phone layout.** For the states above, assert with `boundingClientRect` (not screenshots alone) that the stepper's controls are inside the 390×844 viewport, that its tappable controls carry a hit area of at least 44×44 CSS px, which is the touch-target rule of this roadmap (read how `tests/browser/test_pn05_touch_targets.py` measures it and reuse the same rule; do not copy a different one), and that the page has no horizontal overflow.
- **S6 — A defect is reported, never hidden and never fixed here.** If a probe shows the product misbehaving, keep the probe in the file as `pytest.mark.xfail(strict=True, reason="PN-14 <id>: <one line>")` so it fails loudly the day the product is fixed, and report it with the measured evidence (rects, request bodies, the exact step). Do NOT edit any file under `src/herdr_brain/` and do NOT edit `tests/browser/conftest.py`: register the routes your tests need inside your own module, because the browser conftest fails on any undeclared request.

## Code contract (what the product actually does — evidence for the two brief contradictions)

- State machine `wizardSession` in `src/herdr_brain/static/dialogs.js:288-625`; `back()` at 566-575: «Back rewinds LOCAL selections of the current capture only; it can never un-send a step. When there is nothing local to rewind it explains why (a sent step / the first step)» — Back never navigates to a previous step.
- Paint `paintWizardStepper`/`paintWizardCapture` in `src/herdr_brain/static/app.js:4499-4626`; Back renders `disabled` + `title` reason when `!view.canBack` (app.js:4573-4578); the Next submit row is created with NO `disabled` state (app.js:4580-4585) — an empty capture declines in `runWizardSend` with the `dialogs.none_selected` status and no POST (app.js:4659-4686, reason `empty`).
- The JS unit suite pins the same contract: `tests/js/dialogs.test.js:448-471` (Back rewinds local selections only, reasons `first`/`sent`), `:330-341` (empty capture never posts), `:373-390` (Confirm sends `{pane_id, fingerprint, choices}` exactly once).

## Contradictions to report to the lead (brief vs code — tests pin the code's own contract)

1. **S3**: the brief says Back «returns to the previous step with the answer kept» (PN-14.md:17). The code never navigates steps: Back clears the current capture's local marks only (dialogs.js:563-575 + docstring 279-284; unit test dialogs.test.js:448-471). Tests pin the code's contract.
2. **S4**: the brief's title says «the disabled submit row» and the acceptance says the row «is disabled» while the answer is missing (PN-14.md:18). The product renders Next always enabled and declines an empty tap with the «Marca al menos una opción antes de enviar.» status and no POST (app.js:4580-4585, 4675-4677; unit test dialogs.test.js:330-341). The observable contract (no POST while missing, sends once valid) is pinned; the literal `disabled` attribute does not exist.

## Tasks

- T1 (S1-S5): `hosts/herdr/brain/tests/browser/test_wizard_stepper.py` — synthetic wizard `/view` payloads, dialog routes registered in-module, walk/review/abort/back/submit tests at 390×844. Route: inline. Commit: (pending)
- T2 (S6): three defect probes as `xfail(strict=True)` with measured evidence (see Defects below). Route: inline. Commit: (with T1)
- T3: verification per the brief (two fake HOMEs, neighbors, mutation checks), milestone doc kept current. Commit: doc updates.

## Defects found (S6 — reported, not fixed here)

1. **wizard-walk-row** (`test_wizard_walk_row_matches_the_plain_cards_disabled_contract`, xfail strict): on a wizard multiselect step (2/2, the `claude-wizard-multi` shape), the dead Submit walk-row (`checked: null`) renders ENABLED and a tap paints `aria-current="true"` on it — a tap that can never change anything, invited by the DOM. The plain card renders the same row disabled on purpose («a dead checkbox-lookalike invites a tap that can never do anything. Render it disabled», app.js:4340-4345); `paintWizardCapture` (app.js:4530-4568) lacks that branch. Measured at 390×844: the row is a native enabled button 370×44. Correction batch 1 restructured the probe so it FLIPS: the tap evidence lives inside the not-disabled branch; once the row renders disabled the probe XPASSes and strict xfail fails loudly. Proof (scratch /tmp/pn14/mutbrain, fixed product simulated with a page.evaluate `disabled` on the row): `FAILED … [XPASS(strict)] … 1 failed`.
2. **first-step-409-swallowed** (`test_a_409_on_the_first_step_shows_the_abort_card`, xfail strict): a 409 «changed» on the wizard's FIRST step never paints the abort card. After the refusal, `runWizardSend` → `repaintWizardCard()` (app.js:4494-4497) feeds the stale step-1 screen into `feed()`, which resets on ANY step-1 wizard (dialogs.js:410-415) — the machine silently restarts in capturing mode and `paintWizardStepper` clears the drift status (app.js:4511). Observed: `.dlg-wizard-abort` absent, stepper repainted, `#dialog-status` empty. The unit suite never sees it because it feeds a step-2 dialog after the 409 (dialogs.test.js:392-411). On later steps (S2's review-confirm test) the card paints as contracted.
3. **back-stale-after-pick** (`test_back_unlocks_right_after_a_local_pick`, xfail strict): a local pick does not repaint the stepper (the paint identity — pane|mode|step|fingerprint — is unchanged by local state), so on a quiet screen Back stays `disabled` with the stale «No hay nada marcado en este paso.» title while the machine already reports `canBack=true`. The affordance unlocks only when a re-read changes the fingerprint (test_back_after_local_marks… walks through that re-read to exercise the allowed-Back path).
4. **same-step-stale-pick** (`test_a_same_step_repaint_with_new_options_never_ships_a_stale_pick`, xfail strict, correction batch 1 — verifier finding, the most severe): when the SAME wizard step re-reads with a NEW fingerprint and NEW options (same step count), the feed refresh branch (dialogs.js `wizardSession.feed`, the `meta.step === current` branch) refreshes `capture.structured`/`fingerprint` WITHOUT resetting the local pick, so Next ships the OLD index under the NEW fingerprint, the server's guard passes, and a wrong answer lands silently. Measured evidence (select step at 390×844):
   - Step payload A (fp `fp-swap-a`): index 0 «Production», index 1 «Stage». Operator picks index 0 (`aria-current=true`).
   - Re-read with the SAME step `{step:1, steps:2}`, options swapped (fp `fp-swap-b`): index 0 «Stage_v2», index 1 «Production». The rebuilt card paints NO mark — the stale pick is invisible in the DOM.
   - Tap Next → POST body `{"pane_id": "w1:p3", "fingerprint": "fp-swap-b", "option": 0}` → resolves to **«Stage_v2»** on `fp-swap-b`, while the operator picked «Production». Wrong answer shipped, no guard tripped, no abort.
   - The probe asserts the correct contract (whatever ships must name the picked option on its referenced payload, or nothing ships) and flips on either fix shape (pick reset → no POST; or any fix that keeps the pairing honest). Today's failure output: `AssertionError: the stale pick ships silently: POST body {'pane_id': 'w1:p3', 'fingerprint': 'fp-swap-b', 'option': 0} resolves to 'Stage_v2' on fingerprint fp-swap-b, but the operator picked 'Production' …`.

## Verification log (each as `<command>: <observed result>`)

Correction batch 1 runs (2026-12-13):

- HOME=/tmp/pn14/home1 … `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider -rx`: `10 passed, 4 xfailed in 62.49s` — the four XFAIL reasons print: first-step-409-swallowed, back-stale-after-pick, wizard-walk-row, same-step-stale-pick. Count unchanged from batch 0 (10 passed) because the restructured walk-row probe stays ONE xfail; the +1 xfail is the new same-step-stale-pick probe.
- Same under HOME=/tmp/pn14/home2: `10 passed, 4 xfailed in 60.12s` — identical.
- Neighbors, own process: `…pytest tests/browser/test_dialog_buttons.py tests/browser/test_pn19b_multiselect.py tests/browser/test_karaoke_harness.py -q -p no:cacheprovider`: `28 passed in 34.26s`.
- Item 1 XPASS proof (scratch /tmp/pn14/mutbrain, fixed product simulated by a page.evaluate setting `disabled` on the walk row before the probe's assertions — the probe's own logic untouched): `FAILED … test_wizard_walk_row_matches_the_plain_cards_disabled_contract … [XPASS(strict)] PN-14 wizard-walk-row: …` → `1 failed, 13 deselected` — the probe flips loudly the day the product is fixed.
- Item 2 evidence run (same scratch, `--runxfail` to surface the real failure): `AssertionError: the stale pick ships silently: POST body {'pane_id': 'w1:p3', 'fingerprint': 'fp-swap-b', 'option': 0} resolves to 'Stage_v2' on fingerprint fp-swap-b, but the operator picked 'Production' …` → `1 failed, 13 deselected in 6.29s`.

Batch 0 runs (2026-12-13):- `uv sync --extra dev` (worktree `hosts/herdr/brain`): completed; fresh `.venv` created in the worktree only.
- HOME=/tmp/pn14/home1 … `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_wizard_stepper.py -q -p no:cacheprovider`: `10 passed, 3 xfailed in 54.16s`.
- Same under HOME=/tmp/pn14/home2 (second fake HOME): `10 passed, 3 xfailed in 54.17s` — identical result.
- Neighbors, own process: `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_dialog_buttons.py tests/browser/test_pn19b_multiselect.py tests/browser/test_karaoke_harness.py -q -p no:cacheprovider`: `28 passed in 34.45s`.
- Mutation checks (one test per spec S1-S5, scratch copy at /tmp/pn14/mutbrain, outside the worktree) — each mutant FAILED as required:
  - S1 (confirm body `[0,1,2]` vs real `[0,1]`): `FAILED …review_shows…` — `{'choices': [0, 1]} != {'choices': [0, 1, 2]}`.
  - S2 (drift status text swapped for the «none selected» string): `FAILED …409_on_the_review…` — aria snapshot shows the real «El asistente cambió…» message.
  - S3 (disabled-Back title swapped for the en string): `FAILED …back_disabled_on_a_pristine…` — `+ No hay nada marcado en este paso.` / `- Nothing is marked on this step.`
  - S4 (Next body `option: 2` vs real `option: 1`): `FAILED …submit_row_holds…` — `{'option': 1} != {'option': 2}`.
  - S5 (touch floor doubled to 88 px): `FAILED …capture_state_measures…` — `4 control(s) below the 44 px floor: [{'label': 'Manzana', 'x': 10, 'y': 194.4, 'w': 370, 'h': 44}, …]` (also the measured-geometry evidence: full-width rows, exactly 44 px tall, x=10 inside the 390 viewport).

## Verifier

Independent verifier: pending — per the fleet dispatch this worker does not spawn `gentle-ai-verify` itself; the lead dispatches verification (`verifier pending`).

## Scratch paths (lead removes)

- `/tmp/pn14/` — isolation root: `home1/`, `home2/` (fake HOMEs, each with `~/.cache` symlinked to the real one), `state/`, `config/`, `xdgstate/`, `mutbrain/` (mutation-check scratch copy with a `.venv` symlink into this worktree).

## Log

- L1 (2026-12-13, operator-approved roadmap `parity-next`, wave dispatch): «[herdr-fleet parity-next -> pn-wizharness] You own this task in your feature tab end to end … The operator approved the roadmap; start now.» Work only in this worktree/branch; deliver with commits; no merge; report to the lead.
- L2 (2026-12-13): First run 7 passed / 3 failed. The failures exposed two real product behaviors (see Defects 2 and 3) and one brief-vs-code contradiction pair (S3/S4 above). S2's 409 case moved to the review-confirm path, where the product honors the contract; the first-step 409 is pinned as defect probe 2. Second run green: 10 passed, 3 xfailed.
- L3 (2026-12-13, correction batch 1 from the lead, verifier passed S1-S6 with no blockers): exactly two changes. (1) The walk-row probe restructured to flip on fix — the tap evidence moved inside the not-disabled branch, hit area asserted first; XPASS proven in scratch with a page.evaluate fix simulation → `[XPASS(strict)] → 1 failed`. (2) New strict xfail probe same-step-stale-pick pinned with the verifier's measured evidence (Production → Stage_v2 swap, fp-swap-a → fp-swap-b); added to Defects as #4. Verification re-run: 10 passed, 4 xfailed ×2 fake HOMEs; neighbors 28 passed.
