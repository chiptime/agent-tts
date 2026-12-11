# PN-02 — Auditoría fail-closed (mask audit.log, audit devices revoke/pair, audit tail)

Branch `fix/pn-02-audit-trail` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-02-audit-trail` · Brief `odd/roadmaps/parity-next/briefs/PN-02.md` · Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest`.

## Specs (verbatim from the brief)

- **S1 — Masked audit trail.** Every string the audit log persists in preview mode passes through `secrets_mask.mask_text` before it is written: a reply containing a fake API key or a multi-line PEM block appears masked in `audit.log`. The line-shape guarantees stay green (JSONL, 0600, redaction of non-allowed detail keys, rotation).
- **S2 — CLI authority changes are audited.** `herdr-brain devices revoke <label>` appends a `device.revoke` line with `via: "cli"` and the device label; `herdr-brain pair` appends a mint line that NEVER contains the pairing code or token. Reuse the existing `_audit(state_dir).record({...})` helper.
- **S3 — Readable trail.** `herdr-brain audit tail [--action X] [--device Y] [-n N]` prints the last N lines, masked, filtered by action and device; it respects the file's 0600 (no permission changes, no copy). Help text and docs updated.
- **S4 — Stable format.** Lines written by the previous version are still read; fields other than the newly masked strings keep their shape (a byte-stable re-check on existing fixtures).

Invariants (brief): mask with the SAME function `sent_log.py:70` uses (`secrets_mask.mask_text`), never a second masker; mask BEFORE truncating, multi-line secrets (PEM) across the joined payload; audit record shape and redaction of non-allowed detail keys unchanged — place `via` so the existing redaction logic keeps it; do NOT touch `server.py`.

Risk: item 1 (persisted audit format) and item 2 (audit trail / secret handling). One commit per spec; independent verifier required before acceptance.

## Tasks

- T1 [S1] inline — mask every surviving string in `audit._sanitize` with `mask_text` before newline-collapse/truncate; docstring notes. RED/GREEN in `tests/test_audit.py`. Commit: pending.
- T2 [S2] inline — `pairing_cli.cmd_devices_revoke` records `device.revoke` `{label, via: "cli"}`; `cmd_pair` records `pair.mint` `{via, label?, expires_in_s?}` (never code/token); `via` added to `METADATA_KEYS` (attribution twin of `by`). RED/GREEN in `tests/test_pairing.py`. Commit: pending.
- T3 [S3] inline — new `audit_reader.py` (read side: tail, parse, action/device filter, mask-on-read, 0600 respected); `ops_cli` verb `audit tail [--action X] [--device Y] [-n N]`; `bin/herdr-brain` dispatch + help; USAGE/docstrings. RED/GREEN in `tests/test_cutover.py` (+ new `tests/test_audit_reader.py`). Commit: pending.
- T4 [S4] inline — byte-stable fixture re-check: previous-format lines parse through the reader; secret-free lines render byte-identical through the new sanitizer. RED/GREEN in `tests/test_audit.py`/`tests/test_audit_reader.py`. Commit: pending.

## Log

- L1 (2026-12-11): Operator approved roadmap + wave 1; briefs are the approved plan ("los briefs SON el plan aprobado"). Original kickoff message: "[herdr-fleet parity-next -> pn-audit] Kickoff de tu hito PN-02 ... Lee y ejecuta tu dossier de tarea en /home/bruno/.local/state/herdr-fleet/parity-next/dossiers/pn-audit.md. Reporta al lead con herdr-fleet report parity-next pn-audit --token ... --kind done (o question / blocker)."
