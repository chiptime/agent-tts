/* node --test suite for the PWA device pairing module.
 *
 * The fake DOM implements only the surface pairing.js touches (the same
 * plain-object approach as toast.test.js: no jsdom, no dependencies).
 * The HTTP seam is injected exactly as app.js wires it, so the suite
 * pins the wire shapes: POST /pair {code,label} -> {token,label} plus
 * the additive {recovered,backup} the corrupt-registry recovery rides
 * (parity wave 2 S2), GET /devices -> {enforced,current,devices},
 * POST /devices/revoke.
 *
 * P132-58 (S1-S9) adds the 1-of-3 pair-request / pair-approve flow:
 * POST /pair/request, GET/DELETE /pair/request/{id} (poll secret in the
 * x-brain-pair-poll header, never in the URL), GET/POST
 * /pair/approve/{id} (device bearer). The clock, location, history and
 * window seams are injected so the 2 s poll and the countdown run on
 * test time, never on wall time. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const { createPairingUI, TOKEN_KEY, NOT_PAIRED_DETAIL, EXPIRED_DETAIL } =
  require("../../src/herdr_brain/static/pairing.js");

/* ---- fake DOM (test infrastructure, toast.test.js subset) ---- */

function makeNode() {
  const node = {
    attributes: {},
    children: [],
    textContent: "",
    value: "",
    disabled: false,
    hidden: false,
    listeners: {},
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
    /* PN-01 D2: the pairing card REBUILDS on every render (clear + append).
     * Without these two, clear() was a silent no-op here and the tree only
     * ever accumulated — which is exactly why this suite could not see a
     * late render detaching the focused input. */
    get firstChild() { return node.children[0] || null; },
    removeChild(child) {
      const at = node.children.indexOf(child);
      if (at !== -1) node.children.splice(at, 1);
      return child;
    },
    setAttribute(name, value) { node.attributes[name] = String(value); },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    dispatch(type, event) { (node.listeners[type] || []).forEach((fn) => fn(event)); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    focus() { node.focused = true; },
    scrollCalls: [],
    scrollIntoView(opts) { node.scrollCalls.push(opts === undefined ? null : opts); },
  };
  /* PN-01 S4: a class-selector walk so the suite can find the rendered
   * .pair-code without a real DOM. */
  node.querySelector = function (selector) {
    const want = String(selector).replace(/^\./, "").split(".");
    const walk = (n) => {
      for (const child of n.children || []) {
        const classes = (child.attributes["class"] || "").split(/\s+/);
        if (want.every((c) => classes.includes(c))) return child;
        const found = walk(child);
        if (found) return found;
      }
      return null;
    };
    return walk(node);
  };
  return node;
}

function makeDoc() {
  const ids = {};
  const doc = {
    createElement: () => makeNode(),
    createTextNode: (text) => ({ textContent: text }),
    getElementById(id) {
      if (!ids[id]) ids[id] = makeNode();
      return ids[id];
    },
  };
  return doc;
}

/* ---- fake storage + request seam ---- */

function makeStorage() {
  const items = {};
  return {
    getItem: (k) => (k in items ? items[k] : null),
    setItem: (k, v) => { items[k] = String(v); },
    removeItem: (k) => { delete items[k]; },
    items,
  };
}

function makeRequest() {
  const calls = [];
  const responder = { queue: [], held: [] };
  const request = (url, options) => {
    calls.push({ url, options: options || {} });
    const next = responder.queue.shift() || { status: 200, json: {} };
    const answer = {
      status: next.status,
      ok: next.status >= 200 && next.status < 300,
      json: () => Promise.resolve(next.json),
    };
    /* PN-01 D2: a held answer stands for the boot /devices reply that
     * lands AFTER the pairing offer; the test releases it by hand. */
    if (next.hold) {
      return new Promise((resolve) => { responder.held.push(() => resolve(answer)); });
    }
    return Promise.resolve(answer);
  };
  return { request, calls, responder };
}

function makeUI(overrides) {
  const http = makeRequest();
  const storage = makeStorage();
  const doc = makeDoc();
  const events = [];
  const ui = createPairingUI(Object.assign({
    request: http.request,
    storage,
    doc,
    openSettings: () => events.push("open-settings"),
    onPaired: () => events.push("paired"),
  }, overrides));
  return { ui, http, storage, doc, events };
}

/* ---- the module shape ---- */

test("exports the token key and the not-paired 403 detail", () => {
  assert.equal(TOKEN_KEY, "herdr_brain_device_token");
  assert.equal(NOT_PAIRED_DETAIL, "dispositivo no emparejado");
});

/* ---- pairing ---- */

test("pair posts code and label, stores the token once, refreshes", async () => {
  const { ui, http, storage, events } = makeUI();
  http.responder.queue = [
    { status: 200, json: { token: "tok-1", label: "móvil" } },
    { status: 200, json: { enforced: true, current: "móvil", devices: [
      { label: "móvil", createdAt: 1, lastSeenAt: 2, current: true },
    ] } },
  ];

  await ui.pair("AB23CD45", "móvil");

  assert.deepEqual(http.calls[0], {
    url: "/pair",
    options: { method: "POST", headers: { "content-type": "application/json" },
               body: JSON.stringify({ code: "AB23CD45", label: "móvil" }) },
  });
  assert.equal(storage.items[TOKEN_KEY], "tok-1");
  assert.deepEqual(events, ["paired"]);
  assert.equal(ui.token(), "tok-1");
  assert.equal(ui.isPaired(), true);
});

test("pair failure keeps the old token and reports the reason", async () => {
  const { ui, http, storage } = makeUI();
  storage.items[TOKEN_KEY] = "old-token";
  http.responder.queue = [{ status: 400, json: { detail: "bad-code" } }];

  const outcome = await ui.pair("WRONGWRONG", "x");

  assert.equal(outcome, "bad-code");
  assert.equal(storage.items[TOKEN_KEY], "old-token");
  assert.equal(ui.isPaired(), false); // no /devices call confirmed it
});

/* ---- corrupt-registry recovery (parity wave 2 S2, O2) ---- */

function allText(node) {
  return (node.textContent || "") + node.children.map(allText).join("");
}

test("pair surfaces the corrupt-registry recovery note with the backup name", async () => {
  const { ui, http, doc } = makeUI();
  http.responder.queue = [
    { status: 200, json: { token: "tok-1", label: "móvil", recovered: true,
                           backup: "paired-devices.json.corrupt-1770000000" } },
    { status: 200, json: { enforced: true, current: "móvil", devices: [
      { label: "móvil", createdAt: 1, lastSeenAt: 2, current: true },
    ] } },
  ];

  await ui.pair("AB23CD45", "móvil");

  const joined = allText(doc.getElementById("pairing-box"));
  assert.ok(joined.includes("paired-devices.json.corrupt-1770000000"),
    "the note names the backup file");
  assert.ok(joined.includes("corrupto"), "the note says the registry was corrupt");
});

test("pair without a recovery answer renders no note (shape pin)", async () => {
  const { ui, http, doc } = makeUI();
  http.responder.queue = [
    { status: 200, json: { token: "tok-2", label: "x" } },
    { status: 200, json: { enforced: true, current: "x", devices: [] } },
  ];

  await ui.pair("AB23CD45", "x");

  assert.ok(!allText(doc.getElementById("pairing-box")).includes("corrupto"));
});

/* ---- device status ---- */

test("refresh renders enforced state, devices and the current one", async () => {
  const { ui, http } = makeUI();
  http.responder.queue = [{ status: 200, json: { enforced: true, current: "a",
    devices: [
      { label: "a", createdAt: 10, lastSeenAt: 20, current: true },
      { label: "b", createdAt: 11, lastSeenAt: 21, current: false },
    ] } }];

  const state = await ui.refresh();

  assert.equal(state.enforced, true);
  assert.equal(ui.isPaired(), true);
  assert.equal(http.calls[0].url, "/devices");
  // The stored token rides the status poll as a bearer.
  assert.equal(http.calls[0].options.headers.Authorization, undefined);
});

test("refresh with a stored token sends it as the bearer", async () => {
  const { ui, http, storage } = makeUI();
  storage.items[TOKEN_KEY] = "tok-9";
  http.responder.queue = [
    { status: 200, json: { enforced: true, current: "x", devices: [] } },
  ];
  await ui.refresh();
  assert.equal(http.calls[0].options.headers.Authorization, "Bearer tok-9");
});

test("refresh fails soft when the brain predates pairing", async () => {
  const { ui, http } = makeUI();
  const request = (url) => {
    http.calls.push({ url });
    return Promise.resolve({ status: 404, ok: false, json: () => Promise.resolve({}) });
  };
  const bespoke = createPairingUI({
    request, storage: makeStorage(), doc: makeDoc(),
    openSettings: () => {}, onPaired: () => {},
  });
  const state = await bespoke.refresh();
  assert.equal(state, null);
});

/* ---- revoke ---- */

test("revoke posts the label with the bearer and clears a self-revoke", async () => {
  const { ui, http, storage } = makeUI();
  storage.items[TOKEN_KEY] = "tok-1";
  http.responder.queue = [
    { status: 200, json: { enforced: false, current: null, devices: [] } },
  ];
  await ui.revoke("móvil");
  assert.equal(http.calls[0].url, "/devices/revoke");
  assert.equal(http.calls[0].options.method, "POST");
  assert.equal(http.calls[0].options.headers.Authorization, "Bearer tok-1");
  assert.deepEqual(JSON.parse(http.calls[0].options.body), { label: "móvil" });
  // Revoking yourself drops the local credential.
  assert.equal(storage.items[TOKEN_KEY], undefined);
  assert.equal(ui.isPaired(), false);
});

test("a self-revoke that drops the credential fires onRevoked", async () => {
  /* B1: app.js reopens the SSE transport when the local credential
   * dies, so the UI must say so — but only when the token is actually
   * dropped (revoking ANOTHER device keeps ours). */
  const events = [];
  const http = makeRequest();
  const storage = makeStorage();
  storage.items[TOKEN_KEY] = "tok-1";
  const ui = createPairingUI({
    request: http.request,
    storage,
    doc: makeDoc(),
    openSettings: () => {},
    onPaired: () => {},
    onRevoked: () => events.push("revoked"),
  });

  // Another device's revoke: the response keeps us current.
  http.responder.queue = [
    { status: 200, json: { enforced: true, current: "móvil", devices: [] } },
  ];
  await ui.revoke("otro");
  assert.equal(storage.items[TOKEN_KEY], "tok-1");
  assert.deepEqual(events, []);

  // Self-revoke: the token dies and the callback fires exactly once.
  http.responder.queue = [
    { status: 200, json: { enforced: false, current: null, devices: [] } },
  ];
  await ui.revoke("móvil");
  assert.equal(storage.items[TOKEN_KEY], undefined);
  assert.deepEqual(events, ["revoked"]);
});

/* ---- auth headers for the app's write fetches ---- */

test("authHeaders adds the bearer only when a token exists", async () => {
  const plain = makeUI();
  assert.deepEqual(plain.ui.authHeaders({ "content-type": "application/json" }),
    { "content-type": "application/json" });

  const paired = makeUI();
  paired.storage.items[TOKEN_KEY] = "tok-2";
  assert.deepEqual(paired.ui.authHeaders({ "content-type": "application/json" }),
    { "content-type": "application/json", Authorization: "Bearer tok-2" });
});

/* ---- the not-paired 403 offer ---- */

test("offer opens settings and shows the pairing hint", () => {
  const { ui, events, doc } = makeUI();
  ui.offer();
  assert.deepEqual(events, ["open-settings"]);
});

test("isNotPairedResponse matches only the pairing 403 detail", async () => {
  const { ui } = makeUI();
  assert.equal(ui.isNotPairedResponse({ status: 403, detail: NOT_PAIRED_DETAIL }), true);
  assert.equal(ui.isNotPairedResponse({ status: 403, detail: "host no permitido" }), false);
  assert.equal(ui.isNotPairedResponse({ status: 404, detail: NOT_PAIRED_DETAIL }), false);
});

test("isNotPairedResponse accepts the parsed body app.js hands it", async () => {
  /* T4 B3: maybeOfferPairing already knows the HTTP status (it gates on
   * resp.status === 403 itself) and passes the PARSED JSON body — a
   * body has no .status, so requiring one meant the pairing hint could
   * never appear on any write route. The body shape must match. */
  const { ui } = makeUI();
  assert.equal(ui.isNotPairedResponse({ detail: NOT_PAIRED_DETAIL }), true);
  assert.equal(ui.isNotPairedResponse({ detail: "dispositivo no autorizado" }), false);
  assert.equal(ui.isNotPairedResponse({}), false);
  assert.equal(ui.isNotPairedResponse(null), false);
});

/* ---- S11: reads gated, expiry, query token ---- */

test("exports the expired 403 detail", () => {
  assert.equal(EXPIRED_DETAIL, "dispositivo caducado");
});

test("refresh learns 'unpaired' from the 403 itself (S11 read gate)", async () => {
  /* GET /devices is gated once enforcement is on; the not-paired 403
   * IS the signal. The card renders the pairing form, and the state
   * says enforced so the status line shows the locked copy. */
  const { ui, http } = makeUI();
  http.responder.queue = [
    { status: 403, json: { detail: NOT_PAIRED_DETAIL } },
  ];
  const state = await ui.refresh();
  assert.equal(state.enforced, true);
  assert.equal(state.current, null);
  assert.deepEqual(state.devices, []);
});

test("refresh learns 'expired' from its own 403 detail", async () => {
  const { ui, http } = makeUI();
  http.responder.queue = [
    { status: 403, json: { detail: EXPIRED_DETAIL } },
  ];
  const state = await ui.refresh();
  assert.equal(state.enforced, true);
  assert.equal(state.current, null);
});

test("isExpiredResponse matches only the expired 403 detail", () => {
  const { ui } = makeUI();
  assert.equal(ui.isExpiredResponse({ detail: EXPIRED_DETAIL }), true);
  assert.equal(ui.isExpiredResponse({ status: 403, detail: EXPIRED_DETAIL }), true);
  assert.equal(ui.isExpiredResponse({ detail: NOT_PAIRED_DETAIL }), false);
  assert.equal(ui.isExpiredResponse({ status: 404, detail: EXPIRED_DETAIL }), false);
  assert.equal(ui.isExpiredResponse(null), false);
});

test("offer opens settings once, not on every refused poll", () => {
  const { ui, events } = makeUI();
  ui.offer();
  ui.offer();
  assert.deepEqual(events, ["open-settings"]);
});

test("withQueryToken appends the token only to /events and /audio/*", () => {
  const { ui, storage } = makeUI();
  storage.items[TOKEN_KEY] = "tok-9";
  assert.equal(ui.withQueryToken("/events"), "/events?device_token=tok-9");
  assert.equal(ui.withQueryToken("/audio/clip.mp3"), "/audio/clip.mp3?device_token=tok-9");
  assert.equal(ui.withQueryToken("/events?x=1"), "/events?x=1&device_token=tok-9");
  /* Never a write, never another read: the parameter is a concession to
   * two headerless GET transports, nothing else. */
  assert.equal(ui.withQueryToken("/herd"), "/herd");
  assert.equal(ui.withQueryToken("/pane/reply"), "/pane/reply");
  assert.equal(ui.withQueryToken("/audio/a/b.mp3"), "/audio/a/b.mp3");
});

test("withQueryToken without a token changes nothing", () => {
  const { ui } = makeUI();
  assert.equal(ui.withQueryToken("/events"), "/events");
  assert.equal(ui.withQueryToken("/audio/clip.mp3"), "/audio/clip.mp3");
});

test("device rows show their expiry when the wire carries one", async () => {
  const { ui, http, doc } = makeUI();
  http.responder.queue = [
    { status: 200, json: { enforced: true, current: "a", devices: [
      { label: "a", createdAt: 10, lastSeenAt: 20, expiresAt: 3000, current: true },
      { label: "b", createdAt: 11, lastSeenAt: 21, expiresAt: null, current: false },
    ] } },
  ];
  await ui.refresh();
  const root = doc.getElementById("pairing-box");
  /* The fake DOM keeps each node's own textContent only, so gather it
   * by walking the tree the way a real textContent would. */
  function allText(node) {
    return (node.textContent || "") + node.children.map(allText).join("");
  }
  const joined = allText(root);
  /* Exactly the device WITH an expiresAt carries the word; the
   * F1-shaped one (expiresAt null) renders no deadline. */
  assert.equal(joined.split("caduca").length - 1, 1);
});

/* ---- PN-01 S4: the offer lands with the form in view ---- */

test("a pairing offer scrolls the card into view and focuses the code input", () => {
  const { ui, doc, events } = makeUI();
  ui.offer();
  assert.deepEqual(events, ["open-settings"]);
  const root = doc.getElementById("pairing-box");
  assert.equal(root.scrollCalls.length, 1, "scrollIntoView ran once");
  const code = root.querySelector(".pair-code");
  assert.ok(code, "the code input is rendered");
  assert.equal(code.focused, true, "the code input has focus");
});

test("a repeat offer stays idempotent: no second scroll", () => {
  const { ui, doc } = makeUI();
  ui.offer();
  ui.offer();
  const root = doc.getElementById("pairing-box");
  assert.equal(root.scrollCalls.length, 1);
});

test("a plain render never scrolls or steals focus", () => {
  const { ui, doc } = makeUI();
  ui.render();
  const root = doc.getElementById("pairing-box");
  assert.equal(root.scrollCalls.length, 0);
  const code = root.querySelector(".pair-code");
  assert.ok(code, "the form renders unpaired");
  assert.notEqual(code.focused, true);
});

/* ---- PN-01 D2: a pending offer survives a late re-render ---- */

const DEVICES_UNPAIRED = {
  status: 200, json: { enforced: false, current: null, devices: [] },
};

async function settle() {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

test("a late /devices answer keeps the offered form revealed and the code input focused", async () => {
  const { ui, http, doc } = makeUI();
  http.responder.queue = [Object.assign({ hold: true }, DEVICES_UNPAIRED)];
  const refreshing = ui.refresh();   /* /devices in flight, its answer held */
  ui.offer();                        /* the offer lands FIRST */
  const root = doc.getElementById("pairing-box");
  const scrollsAtOffer = root.scrollCalls.length;
  assert.equal(scrollsAtOffer, 1);
  assert.equal(root.querySelector(".pair-code").focused, true);

  http.responder.held[0]();          /* the boot answer finally lands */
  await refreshing;
  await settle();

  const code = root.querySelector(".pair-code");
  assert.ok(code, "the form is still rendered");
  assert.equal(code.focused, true, "the rebuilt code input holds the focus again");
  assert.equal(root.scrollCalls.length, scrollsAtOffer + 1, "the form is revealed again");
});

test("the re-reveal follows the field the operator had moved to", async () => {
  const { ui, http, doc } = makeUI();
  http.responder.queue = [Object.assign({ hold: true }, DEVICES_UNPAIRED)];
  const refreshing = ui.refresh();
  ui.offer();
  const root = doc.getElementById("pairing-box");
  doc.activeElement = root.querySelector(".pair-label");  /* they moved on */
  http.responder.held[0]();
  await refreshing;
  await settle();
  assert.equal(root.querySelector(".pair-label").focused, true);
  assert.notEqual(root.querySelector(".pair-code").focused, true);
});

test("with no offer pending a late re-render never reveals or steals focus", async () => {
  const { ui, http, doc } = makeUI();
  http.responder.queue = [Object.assign({ hold: true }, DEVICES_UNPAIRED)];
  const refreshing = ui.refresh();
  http.responder.held[0]();
  await refreshing;
  await settle();
  const root = doc.getElementById("pairing-box");
  assert.equal(root.scrollCalls.length, 0);
  assert.notEqual(root.querySelector(".pair-code").focused, true);
});

test("once paired the offer is no longer pending: a render does not re-reveal", async () => {
  const { ui, http, doc } = makeUI();
  ui.offer();
  const root = doc.getElementById("pairing-box");
  const scrollsAtOffer = root.scrollCalls.length;
  assert.equal(scrollsAtOffer, 1);
  http.responder.queue = [
    { status: 200, json: { token: "tok-1", label: "móvil" } },                 /* POST /pair */
    { status: 200, json: { enforced: true, current: "móvil", devices: [] } },  /* GET /devices */
  ];
  await ui.pair("AB23CD45", "móvil");
  assert.equal(ui.isPaired(), true);
  ui.render();
  assert.equal(root.scrollCalls.length, scrollsAtOffer, "no reveal without a pending offer");
  assert.equal(root.querySelector(".pair-form"), null, "and no form once paired");
});

/* ---- P132-58: pair-request / pair-approve (the 1-of-3 challenge) ----
 *
 * The wire contract is pinned by its literal header name on purpose:
 * the server (pair_request.POLL_HEADER) reads exactly this header. */

const PAIR_POLL_HEADER = "x-brain-pair-poll";
const PUBLIC_ID = "pub-1234567890abcdef";
const POLL_SECRET = "sec-polL-456";
const APPROVE_PATH = "/pair/approve/" + PUBLIC_ID;
const REQUEST_PATH = "/pair/request/" + PUBLIC_ID;
const ORIGIN = "http://127.0.0.1:8741";

/* The exact POST /pair/request answer the P132-57 store returns. */
const REQUEST_OK = {
  public_id: PUBLIC_ID, poll_secret: POLL_SECRET, code: "AB23CD",
  expires_in_s: 120, network_class: "lan", caution: false,
  asker: "Chrome on Linux",
};

/* The exact GET /pair/approve/{id} view (get_approve_view). */
const APPROVE_VIEW = {
  asker: "Chrome on Android", network_class: "internet", caution: true,
  claim: "tailnet", expires_in_s: 119,
  choices: ["ZZ99QQ", "AB23CD", "KK11MM"], status: "pending",
};

const PAIRED_DEVICES = {
  enforced: true, current: "móvil",
  devices: [{ label: "móvil", createdAt: 1, lastSeenAt: 2, current: true }],
};

function byClass(node, className) {
  const found = [];
  const walk = (n) => {
    for (const child of n.children || []) {
      if (child.classList.contains(className)) found.push(child);
      walk(child);
    }
  };
  walk(node);
  return found;
}

/* Test time: every live interval fires once per advance(). */
function makeClock(start) {
  let at = start === undefined ? 1700000000000 : start;
  const timers = new Map();
  let nextId = 1;
  return {
    now: () => at,
    setInterval(fn, ms) { const id = nextId++; timers.set(id, { fn, ms }); return id; },
    clearInterval(id) { timers.delete(id); },
    advance(ms) {
      at += ms;
      for (const timer of [...timers.values()]) timer.fn();
    },
    live: () => [...timers.values()].map((t) => t.ms),
  };
}

/* A URL-keyed HTTP seam: each (method, path) answers from its own
 * handler, so multi-step flows stay in order without a fragile queue. */
function makeWire() {
  const calls = [];
  const routes = new Map();
  const request = (url, options) => {
    const method = (options && options.method) || "GET";
    const call = { url, method, options: options || {} };
    calls.push(call);
    const handler = routes.get(method + " " + url);
    const next = handler ? handler(call) : { status: 404, json: { detail: "not found" } };
    const headers = next.headers || {};
    return Promise.resolve({
      status: next.status,
      ok: next.status >= 200 && next.status < 300,
      json: () => Promise.resolve(next.json),
      headers: { get: (name) => headers[name] },
    });
  };
  return {
    request, calls,
    on(method, url, fn) { routes.set(method + " " + url, fn); },
    to(method, url) {
      return calls.filter((c) => c.method === method && c.url === url);
    },
  };
}

function makeLocation(search) {
  const query = search || "";
  return {
    origin: ORIGIN, pathname: "/", search: query, href: ORIGIN + "/" + query,
  };
}

function makeHistory() {
  const calls = [];
  return {
    calls,
    replaceState(state, title, url) { calls.push({ state, title, url }); },
  };
}

function makeWin() {
  const listeners = {};
  return {
    listeners,
    addEventListener(type, fn) {
      (listeners[type] = listeners[type] || []).push(fn);
    },
    dispatch(type, event) {
      (listeners[type] || []).forEach((fn) => fn(event || { persisted: false }));
    },
  };
}

function makePairUI(overrides) {
  const wire = makeWire();
  const storage = makeStorage();
  const doc = makeDoc();
  const events = [];
  const clock = makeClock();
  const ui = createPairingUI(Object.assign({
    request: wire.request,
    storage,
    doc,
    openSettings: () => events.push("open-settings"),
    onPaired: (label) => events.push("paired:" + label),
    setInterval: clock.setInterval,
    clearInterval: clock.clearInterval,
    now: clock.now,
  }, overrides));
  return { ui, wire, storage, doc, events, clock };
}

/* The asker: an unpaired device on the pairing card. */
function askerUI(overrides) {
  const ctx = makePairUI(Object.assign({ location: makeLocation() }, overrides));
  ctx.wire.on("GET", "/devices", () => ({
    status: 200, json: { enforced: true, current: null, devices: [] },
  }));
  ctx.wire.on("POST", "/pair/request", () => ({ status: 200, json: REQUEST_OK }));
  return ctx;
}

/* The approver: a paired device that opened ?r=<public_id>. */
function approverUI(search, options) {
  const opts = options || {};
  const paired = opts.paired === undefined ? true : opts.paired;
  const history = makeHistory();
  const ctx = makePairUI({ location: makeLocation(search), history });
  if (paired) ctx.storage.items[TOKEN_KEY] = "tok-1";
  ctx.wire.on("GET", "/devices", () => ({
    status: 200,
    json: paired ? PAIRED_DEVICES : { enforced: true, current: null, devices: [] },
  }));
  ctx.wire.on("GET", APPROVE_PATH, () => ({
    status: opts.viewStatus === undefined ? 200 : opts.viewStatus,
    json: opts.view === undefined ? APPROVE_VIEW : opts.view,
  }));
  ctx.history = history;
  return ctx;
}

function box(ctx) { return ctx.doc.getElementById("pairing-box"); }

/* ---- S9: the asker flow ---- */

test("S9: the unpaired card offers «Pedir aprobación desde otro dispositivo»", async () => {
  const ctx = askerUI();
  await ctx.ui.refresh(); await settle();
  const start = box(ctx).querySelector(".pair-ask-start");
  assert.ok(start, "the option renders on the unpaired card");
  assert.match(start.textContent, /Pedir aprobación desde otro dispositivo/);
  assert.equal(start.attributes.type, "button");
});

test("S9: a paired card never offers the asker option", async () => {
  const ctx = makePairUI({ location: makeLocation() });
  ctx.wire.on("GET", "/devices", () => ({ status: 200, json: PAIRED_DEVICES }));
  await ctx.ui.refresh(); await settle();
  assert.equal(box(ctx).querySelector(".pair-ask-start"), null);
});

test("S9: startRequest posts {} and renders the code, timer, approval link and Cancel", async () => {
  const ctx = askerUI();
  const { ui, wire } = ctx;
  await ui.refresh();
  box(ctx).querySelector(".pair-ask-start").dispatch("click");
  await settle();
  const post = wire.to("POST", "/pair/request");
  assert.equal(post.length, 1);
  assert.equal(post[0].options.headers["content-type"], "application/json");
  assert.deepEqual(JSON.parse(post[0].options.body), {});
  const root = box(ctx);
  assert.ok(root.querySelector(".pair-ask"), "the asker card renders");
  assert.equal(root.querySelector(".pair-ask-code").textContent, "AB23CD");
  assert.equal(root.querySelector(".pair-timer").attributes.role, "timer");
  assert.match(root.querySelector(".pair-timer").textContent, /2:00/);
  const link = root.querySelector(".pair-ask-url").value;
  assert.equal(link, ORIGIN + "/?r=" + PUBLIC_ID);
  assert.ok(!link.includes(POLL_SECRET), "the poll secret never reaches the link");
  assert.ok(root.querySelector(".pair-ask-cancel"), "Cancel is offered");
  assert.equal(root.querySelector(".pair-form"), null, "the claim form yields to the request");
  assert.equal(allText(root).includes(POLL_SECRET), false, "the secret is never rendered");
});

test("S9: the request polls every 2 s with the secret in the header only", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "pending", expires_in_s: 118 } }));
  await ui.startRequest();
  clock.advance(1000); await settle();
  assert.equal(wire.to("GET", REQUEST_PATH).length, 0, "no poll before 2 s");
  clock.advance(1000); await settle();
  const polls = wire.to("GET", REQUEST_PATH);
  assert.equal(polls.length, 1);
  assert.equal(polls[0].options.headers[PAIR_POLL_HEADER], POLL_SECRET);
  assert.equal(polls[0].url, REQUEST_PATH, "the secret is not a query parameter");
  assert.deepEqual(clock.live(), [1000], "one 1 s tick drives countdown and poll");
  clock.advance(2000); await settle();
  assert.equal(wire.to("GET", REQUEST_PATH).length, 2);
});

test("S9: an approved poll stores the token once, stops polling and pairs the device", async () => {
  const ctx = askerUI();
  const { ui, wire, storage, events, clock } = ctx;
  let approved = false;
  wire.on("GET", REQUEST_PATH, () => (approved
    ? { status: 200, json: { status: "approved", token: "tok-new", label: "tablet", expires_at: null } }
    : { status: 200, json: { status: "pending", expires_in_s: 110 } }));
  wire.on("GET", "/devices", () => ({
    status: 200,
    json: approved
      ? { enforced: true, current: "tablet", devices: [{ label: "tablet", createdAt: 1, lastSeenAt: 2, current: true }] }
      : { enforced: true, current: null, devices: [] },
  }));
  await ui.startRequest();
  clock.advance(2000); await settle();   /* pending */
  approved = true;
  clock.advance(2000); await settle();   /* approved */
  assert.equal(storage.items[TOKEN_KEY], "tok-new", "same persistence path as POST /pair");
  assert.deepEqual(events, ["paired:tablet"]);
  assert.equal(ui.isPaired(), true);
  assert.deepEqual(clock.live(), [], "the poll timer is gone");
  clock.advance(6000); await settle();
  assert.equal(wire.to("GET", REQUEST_PATH).length, 2, "no polls after approval");
  assert.equal(box(ctx).querySelector(".pair-ask"), null, "the asker card is gone");
});

test("S9: a refused poll stops and says the other device did not let this one in", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "refused" } }));
  await ui.startRequest();
  clock.advance(2000); await settle();
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /no dejó entrar/);
  assert.equal(box(ctx).querySelector(".pair-ask-cancel"), null, "nothing left to cancel");
  assert.deepEqual(clock.live(), []);
  clock.advance(6000); await settle();
  assert.equal(wire.to("GET", REQUEST_PATH).length, 1, "no loop after a terminal answer");
});

test("S9: a 404 on the poll stops polling and shows the honest gone state", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  wire.on("GET", REQUEST_PATH, () => ({ status: 404, json: { detail: "not found" } }));
  await ui.startRequest();
  clock.advance(2000); await settle();
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /ya no existe/);
  clock.advance(6000); await settle();
  assert.equal(wire.to("GET", REQUEST_PATH).length, 1, "exactly one poll, no loop");
  assert.deepEqual(clock.live(), []);
});

test("S9: a transient poll failure keeps polling inside the TTL instead of dying", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  let fail = true;
  wire.on("GET", REQUEST_PATH, () => (fail
    ? { status: 503, json: { detail: "unavailable" } }
    : { status: 200, json: { status: "pending", expires_in_s: 110 } }));
  await ui.startRequest();
  clock.advance(2000); await settle();   /* 503 */
  fail = false;
  clock.advance(2000); await settle();   /* pending */
  assert.equal(wire.to("GET", REQUEST_PATH).length, 2);
  assert.ok(box(ctx).querySelector(".pair-ask-code"), "the code is still showing");
  assert.deepEqual(clock.live(), [1000]);
});

/* P132-58 correction (verifier finding against the live P132-57 backend):
 * while the approver's enrolment runs (asyncio.to_thread) the poll
 * answers 200 {"status": "answering"} before "approved". "answering" is
 * IN PROGRESS — the asker must keep polling and collect the token on the
 * next poll. The server, not the local clock, is the authority on
 * liveness: after the local countdown hits zero the asker keeps asking
 * for one bounded grace (the server's own 30 s collection window). */

function pairedTablet(ctx) {
  ctx.wire.on("GET", "/devices", () => (ctx.storage.items[TOKEN_KEY]
    ? { status: 200, json: { enforced: true, current: "tablet", devices: [] } }
    : { status: 200, json: { enforced: true, current: null, devices: [] } }));
}

test("S9 correction: a 200 answering poll keeps the request alive and the next poll collects the token", async () => {
  const ctx = askerUI();
  const { ui, wire, storage, events, clock } = ctx;
  pairedTablet(ctx);
  const answers = [
    { status: 200, json: { status: "pending", expires_in_s: 116 } },
    { status: 200, json: { status: "answering" } },
    { status: 200, json: { status: "approved", token: "tok-new", label: "tablet", expires_at: null } },
  ];
  wire.on("GET", REQUEST_PATH, () => answers.shift());
  await ui.startRequest();
  clock.advance(2000); await settle();   /* pending */
  clock.advance(2000); await settle();   /* answering: the enrolment is in flight */
  assert.equal(box(ctx).querySelector(".pair-ask").attributes["data-state"], "open",
    "answering is in progress, not gone");
  assert.ok(box(ctx).querySelector(".pair-ask-code"), "the code is still showing");
  assert.deepEqual(clock.live(), [1000], "the poll goes on");
  assert.equal(storage.items[TOKEN_KEY], undefined, "nothing to store yet");
  clock.advance(2000); await settle();   /* approved */
  assert.equal(storage.items[TOKEN_KEY], "tok-new", "the next poll collects the token");
  assert.deepEqual(events, ["paired:tablet"]);
  assert.deepEqual(clock.live(), []);
});

test("S9 correction: an approval landing right at the deadline is still collected", async () => {
  const ctx = askerUI();
  const { ui, wire, storage, events, clock } = ctx;
  pairedTablet(ctx);
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "pending", expires_in_s: 1 } }));
  await ui.startRequest();
  clock.advance(2000); await settle();   /* pending: 1 s left (deadline t0+3 s) */
  /* The approver taps the right code at the buzzer: the server is
   * mid-enrolment when the local clock reaches 0:00. */
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "answering" } }));
  clock.advance(1000); await settle();   /* 0:00 locally: the request is NOT buried */
  assert.ok(box(ctx).querySelector(".pair-ask-code"), "the local clock alone does not end the request");
  clock.advance(1000); await settle();   /* poll: answering */
  assert.ok(box(ctx).querySelector(".pair-ask-code"));
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "approved", token: "tok-late", label: "tablet", expires_at: null } }));
  clock.advance(2000); await settle();   /* poll: approved */
  assert.equal(storage.items[TOKEN_KEY], "tok-late");
  assert.deepEqual(events, ["paired:tablet"]);
});

test("S9: the countdown hitting zero asks the server once more; its expired answer ends the request", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  const answers = [
    { status: 200, json: { status: "pending", expires_in_s: 1 } },
    { status: 200, json: { status: "expired" } },
  ];
  wire.on("GET", REQUEST_PATH, () => answers.shift() || { status: 200, json: { status: "expired" } });
  await ui.startRequest();
  clock.advance(2000); await settle();   /* pending: 1 s left */
  clock.advance(1000); await settle();   /* 0:00 locally: keep asking, bounded */
  assert.ok(box(ctx).querySelector(".pair-ask-code"));
  clock.advance(1000); await settle();   /* the server's own sweep answers expired */
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /caducó/);
  assert.deepEqual(clock.live(), [], "the tick is gone");
  clock.advance(10000); await settle();
  assert.equal(wire.to("GET", REQUEST_PATH).length, 2, "one extra poll, then nothing");
});

test("S9: a server that never answers terminally after the deadline cannot loop forever", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  ctx.wire.on("POST", "/pair/request", () => ({ status: 200, json: Object.assign({}, REQUEST_OK, { expires_in_s: 2 }) }));
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "answering" } }));
  await ui.startRequest();               /* deadline t0+2 s; the grace adds 30 s */
  for (let i = 0; i < 31; i++) { clock.advance(1000); await settle(); }
  assert.equal(wire.to("GET", REQUEST_PATH).length, 15, "the bounded grace keeps asking every 2 s");
  assert.ok(box(ctx).querySelector(".pair-ask-code"), "still open inside the grace");
  clock.advance(1000); await settle();   /* the grace is over */
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /caducó/);
  assert.deepEqual(clock.live(), []);
  for (let i = 0; i < 20; i++) { clock.advance(1000); await settle(); }
  assert.equal(wire.to("GET", REQUEST_PATH).length, 15, "zero polls after the grace: no infinite loop");
});

test("S9: 409 no-approver is an honest message with zero polling", async () => {
  const ctx = askerUI();
  ctx.wire.on("POST", "/pair/request", () => ({
    status: 409, json: { error: "no-approver", detail: "no live paired device to approve request" },
  }));
  const { ui, clock } = ctx;
  const status = await ui.startRequest();
  assert.equal(status, "no-approver");
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /herdr-brain pair/);
  assert.equal(box(ctx).querySelector(".pair-ask-cancel"), null);
  assert.deepEqual(clock.live(), []);
});

test("S9: 429 carries the Retry-After wait in the message and never polls", async () => {
  const ctx = askerUI();
  ctx.wire.on("POST", "/pair/request", () => ({
    status: 429, json: { error: "rate-source", detail: "too many pairing requests" },
    headers: { "Retry-After": "599" },
  }));
  const { ui, clock } = ctx;
  const status = await ui.startRequest();
  assert.equal(status, "rate-limited");
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /9:59/);
  assert.deepEqual(clock.live(), []);
});

test("S9: Cancel sends DELETE with the header secret and returns to the form", async () => {
  const ctx = askerUI();
  const { ui, wire, clock } = ctx;
  wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "pending", expires_in_s: 118 } }));
  wire.on("DELETE", REQUEST_PATH, () => ({ status: 200, json: { status: "cancelled" } }));
  await ui.startRequest();
  box(ctx).querySelector(".pair-ask-cancel").dispatch("click");
  await settle();
  const del = wire.to("DELETE", REQUEST_PATH);
  assert.equal(del.length, 1);
  assert.equal(del[0].options.headers[PAIR_POLL_HEADER], POLL_SECRET);
  assert.equal(del[0].url, REQUEST_PATH, "the secret is not a query parameter");
  assert.deepEqual(clock.live(), [], "polling stopped");
  const root = box(ctx);
  assert.equal(root.querySelector(".pair-ask"), null);
  assert.ok(root.querySelector(".pair-form"), "the claim form is back");
});

test("S9: pagehide cancels an open request with a keepalive DELETE", async () => {
  const win = makeWin();
  const ctx = askerUI({ win });
  const { ui, wire, clock } = ctx;
  wire.on("DELETE", REQUEST_PATH, () => ({ status: 200, json: { status: "cancelled" } }));
  await ui.startRequest();
  win.dispatch("pagehide");
  await settle();
  const del = wire.to("DELETE", REQUEST_PATH);
  assert.equal(del.length, 1);
  assert.equal(del[0].options.keepalive, true, "the cancel outlives the page");
  assert.equal(del[0].options.headers[PAIR_POLL_HEADER], POLL_SECRET);
  assert.deepEqual(clock.live(), []);
});

test("S9: pagehide with no open request sends nothing", async () => {
  const win = makeWin();
  const ctx = askerUI({ win });
  await ctx.ui.refresh(); await settle();
  win.dispatch("pagehide");
  await settle();
  assert.equal(ctx.wire.calls.filter((c) => c.method === "DELETE").length, 0);
});

test("S9: Copy puts the approval link on the clipboard and confirms", async () => {
  const copied = [];
  const ctx = askerUI({
    clipboard: { writeText: (text) => { copied.push(text); return Promise.resolve(); } },
  });
  await ctx.ui.startRequest();
  box(ctx).querySelector(".pair-ask-copy").dispatch("click");
  await settle();
  assert.deepEqual(copied, [ORIGIN + "/?r=" + PUBLIC_ID]);
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /copiado/i);
});

test("S9: a failed copy says so instead of pretending", async () => {
  const ctx = askerUI({
    clipboard: { writeText: () => Promise.reject(new Error("denied")) },
  });
  await ctx.ui.startRequest();
  box(ctx).querySelector(".pair-ask-copy").dispatch("click");
  await settle();
  assert.match(allText(box(ctx).querySelector(".pair-ask")), /No se pudo copiar/);
});

/* ---- S1-S7: the approver flow ---- */

test("S1: an unpaired device with ?r= shows «No emparejado» and zero approval controls", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID, { paired: false });
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  const hint = root.querySelector(".pair-hint-approve");
  assert.ok(hint, "the not-paired hint renders");
  assert.match(hint.textContent, /No emparejado/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
  assert.equal(root.querySelector(".pair-approve-label"), null);
  assert.equal(root.querySelector(".pair-approve-deny"), null);
  assert.equal(ctx.wire.to("GET", APPROVE_PATH).length, 0, "GET /pair/approve is never called");
  assert.ok(ctx.events.includes("open-settings"), "the hint is shown to the operator");
});

test("S2: a paired device with ?r= fetches the view with the bearer and renders the challenge", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID);
  await ctx.ui.refresh(); await settle();
  const get = ctx.wire.to("GET", APPROVE_PATH);
  assert.equal(get.length, 1);
  assert.equal(get[0].options.headers.Authorization, "Bearer tok-1");
  assert.equal(get[0].url, APPROVE_PATH);
  const root = box(ctx);
  assert.equal(root.querySelector(".pair-approve-asker").textContent, "Chrome on Android");
  assert.match(root.querySelector(".pair-approve-route").textContent, /internet/);
  assert.ok(root.querySelector(".pair-approve-claim"), "the front-door claim line");
  assert.equal(root.querySelector(".pair-timer").attributes.role, "timer");
  const label = root.querySelector(".pair-approve-label");
  assert.equal(label.attributes.maxlength, "48");
  assert.equal(label.value, "Chrome on Android", "sensible default: the asker family");
  const choices = byClass(root, "pair-approve-choice");
  assert.deepEqual(choices.map((b) => b.textContent), ["ZZ99QQ", "AB23CD", "KK11MM"]);
  assert.equal(choices[0].attributes.type, "button");
  assert.match(root.querySelector(".pair-approve-deny").textContent, /No es mi dispositivo/);
  assert.ok(ctx.events.includes("open-settings"));
});

test("S2: without ?r= the boot never touches /pair/approve", async () => {
  const ctx = approverUI("");
  await ctx.ui.refresh(); await settle();
  assert.equal(ctx.wire.calls.filter((c) => c.url.startsWith("/pair/approve")).length, 0);
  assert.deepEqual(ctx.clock.live(), []);
  assert.equal(box(ctx).querySelector(".pair-approve"), null);
  assert.deepEqual(ctx.events, []);
});

test("S2: a hostile asker string is a label default only when it fits the family shape", async () => {
  const hostile = "<img src=x onerror=alert(1)>";
  const ctx = approverUI("?r=" + PUBLIC_ID, { view: Object.assign({}, APPROVE_VIEW, { asker: hostile }) });
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  assert.equal(root.querySelector(".pair-approve-asker").textContent, hostile);
  assert.equal(root.querySelector(".pair-approve-label").value, "Dispositivo nuevo");
});

test("S7: the caution banner rides caution === true and is absent otherwise", async () => {
  const cautious = approverUI("?r=" + PUBLIC_ID, { view: Object.assign({}, APPROVE_VIEW, { caution: true }) });
  await cautious.ui.refresh(); await settle();
  const banner = box(cautious).querySelector(".pair-approve-caution");
  assert.ok(banner, "the banner renders");
  assert.equal(banner.attributes.role, "alert");
  assert.match(banner.textContent, /fuera de tu propia red/);
  const calm = approverUI("?r=" + PUBLIC_ID, {
    view: Object.assign({}, APPROVE_VIEW, { caution: false, network_class: "lan" }),
  });
  await calm.ui.refresh(); await settle();
  assert.equal(box(calm).querySelector(".pair-approve-caution"), null);
});

test("S3: the matching code posts approve+code+label, confirms and strips ?r=", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID + "&v=7");
  const posts = [];
  ctx.wire.on("POST", APPROVE_PATH, (call) => {
    posts.push(call);
    return { status: 200, json: { status: "approved", label: "tablet", expires_at: null, collect_grace_s: 30 } };
  });
  const { ui, history, clock } = ctx;
  await ui.refresh(); await settle();
  const root = box(ctx);
  const label = root.querySelector(".pair-approve-label");
  label.value = "tablet";
  label.dispatch("input");
  byClass(root, "pair-approve-choice").find((b) => b.textContent === "AB23CD").dispatch("click");
  await settle();
  assert.equal(posts.length, 1);
  assert.equal(posts[0].options.headers.Authorization, "Bearer tok-1");
  assert.equal(posts[0].options.headers["content-type"], "application/json");
  assert.deepEqual(JSON.parse(posts[0].options.body), { decision: "approve", code: "AB23CD", label: "tablet" });
  assert.match(allText(root.querySelector(".pair-approve")), /«tablet» ya puede usar Brain/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0, "the challenge is gone");
  assert.deepEqual(history.calls.map((h) => h.url), ["/?v=7"], "only ?r= is stripped");
  assert.deepEqual(clock.live(), [], "the countdown stopped");
});

test("S3: end to end — the approver's tap hands the token to the asker's next poll", async () => {
  const brain = { status: "pending", label: null };
  const asker = askerUI();
  asker.wire.on("GET", "/devices", () => ({
    status: 200,
    json: asker.storage.items[TOKEN_KEY]
      ? { enforced: true, current: brain.label, devices: [] }
      : { enforced: true, current: null, devices: [] },
  }));
  asker.wire.on("GET", REQUEST_PATH, () => (brain.status === "approved"
    ? { status: 200, json: { status: "approved", token: "tok-fresh", label: brain.label, expires_at: null } }
    : { status: 200, json: { status: "pending", expires_in_s: 118 } }));
  const approver = approverUI("?r=" + PUBLIC_ID);
  approver.wire.on("GET", APPROVE_PATH, () => ({
    status: 200,
    json: {
      asker: REQUEST_OK.asker, network_class: "lan", caution: false, claim: "unknown",
      expires_in_s: 119, choices: ["ZZ99QQ", REQUEST_OK.code, "KK11MM"], status: brain.status,
    },
  }));
  approver.wire.on("POST", APPROVE_PATH, (call) => {
    const body = JSON.parse(call.options.body);
    if (body.decision === "deny") { brain.status = "refused"; return { status: 200, json: { status: "refused" } }; }
    if (body.code !== REQUEST_OK.code) { brain.status = "refused"; return { status: 409, json: { error: "wrong-code" } }; }
    brain.status = "approved";
    brain.label = body.label;
    return { status: 200, json: { status: "approved", label: body.label, expires_at: null, collect_grace_s: 30 } };
  });

  await asker.ui.startRequest();        /* the asker shows the code */
  asker.clock.advance(2000); await settle();   /* pending */
  await approver.ui.refresh(); await settle();   /* the approver opened ?r= */
  byClass(box(approver), "pair-approve-choice")
    .find((b) => b.textContent === REQUEST_OK.code).dispatch("click");
  await settle();
  assert.equal(brain.status, "approved");

  asker.clock.advance(2000); await settle();   /* the asker's next poll collects the token */
  assert.equal(asker.storage.items[TOKEN_KEY], "tok-fresh");
  assert.deepEqual(asker.events, ["paired:" + REQUEST_OK.asker]);
  assert.equal(asker.ui.isPaired(), true);
});

test("S4: a decoy tap posts once, shows «Código incorrecto» and leaves zero active controls", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID);
  const posts = [];
  ctx.wire.on("POST", APPROVE_PATH, (call) => {
    posts.push(call);
    return { status: 409, json: { error: "wrong-code", detail: "incorrect code; request terminated" } };
  });
  const { ui } = ctx;
  await ui.refresh(); await settle();
  const root = box(ctx);
  byClass(root, "pair-approve-choice").find((b) => b.textContent === "ZZ99QQ").dispatch("click");
  await settle();
  assert.equal(posts.length, 1);
  assert.deepEqual(JSON.parse(posts[0].options.body), { decision: "approve", code: "ZZ99QQ", label: "Chrome on Android" });
  const card = root.querySelector(".pair-approve");
  assert.match(allText(card), /Código incorrecto/);
  assert.match(allText(card), /anulada/, "the request is dead");
  assert.equal(byClass(root, "pair-approve-choice").length, 0, "no code buttons remain");
  assert.equal(root.querySelector(".pair-approve-deny"), null);
  assert.equal(root.querySelector(".pair-approve-label"), null);
  await ui.answerApprove("AB23CD");
  assert.equal(posts.length, 1, "nothing can be answered after the kill");
});

test("S5: «No es mi dispositivo» posts deny and ends the request", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID);
  const posts = [];
  ctx.wire.on("POST", APPROVE_PATH, (call) => {
    posts.push(call);
    return { status: 200, json: { status: "refused" } };
  });
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  root.querySelector(".pair-approve-deny").dispatch("click");
  await settle();
  assert.equal(posts.length, 1);
  assert.deepEqual(JSON.parse(posts[0].options.body), { decision: "deny" });
  assert.equal(posts[0].options.headers.Authorization, "Bearer tok-1");
  assert.match(allText(root.querySelector(".pair-approve")), /no entró/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
  assert.equal(root.querySelector(".pair-approve-deny"), null);
});

test("S6: a 404 view is the honest gone state with zero active controls", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID, { view: { detail: "not found" }, viewStatus: 404 });
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  assert.match(allText(root.querySelector(".pair-approve")), /terminó/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
  assert.equal(root.querySelector(".pair-approve-deny"), null);
  assert.deepEqual(ctx.clock.live(), []);
});

test("S6: an already-ended view (status expired, no choices) is gone too", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID, {
    view: { asker: "Unknown", network_class: "lan", caution: false, claim: "unknown", expires_in_s: 0, choices: [], status: "expired" },
  });
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  assert.match(allText(root.querySelector(".pair-approve")), /terminó/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
});

test("S6: a 409 expired on answer is gone, and the URL is stripped", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID);
  ctx.wire.on("POST", APPROVE_PATH, () => ({ status: 409, json: { error: "expired", detail: "pairing request expired" } }));
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  byClass(root, "pair-approve-choice")[0].dispatch("click");
  await settle();
  assert.match(allText(root.querySelector(".pair-approve")), /terminó/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
  assert.deepEqual(ctx.history.calls.map((h) => h.url), ["/"]);
});

test("S6: the countdown reaching zero ends the challenge before anything is sent", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID, { view: Object.assign({}, APPROVE_VIEW, { expires_in_s: 2 }) });
  const { ui, wire, clock } = ctx;
  await ui.refresh(); await settle();
  clock.advance(2000); await settle();
  const root = box(ctx);
  assert.match(allText(root.querySelector(".pair-approve")), /terminó/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
  assert.equal(root.querySelector(".pair-approve-deny"), null);
  assert.equal(wire.calls.filter((c) => c.method === "POST").length, 0);
});

test("S3: a blank label never posts; a duplicate label keeps the challenge open", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID);
  const posts = [];
  ctx.wire.on("POST", APPROVE_PATH, (call) => {
    posts.push(call);
    return { status: 409, json: { error: "duplicate-label", detail: "device label already in use" } };
  });
  await ctx.ui.refresh(); await settle();
  let root = box(ctx);
  let label = root.querySelector(".pair-approve-label");
  label.value = "   ";
  label.dispatch("input");
  byClass(root, "pair-approve-choice")[1].dispatch("click");
  await settle();
  assert.equal(posts.length, 0, "a blank label sends nothing");
  assert.ok(box(ctx).querySelector(".pair-approve-name-error"), "the label error shows");

  root = box(ctx);
  label = root.querySelector(".pair-approve-label");
  label.value = "móvil";
  label.dispatch("input");
  byClass(root, "pair-approve-choice")[1].dispatch("click");
  await settle();
  assert.equal(posts.length, 1);
  assert.deepEqual(JSON.parse(posts[0].options.body), { decision: "approve", code: "AB23CD", label: "móvil" });
  assert.equal(byClass(box(ctx), "pair-approve-choice").length, 3, "the challenge stays open");
  assert.match(allText(box(ctx).querySelector(".pair-approve-name-error")), /en uso/);
});

test("S6: a view the device may not read (403) is forbidden, never an open challenge", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID, { view: { detail: "dispositivo no emparejado" }, viewStatus: 403 });
  await ctx.ui.refresh(); await settle();
  const root = box(ctx);
  assert.match(allText(root.querySelector(".pair-approve")), /no puede dejar entrar/);
  assert.equal(byClass(root, "pair-approve-choice").length, 0);
});

test("the approver card keeps the typed label across a re-render", async () => {
  const ctx = approverUI("?r=" + PUBLIC_ID);
  await ctx.ui.refresh(); await settle();
  let label = box(ctx).querySelector(".pair-approve-label");
  label.value = "tablet del salón";
  label.dispatch("input");
  ctx.ui.render();
  label = box(ctx).querySelector(".pair-approve-label");
  assert.equal(label.value, "tablet del salón");
});

/* ---- S10: contracts ---- */

test("S10: pairing.js never writes through an HTML sink", () => {
  const src = fs.readFileSync(
    path.join(__dirname, "..", "..", "src", "herdr_brain", "static", "pairing.js"), "utf8");
  for (const sink of [".innerHTML", "insertAdjacentHTML", ".outerHTML", "document.write"]) {
    assert.ok(!src.includes(sink), "pairing.js must not contain " + sink);
  }
});

test("S10: the poll secret rides the header seam only — never a URL anywhere", async () => {
  const ctx = askerUI();
  ctx.wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "pending", expires_in_s: 118 } }));
  ctx.wire.on("DELETE", REQUEST_PATH, () => ({ status: 200, json: { status: "cancelled" } }));
  await ctx.ui.startRequest();
  ctx.clock.advance(2000); await settle();
  await ctx.ui.cancelRequest();
  for (const call of ctx.wire.calls) {
    assert.equal(call.url.includes(POLL_SECRET), false, call.url);
    assert.equal((call.options.body || "").includes(POLL_SECRET), false);
  }
  const headerCalls = ctx.wire.calls.filter((c) => c.options.headers[PAIR_POLL_HEADER] === POLL_SECRET);
  assert.equal(headerCalls.length, 2, "poll + cancel carry the header");
});

test("P132-58: tr() rides window.I18N.t when app.js injected no t, and the built-in Spanish when the key is missing", async () => {
  const ctx = makePairUI({ location: makeLocation() });
  ctx.wire.on("GET", "/devices", () => ({ status: 200, json: { enforced: false, current: null, devices: [] } }));
  globalThis.I18N = { t: (key) => (key === "pair.ask_start" ? "Request approval from another device" : key) };
  try {
    await ctx.ui.refresh(); await settle();
    const root = box(ctx);
    assert.equal(root.querySelector(".pair-ask-start").textContent, "Request approval from another device");
    assert.match(root.querySelector(".pair-status").textContent, /Sin emparejar/, "missing keys fall back");
  } finally {
    delete globalThis.I18N;
  }
});

test("P132-58: an injected t wins over the global dictionary", async () => {
  const ctx = makePairUI({
    location: makeLocation(),
    t: (key) => (key === "pair.ask_start" ? "injected" : key),
  });
  ctx.wire.on("GET", "/devices", () => ({ status: 200, json: { enforced: false, current: null, devices: [] } }));
  globalThis.I18N = { t: (key) => (key === "pair.ask_start" ? "global" : key) };
  try {
    await ctx.ui.refresh(); await settle();
    assert.equal(box(ctx).querySelector(".pair-ask-start").textContent, "injected");
  } finally {
    delete globalThis.I18N;
  }
});

test("P132-58: the es dictionary renders the P132-58 cards byte-identical to the built-in Spanish", async () => {
  const es = require("../../src/herdr_brain/static/i18n/es.js");
  const esT = (key) => (Object.prototype.hasOwnProperty.call(es, key) ? es[key] : key);
  async function renderAsker(t) {
    const ctx = askerUI({ t });
    ctx.wire.on("GET", REQUEST_PATH, () => ({ status: 200, json: { status: "pending", expires_in_s: 118 } }));
    await ctx.ui.startRequest();
    ctx.clock.advance(1000); await settle();
    return allText(box(ctx));
  }
  async function renderApprover(t) {
    const view = Object.assign({}, APPROVE_VIEW, { claim: "remote" });
    const plain = makePairUI({ location: makeLocation("?r=" + PUBLIC_ID), t });
    plain.storage.items[TOKEN_KEY] = "tok-1";
    plain.wire.on("GET", "/devices", () => ({ status: 200, json: PAIRED_DEVICES }));
    plain.wire.on("GET", APPROVE_PATH, () => ({ status: 200, json: view }));
    await plain.ui.refresh(); await settle();
    return allText(box(plain));
  }
  assert.equal(await renderAsker(esT), await renderAsker(undefined));
  assert.equal(await renderApprover(esT), await renderApprover(undefined));
});

/* ---- P132-59: the QR pairing deep link (?pair=<code>) ----
 *
 * `herdr-brain pair` prints <url>?pair=<code> (and a QR of it). An
 * UNPAIRED device that opens it gets the claim form revealed with the
 * code pre-filled and focused; the address bar forgets the one-time
 * code at once (history.replaceState drops ONLY `pair`). */

const PAIR_CODE = "AB23CD45";

/* The unpaired device that opened ?pair=<code>. */
function pairLinkUI(search, overrides) {
  const history = makeHistory();
  const ctx = makePairUI(Object.assign({
    location: makeLocation(search), history,
  }, overrides));
  ctx.wire.on("GET", "/devices", () => ({
    status: 200, json: { enforced: true, current: null, devices: [] },
  }));
  ctx.history = history;
  return ctx;
}

test("P132-59 S1: an unpaired device with ?pair= reveals the form with the code pre-filled and focused", async () => {
  const ctx = pairLinkUI("?pair=" + PAIR_CODE);
  await ctx.ui.refresh(); await settle();
  const input = box(ctx).querySelector(".pair-code");
  assert.ok(input, "the claim form is rendered");
  assert.equal(input.value, PAIR_CODE, "the code from the link is pre-filled");
  assert.equal(input.focused, true, "the code input holds the caret");
  assert.equal(box(ctx).scrollCalls.length >= 1, true, "the card is scrolled into view");
  assert.ok(ctx.events.includes("open-settings"), "Ajustes opens on the pairing card");
});

test("P132-59 S1: the pre-fill survives a re-render until the claim is submitted", async () => {
  const ctx = pairLinkUI("?pair=" + PAIR_CODE);
  await ctx.ui.refresh(); await settle();
  assert.equal(box(ctx).querySelector(".pair-code").value, PAIR_CODE);
  /* The boot /devices answer (or any later refresh) rebuilds the card:
   * the link's code must not vanish with the old input. */
  await ctx.ui.refresh(); await settle();
  assert.equal(box(ctx).querySelector(".pair-code").value, PAIR_CODE);
});

test("P132-59 S1: a paired device opening ?pair= gets no pre-filled form and no error", async () => {
  const ctx = pairLinkUI("?pair=" + PAIR_CODE);
  ctx.storage.items[TOKEN_KEY] = "tok-1";
  ctx.wire.on("GET", "/devices", () => ({ status: 200, json: PAIRED_DEVICES }));
  await ctx.ui.refresh(); await settle();
  assert.equal(box(ctx).querySelector(".pair-code"), null, "a paired card has no claim form");
  assert.equal(ctx.events.includes("open-settings"), false, "nothing yanks Ajustes open");
  assert.equal(ctx.events.includes("paired:" + "móvil"), false, "the link never pairs anything");
});

test("P132-59 S2: without ?pair= the code input stays empty", async () => {
  const ctx = pairLinkUI("");
  await ctx.ui.refresh(); await settle();
  assert.equal(box(ctx).querySelector(".pair-code").value, "");
  assert.equal(box(ctx).querySelector(".pair-code").focused, undefined);
  assert.equal(ctx.events.includes("open-settings"), false);
});

test("P132-59 S2: a code-shaped value only — junk never lands in the input", async () => {
  const ctx = pairLinkUI("?pair=%3Cscript%3Ealert(1)%3C%2Fscript%3E");
  await ctx.ui.refresh(); await settle();
  assert.equal(box(ctx).querySelector(".pair-code").value, "");
  assert.equal(box(ctx).querySelector(".pair-code").focused, undefined);
});

test("P132-59 S3: ?pair= is stripped from the URL at once, keeping every other query parameter", async () => {
  const ctx = pairLinkUI("?pair=" + PAIR_CODE + "&v=7");
  /* Stripped the moment the module read it — before /devices settles —
   * so the one-time code never lingers in history or a screenshot. */
  assert.deepEqual(ctx.history.calls.map((h) => h.url), ["/?v=7"], "only ?pair= is stripped");
  await ctx.ui.refresh(); await settle();
  assert.equal(ctx.history.calls.length, 1, "one replaceState, never a second");
  assert.equal(box(ctx).querySelector(".pair-code").value, PAIR_CODE, "the code was read first");
});

test("P132-59 S3: the strip composes with ?r= (the approver link survives byte-for-byte)", () => {
  const ctx = pairLinkUI("?pair=" + PAIR_CODE + "&r=" + PUBLIC_ID);
  assert.deepEqual(ctx.history.calls.map((h) => h.url), ["/?r=" + PUBLIC_ID]);
});

test("P132-59 S3: a lone ?pair= leaves a clean path and the hash fragment stays last", () => {
  const lone = pairLinkUI("?pair=" + PAIR_CODE);
  assert.deepEqual(lone.history.calls.map((h) => h.url), ["/"]);
  const hashed = pairLinkUI("", { location: Object.assign(makeLocation("?pair=" + PAIR_CODE), { hash: "#ajustes" }) });
  assert.deepEqual(hashed.history.calls.map((h) => h.url), ["/#ajustes"]);
  const trailing = pairLinkUI("?pair=" + PAIR_CODE + "&v=7&");
  assert.deepEqual(trailing.history.calls.map((h) => h.url), ["/?v=7"], "no dangling & or =");
});

test("P132-59 S3: without ?pair= the boot never rewrites the address bar", async () => {
  const ctx = pairLinkUI("?v=7");
  await ctx.ui.refresh(); await settle();
  assert.deepEqual(ctx.history.calls, []);
});

test("P132-59 S3: the strip still happens when /devices never answers", async () => {
  const ctx = pairLinkUI("?pair=" + PAIR_CODE);
  ctx.wire.on("GET", "/devices", () => ({ status: 500, json: {} }));
  await ctx.ui.refresh(); await settle();
  assert.deepEqual(ctx.history.calls.map((h) => h.url), ["/"], "the code left the URL regardless");
  assert.equal(box(ctx).querySelector(".pair-code"), null, "no state settled, no form to pre-fill");
});
