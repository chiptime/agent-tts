# PN-19b — Multiselección con 10 o más casillas, interfaz: la casilla no admitida no se ofrece, conserva su estado y el rechazo se explica

Branch `fix/pn-19b-multiselect-ui` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-19b-multiselect-ui` · Brief `odd/roadmaps/parity-next/briefs/PN-19b.md` (read after `briefs/_COMMON.md`).

## Specs (acceptance, quoted verbatim from the brief)

- **S1 — Not actionable.** A checkbox row that carries `unavailable_reason` renders as a disabled row: it cannot be toggled, it announces itself as disabled (`aria-disabled="true"`), it shows the checked state the terminal reports without letting the user change it, and it shows a short explanation in the page language. It never enters the local toggling, in a plain multiselect and in a wizard step alike. Rows without the signal are rendered and behave exactly as today.
- **S2 — Submit stays honest.** The submitted `choices` contain every checked row the terminal shows, including a prechecked unavailable one, and never an unchecked unavailable one. A submit that involves only supported rows sends exactly the payload it sends today.
- **S3 — The refusal is explained.** When the server answers 409 with `detail.reason === "unsupported_checkbox"`, the card shows a dedicated message that says that this checkbox cannot be changed from here and that nothing was sent. A 409 whose `detail` is a string keeps today's "dialog changed" message; the 422 and 502 paths are unchanged.
- **S4 — No regression.** Other dialog kinds, other harnesses, single-digit rows, the wizard, the free-text editor and the model picker render and answer as before. JS suite green, the touched browser harnesses green, `EXPECTED_DIGESTS` re-pinned, no new boot-time fetch.
- **S5 — Proven in a browser.** A Playwright harness at 390×844 loads an eleven-row multiselect payload with two unavailable rows (one of them prechecked): the unavailable rows are disabled and explained, the supported rows toggle and submit the expected indices, the structured 409 shows the dedicated message and a string-detail 409 the previous one. Read geometry only on a settled layout (the PN-01 harness boots under `prefers-reduced-motion` and reads geometry in one frame: follow that pattern).

Allowed edit surfaces: `static/dialogs.js`, `static/app.js`, `static/i18n/es.js`, `static/i18n/en.js`, `tests/js/`, `tests/browser/`, `tests/browser/test_karaoke_harness.py`, this file. `index.html`, `settings.js`, `pairing.js`, every Python file and `sw.js` are out of scope.

Invariants: the page only renders what the server marks (`unavailable_reason`); payload stays `{pane_id, fingerprint, choices}` (`choicesPayload`); new strings via `t()`/dictionary in `es` and `en`; no existing harness assertion weakened; browser harness fails closed on undeclared traffic (mock every `/pane/dialog/answer` route); direct-child selector rule for `#conversation .turn.has-rendered` untouched.

## Tasks

- T1 (S1) [inline] RED tests for unavailable rows (buttonsFor signal read, toggle refusal plain + wizard, rendering flags) → implement in `dialogs.js` (`selectionModel.toggle` guard) + `app.js` (plain card + wizard capture: disabled, `aria-disabled`, terminal's `aria-pressed`, explanation span) + `dialogs.unavailable_checkbox` in es/en → commit `feat(pn19b)`; re-pin digests. Risk: item 3 (dialog answer contract consumed by the installed PWA; rendering only, payload unchanged).
- T2 (S2) [inline] payload-honesty pins (prechecked unavailable included, unchecked never, supported-only identical, sync follows the agent on unavailable rows, wizard choices include the precheck) → commit `test(pn19b)`; re-pin if bytes changed.
- T3 (S3) [inline] RED test for the dedicated 409 line → implement `statusFor` body-aware branch + `dialogs.unsupported_checkbox` es/en + pass `body` at the three app.js 409 call sites → commit `feat(pn19b)`; re-pin digests.
- T4 (S5) [inline] browser harness `tests/browser/test_pn19b_multiselect.py` (390×844, eleven checkbox rows + walk row, two unavailable with one prechecked, one-frame geometry under reduced motion) → commit `test(pn19b)`.
- T5 (S4) verification: focused JS, JS suite, unit/API suite, touched browser harnesses; digests final; log results.

## Verification

From `hosts/herdr/brain/` (never bare `pytest`; browser in its own process):
1. Focused: `node --test tests/js/dialogs.test.js tests/js/i18n.test.js`
2. JS suite: `node --test tests/js/`
3. Unit/API: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e`
4. Browser touched: `uv run --extra dev python -m pytest tests/browser/test_pn19b_multiselect.py tests/browser/test_dialog_buttons.py tests/browser/test_karaoke_harness.py`

## Log

- L1 (2026-12-13, operator approval via fleet dispatch): «El operador aprobo el roadmap; los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningun plan en esta pestana.» Dossier: herdr-fleet parity-next → pn-mselui; contracts C1 (sole static/ worker, re-pin digests), C2 (no Python), C5 (payload `{pane_id, fingerprint, choices}`), C6 (one commit per spec + independent verifier), C7 (ODD), C8 (no push/merge/restart).
- L2: Environment `uv sync --extra dev` done. Baseline read: `dialogs.js` buttonsFor/selectionModel/statusFor (29-41, 98-146, 202-224), app.js paint/handlers (4258-4403, 4703-4772, 4820+), i18n 130-156, tests/js/dialogs.test.js, tests/browser/test_dialog_buttons.py, test_pn01_identity_first.py (reduced-motion pattern), conftest karaoke_app, index.html dialog CSS (921-1009: `button:disabled`, `.dlg-opt-desc` reusable — no index.html change needed).
