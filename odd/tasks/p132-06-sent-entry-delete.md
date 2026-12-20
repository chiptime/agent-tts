# P132-06 — stable `id` per sent-log entry + `DELETE /sent/entry`

Objective: additive `id` on every `GET /sent` entry and `DELETE /sent/entry?id=` (unblocks P132-07 SentSheet).
Branch: `feat/p132-06-sent-entry-delete` (base `main` @ `6951df5f`) · Delivery: single slice, no push · Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest tests/test_sent_log.py tests/test_access.py` (PN-23 `/tmp/p132-XXXXXX` sandbox).
Route: inline (small, ~100 changed lines; no writer trigger).

## Specs
- **S1:** Every entry returned by `GET /sent` carries a non-empty deterministic `id` (first 16 hex of SHA-256 over the canonical compact ASCII-JSON encoding `[pane_id, ts, stored masked line]`, so field boundaries cannot be forged) that is identical across repeated reads and store reloads (and never contains raw line text/secrets). Rows identical in pane, timestamp and stored text share one id (no migration, no persisted ids).
- **S2:** `DELETE /sent/entry?id=<id>` removes exactly ONE row (the first match in read order when identical rows share the id; other entries in the same and other panes remain intact, persisted across reload) and emits audit event `sent.entry.delete` with device identity, entry id and outcome only (zero raw text). Unaffected file bytes (blank lines, corrupt rows, trailing newline) stay byte-identical; the write is lock-serialized, 0600 temp fsynced before `os.replace`, and an I/O failure is a 500 (audited `outcome: error`), never a fake 404. The `id` is validated with `fullmatch ^[0-9a-f]{16}$` (400/422 otherwise) BEFORE any log access or audit, so arbitrary request text never reaches the audit trail.
- **S3:** `DELETE /sent/entry?id=<unknown>` returns HTTP **404** and leaves the persisted log byte-identical; missing/empty `id` returns 400/422.
- **S4:** `DELETE /sent/entry` is registered in `access.py` `_WRITE_RULES`: missing Origin or unpaired device returns the ordinary write denial (401/403), verified in route + access tests.
- **S5:** Existing `GET /sent` and `DELETE /sent` behavior and characterization tests remain green; all `tests/test_sent*.py` + `tests/test_access.py` pass in a SHORT `/tmp/p132-XXXXXX` PN-23 `SANDBOX` (`trap 'rm -rf "${SANDBOX:?}"' EXIT`).

## Decisions (in-scope technical details)
- `id` = first 16 hex of `sha256` over the canonical JSON array encoding `[pane_id, ts, stored masked line]` (superseded the initial whole-row-text hash; see L2). Per-row (ts+pane+line), NOT per line text: the same line sent twice / in two panes yields distinct ids so "forget one entry" never wipes other rows (S2). The SentSheet groups `×count` client-side. Hashing the STORED line (not the re-masked output) keeps GET and DELETE consistent regardless of mask-rule changes.
- Rows identical in pane, ts and stored text (same microsecond) share an id; delete removes exactly one (first match in read order).
- Optional `pane_id` query narrows the match (id must also belong to that pane).
- Audit detail carries `entry_id` only (never line text).

## Tasks
- T1 (S1) `sent_log.py`: `entry_id` helper + `id` on `read()` — inline — commit: see Log
- T2 (S2,S3) `SentLog.delete_entry` + `DELETE /sent/entry` route + audit — inline
- T3 (S4) `access.py` `_WRITE_RULES` — inline
- T4 (S5) full suite + differential check — inline

## Log
- L1 (2026-12-19): operator approved parity-132 and all 28 defaults (Q1–Q28); P132-06 brief: stable sha256-16 id per entry in sent_log.py + DELETE /sent/entry route + _WRITE_RULES + audit sent.entry.delete; ZERO edits to static/.
- L2 (2026-12-20): fleet clarification approved. Decisions: (a) id = sha256-16 of canonical compact ASCII-JSON `[pane_id, ts, stored masked text]`; identical rows share ids and DELETE removes exactly the first match; no migration, no persisted ids. (b) Delete is byte-preserving (splits only on `\n`; blank, corrupt and non-UTF-8 rows survive), runs under the write lock, fsyncs a 0600 temp before `os.replace`, best-effort fsyncs the directory, removes the temp on failure and raises `SentLogError` so the route answers 500 (audited `outcome: error`) instead of a false 404. (c) The route requires `ID_PATTERN.fullmatch` (`[0-9a-f]{16}`) before touching the log or audit; malformed ids get 400 and leave no audit trace; audit detail is `{entry_id, outcome: deleted|not_found|error}` only. Evidence: RED 16 failed / 79 passed, GREEN 95 passed (`tests/test_sent_log.py tests/test_access.py`, PN-23 sandbox). No `static/` edits.
- L3: Focused 95 passed; full unit/API 6764 passed, 2 skipped, 1 warning. Independent verifier confirmed S3–S5 and deletion behavior, but did not independently test S1 reload. Its oversized-ID finding exposed a documentation error: 422 is permitted by the fleet clarification. Audit omits untrusted pane_id; RED reproduced its prior exposure, GREEN passed. RDD disabled (clone-local).
- L4: Independent verifier rechecked S1 reload stability (1 passed) and withdrew the oversized-ID finding: HTTP 422 is explicitly allowed, with sent log and audit unchanged. S1–S5 verified; no static edits. Risk: items 1 and 2 (persisted deletion and write authorization).
