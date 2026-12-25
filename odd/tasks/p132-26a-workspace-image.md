# P132-26a — Backend `GET /workspace/image`

- **Branch:** `feat/p132-26a-workspace-image` (base `970587fa`)
- **Lane:** B (`server.py` exclusive; ZERO edits to `static/`)
- **Risk:** `security` (XSS / content-type sniffing / symlink escape / memory DoS), `contracts`

## Specs

Quoted verbatim from `odd/roadmaps/parity-132/briefs/P132-26a.md`:

- **S1:** PNG (y JPEG/GIF/WebP) real → HTTP `200` con `Content-Type: image/png` + los headers de seguridad (`X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`).
- **S2:** `x.png` renombrado de texto/HTML → HTTP `415` (`unsupported image format`).
- **S3:** archivo `> 16 MiB` (ej. 17 MiB) → HTTP `413` SIN abrirlo ni leer bytes (test con spy en `open`).
- **S4:** SVG (`.svg` o payload `<svg>`) NUNCA se sirve como bytes por `/workspace/image` → HTTP `415` (el texto sigue yendo por `/workspace/file`).
- **S5:** symlink que escapa del root, `..`, ruta absoluta, NUL o inexistente → HTTP `404` `unknown-path` sin eco de ruta/secreto; `GET /workspace/image` es device-gated (nunca exempt) y corre con `asyncio.to_thread`.

## Tasks

- [x] Write RED tests (`tests/test_workspace_image.py` + `tests/test_access.py`).
- [x] Observe RED failure before implementation.
- [x] Implement `MAX_IMAGE_BYTES` + `read_image()` in `workspace.py`.
- [x] Implement `GET /workspace/image` in `server.py` (manual query validation, `_workspace_target`, `asyncio.to_thread`, 5 security headers, fixed error strings).
- [x] Verify focused tests GREEN.
- [x] Verify full isolated Unit/API suite GREEN.
- [x] Record RED + GREEN evidence in Log and commit cleanly.

## Log

- **L1 (2026-12-19):** Operator approved `parity-132` roadmap and defaults.
- **L2 (2026-12-25):** Started P132-26a in sibling worktree `p132-26a-workspace-image` (base `970587fa`).
- **L3 (2026-12-25) RED:** Ran `pytest tests/test_workspace_image.py tests/test_access.py -k "image" -q` before implementation → `17` failed (missing `MAX_IMAGE_BYTES`, `read_image`, and `/workspace/image`; also caught a `Path.stat` recursion bug in `test_s3_concurrent_growth_caught_on_read` and fixed it by pre-resolving `target`).
- **L4 (2026-12-25) Implementation:** Added `MAX_IMAGE_BYTES = 16 * 1024 * 1024`, `_sniff_image_mime`, and `read_image(cwd, rel_path)` to `workspace.py` (containment via `resolve_pane_root`, `_containment_error`, `_realpath_outside_error` + `stat()` regular-file/size check before `open()`, `read(MAX_IMAGE_BYTES + 1)` concurrent-growth re-check, magic-byte-only sniffing for PNG/JPEG/GIF/WebP/BMP/ICO, SVG refused 415). Added `Response` import, `_IMAGE_SECURITY_HEADERS`, and `GET /workspace/image` in `server.py` (manual query validation with fixed 422/404/413/415 strings and zero input/path/secret echo, `_workspace_target` fail-closed to 404 `unknown-path`, `await asyncio.to_thread(workspace.read_image, base["cwd"], path)`). ZERO edits to `static/`.
- **L5 (2026-12-25) GREEN (focused):** First run after implementation had 1 test helper typo (`PairingStore.pair` → `mint`/`claim`); fixed test helper and re-ran `pytest tests/test_workspace_image.py tests/test_workspace.py tests/test_workspace_exist.py tests/test_workspace_exist_route.py tests/test_workspace_routes.py tests/test_workspace_symlink_routes.py tests/test_access.py -q` → `167 passed in 3.62s`.
- **L6 (2026-12-25) GREEN (full Unit/API):** `pytest tests/ --ignore=tests/browser --ignore=tests/e2e -q` (PN-23 isolated `/tmp/pXXXXXX` sandbox) → `7534 passed, 2 skipped, 1 warning in 276.53s (0:04:36)`.
- **L7 (2026-12-25):** Verifier status: `verifier pending` (independent read-only security verification to be run by lead).
