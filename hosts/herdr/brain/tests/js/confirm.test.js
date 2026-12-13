/* PN-06: the confirmation card module (confirm.js) and the guard's
 * source contract.
 *
 * Two layers live here:
 * - The pure flow factory (createConfirmFlow) exercised with a fake
 *   document (the same plain-object approach as toast.test.js): the
 *   fail-closed contract is pinned at unit level — nothing resolves
 *   except the confirm button's tap, exactly once; cancel, dismissal,
 *   Escape and a second request leave the guard closed; Enter never
 *   confirms.
 * - The source pin for S1: NO file under static/ calls window.confirm
 *   any more — the own card is the only confirmation surface.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "src", "herdr_brain", "static");
const { createConfirmCard } = require(path.join(STATIC, "confirm.js"));

/* ---- fake DOM (only the surface confirm.js touches) ---- */

function makeClassList(node) {
  const tokens = () => (node.className || "").split(/\s+/).filter(Boolean);
  return {
    add(...cls) {
      const t = tokens();
      for (const c of cls) if (!t.includes(c)) t.push(c);
      node.className = t.join(" ");
    },
    remove(c) { node.className = tokens().filter(x => x !== c).join(" "); },
    toggle(c, force) {
      const want = force === undefined ? !this.contains(c) : !!force;
      if (want) this.add(c); else this.remove(c);
    },
    contains(c) { return tokens().includes(c); },
  };
}

function makeElement(tag) {
  const node = {
    tagName: tag,
    children: [],
    className: "",
    attributes: {},
    textContent: "",
    style: {},
    listeners: {},
    removed: false,
    classList: null,
    appendChild(child) { node.children.push(child); return child; },
    remove() { node.removed = true; },
    setAttribute(name, value) { node.attributes[name] = value; },
    removeAttribute(name) { delete node.attributes[name]; },
    addEventListener(type, fn) {
      (node.listeners[type] = node.listeners[type] || []).push(fn);
    },
    focus() { node.focused = true; },
    getBoundingClientRect() { return node.rect || { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; },
  };
  node.classList = makeClassList(node);
  return node;
}

function makeDoc() {
  const doc = {
    created: [],
    documentListeners: {},
    body: makeElement("body"),
    createElement(tag) {
      const el = makeElement(tag);
      doc.created.push(el);
      return el;
    },
    addEventListener(type, fn) {
      (doc.documentListeners[type] = doc.documentListeners[type] || []).push(fn);
    },
    removeEventListener(type, fn) {
      const list = doc.documentListeners[type] || [];
      const at = list.indexOf(fn);
      if (at !== -1) list.splice(at, 1);
    },
  };
  return doc;
}

function build(deps) {
  const doc = makeDoc();
  const host = makeElement("div");
  const sent = [];
  const cancelled = [];
  const status = [];
  const card = createConfirmCard(Object.assign({
    doc,
    host,
    t(key, vars) {
      const dict = {
        "confirm.title": "⚠️ Confirmar envío",
        "confirm.matched": "⚠️ Parece destructivo: {match}",
        "confirm.not_sent": "Nada enviado.",
        "approval.send": "✓ Enviar",
        "approval.cancel": "✕ Cancelar",
      };
      let out = dict[key] || key;
      if (vars) for (const [k, v] of Object.entries(vars)) out = out.split("{" + k + "}").join(v);
      return out;
    },
    notify(text) { status.push(text); },
  }, deps));
  return { doc, host, card, sent, cancelled, status };
}

/* ---- the fail-closed flow ---- */

test("request paints the card with the match and the text as TEXT nodes", () => {
  const env = build();
  const shown = env.card.request({
    match: "sudo (se ejecuta como root)",
    text: "sudo rm -rf /tmp/x",
    onConfirm() { env.sent.push(1); },
    onCancel() { env.cancelled.push(1); },
  });
  assert.equal(shown, true);
  assert.equal(env.card.active(), true);
  // The host holds the overlay; the card is its first child (the
  // browser probes target #confirm-card directly).
  const overlay = env.host.children[0];
  assert.ok(overlay.className.includes("confirm-overlay"));
  const card = overlay.children[0];
  assert.ok(card.className.includes("confirm-card"));
  const texts = [];
  (function walk(node) {
    if (node.textContent) texts.push(node.textContent);
    for (const child of node.children) walk(child);
  })(card);
  const joined = texts.join("\n");
  assert.ok(joined.includes("sudo (se ejecuta como root)"));
  assert.ok(joined.includes("sudo rm -rf /tmp/x"));
  assert.ok(joined.includes("✓ Enviar") && joined.includes("✕ Cancelar"));
  // The user text is data, never markup: confirm.js never assigns innerHTML.
  const src = fs.readFileSync(path.join(STATIC, "confirm.js"), "utf8");
  assert.ok(!/innerHTML\s*=/.test(src), "confirm.js must never assign innerHTML");
});

test("only the confirm tap sends, exactly once", () => {
  const env = build();
  env.card.request({
    match: "sudo", text: "sudo reboot",
    onConfirm() { env.sent.push(1); },
    onCancel() { env.cancelled.push(1); },
  });
  env.card.confirmTap();
  assert.deepEqual(env.sent, [1]);
  assert.deepEqual(env.cancelled, []);
  assert.equal(env.card.active(), false);
  // A double tap is a no-op: the guard closed on the first.
  env.card.confirmTap();
  assert.deepEqual(env.sent, [1]);
});

test("cancel tap sends nothing and reports the status line", () => {
  const env = build();
  env.card.request({
    match: "sudo", text: "sudo reboot",
    onConfirm() { env.sent.push(1); },
    onCancel() { env.cancelled.push(1); },
  });
  env.card.cancelTap();
  assert.deepEqual(env.sent, []);
  assert.deepEqual(env.cancelled, [1]);
  assert.deepEqual(env.status, ["Nada enviado."]);
  assert.equal(env.card.active(), false);
});

test("Escape dismissal sends nothing; Enter never confirms", () => {
  const env = build();
  env.card.request({
    match: "sudo", text: "sudo reboot",
    onConfirm() { env.sent.push(1); },
    onCancel() { env.cancelled.push(1); },
  });
  const keydowns = env.doc.documentListeners.keydown || [];
  assert.ok(keydowns.length > 0, "the card listens for Escape while open");
  for (const fn of keydowns) fn({ key: "Enter" });
  assert.deepEqual(env.sent, [], "Enter must never confirm");
  assert.equal(env.card.active(), true);
  for (const fn of keydowns) fn({ key: "Escape" });
  assert.deepEqual(env.sent, []);
  assert.deepEqual(env.cancelled, [1]);
  assert.equal(env.card.active(), false);
});

test("a second request cancels the first pending confirmation", () => {
  const env = build();
  env.card.request({
    match: "sudo", text: "one",
    onConfirm() { env.sent.push("one"); },
    onCancel() { env.cancelled.push("one"); },
  });
  env.card.request({
    match: "mkfs", text: "two",
    onConfirm() { env.sent.push("two"); },
    onCancel() { env.cancelled.push("two"); },
  });
  assert.deepEqual(env.cancelled, ["one"]);
  assert.equal(env.card.active(), true);
  env.card.confirmTap();
  assert.deepEqual(env.sent, ["two"]);
});

test("confirm with nothing pending is a closed no-op", () => {
  const env = build();
  assert.equal(env.card.confirmTap(), false);
  assert.equal(env.card.active(), false);
  assert.deepEqual(env.sent, []);
});

/* ---- the S1 source pin: no window.confirm under static/ ---- */

test("no file under static/ calls window.confirm", () => {
  const offenders = [];
  (function scan(dir) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) { scan(full); continue; }
      if (!entry.name.endsWith(".js")) continue;
      const src = fs.readFileSync(full, "utf8");
      if (/window\s*\.\s*confirm\s*\(/.test(src)) {
        offenders.push(path.relative(STATIC, full));
      }
    }
  })(STATIC);
  assert.deepEqual(offenders, []);
});
