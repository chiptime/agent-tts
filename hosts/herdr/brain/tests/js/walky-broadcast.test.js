/* WalkyUI Broadcast (P132-05): pure helpers for GET /msg/who target
 * discovery, count-confirmation summaries, and structural wiring pins.
 *
 * Full DOM/focus/layout/network behavior is executed in
 * tests/browser/test_walky_broadcast_ui.py.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const Walky = require("../../src/herdr_brain/static/walky.js");

const T = (key, vars) => key + (vars ? JSON.stringify(vars) : "");

function whoRow(over) {
  return Object.assign({
    address: "w1:p1#tok1",
    pane_id: "w1:p1",
    harness: "claude",
    status: "working",
    label: "claude@local",
    you: false,
  }, over);
}

test("parseWho separates reachable local/remote rows from unreachable rows", () => {
  const rows = [
    whoRow({ address: "w1:p1#s1", pane_id: "w1:p1", label: "local-1" }),
    whoRow({ address: "peer1/w2:p1#s2", pane_id: "w2:p1", label: "peer1-1" }),
    whoRow({ address: "peer1/w2:p2#s3", pane_id: "w2:p2", label: "peer1-2" }),
    whoRow({ address: "-", pane_id: "-", status: "unreachable", label: "[peer2] unreachable" }),
    whoRow({ address: "", pane_id: "", status: "idle", label: "empty-addr" }),
    whoRow({ address: "peer3/w3:p1#s4", pane_id: "w3:p1", status: "unreachable", label: "peer3-down" }),
  ];

  const parsed = Walky.parseWho(rows);
  assert.equal(parsed.reachable.length, 3);
  assert.deepEqual(parsed.hosts, ["peer1"]);
  assert.equal(parsed.hasLocal, true);
  assert.equal(parsed.unreachable.length, 3);
  assert.deepEqual(parsed.unreachable, ["[peer2] unreachable", "empty-addr", "peer3"]);
});

test("parseWho handles empty, null, and solo-local lists honestly", () => {
  assert.deepEqual(Walky.parseWho(null), {
    reachable: [],
    hosts: [],
    hasLocal: false,
    unreachable: [],
  });
  assert.deepEqual(Walky.parseWho([]), {
    reachable: [],
    hosts: [],
    hasLocal: false,
    unreachable: [],
  });

  const solo = Walky.parseWho([
    whoRow({ address: "w1:p1#s1" }),
    whoRow({ address: "w1:p2#s2" }),
  ]);
  assert.equal(solo.reachable.length, 2);
  assert.deepEqual(solo.hosts, []);
  assert.equal(solo.hasLocal, true);
  assert.deepEqual(solo.unreachable, []);
});

test("broadcastSummary computes exact agent and machine counts per target", () => {
  const rows = [
    whoRow({ address: "w1:p1#s1" }),
    whoRow({ address: "peer1/w2:p1#s2" }),
    whoRow({ address: "peer1/w2:p2#s3" }),
    whoRow({ address: "-", status: "unreachable", label: "[peer2] unreachable" }),
  ];

  const all = Walky.broadcastSummary(rows, "all");
  assert.equal(all.agents, 3);
  assert.equal(all.machines, 2);
  assert.deepEqual(all.unreachable, ["[peer2] unreachable"]);

  const peer1 = Walky.broadcastSummary(rows, "peer1");
  assert.equal(peer1.agents, 2);
  assert.equal(peer1.machines, 1);
  assert.deepEqual(peer1.unreachable, []);

  const missing = Walky.broadcastSummary(rows, "unknown-host");
  assert.equal(missing.agents, 0);
  assert.equal(missing.machines, 0);

  const solo = Walky.broadcastSummary([whoRow({ address: "w1:p1#s1" })], "all");
  assert.equal(solo.agents, 1);
  assert.equal(solo.machines, 1);
});

test("broadcastCountQuestion uses singular/plural keys accurately", () => {
  const oneOne = Walky.broadcastCountQuestion({ agents: 1, machines: 1 }, T);
  assert.equal(
    oneOne,
    'walky.bcast_confirm_question{"agents":"walky.bcast_agent_one","machines":"walky.bcast_machine_one"}'
  );
  const threeTwo = Walky.broadcastCountQuestion({ agents: 3, machines: 2 }, T);
  assert.equal(
    threeTwo,
    'walky.bcast_confirm_question{"agents":"walky.bcast_agent_many{\\"n\\":3}","machines":"walky.bcast_machine_many{\\"n\\":2}"}'
  );
});

test("broadcastCanSend blocks empty, oversized, or zero-target drafts", () => {
  assert.equal(Walky.broadcastCanSend("hello", 3), true);
  assert.equal(Walky.broadcastCanSend("   \n ", 3), false);
  assert.equal(Walky.broadcastCanSend("a".repeat(Walky.BODY_MAX), 1), true);
  assert.equal(Walky.broadcastCanSend("a".repeat(Walky.BODY_MAX + 1), 1), false);
  assert.equal(Walky.broadcastCanSend("hello", 0), false);
});

test("index.html ships the #walky-broadcast sheet DOM and header trigger", () => {
  const html = read("index.html");
  for (const id of [
    "walky-bcast-open",
    "walky-broadcast-backdrop",
    "walky-broadcast",
    "walky-bcast-close",
    "walky-bcast-target",
    "walky-bcast-scope",
    "walky-bcast-compose",
    "walky-bcast-input",
    "walky-bcast-counter",
    "walky-bcast-next",
    "walky-bcast-confirm",
    "walky-bcast-question",
    "walky-bcast-back",
    "walky-bcast-send",
    "walky-bcast-error",
    "walky-bcast-receipts",
    "walky-bcast-new",
  ]) {
    assert.ok(html.includes('id="' + id + '"'), id);
  }
});

test("walky.js keeps textContent-only safety and never uses HTML sinks", () => {
  const src = read("walky.js");
  assert.ok(!/\binnerHTML\b/.test(src));
  assert.ok(!/\binsertAdjacentHTML\b|\bdocument\.write\b|\beval\(/.test(src));
  assert.ok(src.includes("/msg/who"));
  assert.ok(src.includes("/msg/broadcast"));
});

test("walky.bcast_* keys stay synchronized between es.js and en.js", () => {
  const keys = (file) =>
    [...read(file).matchAll(/"(walky\.bcast_[a-z_]+)"\s*:/g)].map((m) => m[1]).sort();
  const es = keys("i18n/es.js");
  const en = keys("i18n/en.js");
  assert.ok(es.length >= 20, "walky.bcast_* keys exist");
  assert.deepEqual(es, en);
});
