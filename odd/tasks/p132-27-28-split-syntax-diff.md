# P132-27 + P132-28 — Split Diff (`>= 1280px`) + Syntax Highlighting de Diffs

**Objective**: side-by-side diff behind a wide-only per-device toggle + vanilla syntax highlighting in `#files-diff`, zero third-party deps, zero new boot fetches, zero `server.py` edits.
**Branch**: `feat/p132-27-28-split-syntax-diff` (base `3e3d3747`) · worktree `~/Code/personal/agent-tts-worktrees/p132-27-28-split-syntax-diff` · **Delivery**: `single-pr` via the lead (no push/merge by this worker).
**Test runner**: `node --test tests/js/` from `hosts/herdr/brain`; Playwright via `./.venv/bin/python -m pytest` inside a PN-23 `SANDBOX` (`mktemp -d /tmp/p132-XXXXXX` + `trap 'rm -rf "${SANDBOX:?}"' EXIT`, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`).

## Specs

Source: `odd/roadmaps/parity-132/briefs/P132-27-28.md` (operator approved `parity-132` and defaults `Q1–Q28` on 2026-12-19), quoted verbatim.

- **S1 (`27`):** `>= 1280px` dos mitades visibles con divisor y pares `del`/`add` alineados (`boundingClientRect` en Playwright).
- **S2 (`27`):** `390×844` un solo bloque unificado y toggle ausente (`display: none`).
- **S3 (`27`):** preferencia split persiste en `localStorage` tras recargar sin peticiones nuevas (`blocked_requests` vacío).
- **S4 (`27`):** diff de fichero nuevo (solo `+`) queda unificado incluso con split activo.
- **S5 (`28`):** syntax highlight reusando `highlightLine` con escape verificado (`<script>` en el texto nunca crea nodos HTML).
- **S6 (`28`):** `> 2000` líneas → plano sin tokens sintácticos.
- **S7 (`28`):** diff TS/Python muestra `>= 2` tonos sintácticos y el re-render tras poll no pierde color.

Brief details that bind the implementation (verbatim fragments):

- Toggle: `#files-diff-split-toggle`, `type="button"`, `aria-pressed="true"|"false"`, i18n label, `>= 44px`, "hidden via `@media (max-width: 1279px)` (`display: none`)".
- Persistence: "store preference in `localStorage` (guarded with `try/catch`, never sent over network)".
- XSS: "prove `<script>alert(1)</script>` and `<img src=x onerror=1>` create zero HTML elements"; DOM nodes + `textContent` preferred.
- Cap: "diffs exceeding `2000` rendered lines fall back automatically to plain text".
- CSS pin: never add a `var(--panel-2...)` occurrence (count stays 9); keep `#conversation .turn.has-rendered > span:not(.who)`, `#call-drawer`, `sw.js`, karaoke untouched; re-pin `EXPECTED_DIGESTS` for every edited static file.
- Allowed edit surface: `static/diff-model.js`, `static/cockpit.js`, `static/index.html`, `static/i18n/{es,en}.js` (`static/files.js` only if `highlightLine` needed exposing — it is already exported, so untouched), `tests/browser/test_karaoke_harness.py` (digests only), `tests/js/diff-split-syntax.test.js` (new), `tests/browser/test_diff_render.py` (extend) / `tests/browser/test_diff_split_syntax.py` (new), this document.

Assumptions (not in the brief, decided in-scope):
- A1. "Poll refresh" for the diff view = the existing re-fetch paths (`⎇ Cambios` re-tap, per-file chip tap, back chip): the files panel has no timer poll.
- A2. `aria-pressed` mirrors the stored preference (S4 says a new-file diff "queda unificado incluso con split activo"); the layout rule additionally requires `>= 1280px` and a two-sided diff (`DiffModel.diffHasTwoSides`).
- A3. Syntax highlighting degrades to plain text when the file path has no known language (`detectLanguage` → `plain`), matching research §C.2.3.
- A4. The 2000-line cap counts rendered rows (headers + hunks + code rows), i.e. `Cockpit.DiffRender.plan(parsed).rows.length`.

## Tasks

| ID | Specs | Route | Status | Commit / evidence |
|----|-------|-------|--------|-------------------|
| T1 | S1–S4 | inline | done | `8b193432`. RED: Node 24 fail / Playwright 7 fail → GREEN. Node `diff-split-syntax.test.js` (split half) + fake-DOM painter checks; Playwright `test_diff_split_syntax.py` S1–S4 with real `boundingClientRect`. Digests re-pinned for `/`, `/cockpit.js`, both i18n. |
| T2 | S5–S7 | inline | done | The commit that closes this document. `DiffModel.highlightTokens` / `diffSyntaxLang` / `overSyntaxCap` (pure, Node-pinned for losslessness, class whitelisting, entity round-trip, hostile-highlighter input); `cockpit.js` `paintDiffCode` as the single text sink; Playwright S5 (zero injected elements in both layouts, `alert` probe stays 0), S6 (2000 highlighted / 2001 plain), S7 (TS + Python, ≥ 2 hues kept across re-tap, toggle, resize and per-file tap). |
| T3 | digests + task doc | inline | done | Commit 1 pinned its own bytes; commit 2 re-pins `/cockpit.js` (`aed9d333…`) and `/diff-model.js` (`6927b31d…`) to the final bytes. |

**Risk: item 2** (XSS-safe rendering of untrusted diff text — the token painter is a guard, so an independent verifier is required).

Route evidence: no Writer trigger holds — T1 and T2 share `cockpit.js`/`diff-model.js` (not disjoint surfaces, so not parallel units) and the parent context stays under the backstop. The change names high-risk item 2 (XSS-safe rendering of untrusted diff text), so an independent verifier is required; per the dossier the lead dispatches it (`verifier pending` in the report).

Delivery: two work-unit commits, split by unit so the XSS-sensitive token painter (T2) lands alone for native review. T1 is self-contained: split pairs paint code with `textContent` exactly as the unified rows did; T2 then introduces the single text sink (`paintDiffCode`) that both layouts share. Authored lines: T1 +953/−46 (tests ≈ 656), T2 +593/−41 (tests ≈ 459, implementation ≈ 156) — over the ≈400 heuristic because the brief demands RED→GREEN Playwright coverage for seven specs at three viewports; the tests are the bulk, not the implementation.

Verification (final bytes): `node --test tests/js/` 1511 pass / 0 fail · Playwright `test_diff_render.py + test_diff_split_syntax.py + test_karaoke_harness.py` 32 passed in 15.73 s · neighbours sharing the files head (`test_pn05_touch_targets.py`, `test_cockpit_split.py`, `test_workspace_image_ui.py`, `test_agent_tabs.py`) 28 passed in 12.81 s, separate process. Independent verifier: pending (lead dispatches).

## Log

- **L1 (2026-12-31)** — Operator approval of `parity-132` + defaults `Q1–Q28` (2026-12-19, `_COMMON.md`); lead dossier `parity-132/p132-diffui` assigns P132-27 + P132-28 to this tab with standing authorization for local edits, PN-23 sandbox tests and local commits on the feature branch (no merge, push or service restart; stay on `zai-coding-plan/glm-5.4`).
- **L2 (2026-12-31)** — Exploration: `DiffModel.splitLines`/`diffHasTwoSides` (P132-23) already exist and are pinned in `tests/js/diff-model.test.js`; `FilesExplorer.highlightLine`/`detectLanguage` are already exported (returns an entity-escaped HTML string); `renderStructuredDiff` paints unified rows with `textContent` only. Baseline: `node --test tests/js/` 1486 pass / 0 fail; Playwright `test_diff_render.py + test_karaoke_harness.py` 25 passed in 18.04 s.
- **L3 (2026-12-31)** — Design decision: the diff painter never assigns `highlightLine`'s HTML string to an HTML sink. New pure `DiffModel.highlightTokens(line, lang, highlightLine)` converts that string into `{cls, text}` pairs (entities decoded, classes whitelisted, lossless), and `cockpit.js` renders them with `createElement` + `textContent` only. Rationale: S5 prefers zero `innerHTML` risk; defence in depth — worst case of a tokenizer regression is wrong colours, never markup.
- **L4 (2026-12-31)** — Codegraph: this worktree has no `.codegraph/` index; built-in tools were used instead (indexing is the user's decision).
- **L5 (2026-12-31)** — RED observed on both suites before any implementation: Node 24 fail / 1 pass (the 1 is the pre-existing "no tokens for plain text" behaviour); Playwright 7 fail (missing `#files-diff-split-toggle`, no pairs, no token spans).
- **L6 (2026-12-31)** — T1 GREEN (commit 1): `node --test tests/js/` 1498 pass / 0 fail; Playwright `test_diff_render.py + test_diff_split_syntax.py + test_karaoke_harness.py` 29 passed in 15.01 s. Characterization kept: the 13 pre-existing `test_diff_render.py` tests pass unchanged (unified rows, gutters, signs, textContent, per-file tap, error states, DiffModel-absent fallback).
- **L7 (2026-12-31)** — T2 GREEN (commit 2) on the final bytes: `node --test tests/js/` 1511 pass / 0 fail; the three required Playwright files 32 passed in 15.73 s; four neighbouring suites 28 passed in 12.81 s. The whole feature was green before slicing; the slice re-ran green at commit 1 and again at commit 2, so both commits stand on their own.
- **L8 (2026-12-31)** — Differential check (existing behaviour sharing the changed code): `renderColoredDiff` serves the per-file tap and the aggregate chip alike. With the preference off, or below 1280px, both still paint the same `.diff-row` / `data-old` / `data-new` / gutter / sign structure the 13 pre-existing tests pin; the only observable change in the unified view is token spans inside `.diff-code` for known-language files, with identical `textContent`. `detectLanguage → plain` files (`.txt`, `.md`, unnamed chunks) paint exactly as before.
- **L9 (2026-12-31)** — Gotchas met: `open_changes` in `test_diff_render.py` boots at Playwright's default 1280 and only then sets the phone viewport, so a preference seeded before boot crosses the 1280px threshold on that first resize (harmless: nothing is painted yet). `splitLines` yields `del|add`, `pad|add`, `ctx|ctx` for a 1-del/2-add run — the S5 expected texts follow that order. A context row's leading space is stripped by the parser (`"keep = 1"`).
- **L10 (2026-12-31)** — Next step is the lead's: independent verification of S1–S7, then integration. No push, merge or service restart was performed.
