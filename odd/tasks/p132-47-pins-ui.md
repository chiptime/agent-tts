# P132-47 — PinsSheet UI

- Objective: pins interaction (hold → Pin, mark, sheet, "Mostrar en el chat") over the integrated P132-46 routes, preserving reader and karaoke.
- Branch: `feat/p132-47-pins-ui` (base `main` @ `e0e9ab1d`), worker `p132-pinsui`, lane S. Delivery: work-unit commits on the branch, no push/merge.
- Test runner: `node --test tests/js/` and `python -m pytest tests/browser/test_pins_ui.py tests/browser/test_karaoke_harness.py` from `hosts/herdr/brain` (isolated `HOME`).
- Brief: `odd/roadmaps/parity-132/briefs/P132-47.md` (+ `_COMMON.md`) in the main checkout, read-only.

## Specs

- **S1:** Playwright — hold → Pin; marca visible; sheet lista newest-first con excerpt+tiempo.
- **S2:** «Mostrar en el chat» revela turno viejo vía `revealHistoryThrough` y scrollea con marca.
- **S3:** unpin optimista con rollback + aviso en refusal.
- **S4:** sin fetches al boot (`blocked_requests` limpio).

Cross-cutting (brief "Verification"): RED → GREEN, JS suite, real Playwright at 390×844 and wide, touch targets ≥44 px, digest checks; asset registered in the offline shell (`sw.js`); reader/karaoke behaviour preserved; pin text painted with `textContent`. Lane B was subsequently released specifically for the `_VERSIONED_REFS` registration.

## Tasks

- [x] T1 — pure module `static/pins.js` + `tests/js/pins.test.js` (S3 model rollback, hold machine, helpers). Route: inline. RED: missing module; GREEN: JS suite below.
- [x] T2 — sheet/menu/marks DOM, `index.html`, `cockpit.js` wiring, i18n es/en, `sw.js`, `pwa_static.py`, digests, `tests/browser/test_pins_ui.py` (S1, S2, S3, S4). Route: inline. GREEN: browser suite below.
- [x] T3 — focused verification evidence and handoff; independent verifier pending.

Route declaration: all tasks inline — one understood change of ~one behaviour (UI over existing routes), no parallel independent units, parent context far below the backstop.

## Log

- **L1 (2026-12-19):** operator approved `parity-132` and the 28 defaults (Q1–Q28) — the defaults in the briefs ARE the approved plan.
- **L2 (2026-12-21, dossier):** "Work only in your worktree and exact brief surfaces. Follow ODD and RED-GREEN; record signed completion and per-S evidence in your own odd/tasks file, not ROADMAP. Your branch commits are authorized; no merge, push, service restart or main checkout uv. Respect C1-C9; server.py is occupied by 09b: do not edit it, report the asset registration seam and await lane release."
- **L3 (2026-12-21):** Lead explicitly released `server.py` solely for adding `/pins.js` to `_VERSIONED_REFS`. Existing generic stamping test failed on the bare reference before the one-line fix; after it, focused server tests: 2 passed.
- **L4 — S1:** `test_hold_on_a_glance_turn_pins_it_and_marks_it`, `test_hold_on_a_history_turn_sends_its_time_and_marks_the_row`, `test_the_sheet_lists_newest_first_with_a_three_line_excerpt_and_age`; geometry tests at 390×844 and 1280×800 assert ≥44 px targets. Hold is exercised with Playwright mouse press, not a physical touch device.
- **L5 — S2:** `test_show_in_chat_reveals_an_old_turn_scrolls_and_flashes_the_mark` and `test_show_in_chat_walks_the_older_pages_to_find_a_pinned_turn` assert rendered rows, scrolling, pin mark and paging.
- **L6 — S3:** `test_unpin_is_optimistic_and_a_refusal_rolls_it_back_with_a_notice` holds the DELETE response and checks removal before refusal and restoration afterward; `test_a_refusal_restores_the_mark_on_the_turn_too` checks the mark and notice.
- **L7 — S4:** `test_boot_is_silent_and_everything_starts_closed` asserts no pins API requests; browser fixture fails on undeclared traffic. `test_pin_text_is_data_never_markup` checks literal text, and `test_marks_leave_the_reader_surface_alone` checks reader DOM preservation.
- **L8 — Verification:** `node --test tests/js/`: 1362 passed. Isolated `.venv/bin/python -m pytest tests/test_server.py -q -k 'test_index_stamps_every_local_ref_from_source or test_index_stamps_attachments_module_before_app'`: 2 passed. Isolated browser run `tests/browser/test_pins_ui.py tests/browser/test_karaoke_harness.py tests/browser/test_history_view.py tests/browser/test_agent_tabs.py tests/browser/test_glance_sentence_replay.py tests/browser/test_pwa_shell.py`: 165 passed. Isolated unit/API suite with the two live mux tests and browser/e2e excluded: 7257 passed, 2 skipped, 1 getpass warning.
- **L9 — Known verification gap:** An earlier extra run of `tests/browser/test_pn22_differential.py` failed both tests because its historical base `50c1efb` lacks `attachments.js`, which the current shared harness expects. It was not included in the passing 165-test run. Independent verification is pending; no claim of physical touch-device validation.
- **Signed completion:** 2026-12-21 — p132-pinsui; implementation and self-checks complete, independent verifier pending. No merge, push, or service restart.
- **L10 — S3 verifier correction:** Independent verifier reported that an older GET could overwrite a completed or pending mutation. Five focused JS tests were RED before the fix: completed delete, pending delete with refusal/rollback, completed add, GET begun during pending delete, and rejection of an old pane's response body. The model now discards GET snapshots overlapping mutations and guards rejected JSON by pane epoch; stale-load cleanup permits a subsequent fresh read. All five tests GREEN.
- **L11 — Correction verification:** `node --test tests/js/`: 1367 passed. Isolated Playwright command over `test_pins_ui.py`, `test_karaoke_harness.py`, `test_history_view.py`, `test_agent_tabs.py`, `test_glance_sentence_replay.py`, `test_pwa_shell.py`: 165 passed. `pins.js` digest re-pinned. Optional additional geometry assertion not added; existing 390×844 and wide target tests remain. Independent targeted recheck pending; previous PN22 differential and physical-touch gaps remain as recorded in L9.
- **Correction signed:** 2026-12-21 — p132-pinsui; scoped S3 race correction ready for independent recheck. No server.py edit, merge, push, or service restart in this correction.
