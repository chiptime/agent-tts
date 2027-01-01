/* shortcuts.js — the Ctrl+B prefix shortcuts (P132-53, window.Shortcuts).
 *
 * A minimal Collie-parity keymap for the vanilla PWA: ONE prefix
 * (Ctrl+B / Cmd+B) arms for ~1000 ms and paints the follow-up key on
 * every visible control carrying `data-hint`; one key then runs ONE
 * action through the SAME verified opener its visible control uses
 * (the wiring lives in app.js). Pure core + a thin factory, the same
 * shape as actions-palette.js: nothing here fetches, touches the audio
 * path or writes a byte of HTML.
 *
 * Rules, all pinned by tests/js/shortcuts.test.js:
 *  - S2: inside input/textarea/select/[contenteditable] NOTHING is
 *    captured — neither the prefix nor a follow-up key typed there
 *    (the herd-sheet text-field guard, verbatim selector);
 *  - S3: no chord in the table ever equals a browser-reserved one
 *    (ctrl+w/t/n/l) at any step — including the sticky-ctrl form of a
 *    follow-up, since Ctrl may still be held from the prefix;
 *  - S4: every action with a default key names the visible control that
 *    carries it (`controlSelector`); `hintTargets` groups the keys per
 *    control so one badge can carry two (the picker: sheet q, rail b);
 *  - S5: while a call is active, the call drawer is open or the focus is
 *    inside it, the prefix never arms and nothing fires;
 *  - Q1 (operator default 2026-12-19): bare Ctrl+B no longer toggles
 *    the rail — it arms the prefix. The rail is `prefix+b`; the first
 *    time the prefix times out (or the rail chord is used) a teaching
 *    toast explains the move ONCE per device (localStorage).
 *
 * No HTML sink: badges are createElement + textContent only. */

(function (global) {
  "use strict";

  var PREFIX = "ctrl+b";
  var PREFIX_TIMEOUT_MS = 1000;
  var TEACH_STORAGE_KEY = "herdr-brain-shortcuts-taught";
  var TEXT_FIELD_SELECTOR = "input, textarea, select, [contenteditable]";
  /* collie:lib/shortcuts/keymap.ts:30-47 — the minimum set of chords the
   * browser owns; a table that assigns one of them is rejected. */
  var BROWSER_RESERVED = ["ctrl+w", "ctrl+t", "ctrl+n", "ctrl+l"];
  var MODIFIER_KEYS = { control: true, shift: true, alt: true, meta: true };

  /* The action table (collie:lib/shortcuts/actions.ts shape: id / group /
   * defaults / labelKey). `defaults` are full chords THROUGH the prefix;
   * `new_session` is the control-only entry the brief lists without a
   * key. Order matters: it is the order the hints paint in. */
  var ACTIONS = [
    { id: "open_palette", group: "nav", defaults: ["ctrl+b g"], labelKey: "shortcuts.open_palette",
      controlSelector: "#actions-palette-btn" },
    { id: "settings", group: "nav", defaults: ["ctrl+b s"], labelKey: "shortcuts.settings",
      controlSelector: "#settings-btn" },
    { id: "conv_sheet", group: "nav", defaults: ["ctrl+b q"], labelKey: "shortcuts.conv_sheet",
      controlSelector: "#pane-picker" },
    { id: "find_history", group: "nav", defaults: ["ctrl+b /"], labelKey: "shortcuts.find_history",
      controlSelector: "#history-find-toggle" },
    { id: "focus_composer", group: "composer", defaults: ["ctrl+b i"], labelKey: "shortcuts.focus_composer",
      controlSelector: "#pane-reply-input" },
    { id: "zen", group: "view", defaults: ["ctrl+b z"], labelKey: "shortcuts.zen",
      controlSelector: "#zen-btn" },
    /* Q1: the former bare Ctrl+B, now through the prefix. The picker is
     * the one visible control that expands a collapsed rail. */
    { id: "rail_toggle", group: "view", defaults: ["ctrl+b b"], labelKey: "shortcuts.rail_toggle",
      controlSelector: "#pane-picker" },
    { id: "new_session", group: "session", defaults: [], labelKey: "shortcuts.new_session",
      controlSelector: "#conv-new" },
  ];

  function noop() {}

  /* "G" → "g"; the Shift+/ of a Spanish/US layout ("?") is the "/" key;
   * "Escape" → "escape". */
  function normalizeKey(key) {
    var k = String(key == null ? "" : key).toLowerCase();
    if (k === "?") return "/";
    return k;
  }

  /* "ctrl+b g" → "g" */
  function chordKey(chord) {
    var parts = String(chord).split(/\s+/);
    return normalizeKey(parts[parts.length - 1]);
  }

  /* Every chord a table entry claims, at every step: "ctrl+b g" claims
   * the prefix "ctrl+b", the full "ctrl+b g" and — because the operator
   * may still hold Ctrl from the prefix — its sticky form "ctrl+g". */
  function chordStems(chord) {
    var parts = String(chord).split(/\s+/);
    var stems = [];
    for (var i = 1; i <= parts.length; i++) {
      stems.push(parts.slice(0, i).join(" "));
    }
    var last = parts[parts.length - 1];
    if (parts.length > 1 && last.length === 1) stems.push("ctrl+" + normalizeKey(last));
    return stems;
  }

  function eachChord(actions, fn) {
    var list = actions || ACTIONS;
    for (var i = 0; i < list.length; i++) {
      var chords = list[i].defaults || [];
      for (var j = 0; j < chords.length; j++) fn(list[i], chords[j]);
    }
  }

  /* S3: the reserved chords a table tries to assign ([] when clean). */
  function reservedConflicts(actions) {
    var out = [];
    eachChord(actions, function (action, chord) {
      var stems = chordStems(chord);
      for (var k = 0; k < stems.length; k++) {
        if (BROWSER_RESERVED.indexOf(stems[k]) !== -1 && out.indexOf(stems[k]) === -1) out.push(stems[k]);
      }
    });
    return out;
  }

  /* The one action a follow-up key runs, or null. */
  function actionForKey(key, actions) {
    var k = normalizeKey(key);
    var found = null;
    eachChord(actions, function (action, chord) {
      if (!found && chordKey(chord) === k) found = action;
    });
    return found;
  }

  /* S2: the herd-sheet text-field guard, verbatim selector. */
  function isTextField(target) {
    return !!(target && target.closest && target.closest(TEXT_FIELD_SELECTOR));
  }

  /* S4: [{ selector, keys }] — one entry per control, keys in table order. */
  function hintTargets(actions) {
    var out = [];
    var bySelector = {};
    eachChord(actions, function (action, chord) {
      var selector = action.controlSelector;
      if (!selector) return;
      if (!bySelector[selector]) {
        bySelector[selector] = { selector: selector, keys: [] };
        out.push(bySelector[selector]);
      }
      var key = chordKey(chord);
      if (bySelector[selector].keys.indexOf(key) === -1) bySelector[selector].keys.push(key);
    });
    return out;
  }

  /* S5: the drawer owns the screen while it carries the class openDrawer()
   * leaves, or while the focus sits inside it. */
  function drawerBlocked(drawer, doc) {
    if (!drawer || !drawer.classList) return false;
    if (drawer.classList.contains("open")) return true;
    var active = doc && doc.activeElement;
    return !!(active && drawer.contains && drawer.contains(active));
  }

  /* ---- the prefix state machine (injectable clock, no DOM) ----------------- */

  function createPrefixMachine(opts) {
    opts = opts || {};
    var actions = opts.actions || ACTIONS;
    var timeoutMs = typeof opts.timeoutMs === "number" ? opts.timeoutMs : PREFIX_TIMEOUT_MS;
    var storage = opts.storage || null;
    var setTimer = opts.setTimer || setTimeout;
    var clearTimer = opts.clearTimer || clearTimeout;
    var onChanged = opts.onChanged || noop;
    var onFire = opts.onFire || noop;
    var onTeach = opts.onTeach || noop;
    var isBlocked = opts.isBlocked || function () { return false; };
    var armed = false;
    var timer = null;
    var taughtInSession = false;

    /* Q1: once per device. Without a usable storage the session is the
     * memory, so a broken localStorage never loops the toast. */
    function teach(reason) {
      if (taughtInSession) return false;
      if (storage) {
        try {
          if (storage.getItem(TEACH_STORAGE_KEY)) { taughtInSession = true; return false; }
          storage.setItem(TEACH_STORAGE_KEY, "1");
        } catch (err) { /* storage refused: fall through to the session flag */ }
      }
      taughtInSession = true;
      onTeach(reason);
      return true;
    }

    function onChangedArmed(value) { onChanged(value); }

    function disarm() {
      if (!armed) return;
      armed = false;
      if (timer) { clearTimer(timer); timer = null; }
      onChangedArmed(false);
    }

    function arm() {
      armed = true;
      onChangedArmed(true);
      timer = setTimer(function () {
        timer = null;
        if (!armed) return;
        armed = false;
        onChangedArmed(false);
        teach("timeout");
      }, timeoutMs);
    }

    /* Returns "ignored" | "armed" | "fired" | "cancelled" | "disarmed".
     * "ignored" never touches the event; "cancelled"/"disarmed" spend the
     * prefix and let the key go where it was going. */
    function press(ev) {
      if (!ev || ev.defaultPrevented) return "ignored";
      var key = normalizeKey(ev.key);
      var isPrefix = (ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && key === "b";
      /* The prefix, unarmed: arms. (Armed, the same chord is the b
       * follow-up — Ctrl may stay held, exactly like every other key.) */
      if (isPrefix && !armed) {
        if (ev.repeat || isTextField(ev.target) || isBlocked()) return "ignored";
        if (ev.preventDefault) ev.preventDefault();  /* Ctrl+B is the browser's bookmarks bar */
        arm();
        return "armed";
      }
      if (!armed) return "ignored";
      if (MODIFIER_KEYS[key]) return "ignored";  /* the operator may still hold Ctrl */
      if (ev.altKey || isTextField(ev.target) || isBlocked()) { disarm(); return "cancelled"; }
      if (ev.repeat) return "ignored";  /* a held key never fires twice */
      if (key === "escape") { disarm(); return "disarmed"; }
      var action = actionForKey(key, actions);
      if (!action) { disarm(); return "cancelled"; }
      if (ev.preventDefault) ev.preventDefault();
      disarm();
      onFire(action);
      if (action.id === "rail_toggle") teach("rail");
      return "fired";
    }

    return {
      isArmed: function () { return armed; },
      press: press,
      disarm: disarm,
    };
  }

  /* ---- the wiring: keydown + hint overlay + teaching toast ----------------- */

  function createShortcuts(deps) {
    deps = deps || {};
    var doc = deps.doc;
    var body = doc.body;
    var view = doc.defaultView;
    var host = deps.hintsHost || null;
    var drawer = deps.drawer || null;
    var dispatch = deps.actions || {};
    var table = deps.table || ACTIONS;
    var t = deps.t || function (key) { return key; };
    var showToast = deps.showToast || noop;
    var toastMs = typeof deps.toastMs === "number" ? deps.toastMs : 6000;
    var isCallActive = deps.isCallActive || function () { return false; };

    function blocked() {
      return !!isCallActive() || drawerBlocked(drawer, doc);
    }

    /* A control is hinted when it is rendered, on screen and not inside a
     * closed (inert) sheet: the settings drawer's zen row only earns its
     * badge while that drawer is open and scrolled into view. */
    function visible(el) {
      if (el.closest && el.closest("[inert]")) return false;
      var r = el.getBoundingClientRect();
      if (!r.width || !r.height) return false;
      if (view) {
        if (r.right <= 0 || r.bottom <= 0 || r.left >= view.innerWidth || r.top >= view.innerHeight) return false;
        var cs = view.getComputedStyle(el);
        if (cs.visibility === "hidden" || cs.display === "none") return false;
      }
      return true;
    }

    function keycap(text) {
      var cap = doc.createElement("kbd");
      cap.className = "shortcut-key";
      cap.textContent = text;
      return cap;
    }

    function clearHost() {
      while (host.firstChild) host.removeChild(host.firstChild);
    }

    /* The armed overlay: one badge per visible control, sitting on its
     * top-right corner, plus the prefix pill at the top. Rebuilt on every
     * change and on scroll/resize while armed (fixed host, live rects). */
    function renderHints(show) {
      if (!host) return;
      clearHost();
      body.classList.toggle("prefix-armed", !!show);
      if (!show) { host.hidden = true; return; }
      var targets = hintTargets(table);
      var made = 0;
      for (var i = 0; i < targets.length; i++) {
        var el = doc.querySelector(targets[i].selector);
        if (!el || !visible(el)) continue;
        var r = el.getBoundingClientRect();
        var badge = doc.createElement("span");
        badge.className = "shortcut-hint";
        badge.setAttribute("data-for", targets[i].selector);
        for (var j = 0; j < targets[i].keys.length; j++) badge.appendChild(keycap(targets[i].keys[j]));
        badge.style.left = Math.round(r.right) + "px";
        badge.style.top = Math.round(r.top) + "px";
        host.appendChild(badge);
        made++;
      }
      var pill = doc.createElement("span");
      pill.className = "shortcut-prefix";
      pill.appendChild(keycap("Ctrl+B"));
      var then = doc.createElement("span");
      then.className = "shortcut-prefix-text";
      then.textContent = t("shortcuts.then_key");
      pill.appendChild(then);
      host.appendChild(pill);
      host.hidden = false;
      return made;
    }

    var machine = createPrefixMachine({
      actions: table,
      storage: deps.storage,
      timeoutMs: deps.timeoutMs,
      isBlocked: blocked,
      onChanged: renderHints,
      onFire: function (action) {
        var run = dispatch[action.id];
        if (run) run();
      },
      onTeach: function () { showToast(t("shortcuts.teach"), toastMs); },
    });

    function onReflow() { if (machine.isArmed()) renderHints(true); }

    doc.addEventListener("keydown", function (ev) { machine.press(ev); });
    doc.addEventListener("scroll", onReflow, true);
    if (view) view.addEventListener("resize", onReflow);

    return {
      isArmed: machine.isArmed,
      press: machine.press,
      disarm: machine.disarm,
      hintsShown: function () { return !!(host && !host.hidden); },
      renderHints: renderHints,
    };
  }

  var api = {
    ACTIONS: ACTIONS,
    PREFIX: PREFIX,
    PREFIX_TIMEOUT_MS: PREFIX_TIMEOUT_MS,
    TEACH_STORAGE_KEY: TEACH_STORAGE_KEY,
    TEXT_FIELD_SELECTOR: TEXT_FIELD_SELECTOR,
    BROWSER_RESERVED: BROWSER_RESERVED,
    normalizeKey: normalizeKey,
    chordKey: chordKey,
    chordStems: chordStems,
    reservedConflicts: reservedConflicts,
    actionForKey: actionForKey,
    isTextField: isTextField,
    hintTargets: hintTargets,
    drawerBlocked: drawerBlocked,
    createPrefixMachine: createPrefixMachine,
    createShortcuts: createShortcuts,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Shortcuts = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
