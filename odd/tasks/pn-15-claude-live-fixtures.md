# PN-15 — Live re-pin of the synthetic Claude Code dialog fixtures

Objective: replace the hand-authored Claude Code dialog fixtures with LIVE captures of the installed Claude Code (v2.1.345), pin the adapter against reality, and keep everything else byte-stable. Branch `fix/pn-15-claude-live-fixtures` · Delivery: commit-ready uncommitted (operator work window) · Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain`.

## Specs (verbatim from odd/roadmaps/parity-next/briefs/PN-15.md)

- **S0 — The exact list.** From `tests/test_harness_dialogs.py:36-43` and `provenance.md`, list precisely which Claude fixtures are still synthetic (the audit's «six» does not match the filenames one to one: state the real set and the reason for each).
- **S1 — Live captures replace the synthetics.** For each fixture in S0 that can be raised safely, a LIVE capture of the installed Claude Code replaces or accompanies the hand-written file (keep the old synthetic ONLY if it pins a distinct hostile case, renamed to say synthetic), with a `provenance.md` row giving date, Claude Code version, how it was raised and the redaction rule.
- **S2 — The adapter is checked against reality.** `tests/test_harness_dialogs.py` pins the live fixtures. RED first: run the current adapter on each live frame. Where the live grammar differs from the synthetic one and the adapter misparses or wrongly declines it, fix `dialogs/adapters/claude.py` minimally, fail-closed, RED then GREEN; where it already agrees, record that as the finding (a pure pin is a valid outcome).
- **S3 — Nothing else moves.** Every previously real fixture and every answer contract unchanged (differential: the full dialog suites before/after, only intended rows differ); no other adapter touched; one provenance line marks `cursor-approval.txt` as synthetic-negative.

## S0 — the real synthetic set (answer)

The audit's «six» counted the slash GROUPS of `claude-select/-freetext/-permission/-trust/-wizard×3/-multi`; the filename reality at `tests/test_harness_dialogs.py:36-43` was **8 synthetic fixtures** (wizard×3 = 3 files), all absent from `provenance.md`:

| Fixture (pre-PN-15) | What it pinned | Disposition |
|---|---|---|
| `claude-select.txt` | legacy headerless select (box gutter, `(digit,enter)`) | KEPT → `claude-select-synthetic.txt` (hostile pin: numbered select under the shared footer WITHOUT the `Ask ·` header — the discriminator the v2 gate exists for; endpoint-choreography base screen) |
| `claude-select-freetext.txt` | same + `Type something.` row | DELETED — free-text contract now drawn and pinned by the LIVE `claude-select-v21345.txt` |
| `claude-permission.txt` | legacy 3-row permission with a digit on the "don't ask again" row | DELETED — live capture REVERSES that contract (policy rows carry no digit) |
| `claude-trust.txt` | legacy numbered digit-commit trust | KEPT → `claude-trust-synthetic.txt` (pre-2.1.345 builds; code path stays) |
| `claude-wizard.txt` | `N/M` select step | KEPT → `claude-wizard-synthetic.txt` |
| `claude-wizard-2of2.txt` | `N/M` step 2/2 | KEPT → `claude-wizard-2of2-synthetic.txt` |
| `claude-wizard-multi.txt` | `N/M` multiselect step | KEPT → `claude-wizard-multi-synthetic.txt` |
| `claude-multi.txt` | word-form multiselect (`Space to select · Enter to submit`) | KEPT → `claude-multi-synthetic.txt` (degraded/word-glyph rendering; `claude-multi-eleven.txt` derives from it) |

Outside lines 36-43 but synthetic-derived and already documented: `claude-multi-eleven.txt`, `claude-multi-v2-eleven.txt` (regression variants, provenance rows exist — untouched). The wizard `N/M` screens are unraisable live: only onboarding/login draws them (credentials off-limits); AskUserQuestion's own multi-question form draws tab chips (2.1.328) or the `Ask ·` header (2.1.345), never `N/M`.

## S2 — adapter vs reality (RED verdicts, current adapter on each LIVE frame)

| Live frame (v2.1.345) | Old adapter verdict | Reality | Outcome |
|---|---|---|---|
| trust (base + moved) | **`menu`** — fabricated Confirm/Cancel from the footer | trust dialog, unnumbered rows, safe default No | FIX: `_trust_v2` (confirm walk, strict frame, footer pair family-owned) |
| permission (base) | `permission` with digits on ALL 4 rows | rows 2/3 are standing-policy (`Yes, and …`) | FIX: policy rows keys=() + `unavailable_reason="policy_row"` |
| permission (moved) | `permission`, selected=1 ON the policy row | pointer on a policy row | FIX: selected=None (never walk into the grant) |
| select (base + moved) | `select` — correct labels/keys/free-text | same v2 grammar as v21328/v21341 | AGREES — pure pin |
| multi (base + toggled) | **`menu`** — fabricated Cancel | multiselect; footer drifted to `space to toggle` | FIX: `_MULTI_V2_FOOTER` gate (family-owned); measured digit toggle pinned |

Grammar findings (LIVE v2.1.345): AskUserQuestion single UNCHANGED since v2.1.341; multi DRIFTED since v2.1.328 (tab chips gone → `Ask ·` header; free-text row boxed `Type something else`; footer `space to toggle`); permission now 4 rows with standing-policy consents; trust now unnumbered walk-class with safe default No; `echo`-class safe commands auto-run without prompting even in manual mode.

## Allowed edit surfaces (from the brief — respected)

- `hosts/herdr/brain/tests/fixtures/dialogs/` (new/renamed claude fixtures, `provenance.md`)
- `hosts/herdr/brain/src/herdr_brain/dialogs/adapters/claude.py` (only as S2 requires)
- `hosts/herdr/brain/tests/test_harness_dialogs.py` and the dialog tests that pin the replaced fixtures
- `odd/roadmaps/parity-post/briefs/` (raw `.ansi` captures only, new files)
- `odd/tasks/pn-15-claude-live-fixtures.md` (this doc)

## Tasks

| ID | S# | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S0 | inline | done | table above; 8 fixtures ≠ audit's 6 groups |
| T2 | — | inline | done | `uv sync --extra dev`; baseline dialog suites: `650 passed in 13.20s` (6 files, pre-change) |
| T3 | S1 | inline | done | herdr workspace `w16` pane `w16:p1`, 2 short claude sessions (d2 trust ~2min, d3 main ~4.5min); 8 raw ANSI frames → `odd/roadmaps/parity-post/briefs/claude-{trust,permission,select,multi}-v21345*.ansi` |
| T4 | S1 | inline | done | 8 live fixtures added; 6 synthetics renamed `-synthetic`; 2 deleted; provenance rows + PN-15 renames section |
| T5 | S2 | inline | done | RED observed (`10 failed, 256 passed`); claude.py fixed; GREEN `266 passed` |
| T6 | S3 | inline | done | focused 6-file differential: `666 passed` (= 650 baseline + 10 new tests + 6 new CORPUS conformance cases); unit/API `6063 passed, 1 failed (flaky test_tts, passes standalone ×2 + module 46/46)`; cursor-approval synthetic-negative line in provenance |
| T7 | — | inline | done | this doc complete; report sent |

## Verification (foreground, observed results)

- `uv run --extra dev python -m pytest tests/test_harness_dialogs.py tests/test_dialog_button_endpoint.py tests/test_menu_detector.py tests/test_mux_recipe_keys.py tests/test_session_routes.py tests/test_voice_dialog.py -q` (isolation): **baseline 650 passed** → after **666 passed in 12.02s** — only intended rows differ.
- `uv run --extra dev python -m pytest tests/test_harness_dialogs.py -q`: RED phase `10 failed, 256 passed` (exact misparse set) → GREEN phase **`266 passed in 0.67s`**.
- `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q` (isolation): **6063 passed, 2 skipped, 1 failed** — the one failure is `tests/test_tts.py::TestRenderMp3CancellableRealProcess::test_real_child_that_writes_nothing_is_an_error` (real-child-process timing under full-suite load; NOT touched by this change): passes standalone ×2 (isolated and plain env, `1 passed`) and its module passes `46 passed in 1.84s`. Recorded honestly as flaky-environmental, no dialog involvement.
- No browser harness (no `static/` change). No JS change.
- Every test command ran with `HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_CONFIG_HOME/XDG_STATE_HOME` isolated in a `mktemp -d` under `/tmp`, created and removed in the same invocation.

## Live capture identifiers (closed/cleaned)

- Disposable herdr workspace `w16` (`pn15-capture`), pane `w16:p1` — created 2026-12-15 ~11:04, **closed** (`herdr workspace close w16` → ok).
- Scratch `/tmp/pn15cap.aHsmwx` (d1/d2/d3 session dirs, raw/, txt/) — **removed** (guarded `rm -rf` validated under `/tmp`; verified gone).
- Claude sessions: d2 declined trust (claude refused to start); d3 granted trust ONLY for its own scratch dir; permission answered Esc (`Did not run`, probe file never created); selects answered Esc (`Declined to answer`); nothing executed, no credentials, no calls, loopback only.

## Files changed

- `hosts/herdr/brain/tests/fixtures/dialogs/`: +8 live (`claude-{trust,permission,select,multi}-v21345*.txt`), 6 renamed to `-synthetic`, 2 deleted (`claude-select-freetext.txt`, `claude-permission.txt`), `provenance.md` (+4 PN-15 live rows, PN-15 renames section, cursor-approval synthetic-negative line, eleven row reference updated).
- `hosts/herdr/brain/src/herdr_brain/dialogs/adapters/claude.py`: `_MULTI_V2_FOOTER`, `_trust_v2` (+constants), `_POLICY_ROW` + `_family_option`, policy-row `selected=None`, `_known_family_footer` gates, docstrings.
- `hosts/herdr/brain/tests/test_harness_dialogs.py`: CORPUS rewritten; TestClaude select/permission/trust/multi re-pins; TestClaudeTrustV2, TestClaudeMultiV21345, 2 moved-pointer tests.
- `hosts/herdr/brain/tests/test_dialog_button_endpoint.py`, `tests/test_session_routes.py`, `tests/browser/test_wizard_stepper.py` (comments only): fixture renames.
- `odd/roadmaps/parity-post/briefs/claude-*-v21345*.ansi`: 8 new raw captures.

## Known gaps

- Wizard `N/M` screens, the headerless legacy select, the numbered legacy trust and the word-form multi remain synthetic (renamed): unraisable on the installed build — see S0 table and provenance.
- The multi's Enter-on-Submit commit is measured on 2.1.328 (bundle) and re-verified for the digit toggle on 2.1.345; Enter-commit was not re-pressed live (it would submit an answer) — same handler family, same walk contract.
- Full-suite `test_tts` flake (1/6064) — environmental, passes standalone; unrelated subsystem.
- Verifier: pending (lead dispatches).

Risk: item 3 (the adapter's `_families` options construction is shared by select/wizard/confirm kinds; guarded by the 6-file differential suite at 666 green and the full unit/API run) — otherwise contained: fixtures+tests+one adapter, fail-closed additions only.

## Log

- L1 (dossier, 2026-12-15): "Spec and brief: `odd/roadmaps/parity-next/briefs/PN-15.md` in your worktree (it is an untracked file there: read it, do NOT commit it) plus `odd/roadmaps/parity-next/briefs/_COMMON.md`. Read both fully, create `odd/tasks/pn-15-claude-live-fixtures.md` (header, `## Specs` quoting the S# verbatim, `## Tasks`, `## Log` with this dossier's task as L1) and execute with ODD and test-first (observed RED then GREEN then refactor where deterministic). Report which S# you covered." Worktree (already created, base main @ 853475a): /home/bruno/Code/personal/agent-tts-worktrees/pn-15-claude-fixtures · branch fix/pn-15-claude-live-fixtures. Work only there. The live-capture scope in the brief is the ENTIRE authorization for touching herdr panes: only your own disposable workspace. COMMIT WINDOW: do not commit until `date` says 19:00 or later; keep work uncommitted and resumable from this doc + the diff.
- L2 (2026-12-15 11:01): environment observed. Installed Claude Code: `claude --version` → `2.1.345 (Claude Code)` — NEWER than both pinned live captures (v2.1.328 multi, v2.1.341 single). `ai-quotas check`: Claude Max windows ok (worst 51%), under the 95% stop gate.
- L3 (11:04): capture environment. Trust did NOT appear for a bare fresh `/tmp` dir (v2.1.345 records `hasTrustDialogAccepted: false` silently); it DOES appear when the fresh dir is a GIT REPO with a CLAUDE.md (d2). Pane width settled wide (~190 cols) after the first reads; trust frames re-captured to share geometry.
- L4 (11:05–11:09): 8 frames captured; every dialog answered with Esc/No; trust granted only to d3 (scratch); touch never executed. 2 claude sessions total.
- L5 (11:09–11:17): RED evidence recorded (table above); fixtures written from raw ANSI (provenance derivation regex, region-trimmed, no redaction needed); 10 RED failures observed; renames applied across 4 test files.
- L6 (11:17–11:21): adapter GREEN — `_trust_v2`, `_MULTI_V2_FOOTER`, policy-row rules, family gates. Foreign-footer multi mutation kept the codebase's existing convention (benign esc-only menu fallback allowed; strict decline only with intact footer), matching the v21328 precedent.
- L7 (11:21–11:25): differential + full suites (results above); workspace closed, scratch removed; doc completed.

## Signed check

- **Date:** 2026-12-15 ~11:25 CET
- **Files/Commits:** all changes UNCOMMITTED on `fix/pn-15-claude-live-fixtures` (commit window open until 19:00; commit-ready). Files: see "Files changed" above. No ROADMAP.md touched; brief file left untracked.
- **Verification:** focused 6-file: baseline `650 passed` → `666 passed in 12.02s`; harness file RED `10 failed` → GREEN `266 passed`; unit/API: `6063 passed, 2 skipped, 1 failed` (flaky `test_tts` real-child test; passes standalone ×2 and module 46/46; unrelated subsystem). S0 covered (inventory table), S1 covered (8 live captures + provenance + renames), S2 covered (RED→GREEN fixes; pure pins recorded), S3 covered (differential clean; cursor-approval line). Risk: item 3 (shared `_families` construction, guarded by differential + full suite).
- **Status/Blockers:** none — commit-ready, uncommitted (work window). Verifier pending (lead dispatches).
