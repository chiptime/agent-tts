/* node --test suite for P132-18: project/user `.claude/commands` in the
 * composer's «/» command palette.
 *
 * Pins:
 *  - projectCommandEntries maps API rows into kind:"project_cmd" entries
 *    with "/" + name label, description + argument_hint, scope metadata,
 *    and safely drops malformed rows;
 *  - filterEntries filters across BOTH TOML dock entries and project
 *    command entries with case/accent folding;
 *  - the panel renders a section header before project_cmd rows, scope
 *    badges via textContent (XSS-safe), and passes the full row to onPick;
 *  - refresh() re-filters against the active query without closing. */

const test = require("node:test");
const assert = require("node:assert");
const { dockModel } = require("../../src/herdr_brain/static/dock.js");
const {
  paletteEntries,
  projectCommandEntries,
  filterEntries,
  createCommandPalette,
} = require("../../src/herdr_brain/static/palette.js");

const ES = {
  "palette.launch_desc": "Lanza un programa en el terminal",
  "palette.empty": "Sin comandos que coincidan",
  "palette.aria": "Paleta de comandos",
  "palette.section_project": "Comandos del proyecto",
  "palette.scope_project": "proyecto",
  "palette.scope_user": "usuario",
};

function t(key) { return ES[key] || key; }

const CONFIG = {
  quick_replies: [{ id: "qr1", label: "Adelante", text: "sí, continúa" }],
  commands: [{ id: "cmd1", label: "Compactar", command: "/compact" }],
  key_presets: [],
  launchers: [],
};

const PROJECT_ROWS = [
  {
    name: "review",
    description: "Revisar el diff actual",
    argument_hint: "<pr>",
    scope: "project",
  },
  {
    name: "deploy",
    description: "Publicar release",
    argument_hint: "",
    scope: "user",
  },
  {
    name: "xss",
    description: "<img src=x onerror=alert(1)>",
    argument_hint: "<script>alert(2)</script>",
    scope: "project",
  },
];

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
          if (selector === ".palette-section" && child.classList.contains("palette-section")) out.push(child);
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

test("projectCommandEntries maps valid rows and drops malformed entries", () => {
  assert.equal(typeof projectCommandEntries, "function");
  const rows = projectCommandEntries([
    PROJECT_ROWS[0],
    PROJECT_ROWS[1],
    null,
    { name: "" },
    { description: "no name" },
  ], t);
  assert.equal(rows.length, 2);
  assert.deepEqual(rows[0], {
    kind: "project_cmd",
    id: "review",
    label: "/review",
    desc: "Revisar el diff actual <pr>",
    argumentHint: "<pr>",
    scope: "project",
    marked: null,
  });
  assert.deepEqual(rows[1], {
    kind: "project_cmd",
    id: "deploy",
    label: "/deploy",
    desc: "Publicar release",
    argumentHint: "",
    scope: "user",
    marked: null,
  });
});

test("filterEntries searches across TOML dock rows and project commands", () => {
  const combined = paletteEntries(dockModel(CONFIG), t)
    .concat(projectCommandEntries(PROJECT_ROWS, t));
  assert.deepEqual(
    filterEntries(combined, "revisar").map((r) => r.kind + ":" + r.id),
    ["project_cmd:review"],
  );
  assert.deepEqual(
    filterEntries(combined, "comp").map((r) => r.kind + ":" + r.id),
    ["cmd:cmd1"],
  );
});

test("palette renders section heading and scope badges with textContent only", () => {
  const doc = { createElement: (tag) => makeElement(tag) };
  const host = makeElement("div");
  const picks = [];
  const palette = createCommandPalette({
    doc,
    host,
    t,
    entries: () => paletteEntries(dockModel(CONFIG), t)
      .concat(projectCommandEntries(PROJECT_ROWS, t)),
    onPick: (kind, id, row) => picks.push({ kind, id, row }),
  });

  palette.open();
  const sections = host.querySelectorAll(".palette-section");
  assert.equal(sections.length, 1);
  assert.equal(sections[0].textContent, "Comandos del proyecto");

  const buttons = host.querySelectorAll("button");
  assert.equal(buttons.length, 5);
  const reviewBtn = buttons.find((b) => b.getAttribute("data-id") === "review");
  const deployBtn = buttons.find((b) => b.getAttribute("data-id") === "deploy");
  const xssBtn = buttons.find((b) => b.getAttribute("data-id") === "xss");

  assert.equal(reviewBtn.getAttribute("data-scope"), "project");
  assert.equal(reviewBtn.children[2].textContent, "proyecto");
  assert.equal(deployBtn.getAttribute("data-scope"), "user");
  assert.equal(deployBtn.children[2].textContent, "usuario");

  // XSS payloads remain plain textContent, never innerHTML.
  assert.equal(xssBtn.children[1].textContent, "<img src=x onerror=alert(1)> <script>alert(2)</script>");
  xssBtn.children.forEach((child) => assert.equal(child.innerHTML, undefined));

  // Picking passes the row object as the 3rd arg for argument_hint inspection.
  reviewBtn.listeners.click[0]();
  assert.equal(picks.length, 1);
  assert.equal(picks[0].kind, "project_cmd");
  assert.equal(picks[0].id, "review");
  assert.equal(picks[0].row.argumentHint, "<pr>");
});

test("refresh re-filters active query when async project commands arrive", () => {
  const doc = { createElement: (tag) => makeElement(tag) };
  const host = makeElement("div");
  let projectRows = [];
  const palette = createCommandPalette({
    doc,
    host,
    t,
    entries: () => paletteEntries(dockModel(CONFIG), t)
      .concat(projectCommandEntries(projectRows, t)),
    onPick: () => {},
  });

  palette.open();
  palette.input("rev");
  assert.equal(host.querySelectorAll("button").length, 0);

  projectRows = [PROJECT_ROWS[0]];
  assert.equal(typeof palette.refresh, "function");
  palette.refresh();

  const buttons = host.querySelectorAll("button");
  assert.equal(buttons.length, 1);
  assert.equal(buttons[0].getAttribute("data-id"), "review");
  assert.equal(palette.isOpen(), true);
});
