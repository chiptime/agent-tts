# P132-38 — Launchers añadidos (recetas, re-verificación, auditoría)

Objective: recipe-only added launchers persisted in `<state_dir>/launchers-added.json`, merged
READ-ONLY into the operator launcher allowlist; `launchers.toml` is never written.
Branch `feat/p132-38-launchers-added` (base `4ff634dd`) · delivery `single-pr` (lead owns merge) ·
runner: `./.venv/bin/python -m pytest` from `hosts/herdr/brain/` inside a PN-23 `SANDBOX`.

## Specs

- **S1:** solo filas-receta; `argv` SIEMPRE server-side desde la tabla versionada (el cliente nunca manda `argv`).
  - Scope: `recipes.py` (NEW, `RECIPE_TABLE_VERSION`, `build_recipe_argv`, `reverify_entry`),
    `POST /session/launchers/added` body `{label, harness, options}`. Acceptance: unknown harness,
    unknown option, wrong option type, shell metacharacter, control char or leading-dash value are
    refused with fixed 422 strings and zero echo; a body carrying `argv`/`command` is a 422; the
    stored `argv` equals `build_recipe_argv(harness, options)` byte for byte; no read route returns
    `argv`. Check: `tests/test_launchers_added.py`.
- **S2:** re-verificación al leer descarta automáticamente cualquier fila irrecuperable o alterada.
  - Scope: `launchers_added.py` `load()`/`list_entries()`. Acceptance: a row whose stored `argv`
    differs from the rebuilt one, or whose `recipe_version` is not the current one, is skipped on
    read while its healthy siblings keep serving; the store is not marked corrupt; the tampered id
    no longer resolves in `/operator/launch` (404, nothing typed). Check: `tests/test_launchers_added.py`.
- **S3:** `MAX 20`; duplicado por línea rechazado; archivo corrupto lee vacío y bloquea escrituras sin sobreescribirlo.
  - Scope: `MAX_ADDED_LAUNCHERS = 20`, add/remove/rename. Acceptance: the 21st add is 409
    `launchers.limit_reached`; an add whose canonical argv equals an existing row is 409
    `launchers.duplicate` (whatever the label); malformed JSON / wrong schema reads `[]` with
    `corrupt: true` and every mutation is 409 `launchers.corrupt` with the file bytes unchanged.
    Check: `tests/test_launchers_added.py`.
- **S4:** `no_prompts` hereda la reja de confirmación/política de `/operator/launch`.
  - Scope: added rows merged into `operator_config.launchers()` as `Launcher` rows. Acceptance:
    `POST /operator/launch {id: <added no_prompts row>}` without confirm is 409
    `confirmation_required` and types nothing; with `confirm: true` it executes the recipe command
    line through `launch_operator_tab`; a plain added row launches without confirm; there is no
    other route that executes an added launcher. Check: `tests/test_launchers_added.py`.
- **S5:** `audit` en cada add/remove/rename (device + longitudes + outcome, sin contenido libre) + `launchers.toml` estrictamente inmutable (test explícito).
  - Scope: `audit.py` METADATA_KEYS (`entry_id`, `label_len`), the three routes. Acceptance: every
    attempt writes one `launcher.added.add|remove|rename` line carrying `device`, `outcome` and,
    when known, `entry_id`, `harness` (canonical name only), `label_len`; never the label text,
    option values or argv; `launchers.toml` bytes + mtime are identical before and after
    add/remove/rename. Check: `tests/test_launchers_added.py`.

## Tasks

- T1 — S1 `recipes.py` versioned table + `build_recipe_argv` + `reverify_entry` — route: inline (no Writer trigger: single dependent unit) — status: done (evidence: L5)
- T2 — S2,S3 `launchers_added.py` store (0600 atomic, limit, duplicate, corrupt, re-verify) — route: inline — status: done (evidence: L5)
- T3 — S4,S5 `operator_config.py` read-only merge + `audit.py` keys + `access.py` `_WRITE_RULES` — route: inline — status: done (evidence: L5)
- T4 — S1..S5 `server.py` routes (GET + 3 POST, manual JSON, `asyncio.to_thread`, audit) — route: inline — status: done (evidence: L5)
- T5 — S1..S5 `tests/test_launchers_added.py` (NEW) + `tests/test_access.py` — route: inline — status: done (evidence: L5)
- T6 — focused suite + full isolated Unit/API suite + commit — route: inline — status: done — focused 358 passed (`test_launchers_added` 132, `test_access_gate` 155, `test_operator_config` 42, `test_access` 29); full Unit/API 7720 passed, 2 skipped, 2 warnings in 319.30s; one commit on `feat/p132-38-launchers-added` (SHA reported to lead)

## Log

- L1 — Operator approved `parity-132` and all 28 defaults (Q1–Q28) on 2026-12-19 (per `_COMMON.md`); Q16 default: recipes-only, the client never sends argv.
- L2 — 2026-12-31 fleet dossier `parity-132/p132-launchadd`: implement P132-38 in Lane B, `server.py` exclusive, ZERO edits to `static/`, `ROADMAP.md` or the main checkout; allowed surface = the 9 brief files; standing authorizations: local edits, PN-23 sandbox tests, local commits on the feature branch; NO merge/push/service restart.
- L3 — 2026-12-31 evidence: harness flags probed from each CLI's own `--help` on this machine — claude `--model`, `--dangerously-skip-permissions`; codex `--model`, `--dangerously-bypass-approvals-and-sandbox`; opencode `--model provider/model`, `--auto`; pi `--model` only (no skip-permissions flag verified → `no_prompts` not offered for pi); antigravity (`agy`) `--model`, `--dangerously-skip-permissions`. Harnesses without launch evidence (cursor, grok, hermes, kiro, muse, opencode2) are not in the table.
- L4 — 2026-12-31 design decisions (in scope): added rows launch ONLY through `POST /operator/launch` (no dedicated launch route), merged by `OperatorConfig.launchers()` via an attach seam so the `no_prompts` gate is literally the same `launch_plan` code; operator TOML rows win on id collision; `argv` never crosses a read route; RDD is off (clone-local) so no native review lifecycle; independent verifier pending (lead dispatches).
- L5 — 2026-12-31 T6 verification (PN-23 sandbox, `./.venv/bin/python -m pytest` from `hosts/herdr/brain/`): focused `test_launchers_added.py test_operator_config.py test_access.py test_access_gate.py` → 358 passed in 4.42s, exit 0 (per-file: 132 / 42 / 29 / 155); full isolated Unit/API `tests/ --ignore=tests/browser --ignore=tests/e2e` → 7720 passed, 2 skipped, 2 warnings in 319.30s, exit 0 (both warnings pre-existing in `test_credentials` / `test_voice_dialog`). No brain lint gate exists (CI lints `engine/` only). Sanity: no debug leftovers in the 8 code files; the only `secrets` use is stdlib `token_hex(5)` for entry ids; the 2 deleted lines in `operator_config.py` are the widened `typing` import and the old one-line `launchers()` body replaced by the S4 merge seam. All 6 tasks closed in one commit (single-pr, lead owns merge).
