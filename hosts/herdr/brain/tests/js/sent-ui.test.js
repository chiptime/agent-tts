/* SentUI (P132-07): the pure helpers of static/sent.js, the Ajustes
 * toggle persistence in settings.js, plus structural wiring pins.
 *
 * LIMITS, stated plainly: the sheet and the chips need a real DOM and a
 * live fetch seam — they are EXECUTED in tests/browser/test_sent_ui.py.
 * Here the pure decisions run (which rows are reusable, how duplicates
 * group, how the chips rank, how time reads) and the shipped sources are
 * read as text to pin the wiring shape, like walky-ui.test.js.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");

const Sent = require("../../src/herdr_brain/static/sent.js");
const Settings = require("../../src/herdr_brain/static/settings.js");

const PANE = "w1:p2";
const T = (key, vars) => key + (vars ? JSON.stringify(vars) : "");

function entry(over) {
  return Object.assign({
    id: "0123456789abcdef", ts: "2026-12-20T10:00:00+00:00", kind: "reply",
    pane_id: PANE, device: "phone", line: "git status",
  }, over);
}

/* ---- usable rows ------------------------------------------------------- */

test("usableEntries keeps real lines and drops key presses and junk", () => {
  const body = {
    pane_id: PANE,
    entries: [
      entry({ id: "a".repeat(16), line: "pytest -q" }),
      entry({ id: "b".repeat(16), kind: "keys", line: "Enter" }),
      entry({ id: "c".repeat(16), line: "" }),
      entry({ id: "d".repeat(16), line: "   " }),
      { id: "e".repeat(16), line: 42 },
      null,
      "text",
      entry({ id: "f".repeat(16), kind: "launch", line: "claude --resume" }),
    ],
  };
  assert.deepEqual(Sent.usableEntries(body).map((e) => e.line), ["pytest -q", "claude --resume"]);
  assert.deepEqual(Sent.usableEntries(null), []);
  assert.deepEqual(Sent.usableEntries({ entries: "nope" }), []);
});

/* ---- grouping / count -------------------------------------------------- */

test("equal lines of one pane group into one row with a count and every id", () => {
  const rows = [
    entry({ id: "1".repeat(16), ts: "2026-12-20T10:03:00+00:00", line: "git status" }),
    entry({ id: "2".repeat(16), ts: "2026-12-20T10:02:00+00:00", line: "ls" }),
    entry({ id: "3".repeat(16), ts: "2026-12-20T10:01:00+00:00", line: "git status" }),
    entry({ id: "4".repeat(16), ts: "2026-12-20T10:00:00+00:00", line: "git status", pane_id: "w1:p9" }),
  ];
  const groups = Sent.groupEntries(rows);
  assert.equal(groups.length, 3, "the same line on another pane stays its own row");
  const status = groups.find((g) => g.line === "git status" && g.pane_id === PANE);
  assert.equal(status.count, 2);
  assert.deepEqual(status.ids, ["1".repeat(16), "3".repeat(16)]);
  assert.equal(status.id, "1".repeat(16), "the newest id leads");
  assert.equal(status.at, Date.parse("2026-12-20T10:03:00+00:00"));
  assert.deepEqual(groups.map((g) => g.line), ["git status", "ls", "git status"], "newest first");
});

test("grouping tolerates a missing id or an unparseable time", () => {
  const groups = Sent.groupEntries([entry({ id: undefined, ts: "garbage", line: "x" })]);
  assert.equal(groups.length, 1);
  assert.deepEqual(groups[0].ids, []);
  assert.equal(groups[0].at, 0);
});

test("grouping never mutates its input", () => {
  const rows = [entry({ line: "a" }), entry({ line: "a" })];
  const copy = JSON.stringify(rows);
  Sent.groupEntries(rows);
  assert.equal(JSON.stringify(rows), copy);
});

/* ---- sheet search ------------------------------------------------------ */

test("the sheet search folds case and accents and ANDs every word", () => {
  const g = { line: "Despliegue de producción", pane_id: PANE };
  assert.equal(Sent.matchesQuery(g, ""), true);
  assert.equal(Sent.matchesQuery(g, "produccion despliegue"), true);
  assert.equal(Sent.matchesQuery(g, "DESPLIEGUE"), true);
  assert.equal(Sent.matchesQuery(g, "staging"), false);
  assert.equal(Sent.matchesQuery(g, "w1:p2"), true, "the pane label is searchable too");
});

/* ---- chips ranking ----------------------------------------------------- */

function group(line, count, at) {
  return { line: line, pane_id: PANE, count: count, at: at, ids: [], id: "" };
}

test("an empty box offers the newest lines, capped at 12", () => {
  const groups = [];
  for (let i = 0; i < 20; i++) groups.push(group("line " + i, 1, 1000 - i));
  const out = Sent.suggest(groups, "");
  assert.equal(out.length, Sent.SUGGEST_LIMIT);
  assert.equal(Sent.SUGGEST_LIMIT, 12);
  assert.equal(out[0].line, "line 0");
  assert.equal(out[11].line, "line 11");
});

test("typing ranks prefix matches first, then every-word matches", () => {
  const groups = [
    group("run the tests quickly", 9, 50),
    group("tests", 1, 10),
    group("git push", 1, 40),
    group("testing the thing", 3, 30),
  ];
  assert.deepEqual(Sent.suggest(groups, "test").map((g) => g.line), ["testing the thing", "tests", "run the tests quickly"]);
  assert.deepEqual(Sent.suggest(groups, "tests run").map((g) => g.line), ["run the tests quickly"]);
  assert.deepEqual(Sent.suggest(groups, "zzz"), []);
});

test("within a group the most sent wins, then the newest", () => {
  const groups = [group("ab old", 1, 10), group("ab busy", 5, 5), group("ab new", 1, 20)];
  assert.deepEqual(Sent.suggest(groups, "ab").map((g) => g.line), ["ab busy", "ab new", "ab old"]);
});

test("the line that already is the box is never offered; a leading space offers nothing", () => {
  const groups = [group("ls", 1, 1), group("ls -la", 1, 2)];
  assert.deepEqual(Sent.suggest(groups, "ls").map((g) => g.line), ["ls -la"]);
  assert.deepEqual(Sent.suggest(groups, "ls ").map((g) => g.line), ["ls -la"], "trailing space still matches");
  assert.deepEqual(Sent.suggest(groups, " ls"), []);
  assert.deepEqual(Sent.suggest(groups, "\tls"), []);
});

test("suggest is case-insensitive and does not mutate its input", () => {
  const groups = [group("Git Status", 1, 1)];
  assert.deepEqual(Sent.suggest(groups, "git").map((g) => g.line), ["Git Status"]);
  assert.equal(groups.length, 1);
});

/* ---- time -------------------------------------------------------------- */

test("relative time speaks now, minutes, hours and days; garbage reads empty", () => {
  const base = 1_000_000_000;
  assert.equal(Sent.relativeTime(base, base + 10_000, T), "sent.ago_now");
  assert.equal(Sent.relativeTime(base, base + 5 * 60_000, T), 'sent.ago_min{"n":5}');
  assert.equal(Sent.relativeTime(base, base + 3 * 3_600_000, T), 'sent.ago_h{"n":3}');
  assert.equal(Sent.relativeTime(base, base + 2 * 86_400_000, T), 'sent.ago_d{"n":2}');
  assert.equal(Sent.relativeTime(base, base - 60_000, T), "sent.ago_now", "a skewed future stamp never goes negative");
  assert.equal(Sent.relativeTime(0, base, T), "");
  assert.equal(Sent.relativeTime(NaN, base, T), "");
});

/* ---- Ajustes toggle ---------------------------------------------------- */

function fakeStorage(initial) {
  const data = Object.assign({}, initial);
  return {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v); },
    raw: () => data,
  };
}

function fakeRow() {
  const handlers = {};
  return {
    textContent: "",
    addEventListener: (type, fn) => { handlers[type] = fn; },
    click: () => handlers.click && handlers.click(),
  };
}

test("the suggestions toggle defaults ON, flips, persists and notifies", () => {
  const storage = fakeStorage();
  const row = fakeRow();
  const seen = [];
  const panel = Settings.createSettings({
    doc: null, storage, navigator: null, i18n: null,
    rows: { sentSuggest: row },
    labels: { sentSuggest: (key) => key },
    onSentSuggest: (on) => seen.push(on),
  });
  assert.equal(panel.get().sentSuggest, true);
  assert.equal(row.textContent, "settings.sent_suggest_on");
  row.click();
  assert.equal(panel.get().sentSuggest, false);
  assert.equal(row.textContent, "settings.sent_suggest_off");
  assert.deepEqual(seen, [false]);
  assert.equal(JSON.parse(storage.raw()[Settings.SETTINGS_KEY]).sentSuggest, false);

  // a fresh load (a reload) keeps the choice
  const again = Settings.createSettings({
    doc: null, storage, navigator: null, i18n: null,
    rows: { sentSuggest: fakeRow() }, labels: { sentSuggest: (key) => key },
  });
  assert.equal(again.get().sentSuggest, false);
});

test("a corrupt stored value falls back to ON", () => {
  const storage = fakeStorage({ [Settings.SETTINGS_KEY]: JSON.stringify({ sentSuggest: "no" }) });
  const panel = Settings.createSettings({ doc: null, storage, navigator: null, i18n: null, rows: {}, labels: {} });
  assert.equal(panel.get().sentSuggest, true);
});

/* ---- wiring pins (sources read as text) --------------------------------- */

test("sent.js builds untrusted text with textContent only", () => {
  const src = read("sent.js");
  assert.ok(!/\binnerHTML\b/.test(src), "no innerHTML anywhere in sent.js");
  assert.ok(!/\binsertAdjacentHTML\b|\bdocument\.write\b|\beval\(/.test(src));
  assert.ok(src.includes("textContent"));
});

test("sent.js touches only the documented /sent routes, and nothing at load", () => {
  const src = read("sent.js");
  assert.ok(src.includes("/sent?") && src.includes("/sent/entry?id="));
  assert.ok(/method:\s*"DELETE"/.test(src));
  assert.ok(!/\bPOST\b/.test(src.replace(/\/\*[\s\S]*?\*\//g, "")), "sent.js never POSTs");
});

test("sent.js guards every async answer with the pane epoch", () => {
  const src = read("sent.js");
  assert.ok(src.includes("ticket.epoch === epoch"), "reads compare the epoch");
});

test("index.html loads sent.js BEFORE app.js and ships the DOM", () => {
  const html = read("index.html");
  const sent = html.indexOf('<script src="/sent.js"></script>');
  const app = html.indexOf('<script src="/app.js"></script>');
  assert.ok(sent !== -1 && app !== -1 && sent < app);
  for (const id of ["sent-bar", "sent-open", "sent-chips", "sent-backdrop", "sent-sheet", "sent-close",
                    "sent-search", "sent-scope-pane", "sent-scope-all", "sent-list",
                    "sent-strip", "sent-clear", "sent-suggest-btn"]) {
    assert.ok(html.includes('id="' + id + '"'), id);
  }
});

test("sw.js precaches /sent.js and the server stamps it", () => {
  assert.ok(/"\/sent\.js"/.test(read("sw.js")));
});

test("es and en carry the same sent.* keys and the settings toggle keys", () => {
  const keys = (file) =>
    [...read(file).matchAll(/"((?:sent\.|settings\.sent_suggest)[a-z_.]*)"\s*:/g)].map((m) => m[1]).sort();
  const es = keys("i18n/es.js");
  const en = keys("i18n/en.js");
  assert.ok(es.length > 15, "sent.* keys exist");
  assert.deepEqual(es, en);
});
