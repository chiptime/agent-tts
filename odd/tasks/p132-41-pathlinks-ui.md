# P132-41 — Autolinks activos en conversación/glance/historial + terminal

- **Lane:** S (`static/` exclusive — zero edits to `server.py` or `tests/browser/conftest.py`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-41-pathlinks-ui`
- **Branch:** `feat/p132-41-pathlinks-ui` (base `main` @ `34bb4d77`)
- **Source:** `odd/roadmaps/parity-132/briefs/P132-41.md`, `odd/roadmaps/parity-audit-132/research/A132-03-reading-term.md` (§D U3, §C invariants)

## Specs (S1..S6 verbatim)
- **S1:** (Playwright) ruta verificada en `.ht-text` es `button.path-link` con `textContent` íntegro (construida sin `innerHTML`).
- **S2:** tap en `button.path-link` → abre visor de fichero con línea resaltada (`is-target`) y tab Ficheros activo.
- **S3:** ruta inexistente queda como texto plano (no es botón).
- **S4:** `blocked_requests` vacío tras carga y tras paint (cero peticiones en boot ni cuando no hay candidatos; tests legacy `test_history_view.py`, `test_mirror_view.py`, `test_karaoke_harness.py` 100% verdes sin tocar `conftest.py`).
- **S5:** `EXPECTED_DIGESTS` actualizado y verificado + `/pathlinks.js` en `sw.js` `SHELL_ASSETS` y `/workspace/` en `API_DENYLIST`.
- **S6:** `readableReplay` de un turno con links devuelve EXACTAMENTE el mismo `rawText` que sin links (karaoke intacto).

## Tasks
- [x] Create ODD task file quoting `S1..S6` verbatim
- [x] Write failing JS & Playwright tests (RED) and record output
- [x] Extend `static/pathlinks.js` with pure `buildSegments` and `createVerifier` (batch <= 64, per-pane cache, epoch/stale-response guard) + ignore HTML closing tags (`</b`, `</div`, `</script`)
- [x] Wire `static/cockpit.js` to verify & paint path links in `.ht-text`, `.gt-text`, `#screen-backlog-text`, and `#mirror-screen` using `createElement`/`createTextNode`/`textContent` only (zero `innerHTML`/`insertAdjacentHTML`)
- [x] Load `/pathlinks.js` in `static/index.html` before `/cockpit.js`, add `.path-link` CSS
- [x] Add `"/pathlinks.js"` to `SHELL_ASSETS` and `"/workspace/"` to `API_DENYLIST` in `static/sw.js`
- [x] Add `pathlinks.open` key to `static/i18n/es.js` and `static/i18n/en.js`
- [x] Re-pin `EXPECTED_DIGESTS` in `tests/browser/test_karaoke_harness.py`
- [x] Verify GREEN: `node --test tests/js/` and isolated Playwright suite
- [x] Commit cleanly on `feat/p132-41-pathlinks-ui`

## Verification Evidence
- **RED (`tests/js/pathlinks-ui.test.js`):** 8/8 failed (`TypeError: PathLinks.buildSegments is not a function`, `PathLinks.createVerifier is not a function`, `/pathlinks.js` missing from `sw.js` `SHELL_ASSETS`).
- **RED (mid-run regression caught by `test_history_view.py`):** `test_find_reveals_loaded_turns_and_counts_literal_matches` flagged `blocked_requests` for `POST /workspace/exist?pane_id=w1%3Ap1` because `PathLinks.findPaths('<b>Needle</b>')` matched closing tag `</b` as `/b`. Fixed in `static/pathlinks.js` with unit regression test in `tests/js/pathlinks-ui.test.js`.
- **GREEN (`node --test tests/js/`):** `1423 passed, 0 failed` (duration 3.12 s).
- **GREEN (Playwright isolated under short PN-23 `/tmp/pXXXXXX` `SANDBOX`):**
  `tests/browser/test_pathlinks_ui.py tests/browser/test_history_view.py tests/browser/test_mirror_view.py tests/browser/test_karaoke_harness.py tests/browser/test_terminal_find.py` → **`47 passed in 51.93s`**.
- **Independent verifier:** verifier pending.

## Log
- **L1 (2026-12-19):** Operator approved `parity-132` defaults (`Q1–Q28`).
- **L2 (2026-12-25):** Started P132-41 in worktree `p132-41-pathlinks-ui` at `34bb4d77`. Confirmed `/pathlinks.js` already in `server.py` `_VERSIONED_REFS` (line 611) and `POST /workspace/exist` accepts `?pane_id=` query param + `{paths: string[]}` JSON body (cap 64) returning `{..., exists: string[]}`.
- **L3 (2026-12-25):** Note: `/tmp` was temporarily 100% full (16G tmpfs) at initial RED Playwright run (cleared to 1% before GREEN run). Added closing-tag guard (`</...`) in `pathlinks.js` after `test_history_view.py` caught `</b>` triggering `/workspace/exist`. Re-pinned `/`, `/pathlinks.js`, `/cockpit.js`, `/i18n/en.js`, `/i18n/es.js` in `EXPECTED_DIGESTS`.
