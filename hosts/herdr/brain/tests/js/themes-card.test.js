/* node --test suite for the Ajustes themes card (POST-04B T2).
 *
 * The fake DOM implements only the surface createThemesUI touches
 * (same plain-object approach as status-cards.test.js: no jsdom, no
 * dependencies) — plus the hard C1 pin: `innerHTML` THROWS on these
 * nodes, so any use of innerHTML with server data fails the suite.
 * Seams are injected exactly as app.js wires them (request = readFetch,
 * style = documentElement.style, applyMode = the claro/oscuro toggle
 * callback), so the suite pins the wire shapes:
 * - GET /themes fires only on refresh (the Ajustes-open seam), never
 *   by constructing the card — the boot contract (C3) stays clean.
 * - claro/oscuro selection drives the EXISTING toggle (applyMode);
 *   every other theme applies sanitized tokens as CSS custom
 *   properties and persists the clean schema:1 doc in localStorage.
 * - restoreStoredTheme applies the stored doc defensively: unknown
 *   tokens dropped, non-hex/non-wash-rgba values dropped, corrupt
 *   JSON ignored — and never talks to the network. */

const test = require("node:test");
const assert = require("node:assert");
const {
  createThemesUI,
  sanitizeThemeDoc,
  restoreStoredTheme,
  applyThemeTokens,
  clearThemeTokens,
  THEME_TOKENS,
  THEME_DOC_KEY,
} = require("../../src/herdr_brain/static/settings.js");

/* ---- fake DOM (test infrastructure, status-cards.test.js subset) ---- */

function makeNode() {
  const node = {
    attributes: {},
    children: [],
    textContent: "",
    value: "",
    disabled: false,
    style: {
      set: {},
      removed: [],
      setProperty(name, value) { this.set[name] = value; },
      removeProperty(name) { this.removed.push(name); delete this.set[name]; },
    },
    listeners: {},
    getAttribute(name) { return node.attributes[name] !== undefined ? node.attributes[name] : null; },
    clicks: 0,
    click() { node.clicks++; },
    get firstChild() { return node.children[0] || null; },
    removeChild(child) {
      const at = node.children.indexOf(child);
      if (at !== -1) node.children.splice(at, 1);
      return child;
    },
    get innerHTML() { throw new Error("innerHTML is forbidden (C1): use textContent"); },
    set innerHTML(_) { throw new Error("innerHTML is forbidden (C1): use textContent"); },
    classList: {
      add(c) { node.attributes["class"] = (node.attributes["class"] || "") + " " + c; },
      remove(c) {
        node.attributes["class"] = (node.attributes["class"] || "")
          .split(/\s+/).filter((x) => x && x !== c).join(" ");
      },
      toggle(c, force) {
        const has = (node.attributes["class"] || "").split(/\s+/).includes(c);
        const want = force === undefined ? !has : !!force;
        if (want) node.classList.add(c);
        else node.classList.remove(c);
      },
      contains(c) {
        return (node.attributes["class"] || "").split(/\s+/).includes(c);
      },
    },
    appendChild(child) { node.children.push(child); return child; },
    setAttribute(name, value) { node.attributes[name] = String(value); },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    dispatch(type, event) { (node.listeners[type] || []).forEach((fn) => fn(event)); },
    focus() {},
  };
  return node;
}

function makeDoc(dataTheme) {
  const ids = {};
  const created = [];
  const html = makeNode();
  html.attributes["data-theme"] = dataTheme === undefined ? "dark" : dataTheme;
  return {
    documentElement: html,
    body: makeNode(),
    created,
    createElement: (tag) => {
      const n = makeNode();
      n.tagName = tag;
      created.push(n);
      return n;
    },
    getElementById(id) {
      if (!ids[id]) ids[id] = makeNode();
      return ids[id];
    },
  };
}

function makeStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

function makeCatalogHttp() {
  const calls = [];
  const responder = { queue: [] };
  const request = (url, options) => {
    calls.push({ url, options: options || {} });
    const next = responder.queue.shift();
    if (next && next.reject) return Promise.reject(new Error("network down"));
    if (next === undefined) return Promise.reject(new Error("no scripted response"));
    return Promise.resolve({
      status: next.status,
      ok: next.status >= 200 && next.status < 300,
      json: () => Promise.resolve(next.json),
    });
  };
  return { request, calls, responder };
}

function find(root, className) {
  const walk = (node) => {
    for (const child of node.children || []) {
      if ((child.attributes["class"] || "").split(/\s+/).includes(className)) return child;
      const found = walk(child);
      if (found) return found;
    }
    return null;
  };
  return walk(root);
}

function findAll(root, className) {
  const out = [];
  const walk = (node) => {
    for (const child of node.children || []) {
      if ((child.attributes["class"] || "").split(/\s+/).includes(className)) out.push(child);
      walk(child);
    }
  };
  walk(root);
  return out;
}

/* ---- fixtures: the exact entry shapes the server ships ---- */

const SOL = {
  schema: 1,
  id: "alto-contraste-sol",
  name: "Alto contraste (sol)",
  description: "Para exteriores a pleno sol: negro sobre blanco, acentos saturados.",
  tokens: {
    bg: "#ffffff", panel: "#ffffff", text: "#000000",
    muted: "#262626", line: "#595959",
    accent: "#006400", danger: "#b91c1c", warn: "#7a4d00",
    blue: "#0b3d91", "chip-bg": "#f0f0f0",
    "cockpit-bg": "#ffffff", "terminal-bg": "#0a0a0a",
    "warn-wash": "#f7e9c4",
    "user-wash": "rgba(0,100,64,0.15)",
    "user-line": "rgba(0,100,64,0.45)",
    "oc-bg": "#f0f2f5", "oc-panel": "#e9edf3",
    "oc-purple": "#4c1d95", "oc-green": "#14532d",
    "oc-amber": "#78350f", "oc-blue": "#1e3a8a",
  },
  built_in: true,
};

const USER = {
  schema: 1,
  id: "mi-tema",
  name: "Mi tema",
  description: "Uno propio",
  tokens: Object.assign({}, SOL.tokens, { accent: "#0a5c3e" }),
  built_in: false,
};

function catalogPayload(entries) {
  return { status: 200, json: { themes: entries || [SOL, USER], skipped: [] } };
}

function makeUI(opts) {
  opts = opts || {};
  const http = makeCatalogHttp();
  const writes = makeCatalogHttp();
  const doc = makeDoc(opts.dataTheme);
  const storage = opts.storage || makeStorage();
  const modes = [];
  const ui = createThemesUI({
    doc,
    storage,
    style: doc.documentElement.style,
    request: http.request,
    write: writes.request,
    t: opts.t || ((key) => null),
    applyMode: (mode) => modes.push(mode),
    navigator: opts.navigator || null,
    createObjectURL: () => "blob:fake-url",
    revokeObjectURL: () => {},
  });
  return {
    ui, http, writes, doc, storage, modes,
    box: () => doc.getElementById("themes-box"),
    anchors: () => doc.created.filter((n) => n.tagName === "a"),
  };
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

/* ---- pure: sanitizeThemeDoc (the C1 client gate) ---- */

test("sanitizeThemeDoc accepts a valid doc and strips unknown extras", () => {
  const clean = sanitizeThemeDoc(Object.assign({}, USER, { built_in: false, sneaky: "x" }));
  assert.ok(clean);
  assert.equal(clean.id, "mi-tema");
  assert.equal(clean.schema, 1);
  assert.ok(!("sneaky" in clean));
  assert.ok(!("built_in" in clean));
  assert.equal(Object.keys(clean.tokens).length, Object.keys(USER.tokens).length);
});

test("sanitizeThemeDoc drops unknown tokens and invalid values, keeps valid ones", () => {
  const tokens = Object.assign({}, USER.tokens, { "not-a-token": "#000000" });
  tokens["evil--x"] = "#000000";
  const clean = sanitizeThemeDoc({ schema: 1, id: "x", name: "X", tokens });
  assert.ok(clean);
  assert.equal(clean.tokens.bg, "#ffffff");
  assert.ok(!("not-a-token" in clean.tokens));
  assert.ok(!("evil--x" in clean.tokens));
  assert.equal(Object.keys(clean.tokens).length, Object.keys(USER.tokens).length);
});

test("sanitizeThemeDoc refuses missing required tokens", () => {
  const doc = { schema: 1, id: "x", name: "X", tokens: { bg: "#101010" } };
  assert.equal(sanitizeThemeDoc(doc), null);
});

test("sanitizeThemeDoc refuses bad schema, bad slug, empty name, non-object", () => {
  assert.equal(sanitizeThemeDoc({ schema: 2, id: "x", name: "X", tokens: USER.tokens }), null);
  assert.equal(sanitizeThemeDoc({ schema: 1, id: "../etc", name: "X", tokens: USER.tokens }), null);
  assert.equal(sanitizeThemeDoc({ schema: 1, id: "x", name: "  ", tokens: USER.tokens }), null);
  assert.equal(sanitizeThemeDoc(null), null);
  assert.equal(sanitizeThemeDoc("theme"), null);
  assert.equal(sanitizeThemeDoc({ schema: 1, id: "x", name: "X", tokens: "all" }), null);
});

test("sanitizeThemeDoc refuses non-hex values and rgba outside the wash tokens", () => {
  const bad = { schema: 1, id: "x", name: "X", tokens: Object.assign({}, USER.tokens, { bg: "url(https://beacon)" }) };
  assert.equal(sanitizeThemeDoc(bad), null);
  const rgbaAccent = { schema: 1, id: "x", name: "X", tokens: Object.assign({}, USER.tokens, { accent: "rgba(1,2,3,0.5)" }) };
  assert.equal(sanitizeThemeDoc(rgbaAccent), null);
  const washRgba = { schema: 1, id: "x", name: "X", tokens: Object.assign({}, USER.tokens, { "user-line": "rgba(10,20,30,0.4)" }) };
  assert.ok(sanitizeThemeDoc(washRgba));
});

test("THEME_TOKENS mirrors the 21 stylesheet tokens (order-stable apply)", () => {
  assert.equal(THEME_TOKENS.length, 21);
  for (const name of ["bg", "panel", "text", "muted", "line", "accent", "danger", "warn",
    "blue", "chip-bg", "cockpit-bg", "terminal-bg", "warn-wash", "user-wash", "user-line",
    "oc-bg", "oc-panel", "oc-purple", "oc-green", "oc-amber", "oc-blue"]) {
    assert.ok(THEME_TOKENS.includes(name), name);
  }
});

/* ---- pure: apply/clear/restore ---- */

test("applyThemeTokens sets only the doc's tokens as --<token> custom properties", () => {
  const style = makeNode().style;
  const required = {};
  for (const name of ["bg", "panel", "chip-bg", "text", "muted", "accent", "danger", "warn", "blue"]) {
    required[name] = "#101010";
  }
  applyThemeTokens(sanitizeThemeDoc({ schema: 1, id: "x", name: "X", tokens: required }), style);
  assert.equal(style.set["--bg"], "#101010");
  assert.equal(style.set["--panel"], "#101010");
  /* the optional tokens stay untouched (stylesheet fallback rides) */
  assert.equal(Object.keys(style.set).length, 9);
  assert.ok(!("--line" in style.set));
});

test("clearThemeTokens removes every known token override", () => {
  const style = makeNode().style;
  applyThemeTokens(sanitizeThemeDoc(USER), style);
  clearThemeTokens(style);
  assert.deepEqual(Object.keys(style.set), []);
  assert.equal(style.removed.length, THEME_TOKENS.length);
});

test("restoreStoredTheme applies a stored doc without any fetch (C3 boot)", () => {
  const storage = makeStorage();
  storage.setItem(THEME_DOC_KEY, JSON.stringify(USER));
  const style = makeNode().style;
  const restored = restoreStoredTheme(storage, style);
  assert.ok(restored);
  assert.equal(restored.id, "mi-tema");
  assert.equal(style.set["--accent"], "#0a5c3e");
});

test("restoreStoredTheme ignores corrupt or invalid payloads", () => {
  const storage = makeStorage();
  storage.setItem(THEME_DOC_KEY, "{not json");
  const style = makeNode().style;
  assert.equal(restoreStoredTheme(storage, style), null);
  assert.deepEqual(Object.keys(style.set), []);
  storage.setItem(THEME_DOC_KEY, JSON.stringify({ schema: 1, id: "x", name: "X", tokens: { bg: "nope" } }));
  assert.equal(restoreStoredTheme(storage, style), null);
});

/* ---- createThemesUI: the card ---- */

test("constructing the card fires NO fetch; refresh() fetches the catalog once (C3)", async () => {
  const made = makeUI();
  assert.equal(made.http.calls.length, 0);
  made.http.responder.queue = [catalogPayload()];
  made.ui.refresh();
  await tick();
  await tick();
  assert.equal(made.http.calls.length, 1);
  assert.equal(made.http.calls[0].url, "/themes");
  const items = findAll(made.box(), "themes-item");
  assert.equal(items.length, 2);
  assert.equal(items[0].textContent, "Alto contraste (sol)");
  assert.equal(items[1].textContent, "Mi tema");
});

test("the active marker rides data-theme when no theme doc is stored", async () => {
  const made = makeUI({ dataTheme: "dark" });
  made.http.responder.queue = [{ status: 200, json: { themes: [
    { schema: 1, id: "claro", name: "Claro", tokens: USER.tokens, built_in: true },
    { schema: 1, id: "oscuro", name: "Oscuro", tokens: USER.tokens, built_in: true },
  ], skipped: [] } }];
  made.ui.refresh();
  await tick();
  await tick();
  const items = findAll(made.box(), "themes-item");
  assert.ok(items[0].attributes["class"].split(/\s+/).indexOf("active") === -1, "claro is not active on a dark base");
  assert.ok(items[1].attributes["class"].split(/\s+/).includes("active"), "oscuro is active on a dark base");
});

test("selecting sol applies its tokens inline, persists the doc, and never calls applyMode", async () => {
  const made = makeUI();
  made.http.responder.queue = [catalogPayload()];
  made.ui.refresh();
  await tick();
  await tick();
  const sol = findAll(made.box(), "themes-item")[0];
  sol.dispatch("click", {});
  assert.deepEqual(made.modes, []);
  assert.equal(made.doc.documentElement.style.set["--bg"], "#ffffff");
  assert.equal(made.doc.documentElement.style.set["--accent"], "#006400");
  const stored = JSON.parse(made.storage.getItem(THEME_DOC_KEY));
  assert.equal(stored.id, "alto-contraste-sol");
  assert.ok(!("built_in" in stored));
  const items = findAll(made.box(), "themes-item");
  assert.ok(items[0].attributes["class"].split(/\s+/).includes("active"));
});

test("selecting claro/oscuro drives the existing toggle and clears overrides", async () => {
  const made = makeUI();
  /* a user theme is active first: its overrides must go away */
  made.ui.activate(USER);
  assert.equal(made.doc.documentElement.style.set["--accent"], "#0a5c3e");

  made.http.responder.queue = [{ status: 200, json: { themes: [
    { schema: 1, id: "claro", name: "Claro", tokens: USER.tokens, built_in: true },
    { schema: 1, id: "oscuro", name: "Oscuro", tokens: USER.tokens, built_in: true },
  ], skipped: [] } }];
  made.ui.refresh();
  await tick();
  await tick();
  const items = findAll(made.box(), "themes-item");
  items[0].dispatch("click", {});
  assert.deepEqual(made.modes, ["light"]);
  assert.deepEqual(Object.keys(made.doc.documentElement.style.set), []);
  assert.equal(made.storage.getItem(THEME_DOC_KEY), null);
  items[1].dispatch("click", {});
  assert.deepEqual(made.modes, ["light", "dark"]);
});

test("Por defecto clears overrides and the stored doc without touching the toggle", async () => {
  const made = makeUI();
  made.ui.activate(USER);
  assert.equal(made.doc.documentElement.style.set["--accent"], "#0a5c3e");
  made.ui.selectDefault();
  assert.deepEqual(Object.keys(made.doc.documentElement.style.set), []);
  assert.equal(made.storage.getItem(THEME_DOC_KEY), null);
  assert.deepEqual(made.modes, []);
});

test("a failed catalog fetch stays fail-soft with a visible notice", async () => {
  const made = makeUI();
  made.http.responder.queue = [{ reject: true }];
  made.ui.refresh();
  await tick();
  await tick();
  assert.ok(find(made.box(), "push-status"));
  assert.ok(find(made.box(), "push-status").textContent.length > 0);
  assert.equal(made.ui.state().failed, true);
});

/* ---- PN-01 S3: a pairing 403 is never "sin conexión" ---- */

function themesTranslator(key) {
  return {
    "themes.title": "Themes",
    "themes.locked": "THEMES-LOCKED",
    "themes.fail": "THEMES-OFFLINE",
  }[key] || null;
}

test("a pairing 403 on the catalog says locked, never offline (S3)", async () => {
  const made = makeUI({ t: themesTranslator });
  made.http.responder.queue = [
    { status: 403, json: { detail: "dispositivo no emparejado" } },
  ];
  made.ui.refresh();
  await tick();
  await tick();
  assert.equal(made.ui.state().failed, true);
  assert.equal(find(made.box(), "push-status").textContent, "THEMES-LOCKED");
});

test("a 500 on the catalog keeps the offline-class line (only 403 is locked)", async () => {
  const made = makeUI({ t: themesTranslator });
  made.http.responder.queue = [{ status: 500, json: { detail: "boom" } }];
  made.ui.refresh();
  await tick();
  await tick();
  assert.equal(find(made.box(), "push-status").textContent, "THEMES-OFFLINE");
});

test("a stored theme absent from the server catalog is labelled device-local", async () => {
  const made = makeUI();
  made.storage.setItem(THEME_DOC_KEY, JSON.stringify(USER));
  made.http.responder.queue = [{ status: 200, json: { themes: [SOL], skipped: [] } }];
  made.ui.refresh();
  await tick();
  await tick();
  const descs = findAll(made.box(), "themes-desc");
  assert.ok(descs.some((n) => n.textContent.toLowerCase().includes("dispositivo")));
});

test("hostile catalog strings survive as text — innerHTML is never touched (C1)", async () => {
  const made = makeUI();
  const hostile = { schema: 1, id: "evil", name: "<img src=x onerror=alert(1)>", tokens: USER.tokens };
  made.http.responder.queue = [catalogPayload([hostile])];
  made.ui.refresh();
  await tick();
  await tick();
  const item = findAll(made.box(), "themes-item")[0];
  assert.equal(item.textContent, "<img src=x onerror=alert(1)>");
});

test("a missing #themes-box never crashes render", () => {
  const doc = makeDoc();
  doc.getElementById = () => null;
  const ui = createThemesUI({
    doc, storage: makeStorage(), style: doc.documentElement.style,
    request: () => Promise.reject(new Error("down")), t: () => null, applyMode: () => {},
  });
  assert.doesNotThrow(() => ui.render());
  assert.doesNotThrow(() => ui.refresh());
});

/* ---- T3: import / export / delete ---- */

function byClass(nodes, className) {
  return nodes.find((n) => (n.attributes["class"] || "").split(/\s+/).includes(className));
}

async function openCatalog(made, entries) {
  made.http.responder.queue = [catalogPayload(entries)];
  made.ui.refresh();
  await tick();
  await tick();
}

test("Importar tema opens the import area; Cancelar closes it", async () => {
  const made = makeUI();
  await openCatalog(made);
  const toggle = byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-import-toggle");
  toggle.dispatch("click", {});
  assert.ok(find(made.box(), "themes-import"), "the import area is on");
  const cancel = byClass(find(made.box(), "themes-import").children, "themes-import-cancel");
  cancel.dispatch("click", {});
  assert.equal(find(made.box(), "themes-import"), null);
});

test("empty import shows a hint and never touches the wire", async () => {
  const made = makeUI();
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-import-toggle").dispatch("click", {});
  byClass(find(made.box(), "themes-import").children, "themes-import-run").dispatch("click", {});
  await tick();
  await tick();
  const err = find(made.box(), "themes-error");
  assert.ok(err, "an error line is shown");
  assert.equal(made.writes.calls.length, 0);
});

test("importing pasted JSON posts the raw body, applies, persists and refetches", async () => {
  const made = makeUI();
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-import-toggle").dispatch("click", {});
  const area = find(made.box(), "themes-import");
  const paste = area.children.find((n) => n.tagName === "textarea");
  paste.value = JSON.stringify(USER);
  made.writes.responder.queue = [{ status: 200, json: Object.assign({}, USER, { built_in: false }) }];
  made.http.responder.queue = [catalogPayload()];
  byClass(area.children, "themes-import-run").dispatch("click", {});
  await tick();
  await tick();
  await tick();
  assert.equal(made.writes.calls.length, 1);
  assert.equal(made.writes.calls[0].url, "/themes/import");
  assert.deepEqual(made.writes.calls[0].options, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(USER),
  });
  assert.equal(made.doc.documentElement.style.set["--accent"], "#0a5c3e");
  assert.equal(JSON.parse(made.storage.getItem(THEME_DOC_KEY)).id, "mi-tema");
  assert.equal(made.http.calls.length, 2, "the catalog was refetched");
  assert.equal(find(made.box(), "themes-import"), null, "the import area closed");
  assert.ok(find(made.box(), "themes-ok"), "a success notice is shown");
});

test("a 422 shows the EXACT server detail as text and applies nothing (C1)", async () => {
  const made = makeUI();
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-import-toggle").dispatch("click", {});
  const area = find(made.box(), "themes-import");
  const paste = area.children.find((n) => n.tagName === "textarea");
  paste.value = JSON.stringify(USER);
  const detail = "contraste insuficiente: text/bg 4.48:1 < 4.5:1";
  made.writes.responder.queue = [{ status: 422, json: { detail } }];
  byClass(area.children, "themes-import-run").dispatch("click", {});
  await tick();
  await tick();
  const err = find(made.box(), "themes-error");
  assert.ok(err);
  assert.ok(err.textContent.includes(detail), "the server's exact reason is on screen");
  assert.equal(Object.keys(made.doc.documentElement.style.set).length, 0);
  assert.equal(made.storage.getItem(THEME_DOC_KEY), null);
  assert.ok(find(made.box(), "themes-import"), "the import area stays open to retry");
});

test("an import network failure stays fail-soft with a notice", async () => {
  const made = makeUI();
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-import-toggle").dispatch("click", {});
  const area = find(made.box(), "themes-import");
  area.children.find((n) => n.tagName === "textarea").value = JSON.stringify(USER);
  made.writes.responder.queue = [{ reject: true }];
  byClass(area.children, "themes-import-run").dispatch("click", {});
  await tick();
  await tick();
  assert.ok(find(made.box(), "themes-error"));
  assert.equal(made.storage.getItem(THEME_DOC_KEY), null);
});

test("importing from a .json file rides the file's text", async () => {
  const made = makeUI();
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-import-toggle").dispatch("click", {});
  const area = find(made.box(), "themes-import");
  const file = area.children.find((n) => n.tagName === "input");
  file.files = [{ text: () => Promise.resolve(JSON.stringify(USER)) }];
  file.dispatch("change", {});
  await tick();
  await tick();
  made.writes.responder.queue = [{ status: 200, json: Object.assign({}, USER, { built_in: false }) }];
  made.http.responder.queue = [catalogPayload()];
  byClass(area.children, "themes-import-run").dispatch("click", {});
  await tick();
  await tick();
  await tick();
  assert.equal(made.writes.calls[0].options.body, JSON.stringify(USER));
  assert.equal(JSON.parse(made.storage.getItem(THEME_DOC_KEY)).id, "mi-tema");
});

test("Exportar activa downloads the stored doc as <id>.json", async () => {
  const made = makeUI();
  made.ui.activate(USER);
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-export").dispatch("click", {});
  const anchor = made.anchors().at(-1);
  assert.ok(anchor, "a download anchor was created and clicked");
  assert.ok(anchor.clicks >= 1);
  assert.equal(anchor.attributes["download"], "mi-tema.json");
  assert.equal(anchor.attributes["href"], "blob:fake-url");
  assert.ok(find(made.box(), "themes-ok"));
});

test("Exportar activa without a stored doc uses the catalog entry of the base theme", async () => {
  const made = makeUI({ dataTheme: "light" });
  const claro = { schema: 1, id: "claro", name: "Claro", description: "", tokens: USER.tokens, built_in: true };
  await openCatalog(made, [claro]);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-export").dispatch("click", {});
  const anchor = made.anchors().at(-1);
  assert.equal(anchor.attributes["download"], "claro.json");
});

test("Exportar activa with nothing to export shows an honest error", async () => {
  const made = makeUI();
  /* no stored doc, no catalog (the sheet just failed to fetch) */
  made.ui.render();
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-export").dispatch("click", {});
  const err = find(made.box(), "themes-error");
  assert.ok(err, "the honest error is shown");
  assert.equal(made.anchors().length, 0);
});

test("Copiar JSON uses the clipboard when available", async () => {
  const written = [];
  const made = makeUI({
    navigator: { clipboard: { writeText: (text) => { written.push(text); return Promise.resolve(); } } },
  });
  made.ui.activate(USER);
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-copy").dispatch("click", {});
  await tick();
  await tick();
  assert.equal(written.length, 1);
  assert.ok(written[0].includes("\"mi-tema\""));
  assert.ok(find(made.box(), "themes-ok"), "copied notice");
  assert.equal(made.anchors().length, 0, "no download on the copy path");
});

test("Copiar JSON without a clipboard shows the JSON for a manual copy", async () => {
  const made = makeUI();  /* navigator: null */
  made.ui.activate(USER);
  await openCatalog(made);
  byClass(findAll(made.box(), "themes-actions").at(-1).children, "themes-copy").dispatch("click", {});
  await tick();
  await tick();
  const area = find(made.box(), "themes-export-result");
  assert.ok(area, "the manual-copy result area is on");
  const out = area.children.find((n) => n.tagName === "textarea");
  assert.ok(out);
  assert.ok(out.value.includes("\"mi-tema\""));
  assert.ok(find(made.box(), "themes-ok"), "the notice says what to do");
});

test("user themes get a two-tap Borrar; presets get none", async () => {
  const made = makeUI();
  await openCatalog(made);  /* [SOL(built-in), USER(user)] */
  const deletes = findAll(made.box(), "themes-delete");
  assert.equal(deletes.length, 1, "only the user theme has a delete control");
  deletes[0].dispatch("click", {});
  assert.equal(made.writes.calls.length, 0, "the first tap only arms");
  const armed = findAll(made.box(), "themes-delete")[0];
  assert.equal(armed.textContent, "¿Borrar?");
  /* an armed delete survives a plain re-render (it is dismissed by any
   * other action or catalog refresh, not by the paint itself) */
  made.ui.render();
  assert.equal(findAll(made.box(), "themes-delete")[0].textContent, "¿Borrar?");
});

test("the second tap deletes: DELETE rides writeFetch and the catalog refetches", async () => {
  const made = makeUI();
  await openCatalog(made);
  findAll(made.box(), "themes-delete")[0].dispatch("click", {});
  made.writes.responder.queue = [{ status: 200, json: { ok: true } }];
  made.http.responder.queue = [catalogPayload([SOL])];
  findAll(made.box(), "themes-delete")[0].dispatch("click", {});
  await tick();
  await tick();
  await tick();
  assert.equal(made.writes.calls.length, 1);
  assert.equal(made.writes.calls[0].url, "/themes/mi-tema");
  assert.deepEqual(made.writes.calls[0].options, { method: "DELETE" });
  assert.equal(made.http.calls.length, 2, "the catalog was refetched");
  assert.ok(find(made.box(), "themes-ok"), "a deleted notice is shown");
  assert.equal(findAll(made.box(), "themes-delete").length, 0, "the entry is gone");
});

test("deleting the ACTIVE theme clears its overrides and the stored doc", async () => {
  const made = makeUI();
  made.ui.activate(USER);
  assert.equal(made.doc.documentElement.style.set["--accent"], "#0a5c3e");
  await openCatalog(made);
  made.writes.responder.queue = [{ status: 200, json: { ok: true } }];
  made.http.responder.queue = [catalogPayload([SOL])];
  findAll(made.box(), "themes-delete")[0].dispatch("click", {});
  findAll(made.box(), "themes-delete")[0].dispatch("click", {});
  await tick();
  await tick();
  await tick();
  assert.deepEqual(Object.keys(made.doc.documentElement.style.set), []);
  assert.equal(made.storage.getItem(THEME_DOC_KEY), null);
  assert.deepEqual(made.modes, [], "the toggle is not touched");
});

test("a failed delete shows an honest error", async () => {
  const made = makeUI();
  await openCatalog(made);
  const del = () => findAll(made.box(), "themes-delete")[0];
  del().dispatch("click", {});
  made.writes.responder.queue = [{ reject: true }];
  made.http.responder.queue = [catalogPayload()];
  del().dispatch("click", {});
  await tick();
  await tick();
  await tick();
  assert.ok(find(made.box(), "themes-error"));
});
