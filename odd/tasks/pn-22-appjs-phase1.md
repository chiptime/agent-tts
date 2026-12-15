# PN-22 — Phase 1 of the `app.js` partition (cockpit, herd, calls)

Branch `refactor/pn-22-appjs-phase1` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-22-appjs` · Test runner: `node --test tests/js/` + `uv run --extra dev python -m pytest` (from `hosts/herdr/brain`, with the `_COMMON.md` isolation). Browser: `--browser-channel chrome`. Delivery strategy: `ask-on-risk` (default) — work-unit commits ONLY outside the operator's working window; today (Tue 2026-12-15) that means everything stays UNCOMMITTED until ≥19:00 CET.

## Specs

- **S0 — Extraction map first.** Before moving code, write in the milestone doc a map of what «cockpit», «herd» (the herd/sheet rendering that is not already `herd-group.js`) and «calls» (what is not already `calls.js`) own in `app.js`: function/state names with line ranges, the shared state each reads or writes, and the seams (which closures cross the boundary). Choose the three extractions so each module has a narrow, explicit interface (a `window.X` object with documented methods and an injected-dependencies `init`), never reaching into `app.js` locals. If the map shows a boundary that cannot be cut without a behaviour change, STOP and report `question`.
- **S1 — Three modules, no behaviour change.** Each of the three areas moves to its own module file under `static/` following the existing pattern; `app.js` keeps only thin glue. The rendered DOM, event wiring, network calls (URLs, bodies, order, timing), timers, storage keys, i18n keys and console output are identical to base.
- **S2 — Proven byte-stable.** (a) Every existing JS and browser harness passes UNCHANGED (no assertion weakened, no test deleted or skipped to make it pass; adjusting a test only for a moved import path is allowed and must be listed). (b) A differential harness renders the cockpit, the herd sheet and the calls view from the same fixtures on the base and on the candidate in real Chromium (390×844) and asserts identical DOM serialization and identical request sequence. (c) Mutation check: reverting each extraction fails at least one test.
- **S3 — Shell plumbing is complete.** Each new module is loaded before `app.js` by `index.html`, listed in `sw.js` `SHELL_ASSETS`, and its served ref is stamped. `server.py` is NOT yours: until the lead tells you PN-42 is in `main` (it adds a generic guard that fails on any bare script ref), keep your refs bare in your worktree; then rebase on `main` and add exactly one `_VERSIONED_REFS` entry per new module (additive tuple lines in `server.py`, nothing else) so that guard passes. Re-pin every changed served file in `tests/browser/test_karaoke_harness.py` (`EXPECTED_DIGESTS`; `sw.js` exempt). No new boot-time fetch.
- **S4 — Measured outcome and nothing else moves.** Record `app.js` line count and function count before/after. No feature, copy, CSS or contract change; the `es`/`en` dictionaries, the pairing guard, push, dock, palette, dialogs and every other module are untouched except for the call sites that now go through the new modules.

## Tasks

| ID | Spec | Status | Evidence |
|---|---|---|---|
| T0 | S0 | done | extraction map below (## S0) |
| T1 | S2a | done | base: JS 1093/0, unit/API 6047/2 skipped, browser 23/0 |
| T2 | S1,S2 | done | `cockpit.js` (Cockpit.createCockpit, 1728 ln) — JS 1093/0, browser 23/0 after the unit |
| T3 | S1,S2 | done | `herd-sheet.js` (HerdSheet.createHerdSheet, 968 ln) — JS 1093/0, browser 23/0 after the unit |
| T4 | S1,S2 | done | `call-engine.js` (CallEngine.createCallEngine, ~3975 ln) — JS 1093/0, browser 23/0 after the unit |
| T5 | S2b | done | `tests/browser/test_pn22_differential.py` 2 passed (base ≡ candidate: 5 DOM snapshots + request sequence, Chromium 390×844) |
| T6 | S2c | done | `tests/js/pn22-modules.test.js` 15 tests; mutation check 6/6 detected |
| T7 | S3 | done | index.html order, sw.js SHELL_ASSETS +3, pwa_static +3, EXPECTED_DIGESTS pinned (/ , /app.js, 3 modules) |
| T8 | S4 | done | app.js 12621→6551 lines, 398→236 fns; nothing else moved |
| T9 | docs | done | README «PWA shell modules» section; this doc; report sent |

## Log

- L1 (2026-12-15, dossier): «Read both fully, create `odd/tasks/pn-22-appjs-phase1.md` (header, `## Specs` quoting the S# verbatim, `## Tasks`, `## Log` with this dossier's task as L1) and execute with ODD and test-first (observed RED then GREEN then refactor where deterministic). Report which S# you covered.» Worktree base main @ 50c1efb; lane S (static/ mine alone; server.py NOT mine until lead says PN-42 in main — keep bare refs, rebase later for `_VERSIONED_REFS`). COMMIT WINDOW: Tue 10:15 now → NO commits until `date` ≥ 19:00; report done as «commit-ready, uncommitted (work window)». Browser harnesses with `--browser-channel chrome`. Never touch main checkout; no push/PR/merge/deploy; no `#call-btn` live calls.

## S0 — Extraction map (v1, computed from app.js @ 50c1efb, 12621 lines / 398 functions)

Method: mechanical declaration scan (`function`/`var` at 2-space indent, brace-matched ranges), a regex identifier-reference graph between the 874 top-level declarations, and per-cluster seam reports (OUT = cluster→app.js refs; IN = app.js→cluster call sites). The three new modules follow the established factory pattern (`createX(deps)` inside an IIFE, `module.exports` for `node --test`, `global.X = api` in the browser), loaded by `index.html` BEFORE `app.js`.

### Shared-state ownership (the key boundary decisions)

App.js KEEPS (read/write from everywhere; modules get getters/setters or object refs):
`selectedPane`, `lastEffectivePane`, `lastView`, `lastPending`, `lastPendingSignal`, `pendingBannerTapPane`, `sessionId`, `voiceTimeline`? (→ calls), `textMode` (→ calls), reader drawer infra (`readerHttp`, `reader`, `callReader`, `readerPane`, `readerSession`, `lastConversationData`, `readerNativeControl`), conversation turns (`buildTurnEl`, `addTurn`, `replaceLastUserTurn`, `showThinkingBubble`, `removeThinkingBubble`, `addAnnouncementTurn`, `addSystemTurn`, `attachReplay`, `speakText`, `updateGhost`), `showBanner`/`hideBanner`/`showMicNote`, `showToast`/`hideToast`/`toast`, `confirmCardFor`, `safeRender`/`markPollOk`/`markPollError`/`headerState`/`lockBackoff`, `renderStatus`/`renderPending` + ALL pane cards (composer, receipts, track, support, msg, permission, keys, holds, dialogs, wizard, steer), `pendingStore` + pending ledger + pending SHEET chrome (boot-wired to the events hub at load: `renderPendingSection(pendingStore.snapshot())` runs at line 8122 during IIFE eval — moving it would reorder boot; phase 2 material), mute trio (`muted`/`renderMute`/`muteBtn`), voice unlock + `announcer` (announcements arrive call-or-no-call), events hub (`openEvents`/`attachEvents`/`handleEventsMessage`), pairing (`pairingUI`/`withDeviceAuth`/`readFetch`/`writeFetch`/`maybeOfferPairing`), `fetchWithTimeout`, approval gate, sheets chrome (settings/pending/calls popup), model sheet, nueva sesión + retomar (pure blocks `@new-session-pure`, `@stop-pure`, `@header-state-pure`, `@lock-backoff-pure` STAY — their tests read app.js), theme boot, boot + S4 wiring, dock/palette/updates/status cards, `ttsEngine` (created at top level; callbacks lazily call call-engine through glue), `paintRunsInto` (shared painter: dialogs + mirror), `renderPill` is CALLS-owned.

### Module 1 — `cockpit.js` → `window.Cockpit` (~1354 lines moved, 117 decls)

Owns the cockpit VIEW: agent tabs, glance turn list, terminal mirror, workspace files, Historial tab, cockpit fullscreen, `mountReader` (the glance reader mount).
Line ranges moved: 4042-4043 (`lastScreenText`/`lastScreenSignature`), 5257-5273 (`renderScreen`), 5275-5343 (`AGENT_TABS`, `currentAgentTabId`, `agentTabById`, `applyAgentTab`, `selectAgentTab`, `agentTabKeydown`), 5344-6114 (workspace files: `filesTree`…`paintDiffChip`, `escapeHtml`, `highlightMatches`; `toggleHistoryFind`, `cockpitFullscreen`, `setCockpitFullscreen`, `toggleCockpitFullscreen`), 6115-6495 (Historial: `historyModel`…`growHistoryUpward`, `HISTORY_MORE_LABEL`, `HISTORY_BUSY_LABEL`, `HISTORY_TOP_THRESHOLD`, `effectivePaneForReads`), 6496-6655 (terminal: `lastMirrorSignature`, `firstMirrorPaint`, `mirrorTabVisible`, `refreshMirror`, `termNowrap`, `screenBacklog*`, `paintScreenBacklog`, `syncScreenBacklog`, `loadScreenBacklog`, `applyTerminalWrap`), 6656-6838 (glance: `glanceNeedsWipe`, `buildGlanceTurn`, `measureVerMas`, `renderGlanceLabel`, `renderGlance`), 1937-1965 (`mountReader`).
Elements moved in as deps: `agentView`, `glanceTurns`, `glanceEmpty`, `glanceLabel`, `tabModelTag`, `tabAgent`, `agentPanel`, `tabTerminal`, `terminalPanel`, `tabFiles`, `filesPanel`, `tabScreen`, `tabHistory`, `historyTurns`, `historyMore`, `historyEmpty`, `mirrorWrap`, `mirrorEmpty`, `mirrorScreen`, `termWrapToggle`, `termScrollBottom`, `historyFindToggle`, `historyFindClose`, `historyFindBar`, `cockpitFsToggle`, `cockpitFsExit`, `files*` (own lookups stay in app.js: the module receives the elements it uses).
OUT deps (42 names): `$`→replaced by injected elements, `t`, `readFetch`, `maybeOfferPairing`, `selectedPane`/`lastEffectivePane`/`lastView` getters, `lastHerd`/`herdRowMatches`/`agentDisplayName`/`formatContextWindow` (herd api, lazy getter), `syncGlanceReplay`/`prepareReaderControls`/`reader` (call-engine api/app), `attachReplay` (app), `paintRunsInto` (app), `safeRender` (app), `mermaidViewer` (app), `chip` (app element), `replyKeys` (app element), `TAB_KEY` const.
IN call sites (6 decls + top-level wiring): `selectAgent`, `renderHerd` (herd), `requestReaderSnapshot`, `renderView`, `refreshConversation`, `refreshState`, `paintDialogPreview` (app), I18N.subscribe (`paintHistoryFindCount`), boot wiring (tab listeners move INTO the module init: `selectAgentTab` wiring at 5310-5343 moves with it).

### Module 2 — `herd-sheet.js` → `window.HerdSheet` (~673 lines moved, 56 decls)

Owns the conversation sheet + adaptive rail + Espacios + herd rendering/selection.
Line ranges moved: 889-968 (rail pure model WITH `@rail-pure-start/end` markers — `rail.test.js` re-pointed at the new file, listed), 970-1138 (conv sheet: `setConvSheet`, `openConvSheet`, `closeConvSheet`; rail wiring: `railMq`, `railWide`, `railCollapsed`, `railGesture`, `railEvent`, `applyRailState`, `syncPickerAria`, `railCollapse`, `railExpand`, `onRailMqChange`), 1139-1314 (Espacios WITH `@spaces-pure-start/end`: `spacesSwitchModel`, `spModel`, `convSpacesEl`, `convSpacesBody`, `ensureSpacesSection`, `renderSpaces`, `renderSpaceRow`, `focusSpace`, `refreshSpaces`) + `refreshHerd` (6887-6908) + 2500-2922 (herd: `effectiveSelected`, `lastHerd`, `herdKnown`, `lastPeers`, `agentDisplayName`, `agentWorkspaceSub`, `agentHarnessLabel`, `formatContextNumber`, `formatContextWindow`, `AGENT_STATUS_TEXT`, `displayStatus`, `paneRowId`, `herdRowMatches`, `herdEntry`, `renderHerd`, `selectAgent`, `applyVoiceSwitch`, `blockedAgents` (2940-2946)).
Elements: `convSheet`, `convBackdrop`, `convCloseBtn`, `convNewBtn`, `convList`, `herdNote`, `panePicker`, `panePickerLabel`, `panePickerSub`.
OUT deps (38): `t`, `showToast`, `withDeviceAuth`, `maybeOfferPairing`, `readFetch`, `safeRender`, `refreshState`, `refreshView`, `refreshConversation`, `modelSwitchPoll`, `refreshModelSwitchOffer`, `refreshOperatorDock`, `renderPending`, `headerState`, `publishPaneSelection`, `readerSync` (call-engine api), `refreshMirror`/`syncScreenBacklog`/`historyFollowPane`/`glanceNeedsWipe` setter/`lastScreenText` setter/`historyPaneChanged`/`currentAgentTabId`/`refreshWorkspaceFiles`/`renderGlanceLabel` (cockpit api), `selectedPane` getter+setter, `PANE_KEY` const, `convSheetOpen` (own state), `$`→elements.
IN call sites (19 + wiring): `renderGlanceLabel`, `renderPending` (`herdEntry`/`blockedAgents`), `refreshPermission`, `renderPermission`, `refreshOperatorDock`, `sendPermission`, `refreshHerd` glue removed (moves in), `refreshModelSwitchOffer`, `renderStatus`, `filesFetchSeq`/`workspaceFilesQuery` (cockpit reads `lastEffectivePane` via app getter — fine), `HISTORY_TOP_THRESHOLD`/`effectivePaneForReads` (cockpit deps), `renderView`, approval (`applyVoiceSwitch`), `modelSwitchPoll`, `openNewSheet`, SW message handler (boot: `lastHerd` getter + `herdEntry`), `deepLinkPane` boot (`selectAgent`), I18N.subscribe (`renderHerd`).

### Module 3 — `call-engine.js` → `window.CallEngine` (~2505 lines moved, 249 decls)

Owns the LIVE call: call state machine + pill/interim strip render, drawer (open/close, NOT the popstate handler), timer, wake lock, audio playback queue + karaoke controller + speech/segment players + glance replay-selection state, voice engines (browser SR / servidor / live), barge-in monitor, ask pipeline, voice diagnostics overlay, consult UI wrapper, call button/pause/engine-toggle wiring, text fallback wiring, `initSpeech`, `buildMeterCells`.
Line ranges moved: 220-426 (voice state: `SR`…`LIVE_VOICE_OPTIONS` incl. `voiceTimelinePush`, all `live*` vars), 647-774 (`callState`, `inCall`, `callStartedAt`, `timerTick`, `utteranceStartedAt`, `lastElapsedShown`, `wakeLock`, `METER_CELLS`, `meterLit`, `PILL_TEXT`, `setCallState`, `renderPill`, `renderInterimStrip`, `resetInterimContent`), 776-807 (`focusAfterDrawerClose`, `openDrawer`, `closeDrawer` — the popstate handler at 808-850 STAYS in app.js), 1424-1456 (`startCallTimer`, `stopCallTimer`, `requestWakeLock`, `releaseWakeLock`), 1715-1920 (replay-selection cluster: `glanceReplay`, `glanceTap`, `glanceIntentGeneration`, `readerNativeControl`, `cancelGlanceTap`, `clearGlanceSelection`, `prepareReaderControls`, `glanceReplayTurn`, `pressReaderAnchors`, `syncGlanceReplay`, `selectGlanceReplay`, `readerControl`, `readerNativeOperation`, `playReaderWithBrowser`, `glancePress`, `glanceSuppressed`, glance press wiring, `readerSync` — EXCEPT 1921-1935 `requestReaderSnapshot` STAYS), 2485-2498 (`enterTextMode`), 6951-7579 (audio playback: `audioQueue`…`onAudioError`, `speechCtl`, `segmentPlayer`, `karaokeCtl`, `mainKaraokeTurn`, `ownedReplayTurn`, `enqueueAudio`, `pumpAudio`, `stopAudio`), 7595-7685 (voice diag: `diagTimer`, `renderVoiceDiag`, `openDiag`, press glue), 7749-7767 (`consultUI`), 8492-8494 (`micBaseState`), 8804-10964 (`afterAnswer`, `askAbort`, `earlyAsk*`, `handBackToThinking`, `ask`, `teardownRecognition`, `routeUtterance`, `dispatchUtterance`, browser gate, `recognitionLang`, browser listening, server engine, barge-in, live engine, `startListening`/`stopListening`), 10966-11231 (call buttons + `resumeCall` + `renderVoiceEngine` + text fallback + `initSpeech`), 12194-12198 (`buildMeterCells`).
Elements: `callBtn`, `pauseBtn`, `stopBtn`, `player`, `interimTextEl`, `recMeterEl`, `recElapsedEl`, `stripStatusEl`, `meterCellsEl`, `bannerEl`? NO — banner helpers stay app-side (deps), `statePill`, `pillMain`, `pillSub`, `drawer`, `drawerCloseBtn`, `callTimerEl`, `dPendingEl`? (renderPill refs? check at move), `voiceEngineBtn`, `diagPanel`, `diagText`, `diagStatus`, `callTestStreamBtn`, `fallbackForm`, `textInput`, `consultPanel`, `callConsultIndicator`, `muteBtn`? NO (stays), `glanceTurns` (element, shared), `toastEl`? NO.
OUT deps (54): `t`, `showBanner`/`hideBanner`/`showMicNote`/`showToast`/`hideToast`, `resolve`, `approvalFlow` (object), `renderApprovalCard`, `muted`, `reader` (object), `karaokeTurnSequence` accessors, `ttsEngine` (object), `conv` (element), `removeThinkingBubble`, `showThinkingBubble`, `addAnnouncementTurn`, `announcer` (object), `callsUI` (object), `refreshState`, `liveContextBarrier`, `markCallIntent`/`clearCallIntent`, `interruptedFromReload` accessors, `openEvents`, `readFetch`, `withDeviceAuth`, `pairingUI`, `fetchWithTimeout`, `speakText` (replayDrawerSuffix refs it), elements listed above.
IN call sites (30 + top-level wiring): `ttsEngine` config callbacks, `approvalSetState`, `refreshConversation`, `requestReaderSnapshot`, `openPendingSheet`, `mountReader`, `mountCallReader`, `activateDrawerReader`, `announcer` config, `handleEventsMessage`, the 1s tick (`pumpAudio`, mic watchdog), `approvalWasCreate`/`approvalFlow` config, `buildApprovalCard`, `openNewSheet`, popstate handler (`drawerOpen` accessor + `drawer` element), I18N.subscribe (`renderPill`, `renderVoiceEngine`, `renderMute`? no), boot (`initSpeech`, `buildMeterCells`, interrupted pill `renderPill`).
Boot-order: modules are created by app.js glue just BEFORE the boot section (12192): CallEngine → Cockpit (gets `CallEngine` api) → HerdSheet (gets both). All cross-module refs at earlier top-level statements are lazy callbacks (never fire before boot).

### app.js after phase 1 (~8100 lines expected)

Elements/state consts, `servedBuild`, `t`, theme boot, session/shared context (507-646 incl. `applySharedContext`, `adoptCallContext`, deep links, call intent), header/diagnostics pure blocks, reader drawer infra + conversation turns + drawer-reader, replay glue remnants (`requestReaderSnapshot`, `mountReader`→cockpit — moved), status/pending/pane cards + dialogs + wizard + steer, cockpit/elements, model sheet, nueva sesión/retomar pure blocks, polling glue (`renderView`, `refreshView`, `refreshConversation`, `refreshState`, `startStatePolling`, `refreshHolds`, `refreshPermission`, `refreshTracks`, `refreshModelSwitchOffer`), events hub + pairing + fetch helpers, approval gate + `ttsEngine`, mute/unlock/announcer, pendingStore + pending sheet + ledger, toast, sheets chrome, boot + S4 wiring (settings/updates/dock/palette/SW registration), and THREE module-creation glue blocks.

### Test adjustments required (listed per S2a — path moves only, no assertion edits)

- `tests/js/rail.test.js`: reads `app.js` → `herd-sheet.js` (rail pure block moved).
- `tests/js/spaces-switch.test.js`: reads `app.js` → `herd-sheet.js` (`@spaces-pure` block + `focusSpace` region asserts; the readFetch/fetch-URL asserts reference `focusSpace` which moves — same file).
- `tests/js/crew-herd-wiring.test.js`: `fnBody(appSrc, …)` targets (`refreshHerd`, `renderHerd`, `herdEntry`, `herdRowMatches`, `effectiveSelected`, `paneRowId`) all move → read `herd-sheet.js`.
- `tests/js/speech.test.js`: ask region + stopAudio/onAudioEnded/handlePlayFailure/segmentPlayer regions move → read `call-engine.js` for those regions (the openEvents/pendingStore regions stay in app.js — split reads).
- `tests/js/announce-wiring.test.js`: pumpAudio region moves → read `call-engine.js` for region 1; «announcements over SSE» section stays in app.js.
- `tests/js/agent-tabs-wiring.test.js`: asserts `$("tab-agent")` etc. in app.js → read `cockpit.js`.
- Browser: `tests/browser/pwa_static.py` += the three new files; `test_karaoke_harness.py` EXPECTED_DIGESTS += 3 new + re-pin `/` + `/app.js`.
- Unchanged (verified): `pending-wiring`, `pending`, `call-reader-wiring`, `model-picker-search-wiring`, `new-session`, `stop-dialog`, `header-state`, `lock-backoff`, `pn05-i18n`, `palette-wiring`, `push-deeplink-wiring`, `header-new-dedup` (their markers stay in app.js).

### Risks / open points (resolved in-map)

- `renderPill`'s `resolve` refs: `Promise.resolve()` excluded from the seam counters by tokenizer; real `resolve` (theme) refs verified at move time.
- `karaokeTurnSequence` is mutated by both sides (`mountMainKaraoke` app-side, `selectGlanceReplay` engine-side) → accessor pair injected into CallEngine.
- The differential harness (S2b) needs bootable fixtures for cockpit + herd sheet + calls view on base and candidate — one harness file, two static roots (base via `git show 50c1efb:...` into a temp dir OUTSIDE the worktree).
- server.py `_VERSIONED_REFS` additions are deferred until the lead confirms PN-42 is in main (S3 keeps bare refs until then).

## Progress notes (per task — keep appended, newest last)

- T1 DONE (2026-12-15 ~10:26). BASE baselines, all with the `_COMMON.md` isolation sandbox under `/tmp/pn22.*` (created+removed in the same invocation):
  - `node --test tests/js/`: **1093 passed, 0 failed** (3.1 s).
  - `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: **6047 passed, 2 skipped** (183 s).
  - `uv run --extra dev python -m pytest tests/browser/test_karaoke_harness.py tests/browser/test_sw_offline.py tests/browser/test_adaptive_layout.py --browser-channel chrome -q`: **23 passed** (17 s).

  - Driver: `/tmp/opencode/extract.mjs` + `/tmp/opencode/spec-cockpit.json` (idempotent: reads pristine base copy `/tmp/opencode/appjs-base.js`, app writes disabled after first run — regenerate module only with `appWrite:false`).
  - app.js: 12621 → 11084 lines (before herd extraction); module creation block + 12 same-name glue fns inserted before `/* boot */`; 4 seam rewrites (selectAgent ×3 → `CockpitUI.*Set/Get`, Escape handler → `CockpitUI.cockpitFullscreenGet()`).
  - Module owns its element lookups (extraSetup mirrors the monolith's element block byte-for-byte — INCLUDING the quirks: `tabHistory = $("tab-agent")`, `historyPanel = $("agent-panel")`, `tabScreen = tabTerminal` aliases). Test `agent-tabs-wiring.test.js` asserts `$("tab-agent")` presence — that's why lookups moved INTO the module.
  - S3 plumbing done early for cockpit.js: index.html `<script src="/cockpit.js">` before app.js; sw.js SHELL_ASSETS + `/cockpit.js` (list only); `tests/browser/pwa_static.py` + cockpit.js; EXPECTED_DIGESTS: `/` + `/app.js` + `/cockpit.js` re-pinned (re-hash after EVERY later app.js edit — the pin went stale twice).
  - Observed: `node --test tests/js/` 1093/1093 (after re-pointing agent-tabs-wiring read to cockpit.js — the ONLY test edit, path only); browser `test_adaptive_layout.py + test_sw_offline.py + test_karaoke_harness.py` 23/23.
  - Debug lessons: boot errors surface as pageerror; swallowed render errors land in `#diag-status` via safeRender/markPollError (NOT #diag-text). Missing module element → `X is not defined` swallowed by safeRender, view stays hidden.
  - spec `/tmp/opencode/spec-herd.json`; ranges recomputed against the CURRENT file by anchors (the driver is positional — NEVER rerun with base line numbers; snapshot app.js before every driver run: current snapshot `/tmp/opencode/appjs-pre-herd2.js`).
  - Module owns: conv sheet + rail (with @rail-pure markers) + Espacios (with @spaces-pure) + herd render/selection + refreshHerd + blockedAgents + `convSheetOpen` + `lastHerd`/`lastPeers`/`herdKnown` + own element lookups (convSheet/convBackdrop/convCloseBtn/convList/herdNote).
  - Ownership correction: the base decl block (lastHerd…lastEffectivePane) sat inside the moved range — 8 app-owned decls (lastPending, lastPendingSignal, lastView, pendingBannerTapPane, permissionPane, permissionRequest, permissionBlocked, lastEffectivePane) were RE-HOMED to app.js (near selectedPane) and the module got a pointer comment instead.
  - app.js: HerdSheetUI creation block + glue (renderHerd, selectAgent, applyVoiceSwitch, refreshHerd, blockedAgents, herdEntry, herdRowMatches, agentDisplayName, setConvSheet, closeConvSheet); CockpitUI block's herd closures now read HerdSheetUI getters; staying rewrites: popstate/Escape/new-sheet-handover convSheetOpen → HerdSheetUI accessors; subscribe `renderHerd(HerdSheetUI.lastHerdGet(), …)`; refreshOperatorDock `herdRows` local + glue; SW handler getter.
  - selectAgent in the module: the three interim `CockpitUI.*` lines (from the cockpit-phase rewrites) became dep calls (`glanceNeedsWipeSet(true)`, `lastScreenTextSet(null)`, `currentAgentTabIdGet()`).
  - Test adjustments (listed): rail.test.js → herd-sheet.js; spaces-switch.test.js → herd-sheet.js; crew-herd-wiring.test.js → herd-sheet.js (pure path); push-deeplink-wiring.test.js ONE needle adapted to the accessor shape (`if (!HerdSheetUI.lastHerdGet().length || herdEntry(target)) selectAgent(target);`) — same strictness, forced by the seam, NOT a weakening.
  - S3 plumbing for herd-sheet.js: index.html tag, sw.js SHELL_ASSETS, pwa_static.py, EXPECTED_DIGESTS `/` + `/app.js` + `/herd-sheet.js` (re-hashed after every byte change — stale twice more).
  - Observed: `node --test tests/js/` **1093/1093**; browser karaoke+adaptive+sw_offline **23/23**.
  - **Driver bug found + fixed**: `readMap`/`writeMap` were plain objects → `readMap["hasOwnProperty"]` resolved to the inherited Object.prototype method → bare `hasOwnProperty/toString/constructor/…` identifiers in moved chunks were "rewritten" to their stringified method. Driver now uses `Map` + `.has()/.get()`. cockpit.js and herd-sheet.js were REGENERATED byte-identical (digests `014d8d1a…` / `f3155ba5…` unchanged) — never corrupted.
  - Spec `/tmp/opencode/spec-calls.json` (ranges against pre-calls lines). Known defect: audio range `[4480,5113]` OVERLAPS pill range `[5109,5124]` → audio must end at **5108**. Other ranges verified balanced: `[219,425] [662,790] [792,823] [1006,1015] [1016,1048] [1311,1511] [2048,2061] [5126,5213] [5278,5295] [6021,6023] [6331,6586] [6587,8493] [8495,8737] [8739,8760] [9827,9831]`.
  - Driver fixes this phase: Object.prototype pollution (Map lookups), object-literal-key skip, `preRewrites` hook (used for `(++karaokeTurnSequence)` → `deps.karaokeTurnSeqInc()` and for the sheet-flag pointer comment).
  - Ownership: `sessionId` is ENGINE-owned (seeded from app's load-time value via `sessionId: sessionId`; app reads/writes through `sessionIdGet/sessionIdSet`) — keeps `speechCtl.begin(sessionId)` needles in speech.test.js byte-unchanged. `settingsOpen`/`pendingSheetOpen` re-homed to app (sheet flags). `interruptedFromReload`, `karaokeTurnSequence`, `pollUnreachable`, `selectedPane`, `serverStreamsAsk` stay app-owned (engine uses accessor closures).
  - app.js: CallEngineUI creation FIRST (before CockpitUI), 25 same-name glue fns, cockpit/herd deps now take `CallEngineUI.*` directly (syncGlanceReplay, prepareReaderControls, readerSync); staying-side getters for ttsEngine config, approvalSetState, 1s-tick watchdog, approval card guards, popstate drawer branch, visibilitychange, announcer.isInCall, mountCallReader (karaokeCtl), drawerReaderControl (readerNativeControl), handleEventsMessage (consultUI getter).
  - Test adjustments (listed): `speech.test.js` (ask/audio regions → call-engine.js; openEvents/pendingStore stay app.js), `announce-wiring.test.js` (pumpAudio/player-listener regions → call-engine.js; SSE section stays app.js), `header-new-dedup.test.js` (#call-new slice → call-engine.js; #conv-new wiring stays app.js), `push-deeplink-wiring.test.js` ONE more needle: `recoverGate(gateId, CallEngineUI.sessionIdGet())` (same strictness, forced by the sessionId seam).
  - S3 plumbing: index.html `/call-engine.js` FIRST, then `/cockpit.js`, `/herd-sheet.js`; sw.js SHELL_ASSETS lists all three; pwa_static.py all three; EXPECTED_DIGESTS `/`, `/app.js`, `/call-engine.js` re-pinned (cockpit/herd digests unchanged).
  - Observed: `node --test tests/js/` **1093/1093**; browser karaoke+adaptive+sw_offline **23/23** (18.9 s; one earlier batch showed 3 transient teardown errors under browser contention — reran clean twice).
  - Mutation check (S2c), each run with the file/tag restored in the SAME invocation (index.html restored byte-identical, digest `4ad765d7…`):
    - A. module FILE deleted → `node --test tests/js/`: cockpit.js → 4 fail; herd-sheet.js → 6 fail; call-engine.js → 5 fail.
    - B. `<script>` tag removed → browser boot (`test_karaoke_harness.py::test_real_app_with_isolated_media`, asserts no page_errors): FAILS for each of the three (module global undefined → app.js boot throws).
  - 6 mutations, 6 detections.

## Final status (2026-12-15 ~12:40) — per S#

- **S0 — done.** Extraction map above (v1 + the ownership corrections recorded in the progress notes: the base decl block that rode the herd range, the sheet flags that rode the call-state block, `sessionId` engine-owned).
- **S1 — done.** Three modules under `static/` following the existing `window.X` factory pattern (`createX(deps)` + `module.exports`), created by `app.js` before boot with injected deps; `app.js` keeps same-name glue only (48 forwards) + the pane cards/events/pairing/approval/new-session glue that was never in scope. The differential harness proves DOM + request-sequence identity.
- **S2 — done.** (a) every existing JS and browser harness passes; 9 test files adjusted for moved import paths (listed below), 2 needles adapted (same strictness, forced by seams). (b) `tests/browser/test_pn22_differential.py` green. (c) mutation check 6/6.
- **S3 — done, except the deferred server.py part.** index.html loads `call-engine.js` → `cockpit.js` → `herd-sheet.js` → … → `app.js`; `sw.js` SHELL_ASSETS lists the three; `tests/browser/pwa_static.py` lists the three; `EXPECTED_DIGESTS` pins `/`, `/app.js`, `/cockpit.js`, `/herd-sheet.js`, `/call-engine.js`. Refs are BARE (PN-42 not in main yet): when the lead confirms, rebase on `main` and add exactly one `_VERSIONED_REFS` tuple line per new module (additive, nothing else). No new boot-time fetch.
- **S4 — done.** `app.js` 12621 → 6551 lines, 398 → 236 functions. No feature/copy/CSS/contract change: i18n dictionaries, pairing, push, dock, palette, dialogs untouched (dialogs/pairing/push/palette/dock files not modified at all).

## Test adjustments (S2a — every one listed)

Path moves only (the read now targets the module that holds the moved code; assertions untouched):
1. `tests/js/agent-tabs-wiring.test.js` → reads `cockpit.js`.
2. `tests/js/rail.test.js` → reads `herd-sheet.js` (`@rail-pure` block).
3. `tests/js/spaces-switch.test.js` → reads `herd-sheet.js` (`@spaces-pure` block + `focusSpace` asserts).
4. `tests/js/crew-herd-wiring.test.js` → reads `herd-sheet.js` (all `fnBody` targets moved).
5. `tests/js/speech.test.js` → ask/audio/segmentPlayer/endCall regions read `call-engine.js`; `openEvents`/`pendingStore` regions still read `app.js`.
6. `tests/js/announce-wiring.test.js` → pumpAudio/player-listener/handlePlayFailure regions read `call-engine.js`; the «announcements over SSE» section still reads `app.js`.
7. `tests/js/header-new-dedup.test.js` → the `#call-new` slice reads `call-engine.js`; the `#conv-new` wiring still reads `app.js`.

Needle adaptations (same strictness — exact-string asserts over the equivalent accessor form; forced by a seam, not weakenings):
8. `tests/js/push-deeplink-wiring.test.js`: SW handler needle → `if (!HerdSheetUI.lastHerdGet().length || herdEntry(target)) selectAgent(target);` (`lastHerd` is herd-sheet state).
9. `tests/js/push-deeplink-wiring.test.js`: boot needle → `recoverGate(gateId, CallEngineUI.sessionIdGet())` (`sessionId` is engine-owned so `speechCtl.begin(sessionId)` in the ask region stays byte-identical).

New tests: `tests/js/pn22-modules.test.js` (15), `tests/browser/test_pn22_differential.py` (2).

## Verification (final candidate, from `hosts/herdr/brain`, `_COMMON.md` isolation sandbox `/tmp/pn22.*`, created+removed per invocation)

- `node --test tests/js/`: **1108 passed, 0 failed** (1093 base + 15 new).
- `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: **6047 passed, 2 skipped** (= base).
- `uv run --extra dev python -m pytest tests/browser --browser-channel chrome -q` (own process): **636 passed, 6 skipped in 1389 s** (includes the differential harness).
- `uv run --extra dev python -m pytest tests/browser/test_karaoke_harness.py tests/browser/test_adaptive_layout.py tests/browser/test_sw_offline.py --browser-channel chrome -q`: **23 passed** (per extraction, after each unit).
- Mutation check: file deleted → `node --test`: cockpit 4 fail / herd-sheet 6 fail / call-engine 5 fail; `<script>` tag removed → `test_karaoke_harness.py::test_real_app_with_isolated_media` fails (page_errors) for each module. Files restored byte-identical in the same invocations (index.html digest `4ad765d7…` unchanged).
- `node --check` on app.js + the three modules after every regeneration.

## Known gaps / notes for the lead

- `server.py` `_VERSIONED_REFS`: deferred until PN-42 is in `main` (S3 instruction); refs are bare now.
- The three modules carry NO `_VERSIONED_REFS` stamp until then (same mixed-shell exposure the base has for any bare ref — unchanged from base behaviour because the server stamps only listed refs).
- Phase-1 boundary (deliberate, documented in the map): pane cards (composer/receipts/track/support/msg/permission/keys/holds/dialogs/wizard/steer), the pending ledger + pending sheet (boot-wired at the old line 8122), events hub, pairing, approval gate, model sheet, new-session/retomar sheets stay in `app.js` (~6551 lines).
- Module wiring that was top-level in the monolith (listeners, `applyAgentTab` restore, `applyRailState()`) now runs at module creation, still synchronously before boot and before any fetch — proven byte-stable by the differential harness.
- One earlier full-browser attempt hit a real seam bug the focused gates missed (`prepareReaderControls`/`syncGlanceReplay` missing from the engine api → drawer reader tap threw); fixed and covered by the full suite.
- Verifier: **pending** (the lead dispatches the independent verifier; per the brief this milestone requires one — Risk item 3 + 6).

## Scratch paths (outside the worktree; safe to delete)

`/tmp/opencode/` (driver `extract.mjs`, specs `spec-cockpit.json`/`spec-herd.json`/`spec-calls.json`, `apply-calls-app.mjs`, `calls-creation-block.js`, snapshots `appjs-base.js`/`appjs-pre-herd2.js`/`appjs-pre-calls.js`, decl scans, `swprobe.py`); `/tmp/pn22.*` sandboxes were removed by their traps; pytest temp dirs under `/tmp/pytest-of-bruno/` (base-static materialisations). Nothing inside the worktree.

## Signed check

- **Date:** 2026-12-15 12:40 CET (Tuesday — operator working window: NOTHING committed; `date` re-checked before every would-be commit).
- **Files/Commits:** uncommitted on `refactor/pn-22-appjs-phase1` (base `50c1efb`): modified `hosts/herdr/brain/src/herdr_brain/static/{app.js,index.html,sw.js}`, `hosts/herdr/brain/tests/browser/{pwa_static.py,test_karaoke_harness.py}`, `hosts/herdr/brain/tests/js/{agent-tabs-wiring,announce-wiring,crew-herd-wiring,header-new-dedup,push-deeplink-wiring,rail,spaces-switch,speech}.test.js`, `hosts/herdr/brain/README.md`; new `static/{call-engine.js,cockpit.js,herd-sheet.js}`, `tests/js/pn22-modules.test.js`, `tests/browser/test_pn22_differential.py`, this doc. Planned work-unit commits (outside the window): (1) `refactor(brain): extract cockpit view into cockpit.js`, (2) `refactor(brain): extract the conversation sheet into herd-sheet.js`, (3) `refactor(brain): extract the live call engine into call-engine.js`, (4) `test(brain): PN-22 differential harness + module contracts` (+ docs). Conventional Commits, no AI attribution.
- **Verification:** JS 1108/0 · unit/API 6047 passed 2 skipped · full browser 636 passed 6 skipped · differential base≡candidate · mutations 6/6.
- **Status/Blockers:** commit-ready, UNCOMMITTED (work window). Blocker for full S3: PN-42 not in `main` yet (bare refs by instruction). Independent verifier pending.

## Addendum — lead go for the pending items (2026-12-15 12:44 CET)

- **Rebase onto main**: `git stash push -u` → `git merge --ff-only main` (50c1efb → **76178e5**, 9 commits: PN-42, PN-15, PN-11b…) → `git stash pop`: NO conflicts (main touched only README.md @1334 and `test_wizard_stepper.py` in my surfaces; no `static/` change → the 23-minute full browser run on the pre-merge tree still stands).
- **S3 server.py (now complete)**: 3 additive `_VERSIONED_REFS` tuples (`/call-engine.js`, `/cockpit.js`, `/herd-sheet.js`, same shape as `/dock.js`, +8 lines incl. the comment) — `tests/test_server.py`: **115 passed**, including the PN-42 guard `test_index_stamps_every_local_ref_from_source`. Script order untouched (stamp = string replacement).
- **Seam-completeness check (the class that bit this milestone)**: 2 new tests in `tests/js/pn22-modules.test.js` — every `CallEngineUI./CockpitUI./HerdSheetUI.` member referenced by app.js or another module must be in that module's returned API, and every `window.<Module>.<member>` use must name the exported factory. Proven: removing `prepareReaderControls` from the engine api → the test fails naming `CallEngineUI.prepareReaderControls`; restored → green.
- **Commits** (operator lifted the window for integrations; Conventional Commits, no attribution):
  - `bd5cb31` refactor(brain): partition app.js into call-engine, cockpit and herd-sheet modules (JS 1093/0 at this tree: the 9 re-pointed suites + shell plumbing + digest pins).
  - `8e3cc78` fix(brain): stamp the three app.js partition modules with the build (server.py only; test_server.py 115/0).
  - this commit: test(brain)+docs — `tests/js/pn22-modules.test.js`, `tests/browser/test_pn22_differential.py`, README «PWA shell modules», this doc.
  - Final HEAD gates: see the report (JS 1110/0, test_server 115/0, differential + karaoke digest + palette/push/sw_offline harnesses, unit/API suite once).
- **Final HEAD gates (re-run after the commits, from `hosts/herdr/brain`, `_COMMON.md` isolation, `--browser-channel chrome`)**:
  - `node --test tests/js/`: **1110 passed, 0 failed**.
  - `uv run --extra dev python -m pytest tests/test_server.py -q`: **115 passed** (PN-42 guard included).
  - `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: **6111 passed, 2 skipped** (6047 base + the suites main gained with PN-42/PN-15/PN-11b).
  - Browser, one process each: `test_pn22_differential.py` 2 passed · `test_karaoke_harness.py` 12 passed · `test_command_palette.py` 10 passed · `test_push_card.py` 11 passed · `test_push_gate_deeplink.py` 3 passed · `test_sw_offline.py` 1 passed.
  - Full browser suite NOT re-run after the merge: main @ 76178e5 changed no `static/` file and no code changed after the 636-passed run except the server.py stamping (covered by test_server.py) and tests/docs.
