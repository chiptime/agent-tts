# P132-46a — Pure persistent pins store (`pins_store.py`)

Objective: pure, fail-closed persistent message-pins store at
`hosts/herdr/brain/src/herdr_brain/pins_store.py`, per-session storage under
`<state_dir>/pins/<safe_session_key>.json`, mirroring Collie
`bridge/pins/store.ts` + approved Q11. Lane C: ZERO edits to `server.py` or
`static/` (HTTP routes live in lane B, P132-46b).
Branch: `feat/p132-46a-pins-store` (base `main` @ `3efe44a1`) · Test runner:
`uv run --extra dev python -m pytest` from `hosts/herdr/brain` with PN-23
SANDBOX isolation.

## Specs

- **S1:** `add_pin` / `list_pins` (newest first) / `delete_pin` work cleanly per `session_key`, with traversal-safe filename mapping (a `session_key` like `../../etc/passwd` cannot escape `<state_dir>/pins/`).
- **S2:** `MAX_PINS = 100`: attempting to add the 101st pin raises a typed limit error (never silently drops existing pins).
- **S3:** `text` > `MAX_PIN_CHARS` (20,000) is masked via `secrets_mask.mask_text` **BEFORE** truncation (verified with secrets including multiline PEM both early and straddling the 20,000-char boundary — saved file on disk contains zero raw secrets).
- **S4:** Corrupt JSON file reads as an empty list `[]` without modifying the corrupt file on disk; valid writes use atomic `os.replace` with `0700` dir and `0600` file permissions.
- **S5:** `sweep_stale` deletes files older than 180 days while keeping fresh ones; all `test_pins_store.py` and full unit/API tests pass in isolated `SANDBOX`.

Brief constants (verbatim): `MAX_PINS = 100`, `MAX_PIN_CHARS = 20_000`,
`ANCHOR_CHARS = 80`, `SWEEP_DAYS = 180`,
`VALID_PIN_KINDS = ("user", "reply", "thinking", "notice", "tool")`.

Collie oracle behaviors mirrored (`bridge/pins/store.ts`): duplicate `item_id`
returns the existing pin cleanly (no second row, no cap spend); corrupt JSON /
wrong version reads as `[]` and the file stays untouched until the next write;
oldest first on disk, `list` newest first; file deleted when the last pin goes;
sweep removes `.json` and `.json.tmp` untouched for > 180 days.

## Tasks

- T1 (S1, S2, S3, S4): RED suite `tests/test_pins_store.py`; GREEN `pins_store.py` — inline. DONE (RED observed: ImportError at collection; GREEN: 39/39 passed).
- T2 (S5): sweep_stale + full unit/API verification — inline. DONE.

## Log

- L1 (2026-12-19): operator approved `parity-132` and all 28 defaults (Q11:
  pins per-session in brain state dir, exactly as Collie). Started T1 RED.
- L2 (2026-12-19): T1 done — commit with `pins_store.py` + 39-test suite.
  RED observed (ImportError, module absent) before GREEN. Two initial test
  bugs found and fixed while greening: (a) provider-key charset
  `[A-Za-z0-9_-]{20,}` greedily swallows a `-`+tail, so test inputs use a
  space separator after the key; (b) sweep test mixed real-time mtimes with
  a frozen clock — both were test-side fixes, module unchanged.
- L3 (2026-12-19): T2 done — focused suite 39 passed; full unit/API
  `python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e
  --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`
  in isolated SANDBOX: 6319 passed, 2 skipped, 0 failed, 215.65 s.
- L4: verifier pending (lead dispatches independent verification).

## Per-S# status

- S1 PASS — roundtrip/newest-first/delete lifecycle + file removal on last
  delete; 11 parametrized traversal/malformed keys refused (nothing written);
  session isolation; duplicate item_id answers existing pin.
- S2 PASS — 101st pin raises `PinStoreLimitError`; existing 100 unchanged;
  duplicate add at cap still answers existing (no cap spend).
- S3 PASS — provider key early masked (`sk-proj-…[masked]` on disk, raw
  absent) with 20,000-char truncation; multiline PEM early and PEM
  straddling the 20,000 boundary (BEGIN at 19,900, END beyond cap) leave
  zero raw bytes on disk; anchor = first 80 chars of masked+truncated text.
- S4 PASS — corrupt JSON and foreign-version file read as `[]` with bytes
  byte-identical after the read, replaced only by the next write; writes are
  atomic `os.replace`, file 0600, dir 0700 (dir mode repaired if pre-existing),
  no `.tmp` leftover; write failure raises `PinStoreWriteError` and memory
  stays as it was.
- S5 PASS — sweep removes `.json`/`.json.tmp` untouched > 180 days (boundary:
  mtime == cutoff kept, strictly older removed; explicit `now` honored;
  missing dir → 0); full unit/API green in isolated SANDBOX (counts above).
