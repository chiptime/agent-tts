/* toolcards.test.js — P132-43: V2 tool / thinking cards for #history-turns.
 *
 * S1  Edit card: +N/−M counters, status badge, sign-tinted diff rows and a
 *     disclosure collapsed by default (aria-expanded="false").
 * S2  thinking part as a collapsed Disclosure; task cards carry the
 *     data-part-kind="task" / data-agent-id hook P132-49 (SubagentSheet)
 *     will attach to.
 * S3  cards are SIBLINGS of .reader-content and reader.readableReplay stays
 *     byte-identical with them mounted (karaoke intact).
 * S5  turns without renderable parts get NO .hturn-cards node.
 *
 * The module builds DOM but is pure (no global state, no network), so it is
 * driven here against a tiny fake document; the real Chromium layout (the
 * >= 44px tap floor, CSS scoping, find) is proven in
 * tests/browser/test_toolcards.py. */

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const { ToolCards } = require(path.join(STATIC, "toolcards.js"));
const Reader = require(path.join(STATIC, "reader.js"));

const MINUS = "\u2212";   // the dossier's +N/−M typography (U+2212)

const STRINGS = {
  "toolcards.tool": "Tool",
  "toolcards.task": "Subagent",
  "toolcards.thinking": "Thinking",
  "toolcards.status.running": "running",
  "toolcards.status.ok": "ok",
  "toolcards.status.failed": "failed",
  "toolcards.status.denied": "denied",
  "toolcards.more_lines": "… and {n} more lines",
};
const t = (key, params) => {
  let out = STRINGS[key] || key;
  for (const [name, value] of Object.entries(params || {})) out = out.split(`{${name}}`).join(String(value));
  return out;
};

const EDIT = {
  kind: "tool", name: "Edit", path: "src/app.py", status: "done", added: 3, removed: 1,
  lines: [
    { sign: "ctx", text: "def run():" },
    { sign: "-", text: "    return None" },
    { sign: "+", text: "    value = compute()" },
    { sign: "+", text: "    log(value)" },
    { sign: "+", text: "    return value" },
  ],
};
const THINKING = { kind: "thinking", text: "Reviso el módulo.\nDecido el parche." };
const TEXT = "Listo: edité el módulo para devolver el valor calculado.";

/* ---- a tiny fake document (same shape reader.readableReplay visits) ---- */

class FakeText {
  constructor(value) {
    this.nodeType = 3;
    this.nodeValue = value == null ? "" : String(value);
    this.childNodes = [];
    this.parentNode = null;
  }
}

class FakeEl {
  constructor(tag) {
    this.nodeType = 1;
    this.nodeValue = null;
    this.tagName = String(tag).toUpperCase();
    this.childNodes = [];
    this.parentNode = null;
    this._className = "";
    this.attrs = {};
    this.listeners = {};
    this.id = "";
    this.type = "";
    this.title = "";
  }
  get className() { return this._className; }
  set className(value) { this._className = String(value); }
  get classList() {
    const self = this;
    const names = () => self._className.split(/\s+/).filter(Boolean);
    return {
      contains: (name) => names().includes(name),
      add: (...names2) => { self._className = [...new Set([...names(), ...names2])].join(" "); },
      remove: (...names2) => { const keep = new Set(names()); names2.forEach((n) => keep.delete(n)); self._className = [...keep].join(" "); },
    };
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null; }
  removeAttribute(name) { delete this.attrs[name]; }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    const at = this.childNodes.indexOf(child);
    if (at >= 0) this.childNodes.splice(at, 1);
    child.parentNode = null;
    return child;
  }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  get textContent() {
    return this.childNodes.map((n) => (n.nodeType === 3 ? n.nodeValue : n.textContent)).join("");
  }
  set textContent(value) {
    this.childNodes.slice().forEach((n) => this.removeChild(n));
    if (value !== "" && value != null) this.appendChild(new FakeText(value));
  }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatch(type) {
    const event = { type, stopped: false, stopPropagation() { this.stopped = true; } };
    (this.listeners[type] || []).slice().forEach((fn) => fn(event));
    return event;
  }
  /* The selectors reader.readableReplay / the tests use: [attr="value"], .class, tag. */
  matches(selector) {
    const attr = /^\[([\w-]+)="([^"]*)"\]$/.exec(selector);
    if (attr) return this.getAttribute(attr[1]) === attr[2];
    const cls = /^\.([\w-]+)$/.exec(selector);
    if (cls) return this.classList.contains(cls[1]);
    return this.tagName === String(selector).toUpperCase();
  }
  querySelectorAll(selector) {
    return walk(this).filter((n) => n.nodeType === 1 && n.matches(selector));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

const fakeDocument = () => ({
  createElement: (tag) => new FakeEl(tag),
  createTextNode: (value) => new FakeText(value),
});

function walk(node) {
  const out = [];
  (function visit(current) {
    for (const child of current.childNodes) {
      out.push(child);
      visit(child);
    }
  })(node);
  return out;
}

const elements = (node) => walk(node).filter((n) => n.nodeType === 1);

const byClass = (root, name) => walk(root).find((n) => n.nodeType === 1 && n.classList.contains(name)) || null;
const text = (root, name) => {
  const node = byClass(root, name);
  assert.ok(node, `.${name} must exist`);
  return node.textContent;
};

const I18N_KEYS = Object.keys(STRINGS);

function mount(parts) {
  const cards = ToolCards.renderCards(parts, { document: fakeDocument(), t });
  assert.ok(cards, "renderCards must build a .hturn-cards container");
  return { cards };
}

const mountCard = (part) => {
  const { cards } = mount([part]);
  assert.equal(cards.children.length, 1);
  return { cards, card: cards.children[0] };
};

/* ---- S5: no card, no wrapper ------------------------------------------ */

test("S5: renderCards yields null (no wrapper node) for absent, empty, non-array and card-less parts", () => {
  const doc = fakeDocument();
  const cases = [
    undefined, null, {}, "parts", [],
    [{ kind: "text", text: "solo texto" }],
    [{ kind: "nope" }, null, 7, "x"],
  ];
  for (const parts of cases) {
    assert.equal(ToolCards.renderCards(parts, { document: doc, t }), null, JSON.stringify(parts));
  }
});

/* ---- S1: Edit / diff cards --------------------------------------------- */

test("S1: an Edit card shows the tool, its path, +N/−M counters, the status badge and sign-tinted rows", () => {
  const { cards } = mount([EDIT]);
  assert.equal(cards.className, "hturn-cards");
  const card = cards.children[0];
  assert.equal(card.className, "tcard tcard-tool");
  assert.equal(card.getAttribute("data-part-kind"), "tool");
  assert.equal(card.getAttribute("data-tool-name"), "Edit");
  assert.equal(card.getAttribute("data-status"), "ok");

  const toggle = byClass(card, "tcard-toggle");
  assert.equal(toggle.tagName, "BUTTON");
  assert.equal(toggle.type, "button");
  assert.equal(toggle.getAttribute("aria-expanded"), "false", "collapsed by default");
  assert.ok(toggle.getAttribute("aria-controls"), "aria-controls names the body region");
  assert.equal(text(card, "tcard-name"), "Edit");
  assert.equal(text(card, "tcard-summary"), "src/app.py");
  assert.equal(text(card, "tcard-add"), "+3");
  assert.equal(text(card, "tcard-del"), MINUS + "1");

  const badge = byClass(card, "tcard-status");
  assert.equal(badge.getAttribute("data-status"), "ok");
  assert.equal(badge.textContent, "ok");

  const body = byClass(card, "tcard-body");
  assert.equal(body.id, toggle.getAttribute("aria-controls"));
  assert.notEqual(body.getAttribute("hidden"), null, "the body starts hidden");

  const rows = byClass(card, "tcard-diff").children;
  assert.deepEqual(rows.map((r) => r.className), ["diff-ctx", "diff-del", "diff-add", "diff-add", "diff-add"]);
  assert.deepEqual(rows.map((r) => r.textContent), [
    " def run():",
    "-    return None",
    "+    value = compute()",
    "+    log(value)",
    "+    return value",
  ]);
  assert.equal(byClass(card, "tcard-truncated"), null, "a complete diff carries no clipping note");
});

test("S1: the toggle expands and collapses the body through aria-expanded and the hidden attribute", () => {
  const { card } = mountCard(EDIT);
  const toggle = byClass(card, "tcard-toggle");
  const body = byClass(card, "tcard-body");
  const first = toggle.dispatch("click");
  assert.equal(first.stopped, true, "a card tap never bubbles into the row");
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  assert.equal(body.getAttribute("hidden"), null);
  toggle.dispatch("click");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  assert.notEqual(body.getAttribute("hidden"), null);
});

test("S1: counters come from added/removed, else from the rows by sign, and are absent without diff data", () => {
  // Served counters win even when the server clipped the rows.
  const served = mountCard({
    kind: "tool", name: "Edit", status: "done", added: 40, removed: 7,
    lines: [{ sign: "+", text: "a" }, { sign: "-", text: "b" }],
  }).card;
  assert.equal(text(served, "tcard-add"), "+40");
  assert.equal(text(served, "tcard-del"), MINUS + "7");

  // No counters on the wire: count the rows.
  const counted = mountCard({
    kind: "tool", name: "Write", status: "running",
    lines: [{ sign: "+", text: "a" }, { sign: "+", text: "b" }, { sign: "ctx", text: "c" }],
  }).card;
  assert.equal(text(counted, "tcard-add"), "+2");
  assert.equal(text(counted, "tcard-del"), MINUS + "0");

  // Neither: no counters at all (a Bash call is not a diff).
  const plain = mountCard({ kind: "tool", name: "Bash", summary: "ls -la", status: "done" }).card;
  assert.equal(byClass(plain, "tcard-counts"), null);
  assert.equal(byClass(plain, "tcard-diff"), null);
  assert.equal(text(plain, "tcard-text"), "ls -la", "a non-diff tool reveals its summary");
});

test("S1: the badge maps done→ok, keeps running/failed/denied and reads a missing status as running", () => {
  const table = [
    ["done", "ok"], ["running", "running"], ["failed", "failed"], ["denied", "denied"],
    [undefined, "running"], ["bogus", "running"],
  ];
  for (const [served, shown] of table) {
    const { card } = mountCard({ kind: "tool", name: "Bash", summary: "ls", status: served });
    const badge = byClass(card, "tcard-status");
    assert.equal(card.getAttribute("data-status"), shown, `card data-status for ${served}`);
    assert.equal(badge.getAttribute("data-status"), shown, `badge data-status for ${served}`);
    assert.equal(badge.textContent, STRINGS["toolcards.status." + shown], `badge text for ${served}`);
  }
});

test("S1: a clipped diff says how many rows the server left out", () => {
  const clipped = mountCard({
    kind: "tool", name: "Write", status: "done", added: 40, removed: 0,
    truncated: true, total_lines: 40, lines: [{ sign: "+", text: "a" }, { sign: "+", text: "b" }],
  }).card;
  assert.equal(text(clipped, "tcard-truncated"), "… and 38 more lines");
  // truncated without a usable total: no invented number
  const vague = mountCard({
    kind: "tool", name: "Write", status: "done", truncated: true, lines: [{ sign: "+", text: "a" }],
  }).card;
  assert.equal(byClass(vague, "tcard-truncated"), null);
});

test("S1: an unnamed tool falls back to the generic label and an unknown sign is context", () => {
  const { card } = mountCard({ kind: "tool", status: "running", lines: [{ sign: "?", text: "x" }] });
  assert.equal(text(card, "tcard-name"), "Tool");
  assert.equal(card.getAttribute("data-tool-name"), null);
  assert.deepEqual(byClass(card, "tcard-diff").children.map((r) => r.className), ["diff-ctx"]);
});

/* ---- S2: thinking Disclosure + task hook ------------------------------- */

test("S2: a thinking part is a collapsed Disclosure holding the thinking text as text", () => {
  const { card } = mountCard(THINKING);
  assert.equal(card.className, "tcard tcard-thinking");
  assert.equal(card.getAttribute("data-part-kind"), "thinking");
  const toggle = byClass(card, "tcard-toggle");
  assert.equal(toggle.tagName, "BUTTON");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  assert.equal(text(card, "tcard-name"), "Thinking");
  const body = byClass(card, "tcard-body");
  assert.notEqual(body.getAttribute("hidden"), null);
  assert.equal(text(card, "tcard-text"), THINKING.text);
  toggle.dispatch("click");
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  assert.equal(body.getAttribute("hidden"), null);
  assert.equal(text(card, "tcard-text"), THINKING.text);
});

test("S2: task cards expose the P132-49 hook — data-part-kind=task, data-agent-id only when served", () => {
  const withId = mountCard({
    kind: "tool", name: "Task", summary: "explora el repo", status: "running", agent_id: "a1b2c3f",
  }).card;
  assert.equal(withId.getAttribute("data-part-kind"), "task");
  assert.equal(withId.getAttribute("data-agent-id"), "a1b2c3f");
  assert.equal(withId.getAttribute("data-tool-name"), "Task");
  assert.equal(text(withId, "tcard-name"), "Subagent");
  assert.equal(text(withId, "tcard-summary"), "explora el repo");

  const bare = mountCard({ kind: "tool", name: "Agent", summary: "x", status: "done" }).card;
  assert.equal(bare.getAttribute("data-part-kind"), "task");
  assert.equal(bare.getAttribute("data-agent-id"), null);

  const tool = mountCard(EDIT).card;
  assert.equal(tool.getAttribute("data-agent-id"), null, "an ordinary tool never wears an agent id");

  // A server that ever serves kind:"task" gets the same hook.
  assert.equal(mountCard({ kind: "task", name: "Task", text: "x" }).card.getAttribute("data-part-kind"), "task");
});

test("S2: inherited object keys are ordinary tool names, never tasks (verifier regression)", () => {
  // A plain-object lookup table must not let Object.prototype members through.
  for (const name of ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf", "Tasker", "task-2", ""]) {
    assert.equal(ToolCards.isTaskPart({ kind: "tool", name }), false, JSON.stringify(name));
    const { card } = mountCard({ kind: "tool", name, summary: "x", status: "done" });
    assert.equal(card.getAttribute("data-part-kind"), "tool", JSON.stringify(name));
    assert.equal(card.getAttribute("data-agent-id"), null);
    assert.equal(text(card, "tcard-name"), name || "Tool", JSON.stringify(name));
  }
  for (const name of ["Task", "Agent", " task ", "AGENT"]) {
    assert.equal(ToolCards.isTaskPart({ kind: "tool", name }), true, JSON.stringify(name));
  }
});

test("S2: one container holds every card in part order and skips text parts", () => {
  const { cards } = mount([{ kind: "text", text: "a" }, THINKING, EDIT, { kind: "text", text: "b" }]);
  assert.deepEqual(cards.children.map((c) => c.getAttribute("data-part-kind")), ["thinking", "tool"]);
  assert.notEqual(byClass(cards, "tcard-toggle"), byClass(cards.children[1], "tcard-toggle"), "each card owns its toggle");
  const ids = cards.children.map((c) => byClass(c, "tcard-body").id);
  assert.equal(new Set(ids).size, ids.length, "aria-controls ids are unique per card");
});

/* ---- security ----------------------------------------------------------- */

test("security: part strings are data — HTML-looking input round-trips as text and creates no element", () => {
  const hostile = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
  const { cards } = mount([
    { kind: "tool", name: hostile, path: hostile, status: "done", added: 1, removed: 0, lines: [{ sign: "+", text: hostile }] },
    { kind: "thinking", text: hostile },
  ]);
  const parts = cards.children;
  assert.equal(text(parts[0], "tcard-name"), hostile);
  assert.equal(text(parts[0], "tcard-summary"), hostile);
  assert.equal(text(parts[0], "diff-add"), "+" + hostile);
  assert.equal(text(parts[1], "tcard-text"), hostile);
  for (const node of elements(cards)) {
    assert.ok(["DIV", "SPAN", "BUTTON"].includes(node.tagName), `only plain containers, got ${node.tagName}`);
    for (const name of Object.keys(node.attrs)) {
      assert.ok(/^(class|id|type|aria-expanded|aria-controls|data-part-kind|data-tool-name|data-status|data-agent-id|hidden)$/.test(name), `unexpected attribute ${name}`);
    }
  }
});

test("security: no card node carries data-sent-idx and the module never touches an HTML sink", () => {
  const { cards } = mount([EDIT, THINKING, { kind: "tool", name: "Task", agent_id: "a1", status: "running" }]);
  for (const node of elements(cards)) assert.equal(node.getAttribute("data-sent-idx"), null);
  assert.equal(cards.getAttribute("data-sent-idx"), null);
  const src = read("toolcards.js");
  assert.ok(!/innerHTML/.test(src), "no innerHTML");
  assert.ok(!/outerHTML|insertAdjacentHTML|document\.write/.test(src), "no other HTML sink");
  assert.ok(!/data-sent-idx/.test(src), "a card never receives a karaoke anchor");
  assert.ok(!/\bfetch\s*\(/.test(src), "cards never talk to the network");
});

/* ---- S3: karaoke / readableReplay invariance ---------------------------- */

const TURNS_TEXT = "Respuesta renderizada del turno con tarjetas hermanas.";

function historyRow(doc, withCards, expanded) {
  const hturn = doc.createElement("div");
  hturn.className = "hturn assistant has-rendered";
  const role = doc.createElement("span");
  role.className = "ht-role";
  role.textContent = "agente";
  const htText = doc.createElement("span");
  htText.className = "ht-text";
  htText.textContent = TURNS_TEXT;
  hturn.appendChild(role);
  hturn.appendChild(htText);
  if (withCards) {
    const cards = ToolCards.renderCards([THINKING, EDIT, { kind: "text", text: TURNS_TEXT }], { document: doc, t });
    if (expanded) for (const toggle of elements(cards)) if (toggle.classList.contains("tcard-toggle")) toggle.dispatch("click");
    hturn.appendChild(cards);
  }
  const rc = doc.createElement("div");
  rc.className = "reader-content";
  const p = doc.createElement("p");
  const sent = doc.createElement("span");
  sent.className = "tts-sent";
  sent.setAttribute("data-sent-idx", "0");
  sent.textContent = TURNS_TEXT;
  p.appendChild(sent);
  rc.appendChild(p);
  hturn.appendChild(rc);
  return { hturn, rc };
}

test("S3: readableReplay is byte-identical with cards mounted (over .reader-content and over the whole .hturn)", () => {
  const doc = fakeDocument();
  const reader = Reader.createReader({ fetch: () => Promise.resolve(), paneOf: () => null });
  const snap = (replay) => JSON.stringify([
    replay.rawText,
    replay.sentences,
    replay.sources.map((origin) => (origin ? [origin.node.nodeValue, origin.off] : null)),
  ]);
  const base = historyRow(doc, false, false);

  // The comparison really read sentences (guards against all-empty equality).
  const whole = reader.readableReplay(base.rc, 0);
  assert.equal(whole.rawText, TURNS_TEXT);
  assert.equal(whole.sentences.length, 1);
  assert.equal(whole.sentences[0].raw[1], TURNS_TEXT.length);

  for (const expanded of [false, true]) {
    const current = historyRow(doc, true, expanded);
    assert.equal(snap(reader.readableReplay(current.rc, 0)), snap(whole), `.reader-content, idx 0, expanded=${expanded}`);
    assert.equal(snap(reader.readableReplay(current.rc)), snap(reader.readableReplay(base.rc)), `whole turn, expanded=${expanded}`);
    assert.deepEqual(
      current.hturn.children.map((c) => c.className),
      ["ht-role", "ht-text", "hturn-cards", "reader-content"],
      "the cards are a sibling BEFORE the reader surface",
    );
  }

  // Collapsed cards are invisible even to a replay of the whole row.
  const collapsed = historyRow(doc, true, false);
  assert.equal(snap(reader.readableReplay(collapsed.hturn, 0)), snap(reader.readableReplay(base.hturn, 0)));
  assert.equal(snap(reader.readableReplay(collapsed.hturn)), snap(reader.readableReplay(base.hturn)));
});

/* ---- wiring pins -------------------------------------------------------- */

test("wiring: /toolcards.js is registered in the page, the offline shell, the harness list and the stamp table", () => {
  const html = read("index.html");
  assert.ok(html.includes('<script src="/toolcards.js"></script>'), "index.html loads the module");
  assert.ok(html.indexOf('src="/toolcards.js"') < html.indexOf('src="/cockpit.js"'), "loads before its consumer cockpit.js");
  assert.ok(html.indexOf('src="/toolcards.js"') < html.indexOf('src="/attachments.js"'), "loads before /attachments.js");
  // attachments.test.js pins attachments.js immediately before app.js.
  assert.match(html, /<script src="\/attachments\.js"><\/script>\s*<script src="\/app\.js">/);
  assert.ok(read("sw.js").includes('"/toolcards.js"'), "sw.js SHELL_ASSETS precaches it");
  const pwa = fs.readFileSync(path.join(__dirname, "../browser/pwa_static.py"), "utf8");
  assert.ok(pwa.includes('"toolcards.js"'), "the browser harness serves it");
  const server = fs.readFileSync(path.join(STATIC, "../server.py"), "utf8");
  assert.ok(server.includes('(\'src="/toolcards.js"\', \'src="/toolcards.js?v={v}"\'),'), "server.py stamps it (L55)");
  const cockpit = read("cockpit.js");
  assert.ok(cockpit.includes("ToolCards.renderCards(turn.parts"), "buildHistoryTurn mounts the turn's parts");
});

test("wiring: cockpit.js mounts the cards without touching the find surface or the reader surface", () => {
  const cockpit = read("cockpit.js");
  const build = cockpit.slice(cockpit.indexOf("function buildHistoryTurn(turn) {"), cockpit.indexOf("function hardenHistoryCard("));
  assert.ok(build.includes("textEl.textContent = rawText;"), "the raw text span is still built first");
  assert.ok(build.indexOf("el.appendChild(textEl);") < build.indexOf("ToolCards.renderCards("), "cards follow .ht-text");
  assert.ok(!/reader-content/.test(build), "buildHistoryTurn never mounts into .reader-content");
  const html = read("index.html");
  assert.ok(html.includes("#conversation .turn.has-rendered > span:not(.who) { display: none; }"), "direct-child rule untouched");
});

test("i18n: both locales carry the same toolcards.* keys", () => {
  const es = require(path.join(STATIC, "i18n/es.js"));
  const en = require(path.join(STATIC, "i18n/en.js"));
  for (const key of I18N_KEYS) {
    assert.equal(typeof es[key], "string", `es ${key}`);
    assert.equal(typeof en[key], "string", `en ${key}`);
  }
  assert.ok(en["toolcards.more_lines"].includes("{n}") && es["toolcards.more_lines"].includes("{n}"));
});

test("CSS: card rules live under #history-turns only, keep the 44px floor and add no var(--panel-2)", () => {
  const html = read("index.html");
  assert.ok(/#history-turns \.tcard-toggle \{[^}]*min-height:\s*44px/.test(html), "the toggle is a >= 44px target");
  assert.ok(/#history-turns \.tcard-body\[hidden\] \{ display: none; \}/.test(html), "a collapsed body renders nothing");
  assert.equal((html.match(/var\(--panel-2\b[^)]*\)/g) || []).length, 9, "static-css-pins owns exactly 9 usages");
  // Every selector mentioning a card class is scoped to #history-turns: nothing
  // leaks into the glance, the conversation or the call drawer.
  const selectors = [...html.matchAll(/([^{}\n]+)\{/g)].map((m) => m[1].trim()).filter((s) => /\.(tcard[\w-]*|hturn-cards)\b/.test(s));
  assert.ok(selectors.length >= 8, "the card stylesheet exists");
  for (const selector of selectors) {
    for (const part of selector.split(",")) {
      assert.match(part, /#history-turns /, `unscoped card selector: ${part.trim()}`);
    }
  }
});
