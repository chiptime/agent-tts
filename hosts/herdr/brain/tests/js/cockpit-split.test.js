/* node --test unit checks for P132-51 cockpit split (Fase A).
 *
 * Tests the pure Cockpit.Split helpers exported from static/cockpit.js
 * and the createCockpit integration against a minimal fake DOM:
 * - viewport gating (>= 1280px only)
 * - localStorage persistence with private-mode try/catch safety
 * - panel visibility resolution (agent + secondary on wide split;
 *   single active panel below 1280px or when split is off)
 * - tab switching between terminal and files updates the right panel
 */

const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "src", "herdr_brain", "static");
const Cockpit = require(path.join(STATIC, "cockpit.js"));

test("Cockpit.Split exports the pure helper surface", () => {
  assert.ok(Cockpit.Split, "Cockpit.Split namespace exists");
  assert.strictEqual(Cockpit.Split.MIN_WIDTH, 1280);
  assert.strictEqual(typeof Cockpit.Split.STORAGE_KEY, "string");
  assert.strictEqual(typeof Cockpit.Split.isSplitViewport, "function");
  assert.strictEqual(typeof Cockpit.Split.isSecondaryTab, "function");
  assert.strictEqual(typeof Cockpit.Split.readPref, "function");
  assert.strictEqual(typeof Cockpit.Split.writePref, "function");
  assert.strictEqual(typeof Cockpit.Split.resolvePanels, "function");
});

test("isSplitViewport gates strictly at >= 1280px", () => {
  assert.strictEqual(Cockpit.Split.isSplitViewport(390), false);
  assert.strictEqual(Cockpit.Split.isSplitViewport(768), false);
  assert.strictEqual(Cockpit.Split.isSplitViewport(1279), false);
  assert.strictEqual(Cockpit.Split.isSplitViewport(1280), true);
  assert.strictEqual(Cockpit.Split.isSplitViewport(1440), true);
  assert.strictEqual(Cockpit.Split.isSplitViewport(undefined), false);
  assert.strictEqual(Cockpit.Split.isSplitViewport(null), false);
});

test("readPref / writePref persist '1'/'0' and survive throwing storage", () => {
  const data = {};
  const okStorage = {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v); },
  };
  assert.strictEqual(Cockpit.Split.readPref(okStorage), false);
  Cockpit.Split.writePref(okStorage, true);
  assert.strictEqual(data[Cockpit.Split.STORAGE_KEY], "1");
  assert.strictEqual(Cockpit.Split.readPref(okStorage), true);
  Cockpit.Split.writePref(okStorage, false);
  assert.strictEqual(data[Cockpit.Split.STORAGE_KEY], "0");
  assert.strictEqual(Cockpit.Split.readPref(okStorage), false);

  const throwingStorage = {
    getItem: () => { throw new Error("SecurityError"); },
    setItem: () => { throw new Error("QuotaExceededError"); },
  };
  assert.strictEqual(Cockpit.Split.readPref(throwingStorage), false);
  assert.doesNotThrow(() => Cockpit.Split.writePref(throwingStorage, true));
  assert.strictEqual(Cockpit.Split.readPref(null), false);
  assert.doesNotThrow(() => Cockpit.Split.writePref(null, true));
});

test("resolvePanels keeps single panel when split is off or viewport < 1280px", () => {
  const offWide = Cockpit.Split.resolvePanels("agent", "files", false, 1280);
  assert.deepStrictEqual(offWide, {
    splitActive: false,
    secondaryTab: "files",
    showAgent: true,
    showTerminal: false,
    showFiles: false,
  });

  const onTablet = Cockpit.Split.resolvePanels("terminal", "files", true, 768);
  assert.deepStrictEqual(onTablet, {
    splitActive: false,
    secondaryTab: "files",
    showAgent: false,
    showTerminal: true,
    showFiles: false,
  });

  const onMobile = Cockpit.Split.resolvePanels("files", "terminal", true, 390);
  assert.deepStrictEqual(onMobile, {
    splitActive: false,
    secondaryTab: "terminal",
    showAgent: false,
    showTerminal: false,
    showFiles: true,
  });
});

test("resolvePanels shows agent + secondary side-by-side at >= 1280px", () => {
  // Default from agent tab opens files on the right
  const fromAgent = Cockpit.Split.resolvePanels("agent", null, true, 1280);
  assert.deepStrictEqual(fromAgent, {
    splitActive: true,
    secondaryTab: "files",
    showAgent: true,
    showTerminal: false,
    showFiles: true,
  });

  // Remembers last secondary tab when on agent
  const fromAgentRemembered = Cockpit.Split.resolvePanels("agent", "terminal", true, 1280);
  assert.deepStrictEqual(fromAgentRemembered, {
    splitActive: true,
    secondaryTab: "terminal",
    showAgent: true,
    showTerminal: true,
    showFiles: false,
  });

  // Selecting terminal tab swaps right column while keeping agent visible
  const onTerminal = Cockpit.Split.resolvePanels("terminal", "files", true, 1280);
  assert.deepStrictEqual(onTerminal, {
    splitActive: true,
    secondaryTab: "terminal",
    showAgent: true,
    showTerminal: true,
    showFiles: false,
  });

  // Selecting files tab swaps right column while keeping agent visible
  const onFiles = Cockpit.Split.resolvePanels("files", "terminal", true, 1280);
  assert.deepStrictEqual(onFiles, {
    splitActive: true,
    secondaryTab: "files",
    showAgent: true,
    showTerminal: false,
    showFiles: true,
  });
});

function makeEl(id) {
  const classes = new Set();
  const listeners = {};
  const el = {
    id: id || "",
    className: "",
    textContent: "",
    innerHTML: "",
    value: "",
    disabled: false,
    hidden: false,
    style: { getPropertyValue: () => "", setProperty: () => {} },
    classList: {
      add: (...c) => c.forEach((x) => { classes.add(x); el.className = [...classes].join(" "); }),
      remove: (...c) => c.forEach((x) => { classes.delete(x); el.className = [...classes].join(" "); }),
      toggle: (c, force) => {
        const on = force === undefined ? !classes.has(c) : !!force;
        if (on) classes.add(c); else classes.delete(c);
        el.className = [...classes].join(" ");
        return on;
      },
      contains: (c) => classes.has(c),
    },
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
    removeEventListener() {},
    dispatch(ev) { (listeners[ev] || []).forEach((fn) => fn({ type: ev, preventDefault() {} })); },
    appendChild() {}, remove() {}, focus() {}, click() { this.dispatch("click"); },
    querySelector: () => null, querySelectorAll: () => [], closest: () => null,
    children: [], childNodes: [], parentNode: null, scrollHeight: 0, scrollTop: 0, clientHeight: 0,
  };
  return el;
}

function fakeEnv(width, initialStore) {
  const els = {};
  const store = { ...(initialStore || {}) };
  const winListeners = {};
  globalThis.window = {
    innerWidth: width,
    addEventListener(ev, fn) { (winListeners[ev] ||= []).push(fn); },
    dispatch(ev) { (winListeners[ev] || []).forEach((fn) => fn({ type: ev })); },
  };
  globalThis.document = {
    getElementById: (id) => (els[id] ||= makeEl(id)),
    querySelector: (sel) => (els[sel] ||= makeEl(sel)),
    querySelectorAll: () => [],
    createElement: () => makeEl(),
    addEventListener() {},
    body: makeEl("body"), documentElement: makeEl("html"), head: makeEl("head"),
    currentScript: null, baseURI: "http://localhost/",
  };
  globalThis.localStorage = {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: (k) => { delete store[k]; },
  };
  return { els, store };
}

function makeCockpit(fetchCalls) {
  delete require.cache[require.resolve(path.join(STATIC, "cockpit.js"))];
  return require(path.join(STATIC, "cockpit.js")).createCockpit({
    t: (k) => k,
    readFetch: (url) => {
      if (fetchCalls) fetchCalls.push(url);
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    },
    maybeOfferPairing: () => {}, attachReplay: () => {}, paintRunsInto: () => {},
    safeRender: (_n, fn) => fn(), mermaidViewer: null, reader: null,
    chip: makeEl("chip"), replyKeys: makeEl("replyKeys"), TAB_KEY: "herdr-brain-agent-tab",
    syncGlanceReplay: () => {}, prepareReaderControls: () => {},
    herdRowMatches: () => false, agentDisplayName: () => "?", formatContextWindow: () => "",
    selectedPane: () => "w1:p1", lastEffectivePane: () => "w1:p1", lastView: () => null,
  });
}

test("createCockpit: toggle persists split, restores on wide boot without boot fetches, disables below 1280px", () => {
  // 1. Boot at 1280px with no pref: split off
  const env1 = fakeEnv(1280);
  const fetches1 = [];
  const api1 = makeCockpit(fetches1);
  assert.strictEqual(document.body.classList.contains("cockpit-split"), false);
  assert.strictEqual(env1.els["cockpit-split-toggle"].getAttribute("aria-pressed"), "false");
  assert.strictEqual(fetches1.length, 0, "no fetches at boot");

  // Activate split via toggle -> agent + files visible, pref saved
  env1.els["cockpit-split-toggle"].click();
  assert.strictEqual(document.body.classList.contains("cockpit-split"), true);
  assert.strictEqual(env1.els["cockpit-split-toggle"].getAttribute("aria-pressed"), "true");
  assert.strictEqual(env1.els["agent-panel"].classList.contains("hidden"), false);
  assert.strictEqual(env1.els["files-panel"].classList.contains("hidden"), false);
  assert.strictEqual(env1.els["terminal-panel"].classList.contains("hidden"), true);
  assert.strictEqual(env1.store[Cockpit.Split.STORAGE_KEY], "1");

  // Switch to terminal tab -> agent + terminal visible
  api1.selectAgentTab("terminal");
  assert.strictEqual(env1.els["agent-panel"].classList.contains("hidden"), false);
  assert.strictEqual(env1.els["terminal-panel"].classList.contains("hidden"), false);
  assert.strictEqual(env1.els["files-panel"].classList.contains("hidden"), true);

  // Resize below 1280px -> split disabled, only active tab visible
  globalThis.window.innerWidth = 768;
  globalThis.window.dispatch("resize");
  assert.strictEqual(document.body.classList.contains("cockpit-split"), false);
  assert.strictEqual(env1.els["cockpit-split-toggle"].getAttribute("aria-pressed"), "false");
  assert.strictEqual(env1.els["agent-panel"].classList.contains("hidden"), true);
  assert.strictEqual(env1.els["terminal-panel"].classList.contains("hidden"), false);

  // 2. Reload at 1280px with pref="1" -> restores split with ZERO boot fetches
  const env2 = fakeEnv(1280, { [Cockpit.Split.STORAGE_KEY]: "1" });
  const fetches2 = [];
  makeCockpit(fetches2);
  assert.strictEqual(document.body.classList.contains("cockpit-split"), true);
  assert.strictEqual(env2.els["cockpit-split-toggle"].getAttribute("aria-pressed"), "true");
  assert.strictEqual(env2.els["agent-panel"].classList.contains("hidden"), false);
  assert.strictEqual(env2.els["files-panel"].classList.contains("hidden"), false);
  assert.strictEqual(fetches2.length, 0, "restoring split at boot must NOT trigger fetches");
});
