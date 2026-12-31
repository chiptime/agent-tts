/* node --test suite for the active push subscriptions line in Ajustes
 * (P132-62b, S1).
 *
 * The card reads GET /push/subscriptions ONLY when Ajustes opens
 * (pushUI.refresh()) and after a subscribe/unsubscribe mutation — never
 * at construction (zero boot traffic). Every dynamic string — device,
 * endpoint_host, last_status, the empty state and the error note — is
 * written with textContent; this fake DOM traps any innerHTML write so
 * a markup payload can never become a node. The wire shape is pinned:
 * only the allowlisted projection fields are rendered, never an
 * endpoint path/token or key the server should never have sent. */

const test = require("node:test");
const assert = require("node:assert");
const { createPushUI } = require("../../src/herdr_brain/static/push.js");

/* ---- fake DOM (test infrastructure, push.test.js subset + innerHTML trap) ---- */

let innerHTMLWrites = 0;

function makeNode() {
  const node = {
    attributes: {},
    children: [],
    textContent: "",
    disabled: false,
    listeners: {},
    classList: {
      add(c) { node.attributes["class"] = ((node.attributes["class"] || "") + " " + c).trim(); },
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
    get firstChild() { return node.children[0] || null; },
    removeChild(child) {
      const i = node.children.indexOf(child);
      if (i >= 0) node.children.splice(i, 1);
      return child;
    },
    setAttribute(name, value) { node.attributes[name] = String(value); },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    dispatch(type, event) { (node.listeners[type] || []).forEach((fn) => fn(event)); },
  };
  Object.defineProperty(node, "innerHTML", {
    set() { innerHTMLWrites++; },
    get() { return ""; },
  });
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

/* Routes by path so the order of the parallel refreshes never matters. */
function makeRequest(routes) {
  const calls = [];
  const request = (url, options) => {
    calls.push({ url, options: options || {} });
    const next = routes[url] || { status: 200, json: {} };
    if (next.abort) return Promise.reject(new Error("network"));
    const status = next.status === undefined ? 200 : next.status;
    return Promise.resolve({
      status,
      ok: status >= 200 && status < 300,
      json: () => Promise.resolve(next.json),
    });
  };
  return { request, calls };
}

const PUBLIC_KEY = "BJyWsP1xktp0JFgftGcYQf5P1O_r-WnpHwX4xkyY4BWalHuNcl9j3TZpIeRHAl6gxlIIkG6RRIllcOXY8Rt7m7M";
const SUBSCRIPTION = {
  endpoint: "https://push.example.invalid/f/abc",
  keys: { p256dh: "BIGPUBLICKEY", auth: "AUTHKEY" },
};

function makeUI(routes, overrides) {
  const http = makeRequest(routes);
  const doc = makeDoc();
  const toasts = [];
  const pushManager = {
    getSubscription: () => Promise.resolve(null),
    subscribe: () => Promise.resolve({ toJSON: () => SUBSCRIPTION, endpoint: SUBSCRIPTION.endpoint }),
  };
  const ui = createPushUI(Object.assign({
    request: http.request,
    doc,
    getRegistration: () => Promise.resolve({ pushManager }),
    notificationPermission: () => "granted",
    requestPermission: () => Promise.resolve("granted"),
    showToast: (text, ms) => toasts.push({ text, ms }),
  }, overrides));
  return { ui, http, doc, toasts };
}

function byClass(node, className, found = []) {
  for (const child of node.children || []) {
    if ((child.attributes["class"] || "").split(/\s+/).includes(className)) found.push(child);
    byClass(child, className, found);
  }
  return found;
}

function text(node) {
  const own = typeof node.textContent === "string" ? node.textContent : "";
  return (node.children || []).map(text).join("") + (node.children && node.children.length ? "" : own);
}

function subsCalls(http) {
  return http.calls.filter((c) => c.url === "/push/subscriptions");
}

const ROWS = {
  subscriptions: [
    { id: "a1b2", device: "Pixel 8", endpoint_host: "fcm.googleapis.com", last_status: "ok",
      created_at: 1.0, last_at: 2.0, failures: 0 },
    { id: "c3d4", device: "", endpoint_host: "web.push.apple.com", last_status: "failing",
      created_at: 1.0, last_at: 0.0, failures: 3 },
  ],
};

function defaultRoutes(extra) {
  return Object.assign({
    "/push/key": { json: { enabled: true, public_key: PUBLIC_KEY } },
    "/push/snooze": { json: { muted_until_ms: null, muted: false } },
    "/push/cache-watch": { json: { panes: [], global_enabled: false } },
    "/push/subscriptions": { json: ROWS },
  }, extra || {});
}

/* ---- S1: loads only on refresh, renders with textContent, refreshes on mutation ---- */

test("construction makes zero requests; refresh() reads GET /push/subscriptions once, no-store", async () => {
  const { ui, http } = makeUI(defaultRoutes());
  assert.strictEqual(http.calls.length, 0, "createPushUI must not touch the network");
  await ui.refresh();
  const reads = subsCalls(http);
  assert.strictEqual(reads.length, 1);
  assert.strictEqual(reads[0].options.method, undefined, "a plain GET");
  assert.strictEqual(reads[0].options.cache, "no-store");
});

test("renders device, endpoint_host and last_status per row with textContent (allowlist only)", async () => {
  const { ui, http, doc } = makeUI(defaultRoutes({
    "/push/subscriptions": { json: { subscriptions: [
      Object.assign({}, ROWS.subscriptions[0], {
        endpoint: "https://fcm.googleapis.com/f/SECRET-TOKEN-PATH", keys: { auth: "AUTH-SECRET" },
        device_token: "BEARER-SECRET", last_status: "ok",
      }),
    ] } },
  }));
  innerHTMLWrites = 0;
  await ui.refresh();
  assert.ok(subsCalls(http).length === 1);
  const rows = byClass(doc.getElementById("push-box"), "push-subs-row");
  assert.strictEqual(rows.length, 1);
  const rowText = text(rows[0]);
  assert.ok(rowText.includes("Pixel 8"), "device rendered: " + rowText);
  assert.ok(rowText.includes("fcm.googleapis.com"), "endpoint_host rendered: " + rowText);
  assert.ok(byClass(rows[0], "push-subs-status")[0].attributes["data-status"] === "ok");
  for (const secret of ["SECRET-TOKEN-PATH", "AUTH-SECRET", "BEARER-SECRET", "https://"]) {
    assert.ok(!rowText.includes(secret), "never rendered: " + secret);
  }
  assert.strictEqual(innerHTMLWrites, 0, "textContent only");
});

test("a row without a device label gets the fallback label; every status maps to a word", async () => {
  const { ui, doc } = makeUI(defaultRoutes({
    "/push/subscriptions": { json: { subscriptions: [
      ROWS.subscriptions[1],
      { id: "e5", device: "Tablet", endpoint_host: "h.example", last_status: "unconfirmed" },
      { id: "f6", device: "Watch", endpoint_host: "h.example", last_status: "weird-status" },
    ] } },
  }));
  await ui.refresh();
  const rows = byClass(doc.getElementById("push-box"), "push-subs-row");
  assert.strictEqual(rows.length, 3);
  const fallback = byClass(rows[0], "push-subs-device")[0].textContent;
  assert.ok(fallback && fallback.length > 0 && fallback !== "", "a fallback label, not blank");
  assert.strictEqual(byClass(rows[0], "push-subs-status")[0].attributes["data-status"], "failing");
  assert.strictEqual(byClass(rows[1], "push-subs-status")[0].attributes["data-status"], "unconfirmed");
  assert.ok(byClass(rows[1], "push-subs-status")[0].textContent.length > 0, "status has a word");
  assert.strictEqual(byClass(rows[2], "push-subs-status")[0].attributes["data-status"], "unknown",
    "an unrecognised status is labelled unknown, never shown as ok");
});

test("empty subscriptions shows the honest empty state only after the load", async () => {
  const { ui, doc } = makeUI(defaultRoutes({ "/push/subscriptions": { json: { subscriptions: [] } } }));
  const root = doc.getElementById("push-box");
  assert.strictEqual(byClass(root, "push-subs-empty").length, 0, "nothing before the load");
  await ui.refresh();
  const empty = byClass(root, "push-subs-empty");
  assert.strictEqual(empty.length, 1);
  assert.ok(text(empty[0]).length > 0);
  assert.strictEqual(byClass(root, "push-subs-row").length, 0);
});

test("a 403 (unpaired) shows an inline alert with the server detail and NOT the empty state", async () => {
  const { ui, doc } = makeUI(defaultRoutes({
    "/push/subscriptions": { status: 403, json: { detail: "empareja este dispositivo" } },
  }));
  await ui.refresh();
  const root = doc.getElementById("push-box");
  const errs = byClass(root, "push-subs-error");
  assert.strictEqual(errs.length, 1);
  assert.strictEqual(errs[0].attributes["role"], "alert");
  assert.ok(text(errs[0]).includes("empareja este dispositivo"), text(errs[0]));
  assert.strictEqual(byClass(root, "push-subs-empty").length, 0, "no fake empty OK");
  assert.strictEqual(byClass(root, "push-subs-row").length, 0);
});

test("a network failure shows an inline error and never the empty state", async () => {
  const { ui, doc } = makeUI(defaultRoutes({ "/push/subscriptions": { abort: true } }));
  await ui.refresh();
  const root = doc.getElementById("push-box");
  assert.strictEqual(byClass(root, "push-subs-error").length, 1);
  assert.strictEqual(byClass(root, "push-subs-empty").length, 0);
});

test("a malformed payload is an error, never an empty list that reads as 'nothing subscribed'", async () => {
  const { ui, doc } = makeUI(defaultRoutes({ "/push/subscriptions": { json: { nope: 1 } } }));
  await ui.refresh();
  const root = doc.getElementById("push-box");
  assert.strictEqual(byClass(root, "push-subs-error").length, 1);
  assert.strictEqual(byClass(root, "push-subs-empty").length, 0);
});

test("a markup payload in device/endpoint_host/status is inert text (S1 textContent, S3 spirit)", async () => {
  const { ui, doc } = makeUI(defaultRoutes({
    "/push/subscriptions": { json: { subscriptions: [
      { id: "x", device: '<img src=x onerror="window.__pwned=1">', endpoint_host: "<b>host</b>",
        last_status: "<script>1</script>" },
    ] } },
  }));
  innerHTMLWrites = 0;
  await ui.refresh();
  const row = byClass(doc.getElementById("push-box"), "push-subs-row")[0];
  assert.ok(text(row).includes('<img src=x onerror="window.__pwned=1">'), "literal text");
  assert.strictEqual(innerHTMLWrites, 0);
});

test("enable() re-reads the subscriptions after the subscribe mutation", async () => {
  const routes = defaultRoutes({ "/push/subscribe": { json: { ok: true } } });
  const { ui, http } = makeUI(routes);
  await ui.refresh();
  assert.strictEqual(subsCalls(http).length, 1);
  await ui.enable(makeNode());
  assert.strictEqual(subsCalls(http).length, 2, "one more read after subscribe");
});

test("disable() re-reads the subscriptions after the unsubscribe mutation", async () => {
  const routes = defaultRoutes({
    "/push/subscribe": { json: { ok: true } },
    "/push/unsubscribe": { json: { ok: true } },
  });
  const { ui, http } = makeUI(routes);
  await ui.refresh();
  await ui.enable(makeNode());
  const before = subsCalls(http).length;
  await ui.disable(makeNode());
  assert.strictEqual(subsCalls(http).length, before + 1, "one more read after unsubscribe");
});

test("a denied permission never reaches the server, so the list is NOT re-read", async () => {
  const routes = defaultRoutes();
  const { ui, http } = makeUI(routes, { requestPermission: () => Promise.resolve("denied") });
  await ui.refresh();
  const before = subsCalls(http).length;
  await ui.enable(makeNode());
  assert.strictEqual(subsCalls(http).length, before, "no mutation, no extra read");
  assert.strictEqual(http.calls.filter((c) => c.url === "/push/subscribe").length, 0);
});
