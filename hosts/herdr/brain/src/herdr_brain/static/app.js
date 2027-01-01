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
  /* P132-13 S4: the composer's per-pane drafts (pane id → text) and the
   * pane whose text sits in the box. Declared here, with the elements, so
   * no render can run before they exist. */
  var replyDrafts = {};
  var replyDraftPane = null;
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
  var permissionBox = $("pane-permission");
  var permissionWhat = $("pane-permission-what");
  var permissionOnce = $("pp-once");
  var permissionAlways = $("pp-always");
  var permissionReject = $("pp-reject");
  var holdBox = $("hook-permission");
  var holdWhat = $("hook-permission-what");
  var holdAllow = $("hp-allow");
  var holdDeny = $("hp-deny");
  var holdInput = $("hook-permission-input");
  var holdMore = $("hook-permission-more");
  var holdOptions = $("hook-permission-options");
  var holdOptionHint = $("hook-permission-option-hint");
  var holdBinary = $("hook-permission-binary");
  var holdNote = $("hook-permission-note");
  var mirrorScreen = $("mirror-screen");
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
  var actionsPaletteBtn = $("actions-palette-btn");
  var settingsCloseBtn = $("settings-close");
  var convSheet = $("conv-sheet");
  var convBackdrop = $("conv-backdrop");
  var callsBackdrop = $("calls-backdrop");
  var callsOpenBtn = $("calls-open");
  var callsCloseBtn = $("calls-close");
  var callsSheetEl = $("calls-section");
  var callsSheetOpen = false;
  /* Sheet open-flags (PN-22: these rode the monolith's call-state block,
   * which moved to call-engine.js; the flags stay with their sheets). */
  var settingsOpen = false;
  var pendingSheetOpen = false;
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
  /* Pane-card + /view render state (app-owned; the herd sheet reads the
   * lastEffectivePane one through injected accessors). */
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
    CallEngineUI.sessionIdSet(data.call_id);
    try { localStorage.setItem(SESSION_KEY, CallEngineUI.sessionIdGet()); } catch (err) { /* private mode */ }
    if (stale) return;  // older snapshot: the newer local/shared intent stays
    if (typeof data.revision === "number") sharedRevision = data.revision;
    serverStreamsAsk = data.streaming_ask === true;
    if (typeof data.pane_id === "string" && data.pane_id) {
      var paneChanged = data.pane_id !== selectedPane;
      selectedPane = data.pane_id;
      try { localStorage.setItem(PANE_KEY, selectedPane); } catch (err) { /* private mode */ }
      if (paneChanged) resetProjectCommandsOnPaneChange();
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

  /* PN-09 S4: a relayed push lands as /?pane_id=<id>&h=<member>. The
   * `h` value is the machine name the event came from (the crew peer's
   * enrolled name, untrusted text) — the boot's honesty check before
   * the chat switch. */
  function deepLinkHost() {
    try {
      var m = window.location.search.match(/[?&]h=([^&]+)/);
      return m ? decodeURIComponent(m[1]) : null;
    } catch (err) { return null; }
  }

  /* The host-aware pane deep link (PN-09 S4). Without `h` the plain
   * pane link keeps the pre-PN-09 behavior byte-for-byte. With `h` the
   * host is VERIFIED against the live crew view before anything moves
   * (the bounded verdict below): an unknown or unreachable machine —
   * or one that cannot be verified because the herd never answered —
   * gets an honest localized toast and NOTHING is sent (no selection,
   * no publish POST). */
  function applyPaneDeepLink() {
    var linked = deepLinkPane();
    var host = deepLinkHost();
    /* PN-43 S3: a hand-crafted ?gate=<id>&h=<member> link keeps BOTH.
     * The ONE replaceState below cleans the whole query, so the gate is
     * consumed HERE — before the cleanup — and handed to the honest
     * gate resolver (recoverGate arms only on THE live gate; the card
     * never approves anything). Only the h-carrying form consumes the
     * gate: the plain ?gate= cold start keeps its PN-08 boot path, and
     * ?gate= next to ?pane_id= without h behaves exactly as before. */
    var gate = host ? deepLinkGate() : null;
    if (!linked && !host) return;
    try { history.replaceState(null, "", "/"); } catch (err) { /* offline origin */ }
    if (gate) openGateDeepLink(gate);
    if (!host) {
      if (linked && linked !== selectedPane) selectAgent(linked);
      return;
    }
    verifyHerdHost(host, function () {
      if (linked && linked !== selectedPane) selectAgent(linked);
    });
  }

  /* The bounded host verdict (PN-09 S4 boot path, PN-43 S1 focus path):
   * ONE helper for both — it waits (bounded) for a REAL /herd answer,
   * then judges the host against the live crew view. Unknown,
   * unreachable or unverifiable machines get the honest localized
   * toast and NOTHING is sent; onKnown runs ONLY for a host the crew
   * actually knows, so each caller decides what a known host unlocks
   * (the boot selects its linked pane; the focus message switches to
   * the tapped one). An offline boot is not an unknown crew. */
  function verifyHerdHost(host, onKnown) {
    var waitedMs = 0;
    var HERD_WAIT_MS = 10000;  // two full poll beats, then answer honestly
    var timer = setInterval(function () {
      if (!HerdSheetUI.herdKnownGet() && waitedMs < HERD_WAIT_MS) {
        waitedMs += 250;
        return;
      }
      clearInterval(timer);
      if (!HerdSheetUI.herdKnownGet()) {
        showToast(t("push.host_unverified", { host: host }), 6000);
        return;
      }
      var verdict = HerdSheetUI.hostState(
        host, HerdSheetUI.lastHerdGet(), HerdSheetUI.lastPeersGet());
      if (verdict === "unreachable") {
        showToast(t("push.host_unreachable", { host: host }), 6000);
        return;
      }
      if (verdict !== "known") {
        showToast(t("push.host_unknown", { host: host }), 6000);
        return;
      }
      onKnown();
    }, 250);
  }

  /* Resolve a requested gate id into THE approval card: recoverGate
   * arms only when /approval/current returns that exact live gate; any
   * other answer (resolved, expired, unknown, offline) is an honest
   * message — never a wrong gate rendered as the requested one. */
  function openGateDeepLink(gateId) {
    if (!gateId) return;
    approvalFlow.recoverGate(gateId, CallEngineUI.sessionIdGet()).then(function (payload) {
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
      return approvalFlow.recover(CallEngineUI.sessionIdGet());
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
    if (HerdSheetUI.convSheetOpenGet() && !st.herdrConvSheet) {
      HerdSheetUI.convSheetOpenSet(false);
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
    if (walkyUI && walkyUI.isBroadcastOpen && walkyUI.isBroadcastOpen() && !st.herdrWalkyBroadcast) {
      walkyUI.closeBroadcastFromHistory();
    }
    if (walkyUI && walkyUI.isOpen() && !st.herdrWalkySheet && !st.herdrWalkyBroadcast &&
        !(walkyUI.isBroadcastOpen && walkyUI.isBroadcastOpen())) {
      walkyUI.closeFromHistory();
    }
    if (sentUI && sentUI.isOpen() && !st.herdrSentSheet) sentUI.closeFromHistory();
    if (paneActionsUI && paneActionsUI.isOpen() && !st.herdrPaneActionsSheet) paneActionsUI.closeFromHistory();
    if (CallEngineUI.drawerOpenGet() && !st.herdrDrawer && !st.herdrConvSheet && !st.herdrSettings && !st.herdrCallsSheet) {
      CallEngineUI.drawerOpenSet(false);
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
    /* P132-52: the global actions palette is the topmost surface while
     * it is open (its own field stops propagation when focused there);
     * with the focus outside it, this Escape closes the palette alone. */
    if (actionsPaletteUI && actionsPaletteUI.isOpen()) { actionsPaletteUI.close(); return; }
    /* P132-13 S3: the expanded composer is the topmost surface. The «/»
     * palette, when open, owns this Escape (it ran on the textarea first
     * and prevented the default): that closes the palette alone. A focus
     * inside the layer never reaches this line — the layer's own handler
     * collapses it and stops propagation — so this is the desktop case of
     * a tap next to the column having moved the focus out. */
    if (composerExpandedUI && composerExpandedUI.isOpen() && !event.defaultPrevented) {
      composerExpandedUI.close("escape");
      return;
    }
    if (paneActionsUI && paneActionsUI.isOpen()) { paneActionsUI.close(); return; }
    if (walkyUI && walkyUI.isBroadcastOpen && walkyUI.isBroadcastOpen()) { walkyUI.closeBroadcast(); return; }
    if (walkyUI && walkyUI.isOpen()) { walkyUI.close(); return; }
    if (sentUI && sentUI.isOpen()) { sentUI.escape(); return; }
    if (newSheetOpen) { closeNewSheet(); return; }
    if (callsSheetOpen) { closeCallsSheet(); return; }
    if (pendingSheetOpen) { closePendingSheet(); return; }
    if (HerdSheetUI.convSheetOpenGet() && !settingsOpen) { closeConvSheet(); return; }
    if (settingsOpen) { closeSettings(); return; }
    if (CockpitUI.cockpitFullscreenGet()) { setCockpitFullscreen(false); return; }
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


  document.addEventListener("visibilitychange", function () {
    /* Chrome silently drops wake locks on tab hide: re-acquire mid-call.
     * Android also freezes timers while the PWA is backgrounded or the
     * screen is off, so the 5s poll may be dead on return: repaint every
     * surface at once the moment the app is visible again. */
    if (document.visibilityState === "visible") {
      if (CallEngineUI.isInCallGet()) requestWakeLock();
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
          if (typeof drawer !== "undefined" && drawer && CallEngineUI.drawerOpenGet()) {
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
            if (CallEngineUI.isInCallGet() && (CallEngineUI.callStateGet() === "listening" || CallEngineUI.callStateGet() === "confirming")) {
              stopListening();
              setCallState("speaking");
            }
          } else if (CallEngineUI.isInCallGet() && CallEngineUI.callStateGet() === "speaking" && !CallEngineUI.audioBusyGet() && !CallEngineUI.speechCtlGet().activeId()) {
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
    var state = CallEngineUI.karaokeCtlGet().state();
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
    return turn && conv.contains(turn) && !event.target.closest(CallEngineUI.readerNativeControl) ? control : null;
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
  function addAnnouncementTurn(label, text, html) {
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
    if (html) {
      var content = document.createElement("div");
      content.className = "reader-content";
      if (reader.mountTurn(content, { text: text || "", html: html })) {
        turn.classList.add("has-rendered");
        turn.appendChild(content);
      }
    }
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
    /* P132-64: per-pane cache watch toggle tracks ONLY live viewed panes. */
    var liveWatchPane = (viewed && herdEntry(viewed)) ? viewed : null;
    if (liveWatchPane !== cacheWatchPane) {
      cacheWatchPane = liveWatchPane;
      syncCacheWatchBtn();
    }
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
    /* P132-13 S4: the expanded composer follows the composer's pane. It
     * collapses FIRST — the shared draft node is back in the form before
     * the per-pane swap below touches its value — and that swap stashes
     * the outgoing pane's text instead of wiping it (no silent wipe). */
    if (replyTarget !== lastReplyTarget && composerExpandedUI) composerExpandedUI.close("pane");
    if (replyTarget && replyDraftPane !== replyTarget) swapReplyDraft(replyTarget);
    if (replyTarget) replyForm.setAttribute("data-pane", replyTarget);
    else replyForm.removeAttribute("data-pane");
    replyForm.classList.toggle("hidden", !replyTarget);
    /* P132-07: the sent-line chips and sheet follow the composer's pane
     * (a change closes the sheet and drops the previous pane's chips). */
    if (sentUI) sentUI.setPane(replyTarget);
    /* P132-15: the draft's attachments follow the composer's pane too. */
    if (attachmentsUI) attachmentsUI.setPane(replyTarget);
    /* P132-19: the held rows follow the composer's pane (each pane shows
     * its own queue from sessionStorage), and «Retener» is offered only
     * while that pane is working — the herd row Brain already reads for
     * the Stop button. */
    if (holdQueueUI) {
      holdQueueUI.setPane(replyTarget);
      var holdRow = replyTarget ? herdEntry(replyTarget) : null;
      holdQueueUI.setWorking(!!(holdRow && holdRow.agent_status === "working"));
    }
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
      /* P132-13: the composer (re)appeared or retargeted — a restored
       * draft is measured now that the box has layout. */
      resizeReplyInput();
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
    if (walkyUI) walkyUI.setTarget(viewed && msgSession ? { pane: viewed, session: msgSession } : null);

    var keysTarget = viewed && (viewedBlocked || modalHeld) ? viewed : null;
    /* A NEW dialog (different pane, or the pad reappearing) starts from the
     * neutral hint; the acknowledgement of the last key must survive polls. */
    if (keysTarget !== lastKeysTarget) {
      lastKeysTarget = keysTarget;
      setKeysHint(KEYS_HINT_DEFAULT);
    }
    /* P132-20: staged keys belong to ONE pane's dialog — a target change
     * (another pane, or the pad going away) drops them and disarms the
     * send, so a sequence never crosses panes. A repeat paints nothing. */
    if (keysQueueUI) keysQueueUI.setTarget(keysTarget);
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
  /* P132-19: the held queue's delivery seam. The signature below stays
   * EXACTLY `sendComposerReply(steer)` — it is the composer's pinned
   * contract and every other caller is untouched. A held row's
   * «Enviar ahora»/«Steer» puts `{ text, onSettled }` here right before
   * calling it; the function takes it on entry (synchronous, once, never
   * left behind), so the row's text rides the SAME guard → POST →
   * receipt → tracker path while the composer's own draft is never read
   * nor cleared, and onSettled({ ok, status, detail }) reports the POST's
   * outcome so the strip removes the row only once it landed. */
  var heldSendSlot = null;

  function sendComposerReply(steer) {
    var held = heldSendSlot;
    heldSendSlot = null;
    /* P132-13 S3: whatever sends — the Send button, Enter, Ctrl/Cmd+Enter,
     * a palette pick, the dock or the Steer hold — leaves the expanded
     * layer first, so the guard's card and the receipt paint over the
     * INLINE composer. The draft node is back in the form before the text
     * is read below. */
    if (composerExpandedUI && composerExpandedUI.isOpen()) composerExpandedUI.close("send");
    var paneId = replyForm.getAttribute("data-pane");
    /* P132-15: the FINAL text — every ready attachment marker swapped for
     * the path the server returned. The guard below reads this exact text. */
    var text = held && typeof held.text === "string"
      ? held.text.trim()
      : (attachmentsUI ? attachmentsUI.compose(replyInput.value) : replyInput.value).trim();
    /* The chips that exist when THIS send starts: a confirmed send releases
     * exactly these, never an attachment added while it is in flight. */
    var sentChips = held ? [] : (attachmentsUI ? attachmentsUI.ids() : []);
    if (!paneId || !text || replySend.disabled) {
      if (held && typeof held.onSettled === "function") held.onSettled({ ok: false, status: 0 });
      return;
    }
    if (!held && attachmentsUI && attachmentsUI.pending() > 0) {
      showToast(t("attach.wait"), 3000);
      return;
    }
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
      var request = {
        id: "composer:" + paneId,
        match: destructive,
        text: text,
        onConfirm: function () { performComposerSend(steer, paneId, text, sentChips, held); },
      };
      /* P132-19: a held tap disabled its row's actions until the send
       * settles. A DISMISSED card never reaches onConfirm, so it settles
       * the tap here — nothing sent, status 0 — and the row is usable
       * again. confirm.js routes every exit (the button, Escape, a pane
       * change, a superseding request) through this one callback. */
      if (held && typeof held.onSettled === "function") {
        request.onCancel = function () { held.onSettled({ ok: false, status: 0 }); };
      }
      var requested = card && card.request(request);
      if (!requested) {
        showToast(t("confirm.not_sent"), 4000);
        if (held && typeof held.onSettled === "function") held.onSettled({ ok: false, status: 0 });
      }
      return;
    }
    performComposerSend(steer, paneId, text, sentChips, held);
  }

  /* The confirmed send itself: unchanged wire shape and painting, it
   * only moved behind the guard's second tap (PN-06). */
  function performComposerSend(steer, paneId, text, sentChips, held) {
    replySend.disabled = true;
    if (steer) showToast(t("reply.steering"), 3000);
    /* P132-19: the held seam's answer. ok turns true only after the
     * brain took the text AND the receipt painted; the detail is the
     * same line the failure toast shows. */
    var settle = held && typeof held.onSettled === "function" ? held.onSettled : null;
    var outcome = { ok: false, status: 0, detail: "" };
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
          outcome.status = resp.status;
          return resp.json().then(function (body) {
            /* The text left the phone either way: a surviving draft
             * lives in the pane's input line now, and re-sending the
             * composer text would duplicate it. (P132-13: the literal
             * clear stays — attachments.test.js pins it ahead of the chip
             * release — and the box's height follows it.) P132-19: a
             * HELD send never read the box, so it never clears it. */
            if (!held) {
              replyInput.value = "";
              resizeReplyInput();
            }
            /* P132-15: the markers left with the text; THIS send's chips and
             * their objectURLs go with them. A chip added while the send was
             * in flight stays, marker restored. */
            if (attachmentsUI) attachmentsUI.release(sentChips);
            /* P132-07: the brain confirmed the send, so its sent log has a
             * new line: the suggestion chips read it again. */
            if (sentUI) sentUI.noteSent(paneId);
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
            outcome.ok = true;
            return null;
          }, function () {
            /* POST-13B (ff2d6b14): HTTP 200 with invalid JSON is still a
             * failed send — record the failure so the streak sees it. */
            recordSendOutcome(paneId, false);
            return null;
          });
        }
        maybeOfferPairing(resp);
        outcome.status = resp.status;
        return resp.json().then(
          function (body) { return body && body.detail; },
          function () { return null; }
        ).then(function (detail) {
          var line = typeof detail === "string" ? detail : "error " + resp.status;
          outcome.detail = line;
          /* PN-01 S3: a pairing 403 names the lock, not a generic error. */
          showToast(
            resp.status === 403
              ? t("reply.fail_locked")
              : t("reply.fail", { detail: line }),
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
      .then(function () {
        replySend.disabled = false;
        if (settle) settle(outcome);
      });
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

  /* Brain message, operator half (P132-03): the header ✉ opens
   * #walky-sheet (walky.js) — the viewed pane's message log, a live
   * composer that sends through POST /msg/send addressed to
   * pane#session (the session token pins WHICH conversation the
   * operator meant, so a replaced agent refuses the message instead of
   * a stranger receiving it) and the Cancelar / Descartar hold exits.
   * Reads ride readFetch (GET /msg/pane, never the consuming inbox),
   * writes ride writeFetch; nothing is fetched until the sheet opens.
   * walky.js owns every message byte as text nodes; this file only
   * feeds it the viewed pane (render) and the shared Escape / Android
   * back handlers. */
  var walkyUI = window.WalkyUI
    ? window.WalkyUI.create({
      doc: document,
      readFetch: readFetch,
      writeFetch: writeFetch,
      t: t,
      toast: function (text, durationMs) { showToast(text, durationMs); }
    })
    : null;

  /* Sent lines (P132-07): the 🕘 button in the composer opens #sent-sheet
   * (sent.js) — the composer pane's recorded lines, searchable, with a
   * forget per row and a confirmed «clear all» — and the chips above the
   * composer offer them while typing. A row or chip tap only FILLS the
   * composer (same seam as the dock's fill); sending stays the composer's
   * verified path. Reads ride readFetch (GET /sent), the two forget
   * routes ride writeFetch; nothing is fetched at boot. The chips' own
   * Ajustes switch (settingsPanel.sentSuggest) never touches the server
   * log. */
  var sentUI = window.SentUI
    ? window.SentUI.create({
      doc: document,
      readFetch: readFetch,
      writeFetch: writeFetch,
      t: t,
      toast: function (text, durationMs) { showToast(text, durationMs); },
      input: replyInput,
      suggestEnabled: function () {
        return !settingsPanel || settingsPanel.get().sentSuggest !== false;
      },
      fill: function (text) {
        setReplyDraft(text);
        try { replyInput.focus(); } catch (err) { /* detached */ }
      }
    })
    : null;

  /* Attachments (P132-15): paste or the camera button turns an image into a
   * chip with a preview and an `[Imagen #N]` marker at the caret; the file
   * is uploaded (POST /pane/upload, through writeFetch so the device bearer
   * and the pairing recovery apply) on that gesture — never at boot. The
   * composer composes the final text (markers → returned paths) BEFORE the
   * destructive guard reads it. */
  var attachmentsUI = window.Attachments && $("attach-chips")
    ? window.Attachments.create({
      doc: document,
      input: replyInput,
      chips: $("attach-chips"),
      row: $("attach-row"),
      errorEl: $("attach-error"),
      camera: $("attach-camera"),
      fileInput: $("attach-file"),
      writeFetch: writeFetch,
      t: t,
      toast: function (text, durationMs) { showToast(text, durationMs); },
      getPane: function () { return replyForm.getAttribute("data-pane"); }
    })
    : null;

  /* Composer draft seam (P132-25 S3, P132-13 S1): a module hands the pane's
   * composer a ready text — today the diff comments' quote blocks. It is
   * APPENDED after whatever the operator is typing (a blank line between),
   * the conversation tab is shown and the input focused; it NEVER sends —
   * sending stays the composer's verified path. Since P132-13 the composer
   * is a multiline <textarea>, so the text keeps its real line breaks (the
   * old one-line box collapsed them to a space). When the composer is
   * showing another pane it touches nothing and returns false, so a basket
   * never lands on the wrong agent. */
  window.ComposerDraft = {
    append: function (paneId, text) {
      var value = String(text == null ? "" : text);
      if (!value.trim()) return false;
      var composerPane = replyForm ? (replyForm.getAttribute("data-pane") || "") : "";
      if (paneId && composerPane && String(paneId) !== composerPane) return false;
      var current = replyInput.value;
      setReplyDraft(current.trim() ? current + "\n\n" + value : value);
      var agentTab = document.getElementById("tab-agent");
      if (agentTab && agentTab.getAttribute("aria-selected") !== "true") agentTab.click();
      try { replyInput.focus(); } catch (err) { /* detached */ }
      return true;
    }
  };

  /* ---------------- multiline composer (P132-13 S1, S4) ----------------
   * Every programmatic write to the box goes through setReplyDraft so the
   * inline height always follows the text; typing and paste already fire
   * `input`, which resizes too (attachments.js fires it after each marker). */
  function setReplyDraft(text) {
    replyInput.value = text == null ? "" : String(text);
    resizeReplyInput();
  }

  /* Grow through scrollHeight up to REPLY_INPUT_MAX_PX (~6 lines at the
   * default text size: 6 × 22.4px + padding, see the #pane-reply textarea
   * rule), then scroll inside. scrollHeight leaves the border out, so it
   * is added back (the box is border-box). While the expanded layer is
   * open the node lives in #composer-expanded-slot, whose own CSS uncaps
   * it: nothing to measure here. */
  var REPLY_INPUT_MAX_PX = 152;
  function resizeReplyInput() {
    if (!replyInput || (composerExpandedUI && composerExpandedUI.isOpen())) return;
    /* A hidden composer has no layout (scrollHeight reads 0): it is
     * measured when renderPending shows it, never now. */
    if (!replyInput.offsetWidth) return;
    if (!replyInput.value) {
      /* Empty: the box is its CSS minimum, the single-line row. Nothing is
       * measured here because Chromium counts the PLACEHOLDER's wrapped
       * lines in scrollHeight — the narrow 390px row would grow to two. */
      replyInput.style.height = "";
      replyInput.style.overflowY = "hidden";
      return;
    }
    replyInput.style.height = "auto";
    var cs = window.getComputedStyle ? window.getComputedStyle(replyInput) : null;
    var border = cs ? (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0) : 0;
    var wanted = replyInput.scrollHeight + border;
    var capped = wanted > REPLY_INPUT_MAX_PX;
    replyInput.style.height = Math.min(wanted, REPLY_INPUT_MAX_PX) + "px";
    replyInput.style.overflowY = capped ? "auto" : "hidden";
  }

  /* One draft per pane, in memory for this page's life. The composer used
   * to wipe its text whenever it retargeted; S4 forbids that silent wipe.
   * P132-15's edge is kept: a draft that still carries attachments drops
   * together with its chips (they are revoked on this same pane change),
   * so a restored draft never shows a marker with no image behind it. */
  function swapReplyDraft(nextPane) {
    if (replyDraftPane) {
      var carriesAttachments = attachmentsUI && attachmentsUI.ids().length > 0;
      replyDrafts[replyDraftPane] = carriesAttachments ? "" : replyInput.value;
    }
    setReplyDraft(nextPane && typeof replyDrafts[nextPane] === "string" ? replyDrafts[nextPane] : "");
    replyDraftPane = nextPane;
  }
  replyInput.addEventListener("input", resizeReplyInput);
  if (window.addEventListener) {
    var replyResizeFrame = 0;
    window.addEventListener("resize", function () {
      if (replyResizeFrame) return;
      replyResizeFrame = window.requestAnimationFrame
        ? window.requestAnimationFrame(function () { replyResizeFrame = 0; resizeReplyInput(); })
        : setTimeout(function () { replyResizeFrame = 0; resizeReplyInput(); }, 50);
    });
  }

  /* The form's own submit handler (above) is THE send path; Enter rides it
   * through a cancelable submit event — there is no second send code. */
  function submitReplyForm() {
    var event = document.createEvent("Event");
    event.initEvent("submit", true, true);
    replyForm.dispatchEvent(event);
  }

  /* ---- the expanded layer (P132-13 S2) ----
   * window.ComposerExpanded moves the ONE draft node into
   * #composer-expanded while the layer is open (nothing to sync). Created
   * only when the module and its markup are both here: without either the
   * composer simply stays inline. Its Send is the composer's verified path
   * (guard included); collapsing re-measures the inline height. */
  var composerExpandedUI = window.ComposerExpanded && $("composer-expanded")
    ? ComposerExpanded.create({
      doc: document,
      overlay: $("composer-expanded"),
      slot: $("composer-expanded-slot"),
      input: replyInput,
      home: replyForm,
      homeBefore: $("pane-stop"),
      expandBtn: $("reply-expand"),
      collapseBtn: $("composer-expanded-collapse"),
      sendBtn: $("composer-expanded-send"),
      send: function () { sendComposerReply(false); },
      onToggle: function (isOpen, reason) { if (!isOpen) resizeReplyInput(); }
    })
    : null;

  /* ---- the held queue (P132-19) ----
   * window.HoldQueue stages up to 3 drafts per pane in sessionStorage
   * while the pane is working («Retener», zero POSTs) and paints them as
   * rows above the composer. The module decides WHEN a row leaves (only
   * once its delivery settled ok); this wiring owns everything it
   * delegates: the guard on «Retener», the verified delivery, the text's
   * return on «Cancelar» and the pane/working state the composer already
   * knows in renderPending. Created only when the module and its markup
   * are both here: without either the composer simply has no queue. */
  var holdQueueUI = window.HoldQueue && $("hold-strip")
    ? window.HoldQueue.createHoldQueue({
      doc: document,
      strip: $("hold-strip"),
      holdBtn: $("pane-hold"),
      t: t,
      toast: function (text, durationMs) { showToast(text, durationMs); },
      getPane: function () { return replyForm.getAttribute("data-pane"); },
      deliver: function (item, steer, settled) {
        /* The verified path reads the row's text, not the box. Any
         * refusal keeps the row: say the text is still held, with the
         * server's own line (a 422 on Steer names the harness). A status
         * of 0 is a tap refused before it left — a send already in
         * flight, or the guard card dismissed — nothing to explain. The
         * card's cancel and a refused card can both report one tap:
         * settled exactly once. */
        var settledOnce = false;
        var done = function (result) {
          if (settledOnce) return;
          settledOnce = true;
          if (!result.ok && result.status) {
            showToast(t(steer && result.status === 422 ? "hold.steer_refused" : "hold.kept", result), 6000);
          }
          settled(result);
        };
        heldSendSlot = { text: item.text, onSettled: done };
        sendComposerReply(steer);
      },
      restore: function (item) {
        /* S4: the existing draft seam APPENDS after whatever is being
         * typed (never overwrites) and re-measures the box; its refusal
         * (another pane's composer) keeps the row. */
        return window.ComposerDraft.append(replyForm.getAttribute("data-pane"), item.text);
      },
      onRepaint: function () {
        /* The rows changed the composer's height: the floating #sent-bar
         * is placed at the composer's bottom edge (sent.js placeBar) and
         * would otherwise sit stale on top of the textarea. repaint()
         * re-places it from the chips already in memory — no read. */
        if (sentUI) sentUI.repaint();
      }
    })
    : null;

  /* «Retener» (S1): the FINAL text — every ready marker swapped for its
   * path, exactly like a send — goes through the destructive guard FIRST
   * (fail-closed: the card's confirm stages, a refused card stages
   * nothing and the draft stays), then the queue takes it and the box
   * clears like after a send, its chips with it. Zero HTTP requests:
   * the queue is sessionStorage. */
  function retainComposerText() {
    var paneId = replyForm.getAttribute("data-pane");
    var raw = replyInput.value;
    var text = (attachmentsUI ? attachmentsUI.compose(raw) : raw).trim();
    if (!paneId || !text) return;
    if (attachmentsUI && attachmentsUI.pending() > 0) {
      showToast(t("attach.wait"), 3000);
      return;
    }
    var chips = attachmentsUI ? attachmentsUI.ids() : [];
    var stage = function () {
      var result = holdQueueUI.stage(text);
      if (!result.ok) return;  /* the strip already said why (S5) */
      setReplyDraft("");
      if (attachmentsUI) attachmentsUI.release(chips);
      /* The box shrank AFTER the strip's paint re-placed the floating
       * bar: follow the composer's new edge once more. */
      if (sentUI) sentUI.repaint();
      showToast(t("hold.staged"), 2500);
    };
    var destructive = window.DestructiveGuard ? window.DestructiveGuard.isDestructiveInput(text) : null;
    if (destructive) {
      var card = confirmCardFor();
      var requested = card && card.request({
        id: "composer:" + paneId,
        match: destructive,
        text: text,
        onConfirm: stage,
      });
      if (!requested) showToast(t("confirm.not_sent"), 4000);
      return;
    }
    stage();
  }
  if (holdQueueUI && $("pane-hold")) $("pane-hold").addEventListener("click", retainComposerText);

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
      if (!button) return;
      /* P132-20: in staging mode the tap adds a chip instead of leaving. */
      if (keysQueueUI && keysQueueUI.staging()) keysQueueUI.stage(button.getAttribute("data-key"));
      else sendKey(button);
    });  }

  /* ---- key-sequence staging (P132-20) ----
   * window.KeysQueue turns the pad into a stager behind its «Secuencia»
   * toggle: each tap adds a chip and «Enviar secuencia» posts the WHOLE
   * list in ONE POST /pane/keys — the same route, allowlist and
   * 1..MAX_SEND_KEYS contract the direct tap above rides (nothing
   * widens), so the echo repaints exactly like after a direct tap. The
   * direct path stays the default and is untouched. A sequence holding a
   * line-killing chord (ctrl+u, ctrl+k) arms the send through the Stop
   * button's own two-tap machine (first tap arms, the second sends; any
   * edit, clear, pane switch or the timeout disarms) — the strip owns
   * WHEN a send leaves; this wiring owns the request itself: the device
   * auth, the honest failure toast (chips kept, nothing lost) and the
   * refreshState() repaint. Created only when the module and its markup
   * are both here: without either the pad is simply the direct pad. */
  var keysQueueUI = window.KeysQueue && $("keys-queue")
    ? window.KeysQueue.createKeysQueue({
      doc: document,
      strip: $("keys-queue"),
      toggle: $("keys-queue-toggle"),
      count: $("keys-queue-count"),
      clearBtn: $("keys-queue-clear"),
      sendBtn: $("keys-queue-send"),
      chipsBox: $("keys-queue-chips"),
      extraBox: $("keys-queue-extra"),
      pad: keysPad,
      t: t,
      toast: function (text, durationMs) { showToast(text, durationMs); },
      getPane: function () { return replyKeys.getAttribute("data-pane"); },
      setBusy: function (busy) {
        keysBusy = busy;
        setKeysPadBusy(busy);
      },
      send: function (keys, paneId, done) {
        fetch("/pane/keys", withDeviceAuth({
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pane_id: paneId, keys: keys })
        }))
          .then(function (resp) {
            if (resp.ok) return { ok: true, status: resp.status };
            setKeysHint(KEYS_HINT_DEFAULT);
            maybeOfferPairing(resp);
            return resp.json().then(
              function (body) { return body && body.detail; },
              function () { return null; }
            ).then(function (detail) {
              /* S4: a 422 is a brain with another cap or allowlist — the
               * server's own line, said out loud; the chips stay to fix. */
              showToast(t(resp.status === 422 ? "keys.seq_refused" : "keys.seq_fail", {
                detail: typeof detail === "string" ? detail : "error " + resp.status
              }), 6000);
              return { ok: false, status: resp.status };
            });
          })
          .catch(function () {
            setKeysHint(KEYS_HINT_DEFAULT);
            showToast(t("keys.seq_fail_offline"), 6000);
            return { ok: false, status: 0 };
          })
          .then(done);
      },
      onSent: function (count) {
        /* The direct tap's own shape: acknowledge BEFORE the re-read,
         * then refresh now — the dialog usually closes or advances here
         * — instead of waiting a whole 5s poll beat for the echo. */
        setKeysHint(t("keys.seq_sent", { n: count }));
        refreshState();
      }
    })
    : null;

  permissionOnce.addEventListener("click", function () { sendPermission("once"); });
  permissionAlways.addEventListener("click", function () { sendPermission("always"); });
  permissionReject.addEventListener("click", function () { sendPermission("reject"); });

  /* ---------------- held Claude hook permissions (f7e S3) --------------
   * A Claude pane whose PreToolUse hook is blocked on the brain socket.
   * Global — unlike the pane permission box above, the held request can
   * belong to any Claude pane, not just the viewed one — so it rides the
   * 5s state beat. The card answers the OLDEST hold first (the broker
   * lists oldest-first); more pending shows a count, answered cards
   * refresh on the same beat.
   *
   * P132-66b (Collie parity): the card shows the REAL input — the server
   * masks it whole and cuts it to 8 lines before it reaches the wire —
   * in a <pre>, one button per option the hook declared, a 400 ms
   * tap-guard when the card appears or the top hold changes, and an
   * honest in-card note for a guarded tap or a failed answer. Every
   * dynamic string is written with textContent: a markup payload in the
   * input, an option label or a description stays literal text. */
  var HOLD_TAP_GUARD_MS = 400;
  var HOLD_INPUT_MAX_LINES = 8;
  var holdsPending = [];
  var holdsBusy = false;
  /* The request the card shows and when it came up: a new request_id
   * restarts the tap-guard and drops the previous note. */
  var holdShownId = null;
  var holdShownAt = 0;
  /* The options row is rebuilt only for a new request, so a 5s beat
   * never yanks focus or hover off a button under the operator's thumb. */
  var holdOptionsBuiltFor = null;
  var holdsNote = null;
  var holdsClock = function () { return Date.now(); };
  /* P132-67 (Collie parity): the yes to a DESTRUCTIVE hold is never a
   * single tap. An allow option — or the binary Permitir — is a 1.5 s
   * hold (or a second Enter/Space) while the command the hook would let
   * run trips the reviewed lexicon (destructive.js) or its own words
   * name a destructive act / a standing permission. Deny is never held.
   * The binary button is static markup, so its gate is mounted per card
   * (resetKey: a new request_id unmounts the old one first) and the
   * static click listener below yields to it. */
  var hpAllowHold = null;
  var holdOptionHolds = [];

  function holdCommandOf(first) {
    return [first.tool_input, first.summary].filter(function (part) {
      return typeof part === "string" && part;
    }).join("\n");
  }

  function mountHoldAllowGate(first) {
    unmountHoldAllowGate();
    if (!window.Dialogs || !window.Dialogs.createHoldButton) return;
    var verdict = window.Dialogs.isDestructiveOption(
      { label: t("holdpermission.allow") },
      { command: holdCommandOf(first), decision: "allow" });
    if (!verdict) return;
    hpAllowHold = window.Dialogs.createHoldButton({
      button: holdAllow,
      title: window.Dialogs.holdTitle(verdict.reason),
      onFire: function () { answerHold("allow", t("holdpermission.allow")); },
    });
  }

  function unmountHoldAllowGate() {
    if (hpAllowHold) hpAllowHold.destroy();
    hpAllowHold = null;
  }

  function destroyHoldOptionHolds() {
    for (var i = 0; i < holdOptionHolds.length; i++) holdOptionHolds[i].destroy();
    holdOptionHolds = [];
  }

  function setHoldGateEnabled(flag) {
    if (hpAllowHold) hpAllowHold.setEnabled(flag);
    for (var i = 0; i < holdOptionHolds.length; i++) holdOptionHolds[i].setEnabled(flag);
  }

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

  /* The input view: at most HOLD_INPUT_MAX_LINES lines (the server
   * already cut to 8; the cap here is defence in depth) and the count
   * of every line not shown — the server's plus any cut here. */
  function projectHoldInput(first) {
    var text = typeof first.tool_input === "string" ? first.tool_input : "";
    var lines = text ? text.replace(/\r\n?/g, "\n").split("\n") : [];
    var shown = lines.slice(0, HOLD_INPUT_MAX_LINES).join("\n");
    var serverExtra = Number(first.tool_input_extra_lines);
    var extra = (isFinite(serverExtra) && serverExtra > 0 ? Math.floor(serverExtra) : 0) +
      Math.max(0, lines.length - HOLD_INPUT_MAX_LINES);
    return { shown: shown, extra: extra };
  }

  /* One button per declared option. Only an explicit `allow`/`deny`
   * decides anything: an option the hook left without a decision is
   * shown disabled (the binary protocol has no "option index" to send
   * and inventing `allow` would fail open on a security card). The
   * binary Permitir/Denegar row hides only when the decided options
   * cover BOTH decisions — the operator always keeps a way to deny. */
  function renderHoldOptions(first) {
    destroyHoldOptionHolds();
    while (holdOptions.firstChild) holdOptions.removeChild(holdOptions.firstChild);
    var options = Array.isArray(first.options) ? first.options : [];
    var command = holdCommandOf(first);
    var sawAllow = false;
    var sawDeny = false;
    var sawUndecided = false;
    options.forEach(function (opt) {
      if (!opt || typeof opt !== "object") return;
      var label = typeof opt.label === "string" ? opt.label : "";
      if (!label.trim()) return;
      var decision = (opt.decision === "allow" || opt.decision === "deny") ? opt.decision : null;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "hp-option";
      if (typeof opt.id === "string" && opt.id) btn.setAttribute("data-option-id", opt.id);
      var labelNode = document.createElement("span");
      labelNode.className = "hp-option-label";
      labelNode.textContent = label;
      btn.appendChild(labelNode);
      if (typeof opt.description === "string" && opt.description.trim()) {
        var desc = document.createElement("span");
        desc.className = "hp-option-desc";
        desc.textContent = opt.description;
        btn.appendChild(desc);
      }
      if (!decision) {
        btn.setAttribute("data-undecided", "1");
        btn.setAttribute("aria-disabled", "true");
        btn.setAttribute("title", t("holdpermission.option_no_decision"));
        btn.disabled = true;
        sawUndecided = true;
      } else {
        btn.setAttribute("data-decision", decision);
        if (decision === "allow") sawAllow = true;
        if (decision === "deny") sawDeny = true;
        var verdict = window.Dialogs && window.Dialogs.createHoldButton
          ? window.Dialogs.isDestructiveOption(opt, { command: command, decision: decision })
          : null;
        if (verdict) {
          /* P132-67: held — no instant listener; the gate answers. */
          holdOptionHolds.push(window.Dialogs.createHoldButton({
            button: btn,
            title: window.Dialogs.holdTitle(verdict.reason),
            onFire: function () { answerHold(decision, label); },
          }));
        } else {
          btn.addEventListener("click", function () { answerHold(decision, label); });
        }
      }
      holdOptions.appendChild(btn);
    });
    holdBinary.classList.toggle("hidden", sawAllow && sawDeny);
    holdOptionHint.textContent = sawUndecided ? t("holdpermission.option_no_decision_hint") : "";
    holdOptionHint.classList.toggle("hidden", !sawUndecided);
  }

  /* Busy disables every button; the undecided ones stay disabled, and
   * P132-67: an answer in flight ends every live hold. */
  function setHoldButtonsDisabled(flag) {
    var buttons = holdBox.querySelectorAll("button");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].disabled = Boolean(flag) || buttons[i].getAttribute("data-undecided") === "1";
    }
    setHoldGateEnabled(!Boolean(flag));
  }

  function setHoldNote(text, tone) {
    holdsNote = text ? { text: text, tone: tone || "info" } : null;
    renderHoldNote();
  }

  function renderHoldNote() {
    holdNote.textContent = holdsNote ? holdsNote.text : "";
    holdNote.classList.toggle("hidden", !holdsNote);
    holdNote.classList.toggle("hp-note-warn", !!holdsNote && holdsNote.tone === "warn");
    holdNote.classList.toggle("hp-note-error", !!holdsNote && holdsNote.tone === "error");
    holdNote.setAttribute("role", holdsNote && holdsNote.tone === "error" ? "alert" : "status");
  }

  function renderHolds() {
    var first = holdsPending[0] || null;
    var show = !!first;
    if (show) {
      var key = String(first.request_id);
      if (key !== holdShownId) {
        holdShownId = key;
        holdShownAt = holdsClock();
        holdsNote = null;
        /* P132-67 resetKey: the card changed — the previous gate is gone
         * and this card's Permitir is held only if its command is. */
        mountHoldAllowGate(first);
      }
      var where = first.pane_id || first.session_id || "";
      var what = (first.tool_name || "?") + ": " + (first.summary || "");
      if (where) what = where + " · " + what;
      if (holdsPending.length > 1) {
        what += "\n+" + (holdsPending.length - 1) + " " + t("holdpermission.more");
      }
      holdWhat.textContent = what;
      var view = projectHoldInput(first);
      holdInput.textContent = view.shown;
      holdInput.classList.toggle("hidden", !view.shown);
      holdMore.textContent = view.extra > 0
        ? t("holdpermission.more_lines", { n: view.extra })
        : "";
      holdMore.classList.toggle("hidden", !(view.extra > 0));
      if (key !== holdOptionsBuiltFor) {
        renderHoldOptions(first);
        holdOptionsBuiltFor = key;
      }
    } else {
      holdShownId = null;
      holdOptionsBuiltFor = null;
      /* No card: no gate outlives it. */
      unmountHoldAllowGate();
      destroyHoldOptionHolds();
    }
    holdBox.classList.toggle("hidden", !show);
    renderHoldNote();
    setHoldButtonsDisabled(holdsBusy);
  }

  function answerHold(decision, label) {
    var current = holdsPending[0];
    if (!current || holdsBusy) return;
    /* S5: a tap within 400 ms of the card appearing — or of the top
     * hold changing under the operator's thumb — is a stray tap, not an
     * answer. It never reaches the network; the card says why. */
    if (holdsClock() - holdShownAt < HOLD_TAP_GUARD_MS) {
      setHoldNote(t("holdpermission.guard"), "warn");
      return;
    }
    holdsBusy = true;
    setHoldNote(null);
    setHoldButtonsDisabled(true);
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
          /* S6: the card stays, the buttons come back, and the note
           * names the option that failed — never a fake OK. */
          setHoldNote(
            resp.status === 403
              ? t("holdpermission.fail_locked_option", { option: label })
              : t("holdpermission.fail_option", {
                  option: label,
                  detail: typeof detail === "string" ? detail : "error " + resp.status
                }),
            "error"
          );
        });
      })
      .catch(function () {
        setHoldNote(t("holdpermission.fail_offline_option", { option: label }), "error");
      })
      .then(function () {
        holdsBusy = false;
        renderHolds();
      });
  }

  holdAllow.addEventListener("click", function () {
    /* P132-67: while Permitir is a hold button its gate answers (this
     * listener was registered first, so it yields here). */
    if (hpAllowHold) return;
    answerHold("allow", t("holdpermission.allow"));
  });
  holdDeny.addEventListener("click", function () {
    answerHold("deny", t("holdpermission.deny"));
  });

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
  /* P132-67 (Collie parity): a destructive option — its words name a
   * destructive act or a standing permission, or the command the dialog
   * asks about trips the reviewed lexicon — is never a single tap: its
   * button is a 1.5 s hold (or a second Enter/Space). The widgets live
   * here so busy can end a live hold and a NEW dialog destroys them
   * with the card: no timer outlives the dialog it was started on. */
  var dialogHolds = [];

  function setDialogHoldsEnabled(flag) {
    for (var i = 0; i < dialogHolds.length; i++) dialogHolds[i].setEnabled(flag);
  }

  function destroyDialogHolds() {
    for (var i = 0; i < dialogHolds.length; i++) dialogHolds[i].destroy();
    dialogHolds = [];
  }

  /* The gate for one painted option button, or null when the tap stays
   * instant (checkbox rows, the free-text row and picker rows post
   * nothing per tap and never earn it). */
  function mountDialogHold(button, structured, option) {
    if (!window.Dialogs || !window.Dialogs.createHoldButton) return;
    var verdict = window.Dialogs.isDestructiveOption(option, {
      question: structured.question,
    });
    if (!verdict) return;
    dialogHolds.push(window.Dialogs.createHoldButton({
      button: button,
      title: window.Dialogs.holdTitle(verdict.reason),
      onFire: function () { answerDialogButton(button); },
    }));
  }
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
    /* P132-67: an answer in flight ends every live hold (a second thumb
     * may still be holding another option). */
    setDialogHoldsEnabled(!busy);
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
         * render it answered, not to this one. P132-67: it also ends
         * every hold of the old one before its buttons leave. */
        lastDialogIdentity = identity;
        setDialogStatus("");
        destroyDialogHolds();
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
          /* P132-67: a destructive option is held, never tapped. */
          if (!dialogMultiSelection && !focusedFeedback && !pickerRow &&
              !(structuredOption && structuredOption.free_text === true)) {
            mountDialogHold(button, structured, structuredOption);
          }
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
      /* P132-67: a hold button answers only through its gate (the widget
       * swallows the click; this is the belt). */
      if (button.getAttribute("data-hold") === "1") return;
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


  function refreshState() {
    /* P132-65 (ADR 0007): the idle lock is a polling PAUSE, never a
     * security gate. While it is paused every fetch of this beat is
     * skipped and nothing else changes — the same shape as the locked
     * back-off below: the poller keeps its normal arm, only the fetches
     * pause. idle.js calls refreshState() itself on resume, after it
     * cleared its own flag, so that one refresh passes this gate. */
    if (idleLock && idleLock.isPaused()) return;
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

  /* P132-65 (ADR 0007): the idle lock — a polling PAUSE cover, never a
   * security gate. 30 visible minutes without a real interaction stop
   * the beat (refreshState skips every tick while paused) and raise the
   * translucent #idle-cover; any pointerdown/keydown, the Resume button
   * or a return to the foreground resumes and refreshes at once. Q25: a
   * live voice call IS activity — the lock never arms or pauses while
   * CallEngine is in a call, because pausing the beat mid-/call/stream
   * could starve the audio gate. onResume calls refreshState() directly
   * (not the throttled refreshOnResume): the visibilitychange handler
   * near the top of this file runs first and would otherwise consume the
   * 1 s throttle while the beat is still gated. Created here, after
   * CallEngineUI (the Q25 predicate) and before the poller's first arm;
   * null until then, which the gate above tolerates. */
  var idleLock = null;

  function startStatePolling() {
    idleLock = window.IdleLock.createIdleLock({
      cover: document.getElementById("idle-cover"),
      resumeBtn: document.getElementById("idle-resume"),
      isCallActive: function () { return CallEngineUI.isInCallGet(); },
      onResume: refreshState,
    });
    idleLock.start();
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

  function showToast(text, durationMs, kind, html, action, group) {
    /* Announcement toasts read "🔊 <label>: <phrase>" phrase by phrase: the
     * label is their dismissal group, so closing one closes the whole
     * announcement instead of re-opening on the next phrase. PN-43 S4:
     * the announcement composition sites (the announcer wrapper below and
     * call-engine's announcement toasts) pass the group EXPLICITLY,
     * derived from the UNPREFIXED announcement text — the untrusted host
     * label can never pollute or defeat the group. Every other call site
     * still derives the group from the text itself, byte-for-byte the
     * pre-PN-43 rule (marker at the start, label up to ": "). Anything
     * else is ungrouped and can never be suppressed. */
    if (group === undefined) {
      group = null;
      if (typeof text === "string" && text.indexOf("\ud83d\udd0a ") === 0) {
        var colon = text.indexOf(": ");
        group = colon > 2 ? text.slice(2, colon) : text;
      }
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
   * the audioBlocked state machine; app.js injects only the seams.
   * PN-09 S3: a relayed crew announcement carries `host` — the machine
   * the event came from. The compact label rides the announcer's OWN
   * showToast seam (composed through herd.host_prefix as plain text,
   * never markup) and is cleared around every dispatch, so an event
   * without host renders byte-for-byte as today. */
  var announcerHostPrefix = "";
  function announcerHostLabel(host) {
    return t("herd.host_prefix", { host: String(host) });
  }
  /* PN-43 S4: the dismissal group derives from the UNPREFIXED
   * announcement text — the same marker→label rule the plain path uses —
   * and rides showToast's explicit group argument, so the untrusted
   * host label can never pollute or defeat the grouping. */
  function announcerToastGroup(text) {
    if (typeof text !== "string" || text.indexOf("\ud83d\udd0a ") !== 0) return null;
    var colon = text.indexOf(": ");
    return colon > 2 ? text.slice(2, colon) : text;
  }
  var announcer = (function () {
    var inner = Announce.createAnnouncer({
      play: function (ann) { enqueueAudio(ann.audio_url, ann); },
      showToast: function (text, durationMs, kind, html, action) {
        showToast(announcerHostPrefix + text, durationMs, kind, html, action,
          announcerToastGroup(text));
      },
      isMuted: muted,
      isInCall: function () { return CallEngineUI.isInCallGet(); },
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
    function withHostPrefix(ann, run) {
      announcerHostPrefix = ann && ann.host ? announcerHostLabel(ann.host) : "";
      try { return run(ann); } finally { announcerHostPrefix = ""; }
    }
    return {
      handle: function (ann) {
        return withHostPrefix(ann, function (a) { inner.handle(a); });
      },
      onPlayRejected: function (ann) {
        return withHostPrefix(ann, function (a) { inner.onPlayRejected(a); });
      },
      unlock: inner.unlock,
      requestUnlock: inner.requestUnlock,
      isBlocked: inner.isBlocked,
    };
  })();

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

  /* Session-only HTML cache for pending avisos (never persisted to
   * localStorage; mounts strictly through reader.mountTurn). */
  var pendingHtmlByText = {};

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
      var pendingHtml = typeof rec.text === "string" ? pendingHtmlByText[rec.text] : null;
      var formattedEl = row.root.querySelector(".pending-formatted");
      if (pendingHtml) {
        if (!formattedEl) {
          formattedEl = document.createElement("div");
          formattedEl.className = "pending-formatted reader-content";
          row.root.insertBefore(formattedEl, row.textEl.nextSibling);
        }
        if (row.renderedHtml !== pendingHtml) {
          if (reader.mountTurn(formattedEl, { text: rec.text, html: pendingHtml })) {
            row.renderedHtml = pendingHtml;
            row.textEl.classList.add("hidden");
            formattedEl.classList.remove("hidden");
          } else {
            row.renderedHtml = null;
            formattedEl.remove();
            row.textEl.classList.remove("hidden");
          }
        }
      } else {
        row.renderedHtml = null;
        if (formattedEl) formattedEl.remove();
        row.textEl.classList.remove("hidden");
      }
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
      var consultUI = CallEngineUI.consultUIGet();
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
    if (typeof ann.text === "string" && typeof ann.html === "string" && ann.html) {
      pendingHtmlByText[ann.text] = ann.html;
    }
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
  var cacheWatchBtn = document.getElementById("cache-watch-btn");
  var cacheWatchPane = null;

  function cacheWatchLabelFor(paneId) {
    var entry = paneId ? herdEntry(paneId) : null;
    if (entry && typeof entry.label === "string" && entry.label) return entry.label;
    if (entry && typeof entry.title === "string" && entry.title) return entry.title;
    return paneId || "";
  }

  function syncCacheWatchBtn() {
    if (!cacheWatchBtn) return;
    cacheWatchBtn.classList.toggle("hidden", !cacheWatchPane);
    var watched = Boolean(pushUI && cacheWatchPane && pushUI.isPaneWatched(cacheWatchPane));
    cacheWatchBtn.setAttribute("aria-pressed", watched ? "true" : "false");
    cacheWatchBtn.disabled = Boolean(pushUI && pushUI.state().cacheWatch.busy);
    var titleKey = watched ? "push.watch_toggle_on_title" : "push.watch_toggle_title";
    var ariaKey = watched ? "push.watch_toggle_on_aria" : "push.watch_toggle_aria";
    var trFn = window.i18n && window.i18n.t;
    var titleText = trFn ? trFn(titleKey) : titleKey;
    var ariaText = trFn ? trFn(ariaKey) : ariaKey;
    cacheWatchBtn.setAttribute("title", titleText);
    cacheWatchBtn.setAttribute("aria-label", ariaText);
  }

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
      showToast: showToast,
      t: (window.i18n && window.i18n.t) ? window.i18n.t : null,
      onCacheWatchChange: syncCacheWatchBtn
    });
  }

  if (cacheWatchBtn) {
    cacheWatchBtn.addEventListener("click", function () {
      if (!cacheWatchPane || !pushUI) return;
      var targetPane = cacheWatchPane;
      var targetLabel = cacheWatchLabelFor(targetPane);
      var toggle = function () {
        var nextWatched = !pushUI.isPaneWatched(targetPane);
        return pushUI.setCacheWatch(targetPane, nextWatched, targetLabel);
      };
      if (pushUI.state().cacheWatch.loaded) {
        toggle();
      } else {
        pushUI.refreshCacheWatch().then(function (cw) {
          if (cw && cacheWatchPane === targetPane) toggle();
        });
      }
    });
  }

  function approvalSetState(state) {
    if (!CallEngineUI.isInCallGet()) {
      renderApprovalCard();  // the card follows the gate even outside a call
      return;                // no call: no pill, no mic routing
    }
    if (state === "listening" || state === "confirming") {
      if (CallEngineUI.audioBusyGet()) {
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
    if (CallEngineUI.voiceEngineGet() === "navegador" &&
        CallEngineUI.isInCallGet() && !CallEngineUI.audioBusyGet() && !CallEngineUI.dispatchingGet() && !CallEngineUI.manualStopGet() && !CallEngineUI.textModeGet() &&
        !CallEngineUI.listeningGet() && !CallEngineUI.recRestartTimerGet() &&
        (CallEngineUI.callStateGet() === "listening" || CallEngineUI.callStateGet() === "confirming")) {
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
      if (CallEngineUI.callStateGet() === "thinking" || approvalFlow.isExpired()) return;
      approvalFlow.approve();
    });
    cancelBtn.addEventListener("click", function () {
      if (CallEngineUI.callStateGet() === "thinking" || approvalFlow.isExpired()) return;
      approvalFlow.reject();
    });
    redictBtn.addEventListener("click", function () {
      if (CallEngineUI.callStateGet() === "thinking" || approvalFlow.isExpired()) return;
      approvalFlow.redictate();
    });
    editBtn.addEventListener("click", function () {
      if (CallEngineUI.callStateGet() === "thinking" || approvalFlow.isExpired()) return;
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
    /* Folder display name: the last path segment, or the whole string
     * when there is no separator. Shared by the folder list and the
     * «Again» record's label (P132-37). */
    function basename(p) {
      var parts = String(p).split("/");
      return parts[parts.length - 1] || String(p);
    }

    /* Folder list building: roots (label or basename fallback) plus
     * recents (basename labels), malformed rows dropped, recents that
     * repeat a root or each other kept once. Pure data shaping — the
     * server re-validates everything at launch. */
    function folderChoices(roots, recents) {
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

    /* P132-36: folder sections (favourites, roots, recents) with one
     * trailing slash trimmed and zero duplicates across sections.
     * Starred rows move to favourites (keeping stale favourites so the
     * operator can unstar them); un-starring returns an offered path
     * cleanly to roots or recents. Pure data shaping only. */
    function trimFolderSlash(p) {
      var s = String(p || "");
      return s.length > 1 && s.charAt(s.length - 1) === "/" ? s.slice(0, -1) : s;
    }

    function folderBasename(p) {
      var trimmed = trimFolderSlash(p);
      var parts = trimmed.split("/");
      return parts[parts.length - 1] || trimmed;
    }

    function folderSections(roots, recents, favourites) {
      var choices = folderChoices(roots, recents);
      var rootLabels = {};
      for (var r = 0; r < choices.roots.length; r++) {
        rootLabels[trimFolderSlash(choices.roots[r].path)] = choices.roots[r].label;
      }
      var favRows = [];
      var favSet = {};
      var validFavs = Array.isArray(favourites) ? favourites : [];
      for (var f = 0; f < validFavs.length; f++) {
        var raw = validFavs[f];
        if (typeof raw !== "string") continue;
        var norm = trimFolderSlash(raw);
        if (!norm || favSet[norm]) continue;
        favSet[norm] = true;
        favRows.push({
          path: norm,
          label: rootLabels[norm] || folderBasename(norm),
          kind: "favourite",
          starred: true,
        });
      }
      var rootRows = [];
      for (var i = 0; i < choices.roots.length; i++) {
        var rr = choices.roots[i];
        if (favSet[trimFolderSlash(rr.path)]) continue;
        rootRows.push({
          path: rr.path,
          label: rr.label,
          kind: "root",
          starred: false,
          starrable: true,
        });
      }
      var recentRows = [];
      for (var j = 0; j < choices.recents.length; j++) {
        var rec = choices.recents[j];
        if (favSet[trimFolderSlash(rec.path)]) continue;
        recentRows.push({
          path: rec.path,
          label: rec.label,
          kind: "recent",
          starred: false,
          starrable: true,
        });
      }
      return { favourites: favRows, roots: rootRows, recents: recentRows };
    }

    /* P132-36: honest mapping of POST /session/folders/star responses. */
    function parseStarOutcome(status, body) {
      if (status === 200 && body && Array.isArray(body.favourites)) {
        return {
          ok: true,
          favourites: body.favourites,
          starred: body.starred === true,
        };
      }
      if (status === 409 || (body && body.detail === "favourites_full")) {
        return { ok: false, code: "favourites_full", i18nKey: "newsession.fav_full" };
      }
      if (status === 422 && body && body.detail === "folders.unknown") {
        return { ok: false, code: "folders.unknown", i18nKey: "newsession.fav_unknown" };
      }
      return { ok: false, code: "error", i18nKey: "newsession.fav_failed" };
    }

    /* P132-36: shape GET /session/folders/complete?path= responses. */
    function completeRows(body) {
      var rows = [];
      var list = body && Array.isArray(body.folders) ? body.folders : [];
      for (var i = 0; i < list.length; i++) {
        var item = list[i];
        if (!item || typeof item !== "object") continue;
        if (typeof item.path !== "string" || !item.path) continue;
        var name = typeof item.name === "string" && item.name
          ? item.name
          : folderBasename(item.path);
        rows.push({ name: name, path: item.path });
      }
      return { folders: rows, truncated: !!(body && body.truncated) };
    }

    /* P132-36: check whether a selected cwd is still present in the
     * offered sets (favourites ∪ roots ∪ recents ∪ spaces). */
    function isCwdStillOffered(cwd, sections, spaceList) {
      if (typeof cwd !== "string" || !cwd) return false;
      var target = trimFolderSlash(cwd);
      var sec = sections || {};
      var groups = [sec.favourites || [], sec.roots || [], sec.recents || []];
      for (var g = 0; g < groups.length; g++) {
        for (var i = 0; i < groups[g].length; i++) {
          if (trimFolderSlash(groups[g][i].path) === target) return true;
        }
      }
      var spaces = Array.isArray(spaceList) ? spaceList : [];
      for (var k = 0; k < spaces.length; k++) {
        if (spaces[k] && trimFolderSlash(spaces[k].cwd) === target) return true;
      }
      return false;
    }

    /* P132-34: pure helpers for Worktree UI inside #new-sheet. */
    function worktreePlanUrl(cwd, branch, base, parent) {
      var url = "/session/worktree/plan?cwd=" + encodeURIComponent(cwd || "") +
        "&branch=" + encodeURIComponent(branch || "");
      var b = typeof base === "string" ? base.trim() : "";
      var p = typeof parent === "string" ? parent.trim() : "";
      if (b) url += "&base=" + encodeURIComponent(b);
      if (p) url += "&parent=" + encodeURIComponent(p);
      return url;
    }

    function worktreeParentChoices(roots, favourites) {
      var out = [];
      var seen = {};
      var rootList = Array.isArray(roots) ? roots : [];
      for (var i = 0; i < rootList.length; i++) {
        var r = rootList[i];
        if (!r || typeof r.path !== "string") continue;
        var norm = trimFolderSlash(r.path);
        if (!norm || seen[norm]) continue;
        seen[norm] = true;
        var label = typeof r.label === "string" && r.label.trim()
          ? r.label.trim() : folderBasename(norm);
        out.push({ path: norm, label: label });
      }
      var favList = Array.isArray(favourites) ? favourites : [];
      for (var j = 0; j < favList.length; j++) {
        var f = favList[j];
        if (typeof f !== "string") continue;
        var fNorm = trimFolderSlash(f);
        if (!fNorm || seen[fNorm]) continue;
        seen[fNorm] = true;
        out.push({ path: fNorm, label: folderBasename(fNorm) });
      }
      return out;
    }

    function parseWorktreePlan(status, body) {
      if (status === 200 && body && body.ok === true &&
          typeof body.target === "string" && body.target) {
        return {
          ok: true,
          target: body.target,
          reason: null,
          detail: null,
          defaultBranch: typeof body.default_branch === "string" ? body.default_branch : "",
          currentBranch: typeof body.current_branch === "string" ? body.current_branch : "",
          policy: typeof body.policy === "string" ? body.policy : "sibling",
          existed: body.existed === true,
        };
      }
      var reason = "";
      var detail = "";
      if (body && typeof body.reason === "string") reason = body.reason;
      else if (body && typeof body.detail === "string") reason = body.detail;
      if (body && typeof body.detail === "string") detail = body.detail;
      return {
        ok: false,
        target: body && typeof body.target === "string" ? body.target : "",
        reason: reason,
        detail: detail,
      };
    }

    function worktreeFormState(state) {
      var base = formState(state);
      if (!state || state.wtEnabled !== true) return base;
      var branch = typeof state.wtBranch === "string" ? state.wtBranch.trim() : "";
      var planOk = !!(state.wtPlan && state.wtPlan.ok === true);
      return {
        launchable: base.launchable && !!branch && !state.wtPlanPending && planOk,
      };
    }

    function sameWorktreeForm(a, b) {
      var keys = ["harness", "cwd", "branch", "base", "parent", "workspace_id", "title", "task"];
      for (var i = 0; i < keys.length; i++) {
        if ((a && a[keys[i]]) !== (b && b[keys[i]])) return false;
      }
      return true;
    }

    function worktreeRequestId(retry, form, uuidFn, nowMs, random) {
      if (retry && form && sameWorktreeForm(retry.form, form) &&
          typeof retry.request_id === "string" && retry.request_id) {
        return { request_id: retry.request_id, retry: retry, reused: true };
      }
      var id = mintRequestId(uuidFn, nowMs, random);
      return {
        request_id: id,
        retry: { form: form, request_id: id },
        reused: false,
      };
    }

    function parseWorktreeOutcome(status, body) {
      var detail = body && typeof body.detail === "string" ? body.detail : "";
      if (status === 409 || detail === "worktree.target_exists") {
        return { code: "worktree.target_exists", i18nKey: "newsession.wt_err_exists", detail: detail };
      }
      if (detail === "worktree.invalid_branch") {
        return { code: detail, i18nKey: "newsession.wt_err_branch", detail: detail };
      }
      if (detail === "worktree.invalid_base") {
        return { code: detail, i18nKey: "newsession.wt_err_base", detail: detail };
      }
      if (detail === "worktree.repo_unavailable") {
        return { code: detail, i18nKey: "newsession.wt_err_repo", detail: detail };
      }
      if (detail === "worktree.folder_outside_roots") {
        return { code: detail, i18nKey: "newsession.wt_err_outside_roots", detail: detail };
      }
      if (detail === "worktree.folder_tmp") {
        return { code: detail, i18nKey: "newsession.wt_err_tmp", detail: detail };
      }
      if (detail === "worktree.folder_in_repo") {
        return { code: detail, i18nKey: "newsession.wt_err_in_repo", detail: detail };
      }
      if (detail === "worktree.folder_link" || detail === "worktree.folder_missing" ||
          detail === "worktree.folder_hidden" || detail === "worktree.folder_invalid") {
        return { code: detail, i18nKey: "newsession.wt_err_folder", detail: detail };
      }
      if (detail === "roots_unconfigured") {
        return { code: detail, i18nKey: "newsession.roots_empty", detail: detail };
      }
      if (detail === "unknown_harness") {
        return { code: detail, i18nKey: "newsession.err_harness", detail: detail };
      }
      if (detail === "unknown_workspace") {
        return { code: detail, i18nKey: "newsession.err_resume_workspace", detail: detail };
      }
      return { code: detail || "worktree.create_failed", i18nKey: "newsession.wt_err_create", detail: detail };
    }

    /* ---- P132-37: «Otra vez» / «Again» (local-first) ----
     * The last successful launch, remembered in localStorage under
     * `brain.new.again`, offered back as one tap. Pure shaping only:
     * what is remembered, how it reads back, whether the live offer
     * still honours it, and the fresh id every tap mints. */

    /* WHAT is remembered: harness, folder and the workspace targeting,
     * plus the folder's display label. The initial task and title are
     * per-session content — never persisted, never replayed — and no
     * secret ever rides this record. A missing harness or cwd is no
     * record at all. */
    function againRecord(form, meta) {
      form = form || {};
      meta = meta || {};
      var harness = typeof form.harness === "string" ? form.harness : "";
      var cwd = typeof form.cwd === "string" ? form.cwd : "";
      if (!harness || !cwd) return null;
      var label = typeof meta.label === "string" && meta.label ? meta.label : basename(cwd);
      return {
        v: 1,
        host: typeof meta.host === "string" ? meta.host : "",
        harness: harness,
        cwd: cwd,
        workspace_id: typeof form.workspace_id === "string" ? form.workspace_id : "",
        label: label,
      };
    }

    /* Reads the stored record back. Only the known fields survive (a
     * stale token or task planted next to them never does); junk, a
     * wrong host or a malformed shape all read as nothing. */
    function parseAgainRecord(raw, host) {
      if (typeof raw !== "string" || !raw) return null;
      var data;
      try { data = JSON.parse(raw); } catch (err) { return null; }
      if (!data || typeof data !== "object" || Array.isArray(data)) return null;
      if (data.v !== 1) return null;
      if (typeof data.host !== "string" || !data.host || data.host !== host) return null;
      return againRecord(
        { harness: data.harness, cwd: data.cwd, workspace_id: data.workspace_id },
        { host: data.host, label: data.label }
      );
    }

    /* The honest verdict against the LIVE offer (calm-load: the row is
     * drawn from storage first, this decides whether it may launch).
     * The harness must be listed, and the folder must still be offered
     * by any of the sheet's lists — isCwdStillOffered, the very rule
     * the sheet's own selection rides. A saved workspace must still be
     * listed WITH that folder: the space moving is not the same launch.
     * No offer to check against (the roots read failed) verifies
     * nothing — never a launch on faith. */
    function againOffered(record, offer) {
      if (!record) return { offered: false, reason: "unverified" };
      if (!offer || !Array.isArray(offer.harnesses)) return { offered: false, reason: "unverified" };
      if (offer.harnesses.indexOf(record.harness) === -1) return { offered: false, reason: "harness" };
      var spaces = Array.isArray(offer.spaces) ? offer.spaces : [];
      if (!isCwdStillOffered(record.cwd, offer.sections, spaces)) return { offered: false, reason: "cwd" };
      if (record.workspace_id) {
        var target = trimFolderSlash(record.cwd);
        var spaceOk = false;
        for (var i = 0; i < spaces.length; i++) {
          if (spaces[i].workspace_id === record.workspace_id &&
              trimFolderSlash(spaces[i].cwd) === target) { spaceOk = true; break; }
        }
        if (!spaceOk) return { offered: false, reason: "cwd" };
      }
      return { offered: true, reason: "" };
    }

    /* S7: a FRESH request id per «Again» tap. This takes no retry hold
     * on purpose: launchRequestId reuses the held id when the five
     * launch inputs match — and Again's saved inputs match by
     * construction, so riding the hold would replay the server's cached
     * answer instead of launching. Every tap is a new explicit launch. */
    function againRequestId(uuidFn, nowMs, random) {
      return mintRequestId(uuidFn, nowMs, random);
    }

    /* The exact wire body: the saved parameters, title and task null
     * (nothing typed is replayed), and the fresh id. */
    function againBody(record, requestId) {
      return {
        harness: record.harness,
        cwd: record.cwd,
        workspace_id: record.workspace_id || null,
        title: null,
        task: null,
        request_id: requestId,
      };
    }

    return {
      folderChoices: folderChoices,
      folderSections: folderSections,
      parseStarOutcome: parseStarOutcome,
      completeRows: completeRows,
      isCwdStillOffered: isCwdStillOffered,
      worktreePlanUrl: worktreePlanUrl,
      worktreeParentChoices: worktreeParentChoices,
      parseWorktreePlan: parseWorktreePlan,
      worktreeFormState: worktreeFormState,
      worktreeRequestId: worktreeRequestId,
      parseWorktreeOutcome: parseWorktreeOutcome,
      spaceRows: spaceRows,
      formState: formState,
      taskGuard: taskGuard,
      mintRequestId: mintRequestId,
      resumeRequestId: resumeRequestId,
      launchRequestId: launchRequestId,
      resumeRows: resumeRows,
      againRecord: againRecord,
      parseAgainRecord: parseAgainRecord,
      againOffered: againOffered,
      againRequestId: againRequestId,
      againBody: againBody,
    };
  }
  /* @new-session-pure-end */

  var newSheetEl = $("new-sheet");
  var newBackdropEl = $("new-backdrop");
  var newCloseBtn = $("new-close");
  var newHarnessSel = $("new-harness");
  var newFoldersEl = $("new-folders");
  var newFolderInputEl = $("new-folder-input");
  var newFolderListboxEl = $("new-folder-listbox");
  var newTitleInput = $("new-title");
  var newTaskInput = $("new-task");
  var newLaunchBtn = $("new-launch");
  var newLaunchersEl = $("new-launchers");
  var newRootsEmptyEl = $("new-roots-empty");
  var newResumeHarnessSel = $("new-resume-harness");
  var newResumeListEl = $("new-resume-list");
  /* P132-37: the «Otra vez» / «Again» row. The last successful launch
   * is remembered under this localStorage key (harness, folder,
   * workspace, label — never a task, title, secret or token); storage
   * is a convenience, never a dependency: every touch is guarded so a
   * full or blocked localStorage can never fail a launch. */
  var NEW_AGAIN_KEY = "brain.new.again";
  var newAgainEl = $("new-again");
  var newAgainInFlight = false;
  var newWtToggleBtn = $("new-wt-toggle");
  var newWtToggleStateEl = $("new-wt-toggle-state");
  var newWtPanelEl = $("new-wt-panel");
  var newWtBranchInput = $("new-wt-branch");
  var newWtBaseInput = $("new-wt-base");
  var newWtParentSel = $("new-wt-parent");
  var newWtTargetEl = $("new-wt-target");
  var newWtErrorEl = $("new-wt-error");
  var newSheetOpen = false;
  var newSessionState = {
    harness: "", cwd: "", workspaceId: "", rootsConfigured: false, resumeHarness: "",
    wtEnabled: false, wtBranch: "", wtBase: "", wtParent: "", wtPlanPending: false, wtPlan: null,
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
  var newWorktreeRetry = null;
  var newArmedLaunchers = {};
  var NEW_ARM_TIMEOUT_MS = 3000;
  var COMPLETE_DEBOUNCE_MS = 180;
  var WT_PLAN_DEBOUNCE_MS = 280;
  var newWtPlanTimer = null;
  var newWtPlanEpoch = 0;
  var nsModel = newSessionModel();
  /* P132-36: cached offer so star/unstar responses re-render cleanly
   * without extra fetches or corrupting UI state on error. Epoch guards
   * discard stale async responses after close, refresh, or newer input. */
  /* `harnesses` is null until a /session/roots read has answered on
   * this page: an EMPTY list is a real verdict (the server offers no
   * agent), null is "not verified yet" — the «Again» row tells the
   * two apart (P132-37 S6). */
  var newLastOffer = { roots: [], recents: [], spaces: [], favourites: [], harnesses: null };
  var newRefreshEpoch = 0;
  var newStarPending = {};
  var newCompleteTimer = null;
  var newCompleteEpoch = 0;
  var newCompleteOptions = [];
  var newCompleteActive = -1;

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
    if (HerdSheetUI.convSheetOpenGet()) {
      HerdSheetUI.convSheetOpenSet(false);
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
    /* P132-37 calm-load: the «Otra vez» row is drawn from storage before
     * any fetch answers, judged against the last known offer; the fresh
     * offer below re-judges it (and disarms it if the read says so). */
    renderNewAgain();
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
    newWorktreeRetry = null;
    newRefreshEpoch += 1;
    cancelFolderComplete();
    resetWorktreeUI();
    if (newFolderInputEl) newFolderInputEl.value = "";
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
    newLaunchBtn.disabled = !nsModel.worktreeFormState(newSessionState).launchable;
  }

  /* ---------------- Worktree UI inside #new-sheet (P132-34) ----------------
   * Zero boot fetches and zero fetches on sheet open: GET /session/worktree/plan
   * fires ONLY when the switch is ON, a cwd is selected, and branch is non-empty.
   * All rendered paths/branches/reasons use textContent only. */

  function clearWorktreeError() {
    if (newWtErrorEl) {
      newWtErrorEl.textContent = "";
      newWtErrorEl.classList.add("hidden");
    }
  }

  function showWorktreeError(msg) {
    if (newWtErrorEl) {
      newWtErrorEl.textContent = msg;
      newWtErrorEl.classList.remove("hidden");
    }
  }

  function cancelWorktreePlan() {
    if (newWtPlanTimer) {
      clearTimeout(newWtPlanTimer);
      newWtPlanTimer = null;
    }
    newWtPlanEpoch += 1;
    newSessionState.wtPlanPending = false;
  }

  function renderWorktreeParents() {
    if (!newWtParentSel) return;
    var prev = newSessionState.wtParent || "";
    while (newWtParentSel.firstChild) newWtParentSel.removeChild(newWtParentSel.firstChild);
    var siblingOpt = document.createElement("option");
    siblingOpt.value = "";
    siblingOpt.textContent = t("newsession.wt_parent_sibling");
    newWtParentSel.appendChild(siblingOpt);
    var choices = nsModel.worktreeParentChoices(newLastOffer.roots, newLastOffer.favourites);
    var still = prev === "";
    for (var i = 0; i < choices.length; i++) {
      var opt = document.createElement("option");
      opt.value = choices[i].path;
      opt.textContent = choices[i].label + " (" + choices[i].path + ")";
      newWtParentSel.appendChild(opt);
      if (choices[i].path === prev) still = true;
    }
    if (!still) newSessionState.wtParent = "";
    newWtParentSel.value = newSessionState.wtParent || "";
  }

  function syncWorktreeToggleState() {
    if (!newWtToggleBtn) return;
    var hasCwd = typeof newSessionState.cwd === "string" && !!newSessionState.cwd;
    newWtToggleBtn.disabled = !hasCwd;
    if (!hasCwd && newSessionState.wtEnabled) {
      newSessionState.wtEnabled = false;
      cancelWorktreePlan();
      newSessionState.wtPlan = null;
      clearWorktreeError();
    }
    var on = newSessionState.wtEnabled === true;
    newWtToggleBtn.setAttribute("aria-checked", on ? "true" : "false");
    if (newWtToggleStateEl) newWtToggleStateEl.textContent = on ? "ON" : "OFF";
    if (newWtPanelEl) newWtPanelEl.classList.toggle("hidden", !on);
  }

  function resetWorktreeUI() {
    cancelWorktreePlan();
    newSessionState.wtEnabled = false;
    newSessionState.wtBranch = "";
    newSessionState.wtBase = "";
    newSessionState.wtParent = "";
    newSessionState.wtPlan = null;
    if (newWtBranchInput) newWtBranchInput.value = "";
    if (newWtBaseInput) {
      newWtBaseInput.value = "";
      newWtBaseInput.placeholder = t("newsession.wt_base_placeholder");
    }
    if (newWtParentSel) newWtParentSel.value = "";
    if (newWtTargetEl) {
      newWtTargetEl.textContent = "";
      newWtTargetEl.removeAttribute("data-state");
    }
    clearWorktreeError();
    syncWorktreeToggleState();
  }

  function setWorktreeTargetMessage(msg, state) {
    if (!newWtTargetEl) return;
    newWtTargetEl.textContent = msg;
    if (state) newWtTargetEl.setAttribute("data-state", state);
    else newWtTargetEl.removeAttribute("data-state");
  }

  function scheduleWorktreePlan() {
    cancelWorktreePlan();
    newSessionState.wtPlan = null;
    clearWorktreeError();
    if (!newSheetOpen || !newSessionState.wtEnabled) {
      updateNewLaunchGate();
      return;
    }
    var cwd = (newSessionState.cwd || "").trim();
    var branch = (newSessionState.wtBranch || "").trim();
    if (!cwd || !branch) {
      setWorktreeTargetMessage(t("newsession.wt_target_hint"), "");
      updateNewLaunchGate();
      return;
    }
    var base = (newSessionState.wtBase || "").trim();
    var parent = (newSessionState.wtParent || "").trim();
    var epoch = newWtPlanEpoch;
    newSessionState.wtPlanPending = true;
    setWorktreeTargetMessage(t("newsession.wt_planning"), "pending");
    updateNewLaunchGate();
    newWtPlanTimer = setTimeout(function () {
      newWtPlanTimer = null;
      if (epoch !== newWtPlanEpoch || !newSheetOpen || !newSessionState.wtEnabled) return;
      readFetch(nsModel.worktreePlanUrl(cwd, branch, base, parent))
        .then(function (resp) {
          return resp.json().catch(function () { return null; }).then(function (body) {
            return { status: resp.status, body: body };
          });
        })
        .then(function (res) {
          if (epoch !== newWtPlanEpoch || !newSheetOpen || !newSessionState.wtEnabled) return;
          newSessionState.wtPlanPending = false;
          var parsed = nsModel.parseWorktreePlan(res.status, res.body);
          newSessionState.wtPlan = parsed;
          if (parsed.ok) {
            var line = parsed.target;
            if (parsed.existed) line += " · " + t("newsession.wt_exists_reuse");
            setWorktreeTargetMessage(line, "ok");
            if (newWtBaseInput && !newWtBaseInput.value && parsed.defaultBranch) {
              newWtBaseInput.placeholder = parsed.defaultBranch;
            }
          } else {
            var errMsg = parsed.detail || parsed.reason || t("newsession.wt_plan_failed");
            setWorktreeTargetMessage(errMsg, "error");
          }
          updateNewLaunchGate();
        })
        .catch(function () {
          if (epoch !== newWtPlanEpoch || !newSheetOpen || !newSessionState.wtEnabled) return;
          newSessionState.wtPlanPending = false;
          newSessionState.wtPlan = { ok: false, reason: "network", detail: t("newsession.wt_plan_failed") };
          setWorktreeTargetMessage(t("newsession.wt_plan_failed"), "error");
          updateNewLaunchGate();
        });
    }, WT_PLAN_DEBOUNCE_MS);
  }

  if (newWtToggleBtn) {
    newWtToggleBtn.addEventListener("click", function () {
      if (newWtToggleBtn.disabled) return;
      newSessionState.wtEnabled = !newSessionState.wtEnabled;
      syncWorktreeToggleState();
      if (newSessionState.wtEnabled) {
        renderWorktreeParents();
        scheduleWorktreePlan();
      } else {
        cancelWorktreePlan();
        newSessionState.wtPlan = null;
        clearWorktreeError();
        updateNewLaunchGate();
      }
    });
  }
  if (newWtBranchInput) {
    newWtBranchInput.addEventListener("input", function () {
      newSessionState.wtBranch = newWtBranchInput.value || "";
      scheduleWorktreePlan();
    });
  }
  if (newWtBaseInput) {
    newWtBaseInput.addEventListener("input", function () {
      newSessionState.wtBase = newWtBaseInput.value || "";
      scheduleWorktreePlan();
    });
  }
  if (newWtParentSel) {
    newWtParentSel.addEventListener("change", function () {
      newSessionState.wtParent = newWtParentSel.value || "";
      scheduleWorktreePlan();
    });
  }

  function showNewRootsEmpty(show) {
    newRootsEmptyEl.classList.toggle("hidden", !show);
  }

  /* The sheet answers to the operator LOOKING at it: every open
   * refetches roots + spaces + recents + harnesses (one round-trip)
   * and the launcher rows (the same /operator/config the dock reads).
   * The resume picker rides /sessions/recent's enabled-harness list. */
  function refreshNewSheet() {
    var epoch = ++newRefreshEpoch;
    readFetch("/session/roots")
      .then(function (resp) {
        /* P132-37 S6: a non-2xx answer is a FAILED read, not an empty
         * offer — it rides the catch below, where the «Again» row says
         * "could not verify" instead of blaming a harness the server
         * never ruled on. The sheet's own outcome is the same as any
         * other failed read: no roots, nothing launchable. */
        if (!resp.ok) throw new Error("session/roots " + resp.status);
        return resp.json();
      })
      .then(function (body) {
        if (epoch !== newRefreshEpoch) return;
        body = body || {};
        newLastOffer = {
          roots: body.roots || [],
          recents: body.recents || [],
          spaces: body.spaces || [],
          favourites: Array.isArray(body.favourites) ? body.favourites : [],
          harnesses: Array.isArray(body.harnesses) ? body.harnesses : [],
        };
        newSessionState.rootsConfigured =
          Array.isArray(newLastOffer.roots) && newLastOffer.roots.length > 0;
        renderNewHarnesses(body.harnesses || []);
        renderNewFolders(body.roots || [], body.recents || [], body.spaces || []);
        showNewRootsEmpty(!newSessionState.rootsConfigured);
        updateNewLaunchGate();
      })
      .catch(function () {
        if (epoch !== newRefreshEpoch) return;
        newSessionState.rootsConfigured = false;
        showNewRootsEmpty(true);
        /* P132-37 S6: nothing could be verified — the row stays honest
         * and disabled ("could not verify", never blaming a harness)
         * until a later read answers. */
        newLastOffer.harnesses = null;
        renderNewAgain();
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

  function syncFolderPressedState() {
    var buttons = newFoldersEl.querySelectorAll("button.ns-folder");
    for (var i = 0; i < buttons.length; i++) {
      var b = buttons[i];
      var matchPath = b.getAttribute("data-path");
      var matchSpace = b.getAttribute("data-space");
      var pressed = false;
      if (newSessionState.workspaceId && matchSpace) {
        pressed = matchSpace === newSessionState.workspaceId;
      } else if (!newSessionState.workspaceId && matchPath && newSessionState.cwd) {
        pressed = matchPath === newSessionState.cwd;
      }
      b.setAttribute("aria-pressed", pressed ? "true" : "false");
    }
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
      /* A space sets BOTH the cwd and the workspace targeting; a root,
       * recent, or favourite is a plain folder pick — it clears any
       * workspace selection (the tab lands in the current workspace). */
      newSessionState.cwd = offeredCwd;
      newSessionState.workspaceId = isSpace ? entry.workspace_id : "";
      syncFolderPressedState();
      syncWorktreeToggleState();
      if (newSessionState.wtEnabled) scheduleWorktreePlan();
      updateNewLaunchGate();
    });
    return btn;
  }

  function folderStarRow(entry) {
    var row = document.createElement("div");
    row.className = "ns-folder-row";
    row.appendChild(folderButton(entry));
    var starred = entry.starred === true;
    var starBtn = document.createElement("button");
    starBtn.type = "button";
    starBtn.className = "ns-star-btn";
    starBtn.setAttribute("data-star-path", entry.path);
    starBtn.setAttribute("aria-pressed", starred ? "true" : "false");
    var labelKey = starred ? "newsession.fav_remove" : "newsession.fav_add";
    starBtn.setAttribute("aria-label", t(labelKey));
    starBtn.title = t(labelKey);
    starBtn.textContent = starred ? "★" : "☆";
    if (newStarPending[entry.path]) starBtn.disabled = true;
    starBtn.addEventListener("click", function () {
      toggleFolderStar(entry.path, !starred, starBtn);
    });
    row.appendChild(starBtn);
    return row;
  }

  function toggleFolderStar(folderPath, wantStar, starBtn) {
    if (newStarPending[folderPath]) return;
    newStarPending[folderPath] = true;
    if (starBtn) starBtn.disabled = true;
    var epochAtSend = newRefreshEpoch;
    fetch("/session/folders/star", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: folderPath, starred: wantStar }),
    }))
      .then(function (resp) {
        return resp.json().catch(function () { return null; }).then(function (body) {
          return { status: resp.status, body: body };
        });
      })
      .then(function (res) {
        delete newStarPending[folderPath];
        if (epochAtSend !== newRefreshEpoch) return;
        var outcome = nsModel.parseStarOutcome(res.status, res.body);
        if (!outcome.ok) {
          if (starBtn) starBtn.disabled = false;
          showToast(t(outcome.i18nKey), 4000);
          return;
        }
        newLastOffer.favourites = outcome.favourites;
        renderNewFolders(
          newLastOffer.roots,
          newLastOffer.recents,
          newLastOffer.spaces,
          newLastOffer.favourites
        );
      })
      .catch(function () {
        delete newStarPending[folderPath];
        if (epochAtSend !== newRefreshEpoch) return;
        if (starBtn) starBtn.disabled = false;
        showToast(t("newsession.fav_failed"), 4000);
      });
  }

  function renderNewFolders(roots, recents, spaces, favourites) {
    while (newFoldersEl.firstChild) newFoldersEl.removeChild(newFoldersEl.firstChild);
    var favList = favourites === undefined ? newLastOffer.favourites : favourites;
    var sections = nsModel.folderSections(roots, recents, favList);
    var spaceList = nsModel.spaceRows(spaces);
    /* P132-36: Favoritas first when non-empty (zero extra fetch). */
    if (sections.favourites.length) {
      var favHead = document.createElement("span");
      favHead.className = "ns-group";
      favHead.textContent = t("newsession.folder_favourites");
      newFoldersEl.appendChild(favHead);
      for (var f = 0; f < sections.favourites.length; f++) {
        newFoldersEl.appendChild(folderStarRow(sections.favourites[f]));
      }
    }
    /* Espacios next (S1b): every workspace, pickable or not (no star). */
    if (spaceList.length) {
      var spacesHead = document.createElement("span");
      spacesHead.className = "ns-group";
      spacesHead.textContent = t("newsession.folder_spaces");
      newFoldersEl.appendChild(spacesHead);
      for (var k = 0; k < spaceList.length; k++) {
        newFoldersEl.appendChild(folderButton(spaceList[k]));
      }
    }
    if (sections.roots.length) {
      var rootsHead = document.createElement("span");
      rootsHead.className = "ns-group";
      rootsHead.textContent = t("newsession.folder_roots");
      newFoldersEl.appendChild(rootsHead);
      for (var i = 0; i < sections.roots.length; i++) {
        newFoldersEl.appendChild(folderStarRow(sections.roots[i]));
      }
    }
    if (sections.recents.length) {
      var recentsHead = document.createElement("span");
      recentsHead.className = "ns-group";
      recentsHead.textContent = t("newsession.folder_recents");
      newFoldersEl.appendChild(recentsHead);
      for (var j = 0; j < sections.recents.length; j++) {
        newFoldersEl.appendChild(folderStarRow(sections.recents[j]));
      }
    }
    /* S3: A cwd that disappeared from the offer (root removed, pane
     * gone, favourite unstarred while not offered) must not survive as
     * a stale selection. */
    if (newSessionState.cwd && !nsModel.isCwdStillOffered(newSessionState.cwd, sections, spaceList)) {
      newSessionState.cwd = "";
    }
    syncWorktreeToggleState();
    renderWorktreeParents();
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
    /* P132-37: every offer render (the fresh read, a star toggle) re-judges
     * the «Otra vez» row against the lists it just drew. */
    renderNewAgain();
  }

  /* ---------------- Folder typeahead combobox (P132-36 S2) ----------------
   * Queries GET /session/folders/complete?path= ONLY after operator
   * typing (debounced, epoch-guarded) — NEVER at boot or on opening
   * #new-sheet. All option text uses textContent only. */

  function closeFolderListbox() {
    newCompleteOptions = [];
    newCompleteActive = -1;
    if (newFolderListboxEl) {
      while (newFolderListboxEl.firstChild) newFolderListboxEl.removeChild(newFolderListboxEl.firstChild);
      newFolderListboxEl.classList.add("hidden");
    }
    if (newFolderInputEl) {
      newFolderInputEl.setAttribute("aria-expanded", "false");
      newFolderInputEl.removeAttribute("aria-activedescendant");
    }
  }

  function cancelFolderComplete() {
    if (newCompleteTimer) {
      clearTimeout(newCompleteTimer);
      newCompleteTimer = null;
    }
    newCompleteEpoch += 1;
    closeFolderListbox();
  }

  function setFolderListboxActive(idx) {
    if (!newFolderListboxEl || !newCompleteOptions.length) {
      newCompleteActive = -1;
      if (newFolderInputEl) newFolderInputEl.removeAttribute("aria-activedescendant");
      return;
    }
    var n = newCompleteOptions.length;
    newCompleteActive = ((idx % n) + n) % n;
    var items = newFolderListboxEl.querySelectorAll('[role="option"]');
    for (var i = 0; i < items.length; i++) {
      var selected = i === newCompleteActive;
      items[i].setAttribute("aria-selected", selected ? "true" : "false");
      if (selected && newFolderInputEl) {
        newFolderInputEl.setAttribute("aria-activedescendant", items[i].id);
      }
    }
  }

  function pickFolderOption(opt) {
    if (!opt || !opt.path) return;
    if (newFolderInputEl) newFolderInputEl.value = opt.path;
    newSessionState.cwd = opt.path;
    newSessionState.workspaceId = "";
    syncFolderPressedState();
    cancelFolderComplete();
    syncWorktreeToggleState();
    if (newSessionState.wtEnabled) scheduleWorktreePlan();
    updateNewLaunchGate();
  }

  function renderFolderSuggestions(folders) {
    if (!newFolderListboxEl || !newFolderInputEl) return;
    while (newFolderListboxEl.firstChild) newFolderListboxEl.removeChild(newFolderListboxEl.firstChild);
    newCompleteOptions = folders || [];
    newCompleteActive = -1;
    if (!newCompleteOptions.length) {
      closeFolderListbox();
      return;
    }
    for (var i = 0; i < newCompleteOptions.length; i++) {
      (function (opt, idx) {
        var li = document.createElement("li");
        li.id = "new-folder-opt-" + idx;
        li.className = "ns-listbox-opt";
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", "false");
        li.setAttribute("data-path", opt.path);
        var nameEl = document.createElement("span");
        nameEl.className = "ns-listbox-opt-name";
        nameEl.textContent = opt.name;
        var pathEl = document.createElement("span");
        pathEl.className = "ns-listbox-opt-path";
        pathEl.textContent = opt.path;
        li.appendChild(nameEl);
        li.appendChild(pathEl);
        li.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
        });
        li.addEventListener("click", function () {
          pickFolderOption(opt);
        });
        newFolderListboxEl.appendChild(li);
      })(newCompleteOptions[i], i);
    }
    newFolderListboxEl.classList.remove("hidden");
    newFolderInputEl.setAttribute("aria-expanded", "true");
    newFolderInputEl.removeAttribute("aria-activedescendant");
  }

  function scheduleFolderComplete(rawValue) {
    if (newCompleteTimer) {
      clearTimeout(newCompleteTimer);
      newCompleteTimer = null;
    }
    var epoch = ++newCompleteEpoch;
    var query = typeof rawValue === "string" ? rawValue.trim() : "";
    if (!query || query.charAt(0) !== "/") {
      closeFolderListbox();
      return;
    }
    newCompleteTimer = setTimeout(function () {
      newCompleteTimer = null;
      if (epoch !== newCompleteEpoch || !newSheetOpen) return;
      readFetch("/session/folders/complete?path=" + encodeURIComponent(query))
        .then(function (resp) {
          if (epoch !== newCompleteEpoch || !newSheetOpen) return null;
          if (!resp.ok) {
            closeFolderListbox();
            return null;
          }
          return resp.json().catch(function () { return null; });
        })
        .then(function (body) {
          if (epoch !== newCompleteEpoch || !newSheetOpen || !body) return;
          var parsed = nsModel.completeRows(body);
          renderFolderSuggestions(parsed.folders);
        })
        .catch(function () {
          if (epoch !== newCompleteEpoch) return;
          closeFolderListbox();
        });
    }, COMPLETE_DEBOUNCE_MS);
  }

  if (newFolderInputEl) {
    newFolderInputEl.addEventListener("input", function () {
      scheduleFolderComplete(newFolderInputEl.value);
    });
    newFolderInputEl.addEventListener("keydown", function (ev) {
      var expanded = newFolderInputEl.getAttribute("aria-expanded") === "true";
      if (ev.key === "ArrowDown") {
        if (!expanded || !newCompleteOptions.length) return;
        ev.preventDefault();
        setFolderListboxActive(newCompleteActive < 0 ? 0 : newCompleteActive + 1);
      } else if (ev.key === "ArrowUp") {
        if (!expanded || !newCompleteOptions.length) return;
        ev.preventDefault();
        setFolderListboxActive(newCompleteActive < 0 ? newCompleteOptions.length - 1 : newCompleteActive - 1);
      } else if (ev.key === "Enter") {
        if (expanded && newCompleteActive >= 0 && newCompleteOptions[newCompleteActive]) {
          ev.preventDefault();
          pickFolderOption(newCompleteOptions[newCompleteActive]);
        }
      } else if (ev.key === "Escape") {
        if (expanded) {
          ev.preventDefault();
          ev.stopPropagation();
          cancelFolderComplete();
        }
      }
    });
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
    if (newSessionState.wtEnabled) {
      launchWorktreeSession(taskText);
      return;
    }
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
        /* P132-37 S5: a successful launch is what «Otra vez» remembers
         * (harness, folder, workspace — never the typed task or title).
         * The worktree launch is not remembered: its folder is created
         * per launch, so "the same folder" would not be the same launch. */
        saveAgainRecord(launchForm);
        showToast(t("newsession.launched"), 4000);
        closeNewSheet();
        refreshHerd();  /* the new pane joins the conversation list */
      })
      .catch(function () { showToast(t("newsession.launch_failed"), 4000); })
      .then(function () { if (newSheetOpen) updateNewLaunchGate(); });
  }

  /* ---------------- «Otra vez» / «Again» inside #new-sheet (P132-37) ----------------
   * Local-first: the last successful launch lives in localStorage and
   * is drawn on sheet open BEFORE any fetch answers (calm-load), then
   * re-judged against the live offer. Zero boot fetches, zero fetches
   * of its own. Every rendered string is textContent only. */

  function loadAgainRecord() {
    try {
      return nsModel.parseAgainRecord(localStorage.getItem(NEW_AGAIN_KEY), window.location.host);
    } catch (err) {
      return null;  /* blocked storage: no «Again», never a broken sheet */
    }
  }

  /* The folder's display label from the offer the launch was made from
   * (the same label the sheet's own button shows). A launch that
   * targeted a space is named by the SPACE's label — that is the button
   * the operator picked — else by the root/recent row. "" lets the
   * record fall back to the folder's basename. */
  function againLabelFor(cwd, workspaceId) {
    var spaces = nsModel.spaceRows(newLastOffer.spaces);
    var k;
    if (workspaceId) {
      for (k = 0; k < spaces.length; k++) {
        if (spaces[k].workspace_id === workspaceId && spaces[k].cwd === cwd) return spaces[k].label;
      }
    }
    var choices = nsModel.folderChoices(newLastOffer.roots, newLastOffer.recents);
    var rows = choices.roots.concat(choices.recents);
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].path === cwd) return rows[i].label;
    }
    for (k = 0; k < spaces.length; k++) {
      if (spaces[k].cwd === cwd) return spaces[k].label;
    }
    return "";
  }

  function saveAgainRecord(launchForm) {
    try {
      var record = nsModel.againRecord(launchForm, {
        host: window.location.host,
        label: againLabelFor(launchForm.cwd, launchForm.workspace_id),
      });
      if (record) localStorage.setItem(NEW_AGAIN_KEY, JSON.stringify(record));
    } catch (err) { /* storage full or blocked: «Again» is a convenience */ }
  }

  /* The live offer, in the shape againOffered judges. */
  function againOffer() {
    return {
      harnesses: newLastOffer.harnesses,
      sections: nsModel.folderSections(newLastOffer.roots, newLastOffer.recents, newLastOffer.favourites),
      spaces: nsModel.spaceRows(newLastOffer.spaces),
    };
  }

  /* Draws the row from storage. Armed (tappable) only when the live
   * offer still lists the harness and the folder (S6); otherwise it
   * stays visible and disabled with the honest reason — never a dead
   * row, never a launch on faith. Hidden while nothing is remembered. */
  function renderNewAgain() {
    if (!newAgainEl) return;
    while (newAgainEl.firstChild) newAgainEl.removeChild(newAgainEl.firstChild);
    var record = loadAgainRecord();
    newAgainEl.hidden = !record;
    if (!record) return;
    var verdict = nsModel.againOffered(record, againOffer());
    var row = document.createElement("button");
    row.type = "button";
    row.className = "ns-again";
    row.setAttribute("data-testid", "new-again");
    row.title = record.cwd;
    var kicker = document.createElement("span");
    kicker.className = "ns-again-kicker";
    kicker.textContent = t("newsession.again");
    var body = document.createElement("span");
    body.className = "ns-again-body";
    var agent = document.createElement("span");
    agent.className = "ns-again-harness";
    agent.textContent = record.harness;
    var folder = document.createElement("span");
    folder.className = "ns-again-folder";
    folder.textContent = record.label;
    body.appendChild(agent);
    body.appendChild(folder);
    row.appendChild(kicker);
    row.appendChild(body);
    if (verdict.offered) {
      row.disabled = newAgainInFlight;
      row.addEventListener("click", launchAgain);
    } else {
      row.disabled = true;
      var reason = document.createElement("div");
      reason.className = "ns-again-reason";
      reason.setAttribute("role", "status");
      reason.setAttribute("data-testid", "new-again-reason");
      reason.textContent = verdict.reason === "harness" ? t("newsession.again_unoffered_harness")
        : verdict.reason === "cwd" ? t("newsession.again_unoffered_cwd")
        : t("newsession.again_unverified");
      newAgainEl.appendChild(row);
      newAgainEl.appendChild(reason);
      return;
    }
    newAgainEl.appendChild(row);
  }

  /* S5/S7: one tap is one NEW explicit launch with the saved parameters
   * and a FRESH request id. Never the launch retry hold (PN-17 S1):
   * its reuse-by-form would match these very inputs and replay the
   * server's cached answer instead of launching. The live offer armed
   * the row; the same check runs again here, so a stale arm can never
   * post an unoffered harness or folder (S6). The in-flight guard keeps
   * a double tap from becoming two tabs from one intention. */
  function launchAgain() {
    if (newAgainInFlight) return;
    var record = loadAgainRecord();
    if (!record) { renderNewAgain(); return; }
    if (!nsModel.againOffered(record, againOffer()).offered) { renderNewAgain(); return; }
    var requestId = nsModel.againRequestId(
      function () {
        return window.crypto && window.crypto.randomUUID
          ? window.crypto.randomUUID() : null;
      },
      Date.now(),
      Math.random()
    );
    newAgainInFlight = true;
    renderNewAgain();
    fetch("/session/new", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(nsModel.againBody(record, requestId)),
    }))
      .then(function (resp) {
        if (resp.status === 200) return resp.json();
        maybeOfferPairing(resp);
        return null;
      })
      .then(function (body) {
        if (!body) {
          showToast(t("newsession.launch_failed"), 4000);
          return;
        }
        showToast(t("newsession.launched"), 4000);
        closeNewSheet();
        refreshHerd();  /* the new pane joins the conversation list */
      })
      .catch(function () { showToast(t("newsession.launch_failed"), 4000); })
      .then(function () {
        newAgainInFlight = false;
        if (newSheetOpen) renderNewAgain();
      });
  }

  function launchWorktreeSession(taskText) {
    if (!nsModel.worktreeFormState(newSessionState).launchable) {
      updateNewLaunchGate();
      return;
    }
    var title = (newTitleInput.value || "").trim();
    var branch = (newSessionState.wtBranch || "").trim();
    var base = (newSessionState.wtBase || "").trim();
    var parent = (newSessionState.wtParent || "").trim();
    var wtForm = {
      harness: newSessionState.harness,
      cwd: newSessionState.cwd,
      branch: branch,
      base: base,
      parent: parent,
      workspace_id: newSessionState.workspaceId || "",
      title: title || "",
      task: taskText || "",
    };
    var op = nsModel.worktreeRequestId(
      newWorktreeRetry,
      wtForm,
      function () {
        return window.crypto && window.crypto.randomUUID
          ? window.crypto.randomUUID() : null;
      },
      Date.now(),
      Math.random()
    );
    newWorktreeRetry = op.retry;
    clearWorktreeError();
    newLaunchBtn.disabled = true;
    var payload = {
      cwd: wtForm.cwd,
      branch: wtForm.branch,
      harness: wtForm.harness,
      request_id: op.request_id,
    };
    if (wtForm.base) payload.base = wtForm.base;
    if (wtForm.parent) payload.parent = wtForm.parent;
    if (wtForm.workspace_id) payload.workspace_id = wtForm.workspace_id;
    if (wtForm.title) payload.title = wtForm.title;
    if (wtForm.task) payload.task = wtForm.task;
    fetch("/session/worktree", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }))
      .then(function (resp) {
        if (resp.status === 200) return resp.json();
        maybeOfferPairing(resp);
        return resp.json().then(function (body) {
          /* Keep retry receipt on 502 (upstream/create error); retire on 409/422. */
          if (resp.status === 409 || resp.status === 422) {
            newWorktreeRetry = null;
          }
          var outcome = nsModel.parseWorktreeOutcome(resp.status, body);
          var msg = t(outcome.i18nKey);
          showWorktreeError(msg);
          showToast(msg, 4000);
          return null;
        }, function () {
          var fallback = t("newsession.wt_err_create");
          showWorktreeError(fallback);
          showToast(fallback, 4000);
          return null;
        });
      })
      .then(function (body) {
        if (!body) return;
        newWorktreeRetry = null;
        var paneId = body && typeof body.pane_id === "string" && body.pane_id
          ? body.pane_id : "";
        showToast(t("newsession.wt_created"), 4000);
        closeNewSheet();
        refreshHerd();
        if (paneId) selectAgent(paneId);
      })
      .catch(function () {
        var errMsg = t("newsession.wt_err_create");
        showWorktreeError(errMsg);
        showToast(errMsg, 4000);
      })
      .then(function () { if (newSheetOpen) updateNewLaunchGate(); });
  }

  /* ---------------- PN-22 phase 1: module creation ----------------
   * The extracted views are created here, before boot, with every
   * dependency injected — the modules never reach into this IIFE's
   * locals. Creation order (call-engine → cockpit → herd-sheet) lets
   * later modules take earlier apis directly; hooks that point the
   * other way are lazy closures over the api variables. */

  /* Call engine (extraction 3), created FIRST: the cockpit and the herd
   * sheet take its replay/reader hooks directly. Shared app state the
   * engine reads or writes arrives as accessor closures. */
  var CallEngineUI = window.CallEngine.createCallEngine({
    t: t,
    showBanner: showBanner,
    hideBanner: hideBanner,
    showMicNote: showMicNote,
    showToast: showToast,
    hideToast: hideToast,
    refreshState: refreshState,
    openEvents: openEvents,
    renderApprovalCard: renderApprovalCard,
    addAnnouncementTurn: addAnnouncementTurn,
    removeThinkingBubble: removeThinkingBubble,
    showThinkingBubble: showThinkingBubble,
    speakText: speakText,
    liveContextBarrier: liveContextBarrier,
    markCallIntent: markCallIntent,
    clearCallIntent: clearCallIntent,
    fetchWithTimeout: fetchWithTimeout,
    readFetch: readFetch,
    withDeviceAuth: withDeviceAuth,
    maybeOfferPairing: maybeOfferPairing,
    resolve: resolve,
    callsUI: callsUI,
    approvalFlow: approvalFlow,
    announcer: announcer,
    muted: muted,
    reader: reader,
    ttsEngine: ttsEngine,
    approvalEditOpen: approvalEditOpen,
    addTurn: addTurn,
    replaceLastUserTurn: replaceLastUserTurn,
    updateGhost: updateGhost,
    applyVoiceSwitch: applyVoiceSwitch,
    closeSettings: closeSettings,
    pairingUI: pairingUI,
    servedBuild: servedBuild,
    diag: diag,
    /* shared app state (accessors) */
    karaokeTurnSeqInc: function () { karaokeTurnSequence += 1; return karaokeTurnSequence; },
    interruptedFromReloadGet: function () { return interruptedFromReload; },
    interruptedFromReloadSet: function (v) { interruptedFromReload = v; },
    pollUnreachable: function () { return pollUnreachable; },
    selectedPane: function () { return selectedPane; },
    serverStreamsAsk: function () { return serverStreamsAsk; },
    sessionId: sessionId,
    /* engine-owned elements */
    callBtn: callBtn,
    pauseBtn: pauseBtn,
    stopBtn: stopBtn,
    player: player,
    interimTextEl: interimTextEl,
    recMeterEl: recMeterEl,
    recElapsedEl: recElapsedEl,
    stripStatusEl: stripStatusEl,
    meterCellsEl: meterCellsEl,
    statePill: statePill,
    pillMain: pillMain,
    pillSub: pillSub,
    drawer: drawer,
    drawerCloseBtn: drawerCloseBtn,
    callTimerEl: callTimerEl,
    voiceEngineBtn: voiceEngineBtn,
    diagPanel: diagPanel,
    diagText: diagText,
    diagStatus: diagStatus,
    fallbackForm: fallbackForm,
    textInput: textInput,
    consultPanel: consultPanel,
    callConsultIndicator: callConsultIndicator,
    conv: conv,
    glanceTurns: glanceTurns,
    toastEl: toastEl,
    callNewBtn: callNewBtn
  });

  /* Engine glue: same-name forwards for the staying call sites. */
  function setCallState() { return CallEngineUI.setCallState.apply(CallEngineUI, arguments); }
  function renderPill() { return CallEngineUI.renderPill.apply(CallEngineUI, arguments); }
  function renderInterimStrip() { return CallEngineUI.renderInterimStrip.apply(CallEngineUI, arguments); }
  function openDrawer() { return CallEngineUI.openDrawer.apply(CallEngineUI, arguments); }
  function closeDrawer() { return CallEngineUI.closeDrawer.apply(CallEngineUI, arguments); }
  function focusAfterDrawerClose() { return CallEngineUI.focusAfterDrawerClose.apply(CallEngineUI, arguments); }
  function startCall() { return CallEngineUI.startCall.apply(CallEngineUI, arguments); }
  function resumeCall() { return CallEngineUI.resumeCall.apply(CallEngineUI, arguments); }
  function startListening() { return CallEngineUI.startListening.apply(CallEngineUI, arguments); }
  function stopListening() { return CallEngineUI.stopListening.apply(CallEngineUI, arguments); }
  function enqueueAudio() { return CallEngineUI.enqueueAudio.apply(CallEngineUI, arguments); }
  function pumpAudio() { return CallEngineUI.pumpAudio.apply(CallEngineUI, arguments); }
  function stopAudio() { return CallEngineUI.stopAudio.apply(CallEngineUI, arguments); }
  function ask() { return CallEngineUI.ask.apply(CallEngineUI, arguments); }
  function readerSync() { return CallEngineUI.readerSync.apply(CallEngineUI, arguments); }
  function initSpeech() { return CallEngineUI.initSpeech.apply(CallEngineUI, arguments); }
  function buildMeterCells() { return CallEngineUI.buildMeterCells.apply(CallEngineUI, arguments); }
  function renderVoiceEngine() { return CallEngineUI.renderVoiceEngine.apply(CallEngineUI, arguments); }
  function micBaseState() { return CallEngineUI.micBaseState.apply(CallEngineUI, arguments); }
  function requestWakeLock() { return CallEngineUI.requestWakeLock.apply(CallEngineUI, arguments); }
  function voiceTimelinePush() { return CallEngineUI.voiceTimelinePush.apply(CallEngineUI, arguments); }
  function prepareReaderControls() { return CallEngineUI.prepareReaderControls.apply(CallEngineUI, arguments); }
  function readerNativeOperation() { return CallEngineUI.readerNativeOperation.apply(CallEngineUI, arguments); }
  function playReaderWithBrowser() { return CallEngineUI.playReaderWithBrowser.apply(CallEngineUI, arguments); }
  function selectGlanceReplay() { return CallEngineUI.selectGlanceReplay.apply(CallEngineUI, arguments); }
  function selectMainKaraoke() { return CallEngineUI.selectMainKaraoke.apply(CallEngineUI, arguments); }

  var CockpitUI = window.Cockpit.createCockpit({
    t: t,
    readFetch: readFetch,
    maybeOfferPairing: maybeOfferPairing,
    attachReplay: attachReplay,
    paintRunsInto: paintRunsInto,
    safeRender: safeRender,
    mermaidViewer: mermaidViewer,
    reader: reader,
    chip: chip,
    replyKeys: replyKeys,
    TAB_KEY: TAB_KEY,
    /* call-engine replay glue (engine created first) */
    syncGlanceReplay: CallEngineUI.syncGlanceReplay,
    prepareReaderControls: CallEngineUI.prepareReaderControls,
    /* herd row helpers (HerdSheet arrives after cockpit; lazy closures) */
    lastHerd: function () { return HerdSheetUI.lastHerdGet(); },
    herdRowMatches: function (row, pane) { return HerdSheetUI.herdRowMatches(row, pane); },
    agentDisplayName: function (row) { return HerdSheetUI.agentDisplayName(row); },
    formatContextWindow: function (row) { return HerdSheetUI.formatContextWindow(row); },
    /* shared focus state (app-owned) */
    selectedPane: function () { return selectedPane; },
    lastEffectivePane: function () { return lastEffectivePane; },
    lastView: function () { return lastView; }
  });

  /* Thin glue: the rest of this IIFE keeps calling the moved surfaces
   * under their old names; each call forwards to the module api. */
  function renderGlance() { return CockpitUI.renderGlance.apply(CockpitUI, arguments); }
  function renderGlanceLabel() { return CockpitUI.renderGlanceLabel.apply(CockpitUI, arguments); }
  function renderScreen() { return CockpitUI.renderScreen.apply(CockpitUI, arguments); }
  function refreshMirror() { return CockpitUI.refreshMirror.apply(CockpitUI, arguments); }
  function syncScreenBacklog() { return CockpitUI.syncScreenBacklog.apply(CockpitUI, arguments); }
  function historyPaneChanged() { return CockpitUI.historyPaneChanged.apply(CockpitUI, arguments); }
  function historyFollowPane() { return CockpitUI.historyFollowPane.apply(CockpitUI, arguments); }
  function paintHistoryFindCount() { return CockpitUI.paintHistoryFindCount.apply(CockpitUI, arguments); }
  function reconcileHistoryCards() { return CockpitUI.reconcileHistoryCards.apply(CockpitUI, arguments); }
  function paintHistoryMatches() { return CockpitUI.paintHistoryMatches.apply(CockpitUI, arguments); }
  function refreshWorkspaceFiles() { return CockpitUI.refreshWorkspaceFiles.apply(CockpitUI, arguments); }
  function setCockpitFullscreen() { return CockpitUI.setCockpitFullscreen.apply(CockpitUI, arguments); }

  /* Herd sheet (extraction 2): created after the cockpit so its deps can
   * take the cockpit api directly; hooks pointing back (renderPending,
   * the poll refreshers) are injected app functions. */
  var HerdSheetUI = window.HerdSheet.createHerdSheet({
    t: t,
    showToast: showToast,
    withDeviceAuth: withDeviceAuth,
    maybeOfferPairing: maybeOfferPairing,
    readFetch: readFetch,
    safeRender: safeRender,
    markPollError: markPollError,
    refreshState: refreshState,
    refreshView: refreshView,
    refreshConversation: refreshConversation,
    modelSwitchPoll: modelSwitchPoll,
    refreshModelSwitchOffer: refreshModelSwitchOffer,
    refreshOperatorDock: refreshOperatorDock,
    renderPending: renderPending,
    headerState: headerState,
    publishPaneSelection: publishPaneSelection,
    readerSync: CallEngineUI.readerSync,
    PANE_KEY: PANE_KEY,
    /* cockpit api (created above) */
    refreshMirror: CockpitUI.refreshMirror,
    syncScreenBacklog: CockpitUI.syncScreenBacklog,
    historyFollowPane: CockpitUI.historyFollowPane,
    refreshWorkspaceFiles: CockpitUI.refreshWorkspaceFiles,
    renderGlanceLabel: CockpitUI.renderGlanceLabel,
    historyPaneChanged: CockpitUI.historyPaneChanged,
    glanceNeedsWipeSet: CockpitUI.glanceNeedsWipeSet,
    lastScreenTextSet: CockpitUI.lastScreenTextSet,
    currentAgentTabIdGet: CockpitUI.currentAgentTabIdGet,
    /* header picker elements (painted by the staying header state too) */
    panePicker: panePicker,
    panePickerLabel: panePickerLabel,
    panePickerSub: panePickerSub,
    /* shared focus state (app-owned) */
    selectedPane: function () { return selectedPane; },
    selectedPaneSet: function (v) {
      var changed = v !== selectedPane;
      selectedPane = v;
      if (changed) resetProjectCommandsOnPaneChange();
    },
    lastEffectivePane: function () { return lastEffectivePane; },
    lastEffectivePaneSet: function (v) {
      var changed = v !== lastEffectivePane;
      lastEffectivePane = v;
      if (changed) resetProjectCommandsOnPaneChange();
    },
    lastView: function () { return lastView; },
    openPaneActions: function (target) { if (paneActionsUI) paneActionsUI.openPane(target); },
    openTabActions: function (target) { if (paneActionsUI) paneActionsUI.openTab(target); }
  });

  var paneActionsUI = window.PaneActions && typeof window.PaneActions.createPaneActions === "function"
    ? window.PaneActions.createPaneActions({
        t: t,
        showToast: showToast,
        withDeviceAuth: withDeviceAuth,
        maybeOfferPairing: maybeOfferPairing,
        getMux: function () { return HerdSheetUI.lastMuxGet(); },
        onMutated: function () {
          refreshHerd();
          HerdSheetUI.refreshSpaces();
        }
      })
    : null;

  /* Herd glue: same-name forwards for the staying call sites. */
  function renderHerd() { return HerdSheetUI.renderHerd.apply(HerdSheetUI, arguments); }
  function selectAgent() { return HerdSheetUI.selectAgent.apply(HerdSheetUI, arguments); }
  function applyVoiceSwitch() { return HerdSheetUI.applyVoiceSwitch.apply(HerdSheetUI, arguments); }
  function refreshHerd() { return HerdSheetUI.refreshHerd.apply(HerdSheetUI, arguments); }
  function blockedAgents() { return HerdSheetUI.blockedAgents.apply(HerdSheetUI, arguments); }
  function herdEntry() { return HerdSheetUI.herdEntry.apply(HerdSheetUI, arguments); }
  function herdRowMatches() { return HerdSheetUI.herdRowMatches.apply(HerdSheetUI, arguments); }
  function agentDisplayName() { return HerdSheetUI.agentDisplayName.apply(HerdSheetUI, arguments); }
  function setConvSheet() { return HerdSheetUI.setConvSheet.apply(HerdSheetUI, arguments); }
  function closeConvSheet() { return HerdSheetUI.closeConvSheet.apply(HerdSheetUI, arguments); }

  /* ---------------- boot ---------------- */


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
     * fallback. PN-09 S4: the host-aware applier consumes BOTH the
     * pane id and the `h` machine name in the same URL cleanup, and
     * verifies the host before the selection moves. */
    applyPaneDeepLink();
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
    approvalFlow.recover(CallEngineUI.sessionIdGet()).then(function (payload) {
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
      renderHerd(HerdSheetUI.lastHerdGet(), HerdSheetUI.lastPeersGet());
      paintHistoryFindCount();
      /* POST-13B: the offer's dynamic count line follows the locale. */
      paintSupportCard();
      /* P132-03: the walky sheet re-paints its state words and times. */
      if (walkyUI) walkyUI.repaint();
      if (sentUI) sentUI.repaint();
      /* P132-52: an open actions palette re-renders its chrome in the new locale. */
      if (actionsPaletteUI && actionsPaletteUI.isOpen()) actionsPaletteUI.refresh();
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
        sentSuggest: $("sent-suggest-btn"),
        language: $("language-btn"),
      },
      labels: {
        font: function (key) { return t(key); },
        zen: function (key) { return t(key); },
        haptics: function (key) { return t(key); },
        sentSuggest: function (key) { return t(key); },
        language: function (key) { return t(key); },
      },
      /* P132-07: only the chips follow this switch; GET/POST/DELETE on
       * /sent are never called from here. */
      onSentSuggest: function (on) { if (sentUI) sentUI.setSuggestEnabled(on); },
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
      write: function (url, options) { return writeFetch(url, options); },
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
        setReplyDraft(text);
        sendComposerReply(false);
      },
      fillComposer: function (text) {
        setReplyDraft(text);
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
    var herdRows = HerdSheetUI.lastHerdGet();
    for (var i = 0; i < herdRows.length; i++) {
      if (herdRowMatches(herdRows[i], pane)) { family = herdRows[i].agent || null; break; }
    }
    var key = (family || "?") + "|" + (pane || "?");
    if (key === lastDockKey) return;
    lastDockKey = key;
    operatorDock.update(family, pane);
  }

  /* PN-21 — the command palette: the composer's «/» surface over the
   * dock's OWN model (dock.model()) plus on-open project/user
   * `.claude/commands` (P132-18). NEVER fetched on boot — only when the
   * palette opens for an active pane, epoch/pane-guarded against stale
   * responses. Escape and the transparent backdrop dismiss with zero
   * sends. */
  var cmdPalette = null;
  var cmdPaletteBackdrop = null;
  var projectCmdState = {
    paneId: null,
    epoch: 0,
    rows: [],
  };
  function activePalettePane() {
    return lastEffectivePane || replyForm.getAttribute("data-pane") || null;
  }
  function resetProjectCommandsOnPaneChange() {
    closePalette();
    /* P132-16 S3: a pane change closes the «@» list and discards whatever
     * it was still waiting for (the stale answer must never land in the
     * next pane's draft). */
    if (atCompleteUI) atCompleteUI.close("pane");
    if (typeof projectCmdState !== "undefined" && projectCmdState) {
      projectCmdState.rows = [];
      projectCmdState.paneId = null;
      projectCmdState.epoch++;
    }
  }
  function fetchProjectCommandsOnOpen() {
    var paneId = activePalettePane();
    if (!paneId || !window.CommandPalette) return;
    if (projectCmdState.paneId !== paneId) {
      projectCmdState.paneId = paneId;
      projectCmdState.rows = [];
    }
    var reqEpoch = ++projectCmdState.epoch;
    var reqPane = paneId;
    var url = "/operator/claude-commands?pane_id=" + encodeURIComponent(reqPane);
    readFetch(url).then(function (resp) {
      if (!resp || !resp.ok) return null;
      return resp.json().catch(function () { return null; });
    }).then(function (body) {
      if (reqEpoch !== projectCmdState.epoch) return;
      if (activePalettePane() !== reqPane) return;
      if (!body || !Array.isArray(body.commands)) {
        var hadRows = projectCmdState.rows.length > 0;
        projectCmdState.rows = [];
        if (hadRows && cmdPalette && cmdPalette.isOpen()) cmdPalette.refresh();
        return;
      }
      projectCmdState.rows = body.commands;
      if (cmdPalette && cmdPalette.isOpen()) cmdPalette.refresh();
    }).catch(function () {
      if (reqEpoch !== projectCmdState.epoch) return;
      if (activePalettePane() !== reqPane) return;
      var hadRows = projectCmdState.rows.length > 0;
      projectCmdState.rows = [];
      if (hadRows && cmdPalette && cmdPalette.isOpen()) cmdPalette.refresh();
      /* Fail-soft: TOML dock catalog stays 100% intact. */
    });
  }
  if (window.CommandPalette) {
    cmdPalette = CommandPalette.createCommandPalette({
      doc: document,
      host: $("cmd-palette"),
      t: t,
      entries: function () {
        var dockRows = CommandPalette.paletteEntries(operatorDock.model(), t);
        var activePane = activePalettePane();
        var projRows = (activePane && projectCmdState.paneId === activePane)
          ? CommandPalette.projectCommandEntries(projectCmdState.rows)
          : [];
        return dockRows.concat(projRows);
      },
      onPick: function (kind, id, row) {
        if (kind === "project_cmd") {
          var pickPane = activePalettePane();
          if (!projectCmdState.paneId || !pickPane || pickPane !== projectCmdState.paneId) {
            closePalette();
            return;
          }
        }
        closePalette();
        if (kind === "project_cmd") {
          var cmdText = "/" + id;
          var hint = row && typeof row.argumentHint === "string" ? row.argumentHint.trim() : "";
          if (hint) {
            setReplyDraft(cmdText + " ");
            try {
              replyInput.focus();
              var end = replyInput.value.length;
              if (typeof replyInput.setSelectionRange === "function") {
                replyInput.setSelectionRange(end, end);
              }
            } catch (err) { /* detached */ }
            return;
          }
          setReplyDraft(cmdText);
          sendComposerReply(false);
          return;
        }
        operatorDock.activate(kind, id);
      },
    });
    cmdPaletteBackdrop = $("cmd-palette-backdrop");
  }
  function paletteBackdrop(showIt) {
    if (cmdPaletteBackdrop) cmdPaletteBackdrop.classList.toggle("hidden", !showIt);
  }
  function closePalette() {
    /* Invalidate any in-flight project-command fetch for the closed open. */
    projectCmdState.epoch++;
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
          fetchProjectCommandsOnOpen();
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

  /* P132-52 — the global actions palette: one door (Ctrl+K / Cmd+K on a
   * keyboard, the header button everywhere) to the panes waiting for
   * the operator, the recent ones, every pane, the cached spaces, the
   * views/sheets and the dock's OWN model. ZERO requests on open: the
   * rows come from the polled herd (HerdSheetUI.lastHerdGet), the
   * /session/roots cache a sheet already filled (HerdSheetUI.lastSpacesGet,
   * else the New sheet's own offer) and operatorDock.model() through
   * CommandPalette.paletteEntries — never a second source, never a
   * fetch. Every pick dispatches through the path its own button already
   * uses: selectAgent for a pane (the conv-sheet row's path), ONE POST
   * /workspace/focus for a space (the Espacios chip's route), the
   * verified openers for the views, the dock's activate for its rows
   * (destructive guard and confirm/danger cards included). Closing
   * (Escape / backdrop) dispatches nothing. The «/» palette above is
   * untouched. */
  var actionsPaletteUI = null;
  function actionsPaletteViews() {
    var views = [];
    /* The pane views exist only while a pane is being shown. */
    if (!agentView.classList.contains("hidden")) views.push("files", "terminal", "history");
    views.push("new", "calls", "pending", "settings");
    /* Consult is display-only (an SSE report): offered while the report
     * is on screen, and then it only brings that report into view. */
    if (consultPanel && !consultPanel.classList.contains("hidden")) views.push("consult");
    return views;
  }
  function actionsPaletteSpaces() {
    var rows = HerdSheetUI.lastSpacesGet ? HerdSheetUI.lastSpacesGet() : [];
    if (rows && rows.length) return rows;
    return Array.isArray(newLastOffer.spaces) ? newLastOffer.spaces : [];
  }
  function actionsPaletteFocusSpace(entry) {
    /* The Espacios chip's verified route, with its own toasts; the same
     * refresh set a chip tap triggers once the focus landed. */
    fetch("/workspace/focus", withDeviceAuth({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workspace_id: entry.id }),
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
        showToast(t("spaces.focused", { name: entry.label }), 4000);
        refreshState();
      })
      .catch(function () { showToast(t("spaces.focus_failed"), 4000); });
  }
  var ACTION_VIEW_OPENERS = {
    files: function () { CockpitUI.selectAgentTab("files"); },
    terminal: function () { CockpitUI.selectAgentTab("terminal"); },
    history: function () { CockpitUI.openHistoryTab(); },
    new: function () { openNewSheet(); },
    calls: function () { openCallsSheet(); },
    pending: function () { openPendingSheet(); },
    settings: function () { openSettings(); },
    consult: function () {
      if (consultPanel && typeof consultPanel.scrollIntoView === "function") {
        consultPanel.scrollIntoView({ block: "start" });
      }
    },
  };
  function toggleActionsPalette(focusInput) {
    if (!actionsPaletteUI) return;
    if (actionsPaletteUI.isOpen()) actionsPaletteUI.close();
    else actionsPaletteUI.open({ focusInput: !!focusInput });
  }
  if (window.ActionsPalette && window.CommandPalette && $("actions-palette")) {
    actionsPaletteUI = ActionsPalette.createActionsPalette({
      doc: document,
      host: $("actions-palette"),
      backdrop: $("actions-palette-backdrop"),
      input: $("actions-palette-input"),
      list: $("actions-palette-list"),
      button: actionsPaletteBtn,
      t: t,
      foldSearchText: CommandPalette.foldSearchText,
      filterEntries: CommandPalette.filterEntries,
      paletteEntries: CommandPalette.paletteEntries,
      recentWindowS: window.HerdGroup && typeof HerdGroup.RECENT_WINDOW_S === "number"
        ? HerdGroup.RECENT_WINDOW_S : 30 * 60,
      paneId: function (row) { return HerdSheetUI.paneRowId(row); },
      paneName: function (row) { return HerdSheetUI.agentDisplayName(row); },
      paneSub: function (row) { return HerdSheetUI.agentWorkspaceSub(row); },
      paneStatus: function (row) { return HerdSheetUI.displayStatus(row); },
      sources: function () {
        var viewing = !agentView.classList.contains("hidden");
        return {
          herd: HerdSheetUI.lastHerdGet(),
          selectedPane: lastEffectivePane || selectedPane,
          spaces: actionsPaletteSpaces(),
          views: actionsPaletteViews(),
          /* The dock belongs to the pane being viewed: its rows are
           * offered (and dispatched) only while one is on screen. */
          dockModel: viewing ? operatorDock.model() : null,
        };
      },
      onPick: function (entry) {
        if (entry.kind === "pane") { selectAgent(entry.id); return; }
        if (entry.kind === "space") { actionsPaletteFocusSpace(entry); return; }
        if (entry.kind === "view") {
          if (ACTION_VIEW_OPENERS[entry.id]) ACTION_VIEW_OPENERS[entry.id]();
          return;
        }
        /* Dock rows (quick replies, commands, key presets, launchers):
         * the dock re-finds the row from its own model — the SAME
         * verified path the «/» palette and the dock buttons use. */
        operatorDock.activate(entry.kind, entry.id);
      },
    });
    /* Ctrl+K / Cmd+K from any view. The herd-sheet's text-field guard,
     * verbatim: inside a field the chord may belong to the app, so it
     * is left alone — except the palette's OWN query field, where the
     * chord means "close" (it has no other meaning there). A held key
     * (repeat) never toggles repeatedly. */
    document.addEventListener("keydown", function (event) {
      if (event.defaultPrevented) return;
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.repeat) return;
      var key = event.key || "";
      if (key !== "k" && key !== "K") return;
      var target = event.target;
      var own = $("actions-palette-input");
      if (target !== own && target && target.closest && target.closest("input, textarea, select, [contenteditable]")) return;
      event.preventDefault();
      toggleActionsPalette(true);
    });
    /* The header button: a fine pointer focuses the query (type right
     * away); a coarse one keeps the phone's keyboard down so the
     * pre-typed list stays readable — the operator taps the field to
     * type. */
    if (actionsPaletteBtn) {
      actionsPaletteBtn.addEventListener("click", function () {
        var coarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
        toggleActionsPalette(!coarse);
      });
    }
  }

  /* P132-53 — the Ctrl+B prefix shortcuts (shortcuts.js). One prefix, one
   * key, ONE action, each through the SAME verified opener its visible
   * control uses: the palette through the Ctrl+K path, settings through
   * its button's toggle, the conversation sheet through its own
   * open/close semantics, find through openHistoryTab (which reveals and
   * focuses the bar), the composer through focus (its tab first when
   * another reading view is on screen), zen through the settings model
   * and — Q1 — the rail through herd-sheet's toggleRail, the path the
   * old bare Ctrl+B listener ran. The module owns the text-field guard
   * (S2), the browser-reserved rejection (S3) and the call guard (S5):
   * during a call, or while #call-drawer is open or focused, nothing arms
   * and nothing fires, so no chord ever steals the drawer's focus or
   * opens/closes it. ZERO boot traffic: the overlay is built from the
   * table and the DOM already on screen. */
  if (window.Shortcuts) {
    Shortcuts.createShortcuts({
      doc: document,
      storage: localStorage,
      t: t,
      hintsHost: $("shortcuts-hints"),
      drawer: $("call-drawer"),
      isCallActive: function () { return CallEngineUI.isInCallGet(); },
      showToast: function (text, ms) { showToast(text, ms); },
      actions: {
        open_palette: function () { toggleActionsPalette(true); },
        settings: function () { if (settingsOpen) closeSettings(); else openSettings(); },
        conv_sheet: function () {
          if (HerdSheetUI.convSheetOpenGet()) closeConvSheet();
          else HerdSheetUI.openConvSheet();
        },
        find_history: function () { CockpitUI.openHistoryTab(); },
        /* The composer is shared by every reading view (it sits above the
         * tab panels), so a plain focus is the whole opener. */
        focus_composer: function () {
          var el = $("pane-reply-input");
          if (el) el.focus();
        },
        zen: function () {
          if (settingsPanel && settingsPanel.get) settingsPanel.setZen(!settingsPanel.get().zen);
        },
        rail_toggle: function () { HerdSheetUI.toggleRail(); },
        new_session: function () { openNewSheet(); },
      },
    });
  }

  /* P132-16 — the composer's «@» path autocomplete (at-complete.js). ZERO
   * boot traffic: a request leaves only while the draft is focused and a
   * non-empty «@token» sits at the caret, debounced, epoch/pane-guarded.
   * The module owns the list and its keyboard; its keydown registers
   * BEFORE the Enter handler below, so a list-owned Enter (defaultPrevented)
   * never sends. app.js injects the bearer-carrying readFetch and the
   * active pane; a pane change closes it (resetProjectCommandsOnPaneChange).
   * Created only when the module and its markup are both here. */
  var atCompleteUI = window.AtComplete && $("at-complete")
    ? AtComplete.createAtComplete({
      doc: document,
      host: $("at-complete"),
      input: replyInput,
      readFetch: readFetch,
      paneId: function () { return activePalettePane(); },
      win: window,
    })
    : null;

  /* P132-13 S1/S3: the textarea's Enter. Collapsed, Enter sends — the
   * single-line contract — and Shift+Enter breaks a line. Expanded, Enter
   * IS the line break and Ctrl/Cmd+Enter sends. Registered AFTER the
   * palette's own keydown handler above, so a palette-owned Enter
   * (defaultPrevented) is left alone; an IME composition's Enter commits
   * a candidate and never sends. */
  replyInput.addEventListener("keydown", function (event) {
    if (event.key !== "Enter" || event.defaultPrevented) return;
    if (event.isComposing || event.keyCode === 229) return;
    var expanded = composerExpandedUI && composerExpandedUI.isOpen();
    var sendKey = event.ctrlKey || event.metaKey;
    if (expanded ? !sendKey : event.shiftKey) return;
    event.preventDefault();
    if (expanded) composerExpandedUI.send();
    else submitReplyForm();
  });

  if ("serviceWorker" in navigator) {
    /* A notification tap on an ALREADY-OPEN window: the worker focuses
     * it and sends the chat here (it never reloads a live window). A
     * pane the herd no longer knows (stale notification) is ignored so
     * it cannot hijack the shared selection; an unloaded herd applies
     * anyway and degrades through the effective-pane fallback.
     * PN-43 S1: a relayed tap names its machine — the SAME bounded host
     * verdict the boot deep link uses. Unknown, unreachable or
     * unverifiable hosts get the honest localized message and the pane
     * switch never moves; a known host selects through the ordinary
     * flow. Without hostId (older worker) the message applies exactly
     * as before. */
    navigator.serviceWorker.addEventListener("message", function (event) {
      var data = event && event.data;
      if (!data || data.type !== "brain-open-pane" || !data.paneId) return;
      var target = String(data.paneId);
      if (data.hostId) {
        verifyHerdHost(String(data.hostId), function () {
          if (target !== selectedPane) selectAgent(target);
        });
        return;
      }
      if (!HerdSheetUI.lastHerdGet().length || herdEntry(target)) selectAgent(target);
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
