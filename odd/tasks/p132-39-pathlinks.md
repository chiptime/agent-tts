# P132-39 — `pathlinks.js` — pure file-path detector with line suffix

Objective: port Collie `web/src/lib/file-paths.ts` detection rules into a pure, DOM-free
vanilla JS module `hosts/herdr/brain/src/herdr_brain/static/pathlinks.js` (`window.PathLinks`,
dual browser-IIFE + CommonJS export like `files.js`) that P132-41 will wire into
`#glance-turns`, `#history-turns` and the terminal backlog.
Branch: `feat/p132-39-pathlinks` (base `main` @ `e70b670e`) · Delivery: single work-unit commit
on the feature branch · Test runner: `node --test tests/js/`.

## Specs (verbatim from brief `P132-39.md`)

- **S1:** Detects `a/b.ts`, `./x.py`, `~/x/y.md`, `/abs/x.go`, and suffixes `:12` / `:12:5` over realistic agent transcript lines with accurate `start`/`end`/`path`/`line`/`col`.
- **S2:** Does NOT match `and/or`, `1.2.3`, `example.com`, `https://example.com/a/b.ts`, `process.env`, or `.map(`.
- **S3:** Lines longer than `MAX_SCAN_CHARS` (8192 chars) return zero matches quickly without ReDoS; `uniquePaths` deduplicates and caps cleanly at 64.
- **S4:** `node --test tests/js/` runs 100% green including `pathlinks.test.js` (pure module, zero DOM globals required).

Scope limits (verbatim): pure module only — do NOT touch `index.html`, `sw.js`, `server.py`,
`cockpit.js`, or `test_karaoke_harness.py` (wiring lands in P132-41).

## Tasks

| ID | S# | Route | Status | Commit |
|----|----|-------|--------|--------|
| T1 | S1-S4 | inline (pure JS module + Node tests, no writer reason: single behavior ~400 lines) | done | feat/p132-39-pathlinks (see L3) |

## Verification evidence

- RED observed first: `node --test tests/js/pathlinks.test.js` failed with the module absent
  (require crash, 0 pass / 1 fail).
- GREEN: `node --test tests/js/pathlinks.test.js` → 26 pass / 0 fail (S1, S2, S3 covered; one
  RED-era expectation was corrected to match Collie's plain-text rules — see L2b).
- Full suite: `node --test tests/js/` → 1195 pass / 0 fail / 0 skipped (S4 ✓).
- No Python changes, no `static/` served-file edits beyond the NEW unwired `pathlinks.js`
  (not referenced by `index.html`/`sw.js`/`server.py` → no `EXPECTED_DIGESTS` re-pin needed);
  browser suite not applicable per brief.
- Differential: change adds two NEW files only; zero existing modules edited → no shared-code
  regression surface.
- Verifier: pending (lead dispatches the fleet verifier per dossier).
- Risk: none (new pure, unwired module; no shared code, no served contract, no DOM).

## Log

- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults (Q1–Q28); briefs ARE the
  approved plan. Original request (dossier): "Execute P132-39 following ODD (RED->GREEN->refactor),
  pure DOM-free module only (do NOT touch index.html, sw.js, server.py or EXPECTED_DIGESTS), run
  node --test tests/js/, and commit cleanly on feat/p132-39-pathlinks."
- L2: Design decisions taken in-scope: API surface is `MAX_SCAN_CHARS` (8192), `findPaths(text)`
  → `[{start, end, raw, path, line, col}]` (line/col keys only when a positive suffix exists, as
  Collie), and `uniquePaths(matches, maxPaths=64)` deduping by `path` (first occurrence wins,
  order preserved — the shape the `POST /workspace/exist` batch of U2/P132-41 consumes).
  Collie's `resolveFilePathLink`/`paneFilesRoot` are NOT ported: Brain resolves candidates
  server-side via `/workspace/exist`, which echoes the requested string back.
- L2b: RED-era test expectation corrected: Collie's plain-text `isPath(path, span=false)` keeps a
  bare `Name.tsx(12,5)` (no folder part) as text; only a path WITH a folder part takes the
  `(12,5)` suffix in plain text (`src/Name.tsx(12, 5)` → line 12 col 5, tested). The bare-name
  exception in Collie is code-span-only (`codeSpanPath`), out of this unit's scope.
- L3 (2026-12-19): T1 done — `static/pathlinks.js` (port of `findFilePaths`: MAX_SCAN_CHARS=8192
  guard, `://`-run exclusion, trimDots, CALL_AFTER, CODE_OBJECTS/MEMBERS/DOMAIN_ENDINGS) +
  `tests/js/pathlinks.test.js` (26 tests pinning S1-S4). ES5-style IIFE + CommonJS dual export
  matching `files.js`. S1-S4 verified above.
