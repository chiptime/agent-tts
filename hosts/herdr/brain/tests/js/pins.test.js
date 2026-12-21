/* pins.test.js — P132-47: the pure half of static/pins.js (window.Pins).
 *
 * LIMITS, stated plainly: the sheet, the menu, the marks and the hold
 * gesture need a real DOM — they are EXECUTED in tests/browser/test_pins_ui.py.
 * Here run the decisions that need no DOM: which turn is pinnable, how a turn
 * gets a stable item id, how a pin finds its turn again, how the optimistic
 * model talks to the P132-46b routes (request shapes, refusals, rollback,
 * stale answers) and how the hold gesture decides. The shipped sources are
 * also read as text to pin the wiring (no HTML sink, no boot fetch).
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const Pins = require("../../src/herdr_brain/static/pins.js").Pins;

const PANE = "w1:p2";

function pin(over) {
  const id = (over && over.id) || "AbCdEf12";
  return Object.assign({
    id: id, item_id: "item-" + id, kind: "reply", text: "hello world",
    pinned_at: 1766300000, anchor: "hello world",
  }, over);
}

/* A scripted fetch seam: records every call, answers from a queue. */
function fakeHttp(answers) {
  const calls = [];
  const queue = (answers || []).slice();
  function http(url, options) {
    calls.push({ url: url, options: options || {} });
    const next = queue.shift();
    if (typeof next === "function") return next(url, options);
    if (next instanceof Error) return Promise.reject(next);
    return Promise.resolve(next);
  }
  http.calls = calls;
  return http;
}

function reply(status, body) {
  return {
    ok: status >= 200 && status < 300, status: status,
    json: () => (body === undefined ? Promise.reject(new Error("no body")) : Promise.resolve(body)),
  };
}

function model(http, extra) {
  return Pins.createModel(Object.assign({ http: http, paneOf: () => PANE }, extra || {}));
}

/* ---- itemId / kindOf / isPinnable ----------------------------------- */

test("itemId is stable per role+text and differs across role or text", () => {
  const a = Pins.itemId("user", "hola");
  assert.equal(a, Pins.itemId("user", "hola"));
  assert.notEqual(a, Pins.itemId("assistant", "hola"));
  assert.notEqual(a, Pins.itemId("user", "hola!"));
  assert.ok(a.length <= 256, "the server caps item_id at 256 chars");
  assert.match(a, /^[A-Za-z0-9._-]+$/);
});

test("itemId separates role from text unambiguously", () => {
  assert.notEqual(Pins.itemId("user", "a\u0000b"), Pins.itemId("usera", "\u0000b"));
});

test("kindOf maps the two readable roles onto the store's kinds", () => {
  assert.equal(Pins.kindOf("user"), "user");
  assert.equal(Pins.kindOf("assistant"), "reply");
  assert.equal(Pins.kindOf("tool"), null);
  assert.equal(Pins.kindOf(undefined), null);
});

test("isPinnable: text turns of user/assistant only, never blank, partial or images", () => {
  assert.equal(Pins.isPinnable({ role: "user", text: "x" }), true);
  assert.equal(Pins.isPinnable({ role: "assistant", text: "x" }), true);
  assert.equal(Pins.isPinnable({ role: "assistant", text: "   \n " }), false);
  assert.equal(Pins.isPinnable({ role: "assistant", text: "" }), false);
  assert.equal(Pins.isPinnable({ role: "assistant", text: "x", partial: true }), false);
  assert.equal(Pins.isPinnable({ role: "assistant", text: "x", type: "image" }), false);
  assert.equal(Pins.isPinnable({ role: "system", text: "x" }), false);
  assert.equal(Pins.isPinnable({ role: "user" }), false);
  assert.equal(Pins.isPinnable(null), false);
});

/* ---- excerpt / age --------------------------------------------------- */

test("excerptOf keeps three non-blank lines and says when it cut", () => {
  const out = Pins.excerptOf("\nuno\n\ndos\r\ntres\ncuatro\ncinco");
  assert.equal(out.text, "uno\ndos\ntres");
  assert.equal(out.truncated, true);
  const short = Pins.excerptOf("uno\ndos");
  assert.equal(short.text, "uno\ndos");
  assert.equal(short.truncated, false);
});

test("excerptOf bounds a single enormous line", () => {
  const out = Pins.excerptOf("x".repeat(5000));
  assert.ok(out.text.length <= Pins.EXCERPT_CHARS);
  assert.equal(out.truncated, true);
});

test("ageOf reads epoch seconds against now in ms", () => {
  const now = 1_766_300_000_000;
  assert.deepEqual(Pins.ageOf(1_766_300_000 - 20, now), { unit: "now", n: 0 });
  assert.deepEqual(Pins.ageOf(1_766_300_000 - 5 * 60, now), { unit: "min", n: 5 });
  assert.deepEqual(Pins.ageOf(1_766_300_000 - 3 * 3600, now), { unit: "hour", n: 3 });
  assert.deepEqual(Pins.ageOf(1_766_300_000 - 2 * 86400, now), { unit: "day", n: 2 });
  assert.deepEqual(Pins.ageOf(1_766_300_000 + 500, now), { unit: "now", n: 0 }, "clock skew never goes negative");
  assert.deepEqual(Pins.ageOf("nope", now), { unit: "now", n: 0 });
});

/* ---- findTurnIndex ---------------------------------------------------- */

test("findTurnIndex finds the exact turn by item id", () => {
  const turns = [
    { role: "user", text: "primero" },
    { role: "assistant", text: "segundo" },
    { role: "assistant", text: "tercero" },
  ];
  const p = pin({ item_id: Pins.itemId("assistant", "segundo"), text: "segundo" });
  assert.equal(Pins.findTurnIndex(turns, p), 1);
});

test("findTurnIndex prefers the twin whose time matches, else the newest", () => {
  const turns = [
    { role: "assistant", text: "ok", created_at: "2026-12-20T10:00:00Z" },
    { role: "user", text: "hm" },
    { role: "assistant", text: "ok", created_at: "2026-12-20T11:00:00Z" },
  ];
  const id = Pins.itemId("assistant", "ok");
  assert.equal(Pins.findTurnIndex(turns, pin({ item_id: id, text: "ok", ts: "2026-12-20T10:00:00Z" })), 0);
  assert.equal(Pins.findTurnIndex(turns, pin({ item_id: id, text: "ok" })), 2);
});

test("findTurnIndex falls back to the first turn of a coalesced glance run", () => {
  const turns = [
    { role: "user", text: "pregunta" },
    { role: "assistant", text: "parte uno" },
    { role: "assistant", text: "parte dos" },
  ];
  const joined = "parte uno\n\nparte dos";
  const p = pin({ item_id: Pins.itemId("assistant", joined), kind: "reply", text: joined });
  assert.equal(Pins.findTurnIndex(turns, p), 1);
});

test("findTurnIndex answers -1 for an absent turn and never matches the wrong role", () => {
  const turns = [{ role: "user", text: "solo" }];
  assert.equal(Pins.findTurnIndex(turns, pin({ item_id: "zzz", text: "otra cosa" })), -1);
  assert.equal(Pins.findTurnIndex(turns, pin({ item_id: "zzz", kind: "reply", text: "solo" })), -1);
  assert.equal(Pins.findTurnIndex([], pin({})), -1);
});

/* ---- hold gesture ----------------------------------------------------- */

function fakeTimers() {
  let next = 1;
  const live = {};
  return {
    set: (fn, ms) => { live[next] = { fn, ms }; return next++; },
    clear: (id) => { delete live[id]; },
    fire: () => { Object.keys(live).forEach((id) => { const t = live[id]; delete live[id]; t.fn(); }); },
    count: () => Object.keys(live).length,
  };
}

test("a still press fires onHold with the origin and payload after the delay", () => {
  const timers = fakeTimers();
  const seen = [];
  const hold = Pins.createHold({
    setTimer: timers.set, clearTimer: timers.clear,
    onHold: (x, y, payload) => seen.push([x, y, payload]),
  });
  hold.start(10, 20, "row");
  assert.equal(hold.active(), true);
  timers.fire();
  assert.deepEqual(seen, [[10, 20, "row"]]);
  assert.equal(hold.end(), true, "end reports that the hold fired");
  assert.equal(hold.end(), false, "and only once");
});

test("moving past the slop (a scroll) or lifting early cancels the hold", () => {
  const timers = fakeTimers();
  const seen = [];
  const hold = Pins.createHold({
    setTimer: timers.set, clearTimer: timers.clear, slop: 10,
    onHold: () => seen.push(1),
  });
  hold.start(0, 0);
  hold.move(3, 4);
  assert.equal(hold.active(), true, "a jitter inside the slop keeps the hold");
  hold.move(30, 0);
  assert.equal(hold.active(), false);
  assert.equal(timers.count(), 0);
  timers.fire();
  hold.start(0, 0);
  assert.equal(hold.end(), false);
  assert.equal(timers.count(), 0);
  timers.fire();
  assert.deepEqual(seen, []);
});

test("a new press replaces the previous one", () => {
  const timers = fakeTimers();
  const seen = [];
  const hold = Pins.createHold({
    setTimer: timers.set, clearTimer: timers.clear,
    onHold: (x, y, payload) => seen.push(payload),
  });
  hold.start(0, 0, "a");
  hold.start(1, 1, "b");
  assert.equal(timers.count(), 1);
  timers.fire();
  assert.deepEqual(seen, ["b"]);
});

/* ---- model: load ------------------------------------------------------ */

test("load GETs the pane's pins route and keeps them newest first", async () => {
  const http = fakeHttp([reply(200, { pins: [pin({ id: "old", pinned_at: 100 }), pin({ id: "new", pinned_at: 200 })], max_pins: 100 })]);
  const m = model(http);
  assert.equal(m.state().loaded, false);
  await m.load();
  assert.equal(http.calls.length, 1);
  assert.equal(http.calls[0].url, "/pane/w1%3Ap2/pins");
  assert.equal((http.calls[0].options.method || "GET"), "GET");
  assert.deepEqual(m.state().pins.map((p) => p.id), ["new", "old"]);
  assert.equal(m.state().loaded, true);
  assert.equal(m.state().max, 100);
});

test("load never drops what it cannot show: a failure keeps the error and the old list", async () => {
  const http = fakeHttp([reply(200, { pins: [pin({ id: "a" })] }), reply(500, { detail: "boom" })]);
  const m = model(http);
  await m.load();
  const res = await m.load();
  assert.equal(res.ok, false);
  assert.equal(m.state().error, true);
  assert.deepEqual(m.state().pins.map((p) => p.id), ["a"]);
});

test("a network failure while loading is an error, not an exception", async () => {
  const m = model(fakeHttp([new Error("offline")]));
  const res = await m.load();
  assert.equal(res.ok, false);
  assert.equal(m.state().error, true);
  assert.equal(m.state().loading, false);
});

test("ensureLoaded asks once, then answers from memory", async () => {
  const http = fakeHttp([reply(200, { pins: [] })]);
  const m = model(http);
  await Promise.all([m.ensureLoaded(), m.ensureLoaded()]);
  await m.ensureLoaded();
  assert.equal(http.calls.length, 1);
});

test("a late answer for a pane the user left never lands in the new pane", async () => {
  let pane = PANE;
  let release;
  const http = fakeHttp([() => new Promise((r) => { release = () => r(reply(200, { pins: [pin({ id: "stale" })] })); })]);
  const m = Pins.createModel({ http: http, paneOf: () => pane });
  const pending = m.load();
  pane = "w1:p9";
  m.reset();
  release();
  await pending;
  assert.deepEqual(m.state().pins, []);
  assert.equal(m.state().loaded, false);
});

test("no pane, no request", async () => {
  const http = fakeHttp([]);
  const m = Pins.createModel({ http: http, paneOf: () => null });
  const res = await m.load();
  assert.equal(res.ok, false);
  assert.equal(http.calls.length, 0);
});

/* ---- model: add -------------------------------------------------------- */

test("add POSTs one JSON copy of the turn and lists the new pin first", async () => {
  const created = pin({ id: "N1", item_id: Pins.itemId("assistant", "texto"), text: "texto" });
  const http = fakeHttp([reply(200, { pins: [pin({ id: "older", item_id: "other", pinned_at: 1 })] }), reply(200, { pin: created })]);
  const m = model(http);
  await m.load();
  const res = await m.add({ role: "assistant", text: "texto", ts: "2026-12-20T10:00:00Z" });
  assert.equal(res.ok, true);
  const post = http.calls[1];
  assert.equal(post.url, "/pane/w1%3Ap2/pins");
  assert.equal(post.options.method, "POST");
  assert.equal(post.options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(post.options.body), {
    item_id: Pins.itemId("assistant", "texto"), kind: "reply", text: "texto", ts: "2026-12-20T10:00:00Z",
  });
  assert.deepEqual(m.state().pins.map((p) => p.id), ["N1", "older"]);
  assert.equal(m.pinFor({ role: "assistant", text: "texto" }).id, "N1");
});

test("add omits ts when the turn has none and caps the text at the route's limit", async () => {
  const http = fakeHttp([reply(200, { pins: [] }), reply(200, { pin: pin({ id: "N" }) })]);
  const m = model(http);
  await m.load();
  await m.add({ role: "user", text: "y".repeat(Pins.MAX_REQUEST_CHARS + 50) });
  const body = JSON.parse(http.calls[1].options.body);
  assert.equal("ts" in body, false);
  assert.equal(body.kind, "user");
  assert.equal(body.text.length, Pins.MAX_REQUEST_CHARS);
});

test("add of an unpinnable turn sends nothing", async () => {
  const http = fakeHttp([]);
  const m = model(http);
  const res = await m.add({ role: "assistant", text: "  " });
  assert.equal(res.ok, false);
  assert.equal(res.reason, "not_pinnable");
  assert.equal(http.calls.length, 0);
});

test("add of an already pinned turn answers the existing pin without a request", async () => {
  const http = fakeHttp([reply(200, { pins: [pin({ id: "P", item_id: Pins.itemId("user", "hola"), kind: "user", text: "hola" })] })]);
  const m = model(http);
  await m.load();
  const res = await m.add({ role: "user", text: "hola" });
  assert.equal(res.ok, true);
  assert.equal(res.existed, true);
  assert.equal(http.calls.length, 1);
});

test("a double tap in flight sends one POST", async () => {
  let release;
  const http = fakeHttp([
    reply(200, { pins: [] }),
    () => new Promise((r) => { release = () => r(reply(200, { pin: pin({ id: "N" }) })); }),
  ]);
  const m = model(http);
  await m.load();
  const first = m.add({ role: "user", text: "uno" });
  const second = m.add({ role: "user", text: "uno" });
  release();
  await Promise.all([first, second]);
  assert.equal(http.calls.length, 2);
});

test("the 101st pin is a refusal that carries the server's own words and changes nothing", async () => {
  const detail = "Esta sesión ya tiene el máximo de pins (100); desfija alguno antes.";
  const http = fakeHttp([reply(200, { pins: [pin({ id: "keep" })] }), reply(409, { detail })]);
  const m = model(http);
  await m.load();
  const res = await m.add({ role: "user", text: "uno mas" });
  assert.equal(res.ok, false);
  assert.equal(res.status, 409);
  assert.equal(res.detail, detail);
  assert.deepEqual(m.state().pins.map((p) => p.id), ["keep"]);
});

test("a non-string or missing detail never leaks as text", async () => {
  const http = fakeHttp([reply(200, { pins: [] }), reply(422, { detail: [{ msg: "x", input: "SECRET" }] })]);
  const m = model(http);
  await m.load();
  const res = await m.add({ role: "user", text: "uno" });
  assert.equal(res.ok, false);
  assert.equal(res.detail, "");
});

test("a network failure on add is a typed refusal, not an exception", async () => {
  const http = fakeHttp([reply(200, { pins: [] }), new Error("offline")]);
  const m = model(http);
  await m.load();
  const res = await m.add({ role: "user", text: "uno" });
  assert.equal(res.ok, false);
  assert.equal(res.status, 0);
  assert.deepEqual(m.state().pins, []);
});

/* ---- model: optimistic remove (S3) -------------------------------------- */

test("a delayed load cannot resurrect a successfully removed pin", async () => {
  let releaseLoad;
  const old = pin({ id: "A" });
  const http = fakeHttp([
    reply(200, { pins: [old] }),
    () => new Promise(resolve => { releaseLoad = () => resolve(reply(200, { pins: [old] })); }),
    reply(200, { ok: true, removed: true }),
    reply(200, { pins: [] }),
  ]);
  const m = await loaded(http);
  const refreshing = m.load();
  assert.equal((await m.remove("A")).ok, true);
  releaseLoad();
  await refreshing;
  assert.deepEqual(m.state().pins, []);
  assert.equal(m.state().loading, false);
  assert.equal((await m.load()).ok, true, "discarding the stale load permits a fresh request");
  assert.equal(http.calls.length, 4);
});

test("a stale load cannot restore a pending delete, and refusal still rolls it back", async () => {
  let releaseLoad, releaseDelete;
  const old = pin({ id: "A" });
  const http = fakeHttp([
    reply(200, { pins: [old] }),
    () => new Promise(resolve => { releaseLoad = () => resolve(reply(200, { pins: [old] })); }),
    () => new Promise(resolve => { releaseDelete = () => resolve(reply(500, { detail: "refused" })); }),
  ]);
  const m = await loaded(http);
  const refreshing = m.load();
  const deleting = m.remove("A");
  releaseLoad();
  await refreshing;
  assert.deepEqual(m.state().pins, []);
  releaseDelete();
  assert.equal((await deleting).ok, false);
  assert.deepEqual(m.state().pins.map(p => p.id), ["A"]);
});

test("a delayed load cannot discard a successfully added pin", async () => {
  let releaseLoad;
  const created = pin({ id: "N", item_id: Pins.itemId("user", "new"), kind: "user", text: "new" });
  const http = fakeHttp([
    reply(200, { pins: [] }),
    () => new Promise(resolve => { releaseLoad = () => resolve(reply(200, { pins: [] })); }),
    reply(200, { pin: created }),
  ]);
  const m = await loaded(http);
  const refreshing = m.load();
  assert.equal((await m.add({ role: "user", text: "new" })).ok, true);
  releaseLoad();
  await refreshing;
  assert.deepEqual(m.state().pins.map(p => p.id), ["N"]);
  assert.equal(m.pinFor({ role: "user", text: "new" }).id, "N");
});

test("a load started during a pending delete cannot resurrect it", async () => {
  let releaseDelete;
  const old = pin({ id: "A" });
  const http = fakeHttp([
    reply(200, { pins: [old] }),
    () => new Promise(resolve => { releaseDelete = () => resolve(reply(200, { ok: true })); }),
    reply(200, { pins: [old] }),
  ]);
  const m = await loaded(http);
  const deleting = m.remove("A");
  await m.load();
  assert.deepEqual(m.state().pins, []);
  releaseDelete();
  await deleting;
  assert.deepEqual(m.state().pins, []);
});

test("a rejected old response body cannot set an error in the new pane", async () => {
  let pane = PANE, rejectBody;
  const http = fakeHttp([
    { ok: true, status: 200, json: () => new Promise((resolve, reject) => { rejectBody = reject; }) },
    reply(200, { pins: [] }),
  ]);
  const m = Pins.createModel({ http, paneOf: () => pane });
  const previous = m.load();
  await Promise.resolve();
  pane = "w1:p9";
  m.reset();
  await m.load();
  rejectBody(new Error("old body failed"));
  await previous;
  assert.equal(m.state().error, false);
  assert.equal(m.state().loading, false);
  assert.equal(m.state().loaded, true);
});

async function loaded(http) {
  const m = model(http);
  await m.load();
  return m;
}

test("remove drops the pin BEFORE the server answers, then keeps it dropped on 200", async () => {
  let release;
  const http = fakeHttp([
    reply(200, { pins: [pin({ id: "A", pinned_at: 3 }), pin({ id: "B", pinned_at: 2 })] }),
    () => new Promise((r) => { release = () => r(reply(200, { ok: true, removed: true })); }),
  ]);
  const m = await loaded(http);
  const seen = [];
  m.onChange(() => seen.push(m.state().pins.map((p) => p.id).join(",")));
  const pending = m.remove("A");
  assert.deepEqual(m.state().pins.map((p) => p.id), ["B"], "optimistic: already gone");
  assert.equal(http.calls[1].url, "/pane/w1%3Ap2/pins/A");
  assert.equal(http.calls[1].options.method, "DELETE");
  release();
  const res = await pending;
  assert.equal(res.ok, true);
  assert.deepEqual(m.state().pins.map((p) => p.id), ["B"]);
  assert.deepEqual(seen, ["B"]);
});

test("a refused unpin rolls back to the SAME position and carries the refusal", async () => {
  const detail = "No se pudo quitar el pin.";
  const http = fakeHttp([
    reply(200, { pins: [pin({ id: "A", pinned_at: 3 }), pin({ id: "B", pinned_at: 2 }), pin({ id: "C", pinned_at: 1 })] }),
    reply(500, { detail }),
  ]);
  const m = await loaded(http);
  const res = await m.remove("B");
  assert.equal(res.ok, false);
  assert.equal(res.status, 500);
  assert.equal(res.detail, detail);
  assert.deepEqual(m.state().pins.map((p) => p.id), ["A", "B", "C"]);
});

test("a network failure while unpinning also rolls back", async () => {
  const http = fakeHttp([reply(200, { pins: [pin({ id: "A" })] }), new Error("offline")]);
  const m = await loaded(http);
  const res = await m.remove("A");
  assert.equal(res.ok, false);
  assert.equal(res.status, 0);
  assert.deepEqual(m.state().pins.map((p) => p.id), ["A"]);
});

test("a rollback never lands in another pane's list", async () => {
  let pane = PANE;
  let release;
  const http = fakeHttp([
    reply(200, { pins: [pin({ id: "A" })] }),
    () => new Promise((r) => { release = () => r(reply(500, { detail: "x" })); }),
  ]);
  const m = Pins.createModel({ http: http, paneOf: () => pane });
  await m.load();
  const pending = m.remove("A");
  pane = "w1:p9";
  m.reset();
  release();
  await pending;
  assert.deepEqual(m.state().pins, []);
});

test("removing an unknown pin sends nothing", async () => {
  const http = fakeHttp([reply(200, { pins: [] })]);
  const m = await loaded(http);
  const res = await m.remove("ghost");
  assert.equal(res.ok, false);
  assert.equal(http.calls.length, 1);
});

test("a pin id that is not the route's shape is never put in a URL", async () => {
  const http = fakeHttp([reply(200, { pins: [pin({ id: "../x" })] })]);
  const m = await loaded(http);
  const res = await m.remove("../x");
  assert.equal(res.ok, false);
  assert.equal(http.calls.length, 1);
});

/* ---- wiring pins (source text) ------------------------------------------- */

test("pins.js paints with textContent only and fetches nothing at load", () => {
  const src = read("pins.js");
  assert.equal(/\.innerHTML\s*=|insertAdjacentHTML|outerHTML\s*=|document\.write/.test(src), false,
    "no HTML-parsing sink: pin text is data");
  assert.equal(/^\s*(fetch|http|deps\.http)\(/m.test(src), false, "no top-level request");
});

test("index.html loads pins.js before cockpit.js and keeps the sheet inert by default", () => {
  const html = read("index.html");
  const pins = html.indexOf('src="/pins.js"');
  const cockpit = html.indexOf('src="/cockpit.js"');
  assert.ok(pins !== -1, "pins.js must be loaded by index.html");
  assert.ok(pins < cockpit, "pins.js must load before cockpit.js (which creates it)");
  assert.match(html, /<section id="pins-sheet"[^>]*\binert\b/);
});

test("sw.js precaches pins.js and the harness serves it", () => {
  assert.ok(read("sw.js").includes('"/pins.js"'));
  const harness = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.ok(harness.includes('"pins.js"'));
});

test("both i18n catalogs carry every key the module asks for", () => {
  const src = read("pins.js");
  const keys = new Set();
  const re = /\bt\(\s*["'](pins\.[a-z_]+)["']/g;
  let m;
  while ((m = re.exec(src))) keys.add(m[1]);
  const html = read("index.html");
  const attr = /data-i18n(?:-[a-z-]+)?="(pins\.[a-z_]+)"/g;
  while ((m = attr.exec(html))) keys.add(m[1]);
  assert.ok(keys.size > 10, "the sheet speaks through i18n");
  const es = require("../../src/herdr_brain/static/i18n/es.js");
  const en = require("../../src/herdr_brain/static/i18n/en.js");
  for (const key of keys) {
    assert.ok(key in es, "es.js is missing " + key);
    assert.ok(key in en, "en.js is missing " + key);
  }
});
