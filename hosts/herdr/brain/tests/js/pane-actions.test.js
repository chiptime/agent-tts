"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.resolve(__dirname, "../../src/herdr_brain/static");
const esDict = require(path.join(STATIC, "i18n/es.js"));
const enDict = require(path.join(STATIC, "i18n/en.js"));

function loadSw() {
  const prevSelf = global.self;
  global.self = {
    location: { origin: "https://brain.local" },
    addEventListener() {},
  };
  try {
    const file = path.join(STATIC, "sw.js");
    delete require.cache[require.resolve(file)];
    return require(file);
  } finally {
    global.self = prevSelf;
  }
}

function loadModule() {
  const file = path.join(STATIC, "pane-actions.js");
  delete require.cache[require.resolve(file)];
  return require(file);
}

test("S1: supportedActions gates pane and tab actions strictly on mux.capabilities.supported", () => {
  const PA = loadModule();
  assert.deepStrictEqual(PA.supportedActions("pane", null), { rename: false, close: false, known: false });
  assert.deepStrictEqual(PA.supportedActions("tab", {}), { rename: false, close: false, known: false });
  assert.deepStrictEqual(
    PA.supportedActions("pane", { capabilities: { supported: ["rename_pane"] } }),
    { rename: true, close: false, known: true },
  );
  assert.deepStrictEqual(
    PA.supportedActions("pane", { capabilities: { supported: ["rename_pane", "close_pane"] } }),
    { rename: true, close: true, known: true },
  );
  assert.deepStrictEqual(
    PA.supportedActions("tab", { capabilities: { supported: ["close_tab"] } }),
    { rename: false, close: true, known: true },
  );
  assert.deepStrictEqual(
    PA.supportedActions("tab", { capabilities: { supported: ["rename_pane", "close_pane"] } }),
    { rename: false, close: false, known: true },
  );
});

test("S3: validateRenameLabel rejects empty tab labels, allows null clear on pane, enforces 200 chars & no control chars", () => {
  const PA = loadModule();
  assert.deepStrictEqual(PA.validateRenameLabel("", "tab"), { ok: false, error: "empty" });
  assert.deepStrictEqual(PA.validateRenameLabel("   \t ", "tab"), { ok: false, error: "empty" });
  assert.deepStrictEqual(PA.validateRenameLabel("  dev tab  ", "tab"), { ok: true, label: "dev tab", clearing: false });

  assert.deepStrictEqual(PA.validateRenameLabel("", "pane"), { ok: true, label: null, clearing: true });
  assert.deepStrictEqual(PA.validateRenameLabel("   ", "pane"), { ok: true, label: null, clearing: true });
  assert.deepStrictEqual(PA.validateRenameLabel("  My pane ", "pane"), { ok: true, label: "My pane", clearing: false });

  assert.deepStrictEqual(PA.validateRenameLabel("a".repeat(201), "pane"), { ok: false, error: "too_long" });
  assert.deepStrictEqual(PA.validateRenameLabel("a".repeat(200), "tab"), { ok: true, label: "a".repeat(200), clearing: false });
  assert.deepStrictEqual(PA.validateRenameLabel("bad\nline", "pane"), { ok: false, error: "invalid_chars" });
  assert.deepStrictEqual(PA.validateRenameLabel("bad\x7fchar", "tab"), { ok: false, error: "invalid_chars" });
});

test("actionUrl encodes pane/tab IDs safely (colons, slashes, spaces)", () => {
  const PA = loadModule();
  assert.strictEqual(PA.actionUrl("pane", "w1:p2", "close"), "/pane/w1%3Ap2/close");
  assert.strictEqual(PA.actionUrl("pane", "tmux:%3", "rename"), "/pane/tmux%3A%253/rename");
  assert.strictEqual(PA.actionUrl("tab", "t/1 2", "rename"), "/tab/t%2F1%202/rename");
});

test("mapErrorKey maps HTTP outcomes to honest paneActions.* keys", () => {
  const PA = loadModule();
  assert.strictEqual(PA.mapErrorKey(404, "not_found"), "paneActions.err_not_found");
  assert.strictEqual(PA.mapErrorKey(422, "invalid_body"), "paneActions.err_invalid");
  assert.strictEqual(PA.mapErrorKey(501, "clear_unsupported"), "paneActions.err_clear_unsupported");
  assert.strictEqual(PA.mapErrorKey(501, "unsupported"), "paneActions.err_unsupported");
  assert.strictEqual(PA.mapErrorKey(502, "mux_error"), "paneActions.err_mux");
  assert.strictEqual(PA.mapErrorKey(0, ""), "paneActions.err_network");
});

test("S5: pane-actions.js contains zero HTML-parsing sinks (no innerHTML / outerHTML / insertAdjacentHTML)", () => {
  const src = fs.readFileSync(path.join(STATIC, "pane-actions.js"), "utf8");
  assert.strictEqual(/\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b|\bdocument\.write\b/.test(src), false);
});

test("S6: sw.js SHELL_ASSETS lists /pane-actions.js and API_DENYLIST lists /pane/ and /tab/", () => {
  const sw = loadSw();
  assert.ok(sw.SHELL_ASSETS.includes("/pane-actions.js"), "SHELL_ASSETS must include /pane-actions.js");
  assert.ok(sw.API_DENYLIST.includes("/pane/"), "API_DENYLIST must include /pane/");
  assert.ok(sw.API_DENYLIST.includes("/tab/"), "API_DENYLIST must include /tab/");
  assert.strictEqual(sw.SHELL_ASSETS.includes("/tab/"), false);
  assert.strictEqual(sw.SHELL_ASSETS.includes("/pane/"), false);
});

test("S6: es/en i18n dictionaries define matching paneActions.* keys", () => {
  const esKeys = Object.keys(esDict).filter((k) => k.startsWith("paneActions.")).sort();
  const enKeys = Object.keys(enDict).filter((k) => k.startsWith("paneActions.")).sort();
  assert.ok(esKeys.length >= 15, "expected paneActions.* keys in es.js");
  assert.deepStrictEqual(esKeys, enKeys, "es.js and en.js must match on paneActions.* keys");
});
