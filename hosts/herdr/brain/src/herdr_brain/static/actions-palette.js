/* Global Actions Palette (P132-52) — one keyboard / one-tap door to
 * every place the operator can go: the panes waiting for them, the
 * recent ones, every pane, the herdr spaces, the reading views/sheets
 * and the dock's own commands.
 *
 * Everything here is built from state the page ALREADY holds in memory:
 * the polled herd (HerdSheetUI.lastHerdGet()), the /session/roots rows
 * the sheets already fetched (HerdSheetUI.lastSpacesGet()) and the
 * dock's RENDERED MODEL (app.js passes dock.model() in). Opening the
 * palette costs ZERO requests — no second source, no fetch. A typed
 * query filters and ranks through the pure helpers palette.js already
 * exports (foldSearchText / filterEntries — injected, never
 * re-implemented), and dock rows are mapped by palette.js's own
 * paletteEntries so the two palettes can never disagree about a row or
 * its danger/confirm marking.
 *
 * Selecting a row hands the WHOLE entry to the injected onPick — app.js
 * dispatches through the verified existing paths (selectAgent, ONE POST
 * /workspace/focus, the sheets' openers, the dock's activate) — and
 * closes. Closing (Escape / backdrop) dispatches nothing.
 *
 * A row the dock marks danger or confirm is destructive for this
 * palette: it is never the first highlighted row; when every visible
 * row is destructive nothing is highlighted until an explicit
 * ArrowDown. Entries are TEXT nodes — labels are data, never markup.
 * This module holds the pure model and the panel's own DOM; app.js owns
 * the two doors (the Ctrl/Cmd+K chord and the header button). */

(function (global) {
  "use strict";

  /* Display order = the operator's urgency: who waits, what moved,
   * everything, where else, the fixed destinations, the dock. */
  var SECTION_ORDER = ["waiting", "recent", "panes", "spaces", "views", "commands"];

  /* The brief's eight destinations. Consult is display-only (an SSE
   * report panel): it is offered only while the caller lists it, so it
   * never promises a view that is not on screen. */
  var VIEW_IDS = ["files", "terminal", "history", "new", "calls", "pending", "settings", "consult"];
  var DEFAULT_VIEWS = VIEW_IDS.slice(0, VIEW_IDS.length - 1);

  /* HerdGroup's «Últimos 30 min» window (injected when present). */
  var DEFAULT_RECENT_WINDOW_S = 30 * 60;

  function noop(key) { return key; }
  function plainFold(text) { return String(text == null ? "" : text).toLowerCase(); }

  /* The palette's rows from the in-memory sources, in section order.
   * Pure — zero DOM, zero network. The same pane may sit in several
   * sections («Te esperan», «Recientes», «Panes»); a typed query
   * collapses the duplicates (rankEntries). */
  function buildEntries(sources, deps) {
    sources = sources || {};
    deps = deps || {};
    var t = deps.t || noop;
    var herd = Array.isArray(sources.herd) ? sources.herd : [];
    var selected = sources.selectedPane || null;
    var recentWindow = typeof deps.recentWindowS === "number" && deps.recentWindowS > 0
      ? deps.recentWindowS : DEFAULT_RECENT_WINDOW_S;
    var waiting = [];
    var recent = [];
    var panes = [];
    var i;

    for (i = 0; i < herd.length; i++) {
      var agent = herd[i];
      if (!agent || typeof agent !== "object") continue;
      var id = typeof deps.paneId === "function" ? deps.paneId(agent) : agent.pane_id;
      if (id == null || id === "") continue;
      var pane = {
        kind: "pane",
        id: id,
        label: String(typeof deps.paneName === "function" ? deps.paneName(agent) : (agent.title || id)),
        desc: String(typeof deps.paneSub === "function" ? deps.paneSub(agent) : ""),
        marked: null,
        destructive: false,
        current: id === selected,
        row: agent,
      };
      var status = String((typeof deps.paneStatus === "function" ? deps.paneStatus(agent) : agent.agent_status) || "")
        .toLowerCase();
      if (status === "blocked") {
        waiting.push(withSection(pane, "waiting"));
      }
      /* An unknown age is never recent — the herd-sheet's own rule. */
      var age = agent.last_turn_age_s;
      if (typeof age === "number" && isFinite(age) && age <= recentWindow) {
        recent.push(withSection(pane, "recent", age));
      }
      panes.push(withSection(pane, "panes"));
    }
    recent.sort(function (a, b) { return a.age - b.age; });

    var spaceRows = [];
    var spaces = Array.isArray(sources.spaces) ? sources.spaces : [];
    for (i = 0; i < spaces.length; i++) {
      var space = spaces[i];
      if (!space || typeof space !== "object") continue;
      var sid = space.workspace_id;
      if (typeof sid !== "string" || !sid) continue;
      spaceRows.push({
        kind: "space",
        id: sid,
        label: String(space.label || sid),
        desc: typeof space.cwd === "string" ? space.cwd : "",
        marked: null,
        destructive: false,
        current: !!space.focused,
        section: "spaces",
        row: space,
      });
    }

    var viewRows = [];
    var views = Array.isArray(sources.views) ? sources.views : DEFAULT_VIEWS;
    for (i = 0; i < views.length; i++) {
      var vid = views[i];
      var listed = VIEW_IDS.indexOf(vid) !== -1 &&
        !viewRows.some(function (view) { return view.id === vid; });
      if (!listed) continue;
      viewRows.push({
        kind: "view",
        id: vid,
        label: t("actions.view_" + vid),
        desc: "",
        marked: null,
        destructive: false,
        current: false,
        section: "views",
      });
    }

    var commands = [];
    var model = sources.dockModel;
    if (model && typeof model === "object" && typeof deps.paletteEntries === "function") {
      var dockRows = deps.paletteEntries(model, t) || [];
      for (i = 0; i < dockRows.length; i++) {
        var dockRow = dockRows[i];
        if (!dockRow) continue;
        commands.push({
          kind: dockRow.kind,
          id: dockRow.id,
          label: dockRow.label,
          desc: dockRow.desc,
          marked: dockRow.marked || null,
          /* Paint metadata travels; the marking is the "needs care"
           * class for the never-first rule. */
          destructive: !!dockRow.marked,
          current: false,
          section: "commands",
        });
      }
    }

    return waiting.concat(recent, panes, spaceRows, viewRows, commands);
  }

  function withSection(entry, section, age) {
    var copy = {};
    for (var key in entry) {
      if (Object.prototype.hasOwnProperty.call(entry, key)) copy[key] = entry[key];
    }
    copy.section = section;
    if (typeof age === "number") copy.age = age;
    return copy;
  }

  /* The typed query → the rows to show. Blank: the grouped rows as
   * built. Typed: palette.js's own token-AND filter over the folded
   * label + description, one row per kind+id (its first section wins),
   * ranked safe-before-destructive then label-prefix before an inner
   * match, stable otherwise. Pure. */
  function rankEntries(rows, query, deps) {
    deps = deps || {};
    var list = Array.isArray(rows) ? rows : [];
    var fold = typeof deps.foldSearchText === "function" ? deps.foldSearchText : plainFold;
    var filtered = typeof deps.filterEntries === "function"
      ? deps.filterEntries(list, query)
      : list.filter(function (row) { return tokensOf(query, fold).every(function (token) {
        return (fold(row.label) + " " + fold(row.desc)).indexOf(token) !== -1;
      }); });
    var tokens = tokensOf(query, fold);
    if (!tokens.length) return filtered.slice();
    var seen = {};
    var scored = [];
    for (var i = 0; i < filtered.length; i++) {
      var row = filtered[i];
      var key = row.kind + "|" + row.id;
      if (seen[key]) continue;
      seen[key] = true;
      var prefix = fold(row.label).indexOf(tokens[0]) === 0 ? 0 : 1;
      scored.push({ row: row, at: i, rank: (row.destructive ? 2 : 0) + prefix });
    }
    scored.sort(function (a, b) { return a.rank - b.rank || a.at - b.at; });
    return scored.map(function (score) { return score.row; });
  }

  function tokensOf(query, fold) {
    return fold(query).split(/\s+/).filter(Boolean);
  }

  /* The first highlighted row is never destructive: the first safe
   * row, or -1 when every visible row is destructive (nothing is
   * highlighted until an explicit ArrowDown). Pure. */
  function firstSafeIndex(rows) {
    var list = Array.isArray(rows) ? rows : [];
    for (var i = 0; i < list.length; i++) {
      if (!list[i].destructive) return i;
    }
    return -1;
  }

  /* The panel itself (DOM against the injected surface): the host owns
   * the keyboard, the backdrop dismisses, the input filters, the list
   * renders. Entries are buttons with a label span, a description span
   * and paint-only badges — TEXT nodes only. */
  function createActionsPalette(deps) {
    deps = deps || {};
    var doc = deps.doc;
    var host = deps.host;
    var backdrop = deps.backdrop || null;
    var input = deps.input || null;
    var list = deps.list || host;
    var button = deps.button || null;
    var t = deps.t || noop;
    var sources = typeof deps.sources === "function" ? deps.sources : function () { return {}; };
    var onPick = typeof deps.onPick === "function" ? deps.onPick : function () {};

    var open = false;
    var visible = [];
    var highlightedAt = -1;
    var lastQuery = "";
    var currentEl = null;
    var returnFocus = null;

    function sectionTitle(key) { return t("actions.section_" + key); }
    function isTyped() { return /\S/.test(lastQuery); }

    function rebuild(query) {
      lastQuery = String(query == null ? "" : query);
      var all = buildEntries(sources(), deps);
      visible = rankEntries(all, lastQuery, deps);
      highlightedAt = firstSafeIndex(visible);
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    function badge(text) {
      var node = doc.createElement("span");
      node.className = "palette-badge";
      node.textContent = text;
      return node;
    }

    function item(row, index, typed) {
      var current = index === highlightedAt;
      var btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "palette-item ap-item";
      btn.id = "ap-opt-" + index;
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", current ? "true" : "false");
      btn.setAttribute("data-kind", row.kind);
      btn.setAttribute("data-id", row.id);
      btn.setAttribute("data-section", row.section);
      if (row.marked) {
        /* Paint only: the marking is the dock's badge language, the
         * label stays the entry's only text. */
        btn.classList.add("palette-marked", "palette-" + row.marked);
        btn.title = t("dock.marked_" + row.marked + "_title");
      }
      if (row.current) btn.setAttribute("aria-current", "true");
      if (current) {
        btn.classList.add("palette-current");
        currentEl = btn;
      }
      var label = doc.createElement("span");
      label.className = "palette-label";
      label.textContent = row.label;
      btn.appendChild(label);
      var desc = doc.createElement("span");
      desc.className = "palette-desc";
      desc.textContent = row.desc || "";
      btn.appendChild(desc);
      if (typed) btn.appendChild(badge(sectionTitle(row.section)));
      if (row.current) btn.appendChild(badge(t("actions.current")));
      btn.addEventListener("click", function () { choose(row); });
      return btn;
    }

    function paint() {
      currentEl = null;
      clear(list);
      if (!visible.length) {
        var empty = doc.createElement("span");
        empty.className = "palette-empty";
        empty.textContent = t("actions.empty");
        list.appendChild(empty);
        syncActive();
        return;
      }
      var typed = isTyped();
      var prevSection = null;
      for (var i = 0; i < visible.length; i++) {
        var row = visible[i];
        if (!typed && row.section !== prevSection) {
          var head = doc.createElement("div");
          head.className = "palette-section";
          head.setAttribute("role", "presentation");
          head.textContent = sectionTitle(row.section);
          list.appendChild(head);
          prevSection = row.section;
        }
        list.appendChild(item(row, i, typed));
      }
      syncActive();
    }

    /* The query field names the highlighted row for assistive tech and
     * keeps it inside the list's own scroll. */
    function syncActive() {
      if (input) {
        if (highlightedAt >= 0) input.setAttribute("aria-activedescendant", "ap-opt-" + highlightedAt);
        else input.removeAttribute("aria-activedescendant");
      }
      if (currentEl && typeof currentEl.scrollIntoView === "function") {
        currentEl.scrollIntoView({ block: "nearest" });
      }
    }

    function setExpanded(on) {
      if (button) button.setAttribute("aria-expanded", on ? "true" : "false");
    }

    function focusInto(theInput) {
      var target = theInput && input ? input : list;
      if (!target || typeof target.focus !== "function") return;
      try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); }
    }

    function choose(row) {
      if (!open) return;
      close();
      onPick(row);
    }

    function close() {
      if (!open) return;
      open = false;
      host.classList.add("hidden");
      if (backdrop) backdrop.classList.add("hidden");
      setExpanded(false);
      var back = returnFocus;
      returnFocus = null;
      if (back && back !== input && typeof back.focus === "function") {
        try { back.focus({ preventScroll: true }); } catch (err) { /* detached */ }
      }
    }

    function move(delta) {
      if (!open || !visible.length) return;
      if (highlightedAt < 0) {
        highlightedAt = delta > 0 ? 0 : visible.length - 1;
      } else {
        highlightedAt += delta;
        if (highlightedAt < 0) highlightedAt = visible.length - 1;
        if (highlightedAt >= visible.length) highlightedAt = 0;
      }
      paint();
    }

    if (host && host.addEventListener) {
      host.addEventListener("keydown", function (ev) {
        if (!open || !ev) return;
        if (ev.key === "ArrowDown") { ev.preventDefault(); move(1); }
        else if (ev.key === "ArrowUp") { ev.preventDefault(); move(-1); }
        else if (ev.key === "Enter") { ev.preventDefault(); pickHighlighted(); }
        else if (ev.key === "Escape") {
          /* The palette owns this Escape: nothing underneath moves. */
          ev.preventDefault();
          ev.stopPropagation();
          close();
        }
      });
    }
    if (backdrop && backdrop.addEventListener) {
      backdrop.addEventListener("click", function () { close(); });
    }
    if (input && input.addEventListener) {
      input.addEventListener("input", function () { applyInput(input.value); });
    }

    function applyInput(query) {
      if (!open) return;
      rebuild(query);
      paint();
    }

    function pickHighlighted() {
      var row = visible[highlightedAt];
      if (open && row) choose(row);
    }

    return {
      open: function (opts) {
        if (open) return;
        returnFocus = doc && doc.activeElement ? doc.activeElement : null;
        if (returnFocus === input || returnFocus === list) returnFocus = button;
        rebuild("");
        open = true;
        if (input) input.value = "";
        host.classList.remove("hidden");
        if (backdrop) backdrop.classList.remove("hidden");
        setExpanded(true);
        paint();
        focusInto(!!(opts && opts.focusInput));
      },
      close: close,
      isOpen: function () { return open; },
      /* The query field's text: re-filter without rebuilding the page. */
      input: function (query) { applyInput(query); },
      /* Re-read the sources for the open query (a herd poll landed). */
      refresh: function () {
        if (!open) return;
        rebuild(lastQuery);
        paint();
      },
      move: move,
      highlighted: function () {
        return open ? (visible[highlightedAt] || null) : null;
      },
      pickHighlighted: pickHighlighted,
    };
  }

  var api = {
    SECTION_ORDER: SECTION_ORDER,
    VIEW_IDS: VIEW_IDS,
    buildEntries: buildEntries,
    rankEntries: rankEntries,
    firstSafeIndex: firstSafeIndex,
    createActionsPalette: createActionsPalette,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.ActionsPalette = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
