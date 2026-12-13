# PN-19b — Multiselección con 10 o más casillas, interfaz: la casilla no admitida no se ofrece, conserva su estado y el rechazo se explica

Branch `fix/pn-19b-multiselect-ui` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-19b-multiselect-ui` · Milestone doc `odd/tasks/pn-19b-multiselect-ui.md` · Read `briefs/_COMMON.md` first.

## Evidence (PN-19a is integrated in `main` since `ad7ea8f`; frontend re-read on `main`)
- Backend contract you consume, already verified: only an unsupported Claude multiselect checkbox row carries `options[i].unavailable_reason = "unsupported_checkbox"` (a display-only fact; the payload never carries key recipes). Both answer forms refuse such a row with HTTP 409 and `detail = { "reason": "unsupported_checkbox", "message": "This checkbox cannot be answered safely." }` and zero keys sent. A stale fingerprint keeps its previous 409 with a string `detail`. A prechecked unsupported row needs no change, so a selection that leaves it checked answers normally.
- The PWA ignores that signal today. `buttonsFor` (`static/dialogs.js:29-41`) copies only label, description and checked. `selectionModel` (`static/dialogs.js:98-146`) lets `toggle` flip any row whose `checked` is not null, and `choices()` returns every row whose local state is true. In `static/app.js`, `paintStructuredDialog` creates the selection when the dialog is a multiselect (`app.js:4136`), paints one button per option with `data-index` and `aria-pressed` (`app.js:4149-4163`), adds the explicit Submit (`app.js:4194`) and re-syncs the boxes from fresh options (`app.js:4217-4230`); the toggle handler is at `app.js:4558-4565` and `submitDialogChoices` at `app.js:4568`.
- The refusal is misread: `submitDialogChoices` keeps only the status (`statusFor({ status: result.status }, labels)`, `app.js:4614`) and `statusFor` (`static/dialogs.js:202-224`) turns every 409 into "El diálogo cambió antes de responder; nada se envió" (`dialogs.changed`). For an unsupported checkbox nothing was sent, which is true, but the stated cause is false. The wizard's multiselect steps use the same selection model (`static/dialogs.js:288`).
- Existing texts live in `static/i18n/es.js:124-133` (`dialogs.submit_selection`, `dialogs.none_selected`, `dialogs.changed`, `dialogs.option_gone`, `dialogs.fail`) with parallel keys in `static/i18n/en.js`. Tests: `tests/js/dialogs.test.js` and `tests/browser/test_dialog_buttons.py`.
- Line numbers are orientation: this milestone starts on a `main` that already contains PN-01, which changed `app.js`, `pairing.js`, `index.html`, `settings.js` and both i18n files.

## Specs (acceptance; quote them verbatim in your milestone doc)
- **S1 — Not actionable.** A checkbox row that carries `unavailable_reason` renders as a disabled row: it cannot be toggled, it announces itself as disabled (`aria-disabled="true"`), it shows the checked state the terminal reports without letting the user change it, and it shows a short explanation in the page language. It never enters the local toggling, in a plain multiselect and in a wizard step alike. Rows without the signal are rendered and behave exactly as today.
- **S2 — Submit stays honest.** The submitted `choices` contain every checked row the terminal shows, including a prechecked unavailable one, and never an unchecked unavailable one. A submit that involves only supported rows sends exactly the payload it sends today.
- **S3 — The refusal is explained.** When the server answers 409 with `detail.reason === "unsupported_checkbox"`, the card shows a dedicated message that says that this checkbox cannot be changed from here and that nothing was sent. A 409 whose `detail` is a string keeps today's "dialog changed" message; the 422 and 502 paths are unchanged.
- **S4 — No regression.** Other dialog kinds, other harnesses, single-digit rows, the wizard, the free-text editor and the model picker render and answer as before. JS suite green, the touched browser harnesses green, `EXPECTED_DIGESTS` re-pinned, no new boot-time fetch.
- **S5 — Proven in a browser.** A Playwright harness at 390×844 loads an eleven-row multiselect payload with two unavailable rows (one of them prechecked): the unavailable rows are disabled and explained, the supported rows toggle and submit the expected indices, the structured 409 shows the dedicated message and a string-detail 409 the previous one. Read geometry only on a settled layout (the PN-01 harness boots under `prefers-reduced-motion` and reads geometry in one frame: follow that pattern).

## Allowed edit surfaces
- `hosts/herdr/brain/src/herdr_brain/static/dialogs.js`
- `hosts/herdr/brain/src/herdr_brain/static/app.js`
- `hosts/herdr/brain/src/herdr_brain/static/i18n/es.js`
- `hosts/herdr/brain/src/herdr_brain/static/i18n/en.js`
- `hosts/herdr/brain/tests/js/`
- `hosts/herdr/brain/tests/browser/`
- `hosts/herdr/brain/tests/browser/test_karaoke_harness.py`
- `odd/tasks/pn-19b-multiselect-ui.md`

`index.html`, `settings.js`, `pairing.js`, every Python file and `sw.js` are out of scope. If the explanation cannot be styled without touching `index.html`, stop and report `question` to the lead with the evidence.

## Invariants to reuse and keep
- The page never decides that a row is unsupported on its own: it only renders what the server marks. Do not infer the signal from the row number or the label.
- The payload remains `{ pane_id, fingerprint, choices }` (`choicesPayload`); the tap names rows and the server re-reads the pane.
- Every new user-facing string goes through `t()` / the dictionary, in `es` and `en`; option labels and descriptions are agent text and ride verbatim.
- Do not weaken any assertion of the existing dialog harnesses; add, do not edit down.
- The browser harness fails closed on undeclared traffic: mock the `/pane/dialog/answer` routes your test exercises.
- Keep the direct-child selector rule for `#conversation .turn.has-rendered` untouched.

## Risk
`Risk: item 3 (the dialog answer contract is consumed by the installed PWA; here only its rendering changes, the payload stays the same)`. One commit per spec, and an independent verifier is required before acceptance.

## Verification
Commands are in `briefs/_COMMON.md`. This milestone touches `static/`, so run the browser harness files it touches in their own process and re-pin `EXPECTED_DIGESTS` for every served file you change.
