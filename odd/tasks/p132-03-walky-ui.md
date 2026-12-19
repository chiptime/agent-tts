# P132-03 — WalkyUI: message sheet + live composer + badge + dead-code cleanup

Objective: bring Walky (operator↔agent messaging) to life in the vanilla PWA (`window.WalkyUI`).
Branch: `feat/p132-03-walky-ui` (base `main` @ `6951df5f`). Delivery: single work-unit branch, no push.
Runner: `python -m pytest` (browser/unit, isolated SANDBOX) + `node --test tests/js/`. ZERO edits to `server.py`.

## Specs

- S1 (Playwright): With an active pane, the header `✉` button is visible, opens `#walky-sheet`, and submitting the composer sends `POST /msg/send` and renders the real outcome toast/strip returned by the mocked server (never faking success on error).
- S2 (Playwright): Opening `#walky-sheet` fetches `GET /msg/pane?pane_id=...` (NEVER `/msg/inbox`!), lists messages newest-first with readable state words (not color-only), and renders hostile bodies (`<script>`, `<img onerror>`) safely via `textContent` (0 XSS).
- S3 (Playwright): Clicking **Cancelar** on an operator `held` row sends `POST /msg/cancel {id}` and clicking **Descartar** on a `held` row sends `POST /msg/drop {pane_id, id}`; the UI reflects the updated state (`canceled` / `waiting_in_inbox`) cleanly.
- S4 (Playwright): The header badge shows the count of `held + queued` messages for the active pane and clears to hidden/0 after dropping/canceling the held message.
- S5 (Static check): `grep -c pane-msg hosts/herdr/brain/src/herdr_brain/static/app.js` == `0` (dead `#pane-msg*` code removed) and no JS error from missing dead IDs.
- S6 (Digests + boot + PN-42): `EXPECTED_DIGESTS` re-pinned for `/walky.js` + all modified static files; `"walky.js"` in `pwa_static.py` and `"/walky.js"` in `sw.js` `SHELL_ASSETS`; ZERO boot fetches (`blocked_requests` empty); `node --test tests/js/`, `test_karaoke_harness.py`, `test_walky_ui.py`, and `test_server.py -k stamps_every_local_ref` all pass in isolated SHORT `/tmp/p132-XXXXXX` PN-23 `SANDBOX`.
- S7 (Playwright geometry): At both `390×844` (mobile) and `1280×800` (desktop), `boundingClientRect` proves ≥44 px touch targets for the header button, Send, Cancel, Drop, and Close controls, with no horizontal overflow.

Decisions (assumptions, not requirements): badge counts `held+queued` messages addressed TO the active pane
(`to_pane === pane`); Cancelar only on operator-owned `held`/`queued`, Descartar only on `held`; the server stays the
authority on ownership (422/404 are shown honestly).

## Tasks

- T1 (S2,S3,S4,S7 helpers) RED tests: `tests/js/walky-ui.test.js` + `tests/browser/test_walky_ui.py` — route: inline (single behavior unit, no parallel units) — commit: pending (parent owns git) — RED observed: node test failed on the missing `walky.js` module; the browser suite failed on the missing `#walky-btn`.
- T2 (S1-S7) `static/walky.js` + `index.html` DOM/CSS + i18n + `app.js` cleanup/wiring + `sw.js`/`pwa_static.py` + digests — route: delegated fallback writer for substantial implementation — commit: pending (parent owns git) — GREEN observed (see T3).
- T3 verification (full suites per `_COMMON.md`) — route: inline — evidence: recorded below in L3.

## Log

- L1 (2026-12-19, operator approval of parity-132 + all defaults): "The operator approved `parity-132` and all 28 defaults (`Q1–Q28`) on `2026-12-19`: the defaults in these briefs ARE the approved plan."
- L2: Task from lead — "Execute P132-03 (WalkyUI: static/walky.js + #walky-sheet + live composer + held/queued header badge + Cancel/Drop buttons + remove dead pane-msg* in app.js + sw.js SHELL_ASSETS + pwa_static.py + EXPECTED_DIGESTS re-pin + Playwright tests; ZERO edits to server.py; NEVER call /msg/inbox!)".
- L3 (implementation + evidence, SANDBOX-isolated, run from `hosts/herdr/brain`):
  - `node --test tests/js/`: 1273 pass, 0 fail (`walky-ui.test.js`: 20 tests — pure helpers, `applyPatches`, textContent-only, no consuming-inbox read, epoch guards, DOM/sw/i18n wiring pins).
  - `python -m pytest tests/browser/test_walky_ui.py tests/browser/test_karaoke_harness.py`: 38 passed (26 walky, 12 harness incl. `EXPECTED_DIGESTS` re-pinned for `/`, `/app.js`, `/i18n/es.js`, `/i18n/en.js`, new `/walky.js`).
  - `python -m pytest tests/test_server.py -k stamps_every_local_ref`: 1 passed (`server.py` untouched; `_VERSIONED_REFS` already stamps `/walky.js`).
  - Neighbours (`test_pwa_shell`, `test_sw_offline`, `test_adaptive_layout`, `test_msg_action`): 25 passed, 6 skipped (the already-skipped legacy `test_msg_action.py`, whose `#pane-msg` UI this task removes).
- L4 (per-S coverage):
  - S1: `test_send_posts_the_pane_session_address_and_speaks_the_real_outcome`, `test_a_held_outcome_says_it_waits_and_stays_as_a_strip`, `test_a_refusal_never_fakes_success_and_keeps_the_draft`, `test_a_dead_connection_keeps_the_draft_and_says_so`, `test_blank_text_sends_nothing`, `test_a_draft_survives_a_close_and_reopen`, plus open/close by ✕/backdrop/Escape/Android back.
  - S2: `test_the_sheet_reads_msg_pane_never_the_consuming_inbox` (exactly one `GET /msg/pane?pane_id=…&limit=50`, zero `/msg/inbox`), `test_messages_list_newest_first_with_readable_state_words`, `test_every_ledger_state_has_a_word`, `test_hostile_text_is_rendered_inert`, `test_an_empty_log_and_a_failed_read_are_honest`, English locale test.
  - S3: `test_buttons_follow_ownership_and_state`, `test_cancel_posts_the_id_and_the_row_becomes_canceled`, `test_drop_posts_pane_and_id_and_the_row_waits_in_the_inbox`, `test_a_refused_hold_exit_is_shown_without_breaking_the_list`, `test_a_dead_connection_on_cancel_keeps_the_row`.
  - S4: `test_badge_counts_held_plus_queued_and_clears_after_the_exits` (3 → 2 → 1 → hidden with empty text).
  - S5: `grep -c pane-msg static/app.js` = 0 and `index.html` = 0; `test_dead_pane_msg_code_is_gone` + node pin; the harness fails any `pageerror`, so no JS error from missing dead IDs.
  - S6: digests re-pinned; `walky.js` in `pwa_static.py` and `/walky.js` in `sw.js` `SHELL_ASSETS`; boot silence asserted (`test_button_shows_only_with_a_live_session_and_boot_is_silent`, `blocked_requests` empty at teardown for every test).
  - S7: `test_touch_targets_and_geometry[mobile-390x844|desktop-1280x800]` (≥44px header button, Send, Cancel, Drop, Close; no horizontal overflow; ≤560px centered; full height on the phone).
  - Stale async across pane switches: `test_a_late_log_for_the_previous_pane_never_paints_into_the_new_one` and `test_a_late_send_answer_leaves_the_new_panes_composer_alone` (mutation-checked: disabling the epoch guards makes each fail).
- Decisions taken: (1) the log is patched in place from the `/msg/cancel` / `/msg/drop` answer (no refetch) and the patch is re-applied over any read that was already in flight, until the server row stops looking pending (`applyPatches`); (2) a pane change bumps an epoch, closes the sheet and drops that pane's list, badge, strip and draft; a stale answer only toasts; (3) the badge is `held+queued` with `to_pane === pane`, hidden with empty text at 0, and only known after the sheet has read the log (never polled); (4) the legacy skipped `tests/browser/test_msg_action.py` is outside the allowed surface and left as is.
- Independent verifier: pending (not run in this session).
- Parent spot check: browser WalkyUI and karaoke harness rerun, 38 passed. RDD is disabled locally. Native assessment failed because untracked inventory was not declared; no review approval is claimed.
