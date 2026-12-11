# AU-01 — UI/UX transversal de la PWA (research, read-only)

Worker `au-uiux` · 2026-12-11 · base `main` `684d16a` (working tree HEAD at audit time; live service runs older PC-07-less build). All paths relative to `hosts/herdr/brain/src/herdr_brain/static/` unless noted. Lead-measured defects (34×403 boot, "conectando…" stuck, pairing at y=890, `qr` without QR) are NOT re-measured; only their code causes are noted where new.

## A. Status

PWA-facing promises extracted from the 16 fichas ("Diseño propuesto" + "Criterios de aceptación") plus parity-post/close UX intent. State classes per `_COMMON.md`.

| # | Item (ficha + short label) | State | Evidence |
|---|---|---|---|
| 1 | 01 §6 — device bearer on writes + 403 "not paired" offers pairing | DONE | `pairing.js:33` (byte-compared detail), `pairing.js:457-468` (offer opens Ajustes once, idempotent), `app.js:7589-7613` (readFetch 403 recovery) |
| 2 | 01 §6 — token in localStorage, pairing card + device status in Ajustes | PARTIAL | Card exists and works (`pairing.js:238-310`) but is the 9th row of a catch-all sheet (`index.html:4183-4241`); lead measured pair button y=890, footer overlap |
| 3 | 03 §2 — destructive confirm reusing approval-card vocabulary | PARTIAL | Works, but via native `window.confirm` (`app.js:2982`, `:4754`, `:11339`), not the proposed in-app card; coexists with the dock's arm-then-tap pattern (`dock.js:3-13`) — two different two-step idioms |
| 4 | 04 — dialog option buttons with descriptions, multiselect sync | DONE | `index.html:4000` (`#dialog-buttons`), `app.js:3842-3864`, POST-06B repaint fix (parity-post ROADMAP:58) |
| 5 | 04 crit.9 — `feedback.focused` disables option buttons with cause | NOT_DONE | Field absent from `dialogs/model.py` (no `feedback` match); no `focused` handling in `dialogs.js`/`app.js` |
| 6 | 05 — history tab with cursor growth + find | DONE | `history.js:89-142` (cursor pagination, duplicate guard), `index.html:4049-4061` (find bar, prev/next, load-more) |
| 7 | 05 — adaptive poll cadence 1.5/5/10 s | DONE | `history.js:200` (WATCHED 1500 / NORMAL 5000 / IDLE 10000), `app.js:6316-6328` (attention + hidden wiring) |
| 8 | 05 crit.7 — herd ordered by declared status rank | DONE | `herd-group.js:37-44` (blocked → working → done → idle), grouped headers `app.js:2641-2660` |
| 9 | 06 — operator dock: quick replies / commands / key presets / launchers | DONE | `dock.js:3-13` (read contract, second-tap arm, 404→hidden), `index.html:4033` mount |
| 10 | 06 — command palette "/" autocomplete in composer | NOT_DONE | No palette code in `dock.js`/`app.js` (grep `palette`, `/cmd` → only comments); commands render as dock buttons only |
| 11 | 06 — two-tap confirm/danger on presets/launchers | DONE | `dock.js` arm-then-send (ARM_TIMEOUT_MS 3000), server 409 re-arm per header comment |
| 12 | 08 — SW push handlers; gate buttons resolve gate via `/approval/{id}/action` | OBSOLETE | Deliberate security decision: SW holds no credentials, buttons only focus/open (`sw.js:26-46`; `AGENTS.md` "Service Worker holds no credentials"); decision happens in page (`#approval-float` outside drawer, `index.html:4133-4135`) |
| 13 | 08 — per-channel notification switch (Web Push / ntfy) in Ajustes | NOT_DONE | `push.js` has enable/disable/test only (grep `ntfy`/`channel` in `push.js`/`settings.js`: none); double-notice governance not built |
| 14 | 09 — offline shell (precache, network-first nav, denylist) + banner | DONE | `sw.js:47-86` (explicit shell, default-deny, 200-only), `index.html:3939` banner, `app.js:11487-11511` |
| 15 | 09 — update detection (GET /build + toast ≤15 min, multi-tab arbitration) | DONE | `updates.js:25` (15 min), `:32-90` (BroadcastChannel arbitration), 404 stands down |
| 16 | 09 — i18n client es/en, live repaint on locale change | DONE | `i18n/es.js`+`i18n/en.js` (630 lines each), `app.js:11516-11531` (subscribe repaint); isolated gaps listed in B9 |
| 17 | 09 — Ajustes rows: tema/font/zen/háptica/notificaciones | PARTIAL | Tema/font/zen/háptica done (`index.html:4193-4211`, haptics API-gated `settings.js:88`); notifications = enable/disable only (see #13) |
| 18 | 09 — manifest PNG 192/512 (any+maskable) | NOT_DONE | `manifest.webmanifest:12-15`: SVG only, both purposes on the same SVG |
| 19 | 09 — haptics row hidden where no `vibrate` | DONE | `settings.js:88`, header comment `:12-13` |
| 20 | 10 crit.6 — crew host chip on panes + unreachable peer rows | DONE (unvalidated live) | `app.js:2563-2565` (`cr-host`), `:2672-2679` (unreachable header rows); two-machine flows remain EXTERNAL per ficha 16 |
| 21 | 10 — push deep link with host `?h=<member>` | NOT_DONE | `sw.js:168,201` click plan carries `pane_id` only; no host param |
| 22 | 11 fase 2 — `serve`/`unserve` register front-door.json; `qr` prints scannable QR | PARTIAL | `ops_cli.py:240-253` prints manual tailscale commands (no front-door registry — grep `front-door` in src/bin: none); `ops_cli.py:257-274` prints URL + stdlib-only apology, no QR (lead observed) |
| 23 | 11 fase 3 — deep link `/pane/{id}` 302 + `?pane_id=` preselect | DONE | `server.py:5793-5800`, `app.js:548` (`deepLinkPane`) |
| 24 | 15 — model switch from PWA (conv-sheet action + picker card via modal poll) | PARTIAL | Built (`app.js:10561-10701`, F7d modal poll `:10592-10615`) but failure path is silent (see B5); ficha 15 leaves real-device/harness validation open |
| 25 | 16 — Stop with dialog open refuses with explicit reason in PWA | DONE | ficha 16 L11 (`84de350`, i18n en/es); `stopButtonModel` disables without `can_stop` (`app.js:2900-2918`) |
| 26 | 16 — Steer (PWA) | PARTIAL | Works via hidden 600 ms long-press on Enviar (`app.js:3046-3063`); no visible control (see B2) |
| 27 | 07 crit.3 — PWA explains unsupported mux surfaces instead of erroring | DONE | `renderSpaces` unsupported note `app.js:1202-1209`; keypad fallback `app.js:2942-2951` |
| 28 | POST-13B — support-report card after 3 failed sends | DONE | `index.html:3986-3991`, `send-track.js` streak, parity-post ROADMAP:61 (PASS S1–S6) |
| 29 | POST-04B — theme catalog/import/export | DONE | `index.html:4236-4240`, `settings.js:538-810`, on-demand fetch (C3-safe) |
| 30 | Lead observation — polling continues while phone locked | UNVERIFIED (cause located) | `app.js:6323-6327` hidden only slows to IDLE 10 s (`history.js:200`), never stops; no 403-aware backoff — matches "polls continue while locked" |

Totals: DONE 15 · PARTIAL 6 · NOT_DONE 4 · EXTERNAL 1 · OBSOLETE 1 · UNVERIFIED 3

## B. Done but weak (ranked by operator impact)

1. **Header has no "locked" state — a paired-gate phone shows "conectando…" forever** — The picker label starts as `conectando…` (`index.html:3930`) and is only rewritten inside `renderHerd` (`app.js:2697-2700`); on a persistent 403 `refreshHerd` throws `HTTP 403` and `markPollError` counts only non-HTTP failures as reachability loss (`app.js:1483-1490`), so no banner, no lock state, no label change. The operator cannot tell "connecting" from "locked: pair this device". Polls also keep firing every 10 s while hidden (`app.js:6323-6327`), each 403ing — the lead's 34×403 boot is the boot-time face of a polling loop that never backs off on auth refusal. Fix: derive an explicit lock/offline label from the 403 detail and back off polls on repeated 403. Size S.
2. **Steer exists only as an invisible long-press** — `app.js:3046-3048`: "There is no visible steer control — the long-press is the whole surface"; 600 ms hold on Enviar (`:3059-3062`) injects into the running turn. Nothing in the UI hints it; worse, a slow/imprecise tap (gloves, wet screen) holds ≥600 ms and silently becomes steer. Fix: one hint line under the composer, or arm/confirm like the dock. Size S.
3. **Pairing — the phone's entry ticket — is buried at the bottom of a catch-all Ajustes sheet** — Body order (`index.html:4183-4241`): 8 preference rows before `#pairing-box`, then push/quotas/load/themes. First-run or revoked devices get dumped here by the 403 offer (`pairing.js:457-468`) and must scroll past unrelated toggles; lead measured pair button y=890 with footer overlap on 390×844. Fix: identity first (pairing+push at top), or section the sheet. Size S.
4. **Three native `window.confirm` modals break the in-app confirmation vocabulary** — `app.js:2982` (composer), `:4754` (dialog free text), `:11339` (new-session task). Native modals are unstyled, blocking, and desktop-flavored; the ficha 03 design proposed a card in approval vocabulary, and the dock already demonstrates the native-app idiom (arm-then-tap, `dock.js:3-13`). Two coexisting "second step" idioms is inconsistent. Fix: shared two-tap confirm card component. Size M.
5. **Model switch fails silently** — On non-OK, `app.js:10636-10640` runs `maybeOfferPairing` and swallows everything else — no toast (contrast: msg composer toasts the detail, `app.js:3490-3499`). Tap "Cambiar modelo" against a 4xx/5xx → nothing happens. Fix: reuse the reply failure toast path. Size S.
6. **Herd rows hide "what is it doing" behind a desktop-only `title`** — `app.js:2620` sets `el.title` to workspace + last-turn text; `title` is hover-only, so on a phone the per-row context is unreachable (the row shows only name/workspace/status, `app.js:2551-2568`). The state grouping helps, but "why is this blocked" needs the cockpit. Fix: put a clipped last-turn excerpt in `cr-sub` when working/blocked. Size S.
7. **Secondary toolbars drop below the 44 px touch floor** — Primary surfaces are fine (`.conv-row` 52 px `index.html` ~; dialog buttons 44 px), but: `.tab-tool-btn` 32 px (`index.html:1251`), history find buttons 32 px (`:1293`), `.mm-btn` 30 px @≤480 (`:1833`), `.term-tool-btn` 24 px (`:1946`), `.files-row` 24 px (`:2006`), files chips 24-28 px (`:2134`, `:2276`, `:2377`). On a phone these are the terminal/files controls. Fix: CSS-only bump to ≥44 px. Size S.
8. **i18n gaps: three hardcoded Spanish failure toasts + unlabeled settings values** — `app.js:3594`, `:3598`, `:3771` (reply failure toasts bypass the dictionary — inconsistent with the 39 `t()`-based toasts); `index.html:4074-4075` (wrap/fin), `:4100-4101` (files mode chips), `:4096` (files placeholder), `:4142` (Probar voz), `:4189-4207` (settings toggle value texts) lack `data-i18n`. English locale shows Spanish fragments. Size S.
9. **Diagnostics is an undocumented hidden gesture** — Voice diagnostics open only via ≥800 ms idle-only long-press on 📞 (`app.js:7039-7044`); no menu entry, no hint. Same discoverability class as B2. Fix: Ajustes row or About entry. Size S.
10. **`app.js` monolith (11,739 lines, 941 functions) concentrates every flow** — All sheets, cockpit, calls, STT/TTS, herd, files live in one IIFE (`app.js`); 14 sibling modules exist (dialogs, dock, pairing…) but every new feature lands in app.js and serializes on `EXPECTED_DIGESTS` re-pins (parity-post C2; POST-06B/POST-07/POST-13B all serialized on `static/`). Growth risk is structural: review size, merge conflicts, regression blast radius. Fix: continue the existing `window.X` module split (cockpit, herd, calls) — no bundler needed. Size L.

## C. Gaps vs Collie not built

**(1) Not implemented**
- Command palette "/" in the composer with descriptions (ficha 06; Collie has a real command palette — `web/src/lib` search-field owns it, `DESIGN.md:51`).
- `feedback.focused` → disabled dialog buttons with cause (ficha 04 crit.9; field missing server-side too, `dialogs/model.py`).
- Per-channel notification governance (Web Push/ntfy) in Ajustes (ficha 08 §ntfy coexistence).
- Scannable `qr` (ficha 11 crit.2; `ops_cli.py:257-274` declines, stdlib-only).
- `serve`/`unserve` front-door registration with fingerprint refusal (ficha 11 fase 2; `ops_cli.py:240-253` prints manual commands; no `front-door.json`).
- Push deep link carrying host `?h=<member>` (ficha 10 crit.6; `sw.js:168,201` pane-only).
- Dedicated big-screen/foldable layout: brain widens a rail at ≥768/900/1280 (`index.html:262-263,666`); Collie is a routed app with sidebar (routes/home, detail, new, changes + `agent-sidebar.tsx`). Tolerable for a phone-first PWA, but the desktop experience is a stretched phone.

**(2) Implemented but unvalidated externally**
- Crew host chips / unreachable-peer rows (`app.js:2563-2565`, `:2672-2679`) — code+tests only; live two-machine checks still open in ficha 16.
- Model switch per harness (ficha 15: device validation boxes `[ ]`).
- Offline deep links (`sw.js:13` ignoreSearch) — browser-suite-verified, not device-verified.

**(3) Deferred by operator decision (cited)**
- Steer por voz: «No por ahora» (ficha 16, decisiones 22-11-2026).
- POST-16 sent-lines UI closed without launch (parity-post ROADMAP:64, 2026-12-09).
- Launcher/worktree creation from phone §4 (parity-post No-Objetivos, ROADMAP:20).
- SW gate buttons that decide (ficha 08 original design) — superseded by the security invariant "SW holds no credentials" (`AGENTS.md`; `sw.js:26-46`).

## D. UI/UX notes

- **Entry-point inventory (IA):** header pane-picker + ⚙; cockpit tabs agent/terminal/files (`index.html:4044-4046`) with find/fullscreen tools; footer call controls + text fallback (`:4139-4149`); 8 sheets: call-drawer, settings, conv, calls, new, pending, mermaid, support-report (`:4152-4375`); bottom layers: `state-pill`, `tts-fab`, `tts-bar`, `version-footer`, `approval-float` (`:4131-4138`). Sheets close via ✕/backdrop/Escape/Android-back (`app.js:948-987`) — consistent.
- **Minimized-call recovery is good but quiet:** ▼ minimizes; only the `state-pill` reopens (`app.js:6960-6974`); pill doubles as "new call" after interrupted reload (`:6965-6971`). No badge distinguishing the two pill modes.
- **Pending notifications have two competing surfaces:** the live banner aggregates on the main view (`app.js:2764-2840`) while the full list hides at navigation depth 2 (⚙ → 🔔 Pendientes → sheet, `index.html:4214-4216`, `:4324-4331`). The sheet is where history lives; the banner is where action lives — acceptable, but the banner is not a link into the sheet.
- **No hover-only affordances:** all `:hover` rules in `index.html` (23 matches) are visual feedback; every action has a tap path. `contextmenu`/`dblclick` are suppressed defensively (`app.js:1725`, `:1927`, `:2004`) — mobile-correct.
- **Accessibility basics are present:** `role="dialog"` + aria-labels on all sheets, `aria-current` on the selected herd row (`app.js:2619`), `role="status"` on banners/pills, focus return to triggers (`app.js:975`, `:986`). One inconsistency: `settings-sheet` declares `aria-modal="false"` while `conv-sheet`/`new-sheet` use `"true"` (`index.html:4176` vs `:4243,4278`) — deliberate for the wide-rail mode, undocumented.
- **`title=` reliance on herd rows** — covered in B6.
- **Positive:** destructive guard covers composer, dialog free-text and new-session task uniformly (`app.js:2978-2985`, `:4750-4757`, `:11335-11341`); receipts/tracker/support cards give per-send feedback with honest offline toasts; adaptive cadence and SW cache discipline match fichas 05/09.

## E. Proposed next-roadmap units

| Unit | Goal | Files | Size | Risk | Acceptance check |
|---|---|---|---|---|---|
| `ux-locked-state` | Explicit header lock/offline state + 403-aware poll backoff | `app.js`, `i18n/*`, `tests/js/` | S | none (UI-only) | Unpaired + enforced pairing: picker shows a lock label (not "conectando…"); polls back off after N 403s; JS tests pin label transitions |
| `ux-steer-affordance` | Visible steer hint + accidental-hold guard | `app.js`, `index.html`, `i18n/*` | S | none | Hint line under composer; release-without-intent sends; steer only after sustained hold; browser probe |
| `ux-settings-ia` | Ajustes restructured: identity (pairing/push) first, sections | `index.html`, `settings.js`, digests C2 | S/M | none | Pairing card fully visible at 390×844 without scroll (Playwright `boundingClientRect`) |
| `ux-confirm-card` | Replace 3 `window.confirm` with shared in-app confirm card (approval vocabulary, dock-arm reuse) | `app.js`, new `confirm.js`, `tests/js/` | M | contracts (internal static) | Destructive send shows in-app card; guard still blocks fetch until second tap; JS suite green |
| `ux-model-switch-feedback` | Toast + streak accounting on model-switch failure | `app.js` | S | none | Non-OK `/pane/reply` from model switch toasts detail; JS test |
| `pwa-manifest-png` | Generate 192/512 maskable PNGs, manifest update, digest re-pin | `static/` icons, `manifest.webmanifest`, `tests/browser/test_karaoke_harness.py` | S | none | Manifest lists PNG any+maskable; installability check passes; digests re-pinned |
| `dialog-feedback-focused` | Server `DialogModel.feedback` + PWA disables options with cause | `dialogs/model.py`, adapters, `dialogs.js`/`app.js` | M | contracts others consume | Adapter fixture with focused feedback → PWA renders disabled buttons + cause; conformance suite green |
| `appjs-split-phase1` | Extract cockpit+herd+calls modules from app.js (no-bundler, `window.X` pattern) | `app.js`, new modules, digests | L | contracts (digests), regression | Behavior-preserving: JS suite + browser suite green with byte-stable labels; digests re-pinned |

## F. Task flows on a phone

Verdicts from code paths (live PAIRED flows per fichas 14-16 evidence; no browser driven, per contract).

| Task | Entry point | Steps | Verdict | Evidence |
|---|---|---|---|---|
| Monitor the herd | Header pane-picker → conv-sheet | Tap picker (or expand rail on wide) → grouped list (state → recency) → tap row selects+closes | OK | `app.js:989-995`, `:2641-2667`, `herd-group.js:37-44` |
| Answer a dialog | Blocked pane view | Banner/card shows options with descriptions → tap sends guarded answer; keypad fallback; unread + status cards | OK (missing focused-cause note) | `app.js:3842-3864`, `:2942-2951`; gap C(1) |
| Read terminal / history | Cockpit tabs | Terminal tab (live mirror, wrap/scroll tools), agent tab (reader + find + load-more) | OK | `index.html:4044-4075`, `history.js:128-142` |
| Quick reply / launcher | Operator dock under composer | Tap sends via verified reply path; presets post `{id}`; launchers arm→confirm | OK | `dock.js:3-13` |
| New / resume session | conv-sheet → Nueva sesión | Harness select → folder recents → title/task (destructive-guarded) → 🚀; resume list per harness | OK | `index.html:4278-4321`, `app.js:11335-11341` |
| Switch model | conv-sheet → "Cambiar modelo" | Sends picker command; picker card appears via modal poll | ROUGH (silent failure, B5; buried entry) | `app.js:10561-10701` |
| Stop / steer a turn | Composer | Stop: double-tap arm (~3 s), disabled without `can_stop`; Steer: hidden 600 ms hold | ROUGH (steer hidden, B2) | `app.js:2900-2918`, `:3046-3063` |
| Crew / remote panes | conv-sheet rows with host chip | Tap selects; REST proxies to owner; unreachable peers listed as header rows | OK (live two-machine stop/steer EXTERNAL) | `app.js:2531-2534`, `:2672-2679`; ficha 16 L14 |
| tmux/zellij panes | conv-sheet → Espacios | Space rows focus; unsupported mux explained, degradation to keypad+mirror | OK (code-level; live UNVERIFIED) | `app.js:1194-1221`, `:2942-2951` |
| Pair a device | 403 → auto-opens Ajustes; or ⚙ | Scroll past 8 rows → code+label+Emparejar | BROKEN on first-run phone (lead: y=890, footer overlap) | `pairing.js:238-310`, `index.html:4226-4229` |
| Push notifications | ⚙ → Avisos push | Enable → permission → subscribe; Probar reports reach; taps focus PWA (no deciding buttons) | OK (with SW-decision note) | `push.js:1-20`, `sw.js:26-46` |
| Offline use | — | Shell from SW cache, banner on offline, deep links resolve offline | OK | `sw.js:47-86`, `app.js:11494-11511` |

## G. Quick wins (each ≤ 1 day)

1. Picker lock/offline label derived from 403 detail (B1 core, without the backoff).
2. Toast on model-switch failure (B5).
3. i18n the 3 hardcoded toasts + files placeholder + settings values (B8).
4. Move `#pairing-box`/`#push-box` above the preference rows in Ajustes (B3, HTML-order + digest re-pin only).
5. One-line steer hint under the composer + require movement-free hold (B2 minimal).
6. CSS-only bump of secondary toolbars to ≥44 px targets (B7).
7. Diagnostics entry in Ajustes (B9) — long-press stays as shortcut.
8. Herd `cr-sub`: clipped last-turn excerpt when working/blocked (B6).
