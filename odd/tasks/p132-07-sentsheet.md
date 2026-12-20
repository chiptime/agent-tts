# P132-07 — SentSheet + suggestion chips + Ajustes toggle

Objective: give the sent-line history Brain already records (`GET /sent`, `DELETE /sent`, `DELETE /sent/entry?id=`) a PWA surface (`window.SentUI`, `static/sent.js`).
Branch: `feat/p132-07-sentsheet` (base `main` @ `55f628b4`). Delivery: work-unit commits on the branch, no push.
Runner: `python -m pytest` (browser, isolated SANDBOX) + `node --test tests/js/`. ZERO edits to `server.py` / `sent_log.py`.

## Specs

- S1: El sheet abre SOLO por acción del usuario (cero fetch en boot — `blocked_requests` vacío tras cargar la PWA).
- S2: Tap en una fila (o en un chip) pone la línea en el composer **SIN enviar** (0 POST observables en el mock).
- S3: Forget por fila elimina la entrada (`DELETE /sent/entry?id=` con el `id` de la fila, la fila desaparece) y «borrar todo» pide confirmación antes de `DELETE /sent`.
- S4: Las líneas se pintan como text-nodes (test anti-innerHTML: una línea con `<img onerror>` aparece como texto literal) y un placeholder de secreto enmascarado no se altera.
- S5: Los chips filtran en cliente y se refrescan tras un envío confirmado; máx 12; targets ≥44 px a 390×844 (`boundingClientRect`).
- S6: El toggle de Ajustes apaga los chips sin apagar la grabación server-side (0 llamadas a rutas de escritura de `/sent` al alternar) y persiste tras recargar.

Decisions (assumptions, not requirements):
- D1: `GET /sent` rows carry `{ts (ISO), kind, pane_id, device?, line, id}` and NO `count`; the `×count` badge is derived client-side by grouping equal `(pane_id, line)` rows. Forgetting a grouped row deletes every member id (one `DELETE /sent/entry?id=` each); a row of count 1 issues exactly one call.
- D2: `kind: "keys"` rows (key presses, e.g. `Enter`) are never reusable lines and are filtered out of the sheet and chips; every other kind (reply, dialog, launch, session) is listed.
- D3: Chips come only from the composer's pane (`GET /sent?pane_id=<pane>&limit=100`, read once at first focus per pane, again after each confirmed `POST /pane/reply`), ranked collie-style: lines starting with the typed text first, then lines holding every typed word, then count, then newest; the line equal to the box is never offered; a box starting with a space/tab offers nothing.
- D4: `confirm.js` hard-codes send wording ("Confirm send", "✓ Send"), cannot take custom labels and is outside the edit surface, so the wipe confirmation is an own card in `sent.js` that reuses the same `.confirm-overlay/.confirm-card/.cf-*` classes with honest delete wording, same fail-closed contract (Escape/backdrop/cancel send nothing, no Enter-confirm, resolves once).
- D5: The 🕘 button and the chips live in ONE strip that FLOATS (`position: fixed`, placed by `sent.js`) just BELOW the cockpit tab row and exists only while the composer has focus (`#pane-reply:focus-within`). Observed failures that led here: a strip in the layout broke the pinned compact-zone budgets and swallowed taps on Stop/Send (layout change on focus); a 🕘 in the main row squeezed the input to ~75px; a strip floating directly under the composer row covered the tabs/find/fullscreen and swallowed the Terminal-tab tap (verifier blocker, REQUEST CHANGES 2026-12-20). Now it never overlaps a control (elementFromPoint check on tabs, tab tools, Stop, Send, input, call button, header buttons at 390x844 and 1280x800, chips on and off) and shifts nothing. With no chips the strip is unpainted and click-through except the 🕘, which is the sheet's only entry point (so it still renders with chips off). Tradeoff: with chips present the strip covers the transcript's top ~52px while the composer is focused.
- D6: The brief's `pwa_static.py` is `tests/browser/pwa_static.py` (as in P132-03); the lead confirmed it is in the surface. `tests/browser/conftest.py` gains a default empty `GET /sent` route (confirmed-send refresh would otherwise be blocked in every suite that sends a reply).

## Tasks

- T1 (S1-S6 pure helpers + wiring pins) `tests/js/sent-ui.test.js` — inline — RED observed (module missing), GREEN — commit: f5f4b6a4
- T2 (S1-S6 browser) `tests/browser/test_sent_ui.py` — inline — RED/GREEN as above — commit: f5f4b6a4
- T3 (S1-S6) `static/sent.js`, `index.html`, `app.js`, `settings.js`, i18n es/en, `sw.js`, `tests/browser/pwa_static.py`, `conftest.py` default route, digests — inline — commit: f5f4b6a4
- T4 verification — inline — evidence in Log

Route declaration: inline, single behavior unit, no parallel units, no writer reason.

## Log

- L1 (2026-12-19, operator approval of parity-132 + all defaults): "The operator approved `parity-132` and all 28 defaults (`Q1–Q28`) on `2026-12-19`: the defaults in these briefs ARE the approved plan."
- L2: Lead task — "Read and execute your task dossier … P132-07 — SentSheet + chips de sugerencias + toggle en Ajustes (cierra el 2.º `FALSO_OK_SIN_UI`)" (brief `odd/roadmaps/parity-132/briefs/P132-07.md`, authorized 2026-12-20).
- L3 (evidence, SANDBOX-isolated, from `hosts/herdr/brain`):
  - `node --test tests/js/`: 1292 pass, 0 fail (`sent-ui.test.js`: 19 tests).
  - `test_sent_ui.py + test_karaoke_harness.py + test_walky_ui.py + test_settings_ia.py`: 82 passed (35 sent-ui, 12 harness with digests re-pinned for `/`, `/app.js`, `/settings.js`, both i18n, new `/sent.js`).
  - Unit/API `tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=mux live`: 6851 passed, 2 skipped.
  - Regression neighbours (layout budgets, composer/steer, send receipts, operator dock, palette, destructive confirm, pwa shell, sw offline, conv sheet, pane keys, send tracking): 176 passed without test_sent_ui in the same process. Observed once: `test_conv_sheet_spaces_layout::test_drawer_reader_tap_speaks_the_selected_sentence` failed with `synthesis-failed` when the 20-file batch ran with test_sent_ui first; it passes alone, in its own file, together with test_sent_ui, and in the batch without test_sent_ui (Web Speech on Linux Chromium, per AGENTS.md) — treated as an environmental flake, not reproduced.
  - Mutation checks: disabling the epoch guards in `loadChips`/`load` fails both stale-answer browser tests.
- L4 (per-S coverage):
  - S1: `test_boot_is_silent_and_the_open_button_rides_the_focused_composer` (zero `/sent` at boot, `blocked_requests` empty via fixture teardown), `test_sheet_opens_by_tap_and_reads_this_pane_only`.
  - S2: `test_tapping_a_row_fills_the_composer_and_sends_nothing`, `test_tapping_a_chip_fills_the_composer_and_sends_nothing` (0 POST).
  - S3: `test_forget_deletes_the_entry_by_id_and_the_row_goes`, grouped/failed/404 forget tests, `test_wipe_asks_for_confirmation_before_deleting_anything` (cancel/Escape → 0 DELETE, confirm → one `DELETE /sent`).
  - S4: `test_hostile_and_masked_lines_are_painted_as_inert_text` (`<img onerror>` literal in sheet and chips, `…[masked]` untouched) + node textContent-only pin.
  - S5: chips tests (one read at first focus, client filter, max 12, refresh after confirmed send, no refresh after failed send), `test_touch_targets_and_geometry[390x844|1280x800]` (>=44px), floating-strip no-shift tests.
  - S6: toggle tests (0 non-GET `/sent` calls on toggle, off = no read, persists after reload, sheet still opens).
- L5 (decisions): see D1-D6. Also: wipe is always global `DELETE /sent` (label "Borrar todo", card says all panes) to match S3 literally.
- L6 (verifier REQUEST CHANGES, fixed): blocker "#sent-bar overlays tabs/find/fullscreen; Terminal tab tap swallowed with composer focused". Fix: strip placed below `#agent-tabs`, click-through unless it carries chips; regression `test_the_focused_strip_never_covers_a_control` (4 params: 2 viewports x chips on/off, taps Terminal then Agent tab) and `test_alone_the_strip_is_unpainted_and_click_through`; mutation (strip back under the composer row) fails 5 of 6 floating/cover tests. Re-run: node 1292/1292; browser sent_ui + karaoke_harness + walky + settings_ia + conv_sheet_spaces_layout + cockpit_dock_layout + adaptive_layout + send_receipts + pn05 composer/touch: 135 passed; digests re-pinned for `/` and `/sent.js`.
- Independent verifier: first pass S1-S6 MET with the blocker above; recheck pending.
