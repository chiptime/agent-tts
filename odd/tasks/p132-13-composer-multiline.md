# P132-13 — Composer multilínea + vista expandida fullscreen

Objective: upgrade `#pane-reply-input` from a single-line `<input>` to an auto-growing
`<textarea rows="1">` and add the fullscreen `window.ComposerExpanded` layer that edits the
SAME draft node. Branch `feat/p132-13-composer-multiline` (base `main` @ `1d1b24e4`), worktree
`/home/bruno/Code/personal/agent-tts-worktrees/p132-13-composer-multiline`. Delivery: one
feature branch with work-unit commits, per the fleet dossier (no merge, push or PR from this
tab — the lead owns slicing). Test runner: `./.venv/bin/python -m pytest` from
`hosts/herdr/brain` under the PN-23 `SANDBOX` wrapper, plus `node --test tests/js/`.

## Specs

Source: `odd/roadmaps/parity-132/briefs/P132-13.md` (main checkout, read-only) and the fleet
dossier `p132-mlcomp.md`. Acceptance criteria, verbatim:

- **S1:** el textarea crece al escribir 3+ líneas y muestra scroll interno tras su techo.
- **S2:** la capa expandida ocupa `100dvh` con safe-area (Playwright `boundingClientRect`) y comparte el borrador (texto idéntico al colapsar).
- **S3:** Escape/Collapse/Send cierran y el envío dispara el guard destructivo.
- **S4:** un cambio de pane cierra la capa sin perder el borrador.
- **S5:** digests actualizados y suite browser green (incl. attachments, palette, sent, karaoke).

The brief's full statements, verbatim:

- **S1 (auto-grow + cap):** replace `#pane-reply-input` with `<textarea rows="1">` that grows smoothly via `scrollHeight` up to ~6 lines (~140–160px) and scrolls internally beyond the cap; resets height when cleared/sent.
  - Preserve Enter-to-send / Shift+Enter newline (desktop) or Ctrl/Cmd+Enter send (expanded view), plus 100% compatibility with existing `Attachments` (`paste`, markers `[Imagen #N]`), `/` command palette (`palette.js`), `SentUI` chips, `ComposerDraft.append`, destructive guard (`DestructiveGuard`), and Steer long-press!
  - Dossier: `ComposerDraft.append` "que ahora conserva `\n\n` reales!"; reset height "al recibir `ComposerDraft.append`".
- **S2 (`100dvh` + safe-area + single shared draft):** tapping the expand button (`>= 44px`, in the composer bar) opens a `position: fixed; inset-inline: 0; height: 100dvh; padding-top: env(safe-area-inset-top)` overlay (on desktop `>= 768px` centered/constrained to readable pane column width) sharing the EXACT same draft value as `#pane-reply-input` (collapsing leaves identical text in the inline textarea!).
- **S3 (close paths + destructive guard):** Escape, Collapse button (`>= 44px`), or Send (`>= 44px` / Ctrl+Enter / Cmd+Enter) close the overlay; clicking backdrop/outside does NOT accidentally dismiss; Send runs the exact `sendComposerReply` path including the destructive guard!
- **S4 (pane change closes without losing draft):** switching active pane closes the expanded overlay while keeping the draft intact (no silent wipe!).
- **S5:** register `/composer-expanded.js` in `static/index.html` (BEFORE `/attachments.js` per `attachments.test.js:293`!), `static/sw.js` (`SHELL_ASSETS`, zero creds!), `tests/browser/pwa_static.py`, `server.py` (ONLY 1-line `_VERSIONED_REFS`), and re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
  - NEVER add a new `var(--panel-2...)` occurrence in `static/index.html` (exact count 9, even comments count!).
  - Direct-child CSS `#conversation .turn.has-rendered > span:not(.who)`, `#call-drawer`, dictation/voice, and karaoke untouched; zero boot fetches (`blocked_requests` clean).
  - Dossier: place the script before `/zoom.js` (e.g. after `/diff-comments.js`) respecting the `attachments.test.js` and `output-zoom.test.js` adjacency pins; 0 new `innerHTML` sinks.

Checks: S1/S2/S3/S4 — `tests/browser/test_composer_multiline.py` (route-only Playwright
harness, 390x844 and 1280x800) + `tests/js/composer-expanded.test.js`; S5 — `node --test
tests/js/`, `tests/test_server.py -k stamp`, `tests/browser/test_karaoke_harness.py`.

## Assumptions (in-tab decisions, reopenable by the lead)

- A1. "Sin perder el borrador" (S4) is implemented as a per-pane in-memory draft: the text
  typed for pane A is stashed when the composer retargets and restored when it returns to A.
  The previous single-line behavior (wipe on every retarget) was the thing S4 forbids
  ("no silent wipe!"). Nothing is persisted across reloads (out of scope). P132-15's edge is
  kept: a draft that still carries attachment chips drops together with them (attachments.js
  revokes the chips on the same pane change), so a restored draft never shows a dangling
  `[Imagen #N]`.
- A2. Plain Enter in the EXPANDED layer inserts a newline (it is the multiline editor);
  Ctrl/Cmd+Enter or the Send button sends. Collapsed: Enter sends, Shift+Enter is a newline
  (the previous contract). The `/` palette keeps owning Enter/Escape while it is open. An
  IME composition Enter never sends.
- A3. The expand trigger lives in the floating `#sent-bar` strip (with 🕘 and 📷): the
  390px input row has no room for a third 44px button when Stop shows (P132-15 note).
- A4. One draft NODE: the layer moves the composer `<textarea>` itself under `document.body`
  and back, so attachments, palette, `ComposerDraft.append` and the guard all read the same
  element (no copy, no sync). Steer stays the inline composer's gesture (unchanged). A press
  on the layer's chrome never pulls the focus out of the draft; Escape is handled by the
  layer when the focus is inside it and by the shared Escape chain (as the topmost surface)
  when it is not.
- A5. Desktop (`>= 768px`): the layer is one 760px column centered in the viewport.

## Tasks

- T1 — S1..S5 — inline — [x] this document + RED tests (`tests/js/composer-expanded.test.js`,
  `tests/browser/test_composer_multiline.py`) — commit `52fc2e1e` (RED observed: node cannot
  find `static/composer-expanded.js`; browser `assert 'INPUT' == 'TEXTAREA'`)
- T2 — S1, S4 — inline — [x] `<textarea rows="1">` + autogrow + Enter semantics +
  `ComposerDraft.append` keeps `\n\n` + per-pane draft — commit `86002fa5`
- T3 — S2, S3 — inline — [x] `static/composer-expanded.js`, overlay markup/CSS, app.js wiring,
  `reply.*` i18n keys — commit `86002fa5`
- T4 — S5 — inline — [x] script tag, `sw.js` `SHELL_ASSETS`, `server.py` `_VERSIONED_REFS`,
  `pwa_static.py`, `EXPECTED_DIGESTS` re-pin — commit `86002fa5`
- T5 — S1..S5 — inline — [x] full verification (L8), log, docs commit — commit: the commit
  that carries this line

One feature commit (T2–T4) on purpose, as P132-25 did: the layer cannot land without the
textarea seam, and `EXPECTED_DIGESTS` must pin the final bytes of `/`, `/app.js` and both
dictionaries — splitting would only re-pin the same lines twice. Risk: item 3 (the composer's
element type, the shared Escape chain and the pane-change draft rule are used by the
attachments, sent, palette and dock seams; each keeps its own suite green, see L8).

Route: inline for every task — no parallel independent units (one shared composer), and the
writer-trigger context backstop has not fired.

## Log

- L1 (2026-12-19, operator): "El operador aprobó `parity-132` y todos los defaults `Q1–Q28`
  el 2026-12-19: ejecuta directamente investigación, ODD (RED→GREEN), implementación,
  verificación y commits en tu rama sin pedir aprobación de plan en tu pestaña. Si surge una
  ambigüedad real de producto, reporta `--kind question`."
- L2 (2027-01-01, dossier): "Crea `odd/tasks/p132-13-composer-multiline.md` citando `S1..S5`
  verbatim de `briefs/P132-13.md`. Haz un commit temprano con el task doc + tests RED".
- L3 (2027-01-01, exploration): the composer is `#pane-reply-input` (index.html:7062) read
  through `replyInput` in app.js (12 write sites); `attachments.js` fires a synthetic `input`
  after every write and documents itself as a textarea drop-in; `sent.js` fills through the
  app.js-injected `fill`. Script adjacency pins: `/zoom.js` → `/attachments.js` → `/app.js`
  (output-zoom.test.js:187, attachments.test.js:293) → the new module goes after
  `/diff-comments.js`. `EXPECTED_DIGESTS` must equal every static file on disk except
  `sw.js`, and `/` is hashed from the raw `index.html` bytes.
- L4 (2027-01-01, cross-feature): `tests/browser/test_diff_comments.py:289-292` pins the OLD
  `<input>` one-liner collapse of `ComposerDraft.append`; S1 replaces it on purpose (the
  test's own comment: "a textarea would keep them verbatim"). That file is outside the
  allowed surface — reported to the lead (`--kind note`, m134) with the 3-line fix; not
  edited here unless the lead authorizes it.
- L5 (2027-01-01, lead): "AUTORIZADO por el lead (superficie actualizada en briefs/P132-13.md):
  puedes editar únicamente las líneas 289–292 de hosts/herdr/brain/tests/browser/
  test_diff_comments.py para quitar el colapso heredado de <input> (one_line) y asertar
  input_value() == 'borrador\n\n' + expected ahora que #pane-reply-input es <textarea>."
  Applied verbatim: that hunk touches lines 289–292 only (`git diff -U0`).
- L6 (2027-01-01, RED → first GREEN run): S1 failed at `assert 19 <= 1` — an EMPTY textarea
  reported `scrollHeight` 61 in the 147px row. Measured in the harness: Chromium counts the
  PLACEHOLDER's wrapped lines in `scrollHeight` (with one line of text it reads 42, three
  lines 83). Decision: an empty box clears the inline height and is its CSS minimum; nothing
  is measured for it. A second finding: a measurement while the composer is still hidden
  reads `scrollHeight` 0 and had left an inline `2px` — now skipped (`offsetWidth` 0) and
  re-measured when `renderPending` shows or retargets the composer.
- L7 (2027-01-01, S3): the first S3 run showed a real gap, not a test typo — a press on the
  layer's title moved the focus out of the textarea, so Escape (listened on the layer) never
  fired. Decision: (a) the layer cancels only the focus side effect of `mousedown` on its
  chrome (buttons' clicks still fire, the textarea's caret is untouched); (b) the shared
  Escape chain in app.js collapses the expanded layer first when the key reaches `document`
  (the desktop case of a tap next to the column), guarded by `!event.defaultPrevented` so the
  «/» palette keeps owning its Escape. Test typos fixed in the same pass: a stray `)` in the
  IME probe, `page.keyboard.type` instead of a non-existent `keyboard.press_sequentially`,
  and a synthetic `paste` probe dropped (a synthetic ClipboardEvent inserts nothing; the
  paste seam is executed by `tests/browser/test_attachments.py`, which is in the set).
- L8 (2027-01-01, verification on `86002fa5`, every command under the PN-23 SANDBOX wrapper):
  - `node --test tests/js/`: 1715 passed, 0 failed (1713 before + 2 new).
  - `pytest -q tests/test_server.py -k stamp`: 3 passed, 113 deselected.
  - Playwright dossier set, one process (`test_composer_multiline.py test_attachments.py
    test_command_palette.py test_sent_ui.py test_diff_comments.py
    test_karaoke_harness.py`): 121 passed in 102.58s — 16 are the new file (S1 ×5 incl.
    both viewports, S2 ×2, S3 ×4, S4 ×2, boot ×1), the karaoke digest check and a clean
    `blocked_requests`.
  - Differential (every other suite that touches `#pane-reply-input`, not only the dossier
    list): `test_operator_dock.py test_pairing_recovery.py test_palette_project_cmds.py
    test_pane_reply_destructive.py test_pn05_composer_feedback.py test_pn06_confirm_card.py
    test_send_receipts_browser.py` → 71 passed; `test_pn01_identity_first.py
    test_pwa_shell.py test_send_tracking_card.py test_support_report_card.py
    test_adaptive_layout.py test_cockpit_dock_layout.py` → 38 passed (the compact-zone
    height pins hold: the idle textarea is the input's 44px row). The only intended
    difference vs the base is the lead-authorized diff-comments assertion (L5).
  - Not run: `tests/e2e` (outside the dossier set; needs the engine interpreter) and the
    full unit/API suite (no Python module changed — `server.py` gained one string tuple).
- L9 (2027-01-01, scope check before committing): `var(--panel-2` count 9; the direct-child
  rule `#conversation .turn.has-rendered > span:not(.who)` untouched; 0 new HTML sinks
  (`composer-expanded.js` pins it); `sw.js` +1 asset path only; `server.py` +1
  `_VERSIONED_REFS` line; `test_diff_comments.py` lines 289–292 only; no AI attribution.
- L10 (2027-01-01): independent verifier NOT run here (fleet rule: the lead dispatches it) —
  **verifier pending**. Open for the lead: the per-pane draft rule (A1) also changes the
  COLLAPSED composer's pane-switch behavior (restore instead of wipe); reopenable.
