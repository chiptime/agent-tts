/* node --test suite for the PN-21 command palette («/» in the composer).
 *
 * The palette offers the SAME rows the dock renders — it consumes the
 * dock's OWN model (never a second command source) and dispatches every
 * selection through the dock's activate() (the verified reply path with
 * the destructive guard, the confirm/danger markings and the arming
 * idioms). Pins held here:
 *  - paletteEntries maps the dock model into rows with descriptions,
 *    in the dock's own section order;
 *  - filtering folds case/accent-insensitively over label + description
 *    and a blank query keeps every row;
 *  - the panel renders entries as TEXT nodes, an empty filter says so
 *    in the page language, closing sends nothing;
 *  - dock.activate() dispatches exactly like tapping the dock row:
 *    quick replies and complete commands send, argument-hint commands
 *    only fill the composer, confirm-marked commands open the card,
 *    and presets/launchers keep their two-tap arming;
 *  - dock.model() exposes the rendered model the palette reads. */

const test = require("node:test");
const assert = require("node:assert");
const { createDock, dockModel } =
  require("../../src/herdr_brain/static/dock.js");
const { paletteEntries, filterEntries, createCommandPalette } =
  require("../../src/herdr_brain/static/palette.js");

const CONFIG = {
  quick_replies: [
    { id: "qr1", label: "Adelante", text: "sí, continúa" },
    { id: "qr2", label: "Para", text: "para ahora" },
  ],
  commands: [
    { id: "cmd1", label: "Compactar", command: "/compact" },
    { id: "cmd2", label: "Buscar", command: "/grep " },
    { id: "cmd3", label: "Reiniciar", command: "/reboot", confirm: true },
  ],
  key_presets: [
    { id: "k1", label: "Reintentar", keys: ["up", "enter"] },
    { id: "k2", label: "Peligro", keys: ["ctrl", "c"], danger: true },
  ],
  launchers: [
    { id: "l1", label: "Shell aquí", no_prompts: false },
    { id: "l2", label: "Todo el panel", no_prompts: true },
  ],
};

const ES = {
  "palette.launch_desc": "Lanza un programa en el terminal",
  "palette.empty": "Sin comandos",
  "palette.aria": "Paleta de comandos",
};

function t(key) { return ES[key] || key; }

/* ---- paletteEntries: the dock model is the only source ---- */

test("entries cover the four dock sections in the dock's own order", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  assert.deepEqual(rows.map((r) => r.kind + ":" + r.id), [
    "qr:qr1", "qr:qr2",
    "cmd:cmd1", "cmd:cmd2", "cmd:cmd3",
    "preset:k1", "preset:k2",
    "launch:l1", "launch:l2",
  ]);
});

test("each entry's description is the row's own data (never invented)", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  const byId = Object.fromEntries(rows.map((r) => [r.kind + ":" + r.id, r]));
  assert.equal(byId["qr:qr1"].desc, "sí, continúa");
  assert.equal(byId["cmd:cmd1"].desc, "/compact");
  assert.equal(byId["preset:k1"].desc, "up+enter");
});

test("a launcher's description is the page-language chrome string", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  const launch = rows.find((r) => r.kind === "launch" && r.id === "l2");
  assert.equal(launch.desc, "Lanza un programa en el terminal");
});

test("operator markings ride as paint metadata, not text", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  const byId = Object.fromEntries(rows.map((r) => [r.kind + ":" + r.id, r]));
  assert.equal(byId["cmd:cmd3"].marked, "confirm");
  assert.equal(byId["preset:k2"].marked, "danger");
  assert.equal(byId["cmd:cmd1"].marked, null);
  assert.ok(!byId["cmd:cmd3"].label.includes("⚠"));
});

test("a null dock model yields no entries", () => {
  assert.deepEqual(paletteEntries(null, t), []);
});

/* ---- filterEntries ---- */

test("a blank query keeps every row, in order", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  assert.deepEqual(filterEntries(rows, ""), rows);
  assert.deepEqual(filterEntries(rows, "   "), rows);
});

test("filtering folds case and accents over label and description", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  const hits = filterEntries(rows, "adelante");
  assert.deepEqual(hits.map((r) => r.id), ["qr1"]);
  const desc = filterEntries(rows, "continua"); // no accent
  assert.deepEqual(desc.map((r) => r.id), ["qr1"]);
  const cmd = filterEntries(rows, "/comp");
  assert.deepEqual(cmd.map((r) => r.id), ["cmd1"]);
});

test("every whitespace token must match", () => {
  const rows = paletteEntries(dockModel(CONFIG), t);
  assert.deepEqual(filterEntries(rows, "buscar grep").map((r) => r.id), ["cmd2"]);
  assert.deepEqual(filterEntries(rows, "buscar /compact"), []);
});

test("no matches is an empty list, never a throw", () => {
  assert.deepEqual(filterEntries(paletteEntries(dockModel(CONFIG), t), "zzz"), []);
});

/* ---- the panel (DOM against a minimal doc mock) ---- */

function makeClassList(node) {
  const set = new Set();
  const list = {
    add(...names) { names.forEach((n) => set.add(n)); },
    remove(...names) { names.forEach((n) => set.delete(n)); },
    toggle(name, force) {
      if (force === undefined) { set.has(name) ? set.delete(name) : set.add(name); }
      else if (force) set.add(name); else set.delete(name);
      return set.has(name);
    },
    contains(name) { return set.has(name); },
  };
  /* The real DOM keeps className and classList in sync; the mock does
   * the same so paint classes and string assignment cannot drift. */
  Object.defineProperty(node, "className", {
    get() { return Array.from(set).join(" "); },
    set(value) {
      set.clear();
      String(value).split(/\s+/).filter(Boolean).forEach((n) => set.add(n));
    },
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
    hidden: false,
    get firstChild() { return node.children[0] || null; },
    appendChild(child) { node.children.push(child); child.parentElement = node; },
    removeChild(child) {
      const at = node.children.indexOf(child);
      if (at !== -1) node.children.splice(at, 1);
    },
    setAttribute(name, value) { node.attributes[name] = value; },
    getAttribute(name) { return node.attributes[name] != null ? node.attributes[name] : null; },
    removeAttribute(name) { delete node.attributes[name]; },
    addEventListener(type, fn) {
      (node.listeners[type] = node.listeners[type] || []).push(fn);
    },
    querySelectorAll(selector) {
      const out = [];
      const walk = (el) => {
        el.children.forEach((child) => {
          if (selector === "button" && child.tagName === "button") out.push(child);
          walk(child);
        });
      };
      walk(node);
      return out;
    },
  };
  node.classList = makeClassList(node);
  return node;
}

function makeDoc() {
  return {
    createElement(tag) { return makeElement(tag); },
  };
}

function buildPalette(model, overrides) {
  const doc = makeDoc();
  const host = makeElement("div");
  const picks = [];
  const deps = Object.assign({
    doc,
    host,
    t,
    entries: () => paletteEntries(model, t),
    onPick: (kind, id) => picks.push({ kind, id }),
  }, overrides || {});
  return { palette: createCommandPalette(deps), host, picks, doc };
}

function itemButtons(host) {
  return host.querySelectorAll("button");
}

test("open renders one text-node entry per filtered row", () => {
  const { palette, host } = buildPalette(dockModel(CONFIG));
  palette.open();
  const buttons = itemButtons(host);
  assert.equal(buttons.length, 9);
  const first = buttons[0];
  assert.equal(first.children[0].textContent, "Adelante");
  assert.equal(first.children[1].textContent, "sí, continúa");
  // TEXT nodes only: labels and descriptions ride as textContent.
  first.children.forEach((child) => {
    assert.equal(child.innerHTML, undefined);
  });
});

test("open marks marked rows with paint classes, not text", () => {
  const { palette, host } = buildPalette(dockModel(CONFIG));
  palette.open();
  const buttons = itemButtons(host);
  const markedConfirm = buttons.find((b) => b.classList.contains("palette-confirm"));
  const markedDanger = buttons.find((b) => b.classList.contains("palette-danger"));
  assert.ok(markedConfirm);
  assert.ok(markedDanger);
  const allText = buttons.map((b) => b.textContent).join("|");
  assert.ok(!allText.includes("⚠"));
  assert.ok(!allText.includes("✋"));
});

test("typing filters the visible entries", () => {
  const { palette, host } = buildPalette(dockModel(CONFIG));
  palette.open();
  palette.input("comp");
  assert.deepEqual(itemButtons(host).map((b) => b.children[0].textContent), ["Compactar"]);
  palette.input("");
  assert.equal(itemButtons(host).length, 9);
});

test("no matches renders the page-language empty line", () => {
  const { palette, host } = buildPalette(dockModel(CONFIG));
  palette.open();
  palette.input("zzz");
  assert.equal(itemButtons(host).length, 0);
  const empty = host.children.find((c) => c.classList.contains("palette-empty"));
  assert.ok(empty, "an empty-filter line must exist");
  assert.equal(empty.textContent, "Sin comandos");
});

test("picking an entry reports kind + id + row and closes the panel", () => {
  const { palette, host, picks } = buildPalette(dockModel(CONFIG));
  palette.open();
  const button = itemButtons(host).find((b) => b.children[0].textContent === "Compactar");
  button.listeners.click[0]();
  assert.deepEqual(picks, [{ kind: "cmd", id: "cmd1" }]);
  assert.equal(palette.isOpen(), false);
  assert.ok(host.classList.contains("hidden"));
});

test("close alone sends nothing: no pick fires", () => {
  const { palette, host, picks } = buildPalette(dockModel(CONFIG));
  palette.open();
  palette.close();
  assert.deepEqual(picks, []);
  assert.equal(palette.isOpen(), false);
  assert.ok(host.classList.contains("hidden"));
});

test("keyboard movement highlights one entry and Enter-pick uses it", () => {
  const { palette, host, picks } = buildPalette(dockModel(CONFIG));
  palette.open();
  palette.input("para");   // exactly one row
  palette.input("");       // back to all
  palette.move(2);         // onto cmd:cmd1 (wraps or clamps; both pin highlight)
  const highlighted = palette.highlighted();
  assert.ok(highlighted && highlighted.kind === "cmd" && highlighted.id === "cmd1");
  palette.pickHighlighted();
  assert.deepEqual(picks.map((p) => p.kind + ":" + p.id), ["cmd:cmd1"]);
  assert.equal(palette.isOpen(), false);
});

test("a hidden dock yields an empty palette that still closes honestly", () => {
  const { palette, picks } = buildPalette(null);
  palette.open();
  palette.close();
  assert.deepEqual(picks, []);
  assert.equal(palette.isOpen(), false);
});

/* ---- the dock seam: model() + activate() (the palette's only source) ---- */

function buildDock(model, overrides) {
  const doc = makeDoc();
  const root = makeElement("div");
  const sent = [];
  const filled = [];
  const posted = [];
  const deps = Object.assign({
    doc,
    root,
    t,
    toast: () => {},
    sendReply: (text) => sent.push(text),
    fillComposer: (text) => filled.push(text),
    post: (url, body) => { posted.push({ url, body }); return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) }); },
    getConfig: () => Promise.resolve(model),
    show: () => { root.classList.remove("hidden"); },
    hide: () => { root.classList.add("hidden"); },
  }, overrides || {});
  return { dock: createDock(deps), root, sent, filled, posted };
}

test("model() exposes the rendered dock model for the palette", async () => {
  const { dock } = buildDock(CONFIG);
  assert.equal(dock.model(), null);
  await dock.update("claude", "w1:p1");
  assert.deepEqual(dock.model(), dockModel(CONFIG));
});

test("activate sends a quick reply through the verified reply path", async () => {
  const { dock, sent } = buildDock(CONFIG);
  await dock.update("claude", "w1:p1");
  dock.activate("qr", "qr1");
  assert.deepEqual(sent, ["sí, continúa"]);
});

test("activate sends a complete command and fills an argument-hint one", async () => {
  const { dock, sent, filled } = buildDock(CONFIG);
  await dock.update("claude", "w1:p1");
  dock.activate("cmd", "cmd1");
  assert.deepEqual(sent, ["/compact"]);
  assert.deepEqual(filled, []);
  dock.activate("cmd", "cmd2");
  assert.deepEqual(sent, ["/compact"]);
  assert.deepEqual(filled, ["/grep "]);
});

test("activate on a confirm-marked command opens the card, sends nothing yet", async () => {
  const requests = [];
  const card = {
    request(opts) { requests.push(opts); return true; },
    closePendingWhere() {},
  };
  const { dock, sent } = buildDock(CONFIG, { card });
  await dock.update("claude", "w1:p1");
  dock.activate("cmd", "cmd3");
  assert.deepEqual(sent, []);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].text, "/reboot");
  requests[0].onConfirm();
  assert.deepEqual(sent, ["/reboot"]);
});

test("activate keeps the launcher two-tap arming", async () => {
  const { dock, posted } = buildDock(CONFIG);
  await dock.update("claude", "w1:p1");
  dock.activate("launch", "l2");   // no_prompts: arms only
  assert.deepEqual(posted, []);
  dock.activate("launch", "l2");   // armed: sends
  assert.equal(posted.length, 1);
  assert.equal(posted[0].url, "/operator/launch");
  assert.deepEqual(posted[0].body, { id: "l2", confirm: true });
});

test("activate keeps the preset tap semantics (danger arms, plain sends)", async () => {
  const { dock, posted } = buildDock(CONFIG);
  await dock.update("claude", "w1:p1");
  dock.activate("preset", "k1");   // unmarked: the dock's one-tap send
  assert.equal(posted.length, 1);
  assert.equal(posted[0].url, "/operator/preset");
  assert.deepEqual(posted[0].body, { pane_id: "w1:p1", id: "k1" });
  dock.activate("preset", "k2");   // danger-marked: arms only
  assert.equal(posted.length, 1);
  dock.activate("preset", "k2");   // armed: sends
  assert.equal(posted.length, 2);
  assert.deepEqual(posted[1].body, { pane_id: "w1:p1", id: "k2" });
});

test("activate with an unknown row sends nothing", async () => {
  const { dock, sent, posted } = buildDock(CONFIG);
  await dock.update("claude", "w1:p1");
  dock.activate("cmd", "nope");
  assert.deepEqual(sent, []);
  assert.deepEqual(posted, []);
});
