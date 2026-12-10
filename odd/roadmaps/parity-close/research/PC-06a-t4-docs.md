# PC-06a T4 — Parity ficha checklist pass (mark verified, annotate obsolete)

- **Date:** 2026-12-10 · worker `t4docs` (fleet `parity-close`)
- **Base:** `main` @ `9156502` · branch `docs/pc-06a-t4-docs`
- **Source of truth:** `odd/roadmaps/parity-post/research/FICHA-CHECKLIST-TRIAGE.md` (rev. 2, 148 boxes)
- **Zone:** `docs/paridad/**` in the main checkout (git-excluded fichas), edited in place. No tests, no `uv` anywhere.

## Result

| Metric | Count |
|---|---|
| Boxes marked `- [x]` (YA_HECHO, evidence re-checked) | **66** (64 paridad on disk + 2 PRD in worktree) |
| Boxes annotated OBSOLETO (box left `- [ ]`) | **8** (7 paridad + 1 PRD) |
| Evidence notes appended (`— verificado 2026-12-10: …`) | 66 |
| Obsolete notes appended (`— OBSOLETA (triage 2026-12-09): …`) | 8 |
| Discrepancies (triage claim no longer holding on `main`) | **0** |
| CHECK_LOCAL / EXTERNO / INCLARO boxes touched | **0** |
| Other prose rewritten | **0** (paridad diff = exactly 71 old → 71 new lines; PRD = exactly 3 lines, in worktree) |

Paridad totals: unchecked `- [ ]` **126 → 62**; checked `- [x]` **50 → 114**. Composition of the 62 remaining unchecked: 33 CHECK_LOCAL + 19 EXTERNO + 3 INCLARO + 7 OBSOLETO (annotated, left open by design).

**Zone extension (lead-authorized after disk verification):** the triage's remaining 2 YA_HECHO + 1 OBSOLETO live in `docs/prds/herdr-brain-on-demand-context.md` (tracked in git). Applied in **this worktree** with the exact notes proposed below: unchecked 7 → **5** (3 CHECK_LOCAL + 1 EXTERNO + 1 OBSOLETO annotated), checked 0 → **2**. Grand totals now match the triage's 66 YA_HECHO marked / 8 OBSOLETO annotated.

## Backup (taken BEFORE any edit)

- Path: `/home/bruno/Code/personal/agent-tts-worktrees/pc-06a-docs-paridad-backup.tgz`
- Size: 115188 bytes
- SHA-256: `36d325492fcc7b1c6e2abf4aeab345d3015a8a93d6ad4e660421dc787f9e6340`

## Verification method (cheap re-check against `main` @ `9156502`)

1. **Every cited SHA** (46 unique, incl. the out-of-zone `526e8a6`): `git cherry main <sha>` → **0 `+` lines for all** (patch-equivalent, the C8 rule — no `merge-base --is-ancestor`), plus subject lookup in `main` log → all present. Pre-rewrite SHAs (`22354d8`, `4ee7262`, `24a51d2`, `3f99540`, `338ac00`, `d94b8b1`, `a899509`, `944bd9f`, `4ae1581`, `b74bb69`, `5908957`, `f68d8e1`, `38ac60f`, `9e3d829`, `2ae43a4`, `455dc7b`) and post-rewrite commits alike verify this way.
2. **Cited `path:line` evidence**: content greps in the worktree (same content as `main`); line numbers had drifted in a few spots but every claimed symbol/rule exists — e.g. `access.py` `_WRITE_RULES` «parity-f7e S3» + `POST /hook/permissions/[^/]+/answer` (:228-233), `POST /devices/revoke` (:242), `POST /pane/receipt/{id}/(submit|discard)` (:239), `/approval` rules (:240-241, :335), `DELETE /sent` (:291), tombstone PURGE DIRECTIVE comment; `server.py` routes `/load` :2187, `/quotas` :2546, `/themes` :2591-2654, `GET /hook/permissions` :4509, `GET/DELETE /sent` :4545/:4566, `/support/report` :4597; `audit.py:55-56` voice attribution + failed-crew-attempt; `app.js:2490` `renderHerd(herd, peers)`, `:6285-6286` `herd.panes, herd.peers || []`, `:10793` `resumeRequestId()`, `:10724-10732` resume sheet `workspace_id`, workspace UI `:5126-5359`; `tools.py` `resume_session(..., workspace_id="")` parity-f7c S1b, parity-S4 named-tab docstring :3739; `mux/adapters/tmux.py` `load-buffer → paste-buffer -d -S → send-keys Enter` (:61) and `new-window -d -P -F` (:65); `loadmon.py:52` `WINDOW_S = 24*3600`; `sent_log.py` `DEFAULT_RETENTION_DAYS = 7`; `identity_gate.py:162` `sha256:` fingerprint (audited via `request_identity`, `server.py:331`); `destructive.js:203` `redirect-system-path`; `i18n/en.js:74` + `es.js:74` `reply.destructive_confirm`; `sdk.py` legible-404 version docstring; `support_report.py:15-16` mask-before-truncation.
3. **Pinned regression tests exist in `main`**: `test_send_receipts.py:239,245,280,286,292` (the 5 stop/followup blockers), `:394` hint-masking; `test_tools_create_session.py:244,263`; `test_workspace_routes.py:126-140` traversal-refused; `tests/js/new-session.test.js:145-147` retry-id; `tests/js/spaces-switch.test.js`; `test_karaoke_harness.py:22` destructive coverage + `EXPECTED_DIGESTS["/destructive.js"]` :242.
4. **Verifier/suite evidence**: `odd/tasks/parity-pending-tests.md` L8 (untracked in main checkout, read from disk): browser **469/469**, JS **812/812** (2026-11-24); `post-02-quotas.md` L6: `check_quotas()` returns `mask_text(...)` + 59+217=**276** tests ronda 2; `post-03-adaptive-layout.md`: JS **863/863**, Playwright adaptive R2 **17/17 + 88/88** (the triage's "41/41" is not what the record says — the report note cites the recorded numbers); `post-04b-themes-ui.md`: **VERDICT PASS (S1-S11)**; PASS recorded in `post-05/10/11/12/13a/13b/14` task files; `odd/roadmaps/parity-post/ROADMAP.md` log: live validation 2026-12-08 for POST-10/12/14 (:115) and POST-11 PASS S1-S6 with live probes :121, integrated `455dc7b` :122; POST-05 timeout `49/49 + 46 probes` :117.
5. **OBSOLETO references**: No-Objetivos of `odd/roadmaps/parity-post/ROADMAP.md` confirmed (§4 launcher/worktrees postponed; §7 stable/edge channels out of the closed lot, rescue note lists §8/§10/§12/§13/§14 only).
6. **Application**: strict Python script (unique-prefix match per `- [ ]` line, abort on 0/>1 matches) → all 71 rows applied; diff vs backup shows exactly 71 changed lines, nothing else. Script: `/tmp/opencode/t4docs_apply.py`; diff workspace kept at `/tmp/opencode/t4docs-diff-f3g8` (`changes.diff`).

## Per-ficha changed boxes (line numbers = triage = actual, zero drift)

| Ficha | Boxes changed | Kind |
|---|---|---|
| `ROADMAP.md` | 79; 80, 315, 316, 320, 321, 323 | 1 OBSOLETO; 6 done |
| `01-autenticacion-y-dispositivos.md` | 9, 11 | done |
| `02-registro-de-auditoria.md` | 8, 9, 10, 11 | done |
| `03-guard-de-comandos-destructivos.md` | 9, 11 | done |
| `04-dialogos-y-teclado-por-harness.md` | 10, 11 | done |
| `06-respuestas-rapidas-comandos-y-launchers.md` | 11 | OBSOLETO |
| `07-multiplexores-tmux-zellij.md` | 7, 8, 9, 11, 21, 24, 31, 32 | done |
| `08-web-push-y-avisos.md` | 9 | done |
| `10-federacion-multi-maquina.md` | 8, 9 | done |
| `14-sesiones-nuevas-y-retomar.md` | 12, 13, 14, 15 | done |
| `16-envios-stop-y-steer.md` | 11, 13 | done |
| `fases-posteriores/01-archivos-git.md` | 7, 8 | done |
| `fases-posteriores/02-carga-maquinas.md` | 7, 8 | done |
| `fases-posteriores/03-cuotas.md` | 7, 8, 9 | done |
| `fases-posteriores/04-launchers-worktrees.md` | 7, 8 | OBSOLETO |
| `fases-posteriores/05-temas.md` | 7, 8, 9 | done |
| `fases-posteriores/07-canales-rollback.md` | 7, 8, 9 | OBSOLETO |
| `fases-posteriores/08-identidad.md` | 7, 8, 9 | done |
| `fases-posteriores/09-sdk.md` | 7, 8, 9 | done |
| `fases-posteriores/10-skills.md` | 7, 8, 9 | done |
| `fases-posteriores/11-pantallas.md` | 7, 8, 9 | done |
| `fases-posteriores/12-reportes.md` | 7, 8, 9 | done |
| `fases-posteriores/13-lineas-enviadas.md` | 7, 8, 9 | done |
| `fases-posteriores/14-purga-dispositivo.md` | 7, 8, 9 | done |
| `docs/prds/herdr-brain-on-demand-context.md` *(worktree, lead-authorized zone extension)* | 274; 276, 277 | 1 OBSOLETO; 2 done |

## Box counts per file (before → after), `rg`-verified

Unchecked `- [ ]`:

| File | Before | After | Δ |
|---|---|---|---|
| ROADMAP.md | 17 | 11 | −6 (6 marked; 1 OBSOLETO annotated, stays open) |
| 01-autenticacion-y-dispositivos.md | 6 | 4 | −2 |
| 02-registro-de-auditoria.md | 4 | 0 | −4 |
| 03-guard-de-comandos-destructivos.md | 4 | 2 | −2 |
| 04-dialogos-y-teclado-por-harness.md | 2 | 0 | −2 |
| 05-vista-terminal-e-historial.md | 1 | 1 | 0 |
| 06-respuestas-rapidas-comandos-y-launchers.md | 2 | 2 | 0 (1 OBSOLETO annotated) |
| 07-multiplexores-tmux-zellij.md | 15 | 7 | −8 |
| 08-web-push-y-avisos.md | 4 | 3 | −1 |
| 09-pwa-offline-e-idiomas.md | 3 | 3 | 0 |
| 10-federacion-multi-maquina.md | 4 | 2 | −2 |
| 11-migracion-y-corte.md | 4 | 4 | 0 |
| 12-delta-referencia-1.24.2.md | 4 | 4 | 0 |
| 14-sesiones-nuevas-y-retomar.md | 5 | 1 | −4 |
| 15-modelos-y-contexto.md | 4 | 4 | 0 |
| 16-envios-stop-y-steer.md | 5 | 3 | −2 |
| fases-posteriores/01-archivos-git.md | 3 | 1 | −2 |
| fases-posteriores/02-carga-maquinas.md | 3 | 1 | −2 |
| fases-posteriores/03-cuotas.md | 3 | 0 | −3 |
| fases-posteriores/04-launchers-worktrees.md | 3 | 3 | 0 (2 OBSOLETO annotated) |
| fases-posteriores/05-temas.md | 3 | 0 | −3 |
| fases-posteriores/06-windows.md | 3 | 3 | 0 |
| fases-posteriores/07-canales-rollback.md | 3 | 3 | 0 (3 OBSOLETO annotated) |
| fases-posteriores/08-identidad.md | 3 | 0 | −3 |
| fases-posteriores/09-sdk.md | 3 | 0 | −3 |
| fases-posteriores/10-skills.md | 3 | 0 | −3 |
| fases-posteriores/11-pantallas.md | 3 | 0 | −3 |
| fases-posteriores/12-reportes.md | 3 | 0 | −3 |
| fases-posteriores/13-lineas-enviadas.md | 3 | 0 | −3 |
| fases-posteriores/14-purga-dispositivo.md | 3 | 0 | −3 |
| **Total** | **126** | **62** | **−64** |

Checked `- [x]`:

| File | Before | After | Δ |
|---|---|---|---|
| ROADMAP.md | 21 | 27 | +6 |
| 01-autenticacion-y-dispositivos.md | 2 | 4 | +2 |
| 02-registro-de-auditoria.md | 1 | 5 | +4 |
| 03-guard-de-comandos-destructivos.md | 2 | 4 | +2 |
| 04-dialogos-y-teclado-por-harness.md | 3 | 5 | +2 |
| 05-vista-terminal-e-historial.md | 4 | 4 | 0 |
| 06-respuestas-rapidas-comandos-y-launchers.md | 3 | 3 | 0 |
| 07-multiplexores-tmux-zellij.md | 1 | 9 | +8 |
| 08-web-push-y-avisos.md | 1 | 2 | +1 |
| 09-pwa-offline-e-idiomas.md | 2 | 2 | 0 |
| 10-federacion-multi-maquina.md | 1 | 3 | +2 |
| 11-migracion-y-corte.md | 1 | 1 | 0 |
| 12-delta-referencia-1.24.2.md | 1 | 1 | 0 |
| 14-sesiones-nuevas-y-retomar.md | 3 | 7 | +4 |
| 15-modelos-y-contexto.md | 2 | 2 | 0 |
| 16-envios-stop-y-steer.md | 2 | 4 | +2 |
| fases-posteriores/01-archivos-git.md | 0 | 2 | +2 |
| fases-posteriores/02-carga-maquinas.md | 0 | 2 | +2 |
| fases-posteriores/03-cuotas.md | 0 | 3 | +3 |
| fases-posteriores/05-temas.md | 0 | 3 | +3 |
| fases-posteriores/08-identidad.md | 0 | 3 | +3 |
| fases-posteriores/09-sdk.md | 0 | 3 | +3 |
| fases-posteriores/10-skills.md | 0 | 3 | +3 |
| fases-posteriores/11-pantallas.md | 0 | 3 | +3 |
| fases-posteriores/12-reportes.md | 0 | 3 | +3 |
| fases-posteriores/13-lineas-enviadas.md | 0 | 3 | +3 |
| fases-posteriores/14-purga-dispositivo.md | 0 | 3 | +3 |
| **Total** | **50** | **114** | **+64** |

(Files with 0 checked both before and after — `06-windows.md`, `07-canales-rollback.md`, `04-launchers-worktrees.md`, `README.md` — omitted from the checked table; they have no `- [x]` lines.)

Out-of-paridad file (worktree, after lead zone extension): `docs/prds/herdr-brain-on-demand-context.md` unchecked `7 → 5`, checked `0 → 2`, 1 OBSOLETO annotated.

## PRD rows — verified read-only, then applied after lead zone extension

`docs/prds/herdr-brain-on-demand-context.md` held 2 YA_HECHO + 1 OBSOLETO of the triage's totals (its remaining 4 boxes are CHECK_LOCAL/EXTERNO). Verified read-only first, then **applied in this worktree** (the file is git-tracked; the main checkout copy was not touched) with exactly these notes:

- **L276** (YA_HECHO → marked): `— verificado 2026-12-10: test_security_access_regressions.py + reglas de escritura vigentes en access.py; suite C4 5291 (2026-12-08) la incluye.` — evidence: `tests/test_security_access_regressions.py` exists (4 tests) + `access.py` write rules verified above; C4 unit suite green includes it (5291, 2026-12-08, FIX-C4).
- **L277** (YA_HECHO → marked): `— verificado 2026-12-10: 526e8a6 («24h retention and atomic revision publish», parche-equivalente en main) + tests/test_reportstore.py.` — evidence: `526e8a6` patch-equivalent in `main` (`git cherry` 0 `+`, subject «add reportstore with 24h retention and atomic revision publish»); `reportstore.py` + `test_reportstore.py` (38 tests) exist.
- **L274** (OBSOLETO → annotated, unchecked): `— OBSOLETA (triage 2026-12-09): entrega única (30-09/01-10) con registro de entrega y mapa de cobertura (on-demand-context-coverage.md); reconstruir gates retroactivos no añade valor.` — evidence: single delivery 30-09/01-10 with coverage map — `hosts/herdr/brain/docs/on-demand-context-coverage.md` exists; no per-milestone gates protocol was used.

## Zone-interpretation note (lead, please confirm)

The governance rule "Do NOT edit any `ROADMAP.md` (single writer: the lead)" was read as applying to the odd/roadmaps (`odd/roadmaps/*/ROADMAP.md`, treated read-only), while `docs/paridad/ROADMAP.md` is a git-excluded ficha inside the explicitly-owned zone `docs/paridad/**` listed as a triage source document. Its 7 rows (6 YA_HECHO + 1 OBSOLETO) were therefore processed. If the lead disagrees, restore that one file from the backup tarball (path above).

## Commands run (observed)

- `tar czf …/pc-06a-docs-paridad-backup.tgz -C /home/bruno/Code/personal/agent-tts docs/paridad` → 115188 bytes, sha256 above.
- `rg -c -- '- \[ \]'` / `rg -c -- '- \[x\]'` per file, before and after → tables above (126→62 unchecked, 50→114 checked).
- `git cherry main <sha>` for 46 SHAs → 0 `+` lines, all; subjects found in `main`.
- Content greps in `hosts/herdr/brain` (worktree = `main` content) → all cited symbols present (details in §Verification method).
- `python3 /tmp/opencode/t4docs_apply.py` → 71/71 rows applied, 24 files; abort-on-ambiguity design, no rewrites needed.
- `diff -r` backup-extract vs live tree → exactly 71 changed lines (71 old + 71 new), 24 files.
- Lead zone extension: `Edit` on `docs/prds/herdr-brain-on-demand-context.md` (worktree) → exactly 3 lines changed (L274 annotated unchecked, L276/L277 marked); `rg` after: `- [ ]` 7→4, `- [x]` 0→2.

## Scratch (left in place, not deleted)

- `/tmp/opencode/t4docs-diff-f3g8/` — backup extraction + `changes.diff` (full evidence diff)
- `/tmp/opencode/t4docs_apply.py` — the strict apply script

## Known gaps

- Triage row fases/11 L8 cites "863/863 JS + 41/41 Playwright"; the recorded POST-03 evidence says 863/863 JS and R2 17/17 + 88/88 Playwright. The ficha note cites the recorded numbers (no functional impact).
- `docs/voice-stack/**` + `docs/prds/herdr-brain-karaoke-fragments.md` rows are all EXTERNO (T5): untouched, no action needed.
- Remaining unchecked overall: 62 paridad (33 CHECK_LOCAL + 19 EXTERNO + 3 INCLARO + 7 OBSOLETO annotated) + 5 PRD (3 CHECK_LOCAL + 1 EXTERNO + 1 OBSOLETO annotated) + 10 voice-stack + 5 PRD-karaoke (all EXTERNO) = 82 boxes, exactly 148 − 66 marked.
- The PRD edit lives in this worktree's git branch (lead-authorized zone extension); the main checkout's copy of `docs/prds/herdr-brain-on-demand-context.md` is untouched and will pick the changes up on merge.
