# AU-03 — Diálogos y teclado por harness (ficha 04) — audit report

Worker `au-dialogs` · 2026-12-11 · READ-ONLY audit (contract C1). Base: `main` at the audit start; live service predates PC-07 (`_COMMON.md`: started 10:03, restart pending).
Verification runs (contract C1 budget, 2 of 3 used):
- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_harness_dialogs.py -q -p no:cacheprovider`: **243 passed in 0.57s**
- `node --test tests/js/dialogs.test.js`: **53 pass, 0 fail**

## A. Status

| # | Item (ficha + short label) | State | Evidence |
|---|---|---|---|
| 1 | Ficha04 · recognition + answer (multi, free-text, wizard) | DONE | `src/herdr_brain/dialogs/registry.py:83-101` (fail-closed `recognize`), `adapters/claude.py:239-773`; observed 243 py + 53 js green today |
| 2 | Ficha04 · voice answer + refusals (`not-explained`/`changed`) | DONE | `tools.py:2298` (`explain_dialog`), `tools.py:2489` (`answer_dialog`); `tests/test_voice_dialog.py` holds 83 tests (not executed — suite presence + code read; browser voice suite `tests/browser/test_voice_dialog_browser.py`, 3 tests) |
| 3 | Ficha04 · W2-T10 generic footer-menu family, never-digit | DONE | `adapters/claude.py:678-773` (`_generic_menu`, ordered bails), `dialogs/menu_hints.py`; `provenance.md:50-69` names the real capture each menu fixture derives from |
| 4 | Ficha04 · real captures replacing Claude synthetics; Pi/Hermes/Cursor limits | PARTIAL | `claude-multi-v21328` + `claude-single-v21328` are LIVE captures (`provenance.md:28-29`); still synthetic and never re-pinned: `claude-select/-freetext/-permission/-trust/-wizard×3/-multi` (`tests/test_harness_dialogs.py:36-43`); `docs/paridad/ROADMAP.md:294` keeps "re-pin en vivo" pending. Pi/Hermes/Cursor limits documented: Pi multi→unread (`test_harness_dialogs.py:131`), Hermes 4 real-derived panels (`provenance.md:22-25`), Cursor 2 real captures always unread (`provenance.md:26-27`, `adapters/cursor.py:85-90`) |
| 5 | Ficha04 · full browser verification (claim 469/469, 2026-12-10) | UNVERIFIED | Contract C1 forbids browser suites in this audit; claim stands in the ficha (`04-dialogos…md:11`). Code-level checks done instead: `tests/browser/test_dialog_buttons.py` (11 tests: buttons, race 409, unread card, digit keypad, multiselect POST-06B flows) |
| 6 | Ficha04 · Claude permissions held by hook (F7e S3) | DONE | `hook_permissions.py` (broker/socket/hook client; deny on ANY error `:431-445,610-612,631-637`); routes `server.py:4535,4540`; write rule `access.py:233`; masked summary before truncation `hook_permissions.py:107-130` |
| 7 | F7b T1 · Claude multiselect | DONE | Real v2.1.328 grammar `adapters/claude.py:389-488`; state-normalized fingerprint `:911-929`; POST-06B same-fingerprint box sync `static/dialogs.js:91-146`, `static/app.js:4217-4234` |
| 8 | F7b T2 · free-text answer | DONE | Server choreography with re-read before every step and before Enter: `tools.py:1637-1764`; client editor `dialogs.js:160-198`; destructive second-tap guard `dialogs.js:187-198` |
| 9 | F7b T3 · wizard with review | DONE | JS stepper state machine `dialogs.js:255-592` (drift abort, back reasons, review/confirm/edit); paint `app.js:4257+`; fixtures synthetic only (`claude-wizard*.txt`) |
| 10 | F7b T4 · OpenCode multiselect real captures | DONE | `opencode-multi.txt` + `opencode-multi-confirm.txt` in CORPUS (`test_harness_dialogs.py:72-80`); pill detector bridged `dialogs/opencode_pill.py:16-21` → legacy `dialog_opencode.py` (real fixture capture) still alive, not dead code |
| 11 | F7b T5 · voice multi + free-text, destructive fail-closed | DONE | Claim in `docs/paridad/ROADMAP.md:291`; `tests/test_voice_dialog.py` (83 tests) present; not executed in this audit |
| 12 | F7e T1 · Stop/Steer by harness | NOT_DONE | `docs/paridad/ROADMAP.md:314` — box unchecked, no adapter surface for stop/steer recipes found in `dialogs/` |
| 13 | F7e T2 · Hermes and Cursor adapters | DONE | `adapters/hermes.py:92-126` (box grammar), `adapters/cursor.py:82-127` (verbatim 6-row shell / question box → `unread`, never tappable); 239-test verifier pass recorded `ROADMAP.md:317` |
| 14 | PC-07 · real single-select v2.1.341 | DONE | `adapters/claude.py:490-585` (`_select_v2`, `Ask · ` header frame, header text not carried); fixtures real + 2 derived (`provenance.md:29`); observed 243 green today; answer contract unchanged (`test_harness_dialogs.py:608-621`) |
| 15 | Ficha criterion 2 · dedicated conformance suite | DONE (equivalent) | No `tests/test_harness_conformance.py`; the fail-closed negatives live in-module: foreign-shape declines (`test_harness_dialogs.py:667-678` header decline, `:419` no-box decline, `:1088` broken numbering → unread, `:140` cursor negative). Same guarantee, different file |
| 16 | Ficha criterion 8 · `/pane/keys` 422 outside allowlist | DONE | `server.py:738-747` (model validator, explicit allowed-list in the 422); allowlist now `herdr.py:56-60` — digits 0-9 AND `ctrl+u`/`ctrl+k` (extends the ficha's digit-only plan, documented `:45-55`) |
| 17 | Ficha criterion 9 · focused-field disables buttons | DONE (equivalent) | No literal `feedback.focused` field; the implemented mechanism: notes-focused states → explicit unread card (`adapters/codex.py:55-58`, `muse` notes `UNREAD_CORPUS test_harness_dialogs.py:132`), free-text rows → editor instead of post (`dialogs.js:160-177`) |
| 18 | Ficha open Q3 · `/pane/dialog/answer` vs `/pane/keys` coexistence | DONE | Both live: guarded buttons `server.py:4285-4436` (entry guard + strict fingerprint `tools.py:1387-1412`; 409/422/502 mapped `server.py:4409-4436`), manual keypad `/pane/keys` `server.py:4227-4283` |
| 19 | F7b pending · live re-pin of synthetic Claude fixtures | NOT_DONE | `docs/paridad/ROADMAP.md:294` |
| 20 | F7b pending · dedicated wizard browser harness | NOT_DONE | `docs/paridad/ROADMAP.md:294` ("opcional"); `tests/browser/test_dialog_buttons.py` covers buttons/multi only, no wizard test (grep) |

Totals: DONE 15 · PARTIAL 1 · NOT_DONE 3 · EXTERNAL 0 · OBSOLETE 0 · UNVERIFIED 1

## B. Done but weak

1. **Buttons that can never work: options ≥ 10 claim multi-digit recipes the key dialect refuses** — The v2/legacy select grammar puts the printed number verbatim into `keys` (`adapters/claude.py:315`), and the corpus test pins recipes `("10","enter")…("11","enter")` (`test_harness_dialogs.py:754-775`). But the dialect is single digits only (`herdr.py:73` `DIALOG_KEYS`, comment `:70-72` "the tenth option stays out of reach"), so the answer path refuses with `invalid_target` (`tools.py:1394-1397`) → 422 "Esa opción no está en este diálogo" (`server.py:4411-4414`) — the option IS on the dialog; the message lies, and nothing falls back to the walk. Real AskUserQuestion rarely exceeds 4 options, so impact is rare-but-guaranteed-when-hit. Fix: claim `keys=()` for multi-digit numbers (honest no-recipe) and let the PWA say so. Size S.
2. **Six Claude fixtures remain synthetic, never contrasted against the installed Claude Code** — `claude-select/-freetext/-permission/-trust/-wizard×3/-multi` (`test_harness_dialogs.py:36-43`) pin grammars authored by hand; a Claude Code update that reshapes these screens would still be claimed (the footer phrases are the only live anchor). The ficha's own box and `docs/paridad/ROADMAP.md:294` keep the re-pin pending; only multi-v21328 and single-v21328 were ever contrasted with live captures. Fix: one capture session re-pinning each shape (or documenting the drift). Size M.
3. **The wizard stepper has no browser test** — ~340 lines of state machine (`dialogs.js:255-592`) plus paint code drive a multi-POST choreography with abort/review/back states; only the JS unit suite covers it, and `tests/browser/test_dialog_buttons.py` has no wizard case. Phone-specific rendering (review sheet, abort card, disabled Back with reasons) is unverified in Chromium, against AGENTS.md's own "verify CSS/layout in a real browser" rule. Fix: one browser harness covering review→confirm, drift abort, back-sent reason. Size M.
4. **Generic menu reads the footer from the LAST non-blank row** — `adapters/claude.py:704-706`: any junk (statusline, spinner) printed below the true hint footer becomes the "footer" that names the buttons. The PC-07 verifier recorded this as a pre-existing advisory on both trees (`odd/tasks/pc-07-single-select.md:147-149`). Family grammars tail-anchor properly; the last-resort menu does not. Fix: require the hint group to sit at the screen tail (numbered.py-style anchoring). Size S.
5. **Walk-class identity ignores option descriptions** — `dialog.py:117-132` compares title/nav/labels/keys but not `description`; a walk through a dialog whose descriptions changed mid-choreography (live values, elapsed counters) passes identity and commits on the stale reading. Deliberate highlight tolerance, but descriptions are decision input the operator saw. Fix: include descriptions in identity (they are stable text, unlike the pointer). Size S.
6. **Stale security comment: "closed allowlist of 7 values"** — `server.py:4262-4263` still says 7; the allowlist has 19 values since digits and `ctrl+u`/`ctrl+k` joined (`herdr.py:56-60`). Harmless drift in exactly the comment a future auditor will trust. Fix: one-line comment update. Size S.
7. **One generic unread card for every harness** — `dialogs.js:61-70` renders the same Spanish line regardless of why the dialog is unread (Pi multi-select vs Cursor shell vs Muse notes). The server already knows the reason (`detail`, e.g. `adapters/grok.py:62` "a parked card swallows bare digits") but the payload's detail never reaches the card. Fix: surface `detail` as a secondary line. Size S.
8. **`cursor-approval.txt` sits unpinned next to real captures** — `provenance.md` documents table rows only; the synthetic negative fixture (`test_harness_dialogs.py:140`) is covered solely by the folder-header sentence (`provenance.md:3-5`), easy to mistake for a real capture. Fix: one provenance line marking it synthetic-negative. Size S.

## C. Gaps vs Collie not built

**(1) Not implemented**
- `preview-select` dialog family (double-signature core/region + 3-state note) — grep over `src/` + JS: zero hits; the ficha box itself lists it as design-only (`04-dialogos…md:9`).
- Codex/Muse `/resume` session selectors — zero hits in `adapters/`; Codex claims only trust/approval/wizard (`adapters/codex.py:47-77`).
- `unread` output card with declared `cancelKey` — zero hits; the PWA unread card is text + keypad pointer only (`dialogs.js:61-70`, `app.js:4240-4250`).
- ←/→ scale buttons (agy Effort gauge, Claude effort slider) — the fact is carried model-only with explicitly no buttons (`adapters/claude.py:749-772` "carried model-only in this unit (Q2, no buttons)"; POST-09 note `dialogs.js:797-800` "the ←/→ Effort gauge stays out of scope").
- F7e T1 Stop/Steer by harness — unchecked (`docs/paridad/ROADMAP.md:314`).
- Letters in `/pane/keys` — by design absent; letters travel only through the guarded recipe surface after entry guard + strict signature (`herdr.py:75-91`, `tools.py:1399-1403`).

**(2) Implemented but unvalidated externally**
- PC-07 single-select v2 is on `main` but the live service predates it (started 10:03 before `dialogs/adapters/claude.py` landed; `_COMMON.md:18`) — needs a restart, then one live answer on the phone.
- Browser suite claim 469/469 (2026-12-10) not re-observed in this audit (contract forbids).
- POST-09 agy 1.5.20 fixtures are faithful RECONSTRUCTIONS on the 1.5.18 layout, not raw bytes (`provenance.md:31`) — the 1.5.20 shapes below the family rows were never byte-pinned.
- Live voice answer of a v2.1.328 dialog (multi/free-text) on a real phone — suite-tested only.
- Wizard full run end-to-end on a phone (F7d-style "E2E del operador pendiente" pattern).

**(3) Deferred by operator/lead decision**
- Dialog `title` field dropped from the payload — lead decision PC-07 L4 (parity with multi-v21328 header; `odd/tasks/pc-07-single-select.md:98-101`).
- Model pickers answered never-digit (ADR 0009) — `provenance.md:46-48`.

### Coverage matrix (harness × dialog kind; R = real capture, S = synthetic fixture, D = real-derived from reference corpus, U = claimed-as-unread, — = not claimed)

| Harness | select | multiselect | free-text | wizard | confirm/trust | permission | model picker | generic menu | Unread states |
|---|---|---|---|---|---|---|---|---|---|
| claude | R (single-v21328) + S legacy | R (multi-v21328) + S word-form | S fixture + R literal in single-v21328 | S ×3 | S trust; D switch-model | S permission | D (picker/switch) | D (7 menu fixtures + negative) | — |
| opencode | S question (+R pill) | R multi | R/S | — | — | R pill fixture + API v2 | R live (models/search/variant) | — | — |
| opencode2 | S question | S multi | S | — | — | — | R live (same fixtures) | — | — |
| codex | S ask | — | U notes-focused | S ask (step header) | S trust | S approval | — | — | U notes |
| grok | S ask | — | — | — | — | S permission | D picker | — | U parked |
| pi / omp | S ask | U ask-multi | — | — | — | — | D omp-switch | — | U multi |
| antigravity/agy | S select | — | — | — | — | — | R live 1.5.18 ×2 + 3 reconstructions | — | — |
| muse | S select | S multi | — | — | S trust | S approval | — | — | U notes-open |
| kiro | — | — | — | — | S trust | S approval | — | — | — |
| hermes | — | — | — | — | — | D approval ×4 (ref corpus) | — | — | — |
| cursor | — | — | — | — | — | R ×2, always U | — | — | U both |

R fixtures total: claude ×2 (multi/single v21328) + 7 menu + 3 model-picker-family + opencode ×4 + agy ×2 + hermes ×4 + cursor ×2; everything else synthetic. Pi, Hermes, Cursor limits are DOCUMENTED (unread/always-unread), matching the ficha box.

## D. UI/UX notes

- Strong: race feedback is explicit and honest — 409 maps to "El diálogo cambió antes de responder; nada se envió…" (`dialogs.js:213-219`), a drifted wizard paints an abort card + status and never retries (`app.js:4207-4216`, `dialogs.js:634-643`); the outcome line clears when a NEW fingerprint arrives so an old "Respondido: X" never labels a different dialog (`app.js:4130-4134`).
- Strong: multiselect never posts on a box tap — submit-row lookalike rendered disabled (`app.js:4152-4158`), one explicit submit button (`:4194-4203`), agent repaints re-sync untouched boxes while keeping local edits (`:4217-4234`).
- Misleading copy in the dead-button case: a ≥10 option tap yields 422 "Esa opción ya no está en el diálogo" (`server.py:4411-4414`, client line `dialogs.js:220-222`) — the option is right there on screen (ties to B1).
- No touch-target evidence: `tests/browser/test_dialog_buttons.py` asserts no rendered geometry; nothing proves option buttons keep ≥44 px height with long labels + descriptions at 390 px (AGENTS.md itself requires measured `boundingClientRect` for layout fixes).
- Unread card gives the keypad escape but no harness-specific hint (B7); on a phone the generic text is the only guidance for e.g. Cursor's untappable shell.

## E. Proposed next-roadmap units

1. **AU-03a · Deliverable recipes only** — stop claiming multi-digit `keys`; multi-digit options get `keys=()` (walk/honest no-recipe), PWA may grey them. Files: `dialogs/adapters/claude.py`, `tools.py` tests, `dialogs.js` optional. Size S. Risk: none (button surface only). Acceptance: tapping option 10 of the 11-option fixture never 422s — either a walk answer or an explicit untappable state.
2. **AU-03b · Live re-pin of synthetic Claude fixtures** — capture the installed Claude Code drawing select/permission/trust/wizard/freetext/word-form-multi, contrast payloads, update grammar + provenance rows where drifted. Files: `tests/fixtures/dialogs/*`, `provenance.md`, `adapters/claude.py`. Size M. Risk: none (fixtures/tests). Acceptance: each shape either reproduces its payload byte-equivalently or gains a pinned real fixture + grammar update.
3. **AU-03c · Wizard browser harness** — Playwright at 390×844: review→confirm, drift abort card, Back reasons, disabled submit row. Files: `tests/browser/test_wizard_stepper.py` (+ `static/` fixes if found). Size M. Risk: none. Acceptance: new browser tests green; any layout fix accompanied by a measured `boundingClientRect` assertion.
4. **AU-03d · Tail-anchor the generic menu footer** — refuse a hint footer with printable junk below it. Files: `adapters/claude.py` `_generic_menu`, negative test. Size S. Risk: none. Acceptance: the PC-07 advisory repro (junk under footer) declines to None.
5. **F7e T1 · Stop/Steer per harness** — the only unchecked F7 box: verified stop/steer key recipes per harness behind the guarded send path. Files: `dialogs/` or a sibling recipes module + server route + tests. Size M-L. Risk: writes-to-terminal (risk item 2; independent verifier at close). Acceptance: per-harness stop recipe sends verified keys in isolated panes and refuses fail-closed otherwise.
