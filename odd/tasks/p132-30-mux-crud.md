# P132-30 — Mux CRUD port: capabilities + adapters (rename/close tab·pane, split)

Objective: extend the `mux/` layer with honest, evidence-backed CRUD capabilities and adapter methods so P132-31 can expose tab/pane rename/close routes across herdr, tmux and zellij.
Branch: `feat/p132-30-mux-crud` (base `main` @ `e70b670e`) · Carril C (Python `mux/` pure — zero changes to `server.py` or `static/`) · Risk: security, contracts.
Test runner: from `hosts/herdr/brain`, `python -m pytest` with PN-23 sandbox isolation (`mktemp -d` + trap cleanup, never real HOME); live mux suites excluded.

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-30.md` (S1–S5):

- **S1:** Every newly declared capability cell (`rename_tab`, `close_tab`, `rename_pane`, `close_pane`, `split_pane`) carries recorded evidence; attempting to declare a capability without evidence raises `ValueError` (existing `capabilities.py` invariant).
- **S2:** Any adapter lacking a verb refuses honestly with `MuxRefusal` (never approximates or silently succeeds).
- **S3:** `CompositeMux` routes `rename_tab`/`close_tab`/`rename_pane`/`close_pane`/`split_pane` by prefix and includes the child adapter name in refusals.
- **S4:** `zellij` does NOT declare `split_pane` and refuses `split_pane()` with `MuxRefusal`; `herdr` uses CLI argv-only (never raw socket) and wraps only verbs verified via `--help`.
- **S5:** Existing mux contract, capability, composite, tmux, and zellij non-live test suites remain 100% green alongside the new CRUD matrix tests (0 live mux probes executed).

Decision Q17 (approved): inspect `herdr tab --help` and `herdr pane --help` (read-only `--help` ONLY — NEVER run live mutating commands against the operator's Herdr session). Wrap the verified CLI verbs (`herdr tab rename`, `herdr tab close`, plus whatever `herdr pane --help` confirms) via `HerdrClient` (NEVER raw Unix socket). Any verb not present stays honestly undeclared.

Allowed edit surface: `herdr.py` (additive CLI wrappers only; `SEND_KEY_ALLOWLIST`/`PRESET_KEYS` byte-for-byte untouched), `mux/capabilities.py`, `mux/protocol.py`, `mux/composite.py`, `mux/adapters/{herdr,tmux,zellij}.py`, `tests/test_mux_*.py` (non-live), this task file. NOT: `server.py`, `static/`, `tools.py`, `access.py`, `*_live.py`.

## Recorded probe evidence (2026-12-19, this host — all read-only)

- `herdr tab --help` / `herdr pane --help`: verbs `tab rename`, `tab close`, `pane rename`, `pane close`, `pane split` exist (exit 0).
- `herdr tab rename -h`: `Usage: herdr tab rename <TAB_ID> <LABEL>...` (exact argv verified).
- `herdr tab rename` (no args): prints `usage: herdr tab rename <tab_id> <label>`, exit 0 — the argument-count guard, not a mutation.
- `herdr api schema --json` (approved §E2 channel, precedented by `create_tab`): `tab.rename {tab_id, label}` (both required), `tab.close {tab_id}` (TabTarget), `pane.rename {pane_id, label|null}` (label nullable), `pane.close {pane_id}` (PaneTarget), `pane.split {direction: right|down required, target_pane_id?, focus default false, cwd?...}`.
- `herdr --skill` (read-only doc): `herdr pane split --current --direction right --cwd "$PWD" --no-focus`; "An omitted `pane split` target uses the calling pane when `HERDR_PANE_ID` is available"; `pane split` returns the new pane as `.result.pane`; `--pane <ID>` is the pane-command targeting flag family (`pane layout --pane`).
- `tmux list-commands` (this host): `rename-window [-t target-window] new-name`, `kill-window ... [-t target-window]`, `select-pane ... [-T title] [-t target-pane]`, `kill-pane ... [-t target-pane]`, `split-window [-bdefhIklPvWZ] ... [-t target-pane]`.
- `zellij action --help` (this host): `rename-tab-by-id <ID> <NAME>`, `close-tab-by-id <ID>`, `rename-pane [-p PANE_ID] <NAME>`, `close-pane [-p PANE_ID]`.

Herdr `pane split` argv note: the per-pane target flag for split (`--pane <ID>`) is derived from the documented `--pane` flag family + the skill's "omitted target" wording; the skill-documented invocation targets `--current`. Split-specific `--pane` spelling is doc-derived, not live-probed (live probing forbidden); a CLI disagreement fails loudly (non-zero exit → `HerdrError`), never silently.

Zellij `close-pane --pane-id` EXISTS per this host's CLI help, but stays undeclared: the brief names exactly three zellij verbs (`rename-tab-by-id`, `close-tab-by-id`, `rename-pane`) and explicitly excludes only `split_pane`. Follow the approved scope; log the finding (L4) as a P132-31+ follow-up.

## Tasks

- T1 (S1): capability cells `rename_tab`, `close_tab`, `rename_pane`, `close_pane`, `split_pane` in `mux/capabilities.py`; ValueError invariant pinned for the new cells. Route: inline. Commit: 88f4dc48. **DONE** — cells in `CAPABILITY_NAMES`; `test_declaring_a_new_cell_without_evidence_is_refused` (5 params) pins the invariant.
- T2 (S2, S4): `HerdrClient` additive wrappers + herdr adapter delegation + evidence cells (full matrix) + protocol methods. Route: inline. Commit: 88f4dc48. **DONE** — argv shapes pinned per client test; adapter delegation + signature equality pinned in `test_mux_contract.py`; `SEND_KEY_ALLOWLIST`/`PRESET_KEYS` byte-for-byte untouched (no diff in those lines).
- T3 (S2, S4): tmux adapter CRUD behind the PN-04 version guard. Route: inline. Commit: 4ff37adf. **DONE** — argv pinned; old-version refusal test asserts the 3.7 trap; `gone` mapping covered.
- T4 (S2, S4): zellij adapter 3 verbs + honest refusals. Route: inline. Commit: 4ff37adf. **DONE** — `test_split_pane_refuses_unsupported_and_never_spawns` pins S4; honesty edge documented and pinned.
- T5 (S3): `CompositeMux` routing, child-named refusals, split re-prefixing. Route: inline. Commit: 4ff37adf. **DONE** — 8 prefix-routing params + bare-id routing + refusal-naming tests.
- T6 (S5): pins updated + suites green. Route: inline. Commit: 4ff37adf. **DONE** — full unit/API: **6233 passed, 2 skipped, 0 failed** (215.3 s) with live suites excluded; 0 live mux probes; ruff E/F/W clean on all touched files.

## Verification evidence (observed, 2026-12-19)

- RED before implementation: `82 failed, 225 passed` (all failures on the new CRUD surface only; every pre-existing test green).
- Focused suite after WU2: `458 passed` (`test_mux_crud` 73, contract, tmux, zellij, composite, registry, state, keys, recipe_keys).
- Full unit/API (S5): `6233 passed, 2 skipped, 0 failed` in 215.30 s — command per the header, PN-23 sandbox isolation, live suites ignored.
- JS suite: not run — zero JS/static changes (Carril C). Browser tests: not run — no `static/` files touched.
- Verifier: pending (fleet verifier worker dispatched by the lead; this worker did not spawn one per dossier line 12).

## Verification commands

From `hosts/herdr/brain`, each with PN-23 sandbox (`SANDBOX=$(mktemp -d /tmp/p132-XXXXXX)`, `trap 'rm -rf "${SANDBOX:?}"' EXIT`, `HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_*` → sandbox, symlinked `/home/bruno/.cache`):

1. Focused: `python -m pytest tests/test_mux_crud.py tests/test_mux_contract.py tests/test_mux_tmux.py tests/test_mux_zellij.py tests/test_mux_composite.py -q`
2. Full unit/API: `python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`

## Log

- L1 (2026-12-19): operator approved `parity-132` and all 28 defaults (Q1–Q28); the briefs' defaults ARE the approved plan. This milestone owns U1 (§D) of source spec `A132-05-sessions-wt.md` (§C item 1, §E2).
- L2 (2026-12-19): Q17 CLI probes executed read-only per the recorded evidence above; subcommand `--help` on herdr prints ROOT help for 4 of 5 verbs, `-h` works for `tab rename`; RPC shapes pinned via the precedented `herdr api schema --json` channel (§E2 explicitly recommends it over raw socket).
- L3 (2026-12-19): port contract decisions (in-scope, honest-refusal discipline): rename/close return `None` (exit-code truth; success output unverified-live, like `focus_workspace` precedent); `split_pane(pane_id, direction) -> dict {"pane_id": ...}` (needed for routing; composite re-prefixes non-herdr children); direction vocabulary exactly `right`/`down` (herdr schema enum); empty/whitespace labels refuse at the guard (a null-clear argv shape exists for no adapter and is not guessed); tmux/zellij new writes ride their existing honesty machinery (tmux PN-04 version gate; zellij unknown-id exit-0 edge documented on the method).
- L4 (2026-12-19): discovered this host's zellij also supports `close-pane --pane-id <ID>` — NOT declared (outside the brief's named zellij verbs); left as a follow-up note for P132-31+ scope decisions.
- L5 (2026-12-19, closure): both work-unit commits landed (`88f4dc48` WU1, `4ff37adf` WU2); worktree clean, everything committed on `feat/p132-30-mux-crud`. RED observed before implementation (82 failures on the new surface only), GREEN after; full suite 6233 passed / 0 failed. Open item for P132-31: herdr rename/close CLI success OUTPUT is unverified-live (exit-code truth only) — the routes layer should re-list after a write rather than trust any parsed body; `split_pane` returns `{"pane_id"}` parsed from the documented `.result.pane` envelope.
