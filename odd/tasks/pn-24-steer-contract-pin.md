# PN-24 — The browser suite pins the Steer contract of PN-05 (one stale test)

Branch `fix/pn-24-steer-contract-pin` (base `main` @ `40bd68e`) · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-24-steer-contract-pin` · Test runner: `uv run --offline --no-sync --extra dev python -m pytest` from `hosts/herdr/brain`, browser suite in its own process (PN-23 isolation, scratch `/tmp/pn24`).

## Specs
- **S1 — The test pins the contract the roadmap approved.** The test asserts that the page has NO dedicated Steer control: no `button`, `input`, `select` or `textarea`, and no element with `role="button"` or `role="submit"`, whose `id` or `class` contains `steer`. It no longer asserts that no steer-named element exists: `#steer-hint` is allowed in the DOM, hidden or visible.
- **S2 — The gesture contract is checked again, and the checks run.** With the new first assertion in place, the three existing checks execute and pass, with their meaning unchanged: a normal tap on `#pane-reply-send` posts `{"pane_id": "w1:p2", "text": "keep going"}` with no `steer` key; a hold on the same button posts exactly one request carrying `"steer": true`; the hold consumes the send, so the `pointerup` and whatever follows post nothing more. Prove that the checks are live: temporarily invert one of them (for example expect `steer: false` on the held request), show the test goes red, paste that output in your report, then restore it.
- **S3 — The test tells the truth about the contract.** Its name and comments no longer claim that Steer is hidden; they say that Steer has no dedicated control and only a long press sends it.
- **S4 — Nothing else moves.** No file under `src/herdr_brain/` changes, `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py` stays byte-identical, and every other test in `test_send_receipts_browser.py` is untouched. The whole browser suite is green on the candidate.

## Tasks
- T1 (S1, S3) · route: inline · replace the two stale assertions (lines 205-206) with the one no-dedicated-control assertion; rename the test; update its comment. commit: `47fbfe2`
- T2 (S2) · route: inline · liveness proof: temporarily invert the held-request `steer` expectation, observe RED at the gesture check, restore, observe GREEN. evidence: inverted run `1 failed, 8 passed in 10.39s`, failing at `test_send_receipts_browser.py:234` with `{'steer': True} != {'steer': False}`; restored run `9 passed in 10.64s` (covered by T1 commit)
- T3 (S4) · route: inline · guardrails + full browser suite. evidence: `git diff` touches only the Steer test in `tests/browser/test_send_receipts_browser.py` (14 insertions, 4 deletions); no `src/herdr_brain/` file changed; `tests/browser/test_karaoke_harness.py` byte-identical; full suite `562 passed, 6 skipped in 1200.22s (0:20:00)`, 0 failed

## Log
- L1 (2026-12-13, operator via fleet dossier, verbatim): "Implement PN-24, a test-only fix: one stale browser test still demands that no Steer-named element exists on the page, but the roadmap approved a visible Steer hint in PN-05. Work ONLY in your worktree /home/bruno/Code/personal/agent-tts-worktrees/pn-24-steer-contract-pin on branch fix/pn-24-steer-contract-pin (base main @ 40bd68e). Deliver on that branch with commits; do NOT merge, do NOT touch the main checkout. The operator approved the roadmap; start now."
- L2 (2026-12-13, verification evidence):
  - `uv sync --extra dev` (worktree brain only): venv created, no tracked file modified.
  - RED pre-fix: `uv run --offline --no-sync --extra dev python -m pytest tests/browser/test_send_receipts_browser.py -q -p no:cacheprovider`: `1 failed, 8 passed in 9.20s` — `test_steer_is_hidden_and_only_a_long_press_sends_it[chromium]` AssertionError at line 205, `assert 1 == 0` (the `#steer-hint` span counted).
  - GREEN post-fix, same command: `9 passed in 10.90s`.
  - S2 inverted-assertion run (`"steer": False` on the held request): `1 failed, 8 passed in 10.39s`, `AssertionError: assert {'pane_id': '...'steer': True} == {'pane_id': '...'steer': False}` at the held-request gesture assertion — the gesture checks execute past the control check. Restored byte-for-byte; rerun `9 passed in 10.64s`.
  - Full browser suite, own process: `uv run --offline --no-sync --extra dev python -m pytest tests/browser -q -p no:cacheprovider`: `562 passed, 6 skipped in 1200.22s (0:20:00)` — 0 failed (main baseline was 561 passed, 1 failed, 6 skipped).
  - S4 guardrails: `git diff --stat` = 1 file changed (the test file only); no `src/herdr_brain/` change; `EXPECTED_DIGESTS` untouched.
- L3 (2026-12-13, verifier): independent verifier not spawned by this worker per the fleet dossier (the lead dispatches verification). Verifier verdict per S#: pending.
