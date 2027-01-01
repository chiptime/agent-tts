/* KeysQueue (P132-20) — the key-sequence staging strip.
 *
 * A blocked agent's dialog is answered with keys (POST /pane/keys). The
 * pad sends ONE key per tap; this strip lets the operator STAGE a whole
 * sequence first: behind a «Secuencia» toggle each pad tap appends a
 * chip (a tap on the chip drops it, «Limpiar» empties) and «Enviar
 * secuencia» hands the WHOLE ordered list to app.js for ONE request — the
 * server contract already takes 1..MAX_SEND_KEYS of the same closed
 * allowlist, so nothing widens here: no allowlist entry, no route, no
 * grammar. The strip offers ONLY the allowlist keys (the two it has that
 * the pad lacks — the line-killing chords ctrl+u and ctrl+k — are
 * staging-only buttons, never a direct send).
 *
 * A sequence holding a destructive chord is never a single tap: its send
 * arms through the Stop button's OWN two-tap machine
 * (Receipts.createStopArming — the first tap arms for a short window,
 * only the second inside it fires; a tap outside re-arms), and every
 * edit, «Limpiar», a pane switch, leaving staging mode or the timeout
 * disarms. Without that machine a destructive sequence cannot leave at
 * all (fail-closed).
 *
 * The pure half (allowlist, cap, destructive rule, view model) has no DOM
 * and no network. The controller paints chips as TEXT nodes, creates every
 * control as `type="button"` and never touches the pad's own buttons:
 * app.js owns the wiring (the toggle's effect on the pad's click, the
 * keys target, the POST with the device auth, the honest failure toasts
 * and the dialog echo repaint).
 *
 * Oracle parity: collie:web/src/components/key-queue-strip.tsx (chips
 * with a counter, destructive tint, remove-on-tap).
 */
(function (global) {
  "use strict";

  /* The server's closed set (herdr.SEND_KEY_ALLOWLIST), in its order.
   * tests/js/keys-queue.test.js pins this list against herdr.py: a key
   * outside it is a 422 before any CLI work, so it is never offered. */
  var ALLOWLIST = [
    "up", "down", "left", "right", "enter", "esc", "tab",
    "ctrl+u", "ctrl+k",
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
  ];

  /* herdr.MAX_SEND_KEYS: PaneKeysRequest.keys is 1..MAX_SEND_KEYS. The
   * client stops at the same number; a server 422 stays the safety net. */
  var MAX_KEYS = 8;

  /* The allowlist's line-killing chords: they erase what the agent's
   * dialog has typed, so they wear the destructive tint and their
   * sequence arms the send. app.js arms no other key. */
  var DESTRUCTIVE_KEYS = ["ctrl+u", "ctrl+k"];

  /* The Stop button's arm window (app.js, S12). */
  var ARM_MS = 3000;

  /* What a chip shows: the pad's own glyph for the pad's keys. */
  var GLYPHS = {
    left: "←", right: "→", up: "↑", down: "↓",
    tab: "Tab", esc: "Esc", enter: "Enter",
    "ctrl+u": "Ctrl+U", "ctrl+k": "Ctrl+K",
  };

  /* ---- the pure half -------------------------------------------------- */

  function isAllowed(key) {
    return typeof key === "string" && ALLOWLIST.indexOf(key) !== -1;
  }

  function isDestructive(key) {
    return DESTRUCTIVE_KEYS.indexOf(key) !== -1;
  }

  /* Stage one key at the end. `{ ok, items }` on success; on refusal
   * `{ ok: false, reason, items }` with reason unsupported | full and
   * the list unchanged. Pure: the input is copied, never mutated. */
  function add(items, key) {
    var list = Array.isArray(items) ? items.slice() : [];
    if (!isAllowed(key)) return { ok: false, reason: "unsupported", items: list };
    if (list.length >= MAX_KEYS) return { ok: false, reason: "full", items: list };
    list.push(key);
    return { ok: true, items: list };
  }

  /* The list without the entry at `index`; any other index is a copy. */
  function removeAt(items, index) {
    var list = Array.isArray(items) ? items.slice() : [];
    if (typeof index !== "number" || !(index >= 0) ||
        index >= list.length || Math.floor(index) !== index) return list;
    list.splice(index, 1);
    return list;
  }

  function hasDestructive(keys) {
    if (!Array.isArray(keys)) return false;
    for (var i = 0; i < keys.length; i += 1) {
      if (isDestructive(keys[i])) return true;
    }
    return false;
  }

  function labelFor(key) {
    return Object.prototype.hasOwnProperty.call(GLYPHS, key) ? GLYPHS[key] : String(key);
  }

  /* What the strip paints. Pure. */
  function stripModel(items) {
    var keys = Array.isArray(items) ? items.slice() : [];
    return {
      keys: keys,
      count: keys.length,
      max: MAX_KEYS,
      full: keys.length >= MAX_KEYS,
      destructive: hasDestructive(keys),
    };
  }

  /* ---- the strip controller ------------------------------------------- */

  /* deps: { doc, strip, toggle, count, clearBtn, sendBtn, chipsBox,
   *         extraBox, pad, t, toast, getPane, send(keys, paneId, done),
   *         setBusy(busy), onSent(n, keys), arming?, now?, timers? }
   *   - t(key, vars): the page's i18n.
   *   - toast(text, ms).
   *   - getPane(): the pane whose keys area is on screen (null when
   *     none) — the same `data-pane` the direct pad sends to.
   *   - send(keys, paneId, done): app.js runs the ONE POST;
   *     done({ ok, status }) settles it (ok true only when the request
   *     landed). The seam owns any failure toast and the echo repaint.
   *   - setBusy(busy): app.js disables the pad's own buttons with it.
   *   - onSent(n, keys): after a send landed and the strip cleared.
   *   - arming / now / timers: injectable for tests; the page gets the
   *     Receipts machine on the real clock and the real timers. */
  function createKeysQueue(deps) {
    var doc = deps.doc;
    var strip = deps.strip;
    var toggle = deps.toggle;
    var count = deps.count;
    var clearBtn = deps.clearBtn;
    var sendBtn = deps.sendBtn;
    var chipsBox = deps.chipsBox;
    var extraBox = deps.extraBox;
    var pad = deps.pad;
    var t = typeof deps.t === "function" ? deps.t : function (key) { return key; };
    var toast = typeof deps.toast === "function" ? deps.toast : function () {};
    var getPane = typeof deps.getPane === "function" ? deps.getPane : function () { return null; };
    var sendKeys = typeof deps.send === "function" ? deps.send : function (keys, paneId, done) { done({ ok: false }); };
    var setBusy = typeof deps.setBusy === "function" ? deps.setBusy : function () {};
    var onSent = typeof deps.onSent === "function" ? deps.onSent : null;
    var timers = deps.timers || {
      setTimeout: function (fn, ms) { return setTimeout(fn, ms); },
      clearTimeout: function (id) { clearTimeout(id); },
    };
    /* The Stop button's double-tap machine, reused — never a second
     * implementation of arming. Missing (no Receipts): a destructive
     * sequence cannot leave. */
    var arming = deps.arming || (global.Receipts && typeof global.Receipts.createStopArming === "function"
      ? global.Receipts.createStopArming(deps.now || null, ARM_MS)
      : null);

    var staging = false;      // the toggle: taps stage instead of leaving
    var items = [];           // the staged keys, in order
    var target = null;        // the keys area's pane (the render seam)
    var boundPane = null;     // the pane the chips were staged for
    var busy = false;         // a send is in flight
    var disarmTimer = null;   // the live arm's expiry repaint

    function paneNow() {
      var paneId = getPane();
      return paneId == null ? null : String(paneId);
    }

    /* The spoken name of a key: the pad's own aria keys. */
    function ariaName(key) {
      if (isDestructive(key)) return t("keys.ctrl_" + key.slice(-1));
      return t(isAllowed(key) && /^\d$/.test(key) ? "keys.d" + key : "keys." + key);
    }

    function extraTitle(key) {
      return isDestructive(key) ? t("keys.ctrl_" + key.slice(-1) + "_title") : ariaName(key);
    }

    function disarm() {
      if (arming) arming.disarm();
      if (disarmTimer !== null) {
        timers.clearTimeout(disarmTimer);
        disarmTimer = null;
      }
    }

    function isArmed() {
      return !!(arming && arming.isArmed());
    }

    /* The armed paint lasts only the arm window; the expiry repaint is
     * the Stop button's own shape. */
    function armTimer() {
      if (disarmTimer !== null) timers.clearTimeout(disarmTimer);
      disarmTimer = timers.setTimeout(function () {
        disarmTimer = null;
        disarm();
        repaint();
      }, ARM_MS);
    }

    function buildChip(key, index) {
      var chip = doc.createElement("button");
      chip.className = "kq-chip" + (isDestructive(key) ? " kq-destructive" : "");
      chip.setAttribute("type", "button");
      chip.setAttribute("data-key", key);
      chip.setAttribute("data-index", String(index));
      chip.textContent = (index + 1) + " " + labelFor(key);
      chip.setAttribute("aria-label", t("keys.remove_chip", { label: ariaName(key) }));
      chip.disabled = busy;
      chip.addEventListener("click", function () { dropChip(index); });
      return chip;
    }

    /* The allowlist keys the pad lacks, as staging-only buttons. Built
     * once: the pad is static markup. */
    function buildExtra() {
      if (!extraBox) return;
      var onPad = {};
      if (pad && typeof pad.querySelectorAll === "function") {
        var buttons = pad.querySelectorAll("button[data-key]");
        for (var i = 0; i < buttons.length; i += 1) onPad[buttons[i].getAttribute("data-key")] = true;
      }
      for (var j = 0; j < ALLOWLIST.length; j += 1) {
        (function (key) {
          if (onPad[key]) return;
          var btn = doc.createElement("button");
          btn.className = "kq-extra-btn" + (isDestructive(key) ? " kq-destructive" : "");
          btn.setAttribute("type", "button");
          btn.setAttribute("data-key", key);
          btn.setAttribute("title", extraTitle(key));
          btn.setAttribute("aria-label", extraTitle(key));
          btn.textContent = labelFor(key);
          btn.addEventListener("click", function () { stage(key); });
          extraBox.appendChild(btn);
        })(ALLOWLIST[j]);
      }
    }

    function repaint() {
      var model = stripModel(items);
      var armed = isArmed();
      if (strip) {
        strip.classList.toggle("kq-staging", staging);
        strip.classList.toggle("kq-full", model.full);
      }
      if (toggle) toggle.setAttribute("aria-pressed", staging ? "true" : "false");
      if (count) {
        count.classList.toggle("hidden", !staging);
        count.textContent = staging
          ? t(model.full ? "keys.seq_count_full" : "keys.seq_count", { n: model.count, max: model.max })
          : "";
      }
      if (clearBtn) {
        clearBtn.classList.toggle("hidden", !staging);
        clearBtn.disabled = busy || !model.count;
      }
      if (sendBtn) {
        sendBtn.classList.toggle("hidden", !staging);
        sendBtn.disabled = busy || !model.count;
        sendBtn.classList.toggle("armed", armed);
        sendBtn.classList.toggle("kq-destructive", model.destructive);
        sendBtn.textContent = armed ? t("keys.seq_armed") : t("keys.seq_send");
      }
      if (chipsBox) {
        while (chipsBox.firstChild) chipsBox.removeChild(chipsBox.firstChild);
        for (var i = 0; i < model.keys.length; i += 1) chipsBox.appendChild(buildChip(model.keys[i], i));
      }
      if (extraBox) {
        extraBox.classList.toggle("hidden", !staging);
        for (var j = 0; j < extraBox.children.length; j += 1) {
          extraBox.children[j].disabled = busy || model.full;
        }
      }
    }

    /* The keys area's pane changed (another pane, or the pad went
    * away): staged keys never cross panes, so the chips go and the
    * armed send dies with them. A repeat of the same target keeps them. */
    function setTarget(paneId) {
      var next = paneId == null ? null : String(paneId);
      if (next === target) return;
      target = next;
      disarm();
      items = [];
      boundPane = null;
      repaint();
    }

    /* The toggle. Leaving staging mode clears the chips: what is on
     * screen is exactly what a send would deliver. */
    function setStaging(on) {
      var next = !!on;
      if (next === staging) return;
      staging = next;
      disarm();
      if (!staging) {
        items = [];
        boundPane = null;
      }
      repaint();
    }

    /* Stage one key. `{ ok, items }` or `{ ok: false, reason }` — a key
     * past the cap is said out loud; a key outside the allowlist cannot
     * come from a tap and is refused silently. Any edit disarms. */
    function stage(key) {
      if (!staging) return { ok: false, reason: "idle" };
      if (busy) return { ok: false, reason: "busy" };
      var result = add(items, key);
      if (!result.ok) {
        if (result.reason === "full") toast(t("keys.seq_full", { max: MAX_KEYS }), 4000);
        return { ok: false, reason: result.reason };
      }
      disarm();
      /* Chips belong to the pane on screen; a screen that moved without
       * the render seam (a poll mid-render) starts a fresh sequence. */
      var paneId = paneNow();
      if (items.length && boundPane !== paneId) result.items = [key];
      boundPane = paneId;
      items = result.items;
      repaint();
      return { ok: true, items: items.slice() };
    }

    /* Drop the chip at `index` (its tap, or app.js by index). Any edit
     * disarms; the remaining chips renumber. */
    function dropChip(index) {
      if (busy) return;
      var next = removeAt(items, index);
      if (next.length === items.length) return;
      disarm();
      items = next;
      repaint();
    }

    function clear() {
      if (busy) return { ok: false, reason: "busy" };
      disarm();
      items = [];
      repaint();
      return { ok: true, items: [] };
    }

    /* «Enviar secuencia». Arms first when the sequence holds a
     * destructive key; otherwise (or on the second tap inside the
     * window) the WHOLE list leaves through ONE send. The chips clear
     * only once app.js reports the request landed. */
    function send() {
      if (busy) return { ok: false, reason: "busy" };
      if (!staging || !items.length) return { ok: false, reason: "empty" };
      var paneId = paneNow();
      if (paneId === null || paneId !== boundPane) {
        /* The pane on screen is not the pane the chips were staged
         * for: drop them rather than answer another agent's dialog. */
        items = [];
        disarm();
        repaint();
        return { ok: false, reason: "pane" };
      }
      if (hasDestructive(items)) {
        if (!arming) return { ok: false, reason: "no_arming" };
        if (arming.tap() === "armed") {
          armTimer();
          repaint();
          return { ok: false, reason: "armed" };
        }
      }
      disarm();
      busy = true;
      setBusy(true);
      repaint();
      var leaving = items.slice();
      sendKeys(leaving, paneId, function (settled) {
        busy = false;
        setBusy(false);
        if (settled && settled.ok) {
          items = [];
          repaint();
          if (onSent) onSent(leaving.length, leaving);
        } else {
          repaint();  /* nothing lost: the sequence stays for a retry */
        }
      });
      return { ok: true };
    }

    buildExtra();
    if (toggle) toggle.addEventListener("click", function () { setStaging(!staging); });
    if (clearBtn) clearBtn.addEventListener("click", clear);
    if (sendBtn) sendBtn.addEventListener("click", send);
    repaint();

    return {
      stage: stage,
      removeAt: dropChip,
      clear: clear,
      setStaging: setStaging,
      staging: function () { return staging; },
      items: function () { return items.slice(); },
      setTarget: setTarget,
      target: function () { return target; },
      send: send,
      isArmed: isArmed,
      repaint: repaint,
    };
  }

  var api = {
    ALLOWLIST: ALLOWLIST,
    MAX_KEYS: MAX_KEYS,
    DESTRUCTIVE_KEYS: DESTRUCTIVE_KEYS,
    ARM_MS: ARM_MS,
    isAllowed: isAllowed,
    isDestructive: isDestructive,
    add: add,
    removeAt: removeAt,
    hasDestructive: hasDestructive,
    labelFor: labelFor,
    stripModel: stripModel,
    createKeysQueue: createKeysQueue,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.KeysQueue = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
