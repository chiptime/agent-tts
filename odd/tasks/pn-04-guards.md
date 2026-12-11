# PN-04 — Guardias fail-closed: tmux < 3.7 y Pi fuera del Steer

Objective: fail-closed write guard in the tmux adapter (D3) and demote Pi's
steer membership to the honest refusal (D15). Branch `fix/pn-04-guards`,
worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-04-guards`.
Delivery: one commit per spec (S1, S2, S3), tests and docs together.
Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest`.

## Specs

- **S1 — tmux guard (D3).** With tmux older than 3.7, or a version that cannot be determined, every WRITE operation of the tmux adapter is refused with a named reason (`refused`, the detected version, and a reference to the upstream trap); reads keep working. With tmux 3.8 the behavior is byte-identical: the existing `tests/test_mux_tmux.py` expectations do not change.
- **S2 — Pi demoted (D15).** A steer request on a Pi pane answers the canonical honest steer refusal (422) and `/herd` no longer announces `can_steer: true` for Pi. Every other harness keeps exactly its current membership.
- **S3 — Explainable refusals.** The refusal text names the cause and what to do; it is covered by tests and the docs mention both guards.

## Tasks

- T1 (S1) — tmux write guard: `_ensure_supported_version` in `mux/adapters/tmux.py`, version parsed once from the existing `tmux -V` source (`probe()` warms it; first write resolves lazily), refuse via `MuxRefusal("refused", ...)`; guard tests in `tests/test_mux_tmux.py` (20 new); contract test setup pre-seeds 3.8. Route: inline. Commit: f0e8e24. RED observed (TypeError before implementation) → GREEN 152 passed (test_mux_tmux + contract + registry).
- T2 (S2) — Pi out of `STEER_HARNESSES` in `send_receipts.py` (interrupt recipe KEPT); table tests rewritten in `tests/test_send_receipts.py` (demotion + tools-level canonical 422 refusal pin). Route: inline. Commit: da8f21c. RED observed (2 failed) → GREEN 87 passed.
- T3 (S3) — refusal texts name cause + remedy + upstream trap (part of T1, pinned by guard tests) and `docs/mux-guards.md` documents both guards. Route: inline. Commit: 244b1fc.

## Log

- L1 (2026-12-11): Operator approved the parity-next roadmap and wave 1 (dossier briefs PN-04 + _COMMON are the approved plan). Evidence: audit AU-06-mux §4/E1 (tmux <3.7 fails open; `probe()` already parses the version; `window-size manual` + window creation SEGFAULTs the server, upstream tmux #4849) and PC-06c-t4-live (Pi steer probe unreproducible); decisions D3 and D15 of 2026-12-11.
- L1a (2026-12-11): Surface note — removing `pi` from `STEER_HARNESSES` necessarily flips `tests/test_stop_capabilities.py:79` (`can_steer` pinned True for pi) and its comment; that file is OUTSIDE the allowed edit surfaces. Reported `question` to the lead asking to add exactly that path. All in-surface work proceeded.
- L2 (2026-12-11): Verification evidence (from `hosts/herdr/brain`, `python -m pytest`):
  - Focused: `tests/test_mux_tmux.py tests/test_mux_contract.py tests/test_mux_registry.py`: 152 passed. `tests/test_send_receipts.py`: 87 passed.
  - Unit/API suite once: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e`: **4 failed, 5483 passed, 181 s** (baseline main: 0 failed, 5466 passed). ALL 4 failures are direct consequences of the approved specs in files OUTSIDE the allowed edit surfaces: `tests/test_mux_recipe_keys.py::TestTmuxAdapterRecipeKeys::test_a_footer_letter_translates_as_a_literal` (S1: its direct `TmuxAdapter` construction has no version → fail-closed), `tests/test_server_reply.py::TestMultiplexerReplyParity::test_tmux_pane_reply_returns_a_verified_receipt` and `..._write_refusal_propagates` (S1: same), `tests/test_stop_capabilities.py::test_herd_entries_carry_the_capability_keys_per_harness` (S2: pi `can_steer` pinned True at line 79). Reported `question` to the lead for exactly those 3 paths.
  - JS once: `node --test tests/js/`: 927 pass, 0 fail.
  - Browser: not needed (no `static/` change per PN-04 brief).
  - Live mux tests never run (brief invariant).
- L3 (2026-12-11): Independent verifier verdict per S#: **pending** — the only read-only verifier available to this session (`gentle-ai-verify` subagent) failed at launch with "The usage limit has been reached" (exhausted provider limit; not retried). Self-checks above stand as the worker's own verification, NOT the independent verdict; the lead spawns a separate verifier worker.
- L4 (2026-12-11): Lead granted 3 test paths as a necessary consequence of S1/S2 with no owner among active workers: `tests/test_mux_recipe_keys.py`, `tests/test_server_reply.py` (setup-only: pre-seed version 3.8 like the test_mux_tmux helper, no assertion changes) and `tests/test_stop_capabilities.py:79` (pi → `can_steer` False, comment citing D15). No production code touched in this step. Commit: 7342718.
- L5 (2026-12-11): Final verification evidence: focused (recipe_keys + server_reply + stop_capabilities + mux_tmux + send_receipts): 212 passed. Full unit/API suite once: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e`: **5487 passed, 0 failed** (baseline main: 5466 passed, 0 failed; +21 = the new guard/demotion tests). JS: `node --test tests/js/`: 927 pass, 0 fail. Browser: not needed (no `static/` change). Version-resolution guarantee pinned by tests: `test_lazy_version_resolves_once_per_adapter` (two writes, exactly ONE `-V`) and `test_probe_warms_the_guard` (write after probe adds no second `-V`) — one cached `tmux -V` per adapter, never per request. Verifier: still pending (lead launches it on done).
