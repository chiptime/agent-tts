/* node --test suite for the PWA device pairing module.
 *
 * The fake DOM implements only the surface pairing.js touches (the same
 * plain-object approach as toast.test.js: no jsdom, no dependencies).
 * The HTTP seam is injected exactly as app.js wires it, so the suite
 * pins the wire shapes: POST /pair {code,label} -> {token,label} plus
 * the additive {recovered,backup} the corrupt-registry recovery rides
 * (parity wave 2 S2), GET /devices -> {enforced,current,devices},
 * POST /devices/revoke. */

const test = require("node:test");
const assert = require("node:assert");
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
