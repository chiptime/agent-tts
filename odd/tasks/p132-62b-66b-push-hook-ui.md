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
| T1 | S1 | inline (small; push.js is an injected-seams module — one understood change across push.js/index.html/i18n) | done | `1f25bd89` — RED `push-subscriptions-ui.test.js` 0/10 → GREEN 10/10; Playwright S1 5/5 (`-k s1_`); digests 12/12 at that commit in isolation |
| T2 | S2, S3, S4, S5, S6 | inline (app.js `renderHolds` is one understood change; no parallel units, no context pressure) | done | commit B — RED `test_push_hook_ui.py -k "not s1_"` 12 fail/1 pass → GREEN 18/18 (3× stable on the timing tests); `hook-hold-card.test.js` 9/9 |
| T3 | S1..S6 | digest re-pin (`test_karaoke_harness.py`) + full verification | done | final: JS **1531/1531**; Playwright 6 files isolated **56/56** (`test_push_hook_ui.py` 18, `test_push_snooze_ui.py` 6, `test_push_card.py` 11, `test_hook_permission_card.py` 6, `test_push_gate_deeplink.py` 3, `test_karaoke_harness.py` 12); `test_hook_permission_card.py` stable ×3 |

Route declaration: no Writer trigger fires (no parallel independent units; one shared file set `index.html` + both i18n files across both deliverables; context well under the backstop). No Verification-trigger verifier spawned here: the fleet has a dedicated verifier worker (`p132-phookui` reports `done`).

Risk line (T1): item 3 — a new read on the shared `refresh()` seam; existing fixtures that open Ajustes must declare `GET /push/subscriptions` (L5).
Risk line (T2): item 2 — the hook-permission approval card (security): every dynamic string is `textContent`; the guarded tap never reaches `fetch`; a decision-less option is disabled, never answered; a failed POST never clears the card. Proven in `test_push_hook_ui.py` (S3 XSS 0 nodes, S5 0 POST, S6 error note).

## Log

- L1 (2026-12-31, lead dossier, verbatim excerpt): "Read and execute your task dossier at …/parity-132/dossiers/p132-phookui.md" — Task: P132-62b + P132-66b, Lane S, allowed edit surface per `briefs/P132-62b-66b.md`. Operator approved `parity-132` and all 28 defaults on 2026-12-19 (`_COMMON.md`).
- L2 (2026-12-31, finding): existing `tests/browser/test_hook_permission_card.py` (OUTSIDE the allowed surface) clicks `#hp-allow`/`#hp-deny` right after `harness.load()`; the mandated S5 400 ms guard makes those clicks 0-POST by design, so its two toast-asserting tests are expected to go RED. Reported to the lead with the `done` report as a scope conflict (surface widening request), not silently edited.
- L3 (2026-12-31, decision A1): `normalize_options` (P132-66a) leaves `decision` `null` for options the hook did not annotate ("the binary answer stays the client's call"). Inventing `allow` would fail OPEN on a security card; inventing `deny` would lie about the operator's tap. Decision: show them disabled + hint; keep the binary pair unless the decided options cover both decisions.
- L4 (2026-12-31, finding — OUT OF SURFACE): `tests/js/push-cache-watch.test.js:95` pins the refresh wire shape as exactly `["/push/key", "/push/snooze", "/push/cache-watch"]`; S1 mandates a 4th read on that seam, so the pin is stale by requirement (JS 1530/1531 — this is the 1 fail). One-line fix: append `"/push/subscriptions"`.
- L5 (2026-12-31, finding — OUT OF SURFACE): the fail-closed browser harness blocks `GET /push/subscriptions` in every EXISTING test that opens Ajustes without declaring it: `test_push_snooze_ui.py` 6/6 fail and `test_push_card.py` 16 teardown errors ("Undeclared traffic was blocked"). `conftest.py` is zero-edit for this task. Fix options for the lead: (a) one line in `conftest.py` registering the default route next to `/push/key` (fixes all at once), or (b) one `harness.respond("/push/subscriptions", {"subscriptions": []})` line in each of those two files' setup helpers.
- L6 (2026-12-31, evidence for L2): `test_hook_permission_card.py` → 2 failed / 4 passed at HEAD+66b: `test_allow_posts_the_decision_and_clears` and `test_deny_posts_the_decision` click `#hp-allow`/`#hp-deny` inside the 400 ms guard, so 0 POST and no toast (S5 working as specified). `test_gone_hold_refreshes_without_an_error` passes only because the 5 s beat clears the card. Fix: `page.wait_for_timeout(450)` (or `page.clock.fast_forward(400)`) before the click in those tests.
- L7 (2026-12-31, decision A4 refined): `enable()` with a denied permission never reaches the server, so it does NOT re-read the list (`mutationAttempted` gate) — pinned in `push-subscriptions-ui.test.js`; the existing `push.test.js` queue mock serves the new GET off-queue so its queued replies stay aligned.
- L8 (2026-12-31): two work-unit commits, each green in isolation on everything inside the allowed surface — A `1f25bd89` (62b, 550 authored lines; digests 12/12, JS 1521/1522), B (66b + browser proof, ~600 lines). Shared `index.html`/i18n bytes and the digest pins make one commit per feature the smallest coherent green unit; the 400-line figure is a heuristic and was not forced.
- L9 (2026-12-31, lead authorization, verbatim): "Te autorizo ampliar la superficie de tests con exactamente esos 4 ficheros — manteniendo tests/browser/conftest.py 100% INTOCADO (fail-closed para no enmascarar tráfico de arranque): (1) tests/js/push-cache-watch.test.js (+'/push/subscriptions'); (2) tests/browser/test_push_snooze_ui.py (harness.respond en su helper de setup); (3) tests/browser/test_push_card.py (harness.respond en su helper de setup); (4) tests/browser/test_hook_permission_card.py (espera >400ms tras montar la tarjeta antes del click)." Decision A1 (fail-closed on decision-less options) approved by the lead.
- L10 (2026-12-31, L2/L4/L5/L6 closed): the four minimal fixture updates applied exactly as authorized — `push-cache-watch.test.js` wire pin gains `"/push/subscriptions"`; `_snooze_harness` and `_push_page` declare `GET /push/subscriptions` with `{"subscriptions": []}`; `test_hook_permission_card.py` gains `_past_guard(page)` (visible + 450 ms) before the click in all three answering tests (the 409 test now exercises the 409 path instead of passing via the 5 s beat). `conftest.py` untouched (zero boot traffic stays fail-closed). Evidence: `node --test tests/js/` **1531/1531**; Playwright isolated over the 6 files **56/56** in 45.81 s; `test_hook_permission_card.py` 6/6 ×3.
