/* node --test suite for the PN-22 phase 1 module contracts.
 *
 * app.js is a single browser-only IIFE (DOM, fetch, timers) that node
 * cannot load; the three extracted modules follow the window.X factory
 * pattern with `module.exports`, so their CONTRACTS are testable here:
 *  - each module file exists, exports its factory and exposes its global
 *    in the browser (the IIFE tail);
 *  - index.html loads each module BEFORE app.js (deps are injected by
 *    app.js at creation, so the factory must exist first);
 *  - sw.js SHELL_ASSETS and the browser harness static list carry them;
 *  - app.js creates each module and keeps only same-name glue for it;
 *  - Cockpit and HerdSheet are CREATED here against a fake DOM and driven
 *    through their documented api (CallEngine's creation needs the
 *    speech.js/karaoke.js browser globals — the browser harnesses and the
 *    PN-22 differential harness own that proof). */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const MODULES = [
  { file: "call-engine.js", global: "CallEngine", factory: "createCallEngine", api: "CallEngineUI" },
  { file: "cockpit.js", global: "Cockpit", factory: "createCockpit", api: "CockpitUI" },
  { file: "herd-sheet.js", global: "HerdSheet", factory: "createHerdSheet", api: "HerdSheetUI" },
];

/* ---- structural contracts (fail the moment an extraction is reverted) ---- */

for (const m of MODULES) {
  test(`${m.file} exists and exposes window.${m.global} with ${m.factory}`, () => {
    const src = read(m.file);
    assert.ok(src.includes(`function ${m.factory}(deps)`), `${m.factory}(deps) must exist`);
    assert.ok(src.includes(`global.${m.global} = api;`), `the browser global must be ${m.global}`);
    assert.ok(src.includes("module.exports = api"), "node export for the contract tests");
    assert.ok(/never reaches into[\s*]+app\.js locals/.test(src),
      "the no-reaching-into-app-locals rule is documented in the module header");
  });

  test(`index.html loads ${m.file} before app.js`, () => {
    const html = read("index.html");
    const at = html.indexOf(`src="/${m.file}"`);
    const app = html.indexOf('src="/app.js"');
    assert.ok(at !== -1, `${m.file} must be loaded by index.html`);
    assert.ok(app !== -1 && at < app, `${m.file} must load before app.js`);
  });

  test(`sw.js SHELL_ASSETS lists /${m.file}`, () => {
    const sw = read("sw.js");
    assert.ok(sw.includes(`"/${m.file}"`), `/${m.file} must be part of the offline shell`);
  });

  test(`app.js creates ${m.global} (${m.api}) and keeps only glue`, () => {
    const app = read("app.js");
    const create = app.indexOf(`window.${m.global}.${m.factory}({`);
    assert.ok(create !== -1, `app.js must call window.${m.global}.${m.factory}`);
    // The extraction is real: a distinctive line of the moved BODY lives
    // only in the module — app.js keeps just the same-name glue forward.
    const body = m.file === "cockpit.js" ? "if (glanceNeedsWipe) {"
      : m.file === "herd-sheet.js" ? '"peer:" + lastPeers[i].name'
      : "earlyAskJob = speech.speech_request_id;";
    assert.ok(read(m.file).includes(body), `the moved body must live in ${m.file}`);
    assert.ok(!app.includes(body), `the moved body must not survive in app.js (${m.file})`);
  });
}

test("the browser harness static list carries all three modules", () => {
  const src = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  for (const m of MODULES) assert.ok(src.includes(`"${m.file}"`), `${m.file} must be served to the harnesses`);
});

/* ---- behavioural contracts: Cockpit + HerdSheet against a fake DOM ---- */

function makeEl(id) {
  const classes = new Set();
  const el = {
    id: id || "", className: "", textContent: "", innerHTML: "", value: "", disabled: false,
    hidden: false, style: { getPropertyValue: () => "", setProperty: () => {} },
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
    addEventListener() {}, removeEventListener() {},
    appendChild() {}, remove() {}, focus() {}, click() {},
    querySelector: () => null, querySelectorAll: () => [], closest: () => null,
    children: [], childNodes: [], parentNode: null, scrollHeight: 0, scrollTop: 0, clientHeight: 0,
  };
  return el;
}

function fakeEnv() {
  const els = {};
  const store = {};
  globalThis.window = globalThis;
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

test("Cockpit: the agent tab restores, tabs swap panels, the api exposes the cockpit surface", () => {
  const { els } = fakeEnv();
  delete require.cache[require.resolve(path.join(STATIC, "cockpit.js"))];
  const api = require(path.join(STATIC, "cockpit.js")).createCockpit({
    t: (k) => k, readFetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve({}) }),
    maybeOfferPairing: () => {}, attachReplay: () => {}, paintRunsInto: () => {},
    safeRender: (_n, fn) => fn(), mermaidViewer: null, reader: null,
    chip: makeEl("chip"), replyKeys: makeEl("replyKeys"), TAB_KEY: "herdr-brain-agent-tab",
    syncGlanceReplay: () => {}, prepareReaderControls: () => {},
    herdRowMatches: () => false, agentDisplayName: () => "?", formatContextWindow: () => "",
    selectedPane: () => "w1:p1", lastEffectivePane: () => "w1:p1", lastView: () => null,
  });
  assert.strictEqual(api.currentAgentTabIdGet(), "agent", "boot restores the agent tab");
  assert.ok(!els["agent-panel"].classList.contains("hidden"));
  assert.ok(els["terminal-panel"].classList.contains("hidden"));
  api.selectAgentTab("terminal");
  assert.strictEqual(api.currentAgentTabIdGet(), "terminal");
  assert.ok(els["agent-panel"].classList.contains("hidden"), "the agent panel hides");
  assert.ok(!els["terminal-panel"].classList.contains("hidden"), "the terminal panel shows");
  assert.strictEqual(globalThis.localStorage.getItem("herdr-brain-agent-tab"), "terminal",
    "the chosen tab persists under the monolith's storage key");
  for (const name of ["renderGlance", "renderGlanceLabel", "renderScreen", "refreshMirror",
    "glanceNeedsWipeSet", "lastScreenTextSet"]) {
    assert.strictEqual(typeof api[name], "function", `api.${name}`);
  }
  api.glanceNeedsWipeSet(true);
  api.lastScreenTextSet("$ ls");
});

test("HerdSheet: host-aware row matching, qualified ids, the sheet api surface", () => {
  fakeEnv();
  delete require.cache[require.resolve(path.join(STATIC, "herd-sheet.js"))];
  const api = require(path.join(STATIC, "herd-sheet.js")).createHerdSheet({
    t: (k) => k, showToast: () => {}, withDeviceAuth: (o) => o, maybeOfferPairing: () => {},
    readFetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve({}) }),
    safeRender: (_n, fn) => fn(), markPollError: () => {}, refreshState: () => {},
    refreshView: () => {}, refreshConversation: () => {}, modelSwitchPoll: null,
    refreshModelSwitchOffer: () => {}, refreshOperatorDock: () => {}, renderPending: () => {},
    headerState: {}, publishPaneSelection: () => {}, readerSync: () => {}, PANE_KEY: "herdr-brain-pane",
    refreshMirror: () => {}, syncScreenBacklog: () => {}, historyFollowPane: () => {},
    refreshWorkspaceFiles: () => {}, renderGlanceLabel: () => {}, historyPaneChanged: () => {},
    glanceNeedsWipeSet: () => {}, lastScreenTextSet: () => {}, currentAgentTabIdGet: () => "agent",
    panePicker: makeEl("pane-picker"), panePickerLabel: makeEl("pane-picker-label"),
    panePickerSub: makeEl("pane-picker-sub"),
    selectedPane: () => "w1:p1", selectedPaneSet: () => {},
    lastEffectivePane: () => "w1:p1", lastEffectivePaneSet: () => {}, lastView: () => null,
  });
  const remote = { host: "bluefin", pane_id: "p9" };
  assert.strictEqual(api.paneRowId(remote), "bluefin:p9", "remote rows key on the qualified address");
  assert.strictEqual(api.herdRowMatches(remote, "bluefin:p9"), true);
  assert.strictEqual(api.herdRowMatches(remote, "p9"), false, "a bare id never matches a host-tagged row");
  assert.strictEqual(api.herdRowMatches({ pane_id: "p9" }, "p9"), true);
  assert.strictEqual(api.convSheetOpenGet(), false, "the sheet boots closed");
  api.convSheetOpenSet(true);
  assert.strictEqual(api.convSheetOpenGet(), true);
  assert.deepStrictEqual(api.lastHerdGet(), [], "the herd boots empty");
  for (const name of ["renderHerd", "selectAgent", "refreshHerd", "blockedAgents", "herdEntry",
    "setConvSheet", "openConvSheet", "closeConvSheet", "lastPeersGet"]) {
    assert.strictEqual(typeof api[name], "function", `api.${name}`);
  }
});

/* ---- seam completeness: every module member anyone references exists ----
 * The seam class that bit PN-22: app.js (and the other modules, through
 * their injected deps) name `XUI.member` / `window.X.member`, and a member
 * missing from the module's returned API is `undefined` until the call
 * site runs (the focused suites booted fine; only the full browser suite
 * reached mountReader and threw "Cannot read properties of undefined
 * (reading 'apply')"). This pins the contract statically. */

const API_VARS = { CallEngineUI: "call-engine.js", CockpitUI: "cockpit.js", HerdSheetUI: "herd-sheet.js" };

function returnedApi(file) {
  const src = read(file);
  const ret = src.slice(src.lastIndexOf("    return {"));
  const end = ret.indexOf("_deps");
  return new Set([...ret.slice(0, end === -1 ? undefined : end).matchAll(/^\s+([A-Za-z_$][\w$]*):/gm)].map((m) => m[1]));
}

test("seam completeness: every CockpitUI/HerdSheetUI/CallEngineUI member used anywhere is in the module api", () => {
  const apis = {};
  for (const [v, f] of Object.entries(API_VARS)) apis[v] = returnedApi(f);
  const sources = ["app.js", "call-engine.js", "cockpit.js", "herd-sheet.js"].map(read);
  const missing = [];
  for (const src of sources) {
    for (const m of src.matchAll(/\b(CallEngineUI|CockpitUI|HerdSheetUI)\.([A-Za-z_$][\w$]*)/g)) {
      if (!apis[m[1]].has(m[2])) missing.push(`${m[1]}.${m[2]}`);
    }
  }
  assert.deepStrictEqual([...new Set(missing)].sort(), [],
    "every module member referenced by app.js or another module must be returned by its factory");
});

test("seam completeness: every window.<Module>.<member> use names the module's exported factory", () => {
  const sources = ["app.js", "call-engine.js", "cockpit.js", "herd-sheet.js"].map(read);
  for (const m of MODULES) {
    const exported = read(m.file).match(/var api = \{ ([A-Za-z_$][\w$]*): /);
    assert.ok(exported, `${m.file} must export a factory`);
    for (const src of sources) {
      for (const use of src.matchAll(new RegExp(`\\bwindow\\.${m.global}\\.([A-Za-z_$][\\w$]*)`, "g"))) {
        assert.strictEqual(use[1], exported[1],
          `window.${m.global}.${use[1]} must be the module's export (${exported[1]})`);
      }
    }
  }
});
