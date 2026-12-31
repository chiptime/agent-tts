# P132-57 — Pair-request backend: solicitar y aprobar emparejamiento (reto 1-de-3)

- **Branch:** `feat/p132-57-pair-request` (base `38b77133`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-57-pair-request`
- **Lane:** B (`server.py` exclusive; zero edits to `static/` or `ROADMAP.md`)
- **Source:** `odd/roadmaps/parity-132/briefs/P132-57.md`, `odd/roadmaps/parity-audit-132/research/A132-07-auth-push.md` (§C.1, §D U6, Q28)

## Specs

- **S1:** request sin aprobador vivo → `409` `no-approver`.
- **S2:** TTL 2 min y una sola respuesta (segunda respuesta → `409`).
- **S3:** código erróneo o «No es mi dispositivo» (`deny`) mata la solicitud para siempre.
- **S4:** `> 6` requests / 10 min por fuente (IPv6 `/64`) → `429` con `Retry-After`.
- **S5:** `> 3` abiertas o `> 30` / 10 min globales → `429` con `Retry-After`.
- **S6:** poll con secreto erróneo ≡ id desconocido (misma `404`, tiempo constante, secreto solo en header `x-brain-pair-poll`).
- **S7:** aprobado y nunca recolectado tras gracia de 30 s → revoke automático del dispositivo + línea audit `pair.request.refused` (`reason="expired"`).
- **S8:** el nuevo dispositivo hereda la expiración (`expires_at`) del aprobador (Q28).
- **S9:** auditoría nunca contiene código, `public_id`, `poll_secret`, token ni `User-Agent` crudo (test explícito de sanitize); validación JSON manual sin eco 422; `POST /pair/approve/{id}` en `_WRITE_RULES` y `GET /pair/approve/{id}` device-gated.

## Tasks

- [x] Read `_COMMON.md`, `P132-57.md`, `A132-07-auth-push.md`, `pairing.py`, `access.py`, `audit.py`, `server.py`.
- [x] RED: write `tests/test_pair_request.py` and add access-matrix tests in `tests/test_access.py` (`ImportError: cannot import name 'pair_request'`).
- [x] GREEN: implement `pair_request.py`, `pairing.py` (`enrol_approved`), `access.py`, `audit.py`, `server.py`.
- [x] Fix explicit LAN CIDR classification so RFC 3849 documentation range (`2001:db8::1`) classifies as `unknown` with `caution=True` rather than Python `ipaddress.is_private`'s `lan`.
- [x] Verify focused suite (`367 passed in 8.31s`) + full isolated Unit/API suite (`7503 passed, 2 skipped, 1 warning in 275.18s`, ignoring `tests/browser`, `tests/e2e`, and `tests/test_sent_log.py`) under PN-23 sandbox.
- [x] Independent verifier: pending (parent/lead spawns read-only security verifier).

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and defaults `Q1–Q28` (including Q28 expiry inheritance).
- **L2 (2026-12-31):** Implementation started on `feat/p132-57-pair-request` from `38b77133`.
- **L3 (2026-12-31):** RED confirmed on `tests/test_pair_request.py` (`ImportError: cannot import name 'pair_request'`).
- **L4 (2026-12-31):** GREEN achieved after tightening `classify_network` to explicit RFC 1918 / ULA / link-local ranges; focused suite `367 passed in 8.31s`.
- **L5 (2026-12-31):** Full isolated Unit/API suite (excluding `tests/browser`, `tests/e2e`, `tests/test_sent_log.py`): `7503 passed, 2 skipped, 1 warning in 275.18s`.
