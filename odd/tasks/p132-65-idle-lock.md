# P132-65 — Idle Lock como pausa (cover de vidrio, auto-resume, beat-gate, Q25)

Objective: Idle Lock is a translucent polling-PAUSE cover (ADR 0007), NEVER a
security gate — 30 visible idle minutes stop the 5 s beat, any interaction or a
return to the foreground resumes and refreshes at once, and an active voice call
exempts it (Q25).
Branch: `feat/p132-65-idle-lock` (base `88da5ba7`) · Delivery: lead-owned (fleet
worker, no push/PR) · Runners: `node --test tests/js/` from `hosts/herdr/brain`;
`./.venv/bin/python -m pytest` under the PN-23 `SANDBOX` wrapper.

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-65.md` (acceptance
criteria) and its Goal bullets. Assumptions are marked as such.

- **S1:** 30 min sin interacción con pestaña visible → cover visible y beat de 5 s detenido.
  - Detail: "after 30 min without interaction while `document.hidden === false`, enters paused state (`isPaused() === true`), shows the translucent glass cover, and signals the 5s beat loop to pause polling."
  - Detail: "Default idle timeout: **`30 * 60 * 1000` ms (30 min)** (configurable in constructor for fast deterministic tests!)." · "Single drift-free `setTimeout` armed from last real user interaction (`pointerdown`, `keydown`)."
  - Checks: `tests/js/idle-lock.test.js` (S1 ×2), `tests/browser/test_idle_lock.py` (S1/S6).
- **S2:** interacción reanuda y el beat refresca de inmediato.
  - Detail: "any user interaction (`pointerdown`/`keydown` or tapping the `>= 44px` Resume button) exits pause immediately (`isPaused() === false`), hides the cover, re-arms the timer, and triggers an immediate state refresh callback!"
  - Detail: "`app.js` 5s beat loop checks `idleLock.isPaused()` and skips polling ticks while paused; on resume callback triggers an immediate refresh."
  - Checks: Node S2, Playwright S2.
- **S3:** pestaña oculta NUNCA muestra cover (avance de reloj simulado en test JS con `document.hidden` stub).
  - Detail: "when `document.hidden === true`, the timer is cleared and NEVER fires while hidden (prove with simulated clock + `document.hidden` stub in Node!)." · "document.hidden === true clears timer and NEVER fires cover while hidden".
  - Checks: Node S3, Playwright S3.
- **S4:** volver al frente (`visibilitychange` visible) auto-reanuda sin tap.
  - Detail: "on `visibilitychange` to visible, if paused it auto-resumes without requiring a tap, and re-arms the idle timer from `now`."
  - Checks: Node S4 ×2, Playwright S4.
- **S5:** durante llamada de voz activa no se arma (Q25).
  - Detail: "accepts `isCallActive()` predicate; while a voice call is active (`/call/stream` / `call-engine`), Idle Lock NEVER arms or pauses the beat!"
  - Checks: Node S5 (predicate stub) + static pin that `app.js` wires the predicate to `CallEngineUI.isInCallGet()`.
- **S6:** el cover NO oculta el contenido subyacente (CSS computado: `blur`/opacidad, jamás `display: none` del contenido).
  - Detail: "cover is `position: fixed; inset: 0` with `backdrop-filter: blur(3px)` and translucent backdrop + centered status card («En pausa — toca para continuar» / «Paused — tap to resume» + `>= 44px` button). Underlying `#app`/cockpit content remains rendered (NEVER `display: none` or `visibility: hidden` — verified via computed CSS in Playwright!). Neither UI copy nor docs describe it as a security lock."
  - Detail: "Register `/idle.js` in `static/index.html`, `static/sw.js` (`SHELL_ASSETS`, zero credentials!), `tests/browser/pwa_static.py`, `server.py` (ONLY the 1-line `_VERSIONED_REFS` entry — Lane B is FREE!), and re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`."
  - Detail: "NEVER add a new `var(--panel-2...)` occurrence in `static/index.html` (`tests/js/static-css-pins.test.js` pins exact count 9)."
  - Detail: "Direct-child CSS `#conversation .turn.has-rendered > span:not(.who)`, `#call-drawer`, and karaoke untouched; zero boot fetches (`blocked_requests` clean)."
  - Checks: Node static pins, Playwright S1/S6 at 390×844 and 1280×800, karaoke harness digests.

### Assumptions (in-scope technical decisions, not new requirements)

- A1 — Time spent hidden is not idle-visible time: on `visibilitychange` to
  visible the single timer is re-armed from `now` whether or not the cover was
  up, so a long absence never fires the cover on return (S1 says "while
  `document.hidden === false`"; S4 says "from `now`").
- A2 — S5 is literal: while `isCallActive()` no timer exists. When the fire
  handler finds a live call it drops the timer instead of re-arming; the next
  real interaction after the call arms again (fail-open: no cover).
- A3 — The resume callback calls `refreshState()` directly (not the throttled
  `refreshOnResume`): the pre-existing `visibilitychange` → `refreshOnResume`
  handler runs first and would otherwise consume the 1 s throttle while the
  beat is still gated.
- A4 — The cover sits at `z-index: 900`: above sheets/dialogs (≤ 101), below
  the fullscreen exit (1000). It toggles through the global `.hidden` rule.
- A5 — Interaction set is exactly `pointerdown` + `keydown` (the brief's
  words). A desktop wheel-scroll is not an interaction; tapping the cover is.

## Tasks

Route: inline for every task — no Writer trigger holds (no parallel
independent units; parent context far below the backstop).

| ID | Specs | Route | Outcome | Commit |
| --- | --- | --- | --- | --- |
| T0 | S1–S6 | inline | RED observed on base: `node --test tests/js/idle-lock.test.js` → 1 fail (`MODULE_NOT_FOUND` `idle.js`); `pytest tests/browser/test_idle_lock.py` → 8 failed (`#idle-cover` is `null`) | C1 |
| T1 | S1–S5 | inline | `static/idle.js` clock-injectable state machine; Node suite: 13/13 state pins GREEN (the 4 static pins stay RED until T2/T3) | C2 |
| T2 | S1, S2, S5 | inline | `app.js` beat gate + wiring, `index.html` script tag + cover + CSS, `i18n/{es,en}.js` | (pending) |
| T3 | S6 | inline | `sw.js` `SHELL_ASSETS`, `server.py` `_VERSIONED_REFS`, `pwa_static.py`, digests re-pin; Playwright + stamp GREEN | (pending) |

Forecast: ~750 authored lines (tests ~430, module ~150, wiring ~80, doc ~110).
Slice plan is the lead's (no push/PR from this tab): C1 RED+doc, C2 module, C3 wiring.

## Log

- L1 (2026-01-01, operator → fleet worker, verbatim, token redacted): "[herdr-fleet parity-132 -> p132-idlelock] Read and execute your task dossier at /home/bruno/.local/state/herdr-fleet/parity-132/dossiers/p132-idlelock.md (P132-65 Idle Lock pause cover in /home/bruno/Code/personal/agent-tts-worktrees/p132-65-idle-lock, branch feat/p132-65-idle-lock over 88da5ba7). Stay on zai-coding-plan/glm-5.4, commit odd/tasks/p132-65-idle-lock.md + RED tests early, and report when done via: herdr-fleet report parity-132 p132-idlelock --token <redacted> --kind done "<HEAD SHA, file count, JS + stamp + Playwright counts, clean tree>"."
- L2 (2026-01-01) Evidence before design: the 5 s beat is `refreshState()` → `HistoryView.createStatePoller` (`history.js:232`, PN-08 cadence 1.5 s/5 s/10 s) and already carries the PN-01 `lockBackoff.skipBeat()` early return (`app.js:4185`) — the idle gate takes the same shape, so the poller keeps its arm and only the fetches pause. Active call accessor: `CallEngineUI.isInCallGet()` (`app.js:740`, instance created at `app.js:7531`, before `startStatePolling()` at `app.js:7798`). `tests/test_server_stamp.py` does not exist: the stamp guard is `tests/test_server.py::test_index_stamps_every_local_ref_from_source` (generic — an unstamped `<script src="/idle.js">` is RED on its own). Playwright 1.65.3 with a `page.clock` precedent at `tests/browser/test_history_view.py:104-124`.
- L3 (2026-01-01) Playwright design: `page.clock.install()` before `harness.load()` (time keeps flowing, proven by the precedent), `document.hidden`/`visibilityState` stubbed through `add_init_script`, the 30 minutes jumped with `fast_forward` (each due timer fires at most once, so a gated beat provably costs zero `/herd` fetches).
