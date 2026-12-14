# PN-07 — Reading: typed tool-call cards V1 (D13) + Terminal scrollback loader

Objective: close audit gaps 8 (raw history, no typed cards) and 9 (Terminal without
scrollback) per `odd/roadmaps/parity-next/briefs/PN-07.md` and `_COMMON.md`.
Branch `feat/pn-07-reading-cards` · worktree `~/Code/personal/agent-tts-worktrees/pn-07-reading-cards`
· base `main` @ `859981d` (+ ff to `fba2d52` for the brief itself). Test runner:
`python -m pytest` (browser, isolated) + `node --test tests/js/`.

## Specs (verbatim from briefs/PN-07.md)

- **S1 — Old history turns render tool calls as read-only typed cards (V1).** A tool call that appears in an old history turn renders as the same typed card the glance renders for the recent window, read-only: no card interaction sends anything. The raw `textContent` path remains the fallback for anything the typed-card route does not recognize.
- **S2 — Cards reuse the glance's sanitized server route.** The cards are built through the same server-sanitized rendering path the glance uses (`app.js:1507-1529` route): no new client-side HTML assembly from raw transcript text, and the sanitization boundary does not move.
- **S3 — The Terminal tab reaches the scrollback.** The Terminal tab gains an on-demand loader that pulls `/screen`'s scrollback (~120 lines) into the view without losing the live mirror; the loader is user-invoked (no boot-time fetch), shows what scrolled past, and its state survives tab switches within the session.
- **S4 — Contracts stay additive.** No installed PWA breaks (C5): history and `/screen` consumers tolerate an older server, and an older PWA tolerates the new payloads. `server.py` stays untouched — if you find a seam you cannot cross without it, STOP and report `question` to the lead with the exact path and reason.
- **S5 — Strings, sizes and digests.** Every new user-facing string exists in `es` and `en`; every new touch target is ≥44 px; every served static file you edit gets its SHA-256 re-pinned in `tests/browser/test_karaoke_harness.py`; any new on-demand fetch follows the conftest fail-closed traffic rule.
- **S6 — Nothing else moves.** The glance, existing history pagination and search, the composer (PN-05), the wizard, and every file outside the surfaces stay untouched; no flagged-to-benign regressions in existing browser harnesses.

V2 (diffs inside tool-call cards) and the PN-21 history cursor are OUT of scope.

## Tasks

- T1 (S1,S2) DONE — RED: `tests/js/history-cards.test.js` (5 tests, observed failing: `historyRuns is not a function`); GREEN: `historyRuns` in `history.js`; `node --test tests/js/` → 1005 pass / 0 fail. Route inline.
- T2 (S1,S2) DONE — RED: browser card tests observed failing (`hturn assistant` without `has-rendered`); GREEN: `test_a_matching_history_turn_mounts_the_glance_card_read_only`, `test_a_same_role_run_mounts_one_card_at_its_head_and_covers_members`, `test_search_over_a_carded_run_reveals_marks_then_restores_the_card`, `test_an_older_server_without_a_rendered_snapshot_keeps_raw_history` in `tests/browser/test_history_view.py`; file run → 14 pass. Route inline.
- T3 (S1,S2) DONE — `history.js` `historyRuns`; `app.js` `hardenHistoryCard`/`paintHistoryCard`/`reconcileHistoryCards` + hooks (`revealHistoryThrough`, `requestReaderSnapshot`, `paintHistoryMatches` on `.ht-text` with carded reveal/restore); `index.html` CSS (`.hturn.has-rendered/.run-covered > .ht-text` direct-child + `.revealed`, `:is(#glance-turns, #conversation, #history-turns)` scope ×34). Route inline.
- T4 (S3) DONE — RED: `terminal-scrollback.test.js` (2 tests, observed failing: `screenUrl is not a function`) + browser scrollback tests observed failing (`#terminal-scrollback` not found); GREEN: `screenUrl` in `history.js`; `tests/browser/test_mirror_view.py` → 8 pass (4 new: user-invoked+mirror intact, tab-switch survival, empty/fail soft states, pane-change drop) + 390×844 layout measurement (button ≥44 px, backlog above mirror, mirror on-screen). Route inline.
- T5 (S3) DONE — `index.html` button row OUTSIDE `#mirror-wrap` (a blank alt-screen mirror must not hide the loader) + `#screen-backlog` container; `app.js` `loadScreenBacklog`/`syncScreenBacklog` (seq-guard, pane-move discard, soft fail, dropped on pane change via `renderHerd` hook); i18n es/en `terminal.scrollback*` ×5. Route inline.
- T6 (S5) DONE — digests re-pinned in `tests/browser/test_karaoke_harness.py` for `/`, `/app.js`, `/history.js`, `/i18n/es.js`, `/i18n/en.js` (+ PN-07 comment); `test_karaoke_harness.py` run → 12 pass (digest assert inside `test_real_app_with_isolated_media`); 44 px floor measured at 390×844 (`.term-tool-btn` reuse + explicit measurement test); i18n parity held (`i18n.test.js` green). Route inline.
- T7 (S4,S6) DONE — verification battery below; README `/screen` entry + reading section extended (es/en UI strings exist; README language = file language, English). Route inline.

Commit plan (window rule: NO commits before 19:00 CET Mon; work left committed-ready):
U1 = T1-T3 (cards), U2 = T4-T6 (scrollback + digests), U3 = T7 docs + this doc.

## Verification (foreground, observed)

Isolation: `SCRATCH=/dev/shm/pn07/s8NP90` (`mktemp -d /dev/shm/pn07/XXXXXX`, short path per the hook-socket rule); `HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_CONFIG_HOME/XDG_STATE_HOME` exported to it; real `~/.cache` symlinked in + `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright` (Playwright visibility rule). Browser files run in separate processes from unit/API.

1. `node --test tests/js/` → **1005 passed, 0 failed** (5 new history-cards + 2 new terminal-scrollback included; `call-reader-wiring` scope pin updated).
2. `uv run --extra dev python -m pytest tests/browser/test_history_view.py -q` → **14 passed** (4 new card tests + all pre-existing).
3. `uv run --extra dev python -m pytest tests/browser/test_mirror_view.py -q` → **8 passed** (5 new scrollback/layout tests + all pre-existing).
4. `uv run --extra dev python -m pytest tests/browser/test_karaoke_harness.py -q` → **12 passed** (digest re-pins verified; glance/karaoke regressions none).
5. `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q` → **6020 passed, 2 skipped, 0 failed** in 194.46 s (baseline parity: 2026-12-10 measured 5365 + newer merges).

RED evidence: pure-logic failures observed before implementation (`historyRuns is not a function`, `screenUrl is not a function`); browser failures observed (`has-rendered` absent; `#terminal-scrollback` locator timeout).

## Verdicts

- S1 **MET** — matching history turns (single or coalesced run) mount the glance's typed card read-only; anchors unwrapped; no wiring sends anything (click test: fetchCalls unchanged); raw fallback for everything unmatched (pinned by test).
- S2 **MET** — cards mount only via `reader.htmlFor` + `reader.mountTurn` (the glance's only-innerHTML path, neutralize+harden inside); no client-side HTML assembly from raw text; sanitization boundary untouched (`server.py`, `tools.py`, `history_view.py`, `reader.py` all byte-untouched).
- S3 **MET** — `↑ scrollback` fetches `/screen` only on click (boot silent, pinned), paints masked text as data above the intact live mirror, state survives tab switches (no refetch, pinned), dropped on pane change (pinned).
- S4 **MET** — zero contract changes: `/history` and `/screen` consumed as they exist today; older-server simulation (rendered 404) keeps raw history (pinned); `server.py` untouched; older PWA unaffected (additive client behavior).
- S5 **MET** — 5 new strings in es+en (parity test green); new touch target ≥44 px measured at 390×844; 5 served digests re-pinned and verified; the new `/screen` fetch is user-invoked and each browser test registers the route (fail-closed rule respected).
- S6 **MET** — glance/composer/wizard untouched; pagination+search behavior preserved (all pre-existing history/mirror/karaoke harness tests pass; close-bar-keeps-marks behavior explicitly preserved); unit/API + JS suites fully green.

Independent verifier: **pending** — the fleet dispatches a dedicated `-v` worker; not self-spawned per dossier.

## Log

- L1 (2026-12-14): Operator approval (verbatim, `_COMMON.md` L3): "The operator approved the roadmap and wave 1 on 2026-12-11: the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab." Dossier: "El operador aprobó el roadmap y su método por defecto: tu brief ES el plan aprobado — empieza ya, sin esperar aprobación de plan."
- L2 (2026-12-14): Worktree predated the brief commit; fast-forwarded `feat/pn-07-reading-cards` `859981d` → `fba2d52` (`--ff-only`, docs-only) to obtain `briefs/PN-07.md`.
- L3 (2026-12-14) Design D1 (S1/S2): `server.py`, `tools.py`, `history_view.py` are NOT on the allowed surface list, so history pages cannot gain server-rendered fields. V1 therefore reconciles client-side against the glance's held rendered snapshot (`Reader.htmlFor` — the same sanitized route the glance uses): the run of consecutive same-role history turns reconstructs the glance's coalesced content key (masked texts joined `"\n\n"`, exactly `tools.conversation`'s coalescing rule); exact match only, everything else stays raw text (S1 fallback). Zero new fetches; sanitization boundary untouched (mounting rides `reader.mountTurn`'s innerHTML contract).
- L4 (2026-12-14) Design D2 (S1 read-only): after mount, anchors are unwrapped to plain text (no navigation from a read-only card); no `prepareReaderControls`, no mermaid viewer, no handlers on the history root — no card interaction can send anything.
- L5 (2026-12-14) Design D3 (S6 search): `paintHistoryMatches` targets `.ht-text` explicitly (today's `lastChild` is the same node; a card sibling would break it). Carded rows reveal raw text only while they paint match marks and return to card state when marks clear; pagination/search behavior otherwise unchanged.
- L6 (2026-12-14) Correction (browser test, not code): the first restore-path assertion used the ✕ close button, but closing the bar PRESERVES marks today (pinned existing behavior, S6). The test now restores via clearing the query — the real paint path — and the existing close behavior stays untouched.
- L7 (2026-12-14) Layout evidence: 390×844 Playwright measurement test added (button ≥44×44 px; backlog bottom above mirror top; mirror top within viewport). The scrollback tools row deliberately lives OUTSIDE `#mirror-wrap`: a blank alt-screen mirror must not hide the loader — the exact agents whose past was unreachable.
- L8 (2026-12-14) Window rule: session runs inside the work window (Mon ~10:00–11:15 CET). NO commits made; work left committed-ready in the worktree for the lead to commit at window close. Scratch dir `/dev/shm/pn07/s8NP90` reported; to be removed after lead verification.
- L9 (2026-12-14) Correction 1 (verificador pn-reading-v, asesoría 1): the S1 click test was time-racy — the call drawer's PRE-EXISTING `/call-history/rendered` burst trigger (`scheduleCallReaderSnapshot`, `setTimeout(…, 60)`) fired inside the before/after fetch window without any click. Fix contained in `tests/browser/test_history_view.py`: the harness helper gained `freeze_clock`, and `clock.pause_at("2026-12-14T10:00:00")` HARD-freezes the page clock for that test. Measured: `clock.install()` alone does NOT freeze (time flows at real speed, probe t2−t1≈302 ms) — that was the first attempt's failure mode; `pause_at` freezes (probe t2==t1). S1 property unchanged (0 fetches by click; the timer can no longer land in the window at all). Evidence: `tests/browser/test_history_view.py` run 3 consecutive times → **3/3 green (14 passed each)**. No other file touched.
- L10 (2026-12-14) Commits (operator lifted the work window for this batch): U1 = `b050c73` feat(reading) cards (T1–T3, 440+/38−), U2 = `011fb5d` feat(terminal) scrollback + digests (T4–T6, 302+/6−), U3 = this commit, docs(reading) + ledger (T7, 83+). Shared files split via U1-intermediate state + byte-exact restore from an out-of-worktree backup. Worktree clean; no merge, no push (lead owns both).
