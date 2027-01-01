/* P132-45: pure zoom math for OutputZoom (the read-only terminal overlay)
 * plus the structural pins of its registration. The real gestures, the
 * history traversal and the read-only guarantee are proven by
 * tests/browser/test_output_zoom.py; here the index math is pinned:
 * the [0.5, 4.0] clamp, the pinch ratio, the anchored scroll that keeps
 * the gesture point over the same content, and the double-tap window. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const OutputZoom = require(path.join(STATIC, "zoom.js"));
const Zoom = OutputZoom.ZoomMath;

function ruleBlock(selector) {
  const index = read("index.html");
  const at = index.indexOf(selector + " {");
  return at === -1 ? null : index.slice(at, index.indexOf("}", at) + 1);
}

/* ---- clamp and scale steps (S1: [0.5, 4.0]) ------------------------------- */

test("limits: the overlay scales inside [0.5, 4.0]", () => {
  assert.equal(Zoom.MIN_SCALE, 0.5);
  assert.equal(Zoom.MAX_SCALE, 4);
  assert.equal(Zoom.STEP, 0.25);
  assert.equal(Zoom.TOGGLE_SCALE, 2.5);
});

test("clampScale: in-range values pass, out-of-range values hit the limits", () => {
  assert.equal(Zoom.clampScale(1), 1);
  assert.equal(Zoom.clampScale(0.5), 0.5);
  assert.equal(Zoom.clampScale(4), 4);
  assert.equal(Zoom.clampScale(0.1), 0.5);
  assert.equal(Zoom.clampScale(10), 4);
  assert.equal(Zoom.clampScale(4.0004), 4);
});

test("clampScale: rounded to three decimals so percentages stay stable", () => {
  assert.equal(Zoom.clampScale(1.23456), 1.235);
  assert.equal(Zoom.clampScale(2.5), 2.5);
});

test("clampScale: anything that is not a finite number falls back to 1", () => {
  for (const bad of [NaN, "abc", null, undefined, {}]) {
    assert.equal(Zoom.clampScale(bad), 1, String(bad));
  }
  assert.equal(Zoom.clampScale(Infinity), 4);
  assert.equal(Zoom.clampScale(-Infinity), 0.5);
});

test("pinchScale: the scale follows the finger distance ratio, clamped", () => {
  assert.equal(Zoom.pinchScale(1, 100, 150), 1.5);
  assert.equal(Zoom.pinchScale(2, 200, 100), 1);
  assert.equal(Zoom.pinchScale(1, 100, 50), 0.5);
  assert.equal(Zoom.pinchScale(1, 100, 10), 0.5);
  assert.equal(Zoom.pinchScale(3, 100, 200), 4);
});

test("pinchScale: a zero or negative start distance never divides", () => {
  assert.equal(Zoom.pinchScale(2, 0, 100), 2);
  assert.equal(Zoom.pinchScale(2, -5, 100), 2);
});

test("stepScale: buttons and keys walk by a quarter, clamped", () => {
  assert.equal(Zoom.stepScale(1, 1), 1.25);
  assert.equal(Zoom.stepScale(1, -1), 0.75);
  assert.equal(Zoom.stepScale(0.5, -1), 0.5);
  assert.equal(Zoom.stepScale(4, 1), 4);
  assert.equal(Zoom.stepScale(1, 0), 1);
});

test("toggleScale: double-tap alternates 1x and 2.5x, any other scale returns to 1x", () => {
  assert.equal(Zoom.toggleScale(1), 2.5);
  assert.equal(Zoom.toggleScale(2.5), 1);
  assert.equal(Zoom.toggleScale(1.7), 1);
  assert.equal(Zoom.toggleScale(0.5), 1);
});

test("formatPercent: whole percentages for the status readout", () => {
  assert.equal(Zoom.formatPercent(1), "100%");
  assert.equal(Zoom.formatPercent(2.5), "250%");
  assert.equal(Zoom.formatPercent(0.5), "50%");
  assert.equal(Zoom.formatPercent(4), "400%");
  assert.equal(Zoom.formatPercent(0.75), "75%");
  assert.equal(Zoom.formatPercent(1.3), "130%");
});

/* ---- anchoring (S1 midpoint, S2 tapped point) ----------------------------- */

test("anchorOffset: the gesture point as a viewport-relative offset, clamped inside", () => {
  const rect = { left: 10, top: 20, width: 300, height: 400 };
  assert.deepEqual(Zoom.anchorOffset(rect, 110, 70), { x: 100, y: 50 });
  assert.deepEqual(Zoom.anchorOffset(rect, 5, 70), { x: 0, y: 50 });
  assert.deepEqual(Zoom.anchorOffset(rect, 400, 900), { x: 300, y: 400 });
});

test("anchoredScroll: the content under the anchor stays under it after scaling", () => {
  // scroll 50 + offset 100 = content 150; x2 -> 300; minus the offset -> 200.
  assert.equal(Zoom.anchoredScroll(50, 100, 2, 800, 390), 200);
  assert.equal(Zoom.anchoredScroll(120, 0, 2, 800, 390), 240);
  assert.equal(Zoom.anchoredScroll(300, 50, 0.5, 400, 200), 125);
});

test("anchoredScroll: clamped to the new scroll range, never negative", () => {
  // (300 + 100) * 2 - 100 = 700, past the 780 - 390 scroll range -> 390.
  assert.equal(Zoom.anchoredScroll(300, 100, 2, 780, 390), 390);
  assert.equal(Zoom.anchoredScroll(10, 300, 0.5, 400, 390), 0);
  assert.equal(Zoom.anchoredScroll(120, 0, 0.5, 400, 390), 10);
});

test("sizerExtent: the wrapper is natural * scale and never smaller than the viewport", () => {
  assert.equal(Zoom.sizerExtent(800, 2, 390), 1600);
  assert.equal(Zoom.sizerExtent(390, 0.5, 390), 390);
  assert.equal(Zoom.sizerExtent(0, 2, 390), 390);
});

/* ---- double-tap detection (S2) -------------------------------------------- */

test("isDoubleTap: two quick taps close together", () => {
  assert.equal(Zoom.DOUBLE_TAP_MS, 300);
  assert.equal(Zoom.DOUBLE_TAP_PX, 30);
  assert.ok(Zoom.isDoubleTap({ x: 100, y: 200, time: 1000 }, { x: 110, y: 205, time: 1150 }));
  assert.ok(!Zoom.isDoubleTap(null, { x: 110, y: 205, time: 1150 }));
  assert.ok(!Zoom.isDoubleTap({ x: 100, y: 200, time: 1000 }, { x: 110, y: 205, time: 1400 }),
    "too slow");
  assert.ok(!Zoom.isDoubleTap({ x: 100, y: 200, time: 1000 }, { x: 160, y: 205, time: 1100 }),
    "too far");
  assert.ok(!Zoom.isDoubleTap({ x: 100, y: 200, time: 1000 }, { x: 110, y: 205, time: 900 }),
    "a clock that went backwards is not a double tap");
});

/* ---- read-only source pin (S5) --------------------------------------------- */

test("the module never parses HTML and never talks to the network", () => {
  const src = read("zoom.js");
  assert.ok(!/innerHTML|insertAdjacentHTML|outerHTML|document\.write/.test(src),
    "no HTML sink in zoom.js");
  assert.ok(!/\bfetch\s*\(|XMLHttpRequest|sendBeacon|new\s+EventSource|new\s+WebSocket/.test(src),
    "zoom.js issues no request");
  assert.ok(!/\/pane\/keys|\/pane\/reply/.test(src), "zoom.js names no write route");
  assert.match(src, /createOutputZoom\(deps\)/);
  assert.match(src, /global\.OutputZoom = api;/);
  assert.match(src, /var api = \{ createOutputZoom: createOutputZoom, ZoomMath: \{/);
});

/* ---- wiring and registration pins ------------------------------------------ */

test("index.html carries the entry button, the dialog and its five controls", () => {
  const html = read("index.html");
  assert.match(html, /<button[^>]*id="terminal-zoom-btn"[^>]*>/);
  assert.match(html, /id="output-zoom"[^>]*role="dialog"[^>]*aria-modal="true"|role="dialog"[^>]*aria-modal="true"[^>]*id="output-zoom"/);
  for (const id of ["terminal-zoom-close", "terminal-zoom-out", "terminal-zoom-scale",
                    "terminal-zoom-reset", "terminal-zoom-in", "terminal-zoom-viewport",
                    "terminal-zoom-sizer", "terminal-zoom-box"]) {
    assert.ok(html.includes(`id="${id}"`), `${id} must exist`);
  }
  assert.match(html, /<span[^>]*id="terminal-zoom-scale"[^>]*role="status"/);
});

test("the overlay CSS pins: fixed full-screen, contained viewport, pre box scaled from 0 0", () => {
  const overlay = ruleBlock("#output-zoom");
  assert.ok(overlay, "#output-zoom rule exists");
  assert.match(overlay, /position:\s*fixed/);
  assert.match(overlay, /inset:\s*0/);

  const viewport = ruleBlock(".output-zoom-viewport");
  assert.ok(viewport, ".output-zoom-viewport rule exists");
  assert.match(viewport, /overflow:\s*auto/);
  assert.match(viewport, /touch-action:\s*pan-x pan-y/);
  assert.match(viewport, /overscroll-behavior:\s*contain/);

  const box = ruleBlock(".output-zoom-box");
  assert.ok(box, ".output-zoom-box rule exists");
  assert.match(box, /white-space:\s*pre/);
  assert.match(box, /width:\s*max-content/);
  assert.match(box, /min-width:\s*100vw/);
  assert.match(box, /transform-origin:\s*0 0/);
});

test("zoom.js loads before attachments.js (which pins its adjacency to app.js)", () => {
  const html = read("index.html");
  assert.match(html, /<script src="\/zoom\.js"><\/script>\s*<script src="\/attachments\.js"><\/script>/);
  assert.ok(html.indexOf('src="/zoom.js"') < html.indexOf('src="/app.js"'));
});

test("the module is part of the offline shell, the browser harness and the build stamp", () => {
  assert.match(read("sw.js"), /"\/zoom\.js"/);
  const pwa = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.match(pwa, /"zoom\.js"/);
  const server = fs.readFileSync(path.join(STATIC, "..", "server.py"), "utf8");
  assert.match(server, /\('src="\/zoom\.js"', 'src="\/zoom\.js\?v=\{v\}"'\),/);
});

test("cockpit.js creates the overlay from the safe painter and forwards every mirror repaint", () => {
  const cockpit = read("cockpit.js");
  assert.match(cockpit, /window\.OutputZoom\.createOutputZoom\(/);
  assert.match(cockpit, /paint:\s*paintRunsInto/);
  assert.match(cockpit, /outputZoom\.paint\(runs\)/);
  assert.match(cockpit, /\n\s*var api = \{ [^\n]*\};\n/, "the cockpit export stays a single line");
});

test("every zoom label rides the dictionary in es and en", () => {
  const es = require(path.join(STATIC, "i18n", "es.js"));
  const en = require(path.join(STATIC, "i18n", "en.js"));
  for (const key of ["terminal.zoom", "terminal.zoom_title", "terminal.zoom_dialog",
                     "terminal.zoom_close", "terminal.zoom_out", "terminal.zoom_in",
                     "terminal.zoom_reset"]) {
    assert.equal(typeof es[key], "string", "es missing " + key);
    assert.ok(es[key].length > 0, "es empty " + key);
    assert.equal(typeof en[key], "string", "en missing " + key);
    assert.ok(en[key].length > 0, "en empty " + key);
  }
});
