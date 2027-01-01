# P132-43 — Tarjetas V2 (diff, estado, thinking fold) en `#history-turns`
Branch `feat/p132-43-toolcards-v2` (base `1f3194e7`) · delivery `feature-branch-chain` (work-unit commits; the lead integrates — no push/PR/merge by this worker) · runner: `node --test tests/js/` + `./.venv/bin/python -m pytest` inside a PN-23 `SANDBOX`.
Specs: `odd/roadmaps/parity-132/briefs/P132-43.md` (main checkout, read-only) + fleet dossier `parity-132/p132-toolcards`. RDD switch: off (clone_local) — ordinary checks only.

## Specs

Quote sources: `S*` = brief acceptance criteria (verbatim, Spanish); `D*` = dossier `S1`–`S5` detail lines (verbatim, English).

- **S1:** (Playwright) tarjeta Edit con contadores `+N/−M` y filas diff por signo, plegada por defecto (`aria-expanded="false"`), objetivo táctil `>= 44px`.
  - D-S1: `S1`: Edit card with `+N/−M` counters, status badge (`running`/`ok`/`failed`/`denied`), sign-tinted diff rows (`diff-add`/`diff-del`/`diff-ctx`), collapsed by default (`aria-expanded="false"`), tap target `>= 44px`.
  - Checks: Node (`tests/js/toolcards.test.js`) counters from `added`/`removed` with sign-count fallback, status map (`done` → `ok`), row classes; Playwright (`tests/browser/test_toolcards.py`) at `390x844` and `1280x800`: `aria-expanded="false"`, `bounding_box().height >= 44`, counters `+3`/`−1`, rows by sign after tap.
- **S2:** bloque `thinking` como Disclosure plegable por defecto (`aria-expanded="false"`, `>= 44px`).
  - D-S2: `S2`: `thinking` part as collapsible Disclosure (`aria-expanded="false"`, `>= 44px`). Include `data-part-kind="task"` / `data-agent-id` hook on task cards so `P132-49` can wire `SubagentSheet` cleanly!
  - Checks: Node + Playwright disclosure; task hook: `data-part-kind="task"` for a `tool` part named `Task`/`Agent` (or a future `kind: "task"`), `data-agent-id` only when the part carries one.
- **S3:** las tarjetas viven FUERA de `.reader-content` y `readableReplay` no cambia (karaoke intacto, test Node + Playwright).
  - D-S3: `S3`: Cards live strictly OUTSIDE `.reader-content` (sibling `.hturn-cards` of `.ht-text` inside `.hturn`) and `readableReplay` output is 100% unchanged (karaoke intact, verified in Node + Playwright!).
  - Checks: Node — `reader.readableReplay` over `.reader-content` (and over the whole `.hturn`, cards collapsed) is deep-equal with and without `.hturn-cards`; Playwright — structural pin (direct child of `.hturn`, not inside `.reader-content`) + in-page replay differential.
- **S4:** búsqueda (`find`) sobre `.ht-text` sigue funcionando con tarjetas montadas.
  - Checks: Playwright — with cards mounted, `#history-find` yields `n de n`, `mark.current` paints inside `.ht-text`, cards untouched.
- **S5:** turno sin `parts` → rendering byte-idéntico al actual (sin `.hturn-cards`).
  - D-S5: `S5`: Turn without `parts` (or empty `parts`) renders byte-identically to current behavior (zero `.hturn-cards` node added!).
  - Checks: Node — `renderCards(undefined|null|{}|[text-only])` → `null`; Playwright — plain turn `outerHTML` pinned against the base-commit bytes (differential run on a `mktemp -d` copy of `1f3194e7`).

Scope notes (from the brief; assumptions marked):
- New pure module `static/toolcards.js` (`window.ToolCards`): `renderCard(part, opts)` / `renderCards(parts, opts)`; `createElement` + `textContent` ONLY (zero `innerHTML`); never `data-sent-idx` on a card node.
- Mount in `buildHistoryTurn` only when a card is produced: `.hturn-cards` is a sibling of `.ht-text`, direct child of `.hturn`, appended before any `.reader-content`.
- Registration: `<script src="/toolcards.js">` (before `/cockpit.js`, hence before `/attachments.js` adjacency pin), `sw.js` `SHELL_ASSETS` only, `server.py` one `_VERSIONED_REFS` line, `pwa_static.py`, `EXPECTED_DIGESTS` re-pin.
- CSS: new rules only under `#history-turns .hturn-cards…` / `.tcard…`; tokens `var(--panel)`, `var(--line)`, `var(--chip-bg)`, `var(--muted)`, `var(--accent)`, `var(--danger)`, `var(--warn)`, `var(--oc-green)`; zero new `var(--panel-2`; `#conversation .turn.has-rendered > span:not(.who)` untouched.
- i18n: identical `toolcards.*` key set in `es.js` and `en.js`.
- Assumption A1: the served schema (`history_view._PART_STATUSES`) uses `done`; the badge shows `ok` per D-S1 (`data-status="ok"`).
- Assumption A2: `_PART_STRING_KEYS` carries no agent id today, so `data-agent-id` is set only when a part provides `agent_id` (forward hook for P132-49).
- Assumption A3: `text` parts never produce a card (their text already renders in the turn).
- Out of scope: glance/conversation cards, SubagentSheet (P132-49), any server payload change, `tests/browser/conftest.py`, `ROADMAP.md`.

## Tasks

- T1 · S1–S5 · inline · DONE — RED tests `tests/js/toolcards.test.js` + `tests/browser/test_toolcards.py` + this document · commit C1 `bb9e02e7`
- T2 · S1, S2, S3, S4, S5 · inline · DONE — pure module `static/toolcards.js` + registration (script tag, `sw.js` `SHELL_ASSETS`, `server.py` `_VERSIONED_REFS` 1 line, `pwa_static.py`) + mount in `buildHistoryTurn`, `.hturn-cards`/`.tcard` CSS, `toolcards.*` i18n, digest re-pins · commit C2 (this commit; SHA in the mirror and the `done` report). T2 and T3 of the first plan merged: the module alone is not a coherent behavior and would leave the JS suite red for one commit.
- T3 · S1–S5 · delegated (verification trigger: Risk item 5) · independent read-only verifier over this whole document, baseline `1f3194e7` + `done` report

Routes: all writing inline — one coherent behavior (module + its tests + wiring), no parallel independent units, context backstop not reached. T3 is the single independent verification.

Risk (C2): item 5 (sw.js `SHELL_ASSETS` precache + build stamp of a new shell module: a bare or unstamped ref would serve a stale module under the cache-first worker; guarded by `test_index_stamps_every_local_ref_from_source`, `tests/js/sw-cache.test.js` and the `EXPECTED_DIGESTS` re-pin).

## Log

- L1 (2026-12-19, operator): approved `parity-132` and all 28 defaults (`Q1–Q28`) — `_COMMON.md`: "the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab."
- L2 (2027-01-01, lead dispatch `[herdr-fleet parity-132 -> p132-toolcards]`, verbatim): "# Task: P132-43 — Tarjetas V2 (diff, estado, thinking fold) en `#history-turns`" — "You are implementing **P132-43** in Lane S (`static/` + 1-line `_VERSIONED_REFS` in `server.py` — Lane B is explicitly FREE and released to you ONLY for that 1 line!). ZERO edits to `tests/browser/conftest.py`, `ROADMAP.md`, or the main checkout `/home/bruno/Code/personal/agent-tts`." Standing authorizations: local edits, tests in PN-23 sandbox, local commits on `feat/p132-43-toolcards-v2`; NO merge, NO push, NO restarting `herdr-brain.service`.
- L3 (2027-01-01, exploration): served part schema confirmed in `history_view._parts_payload` (`kind` ∈ text/thinking/tool; `name`/`summary`/`path`/`text` masked+capped; `status` ∈ running/done/failed/denied; `added`/`removed` ints; `lines[{sign: +|-|ctx, text}]` capped at 32 with `truncated`/`total_lines`). `buildHistoryTurn` (`cockpit.js:1888`) appends `.ht-role` + `.ht-text`; `paintHistoryCard` appends `.reader-content` later; find paints only inside `.ht-text` (`cockpit.js:2008`). `reader.readableReplay` skips `button`, `hidden`, `aria-hidden="true"` (`reader.js:195`). Harness digests = sha256 of on-disk bytes (`test_karaoke_harness.py:520` pins `set(EXPECTED_DIGESTS) == served_on_disk`). Fleet roster has no `verify` worker → T4 runs inside this session.
- L4 (2027-01-01, decisions): delivery `feature-branch-chain` (forecast ≈1150 authored lines; this worker cannot push, so `stacked-to-main` is not an available option — lead integrates). Status badge shows `ok` for server `done` (D-S1). Tap target proven by CSS `min-height: 44px` on `.tcard-toggle` measured via `bounding_box()`.
- L5 (2027-01-01, RED observed, before any source edit): `node --test tests/js/toolcards.test.js` → 1 failed (module absent); `pytest tests/browser/test_toolcards.py` → 9 failed in 63.98 s. S5 differential captured on the unmodified base statics (`1f3194e7` + only the new tests): `BASE_ROW_HTML` matched every plain row byte for byte; the only S5 failure was `typeof window.ToolCards === "undefined"`. Commit C1 `bb9e02e7`.
- L6 (2027-01-01, GREEN): module (textContent only; `displayStatus` done→ok; `diffCounts` served counters, else rows by sign; task hook `Task`/`Agent` → `data-part-kind="task"`, `data-agent-id` only when served), `buildHistoryTurn` mounts `.hturn-cards` only when a card exists, CSS scoped `#history-turns …` with the 44 px floor, 8 `toolcards.*` keys per locale, registration in index.html (before `/cockpit.js`), sw.js, server.py (+1 line), pwa_static.py, digests re-pinned (`/`, `/cockpit.js`, both i18n, `/toolcards.js`). Plan change: the module and its mount land in ONE green commit C2 (a registered-but-unused module is not a coherent behavior and leaves the suite red). Test fixes along the way were harness-side only: fake DOM `querySelectorAll`/text-node filtering, the server.py pin's closing quote, and the S3 expectation (a replay from sentence 0 reads everything after the anchor: "renderizada segura").
- L7 (2027-01-01, verification, PN-23 sandbox): `node --test tests/js/` → 1617 passed, 0 failed. `pytest tests/test_server.py -k stamp` → 3 passed. `pytest tests/browser/test_toolcards.py tests/browser/test_history_view.py tests/browser/test_karaoke_harness.py` → 35 passed (9 + 25 + 1). `pytest tests/browser/test_pins_ui.py tests/browser/test_pathlinks_ui.py` → 35 passed. `pytest tests/browser/test_pwa_shell.py` → passed. Full Unit/API (`tests/ --ignore=browser --ignore=e2e --ignore=mux live`) → 7758 passed, 2 skipped, 0 failed in 282.90 s.
- L8 (2027-01-01, differential + advisory): `buildHistoryTurn` is shared by the pins and pathlinks UIs; both browser suites are green with cards mounted, and S5 pins the exact base rows. `tests/browser/test_pn22_differential.py` fails (`test_base_tree_is_materialisable`, `test_candidate_dom_and_requests_match_base`): its hard-coded `BASE_REV = "50c1efb"` predates `attachments.js` (added in `5b4f7ee3`), so `git show` exits 128 — reproducible on the base, test file unchanged vs `1f3194e7`; outside this surface, reported to the lead as a follow-up.
