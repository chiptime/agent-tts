# PN-06 — The product's own confirmation card replaces the three native `window.confirm`

Branch `feat/pn-06-confirm-card` (base main @ 2f6bf01) · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-06-confirm-card` · Test runner: `node --test tests/js/`, `python -m pytest` (browser and unit/API in separate processes, isolation per `_COMMON.md`).

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-06.md)

- **S1 — One own confirmation card, fail-closed.** A destructive send in each of the three places (composer, free-text dialog answer, new-task launch) no longer calls `window.confirm`. It shows the product's own card, in the page language, naming the matched rule and the text about to be sent, with two explicit actions: confirm and cancel. Nothing is sent unless the operator taps confirm. Cancel, dismissing the card, navigating away, a pane or dialog change underneath, and any error leave the guard closed: nothing is sent, and the status line says that nothing was sent. The card needs its explicit tap: no auto-confirm, no confirm on Enter, and a double tap sends once. No file under `static/` calls `window.confirm` any more (pin it with a source test).
- **S2 — It speaks the approval vocabulary and fits a phone.** The card reuses the approval wording and i18n keys already in the PWA where they fit, and the arm-then-tap idiom the dock demonstrates (the destructive action is armed first; the confirm tap is the second, deliberate one). At 390×844 its controls are inside the viewport with a hit area of at least 44×44 CSS px (same rule as `tests/browser/test_pn05_touch_targets.py`), and the label and the text are never markup (`createElement` plus `textContent`).
- **S3 — A suppressed native dialog can no longer eat the action silently.** Prove it in a real browser with native dialogs suppressed (Playwright: auto-dismiss every `dialog` event): the destructive send still shows the own card, and the operator can still confirm or cancel. Before the fix the same probe shows nothing happening and nothing said.
- **S4 — A destructive gate says why, additively.** `approval_payload` gains an optional `destructive_reason`: present only when the gate is destructive, derived from the SAME server-side classification the guard already uses (no second classifier). For a non-destructive gate the payload is unchanged. The PWA's approval card highlights a gate that carries the reason and shows it. Existing consumers of the payload keep working unchanged.
- **S5 — The proof moves with the change.** Browser tests at 390×844 for each of the three places (the card appears, no native dialog is requested, cancel sends nothing, confirm sends exactly once, a double tap sends once) and for the highlighted approval card; unit tests for the payload field and for the unchanged payload; every existing test that drove the native dialog moves to the new contract, each one named in your report with what it now pins; every served file that changed is re-pinned in `EXPECTED_DIGESTS`; the new i18n keys exist in Spanish and English; the whole JS suite, the browser harnesses named above and the unit/API suite are green.
- **S6 — Nothing else moves.** The destructive corpora and their parity tests (`tests/test_destructive_parity.py`, `tests/js/destructive.test.js`) keep passing unchanged; the server never censors a confirmed send; `sw.js` is untouched; the voice half of the gate is not added.

## Tasks

| ID | Specs | Route | Status | Commit |
|----|-------|-------|--------|--------|
| T1 | S1, S2, S3 | inline | done | 513cb93 |
| T2 | S4 | inline | done | bc49378 |
| T3 | S5, S6 | inline | done | 513cb93 + bc49378 |

## Verification (observed results)

- RED on base: browser harness `10 failed / 1 passed` (composer failure: `locator("#confirm-card")` never visible — the native dialog auto-dismiss ate the action); payload tests `3 failed (KeyError destructive_reason) / 4 passed` (unchanged-payload pins pass on base as intended); JS flow suite failed on the missing module.
- `node --test tests/js/`: **992 tests, 992 pass, 0 fail** (3.1s).
- Browser (own process, 390×844): `pytest tests/browser/test_pn06_approval_reason.py tests/browser/test_pn06_confirm_card.py tests/browser/test_pane_reply_destructive.py tests/browser/test_operator_dock.py tests/browser/test_pn05_touch_targets.py tests/browser/test_karaoke_harness.py -q -p no:cacheprovider` → **41 passed** (34.6s), digests verified over the final bytes.
- Unit/API once at the end: `pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q -p no:cacheprovider` → **5872 passed, 2 skipped, 1 warning** (201.3s).
- Focused S6: `test_destructive_parity.py` + payload tests → 92 passed; `node --test destructive/dock/approval` → 95 pass, 0 fail. Corpora unchanged, no voice flow, `sw.js` untouched.
- Verifier: **pending** — the lead dispatches the independent verifier.

## Measured layout (390×844, boundingClientRect)

Card: top 335.75, bottom 508.25, left 28, right 362 (334×172.5, centered). Confirm `cf-send`: 149×48 @ top 446.25. Cancel `cf-cancel`: 149×48, same row. Both ≥ 44×44 and inside the viewport.

## Log

- L1 (2026-12-13, verbatim fleet kickoff): "[herdr-fleet parity-next -> pn-confirmcard] You own this task in your feature tab end to end: investigate, decide in-scope details, and implement inside its scope unless the brief states read-only or plan-approval-first. ... The operator approved the roadmap; start now."
- L2: Design decisions in scope: (a) the card opens already ARMED (the send tap was the arm; the confirm tap is the deliberate second one — dock idiom, `confirm.js` documents it); (b) dismissal = backdrop tap or Escape; Enter never confirms (no keydown confirm path at all); (c) the "status line says nothing was sent" rides each site's existing surface: composer/new-task → toast, dialog → `setDialogStatus`; (d) `destructive_reason` classifies the same string the payload exposes (`text` for send-shaped gates, `task` for create/resume-shaped) via `destructive_text_reason`; the stop/switch marker texts never classify destructive.
- L3: Surface conflict found and resolved in-scope: the sw-cache pin (`tests/js/sw-cache.test.js`, "every local script and link in the shipped index is precached") rejects an index.html `<script src="/confirm.js">` because sw.js's `SHELL_ASSETS` cannot gain an entry (S6: "sw.js is untouched"). Resolution: app.js boot-injects `/confirm.js` (same-origin, CSP `script-src 'self'` allows it); until the module lands — and if it never does — every guarded send FAILS CLOSED with the nothing-sent line. Suggested follow-up for the lead at integration (one line, outside this milestone's surfaces): add `/confirm.js` to sw.js `SHELL_ASSETS` for offline-shell completeness.
- L4: An existing pin moved with the change: `tests/js/new-session.test.js` ("the destructive guard reuses the composer's confirm copy") now pins the card contract (`id: "newtask:"`, `match: guard.match`, `text: taskText`, and NO `t("reply.destructive_confirm")` left in app.js). `tests/browser/test_pane_reply_destructive.py` moved: cancel tap sends nothing (draft kept, "Nada enviado"), confirm tap sends the exact payload once, ordinary reply unchanged (no card, no dialog). `tests/js/approval.test.js` cardModel pins updated additively (the two new fields; deepEqual includes them).
- L5: Commits: 513cb93 (slice 1: card module, wiring, moved tests, digests), bc49378 (slice 2: payload field + highlight). Diff vs main: 16 files, +1307/−32. Scratch path: `/tmp/pn06` (env script + fake HOME with `~/.cache` symlink) — lead removes it.
