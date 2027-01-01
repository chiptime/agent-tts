/* AtComplete (P132-16) — the composer's «@» file-path autocomplete.
 *
 * While the operator types `@<token>` in the composer's draft, the token
 * is looked up in the pane's workspace through the EXISTING read route
 * `GET /workspace/search?mode=filename&q=<token>&pane_id=<id>` (no
 * backend change) and the matching relative paths are offered in a
 * body-level list; a tap, Enter or Tab swaps the token for the path.
 *
 * ZERO boot traffic: nothing is created, read or requested until a
 * focused draft carries a non-empty «@token» at the caret (S1/S3). The
 * request is debounced (~250 ms) and rides the injected `readFetch`
 * (app.js: the device bearer and the pairing headers), never this
 * module's own network call. Every answer is epoch- and pane-guarded: a
 * close (blur, pane change, Escape, a token that is gone) bumps the epoch
 * and aborts the in-flight request, so a stale answer can never paint —
 * nor land in another pane's draft (S3, the one async-ordering risk). Any
 * 4xx/5xx/network failure just closes the list: no notice, no banner (S4).
 *
 * The ONE draft node moves into #composer-expanded while that layer is
 * open (composer-expanded.js), so the list is a fixed, body-level box that
 * follows the textarea's own bounding rect at every paint, on the side of
 * it that has room: above or below the short inline box, over the lower
 * end of the tall expanded one, like an editor's suggest widget.
 *
 * Rows are TEXT nodes: a path is data, never markup. This module holds
 * everything decidable without the page (the pure parser, sorter and
 * inserter are exported for tests/js) and the list's own DOM; app.js owns
 * the wiring (the bearer-carrying read, the active pane, the pane change).
 */
(function (global) {
  "use strict";

  var DEBOUNCE_MS = 250;
  var WHITESPACE = /\s/;

  /* ---- the pure half -------------------------------------------------- */

  /* The «@token» the caret sits in — `{ start, end, query }` over the
   * WHOLE token (the `@` through the last non-whitespace character before
   * the next whitespace) — or null. A token starts only at the very
   * beginning of the draft or right after whitespace: `foo@bar` is an
   * email address, never a lookup. The caret must be inside the token or
   * right after it. A bare «@» is a token with an empty query (nothing is
   * asked for it). */
  function detectToken(text, caret) {
    var value = String(text == null ? "" : text);
    var at = typeof caret === "number" ? caret : value.length;
    if (!(at >= 1) || at > value.length) return null;
    var start = at - 1;
    while (start >= 0 && !WHITESPACE.test(value.charAt(start))) {
      if (value.charAt(start) === "@") break;
      start--;
    }
    if (start < 0 || value.charAt(start) !== "@") return null;
    if (start > 0 && !WHITESPACE.test(value.charAt(start - 1))) return null;
    var end = at;
    while (end < value.length && !WHITESPACE.test(value.charAt(end))) end++;
    return { start: start, end: end, query: value.slice(start + 1, end) };
  }

  /* One `/workspace/search` result as the list uses it: `{ path, name,
   * isDir }`. A directory is a row flagged `is_dir`/`type: "dir"` or a
   * path ending in `/` (today's `mode=filename` answers files only; the
   * flag keeps the ordering honest for any payload that carries one). */
  function normalizeEntry(row) {
    if (!row || typeof row !== "object") return null;
    var path = typeof row.path === "string" ? row.path : "";
    if (!path) return null;
    var base = path.split("/").filter(Boolean).pop() || path;
    return {
      path: path,
      name: (typeof row.name === "string" && row.name) ? row.name : base,
      isDir: row.is_dir === true || row.type === "dir" || /\/$/.test(path),
    };
  }

  /* Directories first, then shallower paths, then lexicographic. Pure: a
   * fresh normalized list; the input is never touched. */
  function sortEntries(entries) {
    var list = Array.isArray(entries) ? entries : [];
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var entry = normalizeEntry(list[i]);
      if (entry) out.push(entry);
    }
    out.sort(function (a, b) {
      if (a.isDir !== b.isDir) return a.isDir ? -1 : 1;
      var depthA = a.path.split("/").filter(Boolean).length;
      var depthB = b.path.split("/").filter(Boolean).length;
      if (depthA !== depthB) return depthA - depthB;
      return a.path < b.path ? -1 : (a.path > b.path ? 1 : 0);
    });
    return out;
  }

  /* The results of a `GET /workspace/search` answer, normalized and in
   * the server's own order; an unavailable workspace or a malformed body
   * reads as "no match". */
  function entriesFromBody(body) {
    if (!body || typeof body !== "object" || body.available === false) return [];
    var rows = Array.isArray(body.results) ? body.results : [];
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var entry = normalizeEntry(rows[i]);
      if (entry) out.push(entry);
    }
    return out;
  }

  /* The path as it is written into the draft: double-quoted only when it
   * holds whitespace (inner quotes escaped), so a shell-like reader still
   * sees one argument. */
  function quotePath(path) {
    var value = String(path == null ? "" : path);
    return WHITESPACE.test(value) ? '"' + value.replace(/"/g, '\\"') + '"' : value;
  }

  /* The draft after a pick: `[start, end)` becomes the path, exactly one
   * space follows it (one already there counts) and the caret lands right
   * after what was inserted — the next keystroke continues the sentence
   * instead of the path. */
  function applyInsertion(text, range, path) {
    var value = String(text == null ? "" : text);
    var start = Math.max(0, Math.min(range.start, value.length));
    var end = Math.max(start, Math.min(range.end, value.length));
    var inserted = quotePath(path);
    if (!WHITESPACE.test(value.charAt(end))) inserted += " ";
    return {
      text: value.slice(0, start) + inserted + value.slice(end),
      caret: start + inserted.length,
    };
  }

  /* The read contract, verbatim. Null without a query or a pane: there is
   * nothing to ask. */
  function searchUrl(query, paneId) {
    var q = String(query == null ? "" : query);
    var pane = String(paneId == null ? "" : paneId);
    if (!q || !pane) return null;
    return "/workspace/search?mode=filename&q=" + encodeURIComponent(q)
      + "&pane_id=" + encodeURIComponent(pane);
  }

  /* The path split around its first (case-insensitive) occurrence of the
   * typed fragment, so a row can emphasize it with text nodes only. */
  function highlightParts(path, query) {
    var value = String(path == null ? "" : path);
    var q = String(query == null ? "" : query);
    var at = q ? value.toLowerCase().indexOf(q.toLowerCase()) : -1;
    if (at < 0) return [{ text: value, hit: false }];
    var parts = [];
    if (at > 0) parts.push({ text: value.slice(0, at), hit: false });
    parts.push({ text: value.slice(at, at + q.length), hit: true });
    if (at + q.length < value.length) parts.push({ text: value.slice(at + q.length), hit: false });
    return parts;
  }

  /* ---- the controller (DOM against the injected surface) -------------- */

  /* deps: doc, host (the #at-complete listbox), input (the ONE draft
   * <textarea> — it moves into #composer-expanded while that layer is
   * open, and these listeners ride the node), readFetch(url, options),
   * paneId() → the active pane or null, win (the resize listener), and
   * optionally debounceMs and setTimeout/clearTimeout (tests). Returns
   * null without the surface, so a missing module or markup degrades to
   * "no autocomplete" instead of a broken boot. */
  function createAtComplete(deps) {
    var d = deps || {};
    var doc = d.doc;
    var host = d.host;
    var input = d.input;
    var read = d.readFetch;
    var paneId = typeof d.paneId === "function" ? d.paneId : function () { return null; };
    var setTimer = d.setTimeout || function (fn, ms) { return global.setTimeout(fn, ms); };
    var clearTimer = d.clearTimeout || function (id) { global.clearTimeout(id); };
    var MakeAbort = d.AbortController || global.AbortController;
    var debounceMs = typeof d.debounceMs === "number" ? d.debounceMs : DEBOUNCE_MS;
    if (!doc || !host || !input || typeof read !== "function") return null;

    var open = false;
    var visible = [];
    var highlightedAt = 0;
    var lastQuery = "";
    var timer = 0;
    var inFlight = null;
    var epoch = 0;

    function abortInFlight() {
      if (!inFlight) return;
      try { inFlight.abort(); } catch (err) { /* already settled */ }
      inFlight = null;
    }

    function hide() {
      open = false;
      host.classList.add("hidden");
      while (host.firstChild) host.removeChild(host.firstChild);
      visible = [];
      highlightedAt = 0;
    }

    /* Every dismissal path: the pending timer is cancelled, the in-flight
     * request aborted and the epoch bumped, so whatever still arrives is
     * discarded by the guards below. */
    function close() {
      if (timer) { clearTimer(timer); timer = 0; }
      abortInFlight();
      epoch++;
      if (open) hide();
    }

    /* The box follows the draft node's own rect (the node moves between
     * the form and #composer-expanded) and the side with room:
     *  - a short box low on the screen (the desktop composer): the list
     *    hangs ABOVE it, the «/» palette's own spot;
     *  - a short box high on the screen (the phone composer sits on top):
     *    the list hangs BELOW it;
     *  - a tall box (the expanded composer fills the screen): the list
     *    sits over its lower end, like an editor's suggest widget.
     * Its height is capped to the room it actually has, so it never leaves
     * the viewport; a narrow box gets a wider list when the viewport can
     * spare it (paths read as paths). */
    function place() {
      var rect = input.getBoundingClientRect();
      var root = doc.documentElement;
      var viewportWidth = root ? root.clientWidth : global.innerWidth;
      var viewportHeight = root ? root.clientHeight : global.innerHeight;
      if (!viewportWidth || !viewportHeight) return;
      var width = Math.max(rect.width, Math.min(viewportWidth - 12, 280));
      var left = rect.left;
      if (left + width > viewportWidth - 6) left = Math.max(6, viewportWidth - 6 - width);
      var cap = viewportHeight * 0.4;
      var top = null;
      var bottom = null;
      var room = cap;
      var boxBottom = Math.min(rect.bottom, viewportHeight);
      if (rect.height >= viewportHeight * 0.4) {
        bottom = Math.max(6, viewportHeight - boxBottom + 6);
        room = Math.min(cap, boxBottom - 6);
      } else if (rect.top - 6 >= viewportHeight - boxBottom - 6) {
        bottom = Math.max(6, viewportHeight - rect.top + 6);
        room = Math.min(cap, Math.max(0, rect.top - 6));
      } else {
        top = Math.max(6, boxBottom + 6);
        room = Math.min(cap, Math.max(0, viewportHeight - 6 - top));
      }
      host.style.left = left + "px";
      host.style.width = width + "px";
      host.style.top = top === null ? "auto" : top + "px";
      host.style.bottom = bottom === null ? "auto" : bottom + "px";
      host.style.maxHeight = room + "px";
    }

    function item(row, current) {
      var button = doc.createElement("button");
      button.type = "button";
      button.className = "at-item";
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", current ? "true" : "false");
      button.setAttribute("data-path", row.path);
      if (current) button.classList.add("at-current");
      var label = doc.createElement("span");
      label.className = "at-path";
      var parts = highlightParts(row.path, lastQuery);
      for (var i = 0; i < parts.length; i++) {
        var node = doc.createElement(parts[i].hit ? "b" : "span");
        if (parts[i].hit) node.className = "at-hit";
        node.textContent = parts[i].text;
        label.appendChild(node);
      }
      button.appendChild(label);
      button.addEventListener("click", function () { choose(row); });
      return button;
    }

    function paint() {
      while (host.firstChild) host.removeChild(host.firstChild);
      for (var i = 0; i < visible.length; i++) host.appendChild(item(visible[i], i === highlightedAt));
      host.classList.toggle("hidden", !open);
      place();
    }

    function setCurrent(at, on) {
      var button = host.children[at];
      if (!button) return;
      button.classList.toggle("at-current", on);
      button.setAttribute("aria-selected", on ? "true" : "false");
      if (on && typeof button.scrollIntoView === "function") {
        try { button.scrollIntoView({ block: "nearest" }); } catch (err) { /* detached */ }
      }
    }

    function move(delta) {
      if (!visible.length) return;
      var next = (highlightedAt + delta + visible.length) % visible.length;
      if (next === highlightedAt) return;
      setCurrent(highlightedAt, false);
      setCurrent(next, true);
      highlightedAt = next;
    }

    function choose(row) {
      if (!open || !row) return;
      /* The token is re-read at pick time: if the caret left it (a tap
       * elsewhere, a programmatic edit), nothing is inserted rather than
       * a path at a stale range. */
      var token = detectToken(input.value, input.selectionStart);
      close();
      if (!token) return;
      var next = applyInsertion(input.value, token, row.path);
      input.value = next.text;
      try { input.setSelectionRange(next.caret, next.caret); } catch (err) { /* detached */ }
      try { input.focus({ preventScroll: true }); }
      catch (err) { try { input.focus(); } catch (err2) { /* detached */ } }
      /* The draft changed without a keystroke: fire the honest `input` so
       * the composer's own listeners (the autogrow in app.js, the sent
       * chips) see the new value — the attachments.js convention after a
       * marker. */
      if (typeof global.Event === "function") {
        input.dispatchEvent(new global.Event("input", { bubbles: true }));
      }
    }

    /* A new token: the previous timer and request are superseded (the
     * epoch moves on) while a list that is already showing keeps its rows
     * until the new answer lands — no flicker while typing. */
    function schedule(token) {
      if (timer) { clearTimer(timer); timer = 0; }
      abortInFlight();
      var reqEpoch = ++epoch;
      var reqPane = paneId();
      if (!token.query || !reqPane) { close(); return; }
      timer = setTimer(function () {
        timer = 0;
        var controller = typeof MakeAbort === "function" ? new MakeAbort() : null;
        inFlight = controller;
        var options = { method: "GET", cache: "no-store" };
        if (controller) options.signal = controller.signal;
        var running;
        try { running = read(searchUrl(token.query, reqPane), options); }
        catch (err) { running = Promise.reject(err); }
        Promise.resolve(running).then(function (resp) {
          if (reqEpoch !== epoch) return;
          if (!resp || !resp.ok) throw new Error("http " + (resp && resp.status));
          return resp.json();
        }).then(function (body) {
          if (reqEpoch !== epoch) return;                /* closed or superseded */
          if (paneId() !== reqPane) { close(); return; } /* the composer moved on */
          inFlight = null;
          var rows = sortEntries(entriesFromBody(body));
          if (!rows.length) { hide(); return; }
          visible = rows;
          highlightedAt = 0;
          lastQuery = token.query;
          open = true;
          paint();
        }).catch(function () {
          /* 4xx / 5xx / network / abort / malformed body: the list simply
           * goes away. No notice, no banner (S4). */
          if (reqEpoch === epoch) { inFlight = null; hide(); }
        });
      }, debounceMs);
    }

    function onInput() {
      /* Only the focused draft asks: a value change behind an unfocused
       * composer (a draft swap, an append) is not typing. */
      var token = doc.activeElement === input
        ? detectToken(input.value, input.selectionStart) : null;
      if (!token || !token.query) { close(); return; }
      if (open) place(); /* the inline box may have grown a line */
      schedule(token);
    }

    function onKeydown(event) {
      if (!open || event.defaultPrevented) return; /* the «/» palette owns its own keys */
      if (event.isComposing || event.keyCode === 229) return; /* an IME candidate */
      var key = event.key;
      if (key === "ArrowDown" || key === "ArrowUp") {
        event.preventDefault();
        move(key === "ArrowDown" ? 1 : -1);
      } else if (key === "Enter" || key === "Tab") {
        if (!visible.length) return;
        /* The list owns this Enter: the composer form must not submit
         * behind it, and Tab keeps the focus on the draft. */
        event.preventDefault();
        choose(visible[highlightedAt]);
      } else if (key === "Escape") {
        event.preventDefault();
        close();
      }
    }

    input.addEventListener("input", onInput);
    input.addEventListener("keydown", onKeydown);
    input.addEventListener("blur", function () { close(); });
    /* A press on a row must not pull the focus out of the draft: only the
     * focus side effect of mousedown is cancelled — the click still fires. */
    host.addEventListener("mousedown", function (event) { event.preventDefault(); });
    if (d.win && typeof d.win.addEventListener === "function") {
      d.win.addEventListener("resize", function () { if (open) place(); });
    }

    return {
      close: close,
      isOpen: function () { return open; },
    };
  }

  var api = {
    detectToken: detectToken,
    sortEntries: sortEntries,
    entriesFromBody: entriesFromBody,
    quotePath: quotePath,
    applyInsertion: applyInsertion,
    searchUrl: searchUrl,
    highlightParts: highlightParts,
    createAtComplete: createAtComplete,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.AtComplete = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
