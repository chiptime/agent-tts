# P132-11 — `CrewUI`: censo con anillos de salud en Ajustes

- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-11-crew-ui`
- **Branch:** `feat/p132-11-crew-ui` (base `main` @ `87c55adc`)
- **Lane:** S (`server.py` excluded — occupied by `P132-35b`)
- **Status:** implemented (verifier pending)

## Specs

Verbatim from `odd/roadmaps/parity-132/briefs/P132-11.md`:

- **S1:** anillo SVG con palabra de estado (`stroke-dasharray` asserted) por cada peer del mock de `GET /crew/status`.
- **S2:** peer `unreachable` muestra «sin respuesta desde Ns» usando `sweep_age_s` server-side (sin reloj local).
- **S3:** peer caído (`unreachable`) no desaparece (fila explícita preservada).
- **S4:** sin crew (`role:"solo"`) y roster corrupto (`role:"unknown"`) → sección honesta (nunca spinner eterno ni estado roto).
- **S5:** fetch `GET /crew/status` solo al abrir Ajustes/sección (cero tráfico en boot, `blocked_requests` limpio).

## Tasks

- [x] Read brief, `_COMMON.md`, `crew/census.py`, `settings.js`, `index.html`, `sw.js`, `i18n/{es,en}.js`, `pwa_static.py`, `test_karaoke_harness.py`, `test_settings_ia.py`.
- [x] Write RED tests: `tests/js/crew.test.js` and `tests/browser/test_crew_ui.py`.
- [x] Implement `static/crew.js`, wire `#crew-box` in `static/index.html`, add `crew.*` keys in `static/i18n/{es,en}.js`, update `static/sw.js`.
- [x] Register `crew.js` in `tests/browser/pwa_static.py` and re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`.
- [x] Run GREEN verification (`node --test tests/js/` -> 1375/1375 pass; isolated Playwright `test_crew_ui.py test_settings_ia.py test_karaoke_harness.py test_pwa_shell.py` -> 39/39 pass).
- [x] Commit cleanly on `feat/p132-11-crew-ui` (zero AI attribution) and report exact `_VERSIONED_REFS` seam for Lane B.

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and defaults `Q1–Q28`.
- **L2 (2026-12-21):** Verified `tests/browser/test_settings_ia.py` strictly pins `SEAM_PATHS = {"/push/key", "/quotas", "/load", "/themes"}` on `#settings-sheet` open. Therefore `#crew-box` starts collapsed (`aria-expanded="false"`) and fetches `GET /crew/status` only when the operator opens the Crew section (or clicks refresh) — preserving `test_settings_ia.py`, zero boot fetches, and clean `blocked_requests`.
- **L3 (2026-12-21):** Initially left `server.py` untouched (Lane B occupied by `P132-35b`).
- **L4 (2026-12-21):** Verified `node --test tests/js/` (1375 passed, 0 failed) and isolated Playwright (`test_crew_ui.py test_settings_ia.py test_karaoke_harness.py test_pwa_shell.py`: 39 passed in 23.02s).
- **L5 (2026-12-21):** Lane B released. RED confirmed on `tests/test_server.py -k test_index_stamps_every_local_ref_from_source` (`AssertionError: bare (unstamped) shell refs served to a cache-first service worker: ['src="/crew.js"']`). Added `('src="/crew.js"', 'src="/crew.js?v={v}"'),` to `_VERSIONED_REFS` in `server.py`. Re-verified GREEN: `test_index_stamps_every_local_ref_from_source` (1 passed, 115 deselected in 1.05s), `node --test tests/js/` (1375 passed, 0 failed), focused Playwright (39 passed in 23.37s). Independent verifier pending.
