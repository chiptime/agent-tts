# PN-17 — Launch: a retry does not duplicate the tab; opencode offered only where it can start

Branch `fix/pn-17-launch-retry` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-17-launch-retry` · Briefs `odd/roadmaps/parity-next/briefs/_COMMON.md` + `PN-17.md` · Test runner: `cd hosts/herdr/brain && python -m pytest` (isolation env per `_COMMON.md`).

## Specs

- **S1 — A retried launch is one tab.** The "Nueva sesión" sheet keeps the same `request_id` for a retry of the same launch until the outcome is known: a second tap, a double submit or a retry after a lost answer sends the same id, so the server answers from its receipt instead of opening a second tab. A new launch (the user changes the agent, the folder or the task text, or starts over) mints a new id. A confirmed answer, success or refusal, clears the hold. The request shape and the server's idempotency contract are unchanged.
- **S2 — opencode is offered only where it can start.** The sheet never offers an opencode launch the host cannot start: availability is detected the same way the launch will be performed, without creating any tab, and when it cannot start the option is absent or disabled with the reason in the page language. Every other harness keeps exactly its current behavior. Choose the simplest mechanism that reuses the existing launchable-harness probe; if the honest fix is to stop depending on the operator's shell function, say so in the milestone doc and do it only when it stays inside the surfaces below.
- **S3 — No regression.** Resume, the launch receipts, the idempotency rules and every other harness keep their current behavior, pinned by tests against the base.

## Tasks

- T1 (S1) — route: inline — DONE, commit `8be3051`. `launchRequestId` in the pure model (same-launch retry reuses the id; changed input mints fresh; malformed hold never freezes); wiring holds `newLaunchRetry`, clears on parsed success, parsed refusal and sheet close; request shape unchanged. RED observed (5 failing tests), then GREEN: `node --test tests/js/new-session.test.js` + full `node --test tests/js/` (976 pass, 0 fail). Browser proof at 390×844 in `tests/browser/test_launch_retry.py`: lost answer → retry on ONE id, ONE launch; changed task → fresh id; parsed refusal clears the hold (2 passed). `EXPECTED_DIGESTS` re-pinned.
- T2 (S2) — route: inline — DONE, commit `b1bbc36` (lead approved the surface extension for the re-pin; conditions 1-4 met, see Log L5). `session_launcher.py`: `launchable_harnesses()` = registry names minus an unstartable opencode; new `opencode_shell_launchable()` probe (`zsh -ic 'whence -w oa'`, fail-closed, `lru_cache`d, lazy — only when the list is requested —, logged once, `_run_probe_command` test seam); `resolve_launch_harness()` re-bound to `_registry_harnesses()` so acceptance/resume never move. app.js `renderNewHarnesses` retires a stale selection + re-evaluates the gate. Option shape: ABSENT (simplest per S2; mirrors the resume picker's philosophy). Honest-fix note: the operator's `oa` function stays the launch mechanism — replacing it would change the launch contract for the persistent opencode attach; the gate is the offer (see L2).
- T3 (S3) — route: inline — DONE, commit `c066f4e`. New `tests/test_launch_retry.py` (11 passed): same-id retry replays one create and the same pane id; new id launches again with the same body; refused id opens nothing and retries clean; body rides verbatim into create_session; resume receipts unchanged (shared store via `launch_receipts.launch_once`); other harnesses launch unchanged. Launch receipts already pinned in `tests/test_session_routes.py` — untouched there.
- T4 — verification — DONE (numbers below). Verifier: PENDING (the lead dispatches the independent verifier per dossier; none spawned here).

## Re-pinned pins (lead condition 1 — every changed pin named)

In `tests/test_session_harness_source.py` (authorized by the lead; the brief's glob `tests/test_session_launcher*.py` matched no file):
- `test_closed_list_is_the_registry_canonical_names` → split into `test_offered_list_is_the_registry_names_when_opencode_can_start` (injected available ⇒ offer == closed registry names, sorted) and `test_unstartable_opencode_is_absent_and_the_other_names_stay` (injected unavailable ⇒ opencode absent, every other registry name stays, sorted).
- `test_opencode_is_listed` → superseded by that pair (its assertion lives in the available-variant).
- `test_both_routes_read_the_one_seam` → `test_the_offer_moves_without_moving_acceptance`: patching the offer moves only `/session/roots`; acceptance stays registry-bound (unknown name still refused `unknown_harness`; registry-known name still accepted even when absent from the offer).
- NEW `test_resolve_follows_the_registry_not_the_offer`, `test_resolve_refuses_unknown_names_exactly_as_today`, `test_resolve_never_touches_the_probe` (laziness), `TestDefaultProbeFailsClosed` (stubbed runner: missing shell / non-zero exit / unusable output / timeout / runner error all unavailable and never raising; one run per process; usable answer available), `test_isolated_home_offer_matches_the_fake` (real default probe under the mandatory isolated HOME == injected fake(False)), route-level `test_the_sheet_offer_drops_opencode_without_moving_acceptance` and `test_resume_of_opencode_still_passes_acceptance_when_not_offered` (refusal is `unknown_session`, never `unknown_harness`).
- Kept unchanged (still true): `test_resolve_normalizes_case_and_whitespace`, `test_resolve_refuses_aliases_and_unknowns`, `test_every_listed_harness_is_accepted_by_post` (now probe-pinned True), `test_unlisted_names_are_refused_by_post` (probe-pinned False for determinism), `test_unlisted_names_are_refused_by_resume`.
In `tests/test_session_routes.py`: `test_serves_roots_harnesses_and_recents` and `test_unconfigured_degrades_to_empty_lists` now pin the probe available via the new `opencode_probe` fixture / `pin_opencode_probe` helper (closed-list assertions unchanged).
In `tests/js/new-session.test.js`: NEW `a harness that vanished from the offer retires the stale selection (PN-17 S2)`.

## Verification (isolation env sourced before every command)

- Focused: `uv run --extra dev python -m pytest tests/test_session_harness_source.py tests/test_session_routes.py tests/test_launch_retry.py tests/test_tools_create_session.py` → **180 passed**.
- Focused JS: `node --test tests/js/new-session.test.js` → **41 pass, 0 fail** (RED observed first: probe/split AttributeError + missing stale reset).
- Unit/API: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` → **5865 passed, 2 skipped, 1 warning** (175 s).
- JS once: `node --test tests/js/` → **977 pass, 0 fail**.
- Browser, own process: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python -m pytest -p no:cacheprovider tests/browser/test_launch_retry.py tests/browser/test_karaoke_harness.py` → **14 passed** (includes the S1 390×844 proofs and the re-pinned `EXPECTED_DIGESTS` for app.js `06a28b3d…`).
- e2e and the mux live modules: NOT RUN (excluded per `_COMMON.md`; the lead runs browser/e2e at integration and mux live modules are never run by workers).
- Isolation: `HOME`, `TMPDIR`, `HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` → `/tmp/pn17/*` (outside the worktree; `~/.cache` symlinked for Playwright). Scratch path reported: `/tmp/pn17`.

## Known gaps

- Verifier pending (lead dispatches it).
- S2 gate is the OFFER only: `/session/new` still accepts opencode when unstartable (C5: contract unchanged); a direct non-sheet caller would fail at launch exactly as today, with the kept-tab resolution unchanged.
- The probe freezes per process: an `oa` added mid-run appears after a service restart (documented in `docs/pwa-session-sheet.md`).

## Log

- L1 (operator, verbatim): "[herdr-fleet parity-next -> pn-launch] Kickoff de tu hito PN-17 (el original se perdio mientras arrancaba la sesion). Lee y ejecuta tu dossier de tarea en /home/bruno/.local/state/herdr-fleet/parity-next/dossiers/pn-launch.md. Reporta al lead con: herdr-fleet report parity-next pn-launch --token ... --kind done ... (o question / blocker)." — operator approved the roadmap and wave 1 on 2026-12-11; the briefs ARE the approved plan. Previous attempt lost before the milestone doc existed; this session recreates it (2026-12-13).
- L2 (2026-12-13): S1 implemented test-first and committed `8be3051`. On S2's honest-fix note: keeping the operator's `oa` shell function as the launch mechanism (replacing it would change the launch contract for the persistent opencode server attach; out of proportion for this milestone) — S2 gates the OFFER with a probe that mirrors the launch path instead.
- L3 (2026-12-13): S3 pins committed `c066f4e` (11 passed). Server untouched by the milestone so far; these pins held byte-equal through S2 (same tests green after `b1bbc36`).
- L4 (2026-12-13, question to lead, ANSWERED): S2 required editing `tests/test_session_harness_source.py` — outside the literal surface (`tests/test_session_launcher*.py` matches no file; brief drift) and two pins name the coupled list S2 replaces. Evidence sent; suite was red under the fail-closed probe + isolated HOME without the re-pin.
- L5 (2026-12-13, lead approval verbatim): "approved. You are right on both counts... Your surface now also includes hosts/herdr/brain/tests/test_session_harness_source.py, only for re-pinning what the S2 split invalidates." Conditions: (1) re-pin never weaken — done, pins named above; (2) deterministic under isolation, injectable probe, stubbed-runner fail-closed pins, isolated-HOME equivalence test — done; (3) real probe bounded/read-only/no-tab/no-key/cached/lazy/log-once, server.py untouched — done; (4) re-pin + S2 on their own commit (no amend), full verification with isolation sourced — done (`b1bbc36`; numbers above). Close: worktree clean (this doc committed), report done.
