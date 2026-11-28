# POST-03 — Adaptive layout for tablet, PC and foldables

**Objective**: Two-column layout on wide viewports (≥768px): the conversation
sheet (`#conv-sheet`) becomes a persistent LEFT RAIL beside the cockpit; two-finger
tap gesture (vanilla Pointer Events) + accessible equivalents (picker, ✕, Ctrl+B)
collapse/expand it; the mobile flow (<768px) stays byte-identical. When the rail is
expanded, the POST-07 REV2 760px card centers in the READING COLUMN; collapsing
restores the exact legacy (viewport-centered) geometry.
**Branch**: `feat/post-03-adaptive-layout` (base `main` @ `fb8bd28`)
**Delivery strategy**: `ask-on-risk` (local work-unit commits; push/PR forbidden by brief)
**Test runner**: `node --test "tests/js/*.test.js"` + Playwright browser suite
(`PYTHONPATH=<wt>/hosts/herdr/brain/src <venv python> -m pytest tests/browser/...`),
always in SEPARATE processes, always from `hosts/herdr/brain/`.

## Specs

- **S1 (breakpoints, verbatim plan)**: "2 columnas >=768px (#conv-sheet como rail,
  0 fetches nuevos), gesto 2 dedos + Ctrl+B, <768px intacto". `--rail-w: 280px`
  (≥768px), `320px` (≥1280px). Foldable-open (~840×700) and tablet (768×1024) are
  covered by the same width-based media query; no fold API.
- **S2 (rail = #conv-sheet, C3)**: The rail reuses the existing sheet DOM and the
  always-running `/herd` poll (`renderHerd` keeps `#conv-list` fresh). ZERO new
  fetches at boot; rail expand via picker fires the SAME `openConvSheet()` fetches
  (`/herd`, `/session/roots`) as today. The `.open` class / inert / history /
  focus semantics of `openConvSheet`/`closeConvSheet` are preserved (pinned by
  `test_resume_sheet_safety.py` at 1280×720); in wide mode a sheet-level close
  (row tap) must NOT collapse the rail nor make it inert.
- **S3 (two-finger gesture)**: Vanilla Pointer Events only, no dependencies:
  two `pointerdown` (pointerType touch, non-interactive targets) within 300ms,
  both lifted with ≤10px movement from their down points → toggles the rail ONCE
  in wide mode; any violation (slow second finger, drag, interactive target,
  pointercancel) resets with no toggle.
- **S4 (accessible equivalents)**: `#pane-picker` click expands (existing
  `openConvSheet`), `#conv-close` ✕ collapses in wide mode (mobile keeps closing
  the sheet as today), `Ctrl+B` / `Cmd+B` toggles in wide mode (skips
  input/textarea/select/contenteditable targets); `#pane-picker[aria-expanded]`
  stays honest. No new i18n keys needed (the ✕ "Cerrar/Close" title stays
  accurate on all widths).
- **S5 (persistence)**: `localStorage["herdr-brain-rail"]` = `"open"` |
  `"collapsed"`, written by the wide-mode collapse/expand paths, read at boot and
  on crossing the breakpoint; anything else (or absent) = `"open"`. Mobile
  ignores the preference entirely.
- **S6 (D2 card centering, operator-approved)**: With the rail expanded at
  ≥768px, the composer+tabs card stays ≤762px wide but centers in the READING
  COLUMN (right of the rail) — the ONE deliberate POST-07 REV2 contract
  evolution: `test_cockpit_dock_layout.py::test_desktop_composer_and_tabs_center_in_the_reading_column`
  gets its center assertion updated (column center), everything else byte-identical
  (mobile test untouched). Collapsing the rail restores the exact legacy
  viewport-centered geometry (new pinned test).
- **S7 (geometry/no-overlap)**: At 768×1024, 840×700, 1280×800 and 1440×900 with
  the rail expanded: `rail.right ≤ cockpit.left`, the footer clears the rail
  (footer.left ≥ rail.right − 1), the rail stays under the sheet band
  (settings/calls/new/pending still overlay), the floating call drawer and
  `#approval-float` stay intact. `boundingClientRect` measured in real Chromium.
- **S8 (C2 digests)**: Re-pin `EXPECTED_DIGESTS` for `/` and `/app.js` after the
  final bytes. No i18n byte changes planned; any unplanned touch re-pins its file.
- **S9 (tests, C4)**: `tests/js/rail.test.js` (pure block extracted the
  `@…-pure-start/end` way: gesture state machine, interactive-target guard, pref
  reader) + `tests/browser/test_adaptive_layout.py` (the viewport matrix of the
  approved plan, geometry + gesture + shortcut + persistence + row-tap keeps the
  rail open) + regression: `test_cockpit_dock_layout.py`, `test_desktop_call.py`,
  `test_status_cards.py`, `test_karaoke_harness.py`, `test_resume_sheet_safety.py`,
  `test_crew_herd_pwa.py`, `test_pwa_shell.py`, `test_operator_dock.py`,
  `test_conv_sheet_spaces_layout.py`. JS and Playwright always in separate
  processes.

## Design decisions (operator-approved 2026-11-28, this tab)

- **D1**: two columns from ≥768px (not only ≥1280px): rail + cockpit on tablet
  portrait and foldable-open too.
- **D2**: card centers in the reading column when the rail is open (not the
  viewport); collapsed state restores legacy geometry exactly. Approved by the
  operator: "recentrar la tarjeta de 760px en la columna de lectura cuando el
  rail está abierto (restaurando geometría legacy exacta al colapsar; actualiza
  esa única aserción de POST-07 REV2)".
- **D3**: rail is always OPEN by default on wide viewports (the feature is the
  simultaneous two-column view; collapsed is a user preference, not the default).
- **D4 (in-scope deviation from the plan's file placement)**: the pure rail logic
  lives in a marked block inside `app.js` (`/* @rail-pure-start */ …
  /* @rail-pure-end */`), NOT in a new `static/rail.js`: `sw.js`
  `SHELL_ASSETS` enumerates every loaded script ("a file not in this list is
  never cached"), and `sw-cache.test.js` derives the shell from index.html script
  tags — a new script tag would force an out-of-owns `sw.js` edit or ship an
  offline-broken shell. Zero new files; digests surface stays `/` + `/app.js`.

## Tasks

- T1 (S3,S4,S5): pure rail block in app.js + `tests/js/rail.test.js` — RED first. [commit `9da4df0`] ✅ RED observed (missing block), GREEN 15/15; full JS suite 863/863.
- T2 (S1,S2,S7): wide CSS in index.html (rail geometry, column shifts, z-band). [commit `5502acc`] ✅
- T3 (S2,S3,S4,S5): app.js wiring (matchMedia, applyRailState, ✕/picker/Ctrl+B/gesture, persistence). [commit `5502acc`] ✅
- T4 (S6,S7,S9): update POST-07 desktop assertion + collapsed-restore pin + `tests/browser/test_adaptive_layout.py` matrix — tests written before the CSS/wiring land GREEN. [commit `e88d4bf`] ✅ RED observed (railVisible false at 768 before CSS), GREEN 8/8.
- T5 (S8): re-pin EXPECTED_DIGESTS (`/`, `/app.js`). [commit `e88d4bf`] ✅ `test_karaoke_harness.py` 12/12.
- T6 (S9): run JS + Playwright suites (separate processes), odd-verifier pass, record verdicts. [worker pass complete; independent odd-verifier ACT PENDING — dispatched by the lead]

## Verification evidence (worker pass, 2026-11-28)

- JS suite (C4, own process, from `hosts/herdr/brain`): `node --test tests/js/*.test.js` → **863 passed, 0 failed** (rail.test.js 15/15 inside).
- Playwright (C4, own process): focused contracts → `test_cockpit_dock_layout.py` 2/2 (with the approved D2 column-center update), `test_resume_sheet_safety.py` 4/4 (class semantics intact at 1280×720), `test_crew_herd_pwa.py` ✓, `test_pwa_shell.py` ✓, `test_operator_dock.py` ✓, `test_conv_sheet_spaces_layout.py` ✓ (390×844 mobile), `test_status_cards.py` ✓, `test_agent_tabs.py` ✓ (80 passed combined), `test_desktop_call.py` **3/3** (floating call intact), `test_karaoke_harness.py` **12/12** (digests exact), `test_adaptive_layout.py` **8/8** (new matrix).
- Full `tests/browser`: **491 passed / 6 skipped / 5 failed**. Differential: the SAME 5 fail at base `fb8bd28` (scratch worktree `tmp-post03-base`, removed after) — `test_pane_keys_races.py` ×3, `test_pane_keys.py::test_a_focus_poll_cannot_answer_a_different_visible_dialog`, `test_live_engine.py::test_socket_failure_falls_back_to_servidor_with_banner` — **pre-existing, zero POST-03 regressions**.
- C3 guard: the karaoke harness asserts `blocked_requests == expected_blocks` on every test (fail-closed); boot adds no fetches (`applyRailState` only toggles class/inert).
- Structural readback at head `3df1d0a` (`git diff fb8bd28..HEAD`): 7 files, ALL inside the owned zone; `sw.js` and `tests/browser/pwa_static.py` zero-diff (no new static file, no PWA_STATIC_NAMES change); zero `fetch(` additions in the app.js diff; sha256 of index.html (`096480fb…7f19a`) and app.js (`1acbc600…e75d1`) match the pinned `EXPECTED_DIGESTS` exactly.
- **Independent odd-verifier status**: the verifier subagent could NOT be dispatched from this tab — two attempts failed with the runtime's "usage limit has been reached" (provider quota, not a code failure). The worker pass above stands as worker-self-verification; the independent `odd-verifier` act remains PENDING for the lead to dispatch (fleet header flow: "report done … so the lead dispatches verification"). No `verified` status is claimed.
- **R1 verdict (lead-dispatched odd-verifier over `099b613`)**: FAIL with ONE blocker — **B1 (S4)**: `#pane-picker[aria-expanded]` dishonest in wide mode (only `setConvSheet` touched it; boot-wide, row-tap and breakpoint crossings left it stale). Everything else MET (S1–S3, S5–S9, JS 863/863, 39/39 Playwright, digests exact) + one optional improvement (1440×900 in the S7 matrix).
- **R2 (B1 fix, worker pass)**: `syncPickerAria()` now owns the attribute — wide mirrors the RAIL (`!railCollapsed`), mobile mirrors the sheet (`convSheetOpen`); called from `setConvSheet`, `applyRailState` and the narrow branch of `onRailMqChange`. RED first: the five new assertions failed exactly on the B1 sites (6 failed / 4 passed pre-fix). GREEN after: `test_adaptive_layout.py` now 10 tests (boot-wide "true", row-tap stays "true", collapse "false", expand "true", narrow crossing "false", + the recommended 1440×900 matrix entry). Re-runs (C4, separate processes): JS **863/863**; Playwright adaptive+resume+cockpit **17/17**, karaoke digests + desktop_call + status_cards + crew + pwa_shell + operator_dock + conv_spaces + agent_tabs **88/88**. `EXPECTED_DIGESTS["/app.js"]` re-pinned (`8c905484…03a6`). Index.html untouched by R2 → its digest unchanged.

## Log

- L1 (2026-11-28, verbatim request): "## 1. Contexto / Origen — Hito POST-03
  (Layout adaptativo para tablet, PC y plegables)… 2 columnas (rebaño / lista de
  agentes + cockpit/hoja de agente a la vez en tablet/plegable abierto y PC
  ≥1280px, manteniendo intacta la llamada flotante y el flujo móvil en <768px).
  Gesto de dos dedos (Pointer Events vanilla, sin dependencias) para
  colapsar/expandir el panel lateral + control accesible equivalente (botón/atajo)
  para PC/mouse. Matriz de aceptación Playwright con medición de
  boundingClientRect (p. ej. 360×740 móvil, ~840×700 plegable abierto / 768×1024
  tablet, 1280×800 y 1440×900 PC)." + operator approval (lead relay): "Plan
  aprobado por el operador… y recentrar la tarjeta de 760px en la columna de
  lectura cuando el rail está abierto (restaurando geometría legacy exacta al
  colapsar; actualiza esa única aserción de POST-07 REV2). Nota: tu rama
  feat/post-03-adaptive-layout ya está actualizada por fast-forward a main
  (fb8bd28)."
- L2 (2026-11-28): Investigation findings: `/herd` poll feeds `#conv-list`
  regardless of sheet state (app.js `refreshState`) → rail costs zero fetches;
  class semantics pinned by `test_resume_sheet_safety.py` at 1280×720 → wide CSS
  must be geometry-only; POST-07 REV2 760px viewport-centered card at 1280×800 is
  mathematically incompatible with a left rail → D2 (operator-approved).
