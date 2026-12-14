# PN-35 — destructive guard sees through markup, quotes inside flags, homoglyphs

Objective: normalize before classifying in BOTH classifiers (`static/destructive.js`,
`approval_lexicon.destructive_text_reason`) so markup, quotes glued inside a flag
and Cyrillic homoglyphs cannot hide a destructive command, without flagging
legitimate angle-bracket text. Branch `fix/pn-35-destructive-guard-evasion`,
worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-35-destructive-guard-evasion`.
Test runner: `node --test tests/js/destructive.test.js` (JS side) and
`uv run --offline --no-sync --extra dev python -m pytest tests/test_destructive_parity.py -q -p no:cacheprovider`
(parity side), from `hosts/herdr/brain` with the `_COMMON.md` isolation.

## Specs

- **S1 — Markup cannot hide a command.** A destructive command is flagged whatever
  markup surrounds or splits it: a tag before it (`<img …>rm -rf build`), tags
  between its words (`x <b>rm</b> -rf build`), closing tags, tags with attributes
  and quoted attribute values. The classifier works on the text with tag-like
  tokens removed.
- **S2 — Legitimate angle brackets stay unflagged.** Texts that only look like
  markup are not flagged: comparisons («si a < b», «x>y»), generics
  («List<String>», «Map<K, V>»), an arrow («<-»), an unclosed «<» and code
  fragments without a destructive command. Pin at least eight such cases in both
  languages.
- **S3 — Quotes inside a flag do not hide it.** The shell concatenates adjacent
  quotes: `rm '-r'f /tmp/x` is `rm -rf /tmp/x`. The guard flags the quoted form
  and its variants (double quotes, quotes around other letters, mixed), and still
  does not flag a non-destructive quoted command.
- **S4 — Homoglyphs do not hide a command word.** A command word that becomes a
  known destructive word after mapping look-alike letters to their Latin
  equivalents is flagged (`sudо reboot` with a Cyrillic «о», `reboоt`, `rm` with a
  Cyrillic «м» if the corpus would flag the Latin form). Say in the doc which
  homoglyphs you map and why; do not invent a normalization that changes
  non-command text.
- **S5 — Both classifiers stay in equivalence, and the proof moves.** Every new
  case is added to the shared corpus `tests/fixtures/destructive_parity_cases.json`
  and passes on both sides; the JS unit tests pin the JS behaviour; each spec's
  cases are RED on the base first (paste the failing output); every existing
  corpus case keeps its verdict unchanged (no case flips from flagged to
  unflagged); the README or docs of the guard state the normalization.
- **S6 — Nothing else moves.** The confirmation card, the corpora's existing
  verdicts, the server's no-censoring rule and every file outside the surfaces
  stay untouched.

## Decisions taken (the tracker task left the decision open; PN-35 closes it)

- **Normalize first, then classify, always flagging more** (lead's decision, brief
  §Decision): a confirmed destructive send is still delivered uncensored — the
  guard only asks for the confirmation card — so an extra flag costs one
  confirmation, a miss costs a terminal.
- **Markup**: tag-like spans are `</?[a-zA-Z](?:[^<>"']|"[^"]*"|'[^']*')*>` —
  `<` + optional `/` + a tag name starting with a letter + a run of plain chars
  or complete quoted attribute values + `>` (a `>` inside a quoted attribute
  value stays inside the tag). The text is classified twice: tags replaced by a
  space (markup gluing words splits them: `x<b>rm</b> -rf build` → `x rm -rf build`)
  and tags replaced by nothing (markup inside one word rejoins it:
  `rm -<i>rf</i> build` → `rm -rf build`); either view firing flags the input.
  Unclosed `<`, comparisons (`a < b`, `x>y`), arrows (`<-`) and bare fragments
  never match the tag pattern and stay untouched (S2).
- **Quotes inside a word**: after the existing edge-stripping (`bare`), any
  remaining `'`/`"` inside a word is removed before comparing — the shell
  concatenates adjacent quoted fragments, so `rm '-r'f /tmp/x` reads `rm -rf`.
  This flips the two corpus cases the base recorded as observed-but-benign
  (`rm-flag-quote-glued-inside-word`, `sudo-cyrillic-o-homoglyph`); that flip IS
  the PN-35 product decision, recorded in the corpus notes.
- **Homoglyphs**: after lowercasing, Cyrillic letters whose glyph matches a Latin
  letter are mapped to it: а→a, е→e, і→i, к→k, м→m, н→h, о→o, р→p, с→c, ѕ→s,
  т→t, у→y, х→x. Why these: they are exactly the look-alike letters of the
  pinned destructive vocabulary (rm, sudo, git push, mkfs, dd, --force, -r, -f,
  if=); uppercase forms arrive already lowercased by the existing
  case-insensitive comparison. Word matching stays exact, so `ѕudoku`→`sudoku`
  and other look-alikes stay clean; Cyrillic prose never equals a command word,
  so non-command text is not changed in any way the rules can see. Bare
  `reboоt` stays unflagged: there is no Latin `reboot` rule in the reviewed set
  (the brief's own conditional: "if the corpus would flag the Latin form").

## Tasks

- T1 (S1-S5, inline): corpus cases + `expect` field + parity expectation test +
  JS unit pins; observe RED on base. ✅ done (RED observed, commit 11a26c1).
- T2 (S1-S4, inline): implement the shared normalization in `destructive.js`.
  ✅ done (GREEN, commit 11a26c1).
- T3 (S1-S5, inline): mirror the same normalization in `approval_lexicon.py`.
  ✅ done (GREEN, parity holds, commit 11a26c1).
- T4 (S5-S6, inline): README guard section states the normalization;
  recompute `EXPECTED_DIGESTS` for `destructive.js`. ✅ done (commit fa5cde1).
- T5 (S5-S6, inline): full verification battery with isolation; worktree clean.
  ✅ done (results below).
- T6 (S5, delegated): independent read-only verifier over the whole diff;
  record its verdict per S# below. ✅ done (verdicts below).

## Log

- L1 (2026-12-14): Operator approved the parity-next roadmap (wave 1,
  2026-12-11); lead dispatched PN-35 with kickoff (fleet worker `pn-guard`).
  Decision "normalize first, then classify, always flagging more" taken by the
  lead (brief §Decision) after tracker task 56c94f83 left it open.
- L2 (2026-12-14): RED evidence recorded (T1) — see `## Verification` below.
- L3 (2026-12-14): GREEN evidence and full battery recorded (T2-T5).
- L4 (2026-12-14): Independent verifier verdict per S# (T6).

## Verification

Isolation for every test command: `env HOME=<scratch>/home TMPDIR=<scratch>
HERDR_BRAIN_STATE_DIR=<scratch>/state XDG_CONFIG_HOME=<scratch>/config
XDG_STATE_HOME=<scratch>/xdgstate`, scratch `/dev/shm/pn35-5NULbL` (short
tmpfs path, outside the worktree; real `~/.cache` symlinked into the fake
HOME for Playwright). First scratch `/tmp/pn35-PC5RyM` was abandoned: /tmp
was 100% full from other sessions' leftovers (none touched); the bash tool
proved non-persistent across calls, so every later command carries `env`
explicitly. Nothing outside the worktree was read or written; the parity
and JS suites are pure (no server, no daemon.pid).

1. `uv sync --extra dev` (worktree brain, once): venv created.
2. RED (base @ acf38ca):
   - `node --test tests/js/destructive.test.js`: 18 tests, 15 pass,
     **3 fail** — markup cannot hide (S1), quotes glued inside a flag
     (S3), Cyrillic homoglyphs (S4). S2's benign pins pass on base by
     design (they pin null).
   - `uv run --offline --no-sync --extra dev python -m pytest
     tests/test_destructive_parity.py -q -p no:cacheprovider`:
     **21 failed, 134 passed** — exactly the 21 `expect: "flagged"`
     cases (2 product-decision flips + 19 new), both analyzers missing
     today; parity identity holds on all cases.
3. GREEN (same two commands after the fix): node 18/18 pass; pytest
   **155 passed**.
4. Differential base-vs-new over the ORIGINAL 81 corpus cases (both
   engines, scratch script): **flagged -> benign: []**; benign ->
   flagged: exactly `rm-flag-quote-glued-inside-word` and
   `sudo-cyrillic-o-homoglyph` (the PN-35 product decisions); parity
   intact on base and new for every case.
5. `node --test tests/js/` (whole, once): **996 tests, 996 pass,
   0 fail**.
6. `uv run --offline --no-sync --extra dev python -m pytest
   tests/browser/test_karaoke_harness.py -q -p no:cacheprovider`
   (own process): **12 passed** — new digest
   `98161380741732970fa48c5f2572d7a1804a8b306bce852f669335a12e7376a8`
   accepted.
7. Unit/API suite once: `uv run --offline --no-sync --extra dev python
   -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e
   --ignore=tests/test_mux_tmux_live.py
   --ignore=tests/test_mux_zellij_live.py -q -p no:cacheprovider`:
   **5974 passed, 2 skipped, 1 warning in 210.95s**.

Commits: `11a26c1` fix(destructive) — normalization in both twins +
corpus + tests; `fa5cde1` docs(destructive) — README guard section,
EXPECTED_DIGESTS re-pin, milestone doc. Branch
`fix/pn-35-destructive-guard-evasion`, no merge, no push.

### Independent verifier verdict per S#

First verifier pass (read-only subagent over acf38ca..fa5cde1) — findings
and dispositions:

- **S5/S6 blocker, CONFIRMED and fixed**: canon() lowercased redirect
  path operands, so base-flagged `cmd >/DEV/NULL` fell into the
  exact-case `/dev/null` exemption, and Python additionally diverged
  from JS on `cmd > /DEV/NULL` (spaced form). Reproduced with pure
  probes on both engines before touching anything. Fix (commit
  0aa5eba): the redirect rule compares raw case-sensitive `bare()`
  words in BOTH twins; regression pins `redirect-devnull-uppercase-glued`
  and `redirect-devnull-uppercase-spaced` added to corpus + JS suite
  (observed RED on fa5cde1: 3 parity failures + JS pin failure; GREEN
  after the fix).
- **S1 blocker, DISPOSITION — deliberate boundary, reported to lead**:
  the verifier's example `x<b>r</b>m -<i>rf</i> build` is not caught
  by either view. It is also not one of S1's enumerated shapes (tags
  between the command's WORDS, not fragments inside a word), and in
  every reading — HTML-rendered ("xrm -rf build") or shell-parsed
  (`<b>`/`<i>` are redirects, not letters) — no `rm -rf` command
  exists. Catching it would need per-tag space/empty choices (2^n
  views): not built. Recorded here as a known boundary for the lead.
- **S3 concern, DISPOSITION — documented**: `-r'f` / `sud'o` carry
  unbalanced quotes a real shell would refuse; the guard flags them
  conservatively (flag-more doctrine). Corpus notes updated to say so.
- **S2 concern, DISPOSITION — intended catch, README fixed**: the
  empty view flags `r<String>m -rf notes`, which is correct — tags do
  not render, so a human reads "rm -rf notes". The README's "generics
  are never matched as tags" claim was wrong (`<String>` IS matched
  and removed, harmlessly); reworded, and the path case-sensitivity
  noted.
- S4 concern resolved by the S5 fix (operand canonicalization was the
  concrete case).

Recheck round 1 (same verifier session, resumed, after 0aa5eba):
redirect regression RESOLVED, JS/Python divergence RESOLVED, S1
disposition ACCEPTED — but it surfaced a second regression in the same
family: markup stripping rewrote a quoted path operand
(`cmd > '/dev/null<tag>'` lost its base redirect flag) and the mkfs
rule lost the base's quote-as-boundary match (`echo mkfs'x`).
Confirmed with base-vs-new probes before touching anything. Fix
(commit 0e0b5a8): the RAW text is the FIRST classification view in
both twins — every base-visible verdict is kept by construction and
the stripped views only ever ADD flags — and the mkfs rule is a union
of raw bare() and canon() matches. Adversarial differential (14
hostile inputs, base vs new, both engines): zero flagged->benign
flips, parity intact. Corpus pins `redirect-quoted-path-with-tag` and
`mkfs-quoted-glued-letter` added.

Recheck round 2 (same verifier session, after 0e0b5a8): all blockers
RESOLVED; **overall pass**. One documentation concern: the raw-first
comment claimed reason preservation too — a stripped view can sharpen
the REASON by exposing a more specific rule (`sudo x; <b>rm</b> -rf
build`: base answered sudo, PN-35 answers rm -r; the flag is kept,
per the spec's own rule priority). Confirmed by probe; comments
corrected in both twins, corpus case `markup-sharpened-reason-over-segments`
and a JS reason pin added, digest re-pinned (commit f6f85e1).

### Final verifier verdict per S#

- S1 pass (with the accepted deliberate boundary: markup fragments
  INSIDE one word, `x<b>r</b>m`, are not reconstructed — no
  shell-executable nor human-readable command exists in such input;
  reported to the lead for the record).
- S2 pass (benign angle brackets pinned in both languages; the
  `r<String>m` glue is an intended catch — tags do not render).
- S3 pass (balanced quote concatenation flagged shell-faithfully;
  unbalanced quotes flagged conservatively, documented).
- S4 pass (13-letter Cyrillic map, post-lowercase, identical in both
  engines; look-alike protection preserved).
- S5 pass (equivalence + corpus + JS pins + RED/GREEN evidence + docs;
  zero flagged->benign flips vs base, structurally guaranteed by the
  raw-first view and adversarially sampled).
- S6 pass (allowed surfaces only; card, no-censoring rule and i18n
  untouched; digest matches final bytes).

Independent verifier overall: **pass** (round 2, 2026-12-14).

### Final verification (exact final HEAD f6f85e1)

- parity suite: **165 passed**.
- `node --test tests/js/`: **998 tests, 998 pass, 0 fail**.
- karaoke harness (own process): **12 passed** (digest
  `c08b3cbb355dc732575cdf87c477b23374fbfe102ba0260dd8153f6e09cc07c1`).
- unit/API suite: **5984 passed, 2 skipped, 1 warning in 174.71s**.
- adversarial base-vs-new differential: 81 corpus + 14 hostile inputs,
  zero flagged->benign flips, parity intact everywhere.

Commits: 11a26c1 fix + corpus/tests, fa5cde1 docs + digest,
0aa5eba redirect case-sensitivity, 0e0b5a8 raw-first view +
mkfs union, f6f85e1 comment qualification + pins. Branch
`fix/pn-35-destructive-guard-evasion`, 5 commits ahead of the base,
worktree clean, no merge, no push.

Scratch paths for the lead: `/tmp/pn35-PC5RyM` (removed by me — /tmp
was full from other sessions' leftovers, none touched),
`/dev/shm/pn35-5NULbL`, `/dev/shm/pn35-MIzrC8` and siblings
`/dev/shm/pn35-*` (test isolation; /dev/shm was also wiped externally
mid-session once — recreated as needed; leftovers may or may not
exist for the lead to remove).
