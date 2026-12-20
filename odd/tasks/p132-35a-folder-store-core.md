# P132-35a — Pure `folder_store.py` (favourites 0600 + roots-bounded complete/browse)

Objective: standalone module `hosts/herdr/brain/src/herdr_brain/folder_store.py` (+ `tests/test_folder_store.py`); zero edits to `server.py`, `access.py`, `static/`.
Branch: `feat/p132-35a-folder-store-core` (base `main` @ `6951df5f`) · Delivery: single work unit · Runner: `uv run --extra dev python -m pytest tests/test_folder_store.py` from `hosts/herdr/brain` inside a short `/tmp/p132-XXXXXX` sandbox.
Route: inline (one unit, below the parallel-writer threshold; no explorer/verifier trigger fires beyond the Risk line below).

## Specs

- **S1 (Favourites rules):** `star(path, starred=True, offered_paths=...)` accepts only offered paths, raises `"folders.unknown"` for unoffered paths, caps at 12 and raises `"favourites_full"` on the 13th, and `starred=False` removes idempotently.
- **S2 (Roots containment & zero oracle):** `complete_folders` and `browse_folders` NEVER list outside the union of `roots`; `..`, control chars, non-existent paths, paths outside roots, and symlinks escaping roots ALL yield the single uniform `"unknown-path"` error (verified with escaping file/dir symlinks and relative `..`).
- **S3 (Strings-only store):** Loading/listing favourites executes ZERO `stat`/`lstat`/`exists` calls on the stored favourite paths (verified with an `os.stat` spy probe).
- **S4 (0600 atomic & corrupt-safe):** Persisted file is `0600` inside `0700` dir with atomic replace (no `.tmp` leftover); corrupt or wrong-shape JSON reads as `[]` without overwriting the corrupt file on disk.
- **S5 (Caps & tests):** `complete_folders` caps at 30 + `truncated`, `browse_folders` caps at 200 + `truncated`, `is_git` flag accurate; `tests/test_folder_store.py` passes (RED->GREEN observed) and `ruff check` is clean in a SHORT `/tmp/p132-XXXXXX` PN-23 `SANDBOX` (`trap 'rm -rf "${SANDBOX:?}"' EXIT`).

Assumptions (marked, not requirements): `complete_folders`/`browse_folders` accept only an absolute path (no `~`, no relative); `roots` may be strings/`PathLike` or objects with `.path`; a root of `/` is dropped (fail closed).

## Tasks

- [x] T1 (S3, S4): favourites store load/list strings-only + atomic 0600 write, corrupt-safe — route inline — commit: see Log
- [x] T2 (S1): `star` rules (offered-only, cap 12, idempotent unstar) — route inline — commit: see Log
- [x] T3 (S2, S5): roots-bounded `complete_folders` / `browse_folders` with uniform `unknown-path`, caps, `is_git` — route inline — commit: see Log

## Verification

- RED: `tests/test_folder_store.py` before the module: `ImportError: cannot import name 'folder_store'` (collection error).
- GREEN: `python -m pytest tests/test_folder_store.py -q` (sandboxed): 58 passed.
- Mutation probes (reverted): dropping symlink containment -> 2 failed; dropping the hidden-dir rule -> 4 failed; dropping the offered-only check -> 1 failed.
- Full unit/API suite (sandboxed, ignoring browser/e2e/live mux): 6782 passed, 2 skipped, 1 warning.
- Lint: `uvx ruff check --config engine/pyproject.toml` (repo baseline E4/E7/E9/F) on the module, tests and `pins_store.py`: all checks passed.
- Differential check: not applicable, no existing file or shared helper was modified (new module only, not yet imported by anything).
- Per-`S#` independent verdict: verifier pending (to be dispatched by the lead).

Risk: item 2 (security: roots containment, no symlink oracle) and item 1 (new persisted 0600 file; no existing data changed).

## Log

- L1 (2026-12-19, operator approval of parity-132 and all 28 defaults): "The operator approved `parity-132` and all 28 defaults (`Q1–Q28`) on `2026-12-19`: the defaults in these briefs ARE the approved plan."
