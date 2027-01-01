/* HoldQueue (P132-19) — the composer's local Held queue.
 *
 * While the composer's pane is `working`, «Retener» stages the draft as
 * a row above the composer with ZERO HTTP requests; each row later offers
 * «Enviar ahora», «Steer» or «Cancelar». Nothing here talks to the
 * network or to `/pane/reply`: app.js hands a row's delivery to the
 * VERIFIED `sendComposerReply` path (destructive guard on the final text,
 * the POST, the receipt and the one tracker card per pane) and this
 * module only decides WHEN a row leaves the strip — never before the
 * delivery settled ok, so a refused guard card or a failed POST keeps
 * the text (fail-closed, nothing is lost).
 *
 * The pure half is an injectable sessionStorage store keyed
 * `herdr:hold-queue:v1:<pane-id>` with the limits of `PaneReplyRequest`
 * (at most 3 items per pane, 8000 chars each; a 4th or an over-long one
 * is refused with an honest reason, never dropped silently) plus the
 * strip's collapse model (one row shows as is; two or more collapse to
 * the top row + «Ver todas (N)»). Every storage access is try/catch
 * guarded: a refused storage answers `reason: "storage"`, it never
 * throws and never pretends the item was held. `load` sanitizes whatever
 * a hostile or corrupt store holds.
 *
 * The controller paints rows as TEXT nodes — a held draft is data, never
 * markup — and creates every button as `type="button"`: the strip lives
 * inside the composer <form>, where a bare button would submit. Every
 * control is a >=44px target and the text is clamped to 3 lines by the
 * page's CSS. app.js owns the wiring (the active pane, the working
 * state, the delivery, the restore into the draft).
 *
 * Oracle parity: collie:web/src/components/composer-held.tsx (rows from
 * the store, Cancel returns the words to the box, collapse with Show
 * all); the sessionStorage shape follows diff-comments.js so the pairing
 * wipe clears both with the same seam.
 */
(function (global) {
  "use strict";

  var MAX_ITEMS = 3;
  var MAX_CHARS = 8000;
  var STORAGE_PREFIX = "herdr:hold-queue:v1:";

  /* ---- the pure half -------------------------------------------------- */

  function keyFor(paneId) {
    return STORAGE_PREFIX + String(paneId == null ? "" : paneId);
  }

  /* The text as the queue keeps it: the draft's edges trimmed, every
   * inner line break kept (the composer is multiline since P132-13). */
  function normalizeText(text) {
    return String(text == null ? "" : text).trim();
  }

  /* The first rule the text breaks against the CURRENT queue, or null
   * when it may be held. Order is the honest one: an empty draft is a
   * no-op, an over-long text names itself before the count does. */
  function validate(items, text) {
    var value = normalizeText(text);
    if (!value) return { reason: "empty" };
    if (value.length > MAX_CHARS) return { reason: "too_long" };
    var count = Array.isArray(items) ? items.length : 0;
    if (count >= MAX_ITEMS) return { reason: "full" };
    return null;
  }

  var idCounter = 0;
  /* Unique inside a pane across reloads (time + counter + random). */
  function nextId() {
    idCounter = (idCounter + 1) % 1296;
    return Date.now().toString(36) + "-" + idCounter.toString(36) + "-"
      + Math.random().toString(36).slice(2, 6);
  }

  /* The injected store, else the page's sessionStorage, else null. */
  function storageFor(storage) {
    if (storage) return storage;
    try {
      return typeof sessionStorage !== "undefined" ? sessionStorage : null;
    } catch (_) {
      return null;
    }
  }

  /* null: nothing stored / no store. undefined: the store refused. */
  function readRaw(paneId, store) {
    if (!store || paneId == null || paneId === "") return null;
    try { return store.getItem(keyFor(paneId)); }
    catch (_) { return undefined; }
  }

  function writeRaw(paneId, items, store) {
    if (!store) return false;
    try {
      if (!items || !items.length) store.removeItem(keyFor(paneId));
      else store.setItem(keyFor(paneId), JSON.stringify(items));
      return true;
    } catch (_) {
      return false;
    }
  }

  /* Whatever the store holds, as rows the strip may paint: objects with a
   * non-empty normalized text of at most MAX_CHARS, at most MAX_ITEMS of
   * them, in stored order. Anything else is dropped — a row without an id
   * gets one, so remove() always has a handle. */
  function sanitize(list) {
    var out = [];
    if (!Array.isArray(list)) return out;
    for (var i = 0; i < list.length && out.length < MAX_ITEMS; i += 1) {
      var row = list[i];
      if (!row || typeof row !== "object") continue;
      var text = normalizeText(row.text);
      if (!text || text.length > MAX_CHARS) continue;
      out.push({
        id: (typeof row.id === "string" && row.id) ? row.id : nextId(),
        text: text,
        at: (typeof row.at === "number" && isFinite(row.at)) ? row.at : Date.now(),
      });
    }
    return out;
  }

  function parse(raw) {
    if (typeof raw !== "string" || !raw) return [];
    try {
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch (_) {
      return [];
    }
  }

  /* The pane's queue, or [] when nothing is stored or the store refused. */
  function load(paneId, storage) {
    var raw = readRaw(paneId, storageFor(storage));
    if (raw === undefined) return [];
    return sanitize(parse(raw));
  }

  function save(paneId, items, storage) {
    return writeRaw(paneId, Array.isArray(items) ? items : [], storageFor(storage));
  }

  /* Stage one text. `{ ok, item, items }` on success; on refusal
   * `{ ok: false, reason, items }` with reason one of empty | too_long |
   * full | storage, and the stored queue untouched. */
  function add(paneId, text, storage) {
    var store = storageFor(storage);
    var value = normalizeText(text);
    var raw = readRaw(paneId, store);
    if (raw === undefined) return { ok: false, reason: "storage", items: [] };
    var items = sanitize(parse(raw));
    var broken = validate(items, value);
    if (broken) return { ok: false, reason: broken.reason, items: items };
    var item = { id: nextId(), text: value, at: Date.now() };
    items.push(item);
    if (!writeRaw(paneId, items, store)) return { ok: false, reason: "storage", items: [] };
    return { ok: true, item: item, items: items };
  }

  /* Take one row out by id. `{ ok, removed, items }`; a missing id or a
   * refused store answers ok false with removed null and nothing lost. */
  function remove(paneId, id, storage) {
    var store = storageFor(storage);
    var raw = readRaw(paneId, store);
    if (raw === undefined) return { ok: false, reason: "storage", items: [], removed: null };
    var items = sanitize(parse(raw));
    var kept = [];
    var removedItem = null;
    for (var i = 0; i < items.length; i += 1) {
      if (removedItem === null && items[i].id === id) removedItem = items[i];
      else kept.push(items[i]);
    }
    if (!removedItem) return { ok: false, reason: "missing", items: items, removed: null };
    if (!writeRaw(paneId, kept, store)) return { ok: false, reason: "storage", items: items, removed: null };
    return { ok: true, items: kept, removed: removedItem };
  }

  /* S6: every pane's queue, and nothing else. The pairing wipe calls
   * this: a held draft quotes what the operator typed, so it dies with
   * the credential (the DiffComments.clearAll seam). Returns how many
   * keys went (ok false on a refused storage). */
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

  /* What the strip paints: one row shows as is; two or more collapse to
   * the TOP row (the next to go out) plus the «Ver todas (N)» toggle
   * until the operator expands. Pure. */
  function stripModel(items, expanded) {
    var list = Array.isArray(items) ? items : [];
    var count = list.length;
    var showAll = count >= 2;
    var collapsed = showAll && !expanded;
    return {
      rows: collapsed ? [list[0]] : list.slice(),
      count: count,
      collapsed: collapsed,
      showAll: showAll,
    };
  }

  /* ---- the strip controller ------------------------------------------- */

  /* deps: { doc, strip, holdBtn, storage?, t, toast, getPane,
   *         deliver(item, steer, done), restore(item), onRepaint? }
   *   - t(key, vars): the page's i18n.
   *   - toast(text, ms).
   *   - getPane(): the composer's pane right now (null when hidden).
   *   - deliver(item, steer, done): app.js runs the verified send;
   *     done({ ok, status, detail }) settles it (ok true only when the
   *     POST landed). The seam owns any failure toast.
   *   - restore(item): app.js returns the text to the composer
   *     (ComposerDraft.append); false means refused — the row then stays.
   *   - onRepaint(): after every paint, so the page's floating chrome
   *     that is placed against the composer's edge follows its new height.
   * The strip element is cleared and rebuilt on every paint; the Retener
   * button is only shown/hidden here (app.js binds its click). */
  function createHoldQueue(deps) {
    var doc = deps.doc;
    var strip = deps.strip;
    var holdBtn = deps.holdBtn;
    var storage = deps.storage || undefined;
    var t = typeof deps.t === "function" ? deps.t : function (key) { return key; };
    var toast = typeof deps.toast === "function" ? deps.toast : function () {};
    var getPane = typeof deps.getPane === "function" ? deps.getPane : function () { return null; };
    /* Called after every paint: the composer's height just changed, and
     * the page's floating chrome (sent.js places #sent-bar at the
     * composer's bottom edge) must follow or it lands on the textarea. */
    var onRepaint = typeof deps.onRepaint === "function" ? deps.onRepaint : null;
    var currentPane = null;
    var items = [];
    var expanded = false;
    var inFlight = false;

    function button(cls, label, onClick) {
      var btn = doc.createElement("button");
      btn.className = cls;
      btn.setAttribute("type", "button");
      btn.textContent = label;
      btn.addEventListener("click", onClick);
      return btn;
    }

    /* Take one row out of ONE pane's queue. The pane is the one the row
     * was tapped in (captured at deliver time), so a pane switch while
     * the POST is in flight can never leave a sent row behind in its
     * owner's queue; the painted list follows only when it is the pane
     * on screen. */
    function removeById(id, paneId) {
      var owner = paneId == null ? currentPane : String(paneId);
      var result = remove(owner, id, storage);
      if (owner === currentPane) items = result.items || [];
      repaint();
      return result;
    }

    /* «Enviar ahora» / «Steer»: the row leaves only when app.js reports
     * the POST landed. One delivery at a time; a second tap while one is
     * in flight is ignored (app.js would refuse it anyway). */
    function deliver(item, steer, row) {
      if (inFlight) return;
      inFlight = true;
      var owner = currentPane;
      if (row) {
        row.classList.add("hold-busy");
        row.setAttribute("aria-busy", "true");
        var actions = row.children[row.children.length - 1];
        for (var i = 0; actions && i < actions.children.length; i += 1) actions.children[i].disabled = true;
      }
      deps.deliver(item, steer, function (settled) {
        inFlight = false;
        if (settled && settled.ok) removeById(item.id, owner);
        else repaint();
      });
    }

    /* «Cancelar»: the text goes back to the composer first; only a
     * restore that appends it lets the row go (fail-closed). */
    function cancel(item) {
      var accepted = true;
      try { accepted = deps.restore(item); }
      catch (_) { accepted = false; }
      if (accepted === false) return;
      removeById(item.id);
    }

    function buildRow(item) {
      var row = doc.createElement("div");
      row.className = "hold-row";
      row.setAttribute("data-id", item.id);
      var text = doc.createElement("div");
      text.className = "hold-text";
      text.textContent = item.text;
      row.appendChild(text);
      var actions = doc.createElement("div");
      actions.className = "hold-actions";
      row.appendChild(actions);
      actions.appendChild(button("hold-send", t("hold.send_now"), function () { deliver(item, false, row); }));
      actions.appendChild(button("hold-steer", t("hold.steer"), function () { deliver(item, true, row); }));
      actions.appendChild(button("hold-cancel", t("hold.cancel"), function () { cancel(item); }));
      return row;
    }

    function buildToggle(model) {
      var toggle = button("hold-toggle", "", function () {
        expanded = !expanded;
        repaint();
      });
      toggle.textContent = expanded ? t("hold.show_less") : t("hold.show_all", { n: model.count });
      toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
      toggle.setAttribute("aria-controls", "hold-strip");
      return toggle;
    }

    function repaint() {
      while (strip.firstChild) strip.removeChild(strip.firstChild);
      var model = stripModel(items, expanded);
      for (var i = 0; i < model.rows.length; i += 1) strip.appendChild(buildRow(model.rows[i]));
      if (model.showAll) strip.appendChild(buildToggle(model));
      strip.classList.toggle("hidden", !items.length);
      /* Synchronous, after the DOM changed: the layout the page reads
       * next (getBoundingClientRect forces it) already includes the rows. */
      if (onRepaint) {
        try { onRepaint(); } catch (_) { /* chrome that fails never costs a row */ }
      }
    }

    /* The composer's pane changed: re-read THAT pane's queue from the
     * store (a reload or a pane switch shows the right rows), drop the
     * expanded state. A repeat of the same pane paints nothing. */
    function setPane(paneId) {
      var next = paneId == null ? null : String(paneId);
      if (next === currentPane) return;
      currentPane = next;
      expanded = false;
      items = next ? load(next, storage) : [];
      repaint();
    }

    /* «Retener» is offered only while the pane is working (app.js reads
     * the herd row); the strip itself shows whatever is held. */
    function setWorking(working) {
      if (holdBtn) holdBtn.classList.toggle("hidden", !working);
    }

    /* Stage a text for the composer's pane. `{ ok, item, items }` or
     * `{ ok: false, reason }` — a refusal the operator can act on is
     * said out loud; a blank draft is a silent no-op. */
    function stage(text) {
      var value = normalizeText(text);
      var paneId = getPane();
      var nextPane = paneId == null ? null : String(paneId);
      if (nextPane !== currentPane) setPane(nextPane);
      var broken = validate(items, value);
      if (broken) {
        if (broken.reason !== "empty") toast(t("hold." + broken.reason), 4000);
        return { ok: false, reason: broken.reason };
      }
      var result = add(nextPane, value, storage);
      if (!result.ok) {
        toast(t(result.reason === "storage" ? "hold.storage_fail" : "hold." + result.reason), 4000);
        return result;
      }
      items = result.items;
      repaint();
      return { ok: true, item: result.item, items: items };
    }

    return {
      stage: stage,
      remove: function (id) { return removeById(id); },
      items: function () { return items.slice(); },
      setPane: setPane,
      setWorking: setWorking,
      repaint: repaint,
    };
  }

  var api = {
    MAX_ITEMS: MAX_ITEMS,
    MAX_CHARS: MAX_CHARS,
    STORAGE_PREFIX: STORAGE_PREFIX,
    keyFor: keyFor,
    normalizeText: normalizeText,
    validate: validate,
    nextId: nextId,
    load: load,
    save: save,
    add: add,
    remove: remove,
    clearAll: clearAll,
    stripModel: stripModel,
    createHoldQueue: createHoldQueue,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.HoldQueue = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
