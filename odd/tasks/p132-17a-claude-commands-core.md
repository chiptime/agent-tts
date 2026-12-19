# P132-17a — Pure `claude_commands.py` module (discovery + frontmatter + containment)

Objective: standalone read-only, containment-hardened `claude_commands.py` for P132-17b's route.
Branch: `feat/p132-17a-claude-commands-core` · Worktree: `agent-tts-worktrees/p132-17a-claude-commands-core` · Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain` (PN-23 SANDBOX isolation).
Delivery strategy: `ask-on-risk` (work-unit commits on branch; push/merge stays with operator).

## Specs (verbatim from brief P132-17a.md)

- **S1:** `.md` files under `<repo>/.claude/commands` (and nested subdirs + `<home>/.claude/commands` with injected `home_dir`) are discovered with parsed frontmatter `description` and `argument-hint`, project overriding user on name collision, and empty/missing dirs returning `[]` without error.
- **S2:** A symlinked `.md` file OR symlinked subdirectory pointing outside the commands root is NEVER listed and NEVER opened/read (verified via spy/probe + containment test).
- **S3:** Resource caps are enforced: >200 commands stops at 200; a >64 KiB `.md` file reads only bounded prefix (<=64 KiB) to parse frontmatter without buffering the full file; >256 entries in one directory stops at 256; malformed frontmatter / unreadable `chmod 000` / invalid UTF-8 fail soft without crashing.
- **S4:** `mask_text` masks any secret embedded in `description` or `argument-hint`; `ClaudeCommandCache` hits within 30 s and refreshes after 30 s (injectable clock, bounded key count).
- **S5:** `tests/test_claude_commands.py` passes (RED->GREEN observed) and full unit/API suite passes with 0 failures in a SHORT `/tmp/p132-XXXXXX` PN-23 `SANDBOX` (`trap 'rm -rf "${SANDBOX:?}"' EXIT`).

Additional brief requirements: naming per Claude Code convention (nested subdir -> `subdir:name`), harness-specific user root `<home>/.<harness>/commands` when harness family supplied, entries `{name, description, argument_hint, scope}` with scope `"project"|"user"`, deterministic sort, `MAX_COMMANDS=200`, `MAX_FILE_BYTES=64KiB`, `MAX_DIR_ENTRIES=256`, bounded recursion (`MAX_DEPTH=4`, never follow symlinked dirs), cache keyed `(cwd, harness, home_dir)` with ~64-key cap, ZERO edits to `server.py`/`static/`.

## Tasks

- T1 (S1, S5-focused): RED tests for discovery/naming/precedence/empty-dirs; GREEN module `claude_commands.py`. Route: inline. Commit: `9eae3a0b` — DONE (RED observed: ImportError before module; GREEN: 22 passed)
- T2 (S2, S3, same commit): containment tests (escaping symlinks never read/listed, via `open_spy`) + caps tests (200/64KiB/256/fail-soft). Route: inline. Commit: `9eae3a0b` — DONE
- T3 (S4): masking tests + `ClaudeCommandCache` TTL/LRU tests. Route: inline. Commit: `27a9415a` — DONE (masking+cache implementation landed with the module commit; S4 tests are characterization observed green — module-level RED was the initial ImportError)
- T4 (S5): full unit/API suite in PN-23 SANDBOX. Route: inline. Commit: n/a — DONE: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`: **6551 passed, 2 skipped, 0 failed** in 191.96 s

## Log

- L1 (2026-12-19): Operator approved `parity-132` and all 28 defaults; briefs ARE the approved plan (worker `p132-claudecmd`).
- L1a (2026-12-19): Design decision — PyYAML is NOT a brain dependency and `pyproject.toml` is outside the allowed edit surface, so frontmatter parsing uses a bounded dependency-free line parser (flat `key: value`, quoted strings, minimal `|`/`>` block scalars) instead of full YAML. Divergence from Collie (Bun.YAML): files whose frontmatter block never closes within the 64 KiB bounded read are skipped (Collie drops unparseable frontmatter too); frontmatter-free `.md` files are included with empty description/argument_hint (Collie parity); unknown frontmatter lines are ignored (lenient divergence, tested).
- L1b (2026-12-19): Design decision — `MAX_COMMANDS=200` cap returns the list capped at 200 (S1 shape preserved: plain list, `[]` on empty); no `truncated` meta wrapper (P132-17b can add one at the route layer if needed). Documented in module docstring.
- L2 (2026-12-19): Commit `9eae3a0b` is 717 authored lines (module 356 + tests 361), above the ~400-line heuristic: discovery and its containment/caps hardening are one inseparable security unit (shipping discovery without containment would be the defect the brief guards against). Splitting tests from behavior across commits would have left a mid-branch state where the suite tests a module that does not exist yet.
- L3 (2026-12-19): GREEN-run findings — two test-authoring errors caught and fixed (phantom `nested` expectation in sort test; wrong LRU eviction assumption in cache-cap test). No module changes needed; module semantics verified correct in both cases.
- L4 (2026-12-19): Focused suite observed: `tests/test_claude_commands.py` 30 passed in 0.41 s (PN-23 SANDBOX, HOME/TMPDIR/XDG pointing at `/tmp/p132-XXXXXX`).
- L5 (2026-12-19): Verification evidence — `uv run --extra dev python -m pytest tests/test_claude_commands.py -q`: **30 passed** (SANDBOX isolation per _COMMON). Full unit/API suite (S5/T4): **6551 passed, 2 skipped, 0 failed** in 191.96 s (SANDBOX isolation; baseline in AGENTS.md was 5365 @ 2026-12-10, main has advanced since).
- L6 (2026-12-19): Per-`S#` self-verdicts — S1 ✅ (discovery/frontmatter/precedence/`[]`-on-missing tests), S2 ✅ (escaping file+dir symlinks never listed and never opened via `open_spy`, dangling skipped, contained alias not double-walked), S3 ✅ (200 cap, 64 KiB read bound asserted through open spy, 256-entry cap, chmod 000 / invalid UTF-8 / unclosed frontmatter fail-soft), S4 ✅ (mask on description + argument-hint, mask-before-truncate ≤200, TTL hit/expiry with frozen clock, LRU cap), S5 ✅ (focused 30/30 + full suite 6551/0 under SANDBOX). Independent verifier: pending (lead dispatches per fleet protocol).
