/* diff-comments (P132-25): the per-pane comment basket behind the
 * «Ficheros» diff — a pure, injectable sessionStorage store keyed
 * `herdr:diff-comments:v1:<pane-id>` (cap 200), the quote formatting
 * that reuses DiffModel.formatComment, the pairing-wipe hook and the
 * pure chip-anchoring plan cockpit.js paints with. No DOM here.
 *
 * Oracle parity: collie:web/src/lib/diff-comment-store.ts (cap 200,
 * try/catch storage) and collie:web/src/components/changes-view.tsx
 * (anchored chip under the last selected row, unanchored banner). */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.join(__dirname, "../../src/herdr_brain/static");
const read = (name) => fs.readFileSync(path.join(ROOT, name), "utf8");
const readUp = (rel) => fs.readFileSync(path.join(__dirname, "../..", rel), "utf8");

const DiffComments = require("../../src/herdr_brain/static/diff-comments.js");
const DiffModel = require("../../src/herdr_brain/static/diff-model.js");
const Cockpit = require("../../src/herdr_brain/static/cockpit.js");
const Pairing = require("../../src/herdr_brain/static/pairing.js");

/* ---- helpers ------------------------------------------------------------ */

const KEY = (pane) => "herdr:diff-comments:v1:" + pane;

function makeStorage() {
  const items = {};
  return {
    items,
    get length() { return Object.keys(items).length; },
    key: (i) => Object.keys(items)[i] ?? null,
    getItem: (k) => (k in items ? items[k] : null),
    setItem: (k, v) => { items[k] = String(v); },
    removeItem: (k) => { delete items[k]; },
    clear: () => { for (const k of Object.keys(items)) delete items[k]; },
  };
}

function throwingStorage() {
  const boom = () => { throw new Error("QuotaExceededError / Safari private"); };
  return { getItem: boom, setItem: boom, removeItem: boom, key: boom, length: 2, clear: boom };
}

const RAW = [
  "diff --git a/src/one.py b/src/one.py",
  "@@ -10,3 +10,4 @@ def one():",
  " context one",
  "-removed",
  "+added <script>alert(3)</script>",
  "+second added",
  " tail ctx",
].join("\n");

/* DiffModel code rows as the store keeps them (key + coordinates). */
function codeRows(raw, kinds = ["add"]) {
  return DiffModel.parseUnifiedDiff(raw).rows
    .filter((r) => kinds.includes(r.kind))
    .map((r) => ({ key: DiffModel.diffRowKey(r), kind: r.kind, oldNo: r.oldNo, newNo: r.newNo, text: r.text }));
}

function comment(note, rows, extra = {}) {
  return { repo: null, path: "src/one.py", rows, note, ...extra };
}

/* A doc with no pairing card: render() has nothing to paint. */
const noDoc = () => ({ getElementById: () => null });

/* ---- the store ---------------------------------------------------------- */

test("the basket lives in sessionStorage under the per-pane key", () => {
  const storage = makeStorage();
  const rows = codeRows(RAW);
  const res = DiffComments.add("w1:p1", comment("ojo acá", rows), storage);

  assert.equal(res.ok, true);
  assert.equal(typeof res.comment.id, "string");
  assert.ok(res.comment.id.length > 0);
  assert.equal(res.count, 1);
  assert.equal(DiffComments.keyFor("w1:p1"), KEY("w1:p1"));
  assert.equal(DiffComments.STORAGE_PREFIX, "herdr:diff-comments:v1:");
  assert.deepEqual(Object.keys(storage.items), [KEY("w1:p1")]);

  const loaded = DiffComments.load("w1:p1", storage);
  assert.equal(loaded.length, 1);
  assert.equal(loaded[0].note, "ojo acá");
  assert.equal(loaded[0].path, "src/one.py");
  assert.deepEqual(loaded[0].rows, rows);

  // Another pane never sees this basket.
  assert.deepEqual(DiffComments.load("w2:p2", storage), []);
  assert.equal(DiffComments.count("w2:p2", storage), 0);
  DiffComments.add("w2:p2", comment("otro", rows), storage);
  assert.equal(DiffComments.count("w2:p2", storage), 1);
  assert.equal(DiffComments.count("w1:p1", storage), 1);
  assert.equal(DiffComments.count("w9:none", storage), 0);
});

/* ---- S4: cap 200 & empty validation ------------------------------------- */

test("S4: empty or whitespace-only notes never save", () => {
  const storage = makeStorage();
  const rows = codeRows(RAW);
  for (const note of ["", "   ", "\n\t "]) {
    assert.deepEqual(DiffComments.add("w1:p1", comment(note, rows), storage), { ok: false, reason: "empty" });
  }
  assert.equal(DiffComments.count("w1:p1", storage), 0);

  // An existing comment cannot be edited into emptiness either.
  DiffComments.add("w1:p1", comment("vale", rows), storage);
  const id = DiffComments.load("w1:p1", storage)[0].id;
  assert.deepEqual(DiffComments.update("w1:p1", id, { note: "  " }, storage), { ok: false, reason: "empty" });
  assert.equal(DiffComments.load("w1:p1", storage)[0].note, "vale");
  assert.deepEqual(DiffComments.update("w1:p1", "nope", { note: "x" }, storage), { ok: false, reason: "missing" });
});

test("S4: the 201st comment is rejected at the cap of 200", () => {
  const storage = makeStorage();
  const rows = codeRows(RAW);
  assert.equal(DiffComments.MAX_COMMENTS, 200);
  for (let i = 0; i < 200; i += 1) {
    const res = DiffComments.add("w1:p1", comment("n" + i, rows), storage);
    assert.equal(res.ok, true, "comment " + i + " must save");
  }
  assert.equal(DiffComments.count("w1:p1", storage), 200);
  assert.deepEqual(DiffComments.add("w1:p1", comment("el 201", rows), storage), { ok: false, reason: "cap" });
  assert.equal(DiffComments.load("w1:p1", storage).length, 200);
  assert.equal(JSON.parse(storage.getItem(KEY("w1:p1"))).length, 200);

  // The cap is per pane.
  assert.equal(DiffComments.add("w2:p2", comment("otro pane", rows), storage).ok, true);

  // A comment without rows is not a comment.
  assert.deepEqual(DiffComments.add("w1:p1", comment("sin filas", []), makeStorage()), { ok: false, reason: "invalid" });
});

/* ---- update / remove / clear ------------------------------------------- */

test("update, remove and clear keep the basket honest", () => {
  const storage = makeStorage();
  const rows = codeRows(RAW);
  const first = DiffComments.add("w1:p1", comment("uno", rows), storage).comment;
  const second = DiffComments.add("w1:p1", comment("dos", rows), storage).comment;
  assert.notEqual(first.id, second.id);

  const updated = DiffComments.update("w1:p1", second.id, { note: "dos (editado)" }, storage);
  assert.equal(updated.ok, true);
  assert.deepEqual(DiffComments.load("w1:p1", storage).map((c) => c.note), ["uno", "dos (editado)"]);

  assert.equal(DiffComments.remove("w1:p1", first.id, storage), true);
  assert.equal(DiffComments.remove("w1:p1", first.id, storage), false);
  assert.deepEqual(DiffComments.load("w1:p1", storage).map((c) => c.id), [second.id]);

  assert.equal(DiffComments.clear("w1:p1", storage), true);
  assert.equal(storage.getItem(KEY("w1:p1")), null);
  assert.deepEqual(DiffComments.load("w1:p1", storage), []);
  assert.equal(DiffComments.save("w1:p1", [], storage), true);
  assert.equal(storage.getItem(KEY("w1:p1")), null);
});

/* ---- S5: clearAll + the pairing wipe ------------------------------------ */

test("S5: clearAll removes every herdr:diff-comments:v1:* key and nothing else", () => {
  const storage = makeStorage();
  const rows = codeRows(RAW);
  DiffComments.add("w1:p1", comment("a", rows), storage);
  DiffComments.add("w2:p2", comment("b", rows), storage);
  DiffComments.add("w3:p3", comment("c", rows), storage);
  storage.setItem("herdr_brain_device_token", "tok");
  storage.setItem("other:key", "kept");

  assert.deepEqual(DiffComments.clearAll(storage), { ok: true, removed: 3 });
  assert.deepEqual(Object.keys(storage.items).sort(), ["herdr_brain_device_token", "other:key"]);
  assert.deepEqual(DiffComments.clearAll(storage), { ok: true, removed: 0 });
});

test("S5: the pairing wipe clears the diff-comment baskets", async () => {
  const real = globalThis.DiffComments;
  const realSession = globalThis.sessionStorage;
  globalThis.DiffComments = DiffComments;
  try {
    // The default hook resolves window.DiffComments at call time and
    // clears the page's sessionStorage — here a SEPARATE store from the
    // pairing localStorage, so only the hook can have emptied it.
    const sessionStore = makeStorage();
    globalThis.sessionStorage = sessionStore;
    const storage = makeStorage();
    storage.items["herdr_brain_device_token"] = "tok-1";
    storage.items["herdr_brain_purge_pending"] = "1";
    const rows = codeRows(RAW);
    DiffComments.add("w1:p1", comment("a", rows), sessionStore);
    DiffComments.add("w2:p2", comment("b", rows), sessionStore);
    assert.equal(DiffComments.count("w1:p1", sessionStore), 1);
    const ui = Pairing.createPairingUI({
      storage, doc: noDoc(), openSettings: () => {}, onPaired: () => {}, onRevoked: () => {},
    });
    const complete = await ui.runPurge();
    assert.equal(complete, true, "runPurge resolves");
    assert.equal(DiffComments.count("w1:p1", sessionStore), 0);
    assert.equal(DiffComments.count("w2:p2", sessionStore), 0);
    assert.equal(storage.items["herdr_brain_device_token"], undefined);

    // The injected seam is called exactly once per purge.
    let calls = 0;
    const ui2 = Pairing.createPairingUI({
      storage: makeStorage(), doc: noDoc(), openSettings: () => {}, onPaired: () => {},
      clearDiffComments: () => { calls += 1; },
    });
    await ui2.runPurge();
    assert.equal(calls, 1);

    // The self-revoke path (our own token dies) wipes the baskets too.
    const storage3 = makeStorage();
    storage3.items["herdr_brain_device_token"] = "tok-1";
    DiffComments.add("w1:p1", comment("a", rows), sessionStore);
    let revokeCalls = 0;
    const ui3 = Pairing.createPairingUI({
      request: async () => ({ ok: true, status: 200, json: async () => ({ enforced: false, current: null, devices: [] }) }),
      storage: storage3, doc: noDoc(), openSettings: () => {}, onPaired: () => {},
      clearDiffComments: () => { revokeCalls += 1; },
    });
    assert.equal(await ui3.revoke("móvil"), true);
    assert.equal(revokeCalls, 1);
  } finally {
    globalThis.DiffComments = real;
    if (realSession === undefined) delete globalThis.sessionStorage;
    else globalThis.sessionStorage = realSession;
  }
});

/* ---- hostile storage ---------------------------------------------------- */

test("every read and write survives a throwing or absent storage", () => {
  const rows = codeRows(RAW);
  const boom = throwingStorage();
  assert.deepEqual(DiffComments.load("w1:p1", boom), []);
  assert.equal(DiffComments.save("w1:p1", [comment("x", rows)], boom), false);
  assert.deepEqual(DiffComments.add("w1:p1", comment("x", rows), boom), { ok: false, reason: "storage" });
  assert.deepEqual(DiffComments.update("w1:p1", "id", { note: "x" }, boom), { ok: false, reason: "storage" });
  assert.equal(DiffComments.remove("w1:p1", "id", boom), false);
  assert.equal(DiffComments.clear("w1:p1", boom), false);
  assert.deepEqual(DiffComments.clearAll(boom), { ok: false, removed: 0 });
  assert.equal(DiffComments.count("w1:p1", boom), 0);

  // No storage at all (node, or a browser that denies access).
  const saved = globalThis.sessionStorage;
  delete globalThis.sessionStorage;
  try {
    assert.deepEqual(DiffComments.load("w1:p1"), []);
    assert.equal(DiffComments.add("w1:p1", comment("x", rows)).ok, false);
    assert.deepEqual(DiffComments.clearAll(), { ok: false, removed: 0 });
  } finally {
    if (saved !== undefined) globalThis.sessionStorage = saved;
  }
});

test("a corrupt or foreign payload loads as an empty or sanitized basket", () => {
  const storage = makeStorage();
  storage.setItem(KEY("w1:p1"), "not json");
  assert.deepEqual(DiffComments.load("w1:p1", storage), []);
  storage.setItem(KEY("w1:p1"), JSON.stringify({ nope: 1 }));
  assert.deepEqual(DiffComments.load("w1:p1", storage), []);

  const rows = codeRows(RAW);
  const good = DiffComments.normalize(comment("vale", rows));
  const bad = [
    null, 42, "x",
    { note: "sin id ni filas" },
    { id: "b1", path: "p", rows: "no-array", note: "x" },
    { id: "b2", path: "p", rows: [{ key: "k" }], note: "x" },
    { id: "b3", path: "p", rows: [], note: "x" },
    { id: "b4", path: "p", rows: codeRows(RAW), note: "   " },
  ];
  storage.setItem(KEY("w1:p1"), JSON.stringify([...bad, good]));
  assert.deepEqual(DiffComments.load("w1:p1", storage), [good]);
  assert.equal(DiffComments.normalize({ ...good, rows: [{ ...good.rows[0], kind: "hunk" }] }), null);

  // A basket over the cap loads trimmed, never over 200.
  const many = Array.from({ length: 205 }, (_, i) => DiffComments.normalize(comment("n" + i, rows, { id: "c" + i })));
  storage.setItem(KEY("w1:p1"), JSON.stringify(many));
  assert.equal(DiffComments.load("w1:p1", storage).length, 200);
});

/* ---- formatting --------------------------------------------------------- */

test("formatAll quotes every comment through DiffModel.formatComment", () => {
  const rows = codeRows(RAW);
  const one = DiffComments.normalize(comment("ojo acá", rows, { repo: "engine" }));
  const expected = "> `engine/src/one.py` (+11–12)\n> +added <script>alert(3)</script>\n> +second added\n\nojo acá";
  assert.equal(DiffComments.formatAll([one]), expected);
  assert.equal(DiffComments.formatAll([one]), DiffModel.formatComment({ ...one, note: "ojo acá" }));

  const two = DiffComments.normalize(comment("otro", codeRows(RAW, ["del"]), { path: "src/one.py" }));
  assert.equal(DiffComments.formatAll([one, two]), expected + "\n\n" + DiffModel.formatComment(two));
  assert.equal(DiffComments.formatAll([]), "");
  assert.equal(DiffComments.formatAll(null), "");
});

/* ---- cockpit pure helpers ----------------------------------------------- */

test("Cockpit.DiffComment.planChips anchors under the first painted match and never drops", () => {
  const rows = codeRows(RAW);
  const c1 = comment("a", rows.slice(0, 2));          // last row: "+second added" (new 13)
  const c2 = comment("b", [rows[0]]);                  // last row: "+added …" (new 12)
  const c3 = comment("c", rows.slice(0, 2), { path: "src/other.py" }); // another file
  const c4 = comment("d", [{ ...rows[0], key: "add::99:gone" }]);      // the diff changed
  const present = DiffModel.parseUnifiedDiff(RAW).rows
    .filter((r) => r.kind !== "hunk")
    .map((r) => ({ key: DiffModel.diffRowKey(r), path: "src/one.py" }));

  const plan = Cockpit.DiffComment.planChips([c1, c2, c3, c4], present);
  assert.deepEqual(plan.anchored.map((a) => [a.comment.note, a.index]), [["a", 4], ["b", 3]]);
  assert.deepEqual(plan.unanchored.map((c) => c.note), ["c", "d"]);

  // Split view: a context row is painted on both sides with the same
  // key — the chip goes under the FIRST painted match (the pair).
  const ctx = present.find((p) => p.key.startsWith("ctx:"));
  const split = Cockpit.DiffComment.planChips([comment("ctx", [{ key: ctx.key, kind: "ctx" }])],
    [present[0], ctx, ctx, present[1]]);
  assert.equal(split.anchored[0].index, 1);
  assert.deepEqual(Cockpit.DiffComment.planChips([c1], []), { anchored: [], unanchored: [c1] });
  assert.deepEqual(Cockpit.DiffComment.planChips([], present), { anchored: [], unanchored: [] });
  assert.deepEqual(Cockpit.DiffComment.planChips([{ note: "no rows" }], present).unanchored, []);
});

test("Cockpit.DiffComment reads the file path out of diff header lines", () => {
  const pathOf = Cockpit.DiffComment.diffPathOfHeader;
  assert.equal(pathOf("+++ b/src/one.py"), "src/one.py");
  assert.equal(pathOf("--- a/src/one.py"), "src/one.py");
  assert.equal(pathOf("+++ /dev/null"), "");
  assert.equal(pathOf("--- /dev/null"), "");
  assert.equal(pathOf("diff --git a/x b/y"), "");
  assert.equal(pathOf("+added line"), "");
  assert.equal(pathOf(null), "");

  // The painter's plan rows key exactly like DiffModel rows.
  const plan = Cockpit.DiffRender.plan(DiffModel.parseUnifiedDiff(RAW));
  const code = plan.rows.filter((r) => r.kind === "add");
  assert.equal(Cockpit.DiffComment.diffPlanRowKey(code[0], DiffModel), codeRows(RAW)[0].key);
  assert.equal(Cockpit.DiffComment.diffPlanRowKey(code[1], DiffModel), codeRows(RAW)[1].key);
});

/* ---- wiring pins -------------------------------------------------------- */

test("the module is registered after diff-model.js, before attachments.js and inside the offline shell", () => {
  const html = read("index.html");
  assert.match(html, /<script src="\/diff-model\.js"><\/script>\s*<script src="\/diff-comments\.js"><\/script>/);
  assert.ok(html.indexOf('src="/diff-comments.js"') < html.indexOf('src="/attachments.js"'));
  assert.ok(html.indexOf('src="/diff-comments.js"') < html.indexOf('src="/app.js"'));
  assert.match(read("sw.js"), /"\/diff-comments\.js"/);
  assert.match(readUp("src/herdr_brain/server.py"), /\('src="\/diff-comments\.js"', 'src="\/diff-comments\.js\?v=\{v\}"'\)/);
  assert.match(readUp("tests/browser/pwa_static.py"), /"diff-comments\.js"/);
});

test("the ComposerDraft seam and the cockpit helper namespace are wired", () => {
  const app = read("app.js");
  assert.match(app, /window\.ComposerDraft = \{\s*append: function \(paneId, text\)/);
  const cockpit = read("cockpit.js");
  assert.match(cockpit, /DiffComment: \{ planChips: planCommentChips, diffPathOfHeader: diffPathOfHeader, diffPlanRowKey: diffPlanRowKey \}/);
  assert.match(read("pairing.js"), /clearDiffComments\(sessionStore\)/);
  assert.match(read("i18n/es.js"), /"files\.cmt_cap":/);
  assert.match(read("i18n/en.js"), /"files\.cmt_cap":/);
  // The exact var(--panel-2 pin is untouched by the new CSS.
  assert.strictEqual((read("index.html").match(/var\(--panel-2\b[^)]*\)/g) || []).length, 9);
});
