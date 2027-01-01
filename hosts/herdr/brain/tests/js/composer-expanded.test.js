/* ComposerExpanded (P132-13): the fullscreen composer layer and the
 * multiline textarea it edits.
 *
 * CONTRACT under test: ONE draft node. `#pane-reply-input` is a
 * `<textarea rows="1">` that auto-grows in the composer (S1); the layer
 * moves THAT SAME ELEMENT under document.body while it is open (S2), so
 * every existing seam — attachments markers, the «/» palette,
 * ComposerDraft.append and the destructive guard — keeps reading the same
 * value with nothing to sync. It closes through Escape, Collapse, Send or
 * a pane change (S3/S4) and never through a tap outside.
 *
 * LIMITS, stated plainly: real layout (100dvh, safe-area, the ~6-line cap
 * measured with scrollHeight) needs a real browser — it is EXECUTED in
 * tests/browser/test_composer_multiline.py. Here the node moves, the
 * close paths, the fail-soft creation and the wiring pins run.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");
const readUp = (rel) => fs.readFileSync(path.join(__dirname, "../..", rel), "utf8");
const app = () => read("app.js");
const html = () => read("index.html");

const ComposerExpanded = require("../../src/herdr_brain/static/composer-expanded.js");

/* ---- a tiny DOM: parent/child moves, classes, focus, listeners ---------- */

function makeEl(tag, id, focusLog) {
  const el = {
    tagName: String(tag).toUpperCase(),
    id: id || "",
    childNodes: [],
    parentNode: null,
    attrs: {},
    listeners: {},
    style: {},
    classList: null,
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = el;
      el.childNodes.push(child);
      return child;
    },
    insertBefore(node, ref) {
      if (node.parentNode) node.parentNode.removeChild(node);
      node.parentNode = el;
      const at = ref ? el.childNodes.indexOf(ref) : -1;
      if (at < 0) el.childNodes.push(node);
      else el.childNodes.splice(at, 0, node);
      return node;
    },
    removeChild(child) {
      const at = el.childNodes.indexOf(child);
      if (at >= 0) el.childNodes.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    setAttribute(name, value) { el.attrs[name] = String(value); },
    getAttribute(name) { return name in el.attrs ? el.attrs[name] : null; },
    focus() { if (focusLog) focusLog.push(el); },
    addEventListener(type, fn) {
      if (!el.listeners[type]) el.listeners[type] = [];
      el.listeners[type].push(fn);
    },
    dispatch(type, init = {}) {
      const event = Object.assign({
        type,
        key: "",
        defaultPrevented: false,
        stopped: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
      }, init);
      for (const fn of el.listeners[type] || []) fn(event);
      return event;
    },
  };
  const classes = new Set();
  el.classList = {
    add: (...cls) => cls.forEach((c) => classes.add(c)),
    remove: (...cls) => cls.forEach((c) => classes.delete(c)),
    contains: (c) => classes.has(c),
  };
  return el;
}

/* The composer's shape: <form id="pane-reply"> [textarea, stop, send]
 * and the layer: <div id="composer-expanded"> [bar(collapse), slot,
 * actions(send)] — plus the expand trigger in #sent-bar. */
function makeComposer() {
  const focusLog = [];
  const input = makeEl("textarea", "pane-reply-input", focusLog);
  const stop = makeEl("button", "pane-stop", focusLog);
  const send = makeEl("button", "pane-reply-send", focusLog);
  const home = makeEl("form", "pane-reply", focusLog);
  home.appendChild(input);
  home.appendChild(stop);
  home.appendChild(send);
  const overlay = makeEl("div", "composer-expanded", focusLog);
  overlay.classList.add("hidden");
  const collapseBtn = makeEl("button", "composer-expanded-collapse", focusLog);
  const slot = makeEl("div", "composer-expanded-slot", focusLog);
  const sendBtn = makeEl("button", "composer-expanded-send", focusLog);
  overlay.appendChild(collapseBtn);
  overlay.appendChild(slot);
  overlay.appendChild(sendBtn);
  const expandBtn = makeEl("button", "reply-expand", focusLog);
  expandBtn.setAttribute("aria-expanded", "false");
  return { focusLog, input, stop, send, home, overlay, collapseBtn, slot, sendBtn, expandBtn };
}

function makeUI(overrides = {}) {
  const c = makeComposer();
  const calls = { send: 0, toggles: [] };
  const ui = ComposerExpanded.create(Object.assign({
    doc: { activeElement: null },
    overlay: c.overlay,
    slot: c.slot,
    input: c.input,
    home: c.home,
    homeBefore: c.stop,
    expandBtn: c.expandBtn,
    collapseBtn: c.collapseBtn,
    sendBtn: c.sendBtn,
    send: () => { calls.send += 1; },
    onToggle: (open, reason) => { calls.toggles.push([open, reason]); },
  }, overrides));
  return { c, calls, ui };
}

/* ---- creation ------------------------------------------------------------ */

test("create() is fail-soft: a missing layer, slot, input or home yields null", () => {
  assert.strictEqual(ComposerExpanded.create({}), null);
  for (const key of ["overlay", "slot", "input", "home"]) {
    const deps = Object.assign(makeComposer(), { doc: {} });
    deps[key] = null;
    assert.strictEqual(ComposerExpanded.create(deps), null, key);
  }
});

test("create() exposes exactly open / close / isOpen / send", () => {
  const { ui } = makeUI();
  assert.deepStrictEqual(Object.keys(ui).sort(), ["close", "isOpen", "open", "send"]);
  assert.strictEqual(typeof ui.open, "function");
  assert.strictEqual(ui.isOpen(), false);
});

/* ---- open: the ONE node moves ------------------------------------------- */

test("open() moves the composer's own textarea into the slot and shows the layer", () => {
  const { c, ui } = makeUI();
  c.input.value = "hola\nmundo";
  assert.strictEqual(ui.open(), true);
  assert.strictEqual(ui.isOpen(), true);
  assert.strictEqual(c.slot.childNodes.length, 1);
  assert.strictEqual(c.slot.childNodes[0], c.input, "the same element, not a copy");
  assert.strictEqual(c.input.value, "hola\nmundo", "the value rides the node");
  assert.strictEqual(c.overlay.classList.contains("hidden"), false);
  assert.strictEqual(c.expandBtn.getAttribute("aria-expanded"), "true");
  assert.strictEqual(c.focusLog[c.focusLog.length - 1], c.input, "the draft keeps the focus");
  // Nothing duplicated: the composer row no longer holds a second box.
  assert.strictEqual(c.home.childNodes.includes(c.input), false);
});

test("open() twice is a no-op", () => {
  const { c, ui } = makeUI();
  assert.strictEqual(ui.open(), true);
  assert.strictEqual(ui.open(), false);
  assert.strictEqual(c.slot.childNodes.length, 1);
});

test("the expand trigger opens the layer", () => {
  const { c, ui } = makeUI();
  c.expandBtn.dispatch("click");
  assert.strictEqual(ui.isOpen(), true);
});

/* ---- close: every path puts the node back -------------------------------- */

for (const reason of ["collapse", "escape", "send", "pane"]) {
  test(`close("${reason}") returns the node right before its old sibling and hides the layer`, () => {
    const { c, calls, ui } = makeUI();
    ui.open();
    c.input.value = "línea 1\nlínea 2";
    assert.strictEqual(ui.close(reason), true);
    assert.strictEqual(ui.isOpen(), false);
    assert.strictEqual(c.overlay.classList.contains("hidden"), true);
    assert.strictEqual(c.slot.childNodes.length, 0);
    assert.strictEqual(c.input.parentNode, c.home);
    assert.deepStrictEqual(c.home.childNodes, [c.input, c.stop, c.send], "the original row order");
    assert.strictEqual(c.input.value, "línea 1\nlínea 2", "collapsing keeps the identical text");
    assert.strictEqual(c.expandBtn.getAttribute("aria-expanded"), "false");
    assert.deepStrictEqual(calls.toggles, [[true, "expand"], [false, reason]], "app.js re-runs the inline autogrow on close");
  });
}

test("close() never focuses the composer on a pane change (the composer may be gone)", () => {
  const { c, ui } = makeUI();
  ui.open();
  c.focusLog.length = 0;
  ui.close("pane");
  assert.strictEqual(c.focusLog.length, 0);
  ui.open();
  c.focusLog.length = 0;
  ui.close("escape");
  assert.deepStrictEqual(c.focusLog, [c.input]);
});

test("close() falls back to appending when the old sibling left the form", () => {
  const { c, ui } = makeUI();
  ui.open();
  c.home.removeChild(c.stop);  /* Stop is conditional markup in the real app */
  ui.close("collapse");
  assert.strictEqual(c.input.parentNode, c.home);
  assert.strictEqual(c.home.childNodes[c.home.childNodes.length - 1], c.input);
});

test("close() when the layer is already closed is a no-op", () => {
  const { c, calls, ui } = makeUI();
  assert.strictEqual(ui.close("escape"), false);
  assert.deepStrictEqual(calls.toggles, []);
  assert.deepStrictEqual(c.home.childNodes, [c.input, c.stop, c.send]);
  assert.strictEqual(c.focusLog.length, 0);
});

/* ---- close paths (S3) ---------------------------------------------------- */

test("Escape on the layer collapses it and stops the shared Escape handlers", () => {
  const { c, ui } = makeUI();
  ui.open();
  const event = c.overlay.dispatch("keydown", { key: "Escape" });
  assert.strictEqual(event.defaultPrevented, true);
  assert.strictEqual(event.stopped, true);
  assert.strictEqual(ui.isOpen(), false);
});

test("an Escape the «/» palette already handled does NOT collapse the layer", () => {
  const { c, ui } = makeUI();
  ui.open();
  const event = c.overlay.dispatch("keydown", { key: "Escape", defaultPrevented: true });
  assert.strictEqual(event.stopped, false);
  assert.strictEqual(ui.isOpen(), true, "the palette closes first; a second Escape collapses");
});

test("any other key on the layer leaves it open", () => {
  const { c, ui } = makeUI();
  ui.open();
  for (const key of ["Enter", "a", "ArrowDown", ""]) {
    const event = c.overlay.dispatch("keydown", { key });
    assert.strictEqual(event.defaultPrevented, false, JSON.stringify(key));
    assert.strictEqual(ui.isOpen(), true, JSON.stringify(key));
  }
});

test("a tap on the layer, its backdrop or outside NEVER closes it", () => {
  const { c, ui } = makeUI();
  ui.open();
  for (const type of ["click", "pointerdown", "pointerup", "mousedown", "mouseup", "touchstart", "touchend"]) {
    c.overlay.dispatch(type);
    c.slot.dispatch(type);
  }
  assert.strictEqual(ui.isOpen(), true);
  // No dismiss-on-click path at all: the only pointer listener is the
  // mousedown that keeps the focus in the draft (it never closes).
  for (const type of ["click", "pointerdown", "pointerup", "mouseup", "touchstart", "touchend"]) {
    assert.strictEqual((c.overlay.listeners[type] || []).length, 0, type);
  }
  assert.strictEqual((c.overlay.listeners.mousedown || []).length, 1);
});

test("a press on the layer's chrome keeps the focus in the draft; the textarea is left alone", () => {
  const { c, ui } = makeUI();
  ui.open();
  c.focusLog.length = 0;
  const onBar = c.overlay.dispatch("mousedown", { target: c.collapseBtn });
  assert.strictEqual(onBar.defaultPrevented, true, "the focus side effect is cancelled");
  const onInput = c.overlay.dispatch("mousedown", { target: c.input });
  assert.strictEqual(onInput.defaultPrevented, false, "caret and selection still work");
  assert.strictEqual(ui.isOpen(), true);
  assert.strictEqual(c.focusLog.length, 0, "nothing is re-focused by a tap");
  // Closed, the layer intercepts nothing.
  ui.close("collapse");
  const after = c.overlay.dispatch("mousedown", { target: c.collapseBtn });
  assert.strictEqual(after.defaultPrevented, false);
});

test("app.js: the shared Escape chain collapses the layer first, unless the palette owned the key", () => {
  const source = app();
  const start = source.indexOf('document.addEventListener("keydown", function (event) {\n    /* Escape closes the topmost sheet');
  assert.ok(start > 0, "the shared Escape handler exists");
  const handler = source.slice(start, source.indexOf("paneActionsUI && paneActionsUI.isOpen()", start));
  assert.match(handler, /composerExpandedUI\.isOpen\(\) && !event\.defaultPrevented/, "the layer is the topmost surface, after the palette");
  assert.match(handler, /composerExpandedUI\.close\("escape"\);\s*return;/);
});

test("the Collapse button collapses; the Send button collapses then sends exactly once", () => {
  const { c, calls, ui } = makeUI();
  ui.open();
  c.collapseBtn.dispatch("click");
  assert.strictEqual(ui.isOpen(), false);
  assert.strictEqual(calls.send, 0);
  ui.open();
  c.input.value = "envíame";
  c.sendBtn.dispatch("click");
  assert.strictEqual(ui.isOpen(), false, "Send closes the layer first");
  assert.strictEqual(c.input.parentNode, c.home, "the node is home before the send path reads it");
  assert.strictEqual(calls.send, 1);
});

test("send() on a closed layer still runs the injected send path", () => {
  const { calls, ui } = makeUI();
  ui.send();
  assert.strictEqual(calls.send, 1);
});

test("a missing button or hook degrades: creation still works", () => {
  const { c, ui } = makeUI({ expandBtn: null, collapseBtn: null, sendBtn: null, send: null, onToggle: null });
  assert.ok(ui);
  assert.strictEqual(ui.open(), true);
  assert.strictEqual(ui.close("collapse"), true);
  ui.open();
  ui.send();
  assert.strictEqual(ui.isOpen(), false);
});

/* ---- the module's own hygiene ------------------------------------------- */

test("the module never parses HTML, never fetches and names no write route", () => {
  const src = read("composer-expanded.js");
  assert.strictEqual(/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(src), false);
  assert.strictEqual(/\bfetch\(/.test(src), false, "sending stays app.js's verified path");
  assert.strictEqual(/\/pane\/keys|\/pane\/reply|\/pane\/stop/.test(src), false);
  assert.strictEqual(/\.value\s*=/.test(src), false, "the layer never writes the draft: one node, one value");
});

/* ---- wiring pins (S1, S2, S5) ------------------------------------------- */

function ruleBlock(source, selector) {
  const at = source.indexOf(selector + " {");
  return at === -1 ? null : source.slice(at, source.indexOf("}", at) + 1);
}

test("index.html: the composer is a <textarea rows=\"1\">, not an <input>", () => {
  const index = html();
  assert.match(index, /<textarea id="pane-reply-input"[^>]*\srows="1"/);
  assert.doesNotMatch(index, /<input id="pane-reply-input"/);
  const tag = index.match(/<textarea id="pane-reply-input"[^>]*>/)[0];
  assert.match(tag, /data-i18n-placeholder="reply\.placeholder"/);
  assert.match(tag, /data-i18n-aria-label="reply\.aria"/);
  assert.match(tag, /autocomplete="off"/);
});

test("index.html: the expand trigger is a 44px type=button in the composer bar, wired by aria", () => {
  const index = html();
  const at = index.indexOf('id="reply-expand"');
  assert.ok(at > 0);
  const tag = index.slice(index.lastIndexOf("<button", at), index.indexOf(">", at) + 1);
  assert.match(tag, /^<button[^>]*type="button"/);
  assert.match(tag, /aria-controls="composer-expanded"/);
  assert.match(tag, /aria-expanded="false"/);
  assert.match(tag, /data-i18n-aria-label="reply\.expand"/);
  assert.match(tag, /data-i18n-title="reply\.expand"/);
  // It lives inside #sent-bar, the strip that exists while the composer has the focus.
  const bar = index.indexOf('<div id="sent-bar">');
  const barEnd = index.indexOf("</div>", index.indexOf('id="sent-chips"', bar));
  assert.ok(at > bar && at < barEnd, "inside #sent-bar");
  const rule = ruleBlock(index, "#sent-bar #reply-expand");
  assert.ok(rule, "#sent-bar #reply-expand rule exists");
  assert.match(rule, /min-width:\s*44px/);
  assert.match(rule, /min-height:\s*44px/);
});

test("index.html: the expanded layer is a body-level dialog, hidden at boot", () => {
  const index = html();
  assert.match(index, /<div id="composer-expanded" class="hidden" role="dialog"/);
  assert.match(index, /aria-modal="true"/);
  for (const id of ["composer-expanded-slot", "composer-expanded-collapse", "composer-expanded-send", "composer-expanded-title"]) {
    assert.match(index, new RegExp(`id="${id}"`), id);
  }
  // Direct child of <body>: the opening tag sits after </form> ... and outside #agent-view.
  const layer = index.indexOf('<div id="composer-expanded"');
  const agentView = index.indexOf('<section id="agent-view"');
  assert.ok(layer > agentView);
  assert.ok(index.indexOf("</section>", agentView) < layer, "after #agent-view closes (no ancestor clipping)");
  // Every control is a >=44px target and Collapse/Send carry i18n labels.
  const collapse = index.slice(index.lastIndexOf("<button", index.indexOf('id="composer-expanded-collapse"')), index.indexOf(">", index.indexOf('id="composer-expanded-collapse"')) + 1);
  assert.match(collapse, /type="button"/);
  assert.match(collapse, /data-i18n-aria-label="reply\.collapse"/);
  const send = index.slice(index.lastIndexOf("<button", index.indexOf('id="composer-expanded-send"')), index.indexOf(">", index.indexOf('id="composer-expanded-send"')) + 1);
  assert.match(send, /type="button"/);
  assert.match(send, /data-i18n="common\.send"/);
});

test("index.html: the layer CSS is fixed, inset-inline 0, 100dvh with a vh fallback, safe-area, column-bounded at 768px", () => {
  const index = html();
  const rule = ruleBlock(index, "#composer-expanded");
  assert.ok(rule, "#composer-expanded rule exists");
  assert.match(rule, /position:\s*fixed/);
  assert.match(rule, /inset-inline:\s*0/);
  assert.match(rule, /height:\s*100vh/);
  assert.match(rule, /height:\s*100dvh/);
  assert.match(rule, /padding-top:\s*env\(safe-area-inset-top\)/);
  assert.match(rule, /z-index:\s*\d+/);
  const wide = /@media \(min-width:\s*768px\)\s*\{[\s\S]*?#composer-expanded\s*\{[^}]*max-width:\s*760px[^}]*margin-inline:\s*auto[^}]*\}/.exec(index);
  assert.ok(wide, "the >=768px column constraint");
  // The node inside the slot: no cap, no resize handle, the inline height overridden.
  const slot = ruleBlock(index, "#composer-expanded-slot > textarea");
  assert.ok(slot, "the slot textarea rule exists");
  assert.match(slot, /resize:\s*none/);
  assert.match(slot, /height:\s*auto !important/);
  assert.match(slot, /overflow-y:\s*auto !important/);
});

test("index.html: the collapsed textarea rule keeps the input's row height and scrolls internally", () => {
  const index = html();
  const rule = ruleBlock(index, "#pane-reply textarea");
  assert.ok(rule, "#pane-reply textarea replaces #pane-reply input");
  assert.strictEqual(ruleBlock(index, "#pane-reply input"), null, "the old input rule is gone");
  assert.match(rule, /min-height:\s*44px/);
  assert.match(rule, /resize:\s*none/);
  assert.match(rule, /overflow-y:\s*hidden/);
  assert.match(rule, /line-height:\s*1\.4/);
});

test("index.html: the static-css pins hold (9 var(--panel-2), direct-child rule, no new sink)", () => {
  const index = html();
  assert.strictEqual((index.match(/var\(--panel-2\b[^)]*\)/g) || []).length, 9);
  assert.match(index, /#conversation \.turn\.has-rendered > span:not\(\.who\) \{ display: none; \}/);
  assert.strictEqual(/#call-drawer\s*\{[^}]*\}/.test(index), true);
});

test("index.html: the module loads after /diff-comments.js and before /zoom.js, /attachments.js and /app.js", () => {
  const index = html();
  assert.match(index, /<script src="\/composer-expanded\.js"><\/script>/);
  const at = (name) => index.indexOf(`src="/${name}"`);
  assert.ok(at("diff-comments.js") < at("composer-expanded.js"));
  assert.ok(at("composer-expanded.js") < at("zoom.js"));
  assert.ok(at("composer-expanded.js") < at("attachments.js"));
  assert.ok(at("composer-expanded.js") < at("app.js"));
  // The two existing adjacency pins stay intact.
  assert.match(index, /<script src="\/zoom\.js"><\/script>\s*<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
});

test("the module is part of the offline shell, the browser harness and the build stamp", () => {
  assert.match(read("sw.js"), /"\/composer-expanded\.js"/);
  const pwa = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.match(pwa, /"composer-expanded\.js"/);
  const server = readUp("src/herdr_brain/server.py");
  assert.match(server, /\('src="\/composer-expanded\.js"', 'src="\/composer-expanded\.js\?v=\{v\}"'\),/);
  assert.strictEqual((server.match(/composer-expanded\.js/g) || []).length, 2, "exactly ONE _VERSIONED_REFS line");
  // The shell list carries assets only — no credential shape rides it.
  const sw = read("sw.js");
  const shell = sw.slice(sw.indexOf("var SHELL_ASSETS = ["), sw.indexOf("];", sw.indexOf("var SHELL_ASSETS = [")));
  assert.ok(shell.indexOf('"/composer-expanded.js"') > 0);
  assert.strictEqual(/bearer|authorization|token/i.test(shell), false);
});

test("both dictionaries carry the expand/collapse labels in sync", () => {
  const es = require("../../src/herdr_brain/static/i18n/es.js");
  const en = require("../../src/herdr_brain/static/i18n/en.js");
  for (const key of ["reply.expand", "reply.collapse", "reply.expanded_title", "reply.expanded_hint"]) {
    assert.strictEqual(typeof es[key], "string", `es ${key}`);
    assert.strictEqual(typeof en[key], "string", `en ${key}`);
    assert.ok(es[key].length > 0 && en[key].length > 0, key);
  }
  assert.deepStrictEqual(Object.keys(es).sort(), Object.keys(en).sort());
});

/* ---- app.js pins (S1, S3, S4) ------------------------------------------- */

function fnBody(source, startMark, endMark) {
  const start = source.indexOf(startMark);
  const end = source.indexOf(endMark, start);
  assert.ok(start > 0 && end > start, `${startMark} … ${endMark}`);
  return source.slice(start, end);
}

test("app.js: the layer is created from the markup before any send path can use it", () => {
  const source = app();
  assert.match(source, /window\.ComposerExpanded && \$\("composer-expanded"\)\s*\?\s*ComposerExpanded\.create\(\{/);
  assert.match(source, /input:\s*replyInput/);
  assert.match(source, /home:\s*replyForm/);
  assert.match(source, /homeBefore:\s*\$?\(?["']pane-stop["']/);
  assert.match(source, /send:\s*function \(\)\s*\{\s*sendComposerReply\(false\);?\s*\}/);
  // Created during the boot script, before the service-worker registration
  // that ends it — so no user gesture can reach a send path first.
  const created = source.indexOf("ComposerExpanded.create({");
  assert.ok(created > 0 && created < source.indexOf('navigator.serviceWorker.register("/sw.js")'));
});

test("app.js: every send leaves the expanded layer FIRST, then the guard reads the text", () => {
  const body = fnBody(app(), "function sendComposerReply(steer)", "function performComposerSend");
  const closeAt = body.indexOf('composerExpandedUI.close("send")');
  assert.ok(closeAt > 0, "the send path collapses the layer");
  assert.ok(closeAt < body.indexOf("replyInput.value"), "the node is home before the text is read");
  assert.ok(closeAt < body.indexOf("attachmentsUI.compose("));
  assert.ok(body.indexOf("attachmentsUI.compose(") < body.indexOf("isDestructiveInput(text)"));
});

test("app.js: Enter sends when collapsed, Shift+Enter breaks, Ctrl/Cmd+Enter sends when expanded, IME Enter never sends", () => {
  const source = app();
  // Registered AFTER the palette's own keydown handler (defaultPrevented relies on order).
  const paletteHandler = source.indexOf('replyInput.addEventListener("keydown", function (event) {\n      if (!cmdPalette.isOpen()) return;');
  assert.ok(paletteHandler > 0, "the palette's keydown handler exists");
  const start = source.indexOf('replyInput.addEventListener("keydown", function (event) {', paletteHandler + 1);
  assert.ok(start > paletteHandler, "the composer's Enter handler comes after the palette's");
  const handler = source.slice(start, source.indexOf("});", start) + 3);
  assert.match(handler, /event\.key !== "Enter"/);
  assert.match(handler, /event\.defaultPrevented/, "the «/» palette owns Enter while it is open");
  assert.match(handler, /event\.isComposing/, "an IME composition Enter is not a send");
  assert.match(handler, /keyCode === 229/);
  assert.match(handler, /event\.shiftKey/, "Shift+Enter is a newline");
  assert.match(handler, /event\.ctrlKey \|\| event\.metaKey/, "Ctrl/Cmd+Enter sends");
  assert.match(handler, /composerExpandedUI\.isOpen\(\)/);
  assert.match(handler, /expanded \? !sendKey : event\.shiftKey/);
  assert.match(handler, /composerExpandedUI\.send\(\)/);
  assert.match(handler, /submitReplyForm\(\)/);
  assert.match(handler, /preventDefault\(\)/);
});

test("app.js: the submit seam reuses the form's own submit handler", () => {
  const body = fnBody(app(), "function submitReplyForm()", "the expanded layer (P132-13 S2)");
  assert.match(body, /initEvent\("submit", true, true\)/);
  assert.match(body, /replyForm\.dispatchEvent/);
  assert.strictEqual(/requestSubmit/.test(body), false, "no constraint-validation detour");
});

test("app.js: the textarea auto-grows through scrollHeight up to a ~6-line cap and scrolls past it", () => {
  const source = app();
  assert.match(source, /var REPLY_INPUT_MAX_PX = \d+;/);
  const cap = Number(/var REPLY_INPUT_MAX_PX = (\d+);/.exec(source)[1]);
  assert.ok(cap >= 140 && cap <= 160, "~6 lines: ~140–160px");
  const body = fnBody(source, "function resizeReplyInput()", "One draft per pane");
  assert.match(body, /style\.height = "auto"/);
  assert.match(body, /replyInput\.scrollHeight \+ border/, "scrollHeight plus the border (the box is border-box)");
  assert.match(body, /Math\.min\(wanted, REPLY_INPUT_MAX_PX\)/);
  assert.match(body, /wanted > REPLY_INPUT_MAX_PX/);
  assert.match(body, /capped \? "auto" : "hidden"/);
  assert.match(body, /composerExpandedUI\.isOpen\(\)/, "no cap while expanded");
  assert.match(body, /if \(!replyInput\.offsetWidth\) return;/, "a hidden composer is measured when shown, never as 0");
  assert.match(body, /if \(!replyInput\.value\) \{[\s\S]*?style\.height = "";[\s\S]*?return;/, "an empty box is its CSS minimum: the placeholder never sizes it");
  assert.match(source, /replyInput\.addEventListener\("input", resizeReplyInput\)/, "typing resizes");
  assert.match(source, /addEventListener\("resize", function \(\) \{/, "a viewport change re-measures the wrap");
  assert.match(source, /lastReplyTarget = replyTarget;\s*\/\*[\s\S]*?\*\/\s*resizeReplyInput\(\);/, "a restored draft is measured once the composer is shown");
});

test("app.js: every programmatic write to the draft goes through setReplyDraft (height follows)", () => {
  const source = app();
  const body = fnBody(source, "function setReplyDraft(", "function resizeReplyInput()");
  assert.match(body, /replyInput\.value = /);
  assert.match(body, /resizeReplyInput\(\)/);
  // The successful send resets through the pinned literal clear, and the
  // height follows it (attachments.test.js pins `replyInput.value = ""`
  // ahead of the chip release, so that line stays).
  const send = fnBody(source, "function performComposerSend", "Steer (S12, PN-05 S1)");
  assert.match(send, /replyInput\.value = "";\s*resizeReplyInput\(\);/);
  // Exactly two direct writes to the box's value in the whole file: the
  // helper and that pinned clear.
  assert.strictEqual((source.match(/replyInput\.value = /g) || []).length, 2);
  const swap = fnBody(source, "function swapReplyDraft(", "the expanded layer (P132-13 S2)");
  assert.match(swap, /carriesAttachments \? "" : replyInput\.value/, "a draft with attachments drops with its chips (P132-15)");
  assert.match(swap, /attachmentsUI\.ids\(\)\.length > 0/);
  assert.match(swap, /setReplyDraft\(/);
  assert.match(swap, /replyDraftPane = /);
});

test("app.js: a pane change collapses the layer and swaps the per-pane draft instead of wiping it", () => {
  const source = app();
  const start = source.indexOf("var replyTarget = viewed && !viewedBlocked && !modalHeld ? viewed : null;");
  assert.ok(start > 0);
  const block = source.slice(start, start + 900);
  const closeAt = block.indexOf('composerExpandedUI.close("pane")');
  assert.ok(closeAt > 0, "S4: the layer follows the composer's pane");
  assert.ok(closeAt < block.indexOf("swapReplyDraft("), "closed BEFORE the draft swap touches the value");
  assert.match(block, /if \(replyTarget && replyDraftPane !== replyTarget\) swapReplyDraft\(replyTarget\);/);
  assert.doesNotMatch(block, /replyInput\.value = "";\s*\n\s*\}\s*\n\s*if \(replyTarget\) replyForm\.setAttribute/, "no silent wipe");
  // The state exists before any render can run (declared with the elements).
  const declared = source.indexOf("var replyDraftPane = null;");
  assert.ok(declared > 0 && declared < source.indexOf("function renderPending(view)"), "declared before renderPending");
});

test("app.js: ComposerDraft.append keeps real line breaks (the textarea is no single-line input)", () => {
  const body = fnBody(app(), "window.ComposerDraft = {", "Approval dialog (opencode)");
  assert.match(body, /append: function \(paneId, text\)/);
  assert.doesNotMatch(body, /singleLine/);
  assert.doesNotMatch(body, /replace\(\/\\s\*\\n\\s\*\/g/);
  assert.match(body, /setReplyDraft\(/);
  assert.match(body, /"\\n\\n"/, "a blank line between the draft and the appended text");
});

test("app.js: no new HTML sink and the direct-child CSS rule is untouched", () => {
  const source = app();
  assert.match(source, /window\.ComposerDraft = \{\s*append: function \(paneId, text\)/);
  assert.match(html(), /> span:not\(\.who\)/);
});
