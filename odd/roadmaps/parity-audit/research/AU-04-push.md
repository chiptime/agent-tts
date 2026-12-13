# AU-04 — Web Push, avisos, offline e idiomas (fichas 08 y 09)

Audit of `hosts/herdr/brain` Web Push (doc 08) and PWA offline/update/i18n (doc 09).
Base: `main` @ `842c85a`, read-only. Live service state observed from `~/.local/state/herdr-brain/`
(reads only). Fichas: `docs/paridad/08-web-push-y-avisos.md`, `docs/paridad/09-pwa-offline-e-idiomas.md`.
Verification runs (per `_COMMON.md`, ≤3): pytest coordinator+service 36 passed; node sw-push+sw-cache 29 pass;
node i18n+updates 27 pass (commands and results in §Verification).

## A. Status

| # | Item (ficha + short label) | State | Evidence |
|---|---|---|---|
| 1 | 08 — store fail-closed, cancel/retract, auth/audit, mask-before-encrypt `[x]` | DONE (box confirmed) | store fails closed and keeps bytes `webpush/store.py:105-108,112-114`; retract/cancel `webpush/coordinator.py:231-252`; audit lines `webpush/service.py:126-131,293+`; mask before encrypt `webpush/sender.py:169-170`; suites `tests/test_webpush_store.py`, `test_webpush_sender.py` (36 tests pass incl. coordinator+service) |
| 2 | 08 — subscribe a device, real delivery + deep link `[ ]` | EXTERNAL (implemented, never validated on a device) | full stack exists (routes `server.py:4755-4838`, PWA card `static/push.js:134-241`, SW push handler `static/sw.js:332-344`, deep link `sw.js:188-206` + `app.js:544-556,11723`); but the live store has **0 subscriptions** (`~/.local/state/herdr-brain/push-subscriptions.json` read 2026-12-11: `subs: 0`) — no phone ever subscribed, so delivery/deep-link never observed |
| 3 | 08 — gate action circuit (`/approval` routes + CLI) `[x]` | DONE (box confirmed) | `server.py:5406-5500` (approve/reject/action + SDK), `ops_cli.py:685-698`; however the **Web Push** leg of gates is dead wiring — see B1 |
| 4 | 08 — push forget / tab-visible suppression / per-type prefs / snooze / ntfy coexistence `[x]` (comparison) | DONE as comparison; gaps confirmed → backlog (C) | ficha records the 2026-12-10 comparison; re-confirmed in code: no forget verb `push_cli.py:52` (`import,list,test` only), no visibility suppression `sw.js:332-344`, no prefs (push card = per-device on/off only `push.js:108-128`) |
| 5 | 08 — cachewarn heuristic vs Collie; store concurrency `[x]` | DONE (box confirmed) | engine `webpush/cachewarn.py` (TTL 300 s / warn 60 s knob `config.py:168-171`), rides the watcher poll without a second timer `watcher.py:413-428` → `server.py:1398-1408` → `service.py:236-253`; concurrency pinned by `tests/test_webpush_store.py` |
| 6 | 08 AC2 — `push-keys` verb | OBSOLETE (superseded by a better default) | keys auto-create on first start instead `webpush/vapid.py:189-208`, `push_cli.py:12-14`; `push import` replaces a pair; live `vapid.json` exists mode 600 (observed). Same outcome, no operator step |
| 7 | 08 AC6/AC9 — push carries gate_id + approve/reject buttons; gate cycle works with ntfy off | NOT_DONE end-to-end | coordinator renders actions from `gate_id` `coordinator.py:49-54,72-73`; SW renders buttons `sw.js:173-179` and routes taps `sw.js:192-194`; **no producer ever sets gate_id**: the watcher refuses (`watcher.py:346-348` "No gate id here — approval gates belong to the /ask flow") and the /ask gate opening pushes nothing (`server.py:3440-3530` opens/retires gates; no push call); `notify_transition`'s only production caller is the watcher (`server.py:1378-1388`) |
| 8 | 09 — shell, offline notice, update, settings, language persistence `[x]` | DONE (box confirmed) | SW precache + network-first navigation `sw.js:210-267`; offline banner `app.js:11488-11505`; update poller `static/updates.js:98-121` + `GET /build` `server.py:2181-2185`; settings card `static/settings.js:93-215`; i18n runtime + persistence `static/i18n.js:53-97` |
| 9 | 09 — `/calls.js` in SHELL_ASSETS (W2-T8) `[x]` | DONE (box confirmed) | `sw.js:60` includes `/calls.js`; precache derived from stamped index refs `sw.js:95-123`; `tests/js/sw-cache.test.js` pins index-refs⊂precache (pass) |
| 10 | 09 — offline chat replica (IndexedDB) `[x]` (comparison) | gap confirmed → deferred (product decision, C3) | no `indexedDB` anywhere in `static/` (grep 0 hits); SW caches shell only, default-deny the rest `sw.js:79-84,130-137` |
| 11 | 09 — language catalog es/en vs Collie 12 `[x]` (comparison) | gap confirmed → deferred (product decision, C3) | `static/i18n/` has exactly `en.js`,`es.js` (630 lines each) |
| 12 | 09 — installable icons, untranslated texts, caches after full session `[ ]` | PARTIAL | PNG icons never built: manifest still SVG-only `manifest.webmanifest:12-15` (`orientation`/`lang` were added :8-9); untranslated literals exist (D, i18n count); "caches after a full session" never observed (no run claims it) |
| 13 | 09 AC1-AC2 — offline shell + deep link offline | DONE (tested, not device-observed) | navigation network-first with `ignoreSearch` cached-shell fallback `sw.js:254-267`; browser harness `tests/browser/test_sw_offline.py` exists (not run: browser suites excluded by brief) |
| 14 | 09 AC4 — activate sweeps foreign builds | DONE | `sw.js:229-249` + `cachesToSweep` `sw.js:150-158`; pinned by `tests/js/sw-cache.test.js` (pass) |
| 15 | 09 AC5 — locale switch repaints + persists + `<html lang>` | DONE | `i18n.js:85-97` (storage + lang attr + subscribers); `tests/js/i18n.test.js` (pass) |
| 16 | 09 AC6 — spoken announcements localize (en) | DONE | `spoken_lexicon` + watcher locale resolution `watcher.py:432-443`; locale published by settings `settings.js:183-191` → `POST /call/context` → `CallContextStore.locale()` `server.py:1337-1362`, wired `server.py:1870`; gate closers localize `server.py:3040,5752`; `tests/test_spoken_lexicon.py` pins "needs your attention" |
| 17 | 09 AC7-AC8 — theme/Zen; haptics row hidden without vibrate | DONE | 3-state theme `settings.js:59-83`; Zen body class + CSS `settings.js:117-124`, `index.html:3759-3788`; haptics row hidden `settings.js:126-139` |
| 18 | 09 AC9-AC10 — no API response cached; node tests | DONE | default-deny routing, only 200/basic same-origin cached `sw.js:130-145`; JS suites present and green (see §Verification) |
| 19 | 09 risk5 — `/build` freshness after deploy | PARTIAL | stamp resolved once at boot `server.py:2025-2026`; a pull without restart serves old shell+stamp and no update toast ever fires; deploy-restart is implied by service docs (`README.md:170-178`) but the risk-5 documentation step is not spelled out anywhere I could find (UNVERIFIED) |

Totals: DONE 12 · PARTIAL 2 · NOT_DONE 1 · EXTERNAL 1 · OBSOLETE 1 · UNVERIFIED 0

## B. Done but weak

1. **Web Push gate buttons are dead wiring** — the approve/reject action path (coordinator → SW → deep link) is fully built but no code ever produces a gate push: `watcher.py:346-348` explicitly declines to attach a gate id and the /ask gate-opening flow (`server.py:3440-3530`) never calls push; `notify_transition(gate_id=…)` has zero production callers. Ficha 08 AC6/AC9 are only satisfied by unit tests that hand-construct the payload. Real use: with ntfy off, a blocked agent's push has no buttons and the gate must be resolved in-app after a plain tap. Fix: publish one gate push when a gate opens (hook the ApprovalGateStore open path). Size M.
2. **Push is armed but provably unused; the operator cannot see subscription health** — live store `subs: 0` (observed 2026-12-11), `doctor` reports the count only in terminal (`doctor.py:246-251`), and the PWA card shows only this device's state (`push.js:99-104`) with no count/last-success anywhere. The 2026-12-10 report already flagged "0 active subscriptions"; nothing surfaced it in the UI since. Fix: extend `/push/key` with `{devices, last_success}` and render it in the card. Size S.
3. **Unpaired boot: a 403 storm dressed as "sin conexión"** — every boot fetch 403s unpaired (`adoptCallContext` `app.js:549-560`, `refreshState`, `openEvents` SSE `app.js:11446`, `approvalFlow.recover`, `/call-history` `app.js:11457`, plus `/push/key` `push.js:136` and `/build`); callers collapse `!resp.ok` into offline copy (e.g. `app.js:3037,3598,3771` toasts "sin conexión con el brain"), while `readFetch` marks the server reachable on ANY response (`app.js:7570-7576`). The one-time pairing offer opens the catch-all Ajustes sheet (`pairing.js:463-470`) where the card sits at the bottom (lead measured y=890); polls keep the 4-5 s cadence with no unpaired backoff (`watcher`-side polls are server-side; client polls `startStatePolling` `app.js:11442`). Fix: treat 403 as a distinct "needs pairing" state — dedicated banner/screen, pause non-essential polls until paired, honest copy. Size M.
4. **Header state machine: stuck "conectando…" and a corrupted static fallback** — the picker label is only ever `pickerName || "sin agente"` (`app.js:2698-2699`); nothing paints a connected/needs-pairing state, so an unpaired phone shows "conectando…" forever (matches the lead's measurement). Worse, the pre-i18n static fallback in `index.html:3930` is literally `n…` (a truncated migration artifact; the dictionary value is correct `i18n/es.js:21`), so the raw HTML flashes a broken string before i18n paints. Fix: real header states + restore the fallback string. Size S.
5. **No suppression while the PWA is visible** — the SW shows every push (`sw.js:332-344`); Collie suppresses when a tab is visible (`ref:web/src/sw.ts:148-194`, ficha 08 line 39) and the ficha's own comparison marked the gap → backlog, still open. Real use: watching a live call, the phone still buzzes for transitions on screen. Fix: `clients.matchAll` + `visibilityState` check before `showNotification`. Size S.
6. **Push copy is hardcoded Spanish; the spoken-locale work doesn't reach pushes** — coordinator payloads are Spanish-only (`coordinator.py:68-115`, `service.py:224-234`), although the device's locale already reaches the server for spoken lines (`settings.js:183-191` → `server.py:1870`). An EN-mode operator gets Spanish notifications (Collie localizes its notifications). Fix: stamp the payload with the call locale in the coordinator (copy table like `spoken_lexicon`). Size M.
7. **No per-type preferences, no snooze, no `push forget`** — the card is one on/off switch per device (`push.js:108-128`); `done` transitions cannot be muted separately, dead endpoints can only be removed by file surgery (no CLI verb beyond `import/list/test`, `push_cli.py:52`); ntfy coexistence therefore cannot be governed per device as ficha 08 proposed ("flag por dispositivo… Ajustes → notificaciones"). Fix: per-kind switches persisted per subscription + `push forget <sub>|--all` verb. Size M.
8. **i18n misses: a residue of raw Spanish literals bypasses the dictionary** — `app.js:3594,3598,3771` ("No se pudo responder: sin conexión con el brain"), `app.js:10419` (test-stream toast), `"sin agente"` `app.js:2698`; `index.html` static labels without `data-i18n`: `index.html:4142` ("⚡ Probar voz"), `:4100-4101` (files chips "📁 Nombre"/"🔤 Contenido"), `:4074-4075` (terminal tools), `:4189-4211` (settings rows' static paint, re-painted by JS after boot). ≈10-20 user-facing literals total vs 133 `data-i18n` hooks — EN users see mixed-language UI in error paths especially. Fix: migrate the stragglers (error toasts first). Size S.
9. **`GET /build` answers the boot-time stamp** — `server.py:2025-2026,2181-2185`: ficha 09 risk 5 named exactly this and offered "re-resolve per request or document the restart"; neither happened (the stamp is frozen at boot; no deploy doc step found — UNVERIFIED whether operator docs cover it). Real use: a `git pull` without restart silently keeps the old PWA with no update toast, ever. Fix: re-resolve per request (cheap: one `resolve_version()` with a small cache) or document the restart as mandatory. Size S.
10. **Cache-warn operator overrides never materialized as designed** — ficha 08 proposed Collie-style `cache-rules.toml` overrides re-read by mtime; what shipped is a single env knob for the TTL (`config.py:168-171`) with fixed 60 s warn margin (`webpush/cachewarn.py` engine). Acceptable v1, but an operator cannot quiet a chatty pane. Fix: per-pane/per-harness overrides file, mtime-reloaded (pattern already exists: `operator_config.py`). Size M.

## C. Gaps vs Collie not built

**(1) Not implemented**
- Gate push producer (B1) — the only Collie-parity notification feature that is built but never fires.
- Tab-visible suppression (B5); per-type prefs / snooze (B7); `push forget` (B7).
- Push payload localization (B6).
- Offline conversation replica — no IndexedDB anywhere in `static/` (grep 0 hits); SW caches shell only.
- PNG 192/512 icons in the manifest (`manifest.webmanifest:12-15`) — Android/iOS install icon quality; ficha 09 "Diseño propuesto" item never built.
- Subscription health surface for the operator (B2).
- Cache-warn operator overrides file (B10).

**(2) Implemented but unvalidated externally**
- Real push delivery + tap deep link on a phone (store has 0 subscriptions; JS tests cover wiring only, `tests/js/push-deeplink-wiring.test.js`).
- Update toast on a real redeploy cycle (≤15 min poll, `updates.js:25`), and SW replace-on-reload on an installed PWA.
- Offline shell on a real installed device (browser harness exists, `tests/browser/test_sw_offline.py`, not run — excluded by the brief).
- spoken-locale switch heard on a real device (tests pin the strings only).

**(3) Deferred by operator decision**
- Offline chat replica — ficha 09 check #3 (2026-12-10: "Brecha confirmada → decisión de producto").
- 12-language catalog — ficha 09 check #4 (same disposition); today es+en only.

## D. UI/UX notes

- **Push activation is buried like pairing** — the card lives inside the catch-all Ajustes sheet (`#push-box`, `push.js:84`), same sheet the lead measured with the pair button at y=890. First-run onboarding for notifications = open ⚙, scroll, tap Activar, answer the browser permission dialog — 3+ steps with no header entry point and no first-run hint.
- **Feedback inside the push card is good** — distinct states for server-keys-missing / browser-denied / active (`push.js:91-104`), test toast reports how many devices were reached (`push.js:295-303`), disable failures say so (`push.js:272-275`). This card is the model the rest of the sheet should follow.
- **Error-path copy lies about the failure class** (B3/B8): auth 403s surface as "sin conexión" toasts; the header shows "conectando…" for what is really "not paired". On a phone this is the difference between "my wifi died" and "I must pair".
- **`n…` flash in the header** (`index.html:3930`) — cosmetic but user-visible on every cold boot before i18n paints.
- **Zen mode is real and complete** — CSS hides header/tabs/footer and paints a dedicated exit button (`index.html:3759-3788`); settings rows hide haptics where `vibrate` is absent (`settings.js:126-139`).

## E. Proposed next-roadmap units

1. **Gate pushes producer** — goal: a live gate always produces one push with working buttons; files: `server.py` (gate open path), `webpush/service.py` (new `notify_gate`), tests `test_webpush_coordinator.py`; size M; risk: auth (approval surface) — payload must stay credential-free like today; acceptance: with ntfy disabled, open a gate → push arrives with Aprobar/Rechazar; tapping opens `/?gate=<id>` and the card resolves the gate.
2. **Pairing/403 state machine** — goal: 403 ≠ offline anywhere; files: `static/app.js` (transport classification), `static/pairing.js`, `index.html` (banner), CSS; size M; risk: auth; acceptance: unpaired boot shows a dedicated "empareja este dispositivo" banner (not Ajustes burial), zero "sin conexión" toasts while unpaired, polls paused until paired, console 403 count at boot drops to ≈1 per endpoint.
3. **Push health + management** — goal: operator sees and manages subscriptions; files: `server.py` `/push/key`, `static/push.js`, `push_cli.py` (`forget`), `webpush/service.py`; size S; risk: devices; acceptance: card shows "N dispositivos · último envío hace Xs"; `push forget <endpoint>` removes a row without file surgery.
4. **Notification polish** — goal: parity for suppression/prefs/locale; files: `static/sw.js` (visibility check), `push.js` (per-kind switches), `coordinator.py` (locale copy); size M; risk: contracts (payload gains an optional field — omit-when-absent rule); acceptance: visible-tab push suppressed; `done` can be muted alone; EN locale produces English push copy.
5. **Manifest + build-stamp hygiene** — goal: install quality and honest updates; files: `manifest.webmanifest` (+PNG assets), `server.py` (`/build` per-request resolve) or deploy doc; size S; risk: none/delivery; acceptance: Android install shows a real icon; after a pull-without-restart the update toast fires (or the deploy doc names the restart).
6. **i18n sweep of stragglers** — goal: zero raw user-facing literals; files: `app.js`, `index.html`, dictionaries; size S; risk: none; acceptance: grep for the B8 literals returns 0; EN boot shows no Spanish strings in error paths.

## Verification

- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_webpush_coordinator.py tests/test_webpush_service.py -q -p no:cacheprovider`: **36 passed in 0.49s**.
- `node --test tests/js/sw-push.test.js tests/js/sw-cache.test.js`: **tests 29 · pass 29 · fail 0**.
- `node --test tests/js/i18n.test.js tests/js/updates.test.js`: **tests 27 · pass 27 · fail 0**.

Non-test reads (read-only, allowed): live state dir `~/.local/state/herdr-brain/` — `vapid.json` (0600) present, `push-subscriptions.json` (0600) with `subscriptions: {}` (0 active). No browser, no suites beyond the three runs above, no service interaction.
