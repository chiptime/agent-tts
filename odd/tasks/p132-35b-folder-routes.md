# P132-35b — Folder favourites, complete & browse routes

- **Branch:** `feat/p132-35b-folder-routes` (base `main` @ `87c55adc`)
- **Worktree:** `/home/bruno/Code/personal/agent-tts-worktrees/p132-35b-folder-routes`
- **Lane:** B (`server.py`, `access.py`, `audit.py`)
- **Risk:** security (union-of-roots containment, zero symlink oracle, zero `stat` on favourite reads), persisted data (JSON 0600), auth, audit

## Specs (quoted verbatim from `briefs/P132-35b.md`)

- **S1:** `POST /session/folders/star` solo permite star de un path ya ofrecido (`roots` ∪ `recents`); 13ª favorita = `409` `favourites_full`; star de desconocida = `422` `folders.unknown`; write-gate (`access.py`) + audit (`session.folders.star`) verificados.
- **S2:** `GET /session/folders/complete` y `GET /session/folders/browse` JAMÁS listan fuera de la unión de roots: path inexistente, fuera de roots, `..`, control chars, roots vacíos y symlink que escapa devuelven TODOS el mismo `404` `unknown-path` (sin oráculo).
- **S3:** `GET /session/roots` (aditivo `favourites`) y `GET /session/folders` son strings-only: cero llamadas `stat`/`exists` sobre las rutas guardadas en favoritas; rutas existentes de `/session/roots` sin regresión.
- **S4:** escritura atómica `0600` vía `FolderFavouritesStore`; archivo corrupto lee vacío sin reescribir en disco; device-gate en todas las rutas de lectura y write-gate en `POST /session/folders/star`.
- **S5:** caps 30 (`complete`) / 200 (`browse`) + `truncated` preservados por HTTP; RED → GREEN observado y suite Unit/API aislada en verde.

## Tasks

- [x] Read `P132-35b.md`, `_COMMON.md`, `folder_store.py`, `access.py`, `audit.py`, and relevant sections of `server.py`.
- [x] Write failing tests in `tests/test_access.py` and `tests/test_folder_routes.py` (RED: 17 failed, 21 passed).
- [x] Wire `POST /session/folders/star` into `access.py` `_WRITE_RULES`.
- [x] Wire `FolderFavouritesStore`, `GET /session/roots` (additive `favourites`), `GET /session/folders`, `POST /session/folders/star`, `GET /session/folders/complete`, `GET /session/folders/browse` into `server.py`.
- [x] Verify focused tests GREEN (`96 passed in 2.02s`).
- [x] Verify full isolated Unit/API suite GREEN (`7293 passed, 2 skipped, 1 warning in 237.00s`).
- [x] Commit cleanly on `feat/p132-35b-folder-routes` (no AI attribution).

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` and all defaults (`Q1–Q28`).
- **L2 (2026-12-21):** Verified `audit.py` `METADATA_KEYS` already contains `outcome` and `chars`; `starred` is a bool (never redacted in `"none"` mode). No change to `audit.py` needed.
- **L3 (2026-12-21):** RED observed on `tests/test_folder_routes.py tests/test_access.py` (`17 failed, 21 passed in 1.95s`).
- **L4 (2026-12-21):** GREEN implemented in `access.py` and `server.py`. Fixed two test-expectation details in `tests/test_folder_routes.py` (`complete_folders` splits at last `/`, so missing-dir/escape cases need trailing `/` or child segment; `TestClient(app, base_url="http://127.0.0.1")` for `pair_device` under `allow_any_host=False`).
- **L5 (2026-12-21):** Focused suite: `96 passed in 2.02s` (`tests/test_folder_routes.py tests/test_folder_store.py tests/test_access.py`).
- **L6 (2026-12-21):** Full isolated Unit/API suite: `7293 passed, 2 skipped, 1 warning in 237.00s (0:03:56)`.
- **L7 (2026-12-21):** Independent security verifier: `verifier pending`.
