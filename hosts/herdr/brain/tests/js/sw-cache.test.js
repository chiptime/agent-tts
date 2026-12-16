/* node --test suite for the service worker's OFFLINE SHELL routing
 * decisions (S4, doc 09) — the sw-cache half of sw.js.
 *
 * sw.js keeps its push/notificationclick handlers untouched and gains
 * a cache discipline with its own pure helpers, exported the same way
 * pushNotificationOptions/clickPlan are. The pins here hold the risk-1
 * and risk-2 invariants of doc 09: only explicit shell assets are
 * cacheable, only 200 non-redirected basic responses enter the cache,
 * and activate sweeps every brain cache that is not the current build. */

const test = require("node:test");
const assert = require("node:assert");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");

/* The worker context: sw.js registers its listeners on `self` at load
 * and routes by origin against self.location. Node has no `self`, so
 * the suite stubs the worker global first (same shape as
 * sw-push.test.js, plus the location the routing pins need). */
globalThis.self = {
  addEventListener() {},
  skipWaiting() {},
  location: { origin: "https://brain.example" },
};

const sw = require("../../src/herdr_brain/static/sw.js");

const ORIGIN = "https://brain.example";

/* A rendered index: every asset ref stamped ?v=<hash> by server.py and
 * the footer hash visible (exactly what GET / returns in production). */
const RENDERED_INDEX = `<!doctype html>
<html lang="es"><head>
<link rel="manifest" href="/manifest.webmanifest?v=ab69618">
<link rel="icon" href="/icon.svg?v=ab69618">
</head><body>
<script src="/app.js?v=ab69618"></script>
<script src="/toast.js?v=ab69618"></script>
<script src="/i18n.js?v=ab69618"></script>
<script src="/i18n/es.js?v=ab69618"></script>
<div id="version-footer">v<span id="app-version">vab69618</span></div>
</body></html>`;

/* The raw static index (dev fallback, no stamps rendered). */
const RAW_INDEX = `<!doctype html><html lang="es"><head>
<link rel="manifest" href="/manifest.webmanifest"></head><body>
<script src="/app.js"></script>
<div id="version-footer">v<span id="app-version">dev</span></div>
</body></html>`;

/* ---- shellFromIndex: the shell list comes from the rendered index ---- */

test("shellFromIndex reads the build from the footer and stamps every ref", () => {
  const shell = sw.shellFromIndex(RENDERED_INDEX);
  assert.equal(shell.build, "ab69618");
  assert.equal(shell.urls[0], "/");
  assert.ok(shell.urls.includes("/app.js?v=ab69618"));
  assert.ok(shell.urls.includes("/toast.js?v=ab69618"));
  assert.ok(shell.urls.includes("/i18n/es.js?v=ab69618"));
  assert.ok(shell.urls.includes("/manifest.webmanifest?v=ab69618"));
  for (const url of shell.urls) {
    assert.ok(url === "/" || url.includes("?v="), "precached asset URLs are stamped: " + url);
  }
});

test("shellFromIndex on a raw dev index keeps bare URLs and build dev", () => {
  const shell = sw.shellFromIndex(RAW_INDEX);
  assert.equal(shell.build, "dev");
  assert.ok(shell.urls.includes("/"));
  assert.ok(shell.urls.includes("/app.js"));
});

test("every local script and link in the shipped index is precached", () => {
  const html = readFileSync(join(__dirname, "../../src/herdr_brain/static/index.html"), "utf8");
  // Enumerate independently of shellFromIndex: filtering through the worker
  // first would hide the very omissions this test is checking for.
  const refs = html.matchAll(/<(?:script|link)\s[^>]*?\b(?:src|href)\s*=\s*["']([^"']+)["']/gi);
  const precached = new Set(sw.shellFromIndex(html).urls);
  const missing = [...refs]
    .map((ref) => new URL(ref[1], ORIGIN))
    .filter((url) => url.origin === ORIGIN)
    .map((url) => url.pathname + url.search)
    .filter((url) => !precached.has(url));
  assert.deepStrictEqual(missing, [], "Index assets missing from the precache");
});

test("call history data stays on the network with or without a query", () => {
  assert.equal(sw.fetchPlan(new URL("/calls", ORIGIN), "GET"), "bypass");
  assert.equal(sw.fetchPlan(new URL("/calls?limit=20", ORIGIN), "GET"), "bypass");
});

test("an empty or unparseable index still yields / with build dev", () => {
  const shell = sw.shellFromIndex("");
  assert.equal(shell.build, "dev");
  assert.deepEqual(shell.urls, ["/"]);
});

test("the cache name is namespaced by the build", () => {
  assert.equal(sw.cacheName("ab69618"), "brain-shell-ab69618");
  assert.equal(sw.cacheName("dev"), "brain-shell-dev");
});

/* ---- fetchPlan: only the explicit shell may ever hit a cache ---- */

test("root navigations are network-first with shell fallback", () => {
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/"), "GET"), "navigation");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/?pane_id=w1:p2"), "GET"), "navigation");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/index.html"), "GET"), "navigation");
});

test("explicit shell assets are cache-first, stamped or bare", () => {
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/app.js?v=ab69618"), "GET"), "asset");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/i18n/en.js"), "GET"), "asset");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/sw.js"), "GET"), "asset");
});

test("karaoke refreshes even when the running server reuses its build stamp", () => {
  assert.equal(sw.fetchPlan(new URL("/tts-engine.js?v=ab69618", ORIGIN), "GET"), "asset-network-first");
  assert.ok(sw.SHELL_ASSETS.includes("/tts-engine.js"));
});

test("the audio worklet is network-first so a stale build never serves", () => {
  // /stream-worklet.js feeds the live uplink and is not referenced by the
  // rendered index, so it has no build stamp of its own. Serving it
  // cache-first could freeze an old processor in the PWA; it stays in the
  // shell (offline fallback) but always tries the network first.
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/stream-worklet.js"), "GET"), "asset-network-first");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/stream-worklet.js?v=ab69618"), "GET"), "asset-network-first");
  assert.ok(sw.SHELL_ASSETS.includes("/stream-worklet.js"));
  // Every other shell asset keeps the cache-first contract.
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/stream-uplink.js?v=ab69618"), "GET"), "asset");
});

test("the confirmation module is a shell asset with network-first freshness", () => {
  // /confirm.js is injected by app.js at boot with an UNSTAMPED url
  // (script.src = "/confirm.js", PN-06), so it never appears in the
  // rendered index and has no ?v= of its own. It must still join the
  // offline shell, and cache-first would freeze an old
  // destructive-confirmation card next to a newer app.js (the
  // /stream-worklet.js mixed-shell lesson): the network is always
  // tried first, the cached copy is only the offline fallback.
  assert.ok(sw.SHELL_ASSETS.includes("/confirm.js"));
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/confirm.js"), "GET"), "asset-network-first");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/confirm.js?v=ab69618"), "GET"), "asset-network-first");
});

test("every network-first asset also sits in the shell for the offline fallback", () => {
  // The network-first list only makes sense for shell members: the
  // offline fallback serves the cached copy, and only shell assets are
  // ever cached. Pinning the pairing keeps future entries consistent.
  for (const path of Object.keys(sw.NETWORK_FIRST_ASSETS)) {
    assert.ok(sw.SHELL_ASSETS.includes(path), path + " must be a shell asset");
  }
});

test("the static /history.js asset is NOT the /history API", () => {
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/history.js?v=ab69618"), "GET"), "asset");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/history"), "GET"), "bypass");
});

test("every API route is bypassed, denylisted or not", () => {
  for (const path of [
    "/events", "/ask", "/transcribe", "/audio/x.mp3", "/history",
    "/view", "/herd", "/push/key", "/msg/send", "/operator/config",
    "/pane/reply", "/pane/keys", "/approval/current", "/call/context",
    "/call-history", "/devices", "/pair", "/build", "/conversation",
  ]) {
    assert.equal(sw.fetchPlan(new URL(ORIGIN + path), "GET"), "bypass", path);
  }
});

test("non-GET requests are always bypassed", () => {
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/app.js"), "POST"), "bypass");
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/ask"), "POST"), "bypass");
});

test("cross-origin requests are always bypassed", () => {
  assert.equal(sw.fetchPlan(new URL("https://evil.example/app.js"), "GET"), "bypass");
});

test("an unknown same-origin file is bypassed (default deny)", () => {
  assert.equal(sw.fetchPlan(new URL(ORIGIN + "/mystery.js"), "GET"), "bypass");
});

/* ---- response admission: only 200 non-redirected basic ---- */

test("a 200 basic non-redirected response is cacheable", () => {
  assert.equal(sw.cacheableResponse(200, false, "basic"), true);
});

test("redirects, errors and opaque responses are never cached", () => {
  assert.equal(sw.cacheableResponse(302, true, "basic"), false);
  assert.equal(sw.cacheableResponse(301, true, "opaqueredirect"), false);
  assert.equal(sw.cacheableResponse(204, false, "basic"), false);
  assert.equal(sw.cacheableResponse(206, false, "basic"), false);
  assert.equal(sw.cacheableResponse(404, false, "basic"), false);
  assert.equal(sw.cacheableResponse(500, false, "basic"), false);
  assert.equal(sw.cacheableResponse(200, false, "opaque"), false);
});

/* ---- activate sweep: delete every other brain cache ---- */

test("activate sweeps every brain-shell cache but the current build", () => {
  assert.deepEqual(
    sw.cachesToSweep(
      ["brain-shell-old1", "brain-shell-old2", "brain-shell-keep", "someone-else"],
      "keep"
    ),
    ["brain-shell-old1", "brain-shell-old2"]
  );
});

test("the sweep leaves unrelated caches alone", () => {
  assert.deepEqual(sw.cachesToSweep(["push-service", "other"], "keep"), []);
});
