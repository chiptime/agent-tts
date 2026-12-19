/* P132-44: pure match planning for the Terminal FindBar. The real DOM
 * walk (splitting text nodes into <mark class="term-match">) is proven
 * by tests/browser/test_terminal_find.py; here the index math is pinned:
 * case-insensitive, non-overlapping ranges, per-text-node planning for
 * painted ANSI runs. */

const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");

const Cockpit = require(
  path.join(__dirname, "../../src/herdr_brain/static/cockpit.js"));

const TermFind = Cockpit.TermFind;

test("ranges: case-insensitive exact indices, non-overlapping", () => {
  assert.deepEqual(TermFind.ranges("ok first and OK second", "ok"),
    [[0, 2], [13, 15]]);
});

test("ranges: no match, no ranges", () => {
  assert.deepEqual(TermFind.ranges("nothing here", "zzz"), []);
});

test("ranges: empty query or empty text, no ranges", () => {
  assert.deepEqual(TermFind.ranges("some text", ""), []);
  assert.deepEqual(TermFind.ranges("", "ok"), []);
  assert.deepEqual(TermFind.ranges(null, "ok"), []);
});

test("ranges: whitespace-only query means no query", () => {
  assert.deepEqual(TermFind.ranges("some text", "   "), []);
});

test("plan: per-node ranges across ANSI runs with running total", () => {
  const result = TermFind.plan(["ERROR ", "boom", "\n", "ok line", "\n"], "o");
  assert.deepEqual(result.perNode, [[[3, 4]], [[1, 2], [2, 3]], [], [[0, 1]], []]);
  assert.equal(result.total, 4);
});

test("plan: empty query totals zero over any nodes", () => {
  const result = TermFind.plan(["ERROR ", "ok"], "");
  assert.deepEqual(result.perNode, [[], []]);
  assert.equal(result.total, 0);
});

test("plan: multi-char query keeps per-node boundaries", () => {
  const result = TermFind.plan(["ERROR ", "boom happened", "\n", "ok"], "er");
  assert.deepEqual(result.perNode, [[[0, 2]], [], [], []], "runs are never joined");
  assert.equal(result.total, 1);
});
