/* node --test suite for the PWA Web Push card (S5).
 *
 * The fake DOM implements only the surface push.js touches (the same
 * plain-object approach as pairing.test.js: no jsdom, no dependencies).
 * The seams are injected exactly as app.js wires them, so the suite
 * pins the wire shapes: GET /push/key, POST /push/subscribe with the
 * PushManager's subscription, POST /push/unsubscribe, POST /push/test —
 * and the enable flow's permission + registration order. */

const test = require("node:test");
const assert = require("node:assert");
const { createPushUI } = require("../../src/herdr_brain/static/push.js");

/* ---- fake DOM (test infrastructure, pairing.test.js subset) ---- */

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
    querySelector() { return null; },
    querySelectorAll() { return []; },
    focus() {},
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

function makeRequest() {
  const calls = [];
  const responder = { queue: [] };
  const request = (url, options) => {
    calls.push({ url, options: options || {} });
    /* P132-62b: refresh() and the subscribe/unsubscribe flows also read
     * GET /push/subscriptions. These tests never speak about that list
     * (push-subscriptions-ui.test.js does), so the read gets a fixed
     * answer OFF the queue and the queued replies stay aligned. */
    const next = url === "/push/subscriptions"
      ? { status: 200, json: { subscriptions: [] } }
      : (responder.queue.shift() || { status: 200, json: {} });
    return Promise.resolve({
      status: next.status,
      ok: next.status >= 200 && next.status < 300,
      json: () => Promise.resolve(next.json),
    });
  };
  return { request, calls, responder };
}

const SUBSCRIPTION = {
  endpoint: "https://push.example.invalid/f/abc",
  keys: { p256dh: "BIGPUBLICKEY", auth: "AUTHKEY" },
};

function makePushManager(subscribeResult) {
  const calls = { subscribe: [], getSubscription: 0, unsubscribe: 0 };
  const pushManager = {
    getSubscription() {
      calls.getSubscription++;
      return Promise.resolve(null);
    },
    subscribe(options) {
      calls.subscribe.push(options);
      return Promise.resolve(
        Object.assign({ toJSON: () => SUBSCRIPTION }, subscribeResult || SUBSCRIPTION)
      );
    },
  };
  return { pushManager, calls };
}

function makeUI(overrides) {
  const http = makeRequest();
  const doc = makeDoc();
  const toasts = [];
  const registration = makePushManager();
  let permission = "granted";
  const ui = createPushUI(Object.assign({
    request: http.request,
    doc,
    getRegistration: () => Promise.resolve({ pushManager: registration.pushManager }),
    notificationPermission: () => permission,
    requestPermission: () => Promise.resolve(permission),
    showToast: (text, ms) => toasts.push({ text, ms }),
  }, overrides));
  return { ui, http, doc, toasts, registration, setPermission: (p) => { permission = p; } };
}

function findButton(root, className) {
  const walk = (node) => {
    for (const child of node.children || []) {
      if (child.attributes["class"] === className) return child;
      const found = walk(child);
      if (found) return found;
    }
    return null;
  };
  return walk(root);
}

/* ---- refresh / render ---- */

test("refresh restores an existing matching browser subscription after reopening", async () => {
  const made = makeUI();
  made.registration.pushManager.getSubscription = () => Promise.resolve(
    existingSubscription("BRAINKEY", made.registration.calls)
  );
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "BRAINKEY" } }];
  await made.ui.refresh();
  assert.equal(made.ui.state().endpoint, SUBSCRIPTION.endpoint);
  assert.ok(findButton(made.doc.getElementById("push-box"), "push-test"));
  assert.deepEqual(made.http.calls.map((call) => call.url), ["/push/key", "/push/snooze", "/push/cache-watch", "/push/subscriptions"]);
});

test("refresh does not trust a subscription for another server key", async () => {
  const made = makeUI();
  made.registration.pushManager.getSubscription = () => Promise.resolve(
    existingSubscription("OTHERKEY", made.registration.calls)
  );
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "BRAINKEY" } }];
  await made.ui.refresh();
  assert.equal(made.ui.state().endpoint, null);
  assert.equal(findButton(made.doc.getElementById("push-box"), "push-test"), null);
});

test("a stale refresh cannot restore a subscription after disable", async () => {
  const made = makeUI();
  let finishRead;
  made.ui.state().endpoint = SUBSCRIPTION.endpoint;
  made.registration.pushManager.getSubscription = () => new Promise((resolve) => { finishRead = resolve; });
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "BRAINKEY" } }];
  const refreshing = made.ui.refresh();
  while (!finishRead) await new Promise((resolve) => setImmediate(resolve));
  made.registration.pushManager.getSubscription = () => Promise.resolve({ unsubscribe: () => Promise.resolve(true) });
  await made.ui.disable({ disabled: false });
  finishRead(existingSubscription("BRAINKEY", made.registration.calls));
  await refreshing;
  assert.equal(made.ui.state().endpoint, null);
});

test("refresh reads /push/key and renders the card", async () => {
  const { ui, doc } = makeUI();
  ui.state().serverKeys = null;
  const http = makeRequest();
  http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
  ];
  const card = createPushUI({ request: http.request, doc });
  await card.refresh();
  assert.equal(http.calls[0].url, "/push/key");
  const root = doc.getElementById("push-box");
  assert.ok(root.children.length > 0);
});

test("a brain that could not create keys renders the doctor hint and no buttons", async () => {
  const { doc } = makeUI();
  const http = makeRequest();
  http.responder.queue = [{ status: 200, json: { enabled: false, public_key: null } }];
  const card = createPushUI({ request: http.request, doc });
  await card.refresh();
  const root = doc.getElementById("push-box");
  const texts = root.children.map((c) => c.textContent).join(" ");
  assert.match(texts, /no pudo crear sus claves de push/);
  assert.equal(findButton(root, "push-actions"), null);
});

/* ---- enable ---- */

test("enable asks permission, subscribes with the public key and posts", async () => {
  const made = makeUI();
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },  // refresh
    { status: 200, json: { muted_until_ms: null, muted: false } },    // snooze
    { status: 200, json: { panes: [], global_enabled: false } },      // cache-watch
    { status: 200, json: { endpoint: SUBSCRIPTION.endpoint } },       // subscribe
  ];
  await made.ui.refresh();

  const outcome = await made.ui.enable(findButton(
    made.doc.getElementById("push-box"), "push-enable"
  ));

  assert.equal(outcome, "ok");
  const call = made.http.calls.find((c) => c.url === "/push/subscribe");
  assert.equal(call.options.method, "POST");
  const body = JSON.parse(call.options.body);
  assert.equal(body.endpoint, SUBSCRIPTION.endpoint);
  assert.deepEqual(body.keys, SUBSCRIPTION.keys);
  // The VAPID key reached PushManager as bytes derived from the base64.
  const options = made.registration.calls.subscribe[0];
  assert.equal(options.userVisibleOnly, true);
  assert.ok(options.applicationServerKey instanceof Uint8Array);
  assert.ok(options.applicationServerKey.length > 0);
  assert.equal(made.ui.state().endpoint, SUBSCRIPTION.endpoint);
});

test("a denied permission keeps the card off and explains", async () => {
  const made = makeUI();
  made.setPermission("denied");
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
  ];
  await made.ui.refresh();

  const outcome = await made.ui.enable(findButton(
    made.doc.getElementById("push-box"), "push-enable"
  ));

  assert.equal(outcome, null);
  assert.match(made.toasts[0].text, /no se pudieron activar los avisos/i);
  assert.equal(made.registration.calls.subscribe.length, 0);
});

test("a refused subscription (422) surfaces the server detail", async () => {
  const made = makeUI();
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 422, json: { detail: "subscription needs keys.p256dh and keys.auth" } },
  ];
  await made.ui.refresh();
  await made.ui.enable(findButton(
    made.doc.getElementById("push-box"), "push-enable"
  ));
  assert.match(made.toasts[0].text, /keys\.p256dh/);
  assert.equal(made.ui.state().endpoint, null);
});

/* ---- disable ---- */

test("disable unsubscribes the server first, then the browser", async () => {
  const made = makeUI();
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { endpoint: SUBSCRIPTION.endpoint } },
    { status: 200, json: { ok: true } },
  ];
  await made.ui.refresh();
  await made.ui.enable(findButton(
    made.doc.getElementById("push-box"), "push-enable"
  ));

  const removed = { unsubscribed: false };
  const ui2 = createPushUI({
    request: made.http.request,
    doc: made.doc,
    getRegistration: () => Promise.resolve({
      pushManager: {
        getSubscription: () => Promise.resolve({
          unsubscribe: () => { removed.unsubscribed = true; return Promise.resolve(true); },
        }),
      },
    }),
    notificationPermission: () => "granted",
    requestPermission: () => Promise.resolve("granted"),
    showToast: () => {},
  });
  // Seed the second UI with an active endpoint via enable state.
  ui2.state().endpoint = SUBSCRIPTION.endpoint;
  ui2.state().publicKey = "PUBKEY";

  const outcome = await ui2.disable(findButton(
    made.doc.getElementById("push-box"), "push-disable"
  ));

  assert.equal(outcome, "ok");
  const call = made.http.calls.find((c) => c.url === "/push/unsubscribe");
  assert.deepEqual(JSON.parse(call.options.body), { endpoint: SUBSCRIPTION.endpoint });
  assert.equal(removed.unsubscribed, true);
  assert.equal(ui2.state().endpoint, null);
});

/* ---- test ---- */

test("sendTest posts /push/test and reports the sent count", async () => {
  const made = makeUI();
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { endpoint: SUBSCRIPTION.endpoint } },
    { status: 200, json: { sent: 2 } },
  ];
  await made.ui.refresh();
  await made.ui.enable(findButton(
    made.doc.getElementById("push-box"), "push-enable"
  ));

  await made.ui.sendTest(findButton(
    made.doc.getElementById("push-box"), "push-test"
  ));

  const call = made.http.calls.find((c) => c.url === "/push/test");
  assert.equal(call.options.method, "POST");
  assert.match(made.toasts[made.toasts.length - 1].text, /2/);
});

test("a zero-count test is reported honestly", async () => {
  const made = makeUI();
  made.http.responder.queue = [
    { status: 200, json: { sent: 0 } },
  ];
  made.ui.state().endpoint = "https://push.example.invalid/x";
  made.ui.state().publicKey = "PUBKEY";
  made.ui.state().serverKeys = true;
  made.ui.render();  // seed the card with the active-subscription shape
  await made.ui.sendTest(findButton(
    made.doc.getElementById("push-box"), "push-test"
  ));
  assert.match(made.toasts[0].text, /No se envió nada/);
});

/* ---- a subscription issued for another key is replaced ---- */

function keyBytes(b64url) {
  const padding = "=".repeat((4 - (b64url.length % 4)) % 4);
  return Uint8Array.from(Buffer.from((b64url + padding).replace(/-/g, "+").replace(/_/g, "/"), "base64"));
}

function existingSubscription(serverKeyB64, calls) {
  return Object.assign({
    toJSON: () => SUBSCRIPTION,
    options: { applicationServerKey: serverKeyB64 === null ? null : keyBytes(serverKeyB64).buffer },
    unsubscribe() { calls.unsubscribe++; return Promise.resolve(true); },
  }, SUBSCRIPTION);
}

async function enableWithExisting(existingKey) {
  const made = makeUI();
  const calls = made.registration.calls;
  made.registration.pushManager.getSubscription = () => {
    calls.getSubscription++;
    return Promise.resolve(existingSubscription(existingKey, calls));
  };
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "BRAINKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { endpoint: SUBSCRIPTION.endpoint } },
  ];
  await made.ui.refresh();
  const outcome = await made.ui.enable(findButton(made.doc.getElementById("push-box"), "push-enable"));
  return { made, calls, outcome };
}

test("an existing subscription for the brain's own key is reused", async () => {
  const { calls, outcome } = await enableWithExisting("BRAINKEY");
  assert.equal(outcome, "ok");
  assert.equal(calls.unsubscribe, 0);
  assert.equal(calls.subscribe.length, 0);
});

test("an existing subscription for another server key is replaced", async () => {
  const { calls, outcome } = await enableWithExisting("OTHERKEY");
  assert.equal(outcome, "ok");
  assert.equal(calls.unsubscribe, 1);
  assert.equal(calls.subscribe.length, 1);
  assert.deepEqual(Array.from(calls.subscribe[0].applicationServerKey), Array.from(keyBytes("BRAINKEY")));
});

test("a subscription that does not expose its key is replaced, never trusted", async () => {
  const { calls, outcome } = await enableWithExisting(null);
  assert.equal(outcome, "ok");
  assert.equal(calls.unsubscribe, 1);
  assert.equal(calls.subscribe.length, 1);
});

test("a single-bit key mismatch replaces the old subscription", async () => {
  const changed = new Uint8Array(keyBytes("BRAINKEY"));
  changed[0] ^= 1;
  const { calls, outcome } = await enableWithExisting(Buffer.from(changed).toString("base64url"));
  assert.equal(outcome, "ok");
  assert.equal(calls.unsubscribe, 1);
  assert.equal(calls.subscribe.length, 1);
  assert.deepEqual(Array.from(calls.subscribe[0].applicationServerKey), Array.from(keyBytes("BRAINKEY")));
});

test("denied permission never mutates an existing subscription or the server", async () => {
  const made = makeUI();
  made.setPermission("denied");
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "BRAINKEY" } },
  ];
  await made.ui.refresh();
  const outcome = await made.ui.enable(findButton(made.doc.getElementById("push-box"), "push-enable"));
  assert.equal(outcome, null);
  assert.equal(made.registration.calls.getSubscription, 0);
  assert.equal(made.registration.calls.unsubscribe, 0);
  assert.equal(made.registration.calls.subscribe.length, 0);
  assert.deepEqual(made.http.calls.map((call) => call.url), ["/push/key", "/push/snooze", "/push/cache-watch", "/push/subscriptions"]);
});

/* ---- PN-08 S3: per-kind switches ----
 * The card gains one switch per notification kind (done muteable alone,
 * every kind ON by default). Preferences live in the page's localStorage
 * and ride a {type:"push-prefs"} message to the service worker — which
 * applies them WITHOUT any credential. */

function makeStorage(initial) {
  const store = Object.assign({}, initial);
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    _dump: store,
  };
}

function findToggles(root) {
  const found = {};
  const walk = (node) => {
    for (const child of node.children || []) {
      const kind = child.attributes["data-kind"];
      if (child.attributes["class"] === "push-kind-toggle" && kind) found[kind] = child;
      walk(child);
    }
  };
  walk(root);
  return found;
}

function makePrefsUI(storage) {
  const posted = [];
  const made = makeUI({
    storage: storage || makeStorage(),
    getRegistration: () => Promise.resolve({
      active: { postMessage: (msg) => posted.push(msg) },
    }),
  });
  return { made, posted };
}

test("the card renders one switch per kind, every kind ON by default", async () => {
  const { made } = makePrefsUI();
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "PUBKEY" } }];
  await made.ui.refresh();
  const toggles = findToggles(made.doc.getElementById("push-box"));
  assert.deepEqual(Object.keys(toggles).sort(), [
    "blocked", "cache-warn", "cleared", "done", "error",
    "gate", "send-error", "send-no_start", "send-stalled",
  ]);
  for (const kind of Object.keys(toggles)) {
    assert.equal(toggles[kind].checked, true, kind + " defaults on");
  }
});

test("without server keys there is nothing to mute — no switches", async () => {
  const { made } = makePrefsUI();
  made.http.responder.queue = [{ status: 200, json: { enabled: false, public_key: null } }];
  await made.ui.refresh();
  const root = made.doc.getElementById("push-box");
  assert.deepEqual(Object.keys(findToggles(root)), []);
});

test("muting done persists locally and tells the service worker, cred-free", async () => {
  const storage = makeStorage();
  const { made, posted } = makePrefsUI(storage);
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "PUBKEY" } }];
  await made.ui.refresh();
  const toggles = findToggles(made.doc.getElementById("push-box"));
  toggles.done.checked = false;
  toggles.done.dispatch("change", {});
  await new Promise((resolve) => setImmediate(resolve));  // the worker post rides a tick

  const saved = JSON.parse(storage.getItem("herdr-push-prefs"));
  assert.deepEqual(saved, { kinds: { done: false } });
  assert.equal(posted.length, 1);
  assert.equal(posted[0].type, "push-prefs");
  assert.deepEqual(posted[0].prefs, { kinds: { done: false } });
});

test("stored mutes survive a reload: the card renders them unchecked", async () => {
  const storage = makeStorage({ "herdr-push-prefs": JSON.stringify({ kinds: { done: false } }) });
  const { made } = makePrefsUI(storage);
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "PUBKEY" } }];
  await made.ui.refresh();
  const toggles = findToggles(made.doc.getElementById("push-box"));
  assert.equal(toggles.done.checked, false);
  assert.equal(toggles.blocked.checked, true);
});

test("a corrupt stored preference degrades to every kind on", async () => {
  const storage = makeStorage({ "herdr-push-prefs": "{not json" });
  const { made } = makePrefsUI(storage);
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "PUBKEY" } }];
  await made.ui.refresh();
  const toggles = findToggles(made.doc.getElementById("push-box"));
  assert.equal(toggles.done.checked, true);
});

test("re-enabling done clears its mute entry and keeps others", async () => {
  const storage = makeStorage({ "herdr-push-prefs": JSON.stringify({ kinds: { done: false, cleared: false } }) });
  const { made, posted } = makePrefsUI(storage);
  made.http.responder.queue = [{ status: 200, json: { enabled: true, public_key: "PUBKEY" } }];
  await made.ui.refresh();
  const toggles = findToggles(made.doc.getElementById("push-box"));
  toggles.done.checked = true;
  toggles.done.dispatch("change", {});
  await new Promise((resolve) => setImmediate(resolve));  // the worker post rides a tick
  assert.deepEqual(JSON.parse(storage.getItem("herdr-push-prefs")), { kinds: { cleared: false } });
  assert.deepEqual(posted[0].prefs, { kinds: { cleared: false } });
});

/* ---- PN-08 S4: subscription health, from existing contracts ----
 * The only contract that measures delivery health is POST /push/test
 * → {sent}. The card persists that round trip (count + when) and shows
 * it as a persistent line, so the operator can judge health without
 * firing another test — no new server field, no new endpoint. */

function makeHealthUI(storage, nowMs) {
  let clock = nowMs || 1000000;
  const made = makeUI({
    storage: storage || makeStorage(),
    now: () => clock,
  });
  return { made, storage: made.ui ? storage : storage, tick: (ms) => { clock += ms; } };
}

function findHealth(root) {
  const walk = (node) => {
    for (const child of node.children || []) {
      if (child.attributes["class"] === "push-health") return child;
      const found = walk(child);
      if (found) return found;
    }
    return null;
  };
  return walk(root);
}

test("a successful test leaves a persistent health line on the card", async () => {
  const storage = makeStorage();
  const { made } = makeHealthUI(storage);
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { endpoint: SUBSCRIPTION.endpoint } },
    { status: 200, json: { sent: 2 } },
  ];
  await made.ui.refresh();
  await made.ui.enable(findButton(made.doc.getElementById("push-box"), "push-enable"));
  await made.ui.sendTest(findButton(made.doc.getElementById("push-box"), "push-test"));

  const line = findHealth(made.doc.getElementById("push-box"));
  assert.ok(line, "the card shows the last round trip");
  assert.match(line.textContent, /2/);
  assert.match(line.textContent, /0s/);  // just happened
  assert.deepEqual(
    JSON.parse(storage.getItem("herdr-push-health")),
    { sent: 2, at: 1000000 }
  );
});

test("the health line survives a reload and ages honestly", async () => {
  const storage = makeStorage({
    "herdr-push-health": JSON.stringify({ sent: 3, at: 1000000 }),
  });
  let clock = 1065000;  // 65 s later
  const made = makeUI({ storage, now: () => clock });
  made.ui.state().serverKeys = true;
  made.ui.state().endpoint = SUBSCRIPTION.endpoint;
  made.ui.render();
  const line = findHealth(made.doc.getElementById("push-box"));
  assert.ok(line);
  assert.match(line.textContent, /3/);
  assert.match(line.textContent, /65s/);
});

test("without a round trip there is no health line — honest absence", async () => {
  const { made } = makeHealthUI(makeStorage());
  made.ui.state().serverKeys = true;
  made.ui.render();
  assert.equal(findHealth(made.doc.getElementById("push-box")), null);
});

test("a failed test writes nothing to the health record", async () => {
  const storage = makeStorage();
  const { made } = makeHealthUI(storage);
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { endpoint: SUBSCRIPTION.endpoint } },
  ];
  await made.ui.refresh();
  await made.ui.enable(findButton(made.doc.getElementById("push-box"), "push-enable"));
  made.http.responder.queue = [{ status: 0, json: {} }];
  await made.ui.sendTest(findButton(made.doc.getElementById("push-box"), "push-test"));
  assert.equal(storage.getItem("herdr-push-health"), null);
  assert.equal(findHealth(made.doc.getElementById("push-box")), null);
});

test("a zero-device round trip is recorded honestly too", async () => {
  const storage = makeStorage();
  const { made } = makeHealthUI(storage);
  made.ui.state().endpoint = SUBSCRIPTION.endpoint;
  made.ui.state().publicKey = "PUBKEY";
  made.ui.state().serverKeys = true;
  made.ui.render();
  made.http.responder.queue = [{ status: 200, json: { sent: 0 } }];
  await made.ui.sendTest(findButton(made.doc.getElementById("push-box"), "push-test"));
  const line = findHealth(made.doc.getElementById("push-box"));
  assert.ok(line, "0 devices reached is health information");
  assert.match(line.textContent, /0/);
});

/* ---- P132-61: Snooze / Do Not Disturb (server-backed) ---- */

function findByClass(root, className) {
  const found = [];
  const walk = (node) => {
    for (const child of node.children || []) {
      const classes = (child.attributes["class"] || "").split(/\s+/);
      if (classes.includes(className)) found.push(child);
      walk(child);
    }
  };
  walk(root);
  return found;
}

test("snooze card renders 3 presets when unmuted and fetches /push/snooze", async () => {
  const nowMs = 1_700_000_000_000;
  const made = makeUI({ now: () => nowMs });
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
  ];
  await made.ui.refresh();
  const root = made.doc.getElementById("push-box");
  const presets = findByClass(root, "push-snooze-preset");
  assert.deepEqual(
    presets.map((b) => b.attributes["data-preset"]),
    ["30m", "1h", "4h"]
  );
  assert.equal(findByClass(root, "push-snooze-resume").length, 0);
  assert.deepEqual(made.http.calls.map((c) => c.url), ["/push/key", "/push/snooze", "/push/cache-watch", "/push/subscriptions"]);
});

test("snooze preset posts until = now + durationMs and shows role=status + Reanudar", async () => {
  const nowMs = 1_700_000_000_000;
  const made = makeUI({ now: () => nowMs });
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { muted_until_ms: nowMs + 30 * 60 * 1000, muted: true } },
  ];
  await made.ui.refresh();
  const root = made.doc.getElementById("push-box");
  const btn30 = findByClass(root, "push-snooze-preset")[0];
  btn30.dispatch("click", {});
  await new Promise((resolve) => setImmediate(resolve));

  const post = made.http.calls.find((c) => c.options.method === "POST" && c.url === "/push/snooze");
  assert.ok(post);
  assert.deepEqual(JSON.parse(post.options.body), { until: nowMs + 30 * 60 * 1000 });
  const statuses = findByClass(root, "push-snooze-status");
  assert.equal(statuses.length, 1);
  assert.equal(statuses[0].attributes.role, "status");
  assert.match(statuses[0].textContent, /Silenciado hasta las/);
  assert.equal(findByClass(root, "push-snooze-resume").length, 1);
  assert.equal(findByClass(root, "push-snooze-preset").length, 0);
});

test("snooze Reanudar posts {until: null} and restores presets", async () => {
  const nowMs = 1_700_000_000_000;
  const made = makeUI({ now: () => nowMs });
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: nowMs + 60 * 60 * 1000, muted: true } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
  ];
  await made.ui.refresh();
  const root = made.doc.getElementById("push-box");
  const resumeBtn = findByClass(root, "push-snooze-resume")[0];
  assert.ok(resumeBtn);
  resumeBtn.dispatch("click", {});
  await new Promise((resolve) => setImmediate(resolve));

  const post = made.http.calls.find((c) => c.options.method === "POST" && c.url === "/push/snooze");
  assert.deepEqual(JSON.parse(post.options.body), { until: null });
  assert.equal(findByClass(root, "push-snooze-preset").length, 3);
  assert.equal(findByClass(root, "push-snooze-status").length, 0);
});

test("snooze HTTP error preserves previous state and renders inline alert", async () => {
  const nowMs = 1_700_000_000_000;
  const made = makeUI({ now: () => nowMs });
  made.http.responder.queue = [
    { status: 200, json: { enabled: true, public_key: "PUBKEY" } },
    { status: 200, json: { muted_until_ms: null, muted: false } },
    { status: 200, json: { panes: [], global_enabled: false } },
    { status: 500, json: { detail: "store down" } },
  ];
  await made.ui.refresh();
  const root = made.doc.getElementById("push-box");
  await made.ui.setSnooze(nowMs + 30 * 60 * 1000);

  assert.equal(made.ui.state().snooze.muted, false);
  assert.equal(findByClass(root, "push-snooze-preset").length, 3);
  const errs = findByClass(root, "push-snooze-error");
  assert.equal(errs.length, 1);
  assert.equal(errs[0].attributes.role, "alert");
  assert.match(errs[0].textContent, /store down/);
});

test("stale GET /push/snooze cannot overwrite a newer POST /push/snooze", async () => {
  const nowMs = 1_700_000_000_000;
  let resolveStaleGet;
  const calls = [];
  const doc = makeDoc();
  const ui = createPushUI({
    doc,
    now: () => nowMs,
    getRegistration: () => Promise.resolve(null),
    notificationPermission: () => "granted",
    request: (url, opts) => {
      calls.push({ url, opts: opts || {} });
      if (url === "/push/key") {
        return Promise.resolve({
          status: 200,
          ok: true,
          json: () => Promise.resolve({ enabled: true, public_key: "PUBKEY" }),
        });
      }
      if (url === "/push/snooze" && (!opts || opts.method !== "POST")) {
        return new Promise((resolve) => { resolveStaleGet = resolve; });
      }
      return Promise.resolve({
        status: 200,
        ok: true,
        json: () => Promise.resolve({ muted_until_ms: nowMs + 3600000, muted: true }),
      });
    },
  });

  const refreshing = ui.refresh();
  let ticks = 0;
  while (!resolveStaleGet && ticks++ < 20) await new Promise((resolve) => setImmediate(resolve));
  assert.ok(resolveStaleGet, "expected GET /push/snooze to be issued");
  await ui.setSnooze(nowMs + 3600000);
  resolveStaleGet({
    status: 200,
    ok: true,
    json: () => Promise.resolve({ muted_until_ms: null, muted: false }),
  });
  await refreshing;
  assert.equal(ui.state().snooze.muted, true);
  assert.equal(ui.state().snooze.mutedUntilMs, nowMs + 3600000);
});
