/* Cockpit view module (PN-22 phase 1) — the cockpit's own surfaces:
 * agent tabs (vista del agente / pantalla / archivos / historial), the
 * glance turn list, the terminal mirror + scrollback, the workspace
 * files explorer, the cockpit fullscreen mode and the glance reader
 * mount. Extracted VERBATIM from app.js (behaviour byte-identical);
 * every dependency is injected — this module never reaches into
 * app.js locals. Cross-module hooks (the call-engine replay glue,
 * the herd row helpers) arrive as function deps; shared mutable
 * focus state arrives as accessor functions. */



(function (global) {
  "use strict";

  function $ (id) { return document.getElementById(id); }

  /* ---------------- Terminal FindBar (P132-44) — pure planning -------
   * Case-insensitive, non-overlapping match ranges over ONE text node.
   * The painted mirror is a list of ANSI spans (plus "\n" separators), so
   * the DOM walk plans per node and never joins runs: a query is not
   * found across a colour boundary. Tested in tests/js/terminal-find.test.js. */

  function termFindRanges(text, query) {
    var ranges = [];
    if (!text || !query || !query.trim()) return ranges;
    var hay = text.toLowerCase();
    var needle = query.toLowerCase();
    var from = 0;
    while (from <= hay.length - needle.length) {
      var at = hay.indexOf(needle, from);
      if (at < 0) break;
      ranges.push([at, at + needle.length]);
      from = at + needle.length;
    }
    return ranges;
  }

  function termFindPlan(texts, query) {
    var perNode = [];
    var total = 0;
    for (var i = 0; i < texts.length; i++) {
      var ranges = termFindRanges(texts[i], query);
      perNode.push(ranges);
      total += ranges.length;
    }
    return { perNode: perNode, total: total };
  }

  /* ---------------- P132-24: structured diff render (pure plan) ------
   * DiffModel rows → paint descriptors with exact old/new line numbers,
   * sign cells and the gutter width in ch — exported as
   * Cockpit.DiffRender.plan for tests/js. The painter lives inside
   * createCockpit and renders ALL diff text through textContent —
   * untrusted diff text is never HTML. */

  function diffRenderPlan(parsed) {
    var rows = [];
    var maxLineNo = (parsed && parsed.maxLineNo) || 0;
    var gutterCh = maxLineNo > 99 ? String(maxLineNo).length : 2;
    var src = (parsed && parsed.rows) || [];
    for (var i = 0; i < src.length; i++) {
      var r = src[i];
      if (r.kind === "add") {
        rows.push({ kind: "add", old: null, new: r.newNo, sign: "+", text: r.text });
      } else if (r.kind === "del") {
        rows.push({ kind: "del", old: r.oldNo, new: null, sign: "-", text: r.text });
      } else if (r.kind === "ctx") {
        rows.push({ kind: "ctx", old: r.oldNo, new: r.newNo, sign: " ", text: r.text });
      } else if (r.kind === "hunk") {
        rows.push({ kind: "hunk", old: null, new: null, sign: "", text: r.text });
      } else {
        /* DiffModel "meta" rows paint with the existing header token. */
        rows.push({ kind: "header", old: null, new: null, sign: "", text: r.text });
      }
    }
    return { rows: rows, gutterCh: gutterCh };
  }

  /* The /workspace/changes query extras for one request under the active
   * diff scope (the commit ref and subrepo the aggregate was loaded
   * with). A per-file tap adds ?path=; the way back sends the scope
   * alone, so it returns to the SAME commit/repo aggregate rather than
   * silently dropping to the working tree. Empty values are omitted
   * (workspaceFilesQuery skips them too). */
  function diffScopeQuery(scope, path) {
    var extra = {};
    if (path) extra.path = path;
    if (scope && scope.ref) extra.ref = scope.ref;
    if (scope && scope.repo) extra.repo = scope.repo;
    return extra;
  }

  /* A readable server-side reason out of a failed /workspace/changes
   * answer: the ordinary payload's `error`, or FastAPI's string
   * `detail`. Anything else (null body, HTML from a proxy, a structured
   * detail) yields "" — never echoed raw. */
  function diffErrorDetail(body) {
    if (!body || typeof body !== "object") return "";
    if (typeof body.error === "string" && body.error) return body.error;
    if (typeof body.detail === "string" && body.detail) return body.detail;
    return "";
  }

  /* ---------------- P132-51: cockpit split (pure helpers) -------------
   * Wide-viewport (>= 1280px) internal split: #agent-panel stays on the
   * left and one secondary panel (#terminal-panel or #files-panel) on
   * the right. Tested in tests/js/cockpit-split.test.js. */

  var SPLIT_MIN_WIDTH = 1280;
  var SPLIT_STORAGE_KEY = "herdr_brain_cockpit_split";

  function isSplitViewport(width) {
    return typeof width === "number" && width >= SPLIT_MIN_WIDTH;
  }

  function isSecondaryTab(tabId) {
    return tabId === "terminal" || tabId === "files";
  }

  function readSplitPref(storage) {
    try {
      return !!(storage && storage.getItem(SPLIT_STORAGE_KEY) === "1");
    } catch (_) {
      return false;
    }
  }

  function writeSplitPref(storage, active) {
    try {
      if (storage) storage.setItem(SPLIT_STORAGE_KEY, active ? "1" : "0");
    } catch (_) {}
  }

  function resolveSplitPanels(currentTabId, lastSecondaryTabId, splitActive, viewportWidth) {
    var effectiveSplit = !!splitActive && isSplitViewport(viewportWidth);
    if (!effectiveSplit) {
      var activeTab = currentTabId || "agent";
      return {
        splitActive: false,
        secondaryTab: isSecondaryTab(lastSecondaryTabId) ? lastSecondaryTabId : "files",
        showAgent: activeTab === "agent",
        showTerminal: activeTab === "terminal",
        showFiles: activeTab === "files",
      };
    }
    var secondary = isSecondaryTab(currentTabId)
      ? currentTabId
      : (isSecondaryTab(lastSecondaryTabId) ? lastSecondaryTabId : "files");
    return {
      splitActive: true,
      secondaryTab: secondary,
      showAgent: true,
      showTerminal: secondary === "terminal",
      showFiles: secondary === "files",
    };
  }

  /* ---------------- P132-27: split diff layout (pure helpers) ---------
   * The «Cambios» diff renders side by side behind a per-device
   * preference: only at >= 1280px (the toggle is display:none below,
   * so a phone always gets one unified block) and only for a diff with
   * two sides — a new or deleted file has one. The preference lives in
   * localStorage behind try/catch and never leaves the device. Tested
   * in tests/js/diff-split-syntax.test.js. */

  var DIFF_SPLIT_STORAGE_KEY = "herdr_brain_diff_split";

  function readDiffSplitPref(storage) {
    try {
      return !!(storage && storage.getItem(DIFF_SPLIT_STORAGE_KEY) === "1");
    } catch (_) {
      return false;
    }
  }

  function writeDiffSplitPref(storage, active) {
    try {
      if (storage) storage.setItem(DIFF_SPLIT_STORAGE_KEY, active ? "1" : "0");
    } catch (_) {}
  }

  /* "split" only with the preference on, a >= 1280px viewport and a
   * two-sided diff (`hasTwoSides` is DiffModel.diffHasTwoSides(rows));
   * anything else is "unified" (collie diffHasTwoSides oracle). */
  function resolveDiffLayout(splitPref, viewportWidth, hasTwoSides) {
    return !!splitPref && isSplitViewport(viewportWidth) && !!hasTwoSides
      ? "split" : "unified";
  }

  /* ---------------- P132-25: diff comments (pure helpers) ---------------
   * The basket is DiffComments (diff-comments.js); these are the pieces
   * the painter needs to anchor it. Tested in tests/js/diff-comments.test.js
   * and exported as Cockpit.DiffComment. */

  var DIFF_NEW_PATH_RE = /^\+\+\+ b\/(.+)$/;
  var DIFF_OLD_PATH_RE = /^--- a\/(.+)$/;

  /* The file a diff header line announces, or "" when the line is not
   * one. `+++ b/<path>` names the new side; a deleted file only has
   * `--- a/<path>` before `+++ /dev/null`. */
  function diffPathOfHeader(text) {
    var line = String(text == null ? "" : text);
    var m = DIFF_NEW_PATH_RE.exec(line) || DIFF_OLD_PATH_RE.exec(line);
    return m ? m[1] : "";
  }

  /* The painter's plan row keyed exactly like a DiffModel row, so a
   * comment saved from the DOM anchors by DiffModel.diffRowKey. */
  function diffPlanRowKey(row, model) {
    var m = model || (typeof global !== "undefined" && global.DiffModel) || null;
    if (!m || typeof m.diffRowKey !== "function") return "";
    return m.diffRowKey({ kind: row.kind, oldNo: row.old, newNo: row.new, text: row.text });
  }

  /* Where the basket's chips go. `present` is the painted rows in DOM
   * order as {key, path}; a comment anchors under the FIRST painted row
   * matching its LAST selected row (key AND path — the same line text
   * can exist in two files of an aggregate diff, and a split context row
   * is painted on both sides). Everything else is unanchored: shown in
   * the top banner, never dropped (collie changes-view.tsx oracle). */
  function planCommentChips(comments, present) {
    var list = Array.isArray(comments) ? comments : [];
    var src = Array.isArray(present) ? present : [];
    var anchored = [];
    var unanchored = [];
    for (var i = 0; i < list.length; i += 1) {
      var comment = list[i];
      if (!comment || !Array.isArray(comment.rows) || comment.rows.length === 0) continue;
      var last = comment.rows[comment.rows.length - 1];
      var index = -1;
      for (var k = 0; k < src.length; k += 1) {
        if (src[k].key === last.key && (src[k].path || "") === (comment.path || "")) {
          index = k;
          break;
        }
      }
      if (index >= 0) anchored.push({ comment: comment, index: index });
      else unanchored.push(comment);
    }
    return { anchored: anchored, unanchored: unanchored };
  }

  function createCockpit(deps) {
    var t = deps.t;
    var readFetch = deps.readFetch;
    var maybeOfferPairing = deps.maybeOfferPairing;
    var attachReplay = deps.attachReplay;
    var paintRunsInto = deps.paintRunsInto;
    var safeRender = deps.safeRender;
    var mermaidViewer = deps.mermaidViewer;
    var reader = deps.reader;
    var chip = deps.chip;
    var replyKeys = deps.replyKeys;
    var TAB_KEY = deps.TAB_KEY;
    var syncGlanceReplay = deps.syncGlanceReplay;
    var prepareReaderControls = deps.prepareReaderControls;
    /* PN-22: cockpit-owned elements, resolved at creation. The lookup
   * mirror is the monolith's element block, byte for byte (including
   * the intentional aliases: the Historial tab rides #tab-agent /
   * #agent-panel). */
    var glanceTurns = $("glance-turns");
    var agentView = $("agent-view");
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
    var terminalZoomBtn = $("terminal-zoom-btn");
    var historyFindToggle = $("history-find-toggle");
    var historyFindClose = $("history-find-close");
    var historyFindBar = document.querySelector(".history-find-bar");
    var cockpitFsToggle = $("cockpit-fullscreen-toggle");
    var cockpitFsExit = $("cockpit-fullscreen-exit");
    var cockpitSplitToggle = $("cockpit-split-toggle");
    var mirrorScreen = $("mirror-screen");
    var viewScreen = mirrorScreen;

    var historyFindClose = $("history-find-close");
    var historyFindBar = $("undefined");
    var cockpitFsToggle = $("cockpit-fullscreen-toggle");
    var cockpitFsExit = $("cockpit-fullscreen-exit");
    var historyFindBar = document.querySelector(".history-find-bar");
    var viewScreen = mirrorScreen;

/* PN-22 seam accessors: the only cockpit state other modules write. */
    function glanceNeedsWipeSet(v) { glanceNeedsWipe = !!v; }
    function lastScreenTextSet(v) { lastScreenText = v || null; }
    function currentAgentTabIdGet() { return currentAgentTabId; }
    function cockpitFullscreenGet() { return cockpitFullscreen; }

  var viewScreen = mirrorScreen;
  var lastScreenText = null;
  var lastScreenSignature = null;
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
  var splitPref = readSplitPref(typeof localStorage !== "undefined" ? localStorage : null);
  var lastSecondaryTabId = "files";

  function splitViewportWidth() {
    return typeof window !== "undefined" && typeof window.innerWidth === "number"
      ? window.innerWidth
      : 0;
  }

  function syncSplitState() {
    var plan = resolveSplitPanels(
      currentAgentTabId,
      lastSecondaryTabId,
      splitPref,
      splitViewportWidth()
    );
    lastSecondaryTabId = plan.secondaryTab;
    if (document.body && document.body.classList) {
      document.body.classList.toggle("cockpit-split", plan.splitActive);
    }
    if (cockpitSplitToggle) {
      cockpitSplitToggle.classList.toggle("active", plan.splitActive);
      cockpitSplitToggle.setAttribute("aria-pressed", plan.splitActive ? "true" : "false");
    }
    if (agentPanel) agentPanel.classList.toggle("hidden", !plan.showAgent);
    if (terminalPanel) terminalPanel.classList.toggle("hidden", !plan.showTerminal);
    if (filesPanel) filesPanel.classList.toggle("hidden", !plan.showFiles);
    return plan;
  }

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
    if (isSecondaryTab(currentAgentTabId)) {
      lastSecondaryTabId = currentAgentTabId;
    }
    for (var i = 0; i < AGENT_TABS.length; i++) {
      var selected = AGENT_TABS[i] === entry;
      AGENT_TABS[i].tab.setAttribute("aria-selected", selected ? "true" : "false");
      AGENT_TABS[i].tab.tabIndex = selected ? 0 : -1;
    }
    syncSplitState();
  }

  function toggleCockpitSplit() {
    var wasSplit = document.body && document.body.classList
      ? document.body.classList.contains("cockpit-split")
      : false;
    splitPref = !splitPref;
    writeSplitPref(typeof localStorage !== "undefined" ? localStorage : null, splitPref);
    var plan = syncSplitState();
    if (plan.splitActive && !wasSplit) {
      if (plan.secondaryTab === "terminal") {
        firstMirrorPaint = true;
        refreshMirror();
      } else if (plan.secondaryTab === "files") {
        refreshWorkspaceFiles();
      }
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
  if (cockpitSplitToggle) {
    cockpitSplitToggle.addEventListener("click", toggleCockpitSplit);
  }
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("resize", syncSplitState);
  }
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
  var filesViewerImgToggle = $("files-viewer-img-toggle");
  var filesViewerClose = $("files-viewer-close");
  var filesViewerContent = $("files-viewer-content");
  var filesDiff = $("files-diff");
  var filesDiffTitle = $("files-diff-title");
  var filesDiffSummary = $("files-diff-summary");
  var filesDiffClose = $("files-diff-close");
  var filesCommitBar = $("files-commit-bar");
  var filesDiffFiles = $("files-diff-files");
  var filesDiffContent = $("files-diff-content");
  var filesDiffNotice = $("files-diff-notice");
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
  /* P132-24: the query context the aggregate diff was loaded with, so a
   * per-file tap («?path=») re-requests it under the same ref/repo. */
  var filesDiffScope = { ref: null, repo: null };
  /* P132-27: the split/unified preference (per device, never sent over
   * the network), the viewport class it applies in, and the diff that is
   * painted right now — a toggle or a resize crossing 1280px re-renders
   * it locally without touching the network. */
  var filesDiffSplitToggle = $("files-diff-split-toggle");
  var filesDiffSplitPref = readDiffSplitPref(typeof localStorage !== "undefined" ? localStorage : null);
  var filesDiffWide = isSplitViewport(splitViewportWidth());
  var filesDiffCurrent = null;

  function syncDiffSplitToggle() {
    if (!filesDiffSplitToggle) return;
    filesDiffSplitToggle.classList.toggle("active", filesDiffSplitPref);
    filesDiffSplitToggle.setAttribute("aria-pressed", filesDiffSplitPref ? "true" : "false");
  }

  function rerenderCurrentDiff() {
    if (!filesDiffCurrent) return;
    /* The same diff again (split toggle, resize): the selection stays. */
    renderColoredDiff(filesDiffCurrent.lines, filesDiffCurrent.raw, filesDiffCurrent.path, true);
  }

  function toggleDiffSplit() {
    filesDiffSplitPref = !filesDiffSplitPref;
    writeDiffSplitPref(typeof localStorage !== "undefined" ? localStorage : null, filesDiffSplitPref);
    syncDiffSplitToggle();
    rerenderCurrentDiff();
  }

  /* Only a resize that crosses 1280px changes the layout, and only the
   * split preference makes the viewport class matter. */
  function onDiffSplitResize() {
    var wide = isSplitViewport(splitViewportWidth());
    if (wide === filesDiffWide) return;
    filesDiffWide = wide;
    if (filesDiffSplitPref) rerenderCurrentDiff();
  }

  syncDiffSplitToggle();
  if (filesDiffSplitToggle) filesDiffSplitToggle.addEventListener("click", toggleDiffSplit);
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("resize", onDiffSplitResize);
  }

  /* P132-25: diff comments — the basket is DiffComments (per pane, in
   * sessionStorage). cockpit.js owns the DOM half: tappable rows, the
   * sticky action bar, the comment sheet and the chips. Every byte of
   * note or diff text is painted with textContent; nothing here reads an
   * HTML string. */
  var diffUnanchored = $("files-diff-unanchored");
  var diffCommentBar = $("files-diff-comment-bar");
  var diffCmtClear = $("diff-cmt-clear");
  var diffCmtAdd = $("diff-cmt-add");
  var diffCmtDeliver = $("diff-cmt-deliver");
  var diffCommentSheet = $("diff-comment-sheet");
  var diffCommentBackdrop = $("diff-comment-backdrop");
  var diffCmtTitle = $("diff-cmt-title");
  var diffCmtClose = $("diff-cmt-close");
  var diffCmtQuote = $("diff-comment-quote");
  var diffCmtNote = $("diff-cmt-note");
  var diffCmtSave = $("diff-cmt-save");
  var diffCmtCancel = $("diff-cmt-cancel");
  var diffCmtDelete = $("diff-cmt-delete");
  /* "path\nkey" → the painted row's DiffModel coordinates (one paint);
   * the selected ids (survive a re-paint of the same diff); the comment
   * being edited (null = new) and the rows a new one will quote. */
  var diffRowIndex = {};
  var diffSelected = {};
  var diffSheetEditing = null;
  var diffSheetPending = null;
  var diffSheetFocusReturn = null;

  function diffCommentsModule() {
    var dc = window.DiffComments;
    var dm = window.DiffModel;
    if (!dc || !dm) return null;
    if (typeof dc.add !== "function" || typeof dc.formatAll !== "function" ||
        typeof dc.load !== "function") return null;
    if (typeof dm.lineLabel !== "function" || typeof dm.captureDiffLines !== "function") return null;
    return dc;
  }

  function diffRowId(path, key) {
    return (path || "") + "\n" + key;
  }

  function diffRowIdOf(el) {
    return diffRowId(el.getAttribute("data-row-path"), el.getAttribute("data-row-key"));
  }

  /* The pane whose diff is on screen: the one it was painted for, so a
   * chip, an edit or a delivery always lands on the basket it came from
   * even after the cockpit moved to another pane. */
  function diffBasketPane() {
    if (filesDiffCurrent && filesDiffCurrent.pane != null) return filesDiffCurrent.pane;
    return effectivePaneForReads() || "";
  }

  function setDiffCmtButton(btn, key, n) {
    if (!btn) return;
    btn.textContent = t(key) + " (" + n + ")";
    btn.disabled = n === 0;
    btn.setAttribute("aria-disabled", n === 0 ? "true" : "false");
  }

  function selectedDiffRows() {
    var els = filesDiffContent.querySelectorAll('[data-row-key][aria-pressed="true"]');
    var seen = {};
    var rows = [];
    for (var i = 0; i < els.length; i += 1) {
      var id = diffRowIdOf(els[i]);
      var info = diffRowIndex[id];
      if (!info || seen[id]) continue;  // a split context row is painted twice
      seen[id] = 1;
      rows.push({
        key: els[i].getAttribute("data-row-key"), kind: info.kind,
        oldNo: info.old, newNo: info.new, text: info.text,
      });
    }
    return rows;
  }

  /* The bar rides the structured diff: «Limpiar (N)» and «Comentar (N)»
   * count the selection, «Entregar (M)» the pane's basket. */
  function syncCommentBar() {
    var shown = !!diffCommentsModule() && !!(filesDiffCurrent && filesDiffCurrent.structured);
    if (diffCommentBar) diffCommentBar.classList.toggle("hidden", !shown);
    if (!shown) return;
    var selected = selectedDiffRows().length;
    var basket = diffCommentsModule().count(diffBasketPane());
    setDiffCmtButton(diffCmtClear, "files.cmt_clear", selected);
    setDiffCmtButton(diffCmtAdd, "files.cmt_comment", selected);
    setDiffCmtButton(diffCmtDeliver, "files.cmt_deliver", basket);
  }

  function hideCommentChrome() {
    if (diffCommentBar) diffCommentBar.classList.add("hidden");
    if (!diffUnanchored) return;
    diffUnanchored.classList.add("hidden");
    var title = diffUnanchored.firstElementChild;
    while (title && title.nextElementSibling) diffUnanchored.removeChild(title.nextElementSibling);
  }

  /* Every painted chip goes before the basket paints again: an edit,
   * a delete or a delivery re-anchors the whole basket, and the chips
   * of the previous paint must not accumulate under the rows. */
  function removeCommentChips() {
    var chips = filesDiffContent.querySelectorAll(".diff-comment-chip");
    for (var i = 0; i < chips.length; i += 1) {
      if (chips[i].parentNode) chips[i].parentNode.removeChild(chips[i]);
    }
    hideCommentChrome();
  }

  function clearDiffSelection() {
    diffSelected = {};
    var els = filesDiffContent.querySelectorAll('[data-row-key][aria-pressed="true"]');
    for (var i = 0; i < els.length; i += 1) {
      els[i].setAttribute("aria-pressed", "false");
      els[i].classList.remove("diff-row-selected");
    }
    syncCommentBar();
  }

  /* One tap: toggle. The selection is per file — a row of another file
   * in the aggregate diff starts afresh (one quote header per comment). */
  function toggleDiffRow(el) {
    var pressed = el.getAttribute("aria-pressed") === "true";
    if (!pressed) {
      var path = el.getAttribute("data-row-path");
      var els = filesDiffContent.querySelectorAll('[data-row-key][aria-pressed="true"]');
      var mixed = false;
      for (var i = 0; i < els.length; i += 1) {
        if (els[i].getAttribute("data-row-path") !== path) mixed = true;
      }
      if (mixed) clearDiffSelection();
    }
    var id = diffRowIdOf(el);
    if (pressed) {
      el.setAttribute("aria-pressed", "false");
      el.classList.remove("diff-row-selected");
      delete diffSelected[id];
    } else {
      el.setAttribute("aria-pressed", "true");
      el.classList.add("diff-row-selected");
      diffSelected[id] = 1;
    }
    syncCommentBar();
  }

  function buildCommentChip(comment, unanchored) {
    var dm = window.DiffModel;
    var chip = document.createElement("div");
    chip.className = "diff-comment-chip" + (unanchored ? " diff-comment-unanchored" : "");
    chip.setAttribute("role", "button");
    chip.setAttribute("tabindex", "0");
    chip.setAttribute("data-comment-id", comment.id);
    var label = diffLineLabel(dm, comment.rows);
    var place = dm && typeof dm.displayPath === "function"
      ? dm.displayPath(comment.repo, comment.path) : (comment.path || "");
    chip.setAttribute("aria-label", t("files.cmt_edit_title") + ": " + comment.note);
    var labelEl = document.createElement("span");
    labelEl.className = "diff-comment-label";
    /* An unanchored chip names its file: it is not under the row. */
    labelEl.textContent = (unanchored && place ? place + " · " : "") + label;
    var noteEl = document.createElement("span");
    noteEl.className = "diff-comment-note";
    noteEl.textContent = comment.note;
    chip.appendChild(labelEl);
    chip.appendChild(noteEl);
    return chip;
  }

  function diffLineLabel(dm, rows) {
    return dm && typeof dm.lineLabel === "function" ? dm.lineLabel(rows || []) : "";
  }

  /* Chips after every paint of a structured diff, and after each change
   * to the basket: anchored under their row (under the whole pair in
   * the split view), the rest in the top banner. */
  function paintCommentChips() {
    removeCommentChips();
    var dc = diffCommentsModule();
    if (!dc) return;
    var basket = dc.load(diffBasketPane());
    if (!basket.length) return;
    var els = filesDiffContent.querySelectorAll("[data-row-key]");
    var present = [];
    for (var i = 0; i < els.length; i += 1) {
      present.push({ key: els[i].getAttribute("data-row-key"), path: els[i].getAttribute("data-row-path"), el: els[i] });
    }
    var plan = planCommentChips(basket, present);
    var byIndex = {};
    for (var a = 0; a < plan.anchored.length; a += 1) {
      var at = plan.anchored[a].index;
      (byIndex[at] = byIndex[at] || []).push(plan.anchored[a].comment);
    }
    for (var idx in byIndex) {
      var row = present[idx].el;
      var end = row.parentElement && row.parentElement.classList.contains("diff-pair")
        ? row.parentElement : row;
      var group = byIndex[idx];
      for (var g = 0; g < group.length; g += 1) {
        end.parentNode.insertBefore(buildCommentChip(group[g], false), end.nextSibling);
        end = end.nextSibling;
      }
    }
    if (plan.unanchored.length && diffUnanchored) {
      for (var u = 0; u < plan.unanchored.length; u += 1) {
        diffUnanchored.appendChild(buildCommentChip(plan.unanchored[u], true));
      }
      diffUnanchored.classList.remove("hidden");
    }
  }

  function openChipSheet(chip) {
    var dc = diffCommentsModule();
    if (!dc || !chip) return;
    var id = chip.getAttribute("data-comment-id");
    var basket = dc.load(diffBasketPane());
    for (var i = 0; i < basket.length; i += 1) {
      if (basket[i].id === id) { openCommentSheet(basket[i]); return; }
    }
  }

  /* The sheet: the quoted lines (textContent), the note, Guardar /
   * Cancelar / Eliminar — Eliminar only while editing. */
  function openCommentSheet(comment) {
    var dm = window.DiffModel;
    var editing = !!comment;
    var rows = editing ? comment.rows : selectedDiffRows();
    if (!rows.length) return;
    var repo = editing ? comment.repo : filesDiffScope.repo;
    var path = editing ? comment.path : null;
    if (!editing) {
      var first = filesDiffContent.querySelector('[data-row-key][aria-pressed="true"]');
      path = first ? (first.getAttribute("data-row-path") || "") : "";
    }
    diffSheetEditing = editing ? comment.id : null;
    diffSheetPending = { repo: repo || null, path: path || "", rows: rows };
    diffSheetFocusReturn = document.activeElement;
    if (diffCmtQuote) diffCmtQuote.textContent = dm.captureDiffLines(rows).join("\n");
    if (diffCmtTitle) {
      diffCmtTitle.textContent = (editing ? t("files.cmt_edit_title") : t("files.cmt_new_title")) +
        " · " + (dm.displayPath ? dm.displayPath(repo, path) : path) + " (" + diffLineLabel(dm, rows) + ")";
    }
    if (diffCmtNote) {
      diffCmtNote.value = editing ? comment.note : "";
      diffCmtNote.removeAttribute("aria-invalid");
    }
    if (diffCmtDelete) diffCmtDelete.classList.toggle("hidden", !editing);
    if (diffCommentSheet) {
      diffCommentSheet.classList.add("open");
      diffCommentSheet.removeAttribute("inert");
    }
    if (diffCommentBackdrop) diffCommentBackdrop.classList.add("open");
    try { diffCmtNote.focus(); } catch (err) { /* detached */ }
  }

  function closeCommentSheet() {
    diffSheetEditing = null;
    diffSheetPending = null;
    if (diffCommentSheet) {
      diffCommentSheet.classList.remove("open");
      diffCommentSheet.setAttribute("inert", "");
    }
    if (diffCommentBackdrop) diffCommentBackdrop.classList.remove("open");
    if (diffSheetFocusReturn && typeof diffSheetFocusReturn.focus === "function") {
      try { diffSheetFocusReturn.focus(); } catch (err) { /* detached */ }
    }
    diffSheetFocusReturn = null;
  }

  function saveCommentSheet() {
    var dc = diffCommentsModule();
    if (!dc || !diffSheetPending) return;
    var note = diffCmtNote ? diffCmtNote.value : "";
    if (!note.trim()) {
      /* S4: an empty or whitespace note never saves. */
      setFilesStatus(t("files.cmt_empty"));
      if (diffCmtNote) {
        diffCmtNote.setAttribute("aria-invalid", "true");
        try { diffCmtNote.focus(); } catch (err) { /* detached */ }
      }
      return;
    }
    var pane = diffBasketPane();
    var res = diffSheetEditing
      ? dc.update(pane, diffSheetEditing, { note: note })
      : dc.add(pane, { repo: diffSheetPending.repo, path: diffSheetPending.path, rows: diffSheetPending.rows, note: note });
    if (!res.ok) {
      /* S4: the 201st comment (or a refused storage) keeps the sheet open
       * and the note typed, and says why. */
      setFilesStatus(res.reason === "cap" ? t("files.cmt_cap") : t("files.cmt_save_fail"));
      try { diffCmtNote.focus(); } catch (err) { /* detached */ }
      return;
    }
    var wasEditing = !!diffSheetEditing;
    closeCommentSheet();
    if (!wasEditing) clearDiffSelection();
    paintCommentChips();
    syncCommentBar();
  }

  function deleteCommentSheet() {
    var dc = diffCommentsModule();
    if (!dc || !diffSheetEditing) return;
    dc.remove(diffBasketPane(), diffSheetEditing);
    closeCommentSheet();
    paintCommentChips();
    syncCommentBar();
  }

  /* S3: the whole basket to the composer through ComposerDraft.append —
   * never a send. The basket is cleared ONLY once the seam took the
   * text; a refusal (another pane's composer, no text) keeps it. */
  function deliverComments() {
    var dc = diffCommentsModule();
    if (!dc) return;
    var pane = diffBasketPane();
    var basket = dc.load(pane);
    if (!basket.length) return;
    var text = dc.formatAll(basket);
    var seam = window.ComposerDraft;
    if (!text || !seam || typeof seam.append !== "function" || seam.append(pane, text) !== true) {
      setFilesStatus(t("files.cmt_deliver_fail"));
      return;
    }
    dc.clear(pane);
    clearDiffSelection();
    paintCommentChips();
    syncCommentBar();
  }

  function closestWithin(target, selector, root) {
    var el = target;
    while (el && el !== root) {
      if (el.classList && el.classList.contains(selector)) return el;
      el = el.parentElement;
    }
    return null;
  }

  function onDiffContentActivate(target, root) {
    var chip = closestWithin(target, "diff-comment-chip", root);
    if (chip) { openChipSheet(chip); return true; }
    if (!diffCommentsModule()) return false;
    var row = closestWithin(target, "diff-row", root) || closestWithin(target, "diff-half", root);
    if (row && row.hasAttribute("data-row-key")) { toggleDiffRow(row); return true; }
    return false;
  }

  if (filesDiffContent) {
    filesDiffContent.addEventListener("click", function (event) {
      onDiffContentActivate(event.target, filesDiffContent);
    });
    filesDiffContent.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      if (onDiffContentActivate(event.target, filesDiffContent)) event.preventDefault();
    });
  }
  if (diffUnanchored) {
    diffUnanchored.addEventListener("click", function (event) {
      onDiffContentActivate(event.target, diffUnanchored);
    });
    diffUnanchored.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      if (onDiffContentActivate(event.target, diffUnanchored)) event.preventDefault();
    });
  }
  if (diffCmtClear) diffCmtClear.addEventListener("click", clearDiffSelection);
  if (diffCmtAdd) diffCmtAdd.addEventListener("click", function () { openCommentSheet(null); });
  if (diffCmtDeliver) diffCmtDeliver.addEventListener("click", deliverComments);
  if (diffCmtSave) diffCmtSave.addEventListener("click", saveCommentSheet);
  if (diffCmtCancel) diffCmtCancel.addEventListener("click", closeCommentSheet);
  if (diffCmtDelete) diffCmtDelete.addEventListener("click", deleteCommentSheet);
  if (diffCmtClose) diffCmtClose.addEventListener("click", closeCommentSheet);
  if (diffCommentBackdrop) diffCommentBackdrop.addEventListener("click", closeCommentSheet);
  if (diffCommentSheet) {
    diffCommentSheet.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeCommentSheet();
    });
  }

  var filesFetchSeq = 0;  // stale-response guard: only the newest load paints
  var activeImageUrl = null;
  var activeSvgPath = null;
  var activeSvgBody = null;
  var activeSvgMode = "preview"; // "preview" | "source"

  function revokeActiveImageUrl() {
    if (activeImageUrl) {
      if (typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        URL.revokeObjectURL(activeImageUrl);
      }
      activeImageUrl = null;
    }
  }

  function resetImageViewerState() {
    revokeActiveImageUrl();
    activeSvgPath = null;
    activeSvgBody = null;
    activeSvgMode = "preview";
    if (filesViewerImgToggle) {
      filesViewerImgToggle.classList.add("hidden");
      filesViewerImgToggle.classList.remove("active");
    }
  }

  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("pagehide", revokeActiveImageUrl);
    window.addEventListener("beforeunload", revokeActiveImageUrl);
  }

  function workspaceFilesQuery(extra) {
    var pairs = [];
    var paneId = (typeof effectivePaneForReads === "function" ? effectivePaneForReads() : (deps.selectedPane() || deps.lastEffectivePane())) || (replyKeys && replyKeys.getAttribute("data-pane")) || "";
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
    /* paint(body, ok): `ok` is the HTTP verdict. Painters that read it
     * (the diff views) refuse to paint a non-OK answer even when its body
     * parses as JSON; the others ignore the second argument. */
    readFetch(url).then(function (resp) {
      if (!resp.ok) maybeOfferPairing(resp);
      return resp.json().catch(function () { return null; }).then(function (body) {
        return { body: body, ok: !!resp.ok };
      });
    }).then(function (res) {
      if (seq !== filesFetchSeq) return;  // a newer load superseded this one
      paint(res.body, res.ok);
    }).catch(function () {
      if (seq === filesFetchSeq) paint(null, false);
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
    resetImageViewerState();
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
    resetImageViewerState();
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

  function showFilesViewerChrome() {
    if (filesSearchBox) filesSearchBox.classList.add("hidden");
    if (filesSearchResults) filesSearchResults.classList.add("hidden");
    filesTree.classList.add("hidden");
    filesDiff.classList.add("hidden");
    filesViewer.classList.remove("hidden");
  }

  function paintImageError(path, status) {
    resetImageViewerState();
    setFilesStatus("");
    filesViewerPath.textContent = path;
    filesViewerMeta.textContent = "";
    filesViewerContent.textContent = "";
    var errEl = document.createElement("div");
    errEl.className = "files-img-error";
    var errKey = (window.FilesExplorer && window.FilesExplorer.imageErrorKey)
      ? window.FilesExplorer.imageErrorKey(status)
      : "files.img_error";
    errEl.textContent = t(errKey);
    filesViewerContent.appendChild(errEl);
    showFilesViewerChrome();
  }

  function paintImageBlob(path, blob, metaBits) {
    revokeActiveImageUrl();
    if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
      paintImageError(path, 0);
      return;
    }
    var url = URL.createObjectURL(blob);
    activeImageUrl = url;
    setFilesStatus("");
    filesViewerPath.textContent = path;
    if (Array.isArray(metaBits)) {
      filesViewerMeta.textContent = metaBits.join(" · ");
    } else {
      filesViewerMeta.textContent = (blob && typeof blob.size === "number" && window.FilesExplorer)
        ? window.FilesExplorer.formatSize(blob.size)
        : "";
    }
    filesViewerContent.textContent = "";
    var wrap = document.createElement("div");
    wrap.className = "files-img-wrap";
    var img = document.createElement("img");
    img.className = "files-img-preview";
    img.alt = path;
    img.addEventListener("error", function () {
      if (activeImageUrl === url) paintImageError(path, 0);
    });
    img.src = url;
    wrap.appendChild(img);
    filesViewerContent.appendChild(wrap);
    showFilesViewerChrome();
  }

  function syncSvgToggleButton() {
    if (!filesViewerImgToggle) return;
    var showSource = activeSvgMode === "source";
    var labelKey = showSource ? "files.img_preview" : "files.img_source";
    filesViewerImgToggle.classList.remove("hidden");
    filesViewerImgToggle.classList.toggle("active", showSource);
    filesViewerImgToggle.title = t(labelKey);
    filesViewerImgToggle.setAttribute("aria-label", t(labelKey));
  }

  function paintSvgPreview(path, body) {
    var bits = [];
    if (body && body.truncated) bits.push(t("files.truncated"));
    if (body && typeof body.size === "number") bits.push(window.FilesExplorer.formatSize(body.size));
    var svgText = (body && body.content) || "";
    var blob = new Blob([svgText], { type: "image/svg+xml" });
    activeSvgPath = path;
    activeSvgBody = body;
    activeSvgMode = "preview";
    paintImageBlob(body.path || path, blob, bits);
    syncSvgToggleButton();
  }

  function paintCodeTable(path, content, targetLine) {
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

  function openWorkspaceImage(path) {
    resetImageViewerState();
    setFilesStatus(t("files.loading"));
    var seq = ++filesFetchSeq;
    readFetch("/workspace/image" + workspaceFilesQuery({ path: path }))
      .then(function (resp) {
        if (seq !== filesFetchSeq) return;
        if (!resp.ok) {
          maybeOfferPairing(resp);
          paintImageError(path, resp.status);
          return;
        }
        return resp.blob().then(function (blob) {
          if (seq !== filesFetchSeq) return;
          paintImageBlob(path, blob);
        });
      })
      .catch(function () {
        if (seq === filesFetchSeq) paintImageError(path, 0);
      });
  }

  function openWorkspaceFile(path, targetLine) {
    resetImageViewerState();
    var imgKind = (window.FilesExplorer && window.FilesExplorer.imageKindOf)
      ? window.FilesExplorer.imageKindOf(path)
      : null;
    var hasTargetLine = !!(typeof targetLine === "number"
      ? targetLine > 0
      : (targetLine && parseInt(targetLine, 10) > 0));
    if (imgKind === "raster" && !hasTargetLine) {
      openWorkspaceImage(path);
      return;
    }
    setFilesStatus(t("files.loading"));
    fetchWorkspaceJson(
      "/workspace/file" + workspaceFilesQuery({ path: path }),
      function (body) { paintFileViewer(path, body, targetLine); }
    );
  }

  function paintFileViewer(path, body, targetLine) {
    resetImageViewerState();
    if (!body || !body.available) {
      setFilesStatus((body && body.error) || t("files.error"));
      return;
    }
    var imgKind = (window.FilesExplorer && window.FilesExplorer.imageKindOf)
      ? window.FilesExplorer.imageKindOf(path)
      : null;
    var hasTargetLine = !!(typeof targetLine === "number"
      ? targetLine > 0
      : (targetLine && parseInt(targetLine, 10) > 0));
    if (imgKind === "svg" && !body.binary && !hasTargetLine) {
      paintSvgPreview(path, body);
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
      paintCodeTable(path, body.content || "", targetLine);
    }

    showFilesViewerChrome();
  }

  /* The aggregate «Cambios» view under `scope` ({ref, repo}); no scope is
   * the working tree. The «Todos los ficheros» way back passes the scope
   * the per-file tap ran under so it returns to the same aggregate. */
  function loadWorkspaceChanges(scope) {
    resetImageViewerState();
    setFilesStatus(t("files.loading"));
    if (filesSearchBox) filesSearchBox.classList.add("hidden");
    if (filesSearchResults) filesSearchResults.classList.add("hidden");
    filesViewer.classList.add("hidden");
    fetchWorkspaceJson(
      "/workspace/changes" + workspaceFilesQuery(diffScopeQuery(scope)),
      paintWorkspaceDiff
    );
  }

  /* The toolbar «⎇ Cambios» button and the working-tree chip: the event
   * argument of a click handler is never a scope. */
  function openWorkspaceChanges() {
    loadWorkspaceChanges(null);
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

  /* ---------------- P132-24/27/28: structured diff painter ------------
   * The pure plan lives at module scope (Cockpit.DiffRender.plan); this
   * half builds the real row elements inside #files-diff-content —
   * unified rows, or at >= 1280px with the split preference on, the
   * side-by-side pairs of P132-27. Code cells carry the vanilla syntax
   * tokens of P132-28, painted with createElement + textContent ONLY:
   * untrusted diff text is never HTML, in either layout. */

  /* The diff painter's only text sink. P132-25: it also drops the
   * comment chrome of the previous diff — the row index, the bar, the
   * unanchored banner and (unless the SAME diff is re-rendered) the
   * selection. */
  function resetDiffContent(keepSelection) {
    filesDiffContent.textContent = "";
    filesDiffContent.classList.remove("diff-split");
    filesDiffContent.style.removeProperty("--diff-gutter-ch");
    filesDiffCurrent = null;
    diffRowIndex = {};
    if (!keepSelection) diffSelected = {};
    hideCommentChrome();
  }

  /* P132-25: a code row becomes a toggle button carrying its stable
   * DiffModel key and its file — the anchor a chip later finds again.
   * `ctx` walks the paint: the file the last header announced, the
   * requested path as the fallback, and the index of every painted row. */
  var DIFF_GIT_HEADER_RE = /^diff --git /;

  function trackDiffHeader(ctx, row) {
    if (!ctx) return;
    if (DIFF_GIT_HEADER_RE.test(row.text)) ctx.path = null;  // a new file section
    var announced = diffPathOfHeader(row.text);
    if (announced) ctx.path = announced;
  }

  function markDiffRow(el, row, ctx) {
    if (!ctx) return;
    var key = diffPlanRowKey(row, window.DiffModel);
    var path = ctx.path || ctx.fallback || "";
    var id = diffRowId(path, key);
    el.setAttribute("data-row-key", key);
    el.setAttribute("data-row-path", path);
    ctx.index[id] = { kind: row.kind, old: row.old, new: row.new, text: row.text };
    if (ctx.interactive) {
      el.setAttribute("role", "button");
      el.setAttribute("tabindex", "0");
      el.setAttribute("aria-pressed", diffSelected[id] ? "true" : "false");
      if (diffSelected[id]) el.classList.add("diff-row-selected");
    }
  }

  /* P132-28: the tokeniser for one diff, or null when its code paints
   * plain: an unknown language, a diff over the 2000-row cap, or the
   * vanilla highlighter being absent. */
  function diffHighlighterFor(path, rowCount) {
    var files = window.FilesExplorer;
    var model = window.DiffModel;
    if (!files || typeof files.highlightLine !== "function") return null;
    if (!model || typeof model.highlightTokens !== "function" || typeof model.diffSyntaxLang !== "function") return null;
    if (typeof model.overSyntaxCap === "function" && model.overSyntaxCap(rowCount)) return null;
    var lang = model.diffSyntaxLang(path, files.detectLanguage);
    if (!lang) return null;
    return function (text) { return model.highlightTokens(text, lang, files.highlightLine); };
  }

  /* One code cell: token spans (whitelisted tok-* classes) over text
   * nodes, or the plain line. Nothing here reads an HTML string. */
  function paintDiffCode(code, text, highlight) {
    if (!highlight) {
      code.textContent = text;
      return;
    }
    var tokens = highlight(text);
    for (var i = 0; i < tokens.length; i += 1) {
      var token = tokens[i];
      if (!token.cls) {
        code.appendChild(document.createTextNode(token.text));
        continue;
      }
      var span = document.createElement("span");
      span.className = token.cls;
      span.textContent = token.text;
      code.appendChild(span);
    }
  }

  function makeDiffCell(className) {
    var cell = document.createElement("span");
    cell.className = className;
    return cell;
  }

  /* A unified row, or a hunk/header line across the full width (the
   * split view uses the same full-width lines between its pairs). */
  function appendDiffLine(frag, row, highlight, ctx) {
    if (row.kind === "hunk" || row.kind === "header") {
      trackDiffHeader(ctx, row);
      var line = document.createElement("span");
      line.className = "diff-line diff-line-" + row.kind;
      line.textContent = row.text;
      frag.appendChild(line);
      return;
    }
    var div = document.createElement("div");
    div.className = "diff-row diff-line-" + row.kind;
    if (row.old !== null && row.old !== undefined) {
      div.setAttribute("data-old", String(row.old));
    }
    if (row.new !== null && row.new !== undefined) {
      div.setAttribute("data-new", String(row.new));
    }
    var gOld = makeDiffCell("diff-gutter diff-gutter-old");
    if (row.old !== null && row.old !== undefined) gOld.textContent = String(row.old);
    var gNew = makeDiffCell("diff-gutter diff-gutter-new");
    if (row.new !== null && row.new !== undefined) gNew.textContent = String(row.new);
    var signCell = makeDiffCell("diff-sign");
    if (row.sign) signCell.textContent = row.sign;
    var code = makeDiffCell("diff-code");
    paintDiffCode(code, row.text, highlight);
    div.appendChild(gOld);
    div.appendChild(gNew);
    div.appendChild(signCell);
    div.appendChild(code);
    markDiffRow(div, row, ctx);
    frag.appendChild(div);
  }

  /* P132-27: one half of a side-by-side pair — the row's own gutter
   * number, its sign and its code. A null row is the empty padding cell
   * that keeps the shorter side of a del/add run aligned. */
  function buildDiffHalf(side, row, highlight, ctx) {
    var half = document.createElement("div");
    half.className = "diff-half diff-half-" + side;
    if (!row) half.classList.add("diff-half-empty");
    else half.classList.add("diff-line-" + row.kind);
    var num = row ? (side === "old" ? row.old : row.new) : null;
    var hasNum = num !== null && num !== undefined;
    if (hasNum) half.setAttribute("data-" + side, String(num));
    var gutter = makeDiffCell("diff-gutter diff-gutter-" + side);
    if (hasNum) gutter.textContent = String(num);
    var signCell = makeDiffCell("diff-sign");
    if (row && row.sign) signCell.textContent = row.sign;
    var code = makeDiffCell("diff-code");
    if (row) paintDiffCode(code, row.text, highlight);
    half.appendChild(gutter);
    half.appendChild(signCell);
    half.appendChild(code);
    if (row) markDiffRow(half, row, ctx);
    return half;
  }

  /* P132-27: side-by-side rows. DiffModel.splitLines pairs a removed
   * run with the added run that follows it row by row (a context row on
   * both sides, null padding on the shorter side); hunk and header rows
   * span the full width like in the unified view. Each pair is one
   * two-track grid row, so its halves share top and height. */
  function paintSplitRows(frag, plan, rows, highlight, ctx) {
    var pairs = window.DiffModel.splitLines(rows);
    for (var i = 0; i < pairs.length; i += 1) {
      var pair = pairs[i];
      if (pair.kind === "full") {
        appendDiffLine(frag, plan.rows[pair.i], highlight, ctx);
        continue;
      }
      var div = document.createElement("div");
      div.className = "diff-pair";
      div.appendChild(buildDiffHalf("old", pair.left === null ? null : plan.rows[pair.left], highlight, ctx));
      div.appendChild(buildDiffHalf("new", pair.right === null ? null : plan.rows[pair.right], highlight, ctx));
      frag.appendChild(div);
    }
  }

  function renderStructuredDiff(rawText, path) {
    var parsed = window.DiffModel.parseUnifiedDiff(rawText);
    var plan = diffRenderPlan(parsed);
    filesDiffContent.style.setProperty("--diff-gutter-ch", plan.gutterCh + "ch");
    var highlight = diffHighlighterFor(path, plan.rows.length);
    var model = window.DiffModel;
    var splittable = typeof model.diffHasTwoSides === "function" && typeof model.splitLines === "function";
    var layout = resolveDiffLayout(
      filesDiffSplitPref,
      splitViewportWidth(),
      splittable && model.diffHasTwoSides(parsed.rows)
    );
    var split = splittable && layout === "split";
    filesDiffContent.classList.toggle("diff-split", split);
    /* P132-25: rows are tappable only with the comment basket on the page. */
    var ctx = {
      path: null, fallback: path || "", index: diffRowIndex,
      interactive: !!diffCommentsModule(),
    };
    var frag = document.createDocumentFragment();
    if (split) {
      paintSplitRows(frag, plan, parsed.rows, highlight, ctx);
    } else {
      for (var i = 0; i < plan.rows.length; i += 1) {
        appendDiffLine(frag, plan.rows[i], highlight, ctx);
      }
    }
    filesDiffContent.appendChild(frag);
    filesDiffCurrent.structured = true;
    paintCommentChips();
    syncCommentBar();
  }

  function renderColoredDiff(lines, rawBody, path, keepSelection) {
    resetDiffContent(keepSelection);
    filesDiffCurrent = {
      lines: lines || null, raw: rawBody || null, path: path || null,
      pane: effectivePaneForReads() || "",
    };
    if (window.DiffModel && typeof window.DiffModel.parseUnifiedDiff === "function") {
      var raw = (rawBody !== null && rawBody !== undefined) ? rawBody
        : (lines && lines.length ? lines.map(function (l) { return l.text; }).join("\n") : "");
      if (raw && raw.trim()) {
        renderStructuredDiff(raw, path);
      }
      return;  // an empty diff paints nothing here; the caller owns the message
    }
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

  function setDiffNotice(message) {
    if (!filesDiffNotice) return;
    if (message) {
      filesDiffNotice.textContent = message;
      filesDiffNotice.classList.remove("hidden");
    } else {
      filesDiffNotice.textContent = "";
      filesDiffNotice.classList.add("hidden");
    }
  }

  /* The «Todos los ficheros» chip sits first in #files-diff-files while a
   * per-file diff is showing; tapping it re-fetches the aggregate view. */
  function ensureDiffBackChip() {
    var back = filesDiffFiles.querySelector(".files-diff-back");
    if (!back) {
      back = document.createElement("button");
      back.type = "button";
      back.className = "files-diff-chip files-diff-back";
      back.setAttribute("role", "option");
      back.textContent = t("files.all_files");
      back.addEventListener("click", function () {
        loadWorkspaceChanges(filesDiffScope);
      });
      filesDiffFiles.insertBefore(back, filesDiffFiles.firstChild);
    }
    return back;
  }

  function openWorkspaceFileDiff(path) {
    setFilesStatus(t("files.loading"));
    fetchWorkspaceJson(
      "/workspace/changes" + workspaceFilesQuery(diffScopeQuery(filesDiffScope, path)),
      function (body, ok) { paintFileDiff(path, body, ok); }
    );
  }

  /* Per-file paints never rebuild #files-diff-files: the chips stay, so a
   * refused, missing, failed or empty ?path= leaves the operator able to
   * tap another file immediately (S5). A non-OK HTTP answer is an error
   * even when its body parses as a JSON payload. */
  function paintFileDiff(path, body, ok) {
    var requested = (body && body.path) || path;
    if (ok === false || !body || !body.available) {
      var detail = diffErrorDetail(body);
      paintDiffError(requested,
        detail ? t("files.diff_error") + ": " + detail : t("files.diff_error"));
      return;
    }
    if (!body.is_git_repo) {
      paintDiffError(requested, t("files.not_git"));
      return;
    }
    setFilesStatus("");
    filesTree.classList.add("hidden");
    filesViewer.classList.add("hidden");
    filesDiff.classList.remove("hidden");
    if (filesDiffTitle) filesDiffTitle.textContent = requested;
    if (filesDiffSummary) {
      var parsed = (window.DiffModel && body.diff)
        ? window.DiffModel.parseUnifiedDiff(body.diff) : null;
      filesDiffSummary.textContent = parsed
        ? "+" + parsed.added + " −" + parsed.removed : "";
    }
    setDiffNotice(body.truncated ? t("files.diff_truncated") : "");
    ensureDiffBackChip();
    if (!body.diff || !body.diff.trim()) {
      resetDiffContent();
      filesDiffContent.textContent = t("files.no_diff_path");
      return;
    }
    renderColoredDiff(null, body.diff, requested);
  }

  function paintDiffError(path, message) {
    setFilesStatus("");
    filesTree.classList.add("hidden");
    filesViewer.classList.add("hidden");
    filesDiff.classList.remove("hidden");
    if (filesDiffTitle) filesDiffTitle.textContent = path;
    setDiffNotice("");
    resetDiffContent();
    filesDiffContent.textContent = message;
    ensureDiffBackChip();
  }

  function paintWorkspaceDiff(body, ok) {
    filesDiffFiles.textContent = "";
    resetDiffContent();
    setDiffNotice("");
    filesDiffScope = { ref: (body && body.ref) || null, repo: null };
    if (filesCommitBar) {
      filesCommitBar.textContent = "";
      filesCommitBar.classList.add("hidden");
    }
    if (ok === false || !body || !body.available) {
      setFilesStatus(diffErrorDetail(body) || t("files.error"));
      return;
    }
    if (!body.is_git_repo) {
      setFilesStatus(t("files.not_git"));
      return;
    }
    /* The diff cap is not the 64 KB file-read cap, so the generic
     * files.truncated status no longer speaks for it: the notice next to
     * the diff does. */
    setFilesStatus("");
    setDiffNotice(body.truncated ? t("files.diff_truncated") : "");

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
        resetDiffContent();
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
      openWorkspaceFileDiff(chunk.file);
    });
    filesDiffFiles.appendChild(chip);
    if (selected) renderColoredDiff(chunk.parsedLines, chunk.body, chunk.file);
  }

  filesRefreshBtn.addEventListener("click", refreshWorkspaceFiles);
  filesChangesBtn.addEventListener("click", openWorkspaceChanges);
  if (filesToolbarFs) filesToolbarFs.addEventListener("click", toggleCockpitFullscreen);
  if (filesViewerFs) filesViewerFs.addEventListener("click", toggleCockpitFullscreen);
  if (filesDiffFs) filesDiffFs.addEventListener("click", toggleCockpitFullscreen);

  if (filesViewerImgToggle) {
    filesViewerImgToggle.addEventListener("click", function () {
      if (!activeSvgBody || !activeSvgPath) return;
      if (activeSvgMode === "preview") {
        revokeActiveImageUrl();
        activeSvgMode = "source";
        filesViewerContent.textContent = "";
        paintCodeTable(activeSvgPath, activeSvgBody.content || "", null);
        syncSvgToggleButton();
      } else {
        paintSvgPreview(activeSvgPath, activeSvgBody);
      }
    });
  }
  filesViewerClose.addEventListener("click", function () {
    resetImageViewerState();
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
    return deps.selectedPane() || deps.lastEffectivePane();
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
    filesFetchSeq++;
    resetImageViewerState();
    /* P132-25: an open comment sheet belongs to the pane it was opened
     * on — it closes before the old pane's state is dropped. */
    closeCommentSheet();
    /* P132-49: the SubagentSheet belongs to the pane it was opened on — it
     * closes (and stops its poll) before anything of the old pane is reset. */
    if (subagentSheet) subagentSheet.paneChanged();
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
    if (pathVerifier) pathVerifier.reset();
    if (pinsUI) pinsUI.paneChanged();
  }

  /* ---------------- Verified file-path autolinks (P132-41) -----------
   * Scans rendered plain-text surfaces (.ht-text, .gt-text,
   * #screen-backlog-text, #mirror-screen) with PathLinks.findPaths.
   * ZERO network requests when no candidates exist (keeps boot and
   * legacy suites clean). Builds all DOM with createElement /
   * createTextNode / textContent ONLY — never innerHTML. Never mutates
   * .reader-content so karaoke/reader.readableReplay stay byte-identical. */

  function openPathLink(path, line) {
    if (!path) return;
    applyAgentTab("files");
    localStorage.setItem(TAB_KEY, currentAgentTabId);
    openWorkspaceFile(path, line);
  }

  function makePathLinkButton(seg) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "path-link";
    btn.setAttribute("data-path", seg.path);
    if (typeof seg.line === "number") btn.setAttribute("data-line", String(seg.line));
    var label = t("pathlinks.open", { target: seg.text });
    btn.title = label;
    btn.setAttribute("aria-label", label);
    btn.textContent = seg.text;
    btn.addEventListener("click", function (event) {
      event.stopPropagation();
      openPathLink(seg.path, seg.line);
    });
    return btn;
  }

  function fetchWorkspaceExist(paneId, paths) {
    var qs = paneId ? "?pane_id=" + encodeURIComponent(paneId) : "";
    return readFetch("/workspace/exist" + qs, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths: paths })
    }).then(function (resp) {
      if (!resp.ok) return [];
      return resp.json().then(function (body) {
        return (body && Array.isArray(body.exists)) ? body.exists : [];
      });
    });
  }

  var pathVerifier = (global.PathLinks && typeof global.PathLinks.createVerifier === "function")
    ? global.PathLinks.createVerifier({
        fetchExist: fetchWorkspaceExist,
        maxBatch: 64,
        debounceMs: 20,
        onUpdate: function () { repaintAllPathLinks(); }
      })
    : null;

  function paintPathLinksInTextEl(el, text) {
    if (!el || !global.PathLinks || !pathVerifier || typeof text !== "string" || !text) return;
    var matches = global.PathLinks.findPaths(text);
    if (!matches.length) return;
    var paneId = effectivePaneForReads();
    if (!paneId) return;
    var candidates = [];
    for (var i = 0; i < matches.length; i++) candidates.push(matches[i].path);
    pathVerifier.ensure(paneId, candidates);
    var verified = pathVerifier.verifiedSet(paneId);
    if (!verified.size) return;
    var segments = global.PathLinks.buildSegments(text, verified);
    var hasLink = false;
    for (var j = 0; j < segments.length; j++) {
      if (segments[j].type === "link") { hasLink = true; break; }
    }
    if (!hasLink) return;
    var frag = document.createDocumentFragment();
    for (var k = 0; k < segments.length; k++) {
      var seg = segments[k];
      if (seg.type === "link") frag.appendChild(makePathLinkButton(seg));
      else frag.appendChild(document.createTextNode(seg.text));
    }
    el.textContent = "";
    el.appendChild(frag);
  }

  function paintPathLinksInMirror(root) {
    if (!root || !global.PathLinks || !pathVerifier) return;
    var paneId = effectivePaneForReads();
    if (!paneId) return;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var nodes = [];
    while (walker.nextNode()) {
      var node = walker.currentNode;
      var parent = node.parentNode;
      if (parent && parent.closest && (parent.closest("button.path-link") || parent.closest("mark.term-match"))) {
        continue;
      }
      if (node.nodeValue && node.nodeValue.indexOf("/") !== -1) nodes.push(node);
    }
    if (!nodes.length) return;
    var candidates = [];
    for (var i = 0; i < nodes.length; i++) {
      var ms = global.PathLinks.findPaths(nodes[i].nodeValue);
      for (var m = 0; m < ms.length; m++) candidates.push(ms[m].path);
    }
    if (!candidates.length) return;
    pathVerifier.ensure(paneId, candidates);
    var verified = pathVerifier.verifiedSet(paneId);
    if (!verified.size) return;
    for (var n = 0; n < nodes.length; n++) {
      var cur = nodes[n];
      var text = cur.nodeValue;
      var segments = global.PathLinks.buildSegments(text, verified);
      var hasLink = false;
      for (var s = 0; s < segments.length; s++) {
        if (segments[s].type === "link") { hasLink = true; break; }
      }
      if (!hasLink || !cur.parentNode) continue;
      var frag = document.createDocumentFragment();
      for (var k = 0; k < segments.length; k++) {
        var seg = segments[k];
        if (seg.type === "link") frag.appendChild(makePathLinkButton(seg));
        else frag.appendChild(document.createTextNode(seg.text));
      }
      cur.parentNode.replaceChild(frag, cur);
    }
  }

  function repaintAllPathLinks() {
    if (!pathVerifier) return;
    if (historyTurns && historyModel) {
      var hasFindQuery = !!(historyFind && historyFind.value.trim());
      for (var row = 0; row < historyTurns.children.length; row++) {
        var el = historyTurns.children[row];
        var body = el.querySelector(".ht-text");
        if (!body || (hasFindQuery && body.querySelector("mark"))) continue;
        var turn = historyModel.turnAt(historyRenderStart + row);
        if (turn && turn.text) paintPathLinksInTextEl(body, turn.text);
      }
    }
    if (glanceTurns) {
      for (var g = 0; g < glanceTurns.children.length; g++) {
        var gnode = glanceTurns.children[g];
        if (!gnode.classList.contains("gturn") || gnode.classList.contains("has-rendered")) continue;
        var gt = gnode.querySelector(".gt-text");
        if (gt) paintPathLinksInTextEl(gt, gt.textContent || "");
      }
    }
    if (screenBacklog && !screenBacklog.classList.contains("hidden") &&
        screenBacklogState && !screenBacklogState.failed && screenBacklogState.text) {
      paintPathLinksInTextEl(screenBacklogText, screenBacklogState.text);
    }
    if (mirrorScreen && mirrorWrap && !mirrorWrap.classList.contains("hidden")) {
      paintPathLinksInMirror(mirrorScreen);
    }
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
    var rawText = turn.text || "";
    textEl.textContent = rawText;
    paintPathLinksInTextEl(textEl, rawText);
    el.appendChild(roleEl);
    el.appendChild(textEl);
    /* P132-43: the turn's structured parts (P132-42) mount as sibling
     * cards — a direct child of .hturn, OUTSIDE the formatted reader card,
     * so the raw .ht-text stays the only search surface and a replay never
     * visits a card. A turn without renderable parts adds NO node (its
     * row stays byte-identical); a missing module degrades to raw text. */
    var cards = window.ToolCards ? ToolCards.renderCards(turn.parts, { t: t }) : null;
    if (cards) el.appendChild(cards);
    /* P132-49: every task card gains the button that opens its SubagentSheet
     * (a sibling of the card's own toggle — never a change to the card). */
    if (cards && global.SubagentSheet) global.SubagentSheet.decorate(cards, { t: t });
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
    paintPinMarks();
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
      if (!matched && !carded) paintPathLinksInTextEl(body, text);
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

  /* The page request in flight (first or older), so a caller that needs the
   * pages (P132-47: jump to a pinned turn) can wait for it instead of
   * guessing. Never gates anything else. */
  var historyInflight = null;

  function trackHistoryRequest(chain) {
    var tracked = chain.then(function () {
      if (historyInflight === tracked) historyInflight = null;
    });
    historyInflight = tracked;
    return tracked;
  }

  function loadHistoryFirstPage() {
    if (!historyModel) return Promise.resolve();
    var paneId = effectivePaneForReads();
    var req = historyModel.firstPage(paneId);
    if (!req) return historyInflight || Promise.resolve();
    var seq = ++historySeq;
    setHistoryBusy(true);
    return trackHistoryRequest(readFetch(req.url)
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
      }));
  }

  function loadHistoryOlderPage() {
    if (!historyModel) return Promise.resolve();
    var req = historyModel.olderPage();
    if (!req) return historyInflight || Promise.resolve();
    var seq = ++historySeq;
    setHistoryBusy(true);
    return trackHistoryRequest(readFetch(req.url)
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
      }));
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

  /* ---------------- PinsSheet (P132-47) ------------------------------
   * pins.js owns the hold/right-click menu, the 🔖 marks and the sheet; this
   * wiring only tells it WHICH turn a row is (the glance rows carry their
   * role+text in data-key, the history rows resolve through the cursor
   * model) and how to bring a pinned turn back on screen. Pins ride
   * readFetch for every verb: it IS fetch + the device bearer + the pairing
   * recovery, which is all a write needs (POST/DELETE already pass the
   * server's Origin check, same-origin). Nothing is requested here at boot —
   * the first request is a HOLD / right-click on a turn row (a tap or a
   * scroll asks nothing: the read-only card invariant), or the sheet
   * opening — so the harness' blocked_requests stays clean. */

  var PIN_REVEAL_MAX_PAGES = 12;
  var pinsUI = null;

  function paintPinMarks() {
    if (pinsUI) pinsUI.paintMarks();
  }

  function historyTurnOfRow(row, index) {
    if (!historyModel || !historyTurns) return null;
    var at = typeof index === "number" ? index : Array.prototype.indexOf.call(historyTurns.children, row);
    var turn = at >= 0 ? historyModel.turnAt(historyRenderStart + at) : null;
    if (!turn) return null;
    return { role: turn.role, text: turn.text || "", ts: turn.created_at || undefined };
  }

  function glanceTurnOfRow(row) {
    var role = row.getAttribute("data-role");
    var key = row.getAttribute("data-key") || "";
    var cut = key.indexOf("\u0000");
    var textEl = row.querySelector(".gt-text");
    var text = cut >= 0 ? key.slice(cut + 1) : (textEl ? textEl.textContent : "");
    return { role: role, text: text };
  }

  function loadedHistoryTurns() {
    var out = [];
    var count = historyModel ? historyModel.state().count : 0;
    for (var i = 0; i < count; i++) out.push(historyModel.turnAt(i));
    return out;
  }

  /* «Mostrar en el chat»: bring the pinned block back into the history list.
   * A block above the render window is revealed with revealHistoryThrough; one
   * older than every loaded page is searched for by walking the older cursor
   * pages (bounded). Resolves true when the row was found and shown. */
  function revealPinnedTurn(pin) {
    if (!historyModel || !historyTurns || !global.Pins) return Promise.resolve(false);
    var pane = effectivePaneForReads();
    var pages = 0;
    selectAgentTab("agent");
    historyTurns.classList.remove("hidden");

    function land(index) {
      if (index < historyRenderStart) {
        revealHistoryThrough(index);
        paintHistoryMatches();
        selectHistoryMatch(false);
      }
      var row = historyTurns.children[index - historyRenderStart];
      if (!row) return false;
      var offset = row.getBoundingClientRect().top - historyTurns.getBoundingClientRect().top -
        (historyTurns.clientHeight - row.offsetHeight) / 2;
      historyTurns.scrollTop += offset;
      /* A programmatic jump must not look like "parked at the oldest edge". */
      historyJumpTop = historyTurns.scrollTop;
      if (pinsUI) {
        pinsUI.paintMarks();
        pinsUI.flash(row);
      }
      return true;
    }

    function attempt() {
      if (effectivePaneForReads() !== pane) return false;
      var index = global.Pins.findTurnIndex(loadedHistoryTurns(), pin);
      if (index >= 0) return land(index);
      var st = historyModel.state();
      if (st.hasMore && pages < PIN_REVEAL_MAX_PAGES) {
        pages += 1;
        return loadHistoryOlderPage().then(attempt);
      }
      return false;
    }

    return loadHistoryFirstPage().then(attempt);
  }

  function createPinsUI() {
    if (!global.Pins || !$("pins-sheet") || !historyTurns || !glanceTurns) return null;
    return global.Pins.create({
      doc: document,
      t: t,
      http: readFetch,
      paneOf: effectivePaneForReads,
      reveal: revealPinnedTurn,
      containers: [
        { el: historyTurns, rowClass: "hturn", turnAt: historyTurnOfRow },
        { el: glanceTurns, rowClass: "gturn", turnAt: glanceTurnOfRow }
      ]
    });
  }
  pinsUI = createPinsUI();

  /* P132-49: the SubagentSheet. The module owns every request and the
   * conditional poll; the cockpit only hands it the seams and the tap on a
   * task card's entry button. Nothing here fetches at boot, and the tap
   * never reaches the history row. */
  var subagentSheet = null;
  function createSubagentSheet() {
    if (!global.SubagentSheet || !$("subagents-sheet") || !historyTurns) return null;
    return global.SubagentSheet.create({
      document: document,
      t: t,
      http: readFetch,
      paneOf: effectivePaneForReads
    });
  }
  subagentSheet = createSubagentSheet();
  if (historyTurns) {
    historyTurns.addEventListener("click", function (event) {
      if (!subagentSheet) return;
      var node = event.target;
      if (!node || typeof node.closest !== "function") return;
      var button = node.closest("button.tcard-open");
      if (!button || !historyTurns.contains(button)) return;
      if (typeof event.stopPropagation === "function") event.stopPropagation();
      subagentSheet.open(button.getAttribute("data-agent-id") || null, button);
    });
  }

  /* ---------------- Terminal tab: live pane mirror (doc 05) ----------
   * /pane/{id}/mirror serves the visible window as ANSI runs (masked
   * server-side); paintRunsInto reproduces them faithfully. The mirror
   * rides the SAME poll as /herd, /view and /conversation — but only
   * while its tab is visible: a hidden tab issues no fetch at all. No
   * terminal emulation here, the pane already did it. */

  var lastMirrorSignature = null;
  var lastMirrorRuns = [];   /* the runs currently painted in #mirror-screen */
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
          lastMirrorRuns = runs;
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
          /* P132-44: the repaint wiped any find marks with the runs. */
          syncTermFindRepaint();
          if (runs.length) paintPathLinksInMirror(mirrorScreen);
          /* P132-45 S5: an open OutputZoom repaints these same safe runs. */
          if (outputZoom) outputZoom.paint(runs);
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
      paintPathLinksInTextEl(screenBacklogText, screenBacklogState.text);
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

  /* ---------------- Terminal FindBar (P132-44) ------------------------
   * Collie's find-bar over the live mirror: one toggle reveals a bar
   * (input + n/m + prev/next + close), matches are wrapped in <mark
   * class="term-match"> by SPLITTING the painted text nodes — never
   * innerHTML — so the ANSI spans and the exact text survive. Matches
   * are collected backlog-first then mirror (the visual order). A live
   * repaint re-applies the marks: paintRunsInto replaces every child,
   * so the clean re-walk cannot duplicate anything. Zero fetches. */

  var termFindBar = $("terminal-find-bar");
  var termFindToggle = $("terminal-find-toggle");
  var termFind = $("terminal-find");
  var termFindCount = $("terminal-find-count");
  var termFindPrev = $("terminal-find-prev");
  var termFindNext = $("terminal-find-next");
  var termFindClose = $("terminal-find-close");
  var termMarks = [];
  var termMatchIndex = -1;

  function clearTermMarks(root) {
    if (!root) return;
    var marks = root.querySelectorAll("mark.term-match");
    if (!marks.length) return;
    for (var i = 0; i < marks.length; i++) {
      var mark = marks[i];
      mark.parentNode.replaceChild(document.createTextNode(mark.textContent), mark);
    }
    root.normalize();  // re-join the split text nodes
  }

  function applyTermMarks(root, query) {
    if (!root || !query) return;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    var plan = termFindPlan(nodes.map(function (n) { return n.nodeValue; }), query);
    for (var n = 0; n < nodes.length; n++) {
      var ranges = plan.perNode[n];
      var node = nodes[n];
      var owner = node.parentNode;
      /* Right-to-left keeps the earlier indices valid while splitting. */
      for (var r = ranges.length - 1; r >= 0; r--) {
        node.splitText(ranges[r][1]);
        var mid = node.splitText(ranges[r][0]);
        var mark = document.createElement("mark");
        mark.className = "term-match";
        mark.textContent = mid.nodeValue;
        owner.replaceChild(mark, mid);
        termMarks.push(mark);
      }
    }
  }

  function paintTermMatches() {
    termMarks = [];
    clearTermMarks(screenBacklogText);
    clearTermMarks(mirrorScreen);
    var query = termFind ? termFind.value : "";
    if (query && query.trim()) {
      if (screenBacklog && !screenBacklog.classList.contains("hidden")) {
        applyTermMarks(screenBacklogText, query);
      }
      if (mirrorWrap && !mirrorWrap.classList.contains("hidden")) {
        applyTermMarks(mirrorScreen, query);
      }
    }
    paintTermFindCount();
  }

  function paintTermFindCount() {
    if (!termFindCount) return;
    var hasQuery = !!(termFind && termFind.value.trim());
    termFindCount.textContent = !hasQuery ? "" :
      termMarks.length ?
        t("terminal.find_count", { current: termMatchIndex + 1, total: termMarks.length }) :
        t("terminal.find_none");
    var none = termMarks.length === 0;
    if (termFindPrev) termFindPrev.disabled = none;
    if (termFindNext) termFindNext.disabled = none;
  }

  function selectTermMatch(jump) {
    for (var i = 0; i < termMarks.length; i++) termMarks[i].classList.remove("active");
    var mark = termMarks[termMatchIndex];
    if (mark) {
      mark.classList.add("active");
      if (jump && mark.scrollIntoView) mark.scrollIntoView({ block: "center" });
    }
    paintTermFindCount();
  }

  function updateTermFind(jump) {
    if (!termFind) return;
    termMatchIndex = 0;
    paintTermMatches();
    if (!termMarks.length) termMatchIndex = -1;
    selectTermMatch(jump);
  }

  function moveTermMatch(step) {
    var count = termMarks.length;
    if (!count) return;
    termMatchIndex = (termMatchIndex + step + count) % count;
    selectTermMatch(true);
  }

  function clearTerminalFind() {
    termMarks = [];
    termMatchIndex = -1;
    if (termFind) termFind.value = "";
    clearTermMarks(screenBacklogText);
    clearTermMarks(mirrorScreen);
    paintTermFindCount();
  }

  function toggleTerminalFind(force) {
    if (!termFindBar) return;
    var isHidden = termFindBar.classList.contains("hidden");
    var show = typeof force === "boolean" ? force : isHidden;
    termFindBar.classList.toggle("hidden", !show);
    if (show) {
      if (termFind) termFind.focus();
      if (termFind.value.trim()) updateTermFind(true);
    } else {
      clearTerminalFind();
      if (termFindToggle) termFindToggle.focus();
    }
  }

  /* Live mirror repaint (S3): paintRunsInto wiped the marks along with
   * the runs; re-walk with the held query, keep the active index (no
   * auto-scroll — a poll beat must not yank the viewport). */
  function syncTermFindRepaint() {
    if (!termFind || termFindBar && termFindBar.classList.contains("hidden")) return;
    if (!termFind.value.trim()) return;
    var index = termMatchIndex;
    paintTermMatches();
    termMatchIndex = termMarks.length ?
      Math.min(Math.max(index, 0), termMarks.length - 1) : -1;
    selectTermMatch(false);
  }

  if (termFindToggle) termFindToggle.addEventListener("click", function () { toggleTerminalFind(); });
  if (termFindClose) termFindClose.addEventListener("click", function () { toggleTerminalFind(false); });
  if (termFindPrev) termFindPrev.addEventListener("click", function () { moveTermMatch(-1); });
  if (termFindNext) termFindNext.addEventListener("click", function () { moveTermMatch(1); });
  if (termFind) {
    termFind.addEventListener("input", function () { updateTermFind(true); });
    termFind.addEventListener("keydown", function (event) {
      if (event.isComposing) return;
      if (event.key === "Enter") {
        event.preventDefault();
        moveTermMatch(event.shiftKey ? -1 : 1);
      } else if (event.key === "Escape") {
        event.preventDefault();
        toggleTerminalFind(false);
      }
    });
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

  /* ---------------- OutputZoom (P132-45) ---------------------------------
   * Collie's read-only zoom overlay over the live mirror. The same safe
   * run painter fills it; refreshMirror hands it every accepted repaint
   * (the controller paints only while open) and the toolbar button opens
   * it on the runs currently on screen. Strictly read-only: the overlay
   * owns no transport, so nothing here can ever send a key. */
  var outputZoom = null;
  if (window.OutputZoom && typeof window.OutputZoom.createOutputZoom === "function") {
    outputZoom = window.OutputZoom.createOutputZoom({ paint: paintRunsInto });
  }
  if (outputZoom && terminalZoomBtn) {
    terminalZoomBtn.addEventListener("click", function () { outputZoom.open(lastMirrorRuns); });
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
    var paneId = deps.lastEffectivePane() || deps.selectedPane();
    var name = "";
    var model = "";
    var ctx = "";
    for (var i = 0; i < deps.lastHerd().length; i++) {
      if (deps.herdRowMatches(deps.lastHerd()[i], paneId)) {
        name = deps.agentDisplayName(deps.lastHerd()[i]);
        model = deps.lastHerd()[i].model || "";
        ctx = deps.formatContextWindow(deps.lastHerd()[i].context);
        break;
      }
    }
    if (!model && deps.lastView() && deps.lastView().status && deps.lastView().status.model) {
      model = deps.lastView().status.model;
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
      if (!wanted[i].classList.contains("has-rendered")) {
        var gtEl = wanted[i].querySelector(".gt-text");
        if (gtEl) paintPathLinksInTextEl(gtEl, turns[i].text);
      }
    }
    paintPinMarks();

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

    return {
      renderGlance: renderGlance,
      renderGlanceLabel: renderGlanceLabel,
      renderScreen: renderScreen,
      refreshMirror: refreshMirror,
      syncScreenBacklog: syncScreenBacklog,
      loadScreenBacklog: loadScreenBacklog,
      applyTerminalWrap: applyTerminalWrap,
      toggleTerminalFind: toggleTerminalFind,
      syncTermFindRepaint: syncTermFindRepaint,
      historyPaneChanged: historyPaneChanged,
      historyFollowPane: historyFollowPane,
      paintHistoryFindCount: paintHistoryFindCount,
      reconcileHistoryCards: reconcileHistoryCards,
      paintHistoryMatches: paintHistoryMatches,
      refreshWorkspaceFiles: refreshWorkspaceFiles,
      openHistoryTab: openHistoryTab,
      revealPinnedTurn: revealPinnedTurn,
      pinsUI: function () { return pinsUI; },
      mountReader: mountReader,
      selectAgentTab: selectAgentTab,
      applyAgentTab: applyAgentTab,
      setCockpitFullscreen: setCockpitFullscreen,
      effectivePaneForReads: effectivePaneForReads,
      glanceNeedsWipeSet: glanceNeedsWipeSet,
      lastScreenTextSet: lastScreenTextSet,
      currentAgentTabIdGet: currentAgentTabIdGet,
      cockpitFullscreenGet: cockpitFullscreenGet,
      _deps: deps
    };
  }

  var api = { createCockpit: createCockpit, TermFind: { ranges: termFindRanges, plan: termFindPlan }, DiffRender: { plan: diffRenderPlan, scopeQuery: diffScopeQuery, errorDetail: diffErrorDetail }, Split: { MIN_WIDTH: SPLIT_MIN_WIDTH, STORAGE_KEY: SPLIT_STORAGE_KEY, isSplitViewport: isSplitViewport, isSecondaryTab: isSecondaryTab, readPref: readSplitPref, writePref: writeSplitPref, resolvePanels: resolveSplitPanels }, DiffSplit: { MIN_WIDTH: SPLIT_MIN_WIDTH, STORAGE_KEY: DIFF_SPLIT_STORAGE_KEY, isSplitViewport: isSplitViewport, readPref: readDiffSplitPref, writePref: writeDiffSplitPref, resolve: resolveDiffLayout }, DiffComment: { planChips: planCommentChips, diffPathOfHeader: diffPathOfHeader, diffPlanRowKey: diffPlanRowKey } };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Cockpit = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
