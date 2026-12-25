"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const STATIC = path.resolve(__dirname, "../../src/herdr_brain/static");
const Sparkline = require(path.join(STATIC, "sparkline.js"));

function loadSw() {
  const code = fs.readFileSync(path.join(STATIC, "sw.js"), "utf8");
  const mod = { exports: {} };
  const selfObj = {
    location: { origin: "http://127.0.0.1" },
    addEventListener() {},
  };
  vm.runInNewContext(code, {
    self: selfObj,
    module: mod,
    exports: mod.exports,
    URL,
  });
  return mod.exports;
}

const sw = loadSw();

test("extractSeries keeps finite numbers and ignores nulls/non-finite", () => {
  const samples = [
    { ts: 1, cpu_percent: 12.5 },
    { ts: 2, cpu_percent: null },
    { ts: 3, cpu_percent: Number.NaN },
    { ts: 4, cpu_percent: "42" },
    { ts: 5, cpu_percent: 60 },
  ];
  assert.deepEqual(Sparkline.extractSeries(samples, "cpu_percent"), [12.5, 60]);
  assert.deepEqual(Sparkline.extractSeries([], "cpu_percent"), []);
  assert.deepEqual(Sparkline.extractSeries(null, "cpu_percent"), []);
});

test("computeStats returns last, avg, min, max", () => {
  const stats = Sparkline.computeStats([10, 30, 50]);
  assert.equal(stats.count, 3);
  assert.equal(stats.last, 50);
  assert.equal(stats.avg, 30);
  assert.equal(stats.min, 10);
  assert.equal(stats.max, 50);
  assert.equal(Sparkline.computeStats([]), null);
});

test("buildPolylinePoints spans full plot width and includes single-point line", () => {
  const pts = Sparkline.buildPolylinePoints([0, 50, 100], {
    width: 120,
    height: 50,
    padding: 4,
    min: 0,
    max: 100,
  });
  assert.equal(pts.length, 3);
  assert.equal(pts[0].x, 4);
  assert.equal(pts[2].x, 116);
  assert.ok(pts[0].y > pts[2].y);

  const single = Sparkline.buildPolylinePoints([50], {
    width: 120,
    height: 50,
    padding: 4,
    min: 0,
    max: 100,
  });
  assert.equal(single.length, 2);
  assert.equal(single[0].x, 4);
  assert.equal(single[1].x, 116);
  assert.equal(single[0].y, single[1].y);
});

test("thresholdY stays inside SVG plot bounds", () => {
  const y = Sparkline.thresholdY(80, { min: 0, max: 100 }, { height: 50, padding: 4 });
  assert.ok(y >= 4 && y <= 46);
  const yTop = Sparkline.thresholdY(100, { min: 0, max: 100 }, { height: 50, padding: 4 });
  assert.equal(yTop, 4);
  const yBot = Sparkline.thresholdY(0, { min: 0, max: 100 }, { height: 50, padding: 4 });
  assert.equal(yBot, 46);
});

test("formatAriaLabel summarizes last, avg, and peak", () => {
  const label = Sparkline.formatAriaLabel("CPU", { last: 42.4, avg: 30.1, max: 88.9 }, "%");
  assert.match(label, /CPU/);
  assert.match(label, /42%/);
  assert.match(label, /30%/);
  assert.match(label, /89%/);
});

test("sw.js lists /sparkline.js in SHELL_ASSETS and /load in API_DENYLIST", () => {
  assert.ok(sw.SHELL_ASSETS.includes("/sparkline.js"));
  assert.ok(sw.API_DENYLIST.includes("/load"));
});
