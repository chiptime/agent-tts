/* Structural wiring pins for the PN-21 command palette (the composer's
 * «/» surface). app.js is a browser-only IIFE node cannot load, so the
 * wiring is pinned by SHAPE on the shipped sources (the pending-wiring
 * discipline); the real rendering and the ≥44 px targets are proven in
 * tests/browser/test_command_palette.py. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const es = require("../../src/herdr_brain/static/i18n/es.js");
const en = require("../../src/herdr_brain/static/i18n/en.js");

const read = (rel) => fs.readFileSync(
  path.join(__dirname, "../../src/herdr_brain/static", rel), "utf8");
const appSrc = read("app.js");
const htmlSrc = read("index.html");
const swSrc = read("sw.js");
const paletteSrc = read("palette.js");
const dockSrc = read("dock.js");

/* The palette consumes the dock's OWN model — never a second fetch of
 * the /operator/config contract. */
test("the palette reads the dock's rendered model, never a second source", () => {
  assert.ok(appSrc.includes("CommandPalette.paletteEntries(operatorDock.model(), t)"),
    "entries must derive from dock.model()");
  assert.ok(appSrc.includes("operatorDock.activate(kind, id)"),
    "selection must dispatch through the dock's activate()");
  const fetches = appSrc.slice(
    appSrc.indexOf("PN-21 — the command palette"),
    appSrc.indexOf("function refreshOperatorDock"));
  assert.ok(!/fetch\(/.test(fetches), "the palette wiring never fetches");
});

test("a leading slash opens; any other text closes; dismissal sends nothing", () => {
  const slice = appSrc.slice(appSrc.indexOf("Typing «/» as the FIRST character"));
  assert.ok(slice.includes('value.lastIndexOf("/", 0) === 0'),
    "the trigger is a leading slash only");
  assert.ok(slice.includes("closePalette()"), "other text must close it");
  const keydown = appSrc.slice(appSrc.indexOf("replyInput.addEventListener(\"keydown\""),
    appSrc.indexOf("cmdPaletteBackdrop.addEventListener"));
  assert.ok(keydown.includes('"Escape"'), "Escape must dismiss");
  assert.ok(keydown.includes("event.preventDefault()"),
    "Enter/Escape must never fall through to the composer submit");
});

test("the panel and its backdrop exist and the backdrop dismisses", () => {
  assert.match(htmlSrc, /id="cmd-palette"/);
  assert.match(htmlSrc, /id="cmd-palette-backdrop"/);
  assert.ok(appSrc.includes('cmdPaletteBackdrop.addEventListener("click"'),
    "the backdrop tap must dismiss");
});

test("every entry is an honest ≥44 px touch target", () => {
  assert.match(htmlSrc, /\.palette-item\s*\{[^}]*min-height:\s*44px/);
});

test("entries are TEXT nodes: labels and descriptions ride as textContent", () => {
  assert.match(paletteSrc, /label\.textContent = row\.label/);
  assert.match(paletteSrc, /desc\.textContent = row\.desc/);
  assert.ok(!/innerHTML/.test(paletteSrc), "the palette never builds markup");
});

test("operator markings stay paint-only in the palette", () => {
  assert.match(paletteSrc, /classList\.add\("palette-marked", "palette-" \+ row\.marked\)/);
  assert.ok(!paletteSrc.includes('"⚠"') && !paletteSrc.includes('"✋"'),
    "no marking glyph as text");
});

test("the shell precaches the palette module", () => {
  assert.ok(swSrc.includes('"/palette.js"'), "sw.js shell list must hold palette.js");
  assert.match(htmlSrc, /<script src="\/palette\.js"><\/script>/);
});

test("the new chrome strings exist in BOTH locales", () => {
  for (const key of ["palette.launch_desc", "palette.empty", "palette.aria"]) {
    assert.ok(typeof es[key] === "string" && es[key], "es." + key);
    assert.ok(typeof en[key] === "string" && en[key], "en." + key);
  }
  assert.notEqual(es["palette.empty"], en["palette.empty"],
    "the empty line is page chrome, it must be translated");
});

test("the dock exposes the additive seam the palette rides on", () => {
  assert.match(dockSrc, /model: function model\(\)/);
  assert.match(dockSrc, /activate: function activate\(kind, id\)/);
  assert.ok(dockSrc.indexOf("model: function") > dockSrc.indexOf("update: function update"),
    "the accessors ride AFTER the existing API");
});
