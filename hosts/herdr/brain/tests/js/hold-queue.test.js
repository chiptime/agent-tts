/* P132-19 — the composer's local Held queue (static/hold-queue.js).
 *
 * The pure half (the sessionStorage store keyed
 * `herdr:hold-queue:v1:<pane-id>`, cap 3 items / 8000 chars each, the
 * pairing-wipe hook and the strip's collapse model) is tested as plain
 * functions over an injectable storage. The strip controller runs
 * against a fake surface (a text-node-only document whose `innerHTML`
 * setter THROWS), so every S1/S4/S5 rule is observable without a
 * browser: a staged row paints as text, the ≥2 collapse rule, the
 * actions' deliver/restore seams, and that a refused delivery keeps
 * the row. Structural pins keep the module inside the page's invariants
 * (no HTML sink, no network, registration in the shell/stamp/harness,
 * the 44px / 3-line-clamp CSS, the composer wiring, the untouched
 * `var(--panel-2` count). */

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");
const readUp = (rel) => fs.readFileSync(path.join(__dirname, "../..", rel), "utf8");
const HoldQueue = require(path.join(STATIC, "hold-queue.js"));
const Pairing = require(path.join(STATIC, "pairing.js"));

/* ---- fake surface ------------------------------------------------------ */

function makeStorage() {
  const items = {};
  return {
    items,
    get length() { return Object.keys(items).length; },
    key: (i) => Object.keys(items)[i] ?? null,
    getItem: (k) => (k in items ? items[k] : null),
    setItem: (k, v) => { items[k] = String(v); },
    removeItem: (k) => { delete items[k]; },
    clear: () => { for (const k of Object.keys(items)) delete items[k]; },
  };
}

function throwingStorage() {
  const boom = () => { throw new Error("QuotaExceededError / Safari private"); };
  return { getItem: boom, setItem: boom, removeItem: boom, key: boom, length: 2, clear: boom };
}

/* A text-node-only element: setting `innerHTML` throws, so any HTML sink
 * in the controller fails the test that exercises it. */
function fakeElement(doc, tag) {
  const el = {
    tagName: String(tag).toUpperCase(), ownerDocument: doc, children: [], parentNode: null,
    style: {}, attributes: {}, listeners: {}, _classes: new Set(), _text: "", disabled: false,
    get className() { return [...this._classes].join(" "); },
    set className(value) { this._classes = new Set(String(value).split(/\s+/).filter(Boolean)); },
    get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); },
    set textContent(value) { this._text = String(value); this.children = []; },
    set innerHTML(_) { throw new Error("innerHTML is forbidden in the hold strip"); },
    get firstChild() { return this.children[0] || null; },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    removeChild(child) {
      const at = this.children.indexOf(child);
      if (at >= 0) this.children.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
    dispatchEvent(event) {
      event.target = event.target || this;
      (this.listeners[event.type] || []).slice().forEach((fn) => fn(event));
      return true;
    },
    click() { return this.dispatchEvent({ type: "click" }); },
  };
  el.classList = {
    add: (name) => { el._classes.add(name); },
    remove: (name) => { el._classes.delete(name); },
    contains: (name) => el._classes.has(name),
    toggle: (name, force) => {
      const on = force === undefined ? !el._classes.has(name) : !!force;
      if (on) el._classes.add(name); else el._classes.delete(name);
      return on;
    },
  };
  return el;
}

function fakeDocument() {
  const doc = { activeElement: null };
  doc.createElement = (tag) => fakeElement(doc, tag);
  return doc;
}

const KEY = (pane) => "herdr:hold-queue:v1:" + pane;
const noDoc = () => ({ getElementById: () => null });
const t = (key, vars) => key + (vars ? "(" + JSON.stringify(vars) + ")" : "");

/* A controller over the fake surface. `deliveries` records every
 * deliver(item, steer, done) call so a test settles it by hand. */
function rig(options = {}) {
  const doc = fakeDocument();
  const strip = fakeElement(doc, "div");
  strip.classList.add("hidden");
  const holdBtn = fakeElement(doc, "button");
  const storage = options.storage || makeStorage();
  const deliveries = [];
  const toasts = [];
  const repaints = [];
  let restored = [];
  let pane = options.pane === undefined ? "w1:p2" : options.pane;
  const ui = HoldQueue.createHoldQueue({
    doc, strip, holdBtn, storage, t,
    toast: (text, ms) => toasts.push({ text, ms }),
    getPane: () => pane,
    deliver: (item, steer, done) => deliveries.push({ item, steer, done }),
    restore: (item) => { restored.push(item.text); return options.restoreOk === undefined ? true : options.restoreOk; },
    onRepaint: () => { repaints.push(strip.children.length); },
  });
  if (pane) ui.setPane(pane);
  ui.setWorking(true);
  return {
    ui, doc, strip, holdBtn, storage, deliveries, toasts, repaints,
    restored: () => { const out = restored; restored = []; return out; },
    rows: () => strip.children.filter((c) => c.classList.contains("hold-row")),
    toggle: () => strip.children.find((c) => c.classList.contains("hold-toggle")) || null,
    button: (row, cls) => row.children.find((c) => c.classList.contains("hold-actions"))
      .children.find((c) => c.classList.contains(cls)),
    switchPane(next) { pane = next; ui.setPane(next); },
  };
}

/* ---- the pure store (S5, S6) ------------------------------------------ */

test("the store is keyed per pane with the documented limits", () => {
  assert.equal(HoldQueue.MAX_ITEMS, 3);
  assert.equal(HoldQueue.MAX_CHARS, 8000);
  assert.equal(HoldQueue.STORAGE_PREFIX, "herdr:hold-queue:v1:");
  assert.equal(HoldQueue.keyFor("w1:p2"), "herdr:hold-queue:v1:w1:p2");
  assert.equal(HoldQueue.keyFor("w1:p2"), KEY("w1:p2"));
});

test("normalizeText trims the edges, keeps inner line breaks, empties blank text", () => {
  assert.equal(HoldQueue.normalizeText("  hola  "), "hola");
  assert.equal(HoldQueue.normalizeText("linea uno\nlinea dos\n"), "linea uno\nlinea dos");
  assert.equal(HoldQueue.normalizeText("   \n\t "), "");
  assert.equal(HoldQueue.normalizeText(null), "");
  assert.equal(HoldQueue.normalizeText(undefined), "");
});

test("add stages up to three items in order and persists them under the pane key", () => {
  const storage = makeStorage();
  const first = HoldQueue.add("w1:p2", "uno", storage);
  assert.equal(first.ok, true);
  assert.equal(first.item.text, "uno");
  assert.equal(typeof first.item.id, "string");
  assert.ok(first.item.id.length >= 6);
  assert.equal(typeof first.item.at, "number");
  const second = HoldQueue.add("w1:p2", "dos", storage);
  const third = HoldQueue.add("w1:p2", "tres", storage);
  assert.deepEqual(HoldQueue.load("w1:p2", storage).map((i) => i.text), ["uno", "dos", "tres"]);
  assert.equal(second.items.length, 2);
  assert.equal(third.items.length, 3);
  assert.deepEqual(JSON.parse(storage.getItem(KEY("w1:p2"))).map((i) => i.text), ["uno", "dos", "tres"]);
  /* Another pane is another queue. */
  HoldQueue.add("w1:p3", "otro", storage);
  assert.deepEqual(HoldQueue.load("w1:p3", storage).map((i) => i.text), ["otro"]);
  assert.equal(HoldQueue.load("w1:p2", storage).length, 3);
  /* Ids are unique inside a pane. */
  const ids = HoldQueue.load("w1:p2", storage).map((i) => i.id);
  assert.equal(new Set(ids).size, 3);
});

test("S5: the fourth item is refused with reason full and nothing changes", () => {
  const storage = makeStorage();
  HoldQueue.add("w1:p2", "uno", storage);
  HoldQueue.add("w1:p2", "dos", storage);
  HoldQueue.add("w1:p2", "tres", storage);
  const before = storage.getItem(KEY("w1:p2"));
  const fourth = HoldQueue.add("w1:p2", "cuatro", storage);
  assert.deepEqual({ ok: fourth.ok, reason: fourth.reason }, { ok: false, reason: "full" });
  assert.equal(fourth.items.length, 3);
  assert.equal(storage.getItem(KEY("w1:p2")), before, "the stored queue is byte-identical");
});

test("S5: an item over 8000 chars is refused with reason too_long; 8000 exactly passes", () => {
  const storage = makeStorage();
  const edge = HoldQueue.add("w1:p2", "x".repeat(8000), storage);
  assert.equal(edge.ok, true);
  assert.equal(edge.item.text.length, 8000);
  const over = HoldQueue.add("w1:p2", "y".repeat(8001), storage);
  assert.deepEqual({ ok: over.ok, reason: over.reason }, { ok: false, reason: "too_long" });
  assert.equal(HoldQueue.load("w1:p2", storage).length, 1);
  /* The limit is measured on the NORMALIZED text: edge spaces never count. */
  const padded = HoldQueue.add("w1:p3", "  " + "z".repeat(8000) + "  ", storage);
  assert.equal(padded.ok, true);
  assert.equal(padded.item.text.length, 8000);
});

test("add refuses blank text with reason empty and writes nothing", () => {
  const storage = makeStorage();
  for (const blank of ["", "   ", "\n\n", null]) {
    const result = HoldQueue.add("w1:p2", blank, storage);
    assert.deepEqual({ ok: result.ok, reason: result.reason }, { ok: false, reason: "empty" });
  }
  assert.equal(storage.getItem(KEY("w1:p2")), null);
});

test("validate names the first broken rule: empty, then too_long, then full", () => {
  const three = [{ id: "a", text: "1", at: 1 }, { id: "b", text: "2", at: 2 }, { id: "c", text: "3", at: 3 }];
  assert.equal(HoldQueue.validate([], "ok"), null);
  assert.deepEqual(HoldQueue.validate([], "  "), { reason: "empty" });
  assert.deepEqual(HoldQueue.validate([], "x".repeat(8001)), { reason: "too_long" });
  assert.deepEqual(HoldQueue.validate(three, "ok"), { reason: "full" });
  /* too_long wins over full: the honest message names the text first. */
  assert.deepEqual(HoldQueue.validate(three, "x".repeat(8001)), { reason: "too_long" });
});

test("load answers [] for an unknown pane and never throws on a corrupt value", () => {
  const storage = makeStorage();
  assert.deepEqual(HoldQueue.load("w1:p2", storage), []);
  storage.setItem(KEY("w1:p2"), "{not json");
  assert.deepEqual(HoldQueue.load("w1:p2", storage), []);
  storage.setItem(KEY("w1:p2"), JSON.stringify({ nope: true }));
  assert.deepEqual(HoldQueue.load("w1:p2", storage), []);
  storage.setItem(KEY("w1:p2"), JSON.stringify(["string", 42, null]));
  assert.deepEqual(HoldQueue.load("w1:p2", storage), []);
  assert.deepEqual(HoldQueue.load(null, storage), []);
});

test("load sanitizes a hostile store: cap 3, cap 8000, drop blanks, keep order", () => {
  const storage = makeStorage();
  storage.setItem(KEY("w1:p2"), JSON.stringify([
    { id: "keep-1", text: "uno", at: 1 },
    { id: "blank", text: "   ", at: 2 },
    { id: "huge", text: "x".repeat(9000), at: 3 },
    { id: "keep-2", text: "dos", at: 4 },
    { id: "keep-3", text: "tres", at: 5 },
    { id: "fifth", text: "cinco", at: 6 },
  ]));
  const items = HoldQueue.load("w1:p2", storage);
  assert.deepEqual(items.map((i) => i.id), ["keep-1", "keep-2", "keep-3"]);
  assert.ok(items.every((i) => typeof i.text === "string" && i.text.length <= 8000));
  /* A row without an id gets one, so remove() always has a handle. */
  storage.setItem(KEY("w1:p3"), JSON.stringify([{ text: "sin id" }]));
  const fixed = HoldQueue.load("w1:p3", storage);
  assert.equal(fixed.length, 1);
  assert.equal(typeof fixed[0].id, "string");
  assert.ok(fixed[0].id.length > 0);
  assert.equal(typeof fixed[0].at, "number");
});

test("remove takes exactly one item out and reports it", () => {
  const storage = makeStorage();
  const a = HoldQueue.add("w1:p2", "uno", storage).item;
  const b = HoldQueue.add("w1:p2", "dos", storage).item;
  const result = HoldQueue.remove("w1:p2", a.id, storage);
  assert.equal(result.ok, true);
  assert.deepEqual(result.removed, a);
  assert.deepEqual(HoldQueue.load("w1:p2", storage), [b]);
  const missing = HoldQueue.remove("w1:p2", a.id, storage);
  assert.equal(missing.ok, false);
  assert.equal(missing.removed, null);
  assert.deepEqual(HoldQueue.load("w1:p2", storage), [b]);
  /* An emptied queue leaves no key behind. */
  HoldQueue.remove("w1:p2", b.id, storage);
  assert.equal(storage.getItem(KEY("w1:p2")), null);
});

test("S6: clearAll removes every herdr:hold-queue:v1:* key and nothing else", () => {
  const storage = makeStorage();
  HoldQueue.add("w1:p1", "a", storage);
  HoldQueue.add("w2:p2", "b", storage);
  HoldQueue.add("w3:p3", "c", storage);
  storage.setItem("herdr_brain_device_token", "tok");
  storage.setItem("herdr:diff-comments:v1:w1:p1", "[]");
  storage.setItem("other:key", "kept");
  assert.deepEqual(HoldQueue.clearAll(storage), { ok: true, removed: 3 });
  assert.deepEqual(
    Object.keys(storage.items).sort(),
    ["herdr:diff-comments:v1:w1:p1", "herdr_brain_device_token", "other:key"],
  );
  assert.deepEqual(HoldQueue.clearAll(storage), { ok: true, removed: 0 });
});

test("a refused storage never throws: add/load/clearAll answer honestly", () => {
  const storage = throwingStorage();
  const result = HoldQueue.add("w1:p2", "uno", storage);
  assert.equal(result.ok, false);
  assert.equal(result.reason, "storage");
  assert.deepEqual(result.items, []);
  assert.deepEqual(HoldQueue.load("w1:p2", storage), []);
  assert.deepEqual(HoldQueue.remove("w1:p2", "x", storage).ok, false);
  assert.deepEqual(HoldQueue.clearAll(storage), { ok: false, removed: 0 });
  /* Without an injected store the module falls back to the page's own
   * sessionStorage (Node 26 exposes one) — never a throw, never a lie. */
  assert.deepEqual(HoldQueue.load("w1:none", null), []);
  assert.equal(HoldQueue.save("w1:none", [], null), true);
});

test("save round-trips and drops the key when the last item goes", () => {
  const storage = makeStorage();
  const items = [{ id: "q1", text: "hola", at: 7 }];
  assert.equal(HoldQueue.save("w1:p2", items, storage), true);
  assert.deepEqual(HoldQueue.load("w1:p2", storage), items);
  assert.equal(HoldQueue.save("w1:p2", [], storage), true);
  assert.equal(storage.getItem(KEY("w1:p2")), null);
  assert.equal(HoldQueue.save("w1:p2", items, throwingStorage()), false);
});

/* ---- stripModel: the collapse rule (S1) -------------------------------- */

test("stripModel: one item shows as is; two or more collapse to the top row", () => {
  const one = [{ id: "a", text: "uno", at: 1 }];
  assert.deepEqual(HoldQueue.stripModel(one, false), {
    rows: one, count: 1, collapsed: false, showAll: false,
  });
  const two = one.concat([{ id: "b", text: "dos", at: 2 }]);
  assert.deepEqual(HoldQueue.stripModel(two, false), {
    rows: [two[0]], count: 2, collapsed: true, showAll: true,
  });
  const three = two.concat([{ id: "c", text: "tres", at: 3 }]);
  assert.deepEqual(HoldQueue.stripModel(three, false), {
    rows: [three[0]], count: 3, collapsed: true, showAll: true,
  });
  /* Expanded: every row, still offering the toggle. */
  assert.deepEqual(HoldQueue.stripModel(three, true), {
    rows: three, count: 3, collapsed: false, showAll: true,
  });
  assert.deepEqual(HoldQueue.stripModel([], true), { rows: [], count: 0, collapsed: false, showAll: false });
  assert.deepEqual(HoldQueue.stripModel(null, false), { rows: [], count: 0, collapsed: false, showAll: false });
});

/* ---- the pairing wipe (S6) --------------------------------------------- */

test("S6: the pairing wipe and the self-revoke clear the hold queues", async () => {
  const real = globalThis.HoldQueue;
  const realSession = globalThis.sessionStorage;
  globalThis.HoldQueue = HoldQueue;
  try {
    const sessionStore = makeStorage();
    globalThis.sessionStorage = sessionStore;
    const storage = makeStorage();
    storage.items["herdr_brain_device_token"] = "tok-1";
    storage.items["herdr_brain_purge_pending"] = "1";
    HoldQueue.add("w1:p1", "uno", sessionStore);
    HoldQueue.add("w2:p2", "dos", sessionStore);
    assert.equal(HoldQueue.load("w1:p1", sessionStore).length, 1);
    const ui = Pairing.createPairingUI({
      storage, doc: noDoc(), openSettings: () => {}, onPaired: () => {}, onRevoked: () => {},
    });
    assert.equal(await ui.runPurge(), true, "runPurge resolves");
    assert.equal(HoldQueue.load("w1:p1", sessionStore).length, 0);
    assert.equal(HoldQueue.load("w2:p2", sessionStore).length, 0);
    assert.equal(storage.items["herdr_brain_device_token"], undefined);

    /* The injected seam is called exactly once per purge. */
    let calls = 0;
    const ui2 = Pairing.createPairingUI({
      storage: makeStorage(), doc: noDoc(), openSettings: () => {}, onPaired: () => {},
      clearHoldQueue: () => { calls += 1; },
    });
    await ui2.runPurge();
    assert.equal(calls, 1);

    /* The self-revoke path (our own token dies) wipes the queues too —
     * first through the DEFAULT hook (the page's sessionStorage). */
    const storage3 = makeStorage();
    storage3.items["herdr_brain_device_token"] = "tok-1";
    HoldQueue.add("w1:p1", "uno", sessionStore);
    assert.equal(HoldQueue.load("w1:p1", sessionStore).length, 1);
    const ui3 = Pairing.createPairingUI({
      request: async () => ({ ok: true, status: 200, json: async () => ({ enforced: false, current: null, devices: [] }) }),
      storage: storage3, doc: noDoc(), openSettings: () => {}, onPaired: () => {},
    });
    assert.equal(await ui3.revoke("móvil"), true);
    assert.equal(HoldQueue.load("w1:p1", sessionStore).length, 0, "the default hook cleared the store");
    /* Then through the injected spy: exactly once per self-revoke. */
    const storage4 = makeStorage();
    storage4.items["herdr_brain_device_token"] = "tok-1";
    let revokeCalls = 0;
    const ui4 = Pairing.createPairingUI({
      request: async () => ({ ok: true, status: 200, json: async () => ({ enforced: false, current: null, devices: [] }) }),
      storage: storage4, doc: noDoc(), openSettings: () => {}, onPaired: () => {},
      clearHoldQueue: () => { revokeCalls += 1; },
    });
    assert.equal(await ui4.revoke("móvil"), true);
    assert.equal(revokeCalls, 1);
  } finally {
    globalThis.HoldQueue = real;
    if (realSession === undefined) delete globalThis.sessionStorage;
    else globalThis.sessionStorage = realSession;
  }
});

/* ---- the strip controller (S1, S4) ------------------------------------- */

test("S1: stage paints a row as text and hides nothing else; the strip shows", () => {
  const r = rig();
  assert.equal(r.strip.classList.contains("hidden"), true, "empty queue: strip hidden");
  assert.equal(r.holdBtn.classList.contains("hidden"), false, "working pane: Retener offered");
  const result = r.ui.stage("  corre los tests  ");
  assert.equal(result.ok, true);
  assert.equal(result.item.text, "corre los tests");
  assert.equal(r.strip.classList.contains("hidden"), false);
  assert.equal(r.rows().length, 1);
  const row = r.rows()[0];
  assert.equal(row.getAttribute("data-id"), result.item.id);
  assert.equal(row.children[0].textContent, "corre los tests");
  assert.equal(row.children[0].classList.contains("hold-text"), true);
  /* The three actions exist, every one a type=button (the strip lives in a form). */
  const actions = row.children[1].children;
  assert.deepEqual(actions.map((b) => b.classList.contains("hold-send") ? "send"
    : b.classList.contains("hold-steer") ? "steer" : "cancel"), ["send", "steer", "cancel"]);
  actions.forEach((b) => assert.equal(b.getAttribute("type"), "button"));
  assert.equal(actions[0].textContent, "hold.send_now");
  assert.equal(actions[1].textContent, "hold.steer");
  assert.equal(actions[2].textContent, "hold.cancel");
  assert.equal(r.toggle(), null, "one row: no toggle");
  assert.deepEqual(HoldQueue.load("w1:p2", r.storage).map((i) => i.text), ["corre los tests"]);
});

test("S1: with two or more rows only the top row shows plus «Ver todas (N)»; the toggle expands", () => {
  const r = rig();
  r.ui.stage("uno");
  r.ui.stage("dos");
  r.ui.stage("tres");
  assert.equal(r.rows().length, 1, "collapsed: only the top row");
  assert.equal(r.rows()[0].children[0].textContent, "uno");
  const toggle = r.toggle();
  assert.ok(toggle, "the expander exists");
  assert.equal(toggle.getAttribute("type"), "button");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  assert.equal(toggle.textContent, 'hold.show_all({"n":3})');
  toggle.click();
  assert.equal(r.rows().length, 3, "expanded: every row");
  assert.deepEqual(r.rows().map((row) => row.children[0].textContent), ["uno", "dos", "tres"]);
  assert.equal(r.toggle().getAttribute("aria-expanded"), "true");
  assert.equal(r.toggle().textContent, "hold.show_less");
  r.toggle().click();
  assert.equal(r.rows().length, 1, "collapsed again");
});

test("S1: a row's text is never markup — the fake innerHTML throws on use", () => {
  const r = rig();
  const hostile = '<img src=x onerror=alert(1)><script>alert(2)</script>';
  assert.equal(r.ui.stage(hostile).ok, true);
  assert.equal(r.rows()[0].children[0].textContent, hostile);
});

test("S5: stage refuses a 4th item and an over-long one with an honest toast, keeping the queue", () => {
  const r = rig();
  r.ui.stage("uno");
  r.ui.stage("dos");
  r.ui.stage("tres");
  const fourth = r.ui.stage("cuatro");
  assert.deepEqual({ ok: fourth.ok, reason: fourth.reason }, { ok: false, reason: "full" });
  assert.equal(r.toasts.length, 1);
  assert.equal(r.toasts[0].text, "hold.full");
  assert.equal(HoldQueue.load("w1:p2", r.storage).length, 3);
  const over = r.ui.stage("x".repeat(8001));
  assert.deepEqual({ ok: over.ok, reason: over.reason }, { ok: false, reason: "too_long" });
  assert.equal(r.toasts[1].text, "hold.too_long");
  assert.equal(r.toasts[1].ms >= 3000, true, "the message stays readable");
  const blank = r.ui.stage("   ");
  assert.deepEqual({ ok: blank.ok, reason: blank.reason }, { ok: false, reason: "empty" });
  assert.equal(r.toasts.length, 2, "a blank draft is a no-op, not a scolding");
});

test("S5: a refused storage says so instead of pretending the item was held", () => {
  const r = rig({ storage: throwingStorage() });
  const result = r.ui.stage("uno");
  assert.equal(result.ok, false);
  assert.equal(result.reason, "storage");
  assert.equal(r.toasts[0].text, "hold.storage_fail");
  assert.equal(r.strip.classList.contains("hidden"), true);
});

test("S2/S3: «Enviar ahora» and «Steer» hand the row to deliver with the right steer flag", () => {
  const r = rig();
  r.ui.stage("uno");
  r.ui.stage("dos");
  r.toggle().click();
  const rows = r.rows();
  r.button(rows[1], "hold-send").click();
  /* One delivery at a time: a tap while one is in flight never reaches
   * the send (app.js would refuse it — replySend is disabled — and a
   * "kept" toast would lie about a tap that was simply ignored). The
   * busy row's own actions are disabled; another row's tap is ignored. */
  assert.equal(r.button(rows[1], "hold-send").disabled, true, "the busy row's actions are disabled");
  r.button(r.rows()[0], "hold-steer").click();
  assert.equal(r.deliveries.length, 1);
  r.deliveries[0].done({ ok: true, status: 200 });
  /* "dos" left; "uno" is still held, usable, and delivers as a Steer. */
  assert.equal(r.button(r.rows()[0], "hold-steer").disabled, false, "a fresh paint is not busy");
  r.button(r.rows()[0], "hold-steer").click();
  assert.deepEqual(
    r.deliveries.map((d) => ({ text: d.item.text, steer: d.steer })),
    [{ text: "dos", steer: false }, { text: "uno", steer: true }],
  );
  assert.equal(r.rows().length, 1, "uno stays until its delivery settles");
});

test("S2/S3: the row leaves ONLY when the delivery settles ok; a failure keeps it", () => {
  const r = rig();
  r.ui.stage("uno");
  r.ui.stage("dos");
  r.toggle().click();
  r.button(r.rows()[0], "hold-send").click();
  r.deliveries[0].done({ ok: false, status: 422, detail: "not steerable" });
  assert.equal(r.rows().length, 2, "refused: kept");
  assert.deepEqual(HoldQueue.load("w1:p2", r.storage).map((i) => i.text), ["uno", "dos"]);
  /* The row is usable again: a second tap delivers the same item. */
  r.button(r.rows()[0], "hold-send").click();
  assert.equal(r.deliveries[1].item.id, r.deliveries[0].item.id);
  r.deliveries[1].done({ ok: true, status: 200 });
  assert.equal(r.rows().length, 1);
  assert.deepEqual(HoldQueue.load("w1:p2", r.storage).map((i) => i.text), ["dos"]);
  assert.equal(r.toasts.length, 0, "the deliver seam owns the failure toast");
});

test("S2: a pane switch while the POST is in flight still removes the row from its OWN pane", () => {
  const r = rig();
  r.ui.stage("de p2");
  r.button(r.rows()[0], "hold-send").click();
  assert.equal(r.deliveries.length, 1);
  /* The operator moves to another pane before the answer lands. */
  r.switchPane("w1:p3");
  assert.equal(r.rows().length, 0, "p3 shows nothing of p2");
  r.deliveries[0].done({ ok: true, status: 200 });
  assert.equal(HoldQueue.load("w1:p2", r.storage).length, 0, "the sent row left p2's queue")
  assert.equal(r.rows().length, 0, "and p3 is untouched");
  r.switchPane("w1:p2");
  assert.equal(r.rows().length, 0, "back on p2: the sent row is gone");
});

test("S4: «Cancelar» restores the text and removes the row; a refused restore keeps it", () => {
  const r = rig();
  r.ui.stage("uno");
  r.ui.stage("dos");
  r.toggle().click();
  r.button(r.rows()[0], "hold-cancel").click();
  assert.deepEqual(r.restored(), ["uno"]);
  assert.equal(r.rows().length, 1);
  assert.deepEqual(HoldQueue.load("w1:p2", r.storage).map((i) => i.text), ["dos"]);

  const kept = rig({ restoreOk: false });
  kept.ui.stage("uno");
  kept.button(kept.rows()[0], "hold-cancel").click();
  assert.equal(kept.rows().length, 1, "restore refused: the text is still held");
  assert.deepEqual(HoldQueue.load("w1:p2", kept.storage).map((i) => i.text), ["uno"]);
});

test("S4: cancelling the last row hides the strip", () => {
  const r = rig();
  r.ui.stage("uno");
  r.button(r.rows()[0], "hold-cancel").click();
  assert.equal(r.strip.classList.contains("hidden"), true);
  assert.equal(r.strip.children.length, 0);
});

test("S6: setPane re-reads that pane's own queue and drops the expanded state", () => {
  const r = rig();
  HoldQueue.add("w1:p3", "de p3", r.storage);
  r.ui.stage("de p2 a");
  r.ui.stage("de p2 b");
  r.toggle().click();
  assert.equal(r.rows().length, 2);
  r.switchPane("w1:p3");
  assert.equal(r.rows().length, 1);
  assert.equal(r.rows()[0].children[0].textContent, "de p3");
  assert.equal(r.toggle(), null);
  r.switchPane("w1:p2");
  assert.equal(r.rows().length, 1, "p2 is collapsed again (fresh, not expanded)");
  assert.equal(r.rows()[0].children[0].textContent, "de p2 a");
  assert.equal(r.toggle().textContent, 'hold.show_all({"n":2})');
  /* No pane (composer hidden): nothing shows, nothing is lost. */
  r.switchPane(null);
  assert.equal(r.rows().length, 0);
  assert.equal(r.strip.classList.contains("hidden"), true);
  assert.equal(HoldQueue.load("w1:p2", r.storage).length, 2);
});

test("S1: setWorking offers Retener only on a working pane", () => {
  const r = rig();
  assert.equal(r.holdBtn.classList.contains("hidden"), false);
  r.ui.setWorking(false);
  assert.equal(r.holdBtn.classList.contains("hidden"), true);
  r.ui.setWorking(true);
  assert.equal(r.holdBtn.classList.contains("hidden"), false);
});

test("every paint re-places the page's floating chrome; a no-op pane repeat does not", () => {
  /* sent.js places #sent-bar at the composer's bottom edge and only
   * recomputes on focus/typing/resize: a row that changed the composer's
   * height must announce itself, or the bar sits stale on the textarea
   * (observed in Chromium: the 📷 button intercepted the box's tap). */
  const r = rig();
  const paints = () => r.repaints.length;
  const before = paints();
  r.ui.stage("uno");
  assert.equal(paints(), before + 1, "stage painted once");
  assert.equal(r.repaints[r.repaints.length - 1], 1, "the paint is announced with the rows already in the DOM");
  r.ui.stage("dos");
  r.toggle().click();
  assert.equal(paints(), before + 3, "the toggle painted once");
  assert.equal(r.repaints[r.repaints.length - 1], 3, "2 rows + the toggle");
  r.button(r.rows()[0], "hold-send").click();
  assert.equal(paints(), before + 3, "a tap alone paints nothing");
  r.deliveries[0].done({ ok: true, status: 200 });
  assert.equal(paints(), before + 4, "the row leaving painted once");
  r.button(r.rows()[0], "hold-cancel").click();
  assert.equal(paints(), before + 5);
  const steady = paints();
  r.ui.setPane("w1:p2");
  assert.equal(paints(), steady, "the poll's same-pane repeat is a no-op");
  r.switchPane("w1:p3");
  assert.equal(paints(), steady + 1);
  /* A chrome seam that throws never costs a row. */
  const boom = fakeDocument();
  const strip = fakeElement(boom, "div");
  const broken = HoldQueue.createHoldQueue({
    doc: boom, strip, holdBtn: fakeElement(boom, "button"), storage: makeStorage(), t,
    getPane: () => "w1:p2", onRepaint: () => { throw new Error("chrome down"); },
  });
  assert.equal(broken.stage("sigue aquí").ok, true);
  assert.equal(strip.children.length, 1);
});

test("items() exposes the live queue and stage() is bound to getPane() at call time", () => {
  const r = rig();
  r.ui.stage("uno");
  assert.deepEqual(r.ui.items().map((i) => i.text), ["uno"]);
  r.switchPane("w1:p9");
  assert.deepEqual(r.ui.items(), []);
  assert.equal(r.ui.stage("de p9").ok, true);
  assert.deepEqual(HoldQueue.load("w1:p9", r.storage).map((i) => i.text), ["de p9"]);
  assert.equal(HoldQueue.load("w1:p2", r.storage).length, 1);
});

/* ---- structural pins --------------------------------------------------- */

test("the module never parses HTML and never fetches by itself", () => {
  const src = read("hold-queue.js");
  assert.doesNotMatch(src, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/);
  assert.doesNotMatch(src, /\bfetch\s*\(/);
  assert.doesNotMatch(src, /XMLHttpRequest|EventSource|WebSocket/);
  assert.match(src, /textContent/);
  /* The store prefix and limits are the documented ones. */
  assert.match(src, /"herdr:hold-queue:v1:"/);
  assert.match(src, /MAX_ITEMS = 3/);
  assert.match(src, /MAX_CHARS = 8000/);
});

test("the script sits right after /at-complete.js and before /zoom.js (adjacency pins intact)", () => {
  const html = read("index.html");
  assert.match(html, /<script src="\/at-complete\.js"><\/script>\s*<script src="\/hold-queue\.js"><\/script>/);
  assert.match(html, /<script src="\/zoom\.js"><\/script>\s*<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
  assert.doesNotMatch(html, /<script src="\/hold-queue\.js\?v=/, "server.py stamps the ref, index.html stays bare");
});

test("the strip lives inside #pane-reply and Retener inside #sent-bar; every control is type=button", () => {
  const html = read("index.html");
  const form = html.slice(html.indexOf('<form id="pane-reply"'), html.indexOf("</form>", html.indexOf('<form id="pane-reply"')));
  assert.ok(form, "the composer form exists");
  assert.match(form, /<div id="hold-strip"[^>]*class="hidden"[^>]*role="group"/);
  assert.match(form, /<button id="pane-hold" type="button"[^>]*data-i18n="hold\.retain"/);
  assert.match(form, /<div id="sent-bar">[\s\S]*<button id="pane-hold"/);
  /* No stray submit-capable button was added to the composer form. */
  const buttons = form.match(/<button[^>]*>/g) || [];
  const untyped = buttons.filter((b) => !/type="(button|submit)"/.test(b));
  assert.deepEqual(untyped, [], "every composer-form button declares its type");
  assert.ok(buttons.some((b) => /id="pane-hold"/.test(b)));
});

test("the CSS pins: 44px targets, 3-line clamp, and NO new var(--panel-2 occurrence", () => {
  const html = read("index.html");
  assert.equal((html.match(/var\(--panel-2/g) || []).length, 9, "var(--panel-2 count stays exactly 9");
  assert.match(html, /#sent-bar #pane-hold \{[^}]*min-width: 44px;[^}]*min-height: 44px;/s);
  assert.match(html, /#hold-strip \.hold-actions button,\s*#hold-strip \.hold-toggle \{[^}]*min-height: 44px;/s);
  assert.match(html, /#hold-strip \.hold-text \{[^}]*-webkit-line-clamp: 3;/s);
  assert.match(html, /#hold-strip \.hold-text \{[^}]*overflow: hidden;/s);
  /* The strip is a full-width row of the wrapping composer. */
  assert.match(html, /#hold-strip \{[^}]*flex: 1 1 100%;/s);
  assert.match(html, /#hold-strip\.hidden \{ display: none; \}/);
});

test("the module is part of the offline shell, the static routes and the build stamp", () => {
  assert.match(read("sw.js"), /"\/hold-queue\.js"/);
  const pwa = readUp("tests/browser/pwa_static.py");
  assert.match(pwa, /"hold-queue\.js",\s*# P132-19/);
  const server = readUp("src/herdr_brain/server.py");
  assert.match(server, /\('src="\/hold-queue\.js"', 'src="\/hold-queue\.js\?v=\{v\}"'\),/);
});

test("app.js: the held send rides the verified sendComposerReply; its pinned signature is untouched", () => {
  const app = read("app.js");
  /* The composer's contract: the signature every pre-existing pin (and
   * caller) relies on is byte-identical; the held seam is a slot the
   * function consumes on entry — synchronous, once, never left behind. */
  assert.match(app, /function sendComposerReply\(steer\) \{/);
  assert.doesNotMatch(app, /function sendComposerReply\(steer, /);
  assert.match(app, /var held = heldSendSlot;\s*heldSendSlot = null;/);
  assert.match(app, /function performComposerSend\(steer, paneId, text, sentChips, held\)/);
  /* The draft clear is the NON-held send's: a held delivery never touches the box. */
  assert.match(app, /if \(!held\) \{\s*replyInput\.value = "";\s*resizeReplyInput\(\);/);
  /* The wiring: Retener runs the guard before staging; Cancelar reuses ComposerDraft.append. */
  assert.match(app, /window\.HoldQueue && \$\("hold-strip"\)/);
  assert.match(app, /heldSendSlot = \{ text: item\.text, onSettled: done \};\s*sendComposerReply\(steer\);/);
  assert.match(app, /ComposerDraft\.append\(/);
  assert.match(app, /holdQueueUI\.setPane\(replyTarget\)/);
  assert.match(app, /holdQueueUI\.setWorking\(/);
  assert.match(app, /agent_status === "working"/);
  /* Every caller — old and new — passes exactly the steer flag. */
  const calls = app.match(/sendComposerReply\([^)]*\)/g) || [];
  const callers = calls.filter((c) => !/^sendComposerReply\(steer\) \{$/.test(c));
  assert.ok(callers.length >= 6, "the composer's callers are all still there");
  for (const call of callers) assert.match(call, /^sendComposerReply\((true|false|steer)\)$/, call);
  /* Exactly one site hands a held text over. */
  assert.equal((app.match(/heldSendSlot = \{ text: item\.text/g) || []).length, 1);
  /* No new direct write to the box's value (composer-expanded pins exactly two). */
  assert.equal((app.match(/replyInput\.value = /g) || []).length, 2);
});

test("app.js: a dismissed guard card releases the held row; one tap settles once; the bar follows the strip", () => {
  const app = read("app.js");
  const start = app.indexOf("function sendComposerReply(steer)");
  const end = app.indexOf("function performComposerSend", start);
  const body = app.slice(start, end);
  assert.ok(start > 0 && end > start);
  /* The guard's request carries an onCancel ONLY for a held tap, and it
   * settles the tap with status 0 (nothing sent, nothing to explain). */
  assert.match(body, /if \(held && typeof held\.onSettled === "function"\) \{\s*request\.onCancel = function \(\) \{ held\.onSettled\(\{ ok: false, status: 0 \}\); \};\s*\}/);
  /* confirm.js fires onCancel on a refused request too: the wiring's
   * settle guard makes the two reports one. */
  assert.match(app, /var settledOnce = false;\s*var done = function \(result\) \{\s*if \(settledOnce\) return;\s*settledOnce = true;/);
  /* The strip's paint re-places sent.js's floating bar (placed at the
   * composer's bottom edge), and so does the Retener's draft clear. */
  assert.match(app, /onRepaint: function \(\) \{[\s\S]*?if \(sentUI\) sentUI\.repaint\(\);/);
  assert.match(app, /setReplyDraft\(""\);\s*if \(attachmentsUI\) attachmentsUI\.release\(chips\);[\s\S]*?if \(sentUI\) sentUI\.repaint\(\);/);
});

test("pairing.js clears the hold queues on purge and on self-revoke (the DiffComments pattern)", () => {
  const pairing = read("pairing.js");
  assert.match(pairing, /var clearHoldQueue = options\.clearHoldQueue \|\| function \(sessionStorage_\)/);
  assert.match(pairing, /global\.HoldQueue[\s\S]*clearAll\(sessionStorage_ \|\| undefined\)/);
  const sites = pairing.match(/try \{ clearHoldQueue\(sessionStore\); \}/g) || [];
  assert.equal(sites.length, 2, "purge + self-revoke");
});

test("i18n: the hold.* keys exist in BOTH dictionaries with the same key set", () => {
  const keys = (src) => new Set([...src.matchAll(/"(hold\.[a-z_]+)":/g)].map((m) => m[1]));
  const es = keys(read("i18n/es.js"));
  const en = keys(read("i18n/en.js"));
  const required = ["hold.retain", "hold.send_now", "hold.steer", "hold.cancel", "hold.show_all",
    "hold.show_less", "hold.full", "hold.too_long", "hold.staged", "hold.aria", "hold.steer_refused", "hold.kept"];
  for (const key of required) assert.ok(es.has(key), "es has " + key);
  assert.deepEqual([...es].sort(), [...en].sort());
  assert.match(read("i18n/es.js"), /"hold\.show_all": "Ver todas \(\{n\}\)"/);
  assert.match(read("i18n/es.js"), /"hold\.send_now": "Enviar ahora"/);
  assert.match(read("i18n/es.js"), /"hold\.retain": "Retener"/);
});
