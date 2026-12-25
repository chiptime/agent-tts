/* pathlinks-ui.test.js — P132-41: pure segment builder, batched verifier,
 * service-worker registration (S5), and reader.readableReplay invariance (S6). */

const test = require("node:test");
const assert = require("node:assert/strict");

const { PathLinks } = require("../../src/herdr_brain/static/pathlinks.js");
globalThis.self = {
  addEventListener() {},
  skipWaiting() {},
  location: { origin: "https://brain.example" },
};
const sw = require("../../src/herdr_brain/static/sw.js");
const Reader = require("../../src/herdr_brain/static/reader.js");

test("findPaths ignores HTML closing tags like </b> and </div>", () => {
  assert.deepEqual(PathLinks.findPaths("<b>Needle</b>"), []);
  assert.deepEqual(PathLinks.findPaths("<div class='x'>hi</div>"), []);
  assert.deepEqual(PathLinks.findPaths("see </script> here"), []);
  // Real paths still match normally.
  assert.deepEqual(PathLinks.findPaths("edit src/app.py:3").map((m) => m.path), ["src/app.py"]);
});

/* ---- buildSegments --------------------------------------------------- */

test("buildSegments turns verified matches into link segments and keeps non-existent paths as text", () => {
  const text = "edit src/app.py:42 and missing/nope.py now";
  const segments = PathLinks.buildSegments(text, new Set(["src/app.py"]));
  assert.deepEqual(segments, [
    { type: "text", text: "edit " },
    { type: "link", text: "src/app.py:42", path: "src/app.py", line: 42 },
    { type: "text", text: " and missing/nope.py now" },
  ]);
  assert.equal(segments.map((s) => s.text).join(""), text);
});

test("buildSegments preserves :line:col suffix metadata and exact raw text", () => {
  const text = "hit src/view.js:12:5!";
  const segments = PathLinks.buildSegments(text, new Set(["src/view.js"]));
  assert.deepEqual(segments, [
    { type: "text", text: "hit " },
    { type: "link", text: "src/view.js:12:5", path: "src/view.js", line: 12, col: 5 },
    { type: "text", text: "!" },
  ]);
});

test("buildSegments returns single text segment when nothing is verified", () => {
  const text = "no verified path in src/a.py";
  assert.deepEqual(PathLinks.buildSegments(text, new Set()), [
    { type: "text", text },
  ]);
});

/* ---- createVerifier -------------------------------------------------- */

test("createVerifier emits zero fetches when no candidates exist", async () => {
  const calls = [];
  const v = PathLinks.createVerifier({
    fetchExist: async (paneId, paths) => {
      calls.push({ paneId, paths });
      return [];
    },
    debounceMs: 0,
  });
  const fired = v.ensure("w1:p1", []);
  assert.equal(fired, false);
  await v.flush();
  assert.equal(calls.length, 0);
});

test("createVerifier batches <= 64 unique uncached paths and caches per pane", async () => {
  const calls = [];
  const v = PathLinks.createVerifier({
    fetchExist: async (paneId, paths) => {
      calls.push({ paneId, paths: paths.slice() });
      return paths.filter((_, i) => i % 2 === 0);
    },
    maxBatch: 64,
    debounceMs: 0,
  });
  const paths = [];
  for (let i = 0; i < 80; i++) paths.push(`src/f${i}.py`);
  paths.push("src/f0.py");  // duplicate

  v.ensure("w1:p1", paths);
  await v.flush();
  assert.equal(calls.length, 2);
  assert.equal(calls[0].paths.length, 64);
  assert.equal(calls[1].paths.length, 16);
  assert.equal(v.lookup("w1:p1", "src/f0.py"), true);
  assert.equal(v.lookup("w1:p1", "src/f1.py"), false);

  // Re-ensuring the same paths for the same pane does NOT refetch.
  v.ensure("w1:p1", ["src/f0.py", "src/f1.py"]);
  await v.flush();
  assert.equal(calls.length, 2);

  // Switching panes clears cache and fetches for the new pane.
  v.ensure("w1:p2", ["src/f0.py"]);
  await v.flush();
  assert.equal(calls.length, 3);
  assert.equal(calls[2].paneId, "w1:p2");
});

test("createVerifier discards stale responses after pane switch or reset", async () => {
  let resolveFirst;
  const firstPromise = new Promise((resolve) => { resolveFirst = resolve; });
  let updates = 0;
  const v = PathLinks.createVerifier({
    fetchExist: async () => firstPromise,
    onUpdate: () => { updates += 1; },
    debounceMs: 0,
  });

  v.ensure("w1:p1", ["src/old.py"]);
  const pending = v.flush();
  v.reset();
  resolveFirst(["src/old.py"]);
  await pending;

  assert.equal(updates, 0);
  assert.equal(v.lookup("w1:p1", "src/old.py"), undefined);
});

/* ---- S5: sw.js SHELL_ASSETS and API_DENYLIST ------------------------- */

test("S5: /pathlinks.js is in sw.js SHELL_ASSETS and /workspace/ is in API_DENYLIST", () => {
  assert.ok(sw.SHELL_ASSETS.includes("/pathlinks.js"), "/pathlinks.js must be in SHELL_ASSETS");
  assert.ok(sw.API_DENYLIST.includes("/workspace/"), "/workspace/ must be in API_DENYLIST");
});

/* ---- S6: reader.readableReplay rawText invariance -------------------- */

function makeTextNode(value) {
  return { nodeType: 3, nodeValue: value, childNodes: [] };
}

function makeEl(tag, opts) {
  const o = opts || {};
  const attrs = o.attrs || {};
  const classes = new Set(o.classes || []);
  return {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    childNodes: o.children || [],
    classList: { contains: (c) => classes.has(c) },
    getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
  };
}

test("S6: readableReplay returns identical rawText for a turn with or without path links", () => {
  const turnText = "Fixed the bug in src/app.py:42 and updated docs/guide.md.";
  // Reader content stays untouched when path links live in sibling .ht-text / .gt-text.
  const withoutLinks = makeEl("div", {
    classes: ["hturn", "assistant"],
    children: [
      makeEl("span", { classes: ["ht-text"], children: [makeTextNode(turnText)] }),
      makeEl("div", {
        classes: ["reader-content"],
        children: [
          makeEl("p", {
            children: [
              makeEl("span", {
                classes: ["tts-sent"],
                attrs: { "data-sent-idx": "0" },
                children: [makeTextNode(turnText)],
              }),
            ],
          }),
        ],
      }),
    ],
  });

  const withLinks = makeEl("div", {
    classes: ["hturn", "assistant"],
    children: [
      makeEl("span", {
        classes: ["ht-text"],
        children: [
          makeTextNode("Fixed the bug in "),
          makeEl("button", { classes: ["path-link"], attrs: { type: "button" }, children: [makeTextNode("src/app.py:42")] }),
          makeTextNode(" and updated "),
          makeEl("button", { classes: ["path-link"], attrs: { type: "button" }, children: [makeTextNode("docs/guide.md")] }),
          makeTextNode("."),
        ],
      }),
      makeEl("div", {
        classes: ["reader-content"],
        children: [
          makeEl("p", {
            children: [
              makeEl("span", {
                classes: ["tts-sent"],
                attrs: { "data-sent-idx": "0" },
                children: [makeTextNode(turnText)],
              }),
            ],
          }),
        ],
      }),
    ],
  });

  const reader = Reader.createReader({ fetch: () => Promise.resolve(), paneOf: () => null });
  const rcWithout = withoutLinks.childNodes[1];
  const rcWith = withLinks.childNodes[1];
  const replayWithout = reader.readableReplay(rcWithout);
  const replayWith = reader.readableReplay(rcWith);
  assert.equal(replayWith.rawText, replayWithout.rawText);
  assert.equal(replayWith.rawText, turnText);
  assert.deepEqual(replayWith.sentences, replayWithout.sentences);
});
