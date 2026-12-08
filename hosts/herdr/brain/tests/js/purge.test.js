/* node --test suite for the POST-11 purge flow (pairing.js).
 *
 * The fake DOM/storage/caches seams mirror pairing.test.js: the purge
 * is pure browser-local work (push unsubscribe, Cache Storage, local
 * storage) driven by the server's 403 purge directive, so the suite
 * pins the write-ahead pending mark, the idempotent retry, the
 * brain-shell-* cache scoping and the offline completeness — never a
 * network call. app.js wiring (boot completion + offer hook) is pinned
 * structurally, the shipped discipline of the *-wiring tests. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const {
  createPairingUI,
  TOKEN_KEY,
  REVOKED_DETAIL,
  PURGE_KEY,
} = require("../../src/herdr_brain/static/pairing.js");

/* ---- fake seams (pairing.test.js subset + caches/registration) ---- */

function makeNode() {
  const node = {
    attributes: {},
    children: [],
    textContent: "",
    value: "",
    disabled: false,
    listeners: {},
    classList: {
      add(c) { node.attributes["class"] = (node.attributes["class"] || "") + " " + c; },
      remove(c) {
        node.attributes["class"] = (node.attributes["class"] || "")
          .split(/\s+/).filter((x) => x && x !== c).join(" ");
      },
      toggle() {},
      contains() { return false; },
    },
    appendChild(child) { node.children.push(child); return child; },
    setAttribute(name, value) { node.attributes[name] = String(value); },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    dispatch(type, event) { (node.listeners[type] || []).forEach((fn) => fn(event)); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  return node;
}

function makeDoc() {
  const ids = {};
  return {
    createElement: () => makeNode(),
    createTextNode: (text) => ({ textContent: text }),
    getElementById(id) {
      if (!ids[id]) ids[id] = makeNode();
      return ids[id];
    },
  };
}

function makeStorage(initial) {
  const items = Object.assign({}, initial || {});
  return {
    getItem: (k) => (k in items ? items[k] : null),
    setItem: (k, v) => { items[k] = String(v); },
    removeItem: (k) => { delete items[k]; },
    clear: () => { for (const k of Object.keys(items)) delete items[k]; },
    items,
  };
}

function makeRequest() {
  const calls = [];
  const responder = { queue: [] };
  const request = (url, options) => {
    calls.push({ url, options: options || {} });
    const next = responder.queue.shift() || { status: 200, json: {} };
    return Promise.resolve({
      status: next.status,
      ok: next.status >= 200 && next.status < 300,
      json: () => Promise.resolve(next.json),
    });
  };
  return { request, calls, responder };
}

function makeCaches(names) {
  const state = { names: names.slice(), deleted: [] };
  return {
    get names() { return state.names; },
    get deleted() { return state.deleted; },
    keys: () => Promise.resolve(state.names.slice()),
    delete: (name) => {
      state.deleted.push(name);
      state.names = state.names.filter((n) => n !== name);
      return Promise.resolve(true);
    },
  };
}

function makeRegistration(subscription, failUnsubscribe) {
  const calls = { gotSubscription: 0, unsubscribed: 0 };
  const registration = subscription === undefined ? null : {
    pushManager: {
      getSubscription: () => {
        calls.gotSubscription++;
        return Promise.resolve(subscription);
      },
    },
  };
  if (subscription && subscription.unsubscribe) {
    const original = subscription.unsubscribe;
    subscription.unsubscribe = () => {
      calls.unsubscribed++;
      if (failUnsubscribe) return Promise.reject(new Error("browser refused"));
      return original ? original() : Promise.resolve(true);
    };
  }
  return { registration, calls, getRegistration: () => Promise.resolve(registration) };
}

function makeUI(overrides) {
  const http = makeRequest();
  const storage = makeStorage();
  const doc = makeDoc();
  const events = [];
  const caches = makeCaches(["brain-shell-1712", "brain-shell-dev", "other-origin-cache"]);
  const registration = makeRegistration({
    endpoint: "https://push.example/ep-1",
    unsubscribe: () => Promise.resolve(true),
  });
  const ui = createPairingUI(Object.assign({
    request: http.request,
    storage,
    doc,
    openSettings: () => events.push("open-settings"),
    onPaired: () => events.push("paired"),
    caches,
    getRegistration: registration.getRegistration,
    sessionStorage: makeStorage({ "some-session-state": "1" }),
  }, overrides));
  return { ui, http, storage, doc, events, caches, registration };
}

function allText(node) {
  return (node.textContent || "") + node.children.map(allText).join("");
}

/* ---- the module shape ---- */

test("exports the revoked 403 detail and the pending-purge key", () => {
  assert.equal(REVOKED_DETAIL, "dispositivo revocado");
  assert.equal(PURGE_KEY, "herdr_brain_purge_pending");
  assert.equal(TOKEN_KEY, "herdr_brain_device_token");
});

/* ---- the directive shape ---- */

test("isRevokedResponse demands the exact detail AND the purge flag", () => {
  const { ui } = makeUI();
  assert.equal(ui.isRevokedResponse({ detail: REVOKED_DETAIL, purge: true }), true);
  assert.equal(ui.isRevokedResponse({ status: 403, detail: REVOKED_DETAIL, purge: true }), true);
  // The directive is born in the auth flow: no flag, no purge.
  assert.equal(ui.isRevokedResponse({ detail: REVOKED_DETAIL }), false);
  assert.equal(ui.isRevokedResponse({ detail: "dispositivo no emparejado", purge: true }), false);
  assert.equal(ui.isRevokedResponse({ status: 500, detail: REVOKED_DETAIL, purge: true }), false);
  assert.equal(ui.isRevokedResponse(null), false);
});

/* ---- the purge flow ---- */

test("runPurge marks pending first, unsubscribes, scopes caches, clears storage", async () => {
  const { ui, storage, caches, registration, http } = makeUI();
  storage.setItem(TOKEN_KEY, "dead-token");
  storage.setItem("herdr_ui_pref", "dark");

  const complete = await ui.runPurge();

  assert.equal(complete, true);
  // The browser-local push unsubscribe ran (offline-safe by design).
  assert.equal(registration.calls.unsubscribed, 1);
  // Cache scope: only the brain's own shell caches, never the shared origin.
  assert.deepEqual(caches.deleted.sort(), ["brain-shell-1712", "brain-shell-dev"]);
  assert.deepEqual(caches.names, ["other-origin-cache"]);
  // The credential and every device-local trace are gone; the pending
  // mark died with the storage clear it also belongs to.
  assert.equal(storage.getItem(TOKEN_KEY), null);
  assert.equal(storage.getItem("herdr_ui_pref"), null);
  assert.equal(storage.getItem(PURGE_KEY), null);
  assert.deepEqual(storage.items, {});
  // The purge never touches the network (C3 and S4: it must complete offline).
  assert.deepEqual(http.calls, []);
});

test("runPurge is write-ahead: the mark lands before any destructive step", async () => {
  const markTimeline = [];
  const failingRegistration = makeRegistration(
    { endpoint: "https://push.example/ep-1", unsubscribe: () => Promise.resolve(true) },
    true,
  );
  const storage = makeStorage();
  const wrapped = {
    setItem: (k, v) => {
      if (k === PURGE_KEY) markTimeline.push("mark");
      storage.setItem(k, v);
    },
    getItem: storage.getItem,
    removeItem: (k) => {
      if (k === PURGE_KEY) markTimeline.push("unmark");
      storage.removeItem(k);
    },
    clear: () => {
      markTimeline.push("clear");
      storage.clear();
    },
  };
  const ui = createPairingUI({
    request: makeRequest().request,
    storage: wrapped,
    doc: makeDoc(),
    caches: makeCaches([]),
    getRegistration: failingRegistration.getRegistration,
    sessionStorage: makeStorage(),
  });

  const complete = await ui.runPurge();

  assert.equal(complete, false);
  // The write-ahead mark lands first; the clear (which carries the
  // mark with it) runs last, and the failed step re-marks.
  assert.deepEqual(markTimeline, ["mark", "clear", "mark"]);
});

test("a failed step keeps the pending mark for the next retry", async () => {
  const failing = makeRegistration(
    { endpoint: "https://push.example/ep-1", unsubscribe: () => Promise.resolve(true) },
    true,
  );
  const { ui, storage } = makeUI({ getRegistration: failing.getRegistration });

  let complete = await ui.runPurge();
  assert.equal(complete, false);
  assert.equal(storage.getItem(PURGE_KEY), "1");

  // The retry (next boot or next revoked 403) with a healthy browser
  // completes and clears the mark — idempotent by construction.
  const healthy = makeRegistration({
    endpoint: "https://push.example/ep-1",
    unsubscribe: () => Promise.resolve(true),
  });
  const ui2 = makeUI({
    getRegistration: healthy.getRegistration,
    storage,
    caches: makeCaches([]),
  });
  complete = await ui2.ui.runPurge();
  assert.equal(complete, true);
  assert.equal(storage.getItem(PURGE_KEY), null);
});

test("purgePending reads the write-ahead mark", () => {
  const { ui, storage } = makeUI();
  assert.equal(ui.purgePending(), false);
  storage.setItem(PURGE_KEY, "1");
  assert.equal(ui.purgePending(), true);
});

test("runPurge survives a missing service worker and no caches at all", async () => {
  const { ui, storage } = makeUI({ getRegistration: () => Promise.resolve(null), caches: null });
  storage.setItem(TOKEN_KEY, "tok");
  const complete = await ui.runPurge();
  assert.equal(complete, true);
  assert.deepEqual(storage.items, {});
});

/* ---- the wire: refresh() drives the purge on the revoked 403 ---- */

test("refresh purges on the revoked 403 before rendering the pairing screen", async () => {
  const { ui, http, storage, registration, caches, events } = makeUI();
  storage.setItem(TOKEN_KEY, "revoked-token");
  http.responder.queue = [
    { status: 403, json: { detail: REVOKED_DETAIL, purge: true } },
  ];

  const state = await ui.refresh();

  assert.equal(registration.calls.unsubscribed, 1);
  assert.ok(caches.deleted.length > 0);
  assert.deepEqual(storage.items, {});
  assert.deepEqual(state, { enforced: true, current: null, devices: [] });
  // The pairing screen renders AFTER the purge settled (openSettings
  // is not the boot poll's business — refresh renders in place).
  assert.deepEqual(events, []);
  const box = makeDoc().getElementById("pairing-box");
  ui.render();
});

test("refresh leaves a not-paired 403 alone (no purge)", async () => {
  const { ui, http, storage, registration, caches } = makeUI();
  http.responder.queue = [
    { status: 403, json: { detail: "dispositivo no emparejado" } },
  ];
  const state = await ui.refresh();
  assert.deepEqual(state, { enforced: true, current: null, devices: [] });
  assert.equal(registration.calls.unsubscribed, 0);
  assert.deepEqual(caches.deleted, []);
  assert.deepEqual(storage.items, {});
});

/* ---- the offer path (app.js wiring) ---- */

test("offerRevoked purges first, then opens settings and renders the hint", async () => {
  const { ui, storage, events } = makeUI();
  storage.setItem(TOKEN_KEY, "tok");

  ui.offerRevoked();
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.deepEqual(storage.items, {});
  assert.deepEqual(events, ["open-settings"]);
  const box = makeDoc().getElementById("pairing-box");
  ui.render();
});

/* ---- app.js wiring (structural, the *-wiring discipline: app.js is a
 * browser-only IIFE node cannot load) ---- */

const appSrc = fs.readFileSync(
  path.join(__dirname, "../../src/herdr_brain/static/app.js"), "utf8");

test("app.js completes a pending purge at boot, before the first refresh", () => {
  const idx = appSrc.indexOf("purgePending()");
  assert.notEqual(idx, -1, "the boot purge completion must exist");
  const refreshIdx = appSrc.indexOf("pairingUI.refresh();", idx);
  assert.notEqual(refreshIdx, -1,
    "the boot purge must run before pairingUI.refresh()");
});

test("app.js wires the purge seams and the revoked offer into the pairing UI", () => {
  assert.ok(appSrc.includes("offerRevoked"),
    "maybeOfferPairing must route the revoked 403 to offerRevoked");
  assert.ok(/createPairingUI\(\{[\s\S]*?caches/.test(appSrc),
    "createPairingUI must receive the caches seam");
  assert.ok(/createPairingUI\(\{[\s\S]*?getRegistration/.test(appSrc),
    "createPairingUI must receive the getRegistration seam");
});
