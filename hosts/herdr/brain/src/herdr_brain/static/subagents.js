/* SubagentSheet — P132-49 (roadmap parity-132 U9): the bottom sheet that
 * reads a subagent's transcript from a task card in #history-turns.
 *
 * Backend (P132-48, server.py + subagents.py):
 *   GET /history/{pane_id}/subagents            -> {pane_id, subagents[
 *       {agent_id, description, status, started_at}]}
 *   GET /history/{pane_id}/subagent/{agent_id}  -> {pane_id, agent_id, status,
 *       prompt, prompt_truncated, steps[{kind: text|thinking|user|tool, text?,
 *       name?, input?, result?, is_error?, matched?, truncated}],
 *       steps_truncated, steps_omitted, report, report_truncated, skipped_lines}
 *   status is running | finished | stale: anything but "running" is terminal.
 *
 * LAYERS
 *  - createController(deps): the DOM-free state machine (epoch + paneId guard,
 *    the conditional 2000 ms poll). Runs in Node against fake http and timers
 *    (tests/js/subagents.test.js).
 *  - decorate(cards, opts): the entry button on every task card of a built
 *    turn. The P132-43 toggle is a full-width <button> that stops propagation,
 *    so the sheet needs a target of its own inside the card.
 *  - render(view, state, opts): the pure paint of one state into the sheet's
 *    elements (createElement / textContent only).
 *  - create(deps): binds the #subagents-* markup to a controller.
 *
 * RULES
 *  - ZERO requests at boot: the first request is the tap on a task card.
 *  - The 2000 ms interval exists ONLY while the sheet is open AND its status
 *    is "running". Closing it (button, backdrop, Escape), a pane change or a
 *    terminal status calls clearInterval at once: no request follows.
 *  - Every continuation checks its epoch and its pane: the answer to a closed
 *    sheet, or to another pane's sheet, is dropped on the floor.
 *  - Every string that comes from the server is transcript DATA: textContent
 *    only, no HTML sink of any kind.
 *  - The sheet is a fixed overlay outside #conversation: it never touches the
 *    parent turn, its .reader-content or the karaoke anchors.
 */
(function (root) {
  "use strict";

  var POLL_MS = 2000;

  /* The step kinds the backend defines; anything else reads as plain text. */
  var STEP_KINDS = { text: true, thinking: true, user: true, tool: true };

  function text(value) {
    return value == null ? "" : String(value);
  }

  function nonEmpty(value) {
    return typeof value === "string" && value.trim() !== "" ? value : null;
  }

  function defaultT(key, params) {
    var i18n = root.I18N;
    return i18n && typeof i18n.t === "function" ? i18n.t(key, params) : key;
  }

  /* ---- pure helpers (exported for tests) ------------------------------ */

  /* Both routes are built from encoded segments only: a pane id or an agent
   * id never reaches the URL raw. */
  function detailUrl(paneId, agentId) {
    return "/history/" + encodeURIComponent(paneId) + "/subagent/" + encodeURIComponent(agentId);
  }

  function listUrl(paneId) {
    return "/history/" + encodeURIComponent(paneId) + "/subagents";
  }

  /* The server's statuses are running | finished | stale. Only "running" is
   * worth polling; an unknown value is treated as terminal (never a poll). */
  function isRunning(status) {
    return status === "running";
  }

  function shouldPoll(open, status) {
    return !!open && isRunning(status);
  }

  /* One step's identity across polls: kind + name + its own text (the
   * input for a tool step). A result arriving later is the SAME step, so
   * an expanded step stays expanded while the transcript grows. */
  function stepKey(step) {
    var s = step && typeof step === "object" ? step : {};
    var own = s.kind === "tool" ? text(s.input) : text(s.text);
    return text(s.kind) + "\n" + text(s.name) + "\n" + own.slice(0, 160);
  }

  function stepStatus(step) {
    if (step && step.is_error === true) return "failed";
    if (step && step.matched === true) return "ok";
    return "pending";
  }

  /* The one-line label of a collapsed step: a tool's name, else the first
   * line of its text. */
  function stepLabel(step, t) {
    var s = step && typeof step === "object" ? step : {};
    var say = typeof t === "function" ? t : defaultT;
    if (s.kind === "tool") return nonEmpty(s.name) || say("subagents.kind.tool");
    var first = (text(s.text).split("\n")[0] || "").trim();
    if (!first) return say("subagents.kind." + (STEP_KINDS[s.kind] ? s.kind : "text"));
    return first.length > 120 ? first.slice(0, 119) + "…" : first;
  }

  /* The badge of a status: the three the server defines are translated,
   * anything else is shown as it came (never mislabelled). */
  function statusLabel(status, t) {
    if (status === "running" || status === "finished" || status === "stale") {
      return (typeof t === "function" ? t : defaultT)("subagents.status." + status);
    }
    return text(status);
  }

  /* ---- controller (DOM-free) ------------------------------------------ */

  function createState(phase, error) {
    return {
      phase: phase,
      paneId: null,
      agentId: null,
      fromList: false,
      status: null,
      payload: null,
      rows: null,
      label: null,
      error: error || null
    };
  }

  /* deps.http(url) -> Promise<{ok, status, json()}> (the app's readFetch);
   * deps.paneOf() -> the pane reads are addressed to; deps.setInterval /
   * clearInterval default to the global timers; deps.onChange(snapshot|null)
   * runs after every state change. */
  function createController(deps) {
    var http = deps.http;
    var paneOf = deps.paneOf;
    var setInterval_ = deps.setInterval || function (fn, ms) { return root.setInterval(fn, ms); };
    var clearInterval_ = deps.clearInterval || function (id) { return root.clearInterval(id); };
    var onChange = typeof deps.onChange === "function" ? deps.onChange : function () {};

    var epoch = 0;        // bumped by every open / close / pane change
    var opened = false;
    var paneId = null;    // the pane this sheet was opened on
    var agentId = null;   // the subagent on show (null = the list)
    var timer = null;
    var inflight = false;
    var state = null;     // null while closed

    function snapshot() { return state; }

    function emit() { onChange(snapshot()); }

    /* A continuation is stale once its sheet closed, re-opened or moved to
     * another pane — with or without the paneChanged() hook. */
    function stale(my, pane) {
      return my !== epoch || !opened || pane !== paneOf();
    }

    function stopPoll() {
      if (timer !== null) {
        clearInterval_(timer);
        timer = null;
      }
    }

    /* One interval for the whole running span: armed on the first running
     * answer, kept across polls, cleared the moment the sheet closes, the
     * status turns terminal or a read fails. */
    function schedule(my) {
      if (opened && isRunning(state.status) && state.phase !== "error") {
        if (timer === null) timer = setInterval_(function () { tick(my); }, POLL_MS);
      } else {
        stopPoll();
      }
    }

    function tick(my) {
      if (stale(my, paneId)) { close(); return; }
      if (inflight) return;   // never stack a request on one still in flight
      load(my);
    }

    function apply(data) {
      if (agentId) {
        state.payload = data && typeof data === "object" ? data : {};
        state.status = nonEmpty(state.payload.status) || null;
        state.phase = "ready";
      } else {
        var rows = data && Array.isArray(data.subagents) ? data.subagents : [];
        state.rows = [];
        for (var i = 0; i < rows.length; i++) {
          if (rows[i] && typeof rows[i] === "object" && nonEmpty(rows[i].agent_id)) state.rows.push(rows[i]);
        }
        state.phase = state.rows.length ? "list" : "empty";
        state.status = null;
      }
      emit();
    }

    function fail(err) {
      state.phase = "error";
      state.error = err && err.kind === "http"
        ? { kind: "http", status: err.status }
        : { kind: "network" };
      emit();
    }

    function load(my) {
      inflight = true;
      var before = state.phase;
      /* A poll keeps what is on screen; only a first read or a retry shows
       * the loading message. */
      if (before !== "ready" && before !== "list") state.phase = "loading";
      state.error = null;
      if (state.phase !== before) emit();
      var url = agentId ? detailUrl(paneId, agentId) : listUrl(paneId);
      var request;
      try {
        request = http(url);   // synchronous: the read starts on open / on the tick
      } catch (err) {
        request = Promise.reject(err);
      }
      Promise.resolve(request)
        .then(function (resp) {
          if (!resp || !resp.ok) throw { kind: "http", status: resp ? resp.status : 0 };
          return resp.json();
        })
        .then(function (data) {
          if (stale(my, paneId)) return;
          apply(data);
        })
        .then(function () {
          if (stale(my, paneId)) return;
          inflight = false;
          schedule(my);
        }, function (err) {
          if (stale(my, paneId)) return;
          inflight = false;
          fail(err);
          schedule(my);
        });
    }

    /* Drops everything of the sheet on show: state, poll, and the value any
     * in-flight continuation still holds (the epoch bump makes it stale). */
    function close() {
      var was = opened || state !== null;
      opened = false;
      epoch++;
      stopPoll();
      inflight = false;
      paneId = null;
      agentId = null;
      state = null;
      if (was) emit();
    }

    /* opts.agentId: the card's data-agent-id, or null to read the pane's
     * subagent list. opts.label / opts.fromList title a detail opened from a
     * row of that list. */
    function open(opts) {
      var o = opts && typeof opts === "object" ? opts : {};
      var wanted = nonEmpty(o.agentId) ? o.agentId.trim() : null;
      close();
      var pane = paneOf();
      paneId = nonEmpty(pane) ? String(pane) : null;
      agentId = wanted;
      if (!paneId) {
        state = createState("error", { kind: "no_pane" });
        emit();
        return false;
      }
      opened = true;
      state = createState("loading");
      state.paneId = paneId;
      state.agentId = agentId;
      state.fromList = !!o.fromList;
      state.label = nonEmpty(o.label) || null;
      var my = epoch;
      emit();
      load(my);
      return true;
    }

    /* From a row of the list: that subagent's detail (same pane, a fresh
     * epoch so a list answer still in flight cannot pose as a detail). The
     * row's description titles it. */
    function pick(id, label) {
      if (!opened || !nonEmpty(id)) return false;
      var wanted = id.trim();
      var described = null;
      var rows = state.rows || [];
      for (var i = 0; i < rows.length && !described; i++) {
        if (rows[i] && rows[i].agent_id === wanted) described = nonEmpty(rows[i].description);
      }
      epoch++;
      stopPoll();
      agentId = wanted;
      state.agentId = agentId;
      state.fromList = true;
      state.label = nonEmpty(label) || described;
      state.phase = "loading";
      state.payload = null;
      state.status = null;
      state.rows = null;
      var my = epoch;
      emit();
      load(my);
      return true;
    }

    /* Back from a detail opened from the list: the list again. */
    function back() {
      if (!opened || !agentId || !state.fromList) return false;
      epoch++;
      stopPoll();
      agentId = null;
      state.agentId = null;
      state.fromList = false;
      state.label = null;
      state.phase = "loading";
      state.payload = null;
      state.status = null;
      var my = epoch;
      emit();
      load(my);
      return true;
    }

    /* One explicit request for what is on show (the Retry button). */
    function refresh() {
      if (!opened) return false;
      stopPoll();
      load(epoch);
      return true;
    }

    function paneChanged() {
      close();
    }

    return {
      open: open,
      close: close,
      pick: pick,
      back: back,
      refresh: refresh,
      paneChanged: paneChanged,
      state: snapshot,
      isOpen: function () { return opened; },
      polling: function () { return timer; }
    };
  }

  /* ---- DOM builders (textContent only) -------------------------------- */

  var seq = 0;

  function make(doc, tag, className, content) {
    var el = doc.createElement(tag);
    if (className) el.className = className;
    if (content != null) el.textContent = content;
    return el;
  }

  function setHidden(el, hidden) {
    if (hidden) el.setAttribute("hidden", "");
    else el.removeAttribute("hidden");
  }

  function show(el, visible) {
    el.classList.toggle("hidden", !visible);
  }

  /* The entry button on every task card of a built turn: a <button> of its
   * own (the P132-43 toggle is a <button> too, and one button cannot sit
   * inside another), appended after the card's own children. Returns how
   * many task cards carry an entry; a second call adds nothing. */
  function decorate(cards, opts) {
    if (!cards || !cards.children) return 0;
    var o = opts || {};
    var doc = o.document || (typeof document !== "undefined" ? document : null);
    if (!doc) return 0;
    var t = typeof o.t === "function" ? o.t : defaultT;
    var count = 0;
    var children = cards.children;
    for (var i = 0; i < children.length; i++) {
      var card = children[i];
      if (!card || card.getAttribute("data-part-kind") !== "task") continue;
      count++;
      if (card.getAttribute("data-sheet-entry") === "true") continue;
      var button = make(doc, "button", "tcard-open", t("subagents.open"));
      button.type = "button";
      button.setAttribute("data-agent-id", card.getAttribute("data-agent-id") || "");
      card.appendChild(button);
      card.setAttribute("data-sheet-entry", "true");
    }
    return count;
  }

  /* One step as a mini card: a >= 44px toggle (kind, label, status) and a
   * body that is [hidden] until the toggle flips aria-expanded. The step's
   * expansion lives in `memory.steps` under its key, so a poll re-render
   * keeps what the operator opened. */
  function renderStep(step, doc, t, memory) {
    if (!step || typeof step !== "object") return null;
    var kind = STEP_KINDS[step.kind] ? step.kind : "text";
    var key = stepKey(step);
    var expanded = !!memory.steps[key];
    var card = make(doc, "div", "ss-step");
    card.setAttribute("role", "listitem");
    card.setAttribute("data-kind", kind);
    var id = "ss-step-" + (++seq) + "-body";
    var toggle = make(doc, "button", "ss-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
    toggle.setAttribute("aria-controls", id);
    toggle.appendChild(make(doc, "span", "ss-kind", t("subagents.kind." + kind)));
    toggle.appendChild(make(doc, "span", "ss-name", stepLabel(step, t)));
    if (kind === "tool") {
      var badgeStatus = stepStatus(step);
      var badge = make(doc, "span", "ss-status", t("subagents.step." + badgeStatus));
      badge.setAttribute("data-status", badgeStatus);
      toggle.appendChild(badge);
    }
    var body = make(doc, "div", "ss-body" + (kind === "tool" && step.is_error === true ? " ss-error" : ""));
    body.id = id;
    setHidden(body, !expanded);
    if (kind === "tool") {
      body.appendChild(make(doc, "div", "ss-label", t("subagents.input")));
      body.appendChild(make(doc, "div", "ss-text ss-mono", text(step.input)));
      body.appendChild(make(doc, "div", "ss-label", t("subagents.result")));
      body.appendChild(make(doc, "div", "ss-text ss-mono", nonEmpty(step.result) || t("subagents.result_missing")));
    } else {
      body.appendChild(make(doc, "div", "ss-text", text(step.text)));
    }
    if (step.truncated === true) body.appendChild(make(doc, "div", "ss-truncated", t("subagents.truncated")));
    toggle.addEventListener("click", function (event) {
      if (event && typeof event.stopPropagation === "function") event.stopPropagation();
      var open = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      setHidden(body, !open);
      memory.steps[key] = open;
    });
    card.appendChild(toggle);
    card.appendChild(body);
    return card;
  }

  /* One row of the list: a >= 44px button naming one subagent. */
  function renderRow(row, doc, t) {
    var status = nonEmpty(row.status) || "";
    var button = make(doc, "button", "ss-row");
    button.type = "button";
    button.setAttribute("role", "listitem");
    button.setAttribute("data-agent-id", row.agent_id);
    button.appendChild(make(doc, "span", "ss-name", nonEmpty(row.description) || row.agent_id));
    var meta = [];
    if (nonEmpty(row.started_at)) meta.push(row.started_at);
    meta.push(row.agent_id);
    button.appendChild(make(doc, "span", "ss-meta", meta.join(" · ")));
    var badge = make(doc, "span", "ss-status", statusLabel(row.status, t));
    badge.setAttribute("data-status", status);
    button.appendChild(badge);
    return button;
  }

  function errorText(error, t) {
    if (!error) return t("subagents.error");
    if (error.kind === "no_pane") return t("subagents.no_pane");
    if (error.kind === "http" && error.status === 404) return t("subagents.not_found");
    return t("subagents.error");
  }

  /* ---- the paint ------------------------------------------------------- */

  /* view: the sheet's elements by name (see create()). state: a controller
   * snapshot. opts.memory: the expansion memory of the current open. Pure:
   * the same state paints the same tree, and nothing here is read back. */
  function render(view, state, opts) {
    var o = opts || {};
    var doc = o.document || (typeof document !== "undefined" ? document : null);
    var t = typeof o.t === "function" ? o.t : defaultT;
    if (!view || !state) return;
    var memory = o.memory || {};
    memory.steps = memory.steps || {};
    var detail = !!state.agentId;
    var payload = detail ? state.payload : null;

    view.title.textContent = detail ? (state.label || t("subagents.title")) : t("subagents.list_title");
    var status = state.status;
    view.status.textContent = status ? statusLabel(status, t) : "";
    if (status) view.status.setAttribute("data-status", status);
    else view.status.removeAttribute("data-status");
    show(view.back, detail && state.fromList);

    var message = "";
    var retryable = false;
    if (state.phase === "error") {
      message = errorText(state.error, t);
      retryable = !state.error || state.error.kind !== "no_pane";
    } else if (state.phase === "empty") {
      message = t("subagents.empty");
    } else if (state.phase === "loading" && !payload && !state.rows) {
      message = t("subagents.loading");
    }
    view.message.textContent = message;
    show(view.message, message !== "");
    show(view.retry, retryable);

    show(view.list, state.phase === "list");
    view.list.setAttribute("aria-busy", (!detail && state.phase === "loading") ? "true" : "false");
    view.list.textContent = "";
    if (state.phase === "list" && state.rows) {
      for (var r = 0; r < state.rows.length; r++) view.list.appendChild(renderRow(state.rows[r], doc, t));
    }

    show(view.promptToggle, !!payload);
    show(view.prompt, !!payload);
    show(view.steps, !!payload);
    show(view.report, !!payload);
    show(view.notice, !!payload);
    if (!payload) {
      /* Nothing of any subagent stays in the markup: hidden AND empty. */
      view.prompt.textContent = "";
      view.steps.textContent = "";
      view.reportText.textContent = "";
      view.notice.textContent = "";
      return;
    }

    memory.prompt = !!memory.prompt;
    view.promptToggle.setAttribute("aria-expanded", memory.prompt ? "true" : "false");
    setHidden(view.prompt, !memory.prompt);
    var prompt = text(payload.prompt);
    if (payload.prompt_truncated === true) prompt += (prompt ? "\n" : "") + t("subagents.truncated");
    view.prompt.textContent = prompt;

    view.steps.textContent = "";
    var steps = Array.isArray(payload.steps) ? payload.steps : [];
    for (var i = 0; i < steps.length; i++) {
      var node = renderStep(steps[i], doc, t, memory);
      if (node) view.steps.appendChild(node);
    }

    var report = nonEmpty(payload.report);
    var reportText = report || t("subagents.no_report");
    if (payload.report_truncated === true) reportText += "\n" + t("subagents.truncated");
    view.reportText.textContent = reportText;
    view.report.classList.toggle("ss-empty", !report);

    var notes = [];
    if (payload.steps_truncated === true) notes.push(t("subagents.steps_truncated", { n: steps.length }));
    view.notice.textContent = notes.join(" ");
    show(view.notice, notes.length > 0);
  }

  /* ---- the sheet ------------------------------------------------------- */

  var ELEMENTS = [
    "backdrop", "sheet", "title", "status", "close", "back", "body", "message", "retry",
    "list", "prompt-toggle", "prompt", "steps", "report", "report-text", "notice"
  ];

  function kebab(name) {
    return name.replace(/[A-Z]/g, function (c) { return "-" + c.toLowerCase(); });
  }

  /* deps: document, t, http (the app's readFetch), paneOf. Returns null when
   * the markup or the module's own controller are not on the page. */
  function create(deps) {
    var d = deps || {};
    var doc = d.document || (typeof document !== "undefined" ? document : null);
    if (!doc || typeof d.http !== "function" || typeof d.paneOf !== "function") return null;
    var view = {};
    for (var i = 0; i < ELEMENTS.length; i++) {
      var name = ELEMENTS[i];
      var key = name.replace(/-([a-z])/g, function (_, c) { return c.toUpperCase(); });
      view[key] = doc.getElementById("subagents-" + name);
    }
    if (!view.sheet || !view.backdrop) return null;
    var t = typeof d.t === "function" ? d.t : defaultT;
    var memory = null;
    var trigger = null;

    function focusSafely(node) {
      try { node.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
    }

    function paint(state) {
      if (!state) {
        /* Closed = empty: nothing of any pane stays in the markup. */
        render(view, { phase: "empty", agentId: null, status: null }, { t: t, document: doc, memory: {} });
        view.title.textContent = "";
        view.message.textContent = "";
        show(view.message, false);
        show(view.retry, false);
        view.backdrop.classList.remove("open");
        view.sheet.classList.remove("open");
        view.sheet.setAttribute("inert", "");
        memory = null;
        var back = trigger;
        trigger = null;
        if (back) focusSafely(back);
        return;
      }
      if (!memory) memory = { prompt: false, steps: {} };
      if (!view.sheet.classList.contains("open")) {
        view.backdrop.classList.add("open");
        view.sheet.classList.add("open");
        view.sheet.removeAttribute("inert");
        focusSafely(view.close);
      }
      render(view, state, { t: t, document: doc, memory: memory });
    }

    var controller = createController({
      http: d.http,
      paneOf: d.paneOf,
      setInterval: d.setInterval,
      clearInterval: d.clearInterval,
      onChange: paint
    });

    /* The prompt disclosure: its expansion lives in the sheet's memory so a
     * poll re-render keeps it as the operator left it. */
    if (view.promptToggle) view.promptToggle.addEventListener("click", function () {
      memory = memory || { prompt: false, steps: {} };
      memory.prompt = !memory.prompt;
      view.promptToggle.setAttribute("aria-expanded", memory.prompt ? "true" : "false");
      setHidden(view.prompt, !memory.prompt);
    });
    if (view.close) view.close.addEventListener("click", function () { controller.close(); });
    view.backdrop.addEventListener("click", function () { controller.close(); });
    if (view.back) view.back.addEventListener("click", function () { controller.back(); });
    if (view.retry) view.retry.addEventListener("click", function () { controller.refresh(); });
    view.list.addEventListener("click", function (event) {
      var node = event.target;
      if (!node || typeof node.closest !== "function") return;
      var row = node.closest("button.ss-row");
      if (!row || !view.list.contains(row)) return;
      var name = row.querySelector(".ss-name");
      controller.pick(row.getAttribute("data-agent-id") || "", name ? name.textContent : null);
    });
    doc.addEventListener("keydown", function (event) {
      if (event.key !== "Escape" || !controller.isOpen()) return;
      controller.close();
      if (typeof event.stopPropagation === "function") event.stopPropagation();
    });

    return {
      /* agentId: the card's data-agent-id (null reads the pane's list);
       * from: the element to hand focus back to on close. */
      open: function (agentId, from) {
        var ok = controller.open({ agentId: agentId });
        trigger = ok ? (from || null) : null;
        return ok;
      },
      close: controller.close,
      paneChanged: controller.paneChanged,
      isOpen: controller.isOpen,
      controller: controller
    };
  }

  var api = {
    POLL_MS: POLL_MS,
    detailUrl: detailUrl,
    listUrl: listUrl,
    isRunning: isRunning,
    shouldPoll: shouldPoll,
    stepKey: stepKey,
    stepStatus: stepStatus,
    stepLabel: stepLabel,
    statusLabel: statusLabel,
    createController: createController,
    decorate: decorate,
    render: render,
    create: create
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { SubagentSheet: api };
  }
  root.SubagentSheet = api;
})(typeof window !== "undefined" ? window : globalThis);
