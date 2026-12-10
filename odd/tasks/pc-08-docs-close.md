# PC-08 `docs-close` — parity-close documentation close

Objective: close the parity-close documentation — re-measure and refresh the
brain unit/API baseline note in `AGENTS.md`, add the PC-02 e2e engine-gate
note and the service-venv warning, and mark the 25 PASS boxes of PC-06b
(plus the PC-03-fixed duplicate-label box) in `docs/paridad/`.
Branch `docs/pc-08-docs-close`, worktree `agent-tts-worktrees/pc-08-docs-close`,
base `0d6d16f` (main @ `c3e764e` + PC-02 commit). Delivery: docs-only
commits of `AGENTS.md`, `docs/prds/herdr-brain-on-demand-context.md`
(tracked, edited in this worktree) and this doc; `docs/paridad/` is outside
git (edited in place, backup taken first). Test runner: brain unit/API suite
(docs-only milestone — the run is the S1 measurement itself).

## Specs

- **S1** — `AGENTS.md` brain baseline note: the line "Pre-existing baseline: 14
  environment-dependent failures in `test_doctor`, `test_launcher_repair`,
  `test_resolve`, and `test_systemd_template` (`herdr-bin`/homebrew discovery)
  fail identically on base." is obsolete. Re-measure in this worktree (from
  `hosts/herdr/brain/`, `uv run --extra dev python -m pytest tests/
  --ignore=tests/browser --ignore=tests/e2e`) and replace it with the observed
  result and date. Do not invent numbers.
- **S2** — `AGENTS.md` e2e note, near the Browser/E2E command, tightened to
  2–3 lines: "e2e needs an interpreter that imports `agent_tts.fallback` and
  the `tts_engine` bridge; in fresh worktrees run `cd engine && uv sync`
  first; without it the `engine_python` fixture fails those tests in under a
  second with the provisioning command; CI installs the engine into the active
  interpreter." (source: `odd/roadmaps/parity-close/briefs/PC-08-note-from-PC-02.txt`, read-only)
- **S3** — `AGENTS.md` service-venv note (one bullet): the main checkout's
  `hosts/herdr/brain/.venv` runs `herdr-brain.service` (a `systemctl --user`
  unit); never `uv sync`/`uv run` there (it would upgrade dozens of runtime
  packages because `uv.lock` is unversioned); bump one package with
  `uv pip install --python .venv/bin/python "<pkg>==<ver>"` and restart with
  `systemctl --user restart herdr-brain.service`.
- **S4** — `docs/paridad/`: back up the tree first
  (`tar czf /home/bruno/Code/personal/agent-tts-worktrees/pc-08-docs-paridad-backup.tgz`,
  record size + sha256), then mark `- [x]` with a short evidence note (keep
  each ficha's language, format `— verificado 2026-12-10: <evidence>`)
  "exactly the 25 boxes with verdict `PASS` in
  `odd/roadmaps/parity-close/research/PC-06b-t4-checks.md` (main checkout,
  read-only), plus the box of ficha `01-autenticacion-y-dispositivos.md`
  about duplicate labels ignoring expiry (L10), now fixed by PC-03
  (`6015cf3`, tests in `tests/test_pairing.py`/`test_pairing_api.py`).
  Locate boxes by text. Touch no other box and no other prose. Report counts
  before/after (`rg -c -- '- \[ \]'` and `'- \[x\]'` per file) and the diff
  line count against the backup."

## Tasks

- T1 (S1): re-measure unit/API baseline, rewrite `AGENTS.md` note with
  observed result + date. Route: inline. Status: done — observed
  **5365 passed, 0 failed, 1 warning, 193.93 s** (worktree run, 2026-12-10);
  note rewritten in `AGENTS.md`.
- T2 (S2): add e2e engine-gate note near Browser/E2E command. Route: inline.
  Status: done — new sub-bullet after the Browser/E2E line.
- T3 (S3): add service-venv warning bullet. Route: inline. Status: done —
  new top-level bullet after the Herdr Brain block.
- T4 (S4): backup `docs/paridad/`, mark all boxes (25 PASS + 1 PC-03 fix =
  26), counts + diff report. Route: inline. Status: done. First pass marked
  the 21 boxes living in fichas; the lead then extended/clarified the
  surface (see Log): `docs/paridad/ROADMAP.md` is in zone (the "no
  ROADMAP.md" rule means `odd/roadmaps/*/ROADMAP.md` only) → L317/L324
  marked; `docs/prds/herdr-brain-on-demand-context.md` edited in this
  worktree and committed → L272/L275/L278 marked with PC-06b evidence.

## Log

- L1 (verbatim, fleet kickoff PC-08): "S1. `AGENTS.md` brain baseline note:
  the line 'Pre-existing baseline: 14 environment-dependent failures in
  `test_doctor`, ...' is obsolete. Re-measure in YOUR worktree ... and replace
  it with the observed result and date. Do not invent numbers. S2.
  `AGENTS.md` e2e note: add, near the Browser/E2E command, the note proposed
  by PC-02 ..., tightened to 2–3 lines ... S3. `AGENTS.md` service-venv note
  (one bullet): the main checkout's `hosts/herdr/brain/.venv` runs
  `herdr-brain.service` ... never `uv sync`/`uv run` there ... S4.
  `docs/paridad/`: BEFORE editing, back up the tree ... Then mark `- [x]`
  with a short evidence note ... exactly the 25 boxes with verdict `PASS` in
  `odd/roadmaps/parity-close/research/PC-06b-t4-checks.md` ..., plus the box
  of ficha `01-autenticacion-y-dispositivos.md` about duplicate labels
  ignoring expiry (L10), now fixed by PC-03 (`6015cf3`, tests in
  `tests/test_pairing.py`/`test_pairing_api.py`). Locate boxes by text. Touch
  no other box and no other prose. Report counts before/after ... and the
  diff line count against the backup."
- 2026-12-10: Backup taken BEFORE any edit:
  `pc-08-docs-paridad-backup.tgz`, 119886 bytes,
  sha256 `39193f0111956e9f6a39ccf24d02e176966eddb2c4d4f92cec5e1652bda28fc3`.
  Route declaration: all four tasks inline (docs-only, understood change,
  contained risk — no Writer/Mapping trigger).
- 2026-12-10: Baseline measurement (worktree `hosts/herdr/brain/`,
  `uv run --extra dev python -m pytest tests/ --ignore=tests/browser
  --ignore=tests/e2e`): **5365 passed, 0 failed, 1 warning, 193.93 s**
  (0:03:13). The 14 env-dependent failures did not reproduce; numbers
  copied from the observed summary line, none invented. `AGENTS.md`
  updated (T1), plus T2/T3 bullets.
- 2026-12-10: T4 executed. 21 boxes marked in 14 fichas (the 20 PASS rows
  that live in fichas + 01 L10 fixed by PC-03), each with
  `— verificado 2026-12-10: <evidence>` grounded in the PC-06b row's
  observed result, in each ficha's language. NOT touched: SKIPPED rows,
  OBSOLETA boxes, `docs/paridad/ROADMAP.md` (11/27 before and after), and
  the 2+3 out-of-surface PASS boxes (reported as `question`).
  Counts: unchecked 62 → 41; checked 114 → 135 (+21). Diff against backup:
  exactly 21 removed / 21 added lines across 14 files, no other prose
  (175 diff lines incl. headers/context; scratch `/tmp/opencode/pc08/`).
- 2026-12-10: Lead resolved the open question (zone extension): (1)
  "`docs/paridad/ROADMAP.md` IS in your zone: it is a parity ficha under
  docs/paridad/**; the 'no ROADMAP.md' rule only means
  odd/roadmaps/*/ROADMAP.md. Mark L317 and L324 the same way." (2)
  "docs/prds/herdr-brain-on-demand-context.md (tracked): edit it in YOUR
  worktree and mark L272/L275/L278 with PC-06b evidence. Commit the PRD
  change on docs/pc-08-docs-close (docs-only), update your ODD doc counts
  (26 = 25 PASS + 01 L10)". Executed: ROADMAP.md L317/L324 marked in the
  main checkout (diff vs backup shows exactly those 2 lines); PRD
  L272/L275/L278 marked in this worktree (English evidence, fixed
  `— verificado 2026-12-10:` format; 3 insertions/3 deletions, PRD
  byte-identical to main checkout before the edit). Final counts:
  `docs/paridad/` unchecked 62 → 39, checked 114 → 137 (ROADMAP.md
  11/27 → 9/29); PRD unchecked 5 → 2, checked 2 → 5 (remaining unchecked:
  the real-model eval row and the OBSOLETA gates row, both intentionally
  untouched). Total marked: 26 = 25 PASS + 01 L10.
