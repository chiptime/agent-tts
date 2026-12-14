/* Pure-logic tests for the PN-07 typed-card run grouping in
 * static/history.js: runs of consecutive same-role history turns with
 * the glance's coalesced content key. The glance (/conversation)
 * coalesces a run of same-role messages into ONE turn by joining its
 * masked texts with "\n\n" (tools.conversation); a history turn can
 * only mount that rendered card through the EXACT same key. No DOM
 * here — the real Chromium card behavior is proven in
 * tests/browser/test_history_view.py. */

const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");

const HistoryView = require(
  path.join(__dirname, "../../src/herdr_brain/static/history.js"));

function turn(role, text) {
  return { role, text, created_at: null };
}

test("historyRuns: every turn of alternating roles is its own run", () => {
  const turns = [
    turn("user", "hola"),
    turn("assistant", "qué tal"),
    turn("user", "bien"),
  ];
  assert.deepEqual(HistoryView.historyRuns(turns), [
    { start: 0, end: 1, role: "user", text: "hola" },
    { start: 1, end: 2, role: "assistant", text: "qué tal" },
    { start: 2, end: 3, role: "user", text: "bien" },
  ]);
});

test("historyRuns: a same-role run joins its texts with the glance separator", () => {
  const turns = [
    turn("user", "pregunta"),
    turn("assistant", " paso uno:"),
    turn("assistant", "paso dos"),
    turn("assistant", "paso tres"),
    turn("user", "gracias"),
  ];
  assert.deepEqual(HistoryView.historyRuns(turns), [
    { start: 0, end: 1, role: "user", text: "pregunta" },
    { start: 1, end: 4, role: "assistant", text: " paso uno:\n\npaso dos\n\npaso tres" },
    { start: 4, end: 5, role: "user", text: "gracias" },
  ]);
});

test("historyRuns: the runs tile the whole list with [start, end) indexes", () => {
  const turns = [
    turn("assistant", "a"),
    turn("assistant", "b"),
    turn("user", "c"),
    turn("assistant", "d"),
    turn("assistant", "e"),
  ];
  const runs = HistoryView.historyRuns(turns);
  assert.deepEqual(
    runs.map(r => [r.start, r.end]),
    [[0, 2], [2, 3], [3, 5]]);
  let cursor = 0;
  for (const run of runs) {
    assert.equal(run.start, cursor);
    cursor = run.end;
  }
  assert.equal(cursor, turns.length);
});

test("historyRuns: missing/null text and roles are tolerated", () => {
  const turns = [
    { role: "assistant", text: null, created_at: null },
    { role: "assistant", created_at: null },
    { role: null, text: "x", created_at: null },
    { text: "y", created_at: null },
  ];
  const runs = HistoryView.historyRuns(turns);
  assert.deepEqual(runs, [
    { start: 0, end: 2, role: "assistant", text: "\n\n" },
    { start: 2, end: 4, role: "", text: "x\n\ny" },
  ]);
});

test("historyRuns: empty input has no runs", () => {
  assert.deepEqual(HistoryView.historyRuns([]), []);
});
