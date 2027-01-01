# P132-45 — OutputZoom: overlay read-only de pinch / pan / doble-tap para la terminal (roadmap parity-132, U11)

Objective: `static/zoom.js` (`window.OutputZoom`) opens a full-screen READ-ONLY overlay from a `>= 44px`
button in `.terminal-toolbar`, where the operator pinch-zooms, double-tap zooms (`1× ↔ 2.5×`) and pans the
live terminal mirror with zero text reflow and zero keystrokes.
Branch `feat/p132-45-output-zoom` (base `main` @ `5dd33c8d`), worktree
`/home/bruno/Code/personal/agent-tts-worktrees/p132-45-output-zoom`.
Delivery: one feature branch with work-unit commits (fleet parity-132 convention — the lead integrates;
no push/PR from this tab, so the PR chain strategy is not applicable here). The forecast is ~1,100
authored lines: the module, its wiring, registration and digests are ONE behavior (a half-registered
`zoom.js` fails `test_karaoke_harness.py`), so they land in one work unit after the RED commit.
Test runner: `node --test tests/js/` and `./.venv/bin/python -m pytest …` from `hosts/herdr/brain`, every
brain command inside a short PN-23 `SANDBOX` (`mktemp -d /tmp/p132-XXXXXX` +
`trap 'rm -rf "${SANDBOX:?}"' EXIT`, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`).

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-45.md` (Acceptance Criteria), with the brief's
Goal detail and the fleet dossier's wording kept verbatim under each one.

- **S1:** pinch escala sobre el punto medio con caja `white-space: pre` sin reflow medible.
  - Brief: "**S1 (pinch scaling with zero text reflow):** viewport (`overflow: auto; touch-action: pan-x pan-y; overscroll-behavior: contain`) wraps a content box with `white-space: pre; width: max-content; min-width: 100vw; transform-origin: 0 0; transform: scale(k)` sized to `natural * scale`. Two-finger pinch scales smoothly around the midpoint without changing wrapped line count (zero measurable reflow!)."
  - Dossier: "**S1:** pinch con 2 dedos escala alrededor del punto medio (`[0.5, 4.0]`) sobre caja `white-space: pre; width: max-content; min-width: 100vw; transform-origin: 0 0; transform: scale(k)` con envoltorio dimensionado a `natural * scale` — CERO reflow medible (mismo número de líneas)."
  - Checks: `tests/js/output-zoom.test.js` (pure scale math: clamp `[0.5, 4.0]`, pinch ratio, anchored scroll); `tests/browser/test_output_zoom.py` (a real two-finger CDP pinch changes `transform: scale(k)` and the wrapper size to `natural * scale`, keeps the pinch midpoint over the same content, and the line-box count is identical before and after).
- **S2:** doble-tap alterna `1× ↔ 2.5×`.
  - Brief: "**S2 (double-tap `1× ↔ 2.5×`):** double-tapping inside the viewport toggles cleanly between `1.0×` and `2.5×` anchored near the tapped coordinates (clamped to `[0.5, 4.0]`)."
  - Dossier: "**S2:** doble-tap alterna `1.0× ↔ 2.5×` anclado cerca del punto tocado."
  - Checks: `tests/js/output-zoom.test.js` (toggle rule + double-tap detection window); Playwright (two CDP taps toggle `1.0 → 2.5 → 1.0`, the tapped point stays under the finger).
- **S3:** botón atrás del navegador (`popstate`) cierra el overlay (`history.pushState`).
  - Brief: "**S3 (browser Back closes via `pushState`):** opening pushes a history entry (`history.pushState({ outputZoom: true }, "")`); pressing browser Back (`popstate`) closes the overlay cleanly without leaving the app!"
  - Dossier: "**S3:** abrir empuja `history.pushState({ outputZoom: true }, "")`; botón atrás del navegador (`popstate`) cierra el overlay limpiamente sin abandonar la app (y cerrar por botón/Escape reconcilia el estado sin dobles retrocesos rotos)."
  - Checks: Playwright (`history.state` after open; `page.go_back()` hides the overlay and stays on the app URL; Close and Escape pop exactly their own entry; a stale `{outputZoom:true}` left by a reload never costs a second Back).
- **S4:** `overscroll-behavior: contain` evita pull-to-refresh y arrastre del sheet padre.
  - Brief: "**S4 (`overscroll-behavior: contain`):** viewport sets `overscroll-behavior: contain` and `touch-action: pan-x pan-y` so scrolling/panning never triggers browser pull-to-refresh or parent sheet dismiss."
  - Dossier: "**S4:** el viewport aplica `overscroll-behavior: contain` y `touch-action: pan-x pan-y` para evitar pull-to-refresh y arrastre del sheet padre."
  - Checks: Playwright (computed `overscroll-behavior` / `touch-action` on the viewport; a wheel gesture over the viewport at its scroll edge never moves `document.scrollingElement`).
- **S5:** estrictamente solo lectura — ningún `POST /pane/keys` ni `/pane/reply` se origina en OutputZoom.
  - Brief: "**S5 (strictly read-only):** live mirror updates (`refreshMirror`) repaint the zoomed content (sticking to tail while user hasn't scrolled up), and **ZERO `/pane/keys` or `/pane/reply` POSTs** can ever originate from the zoom overlay!"
  - Dossier: "**S5:** estrictamente solo lectura — `refreshMirror` repinta el contenido ampliado (siguiendo el final si el usuario no scrolleó arriba) con seguridad XSS (sin `innerHTML` sobre texto crudo; reusa el render seguro existente o `textContent`/spans seguros), y NINGÚN `POST /pane/keys` ni `/pane/reply` se origina jamás en OutputZoom."
  - Checks: Playwright (a live mirror update repaints the open overlay and stays on the tail; scrolled up, the repaint does not yank the viewport; typing every key and tapping every control issues zero `fetch` calls to `/pane/keys` or `/pane/reply` and `blocked_requests == []`; a run carrying `<img src=x onerror=…>` renders as text with no element and no handler run); source pin (no `fetch(`/`innerHTML` sink in `zoom.js`).

Entry point, header and keyboard (dossier item 2, verbatim): "Botón `#terminal-zoom-btn` (`>= 44px`) en
`.terminal-toolbar` que abre el overlay fullscreen `position: fixed; inset: 0` (header con Cerrar `✕`, `−`,
`%` con `role="status"`, `100%`, `+`, todos `>= 44px` en `390x844` + teclado `+`/`-`/`0`/`Escape`)."

Registration and pins (brief "Registration, CSS pins & Digests", dossier items 3–4): `/zoom.js` in
`static/index.html` BEFORE `/attachments.js` (`tests/js/attachments.test.js:293` pins it immediately
before `/app.js`), in `static/sw.js` `SHELL_ASSETS` (zero credentials), in `tests/browser/pwa_static.py`,
in `server.py` (ONLY the 1-line `_VERSIONED_REFS` entry), and `EXPECTED_DIGESTS` re-pinned in
`tests/browser/test_karaoke_harness.py`. Never a new `var(--panel-2` occurrence in `index.html`
(`tests/js/static-css-pins.test.js` pins exactly 9, comments included); `cockpit.js` keeps its
single-line `var api = { … };` (`tests/js/pn22-modules.test.js:223`); direct-child
`#conversation .turn.has-rendered > span:not(.who)`, `#call-drawer` and karaoke untouched; zero boot
fetches (`blocked_requests` clean).

In-scope technical decisions (the dossier authorizes resolving these in this tab; none widens scope):
- D1: the overlay is static markup in `index.html` (`#output-zoom` dialog → header + `#terminal-zoom-viewport`
  → `#terminal-zoom-sizer` → `#terminal-zoom-box`); `zoom.js` is pure zoom math (`OutputZoom.ZoomMath`,
  Node-tested) plus a DOM controller factory (`OutputZoom.createOutputZoom(deps)`).
- D2: content is painted by the EXISTING safe renderer (`paintRunsInto`: `createElement` + `textContent`),
  injected by `cockpit.js`; `refreshMirror` forwards every accepted `runs` payload to `zoom.paint(runs)`
  (no-op while closed). No path-link buttons and no find marks inside the overlay: nothing in it is tappable.
- D3: tail following is geometric, the same rule `refreshMirror` already uses for `#mirror-screen`
  (`wasAtBottom || firstPaint`, 50 px tolerance). A scale change keeps the bottom when the user was at the
  bottom, otherwise anchors on the gesture point — so a poll beat never yanks a viewport the user scrolled up.
- D4: empty `runs` while open clears the box and shows the existing `panel.terminal_empty` copy; the
  overlay stays (no history churn).
- D5: `aria-modal="true"` dialog with a Tab focus wrap; the keyboard listener lives on `document` only
  while open and ignores Ctrl/Meta/Alt chords, so browser zoom (`Ctrl` `+`/`-`) stays the browser's.
  Buttons step `±0.25`; `+`/`=` zoom in, `-`/`_` out, `0` resets, `Escape` closes.
- D6: a stale `history.state.outputZoom` (reload with the overlay open) is reused with `replaceState`
  instead of pushing a second entry.
- D7: `user-select: none` on the zoom box — pinch/double-tap must not pop text-selection handles.
- D8: every open starts at `100 %` (the Reset control reads `100 %`, the toolbar is the entry, and Collie's
  route-level view mounts fresh); the scale is not persisted across opens.

Assumptions (marked as such): (a) "todos `>= 44px` en `390x844`" covers the five header controls and the
entry button; the `role="status"` scale readout is text (measured with the same 44 px floor for layout
consistency); (b) the harness context has no touch emulation, so the browser tests enable it through CDP
(`Emulation.setTouchEmulationEnabled` + `Input.dispatchTouchEvent`, the pattern `test_hold_to_approve.py`
already uses) and drive the real non-passive touch listeners a phone hits.

## Tasks

- T1 — S1..S5 · route: inline · task doc + RED tests (`tests/js/output-zoom.test.js`,
  `tests/browser/test_output_zoom.py`) · status: done — commit `fd1de563` (RED observed, L4).
- T2 — S1, S2, S5 · route: inline · `static/zoom.js` + `cockpit.js` wiring + `index.html` markup/CSS +
  `i18n/{es,en}.js` · status: done — commit `95029a9f` (GREEN, L5–L7).
- T3 — registration · route: inline · `index.html` script tag, `sw.js` `SHELL_ASSETS`, `pwa_static.py`,
  `server.py` `_VERSIONED_REFS` (+1 line), `EXPECTED_DIGESTS` re-pin · status: done — commit `95029a9f`.
- T4 — S1..S5 · route: inline · verification (`node --test tests/js/`, `test_server.py -k stamp`, isolated
  Playwright `test_output_zoom.py test_terminal_find.py test_karaoke_harness.py`) + close-out · status:
  done — evidence L7–L9; independent verifier NOT run here (fleet rule) → `verifier: pending`.

## Log

- L1 (2026-01-01, operator approval 2026-12-19 per `_COMMON.md`; task received verbatim in this tab):
  "[herdr-fleet parity-132 -> p132-zoomui] Read and execute your task dossier at
  /home/bruno/.local/state/herdr-fleet/parity-132/dossiers/p132-zoomui.md (P132-45 OutputZoom overlay in
  /home/bruno/Code/personal/agent-tts-worktrees/p132-45-output-zoom on branch feat/p132-45-output-zoom).
  Commit odd/tasks/p132-45-output-zoom.md + RED tests early, keep verbose output compact via sandbox log,
  and when done report via: herdr-fleet report parity-132 p132-zoomui --token 8c570d29fca10eeb8e7f4fa8 --kind done "<summary>""
- L2 Exploration (read-only): worktree clean at `5dd33c8d` (= merge-base with `main`); `refreshMirror`
  (`cockpit.js:2377`) early-returns unless the terminal tab is visible, dedupes by run signature, paints
  via the injected `paintRunsInto` (`app.js:2873`, `createElement` + `textContent` only) and snaps to the
  tail on `wasAtBottom || firstMirrorPaint`; `createCockpit` returns its seam object and the module's
  export is the single-line `var api = { … };` at `cockpit.js:2937`. The browser harness
  (`tests/browser/conftest.py`, not editable) serves `pwa_static.PWA_STATIC_NAMES`, records every
  `window.fetch` path in `__karaokeHarness.fetchCalls`, fails on undeclared traffic and creates contexts
  without touch. Decisions D1–D7 taken (above); D8 was added during implementation.
- L3 Route: inline for every task. No Writer trigger holds: the module, its wiring, registration and
  digests are one coupled behavior with shared files (one `index.html` stylesheet, one digest map), not
  independent units, and the parent context is fresh (far below the ~150k backstop). No independent
  verifier is spawned from this tab (fleet rule: the lead dispatches it) — reported as `verifier: pending`.
- L4 Platform probe + RED (before any implementation): with `touch-action: pan-x pan-y` a two-finger CDP
  pinch reaches the page as cancelable `touchmove` events (two `touchstart`, six `touchmove`, two
  `touchend`, no `touchcancel`, `visualViewport.scale` unchanged) — so S1's JS pinch and S4's verbatim
  `touch-action` are compatible, and the browser tests drive real touch events instead of synthetic
  `dispatchEvent`s. RED observed on the base: `node --test tests/js/output-zoom.test.js` → `Cannot find
  module '…/static/zoom.js'`; `pytest tests/browser/test_output_zoom.py -x` → `TimeoutError … waiting for
  locator("#terminal-zoom-btn")` (1 failed).
- L5 First GREEN run of the browser suite: 10 passed, 3 failed. One was a REAL defect caught by the S5
  scenario: inside `createOutputZoom` the controller method `function paint(runs)` shared its name with
  the injected painter (`var paint = deps.paint`), so the hoisted binding handed `paintRunsInto` back as
  the controller's `paint` — `refreshMirror`'s `outputZoom.paint(runs)` then ran the painter with the
  wrong arguments and the open overlay never repainted (the mirror did). Fixed by naming the injected
  painter `paintRuns` (`zoom.js`); the export stays `paint`. The other two were test-design slips (L6).
- L6 Test-design corrections (no spec changed): `anchoredScroll` dropped its unused `previousExtent`
  parameter and two expectations were recomputed by hand ((300 + 100) × 2 − 100 = 700 → clamped to the
  780 − 390 range = 390; (120 + 0) × 0.5 − 0 = 60 → clamped to 400 − 390 = 10); Playwright's numpad key
  names are `NumpadAdd` / `NumpadSubtract`; `_open_terminal` takes the expected mirror text so the
  hostile-run scenario can reuse it.
- L7 Verification after `95029a9f` (every command inside the PN-23 sandbox, logs under
  `/tmp/opencode/p132-45/`): `node --test tests/js/` → 1662 pass, 0 fail; `./.venv/bin/python -m pytest
  tests/test_server.py -k stamp` → 3 passed; `pytest tests/browser/test_output_zoom.py
  tests/browser/test_terminal_find.py tests/browser/test_karaoke_harness.py` → 32 passed in 47 s;
  related terminal / shell suites in a second process (`test_mirror_view.py test_pn05_touch_targets.py
  test_cockpit_split.py test_subagent_sheet.py test_pwa_shell.py test_sw_offline.py`) → 40 passed; full
  Unit/API suite (`tests/ --ignore=browser --ignore=e2e --ignore=mux_*_live`) → 7784 passed, 2 skipped,
  0 failed in 332 s. Per S#: S1 pinch ×2 → scale 2.000, wrapper = natural × scale (±3 px), midpoint
  anchored on both axes, 80 visual lines before and after, clamped at exactly 4.0 / 0.5, tail kept; S2
  double-tap → 250 % anchored at the tap, back to 100 %, a slow pair and a single tap never zoom; S3
  `history.state == {outputZoom: true}` → `go_back()` hides the overlay on the same app URL, Close and
  Escape pop exactly that entry, a reload-stale entry is reused (`history.length` unchanged); S4
  computed `overscroll-behavior: contain` + `touch-action: pan-x pan-y`, wheel at the scroll edge leaves
  `scrollingElement` at 0/0; S5 live repaint follows the tail, does not yank a scrolled-up view, resumes
  at the tail, zero `/pane/keys` / `/pane/reply` fetches, zero POSTs, `blocked_requests == []`, a
  `<img src=x onerror=…>` run stays literal text. Entry button + five header controls ≥ 44 × 44 at
  390 × 844; overlay rect `0,0,390,844` with `position: fixed`.
- L8 Differential (existing behavior sharing the changed code): the base commit `5dd33c8d` extracted to a
  `mktemp -d` scratch copy → `test_mirror_view.py` + `test_terminal_find.py` 15 passed, and
  `terminal-find` / `pn22-modules` / `attachments` / `static-css-pins` / `sw-cache` JS suites 81 pass —
  the same results as on the change, so `refreshMirror`'s existing behavior and the shell pins are
  unchanged.
- L9 Native review preflight (read-only): `gentle-ai review mode status` → receipt-driven development
  `off` (decided by `clone_local`), so no review transaction is started; `gentle-ai review assess …
  --base-ref 5dd33c8d --committed-only --json` (informational) → `risk: medium`, `review_due: false`,
  `review_due_reason: under_budget`.
- L10 Delivery count: forecast ~1,100 authored lines, actual `5dd33c8d..HEAD` = 1459 insertions + 6
  deletions across two work-unit commits (`fd1de563` doc + RED tests, `95029a9f` implementation,
  registration, digests and GREEN). The implementation unit exceeds the ~400-line planning heuristic
  because module, wiring, registration and digests are one behavior (a half-registered `zoom.js` fails
  `test_karaoke_harness.py`); the bulk of the count is the two test files.
- L11 Next step: the lead dispatches the independent verifier over `5dd33c8d..95029a9f` (Risk: item 3 —
  `refreshMirror` shared by the terminal mirror / split cockpit / FindBar and the read-only contract;
  item 5 — `sw.js` `SHELL_ASSETS`). Integration, `ROADMAP.md`, push and PR stay with the lead/operator.
