# PN-01 — Primer arranque: estado bloqueado, polling con retroceso, textos honestos y Ajustes con la identidad primero

Objective: on an unpaired phone the PWA must state the truth (locked ≠ offline), back its polls off while locked, and put identity first in Ajustes. Branch `feat/pn-01-first-run` · worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-01-first-run` · delivery strategy: work-unit commits on the branch (no push/merge) · test runner: `node --test tests/js/` (JS), `uv run --extra dev python -m pytest` (Python), browser harnesses in separate processes.

Allowed edit surfaces (brief): `hosts/herdr/brain/src/herdr_brain/static/app.js`, `pairing.js`, `index.html`, `settings.js`, `static/i18n/`, `tests/js/`, `tests/browser/`, `tests/browser/test_karaoke_harness.py`, this doc. `push.js` is NOT on the surface (see Log L3 for how S3's "push status" is honored without it).

Invariants (brief, verbatim scope): reuse `maybeOfferPairing`, `openSettings`, `readFetch` and the existing poll timers; do not add a parallel state machine. All user-facing text goes through `t()` / `data-i18n`; never hard-code a Spanish literal. When hiding raw turn text in `#conversation .turn.has-rendered`, use a direct-child selector (`> span:not(.who)`), never a descendant selector. Do not add boot-time network fetches; if one is unavoidable, register its default route in `tests/browser/conftest.py`.

## Specs

- **S1 — Locked state.** With an unpaired device the header shows an explicit "blocked: pair this device" state (and a distinct "no network" state), never "conectando…" forever. A JS test pins the label transitions (boot → locked, boot → no network, locked → paired).
- **S2 — Poll back-off.** While the device is locked, non-essential polls back off (exponential or paused) after repeated 403s and return to the normal cadence once paired. A JS test pins the cadence.
- **S3 — Honest copy.** A 403 "dispositivo no emparejado" is never shown as "sin conexión": quotas, host load, themes, reply toasts and push status state the real cause. `es` and `en` in sync.
- **S4 — Identity first.** Ajustes puts identity first (pairing and push at the top, in sections); after a pairing offer the pairing form is in view (`scrollIntoView`) and the code input has focus. Measured in a browser harness at 390×844: the pairing card and its submit button are visible without scrolling (`boundingClientRect` assertion).
- **S5 — No regression when paired.** Existing JS and browser tests stay green; `EXPECTED_DIGESTS` re-pinned.

Risk (brief): `Risk: item 3 (the poll cadence and 403 handling are shared client code other flows use)` — add the differential tests for the paired path. No independent data or contract changes.

## Tasks

- T1 — S1+S2 — inline — header state machine (`@header-state-pure` block) + lock back-off (`@lock-backoff-pure` block), wiring in `markPollError`/`noteServerReachable`/`renderHerd`/`onPaired`/`refreshState`; tests `tests/js/header-state.test.js` (10), `tests/js/lock-backoff.test.js` (7); differential: paired path (ok resets, cadence untouched when never locked). Commit: `6811b9b`
- T2 — S3 — inline — `settings.js` status cards + themes classify the 403 (locked copy, not offline); `app.js` reply/permission/holds toasts through `t()` with locked variants; i18n keys `es`/`en` in sync; tests RED→GREEN in `tests/js/status-cards.test.js` (+3), `tests/js/themes-card.test.js` (+2). Commit: `4f1f8ad`
- T3 — S4 — inline — `index.html`: identity section (pairing + push) first, sections with `data-i18n` titles + `.s-section-title` CSS; `pairing.js`: offer reveals the form (`scrollIntoView`) + focuses `.pair-code`; `tests/js/pairing.test.js` (+3, RED→GREEN); browser harness `tests/browser/test_pn01_identity_first.py` (2 tests; RED on the old order proven via `git stash` run: 1 failed / 1 passed pre-T3, 2 passed after); `EXPECTED_DIGESTS` re-pinned (6 files). Commit: `ce1064f`
- T4 — S5 — inline — full verification run (observed results below); doc closed. Commit: (this doc commit)
- V — independent verifier — NOT spawned in this tab per fleet dossier; lead dispatches verification. Status: **verifier pending**.

## Log

- L1 (2026-12-11, verbatim): «El operador aprobó el roadmap y la oleada 1 el 2026-12-11: los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningún plan en esta pestaña.»
- L2 (2026-12-11): Environment set: `cd hosts/herdr/brain && uv sync --extra dev` succeeded in this worktree. Scratch stays outside the worktree (browser harness artifact dirs go to the pytest tmp path).
- L3 (2026-12-11, decision): S3's "push status states the real cause" is honored WITHOUT editing `push.js` (not on the allowed surface): `pushUI.render()` is only ever called from a successful `GET /push/key` (`refresh()`, push.js:134-163; the only caller is `openSettings` → `pushUI.refresh()`, app.js:839). On a 403 the card never paints, `#push-box` stays empty, and no "sin conexión" copy exists in the push path (`push.test_failed` fires only on transport rejection — genuinely offline; `push.enable_failed` surfaces the server detail). The real cause is stated by the pairing card (pairing.js, on-surface) now first in the Identidad section. If the lead wants an in-card locked line, that is a one-file `push.js` ask outside this surface — reported, not done here.
- L4 (2026-12-11, verification evidence, all observed):
  - `node --test tests/js/header-state.test.js tests/js/lock-backoff.test.js` → RED first (2 files failing, pure blocks missing), then 17 pass.
  - `node --test tests/js/pairing.test.js` → RED first (2 offer tests failing), then 25 pass.
  - `node --test tests/js/status-cards.test.js tests/js/themes-card.test.js` → RED first (3 locked-copy tests failing), then 59 pass.
  - `node --test tests/js/` → 952 pass, 0 fail (baseline 944 + 8 new).
  - `uv run --extra dev python -m pytest tests/browser/test_pn01_identity_first.py` → 2 passed in 6.67 s. Sensitivity check: with T3 stashed (old sheet order, no reveal) the same file ran 1 failed / 1 passed; stash popped, changes intact.
  - `uv run --extra dev python -m pytest tests/browser/test_karaoke_harness.py` → 12 passed in 15.10 s (digest re-pin verified).
  - `uv run --extra dev python -m pytest tests/browser/test_pairing_recovery.py` → 2 passed in 4.97 s.
  - `uv run --extra dev python -m pytest tests/browser/test_status_cards.py tests/browser/test_push_card.py` → 15 passed in 20.48 s.
  - `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e` → 5466 passed, 1 warning in 225.48 s (baseline exact: 5466 passed, 1 warning).
  - `uv run --extra dev ruff check` not applicable (no Python source changed; browser test file not linted by project config — CI lint covers engine/ only).
- L5 (2026-12-11, S1/S2 wiring note): the S1 offline verdict uses the SAME ≥2-consecutive-failure threshold as the existing offline banner (no jumpy single-drop flips); a 403 keeps the header locked even if later transport failures arrive (the 403 proved the server answers). S2's gate lives inside `refreshState` so every beat caller (boot, SSE ann, selectAgent, onPaired) passes through it; the poller keeps its normal arm — only fetches pause — and `onPaired` clears the gate immediately.
- L6 (2026-12-11, known gaps): (1) verifier pending — lead dispatches; (2) `push.js` in-card locked line out of surface (see L3); (3) the 1 s tick's send-tracking receipts poll (`tickSendTracking`) is not gated by the lock back-off — it has its own cadence gate in send-track.js and was left untouched to keep the unit bounded; (~40/min console-403 noise drops to ≈6/min from the gated beat alone).
