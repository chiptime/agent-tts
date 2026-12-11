# AU-02 — Security audit: fichas 01 (auth/devices), 02 (audit log), 03 (destructive guard)

Worker `au-sec` · 2026-12-11 · base `684d16a` (main) · READ-ONLY audit (C1). Contract C4: session model kept.

Verification runs observed during this audit (all from `hosts/herdr/brain`, per _COMMON):

- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_destructive_parity.py -q -p no:cacheprovider`: **85 passed in 0.12s** (PC-09 equivalence corpus live).
- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_access.py -q -p no:cacheprovider`: **9 passed in 0.02s** (call-route write matrix).
- `node --test tests/js/destructive.test.js`: **14 pass, 0 fail** (47 ms).

## A. Status

| # | Item (ficha + short label) | State | Evidence |
|---|---|---|---|
| 1 | F01: pairing lifecycle (one-use code, TTL 10 min, 5 attempts, rate limit, Host/Origin gate) | DONE | `pairing.py:57-76,334-353,745-840,1024-1074`; `access.py:133-192`; `pairing.py:506-507` bearer parse; `tests/test_pairing.py` (83 tests) |
| 2 | F01: corrupt registry fails closed (enforced, nobody authorized) | DONE | `pairing.py:276-291` (`enforced_from_registry`), `:634-640` (`enforced()`); `tests/test_access_gate.py` |
| 3 | F01: corrupt-registry recovery O2 (backup before claim + `devices restore`) | DONE | `pairing.py:294-311,828-859,861-900`; `pairing_cli.py:321-376` (bare-name only, refuses path escape) |
| 4 | F01: re-pair an expired device's label (PC-03) | DONE | `pairing.py:370-398` (`device_expired` + `add_device` ignores expired labels); commit `9305903` (+454 test lines) |
| 5 | F01: push revoke + local purge (POST-11, ficha 14 box) | DONE | `pairing.py:409-507` (tombstones, TTL 30 d, cap 64); `pairing.js:146-223` (write-ahead mark, browser-local purge); commit `6ef9df0` |
| 6 | F01: call routes classified as writes (unmarked box; PC-04/PC-04b) | DONE | `access.py:299-305` (`/call/start`, `/call/end`, `/calls/{id}/resume` in `_WRITE_RULES`); `tests/test_access.py:70-97` — 9 passed today |
| 7 | F01: code hygiene (alphabet, labels, invalid expiries, 429 not audited by design) | DONE | `pairing.py:65` (alphabet), `:152-161` (`normalize_code`), `:314-323` (`normalize_label`), `:764` (expiry validation), `:72-76` (429-refusal comment) |
| 8 | F01: real-device pairing + revocation validation | EXTERNAL | No repo evidence of a phone run; note: "pairing por QR" is a misnomer — pairing is code-entry; the PWA-URL QR verb prints no QR (`ops_cli.py:257-274`, matches the lead's live measurement) |
| 9 | F01 AC1 (empty registry = behavior unchanged) | DONE | `pairing.py:612-618` (absent file → not enforced); PWA renders "escritura y lectura siguen abiertas" (`pairing.js:283`) |
| 10 | F01 AC8 (`/approval/{id}/action` token-only; device bearer NOT an alternative) | DONE | `server.py:5463-5465` (only `HERDR_BRAIN_APPROVAL_TOKEN`, `hmac.compare_digest`); `access.py:349` ntfy exemption |
| 11 | F01 AC3 ("revoked keeps read, loses write") | OBSOLETE | Superseded by the stricter S11+POST-11 shipped design: revoked loses reads too, 403 carries purge directive (`access.py:461-467`, `server.py:310-320`) |
| 12 | F02: JSONL trail, redaction modes, 0600/0700, 5 MB single-generation rotation | DONE | `audit.py:36,64-85,179,227-269`; `tests/test_audit.py:32-251` (byte-stable, rotation, failed-rotation keeps line) |
| 13 | F02: crew write audits | DONE | `server.py:1688` (`crew.call` with device); `audit.py:56-58` (failed-attempt line schema) |
| 14 | F02: voice/LLM dialog audits + CLI revocation audit | PARTIAL | Voice ✓ (`audit.py:55`, `tools.py:2539-2554` audit per attempt); HTTP revoke ✓ (`server.py:4734-4738`); **CLI `devices revoke` writes NO audit line** — `pairing_cli.py:215-235` has no `_audit()` call, unlike set-expiry/clear-expiry/restore (`:288,313,365`); the F02 check box ("revocación por CLI/API audita") only holds for the API half |
| 15 | F02: hook attribution + failed-crew-attempt lines | DONE | `audit.py:56-58,77-79` (`peer`, `op`, `by` in METADATA_KEYS); `server.py:1799,1823` (`hook.hold`, `hook.permission.answer`) |
| 16 | F02: secrets never in evidence (C1 masking) + sent_log (POST-13A/14) | DONE (caveat) | `sent_log.py:70,289` masks before truncate; `secrets_mask` applied at 14 modules incl. LLM/SSE seams. Caveat: **audit.log preview mode does NOT mask** — see B1 |
| 17 | F02 AC3 (audit failure never changes the audited action's response) | DONE | `audit.py:210-225` (record never raises); `tests/test_audit_routes.py:171` (unwritable path keeps status/body) |
| 18 | F02 AC8 (byte-stable lines, injected clock) | DONE | `audit.py:150-173` pure formatter; `tests/test_audit.py:32` |
| 19 | F03: detection + second-tap confirmation, incl. voice refusal | DONE | Composer `app.js:2981-2984`; dialog free text `app.js:4752-4756`; voice server refusal `tools.py:2932-2939`; browser tests `tests/browser/test_pane_reply_destructive.py` (3 tests: dismiss sends nothing, accept sends unchanged, ordinary sends silently) |
| 20 | F03: 80-case JS/Python differential | DONE | Superseded/augmented by the permanent automated corpus (row 22) |
| 21 | F03: browser suite executed | DONE | Claim verified 2026-11-24 (469/469); suites present (`test_pane_reply_destructive.py`, karaoke harness); not re-run here per C1 (no browser suites) |
| 22 | F03: analyzer-equivalence automation + digest in PWA harness (unmarked box; PC-09) | DONE | `tests/test_destructive_parity.py` — **85 passed today**; 81-case shared corpus `tests/fixtures/destructive_parity_cases.json` (0 known divergences); JS served file digest pinned at `tests/browser/test_karaoke_harness.py:242` |
| 23 | F03: absolute-path redirect rule + locale reasons | DONE | `destructive.js:112-124,203-220` (`redirect-system-path`, glued+standalone, `/dev/null` exempt); `i18n/en.js:74`, `i18n/es.js:74` |
| 24 | F03: spoken-warning decision box | OBSOLETE | Operator decision D2 (2026-12-11): archived, out of parity scope |
| 25 | F03 AC7 (`/pane/keys` pad untouched by the guard) | DONE | No guard on keys route; closed allowlist `herdr.py:51`, max 8 keys |
| 26 | F03 AC8 (gate `destructive_reason` marking — only if point 5 approved) | OBSOLETE | Point 5 was never approved; visual half unbuilt (`approval.py`, `approval.js` have no destructive reference); spoken half archived by D2 — open decision, not a defect |

Totals: DONE 21 · PARTIAL 1 · NOT_DONE 0 · EXTERNAL 1 · OBSOLETE 3 · UNVERIFIED 0

## B. Done but weak

1. **Destructive confirmation dies silently when the browser suppresses dialogs** — the second tap is a native `window.confirm` (`app.js:2982-2984`, also `:4754`, `:11340`). If the user once ticks "prevent this page from creating additional dialogs" (one accidental double-tap on the checkbox mobile browsers show), every later `confirm()` auto-answers false: destructive sends do nothing, with no toast, no error — the guard turns into a silent dead send. It also deviates from ficha 03's proposed approval-card vocabulary. Fix: custom confirm card (approval.js language) or at minimum a toast when confirm returns false. **Size M.**
2. **audit.log echoes secrets in preview mode; the identical send is masked in sent_log** — `pane.reply` records `{"outcome","text"}` with only newline-collapse + 120-char truncate (`server.py:3937-3949`, `audit.py:119-125`); `secrets_mask` never touches the audit trail (`audit.py` has no import), while `sent_log.py:70` masks the SAME reply text before persisting. A typed token/password persists plaintext in `<state_dir>/audit.log` (0600 mitigates, doesn't excuse — the project's own mask-before-persist invariant holds everywhere else). Fix: run `mask_text` over preview-mode strings in `audit._sanitize`. **Size S/M.**
3. **Pairing recovery opens Ajustes at the top, never brings the form into view** — a 403 «dispositivo no emparejado» calls `openSettings()` (`app.js:7596-7607`), which focuses the sheet's CLOSE button (`app.js:843`) and never scrolls; `#pairing-box` sits at the bottom of the catch-all sheet (`index.html:4221`; lead measured pair button y=890 on 390x844). The blocked user sees a settings sheet with no visible reason. Fix: `scrollIntoView` + focus the code input on `offer()`. **Size S.**
4. **CLI `devices revoke` leaves no audit line** — the most security-relevant manual action (a lost phone) is invisible in the trail: `pairing_cli.py:215-235` never calls `_audit()` (unlike its sibling verbs `:288,313,365`); only the HTTP route audits (`server.py:4734`). The F02 checklist claims CLI revocation is audited — it isn't. Fix: `_audit(resolved).record({"action":"device.revoke","detail":{"label":label,"via":"cli"}})`. (`pair` mint is likewise unaudited — weaker: mint grants nothing until claim.) **Size S.**
5. **`/pair` rate limit keys on the direct peer, which collapses to one global bucket under `tailscale serve`** — `server.py:4660` uses `request.client.host`; `tailscale serve` proxies from loopback (README.md:1277), so every remote phone shares the 10/min budget (`pairing.py:1024-1074`): any tailnet machine can exhaust the operator's own pairing attempts (availability DoS; brute force is capped tighter, so integrity is fine). Hypothesis on topology — UNVERIFIED live, mechanism verified in code. Fix: prefer `Tailscale-User-Login`/identity as key when present, fall back to peer. **Size S.**
6. **Nobody can actually read audit.log** — no CLI verb (`bin/herdr-brain:775-782` has no audit tail/search) and no PWA view; the trail is manual grep on a 0600 file that rotates at 5 MB keeping one generation (`audit.py:179,242-252`). Doc 02's forensic value stops at "exists". Fix: `herdr-brain audit tail [--action X] [--device Y]`, masked output. **Size S.**
7. **Pairing code input fights the phone keyboard** — `inputmode="latin"` is not a valid inputmode token (`pairing.js:291`), so browsers ignore it; no `autocapitalize="characters"`, so the operator types lowercase over an uppercase alphabet. `normalize_code` rescues it (`pairing.py:152-161`) but the affordance is absent. Fix: valid inputmode + autocapitalize. **Size S.**
8. **`bin/herdr-brain` help hides the expiry verbs** — top-level usage lists only `devices {list|revoke|restore}` (`bin/herdr-brain:778`) while `pairing_cli` supports `set-expiry`/`clear-expiry` (`pairing_cli.py:406-431`); the S11 token-expiry knob is invisible at the entry point users actually open. Fix: one help line. **Size S.**

## C. Gaps vs Collie not built

**(1) Not implemented**
- Audit trail reader (CLI verb or PWA view) — nothing in doc 02's design proposed one; parity with the reference is grep-only, but the operator-facing value is unrealized (B6).
- Crew/multi-machine credential sync (takeover re-issue, `ref:bridge/pairing.ts:512-527` equivalent) — declared in ficha 01 Riesgos as a dependency on a crew doc; no brain implementation (`pairing.py` has no takeover path).
- Ficha 03 point-5 visual half (`destructive_reason` in `approval_payload` + highlighted gate card) — never approved, never built (`approval.py`, `approval.js` clean); only the spoken half is archived by D2. Still an open product decision, not a defect.

**(2) Implemented but unvalidated externally**
- Real-phone pairing lifecycle (code → claim → expiry/re-pair → revoke → purge → re-pair): covered by 83 unit tests + API tests + `tests/js/pairing.test.js` + browser `test_pairing_recovery.py`, but no recorded run on a physical device (F01 box 8; EXTERNAL).
- POST-11 purge write-ahead retry across a real offline reboot/tab-kill (S4): node-tested (`tests/js/purge.test.js`), not observed on hardware.
- `/pair` rate limit behavior behind the real `tailscale serve` topology (B5's key collapse) — code-verified, live-unverified.

**(3) Deferred by operator decision**
- Spoken destructive warning — D2 (2026-12-11), archived. Not proposed here.
- Historical design note "con registro vacío, Brain queda abierto; Collie exige autenticación por defecto" (ficha 01 header) — superseded: the shipped `enforced()` semantics match the reference exactly (requirement on ⇔ registry non-empty, `pairing.py:634-640` vs ficha 01 §Cómo-lo-resuelve); the header's "diferencia" is stale, not a live gap.

## D. UI/UX notes

- **403 recovery affordance is invisible at the point of failure** (B3): offer opens the sheet at the top; nothing on the main screen explains why a tap did nothing. Combined with the lead's "header stuck on conectando… / 403 as sin conexión" finding, an unpaired user's first blocked write reads as breakage, not as a pairing prompt.
- **Failed revoke leaves a dead button**: `pairing.js:332-335` disables the button before the call, and `revokeDevice` (`:432-456`) re-enables nothing on failure (`!resp.ok` and `.catch` return false without `render()`); `openSettings()` doesn't re-render the pairing card (`app.js:829-844` refreshes push/status/themes only). The row stays disabled until the next unrelated render/refresh.
- **Native confirm text is unbounded**: the destructive dialog embeds the full composer text (`app.js:2983`, `t("reply.destructive_confirm", {match, text})`); long pastes are truncated arbitrarily by mobile browsers and the reason line is unstyled. Reusing the approval-card vocabulary (ficha 03 design §2) fixes both plus B1.
- **Code entry**: invalid `inputmode` + missing autocapitalize (B7); `maxlength=12` silently permits pastes with separators, which is fine functionally (normalize strips) but the placeholder doesn't say spaces/dashes are OK.
- **Good, worth keeping**: every claim-failure reason maps to a specific Spanish sentence (`pairing.js:342-352`); the revoked path purges BEFORE showing the pairing card (`pairing.js:212-223,377-383`); the corrupt-recovery note persists for the session naming the backup file (`pairing.js:263-270`).
- No other phone-flow issues found in the pairing/guard surfaces beyond those the lead already measured (sheet placement, QR printing).

## E. Proposed next-roadmap units

1. **Mask audit preview through secrets_mask** — goal: no plaintext secret ever lands in `audit.log`; files: `audit.py` (+ tests in `tests/test_audit.py`); size S; risk: audit (trail format unchanged, strings may shrink → re-check byte-stability tests); acceptance: a reply containing a fake PEM/API-key renders masked in the audit line in both `preview` and `none` modes; existing line-shape tests stay green.
2. **Audit the CLI revoke (and mint) verbs** — goal: every authority-changing action leaves a trail regardless of channel; files: `pairing_cli.py` (+ `tests/test_pairing_cli*` if present, else `tests/test_pairing.py`); size S; risk: audit/persisted format (new `via` detail key — metadata-allowlist decision needed: add `via` to `METADATA_KEYS` or it redacts in `none` mode, `audit.py:64-80`); acceptance: `devices revoke <label>` appends one `device.revoke` line with `via:"cli"`; `pytest tests/test_audit.py` green.
3. **Custom destructive-confirm card** — goal: the guard cannot be silently disabled by a browser dialog checkbox; files: `static/app.js` (three call sites), `static/index.html`/CSS, `tests/browser/test_pane_reply_destructive.py`, re-pin `EXPECTED_DIGESTS` (`tests/browser/test_karaoke_harness.py`); size M; risk: none (client UI; PWA cache bump); acceptance: with native dialogs suppressed (Playwright can't easily simulate; test the custom path), destructive send shows the card and only its second tap posts; dismiss shows a toast.
4. **Pairing offer scroll+focus** — goal: a blocked write lands the operator on the code input; files: `static/app.js` (`openSettings`/`offer` seam), `static/pairing.js`; size S; risk: none; acceptance: browser test asserts `#pairing-box` is in view and the code input focused after a 403-not-paired write.
5. **Per-identity `/pair` rate-limit key** — goal: one tailnet machine can no longer exhaust the shared claim budget; files: `server.py:4660-4667`, `pairing.py` (limiter key), `tests/test_pairing_api.py`; size S; risk: auth (availability-only; verify fail-open keying: no identity header → peer key, unchanged); acceptance: two simulated clients with distinct `Tailscale-User-Login` get independent budgets; missing header keeps the peer-keyed behavior.
6. **`herdr-brain audit` reader verb** — goal: the trail is queryable without raw grep; files: `ops_cli.py` or new module, `bin/herdr-brain` help; size S; risk: none (read-only; output masked via secrets_mask); acceptance: `herdr-brain audit tail --action pane.reply -n 5` prints last 5 lines, masking any secret-shaped substrings; document in README.
