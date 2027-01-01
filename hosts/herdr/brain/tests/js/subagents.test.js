/* subagents.test.js — P132-49: SubagentSheet controller, task-card entry,
 * render safety and wiring pins.
 *
 * S1  open with an agent id → ONE GET of the detail route; without one → ONE
 *     GET of the list route; no pane → zero requests. Nothing runs at boot.
 * S2  a 2000 ms interval exists ONLY while open + status "running"; it is
 *     cleared the moment the sheet closes or the status turns terminal, and
 *     no request follows (call counts asserted).
 * S3  a pane change closes the sheet, stops the interval and every response
 *     still in flight for the old pane is discarded (epoch + paneId guard).
 * S4  prompt, steps, report and list rows are written through textContent
 *     only: the module has no HTML sink, and a render of hostile strings
 *     produces no element the sheet did not create itself.
 *
 * The controller is DOM-free and takes its http, timers and pane accessor as
 * deps, so everything here runs on fakes; the real Chromium layout, the 2 s
 * cadence and the pane picker are proven in tests/browser/test_subagent_sheet.py. */

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");
const modulePath = path.join(STATIC, "subagents.js");

const HOSTILE = '<img src=x onerror="window.__p13249=1">';
const PANE = "w1:p1";
const DETAIL_PATH = "/history/w1%3Ap1/subagent/a1b2c3f";
const LIST_PATH = "/history/w1%3Ap1/subagents";

const STRINGS = {
  "subagents.title": "Subagente",
  "subagents.list_title": "Subagentes",
  "subagents.open": "Ver subagente",
  "subagents.close": "Cerrar",
  "subagents.prompt": "Prompt",
  "subagents.steps": "Pasos",
  "subagents.report": "Reporte",
  "subagents.no_report": "Todavía no hay reporte.",
  "subagents.status.running": "en curso",
  "subagents.status.finished": "terminó",
  "subagents.status.stale": "sin actividad",
  "subagents.kind.tool": "Herramienta",
  "subagents.kind.thinking": "Pensando",
  "subagents.kind.text": "Texto",
  "subagents.kind.user": "Usuario",
  "subagents.step.ok": "ok",
  "subagents.step.failed": "falló",
  "subagents.step.pending": "pendiente",
  "subagents.truncated": "… recortado por el servidor",
  "subagents.steps_truncated": "Mostrando los últimos {n} pasos.",
  "subagents.loading": "Cargando…",
  "subagents.empty": "Este panel no tiene subagentes.",
  "subagents.not_found": "El subagente ya no está disponible.",
  "subagents.error": "No se pudo leer el subagente.",
  "subagents.no_pane": "El panel no tiene una sesión identificada.",
  "subagents.retry": "Reintentar",
  "subagents.back": "← Volver",
  "subagents.input": "Entrada",
  "subagents.result": "Resultado",
  "subagents.result_missing": "sin resultado todavía",
  "subagents.aria": "Subagente",
};
const t = (key, params) => {
  let out = STRINGS[key] || key;
  for (const [name, value] of Object.entries(params || {})) out = out.split(`{${name}}`).join(String(value));
  return out;
};

const I18N_KEYS = Object.keys(STRINGS);

/* ---- harness: fake http, fake timers, promise drain ---------------------- */

function harness(opts = {}) {
  const world = {
    pane: opts.pane === undefined ? PANE : opts.pane,
    calls: [],       // every url the controller asked for, in order
    pending: [],     // resolve(response) per unanswered call
    changes: [],     // every onChange snapshot
    auto: opts.auto || null,  // a default response for answered calls
  };
  world.http = (url) => {
    world.calls.push(url);
    if (world.auto) {
      // auto() answers the body, or { http: status, body } for a non-200 one
      // (the payload's own `status` field is the subagent's, not HTTP's).
      const reply = world.auto(url, world.calls.length);
      const wrapped = reply && typeof reply === "object" && reply.__http;
      return Promise.resolve(response(wrapped ? reply.body : reply, wrapped ? reply.__http : 200));
    }
    return new Promise((resolve) => world.pending.push(resolve));
  };
  world.answer = (body, status = 200) => response(body, status);
  world.timers = fakeTimers();
  const mod = opts.mod || require(modulePath);
  world.controller = mod.SubagentSheet.createController({
    http: world.http,
    paneOf: () => world.pane,
    setInterval: world.timers.setInterval,
    clearInterval: world.timers.clearInterval,
    onChange: (state) => world.changes.push(state),
  });
  return world;
}

function response(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function fakeTimers() {
  const timers = { live: new Map(), next: 1, cleared: [], periods: [] };
  timers.setInterval = (fn, ms) => {
    const id = timers.next++;
    timers.live.set(id, { fn, ms });
    timers.periods.push(ms);
    return id;
  };
  timers.clearInterval = (id) => {
    timers.cleared.push(id);
    timers.live.delete(id);
  };
  timers.tick = () => {
    for (const [id, timer] of [...timers.live]) {
      if (timers.live.has(id)) timer.fn();
    }
  };
  return timers;
}

async function settle(rounds = 8) {
  for (let i = 0; i < rounds; i++) await new Promise((resolve) => setImmediate(resolve));
}

function detail(status, extra = {}) {
  return {
    pane_id: PANE,
    agent_id: "a1b2c3f",
    status,
    prompt: "Revisá el módulo de autenticación.",
    prompt_truncated: false,
    steps: [
      { kind: "thinking", text: "Primero leo los tests.", truncated: false },
      { kind: "tool", name: "Read", input: "file_path: src/auth.py", result: "ok", is_error: false, matched: true, truncated: false },
      { kind: "text", text: "Encontré el problema.", truncated: false },
    ],
    steps_truncated: false,
    steps_omitted: 0,
    report: status === "finished" ? "Listo: el problema era X." : null,
    report_truncated: false,
    skipped_lines: 0,
    ...extra,
  };
}

const RUNNING = () => detail("running");
const FINISHED = () => detail("finished");

/* ---- pure helpers --------------------------------------------------------- */

test("S1: the routes are built from encoded segments only", () => {
  const { SubagentSheet } = require(modulePath);
  assert.equal(SubagentSheet.detailUrl("w1:p1", "a1b2c3f"), DETAIL_PATH);
  assert.equal(SubagentSheet.listUrl("w1:p1"), LIST_PATH);
  assert.equal(SubagentSheet.detailUrl("w 1/p", "a b"), "/history/w%201%2Fp/subagent/a%20b");
});

test("S2: only an open sheet on a running subagent polls; anything else is terminal", () => {
  const { SubagentSheet } = require(modulePath);
  assert.equal(SubagentSheet.POLL_MS, 2000);
  assert.equal(SubagentSheet.isRunning("running"), true);
  for (const value of ["finished", "stale", "failed", undefined, null, ""]) {
    assert.equal(SubagentSheet.isRunning(value), false, String(value));
  }
  assert.equal(SubagentSheet.shouldPoll(true, "running"), true);
  assert.equal(SubagentSheet.shouldPoll(false, "running"), false, "closed never polls");
  assert.equal(SubagentSheet.shouldPoll(true, "finished"), false, "terminal never polls");
  assert.equal(SubagentSheet.shouldPoll(true, null), false, "unknown status never polls");
});

test("S2: a step keeps one key across polls until its own text changes", () => {
  const { SubagentSheet } = require(modulePath);
  const before = { kind: "tool", name: "Read", input: "file_path: a", result: "", matched: false };
  const after = { ...before, result: "ok", matched: true };
  assert.equal(SubagentSheet.stepKey(before), SubagentSheet.stepKey(after), "a result arriving is the same step");
  assert.notEqual(SubagentSheet.stepKey(before), SubagentSheet.stepKey({ ...before, input: "file_path: b" }));
  assert.equal(typeof SubagentSheet.stepKey({}), "string");
});

/* ---- controller: S1 ------------------------------------------------------- */

test("S1: opening with an agent id makes exactly one detail request and never polls a finished subagent", async () => {
  const world = harness({ auto: () => FINISHED() });
  assert.equal(world.controller.isOpen(), false);
  world.controller.open({ agentId: "a1b2c3f" });
  assert.deepEqual(world.calls, [DETAIL_PATH], "the first request happens on open, not before");
  assert.equal(world.controller.state().phase, "loading");
  await settle();
  const state = world.controller.state();
  assert.equal(world.controller.isOpen(), true);
  assert.equal(state.phase, "ready");
  assert.equal(state.paneId, PANE);
  assert.equal(state.agentId, "a1b2c3f");
  assert.equal(state.status, "finished");
  assert.equal(state.payload.report, "Listo: el problema era X.");
  assert.deepEqual(world.timers.periods, [], "terminal status: no interval at all");
  assert.equal(world.controller.polling(), null);
  assert.equal(world.changes.at(-1).phase, "ready");
});

test("S1: a task card without an agent id opens the pane's subagent list; a row picks the detail", async () => {
  const rows = [
    { agent_id: "b2c3d4e5", description: "explora el repo", status: "finished", started_at: "2027-01-01T00:00:00Z" },
    { agent_id: "c3d4e5f6", description: "corre los tests", status: "running", started_at: "2027-01-01T00:00:05Z" },
  ];
  const world = harness({ auto: (url) => (url === LIST_PATH ? { pane_id: PANE, subagents: rows } : FINISHED()) });
  world.controller.open({});
  assert.deepEqual(world.calls, [LIST_PATH], "the list is read once, on open");
  await settle();
  assert.equal(world.controller.state().phase, "list");
  assert.deepEqual(world.controller.state().rows, rows);
  assert.deepEqual(world.timers.periods, [], "a list never polls");
  world.controller.pick("b2c3d4e5");
  await settle();
  assert.equal(world.calls[1], "/history/w1%3Ap1/subagent/b2c3d4e5");
  assert.equal(world.controller.state().phase, "ready");
  assert.equal(world.controller.state().label, "explora el repo", "the row's description titles the detail");
  world.controller.back();
  await settle();
  assert.deepEqual(world.calls, [LIST_PATH, "/history/w1%3Ap1/subagent/b2c3d4e5", LIST_PATH]);
  assert.equal(world.controller.state().phase, "list");
});

test("S1: an empty list, a missing pane and a 404 are honest states with no request behind them", async () => {
  const empty = harness({ auto: () => ({ pane_id: PANE, subagents: [] }) });
  empty.controller.open({});
  await settle();
  assert.equal(empty.controller.state().phase, "empty");

  const noPane = harness({ pane: null });
  noPane.controller.open({ agentId: "a1b2c3f" });
  assert.deepEqual(noPane.calls, [], "no pane: nothing to ask");
  assert.equal(noPane.controller.state().phase, "error");
  assert.equal(noPane.controller.state().error.kind, "no_pane");
  assert.equal(noPane.controller.isOpen(), false);

  const gone = harness({ auto: () => ({ __http: 404, body: { detail: "subagent not found" } }) });
  gone.controller.open({ agentId: "a1b2c3f" });
  await settle();
  assert.equal(gone.controller.state().phase, "error");
  assert.equal(gone.controller.state().error.kind, "http");
  assert.equal(gone.controller.state().error.status, 404);
  assert.equal(gone.controller.isOpen(), true, "the sheet stays open to offer a retry");
  gone.controller.refresh();
  await settle();
  assert.deepEqual(gone.calls, [DETAIL_PATH, DETAIL_PATH], "retry is one explicit request");
});

test("S1: a rejected request is a network error state, never an unhandled rejection", async () => {
  const world = harness();
  const controller = require(modulePath).SubagentSheet.createController({
    http: (url) => { world.calls.push(url); return Promise.reject(new Error("offline")); },
    paneOf: () => PANE,
    setInterval: world.timers.setInterval,
    clearInterval: world.timers.clearInterval,
    onChange: (state) => world.changes.push(state),
  });
  controller.open({ agentId: "a1b2c3f" });
  await settle();
  assert.equal(controller.state().phase, "error");
  assert.equal(controller.state().error.kind, "network");
  assert.deepEqual(world.timers.periods, []);
});

/* ---- controller: S2 ------------------------------------------------------- */

test("S2: a running subagent polls every 2000 ms and the interval dies the moment the status is terminal", async () => {
  let status = "running";
  const world = harness({ auto: () => detail(status) });
  world.controller.open({ agentId: "a1b2c3f" });
  await settle();
  assert.deepEqual(world.calls, [DETAIL_PATH]);
  assert.deepEqual(world.timers.periods, [2000], "one interval, 2000 ms, started after the first running answer");
  const handle = world.controller.polling();
  assert.equal(typeof handle, "number");
  assert.equal(world.controller.state().status, "running");

  world.timers.tick();
  await settle();
  assert.equal(world.calls.length, 2, "each tick is one request");
  assert.equal(world.controller.polling(), handle, "still running: the same interval");

  status = "finished";
  world.timers.tick();
  await settle();
  assert.equal(world.calls.length, 3);
  assert.deepEqual(world.timers.cleared, [handle], "clearInterval ran on the terminal answer");
  assert.equal(world.controller.polling(), null);
  assert.equal(world.controller.state().status, "finished");
  assert.equal(world.controller.isOpen(), true, "terminal status closes the poll, not the sheet");

  world.timers.tick();
  await settle();
  assert.equal(world.calls.length, 3, "no request after a terminal status");
});

test("S2: a tick never stacks a request on one still in flight", async () => {
  const world = harness();
  world.controller.open({ agentId: "a1b2c3f" });
  world.pending[0](world.answer(RUNNING()));
  await settle();
  world.timers.tick();
  assert.equal(world.calls.length, 2);
  world.timers.tick();
  world.timers.tick();
  assert.equal(world.calls.length, 2, "the in-flight poll absorbs the ticks");
  world.pending[1](world.answer(FINISHED()));
  await settle();
  assert.equal(world.controller.polling(), null);
});

test("S2: close() stops the interval immediately and nothing is requested afterwards", async () => {
  const world = harness();
  world.controller.open({ agentId: "a1b2c3f" });
  world.pending[0](world.answer(RUNNING()));
  await settle();
  const handle = world.controller.polling();
  world.timers.tick();
  assert.equal(world.calls.length, 2);
  world.controller.close();
  assert.equal(world.controller.isOpen(), false);
  assert.equal(world.controller.state(), null, "state is discarded, not kept");
  assert.deepEqual(world.timers.cleared, [handle], "clearInterval is synchronous with close");
  world.pending[1](world.answer(RUNNING()));
  await settle();
  world.timers.tick();
  await settle();
  assert.equal(world.calls.length, 2, "no poll after close");
  assert.equal(world.changes.at(-1), null, "the in-flight answer of the closed sheet never renders");
});

test("S2: close() is idempotent and a closed controller never clears a foreign handle", () => {
  const world = harness({ auto: () => RUNNING() });
  world.controller.close();
  world.controller.close();
  assert.deepEqual(world.timers.cleared, [], "nothing to clear when nothing polls");
});

/* ---- controller: S3 ------------------------------------------------------- */

test("S3: a pane change closes the sheet, stops the poll and discards the old pane's in-flight answer", async () => {
  const world = harness();
  world.controller.open({ agentId: "a1b2c3f" });
  world.pending[0](world.answer(RUNNING()));
  await settle();
  const handle = world.controller.polling();
  world.timers.tick();
  assert.equal(world.calls.length, 2, "a poll is in flight for the old pane");
  const changesBefore = world.changes.length;

  world.pane = "w1:p2";
  world.controller.paneChanged();
  assert.equal(world.controller.isOpen(), false);
  assert.deepEqual(world.timers.cleared, [handle], "the interval dies with the pane change");
  assert.equal(world.changes.length, changesBefore + 1);
  assert.equal(world.changes.at(-1), null);

  world.pending[1](world.answer(detail("finished", { pane_id: "w1:p1" })));
  await settle();
  world.timers.tick();
  await settle();
  assert.equal(world.calls.length, 2, "no request for the old pane after the switch");
  assert.equal(world.controller.state(), null, "the old pane's answer was dropped on the floor");
  assert.equal(world.changes.length, changesBefore + 1, "and produced no state at all");
});

test("S3: the paneId guard also discards the FIRST answer when the pane moved before it arrived", async () => {
  const world = harness();
  world.controller.open({ agentId: "a1b2c3f" });
  world.pane = "w1:p2";
  world.controller.paneChanged();
  world.pending[0](world.answer(RUNNING()));
  await settle();
  assert.equal(world.controller.state(), null);
  assert.deepEqual(world.timers.periods, [], "a running answer for a pane that is gone starts no interval");
});

test("S3: the sheet closes itself on the next tick even if nobody told it the pane moved", async () => {
  const world = harness();
  world.controller.open({ agentId: "a1b2c3f" });
  world.pending[0](world.answer(RUNNING()));
  await settle();
  assert.ok(world.controller.polling() !== null);
  world.pane = "w1:p2";              // the hook was missed
  world.timers.tick();
  await settle();
  assert.equal(world.controller.isOpen(), false, "the tick saw another pane and closed");
  assert.equal(world.controller.polling(), null);
  assert.equal(world.calls.length, 1, "and asked nothing for a pane it was not opened on");
});

test("S3: opening another pane's subagent while one is in flight keeps only the new one", async () => {
  const world = harness();
  world.controller.open({ agentId: "a1b2c3f" });
  world.pane = "w1:p2";
  world.controller.open({ agentId: "f6e5d4c3" });
  const afterReopen = world.changes.length;
  assert.deepEqual(world.calls, [DETAIL_PATH, "/history/w1%3Ap2/subagent/f6e5d4c3"]);
  world.pending[1](world.answer(detail("finished", { pane_id: "w1:p2", agent_id: "f6e5d4c3" })));
  await settle();
  world.pending[0](world.answer(RUNNING()));
  await settle();
  const state = world.controller.state();
  assert.equal(state.paneId, "w1:p2");
  assert.equal(state.agentId, "f6e5d4c3");
  assert.deepEqual(world.timers.periods, [], "the stale running answer never armed a poll");
  assert.equal(world.changes.slice(afterReopen).filter((s) => s && s.paneId === "w1:p1").length, 0,
    "nothing of the first pane's sheet was painted after the re-open");
});

/* ---- task-card entry (S1) ------------------------------------------------- */

class FakeText {
  constructor(value) {
    this.nodeType = 3;
    this.nodeValue = value == null ? "" : String(value);
    this.childNodes = [];
    this.parentNode = null;
  }
}

class FakeEl {
  constructor(tag) {
    this.nodeType = 1;
    this.tagName = String(tag).toUpperCase();
    this.childNodes = [];
    this.parentNode = null;
    this._className = "";
    this.attrs = {};
    this.listeners = {};
    this.id = "";
  }
  get className() { return this._className; }
  set className(value) { this._className = String(value); }
  get textContent() { return this.childNodes.map((n) => (n.nodeType === 3 ? n.nodeValue : n.textContent)).join(""); }
  set textContent(value) {
    for (const child of [...this.childNodes]) this.removeChild(child);
    if (value != null && value !== "") this.appendChild(new FakeText(value));
  }
  get classList() {
    const self = this;
    const names = () => self._className.split(/\s+/).filter(Boolean);
    return {
      contains: (name) => names().includes(name),
      add: (...added) => { self._className = [...new Set([...names(), ...added])].join(" "); },
      remove: (...dropped) => { const keep = new Set(names()); dropped.forEach((n) => keep.delete(n)); self._className = [...keep].join(" "); },
      toggle: (name, force) => {
        const on = force === undefined ? !names().includes(name) : !!force;
        if (on) self.classList.add(name); else self.classList.remove(name);
        return on;
      },
    };
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null; }
  removeAttribute(name) { delete this.attrs[name]; }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    const at = this.childNodes.indexOf(child);
    if (at >= 0) this.childNodes.splice(at, 1);
    child.parentNode = null;
    return child;
  }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  click() { for (const fn of this.listeners.click || []) fn({ stopPropagation() {} }); }
  get type() { return this.attrs.type || ""; }
  set type(value) { this.attrs.type = String(value); }
}

function fakeDoc() {
  return {
    createElement: (tag) => new FakeEl(tag),
    createTextNode: (value) => new FakeText(value),
    addEventListener() {},
    activeElement: null,
  };
}

function taskCard(doc, kind, extraAttrs = {}) {
  const card = doc.createElement("div");
  card.className = "tcard";
  card.setAttribute("data-part-kind", kind);
  for (const [k, v] of Object.entries(extraAttrs)) card.setAttribute(k, v);
  const toggle = doc.createElement("button");
  toggle.className = "tcard-toggle";
  card.appendChild(toggle);
  return card;
}

test("S1: decorate adds one >= 44px entry button to task cards only, as the last card child", () => {
  const { SubagentSheet } = require(modulePath);
  const doc = fakeDoc();
  const cards = doc.createElement("div");
  cards.className = "hturn-cards";
  const task = taskCard(doc, "task", { "data-agent-id": "a1b2c3f" });
  const tool = taskCard(doc, "tool");
  const thinking = taskCard(doc, "thinking");
  cards.appendChild(tool);
  cards.appendChild(task);
  cards.appendChild(thinking);
  const count = SubagentSheet.decorate(cards, { document: doc, t: t });
  assert.equal(count, 1);
  const buttons = task.children.filter((n) => n.tagName === "BUTTON" && n.classList.contains("tcard-open"));
  assert.equal(buttons.length, 1);
  assert.equal(buttons[0].type, "button");
  assert.equal(buttons[0].textContent, "Ver subagente");
  assert.equal(task.childNodes.at(-1), buttons[0], "appended, never moved in front of the toggle");
  assert.equal(tool.children.length, 1, "an ordinary tool card is untouched");
  assert.equal(thinking.children.length, 1);
  assert.equal(SubagentSheet.decorate(cards, { document: doc, t: t }), 1, "idempotent: no second button");
  assert.equal(SubagentSheet.decorate(null, { document: doc, t: t }), 0);
});

/* ---- render safety (S4) --------------------------------------------------- */

function fakeView(doc) {
  /* The markup shape of index.html: the head rows directly under the sheet,
   * everything else inside the scrolling body. */
  const view = {};
  const make = (name, tag = "div") => {
    const el = doc.createElement(tag);
    el.id = "subagents-" + name;
    view[name.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = el;
    return el;
  };
  view.backdrop = make("backdrop");
  view.sheet = make("sheet", "section");
  for (const name of ["back", "title", "status", "close"]) view.sheet.appendChild(make(name, name === "close" || name === "back" ? "button" : "div"));
  view.body = make("body");
  view.sheet.appendChild(view.body);
  for (const name of ["message", "retry", "list", "prompt-toggle", "prompt", "steps", "notice"]) {
    view.body.appendChild(make(name, name === "retry" || name === "prompt-toggle" ? "button" : "div"));
  }
  view.report = make("report", "section");
  view.reportText = make("report-text");
  view.report.appendChild(view.reportText);
  view.body.appendChild(view.report);
  return view;
}

function walk(node, visit) {
  visit(node);
  for (const child of node.childNodes || []) walk(child, visit);
}

function sheetTags(view) {
  const tags = [];
  walk(view.sheet, (n) => { if (n.nodeType === 1) tags.push(n.tagName); });
  return tags;
}

test("S4: prompt, steps, report and list rows are textContent only — hostile strings stay text", () => {
  const { SubagentSheet } = require(modulePath);
  const doc = fakeDoc();
  const view = fakeView(doc);
  const payload = detail("finished", {
    prompt: HOSTILE,
    report: `<b>${HOSTILE}</b>`,
    steps: [
      { kind: "thinking", text: HOSTILE, truncated: false },
      { kind: "tool", name: HOSTILE, input: HOSTILE, result: HOSTILE, is_error: true, matched: true, truncated: true },
      { kind: "user", text: HOSTILE, truncated: false },
    ],
  });
  SubagentSheet.render(view, { phase: "ready", paneId: PANE, agentId: "a1b2c3f", status: "finished", payload, label: null, error: null }, { t: t, document: doc });
  const tags = sheetTags(view);
  assert.ok(tags.length > 10, "the sheet painted a tree");
  for (const tag of tags) assert.match(tag, /^(DIV|SPAN|BUTTON|SECTION)$/, `unexpected element <${tag}>`);
  walk(view.sheet, (n) => {
    if (n.nodeType !== 1) return;
    for (const name of Object.keys(n.attrs)) {
      assert.doesNotMatch(name, /^(on|src$|href$|style$)/i, `no executable or loading attribute: ${name}`);
    }
  });
  const text = view.sheet.textContent;
  assert.ok(text.includes(HOSTILE), "the hostile prompt is visible as text");
  assert.ok(text.includes(`<b>${HOSTILE}</b>`), "the report is text too");
  assert.ok(!text.includes("subagents."), "every label came through t()");

  const rows = [
    { agent_id: "b2c3d4e5", description: HOSTILE, status: "running", started_at: "2027-01-01T00:00:00Z" },
  ];
  SubagentSheet.render(view, { phase: "list", paneId: PANE, agentId: null, status: null, payload: null, rows, label: null, error: null }, { t: t, document: doc });
  for (const tag of sheetTags(view)) assert.match(tag, /^(DIV|SPAN|BUTTON|SECTION)$/);
  assert.ok(view.sheet.textContent.includes(HOSTILE));
  assert.equal(view.title.textContent, "Subagentes");
});

test("S4: the module has no HTML sink and never fetches on its own", () => {
  const src = read("subagents.js");
  assert.equal(/innerHTML|outerHTML|insertAdjacentHTML|document\.write|\.html\(/.test(src), false);
  assert.equal(/\bfetch\(/.test(src), false, "reads ride the injected http seam");
});

test("S4: a step's expansion survives a poll re-render and the prompt stays collapsed by default", () => {
  const { SubagentSheet } = require(modulePath);
  const doc = fakeDoc();
  const view = fakeView(doc);
  const first = detail("running");
  const memory = {};
  SubagentSheet.render(view, { phase: "ready", paneId: PANE, agentId: "a1b2c3f", status: "running", payload: first, label: null, error: null }, { t: t, document: doc, memory });
  assert.equal(view.promptToggle.getAttribute("aria-expanded"), "false");
  assert.equal(view.prompt.getAttribute("hidden"), "");
  const toggles = view.steps.children.map((card) => card.children[0]);
  assert.ok(toggles.length === 3);
  assert.equal(toggles[1].getAttribute("aria-expanded"), "false");
  toggles[1].click();
  assert.equal(toggles[1].getAttribute("aria-expanded"), "true");
  SubagentSheet.render(view, { phase: "ready", paneId: PANE, agentId: "a1b2c3f", status: "running", payload: detail("running", { steps: [...first.steps, { kind: "text", text: "nuevo", truncated: false }] }), label: null, error: null }, { t: t, document: doc, memory });
  const again = view.steps.children.map((card) => card.children[0]);
  assert.equal(again.length, 4);
  assert.equal(again[1].getAttribute("aria-expanded"), "true", "the step the operator opened is still open");
  assert.equal(again[0].getAttribute("aria-expanded"), "false");
  assert.equal(again[3].getAttribute("aria-expanded"), "false");
});

/* ---- wiring pins ---------------------------------------------------------- */

test("wiring: /subagents.js is registered before cockpit.js and attachments.js, in the shell, the harness list and the stamp table", () => {
  const html = read("index.html");
  assert.ok(html.includes('<script src="/subagents.js"></script>'), "index.html loads the module");
  assert.ok(html.indexOf('src="/toolcards.js"') < html.indexOf('src="/subagents.js"'), "after toolcards.js");
  assert.ok(html.indexOf('src="/subagents.js"') < html.indexOf('src="/cockpit.js"'), "before its consumer cockpit.js");
  assert.ok(html.indexOf('src="/subagents.js"') < html.indexOf('src="/attachments.js"'), "before /attachments.js");
  // attachments.test.js pins attachments.js immediately before app.js.
  assert.match(html, /<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
  assert.ok(read("sw.js").includes('"/subagents.js"'), "sw.js SHELL_ASSETS precaches it");
  const pwa = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.ok(pwa.includes('"subagents.js"'), "the browser harness serves it");
  const server = fs.readFileSync(path.join(STATIC, "../server.py"), "utf8");
  assert.ok(server.includes("('src=\"/subagents.js\"', 'src=\"/subagents.js?v={v}\"'),"), "server.py stamps it (L55)");
});

test("wiring: cockpit.js decorates task cards, owns the sheet and closes it on a pane change", () => {
  const cockpit = read("cockpit.js");
  const build = cockpit.slice(cockpit.indexOf("function buildHistoryTurn(turn) {"), cockpit.indexOf("function hardenHistoryCard("));
  assert.ok(build.includes("SubagentSheet.decorate("), "every built turn gets its task-card entry buttons");
  assert.ok(build.includes("if (cards) el.appendChild(cards);"), "the P132-43 mount is unchanged");
  assert.ok(!/reader-content/.test(build), "buildHistoryTurn still never mounts into .reader-content");
  const changed = cockpit.slice(cockpit.indexOf("function historyPaneChanged() {"), cockpit.indexOf("function historyFollowPane("));
  assert.ok(changed.indexOf("subagentSheet.paneChanged()") !== -1, "the sheet learns about a pane switch");
  assert.ok(changed.indexOf("subagentSheet.paneChanged()") < changed.indexOf("if (!historyModel) return;"), "even for a pane without a history model");
  assert.match(cockpit, /var api = \{ createCockpit: /, "the single-line api export pin stands");
  assert.ok(cockpit.includes("return global.SubagentSheet.create({"), "the sheet is created through the injected seams");
});

test("wiring: the sheet markup and CSS live in index.html with a 44px floor and no new var(--panel-2", () => {
  const html = read("index.html");
  for (const id of ["subagents-backdrop", "subagents-sheet", "subagents-close", "subagents-prompt-toggle", "subagents-steps", "subagents-report"]) {
    assert.ok(html.includes(`id="${id}"`), `#${id} exists`);
  }
  assert.match(html, /<section id="subagents-sheet" role="dialog" aria-modal="true"[^>]*\binert/);
  assert.match(html, /<div id="subagents-backdrop" aria-hidden="true"><\/div>/);
  assert.match(html, /#subagents-close, #subagents-prompt-toggle \{[^}]*min-height:\s*44px/s, "close and prompt toggle are >= 44px");
  assert.match(html, /#subagents-sheet \.ss-row \{[^}]*min-height:\s*44px/s, "a list row is >= 44px");
  assert.match(html, /#subagents-sheet \.ss-toggle \{[^}]*min-height:\s*44px/s, "a step toggle is >= 44px");
  assert.equal((html.match(/var\(--panel-2\b[^)]*\)/g) || []).length, 9, "static-css-pins owns exactly 9 usages");
  assert.ok(html.includes("#conversation .turn.has-rendered > span:not(.who) { display: none; }"), "direct-child rule untouched");
});

test("i18n: both locales carry the same subagents.* keys", () => {
  const es = require(path.join(STATIC, "i18n/es.js"));
  const en = require(path.join(STATIC, "i18n/en.js"));
  for (const key of I18N_KEYS) {
    assert.equal(typeof es[key], "string", `es ${key}`);
    assert.equal(typeof en[key], "string", `en ${key}`);
  }
  const esKeys = Object.keys(es).filter((k) => k.startsWith("subagents."));
  const enKeys = Object.keys(en).filter((k) => k.startsWith("subagents."));
  assert.deepEqual(esKeys.sort(), enKeys.sort(), "no locale drifts");
  assert.deepEqual(esKeys.sort(), [...I18N_KEYS].sort(), "the pinned keys are exactly the shipped keys");
  assert.ok(en["subagents.steps_truncated"].includes("{n}") && es["subagents.steps_truncated"].includes("{n}"));
});
