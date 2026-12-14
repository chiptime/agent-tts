# PN-42 — Every shell script reference carries the build stamp (`/palette.js` is bare)

Objective: stamp the bare `/palette.js` shell reference (PN-21 omission) and make the stamping guard generic (derive refs from the source `index.html`). Branch `fix/pn-42-stamp-shell-refs` · worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-42-stamp-refs` (base `main` @ `97b427d`) · Delivery: single work unit, commit-ready UNCOMMITTED inside the operator work window (Tue 09:00-19:00) · Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain` with the `_COMMON.md` isolation env.

## Specs

- **S1 — RED on the real defect.** A new test derives the set of local `<script src>` (and local `<link href>` asset) references FROM THE SOURCE `index.html`, renders the served index, and asserts each one carries `?v=`; on the unmodified base it fails naming `/palette.js` (paste the output).
- **S2 — `/palette.js` is stamped.** `_VERSIONED_REFS` gains the `palette.js` entry (same shape as `/dock.js`); the served index then shows `/palette.js?v=<build>` and the new test passes. The load order relative to `app.js` is unchanged.
- **S3 — The guard is generic.** The new test iterates the source index rather than a hand-written path list, so a future bare reference fails it without anyone editing the test; keep the existing hand-written test (do not weaken it). Document in the test docstring why (L55).
- **S4 — Nothing else moves.** The served index differs from base ONLY by `?v=<build>` on that one reference; no change to route behaviour, headers, CSP or caching; the `EXPECTED_DIGESTS` for the served shell is re-pinned only if the digest harness actually requires it (explain); every file outside the surfaces untouched.

## Tasks

- T1 (S1, S3) [inline]: generic source-derived stamping guard test in `tests/test_server.py`; observed RED naming `/palette.js`. — done (RED observed 2026-12-15 10:17)
- T2 (S2) [inline]: add `palette.js` entry to `_VERSIONED_REFS` (`server.py`, tuple only); observed GREEN; order vs `app.js` pinned. — done (GREEN observed 2026-12-15 10:18)
- T3 (S4) [inline]: differential served-index check base-vs-fix; `EXPECTED_DIGESTS` verdict; karaoke digest harness (`--browser-channel chrome`); focused + unit/API suite + JS. — done (2026-12-15 10:18-10:21)
- T4 [inline]: milestone doc complete + signed block + fleet report `done` («commit-ready, uncommitted (work window)»). — done (2026-12-15)

## Verification (all run in the foreground from `hosts/herdr/brain`, `_COMMON.md` isolation sandbox `mktemp -d /tmp/pn-stamp.XXXXXX`, created+removed in the same invocation)

- RED: `uv run --extra dev python -m pytest tests/test_server.py::TestStatic::test_index_stamps_every_local_ref_from_source -q` → `AssertionError: bare (unstamped) shell refs served to a cache-first service worker: ['src="/palette.js"']` (1 failed in 1.09s — fails naming `/palette.js`, the only bare ref).
- GREEN: `uv run --extra dev python -m pytest "tests/test_server.py::TestStatic" -q` → `13 passed in 1.00s` (new generic test green; the pre-existing hand-written `test_index_versions_every_shell_helper_before_app` kept unweakened and green; sibling announce/herd-group tests green — same code path).
- S4 differential: in-process `render_index` with the full tuple vs the tuple minus the palette entry → unified diff has exactly ONE hunk: `@@ -4701 +4701 @@` `-    <script src="/palette.js"></script>` → `+    <script src="/palette.js?v=BASE-FIX-CHECK"></script>`; printed `S4 OK: exactly one hunk (line 4701); the only change is the palette ?v= stamp`. No route/header/CSP/caching code touched (tuple entry only).
- `EXPECTED_DIGESTS` verdict (S4): **NO re-pin needed, harness run confirms**. Explanation: `tests/browser/conftest.py` serves static routes from on-disk bytes (`route.fulfill(body=(STATIC / name).read_bytes())`) and `test_karaoke_harness.py` builds `served_on_disk` from `STATIC` files with `/` ↔ raw `index.html`; the harness never runs `render_index`, so `_VERSIONED_REFS` changes cannot move any digest. Observed: `uv run --extra dev python -m pytest tests/browser/test_karaoke_harness.py --browser-channel chrome -q` → `12 passed in 6.93s` (chromium 157.0.8103.50 via system Chrome; no browsers installed).
- JS: `node --test tests/js/` → `pass 1093 / fail 0`.
- Unit/API suite once: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q` → `6048 passed, 2 skipped, 1 warning in 180.09s`.

## S# status

- S1 — covered: RED observed on the unmodified base naming `/palette.js` (output pasted above).
- S2 — covered: `('src="/palette.js"', 'src="/palette.js?v={v}"')` added to `_VERSIONED_REFS` right after `/dock.js` (same shape, with an L55/PN-21 comment); served index shows `?v=` on the ref (GREEN test + differential), order before `app.js` pinned by the new test.
- S3 — covered: the test derives local `<script src>` + `<link href>` refs from the SOURCE `index.html` via regex (protocol-relative `//` excluded), so any future bare ref fails without editing the test; docstring documents PN-21's omission and L55. Hand-written list test kept intact.
- S4 — covered: served index differs from base ONLY by the `?v=` on `/palette.js` (differential hunk above); no EXPECTED_DIGESTS re-pin (verdict + harness evidence above); files outside the surfaces untouched (`git status`: only `server.py`, `test_server.py`, this doc).

## Known gaps / notes

- Work kept UNCOMMITTED: `date` = Tue 2026-12-15 ~10:15 CET, inside the operator work window (Mon-Thu 09:00-19:00). Commit-ready as ONE work-unit commit (fix + test + doc): `fix(pn-42): stamp /palette.js shell ref and derive the stamping guard from the source index` — Conventional Commit, no AI attribution, tests+doc together.
- Verifier pending (lead dispatches the independent verifier).
- Scratch: all isolation sandboxes were `mktemp -d /tmp/pn-stamp.XXXXXX` removed by an in-invocation `trap`; nothing left in the worktree (`git status` clean apart from the three task files).
- Route/headers/CSP/caching: untouched (verified by unit/API suite + the one-hunk differential).

## Signed block

- Date: 2026-12-15 ~10:21 CET
- Files: `hosts/herdr/brain/src/herdr_brain/server.py` (+5: tuple entry + comment), `hosts/herdr/brain/tests/test_server.py` (+47/-1: `import re`, `STATIC_DIR` import, new generic test), `odd/tasks/pn-42-stamp-shell-refs.md` (new). Uncommitted on `fix/pn-42-stamp-shell-refs` (work window).
- Verification: RED named `['src="/palette.js"']`; TestStatic 13 passed; differential one-hunk S4 OK; karaoke digest harness 12 passed (chrome channel, no digest re-pin); JS 1093 passed; unit/API 6048 passed, 2 skipped.
- Status: all four S# covered; commit-ready uncommitted (work window); verifier pending; no blockers.

## Log

- L1 (2026-12-15, dossier task verbatim): "Spec and brief: `odd/roadmaps/parity-next/briefs/PN-42.md` in your worktree (S# quoted verbatim there) plus `odd/roadmaps/parity-next/briefs/_COMMON.md`. Read both fully, create `odd/tasks/pn-42-stamp-shell-refs.md` (header, `## Specs` quoting the S# verbatim, `## Tasks`, `## Log` with this dossier's task as L1) and execute with ODD and test-first (observed RED then GREEN then refactor where deterministic). Report which S# you covered. Worktree (already created, base main @ 97b427d): /home/bruno/Code/personal/agent-tts-worktrees/pn-42-stamp-refs · branch fix/pn-42-stamp-shell-refs. Work only there. Lane B: you are the only worker allowed to edit server.py. Do NOT touch static/ (PN-22 owns it)."
- L2 (2026-12-15): Pre-read finding — `tests/browser/conftest.py` serves static routes from on-disk bytes (`route.fulfill(body=(STATIC / name).read_bytes())`) and `test_karaoke_harness.py` builds `served_on_disk` from `STATIC` files with `/` ↔ raw `index.html`; the harness never runs `render_index`, so `_VERSIONED_REFS` changes cannot move any `EXPECTED_DIGESTS` hash. Verdict to confirm by running the harness (T3).
- L3 (2026-12-15): L2 verdict CONFIRMED by execution: karaoke digest harness 12 passed over the modified `server.py` with zero digest edits.

