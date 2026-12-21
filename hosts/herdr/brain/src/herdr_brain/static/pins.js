/* PinsSheet (P132-47, roadmap parity-132 U7) — keep a COPY of one block of
 * the conversation, find it again later and jump back to it.
 *
 * Two halves, like the other PWA modules:
 *
 *  - PURE helpers and models (no DOM, exported for tests/js): which turn is
 *    pinnable, the stable item id a turn pins under, the excerpt and the age
 *    a row shows, how a pin finds its turn in the loaded history, the hold
 *    gesture decision and the OPTIMISTIC pins model that talks to the
 *    P132-46b routes (GET/POST /pane/{id}/pins, DELETE /pane/{id}/pins/{pin}).
 *  - create(deps): the DOM wiring — the hold/right-click menu on the cockpit's
 *    turn rows, the 🔖 mark, the bottom sheet (newest first, excerpt + age,
 *    detail with «Mostrar en el chat») and the notice line. cockpit.js owns
 *    the turn lists and injects them; this file never reaches into app.js.
 *
 * Invariants worth knowing before editing:
 *  - NOTHING runs at boot, and a tap or a scroll on a turn asks nothing. The
 *    first request happens when a HOLD / right-click opens the menu (so it
 *    knows pin vs unpin) or when the sheet opens.
 *  - Pin text is DATA: it reaches the screen with textContent only. This file
 *    contains no HTML-parsing sink. The server already masked it.
 *  - The item id is derived from role + text, NOT from the server's snapshot
 *    turn_id: that one depends on the index inside a sliding window, so it is
 *    not stable across polls and the history pages do not carry it at all.
 *  - Every asynchronous answer is checked against the epoch it was issued in:
 *    a pane change bumps it, so a late answer for the previous pane can never
 *    land in the new pane's list or roll a stale unpin back into it.
 *  - Marks live as an absolutely positioned child of the row, never inside
 *    .reader-content, so the karaoke replay map and the find marks are never
 *    touched.
 */

(function (global) {
  "use strict";

  var HOLD_MS = 500;
  var HOLD_SLOP_PX = 10;
  var EXCERPT_LINES = 3;
  var EXCERPT_CHARS = 240;
  /* The route's own request cap (server.MAX_PIN_REQUEST_CHARS). */
  var MAX_REQUEST_CHARS = 200000;
  var DEFAULT_MAX = 100;
  var NOTICE_MS = 5000;
  var FLASH_MS = 2400;
  var SWALLOW_CLICK_MS = 700;
  /* The route's pin id shape (server.PIN_ID_PATTERN). */
  var PIN_ID_RE = /^[A-Za-z0-9_-]{1,64}$/;

  /* ---- pure helpers ----------------------------------------------------- */

  function hash32(text, seed) {
    var h = seed >>> 0;
    for (var i = 0; i < text.length; i++) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return h >>> 0;
  }

  function hex8(n) {
    var s = n.toString(16);
    return "00000000".slice(s.length) + s;
  }

  /* Stable identity of one block: two independent 32-bit FNV-1a passes plus
   * the length over role NUL text. Two blocks with the same role and text
   * are the same pin by contract (the store answers the existing pin). */
  function itemId(role, text) {
    var blob = String(role == null ? "" : role) + "\u0000" + String(text == null ? "" : text);
    return "t1-" + hex8(hash32(blob, 2166136261)) + hex8(hash32(blob, 0x9747b28c)) +
      "-" + blob.length.toString(36);
  }

  function kindOf(role) {
    if (role === "user") return "user";
    if (role === "assistant") return "reply";
    return null;
  }

  function roleOfKind(kind) {
    if (kind === "user") return "user";
    if (kind === "reply") return "assistant";
    return null;
  }

  /* message-pins.ts isPinnable: text blocks of the two readable roles only —
   * no images, no partial (still streaming) turns, nothing blank. */
  function isPinnable(turn) {
    if (!turn || typeof turn.text !== "string") return false;
    if (turn.partial === true || turn.image || turn.type === "image") return false;
    if (kindOf(turn.role) === null) return false;
    return turn.text.trim().length > 0;
  }

  /* The first EXCERPT_LINES non-blank lines, bounded in characters. */
  function excerptOf(text) {
    var lines = String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n");
    var kept = [];
    var more = false;
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].replace(/\s+$/, "");
      if (!line.trim()) continue;
      if (kept.length >= EXCERPT_LINES) { more = true; break; }
      kept.push(line);
    }
    var out = kept.join("\n");
    if (out.length > EXCERPT_CHARS) {
      out = out.slice(0, EXCERPT_CHARS - 1) + "…";
      more = true;
    }
    return { text: out, truncated: more };
  }

  /* pinned_at is epoch SECONDS (the store's time.time()); now is ms. */
  function ageOf(pinnedAt, nowMs) {
    if (typeof pinnedAt !== "number" || !isFinite(pinnedAt)) return { unit: "now", n: 0 };
    var seconds = Math.floor(nowMs / 1000 - pinnedAt);
    if (seconds < 60) return { unit: "now", n: 0 };
    if (seconds < 3600) return { unit: "min", n: Math.floor(seconds / 60) };
    if (seconds < 86400) return { unit: "hour", n: Math.floor(seconds / 3600) };
    return { unit: "day", n: Math.floor(seconds / 86400) };
  }

  /* Where a pin's block sits in the loaded history (chronological list), or
   * -1. Exact id first (twin blocks: the one with the same time, else the
   * newest); a pin made from the glance covers a run of same-role turns
   * joined with a blank line, so its FIRST member is the fallback. */
  function findTurnIndex(turns, pin) {
    if (!turns || !turns.length || !pin) return -1;
    var role = roleOfKind(pin.kind);
    if (!role) return -1;
    var hits = [];
    for (var i = 0; i < turns.length; i++) {
      var turn = turns[i];
      if (turn && turn.role === role && itemId(turn.role, turn.text) === pin.item_id) hits.push(i);
    }
    if (hits.length) {
      if (pin.ts) {
        for (var h = 0; h < hits.length; h++) {
          if (turns[hits[h]].created_at === pin.ts) return hits[h];
        }
      }
      return hits[hits.length - 1];
    }
    var text = typeof pin.text === "string" ? pin.text : "";
    for (var j = 0; j < turns.length; j++) {
      var t0 = turns[j];
      if (!t0 || t0.role !== role || typeof t0.text !== "string" || !t0.text) continue;
      if (text.indexOf(t0.text + "\n\n") === 0) return j;
    }
    return -1;
  }

  /* The hold gesture: a press that stays put for `delay` ms fires onHold;
   * moving past `slop` (a scroll) or lifting early cancels it. Timer seams
   * are injectable so the Node suite never sleeps. */
  function createHold(options) {
    options = options || {};
    var delay = options.delay || HOLD_MS;
    var slop = options.slop || HOLD_SLOP_PX;
    var setTimer = options.setTimer || function (fn, ms) { return setTimeout(fn, ms); };
    var clearTimer = options.clearTimer || function (id) { clearTimeout(id); };
    var onHold = options.onHold || function () {};
    var timer = null;
    var origin = null;
    var fired = false;

    function cancel() {
      if (timer !== null) { clearTimer(timer); timer = null; }
      origin = null;
    }

    return {
      start: function (x, y, payload) {
        cancel();
        fired = false;
        origin = { x: x, y: y };
        timer = setTimer(function () {
          timer = null;
          fired = true;
          var at = origin || { x: x, y: y };
          origin = null;
          onHold(at.x, at.y, payload);
        }, delay);
      },
      move: function (x, y) {
        if (timer === null || !origin) return;
        var dx = x - origin.x;
        var dy = y - origin.y;
        if (Math.sqrt(dx * dx + dy * dy) > slop) cancel();
      },
      end: function () {
        var was = fired;
        fired = false;
        cancel();
        return was;
      },
      cancel: cancel,
      active: function () { return timer !== null; }
    };
  }

  /* ---- the optimistic model ---------------------------------------------- */

  function readDetail(resp) {
    if (!resp || typeof resp.json !== "function") return Promise.resolve("");
    return resp.json().then(function (body) {
      /* FastAPI refusals carry a plain string detail; a structured detail
       * (a 422 echoing input) is never shown. */
      return body && typeof body.detail === "string" ? body.detail : "";
    }, function () { return ""; });
  }

  function validPin(value) {
    return !!value && typeof value === "object" && typeof value.id === "string" &&
      typeof value.item_id === "string" && typeof value.text === "string" &&
      typeof value.kind === "string";
  }

  function newestFirst(list) {
    return list.slice().sort(function (a, b) {
      return (Number(b.pinned_at) || 0) - (Number(a.pinned_at) || 0);
    });
  }

  function createModel(deps) {
    var http = deps.http;
    var paneOf = deps.paneOf;
    var pane = null;
    var pins = [];
    var byItem = {};
    var loaded = false;
    var loading = false;
    var error = false;
    var max = DEFAULT_MAX;
    var epoch = 0;
    var mutationRevision = 0;
    var pendingMutations = 0;
    var inflight = null;
    var adding = {};
    var listeners = [];

    /* The seam is called synchronously (a request is on the wire the moment
     * the gesture happens); a throwing seam is a failed request. */
    function send(url, options) {
      try { return Promise.resolve(http(url, options)); } catch (err) { return Promise.reject(err); }
    }

    function paneNow() {
      var p = paneOf();
      return typeof p === "string" && p ? p : null;
    }

    function routeFor(target, suffix) {
      return "/pane/" + encodeURIComponent(target) + "/pins" + (suffix || "");
    }

    function reindex() {
      byItem = {};
      for (var i = 0; i < pins.length; i++) byItem[pins[i].item_id] = pins[i];
    }

    function emit() {
      reindex();
      for (var i = 0; i < listeners.length; i++) {
        try { listeners[i](); } catch (err) { /* a painter must never break the model */ }
      }
    }

    function reset() {
      epoch += 1;
      pane = paneNow();
      pins = [];
      loaded = false;
      loading = false;
      error = false;
      inflight = null;
      adding = {};
      mutationRevision = 0;
      pendingMutations = 0;
      emit();
    }

    /* The pane under the cockpit moved: forget what was held for the old one. */
    function syncPane() {
      if (paneNow() === pane) return false;
      reset();
      return true;
    }

    function load() {
      var target = paneNow();
      if (!target) return Promise.resolve({ ok: false, reason: "no_pane" });
      if (target !== pane) reset();
      if (inflight) return inflight;
      var mine = epoch;
      var revision = mutationRevision;
      var overlappedMutation = pendingMutations > 0;
      loading = true;
      emit();
      inflight = send(routeFor(target), { headers: { Accept: "application/json" } })
        .then(function (resp) {
          if (mine !== epoch) return { ok: false, stale: true };
          if (!resp || !resp.ok) {
            error = true;
            return { ok: false, status: resp ? resp.status : 0 };
          }
          return resp.json().then(function (body) {
            if (mine !== epoch) return { ok: false, stale: true };
            /* A snapshot overlapping a local mutation cannot replace our
             * optimistic state, even if the DELETE has not answered yet. */
            if (overlappedMutation || pendingMutations || revision !== mutationRevision) {
              return { ok: false, stale: true };
            }
            var rows = body && Array.isArray(body.pins) ? body.pins.filter(validPin) : [];
            pins = newestFirst(rows);
            if (body && typeof body.max_pins === "number") max = body.max_pins;
            loaded = true;
            error = false;
            return { ok: true };
          }, function () {
            if (mine !== epoch) return { ok: false, stale: true };
            error = true;
            return { ok: false, status: resp.status };
          });
        }, function () {
          if (mine !== epoch) return { ok: false, stale: true };
          error = true;
          return { ok: false, status: 0 };
        })
        .then(function (res) {
          if (mine === epoch) {
            loading = false;
            inflight = null;
            emit();
          }
          return res;
        });
      return inflight;
    }

    function ensureLoaded() {
      if (loaded && paneNow() === pane) return Promise.resolve({ ok: true });
      return load();
    }

    function pinFor(draft) {
      if (!draft) return null;
      return byItem[itemId(draft.role, draft.text)] || null;
    }

    function add(draft) {
      if (!isPinnable(draft)) return Promise.resolve({ ok: false, reason: "not_pinnable" });
      var target = paneNow();
      if (!target) return Promise.resolve({ ok: false, reason: "no_pane" });
      if (target !== pane) reset();
      var id = itemId(draft.role, draft.text);
      if (byItem[id]) return Promise.resolve({ ok: true, existed: true, pin: byItem[id] });
      if (adding[id]) return adding[id];
      var mine = epoch;
      mutationRevision += 1;
      pendingMutations += 1;
      var body = { item_id: id, kind: kindOf(draft.role), text: draft.text.slice(0, MAX_REQUEST_CHARS) };
      if (typeof draft.ts === "string" && draft.ts) body.ts = draft.ts.slice(0, 64);
      var request = send(routeFor(target), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body)
      })
        .then(function (resp) {
          if (resp && resp.ok) {
            return resp.json().then(function (answer) {
              var pin = answer && answer.pin;
              if (!validPin(pin)) return { ok: false, status: resp.status, detail: "" };
              if (mine === epoch && !byItem[pin.item_id]) {
                pins = newestFirst([pin].concat(pins));
                emit();
              }
              return { ok: true, pin: pin };
            }, function () { return { ok: false, status: resp.status, detail: "" }; });
          }
          return readDetail(resp).then(function (detail) {
            return { ok: false, status: resp ? resp.status : 0, detail: detail };
          });
        }, function () { return { ok: false, status: 0, detail: "" }; })
        .then(function (res) {
          if (mine === epoch) {
            pendingMutations -= 1;
            mutationRevision += 1;
          }
          if (adding[id] === request) delete adding[id];
          return res;
        });
      adding[id] = request;
      return request;
    }

    function indexOfPin(pinId) {
      for (var i = 0; i < pins.length; i++) if (pins[i].id === pinId) return i;
      return -1;
    }

    /* Optimistic: the pin leaves the list NOW; a refusal (or a network
     * failure) puts it back where it belongs and says why. */
    function remove(pinId) {
      var at = indexOfPin(pinId);
      if (at < 0) return Promise.resolve({ ok: false, reason: "unknown" });
      if (!PIN_ID_RE.test(pinId)) return Promise.resolve({ ok: false, reason: "invalid" });
      var target = pane;
      if (!target || paneNow() !== target) return Promise.resolve({ ok: false, reason: "pane_changed" });
      var held = pins[at];
      var mine = epoch;
      mutationRevision += 1;
      pendingMutations += 1;
      pins = pins.slice(0, at).concat(pins.slice(at + 1));
      emit();
      return send(routeFor(target, "/" + pinId), { method: "DELETE" })
        .then(function (resp) {
          if (resp && resp.ok) return { ok: true };
          return readDetail(resp).then(function (detail) {
            return { ok: false, status: resp ? resp.status : 0, detail: detail };
          });
        }, function () { return { ok: false, status: 0, detail: "" }; })
        .then(function (res) {
          if (mine === epoch) {
            pendingMutations -= 1;
            mutationRevision += 1;
          }
          if (!res.ok && mine === epoch && indexOfPin(pinId) < 0 && !byItem[held.item_id]) {
            pins = newestFirst(pins.concat([held]));
            emit();
          }
          return res;
        });
    }

    return {
      state: function () {
        return {
          pane: pane, pins: pins.slice(), loaded: loaded, loading: loading,
          error: error, max: max
        };
      },
      load: load,
      ensureLoaded: ensureLoaded,
      add: add,
      remove: remove,
      pinFor: pinFor,
      get: function (pinId) { var i = indexOfPin(pinId); return i < 0 ? null : pins[i]; },
      reset: reset,
      syncPane: syncPane,
      onChange: function (fn) { listeners.push(fn); }
    };
  }

  /* ---- DOM wiring --------------------------------------------------------- */

  function create(deps) {
    var doc = deps.doc;
    var win = deps.win || (doc && doc.defaultView) || global;
    var t = deps.t;
    var now = deps.now || function () { return Date.now(); };
    var containers = deps.containers || [];
    var reveal = deps.reveal || function () { return Promise.resolve(false); };
    var hist = win.history;

    function byId(id) { return doc.getElementById(id); }
    var el = {
      open: byId("pins-open"),
      backdrop: byId("pins-backdrop"),
      sheet: byId("pins-sheet"),
      close: byId("pins-close"),
      list: byId("pins-list"),
      detail: byId("pins-detail"),
      back: byId("pins-detail-back"),
      meta: byId("pins-detail-meta"),
      text: byId("pins-detail-text"),
      show: byId("pins-show"),
      unpin: byId("pins-detail-unpin"),
      menu: byId("pins-menu"),
      menuToggle: byId("pins-menu-toggle"),
      menuList: byId("pins-menu-list"),
      notice: byId("pins-notice")
    };
    for (var key in el) {
      if (Object.prototype.hasOwnProperty.call(el, key) && !el[key]) return null;
    }

    var model = createModel({ http: deps.http, paneOf: deps.paneOf });
    var opened = false;
    var view = "list";
    var detailId = null;
    var menu = null;
    var holdAt = 0;
    var noticeTimer = null;
    var flashTimers = [];

    function setText(node, value) { node.textContent = value; }

    /* ---- notice ---- */

    function notify(text, kind) {
      setText(el.notice, text);
      el.notice.setAttribute("data-kind", kind || "ok");
      el.notice.classList.remove("hidden");
      if (noticeTimer) win.clearTimeout(noticeTimer);
      noticeTimer = win.setTimeout(function () {
        el.notice.classList.add("hidden");
        noticeTimer = null;
      }, NOTICE_MS);
    }

    function refusal(prefix, res) {
      return prefix + (res && res.detail ? " " + res.detail : "");
    }

    /* ---- pin / unpin actions ---- */

    function pinTurn(info) {
      return model.add(info).then(function (res) {
        if (res.ok) {
          if (!res.existed) notify(t("pins.pinned"), "ok");
          return res;
        }
        if (res.reason === "not_pinnable") notify(t("pins.not_pinnable"), "error");
        else notify(refusal(t("pins.pin_failed"), res), "error");
        return res;
      });
    }

    function unpin(pinId) {
      return model.remove(pinId).then(function (res) {
        if (!res.ok && res.reason !== "unknown" && res.reason !== "pane_changed") {
          notify(refusal(t("pins.unpin_failed"), res), "error");
        }
        return res;
      });
    }

    /* ---- age / labels ---- */

    function ageLabel(pin) {
      var age = Pins.ageOf(pin.pinned_at, now());
      if (age.unit === "min") return t("pins.age_min", { n: age.n });
      if (age.unit === "hour") return t("pins.age_hour", { n: age.n });
      if (age.unit === "day") return t("pins.age_day", { n: age.n });
      return t("pins.age_now");
    }

    function whoLabel(pin) {
      return pin.kind === "user" ? t("reader.you") : t("reader.agent");
    }

    /* ---- the sheet: list ---- */

    function line(className, text) {
      var node = doc.createElement("div");
      node.className = className;
      setText(node, text);
      return node;
    }

    function renderList() {
      var st = model.state();
      el.list.setAttribute("aria-busy", st.loading ? "true" : "false");
      el.list.textContent = "";
      if (!st.loaded && st.loading) {
        el.list.appendChild(line("pin-state", t("common.loading")));
        return;
      }
      if (!st.loaded && st.error) {
        el.list.appendChild(line("pin-state", t("pins.load_failed")));
        var retry = doc.createElement("button");
        retry.type = "button";
        retry.className = "pin-retry";
        setText(retry, t("pins.retry"));
        el.list.appendChild(retry);
        return;
      }
      if (!st.pins.length) {
        el.list.appendChild(line("pin-state", t("pins.empty")));
        return;
      }
      for (var i = 0; i < st.pins.length; i++) {
        var pin = st.pins[i];
        var row = doc.createElement("div");
        row.className = "pin-row";
        row.setAttribute("role", "listitem");
        row.setAttribute("data-pin-id", pin.id);
        var open = doc.createElement("button");
        open.type = "button";
        open.className = "pin-open";
        var excerpt = Pins.excerptOf(pin.text);
        open.appendChild(line("pin-excerpt", excerpt.text + (excerpt.truncated && excerpt.text.slice(-1) !== "…" ? " …" : "")));
        var meta = doc.createElement("div");
        meta.className = "pin-meta";
        var who = doc.createElement("span");
        who.className = "pin-who";
        setText(who, whoLabel(pin));
        var when = doc.createElement("span");
        when.className = "pin-time";
        setText(when, ageLabel(pin));
        meta.appendChild(who);
        meta.appendChild(when);
        open.appendChild(meta);
        var del = doc.createElement("button");
        del.type = "button";
        del.className = "pin-unpin";
        del.setAttribute("aria-label", t("pins.unpin"));
        del.setAttribute("title", t("pins.unpin"));
        setText(del, "✕");
        row.appendChild(open);
        row.appendChild(del);
        el.list.appendChild(row);
      }
    }

    /* ---- the sheet: detail ---- */

    function renderDetail() {
      var pin = detailId ? model.get(detailId) : null;
      if (!pin) { showList(false); return; }
      setText(el.meta, whoLabel(pin) + " · " + ageLabel(pin));
      setText(el.text, pin.text);
    }

    function showDetail(pinId) {
      detailId = pinId;
      if (!model.get(pinId)) return;
      view = "detail";
      el.list.classList.add("hidden");
      el.detail.classList.remove("hidden");
      renderDetail();
      focusSafely(el.back);
    }

    function showList(focus) {
      view = "list";
      detailId = null;
      el.detail.classList.add("hidden");
      el.list.classList.remove("hidden");
      if (focus) focusSafely(el.close);
    }

    function focusSafely(node) {
      try { node.focus({ preventScroll: true }); } catch (err) { /* no focus API */ }
    }

    function setSheet(open) {
      el.backdrop.classList.toggle("open", open);
      el.sheet.classList.toggle("open", open);
      if (open) el.sheet.removeAttribute("inert");
      else el.sheet.setAttribute("inert", "");
      el.open.setAttribute("aria-expanded", open ? "true" : "false");
    }

    function openSheet() {
      if (opened) return;
      closeMenu();
      if (!deps.paneOf()) { notify(t("pins.no_pane"), "error"); return; }
      opened = true;
      showList(false);
      setSheet(true);
      renderList();
      try { if (hist) hist.pushState({ herdrPinsSheet: true }, ""); } catch (err) { /* non-http */ }
      focusSafely(el.close);
      model.load();
    }

    function closeSheet(restoreFocus) {
      if (!opened) return;
      opened = false;
      setSheet(false);
      showList(false);
      if (hist && hist.state && hist.state.herdrPinsSheet) hist.back();  // pop our entry; popstate no-ops
      if (restoreFocus !== false) focusSafely(el.open);
    }

    /* Android back already popped our history entry. */
    function closeFromHistory() {
      if (!opened) return;
      opened = false;
      setSheet(false);
      showList(false);
      focusSafely(el.open);
    }

    function escape() {
      if (menu) { closeMenu(); return true; }
      if (!opened) return false;
      if (view === "detail") { showList(true); return true; }
      closeSheet();
      return true;
    }

    function showInChat(pin) {
      closeSheet(false);
      var landed;
      try { landed = Promise.resolve(reveal(pin)); } catch (err) { landed = Promise.resolve(false); }
      return landed.then(function (found) {
        if (!found) notify(t("pins.not_found"), "error");
        return found;
      }, function () {
        notify(t("pins.not_found"), "error");
        return false;
      });
    }

    /* ---- marks ---- */

    function markOf(row) {
      var kids = row.children;
      for (var i = 0; i < kids.length; i++) {
        if (kids[i].classList.contains("pin-mark")) return kids[i];
      }
      return null;
    }

    function setMark(row, on) {
      var mark = markOf(row);
      if (on) {
        row.classList.add("pinned");
        if (!mark) {
          mark = doc.createElement("span");
          mark.className = "pin-mark";
          mark.setAttribute("role", "img");
          mark.setAttribute("aria-label", t("pins.mark_aria"));
          setText(mark, "🔖");
          row.appendChild(mark);
        }
      } else {
        row.classList.remove("pinned");
        if (mark) row.removeChild(mark);
      }
    }

    function paintMarks() {
      if (model.syncPane()) {
        closeMenu();
        if (opened) closeSheet(false);
      }
      var st = model.state();
      var known = st.loaded && st.pins.length > 0;
      for (var c = 0; c < containers.length; c++) {
        var box = containers[c];
        var rows = box.el.children;
        for (var i = 0; i < rows.length; i++) {
          var row = rows[i];
          if (!row.classList || !row.classList.contains(box.rowClass)) continue;
          var info = known ? box.turnAt(row, i) : null;
          setMark(row, !!(info && model.pinFor(info)));
        }
      }
    }

    function flash(row) {
      if (!row) return;
      row.classList.add("pin-flash");
      var id = win.setTimeout(function () { row.classList.remove("pin-flash"); }, FLASH_MS);
      flashTimers.push(id);
    }

    /* ---- the hold / right-click menu ---- */

    function renderMenu() {
      if (!menu) return;
      var st = model.state();
      var pinned = model.pinFor(menu.info);
      var ready = st.loaded;
      var label;
      var enabled = true;
      if (pinned) label = t("pins.unpin");
      else if (!Pins.isPinnable(menu.info)) { label = t("pins.not_pinnable"); enabled = false; }
      else if (!ready) { label = t("pins.checking"); enabled = false; }
      else label = t("pins.pin");
      setText(el.menuToggle, label);
      el.menuToggle.disabled = !enabled;
      el.menuToggle.setAttribute("data-action", pinned ? "unpin" : "pin");
    }

    function closeMenu() {
      if (!menu) return;
      menu = null;
      el.menu.classList.add("hidden");
      el.menu.style.left = "";
      el.menu.style.top = "";
    }

    function placeMenu(x, y) {
      el.menu.classList.remove("hidden");
      var rect = el.menu.getBoundingClientRect();
      var vw = win.innerWidth || 360;
      var vh = win.innerHeight || 640;
      var left = Math.min(Math.max(8, x - rect.width / 2), Math.max(8, vw - rect.width - 8));
      var top = y + 14;
      if (top + rect.height > vh - 8) top = Math.max(8, y - rect.height - 14);
      el.menu.style.left = Math.round(left) + "px";
      el.menu.style.top = Math.round(top) + "px";
    }

    function clearSelection() {
      try {
        var sel = win.getSelection && win.getSelection();
        if (sel && sel.removeAllRanges) sel.removeAllRanges();
      } catch (err) { /* no selection API */ }
    }

    function openMenu(box, row, x, y) {
      if (menu && menu.row === row) return;
      var info = box.turnAt(row, null);
      if (!info) return;
      clearSelection();
      menu = { row: row, info: info };
      renderMenu();
      placeMenu(x, y);
      var mine = menu;
      model.ensureLoaded().then(function (res) {
        if (menu !== mine) return;
        if (!res.ok && !res.stale) {
          closeMenu();
          notify(t("pins.load_failed"), "error");
          return;
        }
        renderMenu();
      });
    }

    function rowOf(box, node) {
      while (node && node !== box.el) {
        if (node.classList && node.classList.contains(box.rowClass) && node.parentNode === box.el) return node;
        node = node.parentNode;
      }
      return null;
    }

    function interactive(node) {
      return !!(node && node.closest && node.closest("button, a, input, textarea, select, summary"));
    }

    function wireContainer(box) {
      var hold = createHold({
        delay: HOLD_MS,
        slop: HOLD_SLOP_PX,
        setTimer: function (fn, ms) { return win.setTimeout(fn, ms); },
        clearTimer: function (id) { win.clearTimeout(id); },
        onHold: function (x, y, row) { openMenu(box, row, x, y); }
      });
      box.el.addEventListener("pointerdown", function (event) {
        if (event.pointerType === "mouse" && event.button !== 0) return;
        if (event.isPrimary === false) return;
        var row = rowOf(box, event.target);
        if (!row || interactive(event.target)) return;
        /* A tap or a scroll asks the server nothing (the read-only card
         * invariant): the list is read when the HOLD fires and the menu
         * needs to know pin vs unpin, or when the sheet opens. */
        hold.start(event.clientX, event.clientY, row);
      });
      box.el.addEventListener("pointermove", function (event) { hold.move(event.clientX, event.clientY); });
      function release() { if (hold.end()) holdAt = now(); }
      box.el.addEventListener("pointerup", release);
      box.el.addEventListener("pointercancel", release);
      box.el.addEventListener("pointerleave", release);
      box.el.addEventListener("scroll", function () { hold.cancel(); });
      box.el.addEventListener("contextmenu", function (event) {
        var row = rowOf(box, event.target);
        if (!row || interactive(event.target)) return;
        event.preventDefault();
        openMenu(box, row, event.clientX, event.clientY);
      });
      /* A hold that released on a button must not also press it. */
      box.el.addEventListener("click", function (event) {
        if (holdAt && now() - holdAt < SWALLOW_CLICK_MS) {
          holdAt = 0;
          event.preventDefault();
          event.stopPropagation();
        }
      }, true);
    }

    for (var c = 0; c < containers.length; c++) wireContainer(containers[c]);

    doc.addEventListener("pointerdown", function (event) {
      if (menu && !el.menu.contains(event.target)) closeMenu();
    }, true);

    el.menuToggle.addEventListener("click", function () {
      if (!menu) return;
      var info = menu.info;
      var pinned = model.pinFor(info);
      closeMenu();
      if (pinned) unpin(pinned.id);
      else pinTurn(info);
    });
    el.menuList.addEventListener("click", function () {
      closeMenu();
      openSheet();
    });

    /* ---- sheet events ---- */

    el.open.addEventListener("click", function () { if (opened) closeSheet(); else openSheet(); });
    el.close.addEventListener("click", function () { closeSheet(); });
    el.backdrop.addEventListener("click", function () { closeSheet(); });
    el.back.addEventListener("click", function () { showList(true); });
    el.show.addEventListener("click", function () {
      var pin = detailId ? model.get(detailId) : null;
      if (pin) showInChat(pin);
    });
    el.unpin.addEventListener("click", function () {
      var id = detailId;
      if (!id) return;
      showList(true);
      unpin(id);
    });
    el.list.addEventListener("click", function (event) {
      var node = event.target;
      if (!node || !node.closest) return;
      if (node.closest("button.pin-retry")) { model.load(); return; }
      var row = node.closest(".pin-row");
      if (!row) return;
      var id = row.getAttribute("data-pin-id");
      if (node.closest("button.pin-unpin")) { unpin(id); return; }
      if (node.closest("button.pin-open")) showDetail(id);
    });
    el.sheet.addEventListener("keydown", function (event) {
      if (event.key !== "Tab") return;
      var nodes = el.sheet.querySelectorAll("button:not([disabled]):not(.hidden)");
      var focusable = [];
      for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].offsetParent !== null || nodes[i] === doc.activeElement) focusable.push(nodes[i]);
      }
      if (!focusable.length) return;
      var first = focusable[0];
      var last = focusable[focusable.length - 1];
      if (event.shiftKey && doc.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && doc.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
    doc.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      if (escape()) event.stopPropagation();
    });
    win.addEventListener("popstate", function () {
      var st = (hist && hist.state) || {};
      if (opened && !st.herdrPinsSheet) closeFromHistory();
    });
    win.addEventListener("resize", closeMenu);

    model.onChange(function () {
      renderMenu();
      if (opened) {
        if (view === "detail") renderDetail();
        renderList();
      }
      paintMarks();
    });

    return {
      model: model,
      open: openSheet,
      close: closeSheet,
      closeFromHistory: closeFromHistory,
      escape: escape,
      isOpen: function () { return opened; },
      paintMarks: paintMarks,
      paneChanged: function () { model.reset(); closeMenu(); if (opened) closeSheet(false); },
      flash: flash,
      notify: notify
    };
  }

  var Pins = {
    itemId: itemId,
    kindOf: kindOf,
    isPinnable: isPinnable,
    excerptOf: excerptOf,
    ageOf: ageOf,
    findTurnIndex: findTurnIndex,
    createHold: createHold,
    createModel: createModel,
    create: create,
    HOLD_MS: HOLD_MS,
    EXCERPT_CHARS: EXCERPT_CHARS,
    MAX_REQUEST_CHARS: MAX_REQUEST_CHARS
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { Pins: Pins };
  } else {
    global.Pins = Pins;
  }
})(typeof window !== "undefined" ? window : globalThis);
