/* Structural wiring tests for the push deep link (S5): a notification
 * tap opens the app ON THE CHAT the notification is about.
 *
 * LIMITS, stated plainly: app.js is a single browser-only IIFE (DOM,
 * EventSource, live audio element) that node --test cannot load, so
 * the boot path cannot be EXECUTED here. These tests pin the wiring
 * SHAPE — the boot deep link (applied after the shared context,
 * consumed once) and the worker→page pane-switch message — while
 * tests/js/sw-push.test.js exercises the pure click plan the worker
 * side delegates to. Live notification taps are device territory.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const appSrc = fs.readFileSync(
  path.join(__dirname, "../../src/herdr_brain/static/app.js"), "utf8");

test("a deepLinkPane helper reads ?pane_id= once and decodes it", () => {
  assert.ok(/function deepLinkPane\(\)/.test(appSrc), "helper exists");
  assert.ok(appSrc.includes("[?&]pane_id=([^&]+)"),
    "the helper matches the pane_id query param");
  assert.ok(appSrc.includes("decodeURIComponent(m[1])"),
    "the captured value is decoded back to the pane id");
});

test("the boot applies the deep link after the shared context, before the first render", () => {
  const start = appSrc.indexOf("adoptCallContext().then(function () {");
  assert.ok(start !== -1, "boot adopt anchor found");
  /* PN-09 S4: the boot routes the link through the host-aware applier
   * (applyPaneDeepLink), which reads deepLinkPane() itself. */
  const apply = appSrc.indexOf("applyPaneDeepLink();", start);
  const refresh = appSrc.indexOf("refreshState();", start);
  assert.ok(apply !== -1 && apply > start && apply < refresh,
    "the deep link is applied between the shared-context adopt and the " +
    "first refreshState — the tap is the operator's latest intent, so it " +
    "beats the last shared pane");
  const applier = appSrc.slice(
    appSrc.indexOf("function applyPaneDeepLink("),
    appSrc.indexOf("function openGateDeepLink("));
  assert.ok(applier.includes("deepLinkPane()"),
    "the applier must read the pane link itself");
});

test("the deep link is consumed once: the URL is cleaned before selecting", () => {
  /* PN-09 S4: the cleanup moved into the host-aware applier — the
   * replaceState runs before ANY selectAgent, with or without h=. */
  const applier = appSrc.slice(
    appSrc.indexOf("function applyPaneDeepLink("),
    appSrc.indexOf("function openGateDeepLink("));
  const clean = applier.indexOf('history.replaceState(null, "", "/")');
  const select = applier.indexOf("selectAgent(linked)");
  assert.ok(clean !== -1 && select !== -1 && clean < select,
    "replaceState runs first so even a stale link cleans the URL and a " +
    "reload never jumps back to the notification's pane");
});

test("the page listens for the worker's brain-open-pane message", () => {
  assert.ok(appSrc.includes('data.type !== "brain-open-pane"'),
    "the serviceWorker message listener filters brain-open-pane");
  assert.ok(
    /* PN-22 phase 1: lastHerd moved into herd-sheet.js; the handler reads
     * it through the module accessor. Same guard, same strictness. */
    appSrc.includes("if (!HerdSheetUI.lastHerdGet().length || herdEntry(target)) selectAgent(target);"),
    "a pane switch only applies when the herd knows the pane (or has not " +
    "loaded yet) — a stale notification cannot hijack the shared selection");
});

test("the message listener lives inside the serviceWorker feature check", () => {
  const guard = appSrc.indexOf('if ("serviceWorker" in navigator) {');
  const listen = appSrc.indexOf(
    'navigator.serviceWorker.addEventListener("message"');
  assert.ok(guard !== -1 && listen !== -1 && listen > guard,
    "the listener is registered on the serviceWorker container only when " +
    "the browser has one");
});

/* ---- PN-08 S1: the gate deep link (?gate=<id>) ----
 *
 * Same limits as the pane link: the boot path cannot be EXECUTED in
 * node, so these pins hold the wiring SHAPE; approval.test.js exercises
 * the pure recoverGate() contract and sw-push.test.js the plan that
 * carries the gate id. The card opens for THE gate; an unknown one gets
 * the honest localized message; the URL is consumed once; a tap never
 * approves. */

test("a deepLinkGate helper reads ?gate= once and decodes it", () => {
  assert.ok(/function deepLinkGate\(\)/.test(appSrc), "helper exists");
  assert.ok(appSrc.includes("[?&]gate=([^&]+)"),
    "the helper matches the gate query param");
  assert.ok(appSrc.includes("decodeURIComponent(m[1])"),
    "the captured value is decoded back to the gate id");
});

test("the boot consumes the gate link before handling it", () => {
  const boot = appSrc.indexOf("adoptCallContext().then(function () {");
  const refresh = appSrc.indexOf("refreshState();", boot);
  const clean = appSrc.indexOf('history.replaceState(null, "", "/")',
    appSrc.indexOf("var linkedGate = deepLinkGate();"));
  const gateHandle = appSrc.indexOf("openGateDeepLink(linkedGate);");
  assert.ok(clean !== -1 && gateHandle !== -1 && clean !== -1 &&
    clean < gateHandle && gateHandle < refresh,
    "the gate parameter is removed from the URL before the card logic " +
    "runs, so a reload never re-enters the deep link");
});

test("the gate link rides the shared-context boot, before refreshState", () => {
  const start = appSrc.indexOf("adoptCallContext().then(function () {");
  const refresh = appSrc.indexOf("refreshState();", start);
  const gate = appSrc.indexOf("var linkedGate = deepLinkGate();", start);
  assert.ok(gate !== -1 && gate > start && gate < refresh,
    "the gate deep link is applied inside the same boot block, before " +
    "the first refreshState");
});

test("the boot uses recoverGate for the requested gate id", () => {
  /* PN-22 phase 1: the shared call identity is engine-owned now; the
   * same call reads it through the module accessor. Same guard. */
  const call = appSrc.indexOf("recoverGate(gateId, CallEngineUI.sessionIdGet())");
  assert.ok(call !== -1, "openGateDeepLink calls approvalFlow.recoverGate");
  const honest = appSrc.indexOf("push.gate_gone");
  assert.ok(honest !== -1, "the honest localized message key is wired");
});

test("the page listens for the worker's brain-open-gate message", () => {
  assert.ok(appSrc.includes('data.type !== "brain-open-gate"'),
    "the serviceWorker message listener filters brain-open-gate");
  assert.ok(appSrc.includes("openGateDeepLink(String(data.gateId))"),
    "the message routes into the same openGateDeepLink path (fetch the " +
    "current gate, open the card or show the honest message)");
});
