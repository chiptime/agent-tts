# P132-04 — `POST /msg/broadcast` + `GET /msg/who` flota

- **Branch:** `feat/p132-04-msg-broadcast` (base `5b369d69`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-04-msg-broadcast`
- **Lane:** B (`server.py` exclusive, ZERO `static/` edits)
- **Risk:** `audit`, `security`

## Specs

Verbatim from `odd/roadmaps/parity-132/briefs/P132-04.md`:

- **S1:** broadcast a N panes → N recibos individuales (cada destino audita `msg.send`) + UNA línea `msg.broadcast`.
- **S2:** `target` `<host>` desconocido → `422` sin enviar nada (preflight `who`, 0 envíos, 0 fugas de target desconocido en audit).
- **S3:** límites `30/10min` emisor y `6/10min` par respetados con refusal verbatim.
- **S4:** `body` vacío / whitespace / `>4000` / JSON malformado → `422` (sin eco de secretos ni `detail[0].input`).
- **S5:** sin crew → solo panes locales y campo `targets` refleja la realidad; `POST /msg/broadcast` protegido por `_WRITE_RULES` (Origin + device gate) y ejecutado con `asyncio.to_thread`.
- **S6:** cuerpo que cruza host remoto mock llega YA enmascarado (`mask_text` verificado sobre el payload capturado).

## Tasks

- [x] T1: Write failing tests (`tests/test_walky_broadcast.py`, `tests/test_access.py`) covering S1–S6 (RED).
- [x] T2: Implement `target` metadata key in `audit.py`.
- [x] T3: Implement `WalkyService.broadcast` in `walky/service.py`.
- [x] T4: Implement `FederatedWalkyService.broadcast` in `walky/federation.py`.
- [x] T5: Register `POST ^/msg/broadcast$` in `access.py` `_WRITE_RULES`.
- [x] T6: Implement `POST /msg/broadcast` in `server.py` with manual JSON validation (no 422 input echo) and `asyncio.to_thread`.
- [x] T7: Run focused tests + full isolated Unit/API suite and verify GREEN (focused 160 passed; full suite 7384 passed, 2 skipped, 2 warnings).
- [ ] T8: Commit cleanly on `feat/p132-04-msg-broadcast` (zero AI attribution) and report `verifier pending`.

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all 28 defaults (`Q1–Q28`), including Q21 (broadcast v1 targets panes with active agent sessions from `who()`, no wake).
- **L2 (2026-12-21):** Worktree initialized on `feat/p132-04-msg-broadcast` @ `5b369d69`. Proceeding with RED → GREEN.
- **L3 (2026-12-21):** Lead decision applied: in solo mode, `target="all"` or omitted (`None`) targets local panes, and matching `default_self_name()` (or exposed `roster.self_name` when `not roster.has_crew`) also targets local panes (normalized); unknown hosts refuse before sending with zero audit leaks. RED observed (2 failed / 13 passed on new tests), fixed in `walky/service.py` (`_resolve_solo_target`, `_broadcast_solo`) and `walky/federation.py`. Focused isolated suite (`tests/test_walky_broadcast.py tests/test_walky*.py tests/test_access.py`): 160 passed in 6.43s. Full suite and commit deferred to parent.
- **L4 (2026-12-21):** Isolated full Unit/API suite: 7384 passed, 2 skipped, 2 warnings. Independent security verifier pending lead dispatch; native review disabled by clone-local setting.
