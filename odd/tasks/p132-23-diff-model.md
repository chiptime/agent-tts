# P132-23 — Modelo de diff vanilla puro (`static/diff-model.js`)

Objective: pure, DOM-free vanilla JS diff model module `window.DiffModel` (dual IIFE + CommonJS export, style of `static/palette.js`) consumed later by P132-24 (per-file diff render) and P132-25 (Diff Comments → composer).
Branch: `feat/p132-23-diff-model` (base `main` @ `e70b670e`) · Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-23-diff-model` · Test runner: `node --test tests/js/` (from `hosts/herdr/brain/`, with the PN-23 sandbox wrapper). Delivery: single work-unit commit on the feature branch; no push, no merge.

## Specs (verbatim from briefs/P132-23.md)

- **S1:** `parseUnifiedDiff` reproduces exact `oldNo`/`newNo` and `maxLineNo` across multi-hunk diffs, file renames, added/deleted files, and `\ No newline at end of file` markers.
- **S2:** `diffRowKey` is stable for selected rows and distinguishes identical line text at different positions (oracle: `collie:web/src/lib/diff-comments.ts:23-30`).
- **S3:** `lineLabel` formats contiguous and mixed add/del selections accurately (e.g. 3 contiguous adds + 1 del → `+1–3, -1`, single line → `+12`).
- **S4:** `formatComment` produces the exact structured quote block with path, optional repo prefix, line label, quoted diff lines, and trimmed note, without ever emitting raw HTML.
- **S5:** `splitLines` pairs contiguous `del`/`add` runs row-for-row with empty padding when uneven, `diffHasTwoSides` returns `false` for pure-add/pure-del diffs, and `node --test tests/js/` runs 100% green including `diff-model.test.js`.

Allowed edit surface: `hosts/herdr/brain/src/herdr_brain/static/diff-model.js` (NEW), `hosts/herdr/brain/tests/js/diff-model.test.js` (NEW), `odd/tasks/p132-23-diff-model.md`. NOT: `index.html`, `sw.js`, `server.py`, `cockpit.js`, `files.js`, `test_karaoke_harness.py`.

## Tasks

- T1 (S1-S5, inline): RED — `tests/js/diff-model.test.js` pins parser numbering across multi-hunk/rename/new+deleted file/`\ No newline`, key determinism + position distinction, label formats, exact quote block (incl. repo prefix, repo `.`, HTML passthrough as text), split pairing with null padding, two-sides predicate. Route: inline. **DONE** — RED observed (28 failing: module absent).
- T2 (S1-S5, inline): GREEN — implement `static/diff-model.js` (`parseUnifiedDiff`, `diffRowKey`, `lineLabel`, `formatComment`, `captureDiffLines`, `displayPath`, `splitLines`, `diffHasTwoSides`; palette.js dual export). Route: inline. **DONE** — 28/28 focused green. No refactor needed (ES5, palette.js style, kept green).
- T3 (S5, inline): full `node --test tests/js/` green; commit work unit. Route: inline. **DONE** — 1197 pass / 0 fail / 0 skipped (baseline 1169 + 28 new). Commit `3e8a279e` (3 files, +705, only the allowed surface).

## Log

- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults; briefs ARE the approved plan (`_COMMON.md`).
- L1 (2026-12-19, verbatim request): "Read /home/bruno/Code/personal/agent-tts/odd/roadmaps/parity-132/briefs/_COMMON.md and /home/bruno/Code/personal/agent-tts/odd/roadmaps/parity-132/briefs/P132-23.md fully, plus the source spec /home/bruno/Code/personal/agent-tts/odd/roadmaps/parity-audit-132/research/A132-04-files-git.md (§C.2 item 1, §D U1). Execute P132-23 following ODD (RED->GREEN->refactor), pure DOM-free module only (do NOT touch index.html, sw.js, server.py or EXPECTED_DIGESTS), run node --test tests/js/, and commit cleanly on feat/p132-23-diff-model."
- D1 (2026-12-19, in-scope decision): Brief's row contract wins over oracle's: kinds are exactly `"hunk"|"add"|"del"|"ctx"|"meta"` with uniform shape `{kind, oldNo, newNo, text}`. File headers (`diff --git`, `index`, `---`, `+++`, `rename from/to`, mode lines, `Binary files … differ`, `GIT binary patch` payload) and `\ No newline at end of file` emit `meta` rows (oldNo/newNo `null`) instead of being silently dropped like the oracle does — P132-24 needs the binary/rename notice; numbering never advances on them. Hunk rows carry their parsed start numbers in `oldNo`/`newNo` and the full header line in `text`; `maxLineNo` counts only code rows (oracle behavior).
- D2 (2026-12-19, in-scope decision): S2 "stable" = the key derives only from the row's own coordinates+text (`kind:oldNo:newNo:text`, oracle formula `diff-comments.ts:28-30`): deterministic across re-polls of an unchanged diff, independent of the row's index in the array and of unrelated rows, and it distinguishes identical text at different positions. (A literal "key unchanged when 5 identical lines are inserted earlier" is impossible while also distinguishing positions — coordinate keys renumber by design; the oracle docstring confirms the intent is anchoring, not index drift.)
- D3 (2026-12-19, in-scope decision): `formatComment` takes `{repo?, path, rows, note}` per the brief (not the oracle's pre-computed `lineLabel`/`linesText`); it computes the label and the prefixed quote lines from `rows` internally (`captureDiffLines`/`displayPath` exposed too for P132-25 reuse). Output is plain markdown text; caller renders via `textContent`.
- Verifier: pending (report to lead; fleet may dispatch an independent verifier).
- Evidence (2026-12-19): `node --test tests/js/diff-model.test.js`: 28 pass / 0 fail. `node --test tests/js/` (PN-23 sandbox wrapper, isolated `HOME`/`TMPDIR`/state dirs created and removed in the same invocation): 1197 pass / 0 fail / 0 skipped, 100% green including `diff-model.test.js`. Python suites N/A (no Python or served-static wiring change; `index.html`, `sw.js`, `server.py`, `EXPECTED_DIGESTS` untouched). Worktree clean; branch `feat/p132-23-diff-model` @ `3e8a279e` (single commit, Conventional Commit, zero AI attribution). Risk: none — new pure module, not referenced by any served file or existing code path.
