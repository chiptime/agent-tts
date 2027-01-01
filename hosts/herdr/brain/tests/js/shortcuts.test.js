/* node --test suite for P132-53 — the Ctrl+B prefix shortcuts
 * (static/shortcuts.js, window.Shortcuts).
 *
 * A minimal Collie-parity keymap: ONE prefix (Ctrl+B / Cmd+B) that
 * arms for ~1 s and paints the follow-up key on every visible control,
 * then one key per action. Pins held here:
 *  - S3: the pure table never assigns a browser-reserved chord — at any
 *    step, including the sticky-ctrl form of a follow-up — and every
 *    default chord goes THROUGH the prefix (no direct combo is stolen
 *    from the composer); a pure validator rejects a table that tries;
 *  - S4: every action with a default key resolves, in index.html, to a
 *    control whose data-hint tokens carry that key (the table is walked
 *    against the markup, never a hand-kept list);
 *  - S2: inside input/textarea/select/[contenteditable] NOTHING is
 *    captured — neither the prefix nor a follow-up key;
 *  - S1: the prefix state machine (injectable clock) arms once, fires
 *    the table's action exactly once, cancels on an unknown key, times
 *    out after ~1000 ms and teaches the Q1 migration ONCE per device;
 *  - S5: while a call is active / the drawer owns the screen the prefix
 *    never arms and nothing fires;
 *  - the shipped wiring: script order, the shell/stamp registrations,
 *    the i18n keys in BOTH locales, herd-sheet's bare Ctrl+B listener
 *    gone (Q1) and the untouched static pins (9 var(--panel-2).
 * The real rendering, the hint geometry and the zero-request open are
 * proven in tests/browser/test_shortcuts.py. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const SC = require("../../src/herdr_brain/static/shortcuts.js");
const es = require("../../src/herdr_brain/static/i18n/es.js");
const en = require("../../src/herdr_brain/static/i18n/en.js");

const read = (rel) => fs.readFileSync(
  path.join(__dirname, "../../src/herdr_brain/static", rel), "utf8");

/* ---- helpers ---------------------------------------------------------------- */

function keydown(key, opts) {
  opts = opts || {};
  let prevented = false;
  return {
    key,
    ctrlKey: !!opts.ctrl,
    metaKey: !!opts.meta,
    altKey: !!opts.alt,
    shiftKey: !!opts.shift,
    repeat: !!opts.repeat,
    defaultPrevented: !!opts.defaultPrevented,
    target: opts.target === undefined ? plain() : opts.target,
    preventDefault: function () { prevented = true; },
    get prevented() { return prevented; },
  };
}

function field() {
  return { closest: (sel) => (sel.indexOf("input") !== -1 ? { tag: "input" } : null) };
}

function plain() {
  return { closest: () => null };
}

function fakeClock() {
  const timers = [];
  return {
    setTimer: function (fn, ms) { timers.push({ fn, ms }); return timers.length; },
    clearTimer: function () { timers.length = 0; },
    flush: function () { const t = timers.shift(); if (t) t.fn(); },
    pending: function () { return timers.length; },
    lastMs: function () { return timers.length ? timers[timers.length - 1].ms : null; },
  };
}

function build(overrides) {
  const clock = fakeClock();
  const fired = [];
  const changes = [];
  const taught = [];
  const store = {};
  const m = SC.createPrefixMachine(Object.assign({
    actions: SC.ACTIONS,
    storage: {
      getItem: (k) => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null),
      setItem: (k, v) => { store[k] = v; },
    },
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    onChanged: (armed) => changes.push(armed),
    onFire: (action) => fired.push(action.id),
    onTeach: (reason) => taught.push(reason),
  }, overrides || {}));
  return { m, clock, fired, changes, taught, store };
}

/* the control tag for `#id` in index.html, as written */
function tagFor(id) {
  const html = read("index.html");
  const re = new RegExp("<[a-z]+\\b[^>]*\\bid=\"" + id + "\"[^>]*>");
  const found = html.match(re);
  assert.ok(found, `index.html must carry #${id}`);
  return found[0];
}

function hintTokens(id) {
  const tag = tagFor(id);
  const attr = tag.match(/data-hint="([^"]*)"/);
  assert.ok(attr, `#${id} must carry data-hint`);
  return attr[1].split(/\s+/);
}

function hinted(actions) {
  return actions.filter((a) => a.defaults.length > 0);
}

/* ---- S3: the table and the browser-reserved chords ------------------------- */

test("BROWSER_RESERVED is exactly the Collie minimum set", () => {
  assert.deepEqual(SC.BROWSER_RESERVED.slice().sort(), ["ctrl+l", "ctrl+n", "ctrl+t", "ctrl+w"]);
});

test("S3: no browser-reserved chord is assigned — at any step, sticky ctrl included", () => {
  assert.deepEqual(SC.reservedConflicts(SC.ACTIONS), []);
});

test("S3: the validator rejects a table that tries a reserved chord", () => {
  const bad = (defaults) => [{ id: "x", group: "g", defaults, labelKey: "shortcuts.zen", controlSelector: "#zen-btn" }];
  assert.deepEqual(SC.reservedConflicts(bad(["ctrl+w"])), ["ctrl+w"]);
  assert.deepEqual(SC.reservedConflicts(bad(["ctrl+b t"])), ["ctrl+t"]);
  assert.deepEqual(SC.reservedConflicts(bad(["ctrl+b n"])), ["ctrl+n"]);
  assert.deepEqual(SC.reservedConflicts(bad(["ctrl+b l"])), ["ctrl+l"]);
  assert.deepEqual(SC.reservedConflicts(bad(["ctrl+b g"])), []);
});

test("every default chord goes THROUGH the prefix; the shape is the Collie one", () => {
  assert.ok(SC.ACTIONS.length >= 8);
  for (const action of SC.ACTIONS) {
    assert.equal(typeof action.id, "string", "id");
    assert.equal(typeof action.group, "string", "group");
    assert.ok(Array.isArray(action.defaults), `${action.id} defaults`);
    assert.equal(typeof action.labelKey, "string", `${action.id} labelKey`);
    assert.ok(action.controlSelector.startsWith("#"), `${action.id} controlSelector`);
    for (const chord of action.defaults) {
      assert.match(chord, /^ctrl\+b [a-z/]$/, `${action.id}: ${chord}`);
    }
    assert.equal(typeof es[action.labelKey], "string", `es ${action.labelKey}`);
    assert.equal(typeof en[action.labelKey], "string", `en ${action.labelKey}`);
  }
});

test("the brief's table: ids, keys and carriers", () => {
  const byId = (id) => SC.ACTIONS.find((a) => a.id === id);
  assert.deepEqual(byId("open_palette").defaults, ["ctrl+b g"]);
  assert.equal(byId("open_palette").controlSelector, "#actions-palette-btn");
  assert.deepEqual(byId("settings").defaults, ["ctrl+b s"]);
  assert.equal(byId("settings").controlSelector, "#settings-btn");
  assert.deepEqual(byId("conv_sheet").defaults, ["ctrl+b q"]);
  assert.deepEqual(byId("find_history").defaults, ["ctrl+b /"]);
  assert.equal(byId("find_history").controlSelector, "#history-find-toggle");
  assert.deepEqual(byId("focus_composer").defaults, ["ctrl+b i"]);
  assert.equal(byId("focus_composer").controlSelector, "#pane-reply-input");
  assert.deepEqual(byId("zen").defaults, ["ctrl+b z"]);
  assert.equal(byId("zen").controlSelector, "#zen-btn");
  assert.deepEqual(byId("rail_toggle").defaults, ["ctrl+b b"]);
  assert.equal(byId("rail_toggle").controlSelector, "#pane-picker");
  assert.deepEqual(byId("new_session").defaults, []);
  assert.equal(byId("new_session").controlSelector, "#conv-new");
});

test("follow-up keys resolve to exactly one action; ? is the / key", () => {
  assert.equal(SC.actionForKey("g").id, "open_palette");
  assert.equal(SC.actionForKey("?").id, "find_history");
  assert.equal(SC.actionForKey("/").id, "find_history");
  assert.equal(SC.actionForKey("b").id, "rail_toggle");
  assert.equal(SC.actionForKey("x"), null);
});

/* ---- S4: visible-control coverage ------------------------------------------ */

test("S4: every action with a default key has a control whose data-hint carries it", () => {
  const keyed = hinted(SC.ACTIONS);
  assert.ok(keyed.length >= 7);
  for (const action of keyed) {
    const id = action.controlSelector.slice(1);
    const key = SC.chordKey(action.defaults[0]);
    const tokens = hintTokens(id);
    assert.ok(tokens.includes(key), `#${id} data-hint must carry "${key}" (got "${tokens.join(" ")}")`);
  }
  // The picker carries both chords: the sheet's and the rail's.
  assert.deepEqual(hintTokens("pane-picker"), ["q", "b"]);
  // The control-only entry needs no key but still resolves.
  assert.ok(tagFor("conv-new"));
});

test("hintTargets groups the keys per control, in table order", () => {
  const targets = SC.hintTargets(SC.ACTIONS);
  assert.deepEqual(targets.map((t) => t.selector),
    ["#actions-palette-btn", "#settings-btn", "#pane-picker", "#history-find-toggle",
      "#pane-reply-input", "#zen-btn"]);
  assert.deepEqual(targets.find((t) => t.selector === "#pane-picker").keys, ["q", "b"]);
  assert.deepEqual(targets.find((t) => t.selector === "#zen-btn").keys, ["z"]);
});

/* ---- S2: the text-field guard ---------------------------------------------- */

test("S2: isTextField matches the herd-sheet selector, nothing else", () => {
  assert.equal(SC.TEXT_FIELD_SELECTOR, "input, textarea, select, [contenteditable]");
  assert.equal(SC.isTextField(field()), true);
  assert.equal(SC.isTextField(plain()), false);
  assert.equal(SC.isTextField(null), false);
  assert.equal(SC.isTextField({}), false);
});

test("S2: inside a text field the prefix is never captured", () => {
  const { m, clock, changes } = build();
  const ev = keydown("b", { ctrl: true, target: field() });
  assert.equal(m.press(ev), "ignored");
  assert.equal(ev.prevented, false);
  assert.equal(m.isArmed(), false);
  assert.equal(clock.pending(), 0);
  assert.deepEqual(changes, []);
});

test("S2: a follow-up typed inside a text field inserts the letter and fires nothing", () => {
  const { m, fired, changes } = build();
  m.press(keydown("b", { ctrl: true }));
  assert.equal(m.isArmed(), true);
  const ev = keydown("b", { target: field() });
  assert.equal(m.press(ev), "cancelled");
  assert.equal(ev.prevented, false);
  assert.deepEqual(fired, []);
  assert.equal(m.isArmed(), false);
  assert.deepEqual(changes, [true, false]);
});

/* ---- S1: the prefix state machine ------------------------------------------ */

test("S1: Ctrl+B arms for ~1000 ms, prevents the browser chord and announces it", () => {
  const { m, clock, changes } = build();
  assert.equal(SC.PREFIX_TIMEOUT_MS, 1000);
  const ev = keydown("b", { ctrl: true });
  assert.equal(m.press(ev), "armed");
  assert.equal(ev.prevented, true);
  assert.equal(m.isArmed(), true);
  assert.equal(clock.pending(), 1);
  assert.equal(clock.lastMs(), 1000);
  assert.deepEqual(changes, [true]);
});

test("S1: Cmd+B arms too; Shift/Alt variants and a held key never do", () => {
  const { m } = build();
  assert.equal(m.press(keydown("b", { meta: true })), "armed");
  m.disarm();
  assert.equal(m.press(keydown("b", { ctrl: true, shift: true })), "ignored");
  assert.equal(m.press(keydown("b", { ctrl: true, alt: true })), "ignored");
  assert.equal(m.press(keydown("B", { ctrl: true, shift: true })), "ignored");
  assert.equal(m.press(keydown("c", { ctrl: true })), "ignored");
  assert.equal(m.isArmed(), false);
  m.press(keydown("b", { ctrl: true }));
  assert.equal(m.press(keydown("b", { ctrl: true, repeat: true })), "ignored");
  assert.equal(m.isArmed(), true);
});

test("S1: a chord fires its action exactly once and disarms", () => {
  const { m, fired, changes, clock } = build();
  m.press(keydown("b", { ctrl: true }));
  const ev = keydown("g");
  assert.equal(m.press(ev), "fired");
  assert.equal(ev.prevented, true);
  assert.deepEqual(fired, ["open_palette"]);
  assert.equal(m.isArmed(), false);
  assert.equal(clock.pending(), 0);
  assert.deepEqual(changes, [true, false]);
  // The key is gone: a second g is just a key.
  assert.equal(m.press(keydown("g")), "ignored");
  assert.deepEqual(fired, ["open_palette"]);
});

test("S1: every table chord reaches its own action (Ctrl still held is fine)", () => {
  const cases = [["g", "open_palette"], ["s", "settings"], ["q", "conv_sheet"], ["/", "find_history"],
    ["?", "find_history"], ["b", "rail_toggle"], ["i", "focus_composer"], ["z", "zen"]];
  for (const [key, id] of cases) {
    for (const ctrl of [false, true]) {
      const { m, fired } = build({ storage: null });
      m.press(keydown("b", { ctrl: true }));
      assert.equal(m.press(keydown(key, { ctrl })), "fired", `${key} ctrl=${ctrl}`);
      assert.deepEqual(fired, [id], `${key} ctrl=${ctrl}`);
    }
  }
});

test("S1: an unknown key cancels the prefix and goes through untouched", () => {
  const { m, fired } = build();
  m.press(keydown("b", { ctrl: true }));
  const ev = keydown("x");
  assert.equal(m.press(ev), "cancelled");
  assert.equal(ev.prevented, false);
  assert.deepEqual(fired, []);
  assert.equal(m.isArmed(), false);
});

test("S1: Escape disarms; a bare modifier key never does", () => {
  const { m, fired } = build();
  m.press(keydown("b", { ctrl: true }));
  assert.equal(m.press(keydown("Control")), "ignored");
  assert.equal(m.isArmed(), true);
  const esc = keydown("Escape");
  assert.equal(m.press(esc), "disarmed");
  assert.equal(esc.prevented, false);
  assert.deepEqual(fired, []);
});

test("S1: an Alt follow-up and an already-handled event are left alone", () => {
  const { m, fired } = build();
  m.press(keydown("b", { ctrl: true }));
  const ev = keydown("g", { alt: true });
  assert.equal(m.press(ev), "cancelled");
  assert.equal(ev.prevented, false);
  assert.deepEqual(fired, []);
  assert.equal(m.press(keydown("b", { ctrl: true, defaultPrevented: true })), "ignored");
  assert.equal(m.isArmed(), false);
});

test("S1: a second Ctrl+B while armed is the rail chord (Ctrl may stay held); a held key never fires", () => {
  const { m, clock, fired } = build();
  m.press(keydown("b", { ctrl: true }));
  assert.equal(m.press(keydown("b", { ctrl: true })), "fired");
  assert.deepEqual(fired, ["rail_toggle"]);
  assert.equal(m.isArmed(), false);
  assert.equal(clock.pending(), 0);
  // The browser's auto-repeat of a held Ctrl+B never arms or fires.
  const held = build();
  assert.equal(held.m.press(keydown("b", { ctrl: true, repeat: true })), "ignored");
  assert.equal(held.m.isArmed(), false);
  held.m.press(keydown("b", { ctrl: true }));
  assert.equal(held.m.press(keydown("b", { ctrl: true, repeat: true })), "ignored");
  assert.equal(held.m.isArmed(), true);
  assert.deepEqual(held.fired, []);
});

test("S1: the prefix times out after ~1 s and teaches the Q1 migration ONCE", () => {
  const { m, clock, changes, taught, store } = build();
  m.press(keydown("b", { ctrl: true }));
  clock.flush();
  assert.equal(m.isArmed(), false);
  assert.deepEqual(changes, [true, false]);
  assert.deepEqual(taught, ["timeout"]);
  assert.equal(store[SC.TEACH_STORAGE_KEY], "1");
  // The second timeout on the same device stays silent.
  m.press(keydown("b", { ctrl: true }));
  clock.flush();
  assert.deepEqual(taught, ["timeout"]);
});

test("S1/Q1: a rail toggle teaches once too — whichever comes first wins", () => {
  const rail = build();
  rail.m.press(keydown("b", { ctrl: true }));
  assert.equal(rail.m.press(keydown("b")), "fired");
  assert.deepEqual(rail.taught, ["rail"]);
  rail.m.press(keydown("b", { ctrl: true }));
  rail.clock.flush();
  assert.deepEqual(rail.taught, ["rail"]);

  const noStore = build({ storage: null });
  noStore.m.press(keydown("b", { ctrl: true }));
  noStore.clock.flush();
  assert.deepEqual(noStore.taught, ["timeout"], "without storage nothing is remembered, so it teaches");
});

test("S1: a follow-up after the timeout is just a key", () => {
  const { m, clock, fired } = build();
  m.press(keydown("b", { ctrl: true }));
  clock.flush();
  const ev = keydown("g");
  assert.equal(m.press(ev), "ignored");
  assert.equal(ev.prevented, false);
  assert.deepEqual(fired, []);
});

/* ---- S5: active call / drawer protection ----------------------------------- */

test("S5: while a call is active the prefix never arms and nothing fires", () => {
  let blocked = true;
  const { m, fired, clock, changes } = build({ isBlocked: () => blocked });
  const ev = keydown("b", { ctrl: true });
  assert.equal(m.press(ev), "ignored");
  assert.equal(ev.prevented, false);
  assert.equal(m.isArmed(), false);
  assert.equal(clock.pending(), 0);
  assert.deepEqual(changes, []);
  assert.equal(m.press(keydown("g")), "ignored");
  assert.deepEqual(fired, []);

  // A call that starts inside the armed window cancels the pending chord.
  blocked = false;
  m.press(keydown("b", { ctrl: true }));
  assert.equal(m.isArmed(), true);
  blocked = true;
  const g = keydown("g");
  assert.equal(m.press(g), "cancelled");
  assert.equal(g.prevented, false);
  assert.deepEqual(fired, []);
  assert.equal(m.isArmed(), false);
});

test("S5: drawerBlocked reads the DOM the drawer owns: open class or focus inside", () => {
  const drawer = {
    cls: "",
    contains: (el) => el === drawerInner,
    classList: { contains: (c) => c === drawer.cls },
  };
  const drawerInner = { id: "drawer-close" };
  const doc = { activeElement: null };
  assert.equal(SC.drawerBlocked(drawer, doc), false);
  drawer.cls = "open";
  assert.equal(SC.drawerBlocked(drawer, doc), true);
  drawer.cls = "";
  doc.activeElement = drawerInner;
  assert.equal(SC.drawerBlocked(drawer, doc), true);
  doc.activeElement = null;
  assert.equal(SC.drawerBlocked(null, doc), false);
});

/* ---- the shipped wiring ----------------------------------------------------- */

test("the module loads right after /actions-palette.js and before /zoom.js", () => {
  const html = read("index.html");
  assert.match(html, /<script src="\/actions-palette\.js"><\/script>\s*<script src="\/shortcuts\.js"><\/script>/);
  assert.ok(html.indexOf('<script src="/shortcuts.js">') < html.indexOf('<script src="/zoom.js">'));
  // The attachments adjacency pin stays intact.
  assert.match(html, /<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
});

test("index.html carries the hint host, the data-hint controls and the armed CSS", () => {
  const html = read("index.html");
  assert.match(html, /<div id="shortcuts-hints"[^>]*aria-hidden="true"[^>]*hidden/);
  assert.match(html, /body\.prefix-armed\b/);
  assert.match(html, /\.shortcut-key\b/);
  assert.match(html, /id="actions-palette-btn"[^>]*data-hint="g"/);
  assert.match(html, /id="settings-btn"[^>]*data-hint="s"/);
  assert.match(html, /id="pane-picker"[^>]*data-hint="q b"/);
  assert.match(html, /id="history-find-toggle"[^>]*data-hint="\/"/);
  assert.match(html, /id="pane-reply-input"[^>]*data-hint="i"/);
  assert.match(html, /id="zen-btn"[^>]*data-hint="z"/);
});

test("the module is part of the offline shell, stamped and served", () => {
  assert.match(read("sw.js"), /"\/shortcuts\.js"/);
  const server = fs.readFileSync(path.join(__dirname, "../../src/herdr_brain/server.py"), "utf8");
  assert.match(server, /\('src="\/shortcuts\.js"', 'src="\/shortcuts\.js\?v=\{v\}"'\)/);
  const pwa = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.match(pwa, /"shortcuts\.js"/);
});

test("Q1: herd-sheet no longer owns a bare Ctrl+B listener and exports the rail toggle", () => {
  const src = read("herd-sheet.js");
  assert.doesNotMatch(src, /key !== "b" && key !== "B"/);
  assert.doesNotMatch(src, /\(ev\.ctrlKey \|\| ev\.metaKey\)/);
  assert.match(src, /toggleRail: toggleRail/);
  assert.match(src, /function toggleRail\(\)/);
});

test("app.js wires the table through the verified openers and the call guard", () => {
  const src = read("app.js");
  assert.match(src, /Shortcuts\.createShortcuts\(/);
  assert.match(src, /isCallActive: function \(\) \{ return CallEngineUI\.isInCallGet\(\); \}/);
  assert.match(src, /rail_toggle: function \(\) \{ HerdSheetUI\.toggleRail\(\); \}/);
  assert.match(src, /find_history: function \(\) \{ CockpitUI\.openHistoryTab\(\); \}/);
  assert.match(src, /new_session: function \(\) \{ openNewSheet\(\); \}/);
  assert.match(src, /toggleActionsPalette\(true\)/);
});

test("the module never touches innerHTML, fetch or the audio path", () => {
  const src = read("shortcuts.js");
  assert.doesNotMatch(src, /innerHTML/);
  assert.doesNotMatch(src, /\bfetch\(/);
  assert.doesNotMatch(src, /call-engine|tts-engine|karaoke/);
  assert.match(src, /textContent/);
});

test("the i18n keys exist in BOTH locales and teach the new rail chord", () => {
  const keys = Object.keys(es).filter((k) => k.startsWith("shortcuts."));
  assert.ok(keys.length >= 10, `shortcuts.* keys: ${keys.length}`);
  for (const key of keys) {
    assert.equal(typeof en[key], "string", `en ${key}`);
    assert.ok(en[key].length > 0, `en ${key}`);
  }
  assert.match(es["shortcuts.teach"], /Ctrl\+B b/);
  assert.match(en["shortcuts.teach"], /Ctrl\+B b/);
});

test("the untouched static pins hold", () => {
  const html = read("index.html");
  assert.equal((html.match(/var\(--panel-2/g) || []).length, 9);
  assert.match(html, /#conversation \.turn\.has-rendered > span:not\(\.who\)/);
});
