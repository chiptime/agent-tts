# PC-09 destructive-parity — test-only parity suite

Objective: automate that the PWA analyzer (`static/destructive.js`) and the
Python twin (`approval_lexicon.destructive_text_reason`) return identical
verdicts on one shared corpus of hostile and benign shell lines.
Branch: `test/pc-09-destructive-parity` · Base: `main` @ `0d64f9a` · Type: bug/D2, test-only.
Test runner: `hosts/herdr/brain` via `uv run --extra dev python -m pytest` (own processes).

## Specs

- S1 (user, verbatim): "One shared list of cases (hostile and benign shell lines: `rm -rf` variants, `>`/`>>`/`word>/abs/path` redirects to system paths, quoting/escaping, benign lookalikes) is fed to BOTH analyzers and the test asserts identical verdicts (destructive yes/no and the reason id where both expose one). Run the JS side with `node` (already used by `node --test tests/js/`) in a subprocess from the pytest module, loading `destructive.js` the way `tests/js/destructive.test.js` does; skip with a clear reason only if `node` is missing."
- S2 (user, verbatim): "If the analyzers DISAGREE on any realistic case: do not change product code. Keep the case in the list marked as a known divergence (xfail-strict with the case and both verdicts), and report a `question` to the lead naming each divergence: deciding which side is right is a product decision."
- S3 (user, verbatim): "Checks (C4): your module, `node --test tests/js/destructive.test.js`, `tests/test_dialog_guard.py`; prove `static/` is byte-identical to base."
- Zone (authorized edits): `hosts/herdr/brain/tests/test_destructive_parity.py` (new),
  `hosts/herdr/brain/tests/fixtures/destructive_parity_cases.json` (new),
  this doc. `static/destructive.js` and `src/herdr_brain/approval_lexicon.py` are read-only.
- Assumption (marked): "reason id where both expose one" = the exact Spanish reason string
  both analyzers return (`destructive_text_reason` / `isDestructiveInput` return the reason,
  not a separate id); rule-name catalog order parity is pinned additionally.

## Tasks

- T1 (S1) Create shared corpus fixture `tests/fixtures/destructive_parity_cases.json` — route: inline.
  DONE: 76 cases across rm-recursive / git-force-push / sudo / force-flag / dd / mkfs / redirect
  (>, >>, glued `word>/abs/path`, `2>`, `2>>`, `&>`, `&>>`, `>|`, `:>`) / quoting+escaping /
  separator scoping / rule priority / benign lookalikes / empty input.
- T2 (S1) Create `tests/test_destructive_parity.py` — route: inline.
  DONE: node subprocess via CommonJS `require` of `static/destructive.js` (same file and
  mechanism as `tests/js/destructive.test.js`), one node process computes all verdicts;
  module-level skip when `node` is missing (`node not on PATH: …`).
- T3 (S2) Divergence hook — route: inline. DONE (unused): fixture schema supports
  `known_divergence` (xfail-strict asserting both recorded verdicts). Observed result:
  ZERO divergences on all 76 cases — the two analyzers agree exactly (verdict + reason
  string + rule catalog order/names/reasons). No product question triggered.
- T4 (S3) Checks — DONE, all observed green from `hosts/herdr/brain/`, each in its own process:
  - `uv run --extra dev python -m pytest tests/test_destructive_parity.py -q` → 80 passed (76 parity + 2 corpus integrity + 2 rule catalog), 0.11s
  - `node --test tests/js/destructive.test.js` → tests 14, pass 14, fail 0
  - `uv run --extra dev python -m pytest tests/test_dialog_guard.py -q` → 13 passed
  - static byte-identity vs base `0d64f9a`: `git diff --stat 0d64f9a -- hosts/herdr/brain/src/herdr_brain/static/` = empty; per-file sha256 of every base static file == worktree file (0 mismatches).

## Log

- L2 (2026-12-10, lead correction batch): independent verifier destparity-v PASS S1-S3 on 6718549
  (0 divergences on 31 extra cases). Lead asked to add 5 adversarial cases to the fixture
  ("in project style, with the verdict both analyzers give today"): `"rm" -rf /tmp/x`,
  `rm '-r'f /tmp/x`, `rm　-rf /tmp/x` (U+3000), `sudо reboot` (U+043E), `cmd1 |cmd2 > /etc/passwd`.
  Verdicts probed empirically on BOTH analyzers before writing notes — all 5 agree exactly:
  1) destructive rm-recursive; 2) benign (quote inside the word defeats the flag rule; a real
  shell would still run -rf — recorded as observed, changing it is a product decision);
  3) destructive rm-recursive (U+3000 is whitespace on both sides); 4) benign (Cyrillic
  homoglyph defeats exact program match); 5) destructive redirect-system-path.
  Checks re-run: `pytest tests/test_destructive_parity.py -q` → 85 passed (81 parity + 4).
  No divergence: S2 still not triggered, product code untouched.
- L1 (2026-12-10, user request verbatim): "Milestone PC-09 `destructive-parity` … S1. One shared
  list of cases … is fed to BOTH analyzers and the test asserts identical verdicts … S2. If the
  analyzers DISAGREE … S3. Checks (C4): your module, `node --test tests/js/destructive.test.js`,
  `tests/test_dialog_guard.py`; prove `static/` is byte-identical to base. Close with a `Risk:`
  line, commit, report `done` with SHA, case count, and divergences (if any)."
