/* node --test suite for the PN-01 S1 header state model.
 *
 * The pure logic lives in app.js inside the marked block
 * `/* @header-state-pure-start *​/` … `/* @header-state-pure-end *​/`
 * (same extraction pattern as rail.test.js). The header picker label is
 * a tiny machine over the poll evidence: boot = "connecting", a pairing
 * 403 = "locked", two consecutive transport failures = "offline", and
 * fresh herd data = "ready" (renderHerd paints the data label itself).
 * Everything here drives the pure factory — no DOM, no fetches. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");

function loadModel() {
  const START = "/* @header-state-pure-start */";
  const END = "/* @header-state-pure-end */";
  const start = appSrc.indexOf(START);
  const end = appSrc.indexOf(END);
  assert.notEqual(start, -1, "app.js must mark the header-state pure block");
  assert.notEqual(end, -1, "app.js must close the header-state pure block");
  const block = appSrc.slice(start + START.length, end);
  const factory = new Function(block + "\nreturn createHeaderState;");
  return factory();
}

const createHeaderState = loadModel();

function make() {
  const paints = [];
  const model = createHeaderState(function (state, label) {
    paints.push([state, label === undefined ? null : label]);
  });
  return { model, paints };
}

/* ---- boot ---- */

test("boot starts connecting and paints nothing", () => {
  const { model, paints } = make();
  assert.equal(model.state(), "connecting");
  assert.deepEqual(paints, [], "no transition happened at boot");
});

/* ---- boot → locked (the S1 pin) ---- */

test("a pairing 403 flips boot to locked exactly once", () => {
  const { model, paints } = make();
  model.locked();
  assert.equal(model.state(), "locked");
  assert.deepEqual(paints, [["locked", null]]);
  model.locked();
  assert.deepEqual(paints, [["locked", null]], "repeat 403s do not repaint");
});

/* ---- boot → no network (the S1 pin) ---- */

test("transport failures flip boot to offline", () => {
  const { model, paints } = make();
  model.offline();
  assert.equal(model.state(), "offline");
  assert.deepEqual(paints, [["offline", null]]);
});

/* ---- locked is the more specific verdict ---- */

test("offline does not override locked: the 403 proved the server answers", () => {
  const { model } = make();
  model.locked();
  model.offline();
  assert.equal(model.state(), "locked");
});

test("a later 403 still overrides a stale offline verdict", () => {
  const { model } = make();
  model.offline();
  model.locked();
  assert.equal(model.state(), "locked");
});

/* ---- locked → paired (the S1 pin) ---- */

test("herd data flips locked to ready and carries the label", () => {
  const { model, paints } = make();
  model.locked();
  model.ready("Nave · ws");
  assert.equal(model.state(), "ready");
  assert.equal(model.label(), "Nave · ws");
  assert.deepEqual(paints, [["locked", null], ["ready", "Nave · ws"]]);
});

test("offline also recovers to ready when data arrives", () => {
  const { model } = make();
  model.offline();
  model.ready("sin agente");
  assert.equal(model.state(), "ready");
});

test("ready keeps the last label across an offline round trip", () => {
  const { model } = make();
  model.ready("Nave · ws");
  model.offline();
  model.ready();
  assert.equal(model.state(), "ready");
  assert.equal(model.label(), "Nave · ws");
});

test("ready repaints when the herd label changes while already ready", () => {
  const { model, paints } = make();
  model.ready("a");
  model.ready("b");
  assert.equal(model.label(), "b");
  assert.deepEqual(paints, [["ready", "a"], ["ready", "b"]]);
});

test("empty labels never clobber a known data label", () => {
  const { model } = make();
  model.ready("Nave");
  model.ready("");
  model.ready();
  assert.equal(model.label(), "Nave");
});

/* ---- PN-01 D1: a locale change re-asserts the current verdict ---- */

test("repaint re-emits the current state without ever changing it", () => {
  const { model, paints } = make();
  model.locked();
  paints.length = 0;
  model.repaint();
  model.repaint();
  assert.equal(model.state(), "locked");
  assert.deepEqual(paints, [["locked", null], ["locked", null]]);
});

test("repaint on offline and on the boot state emits that same state", () => {
  const { model, paints } = make();
  model.repaint();
  model.offline();
  paints.length = 0;
  model.repaint();
  assert.deepEqual(paints, [["offline", null]]);
});

test("repaint on ready carries the data label", () => {
  const { model, paints } = make();
  model.ready("Nave · ws");
  paints.length = 0;
  model.repaint();
  assert.deepEqual(paints, [["ready", "Nave · ws"]]);
});
