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
  JS unit pins; observe RED on base. Commit `test(...)`.
- T2 (S1-S4, inline): implement the shared normalization in `destructive.js`.
  Commit `fix(...)`.
- T3 (S1-S5, inline): mirror the same normalization in `approval_lexicon.py`.
  Commit with T2 (one behavior, both twins, parity needs them together).
- T4 (S5-S6, inline): README guard section states the normalization;
  recompute `EXPECTED_DIGESTS` for `destructive.js`. Commit `docs(...)`.
- T5 (S5-S6, inline): full verification battery with isolation; worktree clean.
- T6 (S5, delegated): independent read-only verifier over the whole diff;
  record its verdict per S# below.

## Log

- L1 (2026-12-14): Operator approved the parity-next roadmap (wave 1,
  2026-12-11); lead dispatched PN-35 with kickoff (fleet worker `pn-guard`).
  Decision "normalize first, then classify, always flagging more" taken by the
  lead (brief §Decision) after tracker task 56c94f83 left it open.
- L2 (2026-12-14): RED evidence recorded (T1) — see `## Verification` below.
- L3 (2026-12-14): GREEN evidence and full battery recorded (T2-T5).
- L4 (2026-12-14): Independent verifier verdict per S# (T6).

## Verification

(Filled during T5/T6 with the exact commands and observed results.)
