# P132-42 — `Turn.parts` estructurado (claude + codex) en `/history` con `mask_text`

**Objective:** Add structured `parts` to transcript `Turn` records (Claude + Codex connectors) served
by `/history`, with `mask_text` applied BEFORE truncating on every string field including `+` diff
lines (Q10). Zero `server.py`/`static/` edits. Enables P132-43 ToolCards V2.
**Branch:** `feat/p132-42-turn-parts` (worktree `/home/bruno/Code/personal/agent-tts-worktrees/p132-42-turn-parts`)
**Delivery strategy:** single feature branch, work-unit commits on it; no push/merge.
**Test runner:** `python -m pytest` from `hosts/herdr/brain` with PN-23 SANDBOX isolation
(`SANDBOX=$(mktemp -d /tmp/p132-XXXXXX)` + `trap 'rm -rf "${SANDBOX:?}"' EXIT` in the same invocation).

## Specs (verbatim from brief P132-42)

- **S1:** Payload is strictly additive: turns without `parts` omit the `"parts"` key (differential test proves byte-identical output for existing history payloads), and existing `Turn.text` is unchanged.
- **S2:** Every string field in `parts` (thinking text, tool summary, path, and EVERY diff line including `+` lines, plus multiline PEM) passes through `mask_text` **BEFORE** truncation (verified with secrets placed in `+` lines and across truncation boundaries).
- **S3:** Diff lines per tool card are capped at ≤32 (with a truncation count/flag when clipped), and oversized part text is capped cleanly after masking.
- **S4:** Tool status mapping works for both Claude and Codex fixtures: unmatched `tool_use` → `"running"`, `is_error` → `"failed"`, permission denial → `"denied"`, normal result → `"done"`; `Edit`/`Write` produces `added`/`removed` counts and `{sign, text}` diff lines; `thinking` emits `{kind: "thinking", text: ...}`.
- **S5:** All new `test_turn_parts.py`, existing transcript/history tests, and full unit/API suite pass in isolated `SANDBOX`.

Allowed edit surface (verbatim): `transcript_readers/base.py`, `transcripts.py`,
`transcript_readers/codex.py`, `history_view.py`,
`tests/test_turn_parts.py` (new) + existing transcript/history tests if characterization
assertions need extension, `odd/tasks/p132-42-turn-parts.md`.
Do NOT touch `server.py`, `static/`, `reader.py`, or other connectors.

## Tasks

- T1 (S1): `Turn.parts` field + additive payload — base.py field, history_view `_turn_dict`
  includes `"parts"` only when present; differential byte-identical test for legacy payloads. Route: inline. ✅ c23fda32
- T2 (S2): masking-before-truncation in `_parts_payload` — every string field incl. `+` lines and
  multiline PEM (joined-diff detection via `mask_runs`), then char caps. Route: inline. ✅ c23fda32
- T3 (S3): caps — ≤32 diff rows with truncated flag + total (build-time AND serving-edge),
  part char cap after masking, max parts per turn (40). Route: inline. ✅ c23fda32
- T4 (S4): Claude extractor (transcripts.py) — tool_use/tool_result matching, statuses
  running/failed/denied/done, Edit/Write diffs, thinking parts. Route: inline. ✅ 5d5c5fa1
- T5 (S4): Codex extractor (codex.py) — reasoning → thinking, function_call/output matching by
  call_id, statuses, apply_patch diff. Route: inline. ✅ 5d5b7340
- T6 (S5): full verification — new suite, existing transcript/history suites, unit/API suite in SANDBOX. Route: inline. ✅ (see Log L4)

## Log

- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults (Q1–Q28); briefs are the
  approved plan. Q10 approved masking `+` diff lines always, before serving.
- L2 (2026-12-19): Design decisions recorded — `Turn.parts` is `Optional[Tuple[dict, ...]]`
  (frozen-dataclass immutability); connectors emit RAW parts (store never rewrites bytes), masking
  + caps happen at the serving edge in `history_view._turn_dict` (same pattern as `turn.text`);
  diff rows capped at build time too so the in-memory tuple stays bounded; joined-diff masking
  catches multiline PEM across diff rows; Claude parts attach tool_results harvested from
  user events during the reverse scan; Codex groups reasoning/function_call/function_call_output
  items into the FOLLOWING assistant message (a group followed by a user message is dropped);
  text-only turns get no `parts` (zero payload overhead on plain prose).
- L3 (2026-12-19): RED→GREEN observed — suite first failed on the missing base constants
  (ImportError, RED), went green after implementation (31 passed). Characterization extension:
  `test_transcripts.py::test_limits_to_recent_turns` compared whole-`Turn` equality; now compares
  (role, text) since the fixture's bash tool_use legitimately carries parts. Commits are
  green-per-commit slices: 1d7126cf (base schema) → 5d5c5fa1 (claude) → 5d5b7340 (codex) →
  c23fda32 (serving).
- L4 (2026-12-19): Verification evidence (PN-23 SANDBOX, mktemp + trap in the same invocation):
  - `pytest tests/test_turn_parts.py`: 31 passed.
  - Focused regression: `pytest tests/test_transcripts.py tests/test_transcript_readers.py tests/test_history_page.py tests/test_history.py tests/test_evidence_transcripts.py tests/test_call_history_api.py`: all green (1 characterization extension noted in L3).
  - Full unit/API: `pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`: **6311 passed, 2 skipped** in 208.84 s.
  - ruff unavailable in this worktree's brain venv (not a dev extra here); lint skipped, noted as gap.
  - JS/browser suites not run: zero `static/`/`server.py` edits (Carril C), per brief verification matrix.
- L5 (2026-12-19): Verifier: pending — no independent verifier ran inside this session; the lead
  should dispatch one over the branch diff.
