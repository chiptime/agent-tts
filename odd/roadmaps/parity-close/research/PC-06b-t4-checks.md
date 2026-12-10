# PC-06b — t4-checks: execute the CHECK_LOCAL boxes of the parity ficha

Milestone PC-06b `t4-checks` of `odd/roadmaps/parity-close/ROADMAP.md` (type:
research — run checks, never fix). Base `main` @ `ae885fb`, branch
`research/pc-06b-t4-checks`, worktree
`agent-tts-worktrees/pc-06b-t4-checks`. Executed 2026-12-10, 12:05–12:47 CET.
Source: `odd/roadmaps/parity-post/research/FICHA-CHECKLIST-TRIAGE.md`
(36 `CHECK_LOCAL` rows + "Plan propuesto … T4"). Tracker `c6fea0c2`.

## Verdict

All 36 `CHECK_LOCAL` boxes were executed or dispositioned. **25 PASS** (box
can be marked), **2 DEFECT** (one live product defect reproduced in
isolation; one requested automation that does not exist), **9 SKIPPED
(owner)** (live mux/harness sessions, `/call/*` classification — out of
this milestone's scope by authorization, all with reasons below). Six full
suites ran green: brain unit/API **5323 passed / 0 failed** (the 14
baseline env-dependent failures did not reproduce here), browser **531
passed / 6 skipped** (3 flaky failures that pass isolated — see O1), e2e
**32/32**, JS **927/927**, plugin bash **219 OK / 0 FAIL**, engine **1561
passed / 2 skipped** (powershell/WSL skips). Ten focused pytest groups
(1,208 tests) and two scratch probes ran green except the reproduced
pairing defect. Eight documentary comparisons against the local Collie
source (`~/.config/herdr/plugins/github/herdr.collie-1edf0e1e987e/`,
read-only) were executed with path:line evidence on both sides; the
differences the ficha expected were confirmed and are listed per row.
Product decisions stay with the operator/lead (listed in "Open
decisions").

## Method

- Every row below cites the command actually run and the observed result.
- Focused groups were run per ficha group with `pytest -q` from
  `hosts/herdr/brain/` using the worktree `.venv` (provisioned by
  `uv run --extra dev`, per C4), one process per group.
- Browser: full suite detached with a log, waited with `wait-until
  --pid-gone` (C4); per-box browser files were additionally rerun in
  isolation for per-file evidence.
- e2e: engine venv provisioned first (`cd engine && uv sync --extra dev`),
  per PC-01-e2e.md.
- Read-only comparisons: grep + bounded reads over Brain sources and the
  local Collie checkout; no files outside this worktree were modified.
- Two scratch probes (pairing defect, workspace symlink) ran from
  `mktemp -d` scratch; no repository test files were added (this
  milestone is docs-only).

## Results — one row per CHECK_LOCAL box

Verdicts: **PASS** = the box's local check executed with its expected
result (documentary rows: comparison executed and differences documented —
the follow-up product decision is not part of the check). **DEFECT** =
confirmed problem with reproduction. **SKIPPED (owner)** = out of this
milestone's scope (live sessions / PC-04), reason given.

| # | Ficha · line · box (short) | Command / method | Observed | Verdict |
|---|---|---|---|---|
| 1 | ROADMAP.md L314 — T1·S1 Stop/Steer acreditar por harness (sondas aisladas) | sondas en vivo = sesiones reales por harness | out of scope: real harness sessions need operator authorization (PC-06c). Pinned-test half reconfirmed via row 24 (90 passed) | SKIPPED (owner) |
| 2 | ROADMAP.md L317 — T4·verificador independiente F7e (diálogos) | `pytest tests/test_harness_dialogs.py tests/test_transcript_readers_new_harnesses.py` | 239 passed | PASS |
| 3 | ROADMAP.md L322 — T3·S3 sondeos mux en vivo | (test_mux_*_live.py not run) | starts live tmux/zellij sessions → PC-06c authorization; binaries present (tmux 3.8, zellij 0.45.1) | SKIPPED (owner) |
| 4 | ROADMAP.md L324 — T5·verificador independiente F7f (mux) | `pytest test_mux_{composite,contract,keys,registry,tmux,zellij}.py` | 334 passed | PASS |
| 5 | 01 L10 — reemparejamiento con etiqueta de dispositivo caducado | scratch probe + read `pairing.py` | `add_device` returned `None` for a label whose only holder is expired; `device_expired` (`pairing.py:367-370`) is not consulted by `add_device` (`pairing.py:377-379`) | **DEFECT** (D1) |
| 6 | 01 L12 — clasificar `/call/start`, `/call/end`, `/calls/resume` | (not run) | `/call/*` classification and audit owned by PC-04/PC-04b | SKIPPED (owner) |
| 7 | 01 L13 — QR, expiraciones inválidas, 429 auditado, caracteres de control en etiquetas, rutas de escritura | `pytest tests/test_pairing.py tests/test_pairing_api.py` + reads | 120 passed; `qr` CLI exists; invalid expirations destroy the claim; labels normalized (`normalize_label` flattens `\r\n\t`, `pairing.py:315-320`; tests `:65`, `:497`); 429s deliberately NOT audited — anti-flood design documented in-code (`pairing.py:72-73`, rate limiter `:997-1048`) — this answers the ficha's open confirmation as "documented design" | PASS |
| 8 | 03 L10 — automatizar equivalencia analizadores + digest `destructive.js` | grep + browser karaoke suite | digest pinned (`test_karaoke_harness.py:242`) and karaoke harness green (19 passed isolated, incl. karaoke); JS↔Python analyzer equivalence NOT automated (0 matches in `tests/test_dialog_guard.py`, 13 passed = guard unit tests only); both analyzers exist (`static/destructive.js`; `approval_lexicon.py:429` `redirect-system-path`) | **DEFECT** (D2 — the requested automation does not exist) |
| 9 | 05 L11 — presentación estructurada de tool calls vs referencia | comparison (grep + Collie source) | Brain: 0 `tool_use\|toolCall` matches in `static/history.js` / `static/app.js`. Collie renders 10 typed tool cards with diffs/exit codes (`web/src/lib/chat-items.ts:5,41,64,110`; `web/src/components/session-stream.tsx:840-843`; `web/src/components/chat-cards.tsx:368-396,854,886-1030`) — breach confirmed as the ficha expected | PASS (gap confirmed → product decision) |
| 10 | 06 L9 — presets, teclas, paleta, comandos nativos, `no_prompts` vs referencia | `pytest tests/test_operator_routes.py tests/test_operator_config.py` + comparison | 59 passed. Differences: Brain TOML presets capped `MAX_SEND_KEYS = 8` (`operator_config.py:108`) + inline two-tap arming (`app.js:11091,11127-11135`); Collie 7×8 editable key-board, 5 presets, `MAX_KEYS=56` (`web/src/lib/key-board.ts:28-47,815-821`), searchable palette with on-disk skill discovery (`command-palette.tsx:38-121`), persistent NoPromptsSheet (`web/src/lib/no-prompts.ts:15-68`) | PASS (differences documented) |
| 11 | 07 L10 — reproducir en vivo tmux+zellij | (live tests not run) | starts live tmux/zellij sessions → PC-06c | SKIPPED (owner) |
| 12 | 07 L12 — guarda tmux <3.7, `pane_cwd`, panes plugin, desconexiones | grep + mux suites | NO <3.7 guard in `mux/adapters/tmux.py` (only probe-version text `:143-172`) — decision still open, as the ficha says; `pane_cwd`/plugin/disconnect handling pinned by the mux suite (334 passed) | PASS (rest) + open decision (guard <3.7) |
| 13 | 07 L13 — capacidades y sondas en runtime; comportamiento de `watch` | read + suites | `Capabilities` declares evidence + `MuxProbe` sends a server probe, not `-V` (`mux/adapters/tmux.py:139-172`); `watch` = documented refusal ("No watcher is armed in this port", `tmux.py:134-137`); runtime exposure via read-only `GET /state` (`server.py:2538-2543`) | PASS (watch decision stays open: implement or keep honest refusal) |
| 14 | 07 L22 — formato real de zellij (`pane_cwd`, `is_plugin`) | (live test not run) | starts live zellij sessions → PC-06c | SKIPPED (owner) |
| 15 | 07 L25 — revisión final F7 (suites mux + live + 3 decisiones) | mux suites green (334); live + decisions blocked | suites PASS; live part and the 3 open decisions (guard <3.7, watch, formal closure) are owner-side | SKIPPED (owner) — suites green; blocked on live authorization + decisions |
| 16 | 07 L33 — zellij simulación vs reproducción real | (live test not run) | starts live zellij sessions → PC-06c | SKIPPED (owner) |
| 17 | 08 L10 — `push forget`, snooze, supresión con pestaña visible vs referencia | comparison | Brain has none of the three (`static/push.js`, `webpush/`: subscribe/unsubscribe/test/prune only). Collie: `forget(match)` (`bridge/push.ts:384-393`), snooze + clear (`bridge/server.ts:3097-3120`), SW tab-visible suppression (`web/src/sw.ts:216-217,239`) — gaps confirmed as expected | PASS (gaps confirmed → backlog decision) |
| 18 | 08 L11 — cachewarn heurístico vs Collie; concurrencia del store | comparison + webpush tests | Brain `CacheWarnEngine` fixed 300s TTL/60s warn, idle-delta dedup, warns past expiry (`webpush/cachewarn.py:29-72`, `coordinator.py:129-148`); Collie scales window per pane (`ttl/2`), silent past expiry, dedups by `(pane, expiresAt)` (`bridge/cache/warn.ts:9-14,63-91`). Store concurrency pinned: 90 tests across 7 `test_webpush*.py` files incl. two concurrent-start VAPID pair tests | PASS |
| 19 | 09 L9 — réplica offline del chat (IndexedDB) | grep | 0 `indexedDB` matches in `static/*.js`; SW precaches `SHELL_ASSETS` only — breach confirmed as expected | PASS (breach confirmed → product decision) |
| 20 | 09 L10 — catálogo de idiomas | `ls static/i18n/` + Collie | Brain: `en.js`, `es.js` (2). Collie: 12 locales (`web/src/lib/i18n/messages/`) — breach confirmed as expected | PASS (breach confirmed → product decision) |
| 21 | 10 L10 — propagación/negociación/secretos crew vs `CREW_PROTOCOL.md` | comparison | Brain: `/crew/v1/*` without a protocol-version header, SHA-256 secret hashes with a rotation grace window (`crew/service.py:12-30,66-88`; `crew/auth.py:9-11,79`); Collie: `CREW_PROTOCOL_VERSION = 2` via `X-Crew-Protocol`/hello (`CREW_PROTOCOL.md:37-39`, `enrollment.ts:55`), rotated secrets invalidated immediately (`:448,1020-1036`), lead-driven polling sweeps (`follow.ts:93`) | PASS (differences documented) |
| 22 | 11 L10 — `doctor` del plugin y raíz HTTPS vs referencia | `bash hosts/herdr/tts-plugin/bin/herdr-tts doctor --json` + comparison | doctor runs, honest JSON: 5/6 checks ok, `stt` check honestly failed (model not pulled locally) with a remediation hint; `root-443` parses operator-supplied `tailscale serve` JSON (`herdr_brain/doctor.py:7-20,81-289`). Collie runs ~25+ live checks incl. active Tailscale cert/front-door probing (`cli/doctor.ts:200,1060,1121-1206`) | PASS (differences documented) |
| 23 | 12 L8 — delta: archivos/git, offline, tool calls, registro, métricas, cuotas, reportes | this T4 pass (rows 9, 19, 22 + suites) | delivered & verified: files/git UI, sent-log, quotas, reports; still open: offline réplica, structured tool calls, metrics (+ pi/omp extraction unwired, O2) — matches the ficha's expected "3 subitems → decisions/tasks" | PASS |
| 24 | 12 L9 — entrega, Stop/Steer, seguimiento (sondas de ficha 16) | `pytest tests/test_send_receipts.py tests/test_stop_capabilities.py` | 90 passed (Stop blockers pinned: blocked≠stopped, dialog-open refusal); live-per-harness accreditation = row 1 → owner | PASS (local half; live half owner) |
| 25 | 12 L10 — idiomas, editor de teclado, adaptadores mux vs referencia | rows 20 + 10 + mux suites | mux ✓ (334 passed, herdr/tmux/zellij composite); languages ✗ (2 vs 12); keyboard editor ✗ (Collie 7×8 editable board vs Brain 8-key TOML presets) — exactly the expected mux ✓ / idiomas ✗ / editor ✗ | PASS (differences → decisions) |
| 26 | 12 L11 — repetir la comparación sobre la revisión F7 resultante | this whole T4 pass | executed on current `main` worktree @ `ae885fb`; results feed 12-delta (rows above) | PASS |
| 27 | 14 L16 — Nuevo/Retomar e2e en navegador + comparación `no-prompts` | `pytest tests/browser/test_resume_sheet_safety.py tests/browser/test_call_session_browser.py` (+ full browser suite) + comparison | 19 passed (with karaoke file) in isolation; green inside the full 531-passed run too. Comparison: Brain resume sheet with `request_id` idempotency + inline two-tap `no_prompts`; Collie modal NoPromptsSheet persisted per (machine, command) + folder selection separated (`web/src/hooks/use-no-prompts-guard.tsx:24-65`, `new-space-folders.tsx:13-33`) | PASS (differences documented) |
| 28 | 15 L12 — información de `effort` y contexto en Pi/omp | `pytest tests/test_pane_model.py` + reads | 82 passed. `pane_model.py` reads pi `models-store.json` (`:162`) and omp `models.db` (`:177`) — unit-tested (`test_pane_model.py:391-410`) — effort handled as a variant axis (`:607-615,770-778`); BUT neither pi nor omp is in `ENGINE_AGENTS` (`:52-56`) and the two readers have no production caller (only tests) → live extraction for pi/omp is not wired (O2). Limits documented, as the ficha expected | PASS (limits documented; O2 observation) |
| 29 | 15 L13 — comportamiento antes de la primera petición + propagación SSE | (sonda not run) | the isolated probe requires creating a fresh pane = real harness session → PC-06c | SKIPPED (owner) |
| 30 | 16 L12 — acreditar Steer en vivo por harness | (sondas not run) | real harness sessions → PC-06c; receipts/stop local half green (row 24) | SKIPPED (owner) |
| 31 | fases-posteriores/01 L9 — permisos, symlinks, rutas fuera de raíz | `pytest tests/test_workspace_routes.py tests/test_workspace_tool.py` + scratch probe | 18 passed; probe: `../../etc/passwd` → "path traversal is not allowed"; absolute path → refused; symlink→outside → "path escapes the workspace (symlink or traversal)"; symlink→inside → served. Design documented (`workspace.py:9-11`). Gap: no pinned symlink test (O3) | PASS |
| 32 | fases-posteriores/02 L9 — disponibilidad por plataforma y host de crew | `pytest tests/test_loadmon.py` + read + live `GET /load` | 75 passed (routes + parsing + degradation); `platform_supported()` Linux-only honest (`loadmon.py:78`); live `/load` on 127.0.0.1:8741 → 401 "dispositivo no emparejado" (device-gated by design, no token used); crew-host live reading = two machines → T5 | PASS (local half; crew-host half T5) |
| 33 | fases-posteriores/04 L9 — aviso de lanzamientos sin prompts y guardas | `pytest tests/test_operator_routes.py tests/test_operator_config.py` | 59 passed (device gate + `operator.launch` audit + preset rules) | PASS |
| 34 | PRD on-demand L272 — deterministic harness green across every cluster | `pytest test_{followup,reportstore,queryfsm,call_context,open_pane_context}.py` + coverage map | 218 passed; coverage map `hosts/herdr/brain/docs/on-demand-context-coverage.md`: clusters 1–17 all ✅ except 6 (🟡 — conflict *detection* needs real-model eval) and 14 (❌ by design — FR-42..45 spec-only future loop) | PASS (map's own exceptions declared) |
| 35 | PRD on-demand L275 — all-features acceptance checklist end-to-end | walk PRD checklist vs coverage map + suites (rows 34, 36) | deterministic part covered by the map + green suites; the live/voice part and the real-model eval are explicitly T5 (cluster 6 half) | PASS (deterministic half; live half T5) |
| 36 | PRD on-demand L278 — followup pane-isolation across the full battery | `pytest tests/test_followup.py tests/test_queryfsm.py` + reads | green inside the 218-passed group; `TestPaneIsolation` in `test_followup.py` (`:234` per-context isolation, `:5` header) + `test_queryfsm.py::TestPaneIsolation` ("engine cannot send to any pane by construction") + consult followup battery (coverage map cluster 11) | PASS |

## Full suites (baseline reconfirmation, T4 plan item 1)

| Suite | Command (C4/C5) | Observed | Evidence |
|---|---|---|---|
| Brain unit/API | `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q` | **5323 passed, 0 failed**, 1 warning, 267.13s | scratch `brain-unit.log`; 12:08:16–12:12:43 CET; load 1-min up to ~27 during run |
| Browser | `uv run --extra dev python -m pytest tests/browser -q` (detached, `wait-until --pid-gone`) | **3 failed → all 3 PASS on isolated rerun (flaky under load), 531 passed, 6 skipped**, 1253.38s | scratch `browser.log`; 12:15:16–12:39:11 CET; rerun 12:39 (10 passed) |
| E2E | `uv run --extra dev python -m pytest tests/e2e -q` (after `cd engine && uv sync --extra dev`) | **32/32 passed**, 301.19s | 12:39:59–12:45:00 CET; load ~1 |
| JS | `node --test tests/js/` | **927/927 passed**, 3.2s | 12:10 CET |
| Plugin bash | `bash hosts/herdr/tts-plugin/tests/all_bash_harnesses.sh` | **219 OK, 0 FAIL** | scratch `plugin-bash.log`; 12:11 CET |
| Engine | `cd engine && uv run --extra dev --extra kokoro python -m pytest -q` | **1561 passed, 2 skipped** (powershell/WSL, expected on Linux), 175.15s | scratch `engine-suite.log`; 12:12–12:15 CET |

Focused groups (per-box evidence): mux 334 · dialogs 239 · dialog_guard
13 · pairing 120 · send_receipts/stop_capabilities 90 · workspace 18 ·
operator 59 · on-demand 218 · loadmon 75 · pane_model 82. All green.

## Confirmed defects (proposed fix units — nothing was fixed)

### D1 — Re-pairing with an expired device's label is refused (01 L10)

- **Zone:** `hosts/herdr/brain/src/herdr_brain/pairing.py` — `add_device`
  (`:377-379`).
- **Evidence:** `add_device` rejects any duplicate label
  (`if any(d["label"] == device["label"] …): return None`) without
  consulting `device_expired` (`:367-370`), which exists exactly for
  this. Isolated probe (scratch, worktree venv): added a device with
  `expiresAt` in the past, `device_expired(..., later) == True`, then
  `add_device` with the same label returned `None` → re-pairing with a
  caducated device's label fails, as the auditor found.
- **RED test idea:** unit test in `tests/test_pairing.py`: registry with
  one expired device, `add_device(registry, {same label, fresh token})`
  must return the new registry (today: `None` → RED).
- **Proposed fix shape:** exclude expired devices from the duplicate
  check (one-line condition), as the ficha already suggested.

### D2 — JS↔Python destructive-analyzer equivalence is not automated (03 L10)

- **Zone:** `hosts/herdr/brain/tests/test_dialog_guard.py` (new test) +
  `static/destructive.js` + `src/herdr_brain/approval_lexicon.py`.
- **Evidence:** both analyzers exist (JS `destructive.js`; Python
  `approval_lexicon.py:429` implements `redirect-system-path`), the
  digest is pinned (`test_karaoke_harness.py:242`) and the karaoke
  harness is green, but `tests/test_dialog_guard.py` (13 passed) contains
  no JS↔Python equivalence automation — 0 matches for
  `equivalen|destructive` parity cases. The box explicitly asks for this
  automation; it does not exist.
- **RED test idea:** a parity harness driven by a shared hostile-input
  fixture list feeding both the JS rules and the Python lexicon and
  asserting identical verdicts (start with the
  redirect/append/`>>`/absolute-path families). RED today: no shared
  fixture/runner exists; if the first pass turns out GREEN on verdicts,
  the pin itself is the deliverable the box asks for.

## Observations (not defects, for the lead)

- **O1 — 3 flaky browser tests under full-suite load** (all 3 pass
  isolated immediately after): `test_barge_in.py::test_barge_in_aborts_inflight_ask_and_keeps_announcement_records`
  (AssertionError `:411`),
  `test_call_turns.py::test_server_nonstop_input_bounds_at_the_visible_utterance_cap`,
  `test_glance_sentence_replay.py::test_retirement_while_synthesis_pending_discards_late_audio`.
  Full-suite run happened at 1-min load up to ~40 (shared machine). The
  2026-11-24 baseline run was 469/469; suite has since grown to 531+6.
- **O2 — pi/omp model/context extraction not wired:** `pane_model.py`
  reads pi `models-store.json` (`:162`) and omp `models.db` (`:177`),
  unit-tested, but neither harness is in `ENGINE_AGENTS` (`:52-56`) and
  the readers have no production caller — a pi/omp pane answers
  honestly `None` today. Decide: wire them or document as unsupported.
- **O3 — workspace symlink refusal is implemented and documented
  (`workspace.py:9-11`) but not pinned by a dedicated test** (only my
  scratch probe exercises it). Cheap pin test available.
- **O4 — 429s are deliberately not audited** ("Refused attempts are not
  recorded, so a flood of 429s cannot push a client's…",
  `pairing.py:72-73`): this resolves ficha 01 L13's "confirmar 429/4xx
  auditado" as a documented design decision, not a gap.
- **O5 — plugin doctor `stt` check honestly fails on this machine** (STT
  model not pulled); remediation hint printed. Not a code defect.

## Open decisions (owner/operator, confirmed still open after T4)

tmux <3.7 guard (07 L12/L34) · `watch` implementation vs documented
refusal (07 L13) · formal F7 closure (07 L25, also blocked on live
authorization) · spoken warning (03 L12) · Pi voice model-switching
(15 L14) · languages 2→12 and offline réplica backlog (09) · structured
tool calls backlog (05) · push forget/snooze/suppression backlog (08) ·
`/call/*` classification (owned by PC-04/PC-04b).

## Hygiene

- Scratch (kept, not deleted): `/tmp/opencode/t4checks.uQl7CI/`
  (suite logs `brain-unit.log`, `browser.log`, `engine-suite.log`,
  `engine-uvsync.log`, `plugin-bash.log`; probes
  `probe_pairing_duplicate_label.py`, `probe_workspace_symlink.py` +
  `wsprobe/`, `wsprobe-outside/`; timestamp files). Scratch probe
  workspaces live under that dir.
- Worktree-local untracked artifacts (git-ignored): `engine/.venv`,
  `hosts/herdr/brain/.venv`, `hosts/herdr/brain/uv.lock` (per PC-01
  precedent).
- Main checkout `/home/bruno/Code/personal/agent-tts`: only two read-only
  unauthenticated `curl` GETs to the live brain (`/load`, `/state` → 401
  device-gated). No `uv run`/tests there; service untouched; `~/.config`
  only read (Collie source, doctor reads its own config).
- Machine: load average at start 1.77; peaked ~40 (1-min) during
  parallel provisioning + browser run; ~1 at e2e. Timestamps per suite
  in the table above and in scratch timestamp files.

## Count summary

**36 boxes: 25 PASS · 2 DEFECT (D1, D2) · 9 SKIPPED (owner).**
Suites: 6/6 green (browser flaky trio passes isolated). Focused groups:
10/10 green. Probes: pairing defect reproduced (D1); workspace
traversal/symlink guards all hold.
