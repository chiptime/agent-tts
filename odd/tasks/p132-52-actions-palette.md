# P132-52 — Global Actions Palette (`Ctrl+K` / `Cmd+K` + header button)

Objective: one keyboard / one-tap door to every place the operator can go — the panes waiting for them, recent ones, every pane, the herdr spaces, the reading views/sheets and the dock's own commands — built ONLY from state already in memory (ZERO new requests on boot or on open), dispatching through the verified existing paths.
Branch: `feat/p132-52-actions-palette` (base `main` @ `29236da5`) · Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-52-actions-palette`
Delivery: work-unit commits on the feature branch (lead-owned merge/PR slicing; this worker never pushes) · Test runners: `node --test tests/js/` (unit) + `./.venv/bin/python -m pytest -q tests/test_server.py -k stamp` + `./.venv/bin/python -m pytest tests/browser/<files>` (Playwright, PN-23 sandbox, separate process).

## Specs (S1..S6 verbatim from `odd/roadmaps/parity-132/briefs/P132-52.md`)

Acceptance criteria (verbatim):

- **S1:** `Ctrl+K`/`Cmd+K` abre la paleta desde cualquier vista SIN composer enfocado; el botón del header (44px) también; `aria-expanded` honesto.
- **S2:** pre-teclado: bloques «Te esperan», «Recientes», «Panes», «Espacios», «Vistas»; cero requests nuevos al abrir.
- **S3:** seleccionar un pane ejecuta el MISMO path que una fila del conv-sheet (`selectAgent`) y cierra; seleccionar espacio POSTea `/workspace/focus` una sola vez.
- **S4:** Escape/click en fondo cierran sin enviar nada; destructivas jamás son la primera fila destacada.
- **S5:** el «/» del composer sigue funcionando byte-idéntico (tests js de `palette.js` intactos y verdes).
- **S6:** búsqueda tecleada rankea comandos del dock + panes + espacios con `foldSearchText` («ÑANDÚ» matchea «nandu»).

Goal detail (verbatim, same brief):

- **S1 (global trigger + header button):** `Ctrl+K` / `Cmd+K` opens `#actions-palette` from ANY view without composer focused (honoring the existing text-field guard in `herd-sheet.js`, or allowing `Ctrl+K`/`Cmd+K` cleanly when not conflicting); a `>= 44px` header button next to `#settings-btn` also opens it with honest `aria-expanded`.
- **S2 (pre-typed sections with ZERO new requests):** when query is empty, renders grouped sections solely from already-in-memory state: «Te esperan» (blocked panes from polled herd), «Recientes», «Panes», «Espacios» (cached `/session/roots`), «Vistas y acciones» (Files, Terminal, History, New session, Calls, Pending, Settings, Consult) + dock commands (preserving danger/confirm badges!). **ZERO HTTP requests on boot or on open** (assert `blocked_requests` + request count = 0 on open!).
- **S3 (verified dispatch paths):** selecting a pane calls the EXACT same `selectAgent` path as conv-sheet and closes; selecting a workspace POSTs `/workspace/focus` ONCE; selecting views/sheets invokes their existing verified handlers (no duplicate command sources!).
- **S4 (safe close & destructive non-first):** Escape / backdrop click close without dispatching anything; destructive actions (e.g., close pane / confirm-marked commands) are NEVER the first highlighted/default row!
- **S5 (composer `/` palette untouched):** composer `/` palette (`static/palette.js`) remains byte-compatible and all existing palette JS & Playwright tests stay 100% green!
- **S6 (accent-folded ranking):** typed query filters & ranks dock commands + panes + workspaces + views via `foldSearchText` (unit test: `"ÑANDÚ"` matches `"nandu"`!), with honest empty state and ArrowUp/ArrowDown/Enter/Escape keyboard navigation, `textContent`-only (ZERO `innerHTML`!).

Registration (verbatim, same brief): Register `/actions-palette.js` in `static/index.html` (BEFORE `/attachments.js` per `attachments.test.js:293`!), `static/sw.js` (`SHELL_ASSETS`, zero creds!), `tests/browser/pwa_static.py`, `server.py` (ONLY 1-line `_VERSIONED_REFS`), and re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`. NEVER add a new `var(--panel-2...)` occurrence in `static/index.html` (exact count 9). Top-anchored panel (`max-width: 560px`, so mobile virtual keyboard owns the bottom half); direct-child CSS, `#call-drawer`, and karaoke untouched.

Dossier placement pin (verbatim): `static/index.html` right after `/keys-queue.js` and BEFORE `/zoom.js` so adjacency pins stay intact!

## Constraints (from `_COMMON.md`, the brief and A132-01 §C.2)

- Allowed edit surface ONLY: `static/actions-palette.js` (NEW), `static/app.js`, `static/herd-sheet.js` (read-only getter only), `static/index.html`, `static/i18n/{es,en}.js`, `static/sw.js` (`SHELL_ASSETS` only), `server.py` (1-line `_VERSIONED_REFS`), `tests/browser/pwa_static.py`, `tests/browser/test_karaoke_harness.py` (digests only), `tests/js/actions-palette.test.js` (NEW), `tests/browser/test_actions_palette.py` (NEW), this file.
- MUST NOT touch: `static/palette.js`, `tests/browser/conftest.py`, `call-engine.js`, `tts-engine.js`, `karaoke.js`, `reader.js`, `#call-btn`, `ROADMAP.md`, the main checkout. No merge, push, or service restart.
- Reuse the pure `foldSearchText` / `filterEntries` / `paletteEntries` already exported by `static/palette.js` (injected deps; the module never re-implements them).
- `var(--panel-2` count in `index.html` stays exactly 9 (never mentioned, not even in comments). `.hidden { display:none !important }` carries the closed state.

## Tasks

| ID | S# | Route | Status | Commit / evidence |
|----|----|-------|--------|-------------------|
| T1 | — | inline | in progress | RED tests (`tests/js/actions-palette.test.js`, `tests/browser/test_actions_palette.py`) + this file |
| T2 | S4,S6 | inline | pending | `static/actions-palette.js`: pure model (`buildEntries`, `rankEntries`, `firstSafeIndex`) + overlay controller; unit GREEN |
| T3 | S1,S2,S3,S5 | inline | pending | wiring in `app.js` (Ctrl/Cmd+K with the text-field guard, header button, dispatch), read-only getter in `herd-sheet.js`, markup/CSS in `index.html`, `actions.*` i18n, registrations (`sw.js`, `server.py`, `pwa_static.py`), `EXPECTED_DIGESTS` re-pin; browser GREEN |
| T4 | S1..S6 | inline | pending | full verification, logbook, done report (`verifier: pending`) |

Route declaration: every task inline — no Writer trigger holds (one cohesive unit: module → wiring → markup → tests share one surface and depend on each other's API; no parallel independent units; parent context well under the backstop).

Delivery strategy: `ask-on-risk` deferred to the lead — in this fleet the lead owns PR slicing; the worker commits reviewable work units on the branch and reports them.

## Log

- L1 (2026-12-19): operator approved `parity-132` + all 28 defaults (`Q1–Q28`); `P132-52` executes directly (ODD RED→GREEN, local commits on `feat/p132-52-actions-palette`).
- L2 (2027-01-01): worker `p132-actpal` started on base `29236da5` (clean worktree). Exploration: `palette.js` exports `foldSearchText`/`filterEntries`/`paletteEntries` (UMD, injectable); `herd-sheet.js` exposes `lastHerdGet`, `blockedAgents`, `selectAgent`, `paneRowId`, `agentDisplayName`, `agentWorkspaceSub`, `displayStatus`, `lastMuxGet` — but `renderSpaces(body)` renders the `/session/roots` spaces without caching them (`spModel` is a closure), so a read-only `lastSpacesGet()` getter is needed for «Espacios»; `app.js` already holds `newLastOffer.spaces` (New sheet cache), `openSettings`/`openCallsSheet`/`openPendingSheet`/`openNewSheet`, the Escape cascade (`app.js:668`), the dock (`operatorDock.model()`/`activate()`) and the `selectAgent` forwarder (`app.js:8148` → `HerdSheetUI.selectAgent`); cockpit exports `selectAgentTab` and `openHistoryTab`.
- L3 (2027-01-01): in-scope design decisions (no product ambiguity): (a) Ctrl/Cmd+K honors the herd-sheet text-field guard verbatim (`input, textarea, select, [contenteditable]`) — the chord belongs to the field; `repeat`/shift/alt chords are ignored. (b) The backdrop + panel are body-level siblings next to `#conv-sheet` (not inside `#agent-view`, which is `display:none` with no pane — the palette must open from ANY state, e.g. to reach «Nueva sesión»); `position: fixed`, top-anchored, `max-width: 560px`, z-index above every sheet (60/61) and below the toast/diag layers. (c) «Recientes» = herd rows with `last_turn_age_s <= HerdGroup.RECENT_WINDOW_S` (the sheet's own «Últimos 30 min» rule), most recent first — the only in-memory recency signal; no MRU is invented. (d) Dock rows come from `CommandPalette.paletteEntries(operatorDock.model())` and dispatch through `operatorDock.activate(kind, id)` exactly like the «/» palette; project commands are NOT offered (they are fetched on «/» open — would break the zero-request rule). (e) A row the dock marks `danger` or `confirm` counts as destructive for the never-first rule: with every visible row destructive nothing is highlighted (Enter does nothing until an explicit ArrowDown). (f) «Consulta»: the consult panel is display-only (SSE report); the palette offers «Consulta» ONLY while `#consult-panel` is visible and dispatches nothing (scrolls the existing report into view) — no second command source is invented. (g) Pane views (Files/Terminal/History) are offered only while a pane is being viewed (`#agent-view` visible). (h) `/workspace/focus` is POSTed from the app.js wiring with the same body/auth/toasts as `focusSpace` (the getter-only surface rule keeps `focusSpace` private); the conv sheet is left as it is (a persistent rail keeps showing the selection).
