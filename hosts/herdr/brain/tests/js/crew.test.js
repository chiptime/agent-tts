"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const STATIC = path.resolve(__dirname, "../../src/herdr_brain/static");
const CrewUI = require(path.join(STATIC, "crew.js"));
const esDict = require(path.join(STATIC, "i18n/es.js"));
const enDict = require(path.join(STATIC, "i18n/en.js"));

/* ---- minimal fake DOM for pure unit testing ---- */

class FakeNode {
  constructor(tag, ns) {
    this.tagName = String(tag).toUpperCase();
    this.ns = ns || null;
    this.attrs = Object.create(null);
    this.children = [];
    this.listeners = Object.create(null);
    this.hidden = false;
    this.disabled = false;
    this._text = "";
  }
  get firstChild() {
    return this.children.length ? this.children[0] : null;
  }
  get textContent() {
    if (this.children.length === 0) return this._text;
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  set textContent(val) {
    this._text = String(val == null ? "" : val);
    this.children = [];
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
  }
  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
  }
  appendChild(child) {
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const idx = this.children.indexOf(child);
    if (idx !== -1) this.children.splice(idx, 1);
    return child;
  }
  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }
  click() {
    for (const fn of this.listeners.click || []) fn();
  }
  findAll(pred, out = []) {
    if (pred(this)) out.push(this);
    for (const c of this.children) c.findAll(pred, out);
    return out;
  }
  findOne(pred) {
    return this.findAll(pred)[0] || null;
  }
}

function makeFakeDoc() {
  const root = new FakeNode("div");
  root.setAttribute("id", "crew-box");
  return {
    root,
    createElement: (tag) => new FakeNode(tag),
    createElementNS: (ns, tag) => new FakeNode(tag, ns),
    getElementById: (id) => (id === "crew-box" ? root : null),
  };
}

function translateFrom(dict) {
  return (key) => (Object.prototype.hasOwnProperty.call(dict, key) ? dict[key] : key);
}

function jsonResp(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  };
}

/* ---- pure helper tests ---- */

test("RING_DASH maps fresh/unreachable/pending to distinct dash patterns", () => {
  assert.equal(CrewUI.RING_DASH.fresh, "");
  assert.equal(CrewUI.RING_DASH.unreachable, "4 3");
  assert.equal(CrewUI.RING_DASH.pending, "1.5 2.5");
  assert.equal(CrewUI.normalizeState("fresh"), "fresh");
  assert.equal(CrewUI.normalizeState("unreachable"), "unreachable");
  assert.equal(CrewUI.normalizeState("pending"), "pending");
  assert.equal(CrewUI.normalizeState("bogus"), "pending");
  assert.equal(CrewUI.normalizeState(null), "pending");
});

test("formatSweepAge uses server seconds only and rejects invalid values", () => {
  assert.equal(CrewUI.formatSweepAge(0), "0");
  assert.equal(CrewUI.formatSweepAge(12.4), "12");
  assert.equal(CrewUI.formatSweepAge(12.6), "13");
  assert.equal(CrewUI.formatSweepAge(-5), "0");
  assert.equal(CrewUI.formatSweepAge(null), null);
  assert.equal(CrewUI.formatSweepAge(undefined), null);
  assert.equal(CrewUI.formatSweepAge(NaN), null);
  assert.equal(CrewUI.formatSweepAge(Infinity), null);
  assert.equal(CrewUI.formatSweepAge("12"), null);
});

test("validateCensus allowlists keys and preserves unreachable peers", () => {
  const clean = CrewUI.validateCensus({
    self_name: "bluefin",
    role: "lead",
    reason: null,
    peers: [
      {
        name: "minibuch",
        state: "unreachable",
        sweep_age_s: 42.2,
        added_at: "2026-12-01T10:00:00Z",
        pane_count: 0,
        secret_hash: "MUST_NOT_LEAK",
        url: "https://internal",
      },
      {
        name: "atlas",
        state: "fresh",
        sweep_age_s: 3.1,
        added_at: "2026-12-02T11:00:00Z",
        pane_count: 4,
      },
    ],
  });
  assert.equal(clean.self_name, "bluefin");
  assert.equal(clean.role, "lead");
  assert.equal(clean.peers.length, 2);
  assert.deepEqual(Object.keys(clean.peers[0]).sort(), [
    "added_at",
    "name",
    "pane_count",
    "state",
    "sweep_age_s",
  ]);
  assert.equal(clean.peers[0].state, "unreachable");
  assert.equal(clean.peers[0].sweep_age_s, 42.2);
  assert.equal(CrewUI.validateCensus(null), null);
  assert.equal(CrewUI.validateCensus({}), null);
});

test("es/en dictionaries define identical crew.* keys", () => {
  const esKeys = Object.keys(esDict).filter((k) => k.startsWith("crew.")).sort();
  const enKeys = Object.keys(enDict).filter((k) => k.startsWith("crew.")).sort();
  assert.ok(esKeys.length >= 15);
  assert.deepEqual(esKeys, enKeys);
});

/* ---- createCrewUI behavior tests ---- */

test("zero fetches at construction; fetches only when opened (S5)", async () => {
  const doc = makeFakeDoc();
  let calls = 0;
  const ui = CrewUI.createCrewUI({
    doc,
    t: translateFrom(esDict),
    request: (url) => {
      calls += 1;
      assert.equal(url, "/crew/status");
      return Promise.resolve(jsonResp({ self_name: "host-a", role: "solo", reason: null, peers: [] }));
    },
  });
  assert.equal(calls, 0);
  const toggle = doc.root.findOne((n) => n.getAttribute("class") === "crew-toggle");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");

  await ui.open();
  assert.equal(calls, 1);
  const toggleAfter = doc.root.findOne((n) => n.getAttribute("class") === "crew-toggle");
  assert.equal(toggleAfter.getAttribute("aria-expanded"), "true");
  assert.match(doc.root.textContent, /Solo/i);
});

test("renders SVG rings with dash patterns, status words, sweep_age_s, and keeps unreachable peers (S1-S3)", async () => {
  const doc = makeFakeDoc();
  const ui = CrewUI.createCrewUI({
    doc,
    t: translateFrom(esDict),
    request: () =>
      Promise.resolve(
        jsonResp({
          self_name: "bluefin",
          role: "lead",
          reason: null,
          peers: [
            { name: "alpha", state: "fresh", sweep_age_s: 5, added_at: "2026-12-01T10:00:00Z", pane_count: 2 },
            { name: "bravo", state: "unreachable", sweep_age_s: 87, added_at: "2026-12-02T10:00:00Z", pane_count: 0 },
            { name: "charlie", state: "pending", sweep_age_s: null, added_at: "2026-12-03T10:00:00Z", pane_count: 0 },
          ],
        })
      ),
  });
  await ui.open();

  const rows = doc.root.findAll((n) =>
    (n.getAttribute("class") || "").split(/\s+/).includes("crew-peer")
  );
  assert.equal(rows.length, 3);
  const circles = doc.root.findAll((n) => n.tagName === "CIRCLE");
  assert.deepEqual(
    circles.map((c) => c.getAttribute("stroke-dasharray")),
    ["", "4 3", "1.5 2.5"]
  );
  assert.deepEqual(
    circles.map((c) => c.getAttribute("stroke")),
    ["currentColor", "currentColor", "currentColor"]
  );
  const bravoText = rows[1].textContent;
  assert.match(bravoText, /bravo/);
  assert.match(bravoText, /sin respuesta desde 87s/);
  assert.match(bravoText, /2026-12-02/);
});

test("unknown/corrupt roster and network error show honest non-spinning states (S4)", async () => {
  const doc = makeFakeDoc();
  let mode = "unknown";
  const ui = CrewUI.createCrewUI({
    doc,
    t: translateFrom(esDict),
    request: () => {
      if (mode === "unknown") {
        return Promise.resolve(
          jsonResp({
            self_name: "bluefin",
            role: "unknown",
            reason: "crew roster is unreadable or corrupt",
            peers: [],
          })
        );
      }
      return Promise.reject(new Error("offline"));
    },
  });
  await ui.open();
  assert.equal(ui.state().loading, false);
  assert.match(doc.root.textContent, /crew roster is unreadable or corrupt/);

  mode = "error";
  await ui.refresh();
  assert.equal(ui.state().loading, false);
  assert.equal(ui.state().failed, true);
  assert.match(doc.root.textContent, /Sin actualizar/);
});

test("stale async response cannot clobber newer response (epoch guard)", async () => {
  const doc = makeFakeDoc();
  const resolvers = [];
  const ui = CrewUI.createCrewUI({
    doc,
    t: translateFrom(esDict),
    request: () =>
      new Promise((resolve) => {
        resolvers.push(resolve);
      }),
  });
  const first = ui.open();
  const second = ui.refresh();

  resolvers[1](jsonResp({ self_name: "new-self", role: "solo", reason: null, peers: [] }));
  await second;
  resolvers[0](jsonResp({ self_name: "old-self", role: "solo", reason: null, peers: [] }));
  await first;

  assert.equal(ui.state().payload.self_name, "new-self");
  assert.match(doc.root.textContent, /new-self/);
  assert.doesNotMatch(doc.root.textContent, /old-self/);
});
