# POST-06B — UI PWA del multiselect Claude Code v2.1.328

Objective: make the PWA's multiselect card honest for the REAL Claude
Code v2.1.328 dialog: the `[✔]` marks follow the agent's rendered state
on same-fingerprint re-reads (the v2 fingerprint is deliberately
invariant under box flips, POST-06 S6), taps stay local (no wire per
tap), the submit rides the existing `{choices}` choreography, and the
unnumbered Submit walk-row stops looking like a checkbox. Roadmap row
(verbatim): «Fix multiselect Claude Code v2.1.328 en PWA *(clic en
opción + sincronizar `[✔]` desde agente, `app.js:3952`)*». Branch
`fix/post-06b-claude-multi-ui` (base `main` @ `3db4e48`). Delivery:
work-unit commits on the branch (no push/PR/merge). Test runner: C4 —
JS `node --test tests/js/`; browser `uv run --extra dev python -m
pytest tests/browser`; procesos separados desde `hosts/herdr/brain/`.

## Specs

- S1 (a): a tap toggles the box locally in the PWA (no wire per tap);
  the selection reaches the agent ONLY on Submit through the existing
  `{choices}` choreography (server sends digit k per option, verified
  re-read per key, walk to Submit + Enter — POST-06 contract).
- S2 (b): the marks shown in the PWA follow the agent's rendered state
  on same-fingerprint re-reads (per-box merge: untouched boxes follow
  the agent, locally-edited boxes keep their mark until the submit
  resolves), including after a repaint.
- S3 (c): Submit sends the right input: exactly
  `{pane_id, fingerprint, choices}` to POST /pane/dialog/answer.
- S4 (d): single-select and numbered dialogs keep working (regression
  tests green).
- S5 (e): C2 — any byte change in `static/` (except `sw.js`) re-pins
  its SHA-256 in `EXPECTED_DIGESTS`
  (`tests/browser/test_karaoke_harness.py`).
- S6 (f): C3 respected — no new fetches; the sync rides the existing
  poll; browser harnesses stay fail-closed.
- S7: the Submit walk-row (option with `checked: null`) is rendered as
  a DISABLED row in the multiselect card (not a checkbox-lookalike);
  the PWA's own «Enviar selección» button is the commit affordance.
- S8: Toggle-per-tap (Plan B — a tap immediately sends the toggle to
  the agent) is explicitly OUT of scope: it needs a server toggle-only
  endpoint (tools.py/server.py — outside this milestone's owned zone).
  Noted as a possible follow-up, NOT work of this milestone.
- S9 (assumption, marked): locally-edited boxes trust the LOCAL mark
  until the submit resolves even if the agent flips the same box in
  between (per-box merge tradeoff approved with Plan A).

## Tasks

- T0 (docs): this document; decision recorded before implementing.
  Route: inline. Commit: `1b81ffc`. ✅
- T1 (S2, S9): marks follow the agent on same-fingerprint re-reads.
  Pure `sync`/`settle` on the selection model (dialogs.js) + app.js
  wiring on the `identity === lastDialogIdentity` path (+ `settle()`
  on a resolved submit). JS unit tests: RED observed (3 failed /
  50 passed — `model.sync is not a function`), GREEN 53/53; bite
  checks: mutant «sync ignores pending edits» → 1 fail, mutant «sync
  never adopts» → 2 fail, both reverted uncommitted. Browser: the
  investigation RED probe
  (`test_multiselect_marks_follow_the_agent_repaint`, observed
  pre-implementation: aria-pressed stuck "false") + the per-box merge
  DOM test turned GREEN (9/9). Route: inline. Commit: `409a255`. ✅
- T2 (S7, S1, S3, S4): disabled walk-row rendering (RED observed:
  `test_multiselect_walk_row_renders_disabled` failed enabled → GREEN
  11/11) + regression guards: tap posts nothing and submit posts the
  exact `{pane_id, fingerprint, choices}` (pin passed on current
  behavior; bite: per-tap-POST mutant in `toggleDialogChoice` → guard
  FAILED, reverted uncommitted); single-select siblings stayed green.
  Route: inline. Commit: `e7807f8`. ✅
- T3 (S5, S6): `EXPECTED_DIGESTS` re-pinned for `/app.js`
  (`8de44533…849dfbbe`) and `/dialogs.js`
  (`cce8801d…801725c27`). Suites (C4, separate processes):
  JS `node --test tests/js/` → **923 passed / 0 failed** (base was
  920 + 3 new). Browser in 6 chunks → **514 passed, 1 pre-existing
  environmental failure**
  (`test_live_engine.py::test_socket_failure_falls_back_to_servidor_with_banner`
  — verified failing IDENTICALLY on base `3db4e48` in a scratch
  worktree; socket/env-dependent, follow-up out of this milestone's
  scope). No brain-side ruff (ruff is engine tooling). Route: inline.
  Commit: `be4876c`. ✅
- T4: independent verifier dispatched by the LEAD; this tab reported
  `blocker` (fleet convention = verifier required) when green and
  committed. Verdict received: **multiselect-v PASS S1-S9** (see the
  verification section below); recorded in a docs-only commit
  (ver L5), then reported `done`. ✅

## Log

- L1 (2026-12-08, verbatim origin): fleet dossier `multiselect.md`
  (milestone POST-06B of roadmap `parity-post`, type `bug`): own the
  task end to end in this tab — investigate read-only inside the
  worktree, present the plan, WAIT for the operator's approval before
  implementing; owned zone: `static/app.js`, `static/dialogs.js`,
  `tests/js/`, `tests/browser/` (incl. `test_karaoke_harness.py` for
  the C2 re-pin) and this doc; backend (`server.py`, `tools.py`,
  `access.py`, `pairing.py`, `dialogs/adapters/`, `sw.js`, engine),
  `odd/roadmaps/parity-post/ROADMAP.md`, merge/push/PR: prohibited.
- L2 (2026-12-08): investigation findings — RC1: the plain card
  repaints only when `paneId|fingerprint` changes
  (`static/app.js:4103-4110`; `app.js:3952` on 2026-11-29 was exactly
  this gate, `git show 073cdb3`), but the v2.1.328 fingerprint is
  invariant under box flips by design (POST-06 S6,
  `test_the_fingerprint_ignores_its_own_choreography`) → the marks
  never re-sync. RC2: there is NO server toggle-only endpoint
  (`tools.py`: `{choices}` always commits; `{option}` is the
  single-select commit path) → acceptance (a) as originally drafted
  needs backend work outside the owned zone. RED probe observed:
  `tests/browser/test_dialog_buttons.py::test_multiselect_marks_follow_the_agent_repaint`
  fails as predicted (agent flips Engine, PWA stays `aria-pressed=
  "false"`); the 7 sibling dialog-button tests stay green. Plan
  presented in this tab.
- L3 (2026-12-08, operator decision verbatim): «Plan A: solo PWA
  (Recomendado)» — approved as proposed. Adjusted acceptance recorded
  in S1-S9; backend stays untouched; if a backend change ever looks
  required again: STOP and report blocker. T0 executed (this doc).
- L4 (2026-12-08): implementation evidence — WU1 `409a255`
  (sync/settle + same-identity repaint; JS RED→GREEN 3 fails → 53/53;
  two bite mutants failed as expected; browser RED probe → GREEN),
  WU2 `e7807f8` (disabled walk-row RED→GREEN + tap/submit guards with
  bite mutant). WU3: digests re-pinned; JS 923/923; browser 514/515
  with ONE pre-existing env failure proven identical on base
  `3db4e48` (test_live_engine socket fallback; scratch worktree
  differential). Worktree left clean on
  `fix/post-06b-claude-multi-ui`; no push/PR/merge; ROADMAP.md
   untouched; backend untouched (Plan A held). Reported `blocker`
   (verifier required) to the lead with branch, SHAs and gaps.
- L5 (2026-12-08): independent verifier multiselect-v verdict **PASS
  S1-S9** (read-only on `be4876c`), relayed by the lead. Recorded in
  the verification section above in one docs-only commit (authorized
  by the lead: docs only, no code/test changes, no merge/push,
  ROADMAP.md untouched); advisories recorded as known gaps. Reported
  `done` with the new SHA.

## Verificación independiente (multiselect-v, 2026-12-08)

Verdict del verificador independiente (read-only sobre `be4876c`):
**PASS**. Evidencia observada, verbatim del informe del lead:

- S1 PASS - read app.js:4530 toggleDialogChoice (local, no fetch) +
  browser tap-posts-nothing guard (2 taps -> 0 POSTs) -> 11/11;
  tools/server/access/adapters: 0 diff
- S2 PASS - 8 own node probes (mktemp) on dialogs.js sync/settle:
  edited-box merge, settle-adopts-agent, no cross-dialog leak,
  null-row never adopted, double-tap revert - ALL HELD; browser
  repaint tests green
- S3 PASS - choicesPayload == {pane_id,fingerprint,choices}
  (dialogs.js:150); browser test pins exact POST body
- S4 PASS - js 923 pass/0 fail; single-select digit tests green
- S5 PASS - independent sha256 recompute: 23/23 EXPECTED_DIGESTS
  match disk (app.js 8de44533..., dialogs.js cce8801d... re-pinned);
  harness 12/12
- S6 PASS - diff adds zero fetch/readFetch/writeFetch; fail-closed
  asserts held in every browser run
- S7 PASS - app.js:4127 walk-row disabled; Playwright to_be_disabled
  + aria-pressed null; other rows enabled
- S8 PASS - 0 server files in diff
- S9 PASS - doc S9 documents per-box-merge assumption; code matches
  (sync skips edited; settle only on ok, app.js:4579)
- BASE FAILURE: confirmed pre-existing (same test/assertion
  test_live_engine.py:73 fails on base 3db4e48 in detached scratch
  worktree)
- DIGESTS: 23/23 match | PROBES: 8/8 held
- SUITES: js 923/0; browser separate processes: 515 passed,
  6 skipped, 1 failed (the pre-existing env test). Worker said 514 -
  counting delta only.

### Gaps conocidos (advertencias no bloqueantes, NO son trabajo)

1. T3 del Log decía «Commit: WU3» sin el SHA — corregido en este
   commit a `be4876c`.
2. `EXPECTED_DIGESTS` sólo fija las rutas servidas en el boot; 11
   archivos estáticos on-demand quedan sin pin (preexistente, sin
   cambios en este hito).
3. La guardia anti doble-submit/tap en vuelo queda sostenida por el
   guard síncrono `dialogBusy` (app.js:4533/4544), verificado por
   lectura de código, no por un probe con retardo real.
