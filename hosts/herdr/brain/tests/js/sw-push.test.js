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
globalThis.self = {
  addEventListener(type, handler) { workerListeners[type] = handler; },
  skipWaiting() {},
  registration: { showNotification() { return Promise.resolve(); } },
  clients: {
    matchAll() { return Promise.resolve([]); },
    openWindow() { return Promise.resolve({}); },
  },
};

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
