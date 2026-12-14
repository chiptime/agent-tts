/* node --test suite for the POST-03 adaptive-layout rail model.
 *
 * The pure logic lives in app.js inside the marked block
 * `/* @rail-pure-start *​/` … `/* @rail-pure-end *​/` (same extraction
 * pattern as new-session.test.js): a two-finger-tap state machine, the
 * interactive-target guard and the localStorage preference reader.
 * Everything here drives the pure factory — no DOM, no fetches, no
 * dependencies — so the wiring in the IIFE stays browser-proven by the
 * Playwright suite (tests/browser/test_adaptive_layout.py). */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
/* PN-22 phase 1: the rail pure block moved verbatim into herd-sheet.js —
 * this read is the moved import path, nothing else changed. */
const appSrc = fs.readFileSync(path.join(staticDir, "herd-sheet.js"), "utf8");

/* ---- extract and evaluate the pure block ---- */

function loadModel() {
  const START = "/* @rail-pure-start */";
  const END = "/* @rail-pure-end */";
  const start = appSrc.indexOf(START);
  const end = appSrc.indexOf(END);
  assert.notEqual(start, -1, "app.js must mark the rail pure block");
  assert.notEqual(end, -1, "app.js must close the rail pure block");
  const block = appSrc.slice(start + START.length, end);
  const factory = new Function(block + "\nreturn railModel();");
  return factory();
}

const model = loadModel();

/* ---- fakes ---- */

function fakeStorage(initial) {
  const store = initial === undefined ? {} : { [model.RAIL_KEY]: initial };
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
  };
}

function el(matches) {
  /* A minimal stand-in: closest(selector) consults a fixed answer table
   * so tests never build a real DOM. `null` closest mimics exotic nodes. */
  return {
    closest: matches === undefined ? null : (selector) => (matches[selector] ? {} : null),
  };
}

const INTERACTIVE = 'button, a, input, select, textarea, [role="button"]';

/* ---- rail preference ---- */

test("readRailPref defaults to open", () => {
  assert.equal(model.readRailPref(fakeStorage()), "open");
});

test("readRailPref honors a stored collapsed preference", () => {
  assert.equal(model.readRailPref(fakeStorage("collapsed")), "collapsed");
});

test("readRailPref normalizes unknown values to open", () => {
  assert.equal(model.readRailPref(fakeStorage("hidden")), "open");
  assert.equal(model.readRailPref(fakeStorage("")), "open");
});

test("writeRailPref normalizes to the two known values", () => {
  const storage = fakeStorage();
  model.writeRailPref(storage, "collapsed");
  assert.equal(storage.getItem(model.RAIL_KEY), "collapsed");
  model.writeRailPref(storage, "open");
  assert.equal(storage.getItem(model.RAIL_KEY), "open");
  model.writeRailPref(storage, "banana");
  assert.equal(storage.getItem(model.RAIL_KEY), "open");
  model.writeRailPref(storage, 42);
  assert.equal(storage.getItem(model.RAIL_KEY), "open");
});

/* ---- interactive-target guard ---- */

test("isInteractiveTarget: plain containers are free for the gesture", () => {
  assert.equal(model.isInteractiveTarget(el({})), false);
});

test("isInteractiveTarget: buttons and their descendants are not", () => {
  assert.equal(model.isInteractiveTarget(el({ [INTERACTIVE]: true })), true);
  assert.equal(model.isInteractiveTarget(null), false);
  assert.equal(model.isInteractiveTarget(el(undefined)), false); // no closest at all
});

/* ---- two-finger tap state machine ---- */

function tap(gesture, id, x, y, target, ts, type) {
  return gesture.up({
    pointerId: id,
    pointerType: type || "touch",
    clientX: x,
    clientY: y,
    target: target || el({}),
    ts,
  });
}

function down(gesture, id, x, y, target, ts, type) {
  return gesture.down({
    pointerId: id,
    pointerType: type || "touch",
    clientX: x,
    clientY: y,
    target: target || el({}),
    ts,
  });
}

test("a clean two-finger tap toggles exactly once", () => {
  const g = model.createRailGesture();
  assert.equal(down(g, 1, 100, 200, null, 0), null);
  assert.equal(down(g, 2, 130, 210, null, 120), null);
  assert.equal(tap(g, 1, 101, 202, null, 200), null);
  assert.equal(tap(g, 2, 129, 211, null, 230), "toggle");
});

test("the gesture re-arms after a completed tap", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  down(g, 2, 30, 10, null, 100);
  tap(g, 1, 0, 1, null, 150);
  assert.equal(tap(g, 2, 30, 10, null, 180), "toggle");
  down(g, 3, 0, 0, null, 1000);
  down(g, 4, 30, 10, null, 1100);
  assert.equal(tap(g, 3, 0, 0, null, 1150), null);
  assert.equal(tap(g, 4, 30, 10, null, 1200), "toggle");
});

test("a late second finger kills the gesture", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  down(g, 2, 30, 10, null, model.GESTURE_WINDOW_MS + 1);
  tap(g, 1, 0, 0, null, 500);
  assert.equal(tap(g, 2, 30, 10, null, 520), null);
});

test("a dragging finger never toggles", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  down(g, 2, 30, 10, null, 100);
  assert.equal(tap(g, 1, 60, 40, null, 150), null); // 50px drag
  assert.equal(tap(g, 2, 30, 10, null, 180), null);
});

test("an interactive first or second target kills the gesture", () => {
  const onButton = el({ [INTERACTIVE]: true });
  let g = model.createRailGesture();
  down(g, 1, 0, 0, onButton, 0);
  down(g, 2, 30, 10, null, 100);
  assert.equal(tap(g, 1, 0, 0, onButton, 150), null);
  assert.equal(tap(g, 2, 30, 10, null, 180), null);

  g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  down(g, 2, 30, 10, onButton, 100);
  assert.equal(tap(g, 1, 0, 0, null, 150), null);
  assert.equal(tap(g, 2, 30, 10, onButton, 180), null);
});

test("a mouse never arms the two-finger tap", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0, "mouse");
  down(g, 2, 30, 10, null, 100, "mouse");
  assert.equal(tap(g, 1, 0, 0, null, 150, "mouse"), null);
  assert.equal(tap(g, 2, 30, 10, null, 180, "mouse"), null);
});

test("a single finger alone never toggles", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  assert.equal(tap(g, 1, 2, 2, null, 100), null);
});

test("pointercancel disarms a pending gesture", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  down(g, 2, 30, 10, null, 100);
  g.cancel();
  assert.equal(tap(g, 1, 0, 0, null, 150), null);
  assert.equal(tap(g, 2, 30, 10, null, 180), null);
});

test("fingers may lift in either order", () => {
  const g = model.createRailGesture();
  down(g, 1, 0, 0, null, 0);
  down(g, 2, 30, 10, null, 100);
  assert.equal(tap(g, 2, 30, 10, null, 150), null);
  assert.equal(tap(g, 1, 0, 0, null, 180), "toggle");
});
