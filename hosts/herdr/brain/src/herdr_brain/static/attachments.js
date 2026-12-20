/* Attachments (P132-15) — images in the composer: paste, camera, chips.
 *
 * The operator pastes a screenshot or takes a photo; the file is uploaded
 * (POST /pane/upload, P132-14b) and a chip with a real preview appears
 * above the box, while a textual marker `[Imagen #N]` lands at the caret.
 * On send, every marker whose upload finished is swapped for the absolute
 * path the server returned; the agent reads that file. The composer's
 * destructive guard runs on THAT final text (app.js composes first).
 *
 * Two halves, like the other PWA modules:
 *
 *  - PURE helpers + createStore (no DOM, exported for tests/js): marker
 *    numbering, caret insertion, marker→path substitution, the objectURL
 *    lifecycle and the failure text.
 *  - create(deps): the DOM wiring. app.js injects the authenticated write
 *    seam, the translator and the composer input. NOTHING runs at boot:
 *    the first request happens on a user gesture (paste / file chosen).
 *
 * Invariants worth knowing before editing:
 *  - The server decides what a file IS (magic bytes): this module never
 *    pre-filters by name, so a `.svg` or a text file renamed `.png` is
 *    rejected by the server (415/413/400) and that refusal is shown. It
 *    only skips clipboard items that are not image files.
 *  - Every chip owns exactly one objectURL; remove, fail, clear, a pane
 *    change and a confirmed send revoke it (never twice).
 *  - A late upload answer is checked against the epoch it was issued in:
 *    a pane change or a clear bumps it, so an old answer can never put a
 *    path into a new draft.
 *  - Nothing here parses HTML: names, errors and labels are text nodes.
 *  - Only `value`, `selectionStart/End`, `setSelectionRange` and `input`
 *    events of the composer element are used, so a later textarea (P132-13)
 *    is a drop-in.
 */
(function (global) {
  "use strict";

  var MARKER_PREFIX = "[Imagen #";
  var MAX_ATTACHMENTS = 10;
  var DETAIL_LIMIT = 200;

  /* ---- pure helpers ----------------------------------------------------- */

  function marker(n) {
    return MARKER_PREFIX + n + "]";
  }

  function clampIndex(value, length, fallback) {
    var n = typeof value === "number" && isFinite(value) ? Math.floor(value) : fallback;
    if (n < 0) return 0;
    if (n > length) return length;
    return n;
  }

  /* The marker lands where the caret is (a selection is replaced), padded
   * with a space only where it would touch text. The caret ends after the
   * marker and its trailing space, ready to keep typing. */
  function insertMarker(value, start, end, mark) {
    var text = String(value === null || value === undefined ? "" : value);
    var from = clampIndex(start, text.length, text.length);
    var to = clampIndex(end, text.length, from);
    if (to < from) { var swap = from; from = to; to = swap; }
    var before = text.slice(0, from);
    var after = text.slice(to);
    var lead = before && !/\s$/.test(before) ? " " : "";
    var trail = !after || !/^\s/.test(after) ? " " : "";
    var inserted = lead + mark + trail;
    /* An existing space right after the marker is skipped by the caret. */
    var skip = !trail && after.charAt(0) === " " ? 1 : 0;
    return { value: before + inserted + after, caret: before.length + inserted.length + skip };
  }

  /* Drops the FIRST occurrence of a marker and one neighbouring space, so
   * removing a chip leaves no double space behind. `[Imagen #1]` never
   * matches inside `[Imagen #10]`: the closing bracket is part of it. */
  function removeMarker(value, mark) {
    var text = String(value === null || value === undefined ? "" : value);
    var at = text.indexOf(mark);
    if (at === -1) return text;
    var from = at;
    var to = at + mark.length;
    if (text.charAt(to) === " ") to += 1;
    else if (from > 0 && text.charAt(from - 1) === " ") from -= 1;
    return text.slice(0, from) + text.slice(to);
  }

  /* Literal replace of every occurrence — never a regex or a replacement
   * pattern, so a path holding `$&` or `$1` stays exactly what it is. */
  function replaceAll(text, needle, replacement) {
    return text.split(needle).join(replacement);
  }

  /* What a refused upload says: the HTTP status and the server's own FIXED
   * text (the route never echoes the filename or a path). A structured or
   * missing detail degrades to the status alone. */
  function describeFailure(status, body) {
    var detail = body && typeof body.detail === "string" ? body.detail : "";
    return { status: status, detail: detail.slice(0, DETAIL_LIMIT) };
  }

  /* ---- store: the chips' state, no DOM ----------------------------------- */

  function createStore(deps) {
    var url = deps && deps.url ? deps.url : null;
    var items = [];
    var counter = 0;
    var seq = 0;

    function revoke(item) {
      if (!item.objectUrl) return;
      var u = item.objectUrl;
      item.objectUrl = "";
      try { if (url) url.revoke(u); } catch (err) { /* revoking is best effort */ }
    }

    function indexOf(id) {
      for (var i = 0; i < items.length; i++) if (items[i].id === id) return i;
      return -1;
    }

    function add(file) {
      counter += 1;
      seq += 1;
      var objectUrl = "";
      try { if (url) objectUrl = url.create(file) || ""; } catch (err) { objectUrl = ""; }
      var item = {
        id: "att" + seq,
        n: counter,
        marker: marker(counter),
        file: file,
        objectUrl: objectUrl,
        state: "uploading",
        path: "",
      };
      items.push(item);
      return item;
    }

    function remove(id) {
      var at = indexOf(id);
      if (at === -1) return null;
      var item = items.splice(at, 1)[0];
      revoke(item);
      return item;
    }

    /* The upload answered with a usable path: the chip is ready. */
    function ready(id, body) {
      var at = indexOf(id);
      if (at === -1) return null;
      var path = body && typeof body.path === "string" ? body.path : "";
      if (!path) return null;
      items[at].state = "ready";
      items[at].path = path;
      return items[at];
    }

    /* A refused or failed upload: the chip goes away, its URL is revoked. */
    function fail(id) {
      return remove(id);
    }

    function clear() {
      for (var i = 0; i < items.length; i++) revoke(items[i]);
      items = [];
      counter = 0;
    }

    function has(id) {
      return indexOf(id) !== -1;
    }

    /* The ids of every chip right now: the set a send starts with (a send is
     * held while any upload runs, so they are all ready). */
    function ids() {
      var out = [];
      for (var i = 0; i < items.length; i++) out.push(items[i].id);
      return out;
    }

    /* A confirmed send drops ITS chips only. A chip added while the send was
     * in flight survives (with its URL); once none is left the numbering
     * restarts, like a clear. Returns the survivors. */
    function release(ids) {
      var list = Array.isArray(ids) ? ids : [];
      for (var i = 0; i < list.length; i++) remove(list[i]);
      if (!items.length) counter = 0;
      return items.slice();
    }

    function pending() {
      var n = 0;
      for (var i = 0; i < items.length; i++) if (items[i].state === "uploading") n += 1;
      return n;
    }

    /* The final text: each READY chip's marker becomes its path. A marker
     * with no ready chip (hand-typed, or its upload still running) stays
     * literal — it is never guessed into a path. */
    function compose(text) {
      var out = String(text === null || text === undefined ? "" : text);
      for (var i = 0; i < items.length; i++) {
        if (items[i].state === "ready") out = replaceAll(out, items[i].marker, items[i].path);
      }
      return out;
    }

    return {
      add: add,
      remove: remove,
      ready: ready,
      fail: fail,
      clear: clear,
      pending: pending,
      compose: compose,
      has: has,
      ids: ids,
      release: release,
      list: function () { return items.slice(); },
    };
  }

  /* ---- DOM wiring --------------------------------------------------------- */

  function isImageFile(file) {
    return !!file && typeof file.type === "string" && /^image\//i.test(file.type);
  }

  function create(deps) {
    var doc = deps.doc;
    var input = deps.input;
    var chipsEl = deps.chips;
    var rowEl = deps.row;
    var errorEl = deps.errorEl;
    var cameraBtn = deps.camera;
    var fileInput = deps.fileInput;
    var writeFetch = deps.writeFetch;
    var t = deps.t;
    var toast = deps.toast || function () {};
    var getPane = deps.getPane || function () { return null; };
    var urlApi = deps.url || (typeof URL !== "undefined" ? URL : null);

    var store = createStore({
      url: urlApi && typeof urlApi.createObjectURL === "function"
        ? {
          create: function (file) { return urlApi.createObjectURL(file); },
          revoke: function (u) { urlApi.revokeObjectURL(u); },
        }
        : null,
    });
    var nodes = Object.create(null);
    var epoch = 0;
    var lastPane = null;

    function fire(type) {
      var event;
      try { event = new Event(type, { bubbles: true }); } catch (err) { return; }
      input.dispatchEvent(event);
    }

    function setError(text) {
      if (!errorEl) return;
      errorEl.textContent = text || "";
      errorEl.classList.toggle("hidden", !text);
      refreshRow();
    }

    function refreshRow() {
      if (!rowEl) return;
      var hasError = !!(errorEl && !errorEl.classList.contains("hidden"));
      rowEl.classList.toggle("hidden", store.list().length === 0 && !hasError);
    }

    function labelFor(item) {
      return t("attach.label", { n: item.n });
    }

    function buildNode(item) {
      var node = doc.createElement("span");
      node.className = "attach-chip";
      node.setAttribute("data-attach-id", item.id);
      node.setAttribute("data-marker", item.marker);
      if (item.objectUrl) {
        var img = doc.createElement("img");
        img.className = "attach-thumb";
        img.alt = "";
        img.src = item.objectUrl;
        node.appendChild(img);
      }
      var label = doc.createElement("span");
      label.className = "attach-label";
      node.appendChild(label);
      var btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "attach-remove";
      btn.textContent = "\u00d7";
      btn.addEventListener("click", function () { removeChip(item.id); });
      node.appendChild(btn);
      return node;
    }

    function paintNode(item, node) {
      node.setAttribute("data-state", item.state);
      var label = node.querySelector(".attach-label");
      var text = labelFor(item) + (item.state === "uploading" ? "\u2026" : "");
      if (label.textContent !== text) label.textContent = text;
      var btn = node.querySelector(".attach-remove");
      var aria = t("attach.remove_aria", { label: labelFor(item) });
      btn.setAttribute("aria-label", aria);
      btn.title = aria;
    }

    function render() {
      var list = store.list();
      var live = Object.create(null);
      for (var i = 0; i < list.length; i++) {
        var item = list[i];
        live[item.id] = true;
        var node = nodes[item.id];
        if (!node) {
          node = buildNode(item);
          nodes[item.id] = node;
          chipsEl.appendChild(node);
        }
        paintNode(item, node);
      }
      for (var id in nodes) {
        if (!live[id]) {
          if (nodes[id].parentNode) nodes[id].parentNode.removeChild(nodes[id]);
          delete nodes[id];
        }
      }
      refreshRow();
    }

    function stripMarker(mark) {
      var before = input.value;
      var after = removeMarker(before, mark);
      if (after === before) return;
      var caret = input.selectionStart;
      input.value = after;
      var at = Math.min(typeof caret === "number" ? caret : after.length, after.length);
      try { input.setSelectionRange(at, at); } catch (err) { /* detached */ }
      fire("input");
    }

    function removeChip(id) {
      var item = store.remove(id);
      if (!item) return;
      stripMarker(item.marker);
      render();
    }

    function showFailure(failure) {
      var text = failure.detail
        ? t("attach.fail", { status: failure.status, detail: failure.detail })
        : t("attach.fail_status", { status: failure.status });
      setError(text);
      toast(text, 6000);
    }

    function dropFailed(item, message) {
      var gone = store.fail(item.id);
      if (gone) stripMarker(gone.marker);
      render();
      setError(message);
      toast(message, 6000);
    }

    function upload(item, paneId, myEpoch) {
      var form = new FormData();
      form.append("pane_id", paneId);
      form.append("file", item.file, item.file && item.file.name ? item.file.name : "attachment");
      writeFetch("/pane/upload", { method: "POST", body: form })
        .then(function (resp) {
          var settle = resp.json().then(
            function (body) { return body; },
            function () { return null; }
          );
          return settle.then(function (body) {
            /* A chip removed while its upload ran has nothing left to say:
             * no error line, no toast, no state. */
            if (myEpoch !== epoch || !store.has(item.id)) return;
            if (resp.ok && store.ready(item.id, body)) {
              render();
              return;
            }
            if (resp.ok) {
              dropFailed(item, t("attach.fail_status", { status: resp.status }));
              return;
            }
            var failure = describeFailure(resp.status, body);
            var gone = store.fail(item.id);
            if (gone) stripMarker(gone.marker);
            render();
            showFailure(failure);
          });
        })
        .catch(function () {
          if (myEpoch !== epoch || !store.has(item.id)) return;
          dropFailed(item, t("attach.fail_offline"));
        });
    }

    function attach(files) {
      var paneId = getPane();
      if (!paneId || !files || !files.length) return;
      setError("");
      for (var i = 0; i < files.length; i++) {
        if (store.list().length >= MAX_ATTACHMENTS) {
          var limit = t("attach.limit", { max: MAX_ATTACHMENTS });
          setError(limit);
          toast(limit, 4000);
          break;
        }
        var item = store.add(files[i]);
        var start = typeof input.selectionStart === "number" ? input.selectionStart : input.value.length;
        var end = typeof input.selectionEnd === "number" ? input.selectionEnd : start;
        var out = insertMarker(input.value, start, end, item.marker);
        input.value = out.value;
        try { input.setSelectionRange(out.caret, out.caret); } catch (err) { /* detached */ }
        fire("input");
        upload(item, paneId, epoch);
      }
      render();
    }

    function onPaste(event) {
      var data = event && event.clipboardData;
      if (!data || !data.items) return;
      var files = [];
      for (var i = 0; i < data.items.length; i++) {
        var entry = data.items[i];
        if (entry && entry.kind === "file" && /^image\//i.test(entry.type || "")) {
          var file = entry.getAsFile();
          if (file) files.push(file);
        }
      }
      if (!files.length) return;
      /* Text wins: a spreadsheet cell copies text AND a rendering of it. */
      var text = typeof data.getData === "function" ? data.getData("text/plain") : "";
      if (text) return;
      event.preventDefault();
      attach(files);
    }

    input.addEventListener("paste", onPaste);

    if (cameraBtn && fileInput) {
      /* The button must not steal the composer's focus: the strip that
       * holds it only exists while the composer is focused. */
      cameraBtn.addEventListener("mousedown", function (event) { event.preventDefault(); });
      cameraBtn.addEventListener("click", function () { fileInput.click(); });
      fileInput.addEventListener("change", function () {
        var picked = [];
        var list = fileInput.files || [];
        for (var i = 0; i < list.length; i++) picked.push(list[i]);
        /* Reset so choosing the same photo again fires `change` again. */
        try { fileInput.value = ""; } catch (err) { /* detached */ }
        attach(picked);
      });
    }

    /* A pane change (or the composer going away) drops the draft's chips:
     * the composer clears its text on the same edge, and an answer still in
     * flight belongs to a draft that no longer exists. */
    function setPane(paneId) {
      var next = paneId || null;
      if (next === lastPane) return;
      lastPane = next;
      clear();
    }

    /* A confirmed send: drop the chips it carried, keep the ones added since
     * and put THEIR markers back in the (just emptied) box, so a surviving
     * attachment is still referenced by the next send. In-flight uploads of
     * the survivors stay valid (no epoch bump). */
    function release(ids) {
      var left = store.release(ids);
      setError("");
      render();
      if (!left.length) return;
      var marks = [];
      for (var i = 0; i < left.length; i++) {
        if (input.value.indexOf(left[i].marker) === -1) marks.push(left[i].marker);
      }
      if (!marks.length) return;
      var text = marks.join(" ") + " ";
      input.value = input.value ? input.value + (/\s$/.test(input.value) ? "" : " ") + text : text;
      try { input.setSelectionRange(input.value.length, input.value.length); } catch (err) { /* detached */ }
      fire("input");
    }

    function clear() {
      epoch += 1;
      store.clear();
      setError("");
      render();
    }

    render();

    return {
      setPane: setPane,
      clear: clear,
      release: release,
      ids: function () { return store.ids(); },
      compose: function (text) { return store.compose(text); },
      pending: function () { return store.pending(); },
      count: function () { return store.list().length; },
      attach: attach,
    };
  }

  var api = {
    MAX_ATTACHMENTS: MAX_ATTACHMENTS,
    marker: marker,
    insertMarker: insertMarker,
    removeMarker: removeMarker,
    describeFailure: describeFailure,
    isImageFile: isImageFile,
    createStore: createStore,
    create: create,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Attachments = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
