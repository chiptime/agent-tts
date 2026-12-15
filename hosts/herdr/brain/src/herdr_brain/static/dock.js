/* Operator dock (S3, doc 06 — the PWA half) — own conception.
 *
 * The dock renders the operator's own TOML catalog behind the FIXED
 * read contract:
 *   GET /operator/config?agent=<family> →
 *   { quick_replies:[{id,label,text}], commands:[{id,label,command}],
 *     key_presets:[{id,label,keys}], launchers:[{id,label,no_prompts}] }
 * The client NEVER sends text of its own invention beyond the row's
 * own field: a quick reply or command sends/fills through the existing
 * verified reply path (destructive guard included — the operator's
 * allowlist does not replace the guard), a key preset posts only
 * {pane_id, id} (the server resolves the chord against its rows), and
 * a launch posts only {id, confirm: true} (the client names a row, it
 * never composes a command line).
 *
 * Launchers with no_prompts start shells that may destroy state: they
 * need a SECOND tap. The first tap arms the row (client-side), the
 * second sends; a server 409 confirmation_required re-arms the row the
 * same way, and 409 cwd_missing is an honest error toast.
 *
 * PN-20 — the operator can MARK rows in the TOML, and the dock renders
 * the markings honestly: a `confirm` marking on a command sends EVERY
 * tap through the confirmation card first (fail-closed: no card, no
 * send), even when the reply path's destructive lexicon would pass the
 * text — the lexicon still runs on the verified path; both guards
 * stand. A `danger` marking on a key preset follows the launcher
 * pattern: first tap arms, second tap sends, a 409
 * confirmation_required re-arms. Unmarked rows keep today's behavior
 * byte for byte. Marked rows carry a paint-only badge (CSS
 * .dock-marked::before) and an honest title; the label remains the
 * button's only TEXT node.
 *
 * Every label
 * from the TOML renders as a TEXT node — a label is data about a
 * button, never markup. A missing endpoint (404) keeps the dock
 * hidden: nothing to operate, nothing to show. */

(function (global) {
  "use strict";

  var ARM_TIMEOUT_MS = 3000;

  /* ---- pure row validation (the server already validated; the
   * client re-checks so a broken proxy can never mount a broken
   * button) ---- */

  function validRow(row, field) {
    if (!row || typeof row !== "object") return false;
    if (typeof row.id !== "string" || !row.id) return false;
    if (typeof row.label !== "string" || !row.label) return false;
    if (field === "keys") {
      return Array.isArray(row.keys) && row.keys.length > 0 &&
        row.keys.every(function (key) { return typeof key === "string" && key.length > 0; });
    }
    if (field && (typeof row[field] !== "string" || !row[field])) return false;
    return true;
  }

  function cleanSection(rows, field, extra) {
    if (!Array.isArray(rows)) return [];
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      if (!validRow(rows[i], field)) continue;
      var row = { id: rows[i].id, label: rows[i].label };
      if (field) row[field] = rows[i][field];
      if (extra) extra(row, rows[i]);
      out.push(row);
    }
    return out;
  }

  function dockModel(config) {
    if (!config || typeof config !== "object") return null;
    var model = {
      quick_replies: cleanSection(config.quick_replies, "text"),
      commands: cleanSection(config.commands, "command", function (out, row) {
        /* PN-20: an operator `confirm` marking rides additively; a row
         * without it (or with a lying value) keeps the exact old shape. */
        if (row.confirm === true) out.confirm = true;
      }),
      key_presets: cleanSection(config.key_presets, "keys", function (out, row) {
        /* PN-20: an operator `danger` marking rides additively. */
        if (row.danger === true) out.danger = true;
      }),
      launchers: cleanSection(config.launchers, null, function (out, row) {
        out.no_prompts = row.no_prompts === true;
      }),
    };
    var any = model.quick_replies.length || model.commands.length ||
      model.key_presets.length || model.launchers.length;
    return any ? model : null;
  }

  /* A command with a trailing space is an argument hint: fill the
   * composer and let the operator finish; a complete command sends. */
  function commandAction(command) {
    if (typeof command !== "string") return { fill: false, value: "" };
    return { fill: /\s$/.test(command), value: command };
  }

  function launcherTap(row, phase) {
    if (row && row.no_prompts && phase !== "armed") return { next: "armed" };
    return { next: "send" };
  }

  /* PN-20: a danger-marked preset follows the launcher pattern — the
   * first tap only arms, the second sends. Unmarked presets keep the
   * one-tap behavior exactly. */
  function presetTap(row, phase) {
    if (row && row.danger && phase !== "armed") return { next: "armed" };
    return { next: "send" };
  }

  /* PN-20: the preset POST's outcome. 200 sends; a server (or proxy)
   * 409 confirmation_required re-arms the danger row; everything else
   * is an honest error. */
  function presetOutcome(status, body) {
    if (status === 200) return { ok: true };
    if (status === 409 && body && body.detail === "confirmation_required") {
      return { retry: "confirmation_required" };
    }
    return { error: "http" };
  }

  function launchOutcome(status, body) {
    if (status === 200) return { ok: true };
    if (status === 409 && body && body.detail === "confirmation_required") {
      return { retry: "confirmation_required" };
    }
    if (status === 409 && body && body.detail === "cwd_missing") {
      return { error: "cwd_missing" };
    }
    return { error: "http" };
  }

  /* ---- the dock itself (DOM against the injected surface) ---- */

  function createDock(deps) {
    deps = deps || {};
    var doc = deps.doc;
    var root = deps.root;
    var t = deps.t || function (key) { return key; };
    var toast = deps.toast || function () {};
    var sendReply = deps.sendReply || function () {};
    var fillComposer = deps.fillComposer || function () {};
    var post = deps.post || function () { return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve({}); } }); };
    var show = deps.show || function () {};
    var hide = deps.hide || function () {};

    var current = null;        /* the rendered model */
    var agentKey = null;       /* "agent-family|pane" the render answers to */
    var armed = {};            /* "kind:id" → disarm timer */
    var baseTitles = {};       /* "kind:id" → the row's own (marking) title */
    var ownCard;               /* lazily created ConfirmCard (undefined = not tried) */

    /* The marking a row carries, as the CSS class suffix and the
     * honest title key: commands may carry `confirm`, presets `danger`.
     * The badge itself is paint (see index.html .dock-marked::before) —
     * the label stays the button's only text node. */
    function markingOf(kind, row) {
      if (kind === "cmd") return row.confirm === true ? "confirm" : null;
      if (kind === "preset") return row.danger === true ? "danger" : null;
      return null;
    }

    /* PN-20: the dock's own confirmation card for confirm-marked
     * commands. Injected via deps.card for tests; otherwise created once
     * from the shared ConfirmCard component on the page's confirm mount.
     * Without any card the guard stays CLOSED (fail-closed): a marked
     * command sends nothing and says so. */
    function confirmCard() {
      if (deps.card) return deps.card;
      if (ownCard === undefined) {
        var host = deps.doc && deps.doc.getElementById &&
          (deps.doc.getElementById("confirm-float") || deps.doc.body);
        ownCard = (host && typeof global.ConfirmCard === "object" && global.ConfirmCard)
          ? global.ConfirmCard.createConfirmCard({
              doc: deps.doc, host: host, t: t,
              notify: function (text) { toast(text); },
            })
          : null;
      }
      return ownCard;
    }

    function button(kind, row) {
      var btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "dock-btn";
      btn.setAttribute("data-row", kind + ":" + row.id);
      /* Text node only: operator labels are data, never markup. */
      btn.textContent = row.label;
      var marked = markingOf(kind, row);
      var baseTitle = marked ? t("dock.marked_" + marked + "_title") : "";
      baseTitles[kind + ":" + row.id] = baseTitle;
      if (baseTitle) {
        btn.classList.add("dock-marked", "dock-" + marked);
        btn.title = baseTitle;
      }
      btn.addEventListener("click", function () { onRow(kind, row.id); });
      return btn;
    }

    function section(name, rows, kind, titleKey) {
      if (!rows.length) return null;
      var box = doc.createElement("div");
      box.className = "dock-section dock-" + name;
      var head = doc.createElement("span");
      head.className = "dock-label";
      head.textContent = t(titleKey);
      box.appendChild(head);
      for (var i = 0; i < rows.length; i++) {
        box.appendChild(button(kind, rows[i]));
      }
      return box;
    }

    function render(model) {
      while (root.firstChild) root.removeChild(root.firstChild);
      var groups = [
        section("replies", model.quick_replies, "qr", "dock.replies"),
        section("commands", model.commands, "cmd", "dock.commands"),
        section("presets", model.key_presets, "preset", "dock.presets"),
        section("launchers", model.launchers, "launch", "dock.launchers"),
      ];
      for (var i = 0; i < groups.length; i++) {
        if (groups[i]) root.appendChild(groups[i]);
      }
    }

    function find(kind, id) {
      var list = { qr: "quick_replies", cmd: "commands", preset: "key_presets", launch: "launchers" }[kind];
      var rows = current && current[list] || [];
      for (var i = 0; i < rows.length; i++) {
        if (rows[i].id === id) return rows[i];
      }
      return null;
    }

    function findButton(kind, id) {
      var nodes = root.querySelectorAll('button');
      for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].getAttribute("data-row") === kind + ":" + id) return nodes[i];
      }
      return null;
    }

    /* The arm/disarm idiom is shared by launchers (no_prompts) and —
     * since PN-20 — danger-marked presets. Keys are "kind:id" so a
     * launcher and a preset can never share armed state. Arming swaps
     * the title for the confirm hint; disarming restores the row's own
     * (possibly marking) title. */
    function armRow(kind, row) {
      var btn = findButton(kind, row.id);
      if (!btn) return;
      btn.classList.add("dock-armed");
      btn.title = t("dock.confirm_title");
      var key = kind + ":" + row.id;
      if (armed[key]) global.clearTimeout(armed[key]);
      armed[key] = global.setTimeout(function () { disarmRow(kind, row.id); }, ARM_TIMEOUT_MS);
    }

    function disarmRow(kind, id) {
      var key = kind + ":" + id;
      if (armed[key]) {
        global.clearTimeout(armed[key]);
        delete armed[key];
      }
      var btn = findButton(kind, id);
      if (btn) {
        btn.classList.remove("dock-armed");
        btn.title = baseTitles[key] || "";
      }
    }

    function onRow(kind, id) {
      var row = find(kind, id);
      if (!row) return;
      if (kind === "qr") {
        sendReply(row.text);
        return;
      }
      if (kind === "cmd") {
        var action = commandAction(row.command);
        if (action.fill) {
          /* Filling the composer sends nothing — no card is owed. */
          fillComposer(action.value);
          return;
        }
        if (row.confirm === true) {
          /* PN-20: the operator marked this command, so EVERY send goes
           * through the confirmation card first — even when the reply
           * path's destructive lexicon would pass its text (the lexicon
           * still runs later, on the verified path; both guards stand).
           * Fail-closed: a missing or failed card sends nothing. */
          var card = confirmCard();
          var requested = card && card.request({
            id: "dockcmd:" + paneId + ":" + id,
            match: t("dock.confirm_reason"),
            text: action.value,
            onConfirm: function () { sendReply(action.value); },
          });
          if (!requested) toast(t("confirm.not_sent"));
          return;
        }
        sendReply(action.value);
        return;
      }
      if (kind === "preset") {
        function presetFailed() { toast(t("dock.preset_failed")); }
        var plan = presetTap(row, armed["preset:" + id] ? "armed" : "idle");
        if (plan.next === "armed") {
          armRow("preset", row);
          return;
        }
        disarmRow("preset", id);
        post("/operator/preset", paneBody(id)).then(function (resp) {
          if (resp && typeof resp.json === "function") {
            return resp.json().then(
              function (body) { return { status: resp.status, body: body }; },
              function () { return { status: resp.status, body: null }; }
            );
          }
          return { status: resp && resp.status, body: null };
        }).then(function (outcome) {
          var plan2 = presetOutcome(outcome.status, outcome.body);
          if (plan2.ok) return;
          if (plan2.retry === "confirmation_required" && row.danger === true) {
            armRow("preset", row);
            return;
          }
          presetFailed();
        }, presetFailed);
        return;
      }
      if (kind === "launch") {
        var planL = launcherTap(row, armed["launch:" + id] ? "armed" : "idle");
        if (planL.next === "armed") {
          armRow("launch", row);
          return;
        }
        disarmRow("launch", id);
        post("/operator/launch", { id: row.id, confirm: true }).then(function (resp) {
          return resp.json().then(function (body) { return { status: resp.status, body: body }; });
        }).then(function (outcome) {
          var plan2 = launchOutcome(outcome.status, outcome.body);
          if (plan2.ok) return;
          if (plan2.retry === "confirmation_required") {
            armRow("launch", row);
            return;
          }
          if (plan2.error === "cwd_missing") {
            toast(t("dock.cwd_missing"));
            return;
          }
          toast(t("dock.launch_failed"));
        }).catch(function () { toast(t("dock.launch_failed")); });
      }
    }

    function paneBody(presetId) {
      return { pane_id: paneId, id: presetId };
    }

    var paneId = null;

    return {
      /* Refetch on every call: the caller (app.js) decides WHEN — on a
       * family or pane change, never on the plain 5s poll. */
      update: function update(family, pane) {
        paneId = pane || null;
        /* PN-20: a pending marked-command confirmation bound to the OLD
         * pane dies here — its confirm would type yesterday's text into
         * the new pane's verified reply path. Cancel sends nothing. */
        var card = confirmCard();
        if (card) card.closePendingWhere("dockcmd:");
        var key = String(family || "");
        return deps.getConfig(key ? "/operator/config?agent=" + encodeURIComponent(key) : null)
          .then(function (config) {
            var model = dockModel(config);
            if (!model) {
              current = null;
              agentKey = key || null;
              hide();
              return false;
            }
            current = model;
            agentKey = key;
            render(model);
            show();
            return true;
          })
          .catch(function () { hide(); return false; });
      },

      /* PN-21: the rendered model, read-only — the command palette's
       * ONLY source (never a second fetch of the same contract). Null
       * before the first successful update or when the dock hides. */
      model: function model() {
        return current;
      },

      /* PN-21: run a row exactly as a tap on its dock button would —
       * the SAME onRow path (verified reply, destructive guard, the
       * confirm/danger cards, the two-tap arming). The command palette
       * dispatches every selection through here and never re-derives
       * an action of its own. An unknown row sends nothing. */
      activate: function activate(kind, id) {
        onRow(String(kind || ""), String(id || ""));
      },
    };
  }

  var api = {
    createDock: createDock,
    dockModel: dockModel,
    commandAction: commandAction,
    launcherTap: launcherTap,
    launchOutcome: launchOutcome,
    presetTap: presetTap,
    presetOutcome: presetOutcome,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.OperatorDock = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
