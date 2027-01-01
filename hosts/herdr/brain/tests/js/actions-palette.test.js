/* node --test suite for P132-52 — the global Actions Palette
 * (static/actions-palette.js, window.ActionsPalette).
 *
 * One keyboard / one-tap door to every place the operator can go,
 * built ONLY from state already in memory: the panes waiting for them,
 * the recent ones, every pane, the herdr spaces, the reading
 * views/sheets and the dock's own commands. Pins held here:
 *  - the pure model reads the polled herd, the cached /session/roots
 *    rows and the dock's OWN model (never a second command source),
 *    in the brief's section order, and marks the rows the dock marks
 *    danger/confirm as destructive;
 *  - typed queries filter and rank through palette.js's OWN
 *    foldSearchText/filterEntries ("ÑANDÚ" matches "nandu");
 *  - a destructive row is NEVER the first highlighted row — with
 *    every visible row destructive nothing is highlighted;
 *  - the panel is textContent-only, Escape/backdrop close without
 *    dispatching, a pick hands the whole entry to onPick exactly once,
 *    and the header button's aria-expanded is honest;
 *  - the shipped wiring: script order (after /keys-queue.js, before
 *    /zoom.js), Ctrl/Cmd+K behind the herd-sheet text-field guard,
 *    pane picks through selectAgent, spaces through ONE POST
 *    /workspace/focus, dock rows through operatorDock.activate, the
 *    shell/stamp registrations, the i18n keys in BOTH locales and the
 *    untouched static pins (9 var(--panel-2, palette.js byte-identical
 *    is pinned by the karaoke harness digest).
 * The real rendering, the ≥44 px targets and the zero-request open are
 * proven in tests/browser/test_actions_palette.py. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const { dockModel } = require("../../src/herdr_brain/static/dock.js");
const CP = require("../../src/herdr_brain/static/palette.js");
const AP = require("../../src/herdr_brain/static/actions-palette.js");
const es = require("../../src/herdr_brain/static/i18n/es.js");
const en = require("../../src/herdr_brain/static/i18n/en.js");

const read = (rel) => fs.readFileSync(
  path.join(__dirname, "../../src/herdr_brain/static", rel), "utf8");
const appSrc = read("app.js");
const htmlSrc = read("index.html");
const swSrc = read("sw.js");
const moduleSrc = read("actions-palette.js");
const herdSrc = read("herd-sheet.js");
const serverSrc = fs.readFileSync(
  path.join(__dirname, "../../src/herdr_brain/server.py"), "utf8");
const pwaStaticSrc = fs.readFileSync(
  path.join(__dirname, "../browser/pwa_static.py"), "utf8");

const t = (key) => es[key] || key;

const CONFIG = {
  quick_replies: [{ id: "qr1", label: "Adelante", text: "sí, continúa" }],
  commands: [
    { id: "cmd1", label: "Compactar", command: "/compact" },
    { id: "cmd3", label: "Reiniciar", command: "/reboot", confirm: true },
  ],
  key_presets: [
    { id: "k1", label: "Reintentar", keys: ["up", "enter"] },
    { id: "k2", label: "Peligro", keys: ["ctrl", "c"], danger: true },
  ],
  launchers: [{ id: "l1", label: "Shell aquí", no_prompts: true }],
};

/* Every row the dock marks — nothing safe to land on. */
const ALL_MARKED = {
  quick_replies: [],
  commands: [{ id: "cmd3", label: "Reiniciar", command: "/reboot", confirm: true }],
  key_presets: [{ id: "k2", label: "Peligro", keys: ["ctrl", "c"], danger: true }],
  launchers: [],
};

const HERD = [
  { pane_id: "w1:p0", agent: "opencode", agent_status: "blocked",
    title: "OC | Pagos", cwd: "/repo/pagos", last_turn_age_s: 600 },
  { pane_id: "w1:p1", agent: "claude", agent_status: "working", focused: true,
    title: "OC | Ñandú", cwd: "/repo/nandu", last_turn_age_s: 120 },
  { pane_id: "w1:p2", agent: "codex", agent_status: "idle",
    title: "OC | Viejo", cwd: "/repo/viejo", last_turn_age_s: 90000 },
  { pane_id: "w1:p3", agent: "pi", agent_status: "idle",
    title: "OC | Sin turno", cwd: "/repo/sin", last_turn_age_s: null },
];

const SPACES = [
  { workspace_id: "w1", label: "workspace-01", cwd: "/srv/s", focused: true },
  { workspace_id: "w2", label: "workspace-02", cwd: "/srv/t", focused: false },
];

/* The herd-sheet helpers, mirrored: the shipped wiring injects
 * HerdSheetUI.paneRowId/agentDisplayName/agentWorkspaceSub/displayStatus. */
function modelDeps(overrides) {
  return Object.assign({
    t,
    foldSearchText: CP.foldSearchText,
    filterEntries: CP.filterEntries,
    paletteEntries: CP.paletteEntries,
    recentWindowS: 30 * 60,
    paneId: (row) => row.pane_id,
    paneName: (row) => String(row.title || "").replace(/^[A-Za-z]{2,4}\s\|\s/, "").trim(),
    paneSub: (row) => (row.cwd || "").split("/").filter(Boolean).pop() || "",
    paneStatus: (row) => row.agent_status || "",
  }, overrides || {});
}

function sources(overrides) {
  return Object.assign({
    herd: HERD,
    selectedPane: "w1:p1",
    spaces: SPACES,
    views: ["files", "terminal", "history", "new", "calls", "pending", "settings"],
    dockModel: dockModel(CONFIG),
  }, overrides || {});
}

const sectionsOf = (rows) => rows.map((r) => r.section)
  .filter((key, i, all) => all.indexOf(key) === i);
const inSection = (rows, key) => rows.filter((r) => r.section === key);
const keyOf = (r) => r.kind + ":" + r.id;

/* ---- buildEntries: the in-memory sources in the brief's order ---- */

test("sections come out in the brief's order: waiting, recent, panes, spaces, views, commands", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  assert.deepEqual(sectionsOf(rows), ["waiting", "recent", "panes", "spaces", "views", "commands"]);
});

test("«Te esperan» holds exactly the blocked panes from the polled herd", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  assert.deepEqual(inSection(rows, "waiting").map((r) => r.id), ["w1:p0"]);
});

test("«Recientes» holds the panes with a turn inside the window, most recent first; an unknown age is never recent", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  assert.deepEqual(inSection(rows, "recent").map((r) => r.id), ["w1:p1", "w1:p0"]);
  const older = AP.buildEntries(sources(), modelDeps({ recentWindowS: 60 }));
  assert.deepEqual(inSection(older, "recent"), [], "nobody had a turn in the last minute");
});

test("«Panes» holds every herd row in the herd's own order; the viewed one is current", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  const panes = inSection(rows, "panes");
  assert.deepEqual(panes.map((r) => r.id), ["w1:p0", "w1:p1", "w1:p2", "w1:p3"]);
  assert.deepEqual(panes.filter((r) => r.current).map((r) => r.id), ["w1:p1"]);
  assert.equal(panes[1].label, "Ñandú");
  assert.equal(panes[1].desc, "nandu");
});

test("«Espacios» holds the cached /session/roots rows with the focused one current; no rows, no section", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  const spaces = inSection(rows, "spaces");
  assert.deepEqual(spaces.map((r) => r.kind + ":" + r.id + ":" + r.desc),
    ["space:w1:/srv/s", "space:w2:/srv/t"]);
  assert.deepEqual(spaces.filter((r) => r.current).map((r) => r.id), ["w1"]);
  const none = AP.buildEntries(sources({ spaces: [] }), modelDeps());
  assert.ok(!sectionsOf(none).includes("spaces"));
});

test("«Vistas y acciones» lists the brief's views; Consult only while it is offered", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  const views = inSection(rows, "views");
  assert.deepEqual(views.map((r) => r.id),
    ["files", "terminal", "history", "new", "calls", "pending", "settings"]);
  assert.equal(views[0].label, es["actions.view_files"]);
  assert.equal(views[3].label, es["actions.view_new"]);
  const withConsult = AP.buildEntries(sources({ views: [...sources().views, "consult", "bogus"] }), modelDeps());
  assert.deepEqual(inSection(withConsult, "views").map((r) => r.id),
    ["files", "terminal", "history", "new", "calls", "pending", "settings", "consult"],
    "an unknown view id is dropped, never invented");
  assert.deepEqual(AP.VIEW_IDS.slice(-1), ["consult"]);
});

test("dock commands ride paletteEntries with their danger/confirm markings and are the destructive rows", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  const commands = inSection(rows, "commands");
  assert.deepEqual(commands.map(keyOf), CP.paletteEntries(dockModel(CONFIG), t).map((r) => r.kind + ":" + r.id));
  assert.deepEqual(commands.filter((r) => r.destructive).map(keyOf), ["cmd:cmd3", "preset:k2"]);
  assert.deepEqual(commands.filter((r) => r.marked).map((r) => keyOf(r) + "=" + r.marked),
    ["cmd:cmd3=confirm", "preset:k2=danger"]);
  assert.ok(rows.filter((r) => r.section !== "commands").every((r) => !r.destructive));
});

test("an empty herd, no spaces and no dock still leaves the views; a missing dock leaves no commands", () => {
  const bare = AP.buildEntries(sources({ herd: [], spaces: [], dockModel: null }), modelDeps());
  assert.deepEqual(sectionsOf(bare), ["views"]);
  const noViews = AP.buildEntries(sources({ herd: [], spaces: [], views: [], dockModel: null }), modelDeps());
  assert.deepEqual(noViews, []);
});

/* ---- rankEntries / firstSafeIndex: folded filtering, safe first ---- */

test("ÑANDÚ matches nandu — the folding is palette.js's own", () => {
  const deps = modelDeps();
  const rows = [{ kind: "pane", id: "a", label: "nandu", desc: "" },
    { kind: "pane", id: "b", label: "Ñandú", desc: "" },
    { kind: "pane", id: "c", label: "otro", desc: "" }];
  assert.deepEqual(AP.rankEntries(rows, "ÑANDÚ", deps).map((r) => r.id), ["a", "b"]);
  assert.deepEqual(AP.rankEntries(rows, "nandu", deps).map((r) => r.id), ["a", "b"]);
  assert.deepEqual(AP.rankEntries(rows, "  ", deps).map((r) => r.id), ["a", "b", "c"]);
});

test("every token must match over label + description (token AND)", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  assert.deepEqual(AP.rankEntries(rows, "ñandú nandu", modelDeps()).map(keyOf), ["pane:w1:p1"]);
  assert.deepEqual(AP.rankEntries(rows, "ñandú pagos", modelDeps()), []);
});

test("a pane present in several sections appears once in a typed list (its first section wins)", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  const hits = AP.rankEntries(rows, "pagos", modelDeps());
  assert.deepEqual(hits.map(keyOf), ["pane:w1:p0"]);
  assert.equal(hits[0].section, "waiting");
});

test("non-destructive rows rank before destructive ones; a label prefix outranks an inner match", () => {
  const deps = modelDeps();
  const rows = AP.buildEntries(sources(), deps);
  assert.deepEqual(AP.rankEntries(rows, "rein", deps).map(keyOf), ["preset:k1", "cmd:cmd3"]);
  const inner = [{ kind: "pane", id: "x", label: "run nandu", desc: "" },
    { kind: "pane", id: "y", label: "nandu runner", desc: "" }];
  assert.deepEqual(AP.rankEntries(inner, "nandu", deps).map((r) => r.id), ["y", "x"]);
});

test("an empty query keeps the grouped rows untouched (duplicates across sections preserved)", () => {
  const rows = AP.buildEntries(sources(), modelDeps());
  assert.equal(AP.rankEntries(rows, "", modelDeps()).length, rows.length);
});

test("a destructive-only result stays listed but is never first-safe", () => {
  const deps = modelDeps();
  const rows = AP.buildEntries(sources(), deps);
  const hits = AP.rankEntries(rows, "reinici", deps);
  assert.deepEqual(hits.map(keyOf), ["cmd:cmd3"]);
  assert.equal(AP.firstSafeIndex(hits), -1);
});

test("firstSafeIndex: the first non-destructive row, -1 when every row is destructive or none is listed", () => {
  assert.equal(AP.firstSafeIndex([]), -1);
  assert.equal(AP.firstSafeIndex([{ destructive: false }, { destructive: true }]), 0);
  assert.equal(AP.firstSafeIndex([{ destructive: true }, { destructive: false }]), 1);
  assert.equal(AP.firstSafeIndex([{ destructive: true }]), -1);
});

/* ---- the panel: text nodes, safe highlight, keyboard, close ---- */

function makeClassList(node) {
  const set = new Set();
  const list = {
    add(...names) { names.forEach((n) => set.add(n)); },
    remove(...names) { names.forEach((n) => set.delete(n)); },
    contains(name) { return set.has(name); },
    toggle(name, force) {
      const on = force === undefined ? !set.has(name) : !!force;
      if (on) set.add(name); else set.delete(name);
      return on;
    },
  };
  /* The real DOM keeps className and classList in sync; the mock does
   * the same so paint classes and string assignment cannot drift. */
  Object.defineProperty(node, "className", {
    get() { return Array.from(set).join(" "); },
    set(value) {
      set.clear();
      String(value).split(/\s+/).filter(Boolean).forEach((n) => set.add(n));
    },
    configurable: true,
  });
  return list;
}

function makeElement(tag) {
  const node = {
    tagName: tag,
    children: [],
    attributes: {},
    listeners: {},
    textContent: "",
    value: "",
    id: "",
    title: "",
    focused: false,
    scrolled: 0,
    get firstChild() { return node.children[0] || null; },
    appendChild(child) { node.children.push(child); child.parentElement = node; return child; },
    removeChild(child) {
      const at = node.children.indexOf(child);
      if (at !== -1) node.children.splice(at, 1);
      return child;
    },
    setAttribute(name, value) { node.attributes[name] = String(value); },
    getAttribute(name) { return node.attributes[name] != null ? node.attributes[name] : null; },
    removeAttribute(name) { delete node.attributes[name]; },
    addEventListener(type, fn) {
      (node.listeners[type] = node.listeners[type] || []).push(fn);
    },
    focus() { node.focused = true; },
    scrollIntoView() { node.scrolled += 1; },
    querySelectorAll(selector) {
      const out = [];
      const wants = (el) => (selector === "button" && el.tagName === "button")
        || (selector === ".palette-item" && el.classList.contains("palette-item"))
        || (selector === ".palette-section" && el.classList.contains("palette-section"))
        || (selector === ".palette-empty" && el.classList.contains("palette-empty"));
      (function walk(el) {
        el.children.forEach((child) => { if (wants(child)) out.push(child); walk(child); });
      }(node));
      return out;
    },
  };
  node.classList = makeClassList(node);
  return node;
}

function keyEvent(key) {
  const ev = { key, defaultPrevented: false, stopped: false,
    preventDefault() { ev.defaultPrevented = true; },
    stopPropagation() { ev.stopped = true; } };
  return ev;
}

function fire(node, type, ev) {
  (node.listeners[type] || []).forEach((fn) => fn(ev));
}

function build(overrides) {
  const doc = { createElement: (tag) => makeElement(tag), activeElement: null };
  const host = makeElement("div");
  const backdrop = makeElement("div");
  const input = makeElement("input");
  const list = makeElement("div");
  const button = makeElement("button");
  button.setAttribute("aria-expanded", "false");
  const trigger = makeElement("button");
  doc.activeElement = trigger;
  const picks = [];
  const palette = AP.createActionsPalette(Object.assign({
    doc, host, backdrop, input, list, button,
    sources: () => sources(),
    onPick: (entry) => picks.push(entry),
  }, modelDeps(), overrides || {}));
  host.classList.add("hidden");
  backdrop.classList.add("hidden");
  return { palette, host, backdrop, input, list, button, trigger, picks };
}

const rowsOf = (list) => list.querySelectorAll(".palette-item");
const currentRows = (list) => rowsOf(list).filter((r) => r.classList.contains("palette-current"));

test("open renders the grouped sections as text nodes: headers and rows, never markup", () => {
  const { palette, host, list } = build();
  palette.open();
  assert.equal(palette.isOpen(), true);
  assert.equal(host.classList.contains("hidden"), false);
  const heads = list.querySelectorAll(".palette-section").map((h) => h.textContent);
  assert.deepEqual(heads, ["Te esperan", "Recientes", "Panes", "Espacios", "Vistas y acciones", "Comandos del dock"]);
  const first = rowsOf(list)[0];
  assert.equal(first.tagName, "button");
  assert.equal(first.getAttribute("data-kind"), "pane");
  assert.equal(first.getAttribute("data-id"), "w1:p0");
  assert.equal(first.children[0].textContent, "Pagos");
  assert.equal(first.children[1].textContent, "pagos");
  assert.ok(!/innerHTML/.test(moduleSrc), "the palette never builds markup");
});

test("the markings stay paint-only with the dock's own titles", () => {
  const { palette, list } = build();
  palette.open();
  const danger = rowsOf(list).find((r) => r.getAttribute("data-id") === "k2");
  assert.ok(danger.classList.contains("palette-marked") && danger.classList.contains("palette-danger"));
  assert.equal(danger.title, es["dock.marked_danger_title"]);
  const confirm = rowsOf(list).find((r) => r.getAttribute("data-id") === "cmd3");
  assert.ok(confirm.classList.contains("palette-confirm"));
  assert.ok(!moduleSrc.includes('"⚠"') && !moduleSrc.includes('"✋"'), "no marking glyph as text");
});

test("a destructive row is never the first highlighted row; destructive-only highlights nothing", () => {
  const safe = build();
  safe.palette.open();
  assert.deepEqual(currentRows(safe.list).map((r) => r.getAttribute("data-id")), ["w1:p0"]);
  const marked = build({ sources: () => sources({ herd: [], spaces: [], views: [], dockModel: dockModel(ALL_MARKED) }) });
  marked.palette.open();
  assert.equal(rowsOf(marked.list).length, 2);
  assert.equal(currentRows(marked.list).length, 0);
  assert.equal(marked.palette.highlighted(), null);
  // With safe rows in front, the danger rows sit behind them.
  const onlyCommands = build({ sources: () => sources({ herd: [], spaces: [], views: [], dockModel: dockModel(CONFIG) }) });
  onlyCommands.palette.open();
  assert.equal(currentRows(onlyCommands.list)[0].getAttribute("data-id"), "qr1");
});

test("ArrowDown / ArrowUp move and wrap the highlight; Enter picks it", () => {
  const { palette, host, list } = build();
  palette.open();
  const total = rowsOf(list).length;
  fire(host, "keydown", keyEvent("ArrowDown"));
  assert.equal(currentRows(list)[0].getAttribute("data-id"), "w1:p1");
  fire(host, "keydown", keyEvent("ArrowUp"));
  assert.equal(currentRows(list)[0].getAttribute("data-id"), "w1:p0");
  fire(host, "keydown", keyEvent("ArrowUp"));
  assert.equal(currentRows(list)[0].getAttribute("data-id"), "l1");
  assert.equal(currentRows(list)[0].getAttribute("data-kind"), "launch");
  assert.equal(rowsOf(list).length, total);
  const enter = keyEvent("Enter");
  fire(host, "keydown", enter);
  assert.equal(enter.defaultPrevented, true, "Enter never falls through behind the palette");
  assert.equal(palette.isOpen(), false);
});

test("a destructive-only list highlights nothing until an explicit ArrowDown", () => {
  const marked = build({ sources: () => sources({ herd: [], spaces: [], views: [], dockModel: dockModel(ALL_MARKED) }) });
  marked.palette.open();
  const enter = keyEvent("Enter");
  fire(marked.host, "keydown", enter);
  assert.equal(marked.palette.isOpen(), true);
  assert.deepEqual(marked.picks, []);
  fire(marked.host, "keydown", keyEvent("ArrowDown"));
  assert.equal(currentRows(marked.list)[0].getAttribute("data-id"), "cmd3");
  fire(marked.host, "keydown", keyEvent("Enter"));
  assert.deepEqual(marked.picks.map(keyOf), ["cmd:cmd3"]);
});

test("a pick closes first and hands the whole entry to onPick exactly once", () => {
  const { palette, host, list, button, picks } = build();
  palette.open();
  assert.equal(button.getAttribute("aria-expanded"), "true");
  const row = rowsOf(list).find((r) => r.getAttribute("data-kind") === "space");
  fire(row, "click", {});
  assert.equal(palette.isOpen(), false);
  assert.equal(host.classList.contains("hidden"), true);
  assert.equal(button.getAttribute("aria-expanded"), "false");
  assert.equal(picks.length, 1);
  assert.equal(picks[0].kind, "space");
  assert.equal(picks[0].id, "w1");
  assert.equal(picks[0].row.workspace_id, "w1");
  fire(row, "click", {});
  assert.equal(picks.length, 1, "a closed palette dispatches nothing");
});

test("Escape and the backdrop close without dispatching; Escape stops there", () => {
  const { palette, host, backdrop, picks, trigger } = build();
  palette.open();
  const esc = keyEvent("Escape");
  fire(host, "keydown", esc);
  assert.equal(esc.defaultPrevented, true);
  assert.equal(esc.stopped, true, "the sheet underneath must not also close");
  assert.equal(palette.isOpen(), false);
  fire(backdrop, "click", {});
  assert.equal(palette.isOpen(), false);
  palette.open();
  fire(backdrop, "click", {});
  assert.equal(palette.isOpen(), false);
  assert.deepEqual(picks, []);
  assert.equal(trigger.focused, true, "focus returns to the element that had it");
});

test("a typed query renders a flat ranked list with a section badge and an honest empty state", () => {
  const { palette, list } = build();
  palette.open();
  palette.input("pagos");
  assert.equal(list.querySelectorAll(".palette-section").length, 0);
  assert.equal(rowsOf(list).length, 1);
  const badge = rowsOf(list)[0].children[2];
  assert.ok(badge.classList.contains("palette-badge"));
  assert.equal(badge.textContent, "Te esperan");
  palette.input("zzz");
  assert.equal(rowsOf(list).length, 0);
  assert.equal(list.querySelectorAll(".palette-empty")[0].textContent, es["actions.empty"]);
  assert.equal(palette.highlighted(), null);
});

test("open with focusInput focuses the query; without it the list takes focus", () => {
  const keyed = build();
  keyed.palette.open({ focusInput: true });
  assert.equal(keyed.input.focused, true);
  assert.equal(keyed.list.focused, false);
  const tapped = build();
  tapped.palette.open({ focusInput: false });
  assert.equal(tapped.input.focused, false);
  assert.equal(tapped.list.focused, true);
});

test("refresh re-reads the sources for the open query", () => {
  let herd = [];
  const { palette, list } = build({ sources: () => sources({ herd, spaces: [], dockModel: null }) });
  palette.open();
  assert.equal(rowsOf(list).length, 7);
  herd = HERD;
  palette.refresh();
  assert.equal(rowsOf(list).length, 7 + 7);
});

test("the module reuses palette.js's folding instead of re-implementing it", () => {
  assert.ok(!/\.normalize\(/.test(moduleSrc), "folding belongs to palette.js");
  assert.match(moduleSrc, /deps\.filterEntries\(list, query\)/);
  assert.match(moduleSrc, /deps\.foldSearchText\b/);
});

/* ---- the shipped wiring ---- */

test("index.html: the module loads right after /keys-queue.js and before /zoom.js (adjacency pins intact)", () => {
  assert.match(htmlSrc, /<script src="\/keys-queue\.js"><\/script>\s*<script src="\/actions-palette\.js"><\/script>/);
  const at = (name) => htmlSrc.indexOf(`src="/${name}"`);
  assert.ok(at("keys-queue.js") < at("actions-palette.js"));
  assert.ok(at("actions-palette.js") < at("zoom.js"));
  assert.ok(at("actions-palette.js") < at("attachments.js"), "attachments.test.js pins its place before app.js");
  assert.ok(at("actions-palette.js") < at("app.js"));
  assert.doesNotMatch(htmlSrc, /<script src="\/actions-palette\.js\?v=/, "server.py stamps the ref, index.html stays bare");
});

test("index.html: the header button, the backdrop and the top-anchored panel exist", () => {
  assert.match(htmlSrc, /<button id="actions-palette-btn"[^>]*class="head-btn"[^>]*aria-haspopup="dialog"[^>]*aria-expanded="false"[^>]*aria-controls="actions-palette"/);
  const pickerAt = htmlSrc.indexOf('id="pane-picker"');
  const buttonAt = htmlSrc.indexOf('id="actions-palette-btn"');
  const settingsAt = htmlSrc.indexOf('id="settings-btn"');
  assert.ok(pickerAt < buttonAt && buttonAt < settingsAt, "the button sits next to #settings-btn");
  assert.match(htmlSrc, /<div id="actions-palette-backdrop" class="hidden"[^>]*><\/div>/);
  assert.match(htmlSrc, /<div id="actions-palette" class="hidden"[^>]*role="dialog"[^>]*aria-modal="true"[^>]*data-i18n-aria-label="actions\.aria"/);
  assert.match(htmlSrc, /<input id="actions-palette-input"[^>]*data-i18n-placeholder="actions\.placeholder"/);
  const panelCss = htmlSrc.slice(htmlSrc.indexOf("#actions-palette {"), htmlSrc.indexOf("#actions-palette.hidden"));
  assert.match(panelCss, /max-width:\s*560px/);
  assert.match(panelCss, /position:\s*fixed/);
  assert.match(htmlSrc, /#actions-palette-backdrop\s*\{[^}]*position:\s*fixed/);
});

test("index.html: the static pins hold (9 var(--panel-2), direct-child rule, hidden class)", () => {
  assert.strictEqual((htmlSrc.match(/var\(--panel-2\b/g) || []).length, 9);
  assert.match(htmlSrc, /#conversation \.turn\.has-rendered > span:not\(\.who\)/);
  assert.doesNotMatch(htmlSrc, /#conversation \.turn\.has-rendered span:not\(\.who\)/);
});

test("the shell precaches the module and the server stamps it (1 line)", () => {
  assert.ok(swSrc.includes('"/actions-palette.js"'), "sw.js shell list must hold actions-palette.js");
  assert.match(serverSrc, /\('src="\/actions-palette\.js"', 'src="\/actions-palette\.js\?v=\{v\}"'\),/);
  assert.strictEqual((serverSrc.match(/actions-palette\.js/g) || []).length, 2, "exactly one _VERSIONED_REFS line");
  assert.match(pwaStaticSrc, /"actions-palette\.js"/);
});

test("app.js: Ctrl/Cmd+K opens from any view behind the herd-sheet text-field guard", () => {
  const wiring = appSrc.slice(appSrc.indexOf("P132-52 — the global actions palette"),
    appSrc.indexOf("P132-16 — the composer's «@» path autocomplete"));
  assert.ok(wiring.length > 0, "the wiring block exists");
  assert.match(wiring, /\(event\.ctrlKey \|\| event\.metaKey\)/);
  assert.match(wiring, /key !== "k" && key !== "K"/);
  assert.match(wiring, /closest\("input, textarea, select, \[contenteditable\]"\)/, "the text-field guard, verbatim");
  assert.match(wiring, /event\.repeat/, "a held key never toggles repeatedly");
  assert.match(wiring, /actionsPaletteBtn\.addEventListener\("click"/);
});

test("app.js: pane picks go through selectAgent, spaces through ONE POST /workspace/focus, dock rows through activate", () => {
  const wiring = appSrc.slice(appSrc.indexOf("P132-52 — the global actions palette"),
    appSrc.indexOf("P132-16 — the composer's «@» path autocomplete"));
  assert.ok(wiring.includes("selectAgent(entry.id)"), "the conv-sheet's own selectAgent path");
  assert.ok(appSrc.includes("function selectAgent() { return HerdSheetUI.selectAgent.apply(HerdSheetUI, arguments); }"));
  assert.match(wiring, /fetch\("\/workspace\/focus", withDeviceAuth\(\{/);
  assert.match(wiring, /JSON\.stringify\(\{ workspace_id: entry\.id \}\)/);
  assert.strictEqual((wiring.match(/fetch\(/g) || []).length, 1, "the only fetch in the wiring is the space focus POST");
  assert.ok(wiring.includes("operatorDock.activate(entry.kind, entry.id)"), "dock rows dispatch through the dock");
  for (const opener of ["openNewSheet()", "openCallsSheet()", "openPendingSheet()", "openSettings()",
    'CockpitUI.selectAgentTab("files")', 'CockpitUI.selectAgentTab("terminal")', "CockpitUI.openHistoryTab()"]) {
    assert.ok(wiring.includes(opener), "views dispatch through the verified opener: " + opener);
  }
  assert.ok(wiring.includes("HerdSheetUI.lastHerdGet()"), "the polled herd, never a fetch");
  assert.ok(wiring.includes("HerdSheetUI.lastSpacesGet"), "the cached /session/roots rows, never a fetch");
  assert.match(wiring, /dockModel: viewing \? operatorDock\.model\(\) : null/,
    "the dock's OWN rendered model, only while a pane is being viewed");
  assert.ok(wiring.includes("paletteEntries: CommandPalette.paletteEntries"), "mapped by palette.js's own row mapper");
});

test("app.js: Escape closes the palette before any sheet underneath", () => {
  const escape = appSrc.slice(appSrc.indexOf('if (event.key !== "Escape") return;'),
    appSrc.indexOf("if (newSheetOpen) { closeNewSheet(); return; }"));
  assert.ok(escape.includes("actionsPaletteUI.isOpen()"), "the palette owns the first Escape");
});

test("herd-sheet.js: the spaces cache is exposed read-only next to the other seam accessors", () => {
  assert.match(herdSrc, /lastSpacesGet: function \(\) \{ return lastSpacesRows; \}/);
  assert.match(herdSrc, /lastSpacesRows = shape\.mode === "rows" \? shape\.rows : \[\];/,
    "only renderSpaces writes the cache, from the payload it just rendered");
});

test("the new chrome strings exist in BOTH locales with the brief's verbatim section titles", () => {
  const keys = ["actions.btn_title", "actions.btn_aria", "actions.aria", "actions.placeholder", "actions.empty",
    "actions.section_waiting", "actions.section_recent", "actions.section_panes", "actions.section_spaces",
    "actions.section_views", "actions.section_commands", "actions.view_files", "actions.view_terminal",
    "actions.view_history", "actions.view_new", "actions.view_calls", "actions.view_pending",
    "actions.view_settings", "actions.view_consult", "actions.current"];
  for (const key of keys) {
    assert.ok(typeof es[key] === "string" && es[key], "es." + key);
    assert.ok(typeof en[key] === "string" && en[key], "en." + key);
  }
  assert.equal(es["actions.section_waiting"], "Te esperan");
  assert.equal(es["actions.section_recent"], "Recientes");
  assert.equal(es["actions.section_panes"], "Panes");
  assert.equal(es["actions.section_spaces"], "Espacios");
  assert.equal(es["actions.section_views"], "Vistas y acciones");
  assert.notEqual(es["actions.empty"], en["actions.empty"], "the empty line is page chrome, it must be translated");
  assert.notEqual(es["actions.section_waiting"], en["actions.section_waiting"]);
});
