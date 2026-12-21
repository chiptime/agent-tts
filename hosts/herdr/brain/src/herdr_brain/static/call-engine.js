/* Call engine module (PN-22 phase 1) — the live call: the call state
 * machine and its pill/interim-strip rendering, the bottom drawer,
 * the call timer + wake lock, the single audio playback queue with
 * its karaoke controller and the glance replay-selection state, the
 * three voice engines (browser SpeechRecognition, servidor v2, live
 * streaming), the barge-in monitor, the ask pipeline, the voice
 * diagnostics overlay and the consult UI wrapper. Extracted VERBATIM
 * from app.js (behaviour byte-identical); every dependency is
 * injected — this module never reaches into app.js locals. The ask
 * region and the speech-recognition section stay contiguous (the
 * speech.test.js extraction slices them by marker). */



(function (global) {
  "use strict";

  function $ (id) { return document.getElementById(id); }

  function createCallEngine(deps) {
    var t = deps.t;
    var showBanner = deps.showBanner;
    var hideBanner = deps.hideBanner;
    var showMicNote = deps.showMicNote;
    var showToast = deps.showToast;
    var hideToast = deps.hideToast;
    var refreshState = deps.refreshState;
    var openEvents = deps.openEvents;
    var renderApprovalCard = deps.renderApprovalCard;
    var addAnnouncementTurn = deps.addAnnouncementTurn;
    var removeThinkingBubble = deps.removeThinkingBubble;
    var showThinkingBubble = deps.showThinkingBubble;
    var speakText = deps.speakText;
    var liveContextBarrier = deps.liveContextBarrier;
    var markCallIntent = deps.markCallIntent;
    var clearCallIntent = deps.clearCallIntent;
    var fetchWithTimeout = deps.fetchWithTimeout;
    var readFetch = deps.readFetch;
    var withDeviceAuth = deps.withDeviceAuth;
    var maybeOfferPairing = deps.maybeOfferPairing;
    var resolve = deps.resolve;
    var callsUI = deps.callsUI;
    var approvalFlow = deps.approvalFlow;
    var announcer = deps.announcer;
    var muted = deps.muted;
    var reader = deps.reader;
    var ttsEngine = deps.ttsEngine;
    var approvalEditOpen = deps.approvalEditOpen;
    var karaokeTurnSeqInc = deps.karaokeTurnSeqInc;
    var callBtn = deps.callBtn;
    var pauseBtn = deps.pauseBtn;
    var stopBtn = deps.stopBtn;
    var player = deps.player;
    var interimTextEl = deps.interimTextEl;
    var recMeterEl = deps.recMeterEl;
    var recElapsedEl = deps.recElapsedEl;
    var stripStatusEl = deps.stripStatusEl;
    var meterCellsEl = deps.meterCellsEl;
    var statePill = deps.statePill;
    var pillMain = deps.pillMain;
    var pillSub = deps.pillSub;
    var drawer = deps.drawer;
    var drawerCloseBtn = deps.drawerCloseBtn;
    var callTimerEl = deps.callTimerEl;
    var voiceEngineBtn = deps.voiceEngineBtn;
    var diagPanel = deps.diagPanel;
    var diagText = deps.diagText;
    var diagStatus = deps.diagStatus;
    var fallbackForm = deps.fallbackForm;
    var textInput = deps.textInput;
    var consultPanel = deps.consultPanel;
    var callConsultIndicator = deps.callConsultIndicator;
    var conv = deps.conv;
    var glanceTurns = deps.glanceTurns;
    var toastEl = deps.toastEl;
    var addTurn = deps.addTurn;
    var replaceLastUserTurn = deps.replaceLastUserTurn;
    var updateGhost = deps.updateGhost;
    var applyVoiceSwitch = deps.applyVoiceSwitch;
    var closeSettings = deps.closeSettings;
    var pairingUI = deps.pairingUI;
    var servedBuild = deps.servedBuild;
    var callNewBtn = deps.callNewBtn;
    var diag = deps.diag;
    var sessionId = deps.sessionId;
    /* PN-22 seam accessors: the only engine state the staying app glue reads. */
    function consultUIGet() { return consultUI; }
    function speechCtlGet() { return speechCtl; }
    function isInCallGet() { return inCall; }
    function callStateGet() { return callState; }
    function audioBusyGet() { return audioBusy; }
    function drawerOpenGet() { return drawerOpen; }
    function drawerOpenSet(v) { drawerOpen = !!v; }
    function textModeGet() { return textMode; }
    function listeningGet() { return listening; }
    function dispatchingGet() { return dispatching; }
    function endpointerGet() { return endpointer; }
    function karaokeCtlGet() { return karaokeCtl; }
    function voiceEngineGet() { return voiceEngine; }
    function manualStopGet() { return manualStop; }
    function recRestartTimerGet() { return recRestartTimer; }

    /* The shared call identity (FR-13) is engine-owned: app.js seeds the
     * load-time value and reads/writes it through the accessors below. */
    function sessionIdGet() { return sessionId; }
    function sessionIdSet(v) { sessionId = v; }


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
  /* ---------------- call state machine ----------------
   * idle | listening | thinking | speaking | paused | confirming
   * (+ recording/transcribing: servidor engine sub-states).
   * "confirming" = a send_to_session approval gate is live (PRD
   * action-approval-gate §5): the mic keeps listening, but utterances
   * route to /approval/{id}/resolve instead of /ask. */
  var callState = "idle";
  var inCall = false;
  var drawerOpen = false;
  /* settingsOpen / pendingSheetOpen / convSheetOpen are SHEET flags that
   * rode the monolith's call-state block but belong to their sheets
   * (settings + pending stay app-owned; convSheetOpen is herd-sheet's). */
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
    if (deps.interruptedFromReloadGet() && !inCall) {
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
    var plan = Karaoke.createPlan("glance-" + deps.karaokeTurnSeqInc(), text);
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

  /* PN-43 S2 (PN-09 AS-4): an in-call relayed announcement names its
   * machine exactly like the out-of-call toasts do — the SAME
   * herd.host_prefix seam, composed as plain text and prepended to the
   * announce.toast string; an announcement without host yields the
   * EMPTY prefix, so its toasts render byte-for-byte as before. `host`
   * is untrusted text: it only ever rides the string the injected
   * showToast renders through textContent. */
  function announcementHostPrefix(ann) {
    return ann && ann.host ? t("herd.host_prefix", { host: String(ann.host) }) : "";
  }

  /* PN-43 S4: the dismissal group derives from the UNPREFIXED announce
   * text (the same marker→label rule the plain path uses) and rides the
   * explicit group argument of the injected showToast — the untrusted
   * host label can never pollute or defeat the grouping. */
  function announceToastGroup(plainText) {
    if (typeof plainText !== "string" || plainText.indexOf("\ud83d\udd0a ") !== 0) return null;
    var colon = plainText.indexOf(": ");
    return colon > 2 ? plainText.slice(2, colon) : plainText;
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
      var announcePlain;
      if (item.announcement.chunks && item.announcement.chunks.length > 1) {
        /* Teleprompter replay: paint the FIRST ~2-line window; the
         * timeupdate listener advances it. State rides the queue item
         * (audioFinished === item while playing), so it dies with the
         * toast, the queue advance, or any stop. Multi-piece turns
         * (speakText) number windows GLOBALLY: the index starts at the
         * piece's chunkOffset so the advance never repaints backwards. */
        item.teleprompter = item.announcement.chunks;
        item.teleprompterIdx = item.announcement.chunkOffset || 0;
        announcePlain = t("announce.toast", { label: item.announcement.label, text: item.teleprompter[0] });
        showToast(announcementHostPrefix(item.announcement) + announcePlain,
          undefined, null, null, undefined, announceToastGroup(announcePlain));
      } else {
        announcePlain = t("announce.toast", { label: item.announcement.label, text: item.announcement.text });
        showToast(announcementHostPrefix(item.announcement) + announcePlain,
          undefined, null, item.announcement.html, undefined, announceToastGroup(announcePlain));
      }
      /* FR13: distinct anuncio bubble in the call + toast above drawer. */
      if (inCall && !item.announcementShown) {
        addAnnouncementTurn(item.announcement.label, item.announcement.text, item.announcement.html);
      }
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
      var announcePlain = t("announce.toast",
        { label: audioFinished.announcement.label, text: chunks[localIdx] });
      showToast(announcementHostPrefix(audioFinished.announcement) + announcePlain,
        undefined, null, null, undefined, announceToastGroup(announcePlain));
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
    if (deps.interruptedFromReloadGet() && !inCall) {
      /* Reload boot pill (FR15/AC13): tap = NEW call, never auto-resume. */
      deps.interruptedFromReloadSet(false);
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
  function micBaseState() {
    return approvalFlow.active() ? "confirming" : "listening";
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
    if (deps.serverStreamsAsk() && inCall && speech.speech_request_id && !keepLiveCapture) {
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
        paneId: deps.selectedPane(),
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
        } else if (navigator.onLine !== false && !deps.pollUnreachable()) {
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
    deps.interruptedFromReloadSet(false);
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
  function buildMeterCells() {
    for (var i = 0; i < METER_CELLS; i++) {
      meterCellsEl.appendChild(document.createElement("i"));
    }
  }

    return {
      setCallState: setCallState,
      renderPill: renderPill,
      renderInterimStrip: renderInterimStrip,
      resetInterimContent: resetInterimContent,
      openDrawer: openDrawer,
      closeDrawer: closeDrawer,
      startCall: startCall,
      resumeCall: resumeCall,
      startListening: startListening,
      stopListening: stopListening,
      dispatchUtterance: dispatchUtterance,
      routeUtterance: routeUtterance,
      enterTextMode: enterTextMode,
      enqueueAudio: enqueueAudio,
      pumpAudio: pumpAudio,
      stopAudio: stopAudio,
      ask: ask,
      readerSync: readerSync,
      initSpeech: initSpeech,
      buildMeterCells: buildMeterCells,
      renderVoiceEngine: renderVoiceEngine,
      renderVoiceDiag: renderVoiceDiag,
      openDiag: openDiag,
      micBaseState: micBaseState,
      startCallTimer: startCallTimer,
      stopCallTimer: stopCallTimer,
      consultUIGet: consultUIGet,
      speechCtlGet: speechCtlGet,
      isInCallGet: isInCallGet,
      callStateGet: callStateGet,
      audioBusyGet: audioBusyGet,
      drawerOpenGet: drawerOpenGet,
      drawerOpenSet: drawerOpenSet,
      textModeGet: textModeGet,
      listeningGet: listeningGet,
      dispatchingGet: dispatchingGet,
      endpointerGet: endpointerGet,
      stopBrowserListening: stopBrowserListening,
      teardownServerCall: teardownServerCall,
      teardownLiveCall: teardownLiveCall,
      teardownRecognition: teardownRecognition,
      karaokeCtlGet: karaokeCtlGet,
      readerNativeControl: readerNativeControl,
      selectGlanceReplay: selectGlanceReplay,
      selectMainKaraoke: selectMainKaraoke,
      playReaderWithBrowser: playReaderWithBrowser,
      readerNativeOperation: readerNativeOperation,
      requestWakeLock: requestWakeLock,
      releaseWakeLock: releaseWakeLock,
      voiceTimelinePush: voiceTimelinePush,
      focusAfterDrawerClose: focusAfterDrawerClose,
      voiceEngineGet: voiceEngineGet,
      manualStopGet: manualStopGet,
      recRestartTimerGet: recRestartTimerGet,
      sessionIdGet: sessionIdGet,
      sessionIdSet: sessionIdSet,
      syncGlanceReplay: syncGlanceReplay,
      prepareReaderControls: prepareReaderControls,
      clearGlanceSelection: clearGlanceSelection,
      glanceReplayTurn: glanceReplayTurn,
      _deps: deps
    };
  }

  var api = { createCallEngine: createCallEngine };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.CallEngine = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
