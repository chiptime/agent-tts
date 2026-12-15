# PN-20 — Presets speak the reference grammar and confirm/danger markings

Objective: expand the preset key grammar to what the live herdr dialect accepts (`shift+tab`, F-keys, alt-chords), and add operator-authored `confirm` (commands) / `danger` (presets) markings rendered honestly by the dock. Branch `feat/pn-20-preset-grammar` · delivery `ask-on-risk` (window active → commit-ready, lead commits) · test runner: `python -m pytest` from `hosts/herdr/brain` + `node --test tests/js/` + browser harness in its own process, all with `_COMMON.md` isolation.

## Specs

- **S1 — The live dialect decides admission, nothing else does.** Probe the real send path against a DISPOSABLE pane: `shift+tab` (and spelling variants: `shift+tab`, `S-Tab`-style if the dialect has one), `f1`…`f12`, `alt+f1`…`alt+f12`. Document every probe verbatim (command, output, accepted/rejected) in your milestone doc. The allowlist admits ONLY names proven accepted live; names the dialect rejects are documented as rejected with the exact error, and stay out. If the harness dialect rejects something the audit asked for, that finding is the result — report it, never force it.
- **S2 — Presets reach a live pane with the new names.** A `[[keys]]` row using admitted new names validates end-to-end (`operator_config` normalize + allowlist + the brain's own send guard) and a live press reaches the disposable pane correctly; `MAX_SEND_KEYS` stays 8; every existing preset row keeps byte-identical validation and behavior (differential on the validation battery).
- **S3 — `confirm` on commands.** `[[commands]]` rows admit an optional `confirm` marking (additive: rows without it load and behave exactly as today). Sending a marked command ALWAYS goes through the confirmation card first — even when the destructive lexicon would pass its text; cancel, Escape, backdrop and any error leave zero sends; an honest badge explains why the card appeared.
- **S4 — `danger` on presets.** `[[keys]]` rows admit an optional `danger` marking (additive). A marked preset follows the launcher pattern: first tap arms, second tap sends, `409 confirmation_required` re-arms; unmarked presets keep today's one-tap behavior exactly.
- **S5 — The dock renders the markings honestly.** Marked commands/presets are visibly distinguishable (badge/icon); every label stays a TEXT node; new touch targets measure ≥44 px at 390×844 (Playwright bounding rect, not CSS reading); every new string exists in `es` and `en`; every served file you edit gets its digest re-pinned in `tests/browser/test_karaoke_harness.py`.
- **S6 — Contracts additive, nothing else moves.** Old TOMLs without the new fields load identically (differential over the validation battery); launchers' existing `confirm`/`danger` untouched; the `/state` payload stays additive (C5); README and docs (key grammar section, dock section) updated; `server.py`, `tools.py` and every file outside the surfaces untouched — a needed seam there is a `question`, never a silent widening.

## Allowed edit surfaces (from the brief + the lead's B1 adjudication)

- `hosts/herdr/brain/src/herdr_brain/herdr.py` (allowlist + the brain's send guard only)
- `hosts/herdr/brain/src/herdr_brain/operator_config.py` (validators + fields + docs strings)
- `hosts/herdr/brain/src/herdr_brain/server.py` (B1 adjudication: ONLY the `operator_config_route` payload projection — the two additive fields `confirm`/`danger`; NOTHING else)
- `hosts/herdr/brain/src/herdr_brain/static/dock.js`
- `hosts/herdr/brain/src/herdr_brain/static/index.html` (dock styles only)
- `hosts/herdr/brain/src/herdr_brain/static/i18n/` (es/en strings)
- `hosts/herdr/brain/tests/` (unit), `tests/js/` (dock), browser harness for the dock surface
- `hosts/herdr/brain/tests/browser/test_karaoke_harness.py` (`EXPECTED_DIGESTS` only)
- `hosts/herdr/brain/README.md`, `hosts/herdr/brain/docs/` (grammar + dock sections)
- `odd/tasks/pn-20-preset-grammar.md`

## Tasks

- T1 (S1, inline) — **DONE**: live dialect probes against disposable herdr workspace `w16` (created `--no-focus`, destroyed after); every probe verbatim in `### S1` below. Verdict: `shift+tab`, `f1`–`f12`, `alt+f1`–`alt+f12` admitted; `S-Tab`/`shifttab` rejected (stay out); alt+arrows documented-only.
- T2 (S2, inline) — **DONE (validation + live)**: `PRESET_KEY_ALLOWLIST` (19 dialog + 25 probed) on the dedicated preset door `send_preset_keys`; `validate_keys` against it; RED→GREEN observed; 126-pin differential green; end-to-end live proof (`send_keys` argv identical — pre-refactor, re-pinned by unit argv tests). **SEND-wiring seam #2 pending (L10)**: `/operator/preset` still routes through the dialog gate until the lead adjudicates tools.py+operator_preset.
- T3 (S3, inline) — **DONE (client+validators+payload)**: `confirm` field end-to-end (TOML → validator → payload → dock card); dock card flow RED→GREEN, fail-closed, honest reason; 35/35 dock unit + 25/25 browser.
- T4 (S4, inline) — **DONE (client+validators+payload)**: `danger` field end-to-end; preset two-tap arm/disarm (kind-prefixed), 409 re-arm tolerance scoped to danger rows; unmarked one-tap pinned unchanged.
- T5 (S5, inline) — **DONE**: badges as CSS ::before (labels stay the only TEXT node — pinned by unit + browser injection-style assertions); marked rows ≥44×44 px measured via Playwright `boundingClientRect` at 390×844; es/en titles + card reason (locale-parametrized browser tests, pre-load localStorage); digests re-pinned, karaoke harness 12/12.
- T6 (S6, inline) — **DONE**: README key-grammar + dock sections updated (es/en n/a — docs are English); old TOMLs load identically (full 6033-test battery green = differential); launchers untouched; `/state` untouched; server.py diff = the adjudicated operator_config_route projection only.

## Verification (observed, 2026-12-14, all with `_COMMON.md` isolation in `/dev/shm/pn20*`)

- Focused RED→GREEN: client guard + validators (7 RED → green), dock unit (21 RED → 35/35), route payload (2 RED → green).
- `node --test tests/js/`: **1017 passed, 0 failed**.
- Browser dock harness (own process): `tests/browser/test_operator_dock.py` → **25 passed**.
- Karaoke digest harness (own process): `tests/browser/test_karaoke_harness.py` → **12 passed** (4 re-pins verified against served bytes).
- Full unit/API once (mux-live ignored): **6033 passed, 2 skipped, 0 failed** (after the L9 redesign; the pre-redesign run caught the 6 coupling pins that drove it).
- ruff: n/a for brain (no ruff config in brain's pyproject; it is the engine's tool).

## Verdict per S#

- **S1 MET** — probes verbatim, admission = dialect.
- **S2 MET (complete)** — validation + live dialect + the full send wiring (seam #2 adjudicated and implemented): `[[keys]]` with new names validates end-to-end and reaches a live pane through `/operator/preset` → `tools(preset=True)` → `send_preset_keys` → the exact probed argv; `MAX_SEND_KEYS` 8 unchanged; the 6036-test battery is the differential.
- **S3 MET** — `confirm` end-to-end (TOML → validator → payload → dock card, fail-closed, honest reason).
- **S4 MET** — `danger` end-to-end (TOML → validator → payload → dock two-tap, 409 re-arm, unmarked one-tap pinned).
- **S5 MET** — badges honest paint, labels TEXT (injection pins green), ≥44×44 px Playwright-measured at 390×844, es/en complete, digests pinned (karaoke 12/12).
- **S6 MET** — additive everywhere; server.py confined to the two adjudicated projections (`operator_config_route`, `operator_preset` call); tools.py confined to the adjudicated `send_keys_to_pane` preset mirror; nothing else moved.

## Independent verifier

**Pending lead dispatch** — per the dossier rule ("if this fleet has a dedicated verifier worker, do NOT spawn gentle-ai-verify yourself"), no in-session verifier was run; the lead spawns verification over this diff.

## Known gaps

1. ~~Seam #2~~ RESOLVED (L11): wiring implemented and verified end-to-end.
2. Card-reason wording (the shared card's fixed prefix `confirm.matched`) — ACCEPTED by the lead as advisory; not pursued.
3. Alt+arrow keys: accepted by the live dialect with correct bytes (documented in S1) but NOT admitted — outside the brief's probe set; follow-up for the lead to consider.

## Known blocker (routes to the lead)

- B1: the `/operator/config` payload projection (`server.py`, `operator_config_route`, ~lines 5077-5105) builds each row dict from explicit fields, so the new `confirm`/`danger` markings cannot reach the dock without a server.py edit — a FORBIDDEN surface. Client-side work (T3-T5) is built against the proposed additive wire shape (`"confirm": row.confirm`, `"danger": row.danger`, same style as the existing `no_prompts`), but the wire seam itself is the lead's decision. Reported as `question` with exact path and reason.

## Log

- L1 (2026-12-11, quoted from `_COMMON.md`): "The operator approved the roadmap and wave 1 on 2026-12-11: the defaults in these briefs ARE the approved plan. Start now; no plan approval is needed in your tab."
- L2 (2026-12-14 13:08): dossier received. Worktree was cut from `main` @ `d17e62c` before the brief existed; fast-forwarded to `9c41e4a` (brief + roadmap note only, no code change) so the brief lives in this worktree. Working-hours window ACTIVE (Monday 13:xx CET) → everything stays commit-ready, uncommitted (per `_COMMON.md`; lead commits after the window).
- L3 (2026-12-14 13:10): environment ready — `uv sync --extra dev` done in this worktree's `hosts/herdr/brain`. `herdr status`: server 0.9.1 running, protocol 22. `HERDR_ENV` unset in this session → probes must not use `--current`/focused-pane paths; disposable workspace created with `--no-focus` only.
- L4 (2026-12-14 13:15): S1 probes executed — verbatim transcript below (T1).

### S1 — live dialect probes (herdr 0.9.1, server protocol 22, 2026-12-14 ~13:15-13:30 CET)

Setup: disposable herdr workspace `w16` ("pn20-probe PN-20 S1", `--no-focus`, cwd `/dev/shm/pn20-probe`); root pane `w16:p1` hosting a disposable opencode 1.19.5 agent (name `pn20probe`); second pane `w16:p2` (tab `w16:t2`) running `cat -v` for byte-truth. Layer A = the exact production argv (`herdr agent send-keys <pane> <key>`), Layer B = `herdr pane send-keys w16:p2 <key>` with `pane send-text` markers, observed via `herdr pane read`. Full raw transcript: `/dev/shm/pn20/s1_probes.log` (scratch, reported to lead). No operator pane, workspace, tab or focus was touched; every probe targeted only `w16:p1`/`w16:p2`.

Layer A (acceptance, verbatim outcomes):

| probe (verbatim command suffix) | result |
|---|---|
| `esc`, `enter` (baseline) | `{"result":{"type":"ok"}}` exit=0 |
| `shift+tab` | `{"result":{"type":"ok"}}` exit=0 |
| `shift+Tab` | `{"result":{"type":"ok"}}` exit=0 (case normalized by herdr) |
| `Shift+Tab` | `{"result":{"type":"ok"}}` exit=0 (case normalized by herdr) |
| `S-Tab` | REJECTED: `{"error":{"code":"invalid_key","message":"unsupported key S-Tab"}}` exit=1 |
| `shifttab` | REJECTED: `{"error":{"code":"invalid_key","message":"unsupported key shifttab"}}` exit=1 |
| `f1`…`f12` (each) | `{"result":{"type":"ok"}}` exit=0 (all 12) |
| `F1` | `{"result":{"type":"ok"}}` exit=0 (case normalized) |
| `alt+f1`…`alt+f12` (each) | `{"result":{"type":"ok"}}` exit=0 (all 12) |
| `alt+F1` | `{"result":{"type":"ok"}}` exit=0 (case normalized) |
| `alt+left` / `alt+right` / `alt+up` / `alt+down` (extra evidence, NOT in brief probe set) | `{"result":{"type":"ok"}}` exit=0 (all 4) |

Layer B (byte truth, cat -v visible output, one line per group with literal markers):

- `esc` → `^[` · `enter` → CR
- `shift+tab` / `shift+Tab` / `Shift+Tab` → `^[[Z` (all three spellings)
- `f1`→`^[OP` `f2`→`^[OQ` `f3`→`^[OR` `f4`→`^[OS` `f5`→`^[[15~` `f6`→`^[[17~` `f7`→`^[[18~` `f8`→`^[[19~` `f9`→`^[[20~` `f10`→`^[[21~` `f11`→`^[[23~` `f12`→`^[[24~` · `F1`→`^[OP`
- `alt+f1`→`^[[1;3P` `alt+f2`→`^[[1;3Q` `alt+f3`→`^[[13;3~` `alt+f4`→`^[[1;3S` `alt+f5`→`^[[15;3~` `alt+f6`→`^[[17;3~` `alt+f7`→`^[[18;3~` `alt+f8`→`^[[19;3~` `alt+f9`→`^[[20;3~` `alt+f10`→`^[[21;3~` `alt+f11`→`^[[23;3~` `alt+f12`→`^[[24;3~` · `alt+F1`→`^[[1;3P`
- `alt+left`→`^[[1;3D` `alt+right`→`^[[1;3C` `alt+up`→`^[[1;3A` `alt+down`→`^[[1;3B`

Live-press proof on the agent pane: `herdr agent read pn20probe --source visible` before/after one `herdr agent send-keys pn20probe shift+tab` — the opencode TUI header changed verbatim `┃  Plan · GLM-5.3-Flash Z.AI Coding Plan` → `┃  Compaction-Fallback · GLM-5.3-Flash Z.AI Coding Plan` (diff evidence in `/dev/shm/pn20/vbefore.txt` / `vafter.txt`).

**S1 verdict:** the dialect admits `shift+tab` (canonical, lowercase), `f1`…`f12`, `alt+f1`…`alt+f12`. REJECTED by the dialect (stay out): `S-Tab`, `shifttab` — the reference spelling is `shift+tab`, and the brain's `_normalize_preset_key` already maps author variants (`Shift+Tab`, `Escape`) to canonical lowercase before admission, so herdr's own case normalization is never relied upon. Extra evidence only (NOT admitted this milestone — outside the brief's probe set, reported to lead as follow-up): `alt+left/right/up/down` accepted with correct bytes.

**Admitted additions to SEND_KEY_ALLOWLIST (25 new names):** `shift+tab`, `f1`,`f2`,`f3`,`f4`,`f5`,`f6`,`f7`,`f8`,`f9`,`f10`,`f11`,`f12`, `alt+f1`,`alt+f2`,`alt+f3`,`alt+f4`,`alt+f5`,`alt+f6`,`alt+f7`,`alt+f8`,`alt+f9`,`alt+f10`,`alt+f11`,`alt+f12`.

- L5 (2026-12-14 13:30): T2 GREEN — `SEND_KEY_ALLOWLIST` expanded with the 25 probed names (+ comment recording the live probe); RED observed first (7 failed: 6 client-guard params + validator test). Focused suites after GREEN: `tests/test_herdr.py tests/test_operator_config.py tests/test_server_keys.py tests/test_tools_keys.py` → **126 passed** (the pre-existing validator/rejection pins are the differential battery — all unchanged). End-to-end live (disposable `w16:p1`): `HerdrClient.send_keys('w16:p1', ['shift+tab'])` → `{'ok': True}` and the opencode TUI mode wheel visibly advanced (Plan→Compaction-Fallback→Build); `['alt+f12']` → `{'ok': True}`; `['S-Tab']` → `HerdrError` refused by the brain guard BEFORE any CLI run, error listing the new allowlist verbatim. Disposable workspace `w16` closed (`herdr workspace close w16` → `ok`); post-teardown `workspace list` shows w16 absent, operator workspaces untouched.
- L6 (2026-12-14, lead adjudication, quoted from the fleet prompt): "El lead adjudica tu seam B1: superficie ampliada con hosts/herdr/brain/src/herdr_brain/server.py SOLO para operator_config_route (~5077-5105): los dos campos aditivos que propusiste (confirm en commands, danger en key_presets, mismo estilo que no_prompts). NADA mas de server.py. C2: eres el unico writer de server.py ahora." → Allowed edit surfaces gain `hosts/herdr/brain/src/herdr_brain/server.py` restricted to `operator_config_route`'s payload projection (the two additive fields). B1 resolved; remaining list ordered by the lead: locale-test fixes → digests → docs + final suites → doc → report done.
- L7 (2026-12-14 13:2x): dock unit RED→GREEN recorded (21 RED → 35/35 GREEN, `node --test tests/js/dock.test.js`); i18n keys added to es/en; dock styles added to index.html; browser dock suite first run 22 passed / 2 failed — the 2 failures are a TEST expectation bug (post-load `setLocale()` does not repaint dock titles: the dock repaints only on family/pane change, pre-existing app semantics), fix = persist the locale in localStorage BEFORE the harness load.
- L8 (2026-12-14 14:2x): locale tests fixed (`dock_harness(locale=...)` seeds `localStorage['brain:locale:v1']` pre-load) → browser dock suite **25/25 GREEN**. Route tests RED observed → B1 seam implemented: `operator_config.py` gains `confirm` (Command) / `danger` (KeyPreset) boolean fields with no_prompts-style shape validation; `server.py operator_config_route` (+8/−2, the ONLY server.py change) serves both as explicit booleans. Suites: operator_routes/operator_config/herdr → 125 passed; validator boolean pin → 42 passed. JS suite **1017 passed**; karaoke digest harness **12 passed** (4 digests re-pinned: `/`, `/dock.js`, `/i18n/es.js`, `/i18n/en.js`).
- L9 (2026-12-14 14:4x): **full unit/API suite caught a real coupling**: widening the SHARED `SEND_KEY_ALLOWLIST` leaked the new grammar into doors PN-20 never probed — 6 failing pins: `test_mux_keys.py` (the mux adapters derive `SENDABLE_KEYS` from the constant; a mux/tmux/zellij TRANSLATION of the new names was never probed live) and `test_menu_hints.py` (dialog-recipe sendability derives from it too). **Redesign (fail-closed, the repo's own recipe precedent):** `SEND_KEY_ALLOWLIST` restored to the dialog 19 (dialog door, mux, recipes, menu_hints all byte-identical again); new `PRESET_KEYS` + `PRESET_KEY_ALLOWLIST` (44 names = 19 + 25 probed) on a dedicated preset door `HerdrClient.send_preset_keys` (same `_send_keys_validated`, same production argv); `operator_config.validate_keys` now validates against `PRESET_KEY_ALLOWLIST`; README corrected (`/pane/keys` stays the dialog set; the probed grammar is preset-door-only). Rerun of the affected suites: **291 passed** (mux_keys, menu_hints, herdr, operator_config, operator_routes, server_keys, tools_keys, mux_recipe_keys).
- L10 (2026-12-14 14:4x): **SEAM #2 pending lead adjudication** — presets at SEND time still ride `tools.send_keys_to_pane` → `client.send_keys` (dialog gate), so a preset with a probed new name would be refused with `unsupported key` at send. Required wiring (both files FORBIDDEN by the brief): `tools.py send_keys_to_pane` gains `preset: bool = False` routing to `send_preset_keys` exactly like the existing `recipe=True` pattern (~3 lines), and `server.py operator_preset` route passes `preset=True` (1 line). Everything else stays byte-identical; old presets (dialog-set names) keep working through the unchanged path meanwhile (fail-closed: the gap only affects NEW names, which refuse loudly instead of mis-sending).
- L11 (2026-12-14 ~15:0x, lead adjudication #2, quoted from the fleet prompt): "El lead adjudica tu seam #2 (S2 send wiring): superficie ampliada con hosts/herdr/brain/src/herdr_brain/tools.py SOLO send_keys_to_pane (el parametro preset: bool = False -> send_preset_keys, espejo exacto de recipe=True) y hosts/herdr_brain/server.py SOLO la ruta operator_preset (preset=True). NADA mas en ninguno de los dos. El diseño de restaurar las 19 del dialogo y crear PRESET_KEY_ALLOWLIST separada es CORRECTO y queda asi." — and: "Gap del card reason (prefix confirm.matched, confirm.js fuera de superficie) queda ACEPTADO como asesoria — no lo persigas." Wiring implemented RED→GREEN: tools-level (preset routes to send_preset_keys, dialog door sees NOTHING; without the flag the dialog door serves as always) + route-level (preset=True recorded by the LaunchTools double; new route test rides `shift+tab` end-to-end). One test double (`SentTools` in `tests/test_sent_log.py`) needed its `send_keys_to_pane` signature mirrored (recipe/preset kwargs) — tests are a granted surface. Final batteries: browser dock + karaoke **37 passed**; JS **1017 passed**; full unit/API **6036 passed, 2 skipped, 0 failed** (two consecutive clean runs; one intermediate run showed a single failure in `test_sent_log` that was the stale double signature and did not reproduce after the fix).
- L12 (2026-12-14 ~15:1x): window still ACTIVE → everything commit-ready, uncommitted. Change set: 15 modified files + the milestone doc (896+ authored lines at L9 snapshot; +~120 with seam #2). Scratch left for the verifier: `/dev/shm/pn20/` (S1 transcripts, before/after TUI diffs, probe scripts), `/dev/shm/pn20-probe/` (disposable workspace cwd).
