/* P132-16 — the composer's «@» file-path autocomplete (static/at-complete.js).
 *
 * The pure half (caret-token parser, dirs-first sorter, safe insertion,
 * URL builder, highlight splitter, payload reader) is tested as plain
 * functions. The DOM controller runs against a fake surface: a fake
 * document (text-node elements), a manual clock and a hand-settled fetch,
 * so every S1–S4 rule is observable without a browser: ZERO requests at
 * creation, one debounced request per token, the epoch/pane guard, the
 * silent close on failure and the keyboard. Structural pins keep the
 * module inside the page's invariants (no HTML sink, injected fetch seam,
 * registration in the shell/stamp/harness, the composer wiring). */

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");
const AtComplete = require(path.join(STATIC, "at-complete.js"));

/* ---- fake surface ------------------------------------------------------ */

function fakeDocument(viewport) {
  const doc = { activeElement: null, documentElement: { clientWidth: viewport[0], clientHeight: viewport[1] } };
  doc.createElement = (tag) => fakeElement(doc, tag, { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 });
  return doc;
}

function fakeElement(doc, tag, rect) {
  const el = {
    tagName: String(tag).toUpperCase(), ownerDocument: doc, children: [], parentNode: null,
    style: {}, attributes: {}, listeners: {}, _classes: new Set(), _text: "",
    value: "", selectionStart: 0, selectionEnd: 0,
    get className() { return [...this._classes].join(" "); },
    set className(value) { this._classes = new Set(String(value).split(/\s+/).filter(Boolean)); },
    get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); },
    set textContent(value) { this._text = String(value); this.children = []; },
    get firstChild() { return this.children[0] || null; },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    removeChild(child) {
      const at = this.children.indexOf(child);
      if (at >= 0) this.children.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
    dispatchEvent(event) {
      try { event.target = event.target || this; event.currentTarget = this; }
      catch (err) { /* a real Event carries its own target accessors */ }
      let prevented = event.defaultPrevented === true;
      Object.defineProperty(event, "defaultPrevented", {
        get: () => prevented, configurable: true, enumerable: true,
      });
      event.preventDefault = () => { prevented = true; };
      (this.listeners[event.type] || []).slice().forEach((fn) => fn(event));
      return !prevented;
    },
    getBoundingClientRect() { return Object.assign({}, rect); },
    focus() { doc.activeElement = this; },
    setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
  };
  el.classList = {
    add: (name) => { el._classes.add(name); },
    remove: (name) => { el._classes.delete(name); },
    contains: (name) => el._classes.has(name),
    toggle: (name, force) => {
      const on = force === undefined ? !el._classes.has(name) : !!force;
      if (on) el._classes.add(name); else el._classes.delete(name);
      return on;
    },
  };
  return el;
}

/* A manual clock: the module's timers queue here and fire only when a test
 * says so, so the debounce is observed, never waited for. */
function fakeClock() {
  let seq = 0;
  const pending = new Map();
  return {
    setTimeout(fn, ms) { const id = ++seq; pending.set(id, { fn, ms }); return id; },
    clearTimeout(id) { pending.delete(id); },
    fire() {
      if (!pending.size) return null;
      const [id, entry] = pending.entries().next().value;
      pending.delete(id);
      entry.fn();
      return entry.ms;
    },
    get size() { return pending.size; },
  };
}

/* A hand-settled read: every call stays pending until the test replies it. */
function fakeHttp() {
  const calls = [];
  const fn = (url, options) => new Promise((resolve, reject) => {
    calls.push({ url, options, resolve, reject });
  });
  return {
    fn, calls,
    reply(body, status) {
      const call = calls[calls.length - 1];
      call.resolve({ ok: status === undefined || status < 400, status: status || 200, json: async () => body });
    },
  };
}

async function settle() {
  for (let i = 0; i < 6; i++) await new Promise((resolve) => setImmediate(resolve));
}

const BODY = {
  cwd: "/repo", available: true, query: "sr", mode: "filename", truncated: false,
  results: [
    { path: "src/herdr_brain/static/app.js", name: "app.js", size: 1, mtime: 0 },
    { path: "srv/README.md", name: "README.md", size: 1, mtime: 0 },
    { path: "src/herdr_brain/server.py", name: "server.py", size: 1, mtime: 0 },
  ],
};

const INLINE_RECT = { left: 12, top: 760, right: 378, bottom: 804, width: 366, height: 44 };
const EXPANDED_RECT = { left: 12, top: 56, right: 378, bottom: 772, width: 366, height: 716 };

/* A controller over the fake surface. `type(text, caret)` mimics a keystroke:
 * the focused input gets the value, the caret and one bubbling input event. */
function rig(options) {
  options = options || {};
  const doc = fakeDocument(options.viewport || [390, 844]);
  const host = fakeElement(doc, "div");
  host.classList.add("hidden");
  const input = fakeElement(doc, "textarea", options.rect || INLINE_RECT);
  const clock = fakeClock();
  const http = fakeHttp();
  let pane = options.pane === undefined ? "w1:p2" : options.pane;
  const ui = AtComplete.createAtComplete({
    doc, host, input, readFetch: http.fn,
    paneId: () => pane,
    setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout,
    debounceMs: options.debounceMs,
  });
  function type(text, caret) {
    if (options.unfocused !== true) input.focus();
    const at = caret === undefined ? text.length : caret;
    input.value = text;
    input.setSelectionRange(at, at);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function key(keyName, extra) {
    const event = Object.assign({ type: "keydown", key: keyName }, extra || {});
    input.dispatchEvent(event);
    return event;
  }
  return {
    ui, doc, host, input, clock, http, type, key,
    setPane: (next) => { pane = next; },
    rows: () => host.children.map((button) => button.getAttribute("data-path")),
    current: () => {
      const at = host.children.findIndex((button) => button.classList.contains("at-current"));
      return at < 0 ? null : host.children[at].getAttribute("data-path");
    },
  };
}

async function openWith(r, text) {
  r.type(text || "@sr");
  r.clock.fire();
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), true, "the list is open");
}

/* ---- pure: detectToken ------------------------------------------------- */

test("detectToken: «@» at the very start opens a token that ends at the caret", () => {
  assert.deepStrictEqual(AtComplete.detectToken("@sr", 3), { start: 0, end: 3, query: "sr" });
  assert.deepStrictEqual(AtComplete.detectToken("@", 1), { start: 0, end: 1, query: "" });
});

test("detectToken: «@» after a space or a newline opens a token; the range is the whole token", () => {
  assert.deepStrictEqual(AtComplete.detectToken("mira @src/main.py", 17), { start: 5, end: 17, query: "src/main.py" });
  assert.deepStrictEqual(AtComplete.detectToken("línea uno\n@srv", 14), { start: 10, end: 14, query: "srv" });
  // The caret inside the token still addresses the whole token.
  assert.deepStrictEqual(AtComplete.detectToken("@src/main.py", 6), { start: 0, end: 12, query: "src/main.py" });
  assert.deepStrictEqual(AtComplete.detectToken("a @b c", 4), { start: 2, end: 4, query: "b" });
});

test("detectToken: never inside an email or a word (foo@bar is not a token)", () => {
  assert.strictEqual(AtComplete.detectToken("foo@bar.com", 11), null);
  assert.strictEqual(AtComplete.detectToken("escribí a foo@bar", 17), null);
  assert.strictEqual(AtComplete.detectToken("a@b", 3), null);
  assert.strictEqual(AtComplete.detectToken("x@y", 3), null);
});

test("detectToken: no token before the «@», past a trailing space, or without a caret", () => {
  assert.strictEqual(AtComplete.detectToken("@sr", 0), null);
  assert.strictEqual(AtComplete.detectToken("@sr ", 4), null);
  assert.strictEqual(AtComplete.detectToken("hola @sr", 4), null);
  assert.strictEqual(AtComplete.detectToken("", 0), null);
  assert.strictEqual(AtComplete.detectToken("plain text", 10), null);
  assert.strictEqual(AtComplete.detectToken("@sr", 99), null);
});

/* ---- pure: sortEntries / entriesFromBody -------------------------------- */

test("sortEntries: directories first, then shallower paths, then lexicographic; pure copy", () => {
  const entries = [
    { path: "src/herdr_brain/static/app.js" },
    { path: "srv/README.md" },
    { path: "src/" },
    { path: "src/herdr_brain/server.py" },
    { path: "tests/js/strings.test.js", type: "dir" },
    { path: "", name: "dropped" },
    { name: "no path either" },
    null,
  ];
  const sorted = AtComplete.sortEntries(entries);
  assert.deepStrictEqual(sorted.map((row) => row.path), [
    "src/",                                   // dirs first (trailing slash or type)
    "tests/js/strings.test.js",
    "srv/README.md",                          // depth 2
    "src/herdr_brain/server.py",              // depth 3
    "src/herdr_brain/static/app.js",          // depth 4
  ]);
  assert.deepStrictEqual(sorted.map((row) => row.isDir), [true, true, false, false, false]);
  assert.strictEqual(sorted[2].name, "README.md");
  assert.strictEqual(sorted[0].name, "src");
  assert.strictEqual(entries.length, 8, "the input list is not mutated");
});

test("entriesFromBody: reads GET /workspace/search results; empty on unavailable or malformed", () => {
  assert.deepStrictEqual(AtComplete.entriesFromBody(BODY).map((row) => row.path), [
    "src/herdr_brain/static/app.js", "srv/README.md", "src/herdr_brain/server.py",
  ]);
  assert.deepStrictEqual(AtComplete.entriesFromBody({ available: false, results: BODY.results }), []);
  assert.deepStrictEqual(AtComplete.entriesFromBody({ results: [] }), []);
  assert.deepStrictEqual(AtComplete.entriesFromBody(null), []);
  assert.deepStrictEqual(AtComplete.entriesFromBody("nope"), []);
});

/* ---- pure: quotePath / applyInsertion / searchUrl / highlightParts ------- */

test("quotePath: double-quotes only a path with whitespace (inner quotes escaped)", () => {
  assert.strictEqual(AtComplete.quotePath("src/app.js"), "src/app.js");
  assert.strictEqual(AtComplete.quotePath("docs/str guide.md"), '"docs/str guide.md"');
  assert.strictEqual(AtComplete.quotePath('a "b" c.txt'), '"a \\"b\\" c.txt"');
});

test("applyInsertion: the «@token» range becomes the relative path, one space follows, caret after it", () => {
  assert.deepStrictEqual(AtComplete.applyInsertion("@sr", { start: 0, end: 3 }, "src/app.js"),
    { text: "src/app.js ", caret: 11 });
  // A whitespace already following the token is the one space: none is added.
  assert.deepStrictEqual(AtComplete.applyInsertion("mira @sr aquí", { start: 5, end: 8 }, "src/app.js"),
    { text: "mira src/app.js aquí", caret: 15 });
  assert.deepStrictEqual(AtComplete.applyInsertion("@sr", { start: 0, end: 3 }, "docs/str guide.md"),
    { text: '"docs/str guide.md" ', caret: 20 });
  assert.deepStrictEqual(AtComplete.applyInsertion("@sr aquí", { start: 0, end: 3 }, "src/app.js"),
    { text: "src/app.js aquí", caret: 10 });
  assert.deepStrictEqual(AtComplete.applyInsertion("@sr\nsegundo", { start: 0, end: 3 }, "src/app.js"),
    { text: "src/app.js\nsegundo", caret: 10 });
});

test("searchUrl: the real GET /workspace/search contract, encoded; null without a query or a pane", () => {
  assert.strictEqual(AtComplete.searchUrl("sr", "w1:p2"),
    "/workspace/search?mode=filename&q=sr&pane_id=w1%3Ap2");
  assert.strictEqual(AtComplete.searchUrl("a b/c", "x"), "/workspace/search?mode=filename&q=a%20b%2Fc&pane_id=x");
  assert.strictEqual(AtComplete.searchUrl("", "w1:p2"), null);
  assert.strictEqual(AtComplete.searchUrl("sr", ""), null);
  assert.strictEqual(AtComplete.searchUrl("sr", null), null);
});

test("highlightParts: splits the first typed fragment out of the path (case-insensitive, text only)", () => {
  assert.deepStrictEqual(AtComplete.highlightParts("src/herdr_brain/server.py", "sr"), [
    { text: "sr", hit: true }, { text: "c/herdr_brain/server.py", hit: false },
  ]);
  assert.deepStrictEqual(AtComplete.highlightParts("SRV/README.md", "rv"), [
    { text: "S", hit: false }, { text: "RV", hit: true }, { text: "/README.md", hit: false },
  ]);
  assert.deepStrictEqual(AtComplete.highlightParts("plain.txt", "zzz"), [{ text: "plain.txt", hit: false }]);
  assert.deepStrictEqual(AtComplete.highlightParts("plain.txt", ""), [{ text: "plain.txt", hit: false }]);
});

/* ---- controller: S1 (one debounced request per token) ------------------- */

test("S1: creating the controller sends nothing; a focused «@sr» sends ONE request after the debounce", async () => {
  const r = rig();
  assert.strictEqual(r.http.calls.length, 0);
  assert.strictEqual(r.ui.isOpen(), false);
  r.type("@sr");
  assert.strictEqual(r.http.calls.length, 0, "nothing before the debounce elapses");
  assert.strictEqual(r.clock.size, 1);
  assert.strictEqual(r.clock.fire(), 250, "~250 ms debounce");
  assert.strictEqual(r.http.calls.length, 1);
  assert.strictEqual(r.http.calls[0].url, "/workspace/search?mode=filename&q=sr&pane_id=w1%3Ap2");
  assert.strictEqual(r.http.calls[0].options.method, "GET");
  assert.ok(r.http.calls[0].options.signal, "the request is abortable");
  assert.strictEqual(r.ui.isOpen(), false, "nothing is shown until the answer lands");
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), true);
  assert.strictEqual(r.host.classList.contains("hidden"), false);
  assert.deepStrictEqual(r.rows(), ["srv/README.md", "src/herdr_brain/server.py", "src/herdr_brain/static/app.js"]);
  assert.strictEqual(r.current(), "srv/README.md", "the first row is highlighted");
});

test("S1: every row is a text node built through textContent (never an HTML sink)", async () => {
  const r = rig();
  r.type("@sr");
  r.clock.fire();
  r.http.reply({ available: true, results: [{ path: "<img onerror=alert(1)>.md" }] });
  await settle();
  const button = r.host.children[0];
  assert.strictEqual(button.tagName, "BUTTON");
  assert.strictEqual(button.type, "button");
  assert.strictEqual(button.className, "at-item at-current");
  assert.strictEqual(button.getAttribute("role"), "option");
  assert.strictEqual(button.getAttribute("aria-selected"), "true");
  assert.strictEqual(button.getAttribute("data-path"), "<img onerror=alert(1)>.md");
  assert.strictEqual(button.textContent, "<img onerror=alert(1)>.md");
  assert.deepStrictEqual(button.children.map((child) => [child.tagName, child.className]), [["SPAN", "at-path"]]);
});

test("S1: the typed fragment is wrapped in a <b class=\"at-hit\"> text node", async () => {
  const r = rig();
  await openWith(r);
  const label = r.host.children[1].children[0]; // src/herdr_brain/server.py
  assert.deepStrictEqual(label.children.map((child) => [child.tagName, child.className, child.textContent]), [
    ["B", "at-hit", "sr"],
    ["SPAN", "", "c/herdr_brain/server.py"],
  ]);
  assert.strictEqual(label.textContent, "src/herdr_brain/server.py");
});

test("S1: typing more inside the token restarts the debounce (the stale answer is discarded)", async () => {
  const r = rig();
  r.type("@s");
  r.clock.fire();
  assert.strictEqual(r.http.calls.length, 1);
  r.http.reply(BODY); // the answer for «s» lands while «sr» is already the token
  r.type("@sr");
  assert.strictEqual(r.clock.size, 1);
  r.clock.fire();
  await settle();
  assert.strictEqual(r.http.calls.length, 2);
  assert.strictEqual(r.http.calls[1].url, "/workspace/search?mode=filename&q=sr&pane_id=w1%3Ap2");
  assert.strictEqual(r.ui.isOpen(), false, "the «s» rows never painted");
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), true);
});

test("S1: a custom debounce is honoured", () => {
  const r = rig({ debounceMs: 10 });
  r.type("@sr");
  assert.strictEqual(r.clock.fire(), 10);
});

test("S1: placement — above a low short box, below a high short box, over a tall box's lower end", async () => {
  const inline = rig();
  await openWith(inline);
  assert.strictEqual(inline.host.style.bottom, "90px"); // 844 - (760 - 6)
  assert.strictEqual(inline.host.style.top, "auto");
  assert.strictEqual(inline.host.style.left, "12px");
  assert.strictEqual(inline.host.style.width, "366px");
  assert.strictEqual(inline.host.style.maxHeight, "337.6px"); // 40dvh

  // The phone composer sits on TOP of the screen (69px of room above):
  // the list hangs below the box instead of leaving the viewport.
  const high = rig({ rect: { left: 16, top: 69, right: 163.27, bottom: 113, width: 147.27, height: 44 } });
  await openWith(high);
  assert.strictEqual(high.host.style.top, "119px"); // 113 + 6
  assert.strictEqual(high.host.style.bottom, "auto");
  assert.strictEqual(high.host.style.left, "16px");
  assert.strictEqual(high.host.style.width, "280px", "wider than the narrow box, clamped to the viewport");
  assert.strictEqual(high.host.style.maxHeight, "337.6px");

  const expanded = rig({ rect: EXPANDED_RECT });
  await openWith(expanded);
  assert.strictEqual(expanded.host.style.bottom, "78px"); // 844 - (772 - 6)
  assert.strictEqual(expanded.host.style.top, "auto");
  assert.strictEqual(expanded.host.style.width, "366px");
  assert.strictEqual(expanded.host.style.maxHeight, "337.6px");

  // A grown box (300px) in the lower half with less than the cap above
  // it: the cap follows the room, so the list never leaves the viewport.
  const cramped = rig({ rect: { left: 12, top: 280, right: 378, bottom: 580, width: 366, height: 300 } });
  await openWith(cramped);
  assert.strictEqual(cramped.host.style.bottom, "570px"); // 844 - (280 - 6)
  assert.strictEqual(cramped.host.style.top, "auto");
  assert.strictEqual(cramped.host.style.maxHeight, "274px"); // 280 - 6
});

/* ---- controller: S3 (zero requests, cancelled timers, stale discarded) -- */

test("S3: a bare «@» (empty token) sends nothing and keeps nothing pending", () => {
  const r = rig();
  r.type("@");
  assert.strictEqual(r.clock.size, 0);
  assert.strictEqual(r.http.calls.length, 0);
});

test("S3: text without a token sends nothing; leaving the token closes an open list", async () => {
  const r = rig();
  r.type("hola");
  r.type("foo@bar");
  assert.strictEqual(r.clock.size, 0);
  assert.strictEqual(r.http.calls.length, 0);
  await openWith(r);
  r.type("@sr y más");
  assert.strictEqual(r.ui.isOpen(), false);
  assert.strictEqual(r.host.classList.contains("hidden"), true);
  assert.strictEqual(r.host.children.length, 0);
});

test("S3: an unfocused composer sends nothing (programmatic value changes included)", () => {
  const r = rig({ unfocused: true });
  r.type("@sr");
  assert.strictEqual(r.clock.size, 0);
  assert.strictEqual(r.http.calls.length, 0);
});

test("S3: no active pane → no request", () => {
  const r = rig({ pane: null });
  r.type("@sr");
  assert.strictEqual(r.clock.size, 0);
  assert.strictEqual(r.http.calls.length, 0);
});

test("S3: blur cancels the pending debounce timer (0 requests)", () => {
  const r = rig();
  r.type("@sr");
  assert.strictEqual(r.clock.size, 1);
  r.input.dispatchEvent(new Event("blur"));
  assert.strictEqual(r.clock.size, 0);
  assert.strictEqual(r.clock.fire(), null);
  assert.strictEqual(r.http.calls.length, 0);
});

test("S3: blur aborts the in-flight request and discards its answer", async () => {
  const r = rig();
  r.type("@sr");
  r.clock.fire();
  const signal = r.http.calls[0].options.signal;
  assert.strictEqual(signal.aborted, false);
  r.input.dispatchEvent(new Event("blur"));
  assert.strictEqual(signal.aborted, true);
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), false);
  assert.strictEqual(r.host.children.length, 0);
});

test("S3: close() on a pane change aborts in-flight and the stale answer never paints", async () => {
  const r = rig();
  r.type("@sr");
  r.clock.fire();
  r.ui.close("pane");
  assert.strictEqual(r.http.calls[0].options.signal.aborted, true);
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), false);
  assert.strictEqual(r.host.classList.contains("hidden"), true);
});

test("S3: an answer for another pane is discarded even without close()", async () => {
  const r = rig();
  r.type("@sr");
  r.clock.fire();
  r.setPane("w1:p9");
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), false);
});

test("S3: an empty answer leaves the list closed", async () => {
  const r = rig();
  r.type("@zz");
  r.clock.fire();
  r.http.reply({ available: true, results: [] });
  await settle();
  assert.strictEqual(r.ui.isOpen(), false);
  assert.strictEqual(r.host.classList.contains("hidden"), true);
});

/* ---- controller: S4 (silent close) -------------------------------------- */

for (const [label, status] of [["404", 404], ["500", 500]]) {
  test(`S4: a ${label} closes silently`, async () => {
    const r = rig();
    r.type("@sr");
    r.clock.fire();
    r.http.reply({ detail: "nope" }, status);
    await settle();
    assert.strictEqual(r.ui.isOpen(), false);
    assert.strictEqual(r.host.classList.contains("hidden"), true);
    assert.strictEqual(r.host.children.length, 0);
  });
}

test("S4: a network failure (rejected fetch) closes silently and the next token still works", async () => {
  const r = rig();
  r.type("@sr");
  r.clock.fire();
  r.http.calls[0].reject(new TypeError("Failed to fetch"));
  await settle();
  assert.strictEqual(r.ui.isOpen(), false);
  r.type("@srv");
  r.clock.fire();
  r.http.reply(BODY);
  await settle();
  assert.strictEqual(r.ui.isOpen(), true);
});

test("S4: a malformed body (json() throws) closes silently", async () => {
  const r = rig();
  r.type("@sr");
  r.clock.fire();
  r.http.calls[0].resolve({ ok: true, status: 200, json: async () => { throw new SyntaxError("bad json"); } });
  await settle();
  assert.strictEqual(r.ui.isOpen(), false);
});

test("S4: a failure of a STALE request never touches the live one", async () => {
  const r = rig();
  r.type("@s");
  r.clock.fire();
  r.type("@sr");
  r.clock.fire();
  r.http.reply(BODY); // the live «sr» answer (the last call)
  await settle();
  assert.strictEqual(r.ui.isOpen(), true);
  r.http.calls[0].reject(new TypeError("Failed to fetch"));
  await settle();
  assert.strictEqual(r.ui.isOpen(), true, "the stale failure is discarded by the epoch guard");
});

/* ---- controller: keyboard + S2 (insertion) ------------------------------ */

test("S2: ArrowDown/ArrowUp move the highlight (wrapping) and repaint aria-selected", async () => {
  const r = rig();
  await openWith(r);
  assert.strictEqual(r.key("ArrowDown").defaultPrevented, true);
  assert.strictEqual(r.current(), "src/herdr_brain/server.py");
  r.key("ArrowDown");
  assert.strictEqual(r.current(), "src/herdr_brain/static/app.js");
  r.key("ArrowDown");
  assert.strictEqual(r.current(), "srv/README.md", "wraps to the first row");
  assert.strictEqual(r.key("ArrowUp").defaultPrevented, true);
  assert.strictEqual(r.current(), "src/herdr_brain/static/app.js", "wraps to the last row");
  assert.deepStrictEqual(r.host.children.map((button) => button.getAttribute("aria-selected")),
    ["false", "false", "true"]);
});

test("S2: Enter picks the highlighted row: the token becomes the path, the list closes, caret + focus stay", async () => {
  const r = rig();
  r.type("mira @sr aquí", 8);
  r.clock.fire();
  r.http.reply(BODY);
  await settle();
  let inputs = 0;
  r.input.addEventListener("input", () => { inputs++; });
  const event = r.key("Enter");
  assert.strictEqual(event.defaultPrevented, true, "the list owns this Enter (the form must not submit)");
  assert.strictEqual(r.input.value, "mira srv/README.md aquí");
  assert.strictEqual(r.input.selectionStart, 18);
  assert.strictEqual(r.input.selectionEnd, 18);
  assert.strictEqual(r.doc.activeElement, r.input);
  assert.strictEqual(inputs, 1, "one honest input event (the autogrow seam) — no keystroke happened");
  assert.strictEqual(r.ui.isOpen(), false);
  assert.strictEqual(r.host.classList.contains("hidden"), true);
});

test("S2: Tab picks the highlighted row; a row click picks its own row", async () => {
  const r = rig();
  await openWith(r);
  r.host.children[2].dispatchEvent(new Event("click"));
  assert.strictEqual(r.input.value, "src/herdr_brain/static/app.js ");
  assert.strictEqual(r.input.selectionStart, 30);
  assert.strictEqual(r.ui.isOpen(), false);

  const t = rig();
  await openWith(t);
  t.key("ArrowDown");
  assert.strictEqual(t.key("Tab").defaultPrevented, true);
  assert.strictEqual(t.input.value, "src/herdr_brain/server.py ");
  assert.strictEqual(t.ui.isOpen(), false);
});

test("S2: a path with whitespace is inserted quoted", async () => {
  const r = rig();
  r.type("@str");
  r.clock.fire();
  r.http.reply({ available: true, results: [{ path: "docs/str guide.md" }] });
  await settle();
  r.key("Enter");
  assert.strictEqual(r.input.value, '"docs/str guide.md" ');
  assert.strictEqual(r.input.selectionStart, 20);
});

test("S2: mousedown on the list is cancelled so the draft keeps the focus", () => {
  const r = rig();
  const event = { type: "mousedown" };
  r.host.dispatchEvent(event);
  assert.strictEqual(event.defaultPrevented, true);
});

test("Escape closes the list and keeps the draft", async () => {
  const r = rig();
  await openWith(r);
  assert.strictEqual(r.key("Escape").defaultPrevented, true);
  assert.strictEqual(r.ui.isOpen(), false);
  assert.strictEqual(r.input.value, "@sr");
  assert.strictEqual(r.key("Escape").defaultPrevented, false, "a second Escape is not the list's");
});

test("keyboard: the list ignores keys while closed, a prevented event and an IME composition", async () => {
  const r = rig();
  assert.strictEqual(r.key("ArrowDown").defaultPrevented, false);
  assert.strictEqual(r.key("Enter").defaultPrevented, false);
  await openWith(r);
  r.key("Enter", { defaultPrevented: true });
  assert.strictEqual(r.input.value, "@sr", "a palette-owned Enter is left alone");
  r.key("Enter", { isComposing: true });
  r.key("Enter", { keyCode: 229 });
  assert.strictEqual(r.input.value, "@sr", "an IME candidate Enter never picks");
  assert.strictEqual(r.ui.isOpen(), true);
});

test("S2: a pick with no token at the caret anymore inserts nothing", async () => {
  const r = rig();
  await openWith(r);
  r.input.setSelectionRange(0, 0); // the caret left the token without an input event
  r.key("Enter");
  assert.strictEqual(r.input.value, "@sr");
  assert.strictEqual(r.ui.isOpen(), false);
});

/* ---- structural pins --------------------------------------------------- */

test("the module never parses HTML, never fetches by itself and never toasts", () => {
  const src = read("at-complete.js");
  assert.equal(/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(src), false);
  assert.equal(/\bfetch\(/.test(src), false, "searches ride the injected readFetch seam");
  assert.equal(/toast/i.test(src), false, "a failure closes silently: no toast call can exist");
  assert.equal(/var\(--panel-2/.test(src), false);
});

test("index.html: the script loads right after composer-expanded.js, before zoom.js (adjacency pins intact)", () => {
  const html = read("index.html");
  assert.match(html, /<script src="\/composer-expanded\.js"><\/script>\s*<script src="\/at-complete\.js"><\/script>/);
  assert.match(html, /<script src="\/at-complete\.js"><\/script>[\s\S]*<script src="\/zoom\.js"><\/script>\s*<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
});

test("index.html: the body-level listbox with its 44px rows and CSS pins; the panel-2 count stays 9", () => {
  const html = read("index.html");
  assert.match(html, /<div id="at-complete" class="hidden" role="listbox" data-i18n-aria-label="at\.aria"><\/div>/);
  assert.strictEqual((html.match(/<div id="at-complete"/g) || []).length, 1);
  const box = html.slice(html.indexOf("    #at-complete {"), html.indexOf("    #at-complete.hidden"));
  assert.ok(box.length > 0 && box.length < 2000, "the #at-complete rule block was found");
  assert.match(box, /position:\s*fixed/);
  assert.match(box, /z-index:\s*24/);
  assert.match(box, /overflow-y:\s*auto/);
  const item = html.slice(html.indexOf("    .at-item {"), html.indexOf("    .at-item.at-current"));
  assert.ok(item.length > 0 && item.length < 2000, "the .at-item rule block was found");
  assert.match(item, /min-height:\s*44px/);
  assert.match(item, /width:\s*100%/);
  assert.strictEqual((html.match(/var\(--panel-2\b/g) || []).length, 9);
  assert.match(html, /#conversation \.turn\.has-rendered > span:not\(\.who\)/, "direct-child CSS untouched");
});

test("the module is part of the offline shell, the browser harness and the build stamp", () => {
  assert.match(read("sw.js"), /"\/at-complete\.js"/);
  const pwa = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.match(pwa, /"at-complete\.js"/);
  const server = fs.readFileSync(path.join(STATIC, "..", "server.py"), "utf8");
  assert.match(server, /\('src="\/at-complete\.js"', 'src="\/at-complete\.js\?v=\{v\}"'\),/);
});

test("i18n: both dictionaries carry the listbox label in sync", () => {
  const es = require(path.join(STATIC, "i18n/es.js"));
  const en = require(path.join(STATIC, "i18n/en.js"));
  assert.strictEqual(typeof es["at.aria"], "string");
  assert.strictEqual(typeof en["at.aria"], "string");
  assert.notStrictEqual(es["at.aria"], en["at.aria"]);
});

test("app.js wires the controller with readFetch and the active pane; a pane change closes it", () => {
  const app = read("app.js");
  const start = app.indexOf("var atCompleteUI = window.AtComplete");
  const end = app.indexOf(": null;", start);
  const body = app.slice(start, end);
  assert.ok(start > 0 && end > start);
  assert.match(body, /AtComplete\.createAtComplete\(\{/);
  assert.match(body, /input:\s*replyInput/);
  assert.match(body, /readFetch:\s*readFetch/);
  assert.match(body, /paneId:\s*function \(\) \{ return activePalettePane\(\); \}/);
  assert.match(body, /\$\("at-complete"\)/, "degrades to no autocomplete without the markup");
  const reset = app.slice(app.indexOf("function resetProjectCommandsOnPaneChange()"),
    app.indexOf("function fetchProjectCommandsOnOpen()"));
  assert.match(reset, /if \(atCompleteUI\) atCompleteUI\.close\("pane"\);/);
});
