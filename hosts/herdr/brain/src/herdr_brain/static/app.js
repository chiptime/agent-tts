"use strict";

/* herdr-brain PWA: continuous hands-free call over a cockpit-first layout.
 *
 * Layout (PRD call-drawer-redesign + conversation-sheet redesign):
 * - BASE SCREEN = agent cockpit: ONE body with TWO tabs (vista del
 *   agente / pantalla). The agent tab holds the glance turn list (fed by
 *   GET /conversation) with real scroll + "ver más" inline expansion; the
 *   pantalla tab holds the terminal preview (fed by /view) with real
 *   scroll. Exactly one is shown at a time (the choice persists). Agent /
 *   conversation selection lives in the CONVERSATION SHEET, opened from
 *   the header picker trigger (the old #herd-strip chips are gone).
 * - THE CALL = bottom drawer anchored above the footer: auto-opens on
 *   call start, closes without hanging up, reopens from the state pill.
 *   Engine-dependent interim strip (navegador: live text; servidor:
 *   recording dot + VAD level meter + utterance timer — never fake text).
 *
 * Call state machine: idle -> listening -> thinking -> speaking -> listening…
 * - ONE recognition lifecycle per listening session (continuous=true) with
 *   SELF-ENDPOINTING (static/endpointing.js): dispatch on isFinal or on a
 *   grown silence window (1200ms base, 2500ms ceiling) after the last
 *   transcript change — natural pauses keep one turn and long speech is
 *   never cut mid-word; only a pathological never-quiet utterance closes
 *   at the announced 10-minute bound. No mic during /ask or TTS.
 * - Announcements arrive over SSE and queue behind any in-flight audio.
 * - Every poll render is KEYED (FR10): conversation sheet rows and glance
 *   turns are updated in place per id/content, so the 5s poll never
 *   swallows taps, resets scroll. One render error never
 *   kills the loop and every surface has a Spanish empty/error state.
 * User-facing strings are Spanish on purpose (single Spanish-speaking owner).
 */

(function () {
  var $ = function (id) { return document.getElementById(id); };

  /* The build stamp THIS app.js was served with (?v=<build>); the footer
   * is the fallback for an unstamped dev shell. The live diag reports it
   * so a stale cached shell is visible in the journal instead of guessed. */
  var servedBuild = (function () {
    var src = "";
    try { src = (document.currentScript && document.currentScript.src) || ""; } catch (err) {}
    var match = /[?&]v=([A-Za-z0-9._\-]+)/.exec(src);
    if (match && match[1]) return match[1];
    var el = document.getElementById("app-version");
    var text = el ? String(el.textContent || "").replace(/^v/, "") : "";
    return text || "dev";
  })();

  /* S4 i18n: es is the source locale (the default boot is
   * byte-identical to the pre-i18n UI); a missing runtime falls back
   * to the KEY so a broken load is loud, never silently Spanish in
   * English mode. Agent/server text (titles, excerpts, receipts)
   * never passes through t(). */
  var t = window.I18N && typeof window.I18N.t === "function"
    ? window.I18N.t
    : function (key) { return key; };
  var callBtn = $("call-btn");
  var pauseBtn = $("pause-btn");
  var stopBtn = $("stop-audio");
  var conv = $("conversation");
  var interimTextEl = $("interim-text");
  var recMeterEl = $("rec-meter");
  var recElapsedEl = $("rec-elapsed");
  var stripStatusEl = $("strip-status");
  var meterCellsEl = $("meter-cells");
  var bannerEl = $("banner");
  var micNote = $("mic-note");
  var player = $("player");
  var chip = $("status-chip");
  var panePicker = $("pane-picker");
  var panePickerLabel = $("pane-picker-label");
  var panePickerSub = $("pane-picker-sub");
  var fallbackForm = $("text-fallback");
  var textInput = $("text-input");
  var statePill = $("state-pill");
  var pillMain = $("pill-main");
  var pillSub = $("pill-sub");
  var agentView = $("agent-view");
  var pendingBanner = $("pending-banner");
  var replyForm = $("pane-reply");
  var replyInput = $("pane-reply-input");
  var replySend = $("pane-reply-send");
  var replyKeys = $("pane-reply-keys");
  var keysPad = $("pane-keys");
  var keysHint = $("pane-keys-hint");
  var keysDialog = $("pane-keys-dialog");
  var dialogButtonsBox = $("dialog-buttons");
  var dialogUnreadCard = $("dialog-unread");
  var dialogStatusLabel = $("dialog-status");
  var replyForm = $("pane-reply");
  var replyInput = $("pane-reply-input");
  var replySend = $("pane-reply-send");
  var replyKeys = $("pane-reply-keys");
  /* Verified send (S12): the receipt card + the Stop button. */
  var receiptCard = $("pane-receipt");
  var receiptLabel = $("pane-receipt-label");
  var receiptDetail = $("pane-receipt-detail");
  var receiptActions = $("pane-receipt-actions");
  var receiptSubmitBtn = $("pane-receipt-submit");
  var receiptDiscardBtn = $("pane-receipt-discard");
  var paneStopBtn = $("pane-stop");
  /* Send tracking (parity-f7g S5): the tracker card + its dismiss. */
  var trackCard = $("pane-track");
  var trackStateEl = $("pane-track-state");
  var trackElapsedEl = $("pane-track-elapsed");
  var trackDismissBtn = $("pane-track-dismiss");
  /* Support report offer (POST-13B): the 3-failure streak card + its
   * on-demand modal. */
  var supportCard = $("pane-support-report");
  var supportFailsEl = $("pane-support-fails");
  var supportPrepareBtn = $("pane-support-prepare");
  var supportDiscardBtn = $("pane-support-discard");
  var supportBackdrop = $("support-report-backdrop");
  var supportModal = $("support-report-modal");
  var supportWarningEl = $("support-report-warning");
  var supportMetaEl = $("support-report-meta-text");
  var supportTextEl = $("support-report-text");
  var supportCopyBtn = $("support-report-copy");
  var supportCloseBtn = $("support-report-close");
  /* Brain message (S13): the small operator composer for the viewed pane. */
  var paneMsgBtn = $("pane-msg");
  var paneMsgForm = $("pane-msg-form");
  var paneMsgInput = $("pane-msg-input");
  var paneMsgSend = $("pane-msg-send");
  var paneMsgCancel = $("pane-msg-cancel");
  var permissionBox = $("pane-permission");
  var permissionWhat = $("pane-permission-what");
  var permissionOnce = $("pp-once");
  var permissionAlways = $("pp-always");
  var permissionReject = $("pp-reject");
  var holdBox = $("hook-permission");
  var holdWhat = $("hook-permission-what");
  var holdAllow = $("hp-allow");
  var holdDeny = $("hp-deny");
  var mirrorScreen = $("mirror-screen");
  var viewScreen = mirrorScreen;
  var convList = $("conv-list");
  var herdNote = $("herd-note");
  var toastEl = $("toast");
  var consultPanel = $("consult-panel");
  var callConsultIndicator = $("call-consult-indicator");
  var drawer = $("call-drawer");
  var drawerCloseBtn = $("drawer-close");
  var callNewBtn = $("call-new");
  var settingsSheet = $("settings-sheet");
  var settingsBtn = $("settings-btn");
  var settingsCloseBtn = $("settings-close");
  var convSheet = $("conv-sheet");
  var convBackdrop = $("conv-backdrop");
  var callsBackdrop = $("calls-backdrop");
  var callsOpenBtn = $("calls-open");
  var callsCloseBtn = $("calls-close");
  var callsSheetEl = $("calls-section");
  var callsSheetOpen = false;
  var convCloseBtn = $("conv-close");
  var convNewBtn = $("conv-new");
  var callTimerEl = $("call-timer");
  var dPendingEl = $("d-pending");
  var glanceTurns = $("glance-turns");
  var glanceEmpty = $("glance-empty");
  var glanceLabel = $("glance-label");
  var tabModelTag = $("tab-model-tag");
  var tabAgent = $("tab-agent");
  var tabTerminal = $("tab-terminal");
  var tabScreen = tabTerminal;
  var tabFiles = $("tab-files");
  var agentPanel = $("agent-panel");
  var terminalPanel = $("terminal-panel");
  var filesPanel = $("files-panel");
  var screenPanel = terminalPanel;
  var tabHistory = $("tab-agent");
  var historyPanel = $("agent-panel");
  var historyTurns = $("history-turns");
  var historyMore = $("history-more");
  var historyEmpty = $("history-empty");
  var mirrorWrap = $("mirror-wrap");
  var mirrorEmpty = $("mirror-empty");
  var termWrapToggle = $("terminal-wrap-toggle");
  var termScrollBottom = $("terminal-scroll-bottom");
  var historyFindToggle = $("history-find-toggle");
  var historyFindClose = $("history-find-close");
  var historyFindBar = document.querySelector(".history-find-bar");
  var cockpitFsToggle = $("cockpit-fullscreen-toggle");
  var cockpitFsExit = $("cockpit-fullscreen-exit");
  var diagPanel = $("diag-panel");
  var diagText = $("diag-text");
  var diagStatus = $("diag-status");
  var voiceEngineBtn = $("voice-engine-btn");
  var pendingSheet = $("pending-sheet");
  var pendingBackdrop = $("pending-backdrop");
  var pendingOpenBtn = $("pending-open");
  var pendingCloseBtn = $("pending-close");
  var pendingSheetBody = $("pending-sheet-body");
  var pendingMenuCount = $("pending-menu-count");
  var pendingEmpty = $("pending-empty");

  /* The call button must stay viewport-anchored, even if the document grows.
   * Reserve the footer's measured height so there is neither dead space nor
   * overlap when text mode, wrapping, or safe-area padding changes it. */
  var callFooter = document.querySelector("footer");
  function syncCallFooterHeight() {
    if (!callFooter) return;
    var height = Math.ceil(callFooter.getBoundingClientRect().height) + "px";
    if (document.documentElement.style.getPropertyValue("--call-footer-height") !== height) {
      document.documentElement.style.setProperty("--call-footer-height", height);
    }
  }
  if (callFooter) {
    syncCallFooterHeight();
    if (window.ResizeObserver) {
      new ResizeObserver(syncCallFooterHeight).observe(callFooter);
    } else {
      window.addEventListener("resize", syncCallFooterHeight);
      new MutationObserver(syncCallFooterHeight).observe(callFooter, {
        subtree: true, childList: true, characterData: true, attributes: true
      });
    }
  }

  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  var recognition = null;
  var listening = false;        // a recognition object is running
  var manualStop = false;       // we stopped the mic on purpose
  var dispatching = false;      // an utterance is being processed
  var recRestartTimer = null;
  var recRestartDelay = 300;
  var recFailures = 0;
  var epTick = null;            // endpointing timer
  var endpointer = null;        // Endpointing.createEndpointer()
  var listeningStartedAt = null;
  var lastInterimRaw = "";
  var askCount = 0;
  var lastDispatch = "ninguna";
  var lastRecError = "ninguno";
  var textMode = false;         // mic unavailable: keyboard fallback

  /* Browser-dictation timeline (PRD-02 scope, observe-only): a bounded
   * ring of the moments that shape a voice turn — gate arming/firing,
   * recognizer start/first-result/final/end, restarts, dispatches —
   * each stamped with Date.now() and durations only (no transcript
   * text). The idle diagnostics overlay renders the tail with the gap
   * to the previous action, so a real-device capture shows WHERE the
   * time between actions goes instead of guessing. A new call clears
   * it; 80 entries span several ping-pong cycles with room to spare. */
  var voiceTimeline = [];
  var VOICE_TIMELINE_CAP = 80;
  var srSawResult = false;      // first-result marker for the CURRENT SR session

  function voiceTimelinePush(ev, detail) {
    voiceTimeline.push({ t: Date.now(), ev: ev, d: detail || "" });
    if (voiceTimeline.length > VOICE_TIMELINE_CAP) voiceTimeline.shift();
  }

  /* Voice engine v2: "servidor" (getUserMedia + VAD + /transcribe) is the
   * default — Android Chrome's SpeechRecognition ignores BT headset mics
   * and returns zero results, while getUserMedia does honor them. The old
   * Web Speech path stays as "navegador" fallback; the choice persists. */
  var VOICE_KEY = "herdr-brain-voice-engine";
  var storedVoice = (function () {
    try { return localStorage.getItem(VOICE_KEY); } catch (e) { return null; }
  })();
  var voiceEngine = storedVoice === "navegador"
    ? "navegador"
    : (storedVoice === "live" || storedVoice === "envivo" ? "live" : "servidor");
  var liveWs = null;
  /* S6 (PRD-05 FR-01/FR-06/FR-07, T4): the server frames speech/silence
   * with Silero and streams advisory opinions over the live socket. The
   * client's energy VAD stays the endpointer and Silero gets ONE power:
   * while its fresh opinion says "speech" it can DEFER an energy silence
   * close, bounded (a heartbeat that stops refreshing, or a hold longer
   * than SILERO_HOLD_MAX_MS, hands the close back to the energy windows).
   * It can never close or shorten a turn, and the local semantic
   * completion detector (FR-02/FR-03) is NOT part of this seam. The
   * opinion survives hang-up on purpose so diagnostics can report the
   * last negotiated VAD; every new live socket starts it over. */
  var SILERO_OPINION_FRESH_MS = 2500;   // heartbeats arrive ~1/s
  var SILERO_HOLD_MAX_MS = 12000;       // D6: tunable once measured on-device
  var liveVadOpinion = { engine: null, reason: null, speech: false, at: 0 };
  var liveQuietSince = null;            // energy VAD quiet streak start (ms)
  /* S6/FR-02 amended (D18, L56/L59): the local Smart Turn v3.2 detector is
   * EXTENDER-ONLY. Real Spanish human audio measured a 16.1% false-complete
   * rate, so a `complete` verdict must NEVER shorten a turn (D3). When the
   * server advertises `smart_turn: true`, the client probes just before its
   * energy close: a fresh `incomplete` may DEFER the close (bounded), while
   * `complete`/`unavailable`/timeout close exactly as today. A missing or
   * false capability spends zero round-trips. */
  var SMART_TURN_PROBE_TIMEOUT_MS = 300;   // L58: detector p95 ≈ 102 ms
  var SMART_TURN_EXTEND_BUDGET_MS = 1500;  // total extra wait per turn
  var SMART_TURN_PROBE_LIMIT = 2;          // probes per turn
  var SMART_TURN_RETRY_MS = 400;           // wait before re-probing a deferral
  var liveSmartTurn = false;               // capability from vad_status
  /* PRD-05 core (2026-11-17): with server_turns the SERVER owns the
   * utterance boundaries (Silero onset open, silence+extender close).
   * The client's energy gate stops sending stream controls and never
   * closes on its own — it renders partials/finals and dispatches the
   * transcript the server sends. */
  var liveServerTurns = false;
  var liveProbe = null;                    // { pending, sentAt, spoke }
  var liveProbeTimer = null;               // result deadline (~300 ms)
  var liveProbeRetryTimer = null;          // deferred re-probe after incomplete
  var liveProbeCount = 0;                  // probes sent this turn
  var liveExtendMs = 0;                    // extra wait accrued this turn
  var liveSmartTurnDiag = "off";           // bounded level-only outcome token
  var liveWorkletNode = null;
  /* ONE MediaStreamSource per call feeds the analyser AND every uplink
   * arm. A second createMediaStreamSource() on the same MediaStream is
   * the working hypothesis for the Android silent-stream defect (the
   * analyser heard speech while the uplink streamed zeros), so arms
   * never create their own. The worklet's output is pulled through a
   * zero-gain GainNode into the destination (liveWorkletGain) so the
   * graph keeps processing even where an unconnected worklet is not. */
  var liveMediaSource = null;
  var liveMediaSourceCtx = null;
  var liveMediaSourceStream = null;
  var liveWorkletGain = null;
  var liveSendBuf = null;
  /* Level-only diagnostics (numbers, never audio): how many PCM frames
   * the capture actually produced and how loud the analyser saw them.
   * Reported to the server log so a silent phone uplink is measurable
   * without a device inspector. */
  var liveFramesPosted = 0;
  var liveFramesSent = 0;
  var liveSendFails = 0;
  var liveMaxRms = 0;
  var liveLastDiagAt = 0;
  var liveCaptureMode = "";
  /* L53: why the capture is on the ScriptProcessor path (or "" when the
   * worklet is healthy). Reported in the 2 s diag, numbers/tokens only. */
  var liveCaptureReason = "";
  /* Worklet health watchdog: a loaded worklet that posts ZERO frames in
   * ~1 s while its socket is OPEN is the 3,200-bytes-per-10-s Android
   * defect; re-arm through the ScriptProcessor and keep the reason. */
  var liveWorkletWatch = null;
  var liveWorkletToken = null;
  var liveTurn = null;
  var liveMicBusy = false;
  var liveDispatchRouted = false;  // the live dispatch reached routeUtterance (B1)
  /* PRD-02 (live-call latency baseline): one timing record per LIVE turn,
   * anchored at the "transcribe" close and reported once over the socket
   * by sendLiveTurnTiming(). Null outside a live turn — every other
   * engine's path is untouched. */
  var liveTiming = null;
  /* S7 (PRD-05/D10, T4): speech resuming after the turn closed but
   * BEFORE the answer starts rejoins the SAME turn. Null = no rejoin
   * window. "watch": the turn closed (transcribe requested or its /ask
   * in flight) and the live VAD loop watches for resumed speech;
   * "resumed": a resume was detected — the in-flight ask is cancelled
   * and the resumed utterance records; its transcript dispatches the
   * WHOLE utterance once (StreamUplink.LiveRejoinText accumulates the
   * text). The window dies the moment the answer starts (audio, gate
   * or failure) or the capture tears down — speech during playback is
   * barge-in, owned by PRD-07 (milestone 2). */
  var liveRejoin = null;
  var liveTracker = null;          // T3: LiveTranscriptTracker for the current utterance
  /* Android's Web Speech plays the system earcon on every recognizer
   * start() and ends a session at each short pause, so a plain restart
   * loop beeps nonstop while the user is quiet. With the Browser engine
   * on Android an idle mic is therefore watched by a SILENT getUserMedia
   * gate, and recognition starts only when speech begins (see
   * armBrowserGate). The engine stays the user's choice. */
  var IS_ANDROID = /Android/i.test(navigator.userAgent || "");
  var mediaStream = null;       // getUserMedia stream, live for the whole call
  var audioContext = null;
  var analyser = null;
  var vadSampleBuf = null;      // reused Float32Array for RMS frames
  var vad = null;               // Vad.createVad()
  var vadTick = null;           // VAD sampling interval
  var recorder = null;          // MediaRecorder for the CURRENT utterance
  var recorderChunks = [];
  var serverMicBusy = false;    // a server-engine capture is starting up

  /* Hands-free endpointing profile (S1). Both engines OPT IN explicitly:
   * a silence window that GROWS with the utterance keeps natural pauses
   * inside ONE turn. The server engine additionally bounds memory/transport
   * with recorder SEGMENTS (segmentMs): each 45s chunk of ongoing speech
   * uploads immediately and only its TRANSCRIPT accumulates, so a long
   * turn is never cut to keep a blob small. The absolute utterance bound
   * (utteranceCapMs, 10 minutes) exists for pathological never-quiet
   * input only — far beyond turn-taking speech — and when it fires the
   * close is announced (voice.turn_cap_cut) while the captured words
   * still ride the single dispatch.
   * 2026-11-04 ("ampliar los tiempos en al menos 2 segundos"): base and
   * ceiling grew by 2s — a recognizer restart's dead air (no interim
   * results while SpeechRecognition reopens) must not finish the turn
   * mid-speech; the cost is a slower natural turn close. */
  var VOICE_SILENCE_MS = 3200;
  var VOICE_SILENCE_GROWTH_PER_S_MS = 200;
  var VOICE_MAX_SILENCE_MS = 4500;
  var VOICE_SEGMENT_MS = 45000;
  var VOICE_UTTERANCE_CAP_MS = 600000;
  /* Continuation window (server engine): after the silence closes a
   * phrase, capture keeps running for this long while that phrase is
   * already uploading. Speech resuming inside the window rejoins the SAME
   * turn instead of becoming a second one, so a long thinking pause no
   * longer cuts the speaker off; the wait overlaps the transcription, so
   * it adds little latency. */
  var VOICE_CONTINUATION_MS = 1500;
  var SERVER_VOICE_OPTIONS = {
    silenceMs: VOICE_SILENCE_MS,
    silenceGrowthPerS: VOICE_SILENCE_GROWTH_PER_S_MS,
    maxSilenceMs: VOICE_MAX_SILENCE_MS,
    segmentMs: VOICE_SEGMENT_MS,
    utteranceCapMs: VOICE_UTTERANCE_CAP_MS
  };
  var BROWSER_VOICE_OPTIONS = {
    silenceMs: VOICE_SILENCE_MS,
    silenceGrowthPerS: VOICE_SILENCE_GROWTH_PER_S_MS,
    maxSilenceMs: VOICE_MAX_SILENCE_MS,
    utteranceCapMs: VOICE_UTTERANCE_CAP_MS
  };
  /* Live-engine window (2026-11-17 gap analysis, RC1): the shared values
   * above carry the Navegador recognizer-restart workaround — dead air the
   * live engine pays for a problem it does not have. Its closes are
   * already guarded three ways (Silero deferral, the speech-energy gate,
   * the Smart Turn extender), so it takes a sub-second-class window:
   * base 900 ms, +100 ms per second of speech, capped at 1600 ms. S9
   * device acceptance may tune these; keep them easy to find. */
  var LIVE_VOICE_SILENCE_MS = 900;
  var LIVE_VOICE_SILENCE_GROWTH_PER_S_MS = 100;
  var LIVE_MAX_SILENCE_MS = 1600;
  var LIVE_VOICE_OPTIONS = {
    silenceMs: LIVE_VOICE_SILENCE_MS,
    silenceGrowthPerS: LIVE_VOICE_SILENCE_GROWTH_PER_S_MS,
    maxSilenceMs: LIVE_MAX_SILENCE_MS,
    utteranceCapMs: VOICE_UTTERANCE_CAP_MS
  };

  /* Persistent per-install ids. */
  var THEME_KEY = "herdr-brain-theme";
  var themeBtn = $("theme-btn");

  /* S4 theme: a 3-state cycle auto|claro|oscuro on the SAME data-theme
   * attribute the CSS always consumed. applyTheme takes the RESOLVED
   * theme plus the chosen MODE (the button labels the mode); the cycle
   * helper lives in settings.js so the first tap from auto flips the
   * system resolution — the toggle contract the suite pins. */
  function storedThemeMode() {
    try {
      var stored = localStorage.getItem(THEME_KEY);
      if (stored === "light" || stored === "dark" || stored === "auto") return stored;
    } catch (err) { /* private mode */ }
    return "auto";
  }

  function systemPrefersDark() {
    return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  }

  function applyTheme(resolved, mode) {
    document.documentElement.setAttribute("data-theme", resolved);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", resolved === "dark" ? "#0a0a0a" : "#f4f6f9");
    if (themeBtn) {
      themeBtn.textContent = mode === "auto"
        ? t("settings.theme_auto")
        : (mode === "dark" ? t("settings.theme_dark") : t("settings.theme_light"));
    }
    if (typeof mermaidViewer !== "undefined" && mermaidViewer) mermaidViewer.setTheme(resolved);
  }

  var themeMode = storedThemeMode();
  var resolve = window.BrainSettings ? BrainSettings.resolvedTheme : function (mode, dark) {
    return mode === "auto" ? (dark ? "dark" : "light") : mode;
  };
  applyTheme(resolve(themeMode, systemPrefersDark()), themeMode);
  /* POST-04B: a stored theme doc rides localStorage ONLY — no network
   * at boot (C3). The sanitized tokens land on :root before first
   * paint, exactly like the data-theme mode above; a tampered blob is
   * refused by the settings.js gate and the base palette stands. */
  if (window.BrainSettings && BrainSettings.restoreStoredTheme) {
    BrainSettings.restoreStoredTheme(localStorage, document.documentElement.style);
  }

  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      if (!window.BrainSettings) return;
      var next = BrainSettings.nextThemeMode(themeMode, systemPrefersDark());
      try { localStorage.setItem(THEME_KEY, next); } catch (err) { /* private mode */ }
      themeMode = next;
      applyTheme(resolve(themeMode, systemPrefersDark()), themeMode);
    });
  }
  /* Auto follows the system while the PWA stays open. */
  if (window.matchMedia) {
    try {
      window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
        if (themeMode === "auto") {
          applyTheme(resolve(themeMode, systemPrefersDark()), themeMode);
        }
      });
    } catch (err) { /* older engines: the next boot re-resolves */ }
  }

  var SESSION_KEY = "herdr-brain-session";
  var PANE_KEY = "herdr-brain-pane";
  var MUTE_KEY = "herdr-brain-mute";
  /* Which cockpit view tab was in use ("agent" = vista del agente,
   * "screen" = pantalla): a reload lands back on it. */
  var TAB_KEY = "herdr-brain-agent-tab";
  var sessionId = localStorage.getItem(SESSION_KEY);
  if (!sessionId) {
    sessionId = "s-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
    localStorage.setItem(SESSION_KEY, sessionId);
  }
  var selectedPane = localStorage.getItem(PANE_KEY);

  /* ---------------- shared call context (FR-13) ----------------
   * Phone and laptop are two interfaces to ONE call. On boot AND before
   * the microphone arms (call start, resume) the client adopts the
   * server's shared call identity and the latest selected pane; a failed
   * fetch keeps the last-known local context so an offline PWA still
   * works. An explicit selection is PUBLISHED so the other device picks
   * it up — last writer wins on the server, exactly like the tmux focus.
   *
   * Stale-response guard (B3): the shared revision is monotonic, and
   * this client only applies a snapshot whose revision is not older
   * than the newest it already applied (its own publish returns the
   * post-write snapshot). A delayed boot response can therefore never
   * overwrite a newer explicit selection. */
  var sharedRevision = -1;
  /* W3-P1: the brain advertises server-side GLM streaming for live-call
   * turns (GET /call/context → streaming_ask). When set, this client
   * starts its /speech/{id}/next polling as soon as it dispatches /ask —
   * the server synthesizes sentence segments DURING generation, so the
   * first audio can play before the answer exists. Absent on older
   * brains: no speculative polls, response-time start exactly as before. */
  var serverStreamsAsk = false;

  function applySharedContext(data) {
    if (!data || typeof data.call_id !== "string" || !data.call_id) return;
    var stale = typeof data.revision === "number" && data.revision < sharedRevision;
    sessionId = data.call_id;
    try { localStorage.setItem(SESSION_KEY, sessionId); } catch (err) { /* private mode */ }
    if (stale) return;  // older snapshot: the newer local/shared intent stays
    if (typeof data.revision === "number") sharedRevision = data.revision;
    serverStreamsAsk = data.streaming_ask === true;
    if (typeof data.pane_id === "string" && data.pane_id) {
      selectedPane = data.pane_id;
      try { localStorage.setItem(PANE_KEY, selectedPane); } catch (err) { /* private mode */ }
    }
  }

  /* Push deep link (S5): a notification tap that OPENED this window
   * carries its chat as ?pane_id=. The boot applies it AFTER the
   * shared context (the tap is the operator's latest intent, so it
   * beats the last shared pane) and consumes it once — the URL is
   * cleaned whether or not the pane still exists. */
  function deepLinkPane() {
    try {
      var m = window.location.search.match(/[?&]pane_id=([^&]+)/);
      return m ? decodeURIComponent(m[1]) : null;
    } catch (err) { return null; }
  }

  /* Push gate deep link (PN-08 S1): a gate notification tap lands the
   * PWA on /?gate=<id>. Same consume-once discipline as the pane link:
   * the boot cleans the URL BEFORE handling, and the card opens only
   * when the server still holds THAT live gate — an unknown, resolved
   * or expired id gets the honest localized message and nothing is
   * ever approved from the link itself. */
  function deepLinkGate() {
    try {
      var m = window.location.search.match(/[?&]gate=([^&]+)/);
      return m ? decodeURIComponent(m[1]) : null;
    } catch (err) { return null; }
  }

  /* Resolve a requested gate id into THE approval card: recoverGate
   * arms only when /approval/current returns that exact live gate; any
   * other answer (resolved, expired, unknown, offline) is an honest
   * message — never a wrong gate rendered as the requested one. */
  function openGateDeepLink(gateId) {
    if (!gateId) return;
    approvalFlow.recoverGate(gateId, sessionId).then(function (payload) {
      if (payload) {
        approvalCardDismissed = false;  // the tap asked for this card
        renderApprovalCard();
      } else {
        showToast(t("push.gate_gone"), 6000);
      }
    });
  }

  function adoptCallContext() {
    return readFetch("/call/context")
      .then(function (resp) { return resp.ok ? resp.json() : null; })
      .then(applySharedContext)
      .catch(function () { /* offline: the local identity stays */ });
  }

  /* Live re-sync used by the utterance-routing barrier. Deliberately
   * NOT the bare no-options GET the boot uses, so it never queues
   * behind a held/delayed bootstrap response. Unlike the boot (fail-
   * soft offline fallback), the LIVE shared-session check FAILS: the
   * caller must never dispatch a voice utterance against an unknown
   * shared state (a stale pane target, an unseen pending gate). */
  function syncSharedContext() {
    return readFetch("/call/context", { method: "GET", cache: "no-store" })
      .then(function (resp) {
        if (!resp.ok) throw new Error("context " + resp.status);
        return resp.json();
      })
      .then(applySharedContext);
  }

  function publishPaneSelection(paneId) {
    readFetch("/call/context", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ pane_id: paneId || null })
    })
      .then(function (resp) { return resp.ok ? resp.json() : null; })
      .then(function (data) {
        /* The POST response IS the current shared state: apply it so a
         * concurrent newer write from another client wins honestly
         * (actual server LWW), and our own success records its
         * revision as the newest this client has applied. */
        if (data) applySharedContext(data);
      })
      .catch(function () { /* best effort: the local selection still applies */ });
  }

  /* Mic-arm stays synchronous (gesture/permission timing). The S13
   * freshness barrier rides UTTERANCE ROUTING instead: every completed
   * voice utterance waits one local round-trip for the latest shared
   * context and for a gate the OTHER client may have opened, so it
   * routes on current truth. A hang-up during that round-trip drops
   * the utterance instead of asking into a dead call. */
  function liveContextBarrier() {
    return syncSharedContext().then(function () {
      if (approvalFlow.active()) return null;
      return approvalFlow.recover(sessionId);
    });
  }

  /* Mid-call reload marker (FR15): boot shows "Llamada cortada" and NEVER
   * auto-resumes the mic; a tap starts a fresh call. */
  var CALL_INTENT_KEY = "herdr-brain-call-intent";
  var interruptedFromReload = false;
  function markCallIntent() {
    try { sessionStorage.setItem(CALL_INTENT_KEY, "1"); } catch (err) { /* private mode */ }
  }
  function clearCallIntent() {
    try { sessionStorage.removeItem(CALL_INTENT_KEY); } catch (err) { /* noop */ }
  }

  /* ---------------- call state machine ----------------
   * idle | listening | thinking | speaking | paused | confirming
   * (+ recording/transcribing: servidor engine sub-states).
   * "confirming" = a send_to_session approval gate is live (PRD
   * action-approval-gate §5): the mic keeps listening, but utterances
   * route to /approval/{id}/resolve instead of /ask. */
  var callState = "idle";
  var inCall = false;
  var drawerOpen = false;
  var settingsOpen = false;
  var convSheetOpen = false;
  var pendingSheetOpen = false;
  var callStartedAt = null;
  var timerTick = null;
  var utteranceStartedAt = null;  // servidor: current utterance (for the strip timer)
  var lastElapsedShown = -1;
  var wakeLock = null;
  var METER_CELLS = 12;
  var meterLit = -1;

  var PILL_TEXT = {
    listening: "strip.listening",
    recording: "strip.recording",
    transcribing: "strip.transcribing",
    thinking: "strip.thinking",
    speaking: "strip.speaking",
    paused: "strip.paused",
    confirming: "call.confirm"
  };

  function setCallState(state) {
    callState = state;
    if (state !== "recording" && utteranceStartedAt) {
      utteranceStartedAt = null;
      lastElapsedShown = -1;
      recElapsedEl.textContent = "0:00";
    }
    pillSub.classList.add("hidden");
    if (state === "idle") {
      callBtn.textContent = t("call.start");
      callBtn.classList.remove("oncall");
      pauseBtn.classList.add("hidden");
    } else {
      callBtn.textContent = t("call.end");
      callBtn.classList.add("oncall");
      var micControllable = state === "listening" || state === "recording" ||
        state === "paused" || state === "confirming";
      pauseBtn.classList.toggle("hidden", !micControllable);
      pauseBtn.textContent = state === "paused" ? t("call.resume") : t("call.pause");
    }
    renderPill();
    renderInterimStrip();
    if (state === "listening") Promise.resolve().then(pumpAudio);
  }

  /* Pill exists ONLY while calling with the drawer closed (state machine
   * rows 8–13), or in the reload-interrupted boot state (row 17). Idle
   * and drawer-open are pill-free (FR12). */
  function renderPill() {
    if (interruptedFromReload && !inCall) {
      pillMain.textContent = t("call.cut_recall");
      statePill.className = "interrupted";
      statePill.classList.remove("hidden");
      return;
    }
    /* Text mode is pill-free (FR12) EXCEPT for a live approval gate:
     * the gate must always be reachable ("Confirmar ▲" reopens the
     * drawer) or a typing user never sees the popup at all. */
    if (inCall && !drawerOpen && callState !== "idle" &&
        (!textMode || (approvalFlow && approvalFlow.active()))) {
      pillMain.textContent = (PILL_TEXT[callState] ? t(PILL_TEXT[callState]) : callState) + " ▲";
      statePill.className = callState;
      statePill.classList.remove("hidden");
      return;
    }
    statePill.classList.add("hidden");
  }

  /* Interim strip (FR8) — engine-dependent, lives at the drawer top:
   * navegador -> live interim text; servidor -> recording indicator +
   * level meter + elapsed utterance time (never simulated text); live
   * (T3/PRD-04) -> the level meter AND the streamed partial text once
   * the first partial arrives (real transcription, never simulated).
   * "confirming" renders like listening: the mic stays live, only the
   * dispatch routing changes (approval resolve instead of /ask). */
  function renderInterimStrip() {
    var active = inCall && !textMode;
    var st = callState;
    var browser = voiceEngine === "navegador";
    var micOn = st === "listening" || st === "confirming";
    var liveText = voiceEngine === "live" && !!interimTextEl.textContent &&
      (micOn || st === "recording");
    interimTextEl.classList.toggle("hidden", !(active && ((browser && micOn) || liveText)));
    /* The strip is capped at ~2 lines by design — a long phrase keeps
     * writing below the fold, so GLUE the view to the newest text
     * (subtitles that roll) instead of looking frozen mid-phrase. */
    if (liveText || (browser && micOn)) {
      interimTextEl.scrollTop = interimTextEl.scrollHeight;
    }
    var meterOn = active && !browser && (micOn || st === "recording");
    recMeterEl.classList.toggle("hidden", !meterOn);
    var status = "";
    if (active) {
      if (st === "thinking") {
        status = t("strip.thinking");
      } else if (!browser) {
        if (micOn) status = "○ escuchando…";
        else if (st === "transcribing") status = t("strip.transcribing_lower");
        else if (st === "paused") status = t("strip.paused_lower");
      }
    }
    if (status) {
      if (stripStatusEl.textContent !== status) stripStatusEl.textContent = status;
      stripStatusEl.classList.remove("hidden");
      stripStatusEl.classList.toggle("thinking", st === "thinking");
    } else {
      stripStatusEl.classList.add("hidden");
      stripStatusEl.classList.remove("thinking");
    }
  }

  function resetInterimContent() {
    interimTextEl.textContent = "";
    meterLit = -1;          // force the meter to repaint on next push
    lastElapsedShown = -1;
    recElapsedEl.textContent = "0:00";
    renderInterimStrip();
  }

  /* ---------------- call drawer ----------------
   * Close NEVER hangs up (AC2); the pill reopens (AC3); Android back
   * closes instead of exiting the PWA (FR16/AC14). */

  function focusAfterDrawerClose() {
    var target = !statePill.classList.contains("hidden") ? statePill : callBtn;
    try { target.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function openDrawer() {
    if (drawerOpen) return;
    drawerOpen = true;
    drawer.classList.add("open");
    drawer.removeAttribute("inert");
    try { history.pushState({ herdrDrawer: true }, ""); } catch (err) { /* non-http origins */ }
    conv.scrollTop = conv.scrollHeight;  // newest turn (AC1/AC3)
    if (callsUI) callsUI.refresh();  // the Llamadas list opens current
    refreshState();  // a frozen phone snapshot never greets the drawer
    renderPill();

    try { drawerCloseBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function closeDrawer() {
    if (!drawerOpen) return;
    drawerOpen = false;
    drawer.classList.remove("open");
    drawer.setAttribute("inert", "");
    if (history.state && history.state.herdrDrawer) history.back();  // pop our entry; popstate no-ops
    renderPill();
    focusAfterDrawerClose();
  }

  window.addEventListener("popstate", function () {
    /* Android back with an overlay open: close the overlay whose OWN
     * history entry was popped, never exit the PWA (FR16/AC14). Overlay
     * entries stack (drawer < settings < conversation sheet): an overlay
     * whose entry still sits in the stack — under a newer one or on top
     * — stays open. Each close*() clears its flag BEFORE its own
     * history.back(), so deliberate closes no-op here. */
    var st = history.state || {};
    if (settingsOpen && !st.herdrSettings) {
      settingsOpen = false;
      settingsSheet.classList.remove("open");
      settingsSheet.setAttribute("inert", "");
      try { settingsBtn.focus({ preventScroll: true }); } catch (err) { /* noop */ }
    }
    if (newSheetOpen && !st.herdrNewSheet) {
      newSheetOpen = false;
      setNewSheet(false);
      try { panePicker.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
    }
    if (convSheetOpen && !st.herdrConvSheet) {
      convSheetOpen = false;
      setConvSheet(false);
      try { panePicker.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
    }
    if (pendingSheetOpen && !st.herdrPendingSheet) {
      pendingSheetOpen = false;
      setPendingSheet(false);
      try { settingsBtn.focus({ preventScroll: true }); } catch (err) { /* noop */ }
    }
    if (callsSheetOpen && !st.herdrCallsSheet) {
      callsSheetOpen = false;
      setCallsSheet(false);
      try { callsOpenBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
    }
    if (drawerOpen && !st.herdrDrawer && !st.herdrConvSheet && !st.herdrSettings && !st.herdrCallsSheet) {
      drawerOpen = false;
      drawer.classList.remove("open");
      drawer.setAttribute("inert", "");
      renderPill();
      focusAfterDrawerClose();
    }
  });

  /* ▼ minimize: close the drawer WITHOUT hanging up (mic + call keep
   * running; the state pill reopens). Pre-existing bug — the button had
   * no listener anywhere; fixed in T6 because the confirming pill's
   * reopen flow depends on open→close cycling. */
  drawerCloseBtn.addEventListener("click", closeDrawer);

  function openSettings() {
    if (settingsOpen) return;
    settingsOpen = true;
    settingsSheet.classList.add("open");
    settingsSheet.removeAttribute("inert");
    /* The Avisos push card refreshes here, not at boot (S5): the card
     * answers to the operator looking at it, and a closed sheet costs
     * no push traffic. The POST-08 status cards ride the same seam:
     * GET /quotas + GET /load fire only on open (readFetch), never at
     * boot, never on a timer. */
    if (pushUI) pushUI.refresh();
    if (statusCards) statusCards.refresh();
    if (themesUI) themesUI.refresh();
    try { history.pushState({ herdrSettings: true }, ""); } catch (err) { /* non-http */ }
    try { settingsCloseBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function closeSettings() {
    if (!settingsOpen) return;
    settingsOpen = false;
    settingsSheet.classList.remove("open");
    settingsSheet.setAttribute("inert", "");
    if (history.state && history.state.herdrSettings) history.back();  // pop our entry
    try { settingsBtn.focus({ preventScroll: true }); } catch (err) { /* noop */ }
  }

  settingsBtn.addEventListener("click", function () {
    if (settingsOpen) closeSettings(); else openSettings();
  });
  settingsCloseBtn.addEventListener("click", closeSettings);

  /* ---------------- POST-03 adaptive rail (pure model) ----------------
   * Extracted verbatim by tests/js/rail.test.js (the @…-pure-start/end
   * pattern): the two-finger-tap state machine, the interactive-target
   * guard and the persisted rail preference. No closures, no DOM beyond
   * the injected arguments — the wiring below owns every listener. */
  /* @rail-pure-start */
  var RAIL_KEY = "herdr-brain-rail";
  var GESTURE_WINDOW_MS = 300;
  var MOVE_TOLERANCE_PX = 10;
  var RAIL_INTERACTIVE = 'button, a, input, select, textarea, [role="button"]';

  function railReadPref(storage) {
    var value = null;
    try { value = storage ? storage.getItem(RAIL_KEY) : null; } catch (err) { value = null; }
    return value === "collapsed" ? "collapsed" : "open";
  }

  function railWritePref(storage, value) {
    var normalized = value === "collapsed" ? "collapsed" : "open";
    try { if (storage) storage.setItem(RAIL_KEY, normalized); } catch (err) { /* best effort */ }
    return normalized;
  }

  function railInteractiveTarget(node) {
    if (!node || !node.closest) return false;
    return !!node.closest(RAIL_INTERACTIVE);
  }

  function createRailGesture() {
    var first = null;
    var second = null;
    function reset() { first = null; second = null; }
    function armed(ev) {
      return !!(ev && ev.pointerType === "touch" && !railInteractiveTarget(ev.target));
    }
    return {
      down: function (ev) {
        if (!armed(ev)) { reset(); return null; }
        /* A finger landing after the first one already lifted starts a
         * FRESH attempt: two separate single taps must never read as a
         * two-finger tap just because they were fast. */
        if (!first || first.lifted) {
          first = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, ts: ev.ts, lifted: false };
          second = null;
          return null;
        }
        if (second || ev.pointerId === first.id ||
            (ev.ts - first.ts) > GESTURE_WINDOW_MS) { reset(); return null; }
        second = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, ts: ev.ts, lifted: false };
        return null;
      },
      up: function (ev) {
        if (!first) return null;
        var finger = (ev.pointerId === first.id) ? first
          : (second && ev.pointerId === second.id) ? second : null;
        if (!finger) { reset(); return null; }
        var dx = ev.clientX - finger.x;
        var dy = ev.clientY - finger.y;
        if (dx * dx + dy * dy > MOVE_TOLERANCE_PX * MOVE_TOLERANCE_PX) { reset(); return null; }
        finger.lifted = true;
        if (!(first.lifted && second && second.lifted)) return null;
        reset();
        return "toggle";
      },
      cancel: function () { reset(); return null; }
    };
  }

  var railModel = function () {
    return {
      RAIL_KEY: RAIL_KEY,
      GESTURE_WINDOW_MS: GESTURE_WINDOW_MS,
      MOVE_TOLERANCE_PX: MOVE_TOLERANCE_PX,
      readRailPref: railReadPref,
      writeRailPref: railWritePref,
      isInteractiveTarget: railInteractiveTarget,
      createRailGesture: createRailGesture
    };
  };
  /* @rail-pure-end */

  /* ---------------- conversation sheet ----------------
   * Session switcher: the header picker trigger opens a
   * bottom sheet anchored above the footer. "＋ Nueva conversación"
   * (the old header ↺ button) sits FIRST, then one keyed row per herd
   * agent (the old #herd-strip chips live here now). ✕ / backdrop /
   * Escape / Android back all close it; focus returns to the trigger. */

  function setConvSheet(open) {
    convBackdrop.classList.toggle("open", open);
    convSheet.classList.toggle("open", open);
    if (open) {
      convSheet.removeAttribute("inert");
    } else if (railWide && !railCollapsed) {
      /* POST-03: a sheet-level close with the rail expanded (a row tap,
       * Escape) keeps the rail interactive — only a COLLAPSE (✕ /
       * Ctrl+B / two-finger tap) inerts the panel. */
      convSheet.removeAttribute("inert");
    } else {
      convSheet.setAttribute("inert", "");
    }
    syncPickerAria();
  }

  function openConvSheet() {
    if (convSheetOpen) return;
    convSheetOpen = true;
    setConvSheet(true);
    /* The session list opens with live statuses. Herd only: a /view
     * fetch here would race the one the row tap is about to start.
     * Espacios (f7f S4) rides the New sheet's /session/roots OPEN
     * fetch discipline — the same payload, no second endpoint. */
    refreshHerd();
    refreshSpaces();
    try { history.pushState({ herdrConvSheet: true }, ""); } catch (err) { /* non-http origins */ }
    try { convCloseBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function closeConvSheet() {
    if (!convSheetOpen) return;
    convSheetOpen = false;
    setConvSheet(false);
    /* F7d fix: closing the sheet retires the modal watch — the user
     * walked away from the flow that started it. */
    if (modelSwitchPoll) modelSwitchPoll.cancel();
    if (history.state && history.state.herdrConvSheet) history.back();  // pop our entry; popstate no-ops
    try { panePicker.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  panePicker.addEventListener("click", function () {
    if (railWide && railCollapsed) { railExpand(); return; }
    if (convSheetOpen) closeConvSheet();
    else openConvSheet();
  });
  convCloseBtn.addEventListener("click", function () {
    if (railWide) railCollapse();
    else closeConvSheet();
  });
  convBackdrop.addEventListener("click", closeConvSheet);

  /* ---------------- POST-03 adaptive rail (wide wiring) ----------------
   * From ≥768px the conversation sheet is a persistent LEFT RAIL (the
   * geometry lives in index.html; the pure model in the @rail-pure
   * block). The sheet's own open/close semantics above stay untouched —
   * this layer only owns the COLLAPSED state: body.rail-collapsed
   * (CSS-owned), inert, the persisted per-device preference, Ctrl+B and
   * the two-finger tap. Below 768px none of these paths ever runs. */

  var railMq = window.matchMedia ? window.matchMedia("(min-width: 768px)") : null;
  var railWide = !!(railMq && railMq.matches);
  var railCollapsed = railWide && railReadPref(localStorage) === "collapsed";
  var railGesture = createRailGesture();

  function railEvent(ev) {
    /* PointerEvent → pure-model shape (timeStamp is the event's own). */
    return {
      pointerId: ev.pointerId,
      pointerType: ev.pointerType,
      clientX: ev.clientX,
      clientY: ev.clientY,
      target: ev.target,
      ts: ev.timeStamp
    };
  }

  function applyRailState() {
    if (!railWide) return;
    document.body.classList.toggle("rail-collapsed", railCollapsed);
    /* A collapsed rail must not trap focus; an expanded one must stay
     * interactive even with the sheet's own .open class absent. */
    if (railCollapsed) convSheet.setAttribute("inert", "");
    else convSheet.removeAttribute("inert");
    syncPickerAria();
  }

  /* The picker's aria-expanded stays HONEST on every state change
   * (verifier R1 blocker B1): on wide viewports the picker IS the
   * rail's expand control, so it mirrors the RAIL state; on mobile it
   * mirrors the sheet's own modal state. Hoisted, so setConvSheet
   * (defined above) may call it before this block runs. */
  function syncPickerAria() {
    var expanded = railWide ? !railCollapsed : convSheetOpen;
    panePicker.setAttribute("aria-expanded", expanded ? "true" : "false");
  }

  function railCollapse() {
    if (!railWide) return;
    railCollapsed = true;
    railWritePref(localStorage, "collapsed");
    /* The sheet's own class/history/focus cycle stays honest. */
    if (convSheetOpen) closeConvSheet();
    applyRailState();
  }

  function railExpand() {
    if (!railWide) return;
    railCollapsed = false;
    railWritePref(localStorage, "open");
    if (!convSheetOpen) openConvSheet();
    applyRailState();
  }

  function onRailMqChange() {
    railWide = !!(railMq && railMq.matches);
    if (railWide) {
      railCollapsed = railReadPref(localStorage) === "collapsed";
      if (railCollapsed && convSheetOpen) closeConvSheet();
    } else {
      railCollapsed = false;
      document.body.classList.remove("rail-collapsed");
      /* Mobile again: the sheet reverts to its own closed semantics. */
      if (!convSheetOpen) convSheet.setAttribute("inert", "");
      syncPickerAria();
    }
    applyRailState();
  }
  if (railMq) {
    if (railMq.addEventListener) railMq.addEventListener("change", onRailMqChange);
    else if (railMq.addListener) railMq.addListener(onRailMqChange);
  }
  applyRailState();

  /* Accessible keyboard equivalent of the two-finger tap (S4): Ctrl+B /
   * Cmd+B toggles the rail on wide viewports, never inside a text
   * field where the chord may belong to the app. */
  document.addEventListener("keydown", function (ev) {
    if (!railWide) return;
    var key = ev.key || "";
    if (!(ev.ctrlKey || ev.metaKey) || ev.altKey || (key !== "b" && key !== "B")) return;
    var target = ev.target;
    if (target && target.closest && target.closest("input, textarea, select, [contenteditable]")) return;
    ev.preventDefault();
    if (railCollapsed) railExpand();
    else railCollapse();
  });

  /* The two-finger tap (S3): the pure state machine decides; the rail
   * flips at most once per completed gesture. */
  document.addEventListener("pointerdown", function (ev) {
    if (railWide) railGesture.down(railEvent(ev));
  }, { capture: true, passive: true });
  document.addEventListener("pointerup", function (ev) {
    if (!railWide || railGesture.up(railEvent(ev)) !== "toggle") return;
    if (railCollapsed) railExpand();
    else railCollapse();
  }, { capture: true, passive: true });
  document.addEventListener("pointercancel", function (ev) {
    if (railWide) railGesture.cancel(railEvent(ev));
  }, { capture: true, passive: true });

  /* ---------------- Espacios (f7f S4, audit 03 §5) ----------------
   * The conversation sheet's space switcher: one compact section
   * between the "＋ Nueva conversación" action and the agent rows,
   * listing every herdr workspace from the SAME /session/roots payload
   * the New sheet fetches (no second endpoint, fetched when the sheet
   * OPENS — never at boot). Tapping a space POSTs /workspace/focus,
   * toasts, closes the sheet and re-runs the refresh set a chip tap
   * triggers. When the active multiplexer has no herdr child (a
   * composite of tmux+zellij, or a bare alternate), the declared
   * capabilities carried by the payload's additive mux summary decide:
   * the section renders the honest explanation instead of rows. The
   * container is JS-built — the sheet's static shell stays untouched. */

  /* @spaces-pure-start */
  function spacesSwitchModel() {
    /* The section's shape from the /session/roots spaces + the
     * additive mux summary. Pure data shaping: "rows" when the
     * multiplexer carries herdr spaces (a composite with a herdr child
     * included), "unsupported" naming the declared children for the
     * honest explanation, "hidden" when the payload predates the mux
     * field (nothing is claimed either way). */
    function section(spaces, mux) {
      var children = mux && Array.isArray(mux.children) ? mux.children : null;
      var hasHerdr = !!children && children.indexOf("herdr") !== -1;
      if (!hasHerdr) {
        if (!mux || !children) return { mode: "hidden" };
        var names = [];
        for (var i = 0; i < children.length; i++) {
          if (children[i]) names.push(String(children[i]));
        }
        return {
          mode: "unsupported",
          names: names.length ? names.join(", ") : String(mux.name || ""),
        };
      }
      var rows = [];
      var list = Array.isArray(spaces) ? spaces : [];
      for (var j = 0; j < list.length; j++) {
        var space = list[j];
        if (!space || typeof space !== "object") continue;
        var id = space.workspace_id;
        if (typeof id !== "string" || !id) continue;
        var label = typeof space.label === "string" && space.label ? space.label : id;
        rows.push({
          workspace_id: id,
          label: label,
          cwd: typeof space.cwd === "string" && space.cwd ? space.cwd : "",
          focused: !!space.focused,
        });
      }
      return { mode: "rows", rows: rows };
    }

    return { section: section };
  }
  /* @spaces-pure-end */

  var spModel = spacesSwitchModel();
  var convSpacesEl = null;
  var convSpacesBody = null;

  function ensureSpacesSection() {
    if (convSpacesEl) return;
    convSpacesEl = document.createElement("div");
    convSpacesEl.id = "conv-spaces";
    convSpacesEl.style.cssText =
      "flex:0 0 auto;padding:10px 14px;border-bottom:1px solid var(--line);";
    var title = document.createElement("div");
    title.style.cssText =
      "font-size:13px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;";
    title.textContent = t("spaces.title");
    convSpacesEl.appendChild(title);
    convSpacesBody = document.createElement("div");
    /* ONE sideways-scrolling row: wrapping chips grew with the space
     * count and, as a non-shrinking child of the 60dvh sheet, squeezed
     * #conv-list to nothing on a phone. */
    convSpacesBody.style.cssText =
      "display:flex;flex-wrap:nowrap;gap:8px;margin-top:8px;" +
      "overflow-x:auto;overflow-y:hidden;overscroll-behavior-x:contain;" +
      "padding-bottom:2px;";
    convSpacesEl.appendChild(convSpacesBody);
    convList.parentNode.insertBefore(convSpacesEl, convList);
  }

  function renderSpaces(body) {
    body = body || {};
    ensureSpacesSection();
    var shape = spModel.section(body.spaces, body.mux);
    convSpacesEl.style.display = shape.mode === "hidden" ? "none" : "";
    while (convSpacesBody.firstChild) {
      convSpacesBody.removeChild(convSpacesBody.firstChild);
    }
    if (shape.mode === "unsupported") {
      var note = document.createElement("div");
      note.style.cssText =
        "padding:4px 0;font-size:var(--fs-sm);color:var(--muted);font-style:italic;";
      /* Text node only: the names come from the server's own summary. */
      note.textContent = t("spaces.unsupported", { names: shape.names });
      convSpacesBody.appendChild(note);
      return;
    }
    if (!shape.rows.length) {
      var empty = document.createElement("div");
      empty.style.cssText =
        "padding:4px 0;font-size:var(--fs-sm);color:var(--muted);font-style:italic;";
      empty.textContent = t("spaces.empty");
      convSpacesBody.appendChild(empty);
      return;
    }
    for (var i = 0; i < shape.rows.length; i++) {
      renderSpaceRow(shape.rows[i]);
    }
  }

  function renderSpaceRow(space) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "cs-space" + (space.focused ? " current" : "");
    btn.style.cssText =
      "min-height:44px;padding:8px 12px;font-size:14px;font-weight:600;" +
      "color:var(--text);background:var(--chip-bg);border:1px solid " +
      (space.focused ? "var(--accent)" : "var(--line)") +
      ";border-radius:10px;display:inline-flex;align-items:center;gap:6px;" +
      "flex:0 0 auto;white-space:nowrap;";
    btn.setAttribute("data-space", space.workspace_id);
    if (space.cwd) btn.title = space.cwd;
    /* Text node only: labels are server data, never markup. */
    btn.textContent = space.label;
    if (space.focused) {
      var badge = document.createElement("span");
      badge.style.cssText =
        "font-size:11px;font-weight:700;color:var(--accent);" +
        "text-transform:uppercase;letter-spacing:.04em;";
      badge.textContent = t("spaces.current");
      btn.appendChild(badge);
    }
    btn.addEventListener("click", (function (row) {
      return function () { focusSpace(row); };
    })(space));
    convSpacesBody.appendChild(btn);
  }

  function focusSpace(space) {
    fetch("/workspace/focus", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workspace_id: space.workspace_id }),
    }))
      .then(function (resp) {
        if (resp.status === 200) return resp.json();
        maybeOfferPairing(resp);
        return resp.json().then(function () { return null; }, function () { return null; });
      })
      .then(function (body) {
        if (!body || !body.ok) {
          showToast(t("spaces.focus_failed"), 4000);
          return;
        }
        showToast(t("spaces.focused", { name: space.label }), 4000);
        closeConvSheet();
        refreshState();  /* the same refresh set a chip tap triggers */
      })
      .catch(function () { showToast(t("spaces.focus_failed"), 4000); });
  }

  /* The sheet answers to the operator LOOKING at it (the New sheet's
   * discipline): every open refetches roots+spaces+mux in the SAME one
   * round-trip the launch sheet rides; a failed read keeps the last
   * render — a read never toasts. */
  function refreshSpaces() {
    readFetch("/session/roots")
      .then(function (resp) { return resp.json(); })
      .then(renderSpaces)
      .catch(function () { /* keep the last render */ });
  }

  /* ---------------- Llamadas popup (2026-11-17) ----------------
   * The call history LEFT the drawer (it is not the main thing
   * mid-call): the 🕘 button beside the ✚ opens it as a sheet over
   * the drawer. Same contract as Conversaciones — ✕ / backdrop /
   * Escape / Android back all close it; focus returns to the trigger. */
  function setCallsSheet(open) {
    callsBackdrop.classList.toggle("open", open);
    callsSheetEl.classList.toggle("open", open);
    if (open) callsSheetEl.removeAttribute("inert");
    else callsSheetEl.setAttribute("inert", "");
  }

  function openCallsSheet() {
    if (callsSheetOpen) return;
    callsSheetOpen = true;
    setCallsSheet(true);
    if (callsUI) callsUI.refresh();  // the list opens current
    try { history.pushState({ herdrCallsSheet: true }, ""); } catch (err) { /* non-http */ }
    try { callsCloseBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function closeCallsSheet() {
    if (!callsSheetOpen) return;
    callsSheetOpen = false;
    setCallsSheet(false);
    if (history.state && history.state.herdrCallsSheet) history.back();  // pop our entry; popstate no-ops
    try { callsOpenBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  callsOpenBtn.addEventListener("click", openCallsSheet);
  callsCloseBtn.addEventListener("click", closeCallsSheet);
  callsBackdrop.addEventListener("click", closeCallsSheet);

  document.addEventListener("keydown", function (event) {
    /* Escape closes the topmost sheet — never from under the settings
     * sheet. The Llamadas popup can only sit on TOP (its sole trigger
     * lives in the drawer head, which every other sheet covers), so it
     * closes first. If no sheet is open and zen mode is active, escape
     * exits zen. */
    if (event.key !== "Escape") return;
    if (newSheetOpen) { closeNewSheet(); return; }
    if (callsSheetOpen) { closeCallsSheet(); return; }
    if (pendingSheetOpen) { closePendingSheet(); return; }
    if (convSheetOpen && !settingsOpen) { closeConvSheet(); return; }
    if (settingsOpen) { closeSettings(); return; }
    if (cockpitFullscreen) { setCockpitFullscreen(false); return; }
    if (settingsPanel && settingsPanel.get && settingsPanel.get().zen) {
      settingsPanel.setZen(false);
      return;
    }
  });

  /* ---------------- pending sheet ----------------
   * The pending announcements panel (#pending-panel, built further down)
   * used to be inserted into the document flow, so its appear/disappear
   * pushed the whole cockpit — the layout jump this sheet removes. It now
   * mounts inside #pending-sheet-body and is opened from the Ajustes
   * sheet (⚙ → Pendientes). Opening it hides Ajustes and REPLACES its
   * history entry (no orphan back press); ✕ / backdrop / Escape / Android
   * back all close it, returning focus to the ⚙ trigger. */

  function setPendingSheet(open) {
    pendingBackdrop.classList.toggle("open", open);
    pendingSheet.classList.toggle("open", open);
    if (open) pendingSheet.removeAttribute("inert");
    else pendingSheet.setAttribute("inert", "");
  }

  function openPendingSheet() {
    if (pendingSheetOpen) return;
    var fromSettings = settingsOpen;
    if (settingsOpen) {
      /* Hide Ajustes WITHOUT its own history.back(): the entry is reused
       * below, so the back stack gains no orphan. */
      settingsOpen = false;
      settingsSheet.classList.remove("open");
      settingsSheet.setAttribute("inert", "");
    }
    pendingSheetOpen = true;
    setPendingSheet(true);
    try {
      if (fromSettings) history.replaceState({ herdrPendingSheet: true }, "");
      else history.pushState({ herdrPendingSheet: true }, "");
    } catch (err) { /* non-http origins */ }
    try { pendingCloseBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function closePendingSheet() {
    if (!pendingSheetOpen) return;
    pendingSheetOpen = false;
    setPendingSheet(false);
    if (history.state && history.state.herdrPendingSheet) history.back();  // pop our entry; popstate no-ops
    try { settingsBtn.focus({ preventScroll: true }); } catch (err) { /* noop */ }
  }

  pendingOpenBtn.addEventListener("click", openPendingSheet);
  pendingCloseBtn.addEventListener("click", closePendingSheet);
  pendingBackdrop.addEventListener("click", closePendingSheet);

  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", function () {
      /* FR11: the drawer and the soft keyboard never coexist — EXCEPT
       * the approval card's edit box (T6): its textarea IS the flow, so
       * the drawer stays open while that keyboard is up. */
      if (drawerOpen && !approvalEditOpen() &&
          window.visualViewport.height < window.innerHeight * 0.75) closeDrawer();
    });
  }

  function startCallTimer() {
    stopCallTimer();
    callTimerEl.textContent = "00:00";
    timerTick = setInterval(function () {
      var s = Math.max(0, Math.floor((Date.now() - callStartedAt) / 1000));
      var m = Math.floor(s / 60);
      s = s % 60;
      callTimerEl.textContent = (m < 10 ? "0" + m : m) + ":" + (s < 10 ? "0" + s : s);
    }, 1000);
  }

  function stopCallTimer() {
    if (timerTick) { clearInterval(timerTick); timerTick = null; }
  }

  /* ---------------- wake lock (FR17) ---------------- */

  function requestWakeLock() {
    try {
      if (navigator.wakeLock && navigator.wakeLock.request) {
        navigator.wakeLock.request("screen").then(function (lock) {
          wakeLock = lock;
        }, function () { /* unsupported/denied: silent fail */ });
      }
    } catch (err) { /* unsupported: silent fail */ }
  }

  function releaseWakeLock() {
    if (wakeLock) {
      try { wakeLock.release(); } catch (err) { /* already released */ }
      wakeLock = null;
    }
  }

  document.addEventListener("visibilitychange", function () {
    /* Chrome silently drops wake locks on tab hide: re-acquire mid-call.
     * Android also freezes timers while the PWA is backgrounded or the
     * screen is off, so the 5s poll may be dead on return: repaint every
     * surface at once the moment the app is visible again. */
    if (document.visibilityState === "visible") {
      if (inCall) requestWakeLock();
      refreshOnResume();
    }
  });

  /* Resume/focus refresh (Android PWA): after a freeze, a page restore
   * or a focus change the periodic poll can be arbitrarily stale.
   * Throttled so a burst of events costs one refresh. */
  var lastResumeRefreshAt = 0;
  function refreshOnResume() {
    var now = Date.now();
    if (now - lastResumeRefreshAt < 1000) return;
    lastResumeRefreshAt = now;
    refreshState();
  }
  window.addEventListener("pageshow", refreshOnResume);
  window.addEventListener("focus", refreshOnResume);

  /* ---------------- diagnostics ---------------- */

  var diag = { lastPoll: null, errorKey: "diag.none" };
  var pollNetworkFailures = 0;
  var pollUnreachable = false;
  var paintOfflineBanner = function () {};

  /* @header-state-pure-start */
  /* PN-01 S1: the header picker label is a tiny machine over the poll
   * evidence. Boot = "connecting" (the HTML default); a pairing 403
   * = "locked" (the server answered, the device is the problem); two
   * consecutive transport failures = "offline"; fresh herd data =
   * "ready" (renderHerd paints the data label itself — apply() must
   * not fight it). Locked is the more specific verdict: a 403 proved
   * the server answers, so a later transport failure keeps "locked"
   * until a success clears it. apply(state, label) is the only seam
   * the wiring fills; no DOM beyond it. */
  function createHeaderState(apply) {
    var state = "connecting";
    var dataLabel = null;
    function set(next) {
      if (state === next) return;
      state = next;
      apply(next, dataLabel);
    }
    return {
      state: function () { return state; },
      locked: function () { set("locked"); },
      offline: function () {
        if (state === "locked") return;
        set("offline");
      },
      ready: function (label) {
        if (typeof label === "string" && label) dataLabel = label;
        if (state === "ready") {
          /* renderHerd repaints the label itself; re-emit only so an
           * observer hears the label change on the same state. */
          if (arguments.length > 0) apply("ready", dataLabel);
          return;
        }
        set("ready");
      },
      label: function () { return dataLabel; },
      /* PN-01 D1: re-emit the CURRENT verdict, unchanged. A locale change
       * repaints the static chrome (data-i18n) over this label, so the
       * wiring asks for the same state again — in the new language. It
       * never moves the state, so repeated 403s (whose locked() is a
       * same-state no-op) cannot leave a stale label behind. */
      repaint: function () { apply(state, dataLabel); },
    };
  }
  /* @header-state-pure-end */

  /* @lock-backoff-pure-start */
  /* PN-01 S2: while the device is locked (repeated pairing 403s), the
   * 5s state beat skips its fetches on an exponential schedule and
   * returns to the normal cadence on the first success (or pairing).
   * The model counts BEATS, not endpoint failures: one refused beat is
   * one fail(). The first two refused beats keep the normal beat (the
   * pairing offer may still be settling); from the third on the budget
   * doubles 1, 2, 4, 8 — capped at 8 (40s of quiet at the 5s beat,
   * roughly one fetch attempt per minute instead of twelve). */
  function backoffBeats(failures) {
    if (failures <= 2) return 0;
    return Math.min(8, Math.pow(2, failures - 3));
  }
  function createLockBackoff() {
    var failures = 0;
    var skipsLeft = 0;
    return {
      failures: function () { return failures; },
      fail: function () {
        failures += 1;
        skipsLeft = backoffBeats(failures);
      },
      ok: function () {
        failures = 0;
        skipsLeft = 0;
      },
      /* True when this beat must not fetch; each blocked beat consumes
       * one skip from the budget armed by the last refusal. */
      skipBeat: function () {
        if (skipsLeft > 0) {
          skipsLeft -= 1;
          return true;
        }
        return false;
      },
      skipsLeft: function () { return skipsLeft; },
    };
  }
  /* @lock-backoff-pure-end */

  /* PN-01 wiring: one header machine + one beat gate, fed by the SAME
   * poll evidence the diagnostics already classify (markPollError /
   * markPollOk). beatRefused dedupes the five endpoints of one beat
   * into a single fail(). */
  var headerState = createHeaderState(function (state, label) {
    paintHeaderState(state, label);
  });
  var lockBackoff = createLockBackoff();
  var beatRefused = false;

  function paintHeaderState(state) {
    if (state === "ready") return;  // renderHerd owns the data label
    panePickerLabel.textContent =
      state === "locked" ? t("header.locked") :
      state === "offline" ? t("header.offline") :
      t("header.connecting");
  }

  function noteServerReachable() {
    pollNetworkFailures = 0;
    if (pollUnreachable) {
      pollUnreachable = false;
      paintOfflineBanner();
    }
  }

  function markPollOk() {
    noteServerReachable();
    lockBackoff.ok();  // PN-01 S2: a success returns the beat to normal
    diag.lastPoll = new Date();
    diag.errorKey = "diag.none";
    renderDiag();
  }

  function markPollError(scope, err) {
    var msg = err && err.message ? err.message : String(err);
    diag.lastPoll = new Date();
    diag.lastError = scope + ": " + msg;
    renderDiag();
    if (scope !== "view" && scope !== "conversación" && scope !== "herd") return;
    var status = msg.indexOf("HTTP ") === 0 ? parseInt(msg.slice(5), 10) : null;
    if (status === 403) {
      /* PN-01 S1: a pairing refusal is NOT an outage — the header says
       * locked, and the beat gate arms its back-off. Once per beat: the
       * five endpoints of one beat refuse together. */
      headerState.locked();
      if (!beatRefused) {
        beatRefused = true;
        lockBackoff.fail();
      }
      return;
    }
    if (status !== null) return;  // server errors are not connectivity
    pollNetworkFailures += 1;
    if (pollNetworkFailures >= 2 && !pollUnreachable) {
      pollUnreachable = true;
      paintOfflineBanner();
    }
    if (pollNetworkFailures >= 2) headerState.offline();
  }

  function renderDiag() {
    if (!diagStatus) return;
    var when = diag.lastPoll ? diag.lastPoll.toLocaleTimeString() : "—";
    diagStatus.textContent = t("diag.status", { when: when, error: diag.lastError || t(diag.errorKey) });
  }

  function safeRender(name, fn) {
    var args = Array.prototype.slice.call(arguments, 2);
    try {
      fn.apply(null, args);
    } catch (err) {
      markPollError(name, err);
    }
  }

  /* ---------------- formatted reader (reader-always-formatted) ----------------
   * reader.js owns the snapshot/generation discipline; this wiring feeds
   * it identity changes, requests the rendered snapshot on surface load
   * AND on every 5s refresh (formatted reading is the DEFAULT; "ver más"
   * is truncation-only and never gates the fetch), and re-applies held
   * HTML by the same role+text content key renderGlance reconciles on. */

  /* The rendered snapshots are READS: once a device is paired the brain
   * gates reads too (S11), so they ride readFetch (device bearer + the
   * pairing offer on a 403) like every other poll. A bare fetch got 403
   * on a paired phone and silently dropped the formatted view and its
   * tap-to-listen anchors. readFetch is a hoisted declaration: the lookup
   * happens per request, after the pairing card exists. */
  function readerHttp(url) { return readFetch(url); }
  var reader = Reader.createReader({ doc: document, http: readerHttp });
  /* The call drawer renders the CALL transcript, not the pane transcript:
   * a second reader instance mounts /call-history/rendered — the same
   * mount/neutralize/harden contracts, content-keyed by role+text (the
   * ReaderCache is text-hash-based, so pane-transcript overlap stays a
   * cache hit). Identity is stable ("call-history"); the snapshot is
   * replaced wholesale per fetch. */
  var callReader = Reader.createReader({
    doc: document,
    http: readerHttp,
    renderedUrl: function () { return "/call-history/rendered"; },
  });
  var mermaidViewer = typeof MermaidViewer !== "undefined"
    ? MermaidViewer.createMermaidViewer({
        doc: document,
        mermaid: typeof mermaid !== "undefined" ? mermaid : null,
        root: document.body,
        theme: document.documentElement.getAttribute("data-theme") || "dark"
      })
    : null;
  var ttsEngine = typeof TtsEngine !== "undefined"
    ? TtsEngine.createTtsEngine({
        doc: document,
        win: window,
        getActiveContainer: function () {
          if (typeof drawer !== "undefined" && drawer && drawerOpen) {
            return conv;
          }
          var assistantContents = glanceTurns.querySelectorAll(".gturn.assistant .reader-content");
          if (assistantContents.length > 0) {
            return assistantContents[assistantContents.length - 1];
          }
          return glanceTurns;
        },
        onSpeechStateChange: function (ev) {
          if (ev.isPlaying) {
            if (inCall && (callState === "listening" || callState === "confirming")) {
              stopListening();
              setCallState("speaking");
            }
          } else if (inCall && callState === "speaking" && !audioBusy && !speechCtl.activeId()) {
            setCallState(micBaseState());
            startListening();
          }
        }
      })
    : null;
  if (ttsEngine) {
    ttsEngine.injectUI(document.body);
  }
  var readerPane = null;
  var readerSession = null;
  var lastConversationData = null;
  var glanceReplay = null;
  var glanceTap = null;
  var glanceIntentGeneration = 0;
  var readerNativeControl = "a, code, pre, button, input, textarea, select, summary, audio, video, " +
    "[contenteditable]:not([contenteditable='false']), [role='link'], [role='textbox'], .mermaid-card, .mermaid-card *";

  function cancelGlanceTap() {
    // Explicit retirement invalidates intent; natural media completion does not.
    glanceIntentGeneration++;
    if (glanceTap !== null) clearTimeout(glanceTap);
    glanceTap = null;
  }

  function clearGlanceSelection(turn) {
    reader.clearPaintedRanges(turn);   // owned range marks unwrap and heal first
    turn.querySelectorAll(".tts-selected").forEach(function (control) {
      control.classList.remove("tts-selected");
      if (control.getAttribute("role") === "button") control.setAttribute("aria-pressed", "false");
    });
  }

  function prepareReaderControls(content) {
    content.querySelectorAll(".tts-sent, .tts-sent-cont").forEach(function (control) {
      var index = control.getAttribute("data-sent-idx");
      if (!/^(0|[1-9]\d*)$/.test(index) || control.closest(readerNativeControl)) return;
      control.tabIndex = 0;
      control.setAttribute("role", "button");
      control.setAttribute("aria-label", t("glance.replay_from", { n: Number(index) + 1 }));
      control.setAttribute("aria-pressed", control.classList.contains("tts-selected") ? "true" : "false");
    });
  }

  function glanceReplayTurn(plan) {
    var owner = glanceReplay;
    if (!owner || owner.plan !== plan || !glanceTurns.contains(owner.turn) ||
        owner.readerGeneration !== reader.currentGeneration()) return null;
    var body = owner.turn.querySelector(".gt-text");
    if (!body || body.textContent !== owner.rawText) return null;
    var content = owner.turn.querySelector(".reader-content");
    if (owner.readerText !== null && (!content || content.textContent !== owner.readerText ||
        owner.turn.readerHtml !== owner.readerHtml)) return null;
    if (owner.reading) {
      // Validate the immutable synthesis boundary, never the active highlight.
      var current = reader.readableReplay(content, owner.sentIdx === null ? undefined : owner.sentIdx);
      if (current.rawText !== plan.rawText || current.sentences.length !== owner.reading.sentences.length) return null;
      for (var i = 0; i < current.sentences.length; i++) {
        var before = owner.reading.sentences[i];
        var after = current.sentences[i];
        if (before.sentIdx !== after.sentIdx || before.raw[0] !== after.raw[0] || before.raw[1] !== after.raw[1]) return null;
      }
      // Marks are transparent to the extraction; rebinding adopts the fresh
      // leaf nodes so a remount repaints the CURRENT range, not the initial one.
      owner.reading = current;
    }
    return owner.turn;
  }

  function pressReaderAnchors(content, sentIdx) {
    // The owning anchor keeps its button affordance while only the popup
    // window's own text carries the green range marks.
    if (sentIdx === null || sentIdx === undefined) return;
    content.querySelectorAll('[data-sent-idx="' + String(sentIdx) + '"]').forEach(function (anchor) {
      if (anchor.getAttribute("role") === "button") anchor.setAttribute("aria-pressed", "true");
    });
  }

  function syncGlanceReplay() {
    if (!glanceReplay) return;
    var state = karaokeCtl.state();
    if (state.plan !== glanceReplay.plan) {
      clearGlanceSelection(glanceReplay.turn);
      glanceReplay = null;
      return;
    }
    var turn = glanceReplayTurn(state.plan);
    if (!turn) { cancelGlanceTap(); karaokeCtl.detach(state.ownerTurnId); return; }
    var content = turn.querySelector(".reader-content");
    if (content && glanceReplay.activeRaw && glanceReplay.reading) {
      // Green paints the shared popup chunk's raw interval — the exact
      // visible portion(s) inside the owning anchor/content — never the
      // whole sentence anchor (one anchor can hold several windows).
      reader.paintRawRange(content, glanceReplay.reading,
        glanceReplay.activeRaw[0], glanceReplay.activeRaw[1]);
      prepareReaderControls(content);
      pressReaderAnchors(content, glanceReplay.activeSentIdx);
    } else clearGlanceSelection(turn);
  }

  function selectGlanceReplay(turn, sentIdx, wholeAnswer) {
    cancelGlanceTap();
    if (!glanceTurns.contains(turn) || !turn.classList.contains("assistant")) return;
    var content = turn.querySelector(".reader-content");
    var body = turn.querySelector(".gt-text");
    if (!body) return;
    var rawText = body.textContent;
    if (wholeAnswer !== true && (sentIdx === null || sentIdx === undefined)) return;
    var reading = content ? reader.readableReplay(content, wholeAnswer === true ? undefined : sentIdx) : null;
    var text = reading ? reading.rawText : wholeAnswer === true ? rawText : "";
    if (!text.trim()) return; // Invalid boundaries never fall back to the full turn.
    // Every activation gets a fresh plan, even equal sentences in the same turn.
    var plan = Karaoke.createPlan("glance-" + (++karaokeTurnSequence), text);
    if (glanceReplay) clearGlanceSelection(glanceReplay.turn);
    glanceReplay = { turn: turn, plan: plan, reading: reading, activeSentIdx: null, activeRaw: null,
      rawText: rawText,
      readerGeneration: reader.currentGeneration(), readerHtml: turn.readerHtml,
      readerText: content ? content.textContent : null };
    Object.defineProperty(glanceReplay, "sentIdx", { value: wholeAnswer === true ? null : sentIdx });
    selectOwnedKaraoke(plan, 0); // Suffix audio always starts at zero, never a full-answer seek.
  }

  function readerControl(event) {
    var control = event.target.closest(".tts-sent, .tts-sent-cont");
    var content = control && control.closest(".reader-content");
    var turn = content && content.closest(".gturn.assistant");
    return turn && glanceTurns.contains(turn) && !event.target.closest(readerNativeControl) ? control : null;
  }

  function readerNativeOperation(event) {
    var selection = window.getSelection();
    return event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
      (selection && !selection.isCollapsed);
  }

  function playReaderWithBrowser(event, content) {
    if (!ttsEngine || !ttsEngine.supported) return false;
    if (ttsEngine.state.activeContainer !== content) ttsEngine.indexContainer(content);
    var hit = (document.elementFromPoint && event.clientX !== undefined)
      ? document.elementFromPoint(event.clientX, event.clientY) : null;
    var target = (hit || event.target).closest(".tts-sentence, [data-tts-id]");
    var rawId = target && target.getAttribute("data-tts-id");
    var id = rawId ? parseInt(rawId, 10) : NaN;
    var index = isNaN(id) ? -1 : ttsEngine.state.sentences.findIndex(function (s) { return s.id === id; });
    if (!ttsEngine.state.sentences.length) return false;
    if (audioBusy || glanceReplay || karaokeCtl.state().plan || speechCtl.activeId()) stopAudio();
    ttsEngine.playFromIndex(index < 0 ? 0 : index);
    return true;
  }

  // Delegate once on the stable root: polling/remounts never multiply handlers.
  var glancePress = null;
  var glanceSuppressed = false;
  glanceTurns.addEventListener("pointerdown", function (event) {
    cancelGlanceTap();
    glanceSuppressed = event.button !== 0;
    glancePress = { x: event.clientX, y: event.clientY, time: performance.now() };
  });
  glanceTurns.addEventListener("pointermove", function (event) {
    if (glancePress && Math.hypot(event.clientX - glancePress.x, event.clientY - glancePress.y) > 8) glanceSuppressed = true;
  });
  glanceTurns.addEventListener("pointerup", function () {
    if (glancePress && performance.now() - glancePress.time >= 500) glanceSuppressed = true;
    glancePress = null;
  });
  ["pointercancel", "dragstart", "contextmenu", "dblclick"].forEach(function (name) {
    glanceTurns.addEventListener(name, function () {
      cancelGlanceTap();
      glanceSuppressed = true;
      glancePress = null;
    });
  });
  glanceTurns.addEventListener("click", function (event) {
    var control = readerControl(event);
    if (!control || event.button !== 0 || event.detail > 1 || glanceSuppressed || readerNativeOperation(event)) return;
    var turn = control.closest(".gturn.assistant");
    var content = control.closest(".reader-content");
    var text = content.textContent;
    var readerGeneration = reader.currentGeneration();
    cancelGlanceTap();
    var generation = glanceIntentGeneration;

    // Click sobre el texto → TTS del navegador (Web Speech), como la
    // documentación de modular-saas (RFC-02): indexa el turno bajo demanda,
    // abre la barra y habla AL INSTANTE. El servidor queda sólo como
    // fallback: navegador sin Web Speech o contenido sin frases indexables.
    if (playReaderWithBrowser(event, content)) return;

    // Fallback de reproducción previa con servidor
    glanceTap = setTimeout(function () {
      glanceTap = null;
      if (!control.isConnected || generation !== glanceIntentGeneration ||
          readerGeneration !== reader.currentGeneration() || content.textContent !== text ||
          readerNativeOperation(event)) return;
      selectGlanceReplay(turn, control.getAttribute("data-sent-idx"));
    }, 500);
  });
  glanceTurns.addEventListener("keydown", function (event) {
    var control = readerControl(event);
    if (!control || event.target !== control || event.repeat ||
        (event.key !== "Enter" && event.key !== " ") || readerNativeOperation(event)) return;
    event.preventDefault();
    glanceSuppressed = false;
    selectGlanceReplay(control.closest(".gturn.assistant"), control.getAttribute("data-sent-idx"));
  });
  function readerSync(pane, session) {
    /* Identity change: reader.js discards the held snapshot as a unit
     * (generation bump), so held-HTML lookups go null until the new
     * pane's rendered payload arrives — text always shows first. */
    if (reader.syncIdentity(pane, session)) {
      cancelGlanceTap();
      if (glanceReplay) karaokeCtl.detach(glanceReplay.plan.turnId);
    }
  }

  function requestReaderSnapshot() {
    if (!readerPane) return;   /* nothing resolved yet: plain text stays */
    reader.loadRendered(readerPane, readerSession).then(function (turns) {
      if (!turns) return;      /* stale (discarded) or failed: keep text */
      /* Mount every turn through renderGlance: mountReader re-applies
       * held html per content key while still-cold turns keep text
       * (progressive fill across the poll cycle). */
      safeRender("glance", renderGlance, lastConversationData);
      /* PN-07: the history turns ride the same snapshot — re-reconcile
       * the visible rows so a cold turn upgrades to its card (or a
       * carded run falls back) the moment the rendered payload lands. */
      reconcileHistoryCards();
      paintHistoryMatches();
    });
  }

  function mountReader(el, turn) {
    if (!turn) return;
    var html = reader.htmlFor(turn.role, turn.text);
    var content = el.querySelector(".reader-content");
    if (!html) {
      if (content) content.remove();   /* no formatted payload: plain text */
      el.readerHtml = null;
      el.classList.remove("has-rendered");
      syncGlanceReplay();
      return;
    }
    if (!content) {
      content = document.createElement("div");
      content.className = "reader-content";
      el.appendChild(content);
    }
    el.classList.add("has-rendered");
    var target = content;
    if (el.readerHtml !== html || !content.childNodes.length) {
      safeRender("reader", function (pair) {
        reader.mountTurn(target, pair);  /* insertion throw degrades like any render */
      }, { text: turn.text, html: html });
    }
    el.readerHtml = html;
    if (turn.role === "assistant") prepareReaderControls(content);
    if (mermaidViewer && content) {
      mermaidViewer.renderIn(content);
    }
    syncGlanceReplay();  }

  /* ---------------- conversation (drawer body) ---------------- */

  function updateGhost() {
    /* FR9: ghost bubble until the first turn of the call. */
    var ghost = document.getElementById("ghost-bubble");
    var hasTurns = !!conv.querySelector(".turn");
    if (!hasTurns && !ghost) {
      ghost = document.createElement("div");
      ghost.id = "ghost-bubble";
      ghost.textContent = t("ghost.hint");
      conv.appendChild(ghost);
    } else if (hasTurns && ghost) {
      ghost.remove();
    }
  }

  /* Turn element builder shared by addTurn (live appends) and the
   * call-history prepend path, so every turn renders identical DOM.
   * ts is the persisted /call-history timestamp (pagination cursor);
   * live turns carry none. */
  function buildTurnEl(role, text, ts) {
    var turn = document.createElement("div");
    turn.className = "turn " + role;
    if (ts) turn.setAttribute("data-ts", ts);
    var who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "user" ? t("reader.you") : t("reader.brain");
    var body = document.createElement("span");
    body.textContent = text;
    turn.appendChild(who);
    turn.appendChild(body);
    if (role === "brain") mountMainKaraoke(turn, body, text);
    /* Formatted reader mount (call-chat-formatted): the drawer renders the
     * same server-rendered HTML the glance does. rawRole/rawText pin the
     * content key the snapshot repaint re-uses; at build time the html is
     * usually still absent, so the raw surface shows and the next snapshot
     * upgrades it (progressive fill). */
    turn.rawRole = role;
    turn.rawText = text;
    mountCallReader(turn, role, text);
    scheduleCallReaderSnapshot();
    return turn;
  }

  /* Mount (or unmount) the reader surface on ONE call-drawer turn. All
   * construction is delegated to reader.mountTurn: innerHTML stays a
   * reader.js contract, never re-implemented here. The raw body span is
   * never touched — only hidden by CSS while .has-rendered. */
  function mountCallReader(turn, role, text) {
    var state = karaokeCtl.state();
    if (turn.karaokePlan && state.plan === turn.karaokePlan) return;
    /* The drawer speaks user/brain; the history payload speaks
     * user/assistant — one role hop keeps the snapshot content key. */
    var html = callReader.htmlFor(role === "brain" ? "assistant" : role, text);
    var content = turn.querySelector(".reader-content");
    if (!html) {
      if (content) content.remove();
      if (turn.readerHtml) {
        turn.readerHtml = null;
        turn.classList.remove("has-rendered");
      }
      return;
    }
    if (turn.readerHtml === html && content) return;   /* already mounted */
    if (!content) {
      content = document.createElement("div");
      content.className = "reader-content";
      turn.appendChild(content);
    }
    turn.classList.add("has-rendered");
    callReader.mountTurn(content, { text: text, html: html });
    turn.readerHtml = html;
    if (role === "brain") prepareReaderControls(content);
    if (mermaidViewer && content) mermaidViewer.renderIn(content);
  }

  function drawerReaderControl(event) {
    var control = event.target.closest(".tts-sent, .tts-sent-cont");
    var content = control && control.closest(".reader-content");
    var turn = content && content.closest(".turn.brain");
    return turn && conv.contains(turn) && !event.target.closest(readerNativeControl) ? control : null;
  }

  function replayDrawerSuffix(control) {
    var content = control.closest(".reader-content");
    var reading = callReader.readableReplay(content, control.getAttribute("data-sent-idx"));
    if (reading.rawText.trim()) {
      stopAudio();
      speakText(reading.rawText, "brain");
    }
  }

  function activateDrawerReader(event, control) {
    if (readerNativeOperation(event)) return;
    if (playReaderWithBrowser(event, control.closest(".reader-content"))) return;
    replayDrawerSuffix(control);
  }

  var drawerPress = null;
  var drawerSuppressed = false;
  conv.addEventListener("pointerdown", function (event) {
    drawerSuppressed = event.button !== 0;
    drawerPress = { x: event.clientX, y: event.clientY, time: performance.now() };
  });
  conv.addEventListener("pointermove", function (event) {
    if (drawerPress && Math.hypot(event.clientX - drawerPress.x, event.clientY - drawerPress.y) > 8) drawerSuppressed = true;
  });
  conv.addEventListener("pointerup", function () {
    if (drawerPress && performance.now() - drawerPress.time >= 500) drawerSuppressed = true;
    drawerPress = null;
  });
  ["pointercancel", "dragstart", "contextmenu", "dblclick"].forEach(function (name) {
    conv.addEventListener(name, function () { drawerSuppressed = true; drawerPress = null; });
  });
  conv.addEventListener("click", function (event) {
    var control = drawerReaderControl(event);
    if (!control || event.button !== 0 || event.detail > 1 || drawerSuppressed) return;
    activateDrawerReader(event, control);
  });
  conv.addEventListener("keydown", function (event) {
    var control = drawerReaderControl(event);
    if (!control || event.target !== control || event.repeat ||
        (event.key !== "Enter" && event.key !== " ") || readerNativeOperation(event)) return;
    event.preventDefault();
    /* Keyboard has no pointer position: like the glance reader, replay the
     * focused sentence's suffix from the server instead of guessing a hit. */
    replayDrawerSuffix(control);
  });

  /* Snapshot repaint for the WHOLE drawer: re-run the mount decision for
   * every real turn (skips the ghost bubble and announce/system rows by
   * the rawText marker). Cheap: htmlFor is a held-snapshot lookup. */
  function paintCallTurnsReader() {
    var turns = conv.querySelectorAll(".turn");
    for (var i = 0; i < turns.length; i++) {
      if (typeof turns[i].rawText !== "string") continue;
      mountCallReader(turns[i], turns[i].rawRole || "brain", turns[i].rawText);
    }
  }

  /* Call-transcript snapshot fetch, burst-collapsed: buildTurnEl fires on
   * every turn (boot repaint adds 25 in a tight loop) and one trailing
   * timer turns each burst into ONE fetch. The new call-history/rendered
   * page answers from the warm ReaderCache whenever it can; a turn that
   * misses the render budget keeps its raw text and formats on a later
   * cycle (progressive fill). */
  var callReaderTimer = null;
  function scheduleCallReaderSnapshot() {
    if (callReaderTimer) return;
    callReaderTimer = setTimeout(function () {
      callReaderTimer = null;
      callReader.loadRendered("call-history", null).then(function (turns) {
        if (!turns) return;   /* stale or failed: raw text stays */
        paintCallTurnsReader();
      });
    }, 60);
  }

  var karaokeTurnSequence = 0;

  function mountMainKaraoke(turn, body, text) {
    var plan = Karaoke.createPlan("brain-" + (++karaokeTurnSequence), text);
    turn.karaokePlan = plan;
    turn.setAttribute("data-karaoke-turn", plan.turnId);
    if (!plan.chunks.length) return; // raw whitespace stays visible, without empty audio.
    body.textContent = "";
    plan.chunks.forEach(function (chunk) {
      var control = document.createElement("span");
      control.className = "karaoke-chunk";
      control.textContent = text.slice(chunk.raw[0], chunk.raw[1]);
      control.tabIndex = 0;
      control.setAttribute("role", "button");
      control.setAttribute("data-ordinal", chunk.ordinal);
      control.setAttribute("aria-label", t("glance.replay_piece", { n: chunk.ordinal, total: plan.chunks.length }));
      control.setAttribute("aria-pressed", "false");
      var press = null;
      var suppressed = false;
      control.addEventListener("pointerdown", function (event) {
        suppressed = event.button !== 0;
        press = { x: event.clientX, y: event.clientY, time: performance.now() };
      });
      control.addEventListener("pointermove", function (event) {
        if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 8) suppressed = true;
      });
      control.addEventListener("pointerup", function () {
        if (press && performance.now() - press.time >= 500) suppressed = true;
        press = null;
      });
      ["pointercancel", "dragstart", "contextmenu"].forEach(function (name) {
        control.addEventListener(name, function () { suppressed = true; press = null; });
      });
      function nativeOperation(event) {
        var selection = window.getSelection();
        return event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
          (selection && !selection.isCollapsed) ||
          event.target.closest("a, code, pre, button, input, textarea, select, summary, audio, video, [contenteditable='true'], [role='link'], [role='textbox']");
      }
      control.addEventListener("click", function (event) {
        if (event.button !== 0 || event.detail > 1 || suppressed || nativeOperation(event)) return;
        selectMainKaraoke(plan, chunk.globalIndex);
      });
      control.addEventListener("keydown", function (event) {
        if (event.target !== control || event.repeat || (event.key !== "Enter" && event.key !== " ") || nativeOperation(event)) return;
        event.preventDefault(); // Space selects once, without scrolling the conversation.
        suppressed = false;
        selectMainKaraoke(plan, chunk.globalIndex);
      });
      body.appendChild(control);
    });
    var button = document.createElement("button");
    button.type = "button";
    button.className = "replay-btn";
    button.textContent = t("glance.replay");
    button.setAttribute("aria-label", t("tts.read_this"));
    button.title = t("tts.read_aloud");
    button.addEventListener("click", function (event) {
      event.stopPropagation();
      if (ttsEngine && ttsEngine.supported && ttsEngine.state.isOpen) {
        ttsEngine.indexContainer(body);
        if (ttsEngine.state.sentences.length > 0) {
          ttsEngine.playFromIndex(0);
          return;
        }
      }
      selectMainKaraoke(plan, 0);
    });
    turn.appendChild(button);
  }
  function addTurn(role, text, ts) {
    var ghost = document.getElementById("ghost-bubble");
    if (ghost) ghost.remove();
    conv.appendChild(buildTurnEl(role, text, ts));
    conv.scrollTop = conv.scrollHeight;
  }

  /* S7 (PRD-05/D10): a rejoined turn re-dispatches the WHOLE utterance
   * after its first segment already rendered a user bubble — the whole
   * text REPLACES that bubble instead of stacking a duplicate turn.
   * Returns false when there is no prior user bubble (the caller falls
   * back to a plain addTurn). */
  function replaceLastUserTurn(text) {
    var turns = conv.querySelectorAll(".turn.user");
    var last = turns.length ? turns[turns.length - 1] : null;
    if (!last) return false;
    var body = last.children.length > 1 ? last.children[1] : null;
    if (!body) return false;
    body.textContent = text;
    last.rawText = text;
    mountCallReader(last, "user", text);
    scheduleCallReaderSnapshot();
    conv.scrollTop = conv.scrollHeight;
    return true;
  }

  function showThinkingBubble() {
    removeThinkingBubble();
    var ghost = document.getElementById("ghost-bubble");
    if (ghost) ghost.remove();
    var bubble = document.createElement("div");
    bubble.id = "thinking-bubble";
    bubble.className = "turn brain thinking";
    var who = document.createElement("span");
    who.className = "who";
    who.textContent = t("reader.brain");
    var content = document.createElement("span");
    content.className = "thinking-label";
    content.textContent = t("strip.thinking");
    bubble.appendChild(who);
    bubble.appendChild(content);
    conv.appendChild(bubble);
    conv.scrollTop = conv.scrollHeight;
  }

  function removeThinkingBubble() {
    var bubble = document.getElementById("thinking-bubble");
    if (bubble) bubble.remove();
  }

  /* ---------------- ver-más (older call turns) ---------------- */

  function firstTurnEl() {
    return conv.querySelector(".turn");
  }

  /* Pagination cursor: the ts of the oldest rendered history turn.
   * History turns are prepended above live ones, so the FIRST
   * .turn[data-ts] in document order is always the oldest. */
  function historyCursor() {
    var oldest = conv.querySelector(".turn[data-ts]");
    return oldest ? oldest.getAttribute("data-ts") : null;
  }

  /* (Re)creates the pager button ABOVE the first turn; removed first so
   * every repaint rebuilds it from the current cursor. */
  function mountHistoryMoreBtn(hasMore) {
    var prev = conv.querySelector(".history-more");
    if (prev) prev.remove();
    if (!hasMore) return;
    var cursor = historyCursor();
    if (!cursor) return;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "history-more";
    btn.textContent = t("glance.more");
    btn.setAttribute("aria-label", t("glance.more_aria"));
    btn.setAttribute("data-before", cursor);
    btn.addEventListener("click", onHistoryMore);
    var first = firstTurnEl();
    if (first) conv.insertBefore(btn, first);
    else conv.appendChild(btn);
  }

  function onHistoryMore(event) {
    event.stopPropagation();
    var btn = event.currentTarget;
    var cursor = btn.getAttribute("data-before");
    if (!cursor) { btn.remove(); return; }
    /* The raw ts contains "+" (UTC offset): encode it or the server
     * would read it as a space and mis-parse the cursor. */
    readFetch("/call-history?before=" + encodeURIComponent(cursor) + "&limit=25")
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        var turns = (data && data.turns) || [];
        if (!turns.length) { btn.remove(); return; }
        /* Anchor the viewport: record the scroll geometry, prepend the
         * older page above, then shift scrollTop by exactly the height
         * the mutation added — the visible turns stay in place. */
        var prevHeight = conv.scrollHeight;
        var prevTop = conv.scrollTop;
        var frag = document.createDocumentFragment();
        for (var i = 0; i < turns.length; i++) {
          frag.appendChild(buildTurnEl(
            turns[i].role === "user" ? "user" : "brain",
            turns[i].text,
            turns[i].ts
          ));
        }
        var first = firstTurnEl();
        if (first) conv.insertBefore(frag, first);
        else conv.appendChild(frag);
        conv.scrollTop = prevTop + (conv.scrollHeight - prevHeight);
        if (data && data.has_more) {
          btn.setAttribute("data-before", turns[0].ts);
        } else {
          btn.remove();
        }
      })
      .catch(function (err) {
        console.warn("call history ver-más failed:", err);
      });
  }

  /* FR13: SSE announcements append a VISUALLY DISTINCT bubble to the call. */
  function addAnnouncementTurn(label, text) {
    var ghost = document.getElementById("ghost-bubble");
    if (ghost) ghost.remove();
    var turn = document.createElement("div");
    turn.className = "turn announce";
    var who = document.createElement("span");
    who.className = "who";
    who.textContent = t("announce.who", { label: label || t("announce.label_default") });
    var body = document.createElement("span");
    body.textContent = text || "";
    turn.appendChild(who);
    turn.appendChild(body);
    attachReplay(turn, function () { return text; }, label || t("reader.agent"));
    conv.appendChild(turn);
    conv.scrollTop = conv.scrollHeight;
  }

  /* System-styled drawer turn (PRD action-approval-gate §6): quiet,
   * muted, centered — the UI notes what the voice deliberately never
   * says (e.g. the silent gate expiry). */
  function addSystemTurn(text) {
    var ghost = document.getElementById("ghost-bubble");
    if (ghost) ghost.remove();
    var turn = document.createElement("div");
    turn.className = "turn system";
    turn.textContent = text;
    conv.appendChild(turn);
    conv.scrollTop = conv.scrollHeight;
  }

  /* Replay pill on EVERY speakable turn (call turns and glance turns):
   * removal is scoped to the turn, never to the container, so older
   * turns keep their own button. getText resolves the text at tap time
   * (the glance turns already carry the full /conversation text, so no
   * extra fetch is needed). */
  function attachReplay(turn, getText, label) {
    var prev = turn.querySelector(".replay-btn");
    if (prev) prev.remove();
    var btn = document.createElement("button");
    btn.className = "replay-btn";
    btn.type = "button";
    btn.setAttribute("aria-label", t("tts.read_this"));
    btn.title = t("tts.read_aloud");
    btn.textContent = "🔊 Escuchar";
    btn.addEventListener("click", function (event) {
      event.stopPropagation();  // never bubble into container-level taps
      if (btn.disabled) return;

      if (turn.matches("#glance-turns .gturn.assistant")) {
        if (ttsEngine && ttsEngine.supported && ttsEngine.state.isOpen) {
          var content = turn.querySelector(".reader-content");
          if (content) {
            if (ttsEngine.state.activeContainer !== content) {
              ttsEngine.indexContainer(content);
            }
            if (ttsEngine.state.sentences.length > 0) {
              ttsEngine.playFromIndex(0);
              return;
            }
          }
        }
        selectGlanceReplay(turn, null, true);
        return;
      }      // Loading state: /tts synthesis takes seconds on mobile; without
      // this the tap looks dead. The button recovers as soon as the
      // audio is enqueued (or the request fails — banner already shown).
      btn.disabled = true;
      btn.setAttribute("aria-busy", "true");
      btn.textContent = t("strip.synthesizing");
      var restore = function () {
        btn.disabled = false;
        btn.removeAttribute("aria-busy");
        btn.textContent = "🔊 Escuchar";
      };
      Promise.resolve(getText())
        .then(function (text) { return speakText(text, label); })
        .then(restore, restore);
    });
    turn.appendChild(btn);
  }

  function speakText(text, label) {
    // Returns the request chain so callers can react to completion
    // (the replay button restores itself once audio is enqueued).
    /* Multi-piece TTS (2026-09-25): POST /tts validates max_length=8000
     * per request, so a longer turn died as HTTP 422 with no audio.
     * Product decision: no client-side reading limit — the text we have
     * is the text we read. The turn is split at sentence boundaries into
     * <=8000 pieces, synthesized sequentially (one queue item each); a
     * failed piece only banners and the remaining pieces still play.
     * The teleprompter keeps GLOBAL window numbering across pieces:
     * each item carries chunkOffset = windows emitted by earlier pieces. */
    var pieces = window.Toast && typeof window.Toast.splitForTts === "function"
      ? window.Toast.splitForTts(text, 8000)
      : [text];
    if (!pieces.length) pieces = [text];   // empty text: today's exact single request
    var plans = [];
    var offset = 0;
    pieces.forEach(function (piece) {
      var chunks = window.Toast && typeof window.Toast.chunkifyText === "function"
        ? window.Toast.chunkifyText(piece)
        : [piece];
      if (!chunks.length) chunks = [piece];
      plans.push({ piece: piece, chunks: chunks, offset: offset });
      offset += chunks.length;
    });
    var single = plans.length === 1;   // short turns: banner wording and behavior EXACTLY as before
    var chain = Promise.resolve();
    plans.forEach(function (plan) {
      chain = chain.then(function () {
        return readFetch("/tts", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ text: plan.piece })
        })
          .then(function (resp) {
            if (!resp.ok) {
              showBanner(single
                ? t("tts.synth_failed", { status: resp.status })
                : t("tts.synth_failed_part", { status: resp.status }));
              return;
            }
            return resp.json().then(function (data) {
              /* Replay teleprompter (2026-09-25 product decision): the
               * toast shows ONLY a ~2-line window of the text and follows
               * the playback — the full text stays in the turn (drawer).
               * Plain-text windows, the wanted "formato antiguo": the
               * reader-html branch is GONE from this replay path (watcher
               * announcements elsewhere never had it). Guarded module
               * lookup: a missing Toast falls back to one full window. */
              enqueueAudio(data.audio_url, {
                label: label || t("reader.agent"),
                text: plan.piece,
                chunks: plan.chunks,
                chunkOffset: plan.offset
              });
            });
          })
          .catch(function () {
            showBanner(single
              ? t("tts.synth_retry")
              : t("tts.synth_retry_part"));
          });
      });
    });
    return chain;
  }

  function showBanner(message) {
    bannerEl.textContent = message;
    bannerEl.classList.remove("hidden");
  }

  function hideBanner() {
    bannerEl.classList.add("hidden");
  }

  function showMicNote(message) {
    micNote.textContent = message;
    micNote.classList.remove("hidden");
  }

  function enterTextMode(reason) {
    if (textMode) return;
    textMode = true;
    /* PRD-02: name the call-ender in the diag timeline — a call that
     * "ends itself" on the device must be attributable from one look. */
    if (inCall) {
      voiceTimelinePush("call_end", "text-mode");
      endCall();  // endCall closes the drawer (AC4/AC11)
    } else closeDrawer();     // FR11: the drawer and the soft keyboard never coexist
    fallbackForm.classList.remove("hidden");
    showMicNote(reason);
    renderPill();
    renderInterimStrip();
  }

  /* ---------------- herd + selected agent ---------------- */

  function effectiveSelected(herd) {
    if (selectedPane && herd.some(function (a) { return herdRowMatches(a, selectedPane); })) {
      return selectedPane;
    }
    var focused = null;
    for (var i = 0; i < herd.length; i++) {
      if (herd[i].focused) { focused = herd[i]; break; }
    }
    var fallback = focused || herd[0];
    return fallback ? paneRowId(fallback) : null;
  }

  var lastHerd = [];
  /* PN-01 D1: true once a REAL /herd answer has been rendered — even an
   * empty one. lastHerd starts as an empty array, so it cannot tell "no
   * panes" from "no answer yet"; only this flag can, and only a real
   * answer may paint the picker label or mark the header ready. */
  var herdKnown = false;
  var lastPeers = [];
  var lastPending = { detected: false };
  var lastPendingSignal = null;
  /* The most recent /view payload: the ONLY description of the pane whose
   * screen is on display, so reply/pad targeting can be bound to it instead
   * of to the live focus (which a /herd poll can move on its own). */
  var lastView = null;
  var pendingBannerTapPane = null;
  /* Approval dialog of the viewed pane (opencode only). `permissionPane` is
   * the pane the answer belongs to — kept so a reply can be re-read for the
   * SAME pane after answering. */
  var permissionPane = null;
  var permissionRequest = null;
  var permissionBlocked = false;
  var lastEffectivePane = null;

  /* Agent display name (picker trigger, sheet rows, glance label):
   * herdr's own session title (terminal_title_stripped) with the "OC | "
   * kind prefix stripped, else cwd basename, else the agent id. */
  function agentDisplayName(agent) {
    var title = (agent.title || "").replace(/^[A-Za-z]{2,4}\s\|\s/, "").trim();
    return title || (agent.cwd || "").split("/").filter(Boolean).pop() ||
      agent.agent || "";
  }

  /* Gray second line under the name: the workspace (cwd basename). Only
   * shown when the name IS herdr's session title — otherwise it would
   * just repeat the fallback name. */
  function agentWorkspaceSub(agent) {
    var name = agentDisplayName(agent);
    var ws = (agent.cwd || "").split("/").filter(Boolean).pop() || "";
    if (ws === name) ws = "";
    /* Parity F7a S3: the pane's last-request model, when /herd knows it. */
    var model = agent.model || "";
    /* Parity F7d S1: the context window rides next to it as a compact
     * "used/limit" pair — only when a local catalog named the limit. */
    var ctx = formatContextWindow(agent.context);
    return [ws, model, ctx].filter(Boolean).join(" · ");
  }

  /* Canonical display name for the agent harness (third line in conv-row). */
  function agentHarnessLabel(agent) {
    var raw = ((agent && agent.agent) || "").toLowerCase().trim();
    if (!raw) return "";
    var LABELS = {
      agy: "Antigravity",
      antigravity: "Antigravity",
      opencode: "OpenCode",
      opencode2: "OpenCode",
      claude: "Claude Code",
      codex: "Codex",
      pi: "Pi",
      omp: "Pi",
      cursor: "Cursor",
      kiro: "Kiro",
      muse: "Muse",
      grok: "Grok",
      hermes: "Hermes"
    };
    return LABELS[raw] || raw;
  }

  /* "24.3k/200k" from {used, limit}; null when the server sent no
   * window (no catalog, unknown model) — never guessed client-side. */
  function formatContextNumber(value) {
    var n = Number(value);
    if (!isFinite(n) || n <= 0) return null;
    if (n >= 1000) return (n / 1000).toFixed(n >= 100000 ? 0 : 1).replace(/\.0$/, "") + "k";
    return String(n);
  }

  function formatContextWindow(context) {
    if (!context || !context.limit) return null;
    var limit = formatContextNumber(context.limit);
    if (!limit) return null;
    var used = formatContextNumber(context.used);
    return used ? used + "/" + limit : limit;
  }

  /* Small Spanish label for a sheet row's status pill (idle hides it). */
  var AGENT_STATUS_TEXT = {
    working: "status.working", blocked: "status.blocked", done: "status.done", error: "status.error"
  };

  /* A pane whose last turn ended on an error (agent_error from /herd)
   * shows "error" instead of herdr's idle/done: it stopped, and that is
   * what the human needs to see. */
  function displayStatus(agent) {
    if (agent && agent.agent_error) return "error";
    return (agent && agent.agent_status) || "";
  }

  /* A row's ADDRESS id: bare for a local pane, "<host>:<pane>" for a
   * remote crew pane. Two hosts may share a bare pane id, and every
   * crew-REST route on the server proxies the qualified form to the
   * owning peer — so the address is what rows key on and what the
   * selection stores (T1/S1). */
  function paneRowId(agent) {
    if (!agent) return null;
    return agent.host ? agent.host + ":" + agent.pane_id : agent.pane_id;
  }

  /* Whether a herd row IS the pane an id names — host-aware (T1/S1):
   * a bare id matches only a LOCAL row, a qualified "<host>:<pane>" id
   * matches only its host-tagged row. Two hosts may share a bare pane
   * id; matching across that boundary would let a remote pane stand in
   * for a vanished local one (or the reverse) — identities never mix. */
  function herdRowMatches(agent, id) {
    if (!agent || id == null) return false;
    if (agent.host) return paneRowId(agent) === id;
    return agent.pane_id === id;
  }

  function herdEntry(paneId) {
    for (var i = 0; i < lastHerd.length; i++) {
      if (herdRowMatches(lastHerd[i], paneId)) return lastHerd[i];
    }
    return null;
  }

  /* Keyed in-place update (FR10/AC8): sheet rows are reused per pane_id
   * and touched only when their content changed, so the 5s poll can
   * never swallow a tap or reset the sheet's scroll. Group and subgroup
   * headers are reused the same way, keyed by data-head, so the grouping
   * (2026-10-15: state, then "Últimos 30 min" inside each state) never
   * turns the poll into a full rebuild. */
  function renderHerd(herd, peers) {
    if (!Array.isArray(herd)) herd = [];
    lastHerd = herd;
    lastPeers = peers || [];
    var effective = effectiveSelected(herd);
    lastEffectivePane = effective;
    refreshOperatorDock();
    var fellBack = !!(selectedPane && effective !== selectedPane);
    herdNote.classList.toggle("hidden", !fellBack);
    if (fellBack) {
      herdNote.textContent = t("herd.disappeared");
      selectedPane = effective;
      if (effective) localStorage.setItem(PANE_KEY, effective);
      refreshMirror();  // the cockpit now shows another pane: re-read now
    }
    /* Reading views (doc 05) follow the pane the cockpit is showing —
     * the explicit selection, or the focused pane when nobody picked:
     * a cursor page and a pane-addressed mirror never mix panes. */
    historyFollowPane();
    /* PN-07: the held scrollback tail is pane-addressed the same way —
     * a pane change drops it before it can name another pane. */
    syncScreenBacklog();

    var existing = {};
    var existingHeads = {};
    var i, el;
    for (i = 0; i < convList.children.length; i++) {
      el = convList.children[i];
      /* Two keyed families live in the list: rows by pane_id, and the
       * group/subgroup headers by data-head. Both are reused in place. */
      var paneAttr = el.getAttribute("data-pane");
      if (paneAttr) existing[paneAttr] = el;
      else {
        var headAttr = el.getAttribute("data-head");
        if (headAttr) existingHeads[headAttr] = el;
      }
    }
    var rowById = {};
    var seen = {};
    var seenHeads = {};
    var pickerName = "";
    var pickerSub = "";
    for (i = 0; i < herd.length; i++) {
      var agent = herd[i];
      /* Remote crew panes key on their QUALIFIED address so two hosts
       * sharing a bare id stay two rows; the click reuses the ordinary
       * selection flow — the REST crew routes proxy it to the owner. */
      var id = paneRowId(agent);
      seen[id] = true;
      var name = agentDisplayName(agent);
      var title = (agent.title || "") + (agent.agent_error
        ? " — " + t("status.error_title", { message: agent.agent_error.message || agent.agent_error.name })
        : (agent.last_turn ? " — " + agent.last_turn.text : ""));
      var cls = "conv-row" + (id === effective ? " current" : "");
      el = existing[id];
      if (!el) {
        el = document.createElement("button");
        el.type = "button";
        el.className = "conv-row";
        el.setAttribute("data-pane", id);
        var dotEl = document.createElement("span");
        dotEl.className = "st";
        dotEl.textContent = "●";
        el.appendChild(dotEl);
        var mainEl = document.createElement("span");
        mainEl.className = "cr-main";
        el.appendChild(mainEl);
        var nameEl = document.createElement("span");
        nameEl.className = "cr-name";
        mainEl.appendChild(nameEl);
        var subEl = document.createElement("span");
        subEl.className = "cr-sub";
        mainEl.appendChild(subEl);
        /* PN-05 S3: the phone has no `title` — a working or blocked row
         * paints its last turn IN the row (clipped; title keeps the
         * full text for desktop pointers). */
        var lastEl = document.createElement("span");
        lastEl.className = "cr-last hidden";
        mainEl.appendChild(lastEl);
        var harnessEl = document.createElement("span");
        harnessEl.className = "cr-harness";
        mainEl.appendChild(harnessEl);
        var hostEl = document.createElement("span");
        hostEl.className = "cr-host hidden";
        mainEl.appendChild(hostEl);
        var statusEl = document.createElement("span");
        statusEl.className = "cr-status";
        el.appendChild(statusEl);
        var checkEl = document.createElement("span");
        checkEl.className = "cr-check";
        checkEl.setAttribute("aria-hidden", "true");
        checkEl.textContent = "✓";
        el.appendChild(checkEl);
        el.addEventListener("click", (function (paneId) {
          return function () {
            selectAgent(paneId);
            closeConvSheet();
          };
        })(id));
      }
      var status = displayStatus(agent);
      var statusText = status && status !== "idle"
        ? (AGENT_STATUS_TEXT[status] ? t(AGENT_STATUS_TEXT[status]) : status) : "";
      var dotCls = "st " + status;
      var ariaNow = id === effective ? "true" : "false";
      var dotNode = el.firstChild;
      var mainNode = dotNode.nextSibling;
      var nameNode = mainNode.firstChild;
      var subNode = nameNode.nextSibling;
      var harnessNode = mainNode.querySelector(".cr-harness");
      var lastNode = mainNode.querySelector(".cr-last");
      if (!harnessNode) {
        harnessNode = document.createElement("span");
        harnessNode.className = "cr-harness";
        var hostRef = mainNode.querySelector(".cr-host");
        if (hostRef) mainNode.insertBefore(harnessNode, hostRef);
        else mainNode.appendChild(harnessNode);
      }
      var hostNode = mainNode.querySelector(".cr-host");
      var statusNode = mainNode.nextSibling;
      var subText = agent.agent_error
        ? "⚠ " + (agent.agent_error.message || agent.agent_error.name)
        : agentWorkspaceSub(agent);
      var harnessText = agentHarnessLabel(agent);
      var hostText = agent.host || "";
      var pillCls = "cr-status" + (statusText ? " " + status : "");
      if (dotNode.className !== dotCls) dotNode.className = dotCls;
      if (nameNode.textContent !== name) nameNode.textContent = name;
      if (subNode.textContent !== subText) subNode.textContent = subText;
      subNode.classList.toggle("hidden", !subText);
      if (harnessNode.textContent !== harnessText) harnessNode.textContent = harnessText;
      harnessNode.setAttribute("data-harness", ((agent && agent.agent) || "").toLowerCase().trim());
      harnessNode.classList.toggle("hidden", !harnessText);
      /* PN-05 S3: the in-row context — verbatim last-turn text on
       * working and blocked rows only; every other state hides it. */
      var lastText = agent.last_turn && typeof agent.last_turn.text === "string"
        ? agent.last_turn.text : "";
      var showLast = (status === "working" || status === "blocked") && !!lastText;
      if (lastNode.textContent !== lastText) lastNode.textContent = lastText;
      lastNode.classList.toggle("hidden", !showLast);
      if (hostNode && hostNode.textContent !== hostText) hostNode.textContent = hostText;
      if (hostNode) hostNode.classList.toggle("hidden", !hostText);
      if (statusNode.className !== pillCls) statusNode.className = pillCls;
      if (statusNode.textContent !== statusText) statusNode.textContent = statusText;
      statusNode.classList.toggle("hidden", !statusText);
      if (el.className !== cls) el.className = cls;
      if (el.getAttribute("aria-current") !== ariaNow) el.setAttribute("aria-current", ariaNow);
      if (el.title !== title) el.title = title;
      rowById[id] = el;
      if (id === effective) { pickerName = name; pickerSub = subText; }
    }
    /* Grouping (2026-10-15): the sheet used to be a flat list, which made
     * the agent WAITING FOR THE HUMAN as hard to spot as the idle ones.
     * Headers carry no state and no listener, so they are re-keyed by
     * data-head and reused exactly like rows are by pane_id. */
    function headNode(key, cls, text) {
      var node = existingHeads[key];
      if (!node) {
        node = document.createElement("div");
        node.setAttribute("data-head", key);
        existingHeads[key] = node;
      }
      if (node.className !== cls) node.className = cls;
      if (node.textContent !== text) node.textContent = text;
      seenHeads[key] = true;
      return node;
    }

    var ordered = [];
    var sections = window.HerdGroup && typeof window.HerdGroup.groupHerd === "function"
      ? window.HerdGroup.groupHerd(herd)
      : null;
    if (sections) {
      for (i = 0; i < sections.length; i++) {
        ordered.push(headNode("g:" + sections[i].key, "conv-group", sections[i].label));
        var subs = sections[i].subgroups;
        for (var j = 0; j < subs.length; j++) {
          if (subs[j].label) {
            ordered.push(headNode(
              "g:" + sections[i].key + "/" + subs[j].key, "conv-subgroup", subs[j].label
            ));
          }
          for (var k = 0; k < subs[j].rows.length; k++) {
            var subRow = rowById[paneRowId(subs[j].rows[k])];
            if (subRow) ordered.push(subRow);
          }
        }
      }
    } else {
      /* Degraded path: a herd-group.js that did not load must never empty
       * the switcher, so fall back to the flat list this sheet always was. */
      for (i = 0; i < herd.length; i++) {
        if (rowById[paneRowId(herd[i])]) ordered.push(rowById[paneRowId(herd[i])]);
      }
    }
    /* Unreachable crew peers land AFTER every pane: an informational
     * header row naming the machine, never a silent absence and never a
     * phantom selectable pane (T1/S1). Reachable peers are already
     * visible through their panes' host chips, so no extra row for them. */
    for (i = 0; i < lastPeers.length; i++) {
      if (lastPeers[i] && lastPeers[i].state === "unreachable") {
        ordered.push(headNode(
          "peer:" + lastPeers[i].name, "conv-peer",
          lastPeers[i].name + " \u00b7 " + t("herd.peer_unreachable")
        ));
      }
    }

    var stale = [];
    for (i = 0; i < convList.children.length; i++) {
      el = convList.children[i];
      var stalePane = el.getAttribute("data-pane");
      var staleHead = el.getAttribute("data-head");
      if (stalePane ? !seen[stalePane] : !seenHeads[staleHead]) stale.push(el);
    }
    for (i = 0; i < stale.length; i++) stale[i].remove();
    var sameOrder = ordered.length === convList.children.length;
    for (i = 0; sameOrder && i < ordered.length; i++) {
      if (convList.children[i] !== ordered[i]) sameOrder = false;
    }
    if (!sameOrder) {
      for (i = 0; i < ordered.length; i++) convList.appendChild(ordered[i]);
    }
    /* Picker trigger label: the effective pane's display name, with the
     * workspace as a gray tail ("name · workspace"). PN-01 D1: only a
     * REAL /herd answer may paint it. Without one (locked or offline at
     * boot) the header holds its state label instead: the locale
     * subscriber re-renders through here right after the static chrome
     * repainted "conectando…" over it, and the "sin agente" fallback
     * would both lie to the operator and flip the state to ready — and
     * the back-off may skip the beat that would have corrected it. */
    if (herdKnown) {
      var label = pickerName || "sin agente";
      if (panePickerLabel.textContent !== label) panePickerLabel.textContent = label;
      headerState.ready(label);  // PN-01 S1: fresh herd data = paired/ready
    } else {
      headerState.repaint();
    }
    if (panePickerSub.textContent !== pickerSub) panePickerSub.textContent = pickerSub;
    panePickerSub.classList.toggle("hidden", !pickerSub);
    renderGlanceLabel();       // lastHerd just refreshed: recompute name
    renderPending(lastView);   // blocked-agent counts may have changed
    refreshModelSwitchOffer(); // the sheet's model action tracks the pane
  }

  function selectAgent(paneId) {
    if (selectedPane === paneId) return;
    selectedPane = paneId;
    localStorage.setItem(PANE_KEY, paneId);
    publishPaneSelection(paneId);
    /* Restyle chips NOW (no fetch): selection feedback must not wait for
     * the next 5s /herd poll. */
    safeRender("herd-restyle", renderHerd, lastHerd, lastPeers);
    glanceNeedsWipe = true;  // another agent's turns: full keyed-cache reset
    readerSync(paneId, null);  // reader snapshot from the old pane is stale
    lastScreenText = null;
    /* Reading views (doc 05) follow the new pane: the history model
     * resets and the mirror re-reads if its tab is being shown. */
    historyPaneChanged();
    refreshMirror();
    refreshView();
    refreshConversation();
    if (currentAgentTabId === "files") refreshWorkspaceFiles();
  }

  /* Voice session switching (S5/S7): a switch_session turn (or an
   * approved create) lands here through the /ask-shaped response. The
   * selection applies through the SAME path a chip tap takes — persist,
   * publish, restyle, reset reading views — plus a spoken-adjacent
   * toast naming the new target. */
  function applyVoiceSwitch(switchPane) {
    if (!switchPane || !switchPane.pane_id) return;
    var label = switchPane.title || switchPane.agent || switchPane.pane_id;
    if (switchPane.pane_id !== selectedPane) selectAgent(switchPane.pane_id);
    showToast(t("voice.call_switched", { name: label }), 4000);
  }

  /* ---------------- status / pending / terminal (from /view) ---------------- */

  function renderStatus(state) {
    var chipText, chipClass;
    if (!state || !state.active) {
      chipText = t("status.nobody");
      chipClass = "chip";
    } else {
      var herdRow = herdEntry(state.pane_id);
      var shown = herdRow && herdRow.agent_error ? "error" : (state.agent_status || "");
      chipText = shown || "?";
      chipClass = "chip " + shown;
    }
    if (chip.textContent !== chipText) chip.textContent = chipText;
    if (chip.className !== chipClass) chip.className = chipClass;
  }

  function blockedAgents() {
    var out = [];
    for (var i = 0; i < lastHerd.length; i++) {
      if ((lastHerd[i].agent_status || "").toLowerCase() === "blocked") out.push(lastHerd[i]);
    }
    return out;
  }

  /* Pending banner (FR4): the three kinds keep their colors; multiple
   * pending agents aggregate and tapping selects (cycles to) the next
   * blocked agent. The compact #d-pending strip mirrors the banner inside
   * the drawer on short screens (AC12, CSS media query). */
  function renderPending(view) {
    /* Called twice: from renderView with the fresh /view payload, and from
     * renderHerd — with that same last payload — when blocked-agent counts
     * change. Reading ONE stored payload keeps the banner, the reply target
     * and the pad target describing the pane whose screen is on display,
     * even when a /herd poll moved the focus in between. */
    if (view && view.pending) {
      lastPending = view.pending.detected ? view.pending : { detected: false };
    }
    /* The pane THIS payload describes — the pane whose /view state we are
     * about to paint. Binding the reply/pad targets to it (instead of the
     * live focus) is what keeps them honest: a /herd poll can move focus
     * while a /view response is still in flight, and answering a permission
     * dialog for a pane you are not looking at would be silent and hard to
     * undo. Falls back to the live focus only when the payload names nobody
     * (e.g. the never-500 /view fallback). */
    var viewedPane = (view && view.status && view.status.pane_id) || null;
    var detected = lastPending.detected;
    var blocked = blockedAgents();
    var selBlocked = false;
    var otherBlocked = null;
    var i;
    for (i = 0; i < blocked.length; i++) {
      if (blocked[i].pane_id === selectedPane) selBlocked = true;
      else if (!otherBlocked) otherBlocked = blocked[i];
    }
    var count = blocked.length + (detected && !selBlocked ? 1 : 0);
    var actionable = false;
    var tapPane = null;
    if (count >= 2) {
      pendingBanner.className = "pending permission actionable";
      pendingBanner.textContent = t("pending.many", { count: count });
      actionable = true;
      if (otherBlocked) {
        tapPane = otherBlocked.pane_id;
      } else {
        for (i = 0; i < blocked.length; i++) {
          if (blocked[i].pane_id !== selectedPane) { tapPane = blocked[i].pane_id; break; }
        }
      }
    } else if (detected) {
      var kind = lastPending.kind || "question";
      var headline = {
        permission: t("pending.permission"),
        error: t("pending.error"),
        question: t("pending.question")
      }[lastPending.kind] || t("pending.attention");
      pendingBanner.className = "pending " + kind;
      pendingBanner.textContent = headline + ": " + (lastPending.excerpt || t("pending.fallback_excerpt"));
    } else if (blocked.length === 1) {
      pendingBanner.className = "pending permission actionable";
      pendingBanner.textContent = t("pending.one", {
        name: blocked[0].title || blocked[0].agent || t("pending.agent_fallback")
      });
      actionable = true;
      tapPane = blocked[0].pane_id;
    } else {
      pendingBanner.className = "pending hidden";
    }
    var hidden = pendingBanner.classList.contains("hidden");
    if (!hidden) {
      if (actionable) {
        pendingBanner.setAttribute("role", "button");
        pendingBanner.setAttribute("tabindex", "0");
      } else {
        pendingBanner.setAttribute("role", "presentation");
        pendingBanner.removeAttribute("tabindex");
      }
      dPendingEl.textContent = pendingBanner.textContent;
    } else {
      dPendingEl.textContent = "";
    }
    pendingBannerTapPane = tapPane;
    /* S4 haptics: a NEW visible banner (fresh gate or changed signal)
     * buzzes; a steady poll repaint never does. */
    if (settingsPanel) {
      var signal = hidden ? null : pendingBanner.textContent;
      if (signal && signal !== lastPendingSignal) settingsPanel.buzz("gate");
      lastPendingSignal = signal;
    }

    /* Direct reply vs. key pad: typing is the normal way to drive an agent,
     * so the input is offered for whichever pane is on screen. The ONE
     * exception is an agent waiting at an approval/question dialog: herdr
     * refuses a TEXT prompt there (agent_blocked, before any input is
     * written), so that pane gets the KEY PAD instead (POST /pane/keys).
     * Both targets are frozen on the pane this payload describes, so a late
     * poll can neither retarget a half-typed reply nor point the pad at a
     * dialog other than the one on screen. */
    var viewed = viewedPane || lastEffectivePane || selectedPane;
    var viewedBlocked = false;
    for (i = 0; i < blocked.length; i++) {
      if (blocked[i].pane_id === viewed) { viewedBlocked = true; break; }
    }
    /* Model-switch modal card (F7d fix): a USER-opened picker leaves
     * the pane idle, so its card renders from the HELD modal payload
     * (the /view?modal=1 poll's structured read) exactly as a blocked
     * pane's renders from its own live payload. The hold is dropped
     * the moment the pane blocks — its live payloads own the card
     * again — or when an answer consumed the picker (below). */
    if (modalCard && viewed === modalCard.pane &&
        (viewedBlocked || (view && view.structured))) {
      modalCard = null;
    }
    var modalHeld = !viewedBlocked && modalCard && modalCard.pane === viewed
      ? modalCard : null;
    /* The pane whose keys area the held modal card owns: the permission
     * renderer at the tail of this render must not re-hide the wrapper
     * the picker just opened — an idle pane carries no permission state
     * of its own, only the held card. Null on every blocked render, so
     * the permission path below keeps its exact previous shape. */
    modalKeysPane = modalHeld ? viewed : null;
    /* The picker owns the keyboard while it is open (a typed reply
     * would land in its Search box), so the held card gets the blocked
     * shape: keypad instead of the composer. */
    var replyTarget = viewed && !viewedBlocked && !modalHeld ? viewed : null;
    if (replyTarget && replyForm.getAttribute("data-pane") !== replyTarget) {
      replyInput.value = "";
    }
    if (replyTarget) replyForm.setAttribute("data-pane", replyTarget);
    else replyForm.removeAttribute("data-pane");
    replyForm.classList.toggle("hidden", !replyTarget);
    /* The Stop button rides the composer's target (S12): same pane, and
     * disarmed whenever the target moves — an armed stop must never
     * point at a pane the user stopped looking at. A receipt card from
     * another pane is equally stale. */
    if (replyTarget !== lastReplyTarget) {
      if (stopArming) stopArming.disarm();
      paintStopIdle();
      hideReceipt();
      /* PN-06, fail-closed: a confirmation pending for a pane the user
       * stopped looking at is stale — the card closes, nothing was
       * sent. Same principle as the armed Stop above. */
      var staleCard = confirmCardFor();
      if (staleCard) staleCard.closePendingWhere("composer:");
      lastReplyTarget = replyTarget;
    }
    if (paneStopBtn) {
      paneStopBtn.classList.toggle("hidden", !replyTarget);
      /* Stop capability (parity-f7e S1(2)): the pane's own /herd row
       * carries can_stop (same table the server gates on). A harness
       * without a verified interrupt recipe gets the DISABLED button
       * with the Spanish explanation; unknown capability (older
       * payload) keeps the legacy enabled button and lets the
       * server's 422 toast explain. */
      var stopRow = replyTarget ? herdEntry(replyTarget) : null;
      var stopModel = window.Receipts
        ? window.Receipts.stopButtonModel(stopRow ? stopRow.can_stop : undefined)
        : null;
      if (stopModel) {
        paneStopBtn.disabled = stopModel.disabled;
        if (stopModel.title) paneStopBtn.setAttribute("title", stopModel.title);
        else paneStopBtn.removeAttribute("title");
        if (stopModel.ariaLabel) paneStopBtn.setAttribute("aria-label", stopModel.ariaLabel);
        else paneStopBtn.removeAttribute("aria-label");
      }
    }

    /* The tracker card follows the VIEWED pane (parity-f7g S5): a pane
     * switch repaints that pane's own tracker — or hides the card when
     * it has none. It survives every poll repaint by design; only the
     * viewed pane, a dismiss or a newer send move it. */
    trackViewedPane = viewed;
    paintTrackCard();

    /* POST-13B: the support-report offer follows the same viewed-pane
     * rule — a pane switch repaints that pane's own offer. */
    supportViewedPane = viewed;
    paintSupportCard();

    /* Brain message (S13): addressable whenever the viewed pane has a
     * live agent session (the walky address pins that session — a
     * replaced agent refuses the message instead of receiving it).
     * Offered for BLOCKED panes too: the delivery gate holds the
     * message until the pane is idle again, which is the whole point
     * of a message versus a typed reply. */
    var msgSession = (view && view.status && view.status.session_id) || null;
    updateMsgTarget(viewed && msgSession ? { pane: viewed, session: msgSession } : null);

    var keysTarget = viewed && (viewedBlocked || modalHeld) ? viewed : null;
    /* A NEW dialog (different pane, or the pad reappearing) starts from the
     * neutral hint; the acknowledgement of the last key must survive polls. */
    if (keysTarget !== lastKeysTarget) {
      lastKeysTarget = keysTarget;
      setKeysHint(KEYS_HINT_DEFAULT);
    }
    if (keysTarget) replyKeys.setAttribute("data-pane", keysTarget);
    else replyKeys.removeAttribute("data-pane");
    replyKeys.classList.toggle("hidden", !keysTarget);
    /* The paint input: the live payload when it carries the dialog
     * (every blocked render), else the held modal payload for the
     * picker on an idle pane. */
    var paintView = view;
    if (!viewedBlocked && modalHeld && !(view && view.structured)) {
      paintView = modalHeld.payload;
    }
    paintDialogPreview(keysTarget ? paintView : null);
    refreshPermission(viewed && viewedBlocked ? viewed : null);
  }

  replyForm.addEventListener("submit", function (event) {
    event.preventDefault();
    if (steerJustSent) { steerJustSent = false; return; }
    closePalette();  /* PN-21: a send always dismisses the palette. */
    sendComposerReply(false);
  });

  /* The composer send, VERIFIED (S12): the response carries a receipt
   * with the closed outcome set — the card, the toast and the spoken
   * phrase all read it. `ok:false` on a 200 means the terminal never
   * took the text (typed_not_submitted): the phone keeps the receipt
   * card with Submit/Discard instead of pretending it was sent. */
  function sendComposerReply(steer) {
    var paneId = replyForm.getAttribute("data-pane");
    var text = replyInput.value.trim();
    if (!paneId || !text || replySend.disabled) return;
    /* Destructive-command guard: the reply types into a
     * real terminal, so a matching send needs a second, explicit tap. It
     * runs on the final composer text, so typed and dictated text alike.
     * PN-06: the own confirmation card replaces window.confirm — this
     * send tap ARMED the action, the card's confirm is the deliberate
     * second one. Fail-closed: a missing or failed card sends nothing
     * and says so (never a native dialog, never an unconditional send). */
    var destructive = window.DestructiveGuard ? window.DestructiveGuard.isDestructiveInput(text) : null;
    if (destructive) {
      var card = confirmCardFor();
      var requested = card && card.request({
        id: "composer:" + paneId,
        match: destructive,
        text: text,
        onConfirm: function () { performComposerSend(steer, paneId, text); },
      });
      if (!requested) showToast(t("confirm.not_sent"), 4000);
      return;
    }
    performComposerSend(steer, paneId, text);
  }

  /* The confirmed send itself: unchanged wire shape and painting, it
   * only moved behind the guard's second tap (PN-06). */
  function performComposerSend(steer, paneId, text) {
    replySend.disabled = true;
    if (steer) showToast(t("reply.steering"), 3000);
    var payload = window.Receipts
      ? window.Receipts.replyPayload(paneId, text, steer)
      : { pane_id: paneId, text: text };
    fetch("/pane/reply", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }))
      .then(function (resp) {
        if (resp.ok) {
          return resp.json().then(function (body) {
            /* The text left the phone either way: a surviving draft
             * lives in the pane's input line now, and re-sending the
             * composer text would duplicate it. */
            replyInput.value = "";
            var receipt = body && body.receipt;
            if (receipt && window.Receipts) paintReceipt(receipt);
            else hideReceipt();
            if (steer) {
              /* PN-05 S1: a successful Steer confirms ITSELF — the brief
               * steer-specific line, AFTER the send landed (the injected
               * text is not a fresh reply to speak over). The receipt
               * card above still carries the terminal's outcome. */
              showToast(t("reply.steered"), 3000);
            } else if (receipt && window.Receipts) {
              showToast(window.Receipts.outcomeLabel(receipt.outcome), 4000);
              window.Receipts.speakOutcome(receipt.outcome);
            } else {
              showToast(t("reply.sent"), 3000);
            }
            /* parity-f7g S5: a tracked outcome (sent/effective/unknown)
             * starts the tracker card that follows this send to its
             * outcome; untracked outcomes leave any older tracker be. */
            startSendTracking(paneId, receipt);
            /* POST-13B: the reply left the phone — the streak resets
             * (typed_not_submitted included: the POST itself was ok). */
            recordSendOutcome(paneId, true);
            return null;
          }, function () {
            /* POST-13B (ff2d6b14): HTTP 200 with invalid JSON is still a
             * failed send — record the failure so the streak sees it. */
            recordSendOutcome(paneId, false);
            return null;
          });
        }
        maybeOfferPairing(resp);
        return resp.json().then(
          function (body) { return body && body.detail; },
          function () { return null; }
        ).then(function (detail) {
          /* PN-01 S3: a pairing 403 names the lock, not a generic error. */
          showToast(
            resp.status === 403
              ? t("reply.fail_locked")
              : t("reply.fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }),
            6000
          );
          /* POST-13B: a rejected reply feeds the failure streak. */
          recordSendOutcome(paneId, false);
        });
      })
      .catch(function () {
        showToast(t("reply.fail_offline"), 6000);
        /* POST-13B: the request never left — also a streak failure. */
        recordSendOutcome(paneId, false);
      })
      .then(function () { replySend.disabled = false; });
  }

  /* Steer (S12, PN-05 S1): a deliberate secondary action, NEVER the
   * default. The regular tap submits through the form; only pressing and
   * HOLDING the Enviar button (~600 ms) injects into the running turn.
   * The composer names the gesture (the #steer-hint line), and the hold
   * fires only while the pointer STAYS PUT on the button: sliding beyond
   * a small radius, leaving the button, a pointercancel or a release
   * before the delay ends never steers — the release submits normally. */
  var steerHoldTimer = null;
  var steerJustSent = false;
  var STEER_HOLD_MS = 600;
  var STEER_MOVE_RADIUS_PX = 12;  /* a small radius: a precise hold, not a drift */
  var steerHoldX = 0;
  var steerHoldY = 0;

  function cancelSteerHold() {
    if (steerHoldTimer !== null) {
      clearTimeout(steerHoldTimer);
      steerHoldTimer = null;
    }
  }

  replySend.addEventListener("pointerdown", function (event) {
    cancelSteerHold();
    steerHoldX = event.clientX;
    steerHoldY = event.clientY;
    steerHoldTimer = setTimeout(function () {
      steerHoldTimer = null;
      steerJustSent = true;
      sendComposerReply(true);
    }, STEER_HOLD_MS);
  });
  /* The radius guard: a pointer that drifts beyond the small radius
   * mid-hold is a lost gesture (touch pointers keep firing pointermove
   * under their implicit capture, mice drift before pointerleave). */
  replySend.addEventListener("pointermove", function (event) {
    if (steerHoldTimer === null) return;
    var dx = event.clientX - steerHoldX;
    var dy = event.clientY - steerHoldY;
    if (dx * dx + dy * dy > STEER_MOVE_RADIUS_PX * STEER_MOVE_RADIUS_PX) {
      cancelSteerHold();
    }
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach(function (type) {
    replySend.addEventListener(type, cancelSteerHold);
  });

  /* The receipt card: text nodes only, Submit/Discard only while the
   * draft sits typed and unsubmitted. Both follow-ups POST the receipt
   * id — the draft's text NEVER re-sends. */
  function paintReceipt(receipt) {
    if (!window.Receipts || !receiptCard) return;
    var model = window.Receipts.cardModel(receipt);
    if (!model) { hideReceipt(); return; }
    receiptLabel.textContent = model.label;
    receiptDetail.textContent = model.detail ? " · " + model.detail : "";
    receiptActions.classList.toggle("hidden", model.variant !== "typed");
    receiptSubmitBtn.disabled = false;
    receiptDiscardBtn.disabled = false;
    receiptSubmitBtn.setAttribute("data-url", model.submitUrl || "");
    receiptSubmitBtn.setAttribute("data-id", receipt.id || "");
    receiptDiscardBtn.setAttribute("data-url", model.discardUrl || "");
    receiptDiscardBtn.setAttribute("data-id", receipt.id || "");
    receiptCard.classList.remove("hidden");
    if (settingsPanel) settingsPanel.buzz("receipt");
  }

  function hideReceipt() {
    if (!receiptCard) return;
    receiptCard.classList.add("hidden");
  }

  /* ---------------- send tracking (parity-f7g S5) ----------------
   * The tracker card follows the pane's send to its OUTCOME — the
   * receipt above says what the terminal did at send time; this card
   * says what happened after. Pure model in send-track.js
   * (window.SendTrack): labels, m:ss elapsed, terminal detection, the
   * per-pane map, the hot-poll cadence. This block owns the DOM (text
   * nodes only), the SSE feed and the receipts-poll convergence —
   * whichever arrives first wins, so the card converges even with the
   * event stream down. */
  var paneTracks = window.SendTrack ? window.SendTrack.createPaneTracks() : null;
  var trackViewedPane = null;   /* the pane whose tracker the card shows */
  var trackHotUntilMs = 0;      /* hot-poll window (S5): ~12 s after a send */
  var trackLastFetchMs = null;  /* last /pane/receipts fetch (cadence gate) */

  function startSendTracking(paneId, receipt) {
    if (!paneTracks || !paneId || !receipt || !receipt.id) return;
    var entry = paneTracks.start(paneId, receipt);
    if (!entry) return;  /* untracked outcome: nothing is in flight */
    trackHotUntilMs = Date.now() + window.SendTrack.HOT_WINDOW_MS;
    trackLastFetchMs = null;  /* the next 1s tick fetches immediately */
    if (trackViewedPane === paneId) paintTrackCard();
  }

  /* One SSE send.track event: converge the map, repaint the visible
   * card. Display-only — no herd repaint, no fetch (the event IS the
   * state; the elapsed keeps ticking locally). */
  function handleSendTrackEvent(event) {
    if (!paneTracks) return;
    var entry = paneTracks.applyEvent(event);
    if (entry && trackViewedPane === entry.pane_id) paintTrackCard();
  }

  function paintTrackCard() {
    if (!trackCard || !paneTracks) return;
    var entry = trackViewedPane ? paneTracks.get(trackViewedPane) : null;
    var model = entry ? window.SendTrack.cardModel(entry, Date.now() / 1000) : null;
    if (!model) {
      trackCard.classList.add("hidden");
      return;
    }
    trackStateEl.textContent = model.stateText;
    trackElapsedEl.textContent = model.elapsedText;
    trackDismissBtn.classList.toggle("hidden", !model.dismissible);
    trackCard.classList.toggle("terminal", model.terminal);
    trackCard.classList.remove("hidden");
  }

  /* Convergence without SSE: refresh the VIEWED pane's trackers from
   * the receipts listing (the track object rides it additively). */
  function refreshTracks(paneId) {
    trackLastFetchMs = Date.now();
    readFetch("/pane/receipts?pane_id=" + encodeURIComponent(paneId))
      .then(function (resp) { return resp.ok ? resp.json() : null; })
      .then(function (body) {
        if (!body || !paneTracks) return;
        paneTracks.applyReceipts(paneId, body.receipts || []);
        if (trackViewedPane === paneId) paintTrackCard();
      })
      .catch(function () { /* offline: SSE and the next tick retry */ });
  }

  /* ---------------- support report offer (POST-13B) ----------------
   * Three consecutive composer send failures for a pane open the
   * "¿Preparar informe?" card; the pure streak counter lives in
   * send-track.js (window.SendTrack.createFailureStreaks) — a success
   * resets it, a dismiss holds until a success resets the streak.
   * Prepare fetches GET /support/report ONLY here, on the tap — never
   * at boot (C3) — and paints report_md as one text node (already
   * masked server-side; the raw JSON pane_id echo is never rendered).
   * Copy rides the clipboard with a textarea fallback and NEVER
   * touches the network. */
  var supportStreaks = window.SendTrack
    ? window.SendTrack.createFailureStreaks({ threshold: 3 })
    : null;
  var supportViewedPane = null;   /* the pane the offer card follows */

  function recordSendOutcome(paneId, ok) {
    if (!supportStreaks || !paneId) return;
    if (ok) supportStreaks.recordSuccess(paneId);
    else supportStreaks.recordFailure(paneId);
    if (supportViewedPane === paneId) paintSupportCard();
  }

  function paintSupportCard() {
    if (!supportCard || !supportStreaks) return;
    var offer = supportViewedPane && supportStreaks.shouldOffer(supportViewedPane);
    if (!offer) {
      supportCard.classList.add("hidden");
      return;
    }
    supportFailsEl.textContent = t("supportReport.card.fails", {
      count: supportStreaks.count(supportViewedPane),
    });
    supportCard.classList.remove("hidden");
  }

  supportDiscardBtn.addEventListener("click", function () {
    if (!supportStreaks || !supportViewedPane) return;
    supportStreaks.dismiss(supportViewedPane);
    paintSupportCard();
  });

  function closeSupportReport() {
    supportModal.classList.add("hidden");
    supportModal.setAttribute("inert", "");
    supportBackdrop.classList.add("hidden");
  }

  supportCloseBtn.addEventListener("click", closeSupportReport);
  supportBackdrop.addEventListener("click", closeSupportReport);

  function openSupportReport(paneId) {
    if (!paneId) return;
    supportTextEl.textContent = t("supportReport.modal.loading");
    supportMetaEl.textContent = "";
    supportWarningEl.classList.add("hidden");
    supportBackdrop.classList.remove("hidden");
    supportModal.classList.remove("hidden");
    supportModal.removeAttribute("inert");
    readFetch("/support/report?pane_id=" + encodeURIComponent(paneId))
      .then(function (resp) { return resp.ok ? resp.json() : null; })
      .then(function (body) {
        if (!body) {
          supportTextEl.textContent = t("supportReport.report_failed");
          return;
        }
        /* report_md is masked server-side and rendered as one text
         * node; the JSON pane_id echo (the raw param) never shows. */
        supportTextEl.textContent = body.report_md || t("supportReport.modal.empty");
        supportMetaEl.textContent = [body.build, body.generated_at, body.platform]
          .filter(function (part) { return !!part; }).join(" · ");
        supportWarningEl.classList.toggle("hidden", body.masking_active !== false);
      })
      .catch(function () {
        supportTextEl.textContent = t("supportReport.report_failed");
      });
  }

  supportPrepareBtn.addEventListener("click", function () {
    openSupportReport(supportViewedPane);
  });

  /* Same seam as mermaid-viewer's copy: clipboard first, offscreen
   * textarea fallback second; the text never leaves via the network. */
  function copySupportReport() {
    var text = supportTextEl.textContent || "";
    if (!text) return;
    var done = function () {
      supportCopyBtn.textContent = t("supportReport.modal.copied");
      setTimeout(function () {
        supportCopyBtn.textContent = t("supportReport.modal.copy");
      }, 1500);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () {
        fallbackCopyText(text);
        done();
      });
    } else {
      fallbackCopyText(text);
      done();
    }
  }

  function fallbackCopyText(text) {
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "absolute";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (e) { /* fail-soft: the report stays reviewable */ }
  }

  supportCopyBtn.addEventListener("click", copySupportReport);

  /* Rides the always-on 1s tick (no second interval): repaints the
   * elapsed second and, when a fetch is due — 1.5 s inside the hot
   * window, then the normal 5 s, only while the viewed pane's tracker
   * is non-terminal — polls the receipts listing. */
  function tickSendTracking() {
    if (!paneTracks) return;
    var nowMs = Date.now();
    if (trackViewedPane &&
        paneTracks.hasNonTerminal(trackViewedPane) &&
        window.SendTrack.fetchDue(nowMs, trackLastFetchMs, trackHotUntilMs)) {
      refreshTracks(trackViewedPane);
    }
    if (trackCard && !trackCard.classList.contains("hidden")) paintTrackCard();
  }

  if (trackDismissBtn) {
    trackDismissBtn.addEventListener("click", function () {
      if (!paneTracks || !trackViewedPane) return;
      paneTracks.dismiss(trackViewedPane);
      paintTrackCard();
    });
  }

  function sendReceiptFollowup(button, kind) {
    var url = button.getAttribute("data-url");
    var id = button.getAttribute("data-id");
    if (!url || !id || button.disabled) return;
    button.disabled = true;
    fetch(url, withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(
        kind === "discard"
          ? window.Receipts.discardPayload(id)
          : window.Receipts.submitPayload(id)
      )
    }))
      .then(function (resp) {
        if (resp.ok) {
          return resp.json().then(function (body) {
            var receipt = body && body.receipt;
            if (receipt) {
              paintReceipt(receipt);
              showToast(window.Receipts.outcomeLabel(receipt.outcome), 4000);
              window.Receipts.speakOutcome(receipt.outcome);
            }
            return null;
          }, function () { return null; });
        }
        return resp.json().then(
          function (body) { return body && body.detail; },
          function () { return null; }
        ).then(function (detail) {
          showToast(t("reply.followup_fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }), 6000);
        });
      })
      .catch(function () {
        showToast(t("reply.followup_fail_offline"), 6000);
      })
      .then(function () { button.disabled = false; });
  }

  receiptSubmitBtn.addEventListener("click", function () {
    sendReceiptFollowup(receiptSubmitBtn, "submit");
  });
  receiptDiscardBtn.addEventListener("click", function () {
    sendReceiptFollowup(receiptDiscardBtn, "discard");
  });

  /* S3: which toast a failed stop produces — pure, node-testable. A
   * refusal carrying the server's stable dialog_open reason rides its
   * own localized key; every other failure keeps the legacy generic
   * copy with the string detail (or "error N"). */
  /* @stop-pure-start */
  function stopFailureToast(body, status) {
    if (body && body.reason === "dialog_open") {
      return { key: "stop.dialog_open", params: {} };
    }
    var detail = body && typeof body.detail === "string"
      ? body.detail
      : "error " + status;
    return { key: "stop.fail", params: { detail: detail } };
  }
  /* @stop-pure-end */

  /* Stop (S12): double-tap arming. The first tap arms the button for
   * ~3 s (it says so and turns the armed color); only a second tap
   * inside the window sends POST /pane/stop. */
  var stopArming = window.Receipts ? window.Receipts.createStopArming(null, 3000) : null;
  var stopDisarmTimer = null;
  var STOP_IDLE_LABEL = function () { return t("call.stop"); };
  var STOP_ARMED_LABEL = function () { return t("call.stop_armed"); };

  function paintStopIdle() {
    paneStopBtn.classList.remove("armed");
    paneStopBtn.textContent = STOP_IDLE_LABEL();
  }

  if (paneStopBtn) {
    paneStopBtn.addEventListener("click", function () {
      if (!stopArming) return;
      var paneId = replyForm.getAttribute("data-pane");
      if (!paneId) return;
      var step = stopArming.tap();
      if (step === "armed") {
        paneStopBtn.classList.add("armed");
        paneStopBtn.textContent = STOP_ARMED_LABEL();
        if (stopDisarmTimer !== null) clearTimeout(stopDisarmTimer);
        stopDisarmTimer = setTimeout(function () {
          stopArming.disarm();
          paintStopIdle();
        }, 3000);
        return;
      }
      stopArming.disarm();
      paintStopIdle();
      paneStopBtn.disabled = true;
      fetch("/pane/stop", withDeviceAuth({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pane_id: paneId })
      }))
        .then(function (resp) {
          if (resp.ok) {
            showToast(t("call.stopped"), 3000);
            return null;
          }
          return resp.json().then(
            function (body) { return body || null; },
            function () { return null; }
          ).then(function (body) {
            var toast = stopFailureToast(body, resp.status);
            showToast(t(toast.key, toast.params), 6000);
          });
        })
        .catch(function () {
          showToast(t("stop.fail_offline"), 6000);
        })
        .then(function () { paneStopBtn.disabled = false; });
    });
  }

  /* Brain message, operator half (S13): ✉ Mensaje opens a small
   * composer that sends through POST /msg/send, addressed to
   * pane#session — the session token pins WHICH conversation the
   * operator meant, so a replaced agent refuses the message instead of
   * a stranger receiving it. The walky delivery gate holds it while the
   * receiver is busy and types it when idle; the outcome toast speaks
   * that honestly. Text nodes only. */
  var msgTarget = null;

  function updateMsgTarget(target) {
    var changed = (target && target.pane) !== (msgTarget && msgTarget.pane);
    msgTarget = target;
    if (paneMsgBtn) paneMsgBtn.classList.toggle("hidden", !target);
    if (changed) closeMsgComposer();
  }

  function closeMsgComposer() {
    if (!paneMsgForm) return;
    paneMsgForm.classList.add("hidden");
    if (paneMsgInput) paneMsgInput.value = "";
    if (paneMsgSend) paneMsgSend.disabled = false;
  }

  function msgOutcomeToast(message) {
    var lines = {
      typed: t("msg.delivered"),
      queued: t("msg.queued"),
      held: t("msg.held"),
      waiting_in_inbox: t("msg.inbox")
    };
    var line = lines[message.state] || t("msg.generic", { state: message.state || t("msg.state_fallback") });
    if (message.state === "refused" && message.reason) line = t("msg.refused", { reason: message.reason });
    showToast(line, 5000);
  }

  if (paneMsgBtn) {
    paneMsgBtn.addEventListener("click", function () {
      if (!msgTarget) return;
      if (paneMsgForm.classList.contains("hidden")) {
        paneMsgForm.classList.remove("hidden");
        if (paneMsgInput) paneMsgInput.focus();
      } else {
        closeMsgComposer();
      }
    });
  }
  if (paneMsgCancel) {
    paneMsgCancel.addEventListener("click", closeMsgComposer);
  }
  if (paneMsgForm) {
    paneMsgForm.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!msgTarget || paneMsgSend.disabled) return;
      var text = paneMsgInput.value.trim();
      if (!text) return;
      paneMsgSend.disabled = true;
      fetch("/msg/send", withDeviceAuth({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          address: msgTarget.pane + "#" + msgTarget.session,
          body: text
        })
      }))
        .then(function (resp) {
          if (resp.ok) {
            return resp.json().then(function (body) {
              msgOutcomeToast(body || {});
              closeMsgComposer();
              return null;
            }, function () { return null; });
          }
          return resp.json().then(
            function (body) { return body && body.detail; },
            function () { return null; }
          ).then(function (detail) {
            showToast(
              t("msg.fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }),
              6000
            );
          });
        })
        .catch(function () {
          showToast(t("msg.fail_offline"), 6000);
        })
        .then(function () { paneMsgSend.disabled = false; });
    });
  }

  /* Approval dialog (opencode): a blocked agent cannot be reached with a
   * prompt — herdr refuses it before writing any input — so the answer goes
   * through opencode's permission API. Fetched once per pane: renderPending
   * runs on every poll and must not re-request on each one. */
  function refreshPermission(paneId) {
    permissionBlocked = !!paneId;
    if (!paneId) {
      permissionPane = null;
      permissionRequest = null;
      renderPermission();
      return;
    }
    if (permissionPane === paneId) {
      renderPermission();
      return;
    }
    permissionPane = paneId;
    permissionRequest = null;
    renderPermission();
    readFetch("/pane/permission?pane_id=" + encodeURIComponent(paneId))
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        if (permissionPane !== paneId) return;  // the view moved on
        permissionRequest = (data && data.pending) || null;
        renderPermission();
      })
      .catch(function () {
        if (permissionPane !== paneId) return;
        permissionRequest = null;  // fail-soft: the keys notice remains
        renderPermission();
      });
  }

  function renderPermission() {
    var show = !!(permissionRequest && permissionPane);
    if (show) {
      var what = permissionRequest.patterns && permissionRequest.patterns.length
        ? permissionRequest.patterns.join(", ")
        : "permiso";
      permissionWhat.textContent = (permissionRequest.permission
        ? permissionRequest.permission + ": " : "") + what;
    } else {
      permissionWhat.textContent = "";
    }
    permissionBox.classList.toggle("hidden", !show);
    /* The keys notice is the fallback for a dialog this path cannot answer:
       another agent kind, or one already answered elsewhere. A HELD modal
       card keeps the keys area too (F7d fix): the picker an idle pane
       opened owns it exactly like a blocked pane's own dialog. */
    replyKeys.classList.toggle(
      "hidden", !((permissionBlocked && !show) || modalKeysPane));
  }

  var PERMISSION_TOAST = {
    once: "permission.once_toast",
    always: "permission.always_toast",
    reject: "permission.reject_toast"
  };

  function sendPermission(reply) {
    if (!permissionRequest) return;
    var requestId = permissionRequest.request_id;
    var pane = permissionPane;
    setPermissionBusy(true);
    fetch("/pane/permission/reply", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pane_id: pane, request_id: requestId, reply: reply })
    }))
      .then(function (resp) {
        if (resp.ok) {
          showToast(PERMISSION_TOAST[reply] ? t(PERMISSION_TOAST[reply]) : t("permission.sent_toast"), 3000);
          // Re-read the SAME pane: the dialog may already be gone.
          permissionPane = null;
          permissionRequest = null;
          refreshPermission(pane);
          return null;
        }
        maybeOfferPairing(resp);
        return resp.json().then(
          function (body) { return body && body.detail; },
          function () { return null; }
        ).then(function (detail) {
          /* PN-01 S3: the copy names the real cause and rides t() —
           * never a hard-coded Spanish literal. */
          showToast(
            resp.status === 403
              ? t("permission.fail_locked")
              : t("permission.fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }),
            6000
          );
        });
      })
      .catch(function () {
        showToast(t("permission.fail_offline"), 6000);
      })
      .then(function () { setPermissionBusy(false); });
  }

  function setPermissionBusy(busy) {
    [permissionOnce, permissionAlways, permissionReject].forEach(function (button) {
      button.disabled = busy;
    });
  }

  permissionOnce.addEventListener("click", function () { sendPermission("once"); });
  permissionAlways.addEventListener("click", function () { sendPermission("always"); });
  permissionReject.addEventListener("click", function () { sendPermission("reject"); });

  /* ---------------- key pad: answer a BLOCKED agent's dialog --------------
   * A pane waiting at an approval/question dialog cannot be answered with
   * text — herdr refuses the prompt before writing anything — so its dialog
   * is answered with keys (POST /pane/keys). The pad is deliberately
   * explicit: it never auto-selects an option, so the choice is always the
   * user's. One key per tap keeps each request small and the effect legible.
   * The target is read at TAP time from the pane on screen, matching the
   * reply input's anti-retarget discipline. */
  var keysBusy = false;
  var lastKeysTarget = null;
  /* S12: the pane the composer last targeted — moving it disarms the
   * stop button and drops the stale receipt card. */
  var lastReplyTarget = null;
  var KEYS_HINT_DEFAULT = "El agente espera — respóndele con teclas:";

  function setKeysHint(text) {
    if (keysHint && keysHint.textContent !== text) keysHint.textContent = text;
  }

  function setKeysPadBusy(busy) {
    if (!keysPad) return;
    var buttons = keysPad.querySelectorAll("button");
    for (var i = 0; i < buttons.length; i++) buttons[i].disabled = busy;
  }

  function sendKey(button) {
    var key = button.getAttribute("data-key");
    var paneId = replyKeys.getAttribute("data-pane");
    if (!key || !paneId || keysBusy) return;
    keysBusy = true;
    setKeysPadBusy(true);
    /* Acknowledgement BEFORE the request: the pad must never leave the user
     * wondering whether the tap landed. */
    setKeysHint(t("keys.sent", { label: button.getAttribute("aria-label") || key }));
    fetch("/pane/keys", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pane_id: paneId, keys: [key] })
    }))
      .then(function (resp) {
        if (resp.ok) {
          /* The dialog usually closes or advances here: refresh now instead
           * of waiting a whole 5s poll beat for the cockpit to catch up. */
          refreshState();
          return null;
        }
        setKeysHint(KEYS_HINT_DEFAULT);
        maybeOfferPairing(resp);
        return resp.json().then(
          function (body) { return body && body.detail; },
          function () { return null; }
        ).then(function (detail) {
          showToast(t("keys.fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }), 6000);
        });
      })
      .catch(function () {
        setKeysHint(KEYS_HINT_DEFAULT);
        showToast(t("keys.fail_offline"), 6000);
      })
      .then(function () {
        keysBusy = false;
        setKeysPadBusy(false);
      });
  }

  if (keysPad) {
    keysPad.addEventListener("click", function (event) {
      var node = event.target;
      var button = node && node.closest ? node.closest("button[data-key]") : null;
      if (button) sendKey(button);
    });  }

  permissionOnce.addEventListener("click", function () { sendPermission("once"); });
  permissionAlways.addEventListener("click", function () { sendPermission("always"); });
  permissionReject.addEventListener("click", function () { sendPermission("reject"); });

  /* ---------------- held Claude hook permissions (f7e S3) --------------
   * A Claude pane whose PreToolUse hook is blocked on the brain socket.
   * Global — unlike the pane permission box above, the held request can
   * belong to any Claude pane, not just the viewed one — so it rides the
   * 5s state beat. The card answers the OLDEST hold first (the broker
   * lists oldest-first); more pending shows a count, answered cards
   * refresh on the same beat. */
  var holdsPending = [];
  var holdsBusy = false;

  function refreshHolds() {
    readFetch("/hook/permissions")
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        holdsPending = (data && data.pending) || [];
        renderHolds();
      })
      .catch(function () {
        holdsPending = [];
        renderHolds();
      });
  }

  function renderHolds() {
    var first = holdsPending[0] || null;
    var show = !!first;
    if (show) {
      var where = first.pane_id || first.session_id || "";
      var what = (first.tool_name || "?") + ": " + (first.summary || "");
      if (where) what = where + " · " + what;
      if (holdsPending.length > 1) {
        what += "\n+" + (holdsPending.length - 1) + " " + t("holdpermission.more");
      }
      holdWhat.textContent = what;
    }
    holdBox.classList.toggle("hidden", !show);
  }

  function answerHold(decision) {
    var current = holdsPending[0];
    if (!current || holdsBusy) return;
    holdsBusy = true;
    [holdAllow, holdDeny].forEach(function (button) { button.disabled = true; });
    fetch("/hook/permissions/" + encodeURIComponent(current.request_id) + "/answer",
      withDeviceAuth({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision: decision })
      }))
      .then(function (resp) {
        if (resp.ok) {
          showToast(
            decision === "allow"
              ? t("permission.once_toast")
              : t("permission.reject_toast"),
            3000
          );
          holdsPending = [];
          renderHolds();
          refreshHolds();
          return null;
        }
        // 404/409: the hold is gone — refresh instead of erroring.
        if (resp.status === 404 || resp.status === 409) {
          refreshHolds();
          return null;
        }
        maybeOfferPairing(resp);
        return resp.json().then(
          function (body) { return body && body.detail; },
          function () { return null; }
        ).then(function (detail) {
          showToast(
            resp.status === 403
              ? t("hold.fail_locked")
              : t("hold.fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }),
            6000
          );
        });
      })
      .catch(function () {
        showToast(t("hold.fail_offline"), 6000);
      })
      .then(function () {
        holdsBusy = false;
        [holdAllow, holdDeny].forEach(function (button) { button.disabled = false; });
      });
  }

  holdAllow.addEventListener("click", function () { answerHold("allow"); });
  holdDeny.addEventListener("click", function () { answerHold("deny"); });

  pendingBanner.addEventListener("click", function () {
    if (pendingBannerTapPane && pendingBannerTapPane !== selectedPane) {
      selectAgent(pendingBannerTapPane);
    }
  });

  /* Terminal preview (FR3): set textContent ONLY on change so the user's
   * scroll position inside the preview survives the poll.
   *
   * A blocked pane also arrives with `screen_runs` — the same screen WITH its
   * colour and weight, because "which option of the dialog is selected" lives
   * only in the styling. Reproducing it faithfully is what lets the operator
   * see what a key would confirm; nothing here interprets it. */
  var lastScreenText = null;
  var lastScreenSignature = null;

  function paintRunsInto(target, runs) {
    var fragment = document.createDocumentFragment();
    for (var l = 0; l < runs.length; l++) {
      var rawLine = runs[l] || [];
      // Clean trailing whitespace runs at the end of the line
      var line = [];
      for (var i = 0; i < rawLine.length; i++) {
        var item = rawLine[i] || {};
        line.push({ t: item.t || "", fg: item.fg, bg: item.bg, b: item.b, rev: item.rev });
      }
      for (var j = line.length - 1; j >= 0; j--) {
        line[j].t = line[j].t.replace(/[ \t\r]+$/, "");
        if (line[j].t.length > 0) break;
        line.pop();
      }

      for (var r = 0; r < line.length; r++) {
        var run = line[r];
        /* createElement + textContent: agent output can never inject markup. */
        var node = document.createElement("span");
        /* Foreground only. The terminal's own background belongs to the
         * terminal: painting it over our theme produced a black box with
         * black text, which is worse than no styling at all. */
        if (run.fg) node.style.color = run.fg;
        if (run.rev) {
          node.style.backgroundColor = "var(--accent, #3b82f6)";
          node.style.color = "#ffffff";
        }
        if (run.b) node.style.fontWeight = "700";
        node.textContent = run.t || "";
        fragment.appendChild(node);
      }
      if (l < runs.length - 1) fragment.appendChild(document.createTextNode("\n"));
    }
    target.textContent = "";
    target.appendChild(fragment);
  }

  /* The dialog under the pad: the LAST lines of the pane, faithful. The
   * question and its options were always in the screen text — they simply
   * were never where the keys are. No parsing, no guessing. */
  var DIALOG_PREVIEW_LINES = 18;

  /* The question or permission tool as readable HTML: question, details,
   * options with descriptions/selection, key hint. Built with createElement +
   * textContent, so agent output can never inject markup. Highlights the
   * active option clearly so arrow key navigation is visible. */
  function paintDialogHtml(dialog) {
    var box = document.createElement("div");
    box.className = "dlg";
    var question = document.createElement("div");
    question.className = "dlg-q";
    question.textContent = dialog.question || "";
    box.appendChild(question);
    if (dialog.detail) {
      var detail = document.createElement("div");
      detail.className = "dlg-detail";
      detail.textContent = dialog.detail;
      box.appendChild(detail);
    }
    var isButtons = dialog.layout === "buttons";
    var optContainer = isButtons ? document.createElement("div") : box;
    if (isButtons) {
      optContainer.className = "dlg-buttons";
      box.appendChild(optContainer);
    }
    (dialog.options || []).forEach(function (opt) {
      if (isButtons) {
        var btn = document.createElement("div");
        btn.className = "dlg-btn" + (opt.selected ? " selected" : "");
        btn.textContent = (opt.selected ? "● " : "") + (opt.title || "");
        optContainer.appendChild(btn);
        return;
      }
      var row = document.createElement("div");
      row.className = "dlg-opt" + (opt.selected ? " selected" : "");
      var num = document.createElement("span");
      num.className = "dlg-num";
      num.textContent = (opt.selected ? "❯ " : "  ") + (opt.n != null ? opt.n + "." : "");
      var title = document.createElement("span");
      title.className = "dlg-title";
      title.textContent = (opt.n != null ? " " : "") + (opt.title || "");
      row.appendChild(num);
      row.appendChild(title);
      if (opt.description) {
        var desc = document.createElement("div");
        desc.className = "dlg-desc";
        desc.textContent = opt.description;
        row.appendChild(desc);
      }
      box.appendChild(row);
    });
    if (dialog.hint) {
      var hint = document.createElement("div");
      hint.className = "dlg-hint";
      hint.textContent = dialog.hint;
      box.appendChild(hint);
    }
    keysDialog.textContent = "";
    keysDialog.appendChild(box);
  }

  function paintDialogPreview(view) {
    if (!keysDialog) return;
    var dialog = (view && view.dialog) || null;
    var buttonsPainted = paintStructuredDialog((view && view.structured) || null);
    if (buttonsPainted) {
      /* The buttons ARE the dialog: the raw preview below would only
       * duplicate what each button already says. */
      keysDialog.classList.add("hidden");
      keysDialog.textContent = "";
      return;
    }
    /* An UNREAD dialog keeps the raw preview: it is exactly what the
     * user needs to drive the manual keypad. */
    if (dialog && dialog.options && dialog.options.length) {
      paintDialogHtml(dialog);
      keysDialog.classList.remove("hidden");
      return;
    }
    /* Fallback: runs or plain text tail. */
    var runs = (view && view.screen_runs) || null;
    if (runs && runs.length) {
      var tailRuns = runs.slice(Math.max(0, runs.length - DIALOG_PREVIEW_LINES));
      paintRunsInto(keysDialog, tailRuns);
      keysDialog.classList.remove("hidden");
      return;
    }
    if (view && view.screen) {
      var lines = view.screen.split("\n");
      keysDialog.textContent = lines.slice(Math.max(0, lines.length - DIALOG_PREVIEW_LINES)).join("\n");
      keysDialog.classList.remove("hidden");
      return;
    }
    keysDialog.textContent = "";
    keysDialog.classList.add("hidden");
  }

  /* ---------------- recognized dialogs: buttons above the pad --------------
   * When the server RECOGNIZES the blocked pane's dialog (dialogs.js
   * builds the model from /view's `structured` field), each option is
   * one native button. The tap names the option; the server re-reads
   * the pane and refuses (409) if the screen moved under the tap, so
   * no key ever leaves on the strength of a stale render. A dialog the
   * server could NOT read paints the explicit card instead — the
   * manual keypad below is always the way out. All painting is
   * createElement + textContent: a label is never markup. */
  var dialogBusy = false;
  var lastStructured = null;
  var lastDialogIdentity = null;
  /* Multiselect only: the LOCAL checkbox selection (dialogs.js's
   * selectionModel). An option tap mutates this and NEVER posts; only
   * the explicit submit button turns it into one POST. */
  var dialogMultiSelection = null;
  /* The wizard stepper (S4): dialogs.js's state machine, fed every
   * render of the pane's dialog. While it holds the pane its stepper
   * replaces the plain card; each step still answers through the SAME
   * guarded endpoint, one step at a time, and drift aborts it — the
   * machine never retries on its own. */
  var dialogWizard = window.Dialogs && window.Dialogs.wizardSession
    ? window.Dialogs.wizardSession(postDialogAnswer) : null;
  var wizardPaintIdentity = "";

  function postDialogAnswer(payload) {
    /* The SAME endpoint, credential path and result shape every dialog
     * tap already uses — the wizard only decides WHEN a payload leaves
     * (one step per Next, the pending last step on Confirm). */
    return fetch("/pane/dialog/answer", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }))
      .then(function (resp) {
        if (!resp.ok) maybeOfferPairing(resp);
        return resp.json().catch(function () { return null; }).then(function (body) {
          return { ok: resp.ok, status: resp.status, body: body };
        });
      });
  }

  function setDialogButtonsBusy(busy) {
    if (!dialogButtonsBox) return;
    var buttons = dialogButtonsBox.querySelectorAll("button");
    for (var i = 0; i < buttons.length; i++) buttons[i].disabled = busy;
  }

  function setDialogStatus(text) {
    if (!dialogStatusLabel) return;
    if (text) {
      if (dialogStatusLabel.textContent !== text) dialogStatusLabel.textContent = text;
      dialogStatusLabel.classList.remove("hidden");
    } else {
      dialogStatusLabel.textContent = "";
      dialogStatusLabel.classList.add("hidden");
    }
  }

  /* A model picker is a LONG list: a search input on top and a
   * bounded, scrollable list below. The filter only hides rows (every
   * button keeps its ORIGINAL key under `keyAttr`), so a tap on a
   * filtered row answers exactly like an unfiltered one. ONE builder
   * serves the picker's own options (data-index) and the full catalog
   * (data-catalog). Returns the list host, the input and the filter. */
  function mountModelSearch(rows, keyAttr) {
    var searchInput = document.createElement("input");
    searchInput.type = "search";
    searchInput.className = "dlg-model-search";
    searchInput.placeholder = window.Dialogs.modelSearchPlaceholder();
    searchInput.setAttribute("aria-label", window.Dialogs.modelSearchPlaceholder());
    searchInput.setAttribute("autocomplete", "off");
    searchInput.setAttribute("autocapitalize", "off");
    searchInput.setAttribute("autocorrect", "off");
    searchInput.setAttribute("spellcheck", "false");
    searchInput.setAttribute("enterkeyhint", "search");
    dialogButtonsBox.appendChild(searchInput);
    var listHost = document.createElement("div");
    listHost.className = "dlg-model-list";
    dialogButtonsBox.appendChild(listHost);
    var noMatch = document.createElement("div");
    noMatch.className = "dlg-model-none hidden";
    noMatch.textContent = window.Dialogs.modelSearchNone();
    dialogButtonsBox.appendChild(noMatch);
    function refilter() {
      var keep = {};
      window.Dialogs.filterModelRows(rows, searchInput.value)
        .forEach(function (row) { keep[row.index] = true; });
      var rowButtons = listHost.querySelectorAll("button[" + keyAttr + "]");
      var shown = 0;
      for (var r = 0; r < rowButtons.length; r++) {
        var visible = keep[rowButtons[r].getAttribute(keyAttr)] === true;
        rowButtons[r].hidden = !visible;
        if (visible) shown += 1;
      }
      noMatch.classList.toggle("hidden", shown > 0);
      listHost.scrollTop = 0;
    }
    searchInput.addEventListener("input", refilter);
    return { host: listHost, input: searchInput, refilter: refilter };
  }

  /* The FULL connected-model catalog for an opencode picker (GET
   * /pane/models). The picker on screen paints only a window of its
   * list, so the card first shows those options (the fallback) and,
   * once the catalog arrives, REPLACES them with every model. A tap on
   * a catalog row sends its NAME: the server types it into the real
   * picker, walks the screen's pointer to that model and presses Enter
   * only once a fresh read shows it there. The read is on demand (never at boot)
   * and cached per pane for a few minutes; an empty or failed catalog
   * leaves the picker's own options untouched. */
  var MODEL_CATALOG_TTL_MS = 5 * 60 * 1000;
  var modelCatalogCache = {};
  var modelCatalogInflight = {};
  var catalogRowsShown = null;

  function applyModelCatalog(paneId, models) {
    if (!dialogButtonsBox || !window.Dialogs || dialogBusy) return;
    if (!window.Dialogs.wantsModelCatalog(lastStructured)) return;
    if (replyKeys.getAttribute("data-pane") !== paneId) return;
    var rows = window.Dialogs.modelCatalogRows(models, lastStructured);
    if (!rows.length) return;  /* keep the picker's own options */
    var previous = dialogButtonsBox.querySelector(".dlg-model-search");
    var typed = previous ? previous.value : "";
    dialogButtonsBox.textContent = "";
    var mount = mountModelSearch(rows, "data-catalog");
    rows.forEach(function (row) {
      var button = document.createElement("button");
      button.type = "button";
      button.setAttribute("data-catalog", String(row.index));
      var label = document.createElement("span");
      label.textContent = row.model;
      button.appendChild(label);
      if (row.provider) {
        var description = document.createElement("span");
        description.className = "dlg-opt-desc";
        description.textContent = row.provider;
        button.appendChild(description);
      }
      if (row.current) {
        button.className = "dlg-current";
        button.setAttribute("aria-current", "true");
      }
      mount.host.appendChild(button);
    });
    catalogRowsShown = rows;
    if (typed) {
      /* What was typed before the list arrived survives the swap. */
      mount.input.value = typed;
      mount.refilter();
    }
  }

  function requestModelCatalog(paneId) {
    var cached = modelCatalogCache[paneId];
    if (cached && Date.now() - cached.at < MODEL_CATALOG_TTL_MS) {
      applyModelCatalog(paneId, cached.models);
      return;
    }
    if (modelCatalogInflight[paneId]) return;
    modelCatalogInflight[paneId] = true;
    readFetch(window.Dialogs.modelCatalogUrl(paneId))
      .then(function (resp) { return resp.ok ? resp.json() : null; })
      .then(function (body) {
        var models = body && Array.isArray(body.models) ? body.models : [];
        if (models.length) {
          modelCatalogCache[paneId] = { at: Date.now(), models: models };
        }
        applyModelCatalog(paneId, models);
      })
      .catch(function () { /* the picker's own options stay */ })
      .then(function () { delete modelCatalogInflight[paneId]; });
  }

  function paintStructuredDialog(structured) {
    if (!dialogButtonsBox || !window.Dialogs) return false;
    /* PN-06, fail-closed: a dialog replaced or cleared underneath makes
     * a pending free-text confirmation stale — the card closes, nothing
     * was sent (the pending id carries the exact fingerprint shown). */
    var dialogConfirmCard = confirmCardFor();
    if (dialogConfirmCard && dialogConfirmCard.pendingId().indexOf("dialog:") === 0 &&
        dialogConfirmCard.pendingId() !==
          "dialog:" + ((structured && structured.fingerprint) || "")) {
      dialogConfirmCard.closePendingWhere("dialog:");
    }
    lastStructured = structured;
    var paneId = replyKeys.getAttribute("data-pane") || "";
    /* Every render of the pane's dialog feeds the wizard machine: it
     * advances on the dialogs the posts produce and aborts on drift.
     * While it holds the pane (capturing / reviewing / waiting) the
     * stepper IS the card; idle and aborted fall through to today's
     * plain card below. */
    var wizardNotice = dialogWizard
      ? dialogWizard.feed(structured, paneId) : null;
    var wizardView = dialogWizard ? dialogWizard.view() : null;
    if (wizardView && wizardView.mode !== "idle" &&
        wizardView.mode !== "aborted") {
      paintWizardStepper(wizardView);
      if (wizardNotice && wizardNotice.optionsChanged) {
        /* PN-25 S1: the step's options changed underneath the operator
         * and the marks were reset — say so where the decline line
         * would appear, in the page language. Painted AFTER the
         * stepper so the rebuild's own status clear cannot eat it. */
        setDialogStatus(window.Dialogs.wizardOptionsChanged());
      }
      if (dialogUnreadCard) dialogUnreadCard.classList.add("hidden");
      return true;
    }
    var buttons = window.Dialogs.buttonsFor(structured);
    /* PN-21 S2 (feedback.focused): a notes field owns the agent's
     * keyboard — every option renders DISABLED with the stated cause,
     * and every answer route refuses (the click guard below). Absent
     * field: null and everything paints exactly as before. */
    var focusedFeedback = window.Dialogs.focusedFeedbackOf(structured);
    if (buttons && structured && structured.fingerprint) {
      var identity = paneId + "|" + structured.fingerprint;
      if (identity !== lastDialogIdentity) {
        /* A NEW dialog clears the old outcome line: it belongs to the
         * render it answered, not to this one. */
        lastDialogIdentity = identity;
        setDialogStatus("");
        dialogButtonsBox.textContent = "";
        dialogMultiSelection = window.Dialogs.isMultiselect(structured)
          ? window.Dialogs.selectionModel(structured.options)
          : null;
        catalogRowsShown = null;
        var pickerRows = window.Dialogs.modelPickerRows
          ? window.Dialogs.modelPickerRows(structured) : null;
        var buttonHost = dialogButtonsBox;
        if (pickerRows && pickerRows.length) {
          buttonHost = mountModelSearch(pickerRows, "data-index").host;
        }
        buttons.forEach(function (option) {
          var button = document.createElement("button");
          button.type = "button";
          button.setAttribute("data-index", String(option.index));
          if (focusedFeedback) {
            /* PN-21 S2: the stated cause disables the row — the DOM
             * never invites a tap the notes field would swallow. */
            button.disabled = true;
            button.setAttribute("aria-disabled", "true");
          }
          var structuredOption = (structured.options || [])[option.index];
          if (dialogMultiSelection) {
            if (!structuredOption || structuredOption.checked == null) {
              /* POST-06B: the walk/submit row of a multiselect (checked
               * null) is not a checkbox — a dead checkbox-lookalike
               * invites a tap that can never do anything. Render it
               * disabled; the card's own submit button is the commit
               * affordance (doc S7). */
              button.disabled = true;
            } else {
              /* The checkbox rows carry their terminal state; the toggle
               * is local and posts nothing. */
              button.setAttribute(
                "aria-pressed", String(option.checked === true));
              if (structuredOption.unavailable_reason) {
                /* PN-19b: the server marked this checkbox unanswerable —
                 * the row shows the terminal's own state, announces
                 * itself disabled and never enters the local toggling
                 * (dialogs.js's selectionModel refuses the flip). */
                button.disabled = true;
                button.setAttribute("aria-disabled", "true");
              }
            }
          }
          /* A free-text row opens the card's editor on tap (S3): it
           * never posts by itself — the typed answer goes out as
           * {option, text} from the editor's explicit send. */
          if (structuredOption && structuredOption.free_text === true) {
            button.setAttribute("data-free-text", "1");
          }
          var pickerRow = pickerRows ? pickerRows[option.index] : null;
          var label = document.createElement("span");
          label.textContent = pickerRow ? pickerRow.model : option.label;
          button.appendChild(label);
          var secondary = pickerRow ? pickerRow.provider : option.description;
          if (secondary) {
            var description = document.createElement("span");
            description.className = "dlg-opt-desc";
            description.textContent = secondary;
            button.appendChild(description);
          }
          if (dialogMultiSelection && structuredOption &&
              structuredOption.unavailable_reason) {
            /* PN-19b: the short explanation, in the page language —
             * why this row's mark cannot move from the phone. The
             * marker class lets a same-fingerprint repaint find it. */
            var note = document.createElement("span");
            note.className = "dlg-opt-desc dlg-unavailable-note";
            note.textContent = window.Dialogs.unavailableNote();
            button.appendChild(note);
          }
          if (pickerRow && pickerRow.current) {
            /* The model the agent runs now: highlighted, announced. */
            button.className = "dlg-current";
            button.setAttribute("aria-current", "true");
          }
          buttonHost.appendChild(button);
        });
        if (pickerRows && pickerRows.length &&
            window.Dialogs.wantsModelCatalog(structured)) {
          requestModelCatalog(paneId);
        }
        if (dialogMultiSelection) {
          /* ONE explicit submit for the whole selection — no checkbox
           * tap can send anything by itself. */
          var submit = document.createElement("button");
          submit.type = "button";
          submit.setAttribute("data-submit", "1");
          submit.className = "dlg-submit";
          submit.textContent = window.Dialogs.submitLabel();
          if (focusedFeedback) {
            /* PN-21 S2: the selection cannot be sent from here either. */
            submit.disabled = true;
            submit.setAttribute("aria-disabled", "true");
          }
          dialogButtonsBox.appendChild(submit);
        }
        /* An aborted wizard keeps the plain card (the dialog stays
         * answerable exactly as before S4) and adds the abort notice:
         * nothing is retried behind the user's back. PN-26 S3: the
         * message follows the abort's cause — a failed send says the
         * answer could not be sent; a refusal or drift keeps the
         * changed card. Card and status line agree. */
        if (wizardView && wizardView.mode === "aborted") {
          var abortCard = document.createElement("div");
          abortCard.className = "dlg-wizard-abort";
          var abortTitle = document.createElement("strong");
          abortTitle.textContent = window.Dialogs.wizardAbortMessage(
            wizardView.error);
          abortCard.appendChild(abortTitle);
          dialogButtonsBox.insertBefore(
            abortCard, dialogButtonsBox.firstChild);
          setDialogStatus(window.Dialogs.wizardAbortMessage(
            wizardView.error));
        }
        if (focusedFeedback) {
          /* PN-21 S2: the stated cause, topmost — the one-line why
           * for every disabled row (the abort notice rides below it). */
          var focusedNote = document.createElement("div");
          focusedNote.className = "dlg-focused-note";
          focusedNote.setAttribute("role", "status");
          focusedNote.textContent = focusedFeedback.note;
          dialogButtonsBox.insertBefore(
            focusedNote, dialogButtonsBox.firstChild);
        }
      } else if (dialogMultiSelection &&
                 window.Dialogs.isMultiselect(structured)) {
        /* POST-06B: the v2.1.328 dialog flips its boxes WITHOUT moving
         * the fingerprint (POST-06 pins that invariance), so a re-read
         * of the SAME dialog lands here and the marks must follow the
         * agent's rendered screen. Locally-edited boxes keep their mark
         * until the submit resolves (per-box merge, doc S2/S9). */
        var boxes = dialogButtonsBox.querySelectorAll("button[data-index]");
        var bi, boxIndex, boxOption;
        if (dialogMultiSelection.sync(structured.options)) {
          for (bi = 0; bi < boxes.length; bi++) {
            boxIndex = parseInt(boxes[bi].getAttribute("data-index"), 10);
            if (!isNaN(boxIndex)) {
              boxes[bi].setAttribute(
                "aria-pressed", String(dialogMultiSelection.isSelected(boxIndex)));
            }
          }
        }
        /* PN-19b: the same re-read can also carry a NEW unavailable
         * mark (the payload stays honest either way — the model refuses
         * the flip), so re-apply every checkbox row's disabled state:
         * the DOM never invites a tap the card refuses. */
        for (bi = 0; bi < boxes.length; bi++) {
          boxIndex = parseInt(boxes[bi].getAttribute("data-index"), 10);
          boxOption = !isNaN(boxIndex)
            ? (structured.options || [])[boxIndex] : null;
          if (!boxOption || boxOption.checked == null) continue;  // walk row
          var locked = !!boxOption.unavailable_reason;
          boxes[bi].disabled = locked;
          var note = boxes[bi].querySelector(".dlg-unavailable-note");
          if (locked) {
            boxes[bi].setAttribute("aria-disabled", "true");
            if (!note) {
              note = document.createElement("span");
              note.className = "dlg-opt-desc dlg-unavailable-note";
              note.textContent = window.Dialogs.unavailableNote();
              boxes[bi].appendChild(note);
            }
          } else {
            boxes[bi].removeAttribute("aria-disabled");
            if (note) note.remove();
          }
        }
      }
      dialogButtonsBox.classList.remove("hidden");
      if (dialogUnreadCard) dialogUnreadCard.classList.add("hidden");
      return true;
    }
    dialogButtonsBox.classList.add("hidden");
    if (structured && structured.unread && dialogUnreadCard) {
      var card = window.Dialogs.unreadCard(structured.agent);
      if (dialogUnreadCard.getAttribute("data-agent") !== String(structured.agent)) {
        dialogUnreadCard.setAttribute("data-agent", String(structured.agent));
        dialogUnreadCard.textContent = "";
        var title = document.createElement("strong");
        title.textContent = card.title;
        dialogUnreadCard.appendChild(title);
        dialogUnreadCard.appendChild(document.createTextNode(" " + card.body));
      }
      dialogUnreadCard.classList.remove("hidden");
    } else if (dialogUnreadCard) {
      dialogUnreadCard.classList.add("hidden");
    }
    return false;
  }

  /* ---------------- wizard stepper (S4) ------------------------------------
   * The stepper's DOM: a progress line, the current step's capture (the
   * same option rows / checkbox toggles / free-text editor the plain
   * card uses, but every tap is LOCAL until Next sends the step), and
   * Next/Back; the last step swaps the capture for a review listing
   * every captured answer with Confirm/Edit. All painting is
   * createElement + textContent: a label is never markup. */
  function repaintWizardCard() {
    wizardPaintIdentity = "";
    paintStructuredDialog(lastStructured);
  }

  /* The stepper's paint identity: everything its DOM is a function of.
   * PN-25 S3: the local marks are part of it (Back's enabled state is
   * painted from canBack), so the marks revision rides beside the
   * fingerprint — a repaint can never key a stale Back. */
  function wizardPaintKey(view) {
    var paneId = replyKeys.getAttribute("data-pane") || "";
    var fingerprint = view.structured ? view.structured.fingerprint : "";
    return [
      paneId, view.mode, view.current, view.steps, fingerprint,
      view.marksRevision,
    ].join("|");
  }

  /* PN-25 S3: Back's enabled state follows the LOCAL marks, which move
   * without any read (a pick, a toggle, typed text). Refresh it in
   * place — no rebuild, so the row the operator tapped and any open
   * free-text editor survive — and advance the stored paint identity so
   * the next poll beat does not rebuild either. */
  function refreshWizardBack() {
    if (!dialogWizard || !dialogButtonsBox) return;
    var view = dialogWizard.view();
    var back = dialogButtonsBox.querySelector("button[data-wizard-back]");
    if (back) {
      if (view.canBack) {
        back.disabled = false;
        back.removeAttribute("title");
      } else {
        back.disabled = true;
        back.title = window.Dialogs.wizardBackDisabledReason(view.backReason);
      }
    }
    wizardPaintIdentity = wizardPaintKey(view);
  }

  function paintWizardStepper(view) {
    if (!dialogButtonsBox) return;
    var identity = wizardPaintKey(view);
    if (identity !== wizardPaintIdentity) {
      wizardPaintIdentity = identity;
      /* The plain card must fully rebuild whenever the wizard stops
       * owning this pane's dialog. */
      lastDialogIdentity = null;
      setDialogStatus("");
      dialogButtonsBox.textContent = "";
      dialogMultiSelection = null;
      var progress = document.createElement("div");
      progress.className = "dlg-wizard-progress";
      progress.textContent = window.Dialogs.wizardProgressLabel(
        view.current, view.steps);
      dialogButtonsBox.appendChild(progress);
      if (view.mode === "capturing" && view.structured) {
        paintWizardCapture(view);
      } else if (view.mode === "reviewing") {
        paintWizardReview(view);
      }
      /* waiting: the progress line alone — the next step's dialog (or
       * the pane's resumption) repaints this box on the next read. */
    }
    dialogButtonsBox.classList.remove("hidden");
  }

  function paintWizardCapture(view) {
    var options = view.structured.options || [];
    options.forEach(function (option, index) {
      var button = document.createElement("button");
      button.type = "button";
      /* data-wizard-index routes the tap to the wizard's LOCAL capture;
       * data-index lets the shared free-text editor find its row. */
      button.setAttribute("data-wizard-index", String(index));
      button.setAttribute("data-index", String(index));
      if (option.checked != null) {
        button.setAttribute(
          "aria-pressed", String(dialogWizard.isSelected(index)));
        if (option.unavailable_reason) {
          /* PN-19b: a row the server marked unavailable renders the
           * terminal's own state, announces itself disabled and never
           * enters the step's local toggling — same signal, same
           * honesty as the plain multiselect card. */
          button.disabled = true;
          button.setAttribute("aria-disabled", "true");
          var note = document.createElement("span");
          note.className = "dlg-opt-desc";
          note.textContent = window.Dialogs.unavailableNote();
          button.appendChild(note);
        }
      } else if (window.Dialogs.isMultiselect(view.structured)) {
        /* PN-25 S4: the walk/submit row of a wizard multiselect
         * (checked null) is not a checkbox — a dead checkbox-lookalike
         * invites a tap that can never do anything. Render it disabled
         * exactly like the plain card does; the step's Next is the
         * commit affordance. */
        button.disabled = true;
      }
      if (option.free_text === true) {
        button.setAttribute("data-free-text", "1");
      }
      if (dialogWizard.pickedIndex() === index) {
        /* PN-25 S3: a rebuild keeps the radio mark the machine holds —
         * the painted rows always match the local capture. */
        button.setAttribute("aria-current", "true");
      }
      var label = document.createElement("span");
      label.textContent = option.label == null ? "" : String(option.label);
      button.appendChild(label);
      if (option.description) {
        var description = document.createElement("span");
        description.className = "dlg-opt-desc";
        description.textContent = option.description;
        button.appendChild(description);
      }
      dialogButtonsBox.appendChild(button);
    });
    var back = document.createElement("button");
    back.type = "button";
    back.setAttribute("data-wizard-back", "1");
    back.textContent = window.Dialogs.wizardBackLabel();
    if (!view.canBack) {
      /* Back rewinds LOCAL selections only: a step already sent cannot
       * be un-sent, so the disabled button says why. */
      back.disabled = true;
      back.title = window.Dialogs.wizardBackDisabledReason(view.backReason);
    }
    dialogButtonsBox.appendChild(back);
    var next = document.createElement("button");
    next.type = "button";
    next.setAttribute("data-wizard-next", "1");
    next.className = "dlg-submit";
    next.textContent = window.Dialogs.wizardNextLabel();
    dialogButtonsBox.appendChild(next);
  }

  function paintWizardReview(view) {
    var title = document.createElement("div");
    title.className = "dlg-wizard-review";
    var strong = document.createElement("strong");
    strong.textContent = window.Dialogs.wizardReviewTitle();
    title.appendChild(strong);
    dialogButtonsBox.appendChild(title);
    view.answers.forEach(function (answer) {
      var row = document.createElement("div");
      row.className = "dlg-wizard-answer";
      var question = document.createElement("span");
      question.textContent = window.Dialogs.wizardProgressLabel(
        answer.step, view.steps) + " · " + answer.question;
      row.appendChild(question);
      var chosen = document.createElement("span");
      chosen.className = "dlg-opt-desc";
      var text = answer.labels.join(", ");
      if (answer.text) {
        text = (text ? text + " — " : "") + answer.text;
      }
      chosen.textContent = text;
      row.appendChild(chosen);
      /* PN-26 S1: only the step still on screen and NOT yet sent
       * offers Edit — a step the server already accepted cannot be
       * edited, so its row says why (the same spirit as Back's rule)
       * instead of offering a button whose tap could only end in the
       * server's refusal. */
      if (answer.submitted) {
        var note = document.createElement("span");
        note.className = "dlg-opt-desc";
        note.textContent = window.Dialogs.wizardEditSentNote();
        row.appendChild(note);
        dialogButtonsBox.appendChild(row);
        return;
      }
      var edit = document.createElement("button");
      edit.type = "button";
      edit.setAttribute("data-wizard-edit", String(answer.step));
      edit.textContent = window.Dialogs.wizardEditLabel();
      row.appendChild(edit);
      dialogButtonsBox.appendChild(row);
    });
    var confirm = document.createElement("button");
    confirm.type = "button";
    confirm.setAttribute("data-wizard-confirm", "1");
    confirm.className = "dlg-submit";
    confirm.textContent = window.Dialogs.wizardConfirmLabel();
    dialogButtonsBox.appendChild(confirm);
  }

  function handleWizardOption(button) {
    if (!dialogWizard || dialogBusy) return;
    var index = parseInt(button.getAttribute("data-wizard-index"), 10);
    if (isNaN(index)) return;
    var view = dialogWizard.view();
    if (view.mode !== "capturing" || !view.structured) return;
    var option = (view.structured.options || [])[index];
    if (!option) return;
    if (option.checked != null) {
      /* A checkbox tap is LOCAL state only — one explicit Next sends
       * the whole step, exactly like the plain multiselect card. */
      if (dialogWizard.toggle(index)) {
        button.setAttribute(
          "aria-pressed", String(dialogWizard.isSelected(index)));
        setDialogStatus("");
        refreshWizardBack();
      }
      return;
    }
    if (option.free_text === true) {
      openFreeTextEditor(button);
      return;
    }
    /* The pick is a radio: one row carries aria-current at a time. */
    if (!dialogWizard.pick(index)) return;
    var siblings = dialogButtonsBox.querySelectorAll(
      "button[data-wizard-index]");
    for (var i = 0; i < siblings.length; i++) {
      siblings[i].removeAttribute("aria-current");
    }
    button.setAttribute("aria-current", "true");
    setDialogStatus("");
    refreshWizardBack();
  }

  function runWizardSend(action) {
    if (!dialogWizard || dialogBusy) return;
    dialogBusy = true;
    setDialogButtonsBusy(true);
    setDialogStatus(t("reply.sending"));
    action().then(function (result) {
      dialogBusy = false;
      setDialogButtonsBusy(false);
      if (result.ok) {
        setDialogStatus("");
        /* The review/abort repaint happens NOW (no server round-trip
         * changed the dialog); the next step still needs a read. */
        repaintWizardCard();
        refreshState();
        return;
      }
      if (result.reason === "empty") {
        setDialogStatus(t("dialogs.none_selected"));
        return;
      }
      if (dialogWizard.view().mode === "aborted") {
        /* Drift the server refused (409 changed) or the stepper saw
         * (unexpected step): surface it, never retry. PN-26 S3: a send
         * that FAILED (network error or a non-409 status) has its own
         * message — the card and the status line agree on the cause. */
        setDialogStatus(window.Dialogs.wizardAbortMessage(
          dialogWizard.view().error));
        repaintWizardCard();
      }
    });
  }

  function sendWizardNext() {
    runWizardSend(function () { return dialogWizard.next(); });
  }

  function sendWizardConfirm() {
    runWizardSend(function () { return dialogWizard.confirm(); });
  }

  function sendWizardBack() {
    if (!dialogWizard || dialogBusy) return;
    var result = dialogWizard.back();
    if (result.ok) {
      setDialogStatus("");
      repaintWizardCard();
      return;
    }
    setDialogStatus(window.Dialogs.wizardBackDisabledReason(result.reason));
  }

  function doWizardEdit(step) {
    if (!dialogWizard || dialogBusy) return;
    if (dialogWizard.edit(Number(step))) {
      setDialogStatus("");
      repaintWizardCard();
    }
  }

  function answerDialogButton(button) {
    var index = parseInt(button.getAttribute("data-index"), 10);
    var paneId = replyKeys.getAttribute("data-pane");
    if (!lastStructured || !window.Dialogs || isNaN(index) || !paneId || dialogBusy) return;
    var labels = (lastStructured.options || []).map(function (option) {
      return option.label;
    });
    postDialogTap(
      paneId,
      window.Dialogs.answerPayload(paneId, lastStructured.fingerprint, index),
      labels,
      index);
  }

  /* A catalog row answers by NAME (+ provider): the model may not be on
   * the picker's painted window at all, so there is no option index. The
   * fingerprint guard is the same one every dialog answer carries. */
  function answerCatalogButton(button) {
    var index = parseInt(button.getAttribute("data-catalog"), 10);
    var paneId = replyKeys.getAttribute("data-pane");
    var row = catalogRowsShown && !isNaN(index) ? catalogRowsShown[index] : null;
    if (!lastStructured || !window.Dialogs || !row || !paneId || dialogBusy) return;
    postDialogTap(
      paneId,
      window.Dialogs.catalogAnswerPayload(paneId, lastStructured.fingerprint, row),
      [row.model],
      0);
  }

  function postDialogTap(paneId, payload, labels, index) {
    dialogBusy = true;
    setDialogButtonsBusy(true);
    setDialogStatus(t("reply.sending"));
    fetch("/pane/dialog/answer", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }))
      .then(function (resp) {
        if (!resp.ok) maybeOfferPairing(resp);
        return resp.json().catch(function () { return null; }).then(function (body) {
          return { ok: resp.ok, status: resp.status, body: body };
        });
      })
      .then(function (result) {
        if (result.ok) {
          var answered = result.body && result.body.option != null
            ? result.body.option : index;
          setDialogStatus(window.Dialogs.statusFor({ ok: true, option: answered }, labels));
          /* F7d fix: a verified answer consumed the picker — the held
           * modal card must not outlive it. */
          dropModalCard(paneId);
          /* A switched model may open a follow-up list on an IDLE pane
           * (opencode's Select variant): watch the modal read again so
           * its card appears instead of a silent open dialog. */
          if (result.body && result.body.next && modelSwitchPoll) {
            modelSwitchPoll.start(paneId);
          }
          /* The dialog usually closes or advances here: refresh now
           * instead of waiting a whole poll beat. */
          refreshState();
          return null;
        }
        /* A model switch the server could not confirm names what the
         * screen shows instead (e.g. another model stayed selected). */
        if (result.status === 502 && window.Dialogs.isModelPicker(lastStructured) &&
            result.body && typeof result.body.detail === "string" && result.body.detail) {
          setDialogStatus(result.body.detail);
          return null;
        }
        setDialogStatus(window.Dialogs.statusFor(
          { status: result.status, body: result.body }, labels));
        return null;
      })
      .catch(function () {
        setDialogStatus(window.Dialogs.statusFor(null, labels));
      })
      .then(function () {
        dialogBusy = false;
        setDialogButtonsBusy(false);
      });
  }

  function toggleDialogChoice(button) {
    /* A checkbox tap is LOCAL state only — it never posts. The server
     * sees the whole selection in one explicit submit. */
    if (!lastStructured || !dialogMultiSelection || dialogBusy) return;
    var index = parseInt(button.getAttribute("data-index"), 10);
    if (isNaN(index)) return;
    var option = (lastStructured.options || [])[index];
    if (!option || option.checked == null) return;  // not a checkbox row
    dialogMultiSelection.toggle(index);
    button.setAttribute(
      "aria-pressed", String(dialogMultiSelection.isSelected(index)));
  }

  function submitDialogChoices() {
    if (!lastStructured || !window.Dialogs || !dialogMultiSelection || dialogBusy) {
      return;
    }
    var paneId = replyKeys.getAttribute("data-pane");
    if (!paneId) return;
    var chosen = dialogMultiSelection.choices();
    if (!chosen.length) {
      /* The submit row does nothing with an empty selection — same as
       * the harness's own TUI. */
      setDialogStatus(t("dialogs.none_selected"));
      return;
    }
    dialogBusy = true;
    setDialogButtonsBusy(true);
    setDialogStatus(t("reply.sending"));
    var labels = (lastStructured.options || []).map(function (option) {
      return option.label;
    });
    var payload = window.Dialogs.choicesPayload(
      paneId, lastStructured.fingerprint, chosen);
    fetch("/pane/dialog/answer", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }))
      .then(function (resp) {
        if (!resp.ok) maybeOfferPairing(resp);
        return resp.json().catch(function () { return null; }).then(function (body) {
          return { ok: resp.ok, status: resp.status, body: body };
        });
      })
      .then(function (result) {
        if (result.ok) {
          /* The choreography consumed the selection: the agent's screen
           * is the truth from now on (per-box merge, doc S2/S9). */
          dialogMultiSelection.settle();
          setDialogStatus(window.Dialogs.statusFor({ ok: true }, labels));
          /* F7d fix: a verified answer consumed the picker — the held
           * modal card must not outlive it. */
          dropModalCard(paneId);
          /* The dialog usually closes or advances here: refresh now
           * instead of waiting a whole poll beat. */
          refreshState();
          return null;
        }
        setDialogStatus(window.Dialogs.statusFor(
          { status: result.status, body: result.body }, labels));
        return null;
      })
      .catch(function () {
        setDialogStatus(window.Dialogs.statusFor(null, labels));
      })
      .then(function () {
        dialogBusy = false;
        setDialogButtonsBusy(false);
      });
  }

  if (dialogButtonsBox) {
    dialogButtonsBox.addEventListener("click", function (event) {
      var node = event.target;
      var closest = node && node.closest ? node.closest.bind(node) : null;
      /* PN-21 S2, fail-closed: a focused card (a notes field owns the
       * agent's keyboard) answers NOTHING from here — the paint above
       * disables every row, and this guard refuses whatever still
       * reaches the handler (a stale listener, a synthetic event). */
      if (window.Dialogs &&
          window.Dialogs.focusedFeedbackOf(lastStructured)) {
        return;
      }
      if (closest) {
        /* The wizard stepper's own controls route first: its option
         * rows also carry data-index, but inside a wizard every tap is
         * LOCAL until Next/Confirm sends the step. */
        var wizardNext = closest("button[data-wizard-next]");
        if (wizardNext) {
          sendWizardNext();
          return;
        }
        var wizardBack = closest("button[data-wizard-back]");
        if (wizardBack) {
          sendWizardBack();
          return;
        }
        var wizardEdit = closest("button[data-wizard-edit]");
        if (wizardEdit) {
          /* PN-26 S1: the button carries its step in data-wizard-edit
           * (the dead data-step read handed edit() null and the tap
           * did nothing). */
          doWizardEdit(wizardEdit.getAttribute("data-wizard-edit"));
          return;
        }
        var wizardConfirm = closest("button[data-wizard-confirm]");
        if (wizardConfirm) {
          sendWizardConfirm();
          return;
        }
        var wizardOption = closest("button[data-wizard-index]");
        if (wizardOption) {
          handleWizardOption(wizardOption);
          return;
        }
      }
      var submit = node && node.closest
        ? node.closest("button[data-submit]") : null;
      if (submit) {
        submitDialogChoices();
        return;
      }
      var catalogButton = node && node.closest
        ? node.closest("button[data-catalog]") : null;
      if (catalogButton) {
        answerCatalogButton(catalogButton);
        return;
      }
      var button = node && node.closest ? node.closest("button[data-index]") : null;
      if (!button) return;
      if (window.Dialogs && window.Dialogs.isMultiselect(lastStructured)) {
        toggleDialogChoice(button);
        return;
      }
      if (button.getAttribute("data-free-text") === "1") {
        openFreeTextEditor(button);
        return;
      }
      answerDialogButton(button);
    });
  }

  /* ---------------- free-text editor (S3) --------------------------------
   * Tapping the dialog's free-text row opens an inline editor in the
   * card: an input plus one explicit send. The typed text passes the
   * SAME destructive guard the composer uses (a match needs the second
   * tap), and only then does {option, text} leave to the answer
   * endpoint — the server re-reads the pane, clears the field, types,
   * verifies the text on screen and commits. */
  function closeFreeTextEditor() {
    if (!dialogButtonsBox) return;
    var editor = dialogButtonsBox.querySelector(".dlg-free-row");
    if (editor) editor.remove();
  }

  function openFreeTextEditor(button) {
    if (!lastStructured || !window.Dialogs || dialogBusy) return;
    closeFreeTextEditor();
    var index = parseInt(button.getAttribute("data-index"), 10);
    if (isNaN(index)) return;
    var row = document.createElement("div");
    row.className = "dlg-free-row";
    row.style.display = "flex";
    row.style.gap = "6px";
    row.style.marginTop = "2px";
    var input = document.createElement("input");
    input.type = "text";
    input.setAttribute("data-free-text-input", "1");
    input.placeholder = window.Dialogs.editorPlaceholder();
    input.setAttribute("aria-label", window.Dialogs.editorPlaceholder());
    input.autocomplete = "off";
    input.enterKeyHint = "send";
    input.style.flex = "1";
    input.style.minWidth = "0";
    input.style.padding = "8px 10px";
    input.style.fontSize = "14px";
    input.style.border = "1px solid var(--line)";
    input.style.borderRadius = "10px";
    input.style.background = "var(--bg)";
    input.style.color = "var(--text)";
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        sendFreeText(index, input);
      }
    });
    var send = document.createElement("button");
    send.type = "button";
    send.setAttribute("data-free-text-send", "1");
    send.textContent = window.Dialogs.editorSendLabel();
    send.addEventListener("click", function () {
      sendFreeText(index, input);
    });
    row.appendChild(input);
    row.appendChild(send);
    button.after(row);
    input.focus();
  }

  function sendFreeText(index, input) {
    if (!lastStructured || !window.Dialogs || dialogBusy) return;
    var paneId = replyKeys.getAttribute("data-pane");
    var text = (input.value || "").trim();
    if (!paneId || !text) return;
    /* Destructive-command guard, the composer's own: a matching send
     * needs a second, explicit tap. The guard is client-side only —
     * the server delivers a confirmed answer uncensored and audits
     * it. PN-06: the own confirmation card replaces window.confirm —
     * the editor's send tap ARMED the answer, the card's confirm is
     * the deliberate second one. Fail-closed: a missing or failed
     * card sends nothing and the dialog status says so. */
    var destructive = window.DestructiveGuard
      ? window.DestructiveGuard.isDestructiveInput(text) : null;
    if (destructive) {
      var card = confirmCardFor();
      var requested = card && card.request({
        id: "dialog:" + (lastStructured.fingerprint || ""),
        match: destructive,
        text: text,
        status: function (line) { setDialogStatus(line); },
        onConfirm: function () { performFreeTextSend(index, paneId, text); },
      });
      if (!requested) setDialogStatus(t("confirm.not_sent"));
      return;
    }
    performFreeTextSend(index, paneId, text);
  }

  /* The confirmed free-text send itself: unchanged wire shape, status
   * painting and wizard capture, moved behind the guard's second tap
   * (PN-06). */
  function performFreeTextSend(index, paneId, text) {
    /* Inside a wizard the editor only CAPTURES the step's answer —
     * the step's Next (or the review's Confirm) is what sends it. */
    if (dialogWizard && dialogWizard.view().mode === "capturing" &&
        dialogWizard.freeTextOption() === index) {
      dialogWizard.setText(text);
      closeFreeTextEditor();
      setDialogStatus(window.Dialogs.statusFor(
        { ok: true, option: index }, labelsOfCurrentDialog()));
      repaintWizardCard();
      return;
    }
    dialogBusy = true;
    setDialogButtonsBusy(true);
    setDialogStatus(t("reply.sending"));
    var payload = window.Dialogs.freeTextPayload(
      paneId, lastStructured.fingerprint, index, text);
    fetch("/pane/dialog/answer", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }))
      .then(function (resp) {
        if (!resp.ok) maybeOfferPairing(resp);
        return resp.json().catch(function () { return null; }).then(function (body) {
          return { ok: resp.ok, status: resp.status, body: body };
        });
      })
      .then(function (result) {
        if (result.ok) {
          closeFreeTextEditor();
          setDialogStatus(window.Dialogs.statusFor({ ok: true, option: index }, labelsOfCurrentDialog()));
          /* F7d fix: a verified answer consumed the picker — the held
           * modal card must not outlive it. */
          dropModalCard(paneId);
          /* The dialog usually closes or advances here: refresh now
           * instead of waiting a whole poll beat. */
          refreshState();
          return null;
        }
        setDialogStatus(window.Dialogs.statusFor(
          { status: result.status, body: result.body }, labelsOfCurrentDialog()));
        return null;
      })
      .catch(function () {
        setDialogStatus(window.Dialogs.statusFor(null, labelsOfCurrentDialog()));
      })
      .then(function () {
        dialogBusy = false;
        setDialogButtonsBusy(false);
      });
  }

  function labelsOfCurrentDialog() {
    return (lastStructured && lastStructured.options || []).map(function (option) {
      return option.label;
    });
  }

  function renderScreen(view) {
    var wrap = viewScreen.parentElement;  // .gscreen-wrap
    var runs = (view && view.screen_runs) || null;
    var text = (view && view.screen) || "";
    var hasRuns = !!(runs && runs.length);
    var signature = hasRuns ? "runs:" + JSON.stringify(runs) : "text:" + text;
    if (signature !== lastScreenSignature) {
      lastScreenSignature = signature;
      if (hasRuns) paintRunsInto(viewScreen, runs);
      else viewScreen.textContent = text;
    }
    /* Keep the terminal's plain-text mirror separate from the reader state. */
    lastScreenText = hasRuns ? viewScreen.textContent : (text || null);
    if (hasRuns || text) wrap.classList.remove("hidden");
    else wrap.classList.add("hidden");
    agentView.classList.remove("hidden");  // reveal even if /conversation fails
  }

  /* ---------------- cockpit view tabs (vista del agente / pantalla / ---
   * historial / terminal) --------------------------------------------- *
   * One cockpit body, four views: exactly one panel is shown at a time,
   * so every surface gets real height instead of a permanent strip
   * under another. The choice is remembered so a reload lands back on
   * it. Tabs live in DOM order and the roving tabindex walks that order
   * with ArrowLeft/ArrowRight, like any ARIA tablist. */

  var AGENT_TABS = [
    { id: "agent", tab: tabAgent, panel: agentPanel },
    { id: "terminal", tab: tabTerminal, panel: terminalPanel },
    { id: "files", tab: tabFiles, panel: filesPanel },
  ];
  var currentAgentTabId = "agent";

  function agentTabById(name) {
    if (name === "screen") name = "terminal";
    if (name === "history") name = "agent";
    for (var i = 0; i < AGENT_TABS.length; i++) {
      if (AGENT_TABS[i].id === name) return AGENT_TABS[i];
    }
    return null;
  }

  function applyAgentTab(name) {
    var entry = agentTabById(name) || AGENT_TABS[0];
    currentAgentTabId = entry.id;
    for (var i = 0; i < AGENT_TABS.length; i++) {
      var selected = AGENT_TABS[i] === entry;
      AGENT_TABS[i].tab.setAttribute("aria-selected", selected ? "true" : "false");
      AGENT_TABS[i].tab.tabIndex = selected ? 0 : -1;
      AGENT_TABS[i].panel.classList.toggle("hidden", !selected);
    }
  }

  function selectAgentTab(name) {
    applyAgentTab(name);
    localStorage.setItem(TAB_KEY, currentAgentTabId);
    /* Reading views load on entry: an immediate mirror read for terminal,
     * an immediate workspace tree for files (W3-P2) — both ONLY on entry,
     * so boot-time traffic stays unchanged. */
    if (currentAgentTabId === "terminal") {
      firstMirrorPaint = true;
      refreshMirror();
    }
    if (currentAgentTabId === "files") {
      refreshWorkspaceFiles();
    }
  }

  /* Roving tabindex: ArrowLeft/ArrowRight move the selection through
   * the tablist in DOM order, wrapping at the ends. */
  function agentTabKeydown(event, index) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    var delta = event.key === "ArrowRight" ? 1 : -1;
    var next = AGENT_TABS[(index + delta + AGENT_TABS.length) % AGENT_TABS.length];
    next.tab.focus();
    next.tab.click();
  }

  tabAgent.addEventListener("click", function () { selectAgentTab("agent"); });
  if (tabTerminal) tabTerminal.addEventListener("click", function () { selectAgentTab("terminal"); });
  if (tabFiles) tabFiles.addEventListener("click", function () { selectAgentTab("files"); });
  tabAgent.addEventListener("keydown", function (event) { agentTabKeydown(event, 0); });
  if (tabTerminal) tabTerminal.addEventListener("keydown", function (event) { agentTabKeydown(event, 1); });
  if (tabFiles) tabFiles.addEventListener("keydown", function (event) { agentTabKeydown(event, 2); });
  applyAgentTab(agentTabById(localStorage.getItem(TAB_KEY)) ? localStorage.getItem(TAB_KEY) : "agent");

  /* ---------------- workspace files (W3-P2, doc 13 §1) --------------- *
   * The «Ficheros» tab: read-only explorer over the pane's cwd served
   * by /workspace/* — bounded tree, capped file preview, per-file git
   * diff. Everything fetches ON DEMAND (tab entry, refresh or the
   * Cambios button) so boot-time traffic stays unchanged. Painting is
   * createElement/textContent only: server paths and diff bodies are
   * DATA, never markup. The pure model lives in files.js; this wiring
   * owns readFetch and the DOM. */

  var filesTree = $("files-tree");
  var filesEmpty = $("files-empty");
  var filesStatus = $("files-status");
  var filesCwd = $("files-cwd");
  var filesRefreshBtn = $("files-refresh");
  var filesChangesBtn = $("files-changes");
  var filesViewer = $("files-viewer");
  var filesViewerPath = $("files-viewer-path");
  var filesViewerMeta = $("files-viewer-meta");
  var filesViewerClose = $("files-viewer-close");
  var filesViewerContent = $("files-viewer-content");
  var filesDiff = $("files-diff");
  var filesDiffTitle = $("files-diff-title");
  var filesDiffSummary = $("files-diff-summary");
  var filesDiffClose = $("files-diff-close");
  var filesCommitBar = $("files-commit-bar");
  var filesDiffFiles = $("files-diff-files");
  var filesDiffContent = $("files-diff-content");
  var filesSearchBox = document.querySelector(".files-search-box");
  var filesViewerFs = $("files-viewer-fullscreen");
  var filesDiffFs = $("files-diff-fullscreen");
  var filesToolbarFs = $("files-fullscreen-btn");
  var filesStatusMap = {};
  var filesSearchInput = $("files-search-input");
  var filesSearchClear = $("files-search-clear");
  var filesModeFilename = $("files-mode-filename");
  var filesModeContent = $("files-mode-content");
  var filesSearchResults = $("files-search-results");
  var filesSearchMode = "filename";
  var filesSearchTimer = null;

  var filesFetchSeq = 0;  // stale-response guard: only the newest load paints

  function workspaceFilesQuery(extra) {
    var pairs = [];
    var paneId = (typeof effectivePaneForReads === "function" ? effectivePaneForReads() : (selectedPane || lastEffectivePane)) || (replyKeys && replyKeys.getAttribute("data-pane")) || "";
    if (paneId) pairs.push("pane_id=" + encodeURIComponent(paneId));
    if (extra) {
      for (var key in extra) {
        if (extra[key]) pairs.push(key + "=" + encodeURIComponent(extra[key]));
      }
    }
    return pairs.length ? "?" + pairs.join("&") : "";
  }

  function setFilesStatus(message) {
    if (message) {
      filesStatus.textContent = message;
      filesStatus.classList.remove("hidden");
    } else {
      filesStatus.textContent = "";
      filesStatus.classList.add("hidden");
    }
  }

  function fetchWorkspaceJson(url, paint) {
    var seq = ++filesFetchSeq;
    readFetch(url).then(function (resp) {
      if (!resp.ok) maybeOfferPairing(resp);
      return resp.json().catch(function () { return null; });
    }).then(function (body) {
      if (seq !== filesFetchSeq) return;  // a newer load superseded this one
      paint(body);
    }).catch(function () {
      if (seq === filesFetchSeq) paint(null);
    });
  }

  function setSearchMode(mode) {
    filesSearchMode = mode;
    if (filesModeFilename) {
      filesModeFilename.classList.toggle("active", mode === "filename");
      filesModeFilename.setAttribute("aria-checked", mode === "filename" ? "true" : "false");
    }
    if (filesModeContent) {
      filesModeContent.classList.toggle("active", mode === "content");
      filesModeContent.setAttribute("aria-checked", mode === "content" ? "true" : "false");
    }
    if (filesSearchInput) {
      filesSearchInput.placeholder = mode === "filename"
        ? t("files.search_placeholder")
        : t("files.search_content_placeholder");
      if (filesSearchInput.value.trim()) {
        triggerSearch();
      }
    }
  }

  function clearSearch() {
    if (filesSearchInput) filesSearchInput.value = "";
    if (filesSearchClear) filesSearchClear.classList.add("hidden");
    if (filesSearchResults) {
      filesSearchResults.textContent = "";
      filesSearchResults.classList.add("hidden");
    }
    if (filesViewer && filesViewer.classList.contains("hidden") && filesDiff && filesDiff.classList.contains("hidden")) {
      if (filesSearchBox) filesSearchBox.classList.remove("hidden");
      filesTree.classList.remove("hidden");
    }
    setFilesStatus("");
  }

  function triggerSearch() {
    if (!filesSearchInput) return;
    var query = filesSearchInput.value.trim();
    if (!query) {
      clearSearch();
      return;
    }
    if (filesSearchClear) filesSearchClear.classList.remove("hidden");
    setFilesStatus(t("files.loading"));
    filesTree.classList.add("hidden");
    filesViewer.classList.add("hidden");
    filesDiff.classList.add("hidden");
    if (filesSearchResults) filesSearchResults.classList.remove("hidden");

    fetchWorkspaceJson(
      "/workspace/search" + workspaceFilesQuery({ q: query, mode: filesSearchMode }),
      paintSearchResults
    );
  }

  function escapeHtml(text) {
    var div = document.createElement("div");
    div.textContent = text || "";
    return div.innerHTML;
  }

  function highlightMatches(text, query) {
    if (!query || !text) return escapeHtml(text);
    var escapedQuery = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    var re = new RegExp("(" + escapedQuery + ")", "gi");
    var parts = String(text).split(re);
    var html = "";
    for (var i = 0; i < parts.length; i++) {
      if (parts[i].toLowerCase() === query.toLowerCase()) {
        html += '<mark class="files-match-highlight">' + escapeHtml(parts[i]) + '</mark>';
      } else {
        html += escapeHtml(parts[i]);
      }
    }
    return html;
  }

  function paintSearchResults(payload) {
    if (!filesSearchResults) return;
    filesSearchResults.textContent = "";
    if (!payload || !payload.available) {
      setFilesStatus((payload && payload.error) || t("files.error"));
      return;
    }
    var results = payload.results || [];
    var q = payload.query || "";
    if (!results.length) {
      setFilesStatus(t("files.no_matches", { query: q }));
      return;
    }
    setFilesStatus(
      (results.length === 1 ? t("files.match_one") : t("files.match_many", { count: results.length })) +
      (payload.truncated ? " " + t("files.limit_reached") : "")
    );

    for (var i = 0; i < results.length; i++) {
      (function (res) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "files-result-item" + (payload.mode === "content" ? " is-content" : "");

        var head = document.createElement("div");
        head.className = "files-result-head";

        var nameSpan = document.createElement("span");
        nameSpan.className = "files-result-name";
        nameSpan.innerHTML = highlightMatches(res.name, q);
        head.appendChild(nameSpan);

        if (typeof res.line === "number") {
          var lineSpan = document.createElement("span");
          lineSpan.className = "files-result-line";
          lineSpan.textContent = ":" + res.line;
          head.appendChild(lineSpan);
        }

        var dirName = res.path.slice(0, res.path.lastIndexOf("/"));
        if (dirName) {
          var pathSpan = document.createElement("span");
          pathSpan.className = "files-result-path";
          pathSpan.textContent = dirName;
          head.appendChild(pathSpan);
        }

        btn.appendChild(head);

        if (res.snippet) {
          var snip = document.createElement("pre");
          snip.className = "files-result-snippet";
          snip.innerHTML = highlightMatches(res.snippet, q);
          btn.appendChild(snip);
        }

        btn.addEventListener("click", function () {
          openWorkspaceFile(res.path, res.line);
        });

        filesSearchResults.appendChild(btn);
      })(results[i]);
    }
  }

  function refreshWorkspaceFiles() {
    clearSearch();
    setFilesStatus(t("files.loading"));
    filesEmpty.classList.add("hidden");
    filesViewer.classList.add("hidden");
    filesDiff.classList.add("hidden");
    filesTree.classList.remove("hidden");
    fetchWorkspaceJson("/workspace/tree" + workspaceFilesQuery({ depth: "1" }), paintWorkspaceTree);
  }

  function paintWorkspaceTree(payload) {
    filesTree.textContent = "";
    filesTree.classList.remove("hidden");
    if (!payload || !payload.available) {
      filesCwd.textContent = "";
      setFilesStatus((payload && payload.error) || t("files.error"));
      filesEmpty.classList.remove("hidden");
      return;
    }
    filesCwd.textContent = payload.cwd || "";
    setFilesStatus(payload.truncated ? t("files.truncated_tree") : "");
    var rows = window.FilesExplorer.treeRows(payload.entries);
    if (!rows.length) {
      filesEmpty.classList.remove("hidden");
      return;
    }
    filesEmpty.classList.add("hidden");
    for (var i = 0; i < rows.length; i++) {
      paintTreeRow(rows[i], filesTree);
    }
  }

  function paintTreeRow(row, container) {
    var parent = container || filesTree;
    if (row.type === "dir") {
      var group = document.createElement("div");
      group.className = "files-row-group";

      var item = document.createElement("button");
      item.type = "button";
      item.className = "files-row is-dir";
      item.setAttribute("aria-expanded", "false");

      var icon = document.createElement("span");
      icon.className = "files-row-icon";
      icon.textContent = "▸";

      var name = document.createElement("span");
      name.className = "files-row-name";
      name.textContent = row.name;

      var status = filesStatusMap[row.path];
      if (status) {
        var badge = window.FilesExplorer.statusBadge(status);
        var bEl = document.createElement("span");
        bEl.className = "diff-badge files-row-badge " + badge.cls;
        bEl.textContent = badge.code;
        name.appendChild(bEl);
      }

      var meta = document.createElement("span");
      meta.className = "files-row-meta";
      meta.textContent = [row.size, row.mtime].filter(Boolean).join(" · ");

      item.appendChild(icon);
      item.appendChild(name);
      item.appendChild(meta);
      item.style.paddingLeft = (6 + row.depth * 14) + "px";

      var children = document.createElement("div");
      children.className = "files-children hidden";

      item.addEventListener("click", function () {
        var isHidden = children.classList.contains("hidden");
        if (isHidden) {
          if (children.hasChildNodes()) {
            children.classList.remove("hidden");
            icon.textContent = "▾";
            item.setAttribute("aria-expanded", "true");
          } else {
            icon.textContent = "…";
            fetchWorkspaceJson(
              "/workspace/tree" + workspaceFilesQuery({ path: row.path, depth: "1" }),
              function (childPayload) {
                if (!childPayload || !childPayload.available) {
                  icon.textContent = "▸";
                  return;
                }
                var childRows = window.FilesExplorer.treeRows(childPayload.entries);
                children.textContent = "";
                if (!childRows.length) {
                  var emptyNotice = document.createElement("div");
                  emptyNotice.className = "files-empty-dir";
                  emptyNotice.textContent = "(vacío)";
                  emptyNotice.style.paddingLeft = (6 + (row.depth + 1) * 14) + "px";
                  children.appendChild(emptyNotice);
                } else {
                  for (var k = 0; k < childRows.length; k++) {
                    paintTreeRow(childRows[k], children);
                  }
                }
                children.classList.remove("hidden");
                icon.textContent = "▾";
                item.setAttribute("aria-expanded", "true");
              }
            );
          }
        } else {
          children.classList.add("hidden");
          icon.textContent = "▸";
          item.setAttribute("aria-expanded", "false");
        }
      });

      group.appendChild(item);
      group.appendChild(children);
      parent.appendChild(group);
      return;
    }

    /* Files open preview on click. Padding indents by path depth. */
    var item = document.createElement("button");
    item.type = "button";
    item.className = "files-row";
    item.addEventListener("click", function () { openWorkspaceFile(row.path); });

    var icon = document.createElement("span");
    icon.className = "files-row-icon";
    icon.textContent = "·";

    var name = document.createElement("span");
    name.className = "files-row-name";
    name.textContent = row.name;

    var status = filesStatusMap[row.path];
    if (status) {
      var badge = window.FilesExplorer.statusBadge(status);
      var bEl = document.createElement("span");
      bEl.className = "diff-badge files-row-badge " + badge.cls;
      bEl.textContent = badge.code;
      name.appendChild(bEl);
    }

    var meta = document.createElement("span");
    meta.className = "files-row-meta";
    meta.textContent = [row.size, row.mtime].filter(Boolean).join(" · ");

    item.appendChild(icon);
    item.appendChild(name);
    item.appendChild(meta);
    item.style.paddingLeft = (6 + row.depth * 14) + "px";
    parent.appendChild(item);
  }

  function openWorkspaceFile(path, targetLine) {
    setFilesStatus(t("files.loading"));
    fetchWorkspaceJson(
      "/workspace/file" + workspaceFilesQuery({ path: path }),
      function (body) { paintFileViewer(path, body, targetLine); }
    );
  }

  function paintFileViewer(path, body, targetLine) {
    if (!body || !body.available) {
      setFilesStatus((body && body.error) || t("files.error"));
      return;
    }
    setFilesStatus("");
    filesDiff.classList.add("hidden");
    filesViewerPath.textContent = body.path || path;
    var bits = [];
    if (body.binary) bits.push(t("files.binary"));
    if (body.truncated) bits.push(t("files.truncated"));
    if (typeof body.size === "number") bits.push(window.FilesExplorer.formatSize(body.size));
    filesViewerMeta.textContent = bits.join(" · ");
    filesViewerContent.textContent = "";

    if (body.binary) {
      var binMsg = document.createElement("div");
      binMsg.style.padding = "20px";
      binMsg.style.color = "var(--muted)";
      binMsg.textContent = t("files.binary");
      filesViewerContent.appendChild(binMsg);
    } else {
      var content = body.content || "";
      var lang = (window.FilesExplorer && window.FilesExplorer.detectLanguage)
        ? window.FilesExplorer.detectLanguage(path)
        : "plain";
      var lines = content.split("\n");
      var table = document.createElement("div");
      table.className = "files-code-table";
      var targetNum = typeof targetLine === "number" ? targetLine : parseInt(targetLine, 10);
      var targetEl = null;

      for (var i = 0; i < lines.length; i++) {
        var lineNum = i + 1;
        var row = document.createElement("div");
        row.className = "files-code-row";
        if (targetNum && lineNum === targetNum) {
          row.classList.add("is-target");
          targetEl = row;
        }

        var numSpan = document.createElement("span");
        numSpan.className = "files-code-num";
        numSpan.textContent = String(lineNum);
        row.appendChild(numSpan);

        var textSpan = document.createElement("span");
        textSpan.className = "files-code-text";
        if (window.FilesExplorer && window.FilesExplorer.highlightLine) {
          textSpan.innerHTML = window.FilesExplorer.highlightLine(lines[i], lang);
        } else {
          textSpan.textContent = lines[i];
        }
        row.appendChild(textSpan);

        table.appendChild(row);
      }
      filesViewerContent.appendChild(table);

      if (targetEl) {
        requestAnimationFrame(function () {
          targetEl.scrollIntoView({ block: "center", behavior: "smooth" });
        });
      }
    }

    if (filesSearchBox) filesSearchBox.classList.add("hidden");
    if (filesSearchResults) filesSearchResults.classList.add("hidden");
    filesTree.classList.add("hidden");
    filesDiff.classList.add("hidden");
    filesViewer.classList.remove("hidden");
  }

  function openWorkspaceChanges() {
    setFilesStatus(t("files.loading"));
    if (filesSearchBox) filesSearchBox.classList.add("hidden");
    if (filesSearchResults) filesSearchResults.classList.add("hidden");
    filesViewer.classList.add("hidden");
    fetchWorkspaceJson("/workspace/changes" + workspaceFilesQuery(), paintWorkspaceDiff);
  }

  function parseFallbackDiffLines(rawBody) {
    if (!rawBody) return [];
    var rawLines = rawBody.split("\n");
    var res = [];
    for (var j = 0; j < rawLines.length; j++) {
      var line = rawLines[j];
      var kind = "ctx";
      if (line.startsWith("@@")) {
        kind = "hunk";
      } else if (line.startsWith("+") && !line.startsWith("+++")) {
        kind = "add";
      } else if (line.startsWith("-") && !line.startsWith("---")) {
        kind = "del";
      } else if (
        line.startsWith("diff --") ||
        line.startsWith("index ") ||
        line.startsWith("--- ") ||
        line.startsWith("+++ ") ||
        line.startsWith("new file ") ||
        line.startsWith("deleted file ") ||
        line.startsWith("similarity index ") ||
        line.startsWith("rename ") ||
        line.startsWith("commit ") ||
        line.startsWith("Author: ") ||
        line.startsWith("Date: ") ||
        line.startsWith("Merge: ")
      ) {
        kind = "header";
      }
      res.push({ kind: kind, text: line });
    }
    return res;
  }

  function renderColoredDiff(lines, rawBody) {
    filesDiffContent.textContent = "";
    var effLines = (lines && lines.length) ? lines : parseFallbackDiffLines(rawBody);
    if (!effLines.length) {
      filesDiffContent.textContent = rawBody || "";
      return;
    }
    var frag = document.createDocumentFragment();
    for (var i = 0; i < effLines.length; i++) {
      var item = effLines[i];
      var span = document.createElement("span");
      span.className = "diff-line diff-line-" + (item.kind || "ctx");
      span.textContent = item.text;
      frag.appendChild(span);
    }
    filesDiffContent.appendChild(frag);
  }

  function paintWorkspaceDiff(body) {
    filesDiffFiles.textContent = "";
    filesDiffContent.textContent = "";
    if (filesCommitBar) {
      filesCommitBar.textContent = "";
      filesCommitBar.classList.add("hidden");
    }
    if (!body || !body.available) {
      setFilesStatus((body && body.error) || t("files.error"));
      return;
    }
    if (!body.is_git_repo) {
      setFilesStatus(t("files.not_git"));
      return;
    }
    setFilesStatus(body.truncated ? t("files.truncated") : "");

    filesTree.classList.add("hidden");
    filesViewer.classList.add("hidden");
    filesDiff.classList.remove("hidden");

    // Update status map for badges in tree and chips
    filesStatusMap = {};
    if (Array.isArray(body.entries)) {
      for (var k = 0; k < body.entries.length; k++) {
        var ent = body.entries[k];
        if (ent && ent.path) filesStatusMap[ent.path] = ent.status;
      }
    }

    var hasWorkingChanges = body.entries && body.entries.length > 0;
    var viewingRef = body.ref || null;

    if (viewingRef) {
      if (filesDiffTitle) filesDiffTitle.textContent = t("files.commit_ref", { ref: viewingRef.slice(0, 7) });
      if (filesDiffSummary) {
        var cmtObj = body.commits && body.commits.find(function (c) { return c.sha.startsWith(viewingRef) || viewingRef.startsWith(c.sha); });
        filesDiffSummary.textContent = cmtObj ? (cmtObj.message + " (" + cmtObj.time + ")") : "";
      }
    } else {
      if (filesDiffTitle) filesDiffTitle.textContent = hasWorkingChanges ? t("files.diff_title") : t("files.diff_clean");
      if (filesDiffSummary) filesDiffSummary.textContent = window.FilesExplorer.statusSummary(body.entries);
    }

    // Render commit history bar (Lazygit-style commits bar)
    if (filesCommitBar && Array.isArray(body.commits) && body.commits.length) {
      filesCommitBar.classList.remove("hidden");
      var workChip = document.createElement("button");
      workChip.type = "button";
      workChip.className = "files-commit-chip" + (!viewingRef ? " active" : "");
      workChip.textContent = hasWorkingChanges ? t("files.changes_chip", { count: body.entries.length }) : t("files.clean_chip");
      workChip.addEventListener("click", function () {
        openWorkspaceChanges();
      });
      filesCommitBar.appendChild(workChip);

      for (var cIdx = 0; cIdx < body.commits.length; cIdx++) {
        (function (cmt) {
          var isCur = viewingRef && (cmt.sha.startsWith(viewingRef) || viewingRef.startsWith(cmt.sha));
          var cChip = document.createElement("button");
          cChip.type = "button";
          cChip.className = "files-commit-chip" + (isCur ? " active" : "");
          cChip.title = cmt.message + " (" + cmt.time + ")";
          var shortMsg = cmt.message.length > 22 ? cmt.message.slice(0, 22) + "…" : cmt.message;
          cChip.textContent = cmt.sha + " " + shortMsg;
          cChip.addEventListener("click", function () {
            setFilesStatus(t("files.loading"));
            fetchWorkspaceJson("/workspace/changes" + workspaceFilesQuery({ ref: cmt.sha }), paintWorkspaceDiff);
          });
          filesCommitBar.appendChild(cChip);
        })(body.commits[cIdx]);
      }
    }

    var chunks = (window.FilesExplorer && typeof window.FilesExplorer.diffFiles === "function")
      ? window.FilesExplorer.diffFiles(body.diff)
      : [];
    if (!chunks.length) {
      if (!viewingRef && !hasWorkingChanges && body.commits && body.commits.length) {
        // Auto-load latest commit when tree is clean so user immediately sees what changed
        setFilesStatus(t("files.clean_showing_commit", { sha: body.commits[0].sha }));
        fetchWorkspaceJson("/workspace/changes" + workspaceFilesQuery({ ref: body.commits[0].sha }), paintWorkspaceDiff);
        return;
      }
      if (body.diff && body.diff.trim()) {
        var fallbackLines = parseFallbackDiffLines(body.diff);
        paintDiffChip({
          file: viewingRef ? t("files.commit_ref", { ref: viewingRef.slice(0, 7) }) : "diff",
          body: body.diff,
          parsedLines: fallbackLines,
          additions: fallbackLines.filter(function (l) { return l.kind === "add"; }).length,
          deletions: fallbackLines.filter(function (l) { return l.kind === "del"; }).length,
        }, true);
      } else {
        filesDiffContent.textContent = t("files.no_diff");
      }
    } else {
      for (var i = 0; i < chunks.length; i++) paintDiffChip(chunks[i], i === 0);
    }
  }

  function paintDiffChip(chunk, selected) {
    var chip = document.createElement("button");
    chip.type = "button";
    chip.className = "files-diff-chip" + (selected ? " active" : "");
    chip.setAttribute("role", "option");

    // Status badge (M, A, D, ?)
    var status = filesStatusMap[chunk.file];
    if (status) {
      var badge = window.FilesExplorer.statusBadge(status);
      var bEl = document.createElement("span");
      bEl.className = "diff-badge " + badge.cls;
      bEl.textContent = badge.code;
      chip.appendChild(bEl);
    }

    var nameSpan = document.createElement("span");
    nameSpan.textContent = chunk.file;
    chip.appendChild(nameSpan);

    if (chunk.additions || chunk.deletions) {
      if (chunk.additions) {
        var addEl = document.createElement("span");
        addEl.className = "diff-stat-add";
        addEl.textContent = "+" + chunk.additions;
        chip.appendChild(addEl);
      }
      if (chunk.deletions) {
        var delEl = document.createElement("span");
        delEl.className = "diff-stat-del";
        delEl.textContent = "-" + chunk.deletions;
        chip.appendChild(delEl);
      }
    }

    chip.addEventListener("click", function () {
      var chips = filesDiffFiles.children;
      for (var i = 0; i < chips.length; i++) chips[i].classList.remove("active");
      chip.classList.add("active");
      renderColoredDiff(chunk.parsedLines, chunk.body);
    });
    filesDiffFiles.appendChild(chip);
    if (selected) renderColoredDiff(chunk.parsedLines, chunk.body);
  }

  filesRefreshBtn.addEventListener("click", refreshWorkspaceFiles);
  filesChangesBtn.addEventListener("click", openWorkspaceChanges);
  if (filesToolbarFs) filesToolbarFs.addEventListener("click", toggleCockpitFullscreen);
  if (filesViewerFs) filesViewerFs.addEventListener("click", toggleCockpitFullscreen);
  if (filesDiffFs) filesDiffFs.addEventListener("click", toggleCockpitFullscreen);

  filesViewerClose.addEventListener("click", function () {
    filesViewer.classList.add("hidden");
    if (filesSearchBox) filesSearchBox.classList.remove("hidden");
    if (filesSearchInput && filesSearchInput.value.trim()) {
      if (filesSearchResults) filesSearchResults.classList.remove("hidden");
    } else {
      filesTree.classList.remove("hidden");
    }
  });
  filesDiffClose.addEventListener("click", function () {
    filesDiff.classList.add("hidden");
    if (filesSearchBox) filesSearchBox.classList.remove("hidden");
    if (filesSearchInput && filesSearchInput.value.trim()) {
      if (filesSearchResults) filesSearchResults.classList.remove("hidden");
    } else {
      filesTree.classList.remove("hidden");
    }
  });

  if (filesSearchInput) {
    filesSearchInput.addEventListener("input", function () {
      clearTimeout(filesSearchTimer);
      filesSearchTimer = setTimeout(triggerSearch, 180);
    });
    filesSearchInput.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        clearSearch();
      }
    });
  }
  if (filesSearchClear) {
    filesSearchClear.addEventListener("click", clearSearch);
  }
  if (filesModeFilename) {
    filesModeFilename.addEventListener("click", function () { setSearchMode("filename"); });
  }
  if (filesModeContent) {
    filesModeContent.addEventListener("click", function () { setSearchMode("content"); });
  }

  // Quick Open shortcut (Ctrl+P / Cmd+P)
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && (e.key === "p" || e.key === "P") && !e.shiftKey) {
      var filesTabBtn = $("tab-files");
      if (filesTabBtn) {
        e.preventDefault();
        filesTabBtn.click();
        if (filesSearchInput) {
          filesSearchInput.focus();
          filesSearchInput.select();
        }
      }
    }
  });

  function toggleHistoryFind(force) {
    if (!historyFindBar) return;
    var isHidden = historyFindBar.classList.contains("hidden");
    var show = typeof force === "boolean" ? force : isHidden;
    historyFindBar.classList.toggle("hidden", !show);
    localStorage.setItem("herdr-brain-search-open", show ? "true" : "false");
    if (show && historyFind) historyFind.focus();
  }
  if (historyFindToggle) historyFindToggle.addEventListener("click", function () { toggleHistoryFind(); });
  if (historyFindClose) historyFindClose.addEventListener("click", function () { toggleHistoryFind(false); });
  if (localStorage.getItem("herdr-brain-search-open") === "true") {
    toggleHistoryFind(true);
  }

  /* Cockpit fullscreen mode (reading without UI chrome) */
  var cockpitFullscreen = false;

  function setCockpitFullscreen(active) {
    cockpitFullscreen = !!active;
    document.body.classList.toggle("cockpit-fullscreen", cockpitFullscreen);
    var fsBtns = [cockpitFsToggle, filesViewerFs, filesDiffFs, filesToolbarFs];
    for (var i = 0; i < fsBtns.length; i++) {
      if (fsBtns[i]) {
        fsBtns[i].classList.toggle("active", cockpitFullscreen);
        fsBtns[i].setAttribute("aria-pressed", cockpitFullscreen ? "true" : "false");
      }
    }
    if (cockpitFullscreen) {
      if (document.documentElement.requestFullscreen && !document.fullscreenElement) {
        document.documentElement.requestFullscreen().catch(function () {});
      }
    } else {
      if (document.exitFullscreen && document.fullscreenElement) {
        document.exitFullscreen().catch(function () {});
      }
    }
  }

  function toggleCockpitFullscreen() {
    setCockpitFullscreen(!cockpitFullscreen);
  }

  if (cockpitFsToggle) cockpitFsToggle.addEventListener("click", toggleCockpitFullscreen);
  if (cockpitFsExit) cockpitFsExit.addEventListener("click", function () { setCockpitFullscreen(false); });

  document.addEventListener("fullscreenchange", function () {
    if (!document.fullscreenElement && cockpitFullscreen) {
      setCockpitFullscreen(false);
    }
  });

  /* ---------------- Historial tab: full transcript by cursor (doc 05) -
   * The pagination state machine is the pure HistoryView module
   * (static/history.js, tested in tests/js); this wiring owns fetches
   * (readFetch: bearer + pairing 403 recovery), the DOM (text nodes
   * only) and the generation guard that keeps a late response from an
   * abandoned pane out of the view. */

  var historyModel = window.HistoryView ? HistoryView.createHistoryModel() : null;
  var historySeq = 0;
  var historyRenderStart = 0;
  var historyJumpTop = null;
  var historyFind = $("history-find");
  var historyFindCount = $("history-find-count");
  var historyPrev = $("history-find-prev");
  var historyNext = $("history-find-next");
  var historyMatches = [];
  var historyMatch = -1;
  var HISTORY_MORE_LABEL = function () { return t("history.more"); };
  var HISTORY_BUSY_LABEL = function () { return t("common.loading"); };
  var HISTORY_TOP_THRESHOLD = 24;  // px from the top that counts as "parked at the oldest edge"

  /* The pane the cockpit is actually reading, same convention as the
   * glance label: an explicit selection wins, else the pane /herd is
   * showing (lastEffectivePane). A bare selectedPane follows the FOCUSED
   * pane server-side — fine for stateless /view, wrong for cursor pages
   * and pane-addressed mirror reads, which need one concrete pane. */
  function effectivePaneForReads() {
    return selectedPane || lastEffectivePane;
  }

  function openHistoryTab() {
    toggleHistoryFind(true);
    if (historyTurns) historyTurns.classList.remove("hidden");
    if (historyModel) loadHistoryFirstPage();
  }

  /* The pane under the cockpit changed (explicit selection or a /herd
   * poll moving the effective pane): everything held for the old pane is
   * dropped, and the reading views reload only when their tab is shown. */
  function historyPaneChanged() {
    if (!historyModel) return;
    historySeq++;
    historyModel.reset();
    historyTurns.textContent = "";
    historyTurns.classList.add("hidden");
    historyRenderStart = 0;
    historyJumpTop = null;
    historyMore.classList.add("hidden");
    if (historyFind) historyFind.value = "";
    updateHistoryFind(false);
  }

  function historyFollowPane() {
    if (!historyModel) return;
    if (historyModel.state().paneId === effectivePaneForReads()) return;
    historyPaneChanged();
  }

  function setHistoryBusy(busy) {
    if (!historyMore) return;
    if (busy) {
      historyMore.disabled = true;
      historyMore.textContent = HISTORY_BUSY_LABEL();
    } else {
      historyMore.disabled = false;
      historyMore.textContent = HISTORY_MORE_LABEL();
    }
  }

  function buildHistoryTurn(turn) {
    var el = document.createElement("div");
    el.className = "hturn " + (turn.role === "user" ? "user" : "assistant");
    var roleEl = document.createElement("span");
    roleEl.className = "ht-role";
    roleEl.textContent = turn.role === "user" ? t("reader.you") : t("reader.agent");
    var textEl = document.createElement("span");
    textEl.className = "ht-text";
    /* textContent only: transcript text is data to read, never markup. */
    textEl.textContent = turn.text || "";
    el.appendChild(roleEl);
    el.appendChild(textEl);
    return el;
  }

  /* PN-07 (D13 V1) — typed tool-call cards for old history turns.
   *
   * The glance mounts its recent window through the server-sanitized
   * rendered snapshot; the history turns ride the SAME route: the held
   * snapshot (reader.htmlFor, keyed role+masked-text) is looked up per
   * RUN of consecutive same-role turns — the glance coalesces such a run
   * into one turn by joining its masked texts with "\n\n", so the run's
   * joined key is the only key that can match. The run head mounts the
   * card through reader.mountTurn (the only innerHTML path — no new
   * client-side HTML assembly from raw transcript text); its members are
   * covered (raw hidden, kept in the DOM for search). Anything the
   * route does not recognize keeps the raw textContent path. Read-only:
   * anchors degrade to text and none of the glance's interactive wiring
   * (replay anchors, mermaid viewer) is ever applied here — no card
   * interaction can send anything. */

  function hardenHistoryCard(content) {
    content.querySelectorAll("a").forEach(function (a) {
      a.parentNode.replaceChild(document.createTextNode(a.textContent), a);
    });
  }

  function paintHistoryCard(el, relIndex, runAt) {
    var run = runAt[relIndex];
    var html = run ? reader.htmlFor(run.role, run.text) : null;
    var content = el.querySelector(".reader-content");
    if (!html) {
      if (content) content.remove();
      if (el.readerHtml) el.readerHtml = null;
      el.classList.remove("has-rendered");
      el.classList.remove("run-covered");
      return;
    }
    if (relIndex !== run.start) {
      /* A covered member: the run head's card holds the content. */
      if (content) content.remove();
      if (el.readerHtml) el.readerHtml = null;
      el.classList.remove("has-rendered");
      el.classList.add("run-covered");
      return;
    }
    el.classList.remove("run-covered");
    el.classList.add("has-rendered");
    if (!content) {
      content = document.createElement("div");
      content.className = "reader-content";
      el.appendChild(content);
    }
    if (el.readerHtml !== html || !content.childNodes.length) {
      reader.mountTurn(content, { text: run.text, html: html });
      hardenHistoryCard(content);
    }
    el.readerHtml = html;
  }

  /* Re-paints the visible rows' card state from the current model and
   * the held snapshot — idempotent, so first page, prepends and
   * snapshot upgrades (progressive fill) all land here. */
  function reconcileHistoryCards() {
    if (!historyModel || !historyTurns || !window.HistoryView) return;
    var count = historyModel.state().count;
    if (count <= historyRenderStart) return;
    var visible = [];
    for (var i = historyRenderStart; i < count; i++) {
      visible.push(historyModel.turnAt(i));
    }
    var runs = HistoryView.historyRuns(visible);
    var runAt = {};
    runs.forEach(function (run) {
      for (var k = run.start; k < run.end; k++) runAt[k] = run;
    });
    var rows = historyTurns.children;
    for (var row = 0; row < rows.length; row++) {
      paintHistoryCard(rows[row], row, runAt);
    }
  }

  function revealHistoryThrough(start) {
    if (start >= historyRenderStart) return;
    var fragment = document.createDocumentFragment();
    for (var i = start; i < historyRenderStart; i++) {
      fragment.appendChild(buildHistoryTurn(historyModel.turnAt(i)));
    }
    historyTurns.insertBefore(fragment, historyTurns.firstChild);
    historyRenderStart = start;
    reconcileHistoryCards();
    paintHistoryPager();
  }

  function paintHistoryPager() {
    var state = historyModel.state();
    historyMore.classList.toggle("hidden", !(historyRenderStart || state.count && state.hasMore));
  }

  function paintHistoryFindCount() {
    if (!historyFind) return;
    historyFindCount.textContent = !historyFind.value.trim() ? "" : historyMatches.length ?
      t("history.find_count", { current: historyMatch + 1, total: historyMatches.length }) :
      t("history.find_none");
    historyPrev.disabled = historyNext.disabled = historyMatches.length === 0;
  }

  function paintHistoryMatches() {
    var index = 0;
    while (index < historyMatches.length && historyMatches[index].turnIndex < historyRenderStart) index++;
    for (var row = 0; row < historyTurns.children.length; row++) {
      var turnIndex = historyRenderStart + row;
      var el = historyTurns.children[row];
      /* PN-07: the raw body span is the search surface — cards live in a
       * sibling .reader-content, so never target the row's lastChild. */
      var body = el.querySelector(".ht-text");
      var matched = !!historyMatches[index] && historyMatches[index].turnIndex === turnIndex;
      var carded = el.classList.contains("has-rendered") ||
        el.classList.contains("run-covered");
      if (carded) {
        /* A carded row shows its raw fragment only while it paints
         * match marks; otherwise the card (or the run cover) owns the
         * row and the raw text stays hidden. */
        if (!matched && !body.childElementCount) {
          body.classList.remove("revealed");
          continue;
        }
        body.classList.add("revealed");
      } else if (!body.childElementCount && !matched) {
        continue;
      }
      var text = historyModel.turnAt(turnIndex).text || "";
      var offset = 0;
      body.textContent = "";
      while (index < historyMatches.length && historyMatches[index].turnIndex === turnIndex) {
        var hit = historyMatches[index];
        var mark = document.createElement("mark");
        mark.dataset.historyMatch = index++;
        mark.textContent = text.slice(hit.start, hit.end);
        body.append(text.slice(offset, hit.start), mark);
        offset = hit.end;
      }
      body.append(text.slice(offset));
      if (carded && !matched) body.classList.remove("revealed");
    }
  }

  function selectHistoryMatch(jump) {
    var hit = historyMatches[historyMatch];
    if (hit && jump && hit.turnIndex < historyRenderStart) {
      revealHistoryThrough(hit.turnIndex);
      paintHistoryMatches();
    }
    var prior = historyTurns.querySelector("mark.current");
    if (prior) prior.classList.remove("current");
    var mark = hit && historyTurns.querySelector('[data-history-match="' + historyMatch + '"]');
    if (mark) {
      mark.classList.add("current");
      if (jump) {
        // Scroll only this list; a find jump does not ask for unread pages.
        historyTurns.scrollTop += mark.getBoundingClientRect().top -
          historyTurns.getBoundingClientRect().top - historyTurns.clientHeight / 2;
        historyJumpTop = historyTurns.scrollTop;
      }
    }
    paintHistoryFindCount();
  }

  function updateHistoryFind(jump, prepended) {
    if (!historyFind) return;
    var oldCount = historyMatches.length;
    historyMatches = historyModel.find(historyFind.value);
    historyMatch = !historyMatches.length ? -1 : prepended && historyMatch >= 0 ?
      historyMatch + historyMatches.length - oldCount : 0;
    paintHistoryMatches();
    selectHistoryMatch(jump);
  }

  function moveHistoryMatch(step) {
    var count = historyMatches.length;
    if (!count) return;
    historyMatch = (historyMatch + step + count) % count;
    selectHistoryMatch(true);
  }

  if (historyFind) {
    historyFind.addEventListener("input", function () { updateHistoryFind(true); });
    historyFind.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      moveHistoryMatch(event.shiftKey ? -1 : 1);
    });
    historyPrev.addEventListener("click", function () { moveHistoryMatch(-1); });
    historyNext.addEventListener("click", function () { moveHistoryMatch(1); });
  }

  function renderHistoryFirstPage(result) {
    historyTurns.textContent = "";
    historyRenderStart = result.turns.length;
    revealHistoryThrough(Math.max(0, historyRenderStart - HistoryView.HISTORY_PAGE_LIMIT));
    historyTurns.scrollTop = historyTurns.scrollHeight;
    updateHistoryFind(true);
    var hasTurns = !!(result.turns && result.turns.length);
    historyTurns.classList.toggle("hidden", !hasTurns);
    var empty = !result.turns.length && (!glanceTurns || !glanceTurns.children.length);
    historyEmpty.classList.toggle("hidden", !empty);
    paintHistoryPager();
    if (empty) historyEmpty.textContent = t("history.empty");
  }

  function renderHistoryOlderPage(result) {
    /* Prepend the genuinely-new turns and keep the viewport on the same
     * content: everything shifted down by the added height. */
    var beforeHeight = historyTurns.scrollHeight;
    var beforeTop = historyTurns.scrollTop;
    historyRenderStart += result.prepend.length;
    revealHistoryThrough(0);
    updateHistoryFind(false, true);
    historyTurns.scrollTop = beforeTop + (historyTurns.scrollHeight - beforeHeight);
    paintHistoryPager();
  }

  function loadHistoryFirstPage() {
    if (!historyModel) return;
    var paneId = effectivePaneForReads();
    var req = historyModel.firstPage(paneId);
    if (!req) return;
    var seq = ++historySeq;
    setHistoryBusy(true);
    readFetch(req.url)
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        if (seq !== historySeq) return;  // a newer request superseded this one
        renderHistoryFirstPage(historyModel.applyFirstPage(data));
      })
      .catch(function () {
        if (seq !== historySeq) return;
        historyModel.fail();
        historyTurns.textContent = "";
        historyMore.classList.add("hidden");
        historyEmpty.textContent = t("history.fail");
        historyEmpty.classList.remove("hidden");
      })
      .then(function () {
        if (seq === historySeq) setHistoryBusy(false);
      });
  }

  function loadHistoryOlderPage() {
    if (!historyModel) return;
    var req = historyModel.olderPage();
    if (!req) return;
    var seq = ++historySeq;
    setHistoryBusy(true);
    readFetch(req.url)
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        if (seq !== historySeq) return;
        renderHistoryOlderPage(historyModel.applyOlderPage(data));
      })
      .catch(function () {
        if (seq !== historySeq) return;
        historyModel.fail();  // what is on screen stays; the pager retries
      })
      .then(function () {
        if (seq === historySeq) setHistoryBusy(false);
      });
  }

  if (historyMore) {
    historyMore.addEventListener("click", growHistoryUpward);
  }
  function growHistoryUpward() {
    if (!historyRenderStart) { loadHistoryOlderPage(); return; }
    var beforeHeight = historyTurns.scrollHeight;
    var beforeTop = historyTurns.scrollTop;
    revealHistoryThrough(Math.max(0, historyRenderStart - HistoryView.HISTORY_PAGE_LIMIT));
    paintHistoryMatches();
    selectHistoryMatch(false);
    historyTurns.scrollTop = beforeTop + historyTurns.scrollHeight - beforeHeight;
  }
  /* Scroll-to-top loading: parked at the oldest edge with more pages to
   * come, the next older page loads without hunting for the button. */
  if (historyTurns) {
    historyTurns.addEventListener("scroll", function () {
      if (!historyModel) return;
      if (historyTurns.scrollTop === historyJumpTop) return;
      historyJumpTop = null;
      var st = historyModel.state();
      if ((historyRenderStart || st.hasMore) && !st.loading &&
          historyTurns.scrollTop <= HISTORY_TOP_THRESHOLD) {
        growHistoryUpward();
      }
    });
  }

  /* ---------------- Terminal tab: live pane mirror (doc 05) ----------
   * /pane/{id}/mirror serves the visible window as ANSI runs (masked
   * server-side); paintRunsInto reproduces them faithfully. The mirror
   * rides the SAME poll as /herd, /view and /conversation — but only
   * while its tab is visible: a hidden tab issues no fetch at all. No
   * terminal emulation here, the pane already did it. */

  var lastMirrorSignature = null;
  var firstMirrorPaint = true;

  function mirrorTabVisible() {
    return !!(terminalPanel && !terminalPanel.classList.contains("hidden") &&
      !agentView.classList.contains("hidden"));
  }

  function refreshMirror() {
    if (!mirrorTabVisible()) return;
    var paneId = effectivePaneForReads();
    var url = window.HistoryView ? HistoryView.mirrorUrl(paneId) : null;
    if (!url) {
      mirrorEmpty.classList.remove("hidden");
      return;
    }
    readFetch(url)
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        /* Same pane expression that chose the URL: a pane that moved
         * while the read was in flight is not painted over. */
        if (!mirrorTabVisible() || effectivePaneForReads() !== paneId) return;
        var runs = (data && data.runs) || [];
        var signature = JSON.stringify(runs);
        if (signature !== lastMirrorSignature) {
          lastMirrorSignature = signature;
          var wasAtBottom = mirrorScreen ? (mirrorScreen.scrollHeight - mirrorScreen.scrollTop - mirrorScreen.clientHeight < 50) : false;
          if (runs.length) {
            paintRunsInto(mirrorScreen, runs);
            mirrorWrap.classList.remove("hidden");
            if (wasAtBottom || firstMirrorPaint) {
              mirrorScreen.scrollTop = mirrorScreen.scrollHeight;
              firstMirrorPaint = false;
            }
          } else {
            mirrorScreen.textContent = "";
            mirrorWrap.classList.add("hidden");
          }
          mirrorEmpty.classList.toggle("hidden", runs.length > 0);
        }
      })
      .catch(function () { /* the next poll beat retries */ });
  }

  var termNowrap = localStorage.getItem("herdr-brain-terminal-nowrap") === "true";

  /* ---------------- Terminal scrollback loader (PN-07, hueco #9) ------
   * /screen already served ~120 masked scrollback lines but no JS
   * consumed them: what scrolled past was unreachable from the phone.
   * The loader is USER-INVOKED (never a boot-time fetch), paints the
   * masked text as DATA (textContent only), keeps the live mirror
   * painting, and its state survives tab switches within the session —
   * until the pane changes, when the stale tail must not survive. */

  var screenBacklog = $("screen-backlog");
  var screenBacklogText = $("screen-backlog-text");
  var termScrollbackBtn = $("terminal-scrollback");
  var screenBacklogState = null;   /* { paneId, text, failed } */
  var screenBacklogSeq = 0;

  function paintScreenBacklog() {
    if (!screenBacklog || !screenBacklogState) return;
    screenBacklog.classList.remove("hidden");
    if (screenBacklogState.failed) {
      screenBacklogText.textContent = t("terminal.scrollback_fail");
    } else if (screenBacklogState.text) {
      screenBacklogText.textContent = screenBacklogState.text;
    } else {
      screenBacklogText.textContent = t("terminal.scrollback_empty");
    }
  }

  /* Drops (or repaints) the held tail so it never names another pane. */
  function syncScreenBacklog() {
    if (!screenBacklog || !screenBacklogState) return;
    if (screenBacklogState.paneId !== effectivePaneForReads()) {
      screenBacklogState = null;
      screenBacklogText.textContent = "";
      screenBacklog.classList.add("hidden");
      return;
    }
    paintScreenBacklog();
  }

  function loadScreenBacklog() {
    if (!screenBacklog) return;
    var paneId = effectivePaneForReads();
    var url = window.HistoryView ? HistoryView.screenUrl(paneId) : null;
    if (!url) return;
    var seq = ++screenBacklogSeq;
    if (termScrollbackBtn) termScrollbackBtn.disabled = true;
    readFetch(url)
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        /* The pane moved mid-read: not this pane's scrollback. */
        if (seq !== screenBacklogSeq || effectivePaneForReads() !== paneId) return;
        screenBacklogState = { paneId: paneId, text: (data && data.screen) || null, failed: false };
        paintScreenBacklog();
      })
      .catch(function () {
        /* A failed read keeps what is on screen; the button retries. */
        if (seq !== screenBacklogSeq || effectivePaneForReads() !== paneId) return;
        if (!screenBacklogState || screenBacklogState.paneId !== paneId) {
          screenBacklogState = { paneId: paneId, text: null, failed: true };
        } else {
          screenBacklogState.failed = true;
        }
        paintScreenBacklog();
      })
      .then(function () {
        if (termScrollbackBtn) termScrollbackBtn.disabled = false;
      });
  }
  if (termScrollbackBtn) {
    termScrollbackBtn.addEventListener("click", loadScreenBacklog);
  }

  function applyTerminalWrap(nowrap) {
    termNowrap = !!nowrap;
    if (mirrorScreen) mirrorScreen.classList.toggle("nowrap", termNowrap);
    if (termWrapToggle) {
      termWrapToggle.textContent = termNowrap ? "⇄ nowrap" : "↩ wrap";
      termWrapToggle.classList.toggle("active", termNowrap);
    }
    localStorage.setItem("herdr-brain-terminal-nowrap", termNowrap ? "true" : "false");
  }

  if (termWrapToggle) {
    termWrapToggle.addEventListener("click", function () {
      applyTerminalWrap(!termNowrap);
    });
  }
  if (termScrollBottom) {
    termScrollBottom.addEventListener("click", function () {
      if (mirrorScreen) {
        mirrorScreen.scrollTo({ top: mirrorScreen.scrollHeight, behavior: "smooth" });
      }
    });
  }
  applyTerminalWrap(termNowrap);

  /* A reload that lands on a reading tab starts its read immediately —
   * the same first page / first mirror the tap would have asked for. */
  window.openHistoryTab = openHistoryTab;
  if (currentAgentTabId === "terminal") refreshMirror();


  /* ---------------- glance turn list (from /conversation) ---------------- */

  var glanceNeedsWipe = true;

  function buildGlanceTurn(role, text) {
    var el = document.createElement("div");
    el.className = "gturn " + role;
    el.setAttribute("data-role", role);
    var roleEl = document.createElement("span");
    roleEl.className = "gt-role";
    roleEl.textContent = role === "user" ? t("reader.you") : t("reader.agent");
    var textEl = document.createElement("span");
    textEl.className = "gt-text";
    textEl.textContent = text;
    /* Full-width <button aria-expanded> row — never an inline span. */
    var moreBtn = document.createElement("button");
    moreBtn.type = "button";
    moreBtn.className = "ver-mas";
    moreBtn.setAttribute("aria-expanded", "false");
    moreBtn.textContent = "ver más";
    moreBtn.addEventListener("click", function (event) {
      event.stopPropagation();
      var expanded = el.classList.toggle("expanded");
      moreBtn.setAttribute("aria-expanded", expanded ? "true" : "false");
      moreBtn.textContent = expanded ? "ver menos" : "ver más";
      /* Truncation-only control (reader-always-formatted): the rendered
       * fetch runs on surface load and on every refresh; this gesture
       * neither triggers nor suppresses it. */
    });
    el.appendChild(roleEl);
    el.appendChild(textEl);
    el.appendChild(moreBtn);
    return el;
  }

  function measureVerMas(el, text) {
    if (el.classList.contains("expanded")) {
      el.classList.add("has-more");  // it was expandable before: keep it
      return;
    }
    var textEl = el.querySelector(".gt-text");
    var overflow = textEl.scrollHeight > textEl.clientHeight + 2 ||
      text.length > 260 || text.split("\n").length >= 5;
    el.classList.toggle("has-more", overflow);
  }

  function renderGlanceLabel() {
    var paneId = lastEffectivePane || selectedPane;
    var name = "";
    var model = "";
    var ctx = "";
    for (var i = 0; i < lastHerd.length; i++) {
      if (herdRowMatches(lastHerd[i], paneId)) {
        name = agentDisplayName(lastHerd[i]);
        model = lastHerd[i].model || "";
        ctx = formatContextWindow(lastHerd[i].context);
        break;
      }
    }
    if (!model && lastView && lastView.status && lastView.status.model) {
      model = lastView.status.model;
    }
    var label = t("glance.label") + (name ? " · " + name : "");
    if (glanceLabel.textContent !== label) glanceLabel.textContent = label;
    if (tabModelTag) {
      var tagText = [model, ctx].filter(Boolean).join(" · ");
      if (tabModelTag.textContent !== tagText) tabModelTag.textContent = tagText;
      if (tagText) tabModelTag.title = tagText;
      tabModelTag.classList.toggle("hidden", !tagText);
    }
  }

  /* Keyed in-place turn list (FR10/AC7/AC8): turns are reused by content
   * key, expansion state and scroll survive the 5s poll, and elements are
   * deleted only when their content really disappeared. */
  function renderGlance(data) {
    var turns = (data && data.turns) || [];
    var scroll = glanceTurns;
    var beforeTop = scroll.scrollTop;
    var beforeHeight = scroll.scrollHeight;
    var atBottom = beforeTop + scroll.clientHeight >= beforeHeight - 4;

    var existing = [];
    var i, el;
    for (i = 0; i < scroll.children.length; i++) {
      el = scroll.children[i];
      if (el.classList.contains("gturn")) existing.push(el);
    }
    if (glanceNeedsWipe) {
      for (i = 0; i < existing.length; i++) existing[i].remove();
      existing = [];
      glanceNeedsWipe = false;
    }

    var free = {};
    for (i = 0; i < existing.length; i++) {
      var k = existing[i].getAttribute("data-key");
      (free[k] || (free[k] = [])).push(existing[i]);
    }
    var wanted = [];
    /* `turn`, not `t`: the i18n helper t() must stay reachable here. */
    for (i = 0; i < turns.length; i++) {
      var turn = turns[i];
      var key = turn.role + "\u0000" + turn.text;
      var pool = free[key];
      if (pool && pool.length) {
        el = pool.shift();
      } else {
        el = buildGlanceTurn(turn.role, turn.text);
        /* Expansion carry-over (AC7): if the turn that used to sit at
         * this position was expanded, the rebuilt one stays expanded. */
        var oldHere = existing[i];
        if (oldHere && oldHere.classList.contains("expanded") &&
            oldHere.getAttribute("data-role") === turn.role) {
          el.classList.add("expanded");
          var btn = el.querySelector(".ver-mas");
          btn.setAttribute("aria-expanded", "true");
          btn.textContent = "ver menos";
        }
      }
      if (el.getAttribute("data-key") !== key) el.setAttribute("data-key", key);
      wanted.push(el);
    }
    for (i = 0; i < existing.length; i++) {
      if (wanted.indexOf(existing[i]) === -1) existing[i].remove();
    }
    var sameOrder = wanted.length === scroll.children.length;
    for (i = 0; sameOrder && i < wanted.length; i++) {
      if (scroll.children[i] !== wanted[i]) sameOrder = false;
    }
    if (!sameOrder) {
      for (i = 0; i < wanted.length; i++) scroll.appendChild(wanted[i]);
    }

    /* Measure clamping AFTER the nodes are in the document: a detached
     * element has no layout (scrollHeight === 0), so measuring at build
     * time silently disabled the overflow check and clamped turns showed
     * the line-clamp "…" without a "ver más" button. Re-measuring every
     * render also heals stale flags after rotation/resize. */
    for (i = 0; i < wanted.length; i++) {
      measureVerMas(wanted[i], turns[i].text);
    }

    /* Replay on EVERY agent turn: each glance turn already carries the
     * full /conversation text, so no fetch is needed. Pooled nodes are
     * only reused under the same role+text key, so a button never lands
     * on a user turn, and reused nodes re-resolve the text at tap. */
    for (i = 0; i < wanted.length; i++) {
      var gnode = wanted[i];
      if (gnode.getAttribute("data-role") === "user") continue;
      if (!gnode.querySelector(".replay-btn")) {
        attachReplay(gnode, (function (node) {
          return function () { return node.querySelector(".gt-text").textContent; };
        })(gnode), t("reader.agent"));
      }
    }

    /* Reader mounts: re-apply held formatted HTML (if any) by the same
     * content key; the rendered fetch itself runs per refresh (see
     * requestReaderSnapshot). No html yet means the plain .gt-text
     * surface stays until the formatted payload arrives. */
    for (i = 0; i < wanted.length; i++) {
      mountReader(wanted[i], turns[i]);
    }

    /* Terminal text lives in a separate tab and cannot fill an empty reader. */
    if (!turns.length) {
      glanceEmpty.textContent = data && data.agent && !data.session_id
        ? t("glance.empty_no_identified")
        : t("glance.empty_no_session");
      glanceEmpty.classList.remove("hidden");
    } else glanceEmpty.classList.add("hidden");
    agentView.classList.remove("hidden");

    /* Scroll preservation (AC7): pinned-at-bottom stays pinned; content
     * removed above the viewport shifts scrollTop by the height delta. */
    var afterHeight = scroll.scrollHeight;
    if (atBottom) scroll.scrollTop = scroll.scrollHeight;
    else if (afterHeight !== beforeHeight) {
      scroll.scrollTop = Math.max(0, beforeTop + (afterHeight - beforeHeight));
    }
  }

  /* ---------------- status / view polling ---------------- */

  function renderView(view) {
    if (!view) return;
    safeRender("status", renderStatus, view.status);
    lastView = view;
    renderGlanceLabel();
    safeRender("pending", renderPending, view);
    safeRender("screen", renderScreen, view);
    markPollOk();
  }

  function refreshView() {
    var qs = selectedPane ? "?pane_id=" + encodeURIComponent(selectedPane) : "";
    readFetch("/view" + qs)
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(renderView)
      .catch(function (err) {
        markPollError("view", err);
      });
  }

  function refreshConversation() {
    var qs = selectedPane ? "?pane_id=" + encodeURIComponent(selectedPane) : "";
    readFetch("/conversation" + qs)
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        readerPane = (data && data.pane_id) || null;
        readerSession = (data && data.session_id) || null;
        lastConversationData = data;
        readerSync(readerPane, readerSession);  // session change discards stale reader state
        renderGlanceLabel();
        safeRender("glance", renderGlance, data);
        requestReaderSnapshot();  // always-formatted: rendered fetch on load AND every refresh
        scheduleCallReaderSnapshot();  // the call drawer's own snapshot poll
        markPollOk();
      })
      .catch(function (err) {
        markPollError("conversación", err);
      });
  }

  function refreshHerd() {
    readFetch("/herd")
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(function (herd) {
        /* Crew contract (T1/S1): a crewed lead answers {panes, peers};
         * solo answers the plain list. Unwrap the object so the renderer
         * keeps its array contract — remote panes and unreachable peers
         * must be visible, never swallowed as "not an array". */
        herdKnown = true;  // PN-01 D1: a real /herd answer, even an empty one
        if (herd && !Array.isArray(herd) && Array.isArray(herd.panes)) {
          safeRender("herd", renderHerd, herd.panes, herd.peers || []);
          return;
        }
        safeRender("herd", renderHerd, herd);
      })
      .catch(function (err) {
        markPollError("herd", err);
      });
  }

  function refreshState() {
    /* PN-01 S2: while locked, refused beats back off; a skipped beat
     * costs no fetch at all. The poller keeps its normal arm — only the
     * fetches pause — so pairing (ok() from markPollOk / onPaired)
     * restores the full cadence on the very next tick. */
    if (lockBackoff.skipBeat()) return;
    beatRefused = false;
    refreshHerd();
    refreshView();
    refreshConversation();
    /* Held hook permissions (f7e S3): global card, same beat. */
    refreshHolds();
    /* The live mirror rides the same beat — gated by its own tab
     * visibility inside refreshMirror, so a hidden terminal costs no
     * fetch at all. */
    refreshMirror();
  }

  var statePoller = HistoryView.createStatePoller({
    now: function () { return performance.now(); },
    setIntervalFn: function (fn, ms) { return setInterval(fn, ms); },
    clearIntervalFn: function (handle) { clearInterval(handle); },
    refresh: refreshState,
  });

  function noteAgentAttention() {
    if (!document.hidden && !agentView.classList.contains("hidden")) statePoller.noteAttention();
  }

  function startStatePolling() {
    ["pointerdown", "keydown", "wheel"].forEach(function (type) {
      document.addEventListener(type, noteAgentAttention, { capture: true, passive: true });
    });
    document.addEventListener("visibilitychange", function () {
      noteAgentAttention();
      statePoller.setHidden(document.hidden);
    });
    statePoller.setHidden(document.hidden);
    statePoller.start();
  }

  /* ---------------- audio playback (single queue) ---------------- */

  var audioQueue = [];
  var audioBusy = false;
  var audioFinished = null;
  var karaokeOwnerEl = null;
  var karaokeActiveEl = null;
  var karaokePopup = null;
  var karaokeMedia = null;
  var karaokeFailureNotice = null;
  var audioSourceSequence = 0;

  /* Speech request identity + server-side cancel (speech.js). stopAudio and
   * hang-up share ONE cancel path; the UI only hears about it when the
   * server could not confirm (local audio has already stopped by then). */
  var speechCtl = Speech.createSpeechController({
    fetch: function (url, options) { return fetchWithTimeout(url, options, 8000); },
    setTimeout: function (cb, ms) { return setTimeout(cb, ms); },
    crypto: window.crypto,
    onStatus: function (status) {
      if (status.state === "cancel-unconfirmed") {
        showBanner(t("tts.cancel_unconfirmed"));
      } else if (status.state === "cancel-forbidden" || status.state === "cancel-rejected") {
        showBanner(t("tts.cancel_rejected", { state: status.state }));
      }
    }
  });

  /* Segmented delivery client (speech.js, VS2.6/T6): long-polls
   * /speech/{id}/next and feeds the SAME sequential audio queue as
   * full-file turns — a segment is just a queue item carrying seq.
   * onAudioEnded advances the ack watermark; the final ack is the
   * playback evidence that completes the job server-side (T5). */
  var segmentPlayer = Speech.createSegmentPlayer({
    fetch: function (url, options) { return fetch(url, options); },
    setTimeout: function (cb, ms) { return setTimeout(cb, ms); },
    crypto: window.crypto,
    enqueue: function (item) { enqueueAudio(item.url, null, item.speechRequestId, item.seq); },
    onStatus: function (status) {
      /* Terminal player statuses release the controller identity (VS2
       * remediation, T2/T6): complete / server-cancelled / server-degraded
       * / server-failed / server-expired-unconsumed / local degraded. The
       * job is over — there is nothing left to cancel, and the identity
       * holder must not outlive it. Segment items never release on their
       * own 'ended' (see onAudioEnded): THIS is the segment path's only
       * release. */
      if (status.state === "complete" || status.state === "degraded" ||
          (status.state && status.state.indexOf("server-") === 0)) {
        speechCtl.release(status.id);
        Promise.resolve().then(pumpAudio);
      }
      /* S14 (B7): "complete" means the FINAL segment was consumed and
       * its ack delivered — the only moment a segmented explanation has
       * really been heard in full. A held or interrupted remainder never
       * reaches this, so it never promotes spoken authority. */
      if (status.state === "complete") {
        approvalFlow.noteSegmentJobComplete(status.id);
      }
      if (status.state === "degraded") {
        showBanner(t("tts.segments_degraded"));
      } else if (status.state && status.state.indexOf("server-") === 0) {
        showBanner(t("tts.server_ended", { state: status.state.slice(7) }));
      }
    }
  });

  function mainKaraokeTurn(plan) {
    var turn = plan && conv.querySelector('[data-karaoke-turn="' + plan.turnId + '"]');
    return turn && turn.karaokePlan === plan ? turn : null;
  }

  function ownedReplayTurn(plan) {
    return mainKaraokeTurn(plan) || glanceReplayTurn(plan);
  }

  function matchesAudioSource(item) {
    return !!item && (player.currentSrc || player.src) === item.source;
  }

  function replaceAudioSource(item) {
    var source = new URL(mediaSourceUrl(item.url), document.baseURI);
    if (!item.karaoke) player.muted = false;
    // The first source already has no predecessor. Stamp every replacement
    // with a browser-only fragment, never sent to the audio endpoint. Even
    // identical URLs then have distinct native-event identities. This is not
    // an alignment offset; ownership/indexes still come solely from the plan.
    if (++audioSourceSequence > 1) source.hash = "brain-audio-" + audioSourceSequence;
    item.source = source.href;
    player.src = item.source;
  }

  function currentKaraokeItem(item, allowAssignedSource) {
    var state = karaokeCtl.state();
    // Native currentSrc may still describe the predecessor immediately after
    // assigning src. Only the explicit zero-start command may use assigned src;
    // event callbacks must still prove the fully selected native source.
    return !item.disposed && audioFinished === item &&
      (matchesAudioSource(item) || (allowAssignedSource && player.src === item.source)) &&
      state.ownerTurnId === item.karaoke.ownerTurnId && state.generation === item.karaoke.generation &&
      state.plan === item.karaoke.plan && !!ownedReplayTurn(state.plan);
  }

  function restoreMainReplay(turn) {
    if (!turn) return;
    turn.removeAttribute("aria-busy");
    var button = turn.querySelector(".replay-btn");
    if (button) {
      button.disabled = false;
      button.removeAttribute("aria-busy");
      button.textContent = t("glance.replay");
    }
  }

  function finishKaraokeIdle(generation) {
    var state = karaokeCtl.state();
    if (state.phase !== "idle" || state.generation !== generation) return;
    if (!audioFinished && karaokeMedia) {
      player.removeAttribute("src");
      player.load();
      player.muted = false;
      karaokeMedia = null;
    }
    pumpAudio();
    if (!audioBusy) {
      stopBtn.classList.add("hidden");
      if (inCall && !speechCtl.activeId() && (callState === "speaking" || callState === "thinking" || callState === "paused")) {
        setCallState(micBaseState());
        startListening();
        if (karaokeFailureNotice) showBanner(karaokeFailureNotice);
      }
    }
  }

  var karaokeCtl = Karaoke.createController({
    fetch: function (url, options) { return fetch(url, withDeviceAuth(options)); },
    createAbortController: function () { return new AbortController(); },
    player: { load: function (owned, events) {
      var startAtZero = !!glanceReplay && glanceReplay.plan === owned.plan &&
        glanceReplay.sentIdx === null && glanceReplay.readerText === null;
      /* The item keeps the BARE url (reuse comparisons stay stable);
       * the credential is applied when the source is assigned to the
       * player — same /audio query-token rule as enqueueAudio (S11.2):
       * the karaoke transport is an <audio src> too. */
      var item = { url: owned.url, karaoke: owned, events: events, announcement: null,
        speechRequestId: null, seq: null, disposed: false, metadataReady: false,
        startAtZero: startAtZero, source: new URL(mediaSourceUrl(owned.url), document.baseURI).href, listeners: [] };
      audioQueue.unshift(item);
      pumpAudio();
      return {
        startAtZero: startAtZero, // Unrendered Escuchar retains its immediate zero-start fallback.
        get duration() { return currentKaraokeItem(item) && item.metadataReady ? player.duration : NaN; },
        get currentTime() { return currentKaraokeItem(item) ? player.currentTime : NaN; },
        get paused() { return !currentKaraokeItem(item) || player.paused; },
        set currentTime(value) { if (currentKaraokeItem(item, startAtZero)) player.currentTime = value; },
        play: function () {
          if (!currentKaraokeItem(item, startAtZero)) throw new Error("Retired replay source");
          player.muted = false; // controller has already sought with valid duration.
          return player.play();
        },
        pause: function () { if (currentKaraokeItem(item)) player.pause(); },
        dispose: function () {
          item.disposed = true;
          item.listeners.forEach(function (listener) { player.removeEventListener(listener.name, listener.callback); });
          var index = audioQueue.indexOf(item);
          if (index !== -1) audioQueue.splice(index, 1);
          if (audioFinished === item) {
            audioFinished = null;
            audioBusy = false;
            player.pause();
            player.muted = false;
          }
        }
      };
    } },
    onState: function (state) {
      restoreMainReplay(karaokeOwnerEl);
      syncGlanceReplay();
      if (state.generation !== karaokeCtl.state().generation) return;
      karaokeOwnerEl = ownedReplayTurn(state.plan);
      if (state.phase === "idle") {
        // Controller clears progress after state. Pump only after both surfaces
        // retire; a new selection invalidates this generation-bound microtask.
        Promise.resolve().then(function () { finishKaraokeIdle(state.generation); });
        return;
      }
      stopBtn.classList.remove("hidden");
      if (karaokeOwnerEl && (state.phase === "preparing" || state.phase === "awaiting_metadata")) {
        karaokeOwnerEl.setAttribute("aria-busy", "true");
        var button = karaokeOwnerEl.querySelector(".replay-btn");
        if (state.phase === "preparing" && button) {
          button.disabled = true;
          button.setAttribute("aria-busy", "true");
          button.textContent = t("strip.synthesizing");
        }
      }
      if (inCall && state.phase !== "paused") {
        if (callState === "listening" || callState === "confirming") stopListening();
        setCallState(state.phase === "playing" ? "speaking" : "thinking");
      }
    },
    onProgress: function (snapshot) {
      if (karaokeActiveEl) {
        karaokeActiveEl.classList.remove("karaoke-active");
        karaokeActiveEl.setAttribute("aria-pressed", "false");
        karaokeActiveEl = null;
      }
      if (!snapshot.chunk) {
        if (glanceReplay && glanceReplay.plan === snapshot.plan) {
          glanceReplay.activeSentIdx = null;
          glanceReplay.activeRaw = null;
          syncGlanceReplay();
        }
        if (karaokePopup) hideToast();
        karaokePopup = null;
        return;
      }
      var turn = ownedReplayTurn(snapshot.plan);
      if (!turn) { karaokeCtl.detach(snapshot.ownerTurnId); return; }
      var external = glanceReplay && glanceReplay.plan === snapshot.plan;
      if (external) {
        // Bookkeeping only: the owning sentence index still drives the
        // button affordance. The green itself paints the chunk's raw range.
        glanceReplay.activeSentIdx = reader.sentenceForChunk(glanceReplay.reading, snapshot.chunk);
        glanceReplay.activeRaw = [snapshot.chunk.raw[0], snapshot.chunk.raw[1]];
        syncGlanceReplay(); // Runs before popup visibility handling; remounts reuse this range.
      } else {
        karaokeActiveEl = turn.querySelectorAll(".karaoke-chunk")[snapshot.activeGlobalIndex];
        karaokeActiveEl.classList.add("karaoke-active");
        karaokeActiveEl.setAttribute("aria-pressed", "true");
      }
      if (!karaokePopup || karaokePopup.generation !== snapshot.generation || karaokePopup.index !== snapshot.activeGlobalIndex) {
        var keepHidden = karaokePopup && karaokePopup.generation === snapshot.generation && toastEl.classList.contains("hidden");
        showToast(t("announce.toast", { label: external ? t("announce.agent") : t("reader.brain"), text: snapshot.chunk.popupText }));
        if (keepHidden) toastEl.classList.add("hidden");
        karaokePopup = { generation: snapshot.generation, index: snapshot.activeGlobalIndex };
      }
    },
    onFailure: function (failure) {
      cancelGlanceTap();
      karaokeFailureNotice = t("tts.piece_failed", { n: failure.pieceIndex + 1 });
      showBanner(karaokeFailureNotice);
      if (glanceReplay && glanceReplay.plan === failure.plan) karaokeCtl.stop();
    }
  });

  new MutationObserver(function () {
    var state = karaokeCtl.state();
    if (!state.plan || (glanceReplay && glanceReplay.plan === state.plan)) return;
    var turn = mainKaraokeTurn(state.plan);
    var body = turn && turn.querySelector("span:not(.who)");
    if (!body || body.textContent !== state.plan.rawText) karaokeCtl.detach(state.ownerTurnId);
  }).observe(conv, { childList: true, subtree: true, characterData: true });

  new MutationObserver(function () {
    glanceTurns.querySelectorAll(".gturn.assistant .reader-content").forEach(prepareReaderControls);
    syncGlanceReplay();
  }).observe(glanceTurns, { childList: true, subtree: true, characterData: true,
    attributes: true, attributeFilter: ["data-sent-idx", "hidden", "aria-hidden"] });

  /* <audio src> cannot send headers: the /audio transport carries the
   * device credential as a query parameter (S11.2; the server confines
   * the parameter to /events and /audio). Other URLs pass through
   * untouched. Applied at SOURCE-ASSIGNMENT time, not enqueue time
   * (B1): audio queued before a pairing/revoke/expiry transition plays
   * with the credential that exists when it actually loads — never the
   * bare/old URL frozen into the queue. */
  function mediaSourceUrl(url) {
    return pairingUI ? pairingUI.withQueryToken(url) : url;
  }

  function enqueueAudio(url, announcement, speechRequestId, seq) {
    audioQueue.push({
      url: url,
      announcement: announcement || null,
      chunkOffset: announcement && announcement.chunkOffset || 0,
      speechRequestId: speechRequestId || null,
      seq: typeof seq === "number" ? seq : null
    });
    pumpAudio();
  }

  function selectMainKaraoke(plan, index) {
    if (!mainKaraokeTurn(plan)) return;
    cancelGlanceTap();
    selectOwnedKaraoke(plan, index);
  }

  function selectOwnedKaraoke(plan, index) {
    karaokeFailureNotice = null;
    // Automatic speech is deliberately unaligned. Retire its existing job,
    // not the whole queue; unrelated announcements retain their identities.
    var jobId = speechCtl.activeId();
    if (jobId) {
      segmentPlayer.stop();
      speechCtl.cancel();
      Speech.purgeQueueById(audioQueue, jobId);
    }
    var item = audioFinished;
    if (item && !item.karaoke) {
      audioFinished = null;
      audioBusy = false;
      player.pause();
      if (item.announcement || (item.speechRequestId && item.speechRequestId !== jobId)) audioQueue.unshift(item);
      else speechCtl.release(item.speechRequestId);
      hideToast();
    }
    karaokeCtl.select(plan, index);
  }

  function pumpAudio() {
    if (audioBusy || !audioQueue.length) return;
    var state = karaokeCtl.state();
    var index = 0;
    if (state.plan) {
      index = audioQueue.findIndex(function (queued) {
        return queued.karaoke && queued.karaoke.plan === state.plan && queued.karaoke.generation === state.generation;
      });
      if (index === -1) return; // reserve the player while owned synthesis waits.
    }
    var userBusy = dispatching || speechCtl.activeId() ||
      (endpointer && endpointer.hasSpeech()) || (vad && vad.hasSpeech()) ||
      (approvalFlow && approvalFlow.active());
    if (audioQueue[index].announcement && !Announce.canPlayAnnouncement(inCall, callState, userBusy)) {
      index = audioQueue.findIndex(function (queued) { return !queued.announcement; });
      if (index === -1) return; // same queue, visual ledger retained; do not steal the turn.
    }
    var item = audioQueue.splice(index, 1)[0];    audioBusy = true;
    audioFinished = item;
    item.source = new URL(mediaSourceUrl(item.url), document.baseURI).href;
    if (item.karaoke) {
      var reusable = karaokeMedia && karaokeMedia.plan === item.karaoke.plan &&
        karaokeMedia.pieceIndex === item.karaoke.pieceIndex && karaokeMedia.url === item.url &&
        (player.currentSrc || player.src) === karaokeMedia.source && karaokeMedia.metadataReady;
      if (!reusable) {
        player.muted = !item.startAtZero;
        replaceAudioSource(item);
        karaokeMedia = { plan: item.karaoke.plan, pieceIndex: item.karaoke.pieceIndex,
          url: item.url, source: item.source, metadataReady: false };
      } else {
        item.source = karaokeMedia.source;
        item.metadataReady = true;
        player.muted = false;
      }
      Object.keys(item.events).forEach(function (name) {
        var callback = function (event) {
          if (!currentKaraokeItem(item)) return;
          if (name === "loadedmetadata" || name === "durationchange") {
            item.metadataReady = true;
            karaokeMedia.metadataReady = Number.isFinite(player.duration) && player.duration > 0;
          } else if (name === "error") karaokeMedia.metadataReady = false;
          item.events[name](event);
        };
        item.listeners.push({ name: name, callback: callback });
        player.addEventListener(name, callback);
      });
      if (!reusable && !item.startAtZero) {
        // Source assignment queues native loadstart even with preload="none".
        // Prime there so the adapter is installed before callbacks can fail it.
        // Playback stays silent until the controller's valid-duration seek.
        var loadingFailed = function (error) {
          if (currentKaraokeItem(item)) item.events.error(error);
        };
        var prime = function () {
          if (!currentKaraokeItem(item) || item.metadataReady) return;
          try { Promise.resolve(player.play()).catch(loadingFailed); }
          catch (error) { loadingFailed(error); }
        };
        item.listeners.push({ name: "loadstart", callback: prime });
        player.addEventListener("loadstart", prime, { once: true });
      }
      stopBtn.classList.remove("hidden");
      return; // controller alone seeks and requests audible play.
    }
    karaokeMedia = null;
    if (item.announcement) {
      if (item.announcement.chunks && item.announcement.chunks.length > 1) {
        /* Teleprompter replay: paint the FIRST ~2-line window; the
         * timeupdate listener advances it. State rides the queue item
         * (audioFinished === item while playing), so it dies with the
         * toast, the queue advance, or any stop. Multi-piece turns
         * (speakText) number windows GLOBALLY: the index starts at the
         * piece's chunkOffset so the advance never repaints backwards. */
        item.teleprompter = item.announcement.chunks;
        item.teleprompterIdx = item.announcement.chunkOffset || 0;
        showToast(t("announce.toast", { label: item.announcement.label, text: item.teleprompter[0] }));
      } else {
        showToast(t("announce.toast", { label: item.announcement.label, text: item.announcement.text }),
          undefined, null, item.announcement.html);
      }
      /* FR13: distinct anuncio bubble in the call + toast above drawer. */
      if (inCall && !item.announcementShown) addAnnouncementTurn(item.announcement.label, item.announcement.text);
      item.announcementShown = true;
    }
    if (inCall) {
      // The confirming mic is live too: never hear our own audio.
      if (callState === "listening" || callState === "confirming") stopListening();
      setCallState("speaking");
      // FR-04: echo-safe barge-in listening during playback (no-op
      // without a real AEC report — the call stays half-duplex).
      startBargeInMonitor();
    }
    replaceAudioSource(item);
    stopBtn.classList.remove("hidden");
    var source = item.source;
    var pending = player.play();
    if (pending && pending.catch) {
      pending.catch(function () {
        if (item.source === source) handlePlayFailure(item);
      });
    }
  }

  /* Shared play-failure handler (FR-04/AC3 + FR-05): serves BOTH the
   * play() promise rejection AND the media 'error' event — on a media
   * error the event fires FIRST and used to run onAudioEnded, which hid
   * the announcement text before the rejection's stale guard could
   * preserve it. Whichever arrival comes first CLAIMS the failure
   * (audioFinished = null after the guard) and the late twin no-ops. */
  function handlePlayFailure(item) {
    /* Stale guard: superseded items (stop button, a newer queue item)
     * and already-handled failures (error event then rejection) must
     * touch NOTHING — not the newer toast, not audioBusy, not the
     * announcer state. */
    if (audioFinished !== item) return;
    if (!matchesAudioSource(item)) return;
    audioFinished = null;   // claim: the late twin becomes stale
    /* Same identity split as onAudioEnded: a legacy (no-seq) item
     * releases here; a segment item keeps the identity so a later stop
     * can still cancel the live server job — the player's terminal
     * statuses own that release. */
    if (item.seq === null) {
      speechCtl.release(item.speechRequestId);
    }
    audioBusy = false;
    if (item.announcement && !inCall) {
      /* FR-04/AC3: out of call the announcement text must survive a
       * play() failure — the announcer enters blocked and re-shows
       * it as a persistent toast. */
      announcer.onPlayRejected(item.announcement);
      /* The queue may still hold announcements enqueued BEFORE the
       * failure — pumpAudio must not blindly attempt them under the
       * now-blocked autoplay policy. Drop each one here with its text
       * shown in arrival order (the newest ends up as the visible
       * persistent toast); nothing is ever attempted later — only a
       * NEW SSE arrival after a successful gesture can play again.
       * Non-announcement items keep today's path. */
      var dropped = [];
      var kept = [];
      while (audioQueue.length) {
        var queued = audioQueue.shift();
        if (queued.announcement) dropped.push(queued.announcement);
        else kept.push(queued);
      }
      for (var kj = 0; kj < kept.length; kj++) audioQueue.push(kept[kj]);
      for (var dj = 0; dj < dropped.length; dj++) {
        announcer.onPlayRejected(dropped[dj]);
      }
    } else if (item.announcement) {
      hideToast();  // in-call: pre-existing behavior (FR-08)
    }
    pumpAudio();
    // Nothing left to stop out of call: don't leave "Parar audio"
    // floating over the persistent toast (a tap would stopAudio()
    // and hide the text we just saved).
    if (!audioBusy && !audioQueue.length && !inCall) {
      stopBtn.classList.add("hidden");
    }
    // Play() failure (autoplay policy, media error): without this
    // the queue leaves the call stuck in "speaking" with a dead mic.
    // audioBusy guard: pumpAudio() above may have started the NEXT
    // item — only resume when nothing else owns the audio.
    if (!audioBusy && inCall && callState === "speaking") {
      stopBargeInMonitor();  // playback is over: the mic recovery owns detection
      // No noteItemPlayed here (unlike onAudioEnded): audio that never
      // played never explains a gate — a confirm word after a playback
      // failure carries no receipt and the server clarifies.
      setCallState(micBaseState());
      startListening();
    }
  }

  function onAudioEnded() {
    if (!audioFinished || audioFinished.karaoke || !matchesAudioSource(audioFinished)) return;
    audioBusy = false;
    var finished = audioFinished;
    audioFinished = null;
    /* Identity lifetime (VS2 remediation, PRD01 FR-02/T2/T6): only a
     * LEGACY full-file item (no seq) releases the controller identity
     * here — M1 behavior byte-identical. A segment item does NOT: while
     * the job is ACTIVE the stop button must still POST the cancel, so
     * the identity lives until the SEGMENT PLAYER reaches a terminal
     * status (complete / server-* / local degraded), released in its
     * onStatus wiring below. Releasing here after segment 0's ended is
     * the old defect: stop then fell into the legacy clear-all, wiping
     * foreign announcements and never cancelling server-side. */
    if (finished && finished.seq === null) {
      speechCtl.release(finished.speechRequestId);
    }
    /* A segment item reports consumption: the ack watermark advances and,
     * on the final segment, the player delivers the last ack (T5). */
    if (finished && typeof finished.seq === "number") segmentPlayer.onEnded(finished.seq);
    if (finished && finished.announcement) hideToast();
    if (!audioQueue.length) stopBtn.classList.add("hidden");
    // S14 (B7): a FULL-FILE item that genuinely reached 'ended' is the
    // only full-file explanation/clarify proof. Segment items never mark
    // here — a momentarily empty queue is not final playback; the
    // segment job's completion status owns that seam below.
    approvalFlow.noteItemPlayed(finished);
    if (earlyAskStillGenerating()) {
      // W3-P1: the answer's early audio paused or drained while its ask
      // is still generating — never re-arm the mic over an in-flight
      // ask. With nothing ready the call shows thinking again; the
      // ask's finalizer re-arms once the answer exists.
      stopBargeInMonitor();
      if (!audioQueue.some(function (queued) { return !queued.announcement; })) {
        handBackToThinking();
      }
      pumpAudio();  // a segment already staged (or an announcement) still flows
    } else if (!audioQueue.some(function (queued) { return !queued.announcement; }) && inCall && callState === "speaking") {
      // The turn's audio is fully drained: the monitor's job is over,
      // and it must die BEFORE the mic re-arms (a live monitor hearing
      // the user's next words would cancel the NEXT turn's job).
      stopBargeInMonitor();
      setCallState(micBaseState());
      startListening();
    } else {
      pumpAudio();
    }
  }

  function stopAudio() {
    cancelGlanceTap();
    stopBargeInMonitor();  // a manual stop ends barge-in listening too
    if (karaokeCtl.state().plan) {
      karaokeCtl.stop(); // adapter disposes ONLY its item; foreign queue survives.
      return;
    }
    /* A streamed job stops polling too; the purge below owns the queue. */
    segmentPlayer.stop();    var jobId = speechCtl.activeId();
    if (jobId) {
      /* Identified request: cancel ITS voice on the server and drop only
       * ITS queued audio — other requests and ambient announcements keep
       * their turn. */
      speechCtl.cancel();
      Speech.purgeQueueById(audioQueue, jobId);
    } else {
      audioQueue.length = 0;  // nothing identifiable: the legacy clear-all
    }
    audioBusy = false;
    audioFinished = null;
    player.pause();  // local audio stops immediately, always
    player.muted = false;
    player.removeAttribute("src");
    player.load();
    hideToast();
    if (audioQueue.length) {
      pumpAudio();
      if (audioBusy) return; // deferred announcements do not own the call state.
    }
    stopBtn.classList.add("hidden");
    if (inCall && callState === "speaking") {
      if (earlyAskStillGenerating()) {
        // W3-P1: a manual stop of audio whose ask is still generating
        // cancels the SPEECH only — the turn's text still lands — and
        // keeps the mic off: the call shows thinking until the response,
        // and the ask's finalizer re-arms it.
        handBackToThinking();
      } else {
        setCallState(micBaseState());
        startListening();
      }
    }
  }

  /* Media 'error' event routing (T4/T3 correction): for an out-of-call
   * ANNOUNCEMENT the error used to run onAudioEnded first — hiding the
   * text and clearing audioFinished so the play() rejection's stale
   * guard swallowed it (FR-04/AC3 lost on media errors). Those items
   * now take the shared failure handler: text preserved, blocked
   * entered, queued announcements dropped with text, stop button
   * hidden. Everything else (in-call, non-announcement, spurious
   * errors with no current item) keeps today's onAudioEnded path. */
  function onAudioError() {
    var item = audioFinished;
    if (!item || item.karaoke || !matchesAudioSource(item)) return;
    if (item && item.announcement && !inCall) {
      handlePlayFailure(item);
      return;
    }
    onAudioEnded();
  }

  player.addEventListener("ended", onAudioEnded);
  player.addEventListener("error", onAudioError);  // stalled/errored media: routed failure path
  /* Playback sync (2026-09-25 decision): while the toast of the item the
   * player is reading stays visible, the ~2-line teleprompter window
   * ADVANCES with the audio — floor(progress * chunks.length), clamped
   * to the last window; a repaint happens ONLY when the index changes
   * (no per-tick churn). The tracked index is GLOBAL (item.chunkOffset +
   * local window) so consecutive pieces of one long turn keep counting
   * monotonically across piece boundaries. audioFinished IS the item
   * being played (pumpAudio sets it; ended/error/stop clear it), so the
   * sync dies with the toast, the queue advance, or any stop.
   * Non-chunked announcements (watcher avisos, single-window texts)
   * never match. Fully guarded and try/catch-silent: a sync hiccup must
   * never break playback. */
  player.addEventListener("timeupdate", function () {
    try {
       if (!audioFinished || !audioFinished.teleprompter || !matchesAudioSource(audioFinished)) return;
      if (toastEl.classList.contains("hidden")) return;
      var chunks = audioFinished.teleprompter;
      var duration = player.duration;
      if (!isFinite(duration) || duration <= 0) return;
      var progress = player.currentTime / duration;
      if (!(progress >= 0)) return;   // NaN/negative tick: skip silently
      if (progress > 1) progress = 1;
      var localIdx = Math.floor(progress * chunks.length);
      if (localIdx > chunks.length - 1) localIdx = chunks.length - 1;
      if (localIdx < 0) localIdx = 0;
      var idx = (audioFinished.chunkOffset || 0) + localIdx;   // global window number
      if (idx === audioFinished.teleprompterIdx) return;  // same window: keep it
      audioFinished.teleprompterIdx = idx;
      showToast(t("announce.toast", { label: audioFinished.announcement.label, text: chunks[localIdx] }));
    } catch (err) {
      /* cosmetic sync only: swallow, playback is untouchable */
    }
  });
  stopBtn.addEventListener("click", stopAudio);

  /* ---------------- state pill (rows 8–13, 17) ----------------
   * Tap = REOPEN the drawer, always — never state-dependent (FR12).
   * Barge-in stays on the footer ⏹. The old pill long-press/parse is
   * gone: diagnostics moved to an idle-only long-press on 📞. */

  statePill.addEventListener("click", function () {
    if (interruptedFromReload && !inCall) {
      /* Reload boot pill (FR15/AC13): tap = NEW call, never auto-resume. */
      interruptedFromReload = false;
      startCall();
      return;
    }
    if (inCall && !drawerOpen) openDrawer();
  });

  /* ---------------- voice diagnostics overlay ---------------- */

  var diagTimer = null;

  function renderVoiceDiag() {
    var snap = endpointer ? endpointer.snapshot() : null;
    var versionEl = document.getElementById("app-version");
    var lines = [
      "build:            " + (versionEl ? versionEl.textContent : "?"),
      "motor de voz:     " + voiceEngine,
      "callState:        " + callState,
      "inCall:           " + inCall,
      "drawer abierto:   " + drawerOpen,
      "listening:        " + listening,
      "dispatching:      " + dispatching,
      "textMode:         " + textMode,
      "escuchando desde: " + (listeningStartedAt ? new Date(listeningStartedAt).toLocaleTimeString() : "—"),
      "ruido de sala:    " + (vad ? vad.floor().toFixed(4) : "—"),
      "vad framing:      " + liveVadDiagValue(),
      "barge-in:         " + (bargeInTick ? (bargeInVad && bargeInVad.hasSpeech() ? "speech" : "armed") : "off") +
        " (AEC " + (captureAecEnabled() ? "on" : "off") + ")",
      "errores recon.:   " + recFailures + " (último: " + lastRecError + ")",
      "preguntas /ask:   " + askCount,
      "último envío:     " + lastDispatch,
      "committed chars:  " + (snap ? snap.committedChars : 0),
      "interim chars:    " + (snap ? snap.interimChars : 0),
      "último interim:   " + (lastInterimRaw ? '"' + lastInterimRaw.slice(-80) + '"' : "(vacío)")
    ];
    if (snap) {
      lines.push(
        "silencio restante: " + (snap.silenceRemainingMs === null ? "—" : snap.silenceRemainingMs + " ms"),
        "cap restante:      " + (snap.capRemainingMs === null ? "—" : snap.capRemainingMs + " ms"),
        "hasSpeech:         " + snap.hasSpeech
      );
    } else {
      lines.push("endpointer:        (sin sesión activa)");
    }
    /* Browser-dictation timeline tail: each entry with the gap to the
     * PREVIOUS action — the deltas are the diagnosis (a gate cycle, a
     * recognizer that dies, a silence-close while it reopens). */
    lines.push("timeline (" + voiceTimeline.length + "):");
    var from = Math.max(0, voiceTimeline.length - 12);
    for (var i = from; i < voiceTimeline.length; i++) {
      var entry = voiceTimeline[i];
      var gap = i > 0 ? entry.t - voiceTimeline[i - 1].t : 0;
      lines.push("  " + new Date(entry.t).toLocaleTimeString() + "  +" + gap + "ms  " +
        entry.ev + (entry.d ? " " + entry.d : ""));
    }
    lines.push("diagnóstico:      " + diag.lastError);
    diagText.textContent = lines.join("\n");
  }

  function openDiag() {
    diagPanel.classList.remove("hidden");
    renderVoiceDiag();
    if (diagTimer) clearInterval(diagTimer);
    diagTimer = setInterval(renderVoiceDiag, 500);
  }

  $("diag-close").addEventListener("click", function () {
    diagPanel.classList.add("hidden");
    if (diagTimer) { clearInterval(diagTimer); diagTimer = null; }
  });

  /* PN-05 S5: Ajustes reaches the voice diagnostics — the idle-only
   * long-press on 📞 stays, and this sheet row opens the SAME panel.
   * Ajustes closes first: one layer, never stacked sheets. */
  $("diag-open").addEventListener("click", function () {
    closeSettings();
    openDiag();
  });

  /* Diagnostics entry point (FR12): idle-only long-press (>= 800ms) on
   * the call button; NEVER fires during a call. */
  var pressTimer = null;
  var longPressFired = false;

  callBtn.addEventListener("pointerdown", function () {
    if (inCall) return;  // idle only: a call in progress disables it
    longPressFired = false;
    pressTimer = setTimeout(function () {
      longPressFired = true;
      openDiag();
    }, 800);
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach(function (ev) {
    callBtn.addEventListener(ev, function () {
      if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; }
    });
  });

  /* ---------------- toast ----------------
   * (toast-formatted-avisos) The mount discipline lives in toast.js
   * (UMD, injected DOM). Formatted payloads mount through
   * reader.mountTurn — the same scoped insertion the reading surface
   * uses — inside a CSS-clipped .toast-content body; the html string
   * is never cut by hand. No payload (watcher template avisos, lookup
   * misses) and every failure keep the plain textContent toast. */

  var toast = Toast.createToast({
    doc: document,
    el: toastEl,
    mountFormatted: reader.mountTurn
  });

  function showToast(text, durationMs, kind, html, action) {
    /* Announcement toasts read "🔊 <label>: <phrase>" phrase by phrase: the
     * label is their dismissal group, so closing one closes the whole
     * announcement instead of re-opening on the next phrase. Anything else
     * is ungrouped and can never be suppressed. */
    var group = null;
    if (typeof text === "string" && text.indexOf("\ud83d\udd0a ") === 0) {
      var colon = text.indexOf(": ");
      group = colon > 2 ? text.slice(2, colon) : text;
    }
    toast.show(text, { durationMs: durationMs, kind: kind, html: html, group: group, action: action });
  }

  function hideToast() {
    toast.hide();
  }

  /* PN-06: the own destructive-send confirmation card (confirm.js). ONE
   * instance serves the three guarded sends — composer, free-text
   * dialog answer, new-task launch. LOADING: the module rides a
   * boot-time script injection instead of an index.html tag — the
   * offline-shell pin (sw-cache.test.js) keeps every index-referenced
   * asset inside sw.js's SHELL precache and sw.js itself stays
   * untouched (S6), so a tag would either break that pin or demand a
   * shell edit. The injection is ready in milliseconds; until it is —
   * and whenever it fails — every guarded send FAILS CLOSED: it
   * refuses and the status line says nothing was sent, exactly like
   * the card's own cancel. Never a native dialog, never an
   * unconditional send. */
  var confirmCard = null;
  function confirmCardFor() {
    if (!confirmCard && window.ConfirmCard) {
      confirmCard = window.ConfirmCard.createConfirmCard({
        doc: document,
        host: $("confirm-float"),
        t: t,
        notify: function (text) { showToast(text, 4000); }
      });
    }
    return confirmCard;
  }
  (function loadConfirmCard() {
    if (window.ConfirmCard || !document.createElement) return;
    var script = document.createElement("script");
    script.src = "/confirm.js";
    script.addEventListener("load", confirmCardFor);
    document.head.appendChild(script);
  })();

  /* ---------------- consult state + report panel (T10) ----------------
   * consult.js owns the pure DOM surface (Consulting indicator while
   * the engine works — FR-18/D06 — and the report panel with the
   * engine's SCREEN text, references included, display-only — FR-14).
   * The indicator mounts in its OWN in-drawer host (#call-consult-
   * indicator): the transient status floats as a pill over the call
   * conversation — never a chat row, never chat height — while the
   * report panel stays at #consult-panel outside the drawer.
   * Outcome notices (unable/narrow/ask_tz/clarify) reuse the TOAST:
   * it is already the app's transient-notice surface. */
  var consultUI = window.Consult && window.Consult.createConsultUI
    ? window.Consult.createConsultUI({
      doc: document,
      mount: consultPanel,
      indicatorMount: callConsultIndicator,
      notify: function (text) { showToast(text, 6000); }
    })
    : null;

  /* ---------------- announcements over SSE ---------------- */

  var eventsOpened = false;
  var muteBtn = $("mute-btn");

  function muted() {
    return localStorage.getItem(MUTE_KEY) === "1";
  }

  function renderMute() {
    var activeLabel = window.I18N && typeof window.I18N.t === "function" ? window.I18N.t("settings.mute_active") : "🔊 Activo";
    var mutedLabel = window.I18N && typeof window.I18N.t === "function" ? window.I18N.t("settings.mute_muted") : "🔇 Silenciado";
    muteBtn.textContent = muted() ? mutedLabel : activeLabel;
    muteBtn.classList.toggle("muted", muted());
  }

  muteBtn.addEventListener("click", function () {
    if (muted()) localStorage.removeItem(MUTE_KEY);
    else localStorage.setItem(MUTE_KEY, "1");
    renderMute();
    renderVoiceUnlock();  // mute toggling re-evaluates the affordance priority
  });
  renderMute();

  /* ---- voice unlock affordance (PRD announcements-without-call T4) ---- */

  var voiceUnlockBtn = $("voice-unlock");

  /* Visibility = blocked AND not muted: while muted the user turned
   * voice off on purpose, so mute wins the priority and the affordance
   * hides (AC4 keeps being "solo toast"). Re-evaluated on every blocked
   * transition and on every mute toggle. */
  function renderVoiceUnlock() {
    voiceUnlockBtn.classList.toggle("hidden",
      !(announcer.isBlocked() && !muted()));
  }

  /* Isolated-element silent prime (T4 correction): the SHARED player is
   * never touched — an /ask answer still queued keeps its element and
   * its turn. A fresh Audio() plays a short REAL silent wav (800 actual
   * zero frames of 8 kHz PCM — not a zero-frame file, which some
   * browsers refuse to decode) inside the genuine gesture; the returned
   * promise settles with the browser's verdict and the element is
   * released either way. The ANNOUNCER owns the policy (requestUnlock):
   * unlock happens only when this prime succeeds — a refusal leaves the
   * blocked state, the persistent text and the affordance untouched. */
  var SILENT_WAV = "data:audio/wav;base64,UklGRmQGAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YUAGAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" +
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";

  function primeAudio() {
    var el = new Audio(SILENT_WAV);
    function release() {
      el.pause();
      el.removeAttribute("src");
      el.load();
    }
    var started = el.play();
    if (started && started.then) {
      return started.then(release, function (err) {
        release();
        throw err;   // the announcer decides: stay blocked
      });
    }
    release();   // legacy browsers: no promise to verify — optimistic
  }

  /* One unlock path for the button and the document gestures: the state
   * flips ONLY when the isolated silent prime actually succeeds inside
   * the gesture (requestUnlock). Not-blocked no-ops; rapid repeat
   * gestures are collapsed by the module's one-in-flight guard. */
  function unlockVoice() {
    announcer.requestUnlock(primeAudio);
  }

  function onDocumentGesture() {
    if (announcer.isBlocked()) unlockVoice();
  }

  voiceUnlockBtn.addEventListener("click", unlockVoice);

  /* Out-of-call announcement policy (PRD announcements-without-call,
   * delivery 1): the pure Announce module owns the decision table and
   * the audioBlocked state machine; app.js injects only the seams. */
  var announcer = Announce.createAnnouncer({
    play: function (ann) { enqueueAudio(ann.audio_url, ann); },
    showToast: showToast,
    isMuted: muted,
    isInCall: function () { return inCall; },
    onBlockedChange: function (blocked) {
      renderVoiceUnlock();
      /* FR-05 gesture unlock: while blocked, ANY user gesture counts
       * (pointer or key). Listeners live only across a blocked stretch:
       * the module fires this callback on TRANSITIONS only, so attach
       * and detach pair up exactly — no double handlers. Capture phase
       * so the gesture is seen even when a component stops propagation. */
      if (blocked) {
        document.addEventListener("pointerdown", onDocumentGesture, true);
        document.addEventListener("keydown", onDocumentGesture, true);
      } else {
        document.removeEventListener("pointerdown", onDocumentGesture, true);
        document.removeEventListener("keydown", onDocumentGesture, true);
      }
    }
  });

  /* ---- pending announcements ledger (speech.js, VS3.6, PRD03/T8) ----
   * The PHONE's records of the ambient announcements received over
   * SSE: pure bookkeeping + recovery. The announcement itself keeps
   * playing through the announcer above (this is NOT a second queue),
   * and stopAudio NEVER touches these records (FR-08: stop purges
   * speech, keeps records — separate domains). listen() regenerates
   * the speech from the stored TEXT through the NORMAL pipeline
   * (speakText -> /tts -> enqueueAudio: legacy full-file path, no
   * speech_request_id), so a purged/GC'd mp3 is not a dead record.
   *
   * The section is built BEFORE the store: an oversized persisted
   * payload surfaces its overflow condition during the store's own
   * load(), and that callback must find the DOM ready. */
  var pendingRows = {};  // record id -> row refs
  /* Clearance under the fixed call footer, mirroring the body's own
   * reservation in index.html (env(safe-area-inset-bottom, 0px) + 104px)
   * so panel and page agree on the room the footer needs. The body's
   * padding-bottom does NOT provide it: body is height:100%, so that
   * padding sits inside a viewport-height box and the overflowing rows
   * poke below it — it never becomes scrollable document space, and
   * without space of its own the LAST row clamps under the footer at
   * maximum scroll. The pending list is the last in-flow element, so
   * its own bottom padding IS real scrollable height. */
  var PENDING_FOOTER_CLEARANCE =
    "calc(env(safe-area-inset-bottom, 0px) + 104px)";
  var pendingSection = document.createElement("section");
  pendingSection.id = "pending-panel";
  pendingSection.className = "hidden";
  pendingSection.setAttribute("aria-label", "Pendientes");
  pendingSection.setAttribute("aria-live", "polite");
  pendingSection.style.margin = "var(--sp-2) var(--sp-3) 0";
  pendingSection.style.maxWidth = "760px";
  pendingSection.style.marginInline = "auto";
  pendingSection.style.display = "flex";
  pendingSection.style.flexDirection = "column";
  pendingSection.style.gap = "8px";

  var pendingHead = document.createElement("div");
  pendingHead.style.fontSize = "var(--fs-xs)";
  pendingHead.style.color = "var(--muted)";
  var pendingTitle = document.createElement("span");
  pendingTitle.textContent = t("pendsheet.title_open");
  var pendingCountEl = document.createElement("span");
  pendingCountEl.textContent = "0";
  var pendingTitleClose = document.createElement("span");
  pendingTitleClose.textContent = t("pendsheet.title_close");
  var pendingOverflowEl = document.createElement("span");
  pendingOverflowEl.className = "hidden";
  pendingOverflowEl.style.marginLeft = "8px";
  pendingOverflowEl.style.fontWeight = "700";
  pendingOverflowEl.style.color = "var(--warn)";
  pendingTitle.appendChild(pendingCountEl);
  pendingTitle.appendChild(pendingTitleClose);
  pendingHead.appendChild(pendingTitle);
  pendingHead.appendChild(pendingOverflowEl);

  var pendingBannerEl = document.createElement("div");
  pendingBannerEl.className = "hidden";
  pendingBannerEl.setAttribute("role", "alert");
  pendingBannerEl.style.fontSize = "var(--fs-xs)";
  pendingBannerEl.style.padding = "6px 8px";
  pendingBannerEl.style.background = "var(--warn-wash)";
  pendingBannerEl.style.color = "var(--warn)";

  var pendingListEl = document.createElement("ul");
  pendingListEl.style.listStyle = "none";
  pendingListEl.style.margin = "0";
  pendingListEl.style.padding = "0";
  /* The actual document flow space below the last row (see the
   * PENDING_FOOTER_CLEARANCE comment above): with this, scrolling to
   * the document end leaves the last row fully above the footer and
   * its action buttons reachable — visually just empty page
   * background, the panel itself is unchanged. */
  pendingListEl.style.paddingBottom = PENDING_FOOTER_CLEARANCE;
  pendingListEl.style.display = "flex";
  pendingListEl.style.flexDirection = "column";
  pendingListEl.style.gap = "6px";

  pendingSection.appendChild(pendingHead);
  pendingSection.appendChild(pendingBannerEl);
  pendingSection.appendChild(pendingListEl);
  /* Mounted INSIDE the pending sheet body (opened from Ajustes), never
   * in the document flow: the panel's appear/disappear must not push the
   * cockpit. #pending-empty sits first as the zero-record state. */
  pendingSheetBody.appendChild(pendingSection);

  var PENDING_STATE_LABELS = {
    pending: "pendiente",
    announced: "anunciado",
    uncertain: "incierto (sin guardar)",
    discarded: "descartado"
  };

  function buildPendingRow(id) {
    var root = document.createElement("li");
    root.style.padding = "6px 8px";
    root.style.border = "1px solid var(--line, #ccc)";
    root.style.borderRadius = "8px";
    root.style.display = "flex";
    root.style.flexDirection = "column";
    root.style.gap = "4px";
    /* scrollIntoView on a row snaps its buttons clear of the fixed
     * footer (the margin extends the row's scroll snap area), not
     * merely inside the viewport — this is what lets the LAST row
     * center properly instead of clamping against document end. */
    root.style.scrollMarginBottom = PENDING_FOOTER_CLEARANCE;

    var line1 = document.createElement("div");
    line1.style.display = "flex";
    line1.style.alignItems = "baseline";
    line1.style.gap = "8px";
    var labelEl = document.createElement("span");
    labelEl.style.fontWeight = "700";
    var stateEl = document.createElement("span");
    stateEl.style.fontSize = "var(--fs-xs)";
    stateEl.style.color = "var(--muted)";
    var repeatEl = document.createElement("span");
    repeatEl.className = "hidden";
    repeatEl.style.fontSize = "var(--fs-xs)";
    repeatEl.style.color = "var(--muted)";
    line1.appendChild(labelEl);
    line1.appendChild(stateEl);
    line1.appendChild(repeatEl);

    var textEl = document.createElement("div");
    textEl.style.fontSize = "var(--fs-xs)";
    textEl.style.color = "var(--muted)";
    textEl.style.overflow = "hidden";
    textEl.style.textOverflow = "ellipsis";
    textEl.style.whiteSpace = "nowrap";

    var actions = document.createElement("div");
    actions.style.display = "flex";
    actions.style.gap = "8px";
    function rowBtn(label, title, onClick) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = label;
      btn.title = title;
      btn.setAttribute("aria-label", title);
      btn.style.fontSize = "var(--fs-xs)";
      btn.style.minHeight = "36px";
      btn.style.padding = "0 10px";
      btn.addEventListener("click", function (event) {
        event.stopPropagation();
        onClick();
      });
      return btn;
    }
    var listenBtn = rowBtn(t("glance.replay"), t("pendsheet.listen_aria"), function () {
      pendingStore.listen(id);
    });
    var okBtn = rowBtn(t("pendsheet.announced"), t("pendsheet.announced_aria"), function () {
      pendingStore.mark_announced(id);
    });
    var noBtn = rowBtn(t("pendsheet.discard"), t("pendsheet.discard_aria"), function () {
      pendingStore.discard(id);
    });
    actions.appendChild(listenBtn);
    actions.appendChild(okBtn);
    actions.appendChild(noBtn);

    root.appendChild(line1);
    root.appendChild(textEl);
    root.appendChild(actions);
    pendingRows[id] = { root: root, labelEl: labelEl, stateEl: stateEl,
      repeatEl: repeatEl, textEl: textEl, okBtn: okBtn };
    return pendingRows[id];
  }

  function renderPendingSection(snap) {
    pendingSection.classList.toggle("hidden", snap.records.length === 0);
    /* The Ajustes launcher mirrors the count; #pending-empty is the
     * zero-record state INSIDE the sheet body. */
    pendingMenuCount.textContent = String(snap.count);
    pendingEmpty.classList.toggle("hidden", snap.records.length !== 0);
    pendingCountEl.textContent = String(snap.count);
    pendingOverflowEl.textContent = "+" + snap.overflow_count + " recortados";
    pendingOverflowEl.classList.toggle("hidden", !snap.overflow_count);
    pendingBannerEl.classList.toggle("hidden", !snap.persist_uncertain);
    if (snap.persist_uncertain) {
      pendingBannerEl.textContent = t("pendsheet.save_failed");
    }
    var seen = {};
    for (var i = 0; i < snap.records.length; i++) {
      var rec = snap.records[i];
      seen[rec.id] = true;
      var row = pendingRows[rec.id] || buildPendingRow(rec.id);
      row.labelEl.textContent = rec.label || rec.agent || rec.pane_id || t("reader.agent");
      row.stateEl.textContent = PENDING_STATE_LABELS[rec.state] || rec.state;
      row.repeatEl.textContent = "×" + rec.repeat_count;
      row.repeatEl.classList.toggle("hidden", rec.repeat_count <= 1);
      row.textEl.textContent = rec.text;
      row.okBtn.disabled = rec.state === "announced";
      pendingListEl.appendChild(row.root);  // document order; a no-op for existing rows
    }
    for (var id in pendingRows) {
      if (Object.prototype.hasOwnProperty.call(pendingRows, id) && !seen[id]) {
        pendingRows[id].root.remove();
        delete pendingRows[id];
      }
    }
  }

  /* Built above; created LAST so its construction-time conditions (an
   * oversized persisted payload overflows during load()) land on a
   * section that already exists. */
  var pendingStore = Speech.createPendingStore({
    storage: window.localStorage,
    onStatus: function () {
      /* Conditions (persist-uncertain / overflow / restored) re-render
       * from the snapshot — the banner text lives in ONE place. The
       * guard covers construction time: an oversized persisted payload
       * overflows during load(), BEFORE this assignment finishes; the
       * explicit render right below picks that boot case up. */
      if (pendingStore) renderPendingSection(pendingStore.snapshot());
    },
    onChange: function (snap) { renderPendingSection(snap); },
    onListen: function (text, record) {
      speakText(text, (record && record.label) || "pendiente");
    }
  });

  renderPendingSection(pendingStore.snapshot());
  /* The ONE SSE transport (B1): opened once at boot (or the first call
   * gesture) with whatever credential exists then, and REOPENED — the
   * old source closed, a new one opened, the same single message
   * handler — whenever pairing, revocation or expiry changes the
   * credential it must carry. No listener or timer is ever duplicated,
   * and reopening only reconnects: nothing executes on its own. */
  var eventsSource = null;

  function eventsUrl() {
    /* EventSource cannot send headers: /events carries the device
     * credential as a query parameter instead (S11.2). No token in
     * localStorage → the bare /events URL, byte-identical to before. */
    return pairingUI ? pairingUI.withQueryToken("/events") : "/events";
  }

  function attachEvents(url) {
    var source = new EventSource(url);
    source.onmessage = handleEventsMessage;
    // Ignore late health events from a source retired by pairing.
    source.onopen = function () {
      if (eventsSource === source) statePoller.setStreamHealth(true);
    };
    source.onerror = function () {
      if (eventsSource === source) statePoller.setStreamHealth(false);
    };
    eventsSource = source;
  }

  function openEvents() {
    if (eventsOpened || !window.EventSource) return;
    eventsOpened = true;
    attachEvents(eventsUrl());
  }

  function reopenEvents() {
    if (!eventsOpened || !window.EventSource) return;
    var url = new URL(eventsUrl(), location.href).href;
    /* Idempotent by URL: while the live transport already carries the
     * current credential, nothing moves (the state reads re-offer
     * pairing on every beat; only a real credential change reopens). */
    if (eventsSource && eventsSource.readyState !== 2 &&
        eventsSource.url === url) return;
    if (eventsSource) {
      eventsSource.close();
      statePoller.setStreamHealth(false);
    }
    attachEvents(url);
  }

  function handleEventsMessage(event) {
    var ann;
    try { ann = JSON.parse(event.data); } catch (err) { return; }
    if (ann && ann.type === "system") {
      // System warnings (e.g. herdr-tts daemon down): the toast always
      // shows — even muted, this is the surviving channel speaking.
      var isWarning = ann.kind === "warning";
      showToast((isWarning ? "⚠️ " : "✅ ") + ann.text, isWarning ? 8000 : 5000,
        isWarning ? "warning" : null);
      if (!muted() && ann.audio_url) enqueueAudio(ann.audio_url, ann);
      return;
    }
    if (ann && (ann.type === "consulting" || ann.type === "consult_report")) {
      // T10: consult state + report panel ride the same SSE stream.
      // Display-only by contract — never enqueueAudio'd (FR-14).
      if (consultUI) safeRender("consult", consultUI.handleEvent, ann);
      return;
    }
    if (ann && ann.type === "send.track") {
      // parity-f7g S4: one tracker state change per send rides the same
      // stream — display-only, the local clock keeps the elapsed fresh.
      handleSendTrackEvent(ann);
      return;
    }
    if (!ann || ann.type !== "transition") return;
    // VS3.6: the pending ledger records the transition (bookkeeping +
    // recovery only); the announcement itself keeps flowing through
    // the announcer below — this is not a second queue.
    pendingStore.observe(ann);
    // FR-07: every agent's transition flows through the announcer
    // (muted toast / play on arrival / blocked drop), with the in-call
    // playback path delegated to the existing queue below it.
    announcer.handle(ann);
    /* The transition means a pane just changed state (done/blocked):
     * repaint the herd NOW instead of waiting for the next 5s beat, so
     * "terminó" is visible the moment the event says so. */
    refreshState();
  }

  /* ---------------- device credential (F1 device pairing) ----------------
   * The paired-device bearer token lives in localStorage; every WRITE
   * fetch carries it (the server only demands it once a device is
   * paired — with an empty registry everything works exactly as
   * before). pairingUI (below) owns the token; these helpers only
   * read/attach it so the write paths stay one-liners. */
  var pairingUI = null;

  function withDeviceAuth(options) {
    options = options || {};
    if (!pairingUI) return options;
    return Object.assign({}, options, {
      headers: pairingUI.authHeaders(options.headers)
    });
  }

  /* Every data fetch (read or write) carries the device bearer once a
   * device is paired (S11: reads are gated too), and a pairing 403 on
   * a READ opens the same recovery flow the writes already offered. */
  function readFetch(url, options) {
    return fetch(url, withDeviceAuth(options)).then(function (resp) {
      noteServerReachable();
      maybeOfferPairing(resp);
      return resp;
    });
  }

  /* Writes (POST/DELETE) carry the device bearer the same way, and a
   * pairing 403 opens the same recovery flow — the themes import and
   * delete (POST-04B) ride this seam. */
  function writeFetch(url, options) {
    return fetch(url, withDeviceAuth(options)).then(function (resp) {
      maybeOfferPairing(resp);
      return resp;
    });
  }

  function maybeOfferPairing(resp) {
    /* A 403 «dispositivo no emparejado» (or «dispositivo caducado»,
     * S11.3 — the recovery is the same flow) on any route opens the
     * pairing flow (Ajustes) instead of a dead-end toast — the
     * migration path the moment the first device pairs. Cheap: only
     * 403s are read. POST-11: «dispositivo revocado» with the purge
     * directive purges the device FIRST (local work, offline-safe),
     * then opens the same flow with the revoked hint. */
    if (!pairingUI || !resp || resp.status !== 403) return Promise.resolve(null);
    return resp.clone().json().then(function (body) {
      if (!body) return null;
      if (pairingUI.isRevokedResponse(body)) {
        pairingUI.offerRevoked();
        reopenEvents();
      } else if (pairingUI.isNotPairedResponse(body)) {
        pairingUI.offer();
        /* B1: the credential this transport was built on (or the lack
         * of one) is no longer current — re-derive it. Idempotent: the
         * stored token decides the URL, and every 5s poll re-offers. */
        reopenEvents();
      } else if (pairingUI.isExpiredResponse(body)) {
        pairingUI.offer(true);
        reopenEvents();
      }
      return null;
    }).catch(function () { /* not JSON — not our 403 */ });
  }

  /* ---------------- fetch with hard timeout ---------------- */

  function fetchWithTimeout(url, options, timeoutMs) {
    options = options || {};
    /* An external abort signal (barge-in killing the in-flight /ask,
     * FR-05) rides along: its abort mirrors into OUR controller so the
     * native fetch dies too — and is NOT relabeled as a timeout, so
     * callers can tell a deliberate interruption from a slow brain. */
    var external = options.signal || null;
    var controller = new AbortController();
    var timedOut = false;
    var onExternalAbort = function () { controller.abort(); };
    if (external) {
      if (external.aborted) controller.abort();
      else external.addEventListener("abort", onExternalAbort);
    }
    var timer = setTimeout(function () {
      timedOut = true;
      controller.abort();
    }, timeoutMs || 30000);
    function cleanup() {
      clearTimeout(timer);
      if (external) external.removeEventListener("abort", onExternalAbort);
    }
    return fetch(url, withDeviceAuth(Object.assign({}, options, { signal: controller.signal })))
      .then(
        function (resp) {
          cleanup();
          maybeOfferPairing(resp);
          return resp;
        },
        function (err) {
          cleanup();
          if (err && err.name === "AbortError" && timedOut) {
            err = new Error("timeout: el brain tardó demasiado en responder");
          }
          throw err;
        }
      );
  }

  /* ---------------- action approval gate (T5/T6) ----------------
   * The gate lives server-side (T3/T4); approval.js holds the pure
   * client flow (confirming countdown, resolve routing, dictation ->
   * PATCH -> re-confirm and the button entry points — tested in
   * tests/js). Here we wire it to the callState pill, the audio queue,
   * the mic lifecycle and the gate card (T6): full frozen text +
   * countdown ring + ✓ Enviar / ✏️ Editar / 🎙 Re-dictar / ✕ Cancelar,
   * mounted in the floating #approval-float popup outside the drawer
   * (UX 2026-09-24), gray "Expirada" state on timeout (PRD §6/§8). */

  var APPROVAL_DISMISS_MS = 5000;  // the gray expired card lingers this long
  var approvalFloat = $("approval-float");  // popup host: a body child, OUTSIDE the drawer
  var approvalCard = null;         // built card DOM (keyed updates); null = absent
  var approvalCardDismissed = false;
  var approvalCardDismissTimer = null;
  var approvalWasCreate = false;   // live gate's variant, read at approve-report time

  var approvalFlow = window.ApprovalFlow.createApprovalFlow({
    request: function (url, options, timeoutMs) { return fetchWithTimeout(url, options, timeoutMs || 30000); },
    setState: approvalSetState,
    renderAnswer: function (answer) {
      // Approve replay: SAME render path as a normal /ask answer. The
      // gate is already finished here — drop the card now (with audio
      // the queue owns the next state, so no setState would fire).
      addTurn("brain", answer.answer || t("reader.empty_answer"));
      if (answer.audio_url) enqueueAudio(answer.audio_url, null);
      renderApprovalCard();
      // An approved create_session built a NEW panel: refresh the herd
      // (panes, view, conversation) so it shows up immediately instead
      // of on the next poll beat.
      if (approvalWasCreate) {
        approvalWasCreate = false;
        refreshState();
      }
    },
    playAudio: function (url) {
      enqueueAudio(url, null);
      // Re-echo/reprompt paths emit no setState (the audio queue owns the
      // return) — refresh the card NOW so the revised text/ring show at
      // once instead of on the next 1s tick.
      renderApprovalCard();
    },
    onExpired: function () {
      /* Silent expiry (PRD §6): gray card + system drawer turn, no
       * spoken line; the card then dismisses back to normal flow. */
      renderApprovalCard();
      addSystemTurn(t("pendsheet.timeout"));
      if (approvalCardDismissTimer) clearTimeout(approvalCardDismissTimer);
      approvalCardDismissTimer = setTimeout(function () {
        approvalCardDismissTimer = null;
        approvalCardDismissed = true;
        renderApprovalCard();
      }, APPROVAL_DISMISS_MS);
    },
    banner: showBanner,
    onSwitchPane: applyVoiceSwitch
  });

  /* Device pairing UI (F1 device pairing): mounts inside Ajustes and
   * owns the bearer token every write fetch attaches. Refreshed at
   * boot (fail-soft: an older brain predates /devices) and after each
   * pair/revoke. The code is minted on the operator's terminal — this
   * card only spends it. */
  if (window.Pairing) {
    pairingUI = window.Pairing.createPairingUI({
      request: function (url, options, timeoutMs) {
        return fetchWithTimeout(url, options, timeoutMs || 15000);
      },
      storage: localStorage,
      openSettings: openSettings,
      /* POST-11 purge seams: the purge is browser-local work (push
       * unsubscribe, Cache Storage, storage clear), so it needs the
       * browser's own handles — never a fetch, offline-complete. */
      caches: ("caches" in window) ? window.caches : null,
      getRegistration: function () {
        if (!("serviceWorker" in navigator)) return Promise.resolve(null);
        return navigator.serviceWorker.getRegistration().catch(function () {
          return null;
        });
      },
      sessionStorage: sessionStorage,
      onPaired: function () {
        showToast(t("pair.paired_toast"), 4000);
        /* PN-01 S2: pairing is the definitive unlock — clear the beat
         * gate NOW and fetch once instead of waiting out the back-off. */
        lockBackoff.ok();
        refreshState();
        /* B1: the claim stored a NEW credential — the SSE transport
         * must carry it from here on (the boot source was built bare,
         * or on the expired token that opened the pair form). */
        reopenEvents();
      },
      onRevoked: function () {
        /* B1: our credential died — the transport re-derives its URL
         * from the (now empty) storage on the next credential state. */
        reopenEvents();
      }
    });
    /* POST-11 (S4): a pending purge from a previous session (tab died
     * mid-purge, or the device booted offline) completes here — pure
     * local work, no boot traffic — before the first refresh renders
     * the card. */
    if (pairingUI.purgePending()) {
      pairingUI.runPurge();
    }
    pairingUI.refresh();
  }

  /* Call history (S6/S7): the calls module is dependency-injected and
   * mounted ONCE into the Llamadas POPUP (#calls-section sheet, opened
   * with the 🕘 drawer-head button); refresh() runs every time the
   * sheet or drawer opens, so the list loads on demand without a boot
   * fetch (an unpaired device would otherwise hit /calls before pairing). */
  var callsUI = null;
  if (window.Calls) {
    var callsContainer = document.getElementById("calls-container");
    if (callsContainer) {
      callsUI = window.Calls.createCallsUI({
        doc: document,
        http: function (url) { return readFetch(url); },
        t: t,
        onResume: function (call) {
          closeCallsSheet();  // resuming redials: the popup goes with the call
          resumeCall(call.call_id);
        }
      });
      callsUI.mount(callsContainer, { fetch: false });
    }
  }

  /* Web Push card (S5): mounts inside Ajustes below the pairing card.
   * Subscribes through the service worker's PushManager with the
   * brain's public key; every request rides the same authenticated
   * wrapper (the server attributes the subscription to this paired
   * device). Refreshed when Ajustes OPENS — the card answers to the
   * operator looking at it, and the boot poll stays free of push
   * traffic. Fail-soft by design: a brain without push keys, a browser
   * without service workers — the card explains, the call goes on. */
  var pushUI = null;
  if (window.Push) {
    pushUI = window.Push.createPushUI({
      request: function (url, options, timeoutMs) {
        return fetchWithTimeout(url, options, timeoutMs || 15000);
      },
      getRegistration: function () {
        if (!("serviceWorker" in navigator)) return Promise.resolve(null);
        return navigator.serviceWorker.getRegistration().catch(function () {
          return null;
        });
      },
      showToast: showToast
    });
  }

  function approvalSetState(state) {
    if (!inCall) {
      renderApprovalCard();  // the card follows the gate even outside a call
      return;                // no call: no pill, no mic routing
    }
    if (state === "listening" || state === "confirming") {
      if (audioBusy) {
        // the audio queue owns the resume (onAudioEnded)
        renderApprovalCard();
        return;
      }
      stopListening();        // cleanly end any capture under the old state
      setCallState(state);
      startListening();
      renderApprovalCard();
      return;
    }
    setCallState(state);      // thinking: the mic must stay off
    renderApprovalCard();
  }

  function micBaseState() {
    return approvalFlow.active() ? "confirming" : "listening";
  }

  /* Always-on 1s tick: the flow itself is inert without a live gate;
   * the card re-renders on the same beat (countdown ring, expiry). */
  setInterval(function () {
    approvalFlow.tick();
    renderApprovalCard();
    pumpAudio();  // retry deferred announcements only after the busy-state guard permits them.
    tickSendTracking();  // parity-f7g S5: tracker elapsed + cadence-gated receipts poll.
    // Mic watchdog: Android can kill SpeechRecognition (audio focus,
    // silent SR crash) without a usable onend restart, leaving a live
    // call micless while the state expects listening. Re-arm when
    // nothing else owns the mic; startListening is single-flight, and
    // a pending scheduled restart keeps its own backoff.
    // NAVEGADOR ENGINE ONLY: servidor (v2) and the live engine keep
    // their own per-utterance/socket lifecycle and never set the v1
    // `listening` flag — a watchdog tick here would re-arm them
    // mid-cycle: servidor stacks a second MediaRecorder on the stream
    // (empty/corrupt webm -> "Invalid data" at /transcribe), and live
    // stacks a second /call/stream socket, leaking the first (D9:
    // one streaming connection per call).
    if (voiceEngine === "navegador" &&
        inCall && !audioBusy && !dispatching && !manualStop && !textMode &&
        !listening && !recRestartTimer &&
        (callState === "listening" || callState === "confirming")) {
      voiceTimelinePush("watchdog:rearm");
      startListening();
    }
  }, 1000);

  /* ---- approval card (T6) ----
   * Floating popup OUTSIDE the drawer (UX 2026-09-24): visible with the
   * drawer open OR closed — actionable state, not history. Pure DOM
   * here — every action delegates to the approvalFlow entry points. */

  function approvalTargetLabel(g) {
    var bits = [];
    if (g.agent) bits.push(g.agent);
    if (g.pane_id) bits.push("panel " + g.pane_id);
    return bits.join(" · ") || t("reader.agent");
  }

  function apButton(cls, label) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.textContent = label;
    return b;
  }

  /* Labelled row for the create variant (Agente / Título / Tarea). */
  function apRow(label) {
    var row = document.createElement("div");
    row.className = "ap-row";
    var name = document.createElement("span");
    name.className = "ap-row-label";
    name.textContent = label;
    var value = document.createElement("span");
    value.className = "ap-row-value";
    row.appendChild(name);
    row.appendChild(value);
    return { row: row, value: value };
  }

  function buildApprovalCard() {
    var el = document.createElement("div");
    el.id = "approval-card";
    el.className = "ap-card";

    var head = document.createElement("div");
    head.className = "ap-head";
    var title = document.createElement("span");
    title.className = "ap-title";
    var ring = document.createElement("span");
    ring.className = "ap-ring";
    var ringNum = document.createElement("span");
    ringNum.className = "ap-ring-num";
    ring.appendChild(ringNum);
    head.appendChild(title);
    head.appendChild(ring);
    el.appendChild(head);

    /* Full frozen text — the visible ground truth (scrolls when huge).
     * SEND gates only: create gates render .ap-create rows instead. */
    var text = document.createElement("div");
    text.className = "ap-text";
    el.appendChild(text);

    /* PN-06 S4: a destructive gate says why — the reason line under the
     * text (hidden unless the payload carries destructive_reason). */
    var reason = document.createElement("div");
    reason.className = "ap-reason hidden";
    el.appendChild(reason);

    /* Create variant (payload.tool === "create_session"): labelled rows
     * for the frozen panel spec; hidden on send gates. */
    var createRows = document.createElement("div");
    createRows.className = "ap-create hidden";
    var agentRow = apRow(t("approval.agent_row"));
    var titleRow = apRow(t("approval.title_row"));
    var taskRow = apRow(t("approval.task_row"));
    createRows.appendChild(agentRow.row);
    createRows.appendChild(titleRow.row);
    createRows.appendChild(taskRow.row);
    el.appendChild(createRows);

    /* Dictation hint: the re-dictar round is live (PRD §5 precedence). */
    var dict = document.createElement("div");
    dict.className = "ap-dict hidden";
    dict.textContent = t("approval.dict_new");
    el.appendChild(dict);

    /* Inline manual edit: textarea + save/discard (PRD §3.1). */
    var editBox = document.createElement("div");
    editBox.className = "ap-edit hidden";
    var editArea = document.createElement("textarea");
    editArea.className = "ap-edit-area";
    editArea.rows = 4;
    editBox.appendChild(editArea);
    var editRow = document.createElement("div");
    editRow.className = "ap-edit-row";
    var saveBtn = apButton("ap-btn ap-save", t("approval.save"));
    var discardBtn = apButton("ap-btn ap-discard", t("approval.discard"));
    editRow.appendChild(saveBtn);
    editRow.appendChild(discardBtn);
    editBox.appendChild(editRow);
    el.appendChild(editBox);

    var actions = document.createElement("div");
    actions.className = "ap-actions";
    var sendBtn = apButton("ap-btn ap-send", t("approval.send"));
    var editBtn = apButton("ap-btn ap-edit-btn", t("approval.edit"));
    var redictBtn = apButton("ap-btn ap-redict", t("approval.redict"));
    var cancelBtn = apButton("ap-btn ap-cancel", t("approval.cancel"));
    actions.appendChild(sendBtn);
    actions.appendChild(editBtn);
    actions.appendChild(redictBtn);
    actions.appendChild(cancelBtn);
    el.appendChild(actions);

    var card = {
      el: el, title: title, ring: ring, ringNum: ringNum, text: text,
      reason: reason,
      createRows: createRows, agentRowV: agentRow.value, titleRowV: titleRow.value,
      taskRowV: taskRow.value,
      dict: dict, editBox: editBox, editArea: editArea, actions: actions,
      sendBtn: sendBtn, editBtn: editBtn, redictBtn: redictBtn,
      cancelBtn: cancelBtn, saveBtn: saveBtn, discardBtn: discardBtn
    };

    /* Buttons -> flow entry points. callState "thinking" mirrors the
     * flow's in-flight guard; expiry disables everything visual. */
    sendBtn.addEventListener("click", function () {
      if (callState === "thinking" || approvalFlow.isExpired()) return;
      approvalFlow.approve();
    });
    cancelBtn.addEventListener("click", function () {
      if (callState === "thinking" || approvalFlow.isExpired()) return;
      approvalFlow.reject();
    });
    redictBtn.addEventListener("click", function () {
      if (callState === "thinking" || approvalFlow.isExpired()) return;
      approvalFlow.redictate();
    });
    editBtn.addEventListener("click", function () {
      if (callState === "thinking" || approvalFlow.isExpired()) return;
      enterApprovalEdit();
    });
    saveBtn.addEventListener("click", function () {
      var value = card.editArea.value.trim();
      if (!value) return;  // empty edit: keep the box open, nothing to save
      exitApprovalEdit();
      approvalFlow.patchText(value);
    });
    discardBtn.addEventListener("click", exitApprovalEdit);

    return card;
  }

  function approvalEditOpen() {
    return !!(approvalCard && !approvalCard.editBox.classList.contains("hidden"));
  }

  function enterApprovalEdit() {
    if (!approvalCard || !approvalFlow.active()) return;
    // Editable field follows the variant: send text, create task.
    approvalCard.editArea.value =
      window.ApprovalFlow.cardModel(approvalFlow.gate()).editable;
    approvalCard.text.classList.add("hidden");
    approvalCard.createRows.classList.add("hidden");
    approvalCard.dict.classList.add("hidden");
    approvalCard.actions.classList.add("hidden");
    approvalCard.editBox.classList.remove("hidden");
    try { approvalCard.editArea.focus(); } catch (err) { /* no focus API */ }
  }

  function exitApprovalEdit() {
    if (!approvalCard) return;
    approvalCard.editBox.classList.add("hidden");
    var isCreate = (approvalFlow.gate() || {}).tool === "create_session";
    approvalCard.text.classList.toggle("hidden", isCreate);
    approvalCard.createRows.classList.toggle("hidden", !isCreate);
    approvalCard.actions.classList.remove("hidden");
    try { approvalCard.editBtn.focus({ preventScroll: true }); } catch (err) { /* noop */ }
  }

  /* Keyed update — cheap enough for the 1s beat and every state change. */
  function updateApprovalCard() {
    if (!approvalCard) return;
    var g = approvalFlow.gate() || {};
    var expired = approvalFlow.isExpired();
    var busy = approvalFlow.isBusy();
    var remaining = approvalFlow.remainingSeconds();
    var total = g.expires_in_s || 60;
    var isCreate = g.tool === "create_session";
    approvalWasCreate = isCreate;  // the approve-report path reads this once

    /* Busy round (approve replay in flight): an honest "sending" title
     * instead of the target — expiry cannot fire mid-round, so the ring
     * just holds at its last value until the round settles. */
    var title = busy ? t("approval.sending") :
      (expired ? t("approval.expired") :
        (isCreate ? t("approval.create") : t("approval.to", { target: approvalTargetLabel(g) })));
    if (approvalCard.title.textContent !== title) {
      approvalCard.title.textContent = title;
    }
    if (isCreate) {
      /* Variant rows: Agente (kind) / Título / Tarea (editable). */
      var model = window.ApprovalFlow.cardModel(g);
      if (approvalCard.agentRowV.textContent !== model.rows[0].value) {
        approvalCard.agentRowV.textContent = model.rows[0].value;
      }
      if (approvalCard.titleRowV.textContent !== model.rows[1].value) {
        approvalCard.titleRowV.textContent = model.rows[1].value;
      }
      if (approvalCard.taskRowV.textContent !== model.rows[2].value) {
        approvalCard.taskRowV.textContent = model.rows[2].value;
      }
    } else if (approvalCard.text.textContent !== (g.text || "")) {
      approvalCard.text.textContent = g.text || "";
    }
    approvalCard.text.classList.toggle("hidden", isCreate);
    approvalCard.createRows.classList.toggle("hidden", !isCreate);
    /* PN-06 S4: the card highlights a gate that carries
     * destructive_reason and shows it (the reason is data, painted as
     * a text node; a non-destructive gate keeps the exact previous
     * paint). */
    var gateModel = window.ApprovalFlow.cardModel(g);
    var reasonLine = gateModel.reason
      ? t("approval.destructive_reason", { reason: gateModel.reason })
      : "";
    if (approvalCard.reason.textContent !== reasonLine) {
      approvalCard.reason.textContent = reasonLine;
    }
    approvalCard.reason.classList.toggle("hidden", !gateModel.reason);
    approvalCard.el.classList.toggle("destructive", gateModel.destructive);
    /* Countdown ring: warn wedge shrinks with the remaining window. */
    var pct = Math.max(0, Math.min(100, Math.round((remaining / (total || 60)) * 100)));
    approvalCard.ring.style.setProperty("--ap-pct", pct + "%");
    var num = String(remaining);
    if (approvalCard.ringNum.textContent !== num) {
      approvalCard.ringNum.textContent = num;
    }
    approvalCard.el.classList.toggle("expired", expired);
    approvalCard.dict.classList.toggle("hidden", !approvalFlow.isDictating() || expired);
    var dictText = isCreate
      ? t("approval.dict_task")
      : t("approval.dict_new");
    if (approvalCard.dict.textContent !== dictText) {
      approvalCard.dict.textContent = dictText;
    }
    if (expired && approvalEditOpen()) exitApprovalEdit();
    approvalCard.sendBtn.disabled = expired || busy;
    approvalCard.editBtn.disabled = expired || busy;
    approvalCard.redictBtn.disabled = expired || busy;
    approvalCard.cancelBtn.disabled = expired || busy;
  }

  /* Card presence: exactly one #approval-card inside the #approval-float
   * popup (outside the drawer) while the gate is live (or gray-lingering
   * after silent expiry). */
  function renderApprovalCard() {
    var live = approvalFlow.active();
    var expired = approvalFlow.isExpired();
    if (live) approvalCardDismissed = false;  // a new gate brings the card back
    var showing = (live || expired) && !approvalCardDismissed;
    /* Pending-banner coexistence (T7, PRD §8): while the gate card
     * shows, #pending-banner stays visible but visually SECONDARY to
     * it — body.gate-live drives the CSS; the banner's own logic is
     * untouched. The flag covers the gray expired card's 5 s linger
     * too (the card is still showing). */
    document.body.classList.toggle("gate-live", showing);
    approvalFloat.classList.toggle("hidden", !showing);
    if (!showing) {
      if (approvalCard) {
        approvalCard.el.remove();
        approvalCard = null;
      }
      return;
    }
    if (!approvalCard) {
      approvalCard = buildApprovalCard();
      approvalFloat.appendChild(approvalCard.el);
    }
    updateApprovalCard();
    if (settingsPanel) settingsPanel.buzz("gate");
  }

  /* ---------------- ask pipeline ---------------- */

  function afterAnswer() {
    if (audioBusy || karaokeCtl.state().plan) return; // owned synthesis also reserves the mic.
    if (inCall && callState !== "paused") {
      setCallState(micBaseState());
      startListening();
    } else if (!inCall) {
      setCallState("idle");
    }
  }

  /* Live AbortController of the in-flight /ask turn (FR-05): barge-in
   * aborts the request instead of waiting out its 90 s budget. Cleared
   * by the owning turn's finalizer; a newer turn's controller is never
   * clobbered by an older turn's cleanup. */
  var askAbort = null;

  /* W3-P1: the speech id of an ask that is STILL GENERATING while its
   * early audio (segments staged mid-generation) plays. While set, the
   * call never re-arms the mic: an utterance dispatched now would
   * overlap the in-flight ask. When that audio stops — a segment ended
   * before the next one is staged, or a manual stop — the call hands
   * back to THINKING and the ask's finalizer owns the re-arm. The
   * finalizer is the only clearer, so an aborted ask clears it too. */
  var earlyAskJob = null;

  function earlyAskStillGenerating() {
    return !!earlyAskJob && inCall;
  }

  function handBackToThinking() {
    if (callState === "speaking") {
      setCallState("thinking");
      showThinkingBubble();
    }
  }

  function ask(text, opts) {
    opts = opts || {};
    // W3-P1: a turn still generating behind its early audio owns the
    // call exactly like a thinking one — no second ask may overlap it.
    if (callState === "thinking" || earlyAskStillGenerating()) return Promise.resolve();
    cancelGlanceTap();
    if (karaokeCtl.state().plan) karaokeCtl.stop();
    askCount += 1;
    lastDispatch = text;
    /* S7 (PRD-05/D10): a live-engine dispatch keeps the streaming
     * capture ARMED through thinking — the rejoin watch (armed at the
     * turn close) listens for resumed speech until this ask resolves.
     * Every other engine (and a live socket already gone, e.g. after a
     * fallback) stops listening exactly as before: the mic must not
     * hear the answer. */
    var keepLiveCapture = !!(opts.liveRejoin && voiceEngine === "live" &&
      inCall && liveWs);
    /* PRD-02: the dispatch mark for this live turn (a re-dispatched
     * rejoined utterance re-anchored its close already). */
    if (liveTiming && liveTiming.dispatchedAt == null && keepLiveCapture) {
      liveTiming.dispatchedAt = performance.now();
    }
    /* S7: a rejoined re-dispatch replaces its first segment's user
     * bubble — the whole utterance renders as ONE turn. */
    if (opts.replaceUserTurn && replaceLastUserTurn(text)) {
      var ghost0 = document.getElementById("ghost-bubble");
      if (ghost0) ghost0.remove();
    } else {
      addTurn("user", text);
    }
    showThinkingBubble();
    setCallState("thinking");
    if (!keepLiveCapture) stopListening();  // the mic must not hear the answer
    /* Identity BEFORE /ask: the request is synchronous, so an id minted by
     * the server would arrive too late to cancel mid-render. null (no
     * crypto) keeps the legacy path untouched. */
    var speech = speechCtl.begin(sessionId) || {};
    if (inCall && speech.speech_request_id) speech.conversation = true;
    /* S7: the window closes the moment this ask resolves (answer, gate
     * or failure) — the capture must be down before any answer audio
     * can play (echo) and the next arm must not leak this socket
     * (L12). A SUPERSEDED ask (a resume is already recording the same
     * turn) leaves the capture to the rejoined utterance. */
    var endRejoin = function () {
      if (liveRejoin && liveRejoin.phase === "resumed") return;
      endLiveRejoinCapture();
    };
    /* This turn's abort token: injected into the ONE /ask fetch through
     * the Consult.requestAsk seam (it owns the wire shape; the injected
     * fetch adds only the signal). */
    var myAbort = new AbortController();
    askAbort = myAbort;
    var askFetch = function (url, options, timeoutMs) {
      options = Object.assign({}, options || {}, { signal: myAbort.signal });
      return fetchWithTimeout(url, options, timeoutMs);
    };
    /* W3-P1: the brain streams tokens server-side, so sentence segments
     * are staged WHILE /ask generates. The client minted the speech id
     * up front, so the segment player can start long-polling /next right
     * now — first audio lands mid-generation (~1-2 s), not at response
     * time. Only live-call conversation turns stream server-side, and
     * only on a brain that advertises it (streaming_ask in
     * /call/context); speech.js needs no change — first:null starts a
     * bare long-poll. When /ask resolves, the response handler does NOT
     * restart an already-polling player for the same id. A rejoin
     * dispatch (S7) is excluded: it keeps the capture ARMED through
     * thinking so the speaker is never cut (PRD-06 D3) — early audio
     * would reach that capture (echo) and end the window, so those
     * turns keep the response-time start. Only a dispatch whose capture
     * is already down may play while generating. */
    if (serverStreamsAsk && inCall && speech.speech_request_id && !keepLiveCapture) {
      earlyAskJob = speech.speech_request_id;
      segmentPlayer.start({ id: speech.speech_request_id, sessionId: sessionId, first: null });
    }
    /* /ask spans the FULL consult turn (up to 60 s engine budget plus
     * model + TTS shaping) — the fixed 90 s policy AND the request
     * shape live in consult.js (Consult.requestAsk, tested in
     * tests/js/consult.test.js). The old inline 30 s aborted the fetch
     * while the server was still working, losing completed answers.
     * The speech identity rides along as an optional, additive field. */
    return window.Consult.requestAsk(askFetch, {
        text: text,
        sessionId: sessionId,
        paneId: selectedPane,
        speech: speech
      })      .then(function (resp) {
        /* S7 race: a resume aborted this ask but the response still
         * landed — a stale answer must never render, own playback or
         * repaint the call (the resumed recording owns it). */
        if (myAbort.signal.aborted) {
          speechCtl.release(speech.speech_request_id);
          return;
        }
        /* PRD-02: the ask resolved (any status counts — the turn's LLM
         * work is done at this point) and the capture socket is still
         * open here, before endRejoin() closes it for the answer. */
        if (liveTiming && liveTiming.askDoneAt == null) {
          liveTiming.askDoneAt = performance.now();
        }
        sendLiveTurnTimingAsk();
        if (resp.status === 503) {
          endRejoin();
          removeThinkingBubble();
          speechCtl.release(speech.speech_request_id);
          showBanner(t("brain.not_configured"));
          return;
        }
        if (!resp.ok) {
          endRejoin();
          removeThinkingBubble();
          speechCtl.release(speech.speech_request_id);
          showBanner(t("brain.ask_failed", { status: resp.status }));
          return;
        }
        return resp.json().then(function (data) {
          if (myAbort.signal.aborted) {
            /* The abort raced the body read: same discard. */
            speechCtl.release(speech.speech_request_id);
            return;
          }
          endRejoin();
          removeThinkingBubble();
          if (data.switch_pane) applyVoiceSwitch(data.switch_pane);
          addTurn("brain", data.answer || t("reader.empty_answer"));
          // A chunk tap may have cancelled this identity while /ask was in
          // flight. Keep its answer, but never revive the retired audio job.
          if (!speech.speech_request_id || speechCtl.activeId() === speech.speech_request_id) {
            /* W3-P1: a speculative player may already be polling this id
             * since ask dispatch — restarting it would reset the segment
             * cursors and double-enqueue segment zero. */
            var alreadyPolling = !!speech.speech_request_id &&
              segmentPlayer.state().id === speech.speech_request_id &&
              !segmentPlayer.state().stopped;
            if (liveTiming && data.speech && typeof data.speech.first_sentence_ms === "number") {
              liveTiming.serverFirstSentenceMs = data.speech.first_sentence_ms;
            }
            if (liveTiming && data.speech && typeof data.speech.first_segment_ms === "number") {
              liveTiming.serverFirstSegmentMs = data.speech.first_segment_ms;
            }
            if (data.speech && data.speech.status === "delivering") {
              /* Protocol-2 streaming turn: the answer arrives as segments
               * through /speech/{id}/next and enters the SAME sequential
               * queue (seq rides each item; onAudioEnded advances the ack).
               * The enqueue below still covers legacy turns AND v1-degraded
               * identified turns (full file with audio_url). */
              if (!alreadyPolling) {
                segmentPlayer.start({ id: speech.speech_request_id, sessionId: sessionId,
                  first: data.audio_url && data.speech.first_seq === 0 ? {
                    seq: 0, audio_url: data.audio_url, is_final: !!data.speech.first_is_final
                  } : null });
              }
              stashLiveTurnTimingAudio();  // PRD-02: playback initiated
            } else if (data.audio_url) {
              if (alreadyPolling) segmentPlayer.stop("response-shape");
              enqueueAudio(data.audio_url, null, speech.speech_request_id);
              stashLiveTurnTimingAudio();  // PRD-02: playback initiated
            } else {
              if (alreadyPolling) segmentPlayer.stop("response-shape");
              speechCtl.release(speech.speech_request_id);
              if (!data.approval) afterAnswer();
            }
          }
          if (data.approval) {
            // A gate opened (PRD §4): enter confirming with the countdown
            // while the spoken echo ("… ¿Se envía?") plays through the
            // normal queue; onAudioEnded re-arms the mic under confirming.
            // S14: the turn's speech id is the EXPLANATION identity — the
            // flow presents it as the receipt only if this client drains
            // the whole playback (noteExplanationPlayed at queue end).
            approvalFlow.open(data.approval, speech.speech_request_id || null);            // UX 2026-09-24: the gate surfaces as the floating popup
            // (visible with the drawer open OR closed — text mode
            // included); the drawer no longer auto-opens, and the pill
            // "Confirmar ▲" still reopens it for the transcript.
            return;
          }
        });
      })
      .catch(function (err) {
        removeThinkingBubble();
        var aborted = !!(err && err.name === "AbortError");
        /* S7: only a real failure closes the rejoin window here — an
         * abort means barge-in (servidor) or a resume (live) already
         * owns the capture. */
        if (!aborted) endRejoin();
        speechCtl.release(speech.speech_request_id);
        if (aborted) {
          /* A deliberate abort (barge-in or an S7 resume killed this
           * turn): silent by design — the recovery that aborted it
           * already owns the call state, and a stale fetch must never
           * repaint it. */
          return;
        }
        if (err && /timeout/.test(String(err.message || err))) {
          showBanner(t("brain.timeout"));
        } else if (navigator.onLine !== false && !pollUnreachable) {
          /* Offline (airplane mode) is already reported by #offline-banner;
           * a second "network error" banner would only repeat it. */
          showBanner(t("brain.network"));
        }
      })
      .then(function () {
        removeThinkingBubble();
        if (askAbort === myAbort) askAbort = null;
        /* S7: while a resumed utterance records, its partials own the
         * strip — this (possibly aborted) ask must not clear them. */
        if (!(liveRejoin && liveRejoin.phase === "resumed")) {
          interimTextEl.textContent = "";
          renderInterimStrip();
        }
        /* W3-P1: the early-audio ask is over — from here the ordinary
         * segment flow owns the mic again (onAudioEnded's re-arm). */
        if (earlyAskJob === speech.speech_request_id) earlyAskJob = null;
        // A barge-in moved the call on (listening/recording): its own
        // recovery owns the mic; this stale finalizer must not restart it.
        if (callState === "thinking") afterAnswer();
      });
  }

  /* ---------------- speech recognition: browser engine (Web Speech) -----
    *
    * ONE recognition lifecycle per listening session, continuous=true.
    * Chrome often never finalizes interim results, so endpointing.js decides:
    * dispatch on isFinal or on a grown silence window (1200ms base up to
    * 2500ms — natural pauses keep one turn); a never-quiet utterance only
    * closes at the announced 10-minute bound.
    * After dispatch the mic stays off through /ask + TTS; onAudioEnded
    * restarts it. onend restarts ONLY while listening, single-flight.
    */

  function teardownRecognition() {
    releaseBrowserGate();
    if (epTick) { clearInterval(epTick); epTick = null; }
    if (recognition) {
      voiceTimelinePush("sr:teardown");
      try { recognition.stop(); } catch (err) { /* already stopped */ }
    }
    listening = false;
  }

  /* Utterance routing: a live gate OWNS the mic — confirming utterances
   * go to /approval/{id}/resolve, never /ask (PRD §5). S13: the routing
   * decision rides the live-context barrier FIRST, so the utterance is
   * decided on the LATEST shared state — the pane another client
   * selected, and a gate it opened after this page booted (recovered
   * with NO playback receipt, S14) — instead of a voice confirm turning
   * into an ordinary /ask that would supersede the shared gate. A
   * client that already holds a live gate keeps it untouched, and a
   * deliberate text-mode ask (no gate) keeps its legacy behavior.
   * B1 fail-closed: when the live shared-context check itself FAILS,
   * the utterance is dropped with an honest notice — never dispatched
   * against a possibly-stale target. The mic resumes normally; the
   * user simply speaks again. */
  function routeUtterance(text, opts) {
    return liveContextBarrier().then(
      function () {
        if (!inCall) return undefined;  // hung up during the barrier: drop it
        if (approvalFlow.routeUtterance(text)) return undefined;
        return ask(text, opts);
      },
      function () {
        showBanner(t("brain.context_failed"));
        return undefined;
      }
    );
  }

  function dispatchUtterance() {
    if (dispatching || !endpointer) return;
    if (callState !== "listening" && callState !== "confirming") return;
    // Read the reason BEFORE finalize() resets the utterance state.
    var why = endpointer.lastFinalizeReason();
    var capCut = why === "cap" || why === "utteranceCap";
    var text = endpointer.finalize();
    if (!text) { endpointer.reset(); return; }
    if (capCut) showBanner(t("voice.turn_cap_cut"));  // a bound close is visible
    voiceTimelinePush("dispatch", why + ", " + text.length + " ch");
    dispatching = true;
    interimTextEl.textContent = "";
    teardownRecognition();
    // ask() owns the transition to "thinking" — setting it here would trip
    // ask()'s re-entrancy guard (callState === "thinking") and silently
    // swallow the dispatch (the 'never dispatched' half of the voice bug).
    // afterAnswer() inside ask's chain cannot restart the mic either (it
    // runs while dispatching is still true, so startBrowserListening's
    // guard blocks it): re-evaluate the resume once the ask is fully done
    // and dispatching is cleared.
    routeUtterance(text).then(function () {
      dispatching = false;
      afterAnswer();
    });
  }

  /* Silent speech gate (Browser engine on Android). While no utterance
   * is pending, a getUserMedia capture + energy VAD watches the mic with
   * no sound; on speech onset the gate releases its stream and Web Speech
   * starts, so the earcon plays once when a turn begins (and when Android
   * ends a session mid-turn), never in an idle loop. The first syllable
   * can be clipped while the recognizer opens. A failed gate falls back
   * to starting recognition directly. */
  var browserGate = null;
  var browserGateVad = null;  // survives gates: keeps the learned floor

  function browserGateNeeded() {
    return IS_ANDROID && !(endpointer && endpointer.hasSpeech()) &&
      !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.Vad);
  }

  function releaseBrowserGate() {
    var gate = browserGate;
    browserGate = null;
    if (!gate) return;
    if (gate.tick) clearInterval(gate.tick);
    if (gate.ctx) { try { gate.ctx.close(); } catch (err) { /* closed */ } }
    if (gate.stream) gate.stream.getTracks().forEach(function (track) { track.stop(); });
  }

  function armBrowserGate() {
    if (browserGate) return;  // single-flight (the 1s watchdog re-enters)
    voiceTimelinePush("gate:arming");
    var gate = browserGate = { stream: null, ctx: null, tick: null };
    navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true }
    }).then(function (stream) {
      if (browserGate !== gate) {  // released while opening
        stream.getTracks().forEach(function (track) { track.stop(); });
        return;
      }
      voiceTimelinePush("gate:open");
      gate.stream = stream;
      var Ctx = window.AudioContext || window.webkitAudioContext;
      gate.ctx = new Ctx();
      var gateAnalyser = gate.ctx.createAnalyser();
      gateAnalyser.fftSize = 4096;
      gate.ctx.createMediaStreamSource(stream).connect(gateAnalyser);
      var buf = new Float32Array(gateAnalyser.fftSize);
      if (!browserGateVad) browserGateVad = window.Vad.createVad();
      else browserGateVad.reset();
      gate.tick = setInterval(function () {
        if (browserGate !== gate) return;
        gateAnalyser.getFloatTimeDomainData(buf);
        var sum = 0;
        for (var i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        if (browserGateVad.push(Math.sqrt(sum / buf.length))) {
          voiceTimelinePush("gate:speech", "floor " + browserGateVad.floor().toFixed(4));
          releaseBrowserGate();     // free the mic for the recognizer
          startBrowserListening(true);
        }
      }, 100);
    }).catch(function (err) {
      if (browserGate !== gate) return;
      voiceTimelinePush("gate:fail", err && err.name ? err.name : "");
      browserGate = null;
      startBrowserListening(true);  // no gate: legacy direct start
    });
  }

  /* Recognizer language = the APP's language (the call's spoken
   * locale), never the OS alone: an English phone recognizing Spanish
   * speech as en-US returns unrelated words. The OS regional variant
   * survives only when it is the same language (es-AR stays es-AR). */
  var RECOGNITION_DEFAULT_REGION = { es: "es-ES", en: "en-US" };

  function recognitionLang() {
    var app = window.I18N && typeof window.I18N.getLocale === "function"
      ? window.I18N.getLocale() : "es";
    var os = String(navigator.language || "");
    var base = os.toLowerCase().split("-")[0];
    if (os && base === app) return os;
    return RECOGNITION_DEFAULT_REGION[app] || "es-ES";
  }

  function startBrowserListening(fromGate) {
    if (textMode || !SR) return;
    if (callState !== "listening" && callState !== "confirming") return;
    if (listening || dispatching) return;
    manualStop = false;
    if (!fromGate && browserGateNeeded()) {
      armBrowserGate();  // banners stay: the watchdog re-enters every 1s
      return;
    }
    hideBanner();
    listeningStartedAt = Date.now();
    // The endpointer SURVIVES recognition session restarts (Chrome ends
    // sessions every few seconds; committed text must carry over). Only a
    // dispatch (finalize), hang-up or new conversation resets it.
    if (!endpointer) endpointer = window.Endpointing.createEndpointer(BROWSER_VOICE_OPTIONS);
    lastInterimRaw = endpointer.text();
    interimTextEl.textContent = lastInterimRaw.length > 120
      ? "…" + lastInterimRaw.slice(-120)
      : (lastInterimRaw || "…");

    recognition = new SR();
    recognition.lang = recognitionLang();
    recognition.interimResults = true;
    recognition.continuous = true;
    srSawResult = false;
    voiceTimelinePush("sr:start", fromGate ? "desde puerta" : "directo");

    recognition.onresult = function (event) {
      if (!endpointer) return;
      var interim = "";
      var finals = "";
      for (var i = event.resultIndex; i < event.results.length; i++) {
        var transcript = event.results[i][0].transcript || "";
        if (event.results[i].isFinal) finals += (finals ? " " : "") + transcript;
        else interim += transcript;
      }
      if (!srSawResult && (interim || finals)) {
        srSawResult = true;
        voiceTimelinePush("sr:first", (interim || finals).length + " ch");
      }
      if (finals) {
        // Finalized chunk (typically flushed when a session ends): COMMIT,
        // never dispatch — Chrome finalizes per phrase, not per utterance;
        // the silence/cap endpointing decides when the utterance is done.
        endpointer.commit(finals);
        voiceTimelinePush("sr:final", finals.length + " ch");
        recRestartDelay = 300;
        recFailures = 0;
      }
      if (interim) endpointer.push(interim);
      lastInterimRaw = (finals ? finals + (interim ? " " : "") : "") + interim;
      pillSub.classList.add("hidden");
      // tail truncation: keep the newest words visible
      var text = endpointer.text();
      interimTextEl.textContent = text.length > 120 ? "…" + text.slice(-120) : (text || "…");
    };

    recognition.onerror = function (event) {
      lastRecError = event.error || "desconocido";
      voiceTimelinePush("sr:error", lastRecError);
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        showBanner(t("voice.blocked"));
        enterTextMode(t("voice.keyboard_fallback"));
        return;
      }
      if (event.error === "aborted") return;
      recFailures += 1;
      if (recFailures > 8) {
        enterTextMode(t("voice.rec_fails"));
      }
      /* no-speech and friends: silent restart with backoff (onend). */
    };

    recognition.onend = function () {
      listening = false;
      voiceTimelinePush("sr:end");
      if (dispatching) return;  // deliberate stop: ask() owns the next transition
      if (epTick) { clearInterval(epTick); epTick = null; }
      var micLive = callState === "listening" || callState === "confirming";
      if (micLive && !manualStop && !textMode) {
        // Mid-turn (an utterance is open): Android ended the session at a
        // short pause. Every ms of gap is lost speech, so reopen at once;
        // the doubling backoff stays for empty/failed sessions. An error
        // loop stays bounded: the silence window dispatches the open
        // utterance and recFailures falls back to text mode.
        var midTurn = !!(endpointer && endpointer.hasSpeech());
        var delay = midTurn ? 0 : recRestartDelay;
        // Self-clear on fire: a stale handle would permanently disarm
        // the 1s mic watchdog (its guard is !recRestartTimer).
        voiceTimelinePush("sr:restart", delay + " ms" + (midTurn ? " (mid-turn)" : ""));
        recRestartTimer = setTimeout(function () {
          recRestartTimer = null;
          startListening();
        }, delay);
        if (!midTurn) recRestartDelay = Math.min(recRestartDelay * 2, 3000);
      } else if (interimTextEl.textContent === "…") {
        interimTextEl.textContent = "";
      }
    };

    try {
      listening = true;
      recognition.start();
      epTick = setInterval(function () {
        if (!endpointer) return;
        if (endpointer.shouldFinalize()) {
          dispatchUtterance();
          return;
        }
        // H2 feedback: if the mic has been up 5s with zero captured chars,
        // say it out loud in the pill.
        var elapsed = Date.now() - listeningStartedAt;
        if (!endpointer.hasSpeech() && elapsed > 5000) {
          pillSub.textContent = t("voice.hearing_hint");
          pillSub.classList.remove("hidden");
        } else if (endpointer.hasSpeech()) {
          pillSub.classList.add("hidden");
        }
      }, 200);
    } catch (err) {
      listening = false;
      // Self-clear on fire: a stale handle would permanently disarm
      // the 1s mic watchdog (its guard is !recRestartTimer).
      voiceTimelinePush("sr:restart", recRestartDelay + " ms (excepción)");
      recRestartTimer = setTimeout(function () {
        recRestartTimer = null;
        startListening();
      }, recRestartDelay);
      recRestartDelay = Math.min(recRestartDelay * 2, 3000);
    }
  }

  function stopBrowserListening() {
    manualStop = true;
    voiceTimelinePush("sr:stop", "manual");
    releaseBrowserGate();
    if (recRestartTimer) { clearTimeout(recRestartTimer); recRestartTimer = null; }
    if (epTick) { clearInterval(epTick); epTick = null; }
    if (recognition) {
      try { recognition.stop(); } catch (err) { /* already stopped */ }
    }
    listening = false;
  }

  /* ---------------- voice engine v2: servidor ----------------
    *
    * getUserMedia (echoCancellation + noiseSuppression) is kept open for the
    * whole call — unlike SpeechRecognition it honors BT headset mics. vad.js
    * bounds each utterance (adaptive noise floor + hysteresis; end on a
    * silence window that grows with the utterance — 1.2s base, 2.5s ceiling);
    * every 45s of ongoing speech a recorder SEGMENT uploads its chunk and a
    * fresh recorder takes over, so long turns are bounded in memory and
    * transport without ever dispatching a partial /ask. Each segment
    * captures webm/opus, POSTs it to /transcribe and the accumulated text
    * enters the same dispatch pipeline as Web Speech (thinking → speak →
    * resume).
    * Between utterances the recorder and the VAD loop are torn down so the
    * mic never hears the agent's own TTS; the stream itself stays live.
    * The drawer strip shows a live level meter from the SAME RMS frames
    * the VAD consumes (FR8) — never simulated text.
    */

  function serverEngineSupported() {
    return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
      typeof window.MediaRecorder !== "undefined" && window.Vad);
  }

  function liveEngineSupported() {
    return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
      typeof window.WebSocket !== "undefined" && window.Vad);
  }

  function frameRms() {
    analyser.getFloatTimeDomainData(vadSampleBuf);
    var sum = 0;
    for (var i = 0; i < vadSampleBuf.length; i++) sum += vadSampleBuf[i] * vadSampleBuf[i];
    return Math.sqrt(sum / vadSampleBuf.length);
  }

  function updateRecMeter(rms) {
    if (!vad) return;
    var floor = vad.floor();
    var ratio = Math.min(1, Math.max(0, (rms - floor) / 0.06));
    var lit = Math.round(ratio * METER_CELLS);
    if (lit === meterLit) return;  // paint only on change
    meterLit = lit;
    var cells = meterCellsEl.children;
    for (var i = 0; i < cells.length; i++) {
      cells[i].className = i < lit ? "lit" : "";
    }
  }

  function updateRecElapsed() {
    if (!utteranceStartedAt) return;
    var s = Math.floor((Date.now() - utteranceStartedAt) / 1000);
    if (s === lastElapsedShown) return;
    lastElapsedShown = s;
    recElapsedEl.textContent = Math.floor(s / 60) + ":" + (s % 60 < 10 ? "0" : "") + (s % 60);
  }

  function pickRecorderMime() {
    var candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
    for (var i = 0; i < candidates.length; i++) {
      if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(candidates[i])) {
        return candidates[i];
      }
    }
    return "";  // let the browser choose
  }

  function releaseServerMic() {
    discardServerTurn();
    releaseVadLoopOnly();
    if (recorder && recorder.state !== "inactive") {
      try { recorder.onstop = null; recorder.stop(); } catch (err) { /* noop */ }
    }
    recorder = null;
    recorderChunks = [];
    analyser = null;
    vad = null;
  }

  function teardownServerCall() {
    stopBargeInMonitor();  // the analyser this monitor reads is going away
    releaseServerMic();
    if (audioContext) {
      try { audioContext.close(); } catch (err) { /* already closed */ }
      audioContext = null;
    }
    if (mediaStream) {
      mediaStream.getTracks().forEach(function (track) { track.stop(); });
      mediaStream = null;
    }
  }

  /* One logical turn may span several recorder SEGMENTS. Every
   * segmentMs of ongoing speech the current recorder is rotated: the
   * finished chunk uploads immediately (memory and each /transcribe stay
   * bounded) and its transcript appends to the turn text IN ORDER — a
   * serial upload queue keeps chunk order deterministic. The turn still
   * dispatches ONCE: only the natural silence (or the absolute utterance
   * bound, announced) ends it, and the accumulated text rides one /ask.
   * A failed segment is disclosed (voice.turn_gap); the dispatch carries
   * what survived instead of pretending the turn is complete. */
  // Each turn owns its queue and cancellation signal. A late recorder or
  // transcription callback must never contribute to a later call.
  var serverTurn = null;

  function discardServerTurn() {
    var old = serverTurn;
    serverTurn = null;
    if (!old) return;
    if (old.finalizing && !old.routed) dispatching = false;
    old.controller.abort();
  }

  function isCurrentServerTurn(turn) {
    return inCall && serverTurn === turn;
  }

  function armRecorder() {
    var mime = pickRecorderMime();
    var chunks = [];
    var rec;
    try {
      rec = mime ? new MediaRecorder(mediaStream, { mimeType: mime })
                 : new MediaRecorder(mediaStream);
    } catch (err) {
      return null;
    }
    rec.ondataavailable = function (event) {
      // Real MediaRecorder emits Blobs (.size); tolerate typed arrays too.
      if (event.data && (event.data.size || event.data.length)) {
        chunks.push(event.data);
      }
    };
    rec.start(250);  // flush chunks regularly; we stop at the boundary
    return { recorder: rec, chunks: chunks };
  }

  /* tolerateEmpty: the segment is one WHOLE phrase (it started at the
   * turn start or at a resume, and silence closed it). An empty transcript
   * there is noise (a cough, a breath before resuming), not a lost stretch
   * of speech, so it never voids the turn. A segment cut by rotation stays
   * strict: an empty one means words went missing. */
  function queueServerSegment(turn, rec, chunks, tolerateEmpty) {
    var capturedMime = rec.mimeType || "";
    // Reserve the queue position BEFORE stop() completes. MediaRecorder
    // events may arrive out of order even though segments were recorded in
    // order; a later segment must never become a partial, early turn.
    var stopped = new Promise(function (resolve) {
      rec.onstop = resolve;
      try { rec.stop(); } catch (err) { resolve(); }
    });
    turn.segmentCount += 1;
    turn.uploads = turn.uploads.then(function () {
      return stopped.then(function () {
        if (!isCurrentServerTurn(turn)) return;
        var blob = new Blob(chunks, { type: capturedMime || "audio/webm" });
        if (blob.size < 1000) {
          turn.hadGap = true;
          return;
        }
        var form = new FormData();
        form.append("audio", blob, "clip.webm");
        return fetchWithTimeout("/transcribe", {
          method: "POST", body: form, signal: turn.controller.signal
        }, 60000).then(function (resp) {
          if (!resp.ok) {
            return resp.json().catch(function () { return {}; }).then(function (data) {
              throw new Error(data && data.detail ? data.detail : ("HTTP " + resp.status));
            });
          }
          return resp.json();
        }).then(function (data) {
          if (!isCurrentServerTurn(turn)) return;
          var text = (data && data.text ? data.text : "").trim();
          if (text) turn.text = turn.text ? turn.text + " " + text : text;
          else if (!tolerateEmpty) turn.hadEmptySegment = true;
        }).catch(function () {
          if (isCurrentServerTurn(turn)) turn.hadGap = true;
        });
      });
    });
    return turn.uploads;
  }

  function rotateServerSegment() {
    if (!serverTurn || !recorder || recorder.state === "inactive") return;
    var next = armRecorder();       // successor FIRST: capture never gaps
    if (!next) return;              // cannot rotate: keep the current recorder
    var closing = recorder;
    var chunks = recorderChunks;
    recorder = next.recorder;
    recorderChunks = next.chunks;
    if (vad) vad.markSegment();
    queueServerSegment(serverTurn, closing, chunks, false);
    serverTurn.wholePhrase = false;  // the next chunk continues a cut phrase
  }

  /* Ends the utterance: the final chunk joins the upload queue, then the
   * accumulated turn text dispatches through the same routing as the
   * browser engine (gate resolve while confirming, else /ask).
   * A silence close first opens the continuation window: a successor
   * recorder keeps capturing while the phrase uploads, and speech inside
   * the window resumes the same turn (resumeServerTurn). A bound-driven
   * close, or a recorder that cannot be armed, dispatches at once. */
  function finishServerUtterance(allowContinuation) {
    if (!serverTurn || !recorder || recorder.state === "inactive") return;
    var turn = serverTurn;
    var closing = recorder;
    var chunks = recorderChunks;
    // Only a SILENCE-closed whole phrase may be empty noise; a cap close
    // stays strict (an empty capped stretch means words went missing).
    var wholePhrase = turn.wholePhrase && !!allowContinuation;
    var next = allowContinuation ? armRecorder() : null;
    if (!next) {
      releaseVadLoopOnly();
      recorder = null;
      recorderChunks = [];
      queueServerSegment(turn, closing, chunks, wholePhrase);
      dispatchServerTurn(turn);
      return;
    }
    recorder = next.recorder;        // successor FIRST: capture never gaps
    recorderChunks = next.chunks;
    queueServerSegment(turn, closing, chunks, wholePhrase);
    turn.wholePhrase = true;
    turn.pendingSince = Date.now();
    if (vad) vad.reset();            // keeps the learned floor
    setCallState("transcribing");
  }

  /* Speech came back inside the continuation window: the successor
   * recorder (live since the close) becomes this turn's next segment. */
  function resumeServerTurn() {
    serverTurn.pendingSince = null;
    if (!utteranceStartedAt) utteranceStartedAt = Date.now();
    setCallState("recording");
  }

  /* The window elapsed in silence: the successor's audio is only the
   * quiet that followed, so it is discarded, never uploaded. */
  function closeServerTurn() {
    var turn = serverTurn;
    turn.pendingSince = null;
    releaseVadLoopOnly();
    var spare = recorder;
    recorder = null;
    recorderChunks = [];
    if (spare && spare.state !== "inactive") {
      try { spare.onstop = null; spare.stop(); } catch (err) { /* noop */ }
    }
    dispatchServerTurn(turn);
  }

  function dispatchServerTurn(turn) {
    if (!isCurrentServerTurn(turn)) return;
    turn.finalizing = true;
    dispatching = true;
    setCallState("transcribing");
    turn.uploads.then(function () {
      if (!isCurrentServerTurn(turn)) return;
      var text = turn.text.trim();
      // A missing stretch can invert the meaning of the surviving words.
      // Never send an incomplete turn to the model or an approval gate.
      if (turn.hadGap || (turn.hadEmptySegment && turn.segmentCount > 1)) {
        dispatching = false;
        showBanner(t("voice.turn_gap"));
        afterAnswer();
        return;
      }
      if (!text) {
        dispatching = false;
        showBanner(t("voice.not_understood"));
        afterAnswer();
        return;
      }
      turn.routed = true;
      routeUtterance(text).then(function () {
        dispatching = false;
        interimTextEl.textContent = "";
        renderInterimStrip();
        // Resume the mic for every state a routed dispatch can leave
        // behind: mid-flight (transcribing/thinking) or already resolved
        // back to listening/confirming without audio. The speaking,
        // paused and idle states own their own resume path.
        if (callState !== "speaking" && callState !== "paused" && callState !== "idle") afterAnswer();
      });
    });
  }

  function releaseVadLoopOnly() {
    if (vadTick) { clearInterval(vadTick); vadTick = null; }
  }

  function startServerListening() {
    if (textMode || dispatching || serverMicBusy) return;
    // Second re-entry barrier: while a recorder is live, arming another
    // one would reset recorderChunks and stack recorders on the stream
    // (empty/corrupt webm at /transcribe). recorder is null between
    // utterances (finishServerUtterance clears it on stop).
    if (recorder && recorder.state === "recording") return;
    if (callState !== "listening" && callState !== "confirming") return;
    if (!serverEngineSupported()) {
      showBanner(t("voice.engine_unavailable"));
      return;
    }
    serverMicBusy = true;
    listeningStartedAt = Date.now();

    var armUtterance = function () {
      if (!vad) vad = window.Vad.createVad(SERVER_VOICE_OPTIONS);
      else vad.reset();
      serverTurn = {
        text: "", uploads: Promise.resolve(), hadGap: false,
        hadEmptySegment: false, segmentCount: 0, finalizing: false,
        routed: false, controller: new AbortController(),
        wholePhrase: true, pendingSince: null
      };
      var armed = armRecorder();
      if (!armed) {
        discardServerTurn();
        serverMicBusy = false;
        showBanner(t("voice.record_failed"));
        return;
      }
      recorder = armed.recorder;
      recorderChunks = armed.chunks;
      releaseVadLoopOnly();
      vadTick = setInterval(function () {
        if (!vad) return;
        var rms = frameRms();
        var speaking = vad.push(rms);
        updateRecMeter(rms);  // FR8: level meter from the live VAD RMS
        if (serverTurn && serverTurn.pendingSince !== null) {
          // Continuation window: resume the same turn, or close it.
          if (speaking) resumeServerTurn();
          else if (Date.now() - serverTurn.pendingSince >= VOICE_CONTINUATION_MS) closeServerTurn();
          return;
        }
        if (callState === "listening" || callState === "confirming") {
          if (speaking || vad.hasSpeech()) {
            if (!utteranceStartedAt) utteranceStartedAt = Date.now();
            setCallState("recording");
          }
        } else if (callState === "recording") {
          updateRecElapsed();  // FR8: elapsed utterance time
        }
        if (vad.shouldFinalize()) {
          // A bound-driven close must be visible: the captured audio is
          // still dispatched (finishServerUtterance never drops it).
          var why = vad.lastFinalizeReason && vad.lastFinalizeReason();
          if (why === "cap" || why === "utteranceCap") {
            showBanner(t("voice.turn_cap_cut"));
          }
          finishServerUtterance(why === "silence");
          return;
        }
        // Segment boundary: rotate the recorder chunk (upload now, keep
        // the words client-side). Transport chunking, never a dispatch.
        if (vad.shouldSegment()) {
          rotateServerSegment();
          return;
        }
        // Parity with the browser engine: 5s of dead mic gets called out.
        var elapsed = Date.now() - listeningStartedAt;
        if (!vad.hasSpeech() && elapsed > 5000) {
          pillSub.textContent = t("voice.hearing_hint");
          pillSub.classList.remove("hidden");
        } else if (vad.hasSpeech()) {
          pillSub.classList.add("hidden");
        }
      }, 100);
      serverMicBusy = false;
    };

    if (mediaStream && audioContext) {
      armUtterance();
      return;
    }
    var openStream = navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true }
    });
    openStream.then(function (stream) {
      mediaStream = stream;  // kept for the whole call
      var Ctx = window.AudioContext || window.webkitAudioContext;
      audioContext = new Ctx();
      var source = audioContext.createMediaStreamSource(stream);
      analyser = audioContext.createAnalyser();
      // 4096 samples (~85ms at 48kHz) cover almost the whole 100ms VAD
      // tick: a short 21ms window could land on a gap between syllables.
      analyser.fftSize = 4096;
      source.connect(analyser);
      vadSampleBuf = new Float32Array(analyser.fftSize);
      armUtterance();
    }).catch(function (err) {
      serverMicBusy = false;
      var name = err && err.name ? err.name : "";
      if (name === "NotAllowedError" || name === "SecurityError") {
        showBanner(t("voice.blocked"));
        enterTextMode(t("voice.keyboard_fallback"));
      } else {
        showBanner(t("voice.mic_failed", { name: name || "error" }));
        if (inCall && callState === "listening") setCallState("paused");
      }
    });
  }

  function stopServerListening() {
    manualStop = true;
    discardServerTurn();
    releaseVadLoopOnly();
    if (recorder && recorder.state !== "inactive") {
      try { recorder.onstop = null; recorder.stop(); } catch (err) { /* noop */ }
    }
    recorder = null;
    recorderChunks = [];
    vad = null;
  }

  /* ---------------- barge-in monitor (hands-free T-05, FR-04/05) -----
   *
   * While the SERVER engine plays an answer in-call, a lightweight VAD
   * monitor keeps reading the SAME analyser the utterance loop uses —
   * but ONLY when the real capture track reports echo cancellation:
   * with AEC the browser strips the agent's own speaker output from
   * the mic signal, so a gate opening is the USER's voice. Without an
   * AEC report the call stays safe half-duplex (mic down during
   * playback). The fake-device test flags prove the plumbing, never
   * physical echo suppression.
   *
   * On speech onset the monitor fires bargeIn() ONCE: pause the player
   * synchronously in the detection tick (within 100 ms of the detected
   * frame), abort the in-flight /ask, cancel the server speech job and
   * flush its queued audio — then recover the mic under micBaseState()
   * so the interrupting utterance is captured (recording follows speech
   * onset through the normal VAD loop). A barge-in NEVER touches the
   * approval flow (S14): gates, cards and the confirming state survive
   * it untouched. */

  var BARGE_IN_TICK_MS = 50;   // detection cadence; the pause budget is 100 ms
  var bargeInTick = null;
  var bargeInVad = null;

  function captureAecEnabled() {
    if (!mediaStream) return false;
    var tracks = mediaStream.getAudioTracks();
    if (!tracks.length) return false;
    try {
      return tracks[0].getSettings().echoCancellation === true;
    } catch (err) {
      return false;
    }
  }

  function startBargeInMonitor() {
    if (bargeInTick) return;   // single monitor across chained segments
    if (!inCall || voiceEngine !== "servidor") return;
    if (!analyser || !captureAecEnabled()) return;
    bargeInVad = window.Vad.createVad();
    bargeInTick = setInterval(bargeInFrame, BARGE_IN_TICK_MS);
  }

  function stopBargeInMonitor() {
    if (bargeInTick) { clearInterval(bargeInTick); bargeInTick = null; }
    bargeInVad = null;
  }

  function bargeInFrame() {
    if (!inCall || !audioBusy || (callState !== "speaking" && callState !== "thinking") || !analyser || !bargeInVad) {
      stopBargeInMonitor();   // playback ended or changed hands: self-disarm
      return;
    }
    if (karaokeCtl.state().plan) {
      // A manual karaoke replay owns the player; its own taps govern it.
      stopBargeInMonitor();
      return;
    }
    var level = frameRms();
    if (bargeInVad.push(level)) bargeIn(level);
  }

  function bargeIn(level) {
    stopBargeInMonitor();               // detection is one-shot
    player.pause();                     // synchronous: same tick as detection
    if (askAbort) askAbort.abort();     // kill the in-flight /ask fetch
    segmentPlayer.stop("barge-in");     // no further /speech/next polls
    var jobId = speechCtl.activeId();
    if (jobId) {
      speechCtl.cancel();               // POST /speech/{id}/cancel
      Speech.purgeQueueById(audioQueue, jobId);
    } else {
      audioQueue.length = 0;            // unidentifiable output: clear all
    }
    audioBusy = false;
    audioFinished = null;
    player.muted = false;
    player.removeAttribute("src");
    player.load();
    hideToast();
    stopBtn.classList.add("hidden");
    // Recover the mic under the gate-aware base state; the ongoing
    // speech enters recording through the normal VAD loop. Ambient
    // announcements stay queued (their records untouched): the user is
    // talking — they drain on the next natural pump.
    setCallState(micBaseState());
    startListening();
    if (vad && recorder && recorder.state === "recording") {
      vad.push(level); // this detection already proves speech, even before the next capture frame.
      utteranceStartedAt = Date.now();
      setCallState("recording");
    }
  }

  /* L53: the live engine's analyser AND AudioWorkletNode only produce
   * anything while the AudioContext is actually running, and Android
   * creates it suspended when it is not inside the tap gesture. Create
   * and resume it in the call-start click (startCall) / every re-arm,
   * then VERIFY the state before declaring the mic armed. Never a
   * silently deaf live call. */
  function primeLiveAudioContext() {
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!audioContext || audioContext.state === "closed") {
      try { audioContext = new Ctx(); } catch (err) { audioContext = null; return null; }
    }
    if (audioContext.state !== "running" && typeof audioContext.resume === "function") {
      try { audioContext.resume(); } catch (err) { /* checked below */ }
    }
    return audioContext;
  }

  function ensureLiveAudioRunning() {
    var ctx = primeLiveAudioContext();
    if (!ctx) return Promise.resolve(false);
    if (ctx.state === "running") return Promise.resolve(true);
    if (typeof ctx.resume !== "function") return Promise.resolve(false);
    return Promise.resolve().then(function () {
      return ctx.resume();
    }).then(function () {
      return ctx.state === "running";
    }).catch(function () {
      return false;
    });
  }

  /* The call's single MediaStreamSource (see liveMediaSource). Created on
   * first use for the CURRENT audioContext + mediaStream; a source that
   * belongs to a previous context/stream is never reused. */
  function ensureLiveMediaSource() {
    if (liveMediaSource &&
        liveMediaSourceCtx === audioContext &&
        liveMediaSourceStream === mediaStream) {
      return liveMediaSource;
    }
    liveMediaSource = audioContext.createMediaStreamSource(mediaStream);
    liveMediaSourceCtx = audioContext;
    liveMediaSourceStream = mediaStream;
    return liveMediaSource;
  }

  /* Detach the current uplink node (AudioWorkletNode or ScriptProcessor)
   * and its pull gain from the graph. The shared source stays alive. */
  function disposeLiveCapture() {
    if (liveWorkletWatch) { clearTimeout(liveWorkletWatch); liveWorkletWatch = null; }
    liveWorkletToken = null;
    var node = liveWorkletNode;
    var gain = liveWorkletGain;
    liveWorkletNode = null;
    liveWorkletGain = null;
    if (node) {
      try { node.onaudioprocess = null; } catch (err) { /* noop */ }
      try { if (node.port) node.port.onmessage = null; } catch (err) { /* noop */ }
      if (liveMediaSource) {
        try { liveMediaSource.disconnect(node); } catch (err) { /* not connected */ }
      }
      try { node.disconnect(); } catch (err) { /* noop */ }
    }
    if (gain) {
      try { gain.disconnect(); } catch (err) { /* noop */ }
    }
  }

  function stopLiveListening() {
    manualStop = true;
    releaseVadLoopOnly();
    clearLiveProbeTimers();  // L59: a probe never outlives its capture
    liveProbe = null;
    liveRejoin = null;  // S7: the rejoin window dies with the capture
    disposeLiveCapture();
    if (liveWs) {
      try {
        liveWs.onopen = null;
        liveWs.onmessage = null;
        liveWs.onerror = null;
        liveWs.onclose = null;
        liveWs.close();
      } catch (err) { /* noop */ }
      liveWs = null;
    }
    if (liveSendBuf) liveSendBuf.clear();
    liveTurn = null;
    liveTracker = null;  // T3: the streaming display state dies with the socket
    interimTextEl.textContent = "";
    renderInterimStrip();
    liveDispatchRouted = false;
    liveMicBusy = false;
    vad = null;
  }

  function teardownLiveCall() {
    stopLiveListening();
    // The call is over (its AudioContext is closed): drop the source.
    liveMediaSource = null;
    liveMediaSourceCtx = null;
    liveMediaSourceStream = null;
  }

  /* S7 (PRD-05/D10, T4): the rejoin primitives. endLiveRejoinCapture
   * closes the window AND the live capture — called when the answer
   * starts (audio, gate or failure) or any playback takes the call,
   * so the mic never hears the agent and the next arm cannot leak this
   * socket (L12). beginLiveRejoin consumes a resume detected inside the
   * window: the in-flight ask is cancelled and the resumed speech
   * records as the continuation of the SAME turn. */
  function endLiveRejoinCapture() {
    liveRejoin = null;
    if (voiceEngine === "live") stopLiveListening();
  }

  function beginLiveRejoin() {
    if (!liveRejoin || liveRejoin.phase !== "watch") return;
    liveRejoin.phase = "resumed";
    if (callState === "thinking" && askAbort) {
      /* Cancel the in-flight ask exactly like barge-in kills a turn
       * (FR-05): the fetch dies, and a response that still lands is
       * discarded by ask's aborted guard. The speech identity is
       * released by ask's own catch — no server cancel is posted from
       * here: during thinking nothing of this turn ever reached the
       * client (nothing can play), and cancelling a job the server may
       * not have minted yet would only surface refusal banners on a
       * normal resume. */
      askAbort.abort();
      var jobId = speechCtl.activeId();
      if (jobId) Speech.purgeQueueById(audioQueue, jobId);
      removeThinkingBubble();
    }
    /* The resumed utterance opens a NEW dispatch cycle: a socket drop
     * from here must surface the lost phrase (B1), and partials must
     * render again (they are gated on !dispatching). */
    liveDispatchRouted = false;
    dispatching = false;
    liveTurn = { onsetAt: Date.now(), speaking: true };
    resetLiveSmartTurnTurn();  // L59: the resumed segment gets its own budget
    liveQuietSince = null;
    if (liveTracker) liveTracker.reset();
    utteranceStartedAt = Date.now();
    setCallState("recording");
    sendLiveStreamControl("start");
  }

  /* L13/D13: server notice reasons are UNTRUSTED tokens — only the known
   * degradation reasons map to their own localized wording; anything else
   * renders the generic safe notice. Raw server strings never reach the
   * UI. A notice is informational only: no engine switch, no call
   * interruption (the engine switch belongs to fallbackToServidor,
   * driven by socket errors alone). live_audio_gap (L16) reuses the
   * existing turn-gap wording: part of the turn could not be
   * transcribed (the stream's bounded buffer dropped audio faster than
   * inference covered it) — please repeat it. Still informational: the
   * call and socket continue. */
  var LIVE_NOTICE_BANNERS = {
    "live_stt_fallback_oom": "voice.live_fallback_oom",
    "live_stt_fallback_model_absent": "voice.live_fallback_model_absent",
    "live_audio_gap": "voice.turn_gap"
  };

  function showLiveSttNotice(reason) {
    var key = typeof reason === "string" &&
      Object.prototype.hasOwnProperty.call(LIVE_NOTICE_BANNERS, reason)
      ? LIVE_NOTICE_BANNERS[reason]
      : "voice.live_fallback_generic";
    showBanner(t(key));
  }

  function fallbackToServidor(noticeKey) {
    if (!inCall) return;
    /* B1: a live dispatch still awaiting its transcript can never
     * complete once the socket is gone — surface the lost phrase
     * (never silently) and release the dispatch guard so the Servidor
     * recorder below can actually arm. A dispatch that already reached
     * routeUtterance completes on its own; afterAnswer() then re-arms
     * the (now Servidor) mic when the answer finishes. */
    var lostLiveUtterance = dispatching && !liveDispatchRouted;
    /* S7: a resume already cancelled the ask and its words live in the
     * recording — the rejoined turn is un-routed exactly like a pending
     * transcript: surface it, never drop it silently. */
    var rejoinRecording = !!(liveRejoin && liveRejoin.phase === "resumed");
    stopLiveListening();
    voiceEngine = "servidor";
    renderVoiceEngine();
    showBanner(t(lostLiveUtterance || rejoinRecording
      ? "voice.stream_utterance_lost"
      : (noticeKey || "voice.stream_fallback")));
    if (lostLiveUtterance || rejoinRecording) dispatching = false;
    if (callState === "listening" || callState === "recording" || callState === "transcribing" || callState === "confirming") {
      setCallState(micBaseState());
      startServerListening();
    }
  }

  /* L53: the live mic could not be opened. Keep the engine as Servidor
   * (so Resume retries with the engine that still works) but do NOT
   * auto-arm it: its own getUserMedia would immediately overwrite the
   * DISTINCT live banner with the generic one. Permission denial keeps
   * the historical Micrófono BLOQUEADO + keyboard semantics. */
  function leaveLiveForServidorPaused() {
    stopLiveListening();
    manualStop = false;  // the call continues; a later live arm may fall back
    voiceEngine = "servidor";
    renderVoiceEngine();
    if (callState !== "idle" && callState !== "paused") setCallState("paused");
  }

  function liveMicFailed(err) {
    liveMicBusy = false;
    var name = err && err.name ? err.name : "";
    leaveLiveForServidorPaused();
    if (name === "NotAllowedError" || name === "SecurityError") {
      showBanner(t("voice.blocked"));
      enterTextMode(t("voice.keyboard_fallback"));
    } else if (name === "NotFoundError" || name === "NotReadableError") {
      showBanner(t("voice.live_mic_not_found"));
    } else {
      showBanner(t("voice.live_mic_failed", { name: name || "error" }));
    }
  }

  /* navigator.mediaDevices itself is missing: no engine can open a mic.
   * A DISTINCT banner (not the socket-fallback wording) and the keyboard,
   * never a live call that would silently hear nothing. */
  function liveMicUnavailable() {
    liveMicBusy = false;
    leaveLiveForServidorPaused();
    showBanner(t("voice.live_mic_unavailable"));
    if (!serverEngineSupported()) enterTextMode(t("voice.no_stt"));
  }

  /* S6 (FR-06): fold one server framing message into the advisory
   * opinion. Untrusted input — only the known shapes change state, and a
   * runtime "unavailable" downgrades to the energy fallback for the rest
   * of the socket (never claims silero it no longer has). */
  /* L59: Smart Turn probe timers/state are per utterance. A new socket
   * starts from the OFF capability and zero budget; a new utterance resets
   * only the counters, so the negotiated capability survives the call. */
  function clearLiveProbeTimers() {
    if (liveProbeTimer) { clearTimeout(liveProbeTimer); liveProbeTimer = null; }
    if (liveProbeRetryTimer) { clearTimeout(liveProbeRetryTimer); liveProbeRetryTimer = null; }
  }

  function resetLiveSmartTurnTurn() {
    clearLiveProbeTimers();
    liveProbe = null;
    liveProbeCount = 0;
    liveExtendMs = 0;
    liveSmartTurnDiag = liveSmartTurn ? "idle" : "off";
  }

  function resetLiveVadOpinion() {
    liveVadOpinion = { engine: null, reason: null, speech: false, at: 0 };
    liveQuietSince = null;
    clearLiveProbeTimers();
    liveSmartTurn = false;
    liveServerTurns = false;
    resetLiveSmartTurnTurn();
  }

  function onLiveVadMessage(data) {
    if (data.type === "vad_status") {
      liveVadOpinion = {
        engine: data.engine === "silero" ? "silero" : "energy",
        reason: typeof data.reason === "string" ? data.reason : null,
        speech: false,
        at: Date.now()
      };
      /* The capability is the server's measured truth: only an explicit
       * true enables the probe. Anything else keeps today's path. */
      liveSmartTurn = data.smart_turn === true;
      liveSmartTurnDiag = liveSmartTurn ? "ready" : "off";
      liveServerTurns = data.server_turns === true;
      voiceTimelinePush("vad:" + liveVadOpinion.engine, "");
      return;
    }
    if (liveVadOpinion.engine !== "silero") return;
    if (data.event === "speech_start" || (data.event === "heartbeat" && data.speech === true)) {
      liveVadOpinion.speech = true;
      liveVadOpinion.at = Date.now();
    } else if (data.event === "speech_end") {
      liveVadOpinion.speech = false;
      liveVadOpinion.at = Date.now();
    } else if (data.event === "unavailable") {
      liveVadOpinion = { engine: "energy", reason: "runtime_failed", speech: false, at: Date.now() };
      /* The framer died: the server stopped owning turns — the energy
       * gate (start/stop/transcribe) is the owner again. */
      liveServerTurns = false;
      voiceTimelinePush("vad:energy", "runtime");
    }
  }

  /* True when an energy SILENCE close should wait for Silero (D3: never
   * cut the speaker). Never when the energy VAD is still loud (nothing
   * to defer; the cap must reach shouldFinalize), past the hold bound,
   * or near the pathological utterance cap (FR-07 passes through). */
  function sileroDefersClose() {
    if (liveVadOpinion.engine !== "silero" || !liveVadOpinion.speech) return false;
    var now = Date.now();
    if (now - liveVadOpinion.at > SILERO_OPINION_FRESH_MS) return false;
    if (liveQuietSince === null || now - liveQuietSince >= SILERO_HOLD_MAX_MS) return false;
    if (liveTurn && liveTurn.onsetAt && now - liveTurn.onsetAt >= VOICE_UTTERANCE_CAP_MS - SILERO_HOLD_MAX_MS) {
      return false;
    }
    return true;
  }

  function liveVadDiagValue() {
    var o = liveVadOpinion;
    if (o.engine === "silero") {
      return t("diag.vad_silero") + (liveWs ? "" : " " + t("diag.vad_last_call"));
    }
    if (o.engine === "energy") {
      var why = {
        silero_vad_no_runtime: "diag.vad_reason_runtime",
        silero_vad_model_missing: "diag.vad_reason_model",
        silero_vad_load_failed: "diag.vad_reason_load",
        runtime_failed: "diag.vad_reason_failed"
      }[o.reason];
      return t("diag.vad_energy") + (why ? " — " + t(why) : "") + (liveWs ? "" : " " + t("diag.vad_last_call"));
    }
    if (liveWs) return t("diag.vad_negotiating");
    return voiceEngine === "live" ? t("diag.vad_energy") : "—";
  }

  /* T3 (PRD-04): utterance gating for the server-side partial loop —
   * "start" at VAD onset, "stop" at the silence close. Both are advisory
   * controls on the same socket; a dead socket swallows them silently
   * (the server's own session state is per-connection). */
  function sendLiveStreamControl(action) {
    if (!liveWs || liveWs.readyState !== WebSocket.OPEN) return;
    try { liveWs.send(JSON.stringify({ type: "stream", action: action })); }
    catch (err) { /* socket died mid-send */ }
  }

  /* PRD-02: report this live turn's latency stages as numbers-only JSON
   * on the live socket (same policy as the diag line — no text, no
   * audio). TWO reports, forced by the S7 lifecycle: the capture socket
   * is CLOSED before answer audio may play (echo), so the ask-resolution
   * report ("ask": close -> dispatch -> ask resolved) goes out on the
   * still-open socket, while the playback-initiated report ("audio":
   * ask -> first playback, close -> first playback) is STASHED and
   * delivered when the next live socket opens (the re-arm after the
   * answer — deferred delivery, timestamps measured at the right
   * moments). Stages a turn never reached report -1. */
  function liveTimingDelta(from, to) {
    return (from != null && to != null) ? Math.round(to - from) : -1;
  }

  function sendLiveTurnTimingAsk() {
    if (!liveTiming || liveTiming.askSent) return;
    liveTiming.askSent = true;
    if (!liveWs || liveWs.readyState !== WebSocket.OPEN) return;
    try {
      liveWs.send(JSON.stringify({
        type: "turn_timing",
        reason: "ask",
        close_dispatch_ms: liveTimingDelta(liveTiming.closeAt, liveTiming.dispatchedAt),
        dispatch_ask_ms: liveTimingDelta(liveTiming.dispatchedAt, liveTiming.askDoneAt),
        ask_audio_ms: -1,
        total_ms: liveTimingDelta(liveTiming.closeAt, liveTiming.askDoneAt)
      }));
    } catch (err) { /* socket died mid-send */ }
  }

  function stashLiveTurnTimingAudio() {
    if (!liveTiming || liveTiming.audioSent) return;
    liveTiming.audioSent = true;
    var at = performance.now();
    liveTiming.pending = {
      reason: "audio",
      ask_audio_ms: liveTimingDelta(liveTiming.askDoneAt, at),
      total_ms: liveTimingDelta(liveTiming.closeAt, at),
      /* W3-P1 (PRD-02/FR-07): the brain's own first-sentence and
       * first-segment times for this turn (ms from turn start) ride the
       * playback report so the streaming improvement against the
       * baseline is measurable. Older brains never set them: -1. */
      first_sentence_ms: (liveTiming.serverFirstSentenceMs != null)
        ? liveTiming.serverFirstSentenceMs : -1,
      first_segment_ms: (liveTiming.serverFirstSegmentMs != null)
        ? liveTiming.serverFirstSegmentMs : -1
    };
  }

  /* Delivered on the NEXT live socket (see the lifecycle note above). */
  function flushLiveTurnTiming() {
    if (!liveTiming || !liveTiming.pending) return;
    var report = liveTiming.pending;
    liveTiming.pending = null;
    try {
      liveWs.send(JSON.stringify(Object.assign({ type: "turn_timing" }, report)));
    } catch (err) { /* socket died mid-send */ }
  }

  /* A1 (PRD-03 FR-03): while the socket is OPEN, ws.bufferedAmount is
   * the backpressure signal. Above the bound the frame routes through
   * the bounded buffer (drop oldest, keep ~2 s) instead of another
   * unbounded ws.send; once the socket drains below the bound, queued
   * frames flush before the live frame so ordering holds. */
  function sendLiveFrame(frame) {
    if (!liveWs || liveWs.readyState !== WebSocket.OPEN ||
        (window.StreamUplink && window.StreamUplink.shouldBuffer(liveWs.bufferedAmount))) {
      if (liveSendBuf) liveSendBuf.push(frame);
      return;
    }
    if (liveSendBuf && liveSendBuf.length() > 0) {
      var queued = liveSendBuf.flush();
      for (var i = 0; i < queued.length; i++) {
        try { liveWs.send(queued[i]); liveFramesSent += 1; } catch (err) { liveSendFails += 1; break; }
      }
    }
    try { liveWs.send(frame); liveFramesSent += 1; } catch (err) { liveSendFails += 1; /* socket died mid-send */ }
  }

  function startLiveListening() {
    if (textMode || dispatching || liveMicBusy) return;
    if (callState !== "listening" && callState !== "confirming") return;
    /* L53: navigator.mediaDevices missing is a DISTINCT failure from a
     * permission/hardware error and from an engine-capability miss. */
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      liveMicUnavailable();
      return;
    }
    if (!liveEngineSupported()) {
      showBanner(t("voice.live_missing"));
      fallbackToServidor();
      return;
    }
    liveMicBusy = true;
    listeningStartedAt = Date.now();
    /* Fresh call: the gesture already ran in startCall. Re-arm/engine
     * switch: resume here (a running context is a no-op). */
    primeLiveAudioContext();

    var protocol = location.protocol === "https:" ? "wss:" : "ws:";
    var wsUrl = protocol + "//" + location.host + "/call/stream";
    var ws = null;
    try {
      ws = new WebSocket(wsUrl);
      ws.binaryType = "arraybuffer";
    } catch (err) {
      liveMicBusy = false;
      fallbackToServidor();
      return;
    }
    liveWs = ws;
    resetLiveVadOpinion();  // S6: a new socket negotiates its own framing
    liveSendBuf = window.StreamUplink ? new window.StreamUplink.BoundedSendBuffer({ maxFrames: 20 }) : null;
    liveFramesPosted = 0;
    liveFramesSent = 0;
    liveSendFails = 0;
    liveMaxRms = 0;
    liveLastDiagAt = 0;
    liveCaptureMode = "";
    liveCaptureReason = "";

    ws.onopen = function () {
      var token = "";
      try { token = localStorage.getItem("herdr_brain_device_token") || ""; } catch (e) {}
      /* D8 (T3): publish the app locale with the auth message — the
       * socket forces the transcription language to it. Same accessor
       * the navegador engine uses for its recognition language. */
      var locale = "es";
      try {
        if (window.I18N && typeof window.I18N.getLocale === "function") {
          locale = window.I18N.getLocale() || "es";
        }
      } catch (e) { /* keep the default */ }
      try {
        /* S6: opt into server-side Silero framing. Servers that predate
         * it ignore the field and never send vad messages — the energy
         * endpointer then runs exactly as before. */
        ws.send(JSON.stringify({ type: "auth", token: token, locale: locale, vad: true }));
      } catch (e) {
        fallbackToServidor();
        return;
      }
      /* PRD-02: deliver a stashed playback-timing report from the
       * previous turn — its socket was closed before the answer audio
       * could play (S7 echo rule), so this re-arm carries it. */
      flushLiveTurnTiming();
      if (liveSendBuf && liveSendBuf.length() > 0) {
        var flushed = liveSendBuf.flush();
        for (var f = 0; f < flushed.length; f++) {
          try { ws.send(flushed[f]); } catch (e) { break; }
        }
      }
    };

    ws.onerror = function () {
      fallbackToServidor();
    };

    ws.onclose = function () {
      if (inCall && voiceEngine === "live" && !manualStop) {
        fallbackToServidor();
      }
    };

    ws.onmessage = function (ev) {
      var data;
      try { data = JSON.parse(ev.data); } catch (e) { return; }
      if (data && data.type === "turn_probe_result") {
        /* L59 extender-only: an advisory verdict for a probe we sent. It
         * never dispatches on its own; the energy endpointer still owns
         * the close (an `incomplete` may only DEFER it). */
        handleTurnProbeResult(data);
        return;
      }
      if (data && data.type === "error") {
        /* A2: the engine backend failed closed (D9) — never leave the
         * call stuck in transcribing; recover exactly like a socket
         * failure (notice + Servidor fallback). */
        fallbackToServidor("voice.stream_error");
        return;
      }
      if (data && (data.type === "vad_status" || data.type === "vad")) {
        onLiveVadMessage(data);  // S6: advisory framing, never a dispatch
        return;
      }
      if (data && data.type === "notice") {
        /* L13: the live model degraded (D13) — a visible localized
         * banner only; the engine, the socket and the call continue
         * untouched. */
        showLiveSttNotice(data.reason);
        return;
      }
      if (data && data.type === "partial") {
        /* T3 (PRD-04/S5): live partial text while speaking — display
         * only. A partial NEVER dispatches /ask (AC4) and is ignored
         * while a dispatch is routing (a late partial must not repaint
         * the strip the transcript already closed). */
        if (liveTracker && !dispatching &&
            (callState === "recording" || callState === "listening" || callState === "confirming")) {
          interimTextEl.textContent = liveTracker.onPartial(data.text);
          renderInterimStrip();
        }
        return;
      }
      if (data && data.type === "final") {
        /* T3 (PRD-04/FR-02/FR-04): a stable, locally-agreed prefix.
         * Display-level only — the turn-end transcript message stays the
         * ONE dispatch source, so finals join the voice turn path exactly
         * once (never per final). */
        if (liveTracker && !dispatching &&
            (callState === "recording" || callState === "listening" || callState === "confirming")) {
          interimTextEl.textContent = liveTracker.onFinal(data.text);
          renderInterimStrip();
        }
        return;
      }
      if (data && data.type === "transcript") {
        var text = (data.text || "").trim();
        /* PRD-02 in server_turns mode: the server's close arrives WITH
         * the transcript — anchor the timing record here (dispatch and
         * ask markers follow in ask()). */
        if (liveServerTurns) liveTiming = { closeAt: performance.now() };
        /* T3: the turn is over — drop the streaming display state so a
         * late message of the finished utterance can never bleed into
         * the next one. */
        if (liveTracker) liveTracker.reset();
        /* S7 (PRD-05/D10): transcripts of a rejoined turn.
         * While the resumed speech is STILL RECORDING (phase
         * "resumed"), a transcript is an earlier segment of the SAME
         * turn — accumulate it, never dispatch. At the resumed close
         * (routed: an earlier segment already dispatched), the
         * transcript merges into the WHOLE utterance and dispatches
         * exactly once; a fresh turn's transcript just dispatches, and
         * a later resume joins onto its text. */
        if (liveRejoin && liveRejoin.phase === "resumed" && liveRejoin.text) {
          if (liveRejoin.routed || liveRejoin.text.segmentOne !== null) {
            liveRejoin.text.rejoin(text);
          } else {
            liveRejoin.text.holdSegmentOne(text);
          }
          return;  // still recording the resumed speech
        }
        if (liveRejoin && liveRejoin.text &&
            (liveRejoin.routed || liveRejoin.text.segmentOne !== null)) {
          text = liveRejoin.text.rejoin(text);  // the resumed close: the WHOLE utterance
        } else if (liveRejoin && liveRejoin.text) {
          liveRejoin.text.base(text);
        }
        if (text) {
          liveDispatchRouted = true;  // B1: this utterance completed
          /* S7: when an earlier segment of this turn already dispatched
           * (its ask was cancelled by the resume), the whole text
           * REPLACES that segment's user bubble — one turn, no stack. */
          var replaceTurn = !!(liveRejoin && liveRejoin.routed);
          if (liveRejoin) liveRejoin.routed = true;
          routeUtterance(text, { liveRejoin: true, replaceUserTurn: replaceTurn }).then(function () {
            /* S7: when a resume already cancelled this ask, the resumed
             * recording owns the call — this stale completion must not
             * clear its strip or re-arm anything. */
            if (liveRejoin && liveRejoin.phase === "resumed") return;
            dispatching = false;
            interimTextEl.textContent = "";
            renderInterimStrip();
            if (callState === "transcribing") {
              /* No ask ever ran for this transcript (context barrier
               * failed or a gate consumed the text): close the rejoin
               * watch before re-arming, or the next arm leaks this
               * still-open socket (L12). */
              stopLiveListening();
            }
            if (callState !== "speaking" && callState !== "paused" && callState !== "idle") afterAnswer();
          });
        } else {
          endLiveRejoinCapture();  // S7: the window dies with this failed turn
          dispatching = false;
          showBanner(t("voice.not_understood"));
          afterAnswer();
        }
      }
    };

    /* L53 health: a worklet can load and connect yet post nothing (the
     * Android 3,200-bytes-per-10-s class). Where an actual worklet
     * exists, ~1 s of an OPEN socket with zero new frames re-arms the
     * ScriptProcessor path and records WHY in the diag. */
    function scheduleLiveWorkletHealth(source) {
      if (liveWorkletWatch) { clearTimeout(liveWorkletWatch); liveWorkletWatch = null; }
      var token = {};
      var baseline = liveFramesPosted;
      var checks = 0;
      liveWorkletToken = token;
      var tick = function () {
        liveWorkletWatch = null;
        if (liveWorkletToken !== token) return;
        if (!liveWs || liveWs !== ws || !inCall || voiceEngine !== "live") return;
        /* A 100 ms worklet should deliver ~10 frames per second. The
         * device defect left ~2 frames in TEN seconds, so "not even a
         * few frames" is the signal, not a strict zero. */
        if (liveFramesPosted - baseline >= 3) return;
        if (liveWs.readyState !== WebSocket.OPEN) {
          // The socket may still be connecting; a deaf worklet is only
          // provable once the uplink exists. Bounded retry.
          checks += 1;
          if (checks <= 4) liveWorkletWatch = setTimeout(tick, 1000);
          return;
        }
        liveWorkletToken = null;
        liveCaptureReason = "worklet_no_frames";
        try { setupLiveScriptProcessor(source); } catch (err) { /* keep worklet */ }
      };
      liveWorkletWatch = setTimeout(tick, 1000);
    }

    var armLiveUtterance = function () {
      /* RC1: the live engine's own window — NOT SERVER_VOICE_OPTIONS
       * (the 3.2 s Navegador workaround; see LIVE_VOICE_OPTIONS above). */
      if (!vad) vad = window.Vad.createVad(LIVE_VOICE_OPTIONS);
      else vad.reset();
      liveTurn = { onsetAt: null, speaking: false };
      resetLiveSmartTurnTurn();  // L59: fresh probe budget for this utterance
      liveTracker = window.StreamUplink && window.StreamUplink.LiveTranscriptTracker
        ? new window.StreamUplink.LiveTranscriptTracker()
        : null;

      if (audioContext && mediaStream) {
        var source = null;
        try {
          disposeLiveCapture();  // a re-arm never stacks a second uplink node
          // The call's ONE source — shared with the analyser, never a new one.
          source = ensureLiveMediaSource();
          if (audioContext.audioWorklet && typeof AudioWorkletNode !== "undefined") {
            /* L53: stamp the worklet with the build app.js was served
             * with. It is loaded by URL (never referenced by the index),
             * so a bare URL could be served cache-first from an older
             * build; the stamp makes a stale processor impossible. */
            var workletUrl = "/stream-worklet.js?v=" + encodeURIComponent(servedBuild);
            audioContext.audioWorklet.addModule(workletUrl).then(function () {
              if (!liveWs || liveWs !== ws) return;  // the arm was torn down while loading
              disposeLiveCapture();
              var workletNode = new AudioWorkletNode(audioContext, "stream-audio-processor");
              // Standard pull guarantee: worklet -> zero-gain -> destination
              // (silent; the processor writes no output).
              var pullGain = audioContext.createGain();
              pullGain.gain.value = 0;
              liveWorkletNode = workletNode;
              liveWorkletGain = pullGain;
              source.connect(workletNode);
              workletNode.connect(pullGain);
              pullGain.connect(audioContext.destination);
              workletNode.port.onmessage = function (event) {
                liveCaptureMode = "worklet";
                liveFramesPosted += 1;
                sendLiveFrame(event.data);
              };
              scheduleLiveWorkletHealth(source);
            }).catch(function () {
              if (!liveWs || liveWs !== ws) return;
              liveCaptureReason = "worklet_load_failed";
              setupLiveScriptProcessor(source);
            });
          } else {
            liveCaptureReason = "no_audioworklet";
            setupLiveScriptProcessor(source);
          }
        } catch (e) {
          if (source) {
            liveCaptureReason = "worklet_setup_failed";
            try { setupLiveScriptProcessor(source); } catch (err) { /* no capture */ }
          }
        }
      }

      releaseVadLoopOnly();
      vadTick = setInterval(function () {
        if (!vad) return;
        var rms = frameRms();
        if (rms > liveMaxRms) liveMaxRms = rms;
        var speaking = vad.push(rms);
        /* L59 D3 safety net: while a probe waits, remember whether the user
         * resumed speaking. A `complete` verdict must not cut that speech
         * (the detector's real-audio false-complete rate is 16.1%). */
        if (liveProbe && liveProbe.pending && liveProbe.spoke !== true) {
          var floor = vad.floor ? vad.floor() : 0;
          if (rms > Math.max(0.008, floor * 2.5)) liveProbe.spoke = true;
        }
        updateRecMeter(rms);
        /* Level-only uplink diagnostics: every ~2 s while the live
         * engine owns the mic, tell the server whether the graph is
         * actually running, how many frames the capture produced vs
         * sent, which capture path is live and how loud the analyser
         * heard the mic (numbers/tokens only — never audio or text). */
        if (liveWs && liveWs.readyState === WebSocket.OPEN &&
            voiceEngine === "live") {
          var diagNow = Date.now();
          if (diagNow - liveLastDiagAt >= 2000) {
            liveLastDiagAt = diagNow;
            try {
              var diagPayload = window.StreamUplink &&
                window.StreamUplink.buildDiag
                ? window.StreamUplink.buildDiag({
                  mode: liveCaptureMode || "none",
                  posted: liveFramesPosted,
                  sent: liveFramesSent,
                  queued: liveSendBuf ? liveSendBuf.length() : 0,
                  buffered: liveWs ? liveWs.bufferedAmount : -1,
                  fails: liveSendFails,
                  maxrms: Math.round(liveMaxRms * 100000) / 100000,
                  ctx: audioContext ? audioContext.state : "none",
                  build: servedBuild,
                  reason: liveCaptureReason,
                  state: callState,
                  st: liveSmartTurnDiag,
                  ext: Math.round(liveExtendMs),
                  probes: liveProbeCount
                })
                : {
                  type: "diag",
                  mode: liveCaptureMode || "none",
                  posted: liveFramesPosted,
                  sent: liveFramesSent,
                  buffered: liveWs ? liveWs.bufferedAmount : -1,
                  fails: liveSendFails,
                  maxrms: Math.round(liveMaxRms * 100000) / 100000,
                  ctx: audioContext ? audioContext.state : "none",
                  build: servedBuild,
                  reason: liveCaptureReason,
                  state: callState,
                  st: liveSmartTurnDiag,
                  ext: Math.round(liveExtendMs),
                  probes: liveProbeCount
                };
              liveWs.send(JSON.stringify(diagPayload));
            } catch (e) { /* socket dying */ }
            liveMaxRms = 0;
          }
        }
        /* S6: energy quiet streak, the clock Silero's bounded hold runs
         * against (only meaningful once an utterance is open). */
        if (speaking) liveQuietSince = null;
        else if (liveQuietSince === null && vad.hasSpeech()) liveQuietSince = Date.now();
        /* S7 (PRD-05/D10): between the turn close and the answer start,
         * resumed speech rejoins the SAME turn. Any audio starting while
         * the window is open ENDS it — speech during playback is
         * barge-in (PRD-07, milestone 2) and the capture must be down
         * before the mic can hear the answer (echo; no verified AEC,
         * D4). */
        if (liveRejoin && callState === "speaking") {
          endLiveRejoinCapture();
          return;
        }
        if (liveRejoin && liveRejoin.phase === "watch" && speaking &&
            (callState === "transcribing" || callState === "thinking")) {
          beginLiveRejoin();
          return;
        }
        if (callState === "listening" || callState === "confirming") {
          if (speaking || vad.hasSpeech()) {
            if (!utteranceStartedAt) utteranceStartedAt = Date.now();
            if (!liveTurn.onsetAt) {
              liveTurn.onsetAt = Date.now();
              /* T3 (PRD-04/S5): speech onset opens the server-side
               * partial loop — partials run WHILE SPEAKING; idle silence
               * and the agent's playback never reach the GPU. A fresh
               * utterance also resets the display tracker. With
               * server_turns the framer already opened the turn at the
               * NEURAL onset — strictly earlier than this gate. */
              if (liveTracker) liveTracker.reset();
              if (!liveServerTurns) sendLiveStreamControl("start");
            }
            setCallState("recording");
          }
        } else if (callState === "recording") {
          updateRecElapsed();
        }
        /* S6 (D3): Silero may only DEFER the silence close — shouldFinalize
         * latches, so it is simply not consulted while the bounded hold
         * stands. With server_turns the server owns the close entirely:
         * this gate only feeds the rec meter and the cap. */
        if (!liveServerTurns && !sileroDefersClose() && vad.shouldFinalize()) {
          var why = vad.lastFinalizeReason && vad.lastFinalizeReason();
          /* L59: a bounded Smart Turn probe may DEFER this close. It can
           * never shorten the turn: `complete` proceeds, `incomplete`
           * waits (bounded), and any cap-driven close bypasses it. */
          if (maybeProbeBeforeClose(why)) return;
          if (why === "cap" || why === "utteranceCap") {
            showBanner(t("voice.turn_cap_cut"));
          }
          finishLiveUtterance();
          return;
        }
        // S7: the dead-mic hint belongs to a listening window only — the
        // armed tick now also runs through transcribing/thinking, where
        // the strip already shows the call state.
        var elapsed = Date.now() - listeningStartedAt;
        if ((callState === "listening" || callState === "confirming") &&
            !vad.hasSpeech() && elapsed > 5000) {
          pillSub.textContent = t("voice.hearing_hint");
          pillSub.classList.remove("hidden");
        } else if (vad.hasSpeech()) {
          pillSub.classList.add("hidden");
        }
      }, 100);
      liveMicBusy = false;
    };

    /* L59: extender-only Smart Turn probe. Called only when the energy VAD
     * is about to finalize (a cap close never reaches it). Returns true when
     * a probe is in flight and the close must wait for the advisory. */
    function liveProbeBudgetLeft() {
      if (!liveSmartTurn) return false;
      if (liveProbeCount >= SMART_TURN_PROBE_LIMIT) return false;
      if (liveExtendMs >= SMART_TURN_EXTEND_BUDGET_MS) return false;
      if (liveTurn && liveTurn.onsetAt &&
          (Date.now() - liveTurn.onsetAt) >=
            VOICE_UTTERANCE_CAP_MS - SMART_TURN_EXTEND_BUDGET_MS) {
        return false;
      }
      return true;
    }

    function maybeProbeBeforeClose(why) {
      if (why === "cap" || why === "utteranceCap") return false;  // FR-07
      if (!liveProbeBudgetLeft()) return false;
      if (liveProbe && liveProbe.pending) return true;  // already waiting
      return sendTurnProbe();
    }

    function sendTurnProbe() {
      if (!liveSmartTurn || !liveWs || liveWs.readyState !== WebSocket.OPEN) {
        return false;
      }
      var now = Date.now();
      if (liveProbe && liveProbe.pending) return true;
      if (liveProbeCount >= SMART_TURN_PROBE_LIMIT) return false;
      if (liveExtendMs >= SMART_TURN_EXTEND_BUDGET_MS) return false;
      liveProbeCount += 1;
      liveProbe = { pending: true, sentAt: now, spoke: false };
      liveSmartTurnDiag = "probe";
      var durationMs = liveTurn && liveTurn.onsetAt
        ? Math.max(1, now - liveTurn.onsetAt) : 1000;
      try {
        liveWs.send(JSON.stringify({
          type: "turn_probe",
          duration_ms: durationMs,
          pre_roll_ms: 500
        }));
      } catch (e) {
        liveProbe = null;
        liveProbeCount -= 1;
        return false;
      }
      if (liveProbeTimer) clearTimeout(liveProbeTimer);
      liveProbeTimer = setTimeout(function () {
        liveProbeTimer = null;
        if (!liveProbe || !liveProbe.pending) return;
        liveProbe = null;
        liveSmartTurnDiag = "timeout";
        finishLiveUtterance();  // a silent server closes exactly as today
      }, SMART_TURN_PROBE_TIMEOUT_MS);
      return true;
    }

    function deferLiveClose(reasonToken) {
      /* `incomplete` (or resumed speech during the probe): keep recording,
       * clear the latched energy close so resumed speech reopens normally,
       * and re-probe after a short bounded retry. The utterance onset is
       * NEVER moved, so the eventual transcribe still carries the whole
       * turn from the ring. */
      liveProbe = null;
      liveSmartTurnDiag = reasonToken || "deferred";
      if (vad) vad.reset();  // keeps the learned floor
      liveQuietSince = null;
      if (!liveProbeBudgetLeft()) {
        liveSmartTurnDiag = "exhausted";
        finishLiveUtterance();
        return;
      }
      if (liveProbeRetryTimer) clearTimeout(liveProbeRetryTimer);
      liveProbeRetryTimer = setTimeout(function () {
        liveProbeRetryTimer = null;
        if (vad && vad.hasSpeech()) return;  // the user resumed; VAD owns the close
        if (!sendTurnProbe()) {
          liveSmartTurnDiag = "exhausted";
          finishLiveUtterance();
        }
      }, SMART_TURN_RETRY_MS);
    }

    function handleTurnProbeResult(data) {
      if (!liveProbe || !liveProbe.pending) return;  // stale/unsolicited
      if (liveProbeTimer) { clearTimeout(liveProbeTimer); liveProbeTimer = null; }
      var spokeDuringProbe = liveProbe.spoke === true;
      var elapsed = Math.max(0, Date.now() - liveProbe.sentAt);
      liveExtendMs += elapsed;
      liveProbe = null;
      var verdict = data && data.verdict;
      if (verdict === "incomplete") {
        deferLiveClose("deferred");
        return;
      }
      if (verdict === "unavailable") {
        /* The detector cannot answer: stop spending round-trips for the
         * rest of this socket and close exactly as today. */
        liveSmartTurn = false;
        liveSmartTurnDiag = "unavail";
        finishLiveUtterance();
        return;
      }
      /* EXTENDER-ONLY: `complete` never shortens — but if the user resumed
       * while the probe was in flight, closing now would cut the speaker. */
      if (spokeDuringProbe) {
        deferLiveClose("resumed");
        return;
      }
      liveSmartTurnDiag = "complete";
      finishLiveUtterance();
    }

    function finishLiveUtterance() {
      clearLiveProbeTimers();
      liveProbe = null;
      /* S7 (PRD-05/D10): the VAD loop STAYS ARMED — between this close
       * and the answer start (transcribing + thinking) resumed speech
       * rejoins the turn. The finalize latch clears so pushes live
       * again; the loop tears down with the socket (stopLiveListening),
       * when the answer starts (endLiveRejoinCapture), or at the next
       * onset (beginLiveRejoin flips the watch into recording). A close
       * of a RESUMED segment keeps its accumulator and routed flag: the
       * whole rejoined turn is still in flight, and a further resume
       * while it transcribes rejoins too. */
      if (vad) vad.reset();
      liveQuietSince = null;
      var prevRejoin = liveRejoin && liveRejoin.phase === "resumed" ? liveRejoin : null;
      liveRejoin = {
        phase: "watch",
        routed: prevRejoin ? prevRejoin.routed : false,
        text: prevRejoin ? prevRejoin.text :
          (window.StreamUplink && window.StreamUplink.LiveRejoinText
            ? new window.StreamUplink.LiveRejoinText()
            : null)
      };
      setCallState("transcribing");
      dispatching = true;
      liveDispatchRouted = false;  // B1: awaiting the transcript again
      var durationMs = liveTurn && liveTurn.onsetAt ? (Date.now() - liveTurn.onsetAt) : 1000;
      if (liveWs && liveWs.readyState === WebSocket.OPEN) {
        /* PRD-02: a fresh timing record per close — the rejoined
         * re-dispatch of a resumed turn re-anchors here. (server_turns
         * mode: the close anchor moves to the transcript arrival.) */
        if (!liveServerTurns) liveTiming = { closeAt: performance.now() };
        /* T3: stop the partial loop BEFORE the turn-end transcribe —
         * the server serializes both behind its one-inference lock and
         * drops whatever the last pass was still computing. */
        if (!liveServerTurns) {
          sendLiveStreamControl("stop");
          liveWs.send(JSON.stringify({
            type: "transcribe",
            duration_ms: durationMs,
            pre_roll_ms: 500
          }));
        }
      } else {
        fallbackToServidor();
      }
    }

    function setupLiveScriptProcessor(source) {
      try {
        disposeLiveCapture();  // drop a half-built worklet path before falling back
        var sp = audioContext.createScriptProcessor(4096, 1, 1);
        liveWorkletNode = sp;
        source.connect(sp);
        sp.connect(audioContext.destination);
        sp.onaudioprocess = function (e) {
          var float32 = e.inputBuffer.getChannelData(0);
          if (window.StreamUplink) {
            liveCaptureMode = "script";
            liveFramesPosted += 1;
            var pcm16 = window.StreamUplink.downsampleTo16kPCM16(float32, audioContext.sampleRate);
            if (pcm16 && pcm16.buffer) sendLiveFrame(pcm16.buffer);
          }
        };
      } catch (err) { /* noop */ }
    }

    if (mediaStream && audioContext) {
      /* Every re-arm resumes and VERIFIES the shared context before the
       * capture is declared armed (L53: Android can suspend it between
       * utterances). A context that cannot run falls back to Servidor
       * with its own banner, never a silently deaf live call. */
      ensureLiveAudioRunning().then(function (running) {
        if (!running) {
          if (inCall && voiceEngine === "live") {
            fallbackToServidor("voice.live_audio_suspended");
          } else {
            liveMicBusy = false;
          }
          return;
        }
        if (!inCall || voiceEngine !== "live") { liveMicBusy = false; return; }
        armLiveUtterance();
      });
      return;
    }
    navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true }
    }).then(function (stream) {
      mediaStream = stream;
      var tracks = stream.getAudioTracks ? stream.getAudioTracks() : [];
      if (tracks && tracks.length > 0) {
        tracks[0].onended = function () {
          showBanner(t("voice.input_lost"));
          fallbackToServidor();
        };
      }
      primeLiveAudioContext();
      if (!audioContext) {
        liveMicBusy = false;
        leaveLiveForServidorPaused();
        showBanner(t("voice.live_audio_suspended"));
        return;
      }
      // ONE source per call: the analyser and every uplink arm share it.
      var source = ensureLiveMediaSource();
      analyser = audioContext.createAnalyser();
      analyser.fftSize = 4096;
      source.connect(analyser);
      vadSampleBuf = new Float32Array(analyser.fftSize);
      ensureLiveAudioRunning().then(function (running) {
        if (!running) {
          if (inCall && voiceEngine === "live") {
            fallbackToServidor("voice.live_audio_suspended");
          } else {
            liveMicBusy = false;
          }
          return;
        }
        if (!inCall || voiceEngine !== "live") { liveMicBusy = false; return; }
        armLiveUtterance();
      });
    }).catch(function (err) {
      liveMicFailed(err);
    });
  }

  /* Engine dispatch: one name pair, both engines. */
  function startListening() {
    // The "No te oigo" 5s hint must judge the CURRENT listening window:
    // refresh the timestamp on every start attempt (a failed dispatch can
    // resume through here while the old window's timestamp lingers).
    listeningStartedAt = Date.now();
    if (voiceEngine === "servidor") startServerListening();
    else if (voiceEngine === "live") startLiveListening();
    else startBrowserListening();
  }

  function stopListening() {
    if (voiceEngine === "servidor") stopServerListening();
    else if (voiceEngine === "live") stopLiveListening();
    else stopBrowserListening();
  }

  /* ---------------- call button / pause / voice engine toggle ------------- */

  /* POST the call-start (or resume) record for the live engine's D1
   * refusal (B4): resolves with the response only when the brain
   * accepted it (2xx), null when it did not, and mirrors the resume ->
   * fresh-start chain. Servidor and Navegador never use this: they keep
   * the fire-and-forget chain in beginCall. */
  function liveStartProbe(resumeCallId) {
    var attempt = function (url) {
      return readFetch(url, { method: "POST" }).then(function (resp) {
        return resp && resp.ok ? resp : null;
      });
    };
    if (!resumeCallId) return attempt("/call/start");
    return attempt("/calls/" + encodeURIComponent(resumeCallId) + "/resume")
      .catch(function () { return null; })
      .then(function (resp) {
        return resp || attempt("/call/start");
      });
  }

  function startCall(resumeCallId) {
    if (voiceEngine === "live") {
      /* L53: the AudioContext must be created/resumed inside THIS tap —
       * liveStartProbe is async, so beginCall (and the old getUserMedia
       * context creation) lands outside the gesture window and Android
       * leaves the graph suspended. Prime it now; close it only if the
       * brain refuses the call (D1). */
      primeLiveAudioContext();
      var discardPrimedContext = function () {
        if (mediaStream || !audioContext) return;
        try { audioContext.close(); } catch (err) { /* already closed */ }
        audioContext = null;
      };
      /* S3/D1 (B4): a live call nobody would hear must never start. The
       * brain must first accept the call record — a network error or a
       * non-2xx on POST /call/start refuses the call with a visible
       * notice instead of a silently deaf call. */
      liveStartProbe(resumeCallId).then(function (resp) {
        /* L11: the probe already opened the record (fresh, resumed, or
         * resumed-then-fresh after a refused resume) — pass the flag so
         * beginCall never POSTs a second record that would linger as an
         * interrupted orphan in the history. */
        if (resp) beginCall(resumeCallId, true);
        else {
          discardPrimedContext();
          showBanner(t("voice.stream_unreachable"));
        }
      }).catch(function () {
        discardPrimedContext();
        showBanner(t("voice.stream_unreachable"));
      });
      return;
    }
    beginCall(resumeCallId);
  }

  function beginCall(resumeCallId, startAlreadySent) {
    interruptedFromReload = false;
    clearCallIntent();
    /* Call-scoped live state resets (B2): a previous call's deliberate
     * stop must never suppress this call's socket fallback, and a
     * dispatch stranded by a dropped call must never disarm the mic. */
    manualStop = false;
    dispatching = false;
    liveRejoin = null;  // S7: a stranded rejoin window never crosses calls
    inCall = true;
    callStartedAt = Date.now();
    voiceTimeline.length = 0;  // fresh timeline per call (PRD-02 scope)
    markCallIntent();
    /* Per-call history (S6/S7): the server opens the record and tags
     * every turn of THIS call with it. Best-effort — a failed start
     * must never block the call itself. A RESUMED call reopens the
     * previous record instead (POST /calls/{id}/resume) so new turns
     * append to it and the agent context reloads from its turns; a
     * failed resume falls back to a fresh call rather than blocking. */
    if (!startAlreadySent) {
      var startUrl = resumeCallId
        ? "/calls/" + encodeURIComponent(resumeCallId) + "/resume"
        : "/call/start";
      readFetch(startUrl, { method: "POST" })
        .catch(function () {
          if (!resumeCallId) return null;
          return readFetch("/call/start", { method: "POST" });
        })
        .catch(function () { /* history is best-effort */ });
    }
    startCallTimer();
    requestWakeLock();
    openEvents();  // user gesture: unlocks autoplay for announcements
    // T7: a gate recovered at boot still owns the mic — the call enters
    // confirming (pill "Confirmar ▲", utterances -> gate resolve), not
    // plain listening. The mic arms synchronously; S13 freshness for a
    // gate opened LATER by the other client is guaranteed at utterance
    // routing (routeUtterance runs the live-context barrier).
    setCallState(micBaseState());
    startListening();
    openDrawer();  // AC1: the drawer auto-opens on call start
  }

  function endCall() {
    inCall = false;
    removeThinkingBubble();
    approvalFlow.cancel();  // hang up drops any live gate silently
    renderApprovalCard();   // ...and its card with it, immediately
    closeDrawer();  // AC4: drawer closes on hang up
    stopListening();
    teardownServerCall();  // release the getUserMedia stream + AudioContext
    teardownLiveCall();
    if (endpointer) endpointer.reset();  // no stale partial in the next call
    stopAudio();
    hideToast();
    stopCallTimer();
    releaseWakeLock();
    clearCallIntent();
    /* Close the per-call record (duration, turn count). Best-effort:
     * a brain restart already closed it as interrupted server-side. */
    readFetch("/call/end", { method: "POST" }).catch(function () { /* history is best-effort */ });
    resetInterimContent();
    setCallState("idle");  // pill disappears; idle is pill-free (FR12)
  }

  callBtn.addEventListener("click", function () {
    if (longPressFired) { longPressFired = false; return; }  // diag opened: swallow
    if (inCall) {
      voiceTimelinePush("call_end", "hang-up");
      endCall();
    }
    else startCall();
  });

  var callTestStreamBtn = $("call-test-stream");
  if (callTestStreamBtn) {
    callTestStreamBtn.addEventListener("click", function () {
      if (!inCall) {
        startCall();
      }
      showToast(t("call.test_stream_toast"), 3000);
      setTimeout(function () {
        ask(t("call.test_stream_prompt"));
      }, 300);
    });
  }

  /* "Volver a una llamada anterior": one ACTIVE call at a time — a live
   * call hangs up first, then the chosen record reopens server-side
   * (turns reseed the agent context) and the mic starts on it. */
  function resumeCall(callId) {
    if (inCall) {
      voiceTimelinePush("call_end", "resume");
      endCall();
    }
    startCall(callId);
  }

  /* "Nueva llamada" from the drawer head (2026-11-17): ONE gesture = hang
   * up (the record closes in the history), wipe the agent session context
   * (the POST /reset that used to live on #conv-new — this button is its
   * ONLY trigger since the header ✚ dedup) and dial a FRESH call.
   * startCall runs synchronously inside the tap so the live AudioContext
   * primes within the gesture window (L53); the reset lands while the new
   * mic arms. */
  callNewBtn.addEventListener("click", function () {
    if (!inCall) return;  // drawer-scoped: only meaningful mid-call
    voiceTimelinePush("call_end", "new");
    endCall();  // closes the record (POST /call/end) + full teardown
    conv.textContent = "";  // fresh call, clean chat
    updateGhost();
    hideBanner();
    fetch("/reset", withDeviceAuth({
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ session_id: sessionId })
    })).then(function (resp) {
      if (resp.ok) showToast(t("call.new_started"), 4000);
      else maybeOfferPairing(resp);
    }).catch(function () {
      showBanner(t("call.new_failed"));
    });
    startCall();  // fresh record — no resume id
  });

  pauseBtn.addEventListener("click", function () {
    if (callState === "listening" || callState === "recording" || callState === "confirming") {
      stopListening();
      setCallState("paused");
    } else if (callState === "paused") {
      setCallState(micBaseState());  // a live gate resumes under confirming
      startListening();
    }
  });

  function renderVoiceEngine() {
    if (voiceEngine === "servidor") {
      voiceEngineBtn.textContent = t("settings.voice_server");
      voiceEngineBtn.title = t("settings.voice_server_title");
    } else if (voiceEngine === "navegador") {
      voiceEngineBtn.textContent = t("settings.voice_browser");
      voiceEngineBtn.title = t("settings.voice_browser_title");
    } else {
      voiceEngineBtn.textContent = t("settings.voice_live");
      voiceEngineBtn.title = t("settings.voice_live_title");
    }
    renderInterimStrip();
  }

  voiceEngineBtn.addEventListener("click", function () {
    var next;
    if (voiceEngine === "servidor") next = "navegador";
    else if (voiceEngine === "navegador") next = "live";
    else next = "servidor";

    if (next === "navegador" && !SR) {
      next = "live";
    }
    if (next === "live" && !liveEngineSupported()) {
      next = "servidor";
    }
    if (next === "servidor" && !serverEngineSupported()) {
      showBanner(t("voice.server_missing"));
      return;
    }
    voiceEngine = next;
    localStorage.setItem(VOICE_KEY, voiceEngine);
    renderVoiceEngine();
    hideBanner();
    resetInterimContent();
    if (inCall) {
      // Switch live: tear the running engine down and boot the new one.
      stopListening();
      teardownServerCall();
      teardownRecognition();
      teardownLiveCall();
      if (callState === "recording" || callState === "transcribing") {
        dispatching = false;  // abandon the in-flight utterance cleanly
        setCallState(micBaseState());
      }
      if (callState === "listening" || callState === "confirming" || callState === "paused") {
        setCallState(micBaseState());
        startListening();
      }
    }
  });

  /* ---------------- text fallback (also desktop testing) ---------------- */

  fallbackForm.addEventListener("submit", function (event) {
    event.preventDefault();
    var text = textInput.value.trim();
    if (!text) return;
    textInput.value = "";
    ask(text);
  });

  function initSpeech() {
    if (!SR && !serverEngineSupported() && !liveEngineSupported()) {
      pauseBtn.classList.add("hidden");
      fallbackForm.classList.remove("hidden");
      enterTextMode(t("voice.no_stt"));
    } else if (!SR && voiceEngine === "navegador") {
      // Web Speech missing (e.g. desktop Firefox): servidor is the fallback.
      voiceEngine = "servidor";
      localStorage.setItem(VOICE_KEY, voiceEngine);
    }
    renderVoiceEngine();
  }

  /* ------------- cambiar modelo (sheet action row, F7d S2) -------------
   * A second action in the conversation sheet's row, built from JS so
   * index.html stays byte-stable: it is offered only while the
   * EFFECTIVE pane's harness has a verified picker command (the same
   * table the server gates voice switches on). The tap sends that
   * command through the plain reply path — the user's own keyboard
   * surface, no gate — and the picker card appears by itself when the
   * pane blocks on it; answering stays the guarded dialog path.
   * F7d fix: harnesses whose picker leaves the pane IDLE (opencode's
   * floating modal) never block, so the card would never appear. The
   * modal poll below watches /view?pane_id=…&modal=1 — the structured
   * read regardless of status — and holds the payload so the card
   * renders exactly like the blocked-path card. */
  var convModelBtn = document.createElement("button");
  convModelBtn.type = "button";
  convModelBtn.id = "conv-model";
  convModelBtn.textContent = window.Dialogs && window.Dialogs.modelSwitchOffer
    ? (window.Dialogs.modelSwitchOffer("claude") || {}).label || "Cambiar modelo"
    : "Cambiar modelo";
  convModelBtn.classList.add("hidden");
  if (convNewBtn.parentNode) {
    convNewBtn.parentNode.insertBefore(convModelBtn, convNewBtn.nextSibling);
    /* The two sheet actions stack vertically like the list rows; the
     * .cs-actions row keeps its own padding and borders. */
    convNewBtn.parentNode.style.display = "grid";
    convNewBtn.parentNode.style.gap = "8px";
  }

  /* The HELD modal payload (F7d fix): renderPending paints the picker
   * card from it for as long as the pane stays idle with the picker
   * open. One hold at a time; dropped on block, on a consumed answer
   * or when another pane takes the view. */
  var modalCard = null;

  /* The pane the held modal card renders for (F7d fix): the keys-area
   * wrapper's visibility input, so renderPermission cannot hide the
   * picker card an idle pane just painted. */
  var modalKeysPane = null;

  function dropModalCard(paneId) {
    if (modalCard && (!paneId || modalCard.pane === paneId)) modalCard = null;
  }

  var modelSwitchPoll = window.Dialogs && window.Dialogs.createModelSwitchPoller
    ? window.Dialogs.createModelSwitchPoller({
        fetchView: function (paneId) {
          return readFetch(window.Dialogs.modalViewUrl(paneId))
            .then(function (resp) {
              if (!resp.ok) throw new Error("HTTP " + resp.status);
              return resp.json();
            });
        },
        onStructured: function (payload) {
          var paneId = payload && payload.status && payload.status.pane_id;
          if (!paneId || !payload.structured) return;
          modalCard = { pane: paneId, payload: payload };
          /* Paint now instead of waiting a poll beat: the picker is on
           * screen, the pane idle. */
          renderPending(lastView);
        },
        onNone: function () {
          showToast(window.Dialogs.modelSwitchNoneToast(), 4000);
        },
      })
    : null;

  function refreshModelSwitchOffer() {
    if (!convModelBtn || !convModelBtn.parentNode) return;
    var entry = herdEntry(lastEffectivePane || selectedPane);
    var offer = entry && window.Dialogs && window.Dialogs.modelSwitchOffer
      ? window.Dialogs.modelSwitchOffer(entry.agent)
      : null;
    convModelBtn.classList.toggle("hidden", !offer);
  }

  convModelBtn.addEventListener("click", function () {
    var entry = herdEntry(lastEffectivePane || selectedPane);
    var offer = entry && window.Dialogs && window.Dialogs.modelSwitchOffer
      ? window.Dialogs.modelSwitchOffer(entry.agent)
      : null;
    if (!entry || !offer) {
      showToast(window.Dialogs && window.Dialogs.modelSwitchNoneToast
        ? window.Dialogs.modelSwitchNoneToast() : "", 4000);
      return;
    }
    var paneId = entry.pane_id;
    var payload = window.Dialogs.modelSwitchPayload(paneId, offer.command);
    closeConvSheet();
    fetch("/pane/reply", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })).then(function (resp) {
      if (resp.ok) {
        showToast(window.Dialogs.modelSwitchOpenedToast(agentDisplayName(entry)), 4000);
        /* F7d fix: the pane may stay idle with the picker open —
         * watch the modal read until the structured card appears. */
        if (modelSwitchPoll) modelSwitchPoll.start(paneId);
        return null;
      }
      maybeOfferPairing(resp);
      /* PN-05 S2: no failure is swallowed — the switch answers with the
       * same honesty as a failed reply (the seam above): the 403 keeps
       * its pairing offer AND names the lock, every other status toasts
       * its real detail. */
      return resp.json().then(
        function (body) { return body && body.detail; },
        function () { return null; }
      ).then(function (detail) {
        showToast(
          resp.status === 403
            ? t("reply.fail_locked")
            : t("reply.fail", { detail: typeof detail === "string" ? detail : "error " + resp.status }),
          6000
        );
      });
    }).catch(function () {
      showToast(t("reply.fail_offline"), 6000);
    });
  });

  /* ---------------- new conversation (sheet action row) ----------------
   * Header ✚ dedup (2026-11-19): ONE new-session entry — this row now
   * OPENS the launch sheet (the old #new-open ✚ left the header as
   * its duplicate). openNewSheet closes the conversation sheet itself
   * (one sheet band, never stacked). The mid-call reset/fresh-call
   * flow lives on #call-new in the drawer head. */

  convNewBtn.addEventListener("click", openNewSheet);

  /* ---------------- Nueva sesión sheet (parity-f7c S1) ----------------
   * Opened from the conversation sheet's "＋ Nueva conversación" (the
   * header ✚ left as its duplicate, 2026-11-19): harness from the
   * server's CLOSED list, folder from the operator's roots + live
   * recents, optional title/task — then POST /session/new, which runs
   * the SAME create_session the voice gate replays. The task text
   * rides the composer's destructive second tap; the launchers.toml
   * rows appear as shortcuts posting the unchanged /operator/launch
   * (the dock's arm/send semantics, reused — never duplicated). */

  /* @new-session-pure-start */
  function newSessionModel() {
    /* Folder list building: roots (label or basename fallback) plus
     * recents (basename labels), malformed rows dropped, recents that
     * repeat a root or each other kept once. Pure data shaping — the
     * server re-validates everything at launch. */
    function folderChoices(roots, recents) {
      function basename(p) {
        var parts = String(p).split("/");
        return parts[parts.length - 1] || String(p);
      }
      var rootRows = [];
      var rootPaths = {};
      var validRoots = Array.isArray(roots) ? roots : [];
      for (var i = 0; i < validRoots.length; i++) {
        var row = validRoots[i];
        if (!row || typeof row !== "object") continue;
        if (typeof row.path !== "string" || !row.path) continue;
        var label = typeof row.label === "string" && row.label ? row.label : basename(row.path);
        rootPaths[row.path] = true;
        rootRows.push({ path: row.path, label: label, kind: "root" });
      }
      var recentRows = [];
      var seen = {};
      var validRecents = Array.isArray(recents) ? recents : [];
      for (var j = 0; j < validRecents.length; j++) {
        var entry = validRecents[j];
        if (!entry || typeof entry !== "object") continue;
        var cwd = entry.cwd;
        if (typeof cwd !== "string" || !cwd) continue;
        if (rootPaths[cwd] || seen[cwd]) continue;
        seen[cwd] = true;
        recentRows.push({ path: cwd, label: basename(cwd), kind: "recent" });
      }
      return { roots: rootRows, recents: recentRows };
    }

    /* Space rows (parity-f7c S1b, L11): EVERY workspace the server
     * listed — including the ones with no live pane. The server
     * derived each cwd from the space's own panes; a space without a
     * known cwd, or one outside the roots, is still LISTED, only
     * unpickable (pickability is this sheet's concern, the launch
     * gate stays the server's cwd-inside-roots check). */
    function spaceRows(spaces) {
      var rows = [];
      var valid = Array.isArray(spaces) ? spaces : [];
      for (var i = 0; i < valid.length; i++) {
        var row = valid[i];
        if (!row || typeof row !== "object") continue;
        var id = row.workspace_id;
        if (typeof id !== "string" || !id) continue;
        var label = typeof row.label === "string" && row.label ? row.label : id;
        var cwd = typeof row.cwd === "string" && row.cwd ? row.cwd : null;
        var reason = "";
        if (!cwd) reason = "cwd_unknown";
        else if (row.inside_roots !== true) reason = "outside_roots";
        rows.push({
          workspace_id: id,
          label: label,
          cwd: cwd,
          pickable: !reason,
          reason: reason,
          kind: "space",
        });
      }
      return rows;
    }

    /* The Launch button gate: a harness AND a cwd are required; with no
     * roots configured nothing can launch (the server refuses too —
     * this gate only keeps the button honest). */
    function formState(state) {
      state = state || {};
      var configured = state.rootsConfigured !== false;
      return {
        launchable: configured &&
          !!state.harness &&
          typeof state.cwd === "string" && !!state.cwd,
      };
    }

    /* Destructive guard wiring: the analyzer decides, this only shapes
     * the verdict. A missing analyzer NEVER blocks a launch (the
     * server stays the authority); a match demands the second tap. */
    function taskGuard(taskText, isDestructiveInput) {
      var text = typeof taskText === "string" ? taskText.trim() : "";
      if (!text || typeof isDestructiveInput !== "function") {
        return { confirm: false };
      }
      var match = isDestructiveInput(text);
      return match ? { confirm: true, match: match } : { confirm: false };
    }

    /* One client-minted request id per LAUNCH OPERATION (S2, doc 03
     * §4): the server registers it after every refusal passed and
     * replays the cached response to a repeat, so a double-tap or a
     * duplicated send of the same tap yields ONE tab. PN-17 S1 closes
     * the old gap — a network-failed tap used to mint a NEW id on the
     * next tap, so a retry could open a second tab: the hold in
     * launchRequestId below now rides the SAME id until the outcome is
     * known. Minting itself stays exactly as it was; the uuid rides
     * crypto.randomUUID when the context offers it and falls back to an
     * ns-<time>-<rand> shape otherwise. */
    function mintRequestId(uuidFn, nowMs, random) {
      try {
        var id = typeof uuidFn === "function" ? uuidFn() : null;
        if (typeof id === "string" && id) return id;
      } catch (err) { /* non-secure context or absent crypto */ }
      return "ns-" + (nowMs || 0).toString(36) + "-" + (random || 0).toString(36).slice(2, 10);
    }

    /* S4 (doc 14): a repeat of the SAME resume operation rides the
     * SAME request id — a lost response or a second tap while the
     * first is still in flight must reach the server's receipt, not
     * mint a second launch. A successful resume, a closed sheet or a
     * different session row makes the next tap a NEW explicit
     * operation with a fresh id (minted exactly like a launch tap).
     * `retry` is the held { session_id, request_id } of the last
     * unfinished attempt; anything malformed mints fresh. */
    function resumeRequestId(retry, sessionId, uuidFn, nowMs, random) {
      if (retry && retry.session_id === sessionId &&
          typeof retry.request_id === "string" && retry.request_id) {
        return { request_id: retry.request_id, retry: retry, reused: true };
      }
      var id = mintRequestId(uuidFn, nowMs, random);
      return {
        request_id: id,
        retry: { session_id: sessionId, request_id: id },
        reused: false,
      };
    }

    /* PN-17 S1: a retried LAUNCH is one tab. The "Nueva sesión" tap
     * decides the id exactly like a resume tap (S4): a retry of the
     * SAME launch — same harness, folder, workspace, title and task —
     * rides the SAME request id until the outcome is known, so a lost
     * answer or an in-flight repeat reaches the server's receipt
     * instead of opening a second tab. Any changed launch input mints
     * fresh (a new explicit launch) and a malformed hold never freezes
     * an id. The five compared fields are the exact body values the
     * tap sends. */
    function launchRequestId(retry, launch, uuidFn, nowMs, random) {
      if (retry && launch && sameLaunchForm(retry.launch, launch) &&
          typeof retry.request_id === "string" && retry.request_id) {
        return { request_id: retry.request_id, retry: retry, reused: true };
      }
      var id = mintRequestId(uuidFn, nowMs, random);
      return {
        request_id: id,
        retry: { launch: launch, request_id: id },
        reused: false,
      };
    }

    /* Exact equality on the five launch inputs; a missing field and an
     * empty one differ, so a malformed hold can never fake a match. */
    function sameLaunchForm(a, b) {
      var keys = ["harness", "cwd", "workspace_id", "title", "task"];
      for (var i = 0; i < keys.length; i++) {
        if ((a && a[keys[i]]) !== (b && b[keys[i]])) return false;
      }
      return true;
    }

    /* Resume display rows (parity-f7c S3): the server already filtered
     * to in-root, resumable conversations and masked the titles; this
     * only shapes what renders — malformed entries are dropped, the
     * label prefers the (masked) title and falls back to the folder
     * name plus a short id so every row stays recognizable. */
    function resumeRows(sessions) {
      var rows = [];
      var valid = Array.isArray(sessions) ? sessions : [];
      for (var i = 0; i < valid.length; i++) {
        var row = valid[i];
        if (!row || typeof row !== "object") continue;
        var sid = row.session_id;
        if (typeof sid !== "string" || !sid) continue;
        var title = typeof row.title === "string" ? row.title.trim() : "";
        var cwd = typeof row.cwd === "string" ? row.cwd : "";
        var parts = cwd.split("/").filter(Boolean);
        var base = parts[parts.length - 1] || cwd;
        rows.push({
          session_id: sid,
          label: title || (base ? base + " · " + sid.slice(0, 8) : sid),
          cwd: cwd,
        });
      }
      return rows;
    }

    return {
      folderChoices: folderChoices,
      spaceRows: spaceRows,
      formState: formState,
      taskGuard: taskGuard,
      mintRequestId: mintRequestId,
      resumeRequestId: resumeRequestId,
      launchRequestId: launchRequestId,
      resumeRows: resumeRows,
    };
  }
  /* @new-session-pure-end */

  var newSheetEl = $("new-sheet");
  var newBackdropEl = $("new-backdrop");
  var newCloseBtn = $("new-close");
  var newHarnessSel = $("new-harness");
  var newFoldersEl = $("new-folders");
  var newTitleInput = $("new-title");
  var newTaskInput = $("new-task");
  var newLaunchBtn = $("new-launch");
  var newLaunchersEl = $("new-launchers");
  var newRootsEmptyEl = $("new-roots-empty");
  var newResumeHarnessSel = $("new-resume-harness");
  var newResumeListEl = $("new-resume-list");
  var newSheetOpen = false;
  var newSessionState = {
    harness: "", cwd: "", workspaceId: "", rootsConfigured: false, resumeHarness: "",
  };
  /* S4: the held { session_id, request_id } of the last UNFINISHED
   * resume attempt. A same-operation retry (lost response, re-tap in
   * flight) reuses it so the server's receipt answers instead of a
   * second launch; success, a sheet close or another row retires it. */
  var newResumeRetry = null;
  /* PN-17 S1: the held { launch, request_id } of the last UNFINISHED
   * launch attempt (the same shape a resume holds, keyed by the five
   * launch inputs). A same-launch retry rides its id; a confirmed
   * answer — success or refusal — or a sheet close retires it. */
  var newLaunchRetry = null;
  var newArmedLaunchers = {};
  var NEW_ARM_TIMEOUT_MS = 3000;
  var nsModel = newSessionModel();

  function setNewSheet(open) {
    newBackdropEl.classList.toggle("open", open);
    newSheetEl.classList.toggle("open", open);
    if (open) newSheetEl.removeAttribute("inert");
    else newSheetEl.setAttribute("inert", "");
  }

  function openNewSheet() {
    if (newSheetOpen) return;
    /* S8: the conversation sheet opened us over its OWN history entry,
     * so that entry is handed over — hide the sheet without its own
     * history.back() and replace the entry in place. A pending
     * history.back() here used to race this sheet's pushState: the
     * traversal's popstate landed after the push and closed the sheet
     * that had JUST opened. Same entry-reuse shape openPendingSheet
     * uses when it takes over Ajustes. */
    var handedOver = false;
    if (convSheetOpen) {
      convSheetOpen = false;
      setConvSheet(false);
      /* Closing the sheet retires the modal watch (F7d): the user
       * walked away from the flow that started it. */
      if (modelSwitchPoll) modelSwitchPoll.cancel();
      if (history.state && history.state.herdrConvSheet) {
        try {
          history.replaceState({ herdrNewSheet: true }, "");
          handedOver = true;
        } catch (err) { /* non-http origins */ }
      }
    }
    newSheetOpen = true;
    setNewSheet(true);
    refreshNewSheet();
    if (!handedOver) {
      try { history.pushState({ herdrNewSheet: true }, ""); } catch (err) { /* non-http */ }
    }
    try { newCloseBtn.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  function closeNewSheet() {
    if (!newSheetOpen) return;
    newSheetOpen = false;
    setNewSheet(false);
    /* A closed sheet ends any resume operation: the next open+tap is a
     * NEW explicit operation with a fresh request id (S4). The launch
     * hold retires the same way (PN-17 S1): starting over mints fresh. */
    newResumeRetry = null;
    newLaunchRetry = null;
    /* PN-06, fail-closed: a closed sheet retires a pending launch
     * confirmation with it — the task context it showed is gone. */
    var sheetConfirmCard = confirmCardFor();
    if (sheetConfirmCard) sheetConfirmCard.closePendingWhere("newtask:");
    if (history.state && history.state.herdrNewSheet) history.back();  // pop our entry
    /* The ✚ opener left the header (2026-11-19): focus returns to the
     * conversation-sheet opener — the sheet's surviving entry point. */
    try { panePicker.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
  }

  newCloseBtn.addEventListener("click", closeNewSheet);
  newBackdropEl.addEventListener("click", closeNewSheet);

  function updateNewLaunchGate() {
    newLaunchBtn.disabled = !nsModel.formState(newSessionState).launchable;
  }

  function showNewRootsEmpty(show) {
    newRootsEmptyEl.classList.toggle("hidden", !show);
  }

  /* The sheet answers to the operator LOOKING at it: every open
   * refetches roots + spaces + recents + harnesses (one round-trip)
   * and the launcher rows (the same /operator/config the dock reads).
   * The resume picker rides /sessions/recent's enabled-harness list. */
  function refreshNewSheet() {
    readFetch("/session/roots")
      .then(function (resp) { return resp.json(); })
      .then(function (body) {
        body = body || {};
        newSessionState.rootsConfigured =
          Array.isArray(body.roots) && body.roots.length > 0;
        renderNewHarnesses(body.harnesses || []);
        renderNewFolders(body.roots || [], body.recents || [], body.spaces || []);
        showNewRootsEmpty(!newSessionState.rootsConfigured);
        updateNewLaunchGate();
      })
      .catch(function () {
        newSessionState.rootsConfigured = false;
        showNewRootsEmpty(true);
        updateNewLaunchGate();
      });
    readFetch("/operator/config")
      .then(function (resp) { return resp.json(); })
      .then(function (body) { renderNewLaunchers((body && body.launchers) || []); })
      .catch(function () { /* shortcuts are optional chrome */ });
    refreshResumeSheet();
  }

  function renderNewHarnesses(harnesses) {
    while (newHarnessSel.firstChild) newHarnessSel.removeChild(newHarnessSel.firstChild);
    var placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = t("newsession.harness_pick");
    newHarnessSel.appendChild(placeholder);
    for (var i = 0; i < harnesses.length; i++) {
      var name = harnesses[i];
      if (typeof name !== "string" || !name) continue;
      var option = document.createElement("option");
      option.value = name;
      /* Text node only: harness names are server data, never markup. */
      option.textContent = name;
      newHarnessSel.appendChild(option);
    }
    /* PN-17 S2: a selection that vanished from the offer (opencode
     * unstartable on this host) must not survive as a stale choice —
     * the gate re-evaluates against what the sheet actually offers. */
    var still = false;
    for (var j = 0; j < newHarnessSel.options.length; j++) {
      if (newHarnessSel.options[j].value === newSessionState.harness) {
        still = true;
        break;
      }
    }
    if (!still) newSessionState.harness = "";
    newHarnessSel.value = newSessionState.harness || "";
    updateNewLaunchGate();
  }

  function folderButton(entry) {
    var isSpace = entry.kind === "space";
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ns-folder";
    if (isSpace) btn.setAttribute("data-space", entry.workspace_id);
    else btn.setAttribute("data-path", entry.path);
    var offeredCwd = isSpace ? entry.cwd : entry.path;
    btn.setAttribute(
      "aria-pressed", newSessionState.cwd && offeredCwd === newSessionState.cwd ? "true" : "false"
    );
    btn.title = offeredCwd || entry.label;
    /* Text node only: labels are server data, never markup. */
    btn.textContent = entry.label;
    if (isSpace && !entry.pickable) {
      /* Listed but unpickable (L11): a short reason badge, and the
       * button itself is disabled so it can never become the cwd. */
      btn.disabled = true;
      var badge = document.createElement("span");
      badge.className = "ns-space-reason";
      badge.textContent = t(entry.reason === "outside_roots"
        ? "newsession.space_outside_roots" : "newsession.space_cwd_unknown");
      btn.appendChild(badge);
      return btn;
    }
    btn.addEventListener("click", function () {
      /* A space sets BOTH the cwd and the workspace targeting; a root
       * or recent is a plain folder pick — it clears any workspace
       * selection (the tab lands in the current workspace). */
      newSessionState.cwd = offeredCwd;
      newSessionState.workspaceId = isSpace ? entry.workspace_id : "";
      var buttons = newFoldersEl.querySelectorAll("button");
      for (var i = 0; i < buttons.length; i++) {
        buttons[i].setAttribute("aria-pressed", buttons[i] === btn ? "true" : "false");
      }
      updateNewLaunchGate();
    });
    return btn;
  }

  function renderNewFolders(roots, recents, spaces) {
    while (newFoldersEl.firstChild) newFoldersEl.removeChild(newFoldersEl.firstChild);
    var choices = nsModel.folderChoices(roots, recents);
    var spaceList = nsModel.spaceRows(spaces);
    /* Espacios first (S1b): every workspace, pickable or not. */
    if (spaceList.length) {
      var spacesHead = document.createElement("span");
      spacesHead.className = "ns-group";
      spacesHead.textContent = t("newsession.folder_spaces");
      newFoldersEl.appendChild(spacesHead);
      for (var k = 0; k < spaceList.length; k++) {
        newFoldersEl.appendChild(folderButton(spaceList[k]));
      }
    }
    if (choices.roots.length) {
      var rootsHead = document.createElement("span");
      rootsHead.className = "ns-group";
      rootsHead.textContent = t("newsession.folder_roots");
      newFoldersEl.appendChild(rootsHead);
      for (var i = 0; i < choices.roots.length; i++) {
        newFoldersEl.appendChild(folderButton(choices.roots[i]));
      }
    }
    if (choices.recents.length) {
      var recentsHead = document.createElement("span");
      recentsHead.className = "ns-group";
      recentsHead.textContent = t("newsession.folder_recents");
      newFoldersEl.appendChild(recentsHead);
      for (var j = 0; j < choices.recents.length; j++) {
        newFoldersEl.appendChild(folderButton(choices.recents[j]));
      }
    }
    /* A cwd that disappeared from the offer (root removed, pane gone)
     * must not survive as a stale selection. */
    if (newSessionState.cwd) {
      var stillOffered = choices.roots.concat(choices.recents).some(function (row) {
        return row.path === newSessionState.cwd;
      }) || spaceList.some(function (row) {
        return row.cwd === newSessionState.cwd;
      });
      if (!stillOffered) newSessionState.cwd = "";
    }
    /* The workspace targeting is stricter than the cwd: the picked
     * space itself must still be offered WITH this cwd — the space
     * vanishing (or its pane moving) drops the targeting and keeps
     * the launch in the current workspace instead of 422ing. */
    if (newSessionState.workspaceId) {
      var spaceStill = spaceList.some(function (row) {
        return row.workspace_id === newSessionState.workspaceId &&
          row.cwd === newSessionState.cwd;
      });
      if (!spaceStill) newSessionState.workspaceId = "";
    }
    updateNewLaunchGate();
  }

  function shortcutButton(row) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ns-folder";
    btn.setAttribute("data-row", row.id);
    btn.textContent = row.label;
    btn.addEventListener("click", function () { onNewLauncherTap(row); });
    return btn;
  }

  function renderNewLaunchers(rows) {
    while (newLaunchersEl.firstChild) newLaunchersEl.removeChild(newLaunchersEl.firstChild);
    var valid = [];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      if (!row || typeof row.id !== "string" || !row.id) continue;
      if (typeof row.label !== "string" || !row.label) continue;
      valid.push({ id: row.id, label: row.label, no_prompts: row.no_prompts === true });
    }
    if (!valid.length) return;
    var head = document.createElement("span");
    head.className = "ns-group";
    head.textContent = t("dock.launchers");
    newLaunchersEl.appendChild(head);
    for (var j = 0; j < valid.length; j++) {
      newLaunchersEl.appendChild(shortcutButton(valid[j]));
    }
  }

  function armNewLauncher(row) {
    var btn = newLaunchersEl.querySelector('[data-row="' + row.id + '"]');
    if (btn) {
      btn.classList.add("dock-armed");
      btn.title = t("dock.confirm_title");
    }
    if (newArmedLaunchers[row.id]) clearTimeout(newArmedLaunchers[row.id]);
    newArmedLaunchers[row.id] = setTimeout(function () { disarmNewLauncher(row.id); }, NEW_ARM_TIMEOUT_MS);
  }

  function disarmNewLauncher(id) {
    if (newArmedLaunchers[id]) {
      clearTimeout(newArmedLaunchers[id]);
      delete newArmedLaunchers[id];
    }
    var btn = newLaunchersEl.querySelector('[data-row="' + id + '"]');
    if (btn) {
      btn.classList.remove("dock-armed");
      btn.title = "";
    }
  }

  /* The dock's own arm/send decision and outcome mapping, REUSED: the
   * shortcuts must behave exactly like the dock's launcher rows. */
  function onNewLauncherTap(row) {
    if (!window.OperatorDock) return;  /* no dock module: no duplicate flow */
    var plan = OperatorDock.launcherTap(row, newArmedLaunchers[row.id] ? "armed" : "idle");
    if (plan.next === "armed") {
      armNewLauncher(row);
      return;
    }
    disarmNewLauncher(row.id);
    fetch("/operator/launch", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: row.id, confirm: true }),
    }))
      .then(function (resp) {
        return resp.json().then(function (body) { return { status: resp.status, body: body }; });
      })
      .then(function (outcome) {
        var plan2 = OperatorDock.launchOutcome(outcome.status, outcome.body);
        if (plan2.ok) return;
        if (plan2.retry === "confirmation_required") {
          armNewLauncher(row);
          return;
        }
        if (plan2.error === "cwd_missing") {
          showToast(t("dock.cwd_missing"), 4000);
          return;
        }
        showToast(t("dock.launch_failed"), 4000);
      })
      .catch(function () { showToast(t("dock.launch_failed"), 4000); });
  }

  /* ---------------- Retomar (parity-f7c S3) ----------------
   * The same sheet's resume half: the harness picker renders exactly
   * the server's ENABLED list (a harness without a verified resume
   * form never appears — criterion 3), the recent list comes from
   * GET /sessions/recent?harness=, and one tap posts /session/resume
   * with a fresh request_id per tap (S2 receipts, same as Launch). */

  function refreshResumeSheet() {
    readFetch("/sessions/recent")
      .then(function (resp) { return resp.json(); })
      .then(function (body) {
        body = body || {};
        renderNewResumeHarnesses(body.harnesses || []);
        renderNewResumeSessions(body.sessions || []);
      })
      .catch(function () {
        renderNewResumeHarnesses([]);
        renderNewResumeSessions([]);
      });
  }

  function renderNewResumeHarnesses(harnesses) {
    while (newResumeHarnessSel.firstChild) {
      newResumeHarnessSel.removeChild(newResumeHarnessSel.firstChild);
    }
    var placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = t("newsession.resume_pick");
    newResumeHarnessSel.appendChild(placeholder);
    for (var i = 0; i < harnesses.length; i++) {
      var name = harnesses[i];
      if (typeof name !== "string" || !name) continue;
      var option = document.createElement("option");
      option.value = name;
      /* Text node only: harness names are server data, never markup. */
      option.textContent = name;
      newResumeHarnessSel.appendChild(option);
    }
    /* A selection that disappeared (harness lost its verified form)
     * must not survive as a stale choice. */
    var still = false;
    for (var j = 0; j < newResumeHarnessSel.options.length; j++) {
      if (newResumeHarnessSel.options[j].value === newSessionState.resumeHarness) {
        still = true;
        break;
      }
    }
    if (!still) newSessionState.resumeHarness = "";
    newResumeHarnessSel.value = newSessionState.resumeHarness || "";
  }

  function resumeRowButton(row) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ns-resume";
    btn.setAttribute("data-session", row.session_id);
    if (row.cwd) btn.title = row.cwd;
    /* Text node only: the label is masked server-side, never markup. */
    btn.textContent = row.label;
    btn.addEventListener("click", function () { onResumeTap(row); });
    return btn;
  }

  function renderNewResumeSessions(sessions) {
    while (newResumeListEl.firstChild) newResumeListEl.removeChild(newResumeListEl.firstChild);
    var rows = nsModel.resumeRows(sessions);
    if (!newSessionState.resumeHarness) return;
    if (!rows.length) {
      var empty = document.createElement("span");
      empty.className = "ns-group";
      empty.textContent = t("newsession.resume_empty");
      newResumeListEl.appendChild(empty);
      return;
    }
    for (var i = 0; i < rows.length; i++) {
      newResumeListEl.appendChild(resumeRowButton(rows[i]));
    }
  }

  function loadResumeSessions() {
    if (!newSessionState.resumeHarness) {
      renderNewResumeSessions([]);
      return;
    }
    readFetch("/sessions/recent?harness=" + encodeURIComponent(newSessionState.resumeHarness))
      .then(function (resp) { return resp.json(); })
      .then(function (body) {
        renderNewResumeSessions((body && body.sessions) || []);
      })
      .catch(function () { renderNewResumeSessions([]); });
  }

  newResumeHarnessSel.addEventListener("change", function () {
    newSessionState.resumeHarness = newResumeHarnessSel.value || "";
    loadResumeSessions();
  });

  function onResumeTap(row) {
    /* S4: a retry of THIS operation reuses its request id (the server
     * receipt then answers the repeat); a new explicit operation mints
     * a fresh one. */
    var op = nsModel.resumeRequestId(
      newResumeRetry,
      row.session_id,
      function () {
        return window.crypto && window.crypto.randomUUID
          ? window.crypto.randomUUID() : null;
      },
      Date.now(),
      Math.random()
    );
    newResumeRetry = op.retry;
    fetch("/session/resume", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        harness: newSessionState.resumeHarness,
        session_id: row.session_id,
        /* S4: the sheet's picked space targets the resumed tab too —
         * the server validates it (unknown_workspace refuses); null
         * keeps the current-workspace destination, exactly as before. */
        workspace_id: newSessionState.workspaceId || null,
        request_id: op.request_id,
      }),
    }))
      .then(function (resp) {
        if (resp.status === 200) return resp.json();
        maybeOfferPairing(resp);
        return resp.json().then(function (body) {
          var detail = body && body.detail;
          if (resp.status === 422 && detail === "cwd_unknown") {
            showToast(t("newsession.err_resume_cwd"), 4000);
            return null;
          }
          if (resp.status === 422 && detail === "unknown_workspace") {
            /* The picked space is no longer offered server-side: say
             * so and re-render the picker (a vanished space drops its
             * stale targeting instead of failing every resume). */
            showToast(t("newsession.err_resume_workspace"), 4000);
            refreshNewSheet();
            return null;
          }
          if (resp.status === 422 &&
              (detail === "resume_not_enabled" || detail === "unknown_harness")) {
            showToast(t("newsession.err_resume_harness"), 4000);
            refreshResumeSheet();
            return null;
          }
          showToast(t("newsession.resume_failed"), 4000);
          return null;
        }, function () {
          showToast(t("newsession.resume_failed"), 4000);
          return null;
        });
      })
      .then(function (body) {
        if (!body) return;
        newResumeRetry = null;  /* success ends the operation (S4) */
        showToast(t("newsession.resumed"), 4000);
        closeNewSheet();
        refreshHerd();  /* the reopened pane joins the conversation list */
      })
      .catch(function () { showToast(t("newsession.resume_failed"), 4000); });
  }

  newHarnessSel.addEventListener("change", function () {
    newSessionState.harness = newHarnessSel.value || "";
    updateNewLaunchGate();
  });

  newLaunchBtn.addEventListener("click", function () {
    if (newLaunchBtn.disabled) return;
    var taskText = (newTaskInput.value || "").trim();
    /* SAME guard the composer uses: a destructive task needs the
     * second, explicit tap — the confirmed task IS delivered (the
     * server never censors). PN-06: the own confirmation card replaces
     * window.confirm — the Launch tap ARMED the task, the card's
     * confirm is the deliberate second one. Fail-closed: a missing or
     * failed card launches nothing and the toast says so. */
    var guard = nsModel.taskGuard(
      taskText,
      window.DestructiveGuard ? window.DestructiveGuard.isDestructiveInput : null
    );
    if (guard.confirm) {
      var card = confirmCardFor();
      var requested = card && card.request({
        id: "newtask:" + taskText,
        match: guard.match,
        text: taskText,
        onConfirm: function () { launchNewSession(taskText); },
      });
      if (!requested) showToast(t("confirm.not_sent"), 4000);
      return;
    }
    launchNewSession(taskText);
  });

  /* The confirmed launch itself: unchanged wire shape (the PN-17
   * request-id hold included), moved behind the guard's second tap
   * (PN-06). */
  function launchNewSession(taskText) {
    var title = (newTitleInput.value || "").trim();
    newLaunchBtn.disabled = true;
    /* PN-17 S1: the SAME launch rides the SAME request id until the
     * outcome is known — a lost answer or an in-flight repeat reaches
     * the server's receipt; any changed input mints fresh. */
    var launchForm = {
      harness: newSessionState.harness,
      cwd: newSessionState.cwd,
      workspace_id: newSessionState.workspaceId || "",
      title: title || "",
      task: taskText || "",
    };
    var op = nsModel.launchRequestId(
      newLaunchRetry,
      launchForm,
      function () {
        return window.crypto && window.crypto.randomUUID
          ? window.crypto.randomUUID() : null;
      },
      Date.now(),
      Math.random()
    );
    newLaunchRetry = op.retry;
    fetch("/session/new", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        harness: newSessionState.harness,
        cwd: newSessionState.cwd,
        /* S1b: only a picked space targets a workspace — a root or
         * recent pick sends null and the tab lands in the current
         * workspace, exactly as before. */
        workspace_id: newSessionState.workspaceId || null,
        title: title || null,
        task: taskText || null,
        /* PN-17 S1: the held operation's id — the request shape is
         * unchanged, only the id's lifetime grew past the tap. */
        request_id: op.request_id,
      }),
    }))
      .then(function (resp) {
        if (resp.status === 200) return resp.json();
        maybeOfferPairing(resp);
        return resp.json().then(function (body) {
          /* A parsed refusal is a CONFIRMED answer (PN-17 S1): the
           * hold retires, the next tap mints fresh. Only an answer
           * still unknown — network loss, unparsable body — keeps it. */
          newLaunchRetry = null;
          if (resp.status === 422 && body && body.detail === "roots_unconfigured") {
            newSessionState.rootsConfigured = false;
            newSessionState.cwd = "";
            showNewRootsEmpty(true);
            updateNewLaunchGate();
            return null;
          }
          if (resp.status === 422 && body && body.detail === "unknown_harness") {
            showToast(t("newsession.err_harness"), 4000);
            return null;
          }
          showToast(t("newsession.launch_failed"), 4000);
          return null;
        }, function () {
          showToast(t("newsession.launch_failed"), 4000);
          return null;
        });
      })
      .then(function (body) {
        if (!body) return;
        newLaunchRetry = null;  /* parsed success ends the operation (PN-17 S1) */
        showToast(t("newsession.launched"), 4000);
        closeNewSheet();
        refreshHerd();  /* the new pane joins the conversation list */
      })
      .catch(function () { showToast(t("newsession.launch_failed"), 4000); })
      .then(function () { if (newSheetOpen) updateNewLaunchGate(); });
  }

  /* ---------------- boot ---------------- */

  function buildMeterCells() {
    for (var i = 0; i < METER_CELLS; i++) {
      meterCellsEl.appendChild(document.createElement("i"));
    }
  }

  initSpeech();
  renderDiag();
  buildMeterCells();
  updateGhost();
  /* FR-13: adopt the shared call identity FIRST, so the first /view,
   * /conversation and the gate recovery below all run as the ONE call
   * (the shared pane selection included). Offline, the local identity
   * from SESSION_KEY keeps the boot identical to the baseline. */
  adoptCallContext().then(function () {
    /* The notification tap's chat, applied before the first render so
     * the PWA boots straight into the conversation. Consumed once: a
     * later reload or chip tap never jumps back to the notification's
     * pane, and a stale pane id degrades through the effective-pane
     * fallback. */
    var linked = deepLinkPane();
    if (linked) {
      try { history.replaceState(null, "", "/"); } catch (err) { /* offline origin */ }
      if (linked !== selectedPane) selectAgent(linked);
    }
    /* The gate deep link (PN-08 S1), consumed the same way: cleaned
     * from the URL first, then resolved against the LIVE gate — the
     * cold start and the fresh-navigation paths land here. */
    var linkedGate = deepLinkGate();
    if (linkedGate) {
      try { history.replaceState(null, "", "/"); } catch (err) { /* offline origin */ }
      openGateDeepLink(linkedGate);
    }
    refreshState();
    /* T7 reload recovery (PRD §5): ask the server whether the session
     * still has a live gate (mid-gate reload — or a handover from the
     * other device). A live payload re-enters confirming — the floating
     * popup restores with the remaining countdown, drawer or no drawer
     * (UX 2026-09-24: no auto-open; the pill "Confirmar ▲" still
     * reopens the drawer). Async and failure-silent: boot neither waits
     * nor breaks, and the mic stays off until the user taps back in
     * (FR15); the call then resumes under confirming via micBaseState()
     * in startCall(). A recovered gate carries NO playback authority
     * (S14): this client must hear the restate before «adelante» works. */
    approvalFlow.recover(sessionId).then(function (payload) {
      if (payload) renderApprovalCard();  // immediate popup paint (arm already re-rendered)
    });
  });
  startStatePolling();
  // FR-01 (PRD announcements-without-call): announcements must arrive with
  // the page open, call or no call. The eventsOpened guard keeps it
  // idempotent — startCall's later openEvents() reuses this connection.
  openEvents();

  /* Call history repaint (boot): the drawer starts empty on every load,
   * so refetch the persisted turns and rebuild the transcript. Only
   * paints when the drawer holds no real turns yet (the ghost bubble is
   * a placeholder, not a turn; the selector matches exactly what
   * addTurn renders) — a repaint can never duplicate turns that
   * arrived first. The endpoint serves ONE newest page; has_more mounts
   * the "Ver más" pager above the first turn. Best effort by design:
   * on failure it warns and boot continues untouched (same contract as
   * approvalFlow.recover). */
  readFetch("/call-history")
    .then(function (resp) {
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return resp.json();
    })
    .then(function (data) {
      var turns = (data && data.turns) || [];
      if (!turns.length || conv.querySelector(".turn.user, .turn.brain")) return;
      for (var i = 0; i < turns.length; i++) {
        addTurn(
          turns[i].role === "user" ? "user" : "brain",
          turns[i].text,
          turns[i].ts
        );
      }
      mountHistoryMoreBtn(!!(data && data.has_more));
    })
    .catch(function (err) {
      console.warn("call history repaint failed:", err);
    });

  /* FR15/AC13: after a mid-call reload the app boots IDLE with a
   * "call was cut" pill; the mic never resumes without a tap. */
  try {
    if (sessionStorage.getItem(CALL_INTENT_KEY) === "1") {
      interruptedFromReload = true;
      renderPill();
    }
  } catch (err) { /* private mode: normal idle boot */ }

  /* ---------------- S4: offline banner, i18n wiring, Ajustes --------
   * The offline shell is the service worker's job; the PAGE paints the
   * honest "sin conexión" banner on the online/offline events so the
   * operator knows why nothing answers. */

  var settingsPanel = null;

  var offlineBannerEl = $("offline-banner");
  if (offlineBannerEl) {
    paintOfflineBanner = function () {
      var isOffline = navigator.onLine === false || pollUnreachable;
      offlineBannerEl.classList.toggle("hidden", !isOffline);
    };
    window.addEventListener("online", function () {
      pollNetworkFailures = 0;
      pollUnreachable = false;
      paintOfflineBanner();
      refreshState();
    });
    window.addEventListener("offline", paintOfflineBanner);
    paintOfflineBanner();
  }

  /* The newer modules keep their built-in Spanish lines as fallbacks;
   * the live runtime overrides them once, here, and a locale change
   * re-paints every JS-managed label immediately (the poll repaints
   * the data-driven surfaces on its own). */
  if (window.I18N) {
    if (window.Receipts && window.Receipts.useTranslator) window.Receipts.useTranslator(I18N.t);
    if (window.SendTrack && window.SendTrack.useTranslator) window.SendTrack.useTranslator(I18N.t);
    if (window.Dialogs && window.Dialogs.useTranslator) window.Dialogs.useTranslator(I18N.t);
    if (window.HerdGroup && window.HerdGroup.useTranslator) window.HerdGroup.useTranslator(I18N.t);
    I18N.subscribe(function () {
      applyTheme(resolve(themeMode, systemPrefersDark()), themeMode);
      renderVoiceEngine();
      renderMute();
      renderPending(lastView);
      renderPill();
      paintStopIdle();
      renderHerd(lastHerd, lastPeers);
      paintHistoryFindCount();
      /* POST-13B: the offer's dynamic count line follows the locale. */
      paintSupportCard();
      refreshState();
      /* Boot registration runs before statusCards exists; the guard
       * covers the initial subscribe call, later switches repaint. */
      if (statusCards) statusCards.render();
      if (themesUI) themesUI.render();
    });
  }

  /* Ajustes appearance rows (settings.js): per-device, text nodes only.
   * A locale change also PUBLISHES the choice to POST /call/context so
   * the server can speak the language the operator reads (the field is
   * additive; an older brain simply ignores it). */
  if (window.BrainSettings) {
    settingsPanel = BrainSettings.createSettings({
      doc: document,
      storage: localStorage,
      navigator: navigator,
      i18n: window.I18N || null,
      rows: {
        font: $("font-btn"),
        zen: $("zen-btn"),
        zenExit: $("zen-exit-btn"),
        haptics: $("haptics-btn"),
        hapticsRow: $("haptics-row"),
        language: $("language-btn"),
      },
      labels: {
        font: function (key) { return t(key); },
        zen: function (key) { return t(key); },
        haptics: function (key) { return t(key); },
        language: function (key) { return t(key); },
      },
      postLocale: function (code) {
        readFetch("/call/context", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ locale: code }),
        }).catch(function () { /* older brains ignore the field */ });
      },
    });
  }

  /* Status cards (POST-08): Cuotas de IA + Carga del host, built by
   * settings.js's createStatusCards. The cards fetch through readFetch
   * ONLY when the sheet opens (openSettings, the pushUI.refresh()
   * seam) — never at boot; a locale change repaints the cached
   * payloads without refetching. */
  var statusCards = null;
  if (window.BrainSettings && BrainSettings.createStatusCards) {
    statusCards = BrainSettings.createStatusCards({
      doc: document,
      request: function (url, options) { return readFetch(url, options); },
      t: t,
    });
  }

  /* Themes card (POST-04B): the selector/importer/exporter built by
   * settings.js's createThemesUI. The catalog rides readFetch ONLY on
   * sheet open (the seam above — never at boot, C3); imports and
   * deletes ride writeFetch (bearer + pairing 403 recovery). The
   * claro/oscuro presets hand control to the EXISTING toggle below so
   * meta theme-color and mermaid stay in sync; every other theme
   * applies its tokens inline via settings.js's sanitized setter. */
  var themesUI = null;
  if (window.BrainSettings && BrainSettings.createThemesUI) {
    themesUI = BrainSettings.createThemesUI({
      doc: document,
      storage: localStorage,
      style: document.documentElement.style,
      request: function (url, options) { return readFetch(url, options); },
      write: function (url, options) { return writeFetch(url, options); },
      t: t,
      applyMode: function (mode) {
        try { localStorage.setItem(THEME_KEY, mode); } catch (err) { /* private mode */ }
        themeMode = mode;
        applyTheme(resolve(themeMode, systemPrefersDark()), themeMode);
      },
    });
  }

  /* Build-stamp update notice (updates.js): GET /build vs the footer
   * stamp, one toast per build, BroadcastChannel arbitration between
   * tabs, and a silent stand-down when the server predates /build. */
  var brainUpdater = null;
  if (window.BrainUpdates) {
    brainUpdater = BrainUpdates.createUpdater({
      fetchBuild: function () {
        return readFetch("/build").then(function (resp) {
          if (resp.status === 404) return "absent";
          if (!resp.ok) return null;
          return resp.json().then(
            function (body) { return body && body.build ? String(body.build) : null; },
            function () { return null; }
          );
        }).catch(function () { return null; });
      },
      footerBuild: function () {
        var el = $("app-version");
        var text = el ? String(el.textContent || "").replace(/^v/, "") : "";
        return text || null;
      },
      show: function (build, action) {
        showToast(t("update.available"), 0, null, null, {
          label: t("update.reload"),
          onClick: action.onClick,
        });
      },
      hide: hideToast,
      reload: function () { window.location.reload(); },
      post: function (message) {
        try {
          var channel = new BroadcastChannel("brain-updates");
          channel.postMessage(message);
          channel.close();
        } catch (err) { /* no BroadcastChannel: this tab decides alone */ }
      },
      onMessage: function (handler) {
        try {
          var channel = new BroadcastChannel("brain-updates");
          channel.onmessage = function (event) { handler(event.data); };
        } catch (err) { /* solo tab */ }
      },
    }).start();
    window.__brainUpdater = brainUpdater;
  }

  /* Operator dock (dock.js): the four TOML surfaces. Sends and fills
   * ride the composer's VERIFIED reply path (destructive guard
   * included); presets and launches only ever name a row id. */
  var operatorDock = null;
  var lastDockKey = null;
  if (window.OperatorDock) {
    operatorDock = OperatorDock.createDock({
      doc: document,
      root: $("operator-dock"),
      t: t,
      toast: function (text) { showToast(text, 5000); },
      sendReply: function (text) {
        replyInput.value = text;
        sendComposerReply(false);
      },
      fillComposer: function (text) {
        replyInput.value = text;
        try { replyInput.focus(); } catch (err) { /* detached */ }
      },
      post: function (url, body) {
        return fetch(url, withDeviceAuth({
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }));
      },
      getConfig: function (url) {
        if (!url) return Promise.resolve(null);
        return readFetch(url).then(function (resp) {
          if (!resp.ok) return null;   /* 404 and errors alike: hidden */
          return resp.json().catch(function () { return null; });
        });
      },
      show: function () {
        var el = $("operator-dock");
        if (el) el.classList.remove("hidden");
      },
      hide: function () {
        var el = $("operator-dock");
        if (el) el.classList.add("hidden");
      },
    });
  }

  /* The dock follows the effective pane's agent FAMILY; a poll that
   * changes neither family nor pane never refetches. */
  function refreshOperatorDock() {
    if (!operatorDock) return;
    var pane = lastEffectivePane;
    var family = null;
    for (var i = 0; i < lastHerd.length; i++) {
      if (herdRowMatches(lastHerd[i], pane)) { family = lastHerd[i].agent || null; break; }
    }
    var key = (family || "?") + "|" + (pane || "?");
    if (key === lastDockKey) return;
    lastDockKey = key;
    operatorDock.update(family, pane);
  }

  /* PN-21 — the command palette: the composer's «/» surface over the
   * dock's OWN model (dock.model(), never a second fetch) with every
   * selection dispatched through dock.activate() — the same verified
   * reply path, destructive guard, markings and arming idioms. Escape
   * and the transparent backdrop dismiss with zero sends. */
  var cmdPalette = null;
  var cmdPaletteBackdrop = null;
  if (window.CommandPalette) {
    cmdPalette = CommandPalette.createCommandPalette({
      doc: document,
      host: $("cmd-palette"),
      t: t,
      entries: function () {
        return CommandPalette.paletteEntries(operatorDock.model(), t);
      },
      onPick: function (kind, id) {
        closePalette();
        operatorDock.activate(kind, id);
      },
    });
    cmdPaletteBackdrop = $("cmd-palette-backdrop");
  }
  function paletteBackdrop(showIt) {
    if (cmdPaletteBackdrop) cmdPaletteBackdrop.classList.toggle("hidden", !showIt);
  }
  function closePalette() {
    /* The backdrop hides even when the panel already closed itself: a
     * pick hides the panel before onPick runs, and a stale backdrop
     * would keep intercepting every tap on the page. */
    if (cmdPalette && cmdPalette.isOpen()) {
      cmdPalette.close();
    }
    paletteBackdrop(false);
  }
  if (cmdPalette) {
    /* Typing «/» as the FIRST character opens the palette; the rest of
     * the text is the live filter. Any other text closes it — the
     * palette only exists for a leading slash. */
    replyInput.addEventListener("input", function () {
      var value = replyInput.value;
      if (value.lastIndexOf("/", 0) === 0 && operatorDock.model()) {
        if (!cmdPalette.isOpen()) {
          cmdPalette.open();
          paletteBackdrop(true);
        }
        cmdPalette.input(value.slice(1));
      } else {
        closePalette();
      }
    });
    replyInput.addEventListener("keydown", function (event) {
      if (!cmdPalette.isOpen()) return;
      if (event.key === "ArrowDown") {
        event.preventDefault();
        cmdPalette.move(1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        cmdPalette.move(-1);
      } else if (event.key === "Enter") {
        /* The palette owns this Enter: the highlighted entry is picked
         * and the composer form must not submit behind it. */
        event.preventDefault();
        cmdPalette.pickHighlighted();
      } else if (event.key === "Escape") {
        event.preventDefault();
        closePalette();
      }
    });
    if (cmdPaletteBackdrop) {
      cmdPaletteBackdrop.addEventListener("click", function () { closePalette(); });
    }
  }

  if ("serviceWorker" in navigator) {
    /* A notification tap on an ALREADY-OPEN window: the worker focuses
     * it and sends the chat here (it never reloads a live window). A
     * pane the herd no longer knows (stale notification) is ignored so
     * it cannot hijack the shared selection; an unloaded herd applies
     * anyway and degrades through the effective-pane fallback. */
    navigator.serviceWorker.addEventListener("message", function (event) {
      var data = event && event.data;
      if (!data || data.type !== "brain-open-pane" || !data.paneId) return;
      var target = String(data.paneId);
      if (!lastHerd.length || herdEntry(target)) selectAgent(target);
    });
    /* PN-08 S1: a gate tap on an ALREADY-OPEN window rides the same
     * channel (the focused window keeps its URL — no reload). The
     * openGateDeepLink path fetches /approval/current, opens THE card
     * for that gate or shows the honest message; it never approves. */
    navigator.serviceWorker.addEventListener("message", function (event) {
      var data = event && event.data;
      if (!data || data.type !== "brain-open-gate" || !data.gateId) return;
      openGateDeepLink(String(data.gateId));
    });
    navigator.serviceWorker.register("/sw.js").then(function (reg) {
      /* Tell the worker which shell build THIS page booted with, so
       * runtime cache fills land in the right brain-shell cache even
       * while an old worker is still active. */
      var el = $("app-version");
      var build = el ? String(el.textContent || "").replace(/^v/, "") : "dev";
      var target = reg.active || reg.installing || reg.waiting;
      if (target && target.postMessage) {
        try { target.postMessage({ type: "brain-shell-build", build: build }); } catch (err) { /* best effort */ }
      }
    }).catch(function () { /* best effort */ });
  }
})();
