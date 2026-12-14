/* node --test suite for PN-09 S1+S2: the sheet explains the active
 * multiplexer and localizes a dead mux child.
 *
 * S1 — the conversation sheet reads the additive `mux` object from
 * /state (fetched ON OPEN, never at boot) and renders a localized,
 * non-error explanation of what the active multiplexer CANNOT do,
 * derived from `capabilities.supported`. A mux the payload predates
 * (absent key, older server) renders nothing; capability cells the PWA
 * does not know are ignored, never shown raw.
 *
 * S2 — a pane whose agent_status is "unreachable" (a dead mux child's
 * last-known panes, mux/composite.py) renders a LOCALIZED chip with its
 * own chip class, naming the child (the pane-id origin prefix — tmux:
 * / zellij: — or the mux snapshot's unreachable child); the sheet adds
 * one informational row naming the unreachable child. The raw English
 * "unreachable" is never painted, and the existing crew-peer path
 * (herd.peer_unreachable) is untouched.
 *
 * app.js/herd-sheet.js load the pure logic through the marked
 * @…-pure blocks (the spaces-switch discipline); the DOM wiring is
 * pinned by shape, and the Chromium side lives in
 * tests/browser/test_crew_herd_pwa.py + test_pn09_mux_caps.py.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const sheetSrc = fs.readFileSync(path.join(staticDir, "herd-sheet.js"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

/* ---- extract and evaluate the pure blocks ---- */

function loadPureBlock(source, marker) {
  const START = "/* @" + marker + "-start */";
  const END = "/* @" + marker + "-end */";
  const start = source.indexOf(START);
  const end = source.indexOf(END);
  assert.notEqual(start, -1, "the @" + marker + " block must be marked");
  assert.notEqual(end, -1, "the @" + marker + " block must close");
  const block = source.slice(start + START.length, end);
  return new Function(block + "\nreturn { muxCapsModel: typeof muxCapsModel !== 'undefined' ? muxCapsModel : null, muxChildOf: typeof muxChildOf !== 'undefined' ? muxChildOf : null };");
}

const pure = loadPureBlock(sheetSrc, "mux-pure")();

test("S1: the mux capabilities model exists as a marked pure block", () => {
  assert.ok(typeof pure.muxCapsModel === "function",
    "herd-sheet.js must expose muxCapsModel() in the @mux-pure block");
});

test("S1: a fully-capable mux yields no notes (solo herdr has nothing to say)", () => {
  const model = pure.muxCapsModel();
  const mux = {
    name: "herdr",
    capabilities: { supported: [
      "pane_grid", "ansi_screen", "scrollback", "prompt_submit", "keys",
      "tabs", "agent_start", "agent_detection", "session_ref",
    ] },
  };
  assert.deepEqual(model.notes(mux), []);
});

test("S1: missing known cells become note keys (tmux-only composite)", () => {
  const model = pure.muxCapsModel();
  const mux = {
    name: "composite",
    capabilities: { supported: [
      "pane_grid", "ansi_screen", "scrollback", "prompt_submit", "keys", "tabs",
    ] },
  };
  const notes = model.notes(mux);
  assert.ok(notes.includes("mux.no_agent_detection"),
    "a tmux-only composite cannot detect agent statuses");
  assert.ok(notes.includes("mux.no_agent_start"),
    "a tmux-only composite cannot start agents");
  assert.ok(notes.includes("mux.no_session_ref"),
    "a tmux-only composite has no stable session reference");
  assert.equal(notes.length, 3);
});

test("S1: a zellij-only mux explains the missing history", () => {
  const model = pure.muxCapsModel();
  const mux = {
    name: "zellij",
    capabilities: { supported: ["pane_grid", "ansi_screen", "prompt_submit", "keys"] },
  };
  const notes = model.notes(mux);
  assert.ok(notes.includes("mux.no_scrollback"),
    "zellij declares no scrollback: the history note must show");
  assert.ok(notes.includes("mux.no_tabs"));
});

test("S1: an absent mux yields nothing (older server, absence IS the null)", () => {
  const model = pure.muxCapsModel();
  assert.deepEqual(model.notes(undefined), []);
  assert.deepEqual(model.notes(null), []);
  assert.deepEqual(model.notes("junk"), []);
});

test("S1: malformed or missing capabilities yield nothing", () => {
  const model = pure.muxCapsModel();
  assert.deepEqual(model.notes({ name: "tmux" }), []);
  assert.deepEqual(model.notes({ name: "tmux", capabilities: {} }), []);
  assert.deepEqual(model.notes({ name: "tmux", capabilities: { supported: "junk" } }), []);
});

test("S1: capability keys the PWA does not know are ignored, never shown raw", () => {
  const model = pure.muxCapsModel();
  const mux = {
    name: "futuremux",
    capabilities: { supported: ["pane_grid", "teleport", "hologram"] },
  };
  const notes = model.notes(mux);
  /* A key the PWA does not know can never appear raw; every note comes
   * from the closed vocabulary of known note keys. A cell the mux does
   * not declare is honestly explained — it is what the mux cannot do. */
  assert.ok(!notes.includes("teleport") && !notes.includes("hologram"));
  for (const note of notes) {
    assert.ok(note.startsWith("mux.no_"),
      "every note must be a known note key, never a raw capability");
  }
  assert.ok(notes.includes("mux.no_scrollback"));
});

/* ---- S2: the child-naming helper ---- */

test("S2: muxChildOf names the child from the pane-id origin prefix", () => {
  assert.equal(pure.muxChildOf("tmux:%3", null), "tmux");
  assert.equal(pure.muxChildOf("zellij:main", null), "zellij");
});

test("S2: a bare pane id falls back to the snapshot's unreachable child", () => {
  const mux = { name: "composite", children: [
    { name: "herdr", reachable: true }, { name: "tmux", reachable: false },
  ] };
  assert.equal(pure.muxChildOf("w1:p9", mux), "tmux");
});

test("S2: no evidence means no suffix (never a guessed name)", () => {
  assert.equal(pure.muxChildOf("w1:p9", null), "");
  assert.equal(pure.muxChildOf("w1:p9", { children: [
    { name: "herdr", reachable: true },
  ] }), "");
  assert.equal(pure.muxChildOf(null, null), "");
});

/* ---- chip mapping: the raw English "unreachable" is never painted ---- */

test("S2: the status map localizes unreachable like working/blocked", () => {
  assert.ok(sheetSrc.includes('unreachable: "status.unreachable"'),
    "AGENT_STATUS_TEXT must map unreachable to status.unreachable");
});

/* ---- wiring pins (shape, the crew-herd discipline) ---- */

test("S1: the sheet fetches /state ON OPEN, never at boot", () => {
  assert.ok(/readFetch\("\/state"\)/.test(sheetSrc),
    "the mux snapshot must ride readFetch(\"/state\")");
  /* The fetch is triggered from the sheet-open path, next to
   * refreshSpaces (the /session/roots on-open discipline). */
  const openBody = sheetSrc.slice(
    sheetSrc.indexOf("function openConvSheet()"),
    sheetSrc.indexOf("function closeConvSheet()"));
  assert.ok(openBody.includes("refreshMux()"),
    "openConvSheet must call refreshMux() alongside refreshSpaces()");
});

test("S2: the sheet names an unreachable mux child as an informational row", () => {
  const body = sheetSrc.slice(
    sheetSrc.indexOf("function renderHerd("),
    sheetSrc.indexOf("function selectAgent("));
  assert.ok(body.includes("mux-child:"),
    "the mux-child header row must be keyed data-head=mux-child:<name>");
  assert.ok(body.includes("herd.mux_child_unreachable"),
    "the explanation must ride the herd.mux_child_unreachable i18n key");
  /* The crew-peer path stays byte-identical: its keyed row and its key
   * are still there, untouched. */
  assert.ok(body.includes("peer:") && body.includes("herd.peer_unreachable"),
    "the existing crew-peer unreachable row must keep rendering");
});

test("S2: the chip renders through textContent, never innerHTML", () => {
  const body = sheetSrc.slice(
    sheetSrc.indexOf("function renderHerd("),
    sheetSrc.indexOf("function selectAgent("));
  assert.ok(!body.includes("innerHTML"),
    "the sheet must never use innerHTML (untrusted pane data)");
});

test("S1: the mux note block rides textContent only", () => {
  /* The note block sits between ensureMuxNote and the herd section
   * marker (the spaces renderers live before it in the file). */
  const body = sheetSrc.slice(
    sheetSrc.indexOf("function ensureMuxNote()"),
    sheetSrc.indexOf("/* ---------------- herd + selected agent"));
  assert.ok(body.includes("textContent"), "the note lines must be text nodes");
  assert.ok(!body.includes("innerHTML"), "never innerHTML");
});

/* ---- i18n: every new key exists in both locales ---- */

const PN09_KEYS = [
  "mux.active",
  "mux.no_pane_grid", "mux.no_ansi_screen", "mux.no_scrollback",
  "mux.no_prompt_submit", "mux.no_keys", "mux.no_tabs",
  "mux.no_agent_start", "mux.no_agent_detection", "mux.no_session_ref",
  "status.unreachable",
  "herd.mux_child_unreachable",
];

test("es and en carry the full PN-09 key set", () => {
  for (const key of PN09_KEYS) {
    assert.ok(key in esDict, `es.js must define ${key}`);
    assert.ok(key in enDict, `en.js must define ${key}`);
  }
});

test("the Spanish copy explains, never errors", () => {
  assert.equal(esDict["mux.active"], "Multiplexer activo: {name}");
  assert.ok(esDict["mux.no_scrollback"].includes("historial"),
    "the scrollback note must speak of history like the audit does");
  assert.equal(esDict["status.unreachable"], "sin conexión");
  assert.ok(esDict["herd.mux_child_unreachable"].length > 0);
});

test("the chip CSS carries its own unreachable class", () => {
  const indexSrc = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");
  assert.ok(indexSrc.includes(".cr-status.unreachable"),
    "the chip must have its own class, like working/blocked/error");
  assert.ok(indexSrc.includes(".st.unreachable"),
    "the status dot must have its own unreachable color");
});
