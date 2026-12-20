/* WalkyUI (P132-03): the pure helpers of static/walky.js plus the
 * structural wiring pins.
 *
 * LIMITS, stated plainly: the sheet itself needs a real DOM and a live
 * fetch seam — it is EXECUTED in tests/browser/test_walky_ui.py. Here
 * the pure decisions run (who may cancel, who may drop, what the badge
 * counts, how a state reads, how the outcome speaks) and the shipped
 * sources are read as text to pin the wiring shape, exactly like
 * pending-wiring.test.js.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const Walky = require("../../src/herdr_brain/static/walky.js");

const PANE = "w1:p2";

function msg(over) {
  return Object.assign({
    id: "bm_1", from_kind: "agent", from_key: "w1:p9", from_address: "w1:p9#tok",
    from_harness: "claude", from_label: "claude@repo", from_device: null,
    to_pane: PANE, to_token: "tok", body: "hi", state: "typed",
    created: 1000, updated: 1000, hops: 0, parent_id: null, read: false, reason: "",
  }, over);
}

const T = (key, vars) => key + (vars ? JSON.stringify(vars) : "");

test("the badge counts held + queued messages addressed to the pane", () => {
  const rows = [
    msg({ id: "a", state: "held" }),
    msg({ id: "b", state: "queued" }),
    msg({ id: "c", state: "typed" }),
    msg({ id: "d", state: "waiting_in_inbox" }),
    msg({ id: "e", state: "canceled" }),
    // sent BY this pane's agent to another pane: not pending toward this pane
    msg({ id: "f", state: "held", from_key: PANE, to_pane: "w1:p7" }),
  ];
  assert.equal(Walky.pendingCount(rows, PANE), 2);
  assert.equal(Walky.pendingCount([], PANE), 0);
  assert.equal(Walky.pendingCount(null, PANE), 0);
});

test("Cancelar is offered only on an operator-owned held or queued message", () => {
  assert.equal(Walky.canCancel(msg({ from_kind: "operator", state: "held" })), true);
  assert.equal(Walky.canCancel(msg({ from_kind: "operator", state: "queued" })), true);
  assert.equal(Walky.canCancel(msg({ from_kind: "operator", state: "typed" })), false);
  assert.equal(Walky.canCancel(msg({ from_kind: "agent", state: "held" })), false);
});

test("Descartar is offered on any held message that targets the pane", () => {
  assert.equal(Walky.canDrop(msg({ state: "held" }), PANE), true);
  assert.equal(Walky.canDrop(msg({ from_kind: "operator", state: "held" }), PANE), true);
  assert.equal(Walky.canDrop(msg({ state: "queued" }), PANE), false);
  assert.equal(Walky.canDrop(msg({ state: "held", to_pane: "w1:p7" }), PANE), false);
});

test("the list is newest first whatever order the server answered in", () => {
  const rows = [msg({ id: "old", created: 10 }), msg({ id: "new", created: 30 }), msg({ id: "mid", created: 20 })];
  assert.deepEqual(Walky.sortNewestFirst(rows).map((m) => m.id), ["new", "mid", "old"]);
  assert.deepEqual(rows.map((m) => m.id), ["old", "new", "mid"], "input is not mutated");
});

test("every ledger state reads as a word, with a fallback for an unknown one", () => {
  for (const s of ["typed", "queued", "held", "waiting_in_inbox", "refused", "uncertain", "canceled"]) {
    assert.equal(Walky.stateKey(s), "walky.state_" + s);
  }
  assert.equal(Walky.stateKey("mystery"), "walky.state_unknown");
  assert.equal(Walky.stateKey(undefined), "walky.state_unknown");
});

test("relative time speaks minutes, hours and days from the server clock", () => {
  assert.equal(Walky.relativeTime(1000, 1010, T), "walky.ago_now");
  assert.equal(Walky.relativeTime(1000, 1000 + 5 * 60, T), 'walky.ago_min{"n":5}');
  assert.equal(Walky.relativeTime(1000, 1000 + 3 * 3600, T), 'walky.ago_h{"n":3}');
  assert.equal(Walky.relativeTime(1000, 1000 + 2 * 86400, T), 'walky.ago_d{"n":2}');
  assert.equal(Walky.relativeTime(1000, 900, T), "walky.ago_now", "a skewed future stamp never goes negative");
  assert.equal(Walky.relativeTime(null, 900, T), "");
});

test("the outcome line is honest about every state /msg/send can answer", () => {
  assert.equal(Walky.outcomeLine({ state: "typed" }, T), "msg.delivered");
  assert.equal(Walky.outcomeLine({ state: "queued" }, T), "msg.queued");
  assert.equal(Walky.outcomeLine({ state: "held" }, T), "msg.held");
  assert.equal(Walky.outcomeLine({ state: "waiting_in_inbox" }, T), "msg.inbox");
  assert.equal(Walky.outcomeLine({ state: "refused", reason: "nope" }, T), 'msg.refused{"reason":"nope"}');
  assert.equal(Walky.outcomeLine({ state: "weird" }, T), 'msg.generic{"state":"weird"}');
  assert.equal(Walky.outcomeLine({}, T), 'msg.generic{"state":"msg.state_fallback"}');
});

test("the reason is truncated for display, never mutated", () => {
  const long = "x".repeat(300);
  const cut = Walky.truncateReason(long);
  assert.ok(cut.length <= 121 && cut.endsWith("…"));
  assert.equal(Walky.truncateReason("short"), "short");
  assert.equal(Walky.truncateReason(null), "");
});

test("the walky address pins pane and session", () => {
  assert.equal(Walky.buildAddress({ pane: "w1:p2", session: "ses_x" }), "w1:p2#ses_x");
  assert.equal(Walky.buildAddress(null), null);
});

test("direction: operator sends and the pane's own sends read as outgoing", () => {
  assert.equal(Walky.directionOf(msg({ from_kind: "operator" }), PANE), "operator");
  assert.equal(Walky.directionOf(msg({ from_key: PANE, to_pane: "w1:p7" }), PANE), "out");
  assert.equal(Walky.directionOf(msg(), PANE), "in");
});

test("a hold-exit patch survives a read issued before it, until the server moves on", () => {
  const patches = { a: { state: "canceled", reason: "" }, b: { state: "waiting_in_inbox", reason: "dropped" } };
  const rows = [
    msg({ id: "a", state: "held" }),       // stale read: still held -> patched
    msg({ id: "b", state: "queued" }),     // stale read: still pending -> patched
    msg({ id: "c", state: "held" }),       // no patch -> untouched
  ];
  const out = Walky.applyPatches(rows, patches);
  assert.deepEqual(out.map((m) => m.state), ["canceled", "waiting_in_inbox", "held"]);
  assert.equal(out[1].reason, "dropped");
  assert.equal(rows[0].state, "held", "input rows are not mutated");

  // the server has since typed message a: its newer truth wins over the patch
  const moved = Walky.applyPatches([msg({ id: "a", state: "typed" })], patches);
  assert.equal(moved[0].state, "typed");
  assert.deepEqual(Walky.applyPatches(null, patches), []);
  assert.deepEqual(Walky.applyPatches([msg({ id: "x" })], null).map((m) => m.id), ["x"]);
});

test("a refused outcome with no reason, or a known state, never reads as plain success", () => {
  assert.equal(Walky.outcomeLine({ state: "refused" }, T), 'msg.generic{"state":"walky.state_refused"}');
  assert.equal(Walky.outcomeLine({ state: "canceled" }, T), 'msg.generic{"state":"walky.state_canceled"}');
});

test("the badge never counts a pending message when no pane is viewed", () => {
  assert.equal(Walky.pendingCount([msg({ state: "held" })], null), 0);
  assert.equal(Walky.canDrop(msg({ state: "held" }), null), false);
});

test("walky.js guards every async answer with the pane epoch", () => {
  const src = read("walky.js");
  assert.ok(src.includes("ticket.epoch === epoch"), "reads compare the epoch");
  assert.ok((src.match(/issued !== epoch/g) || []).length >= 4, "writes compare the epoch");
});

/* ---- wiring pins (sources read as text) ------------------------------- */

test("walky.js builds untrusted text with textContent only", () => {
  const src = read("walky.js");
  assert.ok(!/\binnerHTML\b/.test(src), "no innerHTML anywhere in walky.js");
  assert.ok(!/\binsertAdjacentHTML\b|\bdocument\.write\b|\beval\(/.test(src));
  assert.ok(src.includes("textContent"));
});

test("walky.js never reads the consuming inbox", () => {
  const src = read("walky.js");
  assert.ok(!src.includes("/msg/inbox"), "the operator window is the non-mutating /msg/pane");
  assert.ok(src.includes("/msg/pane?pane_id="));
  assert.ok(src.includes("/msg/send") && src.includes("/msg/cancel") && src.includes("/msg/drop"));
});

test("the dead #pane-msg* cockpit code is gone from app.js and the page", () => {
  assert.equal(read("app.js").split("pane-msg").length - 1, 0);
  assert.equal(read("index.html").split("pane-msg").length - 1, 0);
  assert.ok(!read("app.js").includes("closeMsgComposer"));
});

test("index.html loads walky.js BEFORE app.js and ships the sheet DOM", () => {
  const html = read("index.html");
  const walky = html.indexOf('<script src="/walky.js"></script>');
  const app = html.indexOf('<script src="/app.js"></script>');
  assert.ok(walky !== -1 && app !== -1 && walky < app);
  for (const id of ["walky-btn", "walky-badge", "walky-sheet", "walky-backdrop",
                    "walky-close", "walky-list", "walky-strip", "walky-form",
                    "walky-input", "walky-send"]) {
    assert.ok(html.includes('id="' + id + '"'), id);
  }
});

test("sw.js precaches /walky.js", () => {
  assert.ok(/"\/walky\.js"/.test(read("sw.js")));
});

test("es and en carry the same walky.* keys", () => {
  const keys = (file) =>
    [...read(file).matchAll(/"(walky\.[a-z_.]+)"\s*:/g)].map((m) => m[1]).sort();
  const es = keys("i18n/es.js");
  const en = keys("i18n/en.js");
  assert.ok(es.length > 10, "walky.* keys exist");
  assert.deepEqual(es, en);
});
