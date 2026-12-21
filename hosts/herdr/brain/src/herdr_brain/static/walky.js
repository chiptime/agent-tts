/* WalkyUI (P132-03) — the operator's window into one pane's Walky messages.
 *
 * Walky is the agent <-> operator message service. This module owns the
 * header button + held/queued badge, the #walky-sheet message log, the
 * live composer and the two hold exits (Cancelar / Descartar). It has
 * two halves, like the other PWA modules:
 *
 *  - PURE helpers (no DOM, exported for tests/js): what the badge counts,
 *    who may cancel or drop a message, how a ledger state reads, how an
 *    outcome speaks, how a log is ordered.
 *  - create(deps): the DOM wiring. app.js injects the authenticated
 *    fetch seams (readFetch for the log, writeFetch for the writes), the
 *    translator and the toast; nothing here touches the network on its
 *    own, and NOTHING runs at boot: the first request happens when the
 *    operator opens the sheet.
 *
 * Invariants worth knowing before editing:
 *  - The log is read with GET /msg/pane (non-mutating) and NEVER with the
 *    agent's consuming inbox route, which marks messages read.
 *  - Every byte that came from a message (body, sender, reason) is
 *    painted with textContent. This file contains no HTML-parsing sink.
 *  - Every asynchronous answer is checked against the epoch it was
 *    issued in: a pane switch bumps the epoch, so a late answer for the
 *    previous pane can never paint into the new pane's list, badge or
 *    composer.
 */
(function (global) {
  "use strict";

  var LIMIT = 50;
  var BODY_MAX = 4000;
  var REASON_MAX = 120;
  var BADGE_MAX = 99;
  var KNOWN_STATES = {
    typed: true, queued: true, held: true, waiting_in_inbox: true,
    refused: true, uncertain: true, canceled: true,
  };
  var OUTCOME_KEYS = {
    typed: "msg.delivered",
    queued: "msg.queued",
    held: "msg.held",
    waiting_in_inbox: "msg.inbox",
  };

  /* ---- pure helpers ----------------------------------------------------- */

  function isPending(message) {
    return !!message && (message.state === "held" || message.state === "queued");
  }

  /* held + queued messages addressed TO this pane: what is still on its
   * way to the agent. The pane's own outgoing sends never count. */
  function pendingCount(messages, pane) {
    if (!Array.isArray(messages) || !pane) return 0;
    var count = 0;
    for (var i = 0; i < messages.length; i++) {
      var m = messages[i];
      if (isPending(m) && m.to_pane === pane) count += 1;
    }
    return count;
  }

  /* Cancelar: only the operator's own message, only while it is still
   * held or queued. The server stays the authority on ownership. */
  function canCancel(message) {
    return !!message && message.from_kind === "operator" && isPending(message);
  }

  /* Descartar: any HELD message that targets this pane. */
  function canDrop(message, pane) {
    return !!message && !!pane && message.state === "held" && message.to_pane === pane;
  }

  function sortNewestFirst(messages) {
    var list = Array.isArray(messages) ? messages : [];
    return list
      .map(function (m, index) { return { m: m, index: index }; })
      .sort(function (a, b) {
        var ca = Number(a.m && a.m.created) || 0;
        var cb = Number(b.m && b.m.created) || 0;
        return cb - ca || a.index - b.index;
      })
      .map(function (entry) { return entry.m; });
  }

  function stateKey(state) {
    return typeof state === "string" && Object.prototype.hasOwnProperty.call(KNOWN_STATES, state)
      ? "walky.state_" + state
      : "walky.state_unknown";
  }

  function relativeTime(created, now, t) {
    var at = Number(created);
    var clock = Number(now);
    if (created === null || created === undefined || !isFinite(at) || !isFinite(clock)) return "";
    var diff = Math.max(0, clock - at);
    if (diff < 60) return t("walky.ago_now");
    if (diff < 3600) return t("walky.ago_min", { n: Math.floor(diff / 60) });
    if (diff < 86400) return t("walky.ago_h", { n: Math.floor(diff / 3600) });
    return t("walky.ago_d", { n: Math.floor(diff / 86400) });
  }

  /* One honest line for what POST /msg/send answered. A refusal states
   * its reason; an unknown state is named, never reported as success. */
  function outcomeLine(message, t) {
    var state = message && message.state;
    if (state === "refused" && message.reason) return t("msg.refused", { reason: message.reason });
    if (typeof state === "string" && Object.prototype.hasOwnProperty.call(OUTCOME_KEYS, state)) {
      return t(OUTCOME_KEYS[state]);
    }
    if (typeof state === "string" && Object.prototype.hasOwnProperty.call(KNOWN_STATES, state)) {
      return t("msg.generic", { state: String(t(stateKey(state))).toLowerCase() });
    }
    return t("msg.generic", { state: state || t("msg.state_fallback") });
  }

  function truncateReason(reason) {
    if (typeof reason !== "string" || !reason) return "";
    return reason.length > REASON_MAX ? reason.slice(0, REASON_MAX) + "\u2026" : reason;
  }

  /* The walky address pins the pane AND the agent session: a replaced
   * agent refuses the message instead of a stranger receiving it. */
  function buildAddress(target) {
    if (!target || !target.pane || !target.session) return null;
    return target.pane + "#" + target.session;
  }

  function directionOf(message, pane) {
    if (message && message.from_kind === "operator") return "operator";
    if (message && pane && message.from_key === pane && message.to_pane !== pane) return "out";
    return "in";
  }

  /* A hold exit answered with the message's new state; remember it per
   * id so a read that was already in flight when the operator acted
   * cannot paint the pre-action state back. A patch only applies while
   * the server row still looks pending: once the server moved on to
   * anything else, the server wins. Returns a new list. */
  function applyPatches(messages, patches) {
    var list = Array.isArray(messages) ? messages : [];
    if (!patches) return list.slice();
    return list.map(function (m) {
      var patch = m && patches[m.id];
      if (!patch || !isPending(m)) return m;
      return Object.assign({}, m, { state: patch.state, reason: patch.reason });
    });
  }

  /* ---- broadcast pure helpers (P132-05) -------------------------------- */

  function isUnreachableWhoRow(row) {
    if (!row || typeof row !== "object") return true;
    var addr = typeof row.address === "string" ? row.address.trim() : "";
    return !addr || addr === "-" || row.status === "unreachable";
  }

  function whoHostOf(row) {
    var addr = row && typeof row.address === "string" ? row.address.trim() : "";
    var slash = addr.indexOf("/");
    if (slash > 0) return addr.slice(0, slash);
    return null;
  }

  function unreachableLabelOf(row) {
    var host = whoHostOf(row);
    if (host) return host;
    if (row && typeof row.label === "string" && row.label.trim()) return row.label.trim();
    return "unreachable";
  }

  function parseWho(rows) {
    var list = Array.isArray(rows) ? rows : [];
    var reachable = [];
    var hostSeen = {};
    var hosts = [];
    var hasLocal = false;
    var unreachSeen = {};
    var unreachable = [];

    for (var i = 0; i < list.length; i++) {
      var row = list[i];
      if (!row || typeof row !== "object") continue;
      if (isUnreachableWhoRow(row)) {
        var label = unreachableLabelOf(row);
        if (!Object.prototype.hasOwnProperty.call(unreachSeen, label)) {
          unreachSeen[label] = true;
          unreachable.push(label);
        }
        continue;
      }
      var host = whoHostOf(row);
      if (host) {
        if (!Object.prototype.hasOwnProperty.call(hostSeen, host)) {
          hostSeen[host] = true;
          hosts.push(host);
        }
      } else {
        hasLocal = true;
      }
      reachable.push({ row: row, host: host });
    }
    return {
      reachable: reachable,
      hosts: hosts,
      hasLocal: hasLocal,
      unreachable: unreachable,
    };
  }

  function broadcastSummary(rows, target) {
    var parsed = parseWho(rows);
    var scope = typeof target === "string" && target.trim() ? target.trim() : "all";
    var matching = scope === "all"
      ? parsed.reachable
      : parsed.reachable.filter(function (entry) { return entry.host === scope; });
    var machines = 0;
    var seenHosts = {};
    var countedLocal = false;
    for (var i = 0; i < matching.length; i++) {
      var h = matching[i].host;
      if (h) {
        if (!Object.prototype.hasOwnProperty.call(seenHosts, h)) {
          seenHosts[h] = true;
          machines += 1;
        }
      } else if (!countedLocal) {
        countedLocal = true;
        machines += 1;
      }
    }
    var unreachable = scope === "all"
      ? parsed.unreachable
      : parsed.unreachable.filter(function (label) {
        return label === scope || label.indexOf("[" + scope + "]") === 0;
      });
    return {
      target: scope,
      agents: matching.length,
      machines: machines,
      unreachable: unreachable,
    };
  }

  function broadcastAgentsLabel(count, t) {
    return count === 1 ? t("walky.bcast_agent_one") : t("walky.bcast_agent_many", { n: count });
  }

  function broadcastMachinesLabel(count, t) {
    return count === 1 ? t("walky.bcast_machine_one") : t("walky.bcast_machine_many", { n: count });
  }

  function broadcastCountQuestion(summary, t) {
    var agents = summary ? Number(summary.agents) || 0 : 0;
    var machines = summary ? Number(summary.machines) || 0 : 0;
    return t("walky.bcast_confirm_question", {
      agents: broadcastAgentsLabel(agents, t),
      machines: broadcastMachinesLabel(machines, t),
    });
  }

  function broadcastCanSend(text, agentCount) {
    var body = typeof text === "string" ? text.trim() : "";
    return body.length > 0 && body.length <= BODY_MAX && (Number(agentCount) || 0) > 0;
  }

  /* ---- DOM wiring ------------------------------------------------------- */

  function create(deps) {
    deps = deps || {};
    var doc = deps.doc;
    var readFetch = deps.readFetch;
    var writeFetch = deps.writeFetch;
    var t = deps.t || function (key) { return key; };
    var toast = deps.toast || function () {};
    var hist = deps.history || (typeof history !== "undefined" ? history : null);
    var clock = deps.now || function () { return Date.now() / 1000; };
    if (!doc || !readFetch || !writeFetch) return null;

    var el = {
      btn: doc.getElementById("walky-btn"),
      badge: doc.getElementById("walky-badge"),
      sheet: doc.getElementById("walky-sheet"),
      backdrop: doc.getElementById("walky-backdrop"),
      close: doc.getElementById("walky-close"),
      list: doc.getElementById("walky-list"),
      strip: doc.getElementById("walky-strip"),
      form: doc.getElementById("walky-form"),
      input: doc.getElementById("walky-input"),
      send: doc.getElementById("walky-send"),
    };
    for (var name in el) {
      if (Object.prototype.hasOwnProperty.call(el, name) && !el[name]) return null;
    }

    var target = null;       // { pane, session } of the viewed live agent
    var epoch = 0;           // bumped on every pane change
    var listSeq = 0;         // bumped on every log read (newest wins)
    var messages = [];
    var loaded = false;
    var listError = "";
    var patches = {};
    var busy = {};
    var sending = false;
    var opened = false;
    var stripText = "";
    var stripKind = "";

    /* ---- broadcast sheet wiring (P132-05) ---------------------------- */

    var bc = {
      openBtn: doc.getElementById("walky-bcast-open"),
      backdrop: doc.getElementById("walky-broadcast-backdrop"),
      sheet: doc.getElementById("walky-broadcast"),
      closeBtn: doc.getElementById("walky-bcast-close"),
      targetSel: doc.getElementById("walky-bcast-target"),
      scope: doc.getElementById("walky-bcast-scope"),
      error: doc.getElementById("walky-bcast-error"),
      compose: doc.getElementById("walky-bcast-compose"),
      input: doc.getElementById("walky-bcast-input"),
      counter: doc.getElementById("walky-bcast-counter"),
      nextBtn: doc.getElementById("walky-bcast-next"),
      confirm: doc.getElementById("walky-bcast-confirm"),
      question: doc.getElementById("walky-bcast-question"),
      backBtn: doc.getElementById("walky-bcast-back"),
      sendBtn: doc.getElementById("walky-bcast-send"),
      receipts: doc.getElementById("walky-bcast-receipts"),
      receiptsSummary: doc.getElementById("walky-bcast-receipts-summary"),
      unreachable: doc.getElementById("walky-bcast-unreachable"),
      receiptsList: doc.getElementById("walky-bcast-receipts-list"),
      newBtn: doc.getElementById("walky-bcast-new"),
    };
    var hasBroadcast = true;
    for (var bname in bc) {
      if (Object.prototype.hasOwnProperty.call(bc, bname) && !bc[bname]) {
        hasBroadcast = false;
        break;
      }
    }
    var bcastOpened = false;
    var bcastStep = "compose"; // "compose" | "confirm" | "receipts"
    var bcastOpenEpoch = 0;
    var bcastWhoSeq = 0;
    var bcastWhoLoaded = false;
    var bcastWhoError = "";
    var bcastWhoRows = [];
    var bcastTarget = "all";
    var bcastSending = false;
    var bcastError = "";
    var bcastLastResult = null;

    function currentPane() { return target ? target.pane : null; }

    /* ---- responses -------------------------------------------------- */

    function parseBody(resp) {
      return resp.json().then(function (body) { return body; }, function () { return null; });
    }

    function detailOf(resp, body) {
      return body && typeof body.detail === "string" ? body.detail : "error " + resp.status;
    }

    function jsonPost(url, payload) {
      return writeFetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }

    /* ---- painting --------------------------------------------------- */

    function paintBadge() {
      var count = pendingCount(messages, currentPane());
      el.badge.textContent = count > 0 ? (count > BADGE_MAX ? BADGE_MAX + "+" : String(count)) : "";
      el.badge.classList.toggle("hidden", count === 0);
      el.btn.setAttribute(
        "aria-label",
        count > 0 ? t("walky.btn_aria_pending", { n: count }) : t("walky.btn_aria")
      );
      return count;
    }

    function paintStrip() {
      var text = stripText;
      var kind = stripKind;
      if (!text) {
        var pending = pendingCount(messages, currentPane());
        if (pending > 0) {
          text = t("walky.strip_pending", { n: pending });
          kind = "note";
        }
      }
      el.strip.textContent = text;
      el.strip.classList.toggle("hidden", !text);
      el.strip.classList.toggle("walky-strip-err", kind === "err");
    }

    function note(text, extra) {
      var node = doc.createElement("div");
      node.className = "walky-note" + (extra ? " " + extra : "");
      node.textContent = text;
      return node;
    }

    function span(className, text) {
      var node = doc.createElement("span");
      node.className = className;
      node.textContent = text;
      return node;
    }

    function actionButton(className, label, title, message) {
      var button = doc.createElement("button");
      button.type = "button";
      button.className = className;
      button.textContent = label;
      button.setAttribute("title", title);
      button.setAttribute("data-id", message.id);
      if (busy[message.id]) button.disabled = true;
      return button;
    }

    function rowNode(message) {
      var pane = currentPane();
      var dir = directionOf(message, pane);
      var row = doc.createElement("div");
      row.className = "walky-row";
      row.setAttribute("role", "listitem");
      row.setAttribute("tabindex", "-1");
      row.setAttribute("data-id", String(message.id));
      row.setAttribute("data-dir", dir);
      row.setAttribute("data-state", String(message.state || ""));

      var meta = doc.createElement("div");
      meta.className = "walky-meta";
      meta.appendChild(span("walky-dir", t("walky.dir_" + dir)));
      if (dir !== "operator") {
        meta.appendChild(span(
          "walky-from",
          String(message.from_label || message.from_key || t("walky.unknown_sender"))
        ));
      }
      if (dir === "out" && message.to_pane) {
        meta.appendChild(span("walky-to", t("walky.to_pane", { pane: message.to_pane })));
      }
      var when = relativeTime(message.created, clock(), t);
      if (when) meta.appendChild(span("walky-time", when));
      meta.appendChild(span("walky-state", t(stateKey(message.state))));
      row.appendChild(meta);

      var body = doc.createElement("div");
      body.className = "walky-body";
      body.textContent = String(message.body == null ? "" : message.body);
      row.appendChild(body);

      var reason = truncateReason(message.reason);
      if (reason) {
        var why = span("walky-reason", reason);
        if (message.reason !== reason) why.setAttribute("title", String(message.reason));
        row.appendChild(why);
      }

      var allowCancel = canCancel(message);
      var allowDrop = canDrop(message, pane);
      if (allowCancel || allowDrop) {
        var actions = doc.createElement("div");
        actions.className = "walky-actions";
        if (allowCancel) {
          actions.appendChild(actionButton(
            "walky-cancel", t("walky.cancel"), t("walky.cancel_title"), message));
        }
        if (allowDrop) {
          actions.appendChild(actionButton(
            "walky-drop", t("walky.drop"), t("walky.drop_title"), message));
        }
        row.appendChild(actions);
      }
      return row;
    }

    function render() {
      var top = el.list.scrollTop;
      while (el.list.firstChild) el.list.removeChild(el.list.firstChild);
      if (listError) el.list.appendChild(note(listError, "walky-error"));
      if (!loaded && !listError) {
        el.list.appendChild(note(t("walky.loading")));
      } else if (loaded && messages.length === 0 && !listError) {
        el.list.appendChild(note(t("walky.empty")));
      }
      var sorted = sortNewestFirst(messages);
      for (var i = 0; i < sorted.length; i++) el.list.appendChild(rowNode(sorted[i]));
      el.list.scrollTop = top;
      paintBadge();
      paintStrip();
    }

    function focusRow(id) {
      if (!opened) return;
      var active = doc.activeElement;
      if (active && active !== doc.body && !el.list.contains(active)) return;
      var rows = el.list.children;
      for (var i = 0; i < rows.length; i++) {
        if (rows[i].getAttribute("data-id") === String(id)) {
          try { rows[i].focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
          return;
        }
      }
    }

    /* A transient outcome: strip (persists while the sheet stays open)
     * plus the shared toast. A stale answer (the pane changed meanwhile)
     * only toasts: it must not repaint the new pane's surfaces. */
    function say(text, kind, durationMs, stale) {
      if (!stale) {
        stripText = text;
        stripKind = kind;
        paintStrip();
      }
      toast(text, durationMs);
    }

    /* ---- the log ---------------------------------------------------- */

    function load() {
      if (!target) return Promise.resolve();
      var ticket = { epoch: epoch, seq: ++listSeq };
      var url = "/msg/pane?pane_id=" + encodeURIComponent(target.pane) + "&limit=" + LIMIT;
      function current() { return ticket.epoch === epoch && ticket.seq === listSeq; }
      return readFetch(url)
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          if (!current()) return;
          if (!res.resp.ok) {
            listError = t("walky.load_fail", { detail: detailOf(res.resp, res.body) });
          } else {
            listError = "";
            loaded = true;
            messages = applyPatches(
              Array.isArray(res.body && res.body.messages) ? res.body.messages : [],
              patches
            );
          }
          render();
        }, function () {
          if (!current()) return;
          listError = t("walky.load_fail_offline");
          render();
        });
    }

    /* ---- hold exits ------------------------------------------------- */

    function act(kind, id) {
      if (!target || busy[id]) return;
      var pane = target.pane;
      var issued = epoch;
      var message = null;
      for (var i = 0; i < messages.length; i++) if (String(messages[i].id) === String(id)) message = messages[i];
      if (!message) return;
      var allowed = kind === "cancel" ? canCancel(message) : canDrop(message, pane);
      if (!allowed) return;
      busy[id] = true;
      render();
      var request = kind === "cancel"
        ? jsonPost("/msg/cancel", { id: message.id })
        : jsonPost("/msg/drop", { pane_id: pane, id: message.id });
      request
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          var stale = issued !== epoch;
          if (!stale) delete busy[id];
          if (!res.resp.ok) {
            say(t("walky.action_fail", { detail: detailOf(res.resp, res.body) }), "err", 6000, stale);
          } else if (res.body && typeof res.body.state === "string") {
            var state = res.body.state;
            var reason = typeof res.body.reason === "string" ? res.body.reason : "";
            if (!stale) {
              patches[id] = { state: state, reason: reason };
              messages = messages.map(function (m) {
                return String(m.id) === String(id) ? Object.assign({}, m, { state: state, reason: reason }) : m;
              });
            }
            say(t("walky.row_now", { state: t(stateKey(state)) }), "ok", 5000, stale);
          } else {
            say(t("walky.action_fail", { detail: "error" }), "err", 6000, stale);
            if (!stale) load();
          }
          if (!stale) { render(); focusRow(id); }
        }, function () {
          var stale = issued !== epoch;
          if (!stale) delete busy[id];
          say(t("walky.action_fail_offline"), "err", 6000, stale);
          if (!stale) { render(); focusRow(id); }
        });
    }

    el.list.addEventListener("click", function (event) {
      var node = event.target;
      if (!node || !node.closest) return;
      var cancel = node.closest("button.walky-cancel");
      if (cancel) { act("cancel", cancel.getAttribute("data-id")); return; }
      var drop = node.closest("button.walky-drop");
      if (drop) act("drop", drop.getAttribute("data-id"));
    });

    /* ---- composer --------------------------------------------------- */

    function submit() {
      var address = buildAddress(target);
      if (!address || sending) return;
      var raw = el.input.value;
      var text = raw.trim();
      if (!text || text.length > BODY_MAX) return;
      var issued = epoch;
      sending = true;
      el.send.disabled = true;
      jsonPost("/msg/send", { address: address, body: text })
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          var stale = issued !== epoch;
          if (!stale) { sending = false; el.send.disabled = false; }
          if (!res.resp.ok) {
            say(t("msg.fail", { detail: detailOf(res.resp, res.body) }), "err", 6000, stale);
            return;
          }
          var answer = res.body || {};
          var refused = answer.state === "refused";
          say(outcomeLine(answer, t), refused ? "err" : "ok", 5000, stale);
          if (stale) return;
          if (!refused && el.input.value === raw) el.input.value = "";
          load();
        }, function () {
          var stale = issued !== epoch;
          if (!stale) { sending = false; el.send.disabled = false; }
          say(t("msg.fail_offline"), "err", 6000, stale);
        });
    }

    el.form.addEventListener("submit", function (event) {
      event.preventDefault();
      submit();
    });
    el.input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        submit();
      }
    });

    /* ---- sheet open/close ------------------------------------------- */

    function setSheet(open) {
      el.backdrop.classList.toggle("open", open);
      el.sheet.classList.toggle("open", open);
      if (open) el.sheet.removeAttribute("inert");
      else el.sheet.setAttribute("inert", "");
    }

    function focusSafely(node) {
      try { node.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
    }

    function open() {
      if (opened || !target) return;
      opened = true;
      stripText = "";
      stripKind = "";
      setSheet(true);
      render();
      try { if (hist) hist.pushState({ herdrWalkySheet: true }, ""); } catch (err) { /* non-http */ }
      focusSafely(el.close);
      load();
    }

    function close() {
      if (!opened) return;
      opened = false;
      setSheet(false);
      if (hist && hist.state && hist.state.herdrWalkySheet) hist.back();  // pop our entry; popstate no-ops
      focusSafely(el.btn);
    }

    /* Android back already popped our history entry. */
    function closeFromHistory() {
      if (!opened) return;
      opened = false;
      setSheet(false);
      focusSafely(el.btn);
    }

    el.btn.addEventListener("click", open);
    el.close.addEventListener("click", close);
    el.backdrop.addEventListener("click", close);
    el.sheet.addEventListener("keydown", function (event) {
      if (event.key !== "Tab") return;
      var nodes = el.sheet.querySelectorAll("button:not([disabled]), textarea:not([disabled])");
      if (!nodes.length) return;
      var first = nodes[0];
      var last = nodes[nodes.length - 1];
      if (event.shiftKey && doc.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && doc.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });

    /* ---- the viewed pane -------------------------------------------- */

    /* app.js calls this on every poll with the viewed pane + session (or
     * null). Only a CHANGE of pane does anything: the epoch bump orphans
     * every in-flight answer, and the previous pane's log, badge, strip
     * and draft are dropped (the draft was written for another agent). */
    function setTarget(next) {
      var pane = next && next.pane ? next.pane : null;
      var session = next && next.session ? next.session : null;
      var before = currentPane();
      target = pane && session ? { pane: pane, session: session } : null;
      el.btn.classList.toggle("hidden", !target);
      if (currentPane() === before) return;
      epoch += 1;
      listSeq += 1;
      messages = [];
      loaded = false;
      listError = "";
      patches = {};
      busy = {};
      sending = false;
      stripText = "";
      stripKind = "";
      el.send.disabled = false;
      el.input.value = "";
      if (opened) {
        opened = false;
        setSheet(false);
        if (hist && hist.state && hist.state.herdrWalkySheet) hist.back();
      }
      if (bcastOpened && hasBroadcast) {
        bcastOpened = false;
        bcastOpenEpoch += 1;
        bcastWhoSeq += 1;
        setBroadcastSheet(false);
      }
      render();
    }

    /* ---- broadcast sheet methods (P132-05) --------------------------- */

    function setBroadcastSheet(open) {
      if (!hasBroadcast) return;
      bc.backdrop.classList.toggle("open", open);
      bc.sheet.classList.toggle("open", open);
      if (open) bc.sheet.removeAttribute("inert");
      else bc.sheet.setAttribute("inert", "");
    }

    function renderBroadcastTargets() {
      if (!hasBroadcast) return;
      var parsed = parseWho(bcastWhoRows);
      var available = ["all"];
      for (var i = 0; i < parsed.hosts.length; i++) available.push(parsed.hosts[i]);
      if (available.indexOf(bcastTarget) === -1) bcastTarget = "all";
      while (bc.targetSel.firstChild) bc.targetSel.removeChild(bc.targetSel.firstChild);
      for (var j = 0; j < available.length; j++) {
        var val = available[j];
        var opt = doc.createElement("option");
        opt.value = val;
        opt.textContent = val === "all" ? t("walky.bcast_target_all") : val;
        if (val === bcastTarget) opt.selected = true;
        bc.targetSel.appendChild(opt);
      }
      bc.targetSel.value = bcastTarget;
      bc.targetSel.disabled = bcastStep !== "compose" || !bcastWhoLoaded;
    }

    function renderBroadcastScope() {
      if (!hasBroadcast) return;
      bc.scope.classList.toggle("walky-bcast-scope-err", !!bcastWhoError);
      if (bcastWhoError) {
        bc.scope.textContent = bcastWhoError;
        return;
      }
      if (!bcastWhoLoaded) {
        bc.scope.textContent = t("walky.bcast_scope_loading");
        return;
      }
      var summary = broadcastSummary(bcastWhoRows, bcastTarget);
      if (summary.agents === 0) {
        var emptyText = t("walky.bcast_scope_empty");
        if (summary.unreachable.length > 0) {
          emptyText = t("walky.bcast_scope_unreachable", {
            scope: emptyText,
            n: summary.unreachable.length,
          });
        }
        bc.scope.textContent = emptyText;
        return;
      }
      var text = t("walky.bcast_scope_count", {
        agents: broadcastAgentsLabel(summary.agents, t),
        machines: broadcastMachinesLabel(summary.machines, t),
      });
      if (summary.unreachable.length > 0) {
        text = t("walky.bcast_scope_unreachable", {
          scope: text,
          n: summary.unreachable.length,
        });
      }
      bc.scope.textContent = text;
    }

    function renderBroadcastReceipts() {
      if (!hasBroadcast) return;
      var result = bcastLastResult;
      while (bc.receiptsList.firstChild) bc.receiptsList.removeChild(bc.receiptsList.firstChild);
      if (!result) {
        bc.receiptsSummary.textContent = "";
        bc.unreachable.textContent = "";
        bc.unreachable.classList.add("hidden");
        return;
      }
      bc.receiptsSummary.textContent = t("walky.bcast_receipts_summary", {
        sent: Number(result.sent) || 0,
        delivered: Number(result.delivered) || 0,
        held: Number(result.held) || 0,
        refused: Number(result.refused) || 0,
      });
      var unreach = Array.isArray(result.unreachable) ? result.unreachable : [];
      if (unreach.length > 0) {
        bc.unreachable.textContent = t("walky.bcast_unreachable_notice", {
          hosts: unreach.map(String).join(", "),
        });
        bc.unreachable.classList.remove("hidden");
      } else {
        bc.unreachable.textContent = "";
        bc.unreachable.classList.add("hidden");
      }
      var list = Array.isArray(result.receipts) ? result.receipts : [];
      if (!list.length) {
        bc.receiptsList.appendChild(note(t("walky.bcast_receipts_empty")));
        return;
      }
      for (var i = 0; i < list.length; i++) {
        var entry = list[i] || {};
        var item = doc.createElement("div");
        item.className = "walky-bcast-receipt";
        item.setAttribute("role", "listitem");
        item.setAttribute("data-state", String(entry.state || ""));

        var meta = doc.createElement("div");
        meta.className = "walky-bcast-receipt-meta";
        meta.appendChild(span("walky-bcast-receipt-addr", String(entry.address || "")));
        if (entry.host) {
          meta.appendChild(span("walky-bcast-receipt-host", String(entry.host)));
        }
        meta.appendChild(span("walky-state", t(stateKey(entry.state))));
        item.appendChild(meta);

        var reason = truncateReason(entry.reason);
        if (reason) {
          var why = span("walky-bcast-receipt-reason", reason);
          if (entry.reason !== reason) why.setAttribute("title", String(entry.reason));
          item.appendChild(why);
        }
        bc.receiptsList.appendChild(item);
      }
    }

    function renderBroadcast() {
      if (!hasBroadcast) return;
      renderBroadcastTargets();
      renderBroadcastScope();

      bc.error.textContent = bcastError;
      bc.error.classList.toggle("hidden", !bcastError);

      var len = bc.input.value.length;
      bc.counter.textContent = t("walky.bcast_counter", { n: len, max: BODY_MAX });

      var summary = broadcastSummary(bcastWhoRows, bcastTarget);
      bc.nextBtn.disabled = !bcastWhoLoaded || !!bcastWhoError || !broadcastCanSend(bc.input.value, summary.agents);

      bc.compose.classList.toggle("hidden", bcastStep !== "compose");
      bc.confirm.classList.toggle("hidden", bcastStep !== "confirm");
      bc.receipts.classList.toggle("hidden", bcastStep !== "receipts");

      if (bcastStep === "confirm") {
        bc.question.textContent = broadcastCountQuestion(summary, t);
        bc.backBtn.disabled = bcastSending;
        bc.sendBtn.disabled = bcastSending;
        bc.sendBtn.textContent = bcastSending ? t("walky.bcast_sending") : t("common.send");
      } else {
        bc.sendBtn.textContent = t("common.send");
      }

      if (bcastStep === "receipts") {
        renderBroadcastReceipts();
      }
    }

    function loadWho() {
      if (!hasBroadcast) return Promise.resolve();
      var ticket = { openEpoch: bcastOpenEpoch, seq: ++bcastWhoSeq };
      bcastWhoLoaded = false;
      bcastWhoError = "";
      renderBroadcast();
      function current() { return ticket.openEpoch === bcastOpenEpoch && ticket.seq === bcastWhoSeq; }
      return readFetch("/msg/who")
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          if (!current()) return;
          if (!res.resp.ok) {
            bcastWhoLoaded = false;
            bcastWhoRows = [];
            bcastWhoError = t("walky.bcast_who_fail", { detail: detailOf(res.resp, res.body) });
          } else {
            bcastWhoLoaded = true;
            bcastWhoError = "";
            bcastWhoRows = Array.isArray(res.body && res.body.rows) ? res.body.rows : [];
          }
          renderBroadcast();
        }, function () {
          if (!current()) return;
          bcastWhoLoaded = false;
          bcastWhoRows = [];
          bcastWhoError = t("walky.bcast_who_fail_offline");
          renderBroadcast();
        });
    }

    function openBroadcast() {
      if (!hasBroadcast || bcastOpened) return;
      bcastOpened = true;
      bcastOpenEpoch += 1;
      bcastStep = "compose";
      bcastError = "";
      bcastLastResult = null;
      bcastSending = false;
      setBroadcastSheet(true);
      renderBroadcast();
      try { if (hist) hist.pushState({ herdrWalkyBroadcast: true }, ""); } catch (err) { /* non-http */ }
      focusSafely(bc.closeBtn);
      loadWho();
    }

    function closeBroadcast() {
      if (!hasBroadcast || !bcastOpened) return;
      bcastOpened = false;
      bcastOpenEpoch += 1;
      bcastWhoSeq += 1;
      setBroadcastSheet(false);
      if (hist && hist.state && hist.state.herdrWalkyBroadcast) hist.back();
      focusSafely(opened ? bc.openBtn : el.btn);
    }

    function closeBroadcastFromHistory() {
      if (!hasBroadcast || !bcastOpened) return;
      bcastOpened = false;
      bcastOpenEpoch += 1;
      bcastWhoSeq += 1;
      setBroadcastSheet(false);
      focusSafely(opened ? bc.openBtn : el.btn);
    }

    function enterBroadcastConfirm() {
      if (!hasBroadcast || !bcastOpened || bcastSending) return;
      var summary = broadcastSummary(bcastWhoRows, bcastTarget);
      if (!bcastWhoLoaded || bcastWhoError || !broadcastCanSend(bc.input.value, summary.agents)) return;
      bcastError = "";
      bcastStep = "confirm";
      renderBroadcast();
      focusSafely(bc.backBtn);
    }

    function backFromBroadcastConfirm() {
      if (!hasBroadcast || bcastSending) return;
      bcastStep = "compose";
      bcastError = "";
      renderBroadcast();
      focusSafely(bc.input);
    }

    function sendBroadcast() {
      if (!hasBroadcast || !bcastOpened || bcastStep !== "confirm" || bcastSending) return;
      var text = bc.input.value.trim();
      var summary = broadcastSummary(bcastWhoRows, bcastTarget);
      if (!broadcastCanSend(text, summary.agents)) return;
      var ticketEpoch = bcastOpenEpoch;
      bcastSending = true;
      bcastError = "";
      renderBroadcast();
      jsonPost("/msg/broadcast", { body: text, target: bcastTarget })
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          if (ticketEpoch !== bcastOpenEpoch) return;
          bcastSending = false;
          if (!res.resp.ok) {
            bcastError = t("walky.bcast_send_fail", { detail: detailOf(res.resp, res.body) });
            bcastStep = "compose";
            renderBroadcast();
            focusSafely(bc.input);
            return;
          }
          bcastError = "";
          bcastLastResult = res.body || {};
          bcastStep = "receipts";
          renderBroadcast();
          focusSafely(bc.newBtn);
        }, function () {
          if (ticketEpoch !== bcastOpenEpoch) return;
          bcastSending = false;
          bcastError = t("walky.bcast_send_fail_offline");
          bcastStep = "compose";
          renderBroadcast();
          focusSafely(bc.input);
        });
    }

    if (hasBroadcast) {
      bc.openBtn.addEventListener("click", openBroadcast);
      bc.closeBtn.addEventListener("click", closeBroadcast);
      bc.backdrop.addEventListener("click", closeBroadcast);
      bc.targetSel.addEventListener("change", function () {
        bcastTarget = bc.targetSel.value || "all";
        renderBroadcast();
      });
      bc.input.addEventListener("input", renderBroadcast);
      bc.nextBtn.addEventListener("click", enterBroadcastConfirm);
      bc.backBtn.addEventListener("click", backFromBroadcastConfirm);
      bc.sendBtn.addEventListener("click", sendBroadcast);
      bc.newBtn.addEventListener("click", function () {
        bcastError = "";
        bcastLastResult = null;
        bc.input.value = "";
        bcastStep = "compose";
        renderBroadcast();
        focusSafely(bc.input);
        loadWho();
      });
      bc.sheet.addEventListener("keydown", function (event) {
        if (event.key !== "Tab") return;
        var nodes = bc.sheet.querySelectorAll(
          "button:not([disabled]), textarea:not([disabled]), select:not([disabled])"
        );
        var visible = [];
        for (var i = 0; i < nodes.length; i++) {
          if (!nodes[i].closest(".hidden")) visible.push(nodes[i]);
        }
        if (!visible.length) return;
        var first = visible[0];
        var last = visible[visible.length - 1];
        if (event.shiftKey && doc.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && doc.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      });
    }

    function repaint() {
      render();
      if (bcastOpened) renderBroadcast();
    }

    return {
      setTarget: setTarget,
      open: open,
      close: close,
      closeFromHistory: closeFromHistory,
      openBroadcast: openBroadcast,
      closeBroadcast: closeBroadcast,
      closeBroadcastFromHistory: closeBroadcastFromHistory,
      repaint: repaint,
      isOpen: function () { return opened; },
      isBroadcastOpen: function () { return bcastOpened; },
      targetGet: function () { return target ? { pane: target.pane, session: target.session } : null; },
    };
  }

  var api = {
    LIMIT: LIMIT,
    BODY_MAX: BODY_MAX,
    pendingCount: pendingCount,
    canCancel: canCancel,
    canDrop: canDrop,
    sortNewestFirst: sortNewestFirst,
    stateKey: stateKey,
    relativeTime: relativeTime,
    outcomeLine: outcomeLine,
    truncateReason: truncateReason,
    buildAddress: buildAddress,
    directionOf: directionOf,
    applyPatches: applyPatches,
    parseWho: parseWho,
    broadcastSummary: broadcastSummary,
    broadcastCountQuestion: broadcastCountQuestion,
    broadcastCanSend: broadcastCanSend,
    create: create,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.WalkyUI = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
