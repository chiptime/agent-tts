/* node --test suite for PN-43 S1: the focus path honors the host.
 *
 * When a push tap finds the PWA ALREADY OPEN, sw.js focusOrOpen posts
 * brain-open-pane {paneId} and DROPS plan.hostId (PN-09 AS-1) — the page
 * handler selected the pane without any host check. The worker half is
 * REAL here: focusOrOpen is exported (additive) and driven against a
 * stubbed clients registry, pinning the posted message byte-for-byte (a
 * payload without host posts exactly today's message; with host the
 * message carries hostId additively). The page half (app.js is a
 * browser-only IIFE) is pinned by shape: the message handler routes a
 * hostId-bearing message through the SAME bounded host verdict the boot
 * path uses, and the no-host branch stays byte-for-byte as today.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

/* The worker-context stub (same discipline as sw-push.test.js). */
const workerListeners = {};
let fakeClients = [];
let openedWindows = [];
globalThis.self = {
  addEventListener(type, handler) { workerListeners[type] = handler; },
  skipWaiting() {},
  registration: { showNotification() { return Promise.resolve(); } },
  clients: {
    matchAll() { return Promise.resolve(fakeClients); },
    openWindow(url) { openedWindows.push(url); return Promise.resolve({}); },
  },
  caches: { open() { return Promise.reject(new Error("no cache in this suite")); } },
};

const {
  pushNotificationOptions,
  clickPlan,
  focusOrOpen,
} = require("../../src/herdr_brain/static/sw.js");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const swSrc = fs.readFileSync(path.join(staticDir, "sw.js"), "utf8");

function focusedClient(url) {
  const posted = [];
  const state = { focused: false };
  return {
    url,
    posted,
    focus() { state.focused = true; return Promise.resolve(); },
    get focused() { return state.focused; },
    postMessage(msg) { posted.push(msg); },
  };
}

/* ---- the worker: the focus message carries hostId additively ---- */

test("a host payload's tap on an open window posts the pane switch with hostId", async () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "host-b:p9", host: "host-b", gate: null } },
  });
  const client = focusedClient("https://brain.test/");
  fakeClients = [client]; openedWindows = [];
  await focusOrOpen(plan.url, plan.paneId || null, plan.gateId || null, plan.hostId || null);
  assert.deepEqual(client.posted, [
    { type: "brain-open-pane", paneId: "host-b:p9", hostId: "host-b" },
  ]);
  assert.ok(client.focused, "the tap still only focuses the window");
  assert.deepEqual(openedWindows, [], "an open window is focused, never re-navigated");
});

test("a payload without host posts exactly today's message (no hostId key)", async () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "w2:p1", host: null, gate: null } },
  });
  const client = focusedClient("https://brain.test/");
  fakeClients = [client]; openedWindows = [];
  await focusOrOpen(plan.url, plan.paneId || null, plan.gateId || null, plan.hostId || null);
  /* Byte-for-byte the pre-PN-43 message: no hostId key may appear. */
  assert.deepEqual(client.posted, [{ type: "brain-open-pane", paneId: "w2:p1" }]);
  assert.equal("hostId" in client.posted[0], false);
});

test("a gate tap's message stays exactly as today (PN-08 S1 unchanged)", async () => {
  const plan = clickPlan({
    action: "approve",
    notification: { data: { paneId: "host-b:p9", host: "host-b", gate: "g_1" } },
  });
  const client = focusedClient("https://brain.test/");
  fakeClients = [client]; openedWindows = [];
  await focusOrOpen(plan.url, plan.paneId || null, plan.gateId || null, plan.hostId || null);
  assert.deepEqual(client.posted, [{ type: "brain-open-gate", gateId: "g_1" }]);
});

test("with no open window the tap still opens the plan's URL", async () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "host-b:p9", host: "host-b", gate: null } },
  });
  fakeClients = []; openedWindows = [];
  await focusOrOpen(plan.url, plan.paneId || null, plan.gateId || null, plan.hostId || null);
  assert.deepEqual(openedWindows, [plan.url]);
});

test("notificationclick hands plan.hostId to focusOrOpen", () => {
  const click = swSrc.slice(swSrc.indexOf('self.addEventListener("notificationclick"'));
  assert.ok(click.includes("plan.hostId || null"),
    "the click handler must forward the plan's hostId (it used to drop it)");
});

/* ---- the page: the message handler validates the host like the boot ---- */

test("the page handler routes a hostId-bearing message through the shared host verdict", () => {
  const handler = appSrc.slice(
    appSrc.indexOf('data.type !== "brain-open-pane"'),
    appSrc.indexOf('data.type !== "brain-open-gate"'));
  assert.ok(handler.includes("data.hostId"),
    "the brain-open-pane handler must branch on the message's hostId");
  assert.ok(handler.includes("verifyHerdHost("),
    "the hostId branch must apply the SAME bounded host verdict as the boot");
});

test("the boot applier and the message handler share ONE host verdict helper", () => {
  assert.ok(appSrc.includes("function verifyHerdHost("),
    "the bounded herd wait + hostState verdict is defined exactly once");
  const applier = appSrc.slice(
    appSrc.indexOf("function applyPaneDeepLink("),
    appSrc.indexOf("function openGateDeepLink("));
  assert.ok(applier.includes("verifyHerdHost("),
    "the boot path must keep using the shared verdict helper");
});

test("the no-host message branch keeps its exact pre-PN-43 guard", () => {
  const handler = appSrc.slice(
    appSrc.indexOf('data.type !== "brain-open-pane"'),
    appSrc.indexOf('data.type !== "brain-open-gate"'));
  assert.ok(
    handler.includes("if (!HerdSheetUI.lastHerdGet().length || herdEntry(target)) selectAgent(target);"),
    "a message without hostId selects exactly as today");
});
