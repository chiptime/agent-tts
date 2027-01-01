/* Herd sheet module (PN-22 phase 1) — the conversation sheet and its
 * contents: the agent/conversation picker (the herd render), the
 * POST-03 adaptive left rail (pure model marked @rail-pure), the
 * Espacios switcher (pure model marked @spaces-pure) and the sheet's
 * open/close + rail collapse semantics. Extracted VERBATIM from
 * app.js (behaviour byte-identical); every dependency is injected —
 * this module never reaches into app.js locals. The cockpit api
 * arrives as function deps; the shared pane focus state arrives as
 * accessor functions. */


(function (global) {
  "use strict";

  function $ (id) { return document.getElementById(id); }

  function createHerdSheet(deps) {
    var t = deps.t;
    var showToast = deps.showToast;
    var withDeviceAuth = deps.withDeviceAuth;
    var maybeOfferPairing = deps.maybeOfferPairing;
    var readFetch = deps.readFetch;
    var safeRender = deps.safeRender;
    var refreshState = deps.refreshState;
    var refreshView = deps.refreshView;
    var refreshConversation = deps.refreshConversation;
    var modelSwitchPoll = deps.modelSwitchPoll;
    var refreshModelSwitchOffer = deps.refreshModelSwitchOffer;
    var refreshOperatorDock = deps.refreshOperatorDock;
    var renderPending = deps.renderPending;
    var headerState = deps.headerState;
    var publishPaneSelection = deps.publishPaneSelection;
    var readerSync = deps.readerSync;
    var PANE_KEY = deps.PANE_KEY;
    var refreshMirror = deps.refreshMirror;
    var syncScreenBacklog = deps.syncScreenBacklog;
    var historyFollowPane = deps.historyFollowPane;
    var refreshWorkspaceFiles = deps.refreshWorkspaceFiles;
    var renderGlanceLabel = deps.renderGlanceLabel;
    var historyPaneChanged = deps.historyPaneChanged;
    var glanceNeedsWipeSet = deps.glanceNeedsWipeSet;
    var lastScreenTextSet = deps.lastScreenTextSet;
    var currentAgentTabIdGet = deps.currentAgentTabIdGet;
    var panePicker = deps.panePicker;
    var panePickerLabel = deps.panePickerLabel;
    var panePickerSub = deps.panePickerSub;
    var markPollError = deps.markPollError;
    /* PN-22: herd-owned elements, resolved at creation (same ids the
   * monolith looked up at load). */
    var convSheet = $("conv-sheet");
    var convBackdrop = $("conv-backdrop");
    var convCloseBtn = $("conv-close");
    var convList = $("conv-list");
    var herdNote = $("herd-note");

    /* The sheet's own open state (the monolith declared it among the
     * call-state vars; the sheet module owns it now). */
    var convSheetOpen = false;

    /* PN-22 seam accessors: the only herd state other modules read. */
    function lastHerdGet() { return lastHerd; }
    function lastPeersGet() { return lastPeers; }
    function convSheetOpenGet() { return convSheetOpen; }
    function convSheetOpenSet(v) { convSheetOpen = !!v; }
    /* PN-09 S4: the deep-link host verdict must wait for a REAL /herd
     * answer (PN-01 D1) before judging a host unknown — an offline boot
     * is not an unknown crew. */
    function herdKnownGet() { return herdKnown; }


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
    /* PN-09 S1: the mux explanation rides the same on-open discipline. */
    refreshMux();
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
        var spaceRow = {
          workspace_id: id,
          label: label,
          cwd: typeof space.cwd === "string" && space.cwd ? space.cwd : "",
          focused: !!space.focused,
        };
        if (typeof space.tab_id === "string" && space.tab_id) {
          spaceRow.tab_id = space.tab_id;
        }
        rows.push(spaceRow);
      }
      return { mode: "rows", rows: rows };
    }

    return { section: section };
  }
  /* @spaces-pure-end */

  /* ---------------- PN-09 S1/S2/S4: mux facts, child naming, host verdicts
   * Pure shaping for the active multiplexer's declared capabilities, the
   * child a dead pane belongs to, and a crew host-name verdict. No
   * closures, no DOM: the wiring below injects the results. */

  /* @mux-pure-start */
  /* The capability cells this PWA can explain, each with its i18n note
   * key (the mux cannot do this for the operator). The vocabulary is
   * CLOSED here on purpose: a cell the PWA does not know is never
   * iterated, so a future server key can never render raw. */
  var MUX_CELL_NOTE_KEYS = {
    pane_grid: "mux.no_pane_grid",
    ansi_screen: "mux.no_ansi_screen",
    scrollback: "mux.no_scrollback",
    prompt_submit: "mux.no_prompt_submit",
    keys: "mux.no_keys",
    tabs: "mux.no_tabs",
    agent_start: "mux.no_agent_start",
    agent_detection: "mux.no_agent_detection",
    session_ref: "mux.no_session_ref"
  };

  function muxCapsModel() {
    /* notes(mux): the note KEYS for every KNOWN capability cell the mux
     * does not declare. An absent mux, a payload without capability
     * facts, or a mux that declares everything yields [] — absence is
     * the null, nothing is claimed either way (S1). */
    function notes(mux) {
      if (!mux || typeof mux !== "object") return [];
      var caps = mux.capabilities;
      var supported = caps && Array.isArray(caps.supported) ? caps.supported : null;
      if (!supported) return [];
      var have = {};
      for (var i = 0; i < supported.length; i++) {
        if (typeof supported[i] === "string") have[supported[i]] = true;
      }
      var out = [];
      for (var cell in MUX_CELL_NOTE_KEYS) {
        if (Object.prototype.hasOwnProperty.call(MUX_CELL_NOTE_KEYS, cell) && !have[cell]) {
          out.push(MUX_CELL_NOTE_KEYS[cell]);
        }
      }
      return out;
    }
    return { notes: notes };
  }

  /* The mux child a pane belongs to (S2): the pane id's origin prefix
   * first (composite.py's ORIGIN_PREFIXES — tmux:/zellij:; herdr ids
   * are bare by contract), then the snapshot's unreachable child. No
   * evidence means "" — a name is never guessed. */
  function muxChildOf(paneId, mux) {
    var id = typeof paneId === "string" ? paneId : "";
    if (id.indexOf("tmux:") === 0) return "tmux";
    if (id.indexOf("zellij:") === 0) return "zellij";
    if (mux && Array.isArray(mux.children)) {
      for (var i = 0; i < mux.children.length; i++) {
        var child = mux.children[i];
        if (child && child.name && child.reachable === false) return String(child.name);
      }
    }
    return "";
  }

  /* A crew host name's verdict (S4): "unreachable" when a peer names it
   * and its sweep cannot reach it, "known" when any herd row or a
   * reachable peer names it, "unknown" otherwise (a bare pane id never
   * counts — hosts are machine names, not pane ids). */
  function hostState(host, herd, peers) {
    var name = typeof host === "string" ? host : "";
    if (!name) return "unknown";
    if (Array.isArray(peers)) {
      for (var i = 0; i < peers.length; i++) {
        var peer = peers[i];
        if (peer && peer.name === name) {
          return peer.state === "unreachable" ? "unreachable" : "known";
        }
      }
    }
    if (Array.isArray(herd)) {
      for (var j = 0; j < herd.length; j++) {
        if (herd[j] && herd[j].host === name) return "known";
      }
    }
    return "unknown";
  }
  /* @mux-pure-end */

  var spModel = spacesSwitchModel();
  var muxCaps = muxCapsModel();
  /* PN-09 S1/S2: the sheet-open /state snapshot of the active mux
   * (children reachability + declared capabilities). Absent until the
   * first fetch answers — the sheet then claims nothing. */
  var lastMuxState = null;
  var convSpacesEl = null;
  var convSpacesBody = null;
  /* P132-52: the rows of the LAST /session/roots payload this section
   * rendered — the read-only seam the global actions palette reads for
   * its «Espacios» block, so opening it costs no fetch. Written only by
   * renderSpaces, from the payload it just painted. */
  var lastSpacesRows = [];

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
    if (body.mux && typeof body.mux === "object") {
      var incomingHasCaps = !!(body.mux.capabilities && Array.isArray(body.mux.capabilities.supported));
      var currentHasCaps = !!(lastMuxState && lastMuxState.capabilities && Array.isArray(lastMuxState.capabilities.supported));
      if (incomingHasCaps || !currentHasCaps) lastMuxState = body.mux;
    }
    ensureSpacesSection();
    var shape = spModel.section(body.spaces, body.mux);
    lastSpacesRows = shape.mode === "rows" ? shape.rows : [];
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
    if (space.tab_id && deps.openTabActions) {
      var wrap = document.createElement("span");
      wrap.className = "cs-space-wrap";
      wrap.appendChild(btn);
      var actBtn = document.createElement("button");
      actBtn.type = "button";
      actBtn.className = "cs-space-actions";
      actBtn.setAttribute("data-tab-actions", space.tab_id);
      actBtn.setAttribute("aria-label", t("paneActions.open_tab", { name: space.label }));
      actBtn.textContent = "⋯";
      actBtn.addEventListener("click", (function (row) {
        return function (ev) {
          ev.stopPropagation();
          deps.openTabActions({
            id: row.tab_id,
            label: row.label,
            mux: lastMuxState,
          });
        };
      })(space));
      wrap.appendChild(actBtn);
      convSpacesBody.appendChild(wrap);
      return;
    }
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

  /* ---------------- PN-09 S1: the mux explanation note ----------------
   * The conversation sheet answers to the operator LOOKING at it, so
   * the mux's own facts ride the SAME on-open discipline as the spaces
   * section: one /state read per open, never a boot-time or polled
   * fetch. The note is an EXPLANATION, not an error: the localized
   * "what this multiplexer cannot do" lines derived from the declared
   * capabilities, shown only when there is something to say. */

  var convMuxEl = null;
  var convMuxTitle = null;
  var convMuxBody = null;

  function ensureMuxNote() {
    if (convMuxEl) return;
    /* The spaces section is created first so the note always sits
     * AFTER it, whatever order the two on-open fetches answer in. */
    ensureSpacesSection();
    convMuxEl = document.createElement("div");
    convMuxEl.id = "conv-mux";
    convMuxEl.style.cssText =
      "flex:0 0 auto;padding:10px 14px;border-bottom:1px solid var(--line);display:none;";
    convMuxTitle = document.createElement("div");
    convMuxTitle.style.cssText =
      "font-size:13px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;";
    convMuxEl.appendChild(convMuxTitle);
    convMuxBody = document.createElement("div");
    convMuxBody.style.cssText = "margin-top:6px;";
    convMuxEl.appendChild(convMuxBody);
    convList.parentNode.insertBefore(convMuxEl, convList);
  }

  function renderMuxNote(mux) {
    ensureMuxNote();
    var notes = muxCaps.notes(mux);
    if (!notes.length) {
      /* An older server, a fully-capable mux, or no capability facts:
       * nothing is rendered and nothing breaks (S1). */
      convMuxEl.style.display = "none";
      return;
    }
    var name = mux && typeof mux.name === "string" && mux.name ? mux.name : "";
    convMuxTitle.textContent = t("mux.active", { name: name });
    while (convMuxBody.firstChild) {
      convMuxBody.removeChild(convMuxBody.firstChild);
    }
    for (var i = 0; i < notes.length; i++) {
      var line = document.createElement("div");
      line.style.cssText =
        "padding:2px 0;font-size:var(--fs-sm);color:var(--muted);font-style:italic;";
      /* Text node only: note keys are this file's own closed vocabulary. */
      line.textContent = t(notes[i]);
      convMuxBody.appendChild(line);
    }
    convMuxEl.style.display = "";
  }

  function refreshMux() {
    readFetch("/state")
      .then(function (resp) { return resp.json(); })
      .then(function (body) {
        lastMuxState = body && typeof body === "object" &&
          body.mux && typeof body.mux === "object" ? body.mux : null;
        renderMuxNote(lastMuxState);
        /* The snapshot may name (or clear) an unreachable child: the
         * informational rows re-key through the ordinary render. */
        safeRender("herd", renderHerd, lastHerd, lastPeers);
      })
      .catch(function () { /* keep the last render, like refreshSpaces */ });
  }
  /* ---------------- herd + selected agent ---------------- */

  function effectiveSelected(herd) {
    if (deps.selectedPane() && herd.some(function (a) { return herdRowMatches(a, deps.selectedPane()); })) {
      return deps.selectedPane();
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

  /* lastPending / lastPendingSignal / pendingBannerTapPane / lastView /
   * permissionPane / permissionRequest / permissionBlocked /
   * lastEffectivePane stay APP-OWNED (renderPending + the permission
   * cards are app glue in phase 1); this module reads them through
   * injected accessors only. */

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

  /* Small Spanish label for a sheet row's status pill (idle hides it).
   * PN-09 S2: a dead mux child's panes arrive "unreachable"
   * (mux/composite.py) and get their own localized entry — the raw
   * English string is never painted. */
  var AGENT_STATUS_TEXT = {
    working: "status.working", blocked: "status.blocked", done: "status.done", error: "status.error",
    unreachable: "status.unreachable"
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
    deps.lastEffectivePaneSet(effective);
    refreshOperatorDock();
    var fellBack = !!(deps.selectedPane() && effective !== deps.selectedPane());
    herdNote.classList.toggle("hidden", !fellBack);
    if (fellBack) {
      herdNote.textContent = t("herd.disappeared");
      deps.selectedPaneSet(effective);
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
        el = document.createElement("div");
        el.className = "conv-row";
        el.setAttribute("data-pane", id);
        var selectBtn = document.createElement("button");
        selectBtn.type = "button";
        selectBtn.className = "cr-select";
        var dotEl = document.createElement("span");
        dotEl.className = "st";
        dotEl.textContent = "●";
        selectBtn.appendChild(dotEl);
        var mainEl = document.createElement("span");
        mainEl.className = "cr-main";
        selectBtn.appendChild(mainEl);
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
        selectBtn.appendChild(statusEl);
        var checkEl = document.createElement("span");
        checkEl.className = "cr-check";
        checkEl.setAttribute("aria-hidden", "true");
        checkEl.textContent = "✓";
        selectBtn.appendChild(checkEl);
        selectBtn.addEventListener("click", (function (paneId) {
          return function () {
            selectAgent(paneId);
            closeConvSheet();
          };
        })(id));
        el.appendChild(selectBtn);
        if (deps.openPaneActions) {
          var actionsBtn = document.createElement("button");
          actionsBtn.type = "button";
          actionsBtn.className = "cr-actions-btn";
          actionsBtn.setAttribute("data-pane-actions", id);
          actionsBtn.setAttribute("aria-label", t("paneActions.open_pane", { name: name }));
          actionsBtn.textContent = "⋯";
          actionsBtn.addEventListener("click", (function (paneId) {
            return function (ev) {
              ev.stopPropagation();
              var rowAgent = herdEntry(paneId);
              var rowLabel = rowAgent ? agentDisplayName(rowAgent) : paneId;
              deps.openPaneActions({
                id: paneId,
                label: rowLabel,
                mux: lastMuxState,
              });
            };
          })(id));
          el.appendChild(actionsBtn);
        }
      }
      var status = displayStatus(agent);
      /* PN-09 S2: an unreachable pane names its dead child when the
       * evidence exists (the pane id's origin prefix, or the mux
       * snapshot's unreachable child) — «sin conexión (tmux)». No
       * evidence, no suffix: a name is never guessed. */
      var chipChild = status === "unreachable"
        ? muxChildOf(agent.pane_id, lastMuxState) : "";
      var statusText = status && status !== "idle"
        ? (AGENT_STATUS_TEXT[status]
          ? t(AGENT_STATUS_TEXT[status]) + (chipChild ? " (" + chipChild + ")" : "")
          : status) : "";
      var dotCls = "st " + status;
      var ariaNow = id === effective ? "true" : "false";
      var dotNode = el.querySelector(".st");
      var mainNode = el.querySelector(".cr-main");
      var nameNode = mainNode.querySelector(".cr-name");
      var subNode = mainNode.querySelector(".cr-sub");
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
      var statusNode = el.querySelector(".cr-status");
      var actionsBtnNode = el.querySelector(".cr-actions-btn");
      if (actionsBtnNode) {
        var actionsAria = t("paneActions.open_pane", { name: name });
        if (actionsBtnNode.getAttribute("aria-label") !== actionsAria) {
          actionsBtnNode.setAttribute("aria-label", actionsAria);
        }
      }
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
    /* PN-09 S2: a dead mux child is named the same way an unreachable
     * crew peer is — one informational row with a plain explanation,
     * never a silent absence. The evidence rides the sheet-open /state
     * snapshot; with no snapshot yet (or an older server) nothing is
     * claimed and no row renders. */
    if (lastMuxState && Array.isArray(lastMuxState.children)) {
      for (i = 0; i < lastMuxState.children.length; i++) {
        var muxChild = lastMuxState.children[i];
        if (muxChild && muxChild.name && muxChild.reachable === false) {
          ordered.push(headNode(
            "mux-child:" + muxChild.name, "conv-peer",
            muxChild.name + " \u00b7 " + t("herd.mux_child_unreachable")
          ));
        }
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
    renderPending(deps.lastView());   // blocked-agent counts may have changed
    refreshModelSwitchOffer(); // the sheet's model action tracks the pane
  }

  function selectAgent(paneId) {
    if (deps.selectedPane() === paneId) return;
    deps.selectedPaneSet(paneId);
    localStorage.setItem(PANE_KEY, paneId);
    publishPaneSelection(paneId);
    /* Restyle chips NOW (no fetch): selection feedback must not wait for
     * the next 5s /herd poll. */
    safeRender("herd-restyle", renderHerd, lastHerd, lastPeers);
    glanceNeedsWipeSet(true);  // another agent's turns: full keyed-cache reset
    readerSync(paneId, null);  // reader snapshot from the old pane is stale
    lastScreenTextSet(null);
    /* Reading views (doc 05) follow the new pane: the history model
     * resets and the mirror re-reads if its tab is being shown. */
    historyPaneChanged();
    refreshMirror();
    refreshView();
    refreshConversation();
    if (currentAgentTabIdGet() === "files") refreshWorkspaceFiles();
  }

  /* Voice session switching (S5/S7): a switch_session turn (or an
   * approved create) lands here through the /ask-shaped response. The
   * selection applies through the SAME path a chip tap takes — persist,
   * publish, restyle, reset reading views — plus a spoken-adjacent
   * toast naming the new target. */
  function applyVoiceSwitch(switchPane) {
    if (!switchPane || !switchPane.pane_id) return;
    var label = switchPane.title || switchPane.agent || switchPane.pane_id;
    if (switchPane.pane_id !== deps.selectedPane()) selectAgent(switchPane.pane_id);
    showToast(t("voice.call_switched", { name: label }), 4000);
  }
  function blockedAgents() {
    var out = [];
    for (var i = 0; i < lastHerd.length; i++) {
      if ((lastHerd[i].agent_status || "").toLowerCase() === "blocked") out.push(lastHerd[i]);
    }
    return out;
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

    return {
      renderHerd: renderHerd,
      selectAgent: selectAgent,
      applyVoiceSwitch: applyVoiceSwitch,
      refreshHerd: refreshHerd,
      refreshSpaces: refreshSpaces,
      refreshMux: refreshMux,
      herdKnownGet: herdKnownGet,
      hostState: hostState,
      blockedAgents: blockedAgents,
      herdEntry: herdEntry,
      herdRowMatches: herdRowMatches,
      agentDisplayName: agentDisplayName,
      formatContextWindow: formatContextWindow,
      effectiveSelected: effectiveSelected,
      displayStatus: displayStatus,
      setConvSheet: setConvSheet,
      openConvSheet: openConvSheet,
      closeConvSheet: closeConvSheet,
      lastHerdGet: lastHerdGet,
      lastPeersGet: lastPeersGet,
      lastMuxGet: function () { return lastMuxState; },
      lastSpacesGet: function () { return lastSpacesRows; },
      convSheetOpenGet: convSheetOpenGet,
      convSheetOpenSet: convSheetOpenSet,
      paneRowId: paneRowId,
      agentWorkspaceSub: agentWorkspaceSub,
      _deps: deps
    };
  }

  var api = { createHerdSheet: createHerdSheet };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.HerdSheet = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
