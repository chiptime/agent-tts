/* Diff comments (P132-25) — the per-pane comment basket. PURE logic.
 *
 * The store behind the «Ficheros» diff comments: a basket per pane in
 * sessionStorage (key `herdr:diff-comments:v1:<pane-id>`), capped at
 * 200 comments, with every storage access behind try/catch (Safari
 * private mode, a full quota, a browser that denies access). The
 * formatting reuses DiffModel.formatComment, so the quote block the
 * composer receives is the one P132-23 pinned. Nothing here touches the
 * DOM: cockpit.js owns selection, the sheet and the chips.
 *
 * The storage is injectable: every function takes it as its last
 * argument and falls back to the page's sessionStorage, so tests/js
 * pins the behaviour without a browser.
 *
 * Oracle parity with Collie 1.32.4: web/src/lib/diff-comment-store.ts
 * (the 200 cap, the try/catch discipline). The comment shape is the one
 * DiffModel.formatComment reads — {repo, path, rows, note} — plus a
 * stable id and the row keys DiffModel.diffRowKey produced at selection
 * time, so a re-painted diff can find the anchor again.
 */
(function (global) {
  "use strict";

  var STORAGE_PREFIX = "herdr:diff-comments:v1:";
  var MAX_COMMENTS = 200;
  var CODE_KINDS = { add: 1, del: 1, ctx: 1 };

  var DiffModel = (typeof module !== "undefined" && module.exports && typeof require === "function")
    ? require("./diff-model.js")
    : (global && global.DiffModel) || null;

  function keyFor(paneId) {
    return STORAGE_PREFIX + String(paneId == null ? "" : paneId);
  }

  /* The page's sessionStorage, or null when there is none or the access
   * itself is refused (a sandboxed frame throws on the property read). */
  function defaultStorage() {
    try {
      return typeof sessionStorage !== "undefined" ? sessionStorage : null;
    } catch (_) {
      return null;
    }
  }

  /* An explicit undefined means "the page's storage"; an explicit null
   * means "no storage" (the suite, or a caller that already knows). */
  function storageFor(storage) {
    if (storage === undefined) return defaultStorage();
    return storage || null;
  }

  function finite(value) {
    if (value == null || value === "") return null;
    var n = Number(value);
    return isFinite(n) ? n : null;
  }

  var seq = 0;

  /* A stable, collision-free id: time, a process counter and a random
   * tail. Two comments saved in the same millisecond still differ. */
  function nextId(now, random) {
    var t = typeof now === "function" ? now() : Date.now();
    var r = typeof random === "function" ? random() : Math.random();
    seq = (seq + 1) % 1296;
    return "dc" + t.toString(36) + "-" + seq.toString(36) + "-" +
      Math.floor(r * 1679616).toString(36);
  }

  /* One selected diff row as the basket keeps it: its DiffModel
   * coordinates plus the key the painter anchored it by. Only code rows
   * are commentable (a hunk or file header is not a line). */
  function normalizeRow(row) {
    if (!row || typeof row !== "object") return null;
    if (!CODE_KINDS[row.kind]) return null;
    if (typeof row.key !== "string" || !row.key) return null;
    return {
      key: row.key,
      kind: row.kind,
      oldNo: finite(row.oldNo),
      newNo: finite(row.newNo),
      text: String(row.text == null ? "" : row.text),
    };
  }

  /* A comment is its note over at least one code row; anything else is
   * not a comment and normalizes to null (dropped on load, refused on
   * add). Path and repo are display data for the quote header. */
  function normalize(comment) {
    if (!comment || typeof comment !== "object") return null;
    var note = typeof comment.note === "string" ? comment.note : "";
    if (!note.trim()) return null;
    var src = Array.isArray(comment.rows) ? comment.rows : [];
    var rows = [];
    for (var i = 0; i < src.length; i += 1) {
      var row = normalizeRow(src[i]);
      if (row) rows.push(row);
    }
    if (rows.length === 0) return null;
    return {
      id: typeof comment.id === "string" && comment.id ? comment.id : nextId(),
      repo: typeof comment.repo === "string" && comment.repo ? comment.repo : null,
      path: typeof comment.path === "string" ? comment.path : "",
      rows: rows,
      note: note,
      createdAt: finite(comment.createdAt) || Date.now(),
    };
  }

  /* readBasket: the list plus whether the storage answered at all. */
  function readBasket(paneId, store) {
    if (!store) return { list: [], ok: false };
    var raw;
    try {
      raw = store.getItem(keyFor(paneId));
    } catch (_) {
      return { list: [], ok: false };
    }
    if (!raw) return { list: [], ok: true };
    var data;
    try {
      data = JSON.parse(raw);
    } catch (_) {
      return { list: [], ok: true };
    }
    var list = [];
    if (Array.isArray(data)) {
      for (var i = 0; i < data.length && list.length < MAX_COMMENTS; i += 1) {
        var clean = normalize(data[i]);
        if (clean) list.push(clean);
      }
    }
    return { list: list, ok: true };
  }

  function load(paneId, storage) {
    return readBasket(paneId, storageFor(storage)).list;
  }

  /* An empty basket removes its key rather than storing "[]". */
  function save(paneId, comments, storage) {
    var store = storageFor(storage);
    if (!store) return false;
    var list = Array.isArray(comments) ? comments : [];
    try {
      if (list.length === 0) store.removeItem(keyFor(paneId));
      else store.setItem(keyFor(paneId), JSON.stringify(list.slice(0, MAX_COMMENTS)));
    } catch (_) {
      return false;
    }
    return true;
  }

  function count(paneId, storage) {
    return load(paneId, storage).length;
  }

  function fail(store, reason) {
    return { ok: false, reason: store ? reason : "storage" };
  }

  /* add: refuses a blank note (S4), a comment without code rows, the
   * 201st comment of a pane (S4) and a storage that will not answer. */
  function add(paneId, comment, storage) {
    var note = comment && typeof comment.note === "string" ? comment.note : "";
    if (!note.trim()) return { ok: false, reason: "empty" };
    var clean = normalize(comment);
    if (!clean) return { ok: false, reason: "invalid" };
    var store = storageFor(storage);
    if (!store) return { ok: false, reason: "storage" };
    var read = readBasket(paneId, store);
    if (!read.ok) return { ok: false, reason: "storage" };
    if (read.list.length >= MAX_COMMENTS) return { ok: false, reason: "cap" };
    read.list.push(clean);
    if (!save(paneId, read.list, store)) return { ok: false, reason: "storage" };
    return { ok: true, comment: clean, count: read.list.length };
  }

  /* update: patch.note and/or patch.rows on one comment by id. */
  function update(paneId, id, patch, storage) {
    var change = patch && typeof patch === "object" ? patch : {};
    var note = typeof change.note === "string" ? change.note : null;
    if (note !== null && !note.trim()) return { ok: false, reason: "empty" };
    var store = storageFor(storage);
    if (!store) return { ok: false, reason: "storage" };
    var read = readBasket(paneId, store);
    if (!read.ok) return { ok: false, reason: "storage" };
    var found = null;
    for (var i = 0; i < read.list.length; i += 1) {
      if (read.list[i].id === id) found = read.list[i];
    }
    if (!found) return { ok: false, reason: "missing" };
    if (Array.isArray(change.rows)) {
      var merged = normalize({
        id: found.id, repo: found.repo, path: change.path || found.path,
        rows: change.rows, note: note !== null ? note : found.note, createdAt: found.createdAt,
      });
      if (!merged) return { ok: false, reason: "invalid" };
      found.rows = merged.rows;
      found.path = merged.path;
    }
    if (note !== null) found.note = note;
    if (!save(paneId, read.list, store)) return { ok: false, reason: "storage" };
    return { ok: true, comment: found };
  }

  function remove(paneId, id, storage) {
    var store = storageFor(storage);
    if (!store) return false;
    var read = readBasket(paneId, store);
    if (!read.ok) return false;
    var kept = [];
    var removed = false;
    for (var i = 0; i < read.list.length; i += 1) {
      if (read.list[i].id === id) removed = true;
      else kept.push(read.list[i]);
    }
    return removed && save(paneId, kept, store);
  }

  function clear(paneId, storage) {
    var store = storageFor(storage);
    if (!store) return false;
    try {
      store.removeItem(keyFor(paneId));
    } catch (_) {
      return false;
    }
    return true;
  }

  /* S5: every basket of every pane, and nothing else. The pairing wipe
   * calls this: the comments quote session text, so they die with the
   * credential. Returns how many keys went (ok false on a refused
   * storage, with the count that did go before the refusal). */
  function clearAll(storage) {
    var store = storageFor(storage);
    if (!store) return { ok: false, removed: 0 };
    var doomed = [];
    var removed = 0;
    try {
      var n = Number(store.length) || 0;
      for (var i = 0; i < n; i += 1) {
        var key = store.key(i);
        if (typeof key === "string" && key.indexOf(STORAGE_PREFIX) === 0) doomed.push(key);
      }
      for (var j = 0; j < doomed.length; j += 1) {
        store.removeItem(doomed[j]);
        removed += 1;
      }
    } catch (_) {
      return { ok: false, removed: removed };
    }
    return { ok: true, removed: removed };
  }

  /* The basket as the composer receives it: every comment as its
   * DiffModel quote block, a blank line between. null when DiffModel is
   * not on the page — the caller must then NOT deliver (an empty text
   * would clear the basket for nothing). */
  function formatAll(comments) {
    if (!DiffModel) return null;
    var list = Array.isArray(comments) ? comments : [];
    var out = [];
    for (var i = 0; i < list.length; i += 1) {
      var clean = normalize(list[i]);
      if (clean) out.push(DiffModel.formatComment(clean));
    }
    return out.join("\n\n");
  }

  var api = {
    MAX_COMMENTS: MAX_COMMENTS,
    STORAGE_PREFIX: STORAGE_PREFIX,
    keyFor: keyFor,
    normalize: normalize,
    nextId: nextId,
    load: load,
    save: save,
    add: add,
    update: update,
    remove: remove,
    clear: clear,
    clearAll: clearAll,
    count: count,
    formatAll: formatAll,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.DiffComments = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
