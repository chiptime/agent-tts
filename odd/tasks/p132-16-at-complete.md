# P132-16 — Autocompletado `@` de ficheros en el composer

Objective: a pure/injectable `static/at-complete.js` (`window.AtComplete`) plus its app.js wiring that offers workspace file paths while the operator types `@<token>` in the composer, backed by the EXISTING `GET /workspace/search?mode=filename&q=<token>&pane_id=<id>` (zero backend change beyond one `_VERSIONED_REFS` line).
Branch: `feat/p132-16-at-complete` (base `main` @ `d83e8594`) · Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-16-at-complete` · Delivery: `ask-on-risk` (forecast ≈ 700 authored lines: 1 new module, 1 JS test, 1 Playwright test, wiring + CSS + i18n + 4 registration sites).
Runner: `node --test tests/js/` from `hosts/herdr/brain`; `./.venv/bin/python -m pytest` from `hosts/herdr/brain` under the PN-23 `SANDBOX` wrapper (`PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`, never `rm -rf "$HOME"`).

Route: **inline** (no Writer trigger: one coherent behavior unit — module, wiring, tests — no parallel independent units; context backstop not reached). Tracking trigger fired (feature document). Risk: item 4 (see `## Risk`).

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-16.md` → *Acceptance Criteria*.

- **S1:** escribir `@sr` en el composer despliega rutas coincidentes (fixture de workspace de test) sin fetch en boot.
  - Scope: `#pane-reply-input` focused, inline AND inside `#composer-expanded`. Debounce ~250 ms. URL is the real `GET /workspace/search` with `mode=filename&q=<token>&pane_id=<id>` through `authHeaders()` (app.js `readFetch`). Rows `>= 44px` at `390x844`, `textContent` only, ZERO `innerHTML`. ZERO requests at boot (`blocked_requests` clean).
  - Checks: `tests/browser/test_at_complete.py` (S1 ×2 viewports + expanded), `tests/js/at-complete.test.js` (no `innerHTML`/`fetch(` in the module, `.at-item` min-height 44px pin, wiring pins).
- **S2:** tap inserta la ruta relativa y cierra el dropdown.
  - Scope: tap / Enter / Tab replace the `@<token>` range `[start, end]` with the relative path (quoted only when it holds whitespace; a single space follows), close the dropdown, keep focus + caret right after the inserted path and refresh the `<textarea>` auto-grow.
  - Checks: Playwright tap / Enter / Tab (inline + expanded), Node `applyInsertion`/`quotePath`.
- **S3:** con el composer sin foco o token vacío no hay ninguna petición (y respuestas stale tras cambio de pane/blur se descartan).
  - Scope: bare `@` (empty token) → 0 HTTP requests; no composer focus → 0 requests; pane change / blur → pending debounce timer cancelled, in-flight request aborted and any answer from the previous epoch/pane discarded (`epoch` + `paneId` guard). Never inside an email (`foo@bar` → no token).
  - Checks: Playwright (bare `@`, unfocused, blur, stale-after-pane-switch), Node `detectToken` + controller (fake timers/fetch: 0 calls, timer cleared, stale discarded).
- **S4:** errores 4xx dejan el dropdown cerrado y sin toast de error ruidoso.
  - Scope: any 4xx / 5xx / network / abort failure closes the dropdown silently; no toast.
  - Checks: Playwright (404, 500, aborted request → `#at-complete` hidden, `#toast` hidden).

Invariants (C8): `/` palette (`palette.js`) untouched; direct-child CSS `#conversation .turn.has-rendered > span:not(.who)` untouched; `#call-drawer`, karaoke untouched; `var(--panel-2` count in `static/index.html` stays exactly 9 (none written, not even in comments); `attachments.js` stays immediately before `app.js`; `call-engine.js`, `tts-engine.js`, `karaoke.js`, `reader.js`, `#call-btn` untouched.

## Tasks

- T1 — Feature doc + RED tests (S1–S4): `tests/js/at-complete.test.js`, `tests/browser/test_at_complete.py`. Route: inline. Status: done — RED observed (L7).
- T2 — `static/at-complete.js` pure functions (S1, S2, S3): `detectToken`, `sortEntries` (dirs first), `quotePath`, `applyInsertion`, `searchUrl`, `highlightParts`. Route: inline. Status: pending.
- T3 — `static/at-complete.js` DOM controller (S1–S4): debounce, epoch/paneId guard, abort, keyboard (ArrowUp/ArrowDown/Enter/Tab/Escape), textContent paint, placement. Route: inline. Status: pending.
- T4 — app.js wiring (S1–S3): create with `readFetch`, `setPane` on composer retarget, close on pane change, `onInsert` → `setReplyDraft` + focus + caret. Route: inline. Status: pending.
- T5 — index.html (S1): CSS, `#at-complete` markup (body-level, like `#composer-expanded`), `<script>` after `/composer-expanded.js` and before `/zoom.js`; i18n `at.*` in es/en. Route: inline. Status: pending.
- T6 — Registration + digests (S1): `sw.js` `SHELL_ASSETS`, `server.py` 1-line `_VERSIONED_REFS`, `tests/browser/pwa_static.py`, re-pin `EXPECTED_DIGESTS` (`/`, `/app.js`, `/i18n/es.js`, `/i18n/en.js`, new `/at-complete.js`). Route: inline. Status: pending.
- T7 — GREEN + verification: `node --test tests/js/`, `pytest tests/test_server.py -k stamp`, isolated Playwright (`test_at_complete.py test_command_palette.py test_composer_multiline.py test_karaoke_harness.py`). Route: inline. Status: pending.

## Risk

- Risk: item 4 (async ordering — the `epoch`/`paneId` guard decides which `/workspace/search` answer may paint and be inserted; a stale answer must never land in another pane's draft). Verification trigger fires: an independent verifier runs after the change's own checks — dispatched by the fleet lead (`verifier: pending` in the done report), never self-passed.
- Not item 1 (no stored data), not item 2 (no auth/permission change; paths render as text nodes; `sw.js` holds zero credentials), not item 3 (`GET /workspace/search` is reused unchanged; `_VERSIONED_REFS`/`SHELL_ASSETS` entries are additions).

## Log

- L1 (2026-12-19): the operator approved `parity-132` and all defaults `Q1–Q28`; the dossier for `p132-atcomp` says: "Implementa `P132-16` sobre `feat/p132-16-at-complete` (base `d83e8594`) … Crea `odd/tasks/p132-16-at-complete.md` citando `S1..S4` verbatim de `briefs/P132-16.md`. Haz un commit temprano con el task doc + tests RED (`tests/js/at-complete.test.js`, `tests/browser/test_at_complete.py`) para que la rama tenga commits propios sobre `main`." Worktree started clean at `d83e8594` (`git status` empty, `HEAD == merge-base main`).
- L2 (2027-01-01) — exploration evidence: real route `GET /workspace/search` (`server.py:4019`) takes `pane_id`, `q`, `mode` (default `filename`), `limit` (default 50) and answers `{cwd, available, query, mode, results, truncated, error}`; each `mode=filename` result is `{path, name, size, mtime}` — FILES ONLY (`workspace.py:862-894`): `git ls-files` / tree entries of `type == "file"`. Decision (in scope): "dirs first" is implemented as a pure stable sort in `sortEntries` (entries flagged `is_dir`/`type === "dir"` first, then shallower paths, then lexicographic); against today's payload it is a no-op, and NO backend change is made (the brief allows only the `_VERSIONED_REFS` line).
- L3 (2027-01-01) — fetch seam: the dossier says "con `authHeaders()`"; app.js's `readFetch` already carries `pairingUI.authHeaders()` (`app.js:5001-5007`), so the module takes an injected `fetch` (the `attachments.js` convention: the module itself never calls `fetch(`), and app.js passes `readFetch`. An `AbortController` signal rides the same options object so a close cancels the in-flight request, and the epoch/paneId guard discards whatever still arrives.
- L4 (2027-01-01) — insertion shape: the dossier S2 says "reemplaza el rango `@token` con la ruta relativa (entrecomillando solo si tiene espacios si aplica, o limpia tras espacio)" → the `@` is consumed; the relative path is inserted, double-quoted only when it contains whitespace; exactly one space follows it (also when text follows the range). Trailing-space + caret right after it.
- L5 (2027-01-01) — script position: dossier says "`static/index.html` tras `/composer-expanded.js` y ANTES de `/zoom.js`"; the brief says "BEFORE `/attachments.js` per `attachments.test.js:293`". Current order: `composer-expanded.js` (L8066) … `zoom.js` (L8078), `attachments.js` (L8079), `app.js` (L8080). Inserting right after `composer-expanded.js` satisfies both and keeps `attachments.js` immediately before `app.js`.
- L6 (2027-01-01) — tooling: CodeGraph skipped on purpose — `.codegraph/` is absent and NOT gitignored in this worktree, the dossier demands a clean worktree, and the brief already named every target file/line; targeted `rg` + bounded reads were used instead.
- L7 (2027-01-01, worker `p132-atcomp2`) — RED observed before any implementation. `node --test tests/js/at-complete.test.js` → `pass 0 / fail 1` (`Cannot find module …/static/at-complete.js`). `pytest tests/browser/test_at_complete.py` (PN-23 sandbox) → `21 failed, 4 passed in 241 s`; the 4 passes are the negative paths that assert ABSENCE (bare `@`, unfocused composer, email, blur-cancels-debounce) and stay as characterization. Interface decided by the tests: `window.AtComplete = { detectToken, sortEntries, entriesFromBody, quotePath, applyInsertion, searchUrl, highlightParts, createAtComplete }`; controller deps `{ doc, host, input, readFetch, paneId, debounceMs, setTimeout, clearTimeout }`; `#at-complete` is body-level, `position: fixed`, `z-index: 24` (above the expanded layer's 23, under the toasts' 25) and follows the ONE textarea's own bounding rect — inline it hangs above the box, expanded it sits over the box's lower end. After a pick the controller dispatches one honest `input` event (the attachments.js convention), so the existing `replyInput.addEventListener("input", resizeReplyInput)` is the autogrow seam (no `onInsert` hook needed).
