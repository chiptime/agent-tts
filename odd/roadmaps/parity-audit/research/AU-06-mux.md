# AU-06 — Multiplexores, envíos, Stop y Steer (fichas 07 y 16)

Audit 2026-12-11 · base `main` @ `842c85a` · worker `au-mux` · read-only (C1).
Scope: `docs/paridad/07-multiplexores-tmux-zellij.md`, `docs/paridad/16-envios-stop-y-steer.md`,
`docs/paridad/ROADMAP.md` F7e T1 / F7f (L313-324), `docs/multiplexer-live-probes.md`,
`odd/roadmaps/parity-close/research/PC-06c-t4-live.md`. One observed run:
`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_send_receipts.py -q -p no:cacheprovider`: **86 passed in 0.83s**.
`*_live.py` mux tests were NOT run (brief). All paths relative to `hosts/herdr/brain/` unless noted.

## A. Status

| # | Item (ficha + short label) | State | Evidence |
|---|---|---|---|
| 1 | 07 L7 composite mux (herdr+tmux+zellij at once) | DONE | `src/herdr_brain/mux/composite.py:65` (ORIGIN_PREFIXES), `registry.py:84-120` (comma list → CompositeMux), `composite.py:312-357` (probe/caps merge with `origins:*` facts); tests `test_mux_composite.py` (44) + `test_mux_contract.py` (17) |
| 2 | 07 L8 verified sends tmux/zellij isolated | DONE | `mux/adapters/tmux.py:214-249` (`_paste_text`: stdin→private `herdr-paste-<uuid>` buffer, `paste-buffer -d -S`, submit rides same invocation); `mux/adapters/zellij.py:248-263` (`write-chars` + `write 10`); suites 55+45 tests; live 23/23 (PC-06c row 3) |
| 3 | 07 L9 switch mux session from PWA | DONE (herdr workspaces only) | `static/app.js:1125-1161` (`section()`), `:1194-1244` (render, chips min-height 44px), `tests/js/spaces-switch.test.js`; `composite.py:186-194` `focus_workspace` is herdr-only — tmux/zellij sessions are NOT switchable from the PWA (sheet shows honest "unsupported", `app.js:1131-1143`) |
| 4 | 07 L10 live repro tmux+zellij | DONE (box unmarked) | PC-06c rows 3/11 (2026-12-10, PASS): 23/23 live (tmux 3.8, zellij 0.45.1). Gap: `docs/multiplexer-live-probes.md:54` still says "zellij — NOT VERIFIED LIVE" (see C1b) |
| 5 | 07 L11 trailing-`;` loss + focus fixed | DONE | `tmux.py:214-249` byte-exact path; live rev2 byte-level hex proof (`docs/multiplexer-live-probes.md:45-49`); `new-window -d -P -F` focus row (`:48`) |
| 6 | 07 L12 guard <3.7 / pane_cwd / plugin panes / disconnects | DONE (guard deferred by D3) | pane_cwd + plugin filter + disconnects pinned by tests (PC-06b/PC-06c rows 14, 16); NO `<3.7`/`window-size` code anywhere (rg over `mux/`, `tools.py`, `server.py`: 0 hits); operator D3 (2026-12-11): fail-closed guard next roadmap → described in E1 |
| 7 | 07 L13 runtime capabilities + watch | PARTIAL | Evidence-enforced matrix `mux/capabilities.py:49-62`; server-roundtrip probe `tmux.py:142-172`, `zellij.py:130-168`. Runtime exposure is only `{name, children}` on `/session/roots` (`server.py:1154-1175`, `:5043`) — NOT on `/state`, NOT capabilities; `probe()`/`probe_mux` never called at runtime (rg over server/watcher/tools: 0 hits); `watch()` absent from the port (`mux/protocol.py` — no def watch; only the tmux facts comment `tmux.py:134-137`). Decision still open |
| 8 | 07 L21 `;`/focus contrast on old branch | OBSOLETE | Superseded by integrated fix (merge `ced608c`); current adapter shape (`paste-buffer`, `-d` window) verified at `tmux.py:239-247` |
| 9 | 07 L22 real zellij format (pane_cwd, is_plugin) | DONE (box unmarked) | PC-06c row 14: real `pane_cwd` lands on `AgentInfo.cwd`; plugin panes visible raw AND filtered by adapter |
| 10 | 07 L23 `sent` deviation for shell panes | DONE | Operator decision 22-11-2026 (ficha L23); classifier: body-moved → `sent` (`send_receipts.py:277-279`) |
| 11 | 07 L24 spaces selection validated isolated | DONE | `tests/js/spaces-switch.test.js`; switch rides the mux port, never raw sessions |
| 12 | 07 L25 F7 final review | PARTIAL | Live half complete (PC-06c row 15); owner decisions: tmux guard → D3 (next roadmap), `watch` → open, formal closure untaken |
| 13 | 07 L31 `;` integrity fix unit | DONE | Same as #5 (`ed200da`/`38f4872` lineage) |
| 14 | 07 L32 focus fix unit | DONE | `38f4872`+`9c5d84f`; live `tabs` row proves `window_active` untouched (`docs/multiplexer-live-probes.md:48`) |
| 15 | 07 L33 zellij sim claims vs real | DONE (box unmarked) | PC-06c row 16: all three simulation-era claims contradicted live (cwd non-empty, plugins filtered, honest unknown/gone) |
| 16 | 07 L34 decisions (guard, send_text, zellij 0.45.1) | PARTIAL | `send_text` admitted+implemented (`tmux.py:458-474`); zellij 0.45.1 validated live (PC-06c); guard decided (D3) but unbuilt → E1 |
| 17 | 16 L9 receipts/tracker/PWA cards | DONE | Observed run: `test_send_receipts.py` 86 passed; `test_send_tracking.py` (56); browser `test_send_receipts_browser.py` (8 tests incl. typed Submit/Discard, double-tap, dialog_open toast, steer long-press), `test_send_tracking_card.py` (4) |
| 18 | 16 L10 Stop/Steer tables per harness | DONE (with per-harness caveats, see #20/#22) | `send_receipts.py:90-114` (evidence-backed INTERRUPT_RECIPES), `:80-88` (STEER_HARNESSES), `tools.py:768-769` (`can_stop`/`can_steer` per pane); live Stop on claude/codex/opencode/agy, Steer on claude/codex/opencode (PC-06c rows 1/30) |
| 19 | 16 L11 Stop verifies dialog/draft/state before keys | DONE | `tools.py:3588-3712` state gates; `classify_stop` fail-closed (`send_receipts.py:174-204`, post-stop `blocked` is `unknown`, never `stopped`); stable `dialog_open` reason `server.py:4209-4221`; tests `test_pane_stop.py:296,327,350`, `test_send_receipts.py:625,741-791` |
| 20 | 16 L12 Steer accredited per harness | PARTIAL | PC-06c row 30: claude/codex `effective` + screen STEERED; opencode `sent`→queued→answered; agy honest 422 (`server.py:703-707` `STEER_REFUSAL_DETAIL`, deliberately not in `STEER_HARNESSES`); **pi UNCLEAR** (R8 environmental) yet still a table member on the 2026-11-19 probe alone (`send_receipts.py:82-84`); kiro/muse/omp reference-only. Never annotated in the ficha |
| 21 | 16 L13 draft revalidated before Submit | DONE | Exact `line_hint` binding (`tools.py:3481-3488`), `_followup_typed` revalidation fail-closed (`tools.py:3527-3560`); tests `test_send_receipts.py:515-593` |
| 22 | 16 L14 remote panes + voice | PARTIAL / EXTERNAL | Crew steer+receipts merged on main: `crew/client.py:276-284` (steer in body), `server.py:3804-3888` (lead-side receipt id + tracker + follow-up forward), `server.py:4069-4114`, owner handler fail-closed `server.py:5867-5894` — the ficha's "flag lost in 3 layers" findings are FIXED on main but the ficha still says "en curso". Remote Stop across two machines: EXTERNAL, unverified. Voice steer: deferred («No por ahora», 22-11) |
| 23 | 16 L15 real isolated tests per harness | DONE (box unmarked) | PC-06c executed 2026-12-10 under operator authorization; pinning modules `tests/test_mux_{tmux,zellij}_live.py` exist (not run here) |
| 24 | ROADMAP F7f T3 · S3 live probes | DONE (box unmarked) | PC-06c row 3 (23/23) — never annotated in `docs/paridad/ROADMAP.md` (C3: not edited by this audit) |
| 25 | ROADMAP F7e T1 · S1 Stop/Steer per harness | PARTIAL | Live: Stop 4/5 (pi env-blocked), Steer 3/5 (agy honest refusal by design); gemini unverified (OAuth wall, `send_receipts.py:77-78`) |

Totals: DONE 20 · PARTIAL 4 · NOT_DONE 0 · EXTERNAL 0 (folded into #22) · OBSOLETE 1 · UNVERIFIED 0

## B. Done but weak

1. **The capability matrix never reaches the phone** (M) — `_mux_summary` exposes only `{name, children}` (`server.py:1154-1175`), rides only `/session/roots` (`server.py:5043`); `/state` carries no mux field; `probe()` is never invoked at runtime (rg over server/watcher/tools: 0 hits). Ficha 07 AC#3 ("GET /state expone multiplexor activo, capacidades y hechos; el PWA muestra una explicación") is unmet: on a tmux/zellij composite the PWA cannot say "historial no disponible en tmux" before something fails. Fix: expose mux+capabilities+fresh probe on `/state`, render an explanation chip in the sheet. Size M.
2. **Live-probe record contradicted by its own doc** (S) — `docs/multiplexer-live-probes.md:54-65` still declares "zellij — NOT VERIFIED LIVE" while PC-06c verified zellij 0.45.1 live (rows 3/14/16). AC#6 requires every declared cell to carry a dated docs record; zellij's only lives in a research file outside `docs/`. Fix: append the dated zellij section from PC-06c evidence. Size S (docs).
3. **A dead mux child renders raw English "unreachable"** (S-M) — `composite.py:69,138` sets `AgentInfo(status="unreachable")` for an unreachable child's panes; `app.js:2748-2750` paints `agent_status` verbatim into the chip (no i18n key, no chip class; the crew-peer path has `herd.peer_unreachable`=«sin conexión», the mux path has nothing). On a Spanish phone the pane reads "unreachable" with no explanation or retry hint. Fix: i18n + chip class + banner naming the dead child. Size S.
4. **tmux <3.7 fails open — and the version is already in hand** (M, D3 decided) — no guard exists (rg 0 hits for `3.7`/`window-size` in mux/tools/server); `probe()` already parses the version (`tmux.py:162-172`) but nothing consumes it. The documented trap (ficha 07 L62: `window-size manual` + window creation SEGFAULTs the server, tmux #4849) is one `create_tab` away. D3 (2026-12-11) decided a fail-closed guard for the next roadmap — full placement in E1.
5. **pi keeps steer membership on an unreproducible probe** (S) — `send_receipts.py:82-84` cites a 2026-11-19 probe; PC-06c could not re-verify (R8 environmental breakage). A pi upgrade could silently make the steer path wrong while `/herd` keeps advertising `can_steer:true`. Fix: re-accredit or demote with the honest 422. Size S.
6. **Stop verdict window is a fixed 3 s** (S-M) — `VERIFIED_STOP_WAIT_MS = 3_000` (`send_receipts.py:171`); a harness slow to flip state after esc answers 502 «no se pudo detener» even when the stop worked (the honest `unverified` was demonstrated live, PC-06c row 1 claude variant). The phone reads failure for a success. Fix: per-harness window or a "revisar" follow-up chip. Size S-M.
7. **Discard's per-harness table is dead at the route** (S) — `server.py:4152-4154` passes `agent_kind=""`, so `discard_recipe` always answers its esc default (`send_receipts.py:128-130`). Harmless today (esc is universal by design) but the table invites a future divergence nobody tests. Fix: drop the parameter or pass the real kind. Size S.
8. **herdr adapter probe reaches into client privates** (S) — `mux/adapters/herdr.py:52-69` uses `client._run`/`client._settings`; a HerdrClient refactor breaks the probe silently — and nobody calls it today (see #1). Fix: a public one-question seam on HerdrClient. Size S.
9. **One adapter instance per alternate name** (S) — `registry.py:101-120` builds a single `TmuxAdapter`/`ZellijAdapter`; two zellij sessions (or two tmux sockets) cannot coexist in one composite. Not needed today; worth a documented limit, not code. Size S.
10. **Unknown mux doubles degrade to "herdr"** (S) — `server.py:1175`: a real adapter outside the known classes would be reported as herdr in the sheet's explanation. Test-seam safety was chosen over honesty; the class-check order (`hasattr(list_workspaces)` before isinstance) makes the failure mode a wrong name, not a crash. Size S.

## C. Gaps vs Collie not built

**(1) Not implemented**
- `watch()` — the contract's "avísame para releer" (ficha 07 L57, AC#7) has no port method (`mux/protocol.py`); substitutes are per-adapter bounded facts (tmux `bounded:1000` `tmux.py:134-138`, zellij `bounded:12000` `zellij.py:123-127`) and the composite's stale last-known panes (`composite.py:67-69`). Decision explicitly open (ficha 07 L13).
- Runtime capability exposure (ficha 07 design: `GET /state` exposes mux+capabilities+facts; AC#3) — only `{name, children}` on `/session/roots` (see B1).
- tmux <3.7 fail-closed guard (contract trap ficha 07 L62) — decided D3, unbuilt (E1).
- PWA session switching for tmux/zellij (focus_workspace herdr-only, `composite.py:186-194`; the reference itself declines zellij setFocus).
- Per-surface "explicación (no error)" beyond the spaces sheet (AC#3): other degraded surfaces (history, dialogs, agent states on alternates) have no capability-driven copy.

**(2) Implemented but unvalidated externally**
- Crew remote Stop across two machines (ficha 16 L14 pending).
- pi Stop/Steer live re-run (environmental blockage, PC-06c R8).
- kiro/muse/omp stop/steer recipes — reference-profile-verified only (`send_receipts.py:70-72`), never probed on this host.
- gemini — unverified (OAuth wall, `send_receipts.py:77-78`).

**(3) Deferred by operator decision**
- Steer by voice — «No por ahora» (22-11-2026, ficha 16 L25).
- tmux <3.7 guard — D3 (2026-12-11): next roadmap, fail-closed (E1 below).
- `watch` — open (not deferred, listed under (1) because the decision has no owner yet).

## D. UI/UX notes

- Receipt card touch targets are right: Submit/Discard `min-height:44px` (`static/index.html:764-773`); spaces chips 44px (`app.js:1229`); Stop 44px (`index.html:856-867`). But the tracker card's ✕ dismiss is 36px (`index.html:798-809`) — below the 44px everything else uses.
- An `info` receipt card (refused/unknown/sent) has no dismiss at all — only `typed` cards get actions (`receipts.js:109-121`, `app.js:3074-3088`); a lingering "unknown" card can only be replaced by the next send. The tracker card at least dismisses on terminal states.
- Stop arming is color-only (`index.html:871-876` armed style): within the 3 s window there is no countdown or label change beyond the red fill; the double-tap contract is otherwise well-tested (`test_send_receipts_browser.py:138,161`).
- Steer is invisible by design: no visible control, long-press only (`app.js:3047-3059`; browser test `test_steer_is_hidden_and_only_a_long_press_sends_it`). Deliberate, but nothing on the phone hints the gesture exists; the post-send toast (`t("reply.steering")`) is the only feedback.
- `dialog_open` is properly localized on the phone (`app.js:3346-3352` → `i18n/es.js:82`) — good.
- Voice honesty is good: `unknown` outcomes speak their uncertainty, «enviado» reserved for effective/sent (`receipts.js:26-45`).
- A dead mux child's panes show raw "unreachable" (see B3) — the one genuinely confusing phone state found in this scope.

## E. Proposed next-roadmap units

1. **E1 — D3 guard: tmux <3.7 fail-closed** (required description). Where: a `_ensure_supported_version()` helper inside `mux/adapters/tmux.py`, called at the top of every MUTATING method (`create_tab`, `send_prompt`/`_paste_text`, `send_keys`, `send_recipe_keys`, `pane_run`, `send_text`); read-only surfaces (list/capture/probe) stay open. The version already arrives from `probe()` (`tmux.py:162-172`) — parse `3.8` → tuple once per process, cache it. What it must refuse: minimum, `create_tab` (the SEGFAULT trigger: `window-size manual` + window creation, tmux #4849, ficha 07 L62); recommended, all writes, with `MuxRefusal("refused", capability, detail naming the tmux version and the upstream bug)` — `refused` (the brain refuses for safety), never `unsupported` (tmux can do it; this binary is unsafe). Unknown version (probe never run) → fail-closed too, or probe lazily on first write. Files: `mux/adapters/tmux.py`, `tests/test_mux_tmux.py` (fake 3.6b wrapper: create_tab refuses, reads pass). Size S. Risk: none (additive guard). Acceptance: fake-tmux 3.6b test refuses writes with the named reason; tmux 3.8 behavior byte-identical.
2. **E2 — expose mux capabilities + probe on `/state` and the PWA** (closes AC#3 + B1 + B3). Files: `server.py` (`/state` additive `mux` field incl. fresh `probe_mux`), `app.js` (explanation chip + `unreachable` i18n/chip class), `i18n/{es,en}.js`, api + js tests, optional browser test. Size M. Risk: contracts (additive payload only). Acceptance: `/state` carries cells+facts+reachability; sheet explains a tmux-only composite; dead child renders localized «sin conexión (tmux)».
3. **E3 — docs: zellij live record + annotate PC-06c** (owner/lead; C3 blocks me). Append the dated zellij 0.45.1 section to `docs/multiplexer-live-probes.md` from PC-06c rows 3/14/16; tick ficha 07 L10/L22/L25/L33/L34, ficha 16 L12/L15/L23, ROADMAP F7e T1 (partial) and F7f T3. Size S. Risk: none.
4. **E4 — pi steer re-accreditation or demotion** (B5). Re-probe once pi runs again; else remove pi from `STEER_HARNESSES` (`send_receipts.py:84`) so the phone gets the honest 422. Files: `send_receipts.py`, `test_send_receipts.py`. Size S. Risk: contracts (table membership). Acceptance: pi is either live-accredited with a dated record or answers the canonical steer refusal.
5. **E5 — crew two-machine validation** (EXTERNAL, operator-assisted): Stop + receipt follow-ups across two real hosts (ficha 16 L14). Size S. Risk: none (manual session). Acceptance: dated note in the ficha naming both hosts and outcomes.
6. **E6 — decide `watch`** (C1): either record bounded polling as the accepted answer (one ficha line) or build `watch` for herdr first (SSE push already exists); alternates keep their bounded facts. Size S (decision) / L (build). Acceptance: ficha 07 L13's open decision resolved with a dated line.

## Log

- L1 (verbatim): «Hito **AU-06 (Multiplexores, envíos, Stop y Steer: fichas 07 y 16)** del roadmap `odd/roadmaps/parity-audit/ROADMAP.md` (tipo `research` — SOLO LECTURA).»
- Method: every checklist box of both fichas classified against code/tests on `main` (A); DONE items implementation-reviewed against the fichas' reference/acceptance sections and the Collie contract (B); phone UI assessed from the static PWA sources and browser harness names (D). PC-06c live evidence used to settle boxes its brief names (A4/A9/A15/A20/A23/A24).
- Observed run: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_send_receipts.py -q -p no:cacheprovider`: 86 passed in 0.83s.
- No product code, tests, `docs/paridad/` or `ROADMAP.md` was edited; this file is the audit's only write.
