# POST-12 — Skills synchronization

Branch: `feat/post-12-skills-sync` · Delivery: two local work-unit commits, no publication · Runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain/`.

## Specs

- S1: «Origen único en `~/.config/herdr-brain/skills/` (configurable vía env/parámetro para tests).» Skills use a directory containing `SKILL.md`.
- S2: «`herdr-brain skills sync [--dry-run]` (y previsualización/estado): manifiesto con hashes SHA-256 por skill, copia solo a los directorios configurados por harness (`claude`, `opencode`, etc.)».
- S3: «validación de contenido/rutas antes de copiar (sin path traversal ni symlinks fuera de raíz)»; reject symlinks and invalid skill frontmatter.
- S4: «borrado **solo** de ficheros que el propio sync escribió (marca lateral + manifiesto: jamás sobrescribir ni borrar ficheros ajenos ni symlinks del usuario)».
- S5: `--dry-run` performs no writes; `skills status` reads the last sync summary.
- S6: «persistir el resumen del último sync en un JSON de estado bajo `state_dir` ... escritura atómica»; sidecar manifests are also atomic.
- S7: «C1: Seguridad y enmascarado (`secrets_mask.py`) — no filtrar secretos en salidas/estado» and «NO toques ... `static/`».
- S8: Run focused tests, the separate Brain unit/API suite and applicable lint; independent verification records a verdict for each spec before reporting done.

## Tasks

- T1 [S1-S4,S7]: Implement and test safe catalog synchronization; route delegated implementation plus inline lock correction; code committed `c77a344`; independent verifier PASS.
- T2 [S2,S5-S8]: CLI, state, integration tests and independent verification; code committed `c77a344`; independent verifier PASS; this documentation commit records the result.

## Log

- L1: «Hito **POST-12 (Distribución de skills a harnesses — `herdr-brain skills sync`, doc 13 `#10`)** ... Investiga primero en modo solo lectura ... Tras aprobación del operador, documenta y sigue el flujo **ODD** ... **Verificador independiente obligatorio (`odd-verifier`)**».
- L2: Proposal presented; operator continued after relay of approval of the four defaults. No real harness directories will be modified during verification. RDD is disabled clone-locally.
- L3: CodeGraph reports this worktree is not indexed; use local source inspection. The reference parity documents are absent from this worktree; the original brief supplies the required contracts.
- L4: The initial CLI tests failed because `skills` did not exist. Implementation and focused tests are present but uncommitted; 15 focused tests pass after two correction batches. The same safety blocker remains: a target can be replaced between verification and `unlink`, so preservation of foreign files and symlinks under concurrency is not proven. Independent verifier verdicts S1-S8 remain pending; do not mark complete.
- L5: After correction, the Brain unit/API suite detached from the controlling terminal returned 5167 passed, 1 failed (`test_an_accepted_encoded_query_token_is_redacted`, `KeyError: raw_path`); base causality is unproven. A run with stdin redirected alone hung on `test_interactive_getpass_channel`. Ruff is unavailable in the existing environment. No work-unit commit has been made.
- L6: Operator explicitly accepted the POSIX threat model: `dir_fd`, `O_NOFOLLOW`, SHA-256 verification and an exclusive `fcntl.flock` serialize cooperating syncs sharing `state_dir`; concurrent external same-UID mutation between verification and unlink is outside this userspace model. The lock is not taken or created in dry-run. Lock test observed RED before implementation and GREEN afterward; all 16 focused tests passed.
- L7: C4 after the lock: 5168 passed, one failed (`test_an_accepted_encoded_query_token_is_redacted`, `KeyError: raw_path`); lead reports the same failure reproduced on base `a77e667`, evidence not independently inspected in this worktree. Ruff remains unavailable. Independent verifier verdicts S1-S8 pending.
- L8: Code and regression tests committed as `c77a344`. The independent `odd-verifier` must provide S1-S8 verdicts before the second work-unit commit and completion report.
- L9: Lead relayed independent verifier `skills-v` results for `c77a344` against `a77e667`: PASS S1–S8 without blockers. Reported checks: 27 passed in skills sync and desktop CLI regression tests; 64 passed in the CLI suite; 33 adversarial probes passed. These results are a verifier handoff, not tests independently rerun by this session.
  - S1: PASS — catalog and source handling.
  - S2: PASS — synchronization, manifest and CLI coverage.
  - S3: PASS — symlink, FIFO and invalid UTF-8 adversarial checks.
  - S4: PASS — foreign files and hostile sidecars preserved; catalog removal and force behavior checked, within the accepted POSIX threat model from L6.
  - S5: PASS — dry-run performed zero writes and did not block on the held lock.
  - S6: PASS — state and sidecar behavior; 1.5-second flock serialization probe.
  - S7: PASS with verifier note — masking checks passed, but `mask_text` respects the global `HERDR_BRAIN_SECRET_MASKING=off` kill switch; masking must not be described as unconditional when that switch is set.
  - S8: PASS — independent verification reported; C4 baseline failure and unavailable Ruff remain disclosed in L7.
