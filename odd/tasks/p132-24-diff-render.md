# P132-24 — Diff render por fichero en `#files-diff`

Objective: upgrade the `#files-diff` viewer (cockpit.js + index.html + i18n + sw.js) to a structured per-file diff renderer on `window.DiffModel` + `/workspace/changes?path=`, with old/new gutters, wrap, visible truncation and honest error states. ZERO edits to `server.py`.
Branch: `feat/p132-24-diff-render` (base `main` @ `8016d5e9` post-Lote-2; server.py already has `('src="/diff-model.js"', 'src="/diff-model.js?v={v}"')` in `_VERSIONED_REFS`; `pwa_static.py` already lists `diff-model.js`).
Delivery: work-unit commits on the branch (~300–500 lines each, Conventional Commits, no AI attribution). Test runner: `node --test tests/js/` + `uv run --extra dev python -m pytest` (browser suite in a separate process) with PN-23 SANDBOX isolation (`SANDBOX=$(mktemp -d /tmp/p132-XXXXXX)`, trap rm -rf, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`).

## Specs

Operator-approved brief (P132-24.md, 2026-12-19). Acceptance criteria verbatim:

- **S1 (Playwright):** Given a served unified diff, `#files-diff-content` renders real rows with numeric `data-old`/`data-new` attributes matching `DiffModel.parseUnifiedDiff` and escapes `<script>`/`<img onerror>` via `textContent` (0 XSS).
- **S2 (Playwright):** A 500-char unbroken diff line wraps inside `#files-diff-content` without widening the panel (`scrollWidth <= clientWidth` measured in Playwright at both 390×844 and ≥1280px).
- **S3 (Playwright):** Tapping a file in `#files-diff-files` fetches `/workspace/changes?...&path=<file>` and renders ONLY that file's diff (zero hunks from other files), with a clean way back to the aggregate diff.
- **S4 (Playwright):** When `/workspace/changes` returns `truncated: true`, a visible localized truncation note renders alongside `#files-diff-content`.
- **S5 (Playwright + digests):** Requesting a non-existent `?path=` (`available: false` / error) shows a readable error state without wiping or breaking `#files-diff-files`; boot fires 0 extra requests (`blocked_requests` empty); `EXPECTED_DIGESTS` re-pinned and `test_karaoke_harness.py` + `test_diff_render.py` + `node --test tests/js/` + `test_index_stamps_every_local_ref_from_source` all pass in isolated `SANDBOX`.

Goal detail (brief): wire `diff-model.js` in index.html before cockpit.js/app.js (NO server.py edit); add `"/diff-model.js"` to `SHELL_ASSETS` in sw.js; replace/upgrade `renderColoredDiff` in cockpit.js using `window.DiffModel.parseUnifiedDiff(diffText)` (degrade safely to plain text only if `DiffModel` is absent); render real row elements (`div.diff-row`) with numeric `data-old`/`data-new` on code rows (empty/omitted when null), two line-number gutters sized dynamically in `ch` from `maxLineNo` (`--diff-gutter-ch`), a 2ch sign cell (`+`/`-`/` `), code text via `textContent` (NEVER innerHTML) with `white-space: pre-wrap; overflow-wrap: anywhere; font-variant-ligatures: none`; preserve add/del/hunk/meta/ctx coloring with existing CSS tokens. Per-file tap requests `/workspace/changes?pane_id=<id>&path=<encodedPath>` preserving active `repo`/`ref`; default aggregate «Cambios» view unchanged. Truncation note localized, next to the diff content. `?path=` failure shows honest readable error inside the diff area WITHOUT wiping `#files-diff-files`.

Allowed edit surface (verbatim from brief):
- `hosts/herdr/brain/src/herdr_brain/static/cockpit.js`
- `hosts/herdr/brain/src/herdr_brain/static/index.html`
- `hosts/herdr/brain/src/herdr_brain/static/i18n/es.js` and `static/i18n/en.js` (keys 100% in sync)
- `hosts/herdr/brain/src/herdr_brain/static/sw.js` (add `"/diff-model.js"` to `SHELL_ASSETS`)
- `hosts/herdr/brain/tests/browser/test_karaoke_harness.py` (`EXPECTED_DIGESTS` re-pin ONLY)
- `hosts/herdr/brain/tests/browser/test_diff_render.py` (NEW Playwright suite)
- `hosts/herdr/brain/tests/js/` (optional JS unit test for diff renderer helper)
- `odd/tasks/p132-24-diff-render.md`

Do NOT touch: `server.py`, `diff-model.js`, `settings.js`, `karaoke.js`, `reader.js`, `call-engine.js`, `app.js` (unless strictly needed — cockpit.js owns it), `#conversation .turn > span:not(.who)` CSS.

## Tasks

- T1 (S1, S2) [inline] Pure `DiffRender.plan` helper exported from cockpit.js (`Cockpit.DiffRender`): parse → row descriptors `{kind, old, new, sign, text}` + gutter width in `ch` from `maxLineNo`; numeric data attrs, null → absent. JS unit test `tests/js/diff-render.test.js` RED first. Route: inline (single module + its test).
- T2 (S1, S2) [inline] `renderColoredDiff` upgrade in cockpit.js: DiffModel rows → `div.diff-row.diff-row-<kind>` with two gutter cells (`data-old`/`data-new`), sign cell, `span.diff-code` via textContent; degrade to plain text when `DiffModel` absent; CSS in index.html (gutters `ch` sizing via `--diff-gutter-ch`, `white-space: pre-wrap; overflow-wrap: anywhere; font-variant-ligatures: none`). Playwright RED first (test_diff_render.py S1/S2). Route: inline.
- T3 (S3) [inline] Per-file diff on tap: chip click fetches `/workspace/changes?pane_id=&path=&ref?&repo?` (preserving active ref/repo), paints ONLY that file's diff via a per-file paint path that never rebuilds `#files-diff-files`; back chip «Todos los ficheros» re-fetches the aggregate. Playwright RED first. Route: inline.
- T4 (S4) [inline] Visible truncation note: `#files-diff-notice` element next to `#files-diff-content`, shown on `truncated: true` (aggregate + per-file), localized keys in es/en (in sync). Playwright RED first. Route: inline.
- T5 (S5) [inline] Honest error state for failed/missing `?path=` (`available: false`, HTTP error, empty diff) inside the diff area, `#files-diff-files` intact; sw.js `SHELL_ASSETS` += `"/diff-model.js"`; index.html `<script src="/diff-model.js">` before cockpit.js/app.js; `EXPECTED_DIGESTS` re-pin for `/`, `/cockpit.js`, `/i18n/es.js`, `/i18n/en.js`. Playwright RED + digest recompute. Route: inline.
- T6 (S1–S5) [inline] Verification: focused suites (`node --test tests/js/`, pytest `test_diff_render.py` + `test_karaoke_harness.py` + digest stamp test), full Unit/API suite once, JS suite once, browser suite once (separate process). Record observed results.

Status (2026-12-19): T1–T5 implemented and corrected (see L4); T6 focused verification observed (L6); full Unit/API and full browser suites NOT run; independent verifier pending.

## Log

- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults (Q1–Q28) on 2026-12-19 — the defaults in the briefs ARE the approved plan. Task: P132-24 owned by worker `p132-diffui`, worktree `p132-24-diff-render`, branch `feat/p132-24-diff-render`. Zero edits to server.py mandated.
- L2 (2026-12-19): Backend contract verified read-only: `GET /workspace/changes?path=` (workspace.py `git_changes` S3) returns whole entries/commits with ONLY that file's diff and echoes `path`; a non-existent path yields `available: true` + empty `diff` (git exit 0); refusals (containment/traversal, unsupported view) yield `available: false` + `error`; cap `DIFF_MAX_BYTES` + `truncated` flag; mask-before-truncate already in place. Client per-file paint must therefore handle: refusal (`available:false`), empty diff (nonexistent path / untracked file), truncated.
- L3 (2026-12-19): Playwright harness contract verified read-only: `karaoke_app` fixture serves static from `pwa_static.py` (diff-model.js already listed) and fail-closes undeclared traffic; mock API routes must declare exactly the query keys sent (`pane_id`, `path`); device auth rides headers (not query). `EXPECTED_DIGESTS` covers every static file except sw.js; the four files this task modifies (`/`, `/cockpit.js`, `/i18n/es.js`, `/i18n/en.js`) are already pinned — recompute after edits.
- L4 (2026-12-19): Correction pass over the prior uncommitted work. Inspected and fixed, each with RED observed first in `tests/browser/test_diff_render.py` (suite rewritten: path-aware mock that answers each `?path=` with ONLY that file's diff; `Http` answers for non-OK/non-JSON/abort):
  - **Return lost the commit ref (RED: `test_s3_tap_and_back_preserve_the_active_commit_ref`).** The «Todos los ficheros» chip called `openWorkspaceChanges()` (no scope) and dropped to the working tree from a commit view. Now `loadWorkspaceChanges(filesDiffScope)` re-requests the aggregate under the scope the per-file tap ran under; the tap also sends `ref`. Pure helper `Cockpit.DiffRender.scopeQuery(scope, path)` (node-tested). **`repo`:** `cockpit.js` has no active-repo state at this commit (grep: no repo selector, `/workspace/changes` response does not echo it), so `repo` stays `null` and is plumbed (omitted when empty) for the future repo selector; this is a documented gap, not exercised end to end.
  - **Non-OK HTTP with a JSON body painted as a diff (RED: `test_s5_http_error_with_json_body_is_an_error_not_a_diff`, `test_s5_aggregate_http_error_with_json_body_is_an_error`).** `fetchWorkspaceJson` now hands painters `(body, ok)`; the aggregate and per-file diff painters treat `ok === false` as an error and show `files.diff_error` + a readable string `error`/`detail` (`DiffRender.errorDetail`; raw HTML/structured detail never echoed). Other painters ignore the second argument.
  - **Misleading truncation status (RED: `test_s4_truncated_note_is_visible_next_to_the_content`).** The aggregate also set the generic `files.truncated` status («vista truncada (64 KB)») although the diff cap is `DIFF_MAX_BYTES` = 256 KB; the status is now cleared and only the localized `#files-diff-notice` speaks for the diff cap (aggregate and per-file; hidden again when a complete diff is shown).
  - **Characterization (already GREEN, kept):** DiffModel-absent degrade (`test_diff_model_absent_degrades_to_plain_text`: no `.diff-row`, colored plain lines, per-file tap works, no page errors); working-tree taps carry no `ref`/`repo`; empty-diff `?path=`; refused `available:false`; 502 non-JSON and network abort show the readable error with the chips intact; S2 strengthened (code cell inside the panel, genuinely wrapped >2 lines, `overflow-wrap: anywhere`, `pre-wrap`, ligatures none, a 500-char meta line too, at 390×844 and 1280×800); S1 also asserts visible gutter numbers, sign cells, no `onerror` attributes.
  - Observed RED (4 failed / 9 passed of the first run, before any code fix): the four tests named above. GREEN afterwards: 13 passed.
- L5 (2026-12-19): `EXPECTED_DIGESTS` re-pinned for `/`, `/cockpit.js`, `/i18n/es.js`, `/i18n/en.js` only (`sw.js` is not pinned). `server.py` untouched (`git diff` empty).
- L6 (2026-12-19): Verification observed, each in its own foreground process with a fresh `/tmp/p132-XXXXXX` SANDBOX (guarded trap cleanup, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`): `node --test tests/js/` → 1253 pass / 0 fail; `pytest tests/browser/test_diff_render.py tests/browser/test_karaoke_harness.py tests/browser/test_pn05_touch_targets.py` → 26 passed; `pytest tests/test_server.py -k test_index_stamps_every_local_ref_from_source` → 1 passed. The full Unit/API and full browser suites are not run here (fleet lead owns the verifier).
- L7 (2026-12-19): Independent verifier: **pending** (the fleet lead spawns it); the per-`S#` status below is the writer's self-check, not a verdict.

## Evidence (writer self-check, verifier pending)

- S1: `test_s1_rows_match_diff_model_and_escape_html` (data-old/data-new equal DiffModel, visible gutters, signs, no script/img/onerror nodes, hostile text present as text).
- S2: `test_s2_long_line_wraps_without_widening_panel` (390×844 and 1280×800).
- S3: `test_s3_per_file_tap_fetches_path_and_back_restores_aggregate`, `test_s3_tap_and_back_preserve_the_active_commit_ref`, `test_s3_working_tree_taps_carry_no_ref`.
- S4: `test_s4_truncated_note_is_visible_next_to_the_content`, `test_s4_note_hidden_when_not_truncated_and_follows_per_file`.
- S5: refused/empty/non-OK-JSON/non-JSON/abort error tests + aggregate non-OK; zero boot diff fetches asserted in `open_changes` (`diff_urls == []` before the tap) and `blocked_requests` by the harness teardown; digests + index stamp test green.
- Known gap: active `repo` has no UI source yet (see L4); `scopeQuery` unit-tests the plumbing.
