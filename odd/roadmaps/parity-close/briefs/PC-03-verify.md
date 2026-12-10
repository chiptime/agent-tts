## Context

Verify milestone **PC-03 `pairing-expiry`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: other code (auth/device registry), HIGH RISK item 2; also a persisted registry shape (check it stays compatible).
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-03-pairing-expiry`, branch `fix/pc-03-pairing-expiry` @ `3ff55ba`. Baseline: `6895daf`.
- Feature document: `odd/tasks/pc-03-pairing-expiry.md` in that worktree. Read ALL of it, including `## Log`. Writer's dossier: `odd/roadmaps/parity-close/briefs/PC-03.md` in the main checkout (read-only).
- Operator decision D1 (verbatim intent): an expired device frees its label: when a new device is added with the label of an EXPIRED entry, that expired entry is replaced atomically (exactly one entry with that label remains: the new one), and the replacement is audited. A duplicate label of a NON-expired (live or no-`expiresAt`) device is still rejected exactly as today.

## What to probe (in addition to the shared method)

1. Boundaries: `now == expiresAt`, `now` just before, `expiresAt` absent/null, several expired entries, an expired entry with a different label untouched.
2. The old expired bearer token no longer authenticates after replacement; the new one does. Revoke-by-label afterwards removes exactly the new entry.
3. Atomicity/persistence: registry file on disk after replacement (exactly one entry for the label, other entries byte-identical, file mode unchanged); a rejected duplicate leaves the registry byte-identical (hash before/after).
4. Every path that adds devices (POST /pair claim, CLI `devices restore`, any other caller of `add_device`) follows the same rule.
5. Audit: the replacement appears in the audit trail as D1 requires; confirm with `path:line` what is recorded and whether the replacement is distinguishable from a fresh pair (advisory if not, unless D1's "audited" is unmet).
