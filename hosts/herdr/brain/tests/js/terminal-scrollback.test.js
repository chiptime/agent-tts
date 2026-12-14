/* Pure-logic tests for the PN-07 Terminal scrollback loader URL shape
 * (static/history.js): /screen is pane-addressed like the mirror, and
 * naming no pane asks nothing. No DOM here — the real Chromium loader
 * behavior is proven in tests/browser/test_mirror_view.py. */

const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");

const HistoryView = require(
  path.join(__dirname, "../../src/herdr_brain/static/history.js"));

test("screenUrl: pane-addressed /screen request, pane encoded", () => {
  assert.equal(HistoryView.screenUrl("w1:p1"), "/screen?pane_id=w1%3Ap1");
});

test("screenUrl: no pane, no read", () => {
  assert.equal(HistoryView.screenUrl(null), null);
  assert.equal(HistoryView.screenUrl(undefined), null);
});
