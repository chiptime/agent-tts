# P132-53 — `Ctrl+B` prefix shortcuts (minimal table + `data-hint` + Q1 rail migration)

Objective: add the Collie-parity `Ctrl+B` prefix shortcuts (`static/shortcuts.js`, `window.Shortcuts`) under the approved default Q1 (`Ctrl+B` is the prefix; the rail toggle moves to `Ctrl+B b` with a one-time teaching toast). Branch `feat/p132-53-shortcuts` (base `d67748b5`), delivery `single-pr`, runner: `node --test tests/js/` + `./.venv/bin/python -m pytest` (PN-23 sandbox) from `hosts/herdr/brain`.
Source: `odd/roadmaps/parity-132/briefs/P132-53.md` + `_COMMON.md`, research `A132-01` §C.3 / §D U3 / §E1 Q1. Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-53-shortcuts`.

## Specs

- **S1:** `prefix+g` abre paleta, `prefix+s` ajustes, `prefix+q` conv-sheet, `prefix+/` búsqueda en historia; el prefijo espera ~1 s y muestra hints en los controles con `data-hint`.
  - Scope: `Ctrl+B` / `Cmd+B` arms the prefix for ~1000 ms and paints a badge on every visible control carrying `data-hint`; `g` → Actions Palette, `s` → Settings, `q` → conv sheet, `/` → history/terminal find, `b` → rail toggle, `i` → focus composer, `z` → zen. Check: `tests/js/shortcuts.test.js` (pure machine) + `tests/browser/test_shortcuts.py` (real DOM).
- **S2:** con foco en `input`/`textarea`/`select`/`[contenteditable]` NINGÚN chord ni prefijo captura (escribir «b» dentro del composer inserta la letra).
  - Scope: the guard holds both when arming AND when the follow-up key arrives (arm on body, then focus the composer and type `b` → the letter is inserted, the rail is untouched). Check: node unit + browser on `#pane-reply-input`.
- **S3:** `ctrl+w`/`ctrl+t`/`ctrl+n`/`ctrl+l` no están asignados (test unit de la tabla).
  - Scope: no chord in the table — at any step — equals a `BROWSER_RESERVED` chord; a pure validator rejects a table that tries. Check: `tests/js/shortcuts.test.js`.
- **S4:** cada acción con key por defecto tiene un control visible portador (`data-hint`, test recorre tabla vs DOM).
  - Scope: every action with a non-empty `defaults` resolves its `controlSelector` in `index.html` to an element whose `data-hint` tokens include the action's key; `new_session` carries no default key (control only). Check: node unit iterating table vs `index.html`.
- **S5:** durante llamada activa, los atajos de sheets no roban el foco del drawer.
  - Scope: during an active voice call, while `#call-drawer` is open, or while focus is inside it, the prefix never arms and no chord fires: the drawer keeps its class and focus and is never opened/closed by a shortcut. Check: node unit (injected `isCallActive`) + browser (open drawer, focus inside).

Invariants (brief `C1`/`C8`): `/shortcuts.js` registered in `index.html` right after `/actions-palette.js` and before `/zoom.js` (the `/attachments.js` → `/app.js` adjacency pin stays intact), `sw.js` `SHELL_ASSETS` (zero creds), `tests/browser/pwa_static.py`, `server.py` `_VERSIONED_REFS` (+1 line); `EXPECTED_DIGESTS` re-pinned; exact `var(--panel-2` count in `index.html` stays 9; direct-child CSS, `#call-drawer`, karaoke, `call-engine.js`, `tts-engine.js`, `reader.js`, `#call-btn` untouched; 0 boot fetches; 0 new `innerHTML` sinks.

## Tasks

- T1 — S1..S5 — RED: `tests/js/shortcuts.test.js` + `tests/browser/test_shortcuts.py` + this document. Route: inline. Status: done — `a4dafeaf` (node RED: `Cannot find module shortcuts.js`; browser RED observed with the implementation stashed: `prefix-armed` never appears, `Ctrl+B g` opens nothing).
- T2 — S1, S3 — `static/shortcuts.js`: pure action table (`ACTIONS`, `BROWSER_RESERVED`, validator), text-field guard, prefix state machine (injectable clock), hint overlay factory. Route: inline. Status: done — `178f5cd1`.
- T3 — S1, S2, S5 — wiring in `app.js` (verified openers only), Q1 migration in `herd-sheet.js` (`toggleRail` exported, bare `Ctrl+B` listener removed), `data-hint` + CSS in `index.html`, i18n keys in `es.js`/`en.js`. Route: inline. Status: done — `178f5cd1`.
- T4 — registration: `index.html` script tag, `sw.js` `SHELL_ASSETS`, `pwa_static.py`, `server.py` `_VERSIONED_REFS`, `EXPECTED_DIGESTS` re-pin. Route: inline. Status: done — `178f5cd1`.
- T5 — verification. Route: inline. Status: done — evidence below. Independent verifier: pending (lead dispatches).

## Verification (2027-01-01, PN-23 sandbox, from `hosts/herdr/brain`)

- `node --test tests/js/` → 1908 passed, 0 failed (32 of them `shortcuts.test.js`; every pre-existing pin intact: actions-palette order, attachments adjacency, rail pure block, i18n key parity).
- `./.venv/bin/python -m pytest -q tests/test_server.py -k stamp` → 3 passed.
- Isolated Playwright, one process: `tests/browser/test_shortcuts.py tests/browser/test_actions_palette.py tests/browser/test_adaptive_layout.py tests/browser/test_karaoke_harness.py` → 54 passed, 0 failed in 56.6 s (digest test green: `/`, `/app.js`, `/herd-sheet.js`, both i18n and `/shortcuts.js` re-pinned; `blocked_requests` and `page_errors` empty in every shortcuts scenario).
- Full Unit/API suite once: `pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` → 7784 passed, 2 skipped, 0 failed in 330 s.
- Per spec: S1 green (node machine pins + browser arm/hints/timeout/each chord); S2 green (node + composer, `<select>`, `[contenteditable]`, and arm-then-type into the composer); S3 green (node: validator `[]` on the table, rejects `ctrl+w` and `ctrl+b t/n/l` via the sticky form); S4 green (node iterates the table vs `index.html`; browser iterates it vs the live DOM); S5 green (node with injected `isBlocked`; browser with the drawer open and focused: nothing fires, class and focus kept; no chord ever opens/closes the drawer). Q1 green (`prefix+b` toggles on wide viewports only; bare `Ctrl+B` times out without touching the rail and teaches once).
- Not run: the `tests/browser` directory as a whole (forbidden: hangs), `tests/e2e`, the live mux suites.
- Baseline advisory (not change-caused): at session start the host load average was ~2000 on 32 cores (other workers' Playwright suites) and every browser test, baseline included, timed out at `Page.goto`; the browser RED and GREEN were observed once it fell to ~12.

## Log

- L1 — Operator approved `parity-132` and all `Q1–Q28` defaults on 2026-12-19 (Q1: `Ctrl+B` becomes the prefix, rail toggle moves to `Ctrl+B b` with a one-time `localStorage` teaching toast). Source: `briefs/_COMMON.md`.
- L2 — Task dossier (herdr-fleet `parity-132 -> p132-shortc`): implement P132-53 on `feat/p132-53-shortcuts` via ODD RED→GREEN, commit the task doc + RED tests early, leave a clean worktree, report `done` with `verifier: pending`.
- L3 — 2027-01-01 exploration: the bare `Ctrl+B` rail handler lives in `herd-sheet.js:294-306` (text-field guard at L302); `tests/browser/test_adaptive_layout.py:206` presses bare `Control+b` — OUTSIDE Allowed Edit Surface. Reported `--kind note` to the lead (non-blocking) requesting authorization to update only that assertion. `tests/js/rail.test.js` only covers the `@rail-pure` block (no keydown pin).
- L4 — 2027-01-01 decisions (in scope): `conv_sheet` and `rail_toggle` share `#pane-picker` (the only visible control that expands a collapsed rail; `#conv-close` never expands) → `data-hint="q b"`, the overlay renders one badge per control with one keycap per key. `new_session` has NO default key (control-only entry, `#conv-new`). `find_history` dispatches through `CockpitUI.openHistoryTab()` (the verified opener that also reveals and focuses find). `settings` toggles exactly like its header button. S5 guard: no arm and no fire while `isCallActive()`, or `#call-drawer` carries `open`, or focus is inside it.
- L5 — 2027-01-01 test-found design defect (fixed before GREEN): the first machine treated a second `Ctrl+B` while armed (Ctrl still held) as a re-arm. Inconsistent with "Ctrl may stay held" for every other follow-up, and it would have made `Ctrl+B, Ctrl+B` silently miss the rail. Now the armed `Ctrl+B` is the `b` follow-up; the browser's auto-repeat of a held key is ignored so a long press never fires. Pinned in `shortcuts.test.js`.
- L6 — 2027-01-01 scope facts learned in the browser: `#pane-reply` is shared by every reading view (it sits above the tab panels), so `focus_composer` is a plain focus — no tab switch. `openHistoryTab()` loads `/history?pane_id&cursor&limit` on entry (pre-existing traffic, mocked in the harness). Escape keeps the app.js cascade: an open settings sheet closes before zen exits.
- L7 — 2027-01-01 lead AUTHORIZED (surface updated in `briefs/P132-53.md`): edit only lines 188-207 of `tests/browser/test_adaptive_layout.py` — bare `Control+b` → `Control+b` then `b`, docstring per Q1. Applied in `178f5cd1`; that module's top docstring (line 6) still names the historical bare chord and was left untouched (outside the authorized range).
