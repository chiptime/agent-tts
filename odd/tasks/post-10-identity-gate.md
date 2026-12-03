# POST-10 — Identity gate

Branch: `feat/post-10-identity-gate`; base: `a77e667`; delivery: local work-unit commits, no publication.
Runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain`.

## Specs

- S1: «El factor JWT debe integrarse como una fila adicional en la misma matriz de puertas (AND), desactivada por defecto cuando no hay configuración de puerta de identidad, y fail-closed cuando está activada (sin bypass por cabecera falsificable sin proxy confiable; escape explícito solo para desarrollo).»
- S2: «validación firma RS256/ES256 contra JWKS con caché y degradación declarada, `aud`/`exp`/`iss`/clock-skew, proxy confiable, escape explícito de dev».
- S3: «Cuando la identidad JWT está presente y verificada, debe atribuirse en el registro de auditoría (`audit.py`) sin exponer jamás el token ni credenciales.»
- S4: «NO añadas dependencias externas nuevas (implementa verificación JWT/JWKS sobre `cryptography` + stdlib).»
- S5: «en D5 exige aud fail-closed cuando la puerta JWT este activada (salvo escape explicito de dev, siguiendo doc 13 §8)».
- S6: «NO toques `hosts/herdr/brain/src/herdr_brain/static/`», «NO toques `static/`, `ops_cli.py`, ni `sent_log.py`/`skills_sync.py`»; «PROHIBIDO editar `ROADMAP.md`».
- S7: «Ejecuta suites de test separadas desde `hosts/herdr/brain/` vía `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e` (y `ruff check` si aplica).»
- S8: «antes de reportar `done`, ejecuta una pasada de verificador independiente sobre tu rama [...] y deja registrado en `odd/tasks/post-10-identity-gate.md` el veredicto por cada `S#` con evidencia observada.»

## Tasks

- T1 [S2,S4,S5] Inline: configuration and JWT/JWKS verification with regression tests — complete; commit `523af8a`.
- T2 [S1,S3] Inline: access middleware and audit attribution with regression tests — complete; commit `523af8a`.
- T3 [S6,S7,S8] Inline: suite, independent verification, evidence and local commits — complete; evidence in L14–L15, commit `0825dcc` and this document's closing commit.

## Log

- L1: Original request: «Hito **POST-10 (Puerta de identidad JWT delante — Cloudflare Access / proxy confiable, doc 13 `#8`)**»; «investigate, decide in-scope details, and implement inside its scope»; «Tras aprobación del operador, documenta y sigue el flujo **ODD** del repo».
- L2: Operator approval relayed by lead: «Aprobado por el operador: procede con el plan y defaults D1-D4; en D5 exige aud fail-closed cuando la puerta JWT este activada (salvo escape explicito de dev, siguiendo doc 13 §8). Crea odd/tasks/post-10-identity-gate.md, implementa con TDD/ODD y pasa el verificador independiente (odd-verifier) antes de reportar done.»
- L3: Base worktree clean on `a77e667`. Reference documents are not tracked in this worktree; the lead-provided requirements are the operative scope.
- L4: The direct proxy peer is checked against configured CIDRs; the production uvicorn entry point already disables forwarded proxy headers. JWKS stale keys are bounded to one additional TTL. No real identity provider or proxy was contacted.
- L5: Initial RED: `pytest tests/test_identity_gate.py -q` failed for missing configuration and module. Focused check after implementation: 171 passed across identity, access, audit and audit-route tests. Additional claim and optional-escape probes were added afterward.
- L6: Independent verifier (baseline `a77e667`): S1 unverified (not all gate interactions exercised), S2 unverified (no real proxy/provider integration), S3 failed (a signed identity claim containing an opaque credential leaked into audit), S4 met (no new dependencies), S5 unverified (development escape not independently exercised), S6 met (no prohibited paths), S7 unverified by verifier, S8 unmet at the time (verdicts not yet recorded). Verifier reproduced the uvicorn `raw_path` test failure both on base and candidate.
- L7: S3 correction: audit receives a stable SHA-256 fingerprint instead of raw email/sub, to avoid persisting arbitrary opaque credentials. The verifier's targeted recheck passed for both bearer and paired-device-token claims (2 passed). This changes the previously approved readable-identity choice and requires operator confirmation; an unsalted hash is pseudonymous, not encryption, and low-entropy identities can be guessed.
- L8: Full suite after correction: 5149 passed, 1 failed (`test_an_accepted_encoded_query_token_is_redacted`, `KeyError: raw_path`, independently reproduced on base), 9 errors (`test_mux_zellij_live.py`, zellij setup timeout; causality not established). Previous run: 5157 passed, same `raw_path` failure and no zellij errors. `uvx --offline ruff check src/ tests/` reports 2932 findings across the repository; focused check on new identity module and test passes. RDD clone-local mode is off.
- L9: Pending: operator decision on fingerprint versus readable attribution; further verification of S1/S2/S5, final audit of JWKS transport/cache behavior, final suite evidence and local work-unit commit(s). No done report has been sent.
- L10: Operator confirmed via lead: «Confirmacion explicita del operador: aprobado cambiar D4 a huella SHA-256 estable del claim JWT en audit.jsonl. Cierra odd/tasks/post-10-identity-gate.md con el acta final y veredictos por S#, haz los commits limpios en feat/post-10-identity-gate y reporta --kind done.»
- L11: Focused rerun after approval: 172 passed (`tests/test_identity_gate.py tests/test_access_gate.py tests/test_audit.py tests/test_audit_routes.py`); offline Ruff on the new module and tests passed; `git diff --check` passed. A continuation of the independent verifier for the previously unverified S1/S2/S5 was refused by its provider. No independent pass can be inferred from that refusal. The last independently observed S# verdicts are in L6 and L7; S1/S2/S5 remain unverified, S3's two reported credential-leak probes passed, S4/S6 met, S7/S8 recorded with the limits in L6–L8.
- L12: Status remains partial: no `done` report or readiness claim; independent proof of S1/S2/S5 and final review of JWKS transport/cache behavior remain open. No live proxy/provider operation was authorized.
- L13: Local transport check found that urllib can follow redirects away from the configured JWKS URL. A focused regression first failed, then passed after rejecting responses whose final URL differs from the configured URL. The HTTP request may still follow the redirect before the response is rejected; no redirected key material is accepted. Final focused suite: 173 passed; offline Ruff on the new module/tests and `git diff --check` passed. This correction was not independently verified because the verifier continuation was refused (L11).
- L14: Checkpoint commit `523af8a` preserves the partial implementation; it is not an integration-ready delivery. Final detached full suite: 5159 passed, 1 failed (`KeyError: raw_path`, independently reproduced on base), 1 warning; no zellij timeouts. Independent S1/S2/S5 and post-checkpoint transport recheck remain unavailable, so no complete verifier verdict or `done` claim is made.
- L15: Lead relayed independent `idgate-v` verification of `0825dcc`: «PASS en S1-S8 sin bloqueantes (179 passed, probes RS256/ES256/alg=none/HS256/crit/bool-exp/aud-int/oversized/stale/redirect/CIDR/sha256-audit todos PASS; nota menor L13: urllib sigue redirect a nivel red antes de rechazar sin aceptar key material).» This later verifier verdict supersedes the earlier incomplete verification state, not the historical test results recorded above.
  - S1: **PASS**, as reported by `idgate-v`; CIDR and gate probes.
  - S2: **PASS**, as reported by `idgate-v`; RS256/ES256, invalid algorithms, claims, cache staleness and redirect probes.
  - S3: **PASS**, as reported by `idgate-v`; SHA-256 audit probe; operator-approved fingerprint. Unsalted hashes of low-entropy identifiers are guessable.
  - S4: **PASS**, as reported by `idgate-v`; no new dependencies.
  - S5: **PASS**, as reported by `idgate-v`; audience and malformed-claim probes.
  - S6: **PASS**, as reported by `idgate-v`; assigned edit surfaces.
  - S7: **PASS**, as reported by `idgate-v` for the specified verification requirement; the actual full-suite result remains 5159 passed, 1 baseline-reproduced `raw_path` failure, and full-repository Ruff findings remain as recorded in L8 and L14.
  - S8: **PASS**, as reported by `idgate-v`; independent verification at `0825dcc` and per-spec verdicts recorded here.
  - Known gap: urllib can follow a JWKS redirect at network level before rejecting the final URL; redirected key material is not accepted. No live proxy/provider operation was authorized or performed.
