# P132-14a — Módulo puro `uploads.py` (magic bytes, límite 10 MB, 0700/0600, sweep TTL 48 h)

Objective: standalone, security-hardened `hosts/herdr/brain/src/herdr_brain/uploads.py` for pane
image/text attachments, fully decoupled from `server.py` (Carril C — ZERO edits to `server.py`,
`access.py`, or `static/`) so `P132-14b` can wire `POST /pane/upload` in a tiny clean PR.
Branch: `feat/p132-14a-uploads-core` (worktree `p132-14a-uploads-core`) · Runner:
`uv run --extra dev python -m pytest` from `hosts/herdr/brain` with PN-23 `/tmp` SANDBOX isolation.
Risk line: security + persisted data (new module only; no existing behavior touched).

## Specs (verbatim from `odd/roadmaps/parity-132/briefs/P132-14a.md`)

- **S1:** `check_content_length` and streaming `save_upload` raise `UploadTooLargeError` for payloads > max bytes (default 10 MiB, configurable via `HERDR_BRAIN_MAX_UPLOAD_MB`) BEFORE buffering unbounded data (verified with a chunk generator asserting early stop!).
- **S2:** Magic bytes win over client `Content-Type` and filename: a real PNG named `note.txt` saves with `.png` + `image/png`; plain text named `fake.png` or `Content-Type: image/png` is REJECTED; SVG (`<svg ...>`) is REJECTED regardless of filename/Content-Type; PNG/JPEG/GIF/WebP magic headers all pass.
- **S3:** Stored files land ONLY under `<state_dir>/uploads` (dir mode `0700`, file mode `0600`), atomic write leaves no `.tmp`, and hostile `pane_id` / `filename` (`../../etc/passwd`, `a/b\x00c`) can never escape `<state_dir>/uploads`.
- **S4:** Empty (0-byte) payloads and arbitrary binary garbage (e.g. ELF/ZIP/random bytes) are rejected cleanly with typed errors (`UploadInvalidError` / `UploadUnsupportedMediaError`).
- **S5:** `sweep_expired_uploads` removes files older than TTL (default 48 h) using injectable clock, leaves fresh files intact, never follows symlinks outside `<uploads_dir>`, and handles missing dir gracefully.
- **S6:** `tests/test_uploads.py` passes (RED->GREEN observed) and full unit/API suite passes with 0 failures in a SHORT `/tmp/p132-XXXXXX` PN-23 `SANDBOX` (`trap 'rm -rf "${SANDBOX:?}"' EXIT`).

Allowed edit surface: `src/herdr_brain/uploads.py` (NEW), `tests/test_uploads.py` (NEW), this file.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S1 (caps: `max_upload_bytes`, `check_content_length`, `read_bounded`, streaming early-stop) | inline | done | be8b2522 |
| T2 | S2 (magic-byte sniff + SVG guard + plain-text allowlist) | inline | done | be8b2522 |
| T3 | S3+S4 (0700/0600 atomic save, `SavedUpload`, hostile ids, empty/garbage) | inline | done | be8b2522 |
| T4 | S5 (`sweep_expired_uploads`, injectable clock, symlink/missing-dir safety) | inline | done | be8b2522 |
| T5 | S6 (RED observed → GREEN, full unit/API suite in SANDBOX) | inline | done | be8b2522 |
| T6 | S1+S2 verifier blockers B1-B4 (BOM-svg bypass, check-before-append, strict content-length, sync iterable async) | inline | done | 0eab2b6d |
| T7 | S2 verifier-v2 evasions (DOCTYPE internal subset, >8 KiB padding) | inline | done | (T7 commit) |

## Log

- L1 (2026-12-19): operator approved parity-132 and all 28 defaults; this milestone brief
  (`P132-14a.md`) is the approved plan. Baseline `main` post-Lote-2 @ `8016d5e9`.
- L1 evidence: RED observed (module absent → `ImportError: cannot import name 'uploads' from
  'herdr_brain'` on the full new test file), then GREEN after implementation.
- T1..T5 verified at commit `be8b2522` (module + tests, 1156 authored lines — above the 400-line
  heuristic because the module ships with its full RED-first suite per the brief's S6; one coherent
  security behavior, no artificial split).
- Route note: all tasks inline (carril C pure module + tests; no writer reason, no parallel units).
- Verification commands (each in PN-23 SANDBOX `mktemp -d /tmp/p132-XXXXXX` with
  `trap 'rm -rf "${SANDBOX:?}"' EXIT`, isolated HOME/TMPDIR/state/XDG):
  - `ruff check src/herdr_brain/uploads.py tests/test_uploads.py`: All checks passed!
  - `python -m pytest tests/test_uploads.py -q`: 94 passed (RED→GREEN observed).
  - `python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e
    --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`:
    6615 passed, 2 skipped, 0 failed, 200.02 s.
- In-scope design decisions (documented for P132-14b):
  - `check_content_length` is STRICT by default (`overhead_bytes=0`; `101 > 100` raises). Callers
    checking the *encoded* multipart body opt in to Collie's 64 KB slack with
    `overhead_bytes=MULTIPART_OVERHEAD_BYTES` (`MAX_UPLOAD_OVERHEAD` kept as alias); the hard byte
    cap is enforced on file content by the streaming read — one rule, two enforcers.
  - Plain-text allowlist mirrors Collie `TEXT_EXTS` verbatim; a Content-Type claiming `image/*`
    with non-raster bytes is refused (S2), and text Content-Types map onto the allowlist when the
    filename claims no extension.
  - Sweep SKIPS symlinks (never follows, target untouched) per brief S5; subdirectories ignored;
    boundary mtime (`== now - ttl`) is kept (strict `<`, Collie parity).
  - Typed errors carry `http_status` (413/400/415) so P132-14b maps responses directly.
- Verifier p132-uploads-v @ d03cf918 raised 4 blockers; fixed in the follow-up fix commit (T6):
  - B1 (S2 security): UTF-8 BOM + `<svg/>` as `note.txt` was accepted. `_looks_like_svg` now strips
    UTF-8/16/32 BOMs, whitespace, XML prolog/PIs, DOCTYPE and comments before the root check
    (unterminated prolog/comment fails closed if `<svg` follows); `<svgx/>` is no longer a false
    positive. Regression tests: BOM+svg for 5 name/type combos (nothing written), 11 hidden-svg
    payloads, 4 benign-text payloads still accepted.
  - B2 (S1): `_append_bounded` checks `len(buf)+len(chunk) > max_bytes` BEFORE appending (sync +
    async); test spies on the buffer to prove the oversized chunk is never copied.
  - B3 (S1): `check_content_length(declared, max_bytes, overhead_bytes=0)` strict; tests for
    101>100, exact cap, opt-in overhead.
  - B4: `read_bounded_async`/`save_upload_async` accept bytes, async iterables AND sync iterables
    (`[b'hello']`, generators); regression tests incl. cap on sync iterable.
  - RED observed on the old module (15 failed / 106 passed), GREEN after: `python -m pytest
    tests/test_uploads.py -q`: 121 passed; `uvx ruff check src/herdr_brain/uploads.py
    tests/test_uploads.py`: All checks passed! (ruff is not in the brain `dev` extra.)
  - Risk: item 2 (security: SVG guard) + item 3 contract (check_content_length default changed,
    module unreleased/unconsumed so no external caller yet).
- Verifier p132-uploads-v2: B2-B4 and S1-S6 PASS; 2 SVG evasion edge cases fixed in T7:
  - (A) `<!DOCTYPE svg [ <!ENTITY a "b"> ]><svg onload=1/>`: `_skip_doctype` now tracks quotes,
    `[...]` nesting and comments until the matching outer `>`; any `<!DOCTYPE svg` (case-insens.,
    optional prefix) is rejected before its subset is skipped.
  - (B) >8192-byte padding/comment before `<svg/>`: `_SVG_WINDOW` removed; the scan is linear over
    the whole payload (already bounded by the upload cap), index-based (no per-step slice copies);
    unterminated comment/PI/DOCTYPE fails closed when `<svg` follows.
  - RED on the previous module: 8 failed / 128 passed. GREEN: `python -m pytest
    tests/test_uploads.py -q`: 136 passed; `uvx ruff check` on both files: All checks passed!
  - Risk: item 2 (SVG guard hardening, no consumers yet).
- Verifier recheck: pending (lead to dispatch).
