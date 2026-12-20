/* SentUI (P132-07) — the operator's window into the lines already sent.
 *
 * Brain records every line sent to a pane (GET /sent, DELETE /sent,
 * DELETE /sent/entry?id=). This module gives that history a surface:
 *
 *  - the 🕘 button in the composer row opens #sent-sheet: a search box, a
 *    scope switch (this pane / all), one row per distinct line with its
 *    pane, age and ×count, a forget button per row and a «clear all»
 *    behind its own confirmation card. Tapping a row only FILLS the
 *    composer; nothing here can send.
 *  - the suggestion chips above the composer: ONE read at the first focus
 *    of a pane's composer, another after every confirmed send, ranked and
 *    filtered in the client while the operator types (max 12).
 *
 * It has two halves, like the other PWA modules:
 *
 *  - PURE helpers (no DOM, exported for tests/js): which rows are
 *    reusable, how duplicates group, how the chips rank, how time reads.
 *  - create(deps): the DOM wiring. app.js injects the authenticated fetch
 *    seams, the translator, the composer input and the «fill» seam;
 *    NOTHING runs at boot: the first request happens on a user gesture.
 *
 * Invariants worth knowing before editing:
 *  - Every byte of a line is painted with textContent. This file contains
 *    no HTML-parsing sink. The server already masks on read; a masked
 *    placeholder is shown as it arrived.
 *  - GET /sent carries no count: the ×count is derived here by grouping
 *    equal (pane, line) rows, and forgetting a grouped row forgets every
 *    member id.
 *  - Every asynchronous answer is checked against the epoch it was issued
 *    in: a pane change bumps the epoch, so a late answer for the previous
 *    pane can never paint into the new pane's chips or sheet.
 *  - The chips' own switch (Ajustes) never touches the server: the log
 *    keeps being recorded either way.
 */
(function (global) {
  "use strict";

  var SUGGEST_LIMIT = 12;
  var CHIP_READ_LIMIT = 100;
  var PANE_LIMIT = 100;
  var ALL_LIMIT = 300;
  /* Key presses are not lines: never offered for reuse. */
  var EXCLUDED_KINDS = { keys: true };

  /* ---- pure helpers ----------------------------------------------------- */

  function usableEntries(body) {
    var list = body && Array.isArray(body.entries) ? body.entries : [];
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var e = list[i];
      if (!e || typeof e !== "object" || typeof e.line !== "string" || !e.line.trim()) continue;
      if (typeof e.kind === "string" && Object.prototype.hasOwnProperty.call(EXCLUDED_KINDS, e.kind)) continue;
      out.push(e);
    }
    return out;
  }

  function entryTime(entry) {
    var ms = Date.parse(entry && entry.ts);
    return isFinite(ms) ? ms : 0;
  }

  /* One group per (pane, line): its count, newest time and every id. */
  function groupEntries(entries) {
    var list = Array.isArray(entries) ? entries : [];
    var byKey = Object.create(null);
    var groups = [];
    for (var i = 0; i < list.length; i++) {
      var e = list[i];
      var pane = e.pane_id === null || e.pane_id === undefined ? null : String(e.pane_id);
      var key = (pane === null ? "\u0001" : pane) + "\u0000" + e.line;
      var at = entryTime(e);
      var id = typeof e.id === "string" && e.id ? e.id : "";
      var group = byKey[key];
      if (!group) {
        group = { line: e.line, pane_id: pane, count: 0, at: -1, ids: [], id: "", order: i };
        byKey[key] = group;
        groups.push(group);
      }
      group.count += 1;
      if (id) group.ids.push(id);
      if (at > group.at || group.at < 0) {
        group.at = at;
        if (id) group.id = id;
      }
    }
    groups.sort(function (a, b) { return b.at - a.at || a.order - b.order; });
    for (var g = 0; g < groups.length; g++) {
      if (groups[g].at < 0) groups[g].at = 0;
      if (!groups[g].id && groups[g].ids.length) groups[g].id = groups[g].ids[0];
      delete groups[g].order;
    }
    return groups;
  }

  function foldText(text) {
    return String(text === null || text === undefined ? "" : text)
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  /* The sheet's search: every word must appear in the line or its pane. */
  function matchesQuery(group, query) {
    var words = foldText(query).trim().split(/\s+/).filter(function (w) { return w; });
    if (!words.length) return true;
    var hay = foldText(group.line + " " + (group.pane_id || ""));
    for (var i = 0; i < words.length; i++) {
      if (hay.indexOf(words[i]) === -1) return false;
    }
    return true;
  }

  /* What the chips offer for the text in the box.
   *
   * EMPTY BOX: the newest lines. TYPING: first the lines that START with
   * the typed text, then those holding EVERY typed word anywhere; both
   * ignore case; each group is ordered most-sent first, then newest.
   * NEVER OFFERED: the line that already is the box, and anything while
   * the box starts with a space or a tab (the habit that keeps a line out
   * of the log must not be swapped for a suggestion). */
  function suggest(groups, typed, limit) {
    var cap = typeof limit === "number" && limit > 0 ? limit : SUGGEST_LIMIT;
    var pool = Array.isArray(groups) ? groups : [];
    var text = typeof typed === "string" ? typed : "";
    if (/^[ \t]/.test(text) && text.trim() !== "") return [];
    var words = text.trim().toLowerCase().split(/\s+/).filter(function (w) { return w; });
    if (!words.length) {
      return pool.slice().sort(function (a, b) {
        return b.at - a.at || (a.line < b.line ? -1 : a.line > b.line ? 1 : 0);
      }).slice(0, cap);
    }
    var prefix = text.toLowerCase();
    var own = text.replace(/\s+$/, "");
    var ranked = [];
    for (var i = 0; i < pool.length; i++) {
      var candidate = pool[i];
      if (candidate.line === text || candidate.line === own) continue;
      var lower = candidate.line.toLowerCase();
      if (lower.indexOf(prefix) === 0) {
        ranked.push({ g: candidate, group: 0 });
      } else if (words.every(function (w) { return lower.indexOf(w) !== -1; })) {
        ranked.push({ g: candidate, group: 1 });
      }
    }
    ranked.sort(function (a, b) {
      return a.group - b.group || b.g.count - a.g.count || b.g.at - a.g.at ||
        (a.g.line < b.g.line ? -1 : a.g.line > b.g.line ? 1 : 0);
    });
    return ranked.slice(0, cap).map(function (r) { return r.g; });
  }

  function relativeTime(at, now, t) {
    var then = Number(at);
    var clock = Number(now);
    if (!isFinite(then) || then <= 0 || !isFinite(clock)) return "";
    var diff = Math.max(0, clock - then) / 1000;
    if (diff < 60) return t("sent.ago_now");
    if (diff < 3600) return t("sent.ago_min", { n: Math.floor(diff / 60) });
    if (diff < 86400) return t("sent.ago_h", { n: Math.floor(diff / 3600) });
    return t("sent.ago_d", { n: Math.floor(diff / 86400) });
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
    var clock = deps.now || function () { return Date.now(); };
    var input = deps.input;
    var suggestEnabled = deps.suggestEnabled || function () { return true; };
    var fill = deps.fill || function (text) {
      input.value = text;
      try { input.focus(); } catch (err) { /* detached */ }
    };
    if (!doc || !readFetch || !writeFetch || !input) return null;

    var bar = doc.getElementById("sent-bar");
    var el = {
      open: doc.getElementById("sent-open"),
      chips: doc.getElementById("sent-chips"),
      sheet: doc.getElementById("sent-sheet"),
      backdrop: doc.getElementById("sent-backdrop"),
      close: doc.getElementById("sent-close"),
      search: doc.getElementById("sent-search"),
      scopePane: doc.getElementById("sent-scope-pane"),
      scopeAll: doc.getElementById("sent-scope-all"),
      list: doc.getElementById("sent-list"),
      strip: doc.getElementById("sent-strip"),
      clear: doc.getElementById("sent-clear"),
    };
    for (var name in el) {
      if (Object.prototype.hasOwnProperty.call(el, name) && !el[name]) return null;
    }

    var pane = null;          // the composer's pane
    var epoch = 0;            // bumped on every pane change
    var opened = false;
    var scope = "pane";       // "pane" | "all"
    var query = "";
    var groups = [];
    var loaded = false;
    var listError = "";
    var listSeq = 0;
    var busy = {};
    var stripText = "";
    var stripKind = "";
    var card = null;          // the open wipe confirmation, if any

    var chipGroups = [];
    var chipsFor = null;      // the pane whose log the chips hold
    var chipSeq = 0;

    function span(className, text) {
      var node = doc.createElement("span");
      node.className = className;
      node.textContent = text;
      return node;
    }

    function parseBody(resp) {
      return resp.json().then(function (body) { return body; }, function () { return null; });
    }

    function detailOf(resp, body) {
      return body && typeof body.detail === "string" ? body.detail : "error " + resp.status;
    }

    /* ---- chips ------------------------------------------------------ */

    /* The strip floats (position: fixed, set here) just BELOW the cockpit
     * tab row, or below the composer when there is no tab row: it can sit
     * over the transcript's top edge but never over the tabs, find,
     * fullscreen, Stop, Send or the call button, so it cannot swallow a
     * tap meant for them. Recomputed on focus, typing and resize. */
    function placeBar() {
      if (!bar || !bar.parentNode || !bar.parentNode.getBoundingClientRect) return;
      var form = bar.parentNode.getBoundingClientRect();
      var tabs = doc.getElementById("agent-tabs");
      var top = form.bottom;
      if (tabs && tabs.getClientRects && tabs.getClientRects().length) {
        var tr = tabs.getBoundingClientRect();
        if (tr.bottom > top) top = tr.bottom;
      }
      bar.style.top = Math.round(top) + "px";
      bar.style.left = Math.round(form.left) + "px";
      bar.style.width = Math.round(form.width) + "px";
    }

    function paintChips() {
      var offered = pane && suggestEnabled() && chipsFor === pane
        ? suggest(chipGroups, input.value, SUGGEST_LIMIT)
        : [];
      while (el.chips.firstChild) el.chips.removeChild(el.chips.firstChild);
      for (var i = 0; i < offered.length; i++) {
        var chip = doc.createElement("button");
        chip.type = "button";
        chip.className = "sent-chip";
        chip.setAttribute("title", offered[i].line);
        chip.textContent = offered[i].line;
        el.chips.appendChild(chip);
      }
      el.chips.classList.toggle("hidden", offered.length === 0);
      /* Only a strip that carries chips gets a panel; alone, the 🕘 is
       * the only thing that takes taps. */
      if (bar) bar.classList.toggle("has-chips", offered.length > 0);
      placeBar();
    }

    function loadChips() {
      if (!pane || !suggestEnabled()) return Promise.resolve();
      var ticket = { epoch: epoch, seq: ++chipSeq, pane: pane };
      var url = "/sent?pane_id=" + encodeURIComponent(pane) + "&limit=" + CHIP_READ_LIMIT;
      function current() { return ticket.epoch === epoch && ticket.seq === chipSeq; }
      return readFetch(url)
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          if (!current()) return;
          if (!res.resp.ok) {
            chipGroups = [];
            chipsFor = null;
          } else {
            chipGroups = groupEntries(usableEntries(res.body));
            chipsFor = ticket.pane;
          }
          paintChips();
        }, function () {
          if (!current()) return;
          chipGroups = [];
          chipsFor = null;
          paintChips();
        });
    }

    function onFocus() {
      placeBar();
      if (!pane || !suggestEnabled()) return;
      if (chipsFor !== pane) loadChips();
      else paintChips();
    }

    input.addEventListener("focus", onFocus);
    input.addEventListener("input", paintChips);
    if (typeof window !== "undefined" && window.addEventListener) {
      window.addEventListener("resize", placeBar);
    }

    el.chips.addEventListener("click", function (event) {
      var node = event.target;
      if (!node || !node.closest) return;
      var chip = node.closest("button.sent-chip");
      if (!chip) return;
      fill(chip.textContent);
      paintChips();
    });

    function dropFromChips(line, paneId) {
      chipGroups = chipGroups.filter(function (g) {
        return !(g.line === line && (paneId === undefined || g.pane_id === paneId));
      });
      paintChips();
    }

    /* ---- the sheet -------------------------------------------------- */

    function paintStrip() {
      el.strip.textContent = stripText;
      el.strip.classList.toggle("hidden", !stripText);
      el.strip.classList.toggle("sent-strip-err", stripKind === "err");
    }

    function say(text, kind, stale) {
      if (stale) { toast(text, 5000); return; }
      stripText = text;
      stripKind = kind;
      paintStrip();
    }

    function note(text, extra) {
      var node = doc.createElement("div");
      node.className = "sent-note" + (extra ? " " + extra : "");
      node.textContent = text;
      return node;
    }

    function rowNode(group) {
      var row = doc.createElement("div");
      row.className = "sent-row";
      row.setAttribute("role", "listitem");
      row.setAttribute("data-id", group.id);

      var use = doc.createElement("button");
      use.type = "button";
      use.className = "sent-use";
      use.setAttribute("title", t("sent.use_title"));
      use.appendChild(span("sent-line", group.line));
      var meta = doc.createElement("span");
      meta.className = "sent-meta";
      meta.appendChild(span("sent-pane", group.pane_id || "\u2014"));
      var when = relativeTime(group.at, clock(), t);
      if (when) meta.appendChild(span("sent-time", when));
      if (group.count > 1) {
        var count = span("sent-count", "\u00d7" + group.count);
        count.setAttribute("title", t("sent.count_title", { n: group.count }));
        meta.appendChild(count);
      }
      use.appendChild(meta);
      row.appendChild(use);

      if (group.ids.length) {
        var forget = doc.createElement("button");
        forget.type = "button";
        forget.className = "sent-forget";
        forget.textContent = "\ud83d\uddd1";
        forget.setAttribute("aria-label", t("sent.forget_title"));
        forget.setAttribute("title", t("sent.forget_title"));
        if (busy[group.id]) forget.disabled = true;
        row.appendChild(forget);
      }
      return row;
    }

    function render() {
      var top = el.list.scrollTop;
      while (el.list.firstChild) el.list.removeChild(el.list.firstChild);
      el.list.setAttribute("aria-busy", !loaded && !listError ? "true" : "false");
      if (listError) {
        el.list.appendChild(note(listError, "sent-error"));
      } else if (!loaded) {
        el.list.appendChild(note(t("sent.loading")));
      } else if (!groups.length) {
        el.list.appendChild(note(t("sent.empty")));
      } else {
        var shown = groups.filter(function (g) { return matchesQuery(g, query); });
        if (!shown.length) el.list.appendChild(note(t("sent.no_match")));
        for (var i = 0; i < shown.length; i++) el.list.appendChild(rowNode(shown[i]));
      }
      el.list.scrollTop = top;
      el.scopePane.setAttribute("aria-pressed", scope === "pane" ? "true" : "false");
      el.scopeAll.setAttribute("aria-pressed", scope === "all" ? "true" : "false");
      paintStrip();
    }

    function load() {
      if (!pane) return Promise.resolve();
      var ticket = { epoch: epoch, seq: ++listSeq };
      var url = scope === "pane"
        ? "/sent?pane_id=" + encodeURIComponent(pane) + "&limit=" + PANE_LIMIT
        : "/sent?limit=" + ALL_LIMIT;
      function current() { return ticket.epoch === epoch && ticket.seq === listSeq; }
      return readFetch(url)
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          if (!current()) return;
          if (!res.resp.ok) {
            listError = t("sent.load_fail", { detail: detailOf(res.resp, res.body) });
          } else {
            listError = "";
            loaded = true;
            groups = groupEntries(usableEntries(res.body));
          }
          render();
        }, function () {
          if (!current()) return;
          listError = t("sent.load_fail_offline");
          render();
        });
    }

    function removeGroup(group) {
      groups = groups.filter(function (g) { return g !== group; });
    }

    /* Forget one row: every member id, each by its own DELETE. A 404 means
     * the entry is already gone, which is what the operator asked for. */
    function forget(id) {
      var group = null;
      for (var i = 0; i < groups.length; i++) if (groups[i].id === id) group = groups[i];
      if (!group || busy[id] || !group.ids.length) return;
      var issued = epoch;
      busy[id] = true;
      render();
      var pending = group.ids.slice();
      Promise.all(pending.map(function (entryId) {
        return writeFetch("/sent/entry?id=" + encodeURIComponent(entryId), { method: "DELETE" })
          .then(function (resp) {
            return parseBody(resp).then(function (body) {
              return { id: entryId, gone: resp.ok || resp.status === 404, detail: detailOf(resp, body) };
            });
          }, function () {
            return { id: entryId, gone: false, offline: true };
          });
      })).then(function (results) {
        var stale = issued !== epoch;
        if (stale) return;
        delete busy[id];
        var failed = results.filter(function (r) { return !r.gone; });
        if (!failed.length) {
          removeGroup(group);
          dropFromChips(group.line, group.pane_id);
          say(t("sent.forgot"), "ok", false);
        } else {
          var left = failed.map(function (r) { return r.id; });
          group.ids = left;
          group.count = left.length;
          group.id = left[0];
          say(failed[0].offline
            ? t("sent.forget_fail_offline")
            : t("sent.forget_fail", { detail: failed[0].detail }), "err", false);
        }
        render();
      });
    }

    /* ---- wipe confirmation (own card, honest wording) ---------------- */

    function closeCard(focusBack) {
      if (!card) return;
      var node = card;
      card = null;
      if (node.parentNode) node.parentNode.removeChild(node);
      if (focusBack) { try { el.clear.focus({ preventScroll: true }); } catch (err) { /* noop */ } }
    }

    function wipe() {
      var issued = epoch;
      writeFetch("/sent", { method: "DELETE" })
        .then(function (resp) {
          return parseBody(resp).then(function (body) { return { resp: resp, body: body }; });
        })
        .then(function (res) {
          var stale = issued !== epoch;
          if (!res.resp.ok) {
            say(t("sent.wipe_fail", { detail: detailOf(res.resp, res.body) }), "err", stale);
            return;
          }
          if (stale) { toast(t("sent.wiped"), 5000); return; }
          groups = [];
          loaded = true;
          listError = "";
          chipGroups = [];
          chipsFor = pane;
          say(t("sent.wiped"), "ok", false);
          render();
          paintChips();
        }, function () {
          say(t("sent.wipe_fail_offline"), "err", issued !== epoch);
        });
    }

    /* Fail-closed, like confirm.js: nothing is erased unless the operator
     * taps the confirm action; Escape, the backdrop, Cancel or any error
     * painting the card leave the log alone. Resolves exactly once. */
    function askWipe() {
      if (card) return;
      var overlay = doc.createElement("div");
      overlay.className = "confirm-overlay";
      var box = doc.createElement("div");
      box.id = "sent-confirm-card";
      box.className = "confirm-card";
      box.setAttribute("role", "alertdialog");
      box.setAttribute("aria-modal", "true");
      var title = doc.createElement("div");
      title.className = "cf-title";
      title.textContent = t("sent.confirm_title");
      var text = doc.createElement("div");
      text.className = "cf-text";
      text.textContent = t("sent.confirm_text");
      var actions = doc.createElement("div");
      actions.className = "cf-actions";
      var yes = doc.createElement("button");
      yes.type = "button";
      yes.id = "sent-confirm-yes";
      yes.className = "cf-btn cf-send";
      yes.textContent = t("sent.confirm_yes");
      var no = doc.createElement("button");
      no.type = "button";
      no.id = "sent-confirm-no";
      no.className = "cf-btn cf-cancel";
      no.textContent = t("sent.confirm_no");
      actions.appendChild(yes);
      actions.appendChild(no);
      box.appendChild(title);
      box.appendChild(text);
      box.appendChild(actions);
      overlay.appendChild(box);

      var settled = false;
      function settle(confirmed) {
        if (settled) return;
        settled = true;
        closeCard(true);
        if (confirmed) {
          wipe();
        } else {
          say(t("sent.wipe_cancelled"), "ok", false);
        }
      }
      yes.addEventListener("click", function () { settle(true); });
      no.addEventListener("click", function () { settle(false); });
      overlay.addEventListener("click", function (event) {
        if (event.target === overlay) settle(false);
      });
      overlay.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          settle(false);
        } else if (event.key === "Tab") {
          event.preventDefault();
          (doc.activeElement === no ? yes : no).focus();
        }
      });
      try {
        doc.body.appendChild(overlay);
      } catch (err) {
        say(t("sent.wipe_cancelled"), "ok", false);
        return;
      }
      card = overlay;
      try { no.focus({ preventScroll: true }); } catch (err) { /* noop */ }
    }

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

    function resetSheet() {
      scope = "pane";
      query = "";
      groups = [];
      loaded = false;
      listError = "";
      busy = {};
      stripText = "";
      stripKind = "";
      el.search.value = "";
    }

    function open() {
      if (opened || !pane) return;
      opened = true;
      listSeq += 1;
      resetSheet();
      setSheet(true);
      render();
      try { if (hist) hist.pushState({ herdrSentSheet: true }, ""); } catch (err) { /* non-http */ }
      focusSafely(el.close);
      load();
    }

    function close() {
      if (!opened) return;
      closeCard(false);
      opened = false;
      setSheet(false);
      if (hist && hist.state && hist.state.herdrSentSheet) hist.back();  // pop our entry; popstate no-ops
      focusSafely(input);
    }

    /* Android back already popped our history entry. */
    function closeFromHistory() {
      if (!opened) return;
      closeCard(false);
      opened = false;
      setSheet(false);
      focusSafely(input);
    }

    /* Escape: the confirmation card first, then the sheet. */
    function escape() {
      if (card) { closeCard(true); say(t("sent.wipe_cancelled"), "ok", false); return; }
      close();
    }

    function use(id) {
      var line = null;
      for (var i = 0; i < groups.length; i++) if (groups[i].id === id) line = groups[i].line;
      if (line === null) return;
      close();
      fill(line);
      paintChips();
    }

    el.open.addEventListener("click", open);
    el.close.addEventListener("click", close);
    el.backdrop.addEventListener("click", close);
    el.clear.addEventListener("click", askWipe);
    el.search.addEventListener("input", function () {
      query = el.search.value;
      render();
    });
    function setScope(next) {
      if (scope === next) return;
      scope = next;
      groups = [];
      loaded = false;
      listError = "";
      render();
      load();
    }
    el.scopePane.addEventListener("click", function () { setScope("pane"); });
    el.scopeAll.addEventListener("click", function () { setScope("all"); });
    el.list.addEventListener("click", function (event) {
      var node = event.target;
      if (!node || !node.closest) return;
      var row = node.closest(".sent-row");
      if (!row) return;
      var id = row.getAttribute("data-id");
      if (node.closest("button.sent-forget")) { forget(id); return; }
      if (node.closest("button.sent-use")) use(id);
    });
    el.sheet.addEventListener("keydown", function (event) {
      if (event.key !== "Tab") return;
      var nodes = el.sheet.querySelectorAll("button:not([disabled]), input:not([disabled])");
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

    /* ---- the composer's pane ---------------------------------------- */

    /* app.js calls this on every render with the composer's pane (or
     * null). Only a CHANGE does anything: the epoch bump orphans every
     * in-flight answer, and the previous pane's chips and sheet are
     * dropped. */
    function setPane(next) {
      var value = next || null;
      if (value === pane) return;
      pane = value;
      epoch += 1;
      listSeq += 1;
      chipSeq += 1;
      chipGroups = [];
      chipsFor = null;
      if (opened) {
        closeCard(false);
        opened = false;
        setSheet(false);
        if (hist && hist.state && hist.state.herdrSentSheet) hist.back();
      }
      resetSheet();
      render();
      paintChips();
    }

    /* A send was CONFIRMED by the brain: the log has a new line. */
    function noteSent(paneId) {
      if (!pane || paneId !== pane) return;
      if (suggestEnabled()) loadChips();
    }

    /* The Ajustes switch: off drops every chip and read, on re-reads when
     * the composer already has the focus. The server log is untouched. */
    function setSuggestEnabled(on) {
      chipSeq += 1;
      chipGroups = [];
      chipsFor = null;
      paintChips();
      if (on && doc.activeElement === input) onFocus();
    }

    function repaint() {
      render();
      paintChips();
    }

    render();

    return {
      setPane: setPane,
      noteSent: noteSent,
      setSuggestEnabled: setSuggestEnabled,
      open: open,
      close: close,
      closeFromHistory: closeFromHistory,
      escape: escape,
      repaint: repaint,
      isOpen: function () { return opened; },
    };
  }

  var api = {
    SUGGEST_LIMIT: SUGGEST_LIMIT,
    usableEntries: usableEntries,
    groupEntries: groupEntries,
    matchesQuery: matchesQuery,
    suggest: suggest,
    relativeTime: relativeTime,
    create: create,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.SentUI = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
