/* node --test suite for PN-09 S4: the `?h=<member>` push deep link.
 *
 * The service worker half is REAL: sw.js exports its pure helpers and
 * this suite drives them directly. When a push payload carries `host`
 * (PN-11b: only relayed crew events carry it — local events never do),
 * the notification data carries the host and the click plan opens
 * /?pane_id=<id>&h=<member>; a payload WITHOUT host produces exactly
 * today's URL and exactly today's plan shape (additive, byte-for-byte).
 *
 * The page half (app.js is a browser-only IIFE) is pinned by shape:
 * the boot consumes `h` together with `pane_id` in ONE URL cleanup,
 * validates the host against the herd/peers before selecting, and an
 * unknown/unreachable/unverifiable host ends in an honest localized
 * toast with NOTHING sent (no selection, no publish POST).
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

/* The worker-context stub (same discipline as sw-push.test.js). */
const workerListeners = {};
globalThis.self = {
  addEventListener(type, handler) { workerListeners[type] = handler; },
  skipWaiting() {},
  registration: { showNotification() { return Promise.resolve(); } },
  clients: {
    matchAll() { return Promise.resolve([]); },
    openWindow() { return Promise.resolve({}); },
  },
  caches: { open() { return Promise.reject(new Error("no cache in this suite")); } },
};

const {
  pushNotificationOptions,
  clickPlan,
} = require("../../src/herdr_brain/static/sw.js");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

/* ---- the worker: notification data carries the host additively ---- */

test("a host payload rides the host on the notification data", () => {
  const options = pushNotificationOptions({
    v: 1, kind: "blocked", pane_id: "host-b:p9", host: "host-b",
    title: "claude está bloqueado", body: "¿Continuar?", tag: "brain-herd",
  });
  assert.equal(options.data.paneId, "host-b:p9");
  assert.equal(options.data.host, "host-b");
  assert.equal(options.data.gate, null);
});

test("a payload without host keeps data.host null (local events unchanged)", () => {
  const options = pushNotificationOptions({
    v: 1, kind: "blocked", pane_id: "w1:p9",
    title: "claude está bloqueado", body: "¿Continuar?", tag: "brain-herd",
  });
  assert.equal(options.data.host, null);
});

/* ---- the click plan: /?pane_id=<id>&h=<member> when host is present ---- */

test("a body tap on a relayed (host) payload deep-links with &h=", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "host-b:p9", host: "host-b", gate: null } },
  });
  assert.equal(plan.focus, true);
  assert.equal(plan.url, "/?pane_id=host-b%3Ap9&h=host-b");
  assert.equal(plan.paneId, "host-b:p9");
  assert.equal(plan.hostId, "host-b");
});

test("a body tap WITHOUT host produces exactly today's URL and plan shape", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "w2:p1", host: null, gate: null } },
  });
  /* Byte-for-byte the pre-PN-09 plan: no hostId key may appear. */
  assert.deepEqual(plan, { focus: true, url: "/?pane_id=w2%3Ap1", paneId: "w2:p1" });
  assert.equal("hostId" in plan, false);
});

test("the host value is URL-encoded on the plan (untrusted text)", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: "h:p", host: "weird host&=?" } },
  });
  assert.ok(plan.url.includes("h=weird%20host%26%3D%3F"),
    "the host must be encodeURIComponent'd like the pane id");
});

test("a gate tap keeps its deep link exactly as today (no host on gates)", () => {
  const plan = clickPlan({
    action: "approve",
    notification: { data: { paneId: "host-b:p9", host: "host-b", gate: "g_1" } },
  });
  assert.deepEqual(plan, { focus: true, url: "/?gate=g_1", gateId: "g_1" });
});

test("a plain tap without pane still lands on the app root", () => {
  const plan = clickPlan({
    action: "",
    notification: { data: { paneId: null, host: null, gate: null } },
  });
  assert.deepEqual(plan, { focus: true, url: "/" });
});

/* ---- the page half: boot consume-once with host validation ---- */

test("the boot reads h= next to pane_id= and cleans both in ONE replaceState", () => {
  const linker = appSrc.slice(
    appSrc.indexOf("function deepLinkPane()"),
    appSrc.indexOf("function openGateDeepLink("));
  assert.ok(linker.includes("[?&]h="),
    "deepLinkHost must read the h= parameter");
  const boot = appSrc.slice(appSrc.indexOf("adoptCallContext().then"));
  /* The pane deep-link branch applies the SAME cleanup for both params:
   * the h link must not add a second history.replaceState call. */
  assert.equal(boot.split("history.replaceState").length, 2,
    "the boot must keep exactly one URL cleanup in the pane/gate branch");
});

test("the boot validates the host BEFORE selecting (nothing sent when unknown)", () => {
  const boot = appSrc.slice(appSrc.indexOf("adoptCallContext().then"));
  assert.ok(boot.includes("applyPaneDeepLink"),
    "the boot must route the pane link through the host-aware applier");
  const applier = appSrc.slice(
    appSrc.indexOf("function applyPaneDeepLink("),
    appSrc.indexOf("function adoptCallContext("));
  assert.ok(applier.includes("hostState("),
    "the applier must validate through the hostState helper");
  assert.ok(applier.includes("deepLinkHost()"),
    "the applier must read the h link itself");
});

test("the applier waits for a real /herd answer before judging the host", () => {
  const applier = appSrc.slice(
    appSrc.indexOf("function applyPaneDeepLink("),
    appSrc.indexOf("function adoptCallContext("));
  assert.ok(applier.includes("herdKnownGet()"),
    "the wait must key on herdKnownGet (a REAL answer, PN-01 D1)");
});

test("the host verdict helper lives in the sheet module and is exported", () => {
  const sheetSrc = fs.readFileSync(path.join(staticDir, "herd-sheet.js"), "utf8");
  assert.ok(sheetSrc.includes("function hostState("),
    "herd-sheet.js must carry the pure hostState helper");
  assert.ok(sheetSrc.includes("hostState: hostState"),
    "the sheet api must export hostState for the boot");
});

/* ---- i18n: the honest messages exist in both locales ---- */

test("es and en carry the host deep-link messages", () => {
  for (const key of ["push.host_unknown", "push.host_unreachable", "push.host_unverified"]) {
    assert.ok(key in esDict, `es.js must define ${key}`);
    assert.ok(key in enDict, `en.js must define ${key}`);
  }
  assert.ok(esDict["push.host_unknown"].includes("{host}"));
  assert.ok(esDict["push.host_unreachable"].includes("{host}"));
});

test("es and en carry the announcement host prefix", () => {
  for (const key of ["herd.host_prefix"]) {
    assert.ok(key in esDict, `es.js must define ${key}`);
    assert.ok(key in enDict, `en.js must define ${key}`);
  }
  assert.ok(esDict["herd.host_prefix"].includes("{host}"));
});
