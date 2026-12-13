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

- T1 (S1) [inline] DONE — commit `2ce4253`. RED observed (toggle flip on unavailable rows, plain + wizard) → `dialogs.js` `selectionModel.toggle` guard + `unavailableNote()` chrome, `app.js` plain card + wizard capture rendering (disabled, `aria-disabled="true"`, terminal's `aria-pressed`, explanation span reusing `.dlg-opt-desc`), `dialogs.unavailable_checkbox` es/en. Digests re-pinned.
- T2 (S2) [inline] DONE — commit `40cf243`. Pins only (mechanism rides T1's guard): prechecked unavailable rides the payload, unchecked never enters, supported-only payload identical, wizard confirm carries the precheck.
- T3 (S3) [inline] DONE — commit `57823cc`. RED observed (structured 409 returned the changed line) → `statusFor` body-aware branch + `dialogs.unsupported_checkbox` es/en + `body` passed at the three app.js 409 call sites (option tap, choices submit, free-text send). String-detail 409, 422 and 502 pinned unchanged. Digests re-pinned.
- T4 (S5) [inline] DONE — commit `9c1caee`. `tests/browser/test_pn19b_multiselect.py`: eleven checkbox rows + walk row + submit, rows 2 (unchecked) and 7 (prechecked) unavailable; one-frame geometry under reduced motion at 390×844 (13 buttons, heights ≥44, stacked tops, inside 390 width); disabled row swallow-tap proves no toggle/POST; submit posts `{pane_id, fingerprint, choices: [0, 7, 10]}`; structured 409 → dedicated line; string 409 → changed line.
- T5 (S4) [inline] DONE — see Verification below; no new boot-time fetch (harness `blocked_requests` empty), walk-row shape unchanged (`aria-disabled` absent), `EXPECTED_DIGESTS` final.

## Verification

From `hosts/herdr/brain/` (never bare `pytest`; browser in its own process):
1. Focused: `node --test tests/js/dialogs.test.js tests/js/i18n.test.js` → 73/77 pass after each step; final 77 pass, 0 fail.
2. JS suite: `node --test tests/js/` → **966 passed, 0 failed**.
3. Unit/API: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e` → **5698 passed, 1 warning in 193.87s**.
4. Browser touched: `uv run --extra dev python -m pytest tests/browser/test_pn19b_multiselect.py` → **4 passed**; `tests/browser/test_dialog_buttons.py tests/browser/test_karaoke_harness.py` → **23 passed** (digests match).

## Log

- L1 (2026-12-13, operator approval via fleet dispatch): «El operador aprobo el roadmap; los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningun plan en esta pestana.» Dossier: herdr-fleet parity-next → pn-mselui; contracts C1 (sole static/ worker, re-pin digests), C2 (no Python), C5 (payload `{pane_id, fingerprint, choices}`), C6 (one commit per spec + independent verifier), C7 (ODD), C8 (no push/merge/restart).
- L2: Environment `uv sync --extra dev` done. Baseline read: `dialogs.js` buttonsFor/selectionModel/statusFor (29-41, 98-146, 202-224), app.js paint/handlers (4258-4403, 4703-4772, 4820+), i18n 130-156, tests/js/dialogs.test.js, tests/browser/test_dialog_buttons.py, test_pn01_identity_first.py (reduced-motion pattern), conftest karaoke_app, index.html dialog CSS (921-1009: `button:disabled`, `.dlg-opt-desc` reusable — no index.html change needed).
- L3: Implementation decisions. The signal is read raw (`option.unavailable_reason` truthy) — never inferred from row number or label; `buttonsFor` untouched so its pinned deepEqual shape stays intact. Unavailable rows keep following the agent's screen via `sync` (never `edited`), so the card always shows the terminal's state. The wizard's own 409 abort message is unchanged (S3 scopes the plain card; the stepper's drift abort keeps its card). `index.html` was NOT needed: the explanation rides the existing `.dlg-opt-desc` span and the existing `button:disabled` style.
- L4: Verification results recorded above (2026-12-13). Verifier pending — per contract C6 and the dossier, the lead dispatches the independent verifier; no self-verdict claimed per S#. No gaps known; scratch dirs: none (tests used in-process fixtures only).
