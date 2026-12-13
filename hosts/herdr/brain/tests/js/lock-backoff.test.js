/* node --test suite for the PN-01 S2 locked-beat back-off model.
 *
 * The pure logic lives in app.js inside the marked block
 * `/* @lock-backoff-pure-start *​/` … `/* @lock-backoff-pure-end *​/`
 * (same extraction pattern as rail.test.js). While the device is locked
 * (repeated pairing 403s), the 5s state beat skips its fetches on an
 * exponential schedule and returns to the normal cadence on the first
 * success or pairing. The model counts BEATS, not endpoint failures:
 * one refused beat = one `fail()`. Everything here drives the pure
 * factory — no DOM, no fetches, no timers. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");

function loadModel() {
  const START = "/* @lock-backoff-pure-start */";
  const END = "/* @lock-backoff-pure-end */";
  const start = appSrc.indexOf(START);
  const end = appSrc.indexOf(END);
  assert.notEqual(start, -1, "app.js must mark the lock-backoff pure block");
  assert.notEqual(end, -1, "app.js must close the lock-backoff pure block");
  const block = appSrc.slice(start + START.length, end);
  const factory = new Function(block + "\nreturn { createLockBackoff, backoffBeats };");
  return factory();
}

const { createLockBackoff, backoffBeats } = loadModel();

/* ---- the paired-path differential (Risk item 3): never locked ---- */

test("a never-refused beat never skips: the paired cadence is untouched", () => {
  const gate = createLockBackoff();
  for (let beat = 0; beat < 20; beat++) {
    assert.equal(gate.skipBeat(), false, "beat " + beat + " must fetch");
  }
  assert.equal(gate.failures(), 0);
  assert.equal(backoffBeats(0), 0);
});

/* ---- the schedule ---- */

test("the first two refused beats keep the normal beat", () => {
  assert.equal(backoffBeats(1), 0);
  assert.equal(backoffBeats(2), 0);
});

test("the schedule doubles from the third refusal and caps at 8", () => {
  assert.equal(backoffBeats(3), 1);
  assert.equal(backoffBeats(4), 2);
  assert.equal(backoffBeats(5), 4);
  assert.equal(backoffBeats(6), 8);
  assert.equal(backoffBeats(7), 8);
  assert.equal(backoffBeats(50), 8);
});

/* ---- consumption ---- */

test("a refused beat arms exactly its skip budget", () => {
  const gate = createLockBackoff();
  gate.fail();  // beat 1: refused, schedule 0
  gate.fail();  // beat 2: refused, schedule 0
  assert.equal(gate.skipBeat(), false);
  assert.equal(gate.skipBeat(), false);
  gate.fail();  // beat 3: refused, arm 1 skipped beat
  assert.equal(gate.skipBeat(), true);
  assert.equal(gate.skipBeat(), false, "budget consumed");
});

test("each new refusal re-arms the doubling budget", () => {
  const gate = createLockBackoff();
  for (let i = 0; i < 3; i++) gate.fail();
  assert.equal(gate.skipsLeft(), 1);
  assert.equal(gate.skipBeat(), true);
  gate.fail();  // the refetched beat refused again: failures 4, budget 2
  assert.equal(gate.skipsLeft(), 2);
  assert.equal(gate.skipBeat(), true);
  assert.equal(gate.skipBeat(), true);
  assert.equal(gate.skipBeat(), false);
  gate.fail();  // failures 5, budget 4
  assert.equal(gate.skipsLeft(), 4);
});

/* ---- recovery (the S2 pin) ---- */

test("a success resets to the normal cadence", () => {
  const gate = createLockBackoff();
  for (let i = 0; i < 6; i++) gate.fail();
  assert.equal(gate.skipsLeft(), 8);
  gate.ok();
  assert.equal(gate.failures(), 0);
  assert.equal(gate.skipsLeft(), 0);
  for (let beat = 0; beat < 5; beat++) {
    assert.equal(gate.skipBeat(), false, "paired beat " + beat + " must fetch");
  }
});

test("a refusal after recovery restarts the schedule from scratch", () => {
  const gate = createLockBackoff();
  for (let i = 0; i < 5; i++) gate.fail();
  gate.ok();
  gate.fail();
  assert.equal(backoffBeats(gate.failures()), 0);
  assert.equal(gate.skipsLeft(), 0);
});
