/* Attachments (P132-15): the pure state and text helpers of
 * static/attachments.js, plus structural wiring pins.
 *
 * LIMITS, stated plainly: chips, paste, the camera input and the upload
 * fetch need a real DOM — they are EXECUTED in tests/browser/test_attachments.py.
 * Here the decisions that must never drift run: marker numbering, caret
 * insertion, marker→path substitution, objectURL lifecycle, error text.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const Attachments = require("../../src/herdr_brain/static/attachments.js");

function fakeUrl() {
  const log = { created: [], revoked: [] };
  return {
    log,
    create(file) {
      const url = "blob:test/" + (log.created.length + 1);
      log.created.push({ file, url });
      return url;
    },
    revoke(url) { log.revoked.push(url); },
  };
}

/* ---- markers ------------------------------------------------------------ */

test("marker() is the literal [Imagen #N] contract", () => {
  assert.equal(Attachments.marker(1), "[Imagen #1]");
  assert.equal(Attachments.marker(12), "[Imagen #12]");
});

test("insertMarker puts the marker at the caret and leaves the caret after it", () => {
  const out = Attachments.insertMarker("hello world", 5, 5, "[Imagen #1]");
  assert.equal(out.value, "hello [Imagen #1] world");
  assert.equal(out.caret, "hello [Imagen #1] ".length);
});

test("insertMarker replaces a selection and pads only where it touches text", () => {
  assert.equal(Attachments.insertMarker("abcdef", 2, 4, "[Imagen #1]").value, "ab [Imagen #1] ef");
  assert.equal(Attachments.insertMarker("", 0, 0, "[Imagen #1]").value, "[Imagen #1] ");
  assert.equal(Attachments.insertMarker("see ", 4, 4, "[Imagen #2]").value, "see [Imagen #2] ");
  assert.equal(Attachments.insertMarker("x", 0, 0, "[Imagen #1]").value, "[Imagen #1] x");
});

test("insertMarker clamps a caret outside the text to the end", () => {
  assert.equal(Attachments.insertMarker("ab", 99, 99, "[Imagen #1]").value, "ab [Imagen #1] ");
  assert.equal(Attachments.insertMarker("ab", -3, null, "[Imagen #1]").value, "[Imagen #1] ab");
});

test("removeMarker drops the marker and one neighbouring space, only the first hit", () => {
  assert.equal(Attachments.removeMarker("a [Imagen #1] b", "[Imagen #1]"), "a b");
  assert.equal(Attachments.removeMarker("[Imagen #1] hola", "[Imagen #1]"), "hola");
  assert.equal(Attachments.removeMarker("hola [Imagen #1]", "[Imagen #1]"), "hola");
  assert.equal(Attachments.removeMarker("sin marcador", "[Imagen #1]"), "sin marcador");
  assert.equal(
    Attachments.removeMarker("[Imagen #1] y [Imagen #1]", "[Imagen #1]"),
    "y [Imagen #1]",
  );
  assert.equal(Attachments.removeMarker("[Imagen #10]", "[Imagen #1]"), "[Imagen #10]");
});

/* ---- store: numbering, lifecycle, objectURL (S1, S5) --------------------- */

test("add() numbers chips from 1 and creates ONE objectURL per file", () => {
  const url = fakeUrl();
  const store = Attachments.createStore({ url });
  const a = store.add({ name: "a.png" });
  const b = store.add({ name: "b.png" });
  assert.equal(a.n, 1);
  assert.equal(b.n, 2);
  assert.equal(a.marker, "[Imagen #1]");
  assert.equal(a.state, "uploading");
  assert.equal(a.objectUrl, "blob:test/1");
  assert.equal(url.log.created.length, 2);
  assert.equal(store.list().length, 2);
});

test("remove() revokes that chip's objectURL and nothing else (S5)", () => {
  const url = fakeUrl();
  const store = Attachments.createStore({ url });
  const a = store.add({ name: "a.png" });
  store.add({ name: "b.png" });
  const gone = store.remove(a.id);
  assert.equal(gone.marker, "[Imagen #1]");
  assert.deepEqual(url.log.revoked, ["blob:test/1"]);
  assert.equal(store.list().length, 1);
  assert.equal(store.remove(a.id), null, "removing twice is a no-op");
  assert.deepEqual(url.log.revoked, ["blob:test/1"], "never revoked twice");
});

test("clear() revokes every objectURL and restarts the numbering", () => {
  const url = fakeUrl();
  const store = Attachments.createStore({ url });
  store.add({ name: "a.png" });
  store.add({ name: "b.png" });
  store.clear();
  assert.deepEqual(url.log.revoked.sort(), ["blob:test/1", "blob:test/2"]);
  assert.equal(store.list().length, 0);
  assert.equal(store.add({ name: "c.png" }).n, 1);
});

test("a numbering gap after remove is never reused inside one draft", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  store.add({});
  store.remove(a.id);
  assert.equal(store.add({}).n, 3, "[Imagen #1] must not point at a different file");
});

test("fail() revokes and removes the chip", () => {
  const url = fakeUrl();
  const store = Attachments.createStore({ url });
  const a = store.add({});
  const failed = store.fail(a.id);
  assert.equal(failed.id, a.id);
  assert.deepEqual(url.log.revoked, ["blob:test/1"]);
  assert.equal(store.list().length, 0);
});

test("a store with no URL API still works (no preview)", () => {
  const store = Attachments.createStore({ url: null });
  const a = store.add({});
  assert.equal(a.objectUrl, "");
  assert.doesNotThrow(() => store.remove(a.id));
});

test("a throwing createObjectURL degrades to no preview, never to a lost chip", () => {
  const store = Attachments.createStore({
    url: { create() { throw new Error("boom"); }, revoke() {} },
  });
  const a = store.add({});
  assert.equal(a.objectUrl, "");
  assert.equal(store.list().length, 1);
});

/* ---- ghost answers and in-flight sends (verifier findings) ----------------- */

test("has() is true only while the chip is in the store", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  assert.equal(store.has(a.id), true);
  store.remove(a.id);
  assert.equal(store.has(a.id), false);
  assert.equal(store.has("nope"), false);
});

test("ids() lists every chip at this moment, in order", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  assert.deepEqual(store.ids(), []);
  const a = store.add({});
  const b = store.add({});
  store.remove(a.id);
  assert.deepEqual(store.ids(), [b.id]);
});

test("release() drops only the sent chips and keeps (and returns) the rest", () => {
  const url = fakeUrl();
  const store = Attachments.createStore({ url });
  const a = store.add({});
  const b = store.add({});
  store.ready(a.id, { path: "/a.png" });
  const left = store.release([a.id]);
  assert.deepEqual(url.log.revoked, ["blob:test/1"], "only the sent chip's URL is revoked");
  assert.deepEqual(left.map((i) => i.id), [b.id]);
  assert.equal(store.list().length, 1);
  assert.equal(store.add({}).n, 3, "numbering goes on while a chip survives");
});

test("release() of every chip restarts the numbering like a clear", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  store.ready(a.id, { path: "/a.png" });
  assert.deepEqual(store.release([a.id]), []);
  assert.equal(store.add({}).n, 1);
});

test("release() ignores unknown ids and never revokes twice", () => {
  const url = fakeUrl();
  const store = Attachments.createStore({ url });
  const a = store.add({});
  store.release([a.id, a.id, "ghost"]);
  assert.deepEqual(url.log.revoked, ["blob:test/1"]);
});

/* ---- compose: markers → returned PATH (S3) -------------------------------- */

test("compose() swaps each ready marker for the path the server returned", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  const b = store.add({});
  store.ready(a.id, { path: "/state/uploads/w1p2-abc-1234.png" });
  store.ready(b.id, { path: "/state/uploads/w1p2-abc-5678.jpg" });
  assert.equal(
    store.compose("mira [Imagen #1] y [Imagen #2] ya"),
    "mira /state/uploads/w1p2-abc-1234.png y /state/uploads/w1p2-abc-5678.jpg ya",
  );
});

test("compose() never lets a path act as a replacement pattern ($ & ` ')", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  store.ready(a.id, { path: "/x/$&$1$`$'.png" });
  assert.equal(store.compose("[Imagen #1]"), "/x/$&$1$`$'.png");
});

test("compose() leaves a marker without a ready chip literal", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  assert.equal(store.compose("[Imagen #1] y [Imagen #7]"), "[Imagen #1] y [Imagen #7]");
  store.ready(a.id, { path: "/p.png" });
  assert.equal(store.compose("[Imagen #1] y [Imagen #7]"), "/p.png y [Imagen #7]");
});

test("compose() replaces #1 without eating #10", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const items = [];
  for (let i = 0; i < 10; i++) items.push(store.add({}));
  store.ready(items[0].id, { path: "/one.png" });
  store.ready(items[9].id, { path: "/ten.png" });
  assert.equal(store.compose("[Imagen #10] [Imagen #1]"), "/ten.png /one.png");
});

test("compose() substitutes every occurrence of a marker typed twice", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  store.ready(a.id, { path: "/p.png" });
  assert.equal(store.compose("[Imagen #1] [Imagen #1]"), "/p.png /p.png");
});

test("pending() counts uploads in flight; a ready chip is not pending", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  store.add({});
  assert.equal(store.pending(), 2);
  store.ready(a.id, { path: "/p.png" });
  assert.equal(store.pending(), 1);
});

test("ready() on a chip that is gone is ignored", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  store.remove(a.id);
  assert.equal(store.ready(a.id, { path: "/p.png" }), null);
});

test("ready() without a usable path is a failure, not a silent send of the marker", () => {
  const store = Attachments.createStore({ url: fakeUrl() });
  const a = store.add({});
  assert.equal(store.ready(a.id, { path: "" }), null);
  assert.equal(store.ready(a.id, {}), null);
  assert.equal(store.ready(a.id, null), null);
  assert.equal(store.list()[0].state, "uploading");
});

/* ---- error text (S4: 400 / 413 / real 415 visible) ------------------------- */

test("describeFailure carries the HTTP status and the server's own text", () => {
  assert.deepEqual(
    Attachments.describeFailure(415, { detail: "Tipo de archivo no permitido." }),
    { status: 415, detail: "Tipo de archivo no permitido." },
  );
  assert.deepEqual(
    Attachments.describeFailure(413, { detail: "El archivo supera el máximo permitido (10 MB)." }),
    { status: 413, detail: "El archivo supera el máximo permitido (10 MB)." },
  );
  assert.deepEqual(
    Attachments.describeFailure(400, { detail: "Archivo vacío o inválido." }),
    { status: 400, detail: "Archivo vacío o inválido." },
  );
});

test("describeFailure tolerates a missing, structured or hostile detail", () => {
  assert.deepEqual(Attachments.describeFailure(502, null), { status: 502, detail: "" });
  assert.deepEqual(Attachments.describeFailure(422, { detail: [{ msg: "x" }] }), { status: 422, detail: "" });
  assert.equal(Attachments.describeFailure(500, { detail: "x".repeat(900) }).detail.length, 200);
});

/* ---- wiring pins ------------------------------------------------------------ */

test("the composer markup carries the camera trigger with capture", () => {
  const html = read("index.html");
  assert.match(html, /<input[^>]*id="attach-file"[^>]*type="file"[^>]*accept="image\/\*"[^>]*capture="environment"|<input[^>]*id="attach-file"[^>]*capture="environment"/);
  assert.match(html, /id="attach-camera"/);
  assert.match(html, /id="attach-row"/);
  assert.match(html, /<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
});

test("the module is part of the offline shell", () => {
  assert.match(read("sw.js"), /"\/attachments\.js"/);
});

test("the module never parses HTML and never fetches by itself", () => {
  const src = read("attachments.js");
  assert.equal(/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(src), false);
  assert.equal(/\bfetch\(/.test(src), false, "uploads ride the injected writeFetch seam");
});

test("app.js sends the COMPOSED text through the destructive guard", () => {
  const app = read("app.js");
  const start = app.indexOf("function sendComposerReply(steer)");
  const end = app.indexOf("function performComposerSend", start);
  const body = app.slice(start, end);
  assert.ok(start > 0 && end > start);
  assert.match(body, /attachmentsUI\.compose\(/);
  assert.ok(
    body.indexOf("attachmentsUI.compose(") < body.indexOf("isDestructiveInput(text)"),
    "markers must be swapped for paths BEFORE the guard reads the text",
  );
});

test("a successful send releases ITS chips only; the draft survives a failed one", () => {
  const app = read("app.js");
  const start = app.indexOf("function performComposerSend");
  const end = app.indexOf("Steer (S12, PN-05 S1)", start);
  const body = app.slice(start, end);
  assert.match(body, /replyInput\.value = "";\s*[\s\S]*?attachmentsUI\.release\(sentChips\)/);
  assert.equal((body.match(/attachmentsUI\.release\(/g) || []).length, 1);
  assert.equal(/attachmentsUI\.clear\(/.test(body), false, "a send must not wipe chips added while it was in flight");
});
