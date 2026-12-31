# P132-62b + P132-66b — UI Suscripciones Push en Ajustes + Tarjeta Hook-Permission

Branch `feat/p132-62b-66b-push-hook-ui` (base `c7505d46`) · Lane S (`static/` only, ZERO `server.py`/`sw.js`/`conftest.py`) · Delivery: work-unit commits on the branch; merge/push are the lead's · Test runner: `node --test tests/js/` + `./.venv/bin/python -m pytest tests/browser/<files>` under a PN-23 `SANDBOX` (`/tmp/pXXXXXX`, `trap 'rm -rf "${SANDBOX:?}"' EXIT`, `PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright`).

## Specs

Source: `odd/roadmaps/parity-132/briefs/P132-62b-66b.md` (accepted defaults, operator approval 2026-12-19 per `_COMMON.md`). Quoted verbatim.

- **S1 (`62b`):** la línea/lista de suscripciones push en Ajustes se carga solo al abrir Ajustes (`blocked_requests` vacío en boot), muestra `endpoint_host`, `device` y último status con `textContent`, y se actualiza al (des)suscribir.
- **S2 (`66b`):** la tarjeta de hook-permission muestra el `tool_input` en `<pre>` (`textContent`, capado a 8 líneas) + aviso «+N líneas» cuando `tool_input_extra_lines > 0`.
- **S3 (`66b`):** ningún secreto ni markup HTML en `tool_input` u `options` crea nodos HTML (texto plano seguro).
- **S4 (`66b`):** cuando el note trae `options`, se pintan botones `>= 44px` por opción (no solo binario); sin `options`, Allow/Deny binario intacto.
- **S5 (`66b`):** tap-guard de 400 ms ignora el primer tap justo tras aparecer/cambiar de tarjeta (0 POST) y lo comunica en pantalla.
- **S6 (`66b`):** un fallo del POST `/hook/permissions/{id}/answer` deja nota de error visible en la tarjeta sin falso OK ni desaparición de la tarjeta.

Backend contract (integrated `P132-62a+66a`, read-only for this task):
- `GET /push/subscriptions` → `{"subscriptions": [{id, endpoint_host, device, created_at, last_status: "ok"|"failing"|"unconfirmed", last_at, failures}]}`; 403 unpaired, 500 corrupt store.
- `GET /hook/permissions` → `{"pending": [{…, tool_input, tool_input_extra_lines, options: [{id, label, description, decision: "allow"|"deny"|null}]}]}`.
- `POST /hook/permissions/{id}/answer` body `{decision: "allow"|"deny"}` (binary, unchanged); 404/409 = hold gone, 403 = locked.

Assumptions (marked, in-scope technical decisions taken by the worker):
- A1 — An option whose `decision` is `null` is rendered as a **disabled** `>= 44px` button with a visible hint; the client never invents a decision (no fail-open on a security card). The binary Permitir/Denegar row stays unless the decided options cover BOTH `allow` and `deny` (Collie parity: option buttons replace the pair only when the operator keeps both paths).
- A2 — The `<pre>` is ALSO capped client-side to 8 lines (defence in depth); the «+N» count = server `tool_input_extra_lines` + any lines the client itself had to cut.
- A3 — The 404/409 "hold gone" path keeps today's behaviour (refresh, no error toast, no success toast): the card falls away because the brain no longer holds it — never reported as success.
- A4 — `GET /push/subscriptions` refreshes after subscribe AND unsubscribe attempts (server truth), and only when the push key is enabled (same gate as snooze / cache watch).

## Tasks

| ID | Spec | Route | Status | Commit / evidence |
|----|------|-------|--------|-------------------|
| T1 | S1 | inline (small; push.js is an injected-seams module — one understood change across push.js/index.html/i18n) | pending | — |
| T2 | S2, S3, S4, S5, S6 | inline (app.js `renderHolds` is one understood change; no parallel units, no context pressure) | pending | — |
| T3 | S1..S6 | digest re-pin (`test_karaoke_harness.py`) + full verification | pending | — |

Route declaration: no Writer trigger fires (no parallel independent units; one shared file set `index.html` + both i18n files across both deliverables; context well under the backstop). No Verification-trigger verifier spawned here: the fleet has a dedicated verifier worker (`p132-phookui` reports `done`).

## Log

- L1 (2026-12-31, lead dossier, verbatim excerpt): "Read and execute your task dossier at …/parity-132/dossiers/p132-phookui.md" — Task: P132-62b + P132-66b, Lane S, allowed edit surface per `briefs/P132-62b-66b.md`. Operator approved `parity-132` and all 28 defaults on 2026-12-19 (`_COMMON.md`).
- L2 (2026-12-31, finding): existing `tests/browser/test_hook_permission_card.py` (OUTSIDE the allowed surface) clicks `#hp-allow`/`#hp-deny` right after `harness.load()`; the mandated S5 400 ms guard makes those clicks 0-POST by design, so its two toast-asserting tests are expected to go RED. Reported to the lead with the `done` report as a scope conflict (surface widening request), not silently edited.
- L3 (2026-12-31, decision A1): `normalize_options` (P132-66a) leaves `decision` `null` for options the hook did not annotate ("the binary answer stays the client's call"). Inventing `allow` would fail OPEN on a security card; inventing `deny` would lie about the operator's tap. Decision: show them disabled + hint; keep the binary pair unless the decided options cover both decisions.
