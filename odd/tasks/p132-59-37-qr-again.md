# P132-59 + P132-37 — QR Pairing Deep Link (`?pair=`) + «Again» Local-First en `#new-sheet`

Objective: deliver the QR pairing deep link (CLI mints `<url>?pair=<code>`, PWA pre-fills and focuses `.pair-code`, strips `pair` from the URL) and the «Otra vez» / «Again» quick row in `#new-sheet` (last successful launch persisted in `localStorage`, re-POSTed with a FRESH `request_id`).
Branch: `feat/p132-59-37-qr-again` (base `749efc9f`) · Delivery: `ask-on-risk` · Test runner: `node --test tests/js/` and `./.venv/bin/python -m pytest` inside the PN-23 sandbox (see Log L2).
Brief: `/home/bruno/Code/personal/agent-tts/odd/roadmaps/parity-132/briefs/P132-59-37.md` (read-only).

## Specs

Quoted verbatim from `briefs/P132-59-37.md` (Acceptance Criteria + Goal bullets).

- **S1 (`59`):** el QR deep link abre la PWA con `.pair-code` prellenado y con foco (`?pair=<code>`).
  - Scope: `static/pairing.js`. An unpaired device that opens `?pair=<code>` gets the pairing form revealed (Ajustes opened), `.pair-code` set to `<code>` and focused. A paired device shows nothing extra (no form exists there).
  - Checks: node test (fake DOM: `.pair-code.value === code`, focused, `open-settings` event); Playwright (`input_value()`, `document.activeElement`), `blocked_requests` empty.
- **S2 (`59`):** sin el parámetro `?pair=`, el formulario queda vacío.
  - Checks: node test (`.pair-code.value === ""` with no `pair` param); Playwright (plain `/` → `input_value() == ""`).
- **S3 (`59`):** el parámetro `pair` se limpia de la URL vía `history.replaceState` tras el prellenado.
  - Scope: ONLY `pair` is removed; every other query parameter and the hash survive. The strip runs as soon as the module has read the code (so it never lingers in history even if `/devices` never settles).
  - Checks: node test (`history.calls[0].url === "/?v=7"` for `?pair=X&v=7`); Playwright (`page.url` has no `pair`, keeps `v`).
- **S4 (`59`):** `node --test tests/js/pairing.test.js` + tests CLI del QR verdes.
  - Scope: CLI helper `pair_deep_link(url, code)` → `<url>?pair=<code>` (keeps existing query params, replaces an existing `pair`, hash stays last, empty url/code → `""`). `herdr-brain pair` prints the deep link (and its QR when it fits) ONLY when a remote URL resolves from env/config.env — never probing tailscale from the pair verb. Existing stdout pins stay: the code is still line 0; `herdr-brain qr` is untouched (its QR carries exactly the plain URL, `test_cutover.py`).
  - Checks: `tests/test_pairing_cli.py` (new), `tests/test_pairing.py`, `tests/test_ops_qr.py`, `tests/test_cutover.py::TestQrVerb`.
- **S5 (`37`):** la fila «Otra vez» re-POSTea `POST /session/new` con `request_id` NUEVO y mismos parámetros tras un launch exitoso.
  - Scope: `static/app.js` (`#new-sheet` zone), `static/index.html`, `i18n/{es,en}.js`. Persist `{harness, cwd, workspace_id, label}` under `localStorage["brain.new.again"]` (try/catch, never a secret or token; `task` and `title` are per-session content and are NOT replayed). Row at the top of `#new-sheet`, `textContent` only, `>= 44px` tap target, shows `harness` + folder. One tap POSTs `{harness, cwd, workspace_id, title: null, task: null, request_id: <fresh>}`.
  - Checks: node tests (`new-session-again.test.js`: record shape, fresh id per tap, wire body); Playwright (`test_qr_again.py`: launch → reopen → row → tap → second POST with a distinct `request_id`, same `harness`/`cwd`/`workspace_id`).
- **S6 (`37`):** si harness o carpeta ya no se ofrecen, la fila se oculta o deshabilita con motivo honesto (sin lanzar).
  - Scope: calm-load — the row is drawn from `localStorage` on sheet open (before any fetch), then re-validated when `/session/roots` lands: harness must be in `harnesses`, cwd must pass `isCwdStillOffered` (roots/recents/favourites/spaces), and a saved `workspace_id` must still be a listed space. Not offered → `disabled` + a `role="status"` reason. Fetch failure → disabled + "could not verify" reason. A disabled row never POSTs.
  - Checks: node (`againOffered` reasons `harness`/`cwd`); Playwright (offer without the harness → disabled + reason, zero POST).
- **S7 (`37`):** «Again» nunca se confunde con retry-receipts (ids distintos por operación).
  - Scope: «Again» mints through `mintRequestId` directly and never reads or writes `newLaunchRetry`; `launchRequestId`'s reuse-by-`sameLaunchForm` is bypassed on purpose (the saved params WOULD match the hold and replay the cached response instead of launching).
  - Checks: node (`againRequestId` twice → distinct ids; differs from `launchRequestId` reuse); Playwright (two «Again» taps → two distinct ids, two launches).

Constraints carried from the brief: ZERO edits to `server.py`, `sw.js`, `tests/browser/conftest.py`, `ROADMAP.md`, main checkout. No new `var(--panel-2...)` in `index.html` (pin = 9). `> span:not(.who)`, `#call-drawer`, karaoke untouched. Re-pin `EXPECTED_DIGESTS`.

## Tasks

- T1 · S1-S3 · inline · RED tests `tests/js/pairing.test.js` (pair link) + GREEN `static/pairing.js` (`readPairCode`, `stripQueryKey`, `consumePairCode`, pre-fill) · commit: pending
- T2 · S4 · inline · RED `tests/test_pairing_cli.py` (new) + GREEN `pairing_cli.py` (`pair_deep_link`, deep-link output in `cmd_pair`) · commit: pending
- T3 · S5-S7 · inline · RED `tests/js/new-session-again.test.js` (new) + GREEN pure model in `static/app.js` (`againRecord`, `parseAgainRecord`, `againOffered`, `againRequestId`) · commit: pending
- T4 · S5-S6 · inline · GREEN UI: `static/app.js` (`renderNewAgain`, `launchAgain`, persist on success, validation after offer), `static/index.html` (`#new-again` + CSS, existing tokens only), `i18n/{es,en}.js` · commit: pending
- T5 · S1-S7 · inline · RED→GREEN `tests/browser/test_qr_again.py` (new; page route for `/?pair=`) + re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py` · commit: pending

## Log

- L1 (2026-12-31, operator via lead dossier `parity-132/p132-qragain.md`): «P132-59 + P132-37 — QR Pairing Deep Link (`?pair=`) + «Again» Local-First en `#new-sheet`» — Lane S (`static/` + CLI deep link in `pairing_cli.py`/`cli.py`; ZERO edits to `server.py`, `sw.js`, `tests/browser/conftest.py`, `ROADMAP.md`, or the main checkout). Standing authorizations: local edits, tests in PN-23 sandbox, local commits on `feat/p132-59-37-qr-again`. NO merge, NO push, NO restarting `herdr-brain.service`.
- L2 (2026-12-31, route decision): tracked as large (the brief mandates this document and work-unit commits). Route: direct inline for every task. Writer trigger NOT fired: two sub-features exist but each is ~100–150 authored lines and the full map (10 files, test harnesses, digests) already lives in this context — briefing a fresh worker would cost more than the writes; "units of about 100 changed lines or less always run inline". Independent verifier: pending — the lead dispatches it (fleet rule: no self-spawned `gentle-ai-verify`).
- L3 (2026-12-31, investigation facts): `herdr-brain qr` lives in `ops_cli.py` (NOT in the edit surface) and encodes only the plain PWA URL — `test_cutover.py::TestQrVerb` pins "the QR carries exactly the resolved URL and nothing else". The code is minted by `pairing_cli.cmd_pair` (`pair` verb), so the deep link is ADDITIVE output there: code stays line 0 (`test_pairing.py::test_cli_pair_prints_the_code_and_persists_only_its_hash`). `tests/test_pairing_cli.py` did not exist (created). `pairing.js` already has the `?r=` consume/strip pattern (P132-58) — mirrored for `?pair=`. `app.js` already has `launchRequestId` whose `sameLaunchForm` reuse would make «Again» replay the retry receipt — bypassed by design (S7).
- L4 (2026-12-31, assumptions): «Again» replays `harness`, `cwd`, `workspace_id` and a display `label` only; the initial `task` and `title` are per-session content and are not persisted or replayed. The `pair` param is stripped whenever present (a malformed value is junk to clear); pre-fill/focus happen only for a code-shaped value. The remote URL for the deep link resolves from `HERDR_BRAIN_REMOTE_URL` or the persisted `config.env` only — the pair verb never runs the tailscale binary (same rule as the front-door record, PN-16 S2).
