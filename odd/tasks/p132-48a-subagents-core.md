# P132-48a — pure `subagents.py` module: discovery + masked reads of subagents

- Objective: `hosts/herdr/brain/src/herdr_brain/subagents.py`, HTTP-agnostic, injectable session root and clock (routing is P132-48b).
- Branch: `feat/p132-48a-subagents-core` (worktree `agent-tts-worktrees/p132-48a-subagents-core`), delivery: single slice, no push.
- Test runner: `cd hosts/herdr/brain && ./.venv/bin/python -m pytest tests/test_subagents.py` (PN-23 sandbox wrapper).
- Edit surface: `subagents.py`, `tests/test_subagents.py`, this file. Nothing else.

## Specs

- **S1:** `agent_id` inválido (no `^a[0-9a-f]{6,32}$`, incluye `../x`, vacío, mayúsculas, >32) → error tipado sin tocar el sistema de ficheros (test con fs espiado: 0 `open/stat` sobre paths derivados).
- **S2:** El módulo solo lee bajo el `session_dir` recibido; un `agent_id` válido cuyo fichero es symlink fuera de la raíz → no encontrado; un id de otra sesión → no encontrado (test).
- **S3:** Todos los strings salientes van enmascarados y con topes: un secreto (incl. bloque PEM repartido en varios pasos) no aparece en la salida; mask ANTES de truncar (secreto a caballo del límite no se filtra).
- **S4:** Estados correctos con reloj inyectado: `finished:true` → `finished`; sin finished + jsonl reciente → `running`; sin finished + jsonl > ventana → `stale` (anti-fantasma).
- **S5:** Robustez: meta corrupto, jsonl con línea inválida, directorio vacío o ausente → lista vacía/pasos parciales sin excepción; sin dependencias nuevas.

## Tasks

- [x] T1 (S1-S5, inline): tests RED (ImportError, module absent) -> `subagents.py` GREEN (68 passed) -> full unit/API suite 6919 passed, 2 skipped. Route: inline (single unit, no parallel units). Commit: `feat(brain): add pure subagents discovery and masked read module` (this branch HEAD).
  - Mutation checks (tests discriminate): fs access before id validation -> 17 failed; truncate-before-mask -> 1 failed; per-field masking -> 1 failed; no realpath containment -> 2 failed.
  - Verifier: pending (independent verifier required, risk security/auth).

## Log

- L1 (2026-12-19): operator approved parity-132 plan and defaults Q1-Q28; Lote 5 authorized 2026-12-20.
- Decisions: list sorted newest-first with cap 50; metaless logs listed (never `finished`); tool inputs rendered as `key: value` text (not JSON) so multiline PEM survives masking; masking runs on the joined payload of all fields (spans crossing field boundaries are applied), unhinted, before per-field truncation; very large logs read head (prompt) + tail window.
- Known limit: a PEM block whose BEGIN fence lies outside the read window/step cap (older than the newest 200 steps or the tail window) cannot be detected from the kept steps; the masker needs both fences in the payload.
