# PN-34 — pane deep link joins the device exemption

Branch `fix/pn-34-pane-deep-link-exempt` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-34-pane-deep-link-exempt` · Spec `odd/roadmaps/parity-next/briefs/PN-34.md`

## Specs

- **S1 — Exactly one route joins the exemption.** `GET /pane/<one segment>` is device-exempt through a shape rule in `_DEVICE_EXEMPT_RULES`: one path segment under `/pane/`, with the characters a pane id can legally contain (derive the allowed set and the length bound from the route's own validation: `MAX_SESSION_ID_CHARS` and what `pane_deep_link` refuses), and nothing else. It keeps answering the 302 to `/?pane_id=<id>`.
- **S2 — Everything nearby stays gated.** `GET /pane/<id>/mirror` and every other read under `/pane/` keep demanding the device credential; `POST`, `PUT`, `PATCH` and `DELETE` on `/pane/<id>` are not exempt; a second segment, an empty id, an encoded slash (`%2F`), a query string with a path-like value, and a trailing slash do not widen the exemption. Pin each in the device-exemption matrix of `tests/test_access_gate.py` and with real requests through the app's test client.
- **S3 — The redirect itself stays harmless.** With a device credential absent, the route answers 302 and nothing about the pane: not whether it exists, not its title. Pin it for an existing pane id and for a non-existent one (same status, same `Location` shape).
- **S4 — The proof moves with the change.** The new cases are RED on the base (the deep link answers 403 there), then GREEN; every existing access test keeps passing unchanged; the README's access-control section states the exemption and why it is safe.
- **S5 — Nothing else moves.** No other route changes classification; the Origin rule, the write gate, the ntfy approval exemption and the bootstrap are untouched.

## Tasks

- T1 (S1,S2,S3,S4) route+inline — RED tests: matrix rows in `tests/test_access_gate.py`, app-level `tests/test_pane_deep_link_gate.py`; observe RED on base. Status: done — RED 8 failed / 202 passed (the deep link answers `assert 403 == 302` on the base)
- T2 (S1,S2,S5) route+inline — the shape rule in `_DEVICE_EXEMPT_RULES` + its comment; observe GREEN. Status: done — GREEN 210 passed
- T3 (S4) route+inline — README access-control section states the exemption and why it is safe. Status: done
- T4 (S2,S4,S5) route+inline — focused suite + full unit/API suite with PN-23 isolation. Status: done — full suite 5907 passed / 2 skipped / 0 failed in 327.54s
- T5 (S4) route+inline — independent verifier verdicts per S#; work-unit commit; fleet report. Status: done

## Verification evidence

- RED on the base (first observation, tests written before the rule): `uv run --offline --no-sync --extra dev python -m pytest tests/test_access.py tests/test_access_gate.py tests/test_read_token_gate.py tests/test_pane_deep_link_gate.py -q -p no:cacheprovider` → **8 failed, 202 passed**; every failing case failed with `assert 403 == 302` — the deep link answers 403 on the base, exactly as the brief predicts.
- GREEN after the rule: same command → **210 passed**.
- Independent verifier (gentle-ai-verify, fresh read-only agent): S1 pass, S5 pass, S2/S3/S4 partial with three test-coverage gaps (no matrix-level encoded-slash/query pin, no real-existence S3 fixture, RED not independently observed). No implementation defect found. Verdicts recorded below.
- Corrections (one batch, per the verifier's findings): (a) the matrix comment now makes the `%2F`→decoded-two-segment mapping explicit and documents that a query string never reaches the classification (the middleware passes the ASGI scope path alone); the first draft of a matrix query test fed a `"?..."` string to `is_device_exempt` and FAILED — correct outcome, that string is impossible gate input (`/pane/receipts?pane_id=…` would match the legal pane-id charset), so it was replaced by the honest pins: the documented path-only contract plus `test_the_deep_link_is_never_a_query_token_route` (the deep link is not a query-token transport). (b) S3 now rides a REAL pane: `ToolsWithRealPane` makes the app's own gated mirror read confirm `w11:p3D` exists (200) and `ghost:000` does not (404) before comparing the two credential-less deep links. (c) `test_deep_link_independent_boundaries` pins the unicode/space/`?`/`#` encoding boundary, CR/LF, `%2F`, the receipts-with-query refusal and the path-only Location.
- RED re-observation on the base with the final tests (stash of access.py+README, tests present): **11 failed, 207 passed** — exactly the exemption/302-expecting cases (3 matrix rows + 6 app tests + 2 boundary rows); every gated/preservation case passed. Stash popped; GREEN re-run → **218 passed**.
- Full unit/API suite (PN-23 isolation, `--basetemp` kept short for the AF_UNIX socket tests): `uv run --offline --no-sync --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py --basetemp=<iso>/pt -q -p no:cacheprovider` → **5907 passed, 2 skipped, 0 failed in 327.54s**.

## Verifier verdicts (independent, gentle-ai-verify, 2026-12-14 00:02)

- S1 **pass** — one GET rule matches the handler's 128-char bound and CR/LF refusal; the 302 shape is the handler's own.
- S2 **pass after correction** — the verifier's two gaps (explicit matrix-level encoded-slash/query boundary, boundary probes) closed in one batch; no implementation defect existed. The corrected matrix documents the decoded-arrival contract; the app tests send the real requests.
- S3 **pass after correction** — the verifier's gap (existence never established) closed with `ToolsWithRealPane`: the same app proves 200-mirror vs 404-mirror with the bearer before pinning identical credential-less deep links.
- S4 **pass** — RED observed twice by the worker (8/202 pre-implementation, then 11/207 on the stashed base with the final tests; coherent with the diff), GREEN observed twice (210, then 218); existing access tests unchanged (diff is additions only); README states the exemption and why it is safe.
- S5 **pass** — the diff touches only the comment block + one rule entry in access.py; server.py, static/ and every other gate mechanism untouched; all five changed paths sit inside the allowed surfaces.

## Design notes

- Route facts: `pane_deep_link` (`server.py:5939`) is `GET /pane/{pane_id}` with `PathParam(max_length=MAX_SESSION_ID_CHARS)` (128, `server.py:169`), refuses only `[\r\n]` (404), and redirects `302` to `/?pane_id=<quote(id, safe='')>`; registered after the explicit `/pane/*` routes. The middleware gates on the ASGI-decoded `scope["path"]` (`server.py:304`) — the query string never joins the path, and a percent-encoded slash arrives decoded as a real second segment.
- Allowed set per the route's own validation: one segment (no `/`), 1..128 chars, no CR/LF → `[^/\r\n]{1,128}`, GET only, `\Z`-anchored like the i18n rule (a trailing newline must not slip through `$`).
- Carve-out required by S2: three REAL single-segment reads under `/pane/` must stay gated — `GET /pane/receipts` (`server.py:4122`), `GET /pane/models` (`server.py:4578`), `GET /pane/permission` (`server.py:4600`). A bare `[^/\r\n]{1,128}` shape would exempt them, so the one rule carries a negative lookahead for exactly those fixed names — mirroring the router's own precedence ("registered AFTER the explicit /pane/* routes so nothing is captured"): a pane id matching a fixed route name never reaches the deep-link handler, so it never joins the exemption.
- Plugin link shape (`tts-plugin/bin/herdr-tts:2621`): `${WEB_URL%/}/pane/${pane_id}` with the RAW pane id (no encoding), e.g. `w11:p3D` or `3`.

## Log

- L1 (2026-12-13): Operator approved the parity-next roadmap (kickoff text, fleet parity-next → pn-deeplink). Original request verbatim: «Implement PN-34, a small access-control fix in the Herdr Brain: the tts-plugin's notification link GET /pane/<pane_id> is only a redirect to the PWA shell, but the device gate rejects it with 403 because a browser opening a notification never carries the device credential.»
