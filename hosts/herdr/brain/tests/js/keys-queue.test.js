/* P132-20 — the key-sequence staging strip (static/keys-queue.js).
 *
 * The pure half (the allowlist/cap model over the server's exact
 * SEND_KEY_ALLOWLIST / MAX_SEND_KEYS, the destructive-key rule and the
 * strip's view model) is tested as plain functions. The strip controller
 * runs against a fake surface (a text-node-only document whose
 * `innerHTML` setter THROWS), so every S1..S4 rule is observable without
 * a browser: a tap stages a chip, a chip tap drops it, «Limpiar» empties,
 * «Enviar secuencia» hands the WHOLE list to ONE send, the destructive
 * arming is the Stop button's own machine (first tap arms, second sends,
 * edit/clear/pane switch/timeout disarm) and the 9th key is refused.
 * Structural pins keep the module inside the page's invariants (no HTML
 * sink, no network, registration in the shell/stamp/harness, the 44px
 * CSS, the app.js wiring, the untouched `var(--panel-2` count). */

"use strict";

const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");
const readUp = (rel) => fs.readFileSync(path.join(__dirname, "../..", rel), "utf8");
require(path.join(STATIC, "receipts.js"));  // global.Receipts: the arming machine the strip reuses
const KeysQueue = require(path.join(STATIC, "keys-queue.js"));

/* ---- fake surface ------------------------------------------------------ */

/* A text-node-only element: setting `innerHTML` throws, so any HTML sink
 * in the controller fails the test that exercises it. */
function fakeElement(doc, tag) {
  const el = {
    tagName: String(tag).toUpperCase(), ownerDocument: doc, children: [], parentNode: null,
    style: {}, attributes: {}, listeners: {}, _classes: new Set(), _text: "", disabled: false,
    get className() { return [...this._classes].join(" "); },
    set className(value) { this._classes = new Set(String(value).split(/\s+/).filter(Boolean)); },
    get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); },
    set textContent(value) { this._text = String(value); this.children = []; },
    set innerHTML(_) { throw new Error("innerHTML is forbidden in the keys strip"); },
    get firstChild() { return this.children[0] || null; },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    removeChild(child) {
      const at = this.children.indexOf(child);
      if (at >= 0) this.children.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
    removeAttribute(name) { delete this.attributes[name]; },
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
    dispatchEvent(event) {
      event.target = event.target || this;
      (this.listeners[event.type] || []).slice().forEach((fn) => fn(event));
      return true;
    },
    click() { return this.dispatchEvent({ type: "click" }); },
  };
  el.classList = {
    add: (name) => { el._classes.add(name); },
    remove: (name) => { el._classes.delete(name); },
    contains: (name) => el._classes.has(name),
    toggle: (name, force) => {
      const on = force === undefined ? !el._classes.has(name) : !!force;
      if (on) el._classes.add(name); else el._classes.delete(name);
      return on;
    },
  };
  return el;
}

function fakeDocument() {
  const doc = { activeElement: null };
  doc.createElement = (tag) => fakeElement(doc, tag);
  return doc;
}

const PAD_KEYS = ["left", "right", "up", "down", "tab", "esc", "enter",
  "1", "2", "3", "4", "5", "6", "7", "8", "9", "0"];
const t = (key, vars) => key + (vars ? "(" + JSON.stringify(vars) + ")" : "");

/* A controller over the fake surface. `sends` records every
 * send(keys, paneId, done) call so a test settles it by hand; the clock
 * and the disarm timer are injected. */
function rig(options = {}) {
  const doc = fakeDocument();
  const strip = fakeElement(doc, "div");
  const toggle = fakeElement(doc, "button");
  const count = fakeElement(doc, "span");
  count.classList.add("hidden");
  const clearBtn = fakeElement(doc, "button");
  const sendBtn = fakeElement(doc, "button");
  const chipsBox = fakeElement(doc, "div");
  const extraBox = fakeElement(doc, "div");
  const pad = fakeElement(doc, "div");
  const padButtons = PAD_KEYS.map((key) => {
    const b = fakeElement(doc, "button");
    b.setAttribute("data-key", key);
    return b;
  });
  pad.querySelectorAll = () => padButtons;
  const sends = [];
  const toasts = [];
  const busy = [];
  const sent = [];
  const timers = [];
  const clock = { now: 1000 };
  let pane = options.pane === undefined ? "w1:p2" : options.pane;
  const ui = KeysQueue.createKeysQueue({
    doc, strip, toggle, count, clearBtn, sendBtn, chipsBox, extraBox, pad, t,
    toast: (text, ms) => toasts.push({ text, ms }),
    getPane: () => pane,
    send: (keys, paneId, done) => sends.push({ keys: keys.slice(), paneId, done }),
    setBusy: (on) => busy.push(on),
    onSent: (n, keys) => sent.push({ n, keys: keys.slice() }),
    now: () => clock.now,
    timers: {
      setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
      clearTimeout: () => {},
    },
  });
  if (pane) ui.setTarget(pane);  // renderPending hands the keys target at boot
  return {
    ui, doc, strip, toggle, count, clearBtn, sendBtn, chipsBox, extraBox, pad, padButtons,
    sends, toasts, busy, sent, timers, clock,
    chips: () => chipsBox.children.filter((c) => c.classList.contains("kq-chip")),
    extra: () => extraBox.children.filter((c) => c.classList.contains("kq-extra-btn")),
    staging() { ui.setStaging(true); },
    switchPane(next) { pane = next; ui.setTarget(next); },
  };
}

/* ---- the pure model (S3, S4) ------------------------------------------ */

test("the constants are the server's exact allowlist, cap and nothing more", () => {
  const herdr = readUp("src/herdr_brain/herdr.py");
  const tuple = herdr.match(/SEND_KEY_ALLOWLIST = \(([\s\S]*?)\n\)/)[1];
  const server = [...tuple.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  assert.equal(server.length, 19, "the dialog allowlist alone — never PRESET_KEYS");
  assert.deepEqual([...KeysQueue.ALLOWLIST], server, "ALLOWLIST mirrors SEND_KEY_ALLOWLIST");
  assert.equal(KeysQueue.MAX_KEYS, Number(herdr.match(/MAX_SEND_KEYS = (\d+)/)[1]));
  assert.equal(KeysQueue.MAX_KEYS, 8);
  assert.equal(KeysQueue.ARM_MS, 3000);
  /* The destructive set never names a key outside the allowlist. */
  for (const key of KeysQueue.DESTRUCTIVE_KEYS) assert.ok(server.includes(key), key);
  assert.deepEqual([...KeysQueue.DESTRUCTIVE_KEYS], ["ctrl+u", "ctrl+k"]);
});

test("S4: isAllowed is the closed allowlist — letters, ctrl+c, case variants and presets are out", () => {
  for (const key of KeysQueue.ALLOWLIST) assert.equal(KeysQueue.isAllowed(key), true, key);
  for (const key of ["u", "a", "ctrl+c", "Enter", "UP", "shift+tab", "f1", "alt+f1", "", null, undefined, 3]) {
    assert.equal(KeysQueue.isAllowed(key), false, String(key));
  }
});

test("S4: add appends in order and refuses the 9th key with reason full (nothing dropped)", () => {
  let items = [];
  for (let i = 0; i < KeysQueue.MAX_KEYS; i += 1) {
    const result = KeysQueue.add(items, "down");
    assert.equal(result.ok, true);
    assert.equal(result.items.length, i + 1);
    items = result.items;
  }
  const before = items.slice();
  const refused = KeysQueue.add(items, "enter");
  assert.deepEqual(refused, { ok: false, reason: "full", items: before });
  assert.deepEqual(items, before, "the caller's list is untouched by a refusal");
  assert.deepEqual(KeysQueue.add([], "ctrl+c"), { ok: false, reason: "unsupported", items: [] });
  assert.deepEqual(KeysQueue.add(["up"], "x").items, ["up"]);
});

test("S1: removeAt drops exactly that entry and keeps the order; a bad index is a no-op copy", () => {
  const items = ["down", "enter", "left"];
  assert.deepEqual(KeysQueue.removeAt(items, 1), ["down", "left"]);
  assert.deepEqual(KeysQueue.removeAt(items, 0), ["enter", "left"]);
  assert.deepEqual(KeysQueue.removeAt(items, 2), ["down", "enter"]);
  assert.deepEqual(KeysQueue.removeAt(items, 3), items);
  assert.deepEqual(KeysQueue.removeAt(items, -1), items);
  assert.deepEqual(KeysQueue.removeAt(items, "1"), items);
  assert.deepEqual(items, ["down", "enter", "left"], "pure: the input is never mutated");
});

test("S3: hasDestructive names the line-killing chords only", () => {
  assert.equal(KeysQueue.hasDestructive(["down", "ctrl+u"]), true);
  assert.equal(KeysQueue.hasDestructive(["ctrl+k"]), true);
  assert.equal(KeysQueue.hasDestructive(["ctrl+u", "ctrl+k"]), true);
  assert.equal(KeysQueue.hasDestructive(["down", "enter", "esc"]), false);
  assert.equal(KeysQueue.hasDestructive([]), false);
  assert.equal(KeysQueue.hasDestructive(null), false);
});

test("labelFor paints the pad's own glyph; stripModel is what the strip shows", () => {
  assert.equal(KeysQueue.labelFor("left"), "←");
  assert.equal(KeysQueue.labelFor("down"), "↓");
  assert.equal(KeysQueue.labelFor("enter"), "Enter");
  assert.equal(KeysQueue.labelFor("esc"), "Esc");
  assert.equal(KeysQueue.labelFor("tab"), "Tab");
  assert.equal(KeysQueue.labelFor("7"), "7");
  assert.equal(KeysQueue.labelFor("ctrl+u"), "Ctrl+U");
  assert.equal(KeysQueue.labelFor("ctrl+k"), "Ctrl+K");
  assert.deepEqual(KeysQueue.stripModel(["down", "ctrl+u"]), {
    keys: ["down", "ctrl+u"], count: 2, max: 8, full: false, destructive: true,
  });
  assert.deepEqual(KeysQueue.stripModel([]), { keys: [], count: 0, max: 8, full: false, destructive: false });
  assert.equal(KeysQueue.stripModel(new Array(8).fill("up")).full, true);
});

/* ---- the strip controller (S1) ---------------------------------------- */

test("boot: staging is OFF, the direct pad is untouched, only the toggle shows", () => {
  const r = rig();
  assert.equal(r.ui.staging(), false);
  assert.equal(r.toggle.getAttribute("aria-pressed"), "false");
  assert.equal(r.strip.classList.contains("kq-staging"), false);
  assert.ok(r.count.classList.contains("hidden"));
  assert.ok(r.clearBtn.classList.contains("hidden"));
  assert.ok(r.sendBtn.classList.contains("hidden"));
  assert.ok(r.extraBox.classList.contains("hidden"));
  assert.equal(r.chips().length, 0);
  /* The extra row offers exactly the allowlist keys the pad lacks. */
  assert.deepEqual(r.extra().map((b) => b.getAttribute("data-key")), ["ctrl+u", "ctrl+k"]);
  for (const b of r.extra()) assert.equal(b.getAttribute("type"), "button");
});

test("S1: while staging is OFF a stage() call is refused and nothing is painted", () => {
  const r = rig();
  assert.equal(r.ui.stage("down").ok, false);
  assert.equal(r.ui.items().length, 0);
  assert.equal(r.chips().length, 0);
  assert.deepEqual(r.sends, []);
});

test("S1: in staging mode each stage() appends a text-node chip with the counter; removeAt drops it", () => {
  const r = rig();
  r.staging();
  assert.equal(r.toggle.getAttribute("aria-pressed"), "true");
  assert.equal(r.strip.classList.contains("kq-staging"), true);
  assert.equal(r.sendBtn.classList.contains("hidden"), false);
  assert.equal(r.sendBtn.disabled, true, "nothing staged: nothing to send");
  assert.equal(r.count.textContent, t("keys.seq_count", { n: 0, max: 8 }));

  assert.equal(r.ui.stage("down").ok, true);
  assert.equal(r.ui.stage("enter").ok, true);
  assert.equal(r.ui.stage("left").ok, true);
  const chips = r.chips();
  assert.equal(chips.length, 3);
  assert.deepEqual(chips.map((c) => c.getAttribute("data-key")), ["down", "enter", "left"]);
  assert.deepEqual(chips.map((c) => c.getAttribute("data-index")), ["0", "1", "2"]);
  assert.deepEqual(chips.map((c) => c.textContent), ["1 ↓", "2 Enter", "3 ←"]);
  for (const c of chips) assert.equal(c.getAttribute("type"), "button");
  assert.equal(r.count.textContent, t("keys.seq_count", { n: 3, max: 8 }));
  assert.equal(r.sendBtn.disabled, false);
  assert.equal(r.sendBtn.textContent, t("keys.seq_send"));

  r.ui.removeAt(1);
  assert.deepEqual(r.chips().map((c) => c.getAttribute("data-key")), ["down", "left"]);
  assert.deepEqual(r.chips().map((c) => c.getAttribute("data-index")), ["0", "1"]);
  assert.equal(r.count.textContent, t("keys.seq_count", { n: 2, max: 8 }));
  assert.deepEqual(r.sends, [], "staging never sends");
});

test("S1: a chip's click removes that chip; «Limpiar» empties and disables the send", () => {
  const r = rig();
  r.staging();
  r.ui.stage("up");
  r.ui.stage("tab");
  r.chips()[0].click();
  assert.deepEqual(r.ui.items(), ["tab"]);
  r.ui.stage("esc");
  assert.equal(r.ui.items().length, 2);
  r.clearBtn.click();
  assert.deepEqual(r.ui.items(), []);
  assert.equal(r.chips().length, 0);
  assert.equal(r.sendBtn.disabled, true);
  assert.equal(r.clearBtn.disabled, true);
});

test("S1 (D1): leaving staging mode clears the chips; the toggle is a plain aria-pressed switch", () => {
  const r = rig();
  r.staging();
  r.ui.stage("down");
  r.ui.stage("enter");
  r.toggle.click();
  assert.equal(r.ui.staging(), false);
  assert.deepEqual(r.ui.items(), []);
  assert.equal(r.toggle.getAttribute("aria-pressed"), "false");
  assert.equal(r.sendBtn.classList.contains("hidden"), true);
  assert.equal(r.extraBox.classList.contains("hidden"), true);
});

test("S4: the 9th key is refused with an honest toast, the counter names the cap", () => {
  const r = rig();
  r.staging();
  for (let i = 0; i < 8; i += 1) assert.equal(r.ui.stage("down").ok, true);
  assert.equal(r.count.textContent, t("keys.seq_count_full", { n: 8, max: 8 }));
  assert.equal(r.strip.classList.contains("kq-full"), true);
  const refused = r.ui.stage("enter");
  assert.deepEqual(refused, { ok: false, reason: "full" });
  assert.equal(r.ui.items().length, 8);
  assert.deepEqual(r.toasts, [{ text: t("keys.seq_full", { max: 8 }), ms: 4000 }]);
  /* A key outside the allowlist never stages (the strip offers nothing
   * the server would bounce) and says nothing: it cannot come from a tap. */
  assert.deepEqual(r.ui.clear(), { ok: true, items: [] });
  assert.deepEqual(r.ui.stage("ctrl+c"), { ok: false, reason: "unsupported" });
  assert.equal(r.strip.classList.contains("kq-full"), false);
});

/* ---- send (S2) --------------------------------------------------------- */

test("S2: «Enviar secuencia» hands the WHOLE ordered list to ONE send and clears on ok", () => {
  const r = rig();
  r.staging();
  r.ui.stage("down");
  r.ui.stage("enter");
  r.ui.stage("left");
  assert.equal(r.sendBtn.classList.contains("armed"), false);
  r.sendBtn.click();
  assert.equal(r.sends.length, 1);
  assert.deepEqual(r.sends[0].keys, ["down", "enter", "left"]);
  assert.equal(r.sends[0].paneId, "w1:p2");
  /* In flight: busy everywhere, a second tap is inert. */
  assert.deepEqual(r.busy, [true]);
  assert.equal(r.sendBtn.disabled, true);
  r.sendBtn.click();
  r.ui.stage("up");
  assert.equal(r.sends.length, 1);
  assert.equal(r.ui.items().length, 3, "nothing changes while in flight");
  assert.deepEqual(r.sent, []);
  r.sends[0].done({ ok: true, status: 200 });
  assert.deepEqual(r.ui.items(), [], "S2: the strip clears on success");
  assert.equal(r.chips().length, 0);
  assert.deepEqual(r.sent, [{ n: 3, keys: ["down", "enter", "left"] }]);
  assert.deepEqual(r.busy, [true, false]);
  assert.equal(r.sendBtn.disabled, true, "empty again");
});

test("S2: a failed send keeps the chips (nothing lost), re-enables the pad and stays disarmed", () => {
  const r = rig();
  r.staging();
  r.ui.stage("ctrl+u");
  r.ui.stage("enter");
  r.ui.send();
  assert.equal(r.sends.length, 0, "destructive: the first tap only arms");
  r.ui.send();
  assert.equal(r.sends.length, 1);
  r.sends[0].done({ ok: false, status: 502 });
  assert.deepEqual(r.ui.items(), ["ctrl+u", "enter"]);
  assert.deepEqual(r.sent, []);
  assert.deepEqual(r.busy, [true, false]);
  assert.equal(r.ui.isArmed(), false);
  assert.equal(r.sendBtn.classList.contains("armed"), false);
});

test("S2: an empty strip never sends; send() reports why it did not leave", () => {
  const r = rig();
  r.staging();
  assert.deepEqual(r.ui.send(), { ok: false, reason: "empty" });
  r.ui.stage("enter");
  assert.equal(r.ui.send().ok, true);
  assert.deepEqual(r.ui.send(), { ok: false, reason: "busy" });
  assert.equal(r.sends.length, 1);
});

test("pane switch: send refuses when the pane on screen is not the pane the chips were staged for", () => {
  const r = rig();
  r.staging();
  r.ui.stage("enter");
  /* The screen moved without the render seam having run yet. */
  const r2 = rig({ pane: "w1:p2" });
  r2.staging();
  r2.ui.stage("down");
  r2.switchPane("w1:p9");
  assert.deepEqual(r2.ui.items(), [], "the seam clears on the target change");
  assert.deepEqual(r2.ui.send(), { ok: false, reason: "empty" });
  assert.deepEqual(r2.sends, []);
});

/* ---- the destructive arming (S3) -------------------------------------- */

test("S3: a destructive chip wears the tint and the send button names the danger", () => {
  const r = rig();
  r.staging();
  r.ui.stage("down");
  r.ui.stage("ctrl+u");
  const chips = r.chips();
  assert.equal(chips[0].classList.contains("kq-destructive"), false);
  assert.equal(chips[1].classList.contains("kq-destructive"), true);
  assert.equal(chips[1].textContent, "2 Ctrl+U");
  assert.equal(r.sendBtn.classList.contains("kq-destructive"), true);
  assert.match(chips[1].getAttribute("aria-label"), /^keys\.remove_chip/);
  assert.ok(r.extra()[0].classList.contains("kq-destructive"), "the staging-only button is tinted too");
  r.ui.removeAt(1);
  assert.equal(r.sendBtn.classList.contains("kq-destructive"), false);
});

test("S3: first tap arms (no send), the second inside the window sends exactly once", () => {
  const r = rig();
  r.staging();
  r.ui.stage("ctrl+u");
  r.ui.stage("enter");
  assert.deepEqual(r.ui.send(), { ok: false, reason: "armed" });
  assert.equal(r.ui.isArmed(), true);
  assert.equal(r.sendBtn.classList.contains("armed"), true);
  assert.equal(r.sendBtn.textContent, t("keys.seq_armed"));
  assert.deepEqual(r.sends, []);
  assert.deepEqual(r.busy, [], "arming is not a send: the pad stays live");
  assert.deepEqual(r.timers.map((x) => x.ms), [3000], "the arm expires like Stop's");
  assert.equal(r.ui.send().ok, true);
  assert.equal(r.sends.length, 1);
  assert.deepEqual(r.sends[0].keys, ["ctrl+u", "enter"]);
  assert.equal(r.ui.isArmed(), false);
  assert.equal(r.sendBtn.classList.contains("armed"), false);
});

test("S3: a plain sequence needs no arming — one tap is one send", () => {
  const r = rig();
  r.staging();
  r.ui.stage("down");
  r.ui.stage("enter");
  r.ui.stage("esc");
  assert.equal(r.sendBtn.classList.contains("kq-destructive"), false);
  assert.equal(r.ui.send().ok, true);
  assert.equal(r.sends.length, 1);
  assert.deepEqual(r.timers, []);
});

test("S3: the arm expires — a tap outside the window re-arms, a stale arm never fires", () => {
  const r = rig();
  r.staging();
  r.ui.stage("ctrl+k");
  assert.deepEqual(r.ui.send(), { ok: false, reason: "armed" });
  r.clock.now += 3001;
  assert.equal(r.ui.isArmed(), false);
  /* The repaint timer has not fired yet; the tap still cannot fire. */
  assert.deepEqual(r.ui.send(), { ok: false, reason: "armed" });
  assert.deepEqual(r.sends, []);
  /* The LIVE arm's expiry repaint (the first arm's timer was cleared when
   * the second armed — the fake timers keep the callback callable)
   * restores the idle label. */
  assert.equal(r.timers.length, 2);
  r.timers[1].fn();
  assert.equal(r.ui.isArmed(), false);
  assert.equal(r.sendBtn.classList.contains("armed"), false);
  assert.equal(r.sendBtn.textContent, t("keys.seq_send"));
});

test("S3: every edit disarms — add, remove, clear, pane switch, leaving staging mode", () => {
  const arm = () => {
    const r = rig();
    r.staging();
    r.ui.stage("ctrl+u");
    r.ui.send();
    assert.equal(r.ui.isArmed(), true);
    return r;
  };
  let r = arm();
  r.ui.stage("enter");
  assert.equal(r.ui.isArmed(), false);
  assert.equal(r.sendBtn.classList.contains("armed"), false);

  r = arm();
  r.ui.removeAt(0);
  assert.equal(r.ui.isArmed(), false);

  r = arm();
  r.ui.clear();
  assert.equal(r.ui.isArmed(), false);

  r = arm();
  r.switchPane("w1:p9");
  assert.equal(r.ui.isArmed(), false);
  assert.deepEqual(r.ui.items(), []);

  r = arm();
  r.ui.setStaging(false);
  assert.equal(r.ui.isArmed(), false);
  assert.deepEqual(r.ui.items(), []);

  /* Target null (the pad went away) clears too. */
  r = arm();
  r.ui.setTarget(null);
  assert.deepEqual(r.ui.items(), []);
  /* A repeat of the same target keeps the chips. */
  r = rig();
  r.staging();
  r.ui.stage("down");
  r.ui.setTarget("w1:p2");
  assert.deepEqual(r.ui.items(), ["down"]);
});

/* ---- structural pins --------------------------------------------------- */

test("the module never parses HTML and never fetches by itself", () => {
  const src = read("keys-queue.js");
  assert.doesNotMatch(src, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/);
  assert.doesNotMatch(src, /\bfetch\s*\(/);
  assert.doesNotMatch(src, /XMLHttpRequest|EventSource|WebSocket/);
  assert.match(src, /textContent/);
  /* The arming is the Stop button's machine, reused — never re-implemented. */
  assert.match(src, /createStopArming/);
  assert.doesNotMatch(src, /["']\/pane\/keys["']/, "the POST lives in app.js, not in the module");
});

test("the script sits right after /hold-queue.js and before /zoom.js (adjacency pins intact)", () => {
  const html = read("index.html");
  assert.match(html, /<script src="\/at-complete\.js"><\/script>\s*<script src="\/hold-queue\.js"><\/script>/);
  assert.match(html, /<script src="\/hold-queue\.js"><\/script>\s*<script src="\/keys-queue\.js"><\/script>/);
  assert.match(html, /<script src="\/zoom\.js"><\/script>\s*<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
  assert.ok(html.indexOf('src="/keys-queue.js"') < html.indexOf('src="/zoom.js"'));
  assert.doesNotMatch(html, /<script src="\/keys-queue\.js\?v=/, "server.py stamps the ref, index.html stays bare");
});

test("the strip lives inside #pane-reply-keys between the pad and the dialog echo; every control is type=button", () => {
  const html = read("index.html");
  const wrap = html.slice(html.indexOf('<div id="pane-reply-keys"'), html.indexOf('<div id="pane-permission"'));
  assert.ok(wrap, "the keys wrapper exists");
  assert.ok(wrap.indexOf('<div id="pane-keys"') < wrap.indexOf('<div id="keys-queue"'));
  assert.ok(wrap.indexOf('<div id="keys-queue"') < wrap.indexOf('<pre id="pane-keys-dialog"'));
  assert.match(wrap, /<div id="keys-queue"[^>]*role="group"[^>]*data-i18n-aria-label="keys\.seq_aria"/);
  assert.match(wrap, /<button id="keys-queue-toggle" type="button"[^>]*aria-pressed="false"[^>]*data-i18n="keys\.seq_mode"/);
  assert.match(wrap, /<span id="keys-queue-count"[^>]*aria-live="polite"/);
  assert.match(wrap, /<button id="keys-queue-clear" type="button"[^>]*data-i18n="keys\.seq_clear"/);
  assert.match(wrap, /<button id="keys-queue-send" type="button"[^>]*data-i18n="keys\.seq_send"/);
  assert.match(wrap, /<div id="keys-queue-chips"/);
  assert.match(wrap, /<div id="keys-queue-extra"/);
  const buttons = wrap.match(/<button[^>]*>/g) || [];
  /* The pad keeps exactly its 17 direct buttons (pinned by test_pane_keys.py). */
  assert.equal((wrap.match(/<div id="pane-keys"[\s\S]*?<\/div>/)[0].match(/<button/g) || []).length, 17);
  assert.deepEqual(buttons.filter((b) => !/type="button"/.test(b)), [], "every keys-area button is type=button");
});

test("the CSS pins: 44px targets, destructive tint, armed state, fullscreen hide, NO new var(--panel-2 occurrence", () => {
  const html = read("index.html");
  assert.equal((html.match(/var\(--panel-2/g) || []).length, 9, "var(--panel-2 count stays exactly 9");
  assert.match(html, /\.keys-queue button \{[^}]*min-height: 44px;[^}]*min-width: 44px;/s);
  assert.match(html, /\.keys-queue \.kq-chip\.kq-destructive,[^{]*\{[^}]*color: var\(--danger\);[^}]*border-color: var\(--danger\);/s);
  assert.match(html, /\.keys-queue \.kq-send\.armed \{/);
  assert.match(html, /body\.cockpit-fullscreen #keys-queue,/);
  /* The page's own direct-child rule is untouched. */
  assert.match(html, /#conversation \.turn\.has-rendered > span:not\(\.who\)/);
});

test("the module is part of the offline shell, the static routes and the build stamp", () => {
  assert.match(read("sw.js"), /"\/keys-queue\.js"/);
  const pwa = readUp("tests/browser/pwa_static.py");
  assert.match(pwa, /"keys-queue\.js",\s*# P132-20/);
  const server = readUp("src/herdr_brain/server.py");
  assert.match(server, /\('src="\/keys-queue\.js"', 'src="\/keys-queue\.js\?v=\{v\}"'\),/);
});

test("app.js: the direct one-key-per-tap path is untouched; staging branches BEFORE sendKey", () => {
  const app = read("app.js");
  const start = app.indexOf("function sendKey(button) {");
  const end = app.indexOf("if (keysPad) {", start);
  const body = app.slice(start, end);
  assert.ok(start > 0 && end > start);
  assert.match(body, /if \(!key \|\| !paneId \|\| keysBusy\) return;/);
  assert.match(body, /body: JSON\.stringify\(\{ pane_id: paneId, keys: \[key\] \}\)/);
  assert.match(body, /fetch\("\/pane\/keys", withDeviceAuth\(\{/);
  assert.equal((app.match(/function sendKey\(button\) \{/g) || []).length, 1);
  /* The pad's click handler stages in staging mode and sends otherwise. */
  assert.match(app, /if \(!button\) return;\s*\/\*[^*]*\*\/\s*if \(keysQueueUI && keysQueueUI\.staging\(\)\) keysQueueUI\.stage\(button\.getAttribute\("data-key"\)\);\s*else sendKey\(button\);/);
  assert.match(app, /window\.KeysQueue && \$\("keys-queue"\)/);
  assert.match(app, /if \(keysQueueUI\) keysQueueUI\.setTarget\(keysTarget\);/);
  /* The sequence leaves through ONE POST of the whole list, with the device auth. */
  assert.match(app, /body: JSON\.stringify\(\{ pane_id: paneId, keys: keys \}\)/);
  assert.match(app, /setKeysHint\(t\("keys\.seq_sent", \{ n: count \}\)\);\s*refreshState\(\);/);
  assert.match(app, /resp\.status === 422 \? "keys\.seq_refused" : "keys\.seq_fail"/);
});

test("i18n: the keys.seq_* / keys.ctrl_* keys exist in BOTH dictionaries with the same key set", () => {
  const keys = (src) => new Set([...src.matchAll(/"(keys\.(?:seq_[a-z_]+|ctrl_[a-z_]+|remove_chip))":/g)].map((m) => m[1]));
  const es = keys(read("i18n/es.js"));
  const en = keys(read("i18n/en.js"));
  const required = ["keys.seq_aria", "keys.seq_mode", "keys.seq_mode_title", "keys.seq_count", "keys.seq_count_full",
    "keys.seq_send", "keys.seq_armed", "keys.seq_clear", "keys.remove_chip", "keys.ctrl_u", "keys.ctrl_k",
    "keys.ctrl_u_title", "keys.ctrl_k_title", "keys.seq_sent", "keys.seq_fail", "keys.seq_fail_offline",
    "keys.seq_refused", "keys.seq_full"];
  for (const key of required) assert.ok(es.has(key), "es has " + key);
  assert.deepEqual([...es].sort(), [...en].sort());
  assert.match(read("i18n/es.js"), /"keys\.seq_send": "Enviar secuencia"/);
  assert.match(read("i18n/es.js"), /"keys\.seq_clear": "Limpiar"/);
  assert.match(read("i18n/es.js"), /"keys\.seq_count": "Secuencia \{n\}\/\{max\}"/);
  assert.match(read("i18n/en.js"), /"keys\.seq_send": "Send sequence"/);
});
