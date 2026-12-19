/* node --test suite for the Ajustes sheet IA (P132-54).
 *
 * Collapsible sections + client-side quick filter over #settings-sheet:
 * the pure normalization (NFD diacritic fold, token AND — the same
 * standard palette.js uses, «ÑANDÚ»~«nandu»), the per-device collapse
 * persistence (localStorage key herdr-brain-settings-sections-v1) and
 * the createSettingsSections wiring against fakes: filtering hides
 * non-matching rows, auto-expands matching sections, shows the honest
 * empty state, and clearing restores every row AND the prior collapse
 * state — without un-hiding rows other modules hid (haptics row). */

const test = require("node:test");
const assert = require("node:assert");
const {
  foldText,
  filterMatches,
  loadSectionState,
  saveSectionState,
  SECTIONS_KEY,
  createSettingsSections,
} = require("../../src/herdr_brain/static/settings.js");

/* ---- pure normalization (S1: match on normalized text) ---- */

test("foldText strips diacritics and case (ÑANDÚ ~ nandu)", () => {
  assert.equal(foldText("ÑANDÚ"), "nandu");
  assert.equal(foldText("Tamaño del texto"), "tamano del texto");
  assert.equal(foldText("Dictado: Servidor"), "dictado: servidor");
  assert.equal(foldText(""), "");
  assert.equal(foldText(null), "");
  assert.equal(foldText(undefined), "");
});

test("filterMatches is token-AND over the folded haystack", () => {
  assert.equal(filterMatches("voz", "Anuncios de voz"), true);
  assert.equal(filterMatches("VOZ", "Anuncios de voz"), true);
  assert.equal(filterMatches("nandu", "ÑANDÚ"), true);
  assert.equal(filterMatches("voz dictado", "Anuncios de voz"), false);
  assert.equal(filterMatches("dictado voz", "…la llamada… Dictado: Servidor voz"), true);
  assert.equal(filterMatches("", "anything"), true);
  assert.equal(filterMatches("   ", "anything"), true);
  assert.equal(filterMatches("tema  oscuro", "Tema: Tema: Oscuro"), true);
  assert.equal(filterMatches("zzz", "Anuncios de voz"), false);
});

/* ---- collapse persistence (S2: per-device, localStorage) ---- */

function makeStorage(initial) {
  const store = Object.assign({}, initial);
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: (k) => { delete store[k]; },
  };
}

test("loadSectionState reads only the true collapsed keys", () => {
  assert.deepEqual(loadSectionState(null), {});
  assert.deepEqual(loadSectionState(makeStorage()), {});
  const storage = makeStorage({
    [SECTIONS_KEY]: JSON.stringify({ schema: 1, collapsed: { prefs: true, identity: false } }),
  });
  assert.deepEqual(loadSectionState(storage), { prefs: true });
});

test("loadSectionState survives a corrupt payload", () => {
  const storage = makeStorage({ [SECTIONS_KEY]: "{not json" });
  assert.deepEqual(loadSectionState(storage), {});
  const weird = makeStorage({ [SECTIONS_KEY]: JSON.stringify([1, 2]) });
  assert.deepEqual(loadSectionState(weird), {});
});

test("saveSectionState round-trips and ignores null storage", () => {
  const storage = makeStorage();
  saveSectionState(storage, { prefs: true });
  assert.deepEqual(loadSectionState(storage), { prefs: true });
  saveSectionState(null, { prefs: true }); // must not throw
  assert.deepEqual(loadSectionState(makeStorage()), {});
});

/* ---- fakes for the wiring ---- */

function makeNode(text, attrs) {
  return {
    textContent: text || "",
    attrs: Object.assign({}, attrs),
    hidden: false,
    value: "",
    listeners: {},
    getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; },
    setAttribute(name, value) { this.attrs[name] = value; },
    addEventListener(type, fn) { this.listeners[type] = fn; },
    fire(type) { if (this.listeners[type]) this.listeners[type](); },
  };
}

function makeSection(key, titleText, contents) {
  const title = makeNode(titleText, { "data-settings-section": key });
  title.setAttribute("aria-expanded", "true");
  const body = makeNode("", { "data-settings-section": key });
  return { key, title, body, content: contents };
}

function makeSheet() {
  const muteRow = makeNode("Anuncios de voz 🔊 Activo");
  const themeRow = makeNode("Tema Tema: Oscuro", { "data-settings-keywords": "apariencia colores" });
  const hapticsRow = makeNode("Háptica Háptica: Sí");
  const prefs = makeSection("prefs", "Preferencias", [muteRow, themeRow, hapticsRow]);
  const identity = makeSection("identity", "Identidad", [makeNode("Emparejar dispositivo código")]);
  const input = makeNode("", { id: "settings-filter" });
  const clearBtn = makeNode("✕", { id: "settings-filter-clear" });
  const empty = makeNode("Sin resultados", { id: "settings-empty" });
  const ui = createSettingsSections({
    storage: makeStorage(),
    input,
    clearButton: clearBtn,
    emptyNode: empty,
    sections: [identity, prefs],
  });
  return { ui, identity, prefs, muteRow, themeRow, hapticsRow, input, clearBtn, empty };
}

/* ---- S2: toggle, aria-expanded, persistence ---- */

test("collapsing a section updates aria-expanded, hides the body, persists", () => {
  const { ui, prefs } = makeSheet();
  prefs.title.fire("click");
  assert.equal(prefs.title.getAttribute("aria-expanded"), "false");
  assert.equal(prefs.body.hidden, true);
  assert.equal(ui.collapsed().prefs, true);
  prefs.title.fire("click");
  assert.equal(prefs.title.getAttribute("aria-expanded"), "true");
  assert.equal(prefs.body.hidden, false);
  assert.equal(ui.collapsed().prefs, undefined);
});

test("a fresh wiring restores the persisted collapsed state across reload", () => {
  const storage = makeStorage();
  const prefs = makeSection("prefs", "Preferencias", []);
  const identity = makeSection("identity", "Identidad", []);
  createSettingsSections({
    storage,
    input: makeNode(), clearButton: makeNode(), emptyNode: makeNode(),
    sections: [identity, prefs],
  });
  prefs.title.fire("click");
  const input = makeNode();
  const again = createSettingsSections({
    storage,
    input,
    clearButton: makeNode(),
    emptyNode: makeNode(),
    sections: [makeSection("identity", "Identidad", []), prefs],
  });
  assert.equal(prefs.title.getAttribute("aria-expanded"), "false");
  assert.equal(prefs.body.hidden, true);
  assert.equal(identity.title.getAttribute("aria-expanded"), "true");
  assert.equal(again.collapsed().prefs, true);
  input.fire("input"); // wiring noise: no throw without value
});

/* ---- S1: the quick filter ---- */

test("filtering hides non-matching rows and auto-expands the matching section", () => {
  const { ui, prefs, identity, muteRow, themeRow, input } = makeSheet();
  prefs.title.fire("click"); // start collapsed
  assert.equal(prefs.body.hidden, true);

  input.value = "tema";
  input.fire("input");
  assert.equal(ui.collapsed().prefs, true, "filtering does not touch the collapse map");
  assert.equal(muteRow.hidden, true, "non-matching row hides");
  assert.equal(themeRow.hidden, false, "matching row stays");
  assert.equal(prefs.title.hidden, false);
  assert.equal(prefs.body.hidden, false, "matching section auto-expands");
  assert.equal(prefs.title.getAttribute("aria-expanded"), "true");
  assert.equal(identity.title.hidden, true, "section without matches hides");
  assert.equal(identity.body.hidden, true);
  assert.equal(input.value, "tema");
});

test("data-settings-keywords widens the match surface", () => {
  const { themeRow, ui } = makeSheet();
  ui.applyFilter("colores"); // only in the keyword attribute, not the text
  assert.equal(themeRow.hidden, false);
});

test("zero matches shows the honest empty state and the clear button", () => {
  const { ui, identity, prefs, muteRow, empty, clearBtn } = makeSheet();
  ui.applyFilter("zzzz");
  assert.equal(empty.hidden, false, "empty state visible");
  assert.equal(clearBtn.hidden, false, "clear button visible");
  assert.equal(muteRow.hidden, true);
  assert.equal(identity.title.hidden, true);
  assert.equal(prefs.title.hidden, true);
});

test("clearing restores every row and the PRIOR collapse state", () => {
  const { ui, prefs, identity, muteRow, themeRow, empty, clearBtn } = makeSheet();
  prefs.title.fire("click"); // prior state: prefs collapsed
  ui.applyFilter("tema");
  assert.equal(themeRow.hidden, false);

  ui.clearFilter();
  assert.equal(muteRow.hidden, false, "rows come back");
  assert.equal(themeRow.hidden, false);
  assert.equal(identity.title.hidden, false);
  assert.equal(identity.body.hidden, false);
  assert.equal(prefs.title.hidden, false);
  assert.equal(prefs.body.hidden, true, "prior collapsed state restored");
  assert.equal(prefs.title.getAttribute("aria-expanded"), "false");
  assert.equal(empty.hidden, true, "empty state gone");
  assert.equal(clearBtn.hidden, true, "clear button gone");
});

test("clearing via the clear button empties the input too", () => {
  const { ui, input, clearBtn, muteRow } = makeSheet();
  ui.applyFilter("voz");
  assert.equal(muteRow.hidden, false);
  clearBtn.fire("click");
  assert.equal(input.value, "");
  assert.equal(muteRow.hidden, false);
});

test("an empty query behaves like a clear", () => {
  const { ui, prefs, muteRow, empty } = makeSheet();
  prefs.title.fire("click");
  ui.applyFilter("   ");
  assert.equal(muteRow.hidden, false);
  assert.equal(prefs.body.hidden, true);
  assert.equal(empty.hidden, true);
});

test("the filter never un-hides rows OTHER modules hid (haptics row)", () => {
  const { ui, hapticsRow } = makeSheet();
  hapticsRow.hidden = true; // unsupported device: hidden before any filter
  ui.applyFilter("zzzz");
  ui.clearFilter();
  assert.equal(hapticsRow.hidden, true, "module-owned hidden state survives");
  ui.applyFilter("haptica");
  assert.equal(hapticsRow.hidden, false, "a matching row the module hid becomes visible");
});

test("auto-expansion during a filter is never persisted", () => {
  const { ui, prefs, input } = makeSheet();
  ui.applyFilter("tema");
  assert.equal(ui.collapsed().prefs, undefined, "no collapse entry written");
  input.value = "";
  ui.clearFilter();
  const storage2 = makeStorage();
  const prefs2 = makeSection("prefs", "Preferencias", []);
  createSettingsSections({
    storage: storage2,
    input: makeNode(), clearButton: makeNode(), emptyNode: makeNode(),
    sections: [prefs2],
  });
  assert.equal(prefs2.body.hidden, false, "a reload sees the section expanded");
});
