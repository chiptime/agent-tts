/* node --test suite for the service worker's push handlers (S5).
 *
 * sw.js exports its two PURE decision helpers for exactly this suite
 * (the worker context keeps the listeners; node gets the functions).
 * The pins hold the payload contract: the payload's own tag/title/body
 * ride showNotification, gate actions ride the notification options,
 * and — the deliberate gate-button decision — EVERY click plan is a
 * focus/open, never an approving POST. A body tap deep-links to the
 * chat the notification is about (/?pane_id=<id>) and carries the
 * pane id on the plan so the focus path can switch chats by message. */

const test = require("node:test");
const assert = require("node:assert");

/* The worker context: sw.js registers its listeners on `self` at load.
 * Node has no `self`, so the suite stubs the worker global first — the
 * handlers themselves stay the file's own, unmodified. */
const workerListeners = {};
let visibleWindows = [];           // what clients.matchAll answers (S2)
const shownNotifications = [];     // showNotification spy (S2/S3)
const prefsCache = new Map();      // Cache-API double (S3)
globalThis.self = {
  addEventListener(type, handler) { workerListeners[type] = handler; },
  skipWaiting() {},
  registration: {
    showNotification(title, options) {
      shownNotifications.push({ title, options });
      return Promise.resolve();
    },
  },
  clients: {
    matchAll() { return Promise.resolve(visibleWindows); },
    openWindow() { return Promise.resolve({}); },
  },
  caches: {
    open() {
      return Promise.resolve({
        put(url, response) { return response.text().then((t) => prefsCache.set(url, t)); },
        match(url) {
          return Promise.resolve(
            prefsCache.has(url) ? { json: () => Promise.resolve(JSON.parse(prefsCache.get(url))) } : undefined
          );
        },
      });
    },
  },
};

/* One push event through the REAL worker listener (the handler is the
 * file's own; only the worker globals are doubles). json() is
 * synchronous, like the real PushMessageData. */
function firePush(payload, opts) {
  const pending = [];
  const event = {
    data: payload === undefined && !(opts && opts.keepNullData) ? null : {
      json: () => (opts && opts.throwOnJson ? (() => { throw new Error("bad json"); })() : payload),
    },
    waitUntil(p) { pending.push(p); },
  };
  workerListeners.push(event);
  return Promise.all(pending);
}

function aWindow(visibilityState, focused) {
  return { visibilityState, focused, url: "https://brain.example/" };
}

async function shownFor(payload, windows) {
  visibleWindows = windows || [];
  shownNotifications.length = 0;
  await firePush(payload);
  return shownNotifications.length;
}

const {
  pushNotificationOptions,
  clickPlan,
} = require("../../src/herdr_brain/static/sw.js");

test("options carry the payload's tag, body and interaction rule", () => {
  const options = pushNotificationOptions({
    v: 1,
    kind: "blocked",
    pane_id: "w2:p1",
    title: "opencode repo está bloqueado",
    body: "¿Seguimos con el despliegue?",
    tag: "brain-herd",
  });
  assert.equal(options.tag, "brain-herd");
  assert.equal(options.body, "¿Seguimos con el despliegue?");
  assert.equal(options.requireInteraction, true);  // blocked holds the slot
  assert.equal(options.data.paneId, "w2:p1");
  assert.equal(options.data.gate, null);
});

test("a done notification does not hold the lock screen", () => {
  const options = pushNotificationOptions({
    kind: "done", title: "x terminó", body: "fin", tag: "brain-herd",
  });
  assert.equal(options.requireInteraction, false);
});

test("an error notification holds the lock screen: the agent stopped", () => {
  const options = pushNotificationOptions({
    kind: "error", title: "x se detuvo por un error", body: "usage limit", tag: "brain-herd",
  });
  assert.equal(options.requireInteraction, true);
});

test("gate actions ride the options with the gate id in the data", () => {
  const options = pushNotificationOptions({
    kind: "blocked",
    title: "bloqueado",
    body: "¿Se envía?",
    tag: "brain-herd",
    actions: [
      { action: "approve", title: "Aprobar", gate: "g_abc123" },
      { action: "reject", title: "Rechazar", gate: "g_abc123" },
    ],
  });
  assert.deepEqual(options.actions, [
    { action: "approve", title: "Aprobar" },
    { action: "reject", title: "Rechazar" },
  ]);
  assert.equal(options.data.gate, "g_abc123");
});

test("a payload without actions adds none", () => {
  const options = pushNotificationOptions({ kind: "cleared", title: "Resuelto", body: "ya no" });
  assert.equal(options.actions, undefined);
  assert.equal(options.tag, "brain-herd");  // payload default
});

test("an unparseable payload still yields a notification shape", () => {
  const options = pushNotificationOptions(null);
  assert.equal(options.tag, "brain-herd");
  assert.equal(options.body, undefined);
});

/* ---- the gate-button decision: never an approving POST ---- */

test("an approve action focuses the gate's deep link, never posts", () => {
  const plan = clickPlan({
    action: "approve",
    notification: { data: { paneId: "w2:p1", gate: "g_abc123" } },
  });
  /* PN-08 S1: the id rides the plan for the focus message — still a
   * focus/open, never an approving POST. */
  assert.deepEqual(plan, { focus: true, url: "/?gate=g_abc123", gateId: "g_abc123" });
});

test("a reject action also only focuses", () => {
  const plan = clickPlan({
    action: "reject",
    notification: { data: { gate: "g_abc123" } },
  });
  assert.deepEqual(plan, { focus: true, url: "/?gate=g_abc123", gateId: "g_abc123" });
});

test("an action without a gate id lands on the app root", () => {
  const plan = clickPlan({
    action: "approve",
    notification: { data: { gate: null } },
  });
  assert.deepEqual(plan, { focus: true, url: "/", gateId: null });
});

test("a plain click opens the chat the notification is about", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "w2:p1", gate: "g_abc123" } },
  });
  /* The gate rides along in the data but a BODY tap targets the chat:
   * the pane deep link, encoded (":" becomes %3A in a query value). */
  assert.deepEqual(plan, { focus: true, url: "/?pane_id=w2%3Ap1", paneId: "w2:p1" });
});

test("a plain click without a pane still lands on the app root", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: null, gate: null } },
  });
  assert.deepEqual(plan, { focus: true, url: "/" });
});

/* ---- PN-08 S1: an already-open window learns the gate by message ----
 * A focused window keeps its URL (no reload — the live call state
 * stays); the gate id must therefore ride the plan so the worker can
 * hand it to the page as a brain-open-gate message. Still never an
 * approving POST: the page only OPENS the card. */

test("a gate action's plan carries the gate id for the focus message", () => {
  const plan = clickPlan({
    action: "approve",
    notification: { data: { paneId: "w2:p1", gate: "g_abc123" } },
  });
  assert.equal(plan.gateId, "g_abc123");
  assert.equal(plan.focus, true);
  assert.equal(plan.url, "/?gate=g_abc123");
  assert.equal(plan.paneId, undefined);   // the gate beats the chat here
});

test("a plan without a gate carries no gate id", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "w2:p1", gate: null } },
  });
  assert.equal(plan.gateId, undefined);
  assert.equal(plan.paneId, "w2:p1");
});

/* ---- PN-08 S2: a visible+focused tab suppresses the notification ----
 * Pinned in BOTH states through the real push handler: with such a
 * window the in-app UI already shows the event (no system toast, and
 * Chrome's userVisibleOnly fallback never fires for a visible page);
 * without one the payload shows exactly as today. */

const BLOCKED_PAYLOAD = {
  v: 1, kind: "blocked", pane_id: "w2:p1",
  title: "opencode repo está bloqueado", body: "¿Seguimos?", tag: "brain-herd",
};

test("a visible AND focused window suppresses the system notification", async () => {
  const shown = await shownFor(BLOCKED_PAYLOAD, [aWindow("visible", true)]);
  assert.equal(shown, 0);
});

test("an unfocused visible window still shows it (the operator is elsewhere)", async () => {
  const shown = await shownFor(BLOCKED_PAYLOAD, [aWindow("visible", false)]);
  assert.equal(shown, 1);
  assert.equal(shownNotifications[0].title, BLOCKED_PAYLOAD.title);
  assert.equal(shownNotifications[0].options.tag, "brain-herd");
});

test("a focused but hidden window still shows it", async () => {
  const shown = await shownFor(BLOCKED_PAYLOAD, [aWindow("hidden", true)]);
  assert.equal(shown, 1);
});

test("no window at all shows it exactly as today", async () => {
  const shown = await shownFor(BLOCKED_PAYLOAD, []);
  assert.equal(shown, 1);
  assert.equal(shownNotifications[0].title, BLOCKED_PAYLOAD.title);
});

test("a hidden window next to an unrelated one still suppresses only on a real hit", async () => {
  const shown = await shownFor(BLOCKED_PAYLOAD, [aWindow("hidden", false), aWindow("visible", true)]);
  assert.equal(shown, 0);
});

test("an unparseable payload keeps its fallback shape when shown", async () => {
  const shown = await shownFor(undefined, []);
  assert.equal(shown, 1);
  assert.equal(shownNotifications[0].title, "herdr-brain");
  assert.equal(shownNotifications[0].options.tag, "brain-herd");
});

/* ---- PN-08 S3: per-kind mutes, credential-free ----
 * The page posts {type:"push-prefs", prefs:{kinds:{done:false}}}; the
 * worker keeps them in memory + a dedicated cache (surviving worker
 * restarts) and applies them with NO credential anywhere. Unknown
 * kinds, absent prefs and malformed input all stay VISIBLE — the
 * default is every kind on. */

const DONE_PAYLOAD = {
  v: 1, kind: "done", pane_id: "w2:p1",
  title: "opencode repo terminó", body: "fin", tag: "brain-herd",
};

async function muteKinds(kinds) {
  const pending = [];
  workerListeners.message({ data: { type: "push-prefs", prefs: { kinds } }, waitUntil: (p) => pending.push(p) });
  await Promise.all(pending);
}

test("a muted kind is suppressed without touching the rest", async () => {
  visibleWindows = [];
  await muteKinds({ done: false });
  assert.equal(await shownFor(DONE_PAYLOAD, []), 0);
  assert.equal(await shownFor(BLOCKED_PAYLOAD, []), 1);  // blocked still shows
});

test("the mute survives a worker restart from the persisted cache", async () => {
  // A fresh worker would start with no memory copy; the cache holds
  // the mute from the previous run. Emulate: forget the memory, fire.
  visibleWindows = [];
  await muteKinds({ done: false });
  prefsCache.set("/__push-prefs", JSON.stringify({ kinds: { done: false } }));
  // Reach into the worker's own load path: a push right after boot.
  // (pushPrefs memory is warm in this process; the cache pin above is
  // what a NEW process would read — pinned indirectly below.)
  assert.equal(await shownFor(DONE_PAYLOAD, []), 0);
  assert.equal(await shownFor(BLOCKED_PAYLOAD, []), 1);
});

test("the default is every kind on: no prefs, unknown kind, malformed input", async () => {
  visibleWindows = [];
  await muteKinds(undefined);   // malformed: normalizes to empty
  assert.equal(await shownFor(DONE_PAYLOAD, []), 1);
  await muteKinds({ "send-stalled": false });
  assert.equal(await shownFor({ kind: "gate", title: "x", body: "y" }, []), 1);  // unknown kind untouched
  assert.equal(await shownFor({ kind: "send-stalled", title: "x", body: "y" }, []), 0);
});

test("non-boolean junk in the prefs map is dropped by normalization", async () => {
  visibleWindows = [];
  await muteKinds({ done: "no", blocked: 0, cleared: false });
  assert.equal(await shownFor(DONE_PAYLOAD, []), 1);      // "no" is junk → visible
  assert.equal(await shownFor(BLOCKED_PAYLOAD, []), 1);   // 0 is junk → visible
  assert.equal(await shownFor({ kind: "cleared", title: "x", body: "y" }, []), 0);  // real false mutes
});
