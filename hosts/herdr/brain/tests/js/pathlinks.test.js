/* pathlinks.test.js — P132-39: pins the pure file-path detector
 * (static/pathlinks.js, window.PathLinks) before cockpit.js wires it
 * (P132-41). Same discipline as files.test.js: pure logic, no DOM.
 *
 * S1: real transcript paths with accurate spans and :line/:line:col.
 * S2: false positives stay text (and/or, versions, hosts, members, calls).
 * S3: the 8192-char scan guard + uniquePaths dedupe/cap.
 * S4: the whole tests/js suite runs green with zero DOM globals. */

const test = require("node:test");
const assert = require("node:assert");

const mod = require("../../src/herdr_brain/static/pathlinks.js");
const PathLinks = mod.PathLinks;

/* ---- the raw span always agrees with start/end ----------------------- */

test("raw is exactly the slice the span covers", () => {
  const text = "fixed in src/engine/daemon.py:42 and docs";
  const found = PathLinks.findPaths(text);
  assert.equal(found.length, 1);
  const m = found[0];
  assert.equal(m.raw, "src/engine/daemon.py:42");
  assert.equal(text.slice(m.start, m.end), m.raw);
  assert.equal(m.path, "src/engine/daemon.py");
  assert.equal(m.line, 42);
  assert.equal(m.col, undefined);
});

/* ---- S1: detection over realistic transcript lines ------------------- */

test("relative path with folder part", () => {
  const [m] = PathLinks.findPaths("edit a/b.ts and run tests");
  assert.ok(m, "a/b.ts should be found");
  assert.equal(m.path, "a/b.ts");
  assert.equal(m.line, undefined);
});

test("./ relative path", () => {
  const [m] = PathLinks.findPaths("see ./x.py for the entrypoint");
  assert.ok(m);
  assert.equal(m.path, "./x.py");
});

test("tilde path", () => {
  const [m] = PathLinks.findPaths("config at ~/foo/bar.md updated");
  assert.ok(m);
  assert.equal(m.path, "~/foo/bar.md");
});

test("absolute path", () => {
  const [m] = PathLinks.findPaths("wrote /abs/path.js on the server");
  assert.ok(m);
  assert.equal(m.path, "/abs/path.js");
});

test(":line:col suffix", () => {
  const text = "error at src/app.py:12:5 after deploy";
  const [m] = PathLinks.findPaths(text);
  assert.equal(m.raw, "src/app.py:12:5");
  assert.equal(m.path, "src/app.py");
  assert.equal(m.line, 12);
  assert.equal(m.col, 5);
  assert.equal(text.slice(m.start, m.end), "src/app.py:12:5");
});

test("several paths in one agent line, order preserved", () => {
  const text = "touched src/reader.py:216 then tests/test_reader.py and docs/guide.md.";
  const found = PathLinks.findPaths(text);
  const paths = found.map((m) => m.path);
  assert.deepEqual(paths, ["src/reader.py", "tests/test_reader.py", "docs/guide.md"]);
  const reader = found[0];
  assert.equal(reader.line, 216);
  // the trailing sentence dot belongs to the prose, not the path
  assert.equal(found[2].raw, "docs/guide.md");
});

test("compiler-style src/Name.tsx(12,5) is a line and a column", () => {
  const [m] = PathLinks.findPaths("check src/Name.tsx(12, 5) from tsc");
  assert.ok(m);
  assert.equal(m.path, "src/Name.tsx");
  assert.equal(m.line, 12);
  assert.equal(m.col, 5);
});

test("a bare Name.tsx(12,5) with no folder part stays text", () => {
  // Collie's plain-text rule leans to text: no folder part, no match
  // (the bare-name exception is for code spans, which Brain wires in
  // a later unit).
  assert.deepEqual(PathLinks.findPaths("check Name.tsx(12, 5) from tsc"), []);
});

test("start/end are byte offsets usable for wrapping", () => {
  const text = "prefix src/a.ts:3 suffix";
  const [m] = PathLinks.findPaths(text);
  assert.equal(m.start, text.indexOf("src/a.ts:3"));
  assert.equal(m.end, m.start + "src/a.ts:3".length);
});

/* ---- S2: false positives stay plain text ----------------------------- */

test("and/or is a word, not a path", () => {
  assert.deepEqual(PathLinks.findPaths("true and/or false"), []);
});

test("version numbers are not paths", () => {
  assert.deepEqual(PathLinks.findPaths("upgrade to 1.2.3 or v20.1.0"), []);
});

test("bare hostnames are not paths", () => {
  assert.deepEqual(PathLinks.findPaths("check example.com for docs"), []);
});

test("nothing inside a URL is a path", () => {
  assert.deepEqual(PathLinks.findPaths("open https://example.com/a/b.ts first"), []);
});

test("code object members are not paths", () => {
  assert.deepEqual(PathLinks.findPaths("read process.env before start"), []);
});

test("method call .map( is not a path", () => {
  assert.deepEqual(PathLinks.findPaths("use items.map(fn) here"), []);
});

test("name.ext( without a line is a call, not a path", () => {
  assert.deepEqual(PathLinks.findPaths("call foo.ts( to compile"), []);
});

test("a line suffix keeps the match even before a paren", () => {
  const [m] = PathLinks.findPaths("hit src/a.ts:7 (twice)");
  assert.ok(m);
  assert.equal(m.line, 7);
});

test("a non-positive :0 suffix yields no line but stays honest", () => {
  const [m] = PathLinks.findPaths("log said src/a.ts:0");
  assert.ok(m);
  assert.equal(m.path, "src/a.ts");
  assert.equal(m.line, undefined);
});

/* ---- S3: scan guard + uniquePaths ------------------------------------ */

test("a line over MAX_SCAN_CHARS returns zero matches fast", () => {
  const blob = "x".repeat(8193) + " src/a.ts:12 " + "y".repeat(8193);
  assert.equal(blob.length > PathLinks.MAX_SCAN_CHARS, true);
  const t0 = process.hrtime.bigint();
  const found = PathLinks.findPaths(blob);
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  assert.deepEqual(found, []);
  assert.ok(ms < 500, `scanning took ${ms}ms, ReDoS guard failed`);
});

test("a line of exactly MAX_SCAN_CHARS is still scanned", () => {
  const text = "ok src/a.ts:12 " + "y".repeat(PathLinks.MAX_SCAN_CHARS - "ok src/a.ts:12 ".length);
  assert.equal(text.length, PathLinks.MAX_SCAN_CHARS);
  const found = PathLinks.findPaths(text);
  assert.equal(found.length, 1);
  assert.equal(found[0].line, 12);
});

test("uniquePaths dedupes by path keeping the first occurrence", () => {
  const matches = PathLinks.findPaths(
    "edit src/a.ts:10 then src/a.ts:20 and src/b.ts:3",
  );
  const unique = PathLinks.uniquePaths(matches);
  assert.deepEqual(unique.map((m) => m.path), ["src/a.ts", "src/b.ts"]);
  assert.equal(unique[0].line, 10);
});

test("uniquePaths caps at 64 by default", () => {
  const matches = [];
  for (let i = 0; i < 100; i++) matches.push({ start: i, end: i + 1, raw: `f${i}.ts`, path: `f${i}.ts` });
  const unique = PathLinks.uniquePaths(matches);
  assert.equal(unique.length, 64);
  assert.equal(unique[63].path, "f63.ts");
});

test("uniquePaths honors an explicit maxPaths", () => {
  const matches = PathLinks.findPaths("a/b.ts c/d.ts e/f.ts g/h.ts");
  assert.equal(matches.length, 4);
  assert.equal(PathLinks.uniquePaths(matches, 2).length, 2);
});

/* ---- S4: pure module, dual export ------------------------------------ */

test("the module exposes the constant the brief pins", () => {
  assert.equal(PathLinks.MAX_SCAN_CHARS, 8192);
});

test("empty and non-slash text short-circuit", () => {
  assert.deepEqual(PathLinks.findPaths(""), []);
  assert.deepEqual(PathLinks.findPaths("no slashes here"), []);
});
