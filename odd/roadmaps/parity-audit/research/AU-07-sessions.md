# AU-07 — Sessions, models/context and later phases (fichas 14, 15, 13 + fases-posteriores)

Worker `au-sess` · 2026-12-12 · main `842c85a` · research-only (C1). All paths relative to `hosts/herdr/brain/` unless noted. Two optional verification runs were executed (reported inline); no other commands touched product state.

## A. Status

Row granularity per brief: one row per checklist box of fichas 14/15, one row per fases-posteriores capability, one row per acceptance criterion (historical docs 03/04) not covered by any box.

Ficha 14 (`docs/paridad/14-sesiones-nuevas-y-retomar.md`, 8 boxes):

| # | Item | State | Evidence |
|---|------|-------|----------|
| 14.1 | Hoja Nuevo: tarea, espacio, validación de raíces | DONE | Closed harness list `session_launcher.py:16-34`; roots resolve collapses `..`/symlinks `server.py:976-991`; refuse order `server.py:5068-5089`; sheet UI `app.js:10936-10976`, `:10718-10754` |
| 14.2 | Idempotencia por `request_id` (8 hilos, 1 creación) | DONE | `launch_receipts.py:68-91` (lock + replay + TTL, failure stays retryable); `/session/new` uses it `server.py:5136-5138`; tests `tests/test_session_routes.py` (`test_replay_returns_the_cached_response_without_relaunching`, `test_receipt_file_is_0600_inside_a_0700_dir` et al.) |
| 14.3 | Retomar sesiones con cwd derivado del transcript | DONE | `resume_target` server-side only; `cwd_unknown`/`root_not_allowed` refused BEFORE any tab `server.py:5204-5213`; tool `tools.py:3816-3901` |
| 14.4 | Sin pestañas huérfanas al fallar el arranque | DONE | Failed tab kept and NAMED (`_resolve_failed_tab`) `tools.py:3767`, `:3773`, docstring :3738-3742; tests `tests/test_tools_create_session.py:244,263` |
| 14.5 | Harnesses lanzables vs kinds/binarios | DONE | Registry-sourced closed list `session_launcher.py:16-23` (+ `tests/test_session_harness_source.py`); resume table verified per --help `tools.py:219-249`, refusals documented (cursor/grok/hermes/kiro/muse/antigravity-store/opencode2/gemini) |
| 14.6 | Mismo `request_id` al reintentar retomar | DONE | `resumeRequestId()` `app.js:10793-10804`; held retry `app.js:11256-11282`; JS pin `tests/js/new-session.test.js` (36 pass, run 2026-12-12) |
| 14.7 | `workspace_id` elegido enviado al retomar | DONE | Sent `app.js:11280` (launch: `:11353`); validated fail-closed `_known_workspace` `server.py:1178-1190`, `:5215-5218`; rides `create_tab` `tools.py:3868-3870` |
| 14.8 | Nuevo/Retomar E2E en navegador + no-prompts vs referencia | DONE | `tests/browser/test_resume_sheet_safety.py` 5 passed (run 2026-12-12, 13.04s) incl. the P2-2 entry test; ficha's earlier 19-passed claim covers both files |

Ficha 15 (`docs/paridad/15-modelos-y-contexto.md`, 6 boxes):

| # | Item | State | Evidence |
|---|------|-------|----------|
| 15.1 | Modelo visible por pane + ventana de contexto | DONE | `herd()` payload carries `model`+`context` per pane `tools.py:747-754`; context never guessed `pane_model.py:310-324`; PWA chips `app.js:2398-2439`, `:6098` |
| 15.2 | Selector PWA, voz gateada, auditoría, nunca dígitos | DONE | Voice gate `llm.py:988-989` → `_gate_switch_model:1190`; never-digit choreography `tools.py:2094-2205` (ADR 0009, opencode search-first :2147-2181); audited `model.switch` `server.py:3257-3269` |
| 15.3 | Validar desde dispositivo real por harness | EXTERNAL | Needs the phone (T5); nothing local to run |
| 15.4 | Effort/contexto en Pi/omp | DONE | Readers exist `pane_model.py:163` (pi `models-store.json`), `:177` (omp `models.db`) but neither is in `ENGINE_AGENTS` :49-56 → extraction unconnected (O2), honest and documented |
| 15.5 | Comportamiento antes de la 1ª petición + propagación SSE | PARTIAL | Mechanism named in the box does not exist: propagation is POLL-based (`refreshHerd`→`GET /herd` `app.js:6274-6294`; `/events` SSE `server.py:2225` carries no model/context). Before first request = honest absence (`tools.py:747-754` omits the key; `formatContextWindow` null `app.js:2435-2439`), but no dedicated test pins it (0 matches in `tests/test_pane_model.py`, 65 tests) |
| 15.6 | Alcance de cambio de modelo por voz en Pi + entradas ambiguas | OBSOLETE | Resolved by operator decision D4 (2026-12-11): Pi excluded from voice switching — `MODEL_COMMANDS` has no pi `tools.py:140-151`; ambiguous names refused `tools.py:2190-2192`; pi stays in the PWA card via on-screen-picker fallback (`pane_models` → `unsupported` → card keeps picker rows, `tools.py:3275`, `app.js:4038-4057`). Decision not yet recorded in the ficha |

Fases posteriores (one row per capability, ficha 13 + `fases-posteriores/`):

| # | Capability | State | Evidence |
|---|-----------|-------|----------|
| FP.1 | Archivos y cambios Git | DONE | `workspace.py` + routes `/workspace/tree|file|search|changes` `server.py:2902-2942`; UI `files.js` (treeRows :65-83, per-file diff chunks :94-161, XSS-safe escape :250-257) + wiring `app.js:4941-5360` (stale-guard, search, i18n error states); voice `read_workspace_changes` fail-closed `tools.py:3095-3132`; tests `test_workspace_routes.py`/`test_workspace_tool.py` |
| FP.2 | Carga de máquinas | DONE | `loadmon.py` + `/load`,`/load/history` `server.py:2187,2197`; PWA cards fetch on Settings open only `settings.js:498-511`, `app.js:837`; 24 h window `loadmon.py:52`; crew-host reading = T5 (two machines) |
| FP.3 | Cuotas de proveedores | DONE | `quotas.py` + `/quotas` `server.py:2572`; voice tool masked; cache warm at boot `server.py:1492-1497`; cards `settings.js:498-511` |
| FP.4 | Launchers y worktrees desde móvil | PARTIAL | no_prompts warning + launch guards DONE (`test_operator_routes.py`/`test_operator_config.py` 59 passed per ficha); mobile-added launchers + worktrees OBSOLETE (parity-post No-Objetivos §4, triage 2026-12-09); recents UI = POST-16, parked in backlog (API `GET /sent` exists `server.py:4571`) |
| FP.5 | Temas importables | DONE | Full pipeline verified today: schema v1 + WCAG matrix with measured ratio in 422 `themes.py:216-289`; streamed-body 413 cap `server.py:2635-2666`; atomic upsert, symlink refusal, reserved ids `themes.py:511-536`, `:457-460`; UI import/export/copy/two-tap delete `settings.js:654-880`; audited `themes.import`/`themes.delete` `server.py:2671-2699` |
| FP.6 | Windows como host | NOT_DONE | 3 boxes untouched, no annotation; no `install.ps1`/platform work found. Triage said "T5 si el operador quiere soporte Windows; si no, archivar" (FICHA-CHECKLIST-TRIAGE.md:260) — decision still open |
| FP.7 | Canales y rollback | OBSOLETE | 3 boxes annotated OBSOLETA (triage 2026-12-09, parity-post §7 "fuera de este lote"); no implementation in main, initiative closed 09-12 |
| FP.8 | Puerta de identidad | DONE | `identity_gate.py` fail-closed hook; audited sha256 fingerprint; adversarial probes PASS (ficha + verificador POST-10) |
| FP.9 | Sesiones sin pantalla / SDK | DONE | `/sdk/v1` pinned with legible 404 `sdk.py:1-59` (`SDK_VERSION="v1"` :32); CLI pair/herd/view/ask; approval_token coexistence verified in vivo |
| FP.10 | Distribución de skills | DONE | `skills_sync.py` + `herdr-brain skills sync/status`; SHA-256 manifest, `--dry-run`, sidecar/fifo/UTF-8 probes, anti-overwrite probes (verificador POST-12) |
| FP.11 | Pantallas grandes y plegables | DONE | Adaptive CSS: rail at ≥1280px `index.html:262`, ≥900px layout `:666`, ≥768px `:263`; POST-03 verified via emulations (physical tablet = optional T5) |
| FP.12 | Reporte de problemas | DONE | `support_report.py` + `/support/report` `server.py:4623`; PWA card (POST-13B); mask-before-truncate, review-before-share, copy-only flow |
| FP.13 | Registro de líneas enviadas | DONE | `sent_log.py` + `GET/DELETE /sent` `server.py:4571,4592`; retention 7 days lazy rewrite; masked hints pinned (`test_send_receipts.py:394`); consulted from launch/resume too `server.py:5126-5131`, `:5250-5255`; UI (POST-16) parked |
| FP.14 | Purga al revocar dispositivo | DONE | 403 tombstone + PURGE DIRECTIVE `access.py:65-76` (`PURGE_REFUSALS` :76); push pruning; write-ahead offline path (verificador POST-11) |

Acceptance criteria not covered by any box (historical docs):

| # | Item | State | Evidence |
|---|------|-------|----------|
| AC.1 | 03-AC3: tarea destructiva exige 2º toque en la hoja | DONE | `taskGuard` + confirm `app.js:11331-11341` (same analyzer as composer) — no box names it |
| AC.2 | 03-AC7: cada lanzamiento/retoma auditado con `device` | DONE | `session.new`/`session.resume` with device + lengths-only detail, refusals included `server.py:5068-5074`, `:5117-5122`, `:5187-5193`, `:5241-5246` — no box names it |
| AC.3 | 04-AC7: cada cambio de modelo auditado | DONE | `model.switch` audited with device `server.py:3268-3269` — no box names it |

Totals: DONE 25 · PARTIAL 2 · NOT_DONE 1 · EXTERNAL 1 · OBSOLETE 2 · UNVERIFIED 0

Triage cross-check: the brief's "31 of 42 YA_HECHO" matches `FICHA-CHECKLIST-TRIAGE.md:42` exactly (31 YA_HECHO + 3 CHECK_LOCAL + 3 EXTERNO + 5 OBSOLETO = 42). Disk now shows 34 `[x]`: the 3 triage-CHECK_LOCAL boxes (archivos #3, carga #3, launchers #3) were executed and marked on 2026-12-10 with observed pytest results in their notes — legitimate, not inflation.

## B. Done but weak (ranked by operator impact)

1. **Launch taps have no retry-id hold (resume does)** — `/session/new` mints a FRESH `request_id` every tap (`app.js:11356-11365`) and `mintRequestId`'s own docstring admits a network-failed tap that landed server-side will create a second tab on retry (`app.js:10768-10776`). Resume already holds `{session_id, request_id}` for exactly this (`newResumeRetry`, `app.js:10860-10864`, `:11256-11270`). On a flaky phone network — the primary context — a timed-out launch retried by the operator can silently duplicate a tab. Fix: mirror the resume hold for launch taps. Size S/M.
2. **Ficha 14 + parity-ROADMAP still say the sheet race is unfixed** — ficha 14 "Bloqueo browser reproducido… la corrección sigue pendiente" and `docs/paridad/ROADMAP.md:96` P2-2 "sin integrar", but the fix IS on main: `git cherry main 2bcb714` shows the branch commits patch-equivalent (0 `+`), `openNewSheet` does the replaceState entry-handover (`app.js:10876-10906`), and `tests/browser/test_resume_sheet_safety.py` passes 5/5 today. Same for the "Rama en revisión… No está integrado" paragraph (24a51d2 patch-equivalent per triage row 12). Misleading state invites re-fixing fixed code. Fix: update both docs. Size S.
3. **opencode launch rides the user's `oa` zshrc function** — `create_session` hard-codes `"oa"` typed into the pane's interactive zsh (`tools.py:3764-3765`, `:4238-4260`); it is honest in the docstring, but the sheet still offers opencode from the registry on ANY machine, and a host without that dotfiles function (or non-zsh shell) fails at launch with no earlier signal. Fix: detect `oa` availability and degrade the option (or fall back to a direct `opencode` launch). Size S/M.
4. **Ficha 15 box 5 checks a mechanism that doesn't exist** — "propagación de modelo/contexto por SSE": model/context ride the `/herd` POLL (`app.js:6274-6294`), not SSE; and the before-first-request behavior (keys honestly absent, `tools.py:747-754`) has no dedicated test. The behavior looks right; the check as written can never pass. Fix: reword the box to polling + add the fresh-pane pin. Size S.
5. **Decision D4 lives only in chat** — "Pi excluded from voice model switching (stays in the PWA model button)" is implemented (`MODEL_COMMANDS` without pi `tools.py:140-151`; PWA fallback keeps pi usable `tools.py:3275`), but ficha 15 box 6 is unmarked and the ficha records no decision. Next auditor re-litigates it. Fix: record D4 in ficha 15 and mark the box. Size S.
6. **Windows capability in limbo** — 3 boxes with neither an OBSOLETA annotation nor a plan; triage explicitly deferred the decision ("si no, archivar", FICHA-CHECKLIST-TRIAGE.md:260-262). Roadmap noise that resurfaces every audit. Fix: operator decides archive vs plan. Size S (decision).
7. **Frozen harness list needs a restart to refresh** — `launchable_harnesses()` is `lru_cache(maxsize=1)` per process (`session_launcher.py:16-23`); a newly installed harness appears in the sheet only after a brain restart, and nothing in the sheet hints at it. Deliberate design, minor surprise. Fix: doc note or boot-log line. Size XS/S.

## C. Gaps vs Collie not built

**(1) Not implemented**
- Windows as first-class host: deployment, path/process/permission normalization, mux capabilities (ficha 06-windows, all 3 boxes).

**(2) Implemented but unvalidated externally**
- Model visible/switchable per harness from the REAL device (ficha 15 box 3; ties to the operator E2E pending since F7d closure, `docs/paridad/ROADMAP.md:311`).
- Crew-host load reading with two machines (FP.2 residue, T5).
- Adaptive layout on a physical foldable/tablet (POST-03 verified emulations only; optional T5).
- Before-first-request model/context behavior: implemented (honest absence) but unpinned by any test (see B.4).
- Ficha 14: live re-poll of `RESUME_COMMANDS` after CLI upgrades (noted in `docs/paridad/ROADMAP.md:303`).

**(3) Deferred by operator decision**
- Launchers added from mobile + worktrees from the UI (parity-post No-Objetivos §4, triage 2026-12-09) — OBSOLETA.
- Stable/edge channels + rollback (parity-post §7, closed 09-12) — OBSOLETA.
- POST-16: PWA UI to consult/delete sent lines (parked in backlog; API `GET/DELETE /sent` exists).
- Voice model switching on Pi (D4, 2026-12-11).

## D. UI/UX notes (phone, static code reading — no live browser driving per C1)

- **New/Retomar sheet lost its header ✚ opener** (removed 2026-11-19, comment `app.js:10916-10917`): it is now reachable ONLY from the conversation sheet — 2 taps from the herd, and the comment names the conversation sheet as "the sheet's surviving entry point". Deliberate, but a discoverability cost worth a look.
- **Failure feedback in the sheet is good**: per-reason 422 toasts (cwd_unknown / unknown_workspace / resume_not_enabled / unknown_harness) with automatic picker refresh on stale space/harness (`app.js:11289-11305`); launch button honestly gated on harness+cwd+roots (`app.js:10746-10754`).
- **Retry semantics are invisible to the user**: after a failed resume tap the operation is retried with the same id (good), but a failed LAUNCH tap silently becomes a NEW operation (B.1) — no feedback distinguishes the two.
- **Model card degrades well**: on-screen picker rows paint first, full catalog swaps in when `/pane/models` answers, and the typed search text survives the swap (`app.js:4082-4086`); unsupported harnesses (pi) keep the picker's own rows.
- **Files tab states are complete**: loading/empty/error/truncated-tree all localized (`app.js:5119-5149`, `files.js`), stale-response guard kills out-of-order paints (`app.js:4941-4976`). Touch-target sizes/visual rendering UNVERIFIED (no live browser allowed; the lead's live-PWA measurements cover the rest of the shell).
- **Ajustes keeps accreting**: themes (import/export/delete), quotas and host-load cards all live in the same catch-all sheet (`settings.js:654+`, `:498-511`; cards fetch on open, never at boot, `app.js:837`). This reinforces the IA problem the lead already measured with pairing at the bottom — same sheet, now heavier.

## E. Proposed next-roadmap units

1. **docs-reconciliation (P2-2 + D4 + stale notes)** — Goal: no doc claims the sheet race is unfixed; D4 recorded in ficha 15. Files: `docs/paridad/14-…md`, `docs/paridad/15-…md`, `docs/paridad/ROADMAP.md:96`. Size S · risk none. Acceptance: grep shows no "pendiente/sin integrar" claim for the sheet fix; ficha 15 cites D4.
2. **launch-retry-id parity** — Goal: an unfinished `/session/new` tap retries under the SAME request_id (mirror `newResumeRetry`). Files: `static/app.js` (new-session pure model + wiring), `tests/js/new-session.test.js`, browser harness. Size S/M · risk contracts (request semantics) + PWA. Acceptance: browser test — aborted response, retry tap → exactly one tab; JS pin mirrors the resume one.
3. **before-first-request pin + box reword** — Goal: test pins a fresh pane's herd payload WITHOUT model/context keys and an empty card; ficha 15 box 5 reworded to polling. Files: `tests/test_session_routes.py` or `test_tools.py`, ficha 15. Size S · risk none. Acceptance: new test green; box wording matches reality.
4. **`oa` availability signal** — Goal: opencode launch option degrades honestly when the `oa` entry point is absent. Files: `tools.py` (`_launch_opencode_via_oa`), `session_launcher.py` or the sheet render, tests. Size M · risk environment. Acceptance: unit test with `oa` missing → option hidden or launch refused naming the reason, before a tab is created.
5. **windows decision** — Goal: archive (OBSOLETA note) or plan `install.ps1`+platform matrix. Files: ficha 06-windows, triage/roadmap. Size S · risk none. Acceptance: boxes carry an explicit decision annotation.
6. **T5 external-validation bundle** — Goal: one authorization covering ficha 15 device validation, crew-host load on two machines, physical tablet check. Files: none (operator-run). Size — · risk devices/auth. Acceptance: ficha boxes marked with dated live evidence.
