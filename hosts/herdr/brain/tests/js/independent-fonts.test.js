/* node --test suite for P132-55: independent text sizes (chat / terminal /
 * composer) and the additive migration from the legacy `font` preference.
 *
 * S1: the three rows cycle small/normal/large and each writes ONLY its CSS
 *     variable (--font-scale-chat / --font-scale-term / --font-scale-composer).
 * S2: a persisted blob with the legacy `font: "large"` and no `fonts` object
 *     migrates to { chat: "large", terminal: "normal", composer: "normal" };
 *     the legacy key is preserved as a mirror of `fonts.chat` on save.
 * S3: the global `--font-scale` variable is no longer written. */

const test = require("node:test");
const assert = require("node:assert");
const {
  createSettings, migrateFonts, FONT_STEPS, FONT_SCALE, FONT_ZONES, FONT_VARS, SETTINGS_KEY,
} = require("../../src/herdr_brain/static/settings.js");

const CHAT = "--font-scale-chat";
const TERM = "--font-scale-term";
const COMPOSER = "--font-scale-composer";

/* ---- fakes ---- */

function rowElement(id) {
  return {
    id, attributes: {}, children: [], textContent: "", hidden: false, listeners: {},
    setAttribute(name, value) { this.attributes[name] = value; },
    getAttribute(name) { return this.attributes[name]; },
    addEventListener(type, handler) { this.listeners[type] = handler; },
    click() { if (this.listeners.click) this.listeners.click(); },
  };
}

function makeDoc() {
  const byId = { "font-terminal-btn": rowElement("font-terminal-btn"), "font-composer-btn": rowElement("font-composer-btn") };
  const body = {
    attributes: {}, children: [],
    classList: { _t: new Set(), add(c) { this._t.add(c); }, remove(c) { this._t.delete(c); },
      toggle(c, force) { const w = force === undefined ? !this._t.has(c) : !!force; if (w) this._t.add(c); else this._t.delete(c); },
      contains(c) { return this._t.has(c); } },
    setAttribute(name, value) { this.attributes[name] = value; },
  };
  const root = { style: { props: {}, setProperty(name, value) { this.props[name] = value; } }, setAttribute() {} };
  return { body, root, documentElement: root, byId, getElementById(id) { return byId[id] || null; } };
}

function makeStorage(initial) {
  const store = Object.assign({}, initial);
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem(k, v) { store[k] = String(v); },
    _dump: store,
  };
}

function makeDeps(overrides) {
  const doc = makeDoc();
  const storage = makeStorage();
  const rows = { font: rowElement("font-btn"), zen: rowElement(), zenExit: rowElement(), haptics: rowElement(), language: rowElement() };
  const labelKeys = [];
  const deps = Object.assign({
    doc, storage, navigator: { vibrate: () => true }, rows,
    labels: { font: (key) => { labelKeys.push(key); return key; }, zen: () => "zen", haptics: () => "haptics", language: () => "lang" },
    i18n: { getLocale: () => "es", locales: () => ["es", "en"], setLocale: () => true, subscribe: () => () => {} },
    postLocale: () => Promise.resolve(),
  }, overrides);
  return { deps, doc, storage, rows, labelKeys };
}

function vars(doc) {
  return { chat: doc.documentElement.style.props[CHAT], term: doc.documentElement.style.props[TERM], composer: doc.documentElement.style.props[COMPOSER] };
}

/* ---- S2: the pure migration helper ---- */

test("S2 migrateFonts: legacy font large becomes chat large, terminal and composer normal", () => {
  assert.deepEqual(migrateFonts({ font: "large" }), { chat: "large", terminal: "normal", composer: "normal" });
  assert.deepEqual(migrateFonts({ font: "small" }), { chat: "small", terminal: "normal", composer: "normal" });
  assert.deepEqual(migrateFonts({ font: "normal" }), { chat: "normal", terminal: "normal", composer: "normal" });
});

test("S2 migrateFonts: missing or garbage prefs fall back to all normal", () => {
  for (const prefs of [null, undefined, "large", 42, [], {}]) {
    assert.deepEqual(migrateFonts(prefs), { chat: "normal", terminal: "normal", composer: "normal" }, String(prefs));
  }
  assert.deepEqual(migrateFonts({ font: "klingon" }), { chat: "normal", terminal: "normal", composer: "normal" });
});

test("S2 migrateFonts: a fonts object wins per zone and invalid zones fall back", () => {
  assert.deepEqual(
    migrateFonts({ font: "large", fonts: { chat: "small", terminal: "large" } }),
    { chat: "small", terminal: "large", composer: "normal" },
  );
  assert.deepEqual(
    migrateFonts({ fonts: { chat: "large", terminal: "small", composer: "large" } }),
    { chat: "large", terminal: "small", composer: "large" },
  );
  assert.deepEqual(
    migrateFonts({ font: "large", fonts: { chat: "huge", terminal: 42, composer: null } }),
    { chat: "normal", terminal: "normal", composer: "normal" },
  );
  assert.deepEqual(migrateFonts({ font: "large", fonts: "nope" }), { chat: "large", terminal: "normal", composer: "normal" });
});

test("S2 migrateFonts: the legacy choice is never changed in place", () => {
  const prefs = { font: "large", zen: true };
  const out = migrateFonts(prefs);
  assert.deepEqual(prefs, { font: "large", zen: true });
  assert.notStrictEqual(out, prefs.fonts);
});

/* ---- S1 + S3: three independent variables, no global --font-scale ---- */

test("S1/S3 defaults: three variables at 1 and no global --font-scale", () => {
  const { deps, doc } = makeDeps();
  createSettings(deps);
  assert.deepEqual(vars(doc), { chat: "1", term: "1", composer: "1" });
  assert.equal(doc.documentElement.style.props["--font-scale"], undefined);
});

test("S1 the chat row (rows.font) cycles small/normal/large and moves ONLY chat", () => {
  const { deps, doc, rows, labelKeys } = makeDeps();
  createSettings(deps);
  const seen = [];
  for (let i = 0; i < 4; i++) {
    rows.font.click();
    seen.push(vars(doc));
  }
  assert.deepEqual(seen, [
    { chat: "1.15", term: "1", composer: "1" },
    { chat: "0.9", term: "1", composer: "1" },
    { chat: "1", term: "1", composer: "1" },
    { chat: "1.15", term: "1", composer: "1" },
  ]);
  assert.deepEqual(labelKeys.slice(-1), ["settings.font_chat_large"]);
  assert.equal(rows.font.textContent, "settings.font_chat_large");
});

test("S1 the terminal row cycles and moves ONLY the terminal variable", () => {
  const { deps, doc, rows } = makeDeps();
  createSettings(deps);
  const terminal = doc.getElementById("font-terminal-btn");
  const seen = [];
  for (let i = 0; i < 3; i++) {
    terminal.click();
    seen.push(vars(doc));
  }
  assert.deepEqual(seen, [
    { chat: "1", term: "1.15", composer: "1" },
    { chat: "1", term: "0.9", composer: "1" },
    { chat: "1", term: "1", composer: "1" },
  ]);
  assert.equal(terminal.textContent, "settings.font_terminal_normal");
  assert.equal(rows.font.textContent, "settings.font_chat_normal");
});

test("S1 the composer row cycles and moves ONLY the composer variable", () => {
  const { deps, doc } = makeDeps();
  createSettings(deps);
  const composer = doc.getElementById("font-composer-btn");
  const seen = [];
  for (let i = 0; i < 3; i++) {
    composer.click();
    seen.push(vars(doc));
  }
  assert.deepEqual(seen, [
    { chat: "1", term: "1", composer: "1.15" },
    { chat: "1", term: "1", composer: "0.9" },
    { chat: "1", term: "1", composer: "1" },
  ]);
  assert.equal(composer.textContent, "settings.font_composer_normal");
});

test("S1 the three rows combine freely", () => {
  const { deps, doc, rows } = makeDeps();
  createSettings(deps);
  rows.font.click();                                  /* chat large */
  doc.getElementById("font-terminal-btn").click();    /* terminal large */
  doc.getElementById("font-terminal-btn").click();    /* terminal small */
  doc.getElementById("font-composer-btn").click();    /* composer large */
  assert.deepEqual(vars(doc), { chat: "1.15", term: "0.9", composer: "1.15" });
});

test("S1 rows missing from the DOM do not break the chat row", () => {
  const { deps, doc, rows } = makeDeps();
  delete doc.byId["font-terminal-btn"];
  createSettings(deps);
  rows.font.click();
  assert.deepEqual(vars(doc), { chat: "1.15", term: "1", composer: "1" });
  const noById = makeDeps();
  delete noById.doc.getElementById;
  createSettings(noById.deps);
  noById.rows.font.click();
  assert.deepEqual(vars(noById.doc), { chat: "1.15", term: "1", composer: "1" });
});

/* ---- S2: persistence, reload and reversibility ---- */

test("S2 a legacy blob is migrated at creation (reload) and applied to chat only", () => {
  const { deps, doc, rows } = makeDeps();
  deps.storage.setItem(SETTINGS_KEY, JSON.stringify({ font: "large", zen: true }));
  const settings = createSettings(deps);
  assert.deepEqual(vars(doc), { chat: "1.15", term: "1", composer: "1" });
  assert.equal(rows.font.textContent, "settings.font_chat_large");
  assert.equal(doc.getElementById("font-terminal-btn").textContent, "settings.font_terminal_normal");
  assert.equal(doc.getElementById("font-composer-btn").textContent, "settings.font_composer_normal");
  assert.deepEqual(settings.get().fonts, { chat: "large", terminal: "normal", composer: "normal" });
  assert.equal(settings.get().zen, true);
  /* the stored blob is untouched until the operator acts (reversible) */
  assert.deepEqual(JSON.parse(deps.storage.getItem(SETTINGS_KEY)), { font: "large", zen: true });
});

test("S2/S1 every zone persists across reload", () => {
  const first = makeDeps();
  createSettings(first.deps);
  first.rows.font.click();                                              /* chat large */
  first.doc.getElementById("font-terminal-btn").click();                /* terminal large */
  first.doc.getElementById("font-terminal-btn").click();                /* terminal small */
  first.doc.getElementById("font-composer-btn").click();                /* composer large */
  const second = makeDeps({ storage: first.storage });
  createSettings(second.deps);
  assert.deepEqual(vars(second.doc), { chat: "1.15", term: "0.9", composer: "1.15" });
  assert.equal(second.rows.font.textContent, "settings.font_chat_large");
  assert.equal(second.doc.getElementById("font-terminal-btn").textContent, "settings.font_terminal_small");
  assert.equal(second.doc.getElementById("font-composer-btn").textContent, "settings.font_composer_large");
});

test("S2 the persisted shape keeps the legacy font key as a mirror of fonts.chat (reversible)", () => {
  const { deps, doc, rows } = makeDeps();
  createSettings(deps);
  rows.font.click();                                     /* chat large */
  doc.getElementById("font-terminal-btn").click();       /* terminal large: must NOT move the mirror */
  const stored = JSON.parse(deps.storage.getItem(SETTINGS_KEY));
  assert.deepEqual(stored.fonts, { chat: "large", terminal: "large", composer: "normal" });
  assert.equal(stored.font, "large");
  assert.equal(stored.zen, false);
  assert.equal(stored.haptics, true);
  assert.equal(stored.sentSuggest, true);
});

test("S2 a corrupt blob still yields the defaults", () => {
  const { deps, doc } = makeDeps();
  deps.storage.setItem(SETTINGS_KEY, "{not json");
  createSettings(deps);
  assert.deepEqual(vars(doc), { chat: "1", term: "1", composer: "1" });
  deps.storage.setItem(SETTINGS_KEY, JSON.stringify({ fonts: { chat: "x" }, font: 7 }));
  const fresh = makeDeps({ storage: deps.storage });
  createSettings(fresh.deps);
  assert.deepEqual(vars(fresh.doc), { chat: "1", term: "1", composer: "1" });
});

test("S2 storage that throws (private mode) never breaks the panel", () => {
  const doc = makeDoc();
  const rows = { font: rowElement("font-btn") };
  const storage = {
    getItem() { throw new Error("denied"); },
    setItem() { throw new Error("denied"); },
  };
  const settings = createSettings({ doc, storage, rows, labels: { font: (k) => k } });
  assert.deepEqual(vars(doc), { chat: "1", term: "1", composer: "1" });
  assert.doesNotThrow(() => rows.font.click());
  assert.deepEqual(vars(doc), { chat: "1.15", term: "1", composer: "1" });
  assert.equal(settings.get().fonts.chat, "large");
});

/* ---- exported tables (characterization) ---- */

test("the exported step tables keep their shape and variable names", () => {
  assert.deepEqual(FONT_STEPS, ["small", "normal", "large"]);
  assert.deepEqual(FONT_SCALE, { small: "0.9", normal: "1", large: "1.15" });
  assert.deepEqual(FONT_ZONES, ["chat", "terminal", "composer"]);
  assert.deepEqual(FONT_VARS, { chat: CHAT, terminal: TERM, composer: COMPOSER });
  for (const zone of FONT_ZONES) assert.notEqual(FONT_VARS[zone], "--font-scale");
});
