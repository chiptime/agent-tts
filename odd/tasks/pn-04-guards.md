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

- T1 (S1) — tmux write guard: `_ensure_supported_version` in `mux/adapters/tmux.py`, version parsed once from the existing `tmux -V` source (`probe()` warms it; first write resolves lazily), refuse via `MuxRefusal("refused", ...)`; guard tests in `tests/test_mux_tmux.py`; contract test setup pre-seeds 3.8. Route: inline. Commit: <sha>
- T2 (S2) — Pi out of `STEER_HARNESSES` in `send_receipts.py` (interrupt recipe KEPT); table tests in `tests/test_send_receipts.py`. Route: inline. Commit: <sha>
- T3 (S3) — refusal texts name cause + remedy (part of T1) and `docs/mux-guards.md` documents both guards. Route: inline. Commit: <sha>

## Log

- L1 (2026-12-11): Operator approved the parity-next roadmap and wave 1 (dossier briefs PN-04 + _COMMON are the approved plan). Evidence: audit AU-06-mux §4/E1 (tmux <3.7 fails open; `probe()` already parses the version; `window-size manual` + window creation SEGFAULTs the server, upstream tmux #4849) and PC-06c-t4-live (Pi steer probe unreproducible); decisions D3 and D15 of 2026-12-11.
- L1a (2026-12-11): Surface note — removing `pi` from `STEER_HARNESSES` necessarily flips `tests/test_stop_capabilities.py:79` (`can_steer` pinned True for pi) and its comment; that file is OUTSIDE the allowed edit surfaces. Reported `question` to the lead asking to add exactly that path. All in-surface work proceeded.
