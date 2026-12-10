## Context

Verify milestone **PC-09 `destructive-parity`** of `odd/roadmaps/parity-close/ROADMAP.md`. Change kind: other code (test-only parity harness).
- Writer worktree (read-only for you): `/home/bruno/Code/personal/agent-tts-worktrees/pc-09-destructive-parity`, branch `test/pc-09-destructive-parity` @ `6718549`. Baseline: `0d64f9a`.
- Feature document: `odd/tasks/pc-09-destructive-parity.md` (read ALL). Brief: `odd/roadmaps/parity-close/briefs/PC-09.md` (main checkout, read-only). Box asked: parity ficha 03 L10 "automate the equivalence of the JS and Python destructive analyzers".

## What to probe

1. Bite test (most important): in a scratch copy, mutate ONE analyzer at a time (e.g. drop a redirect rule or change a reason string in `static/destructive.js`; separately in the Python analyzer) and show the parity test fails naming the case; restore → green. A harness that stays green under a one-sided mutation is a blocker.
2. The JS side really loads the shipped `static/destructive.js` (not a copy) and the Python side the shipped analyzer; the case corpus covers each rule in both catalogs at least once (list any rule with no positive case).
3. Your own extra cases (quoting, unicode lookalikes, multiple separators, very long lines): any divergence between analyzers found by you is reported as a finding with both verdicts (a pre-existing divergence is an advisory for a product decision, not a blocker of this test).
4. Skip behavior when `node` is missing is explicit and does not mask failures when it is present; `static/` byte-identical to baseline.
