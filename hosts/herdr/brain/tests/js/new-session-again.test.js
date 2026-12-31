/* node --test suite for the «Otra vez» / «Again» quick row in #new-sheet
 * (P132-37, local-first).
 *
 * After a successful POST /session/new the sheet remembers the launch's
 * harness, folder and workspace in localStorage (`brain.new.again`) and
 * offers a one-tap row that re-POSTs the SAME parameters with a FRESH
 * request_id. The pure decisions (record shape, the honest "no longer
 * offered" verdict, the fresh id) live in app.js's marked pure block and
 * are evaluated here exactly like new-session.test.js does; the DOM
 * wiring is pinned by shape.
 *
 * S7 is the load-bearing pin: the launch retry hold (PN-17 S1) REUSES a
 * request_id when the five launch inputs match — and «Again»'s saved
 * inputs match by construction. Riding that hold would replay the
 * server's cached response (no new tab). «Again» therefore never reads
 * or writes the hold: every tap mints through mintRequestId directly. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const htmlSrc = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

const START = "/* @new-session-pure-start */";
const END = "/* @new-session-pure-end */";

function loadModel() {
  const start = appSrc.indexOf(START);
  const end = appSrc.indexOf(END);
  assert.notEqual(start, -1, "app.js must mark the pure model block");
  assert.notEqual(end, -1, "app.js must close the pure model block");
  const block = appSrc.slice(start + START.length, end);
  return new Function(block + "\nreturn newSessionModel();")();
}

const model = loadModel();
const HOST = "127.0.0.1:8741";
const AGAIN_KEY = "brain.new.again";

/* A uuidFn that yields a different id per call, like crypto.randomUUID. */
function counterUuid() {
  let n = 0;
  return () => "uuid-" + (++n);
}

const ROOTS = [{ path: "/srv/work", label: "Work" }, { path: "/srv/code/agent-tts", label: "" }];
const SPACES = [
  { workspace_id: "ws-1", label: "Main", cwd: "/srv/work", inside_roots: true },
  { workspace_id: "ws-2", label: "Side", cwd: "/srv/code/agent-tts", inside_roots: true },
];
const HARNESSES = ["claude", "opencode", "codex"];

function offer(harnesses, roots, recents, favourites, spaces) {
  return {
    harnesses: harnesses === undefined ? HARNESSES : harnesses,
    sections: model.folderSections(
      roots === undefined ? ROOTS : roots,
      recents || [],
      favourites || [],
    ),
    spaces: model.spaceRows(spaces === undefined ? SPACES : spaces),
  };
}

/* ---- S5: the record — what is remembered, and what never is ---- */

test("S5: againRecord keeps harness, cwd, workspace and a label — never task, title or a token", () => {
  const rec = model.againRecord(
    { harness: "claude", cwd: "/srv/code/agent-tts", workspace_id: "ws-2", title: "secret title", task: "rm -rf" },
    { host: HOST, label: "agent-tts" },
  );
  assert.deepEqual(rec, {
    v: 1, host: HOST, harness: "claude", cwd: "/srv/code/agent-tts", workspace_id: "ws-2", label: "agent-tts",
  });
  assert.equal("task" in rec, false);
  assert.equal("title" in rec, false);
});

test("S5: the label falls back to the folder basename; a missing harness or cwd yields no record", () => {
  const rec = model.againRecord({ harness: "opencode", cwd: "/srv/work/proj" }, { host: HOST });
  assert.equal(rec.label, "proj");
  assert.equal(rec.workspace_id, "");
  assert.equal(model.againRecord({ harness: "", cwd: "/srv/work" }, { host: HOST }), null);
  assert.equal(model.againRecord({ harness: "claude", cwd: "" }, { host: HOST }), null);
  assert.equal(model.againRecord(null, { host: HOST }), null);
});

test("S5: parseAgainRecord round-trips, drops unknown keys, and refuses junk", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/work" }, { host: HOST });
  assert.deepEqual(model.parseAgainRecord(JSON.stringify(rec), HOST), rec);
  /* An extra key planted in storage (a stale token, a task) never survives a read. */
  const planted = JSON.stringify(Object.assign({}, rec, { token: "tok-1", task: "x" }));
  const parsed = model.parseAgainRecord(planted, HOST);
  assert.equal("token" in parsed, false);
  assert.equal("task" in parsed, false);
  for (const junk of ["", "null", "[]", "{", "42", '"str"', "{}", '{"v":1,"host":"h","harness":"","cwd":""}']) {
    assert.equal(model.parseAgainRecord(junk, HOST), null, `junk must read as nothing: ${junk}`);
  }
});

test("S5: a record from another host reads as nothing (brain.new.again is keyed by origin/host)", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/work" }, { host: "other.example:8443" });
  assert.equal(model.parseAgainRecord(JSON.stringify(rec), HOST), null);
  assert.equal(model.parseAgainRecord(null, HOST), null);
});

/* ---- S6: the honest verdict against the live offer ---- */

test("S6: an offered harness and folder are offered again", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/work" }, { host: HOST });
  assert.deepEqual(model.againOffered(rec, offer()), { offered: true, reason: "" });
});

test("S6: a harness the server no longer lists is refused with reason harness", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/work" }, { host: HOST });
  assert.deepEqual(model.againOffered(rec, offer(["opencode"])), { offered: false, reason: "harness" });
  assert.deepEqual(model.againOffered(rec, offer([])), { offered: false, reason: "harness" });
});

test("S6: a folder gone from roots, recents, favourites and spaces is refused with reason cwd", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/gone" }, { host: HOST });
  assert.deepEqual(model.againOffered(rec, offer()), { offered: false, reason: "cwd" });
  /* Still offered through any of the four lists — the same rule the sheet's
   * own cwd selection rides (isCwdStillOffered). */
  assert.equal(model.againOffered(rec, offer(HARNESSES, [{ path: "/srv/gone", label: "" }])).offered, true);
  assert.equal(model.againOffered(rec, offer(HARNESSES, ROOTS, [{ cwd: "/srv/gone" }])).offered, true);
  assert.equal(model.againOffered(rec, offer(HARNESSES, ROOTS, [], ["/srv/gone/"])).offered, true, "trailing slash tolerated");
  assert.equal(model.againOffered(
    rec, offer(HARNESSES, ROOTS, [], [], [{ workspace_id: "ws-9", label: "x", cwd: "/srv/gone", inside_roots: true }]),
  ).offered, true);
});

test("S6: a saved workspace that vanished is refused even when the folder is still a root", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/work", workspace_id: "ws-2" }, { host: HOST });
  assert.equal(model.againOffered(rec, offer()).offered, true, "ws-2 is still listed");
  const moved = model.spaceRows([{ workspace_id: "ws-2", label: "Side", cwd: "/elsewhere", inside_roots: true }]);
  assert.deepEqual(
    model.againOffered(rec, { harnesses: HARNESSES, sections: model.folderSections(ROOTS, [], []), spaces: moved }),
    { offered: false, reason: "cwd" },
    "the space moved off the saved folder: not the same launch",
  );
});

test("S6: with no offer to check against (the roots read failed) nothing is offered", () => {
  const rec = model.againRecord({ harness: "claude", cwd: "/srv/work" }, { host: HOST });
  assert.deepEqual(model.againOffered(rec, null), { offered: false, reason: "unverified" });
  assert.deepEqual(model.againOffered(rec, { harnesses: undefined }), { offered: false, reason: "unverified" });
  assert.deepEqual(model.againOffered(null, offer()), { offered: false, reason: "unverified" });
});

/* ---- S7: a fresh request id per tap, never the retry hold ---- */

test("S7: launchRequestId reuses the held id for the same form (the retry receipt — characterized)", () => {
  const form = { harness: "claude", cwd: "/srv/work", workspace_id: "", title: "", task: "" };
  const first = model.launchRequestId(null, form, counterUuid(), 1, 0.5);
  const again = model.launchRequestId(first.retry, form, counterUuid(), 2, 0.5);
  assert.equal(first.reused, false);
  assert.equal(again.reused, true);
  assert.equal(again.request_id, first.request_id, "a retried launch rides the SAME id");
});

test("S7: againRequestId takes no hold and mints a distinct id on every tap", () => {
  const uuid = counterUuid();
  const a = model.againRequestId(uuid, 1, 0.5);
  const b = model.againRequestId(uuid, 1, 0.5);
  assert.notEqual(a.request_id, b.request_id, "each tap is a new explicit launch");
  assert.equal(model.againRequestId.length, 3, "no retry-hold parameter exists to pass");
  assert.equal("retry" in a, false, "Again never carries a retry hold");
  assert.equal("reused" in a, false);
});

test("S7: an Again id never equals the launch hold's id for the same saved inputs", () => {
  const form = { harness: "claude", cwd: "/srv/work", workspace_id: "", title: "", task: "" };
  const uuid = counterUuid();
  const held = model.launchRequestId(null, form, uuid, 1, 0.5);
  const retried = model.launchRequestId(held.retry, form, uuid, 2, 0.5);
  const again = model.againRequestId(uuid, 1, 0.5);
  assert.equal(retried.request_id, held.request_id);
  assert.notEqual(again.request_id, held.request_id);
});

test("S7: without crypto.randomUUID the id takes the ns-<time>-<rand> fallback and still differs per tap", () => {
  const a = model.againRequestId(null, 1000, 0.123456789);
  const b = model.againRequestId(null, 1000, 0.987654321);
  assert.match(a.request_id, /^ns-[0-9a-z]+-[0-9a-z]+$/);
  assert.notEqual(a.request_id, b.request_id);
});

/* ---- S5: the exact wire body ---- */

test("S5: againBody posts the saved parameters with title and task null and the fresh id", () => {
  const rec = model.parseAgainRecord(JSON.stringify(
    model.againRecord({ harness: "claude", cwd: "/srv/code/agent-tts", workspace_id: "ws-2" }, { host: HOST }),
  ), HOST);
  assert.deepEqual(model.againBody(rec, "fresh-1"), {
    harness: "claude", cwd: "/srv/code/agent-tts", workspace_id: "ws-2", title: null, task: null, request_id: "fresh-1",
  });
  const plain = model.parseAgainRecord(JSON.stringify(
    model.againRecord({ harness: "claude", cwd: "/srv/work" }, { host: HOST }),
  ), HOST);
  assert.deepEqual(model.againBody(plain, "fresh-2"), {
    harness: "claude", cwd: "/srv/work", workspace_id: null, title: null, task: null, request_id: "fresh-2",
  });
});

/* ---- wiring, pinned by shape ---- */

function functionSource(name) {
  const at = appSrc.indexOf("function " + name + "(");
  assert.notEqual(at, -1, `app.js must define ${name}`);
  const end = appSrc.indexOf("\n  }\n", at);
  return appSrc.slice(at, end);
}

test("wiring: the record lives under brain.new.again and every storage touch is guarded", () => {
  assert.ok(appSrc.includes('"' + AGAIN_KEY + '"'), "the documented storage key");
  const read = functionSource("loadAgainRecord");
  const write = functionSource("saveAgainRecord");
  assert.match(read, /localStorage\.getItem/);
  assert.match(write, /localStorage\.setItem/);
  assert.match(read, /try\s*{/);
  assert.match(read, /catch/);
  assert.match(write, /try\s*{/);
  assert.match(write, /catch/, "a full or blocked storage never fails a launch");
});

test("wiring: launchAgain posts /session/new through withDeviceAuth and never touches the retry hold", () => {
  const src = functionSource("launchAgain");
  assert.match(src, /fetch\("\/session\/new", withDeviceAuth\(/);
  assert.match(src, /nsModel\.againRequestId\(/);
  assert.match(src, /nsModel\.againBody\(/);
  assert.doesNotMatch(src, /newLaunchRetry/, "S7: the retry-receipt hold is not Again's");
  assert.doesNotMatch(src, /launchRequestId\(/, "S7: never the reuse-by-form path");
});

test("wiring: a successful launch remembers the parameters", () => {
  assert.match(functionSource("launchNewSession"), /saveAgainRecord\(/);
});

test("wiring: the sheet carries the row mount above the harness picker and a 44px tap target", () => {
  const mountAt = htmlSrc.indexOf('id="new-again"');
  const harnessAt = htmlSrc.indexOf('id="new-harness"');
  assert.notEqual(mountAt, -1, "index.html mounts #new-again");
  assert.ok(mountAt < harnessAt, "the row sits at the top of the sheet");
  assert.match(htmlSrc, /\.ns-again\s*\{[^}]*min-height:\s*44px/);
  assert.match(htmlSrc, /\.ns-again\[disabled\]/);
});

test("wiring: es and en carry the Again copy in sync", () => {
  const keys = ["newsession.again", "newsession.again_unoffered_harness",
    "newsession.again_unoffered_cwd", "newsession.again_unverified"];
  for (const key of keys) {
    assert.ok(esDict[key], `es defines ${key}`);
    assert.ok(enDict[key], `en defines ${key}`);
  }
  assert.equal(esDict["newsession.again"], "Otra vez");
  assert.equal(enDict["newsession.again"], "Again");
});

test("wiring: the CSS pin holds — no new var(--panel-2…) in index.html", () => {
  const usages = htmlSrc.match(/var\(--panel-2\b[^)]*\)/g) || [];
  assert.strictEqual(usages.length, 9);
});
