# P132-49 — SubagentSheet UI con poll condicionado (roadmap parity-132, U9)

Objective: `static/subagents.js` (`window.SubagentSheet`) opens a bottom sheet from the task
cards in `#history-turns` (P132-43) to read a subagent's prompt, steps and report on demand,
polling every 2 s ONLY while the sheet is open and the subagent is running.
Branch `feat/p132-49-subagent-sheet` (base `main` @ `2d78060f`), worktree
`/home/bruno/Code/personal/agent-tts-worktrees/p132-49-subagent-sheet`.
Delivery: one feature branch with work-unit commits (fleet parity-132 convention — the lead
integrates; no push/PR from this tab; the chain strategy is not applicable here).
Test runner: `node --test tests/js/` and `./.venv/bin/python -m pytest …` from
`hosts/herdr/brain`, every brain command inside a short PN-23 `SANDBOX` (`mktemp -d /tmp/p132-XXXXXX`
+ `trap 'rm -rf "${SANDBOX:?}"' EXIT`, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`).

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-49.md` (Acceptance Criteria), with the
brief's Goal detail and the fleet dossier's wording kept verbatim under each one.

- **S1:** (Playwright) tap en tarjeta `task` → abre sheet con prompt plegable y pasos (cero peticiones en boot, `blocked_requests` limpio).
  - Brief: "tapping a task card (`[data-part-kind="task"]` / `data-agent-id` from `P132-43`) opens the SubagentSheet, fetches `GET /history/{pane_id}/subagent/{agent_id}` (or lists via `GET /history/{pane_id}/subagents` when needed) with `authHeaders()` — **ZERO boot-time HTTP requests** (`blocked_requests` clean!). Note from `P132-43`: verify `history_view.py` `_PART_STRING_KEYS` passes through validated `agent_id` on task parts (additive, masked/validated) so task cards carry `data-agent-id` end-to-end! Displays collapsible prompt (`>= 44px`), step list (reusing `ToolCards.renderCard` or safe mini cards), status badge, and report."
  - Dossier: "**S1:** tap en tarjeta `task` abre el sheet con prompt plegable (`>= 44px`), pasos (reusando `ToolCards` o tarjetas seguras), badge de estado y reporte. CERO peticiones HTTP en boot (`blocked_requests` limpio)."
  - Scope: additive only. The served `agent_id` appears only on a tool part whose raw `agent_id` is the subagent id shape (`^a[0-9a-f]{6,32}$`, the same validator `subagents.py` uses) — never on text/thinking parts, never any other string a store puts there (a raw `kind:"task"` is not a schema kind: it degrades to `text` as before and carries nothing).
  - Checks: `tests/js/subagents.test.js` (controller S1, decorate, wiring pins), `tests/browser/test_subagent_sheet.py` (S1), `tests/test_history_view.py` (`agent_id` pass-through + characterization of parts without it).
- **S2:** poll cada 2 s SOLO mientras está abierto y `status === "running"`; `clearInterval` inmediato al cerrar o pasar a estado terminal (assert de llamadas).
  - Brief: "starts a `2000 ms` `setInterval` **ONLY** while the sheet is open AND `status === "running"`. Closing the sheet (button, backdrop, Escape) OR status becoming terminal (`finished`/`failed`/etc.) MUST call `clearInterval` immediately — **0 further poll requests after close or terminal status** (assert call counts in Node + Playwright!)."
  - Checks: Node controller with a fake timer (interval handle, `clearInterval` count, http call counts); Playwright counts real requests over the 2 s cadence.
- **S3:** cambio de pane descarta estado, detiene poll y descarta respuestas en vuelo del pane anterior.
  - Brief: "switching active pane immediately closes/discards sheet state, stops any active interval, and ignores any in-flight response from the old pane (epoch/paneId guard!)."
  - Checks: Node (epoch guard with an unresolved promise, re-open on another pane, self-heal when `paneOf()` moves without the hook); Playwright (pane switch through the 5 s `/herd` poll moving the focused pane — the header picker sits under the open sheet — with a parked in-flight poll).
- **S4:** pasos/prompt/reporte pintados con `textContent` (0 nodos HTML inyectados) + karaoke del turno padre intacto.
  - Brief: "all steps, prompt, and report rendered strictly via `textContent` (ZERO `innerHTML` sinks!); parent turn's `.reader-content` and `readableReplay` remain 100% untouched!"
  - Dossier: "**S4:** prompt, pasos y reporte renderizados estrictamente con `textContent` (0 nodos HTML inyectados, 0 sinks `innerHTML`), y karaoke / `.reader-content` del turno padre 100% intactos."
  - Checks: source pin (no HTML sink in `subagents.js`), fake-document render with hostile strings, Playwright hostile-string render + `.reader-content` byte identity before/after.

Registration and pins (brief "Registration, CSS pins & Digests"): `/subagents.js` in `static/index.html`
(before `/attachments.js`, which `attachments.test.js` pins immediately before `/app.js`), in
`static/sw.js` `SHELL_ASSETS` (zero credentials), in `tests/browser/pwa_static.py`, in `server.py`
(ONLY the 1-line `_VERSIONED_REFS` entry), and `EXPECTED_DIGESTS` re-pinned in
`tests/browser/test_karaoke_harness.py`. Never a new `var(--panel-2` occurrence in `index.html`
(`static-css-pins.test.js` pins exactly 9); `cockpit.js` keeps its single-line `var api = { … };`
(`pn22-modules.test.js`); direct-child `#conversation .turn.has-rendered > span:not(.who)`,
`#call-drawer` and karaoke untouched; every button `>= 44px` at `390×844`.

Real backend contract (read in this worktree, P132-48): `GET /history/{pane_id}/subagents` →
`{pane_id, subagents: [{agent_id, description, status, started_at}]}`;
`GET /history/{pane_id}/subagent/{agent_id}` → `{pane_id, agent_id, status, prompt,
prompt_truncated, steps[{kind: text|thinking|user|tool, text?, name?, input?, result?, is_error?,
matched?, truncated}], steps_truncated, steps_omitted, report, report_truncated, skipped_lines}`.
`status` is one of `running | finished | stale` (`subagents.py`): anything but `running` is terminal.

Assumptions (marked as such): (a) the P132-43 toggle is a `<button>` that stops propagation and
spans the whole card, so the sheet needs its own `>= 44px` entry button inside the task card;
(b) no transcript builder puts `agent_id` on a part today, so a task card without `data-agent-id`
opens the sheet on the pane's subagent LIST and the operator picks one — the brief's "or lists via
`GET /history/{pane_id}/subagents` when needed".

## Tasks

- T1 — S1..S4 · route: inline · task doc + RED tests (`tests/js/subagents.test.js`,
  `tests/browser/test_subagent_sheet.py`, `tests/test_history_view.py`) · status: done (RED
  observed, see L4) · commit: 421525e7.
- T2 — S1 · route: inline · `history_view.py` additive `agent_id` pass-through (validated shape,
  tool parts only) + Python test GREEN · Risk: none (adds an optional field) · status: done ·
  commit: d0f85587.
- T3 — S1..S4 · route: inline · `static/subagents.js` (pure controller + sheet), cockpit wiring
  (`decorate` in `buildHistoryTurn`, delegated tap, `historyPaneChanged` hook), `index.html`
  markup + CSS, `i18n/{es,en}.js` · Risk: none · status: done · commit: e0e72935.
- T4 — S1 · route: inline · registration in the 4 sites + `EXPECTED_DIGESTS` re-pin ·
  Risk: item 3 (sw.js precache list + served index: a wrong entry breaks the offline shell) ·
  status: done (independent verifier: pending — the lead dispatches it, per the dossier) ·
  commit: e0e72935.
- T5 — S1..S4 · route: inline · verification (Node, pytest focused, Playwright quartet, full
  Unit/API to a sandbox log) + record the outcome · status: done · commit: e0e72935 / 0cc48513.

Route note: one unit of behaviour (module, wiring and its tests share one contract), no writer
reason (no parallel independent units; context backstop not reached) — written inline.

## Log

- L1 (2026-12-19) — Operator approved `parity-132` and all 28 defaults (`Q1–Q28`): "ejecuta
  directamente investigación, ODD (RED→GREEN), implementación, verificación y commits en tu rama
  sin pedir aprobación de plan en tu pestaña. Si surge una ambigüedad real de producto, reporta
  `--kind question`."
- L2 (2027-01-01) — Fleet task (herdr-fleet parity-132 -> p132-subagui), verbatim: "Read and
  execute your task dossier at /home/bruno/.local/state/herdr-fleet/parity-132/dossiers/p132-subagui.md
  (P132-49 SubagentSheet UI in /home/bruno/Code/personal/agent-tts-worktrees/p132-49-subagent-sheet on
  branch feat/p132-49-subagent-sheet). Commit odd/tasks/p132-49-subagent-sheet.md + RED tests early,
  keep full-suite stdout compact via sandbox log file, and when done report via: herdr-fleet report
  parity-132 p132-subagui --token … --kind done "<summary>"".
- L3 (2027-01-01) — Exploration (read-only): base `2d78060f`, clean tree. Backend contract read in
  `server.py` (`/history/{pane_id}/subagents`, `/history/{pane_id}/subagent/{agent_id}`) and
  `subagents.py` (statuses running|finished|stale). `history_view._PART_STRING_KEYS = ("name",
  "summary", "path")` — no `agent_id` served; no builder in `src/` sets one (forward hook). The
  P132-43 card toggle is a propagation-stopping full-width `<button>`, so the sheet entry is a
  dedicated button inside the task card. No `tests/test_history_view.py` exists today (parts tests
  live in `tests/test_turn_parts.py`); the dossier names the file, so it is created here. RDD is
  off (clone_local): ordinary checks only. `tests/browser/conftest.py` cannot change: pane switch
  in Playwright goes through `#pane-picker` → `.conv-row[data-pane]` (as `test_pane_keys_races.py`).
- L4 (2027-01-01) — RED observed on the untouched base: `node --test tests/js/subagents.test.js` →
  23 tests, 0 pass, 23 fail (`Cannot find module …/static/subagents.js`);
  `pytest tests/test_history_view.py` → 5 failed, 21 passed (exactly the five pass-through
  assertions fail; the "anything off the shape is dropped" and byte-identical characterization
  cases already hold on the base); `pytest tests/browser/test_subagent_sheet.py -k s1_tap_on_task_card`
  → 1 failed in 31 s (`TimeoutError` waiting for `.tcard-open`; the boot-zero-requests assertions
  before it pass on the base). The served-part gate was tightened after writing the tests: a raw
  `kind:"task"` is not a schema kind (it degrades to `text`), so only `tool` parts may carry
  `agent_id` — the spec text above says "tool/task"; the test documents the real rule.
- L5 (2027-01-01) — T2 GREEN: `_parts_payload` serves `agent_id` only on a `tool` part and only
  when `subagents.is_valid_agent_id` accepts it (one validator for paths and cards).
  `pytest tests/test_history_view.py tests/test_turn_parts.py tests/test_history_page.py
  tests/test_subagents.py` → 141 passed; `tests/test_subagent_routes.py tests/test_server.py -k
  "subagent or history_view or stamp"` → 47 passed. `uvx ruff` on `history_view.py` reports the
  same 20 pre-existing findings as the base (none added). Differential: the 21 non-pass-through
  cases of `tests/test_history_view.py` passed on the untouched base too (L4), so no existing
  served shape changed.
- L6 (2027-01-01) — T3/T4 implemented. `static/subagents.js` in four layers: `createController`
  (DOM-free: epoch + paneId guard, one 2000 ms interval armed on the first `running` answer and
  kept across polls, `clearInterval` on close / pane change / terminal / failed read; a tick never
  stacks on an in-flight read; `stale()` drops every continuation of a closed, re-opened or moved
  sheet), `decorate` (a `button.tcard-open` appended to each task card — the P132-43 toggle is a
  full-width `<button>` that stops propagation), `render` (pure paint, createElement/textContent
  only; step expansion kept by content key across polls; closed = hidden AND empty), `create`
  (binds `#subagents-*`, close button / backdrop / Escape / retry / back / list row). Sheet
  classes are `.ss-*`: `toolcards.test.js` pins every `.tcard*` selector to `#history-turns`.
  `cockpit.js`: `SubagentSheet.decorate(cards)` after the P132-43 mount, `createSubagentSheet()`
  (seams: `readFetch`, `effectivePaneForReads`, `t`), a delegated `button.tcard-open` listener on
  `#history-turns`, and `subagentSheet.paneChanged()` as the first line after
  `resetImageViewerState()` in `historyPaneChanged()` (before its `historyModel` early return).
  Registration: script tag after `/toolcards.js` (before `/cockpit.js` and `/attachments.js`),
  `sw.js` `SHELL_ASSETS` (+`"/subagents.js"`), `server.py` `_VERSIONED_REFS` (+1 line),
  `tests/browser/pwa_static.py`; `EXPECTED_DIGESTS` re-pinned for `/`, `/cockpit.js`, both i18n
  and the new `/subagents.js`. 30 `subagents.*` keys per locale.
- L7 (2027-01-01) — Test-design corrections (tests only, no behavior change): (a) a pane switch
  while the sheet is open cannot go through `#pane-picker` — the full-height sheet and its
  backdrop intercept pointer events — so the S3 browser tests move the focused pane through the
  5 s `/herd` poll (`renderHerd` → `lastEffectivePaneSet` → `historyFollowPane()` →
  `historyPaneChanged()`), proved by the picker label; (b) the in-page fetch counter runs ahead of
  Python route handlers, so a parked route is awaited with a bounded pump; (c) the reopen test
  asks the NEW pane's detail route (the card still names the agent id); (d) the Node harness
  wraps a non-200 answer as `{__http, body}` (the payload's own `status` is the subagent's).
  One real defect surfaced by the first browser run and fixed: `render()` hid but did not empty
  the steps/prompt of a closed sheet.
- L8 (2027-01-01) — Verification (PN-23 sandbox, `./.venv/bin/python -m pytest` from
  `hosts/herdr/brain`): `node --test tests/js/` → 1641 pass, 0 fail;
  `pytest tests/test_history_view.py tests/test_server.py -k "history_view or stamp"` → 29 passed;
  Playwright quartet in its own process (`test_subagent_sheet.py test_toolcards.py
  test_history_view.py test_karaoke_harness.py`) → 47 passed in 80.58 s; full Unit/API
  (`--ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py
  --ignore=tests/test_mux_zellij_live.py`, stdout to `$SANDBOX/unit.log`) → 7784 passed, 2
  skipped, 0 failed, exit 0. `uvx ruff`: my Python test files clean; `history_view.py` and
  `test_karaoke_harness.py` carry exactly the pre-existing base findings (20 and 1). Baseline
  reference: 7758 passed before this branch (+26 = 7784). `verifier: pending` — reported to the
  lead for the independent read-only verification.
