/* diff-model (P132-23): the pure, DOM-free diff model behind the
 * «Ficheros» diff work — unified-diff parser with exact old/new line
 * numbers, stable row keys, line-range labels, the structured comment
 * quote block, and the split-diff pairing. No DOM here (the same
 * discipline as files.test.js); P132-24/25/27 own the wiring.
 *
 * Oracle parity: collie:web/src/lib/unified-diff.ts (parser),
 * collie:web/src/lib/diff-comments.ts (key, label, quote) and
 * collie:web/src/components/changes-view.tsx:1073-1103,1200-1204
 * (split pairing, two-sides predicate). */

const test = require("node:test");
const assert = require("node:assert");

const DiffModel = require("../../src/herdr_brain/static/diff-model.js");

/* ---- S1: parseUnifiedDiff -------------------------------------------- */

const RAW_MULTI = [
  "diff --git a/src/app.js b/src/app.js",
  "index 1111111..2222222 100644",
  "--- a/src/app.js",
  "+++ b/src/app.js",
  "@@ -1,4 +1,5 @@",
  " const a = 1;",
  "-const b = 2;",
  "+const b = 20;",
  "+const b2 = 21;",
  " const c = 3;",
  " const d = 4;",
  "@@ -20,6 +21,7 @@ function f() {",
  " const e = 5;",
  " const g = 6;",
  "-const h = 7;",
  "+const h = 70;",
  " const i = 8;",
].join("\n");

test("multi-hunk diff: exact oldNo/newNo on every row, headers are meta", () => {
  const parsed = DiffModel.parseUnifiedDiff(RAW_MULTI);
  assert.deepEqual(parsed.rows, [
    { kind: "meta", oldNo: null, newNo: null, text: "diff --git a/src/app.js b/src/app.js" },
    { kind: "meta", oldNo: null, newNo: null, text: "index 1111111..2222222 100644" },
    { kind: "meta", oldNo: null, newNo: null, text: "--- a/src/app.js" },
    { kind: "meta", oldNo: null, newNo: null, text: "+++ b/src/app.js" },
    { kind: "hunk", oldNo: 1, newNo: 1, text: "@@ -1,4 +1,5 @@" },
    { kind: "ctx", oldNo: 1, newNo: 1, text: "const a = 1;" },
    { kind: "del", oldNo: 2, newNo: null, text: "const b = 2;" },
    { kind: "add", oldNo: null, newNo: 2, text: "const b = 20;" },
    { kind: "add", oldNo: null, newNo: 3, text: "const b2 = 21;" },
    { kind: "ctx", oldNo: 3, newNo: 4, text: "const c = 3;" },
    { kind: "ctx", oldNo: 4, newNo: 5, text: "const d = 4;" },
    { kind: "hunk", oldNo: 20, newNo: 21, text: "@@ -20,6 +21,7 @@ function f() {" },
    { kind: "ctx", oldNo: 20, newNo: 21, text: "const e = 5;" },
    { kind: "ctx", oldNo: 21, newNo: 22, text: "const g = 6;" },
    { kind: "del", oldNo: 22, newNo: null, text: "const h = 7;" },
    { kind: "add", oldNo: null, newNo: 23, text: "const h = 70;" },
    { kind: "ctx", oldNo: 23, newNo: 24, text: "const i = 8;" },
  ]);
  assert.equal(parsed.maxLineNo, 24);
  assert.equal(parsed.added, 3);
  assert.equal(parsed.removed, 2);
});

test("file rename: headers stay meta and the hunk numbering restarts cleanly", () => {
  const raw = [
    "diff --git a/old.txt b/new.txt",
    "similarity index 92%",
    "rename from old.txt",
    "rename to new.txt",
    "@@ -1,3 +1,3 @@",
    " hello",
    "-world",
    "+planet",
    " bye",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(raw);
  assert.deepEqual(
    parsed.rows.slice(0, 4).map((r) => [r.kind, r.text]),
    [
      ["meta", "diff --git a/old.txt b/new.txt"],
      ["meta", "similarity index 92%"],
      ["meta", "rename from old.txt"],
      ["meta", "rename to new.txt"],
    ],
  );
  assert.deepEqual(parsed.rows.slice(4), [
    { kind: "hunk", oldNo: 1, newNo: 1, text: "@@ -1,3 +1,3 @@" },
    { kind: "ctx", oldNo: 1, newNo: 1, text: "hello" },
    { kind: "del", oldNo: 2, newNo: null, text: "world" },
    { kind: "add", oldNo: null, newNo: 2, text: "planet" },
    { kind: "ctx", oldNo: 3, newNo: 3, text: "bye" },
  ]);
  assert.equal(parsed.maxLineNo, 3);
});

test("added file: every row is an add numbered from 1, /dev/null headers are meta", () => {
  const raw = [
    "diff --git a/new.txt b/new.txt",
    "new file mode 100644",
    "index 0000000..3333333",
    "--- /dev/null",
    "+++ b/new.txt",
    "@@ -0,0 +1,3 @@",
    "+alpha",
    "+beta",
    "+gamma",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(raw);
  assert.deepEqual(parsed.rows.slice(6), [
    { kind: "add", oldNo: null, newNo: 1, text: "alpha" },
    { kind: "add", oldNo: null, newNo: 2, text: "beta" },
    { kind: "add", oldNo: null, newNo: 3, text: "gamma" },
  ]);
  assert.ok(parsed.rows.slice(0, 5).every((r) => r.kind === "meta" && r.oldNo === null && r.newNo === null));
  assert.equal(parsed.maxLineNo, 3);
  assert.equal(parsed.added, 3);
  assert.equal(parsed.removed, 0);
});

test("deleted file: every row is a del, /dev/null target stays meta", () => {
  const raw = [
    "diff --git a/gone.txt b/gone.txt",
    "deleted file mode 100644",
    "index 4444444..0000000",
    "--- a/gone.txt",
    "+++ /dev/null",
    "@@ -1,2 +0,0 @@",
    "-one",
    "-two",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(raw);
  assert.deepEqual(parsed.rows.slice(6), [
    { kind: "del", oldNo: 1, newNo: null, text: "one" },
    { kind: "del", oldNo: 2, newNo: null, text: "two" },
  ]);
  assert.equal(parsed.maxLineNo, 2);
  assert.equal(parsed.added, 0);
  assert.equal(parsed.removed, 2);
});

test("\\ No newline at end of file: meta row, numbers never advance", () => {
  const raw = [
    "diff --git a/nl.txt b/nl.txt",
    "index 5555555..6666666 100644",
    "--- a/nl.txt",
    "+++ b/nl.txt",
    "@@ -1 +1 @@",
    "-old",
    "\\ No newline at end of file",
    "+new",
    "+tail",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(raw);
  assert.deepEqual(parsed.rows.slice(4), [
    { kind: "hunk", oldNo: 1, newNo: 1, text: "@@ -1 +1 @@" },
    { kind: "del", oldNo: 1, newNo: null, text: "old" },
    { kind: "meta", oldNo: null, newNo: null, text: "\\ No newline at end of file" },
    { kind: "add", oldNo: null, newNo: 1, text: "new" },
    { kind: "add", oldNo: null, newNo: 2, text: "tail" },
  ]);
  assert.equal(parsed.maxLineNo, 2);
});

test("\\ No newline after the last add still lands as meta with exact numbers", () => {
  const raw = [
    "@@ -1 +1 @@",
    "-old",
    "+new",
    "\\ No newline at end of file",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(raw);
  assert.deepEqual(parsed.rows, [
    { kind: "hunk", oldNo: 1, newNo: 1, text: "@@ -1 +1 @@" },
    { kind: "del", oldNo: 1, newNo: null, text: "old" },
    { kind: "add", oldNo: null, newNo: 1, text: "new" },
    { kind: "meta", oldNo: null, newNo: null, text: "\\ No newline at end of file" },
  ]);
  assert.equal(parsed.maxLineNo, 1);
});

test("binary diff: headers and GIT binary patch payload are meta, no code rows", () => {
  const textual = [
    "diff --git a/img.png b/img.png",
    "index 7777777..8888888 100644",
    "Binary files a/img.png and b/img.png differ",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(textual);
  assert.equal(parsed.rows.length, 3);
  assert.ok(parsed.rows.every((r) => r.kind === "meta"));
  assert.equal(parsed.maxLineNo, 0);

  const gitPatch = textual.replace(
    "Binary files a/img.png and b/img.png differ",
    ["GIT binary patch", "literal 10", "cmeq%~$9zCL"].join("\n"),
  );
  const parsed2 = DiffModel.parseUnifiedDiff(gitPatch);
  assert.equal(parsed2.rows.length, 5);
  assert.ok(parsed2.rows.every((r) => r.kind === "meta"));
  assert.equal(parsed2.maxLineNo, 0);
});

test("a second file in one raw diff: ---/+++ of the next file are meta, not del/ctx", () => {
  const raw = [
    "diff --git a/a.txt b/a.txt",
    "--- a/a.txt",
    "+++ b/a.txt",
    "@@ -1 +1 @@",
    "-gone",
    "+here",
    "diff --git b/b.txt b/b.txt",
    "--- a/b.txt",
    "+++ b/b.txt",
    "@@ -5 +5 @@",
    " keep",
  ].join("\n");
  const parsed = DiffModel.parseUnifiedDiff(raw);
  const kinds = parsed.rows.map((r) => r.kind);
  assert.deepEqual(kinds, [
    "meta", "meta", "meta", "hunk", "del", "add",
    "meta", "meta", "meta", "hunk", "ctx",
  ]);
  assert.deepEqual(parsed.rows[10], { kind: "ctx", oldNo: 5, newNo: 5, text: "keep" });
});

test("blank line inside a hunk is a context row on both gutters", () => {
  const parsed = DiffModel.parseUnifiedDiff("@@ -5,3 +5,3 @@\n \nx\n\ny");
  assert.deepEqual(parsed.rows, [
    { kind: "hunk", oldNo: 5, newNo: 5, text: "@@ -5,3 +5,3 @@" },
    { kind: "ctx", oldNo: 5, newNo: 5, text: "" },
    { kind: "ctx", oldNo: 6, newNo: 6, text: "x" },
    { kind: "ctx", oldNo: 7, newNo: 7, text: "" },
    { kind: "ctx", oldNo: 8, newNo: 8, text: "y" },
  ]);
  assert.equal(parsed.maxLineNo, 8);
});

test("input without a trailing newline keeps its last row; trailing newline adds none", () => {
  const withNl = DiffModel.parseUnifiedDiff("@@ -1 +1 @@\n+hi\n");
  const withoutNl = DiffModel.parseUnifiedDiff("@@ -1 +1 @@\n+hi");
  assert.deepEqual(withNl.rows, withoutNl.rows);
  assert.deepEqual(withoutNl.rows, [
    { kind: "hunk", oldNo: 1, newNo: 1, text: "@@ -1 +1 @@" },
    { kind: "add", oldNo: null, newNo: 1, text: "hi" },
  ]);
});

test("empty input parses to an empty diff", () => {
  const parsed = DiffModel.parseUnifiedDiff("");
  assert.deepEqual(parsed, { rows: [], added: 0, removed: 0, maxLineNo: 0 });
});

/* ---- S2: diffRowKey --------------------------------------------------- */

test("row key follows the oracle formula kind:oldNo:newNo:text", () => {
  assert.equal(DiffModel.diffRowKey({ kind: "add", oldNo: null, newNo: 12, text: "}" }), "add::12:}");
  assert.equal(DiffModel.diffRowKey({ kind: "del", oldNo: 9, newNo: null, text: "x" }), "del:9::x");
  assert.equal(DiffModel.diffRowKey({ kind: "ctx", oldNo: 5, newNo: 6, text: "y" }), "ctx:5:6:y");
});

test("identical text at different positions yields different keys", () => {
  const a = DiffModel.diffRowKey({ kind: "add", oldNo: null, newNo: 12, text: "}" });
  const b = DiffModel.diffRowKey({ kind: "add", oldNo: null, newNo: 17, text: "}" });
  assert.notEqual(a, b);
});

test("key is deterministic and independent of the row's position in the array", () => {
  const row = { kind: "del", oldNo: 22, newNo: null, text: "const h = 7;" };
  const solo = DiffModel.diffRowKey(row);
  const parsed = DiffModel.parseUnifiedDiff(RAW_MULTI);
  const idx = parsed.rows.findIndex((r) => r.kind === "del" && r.text === "const h = 7;");
  assert.ok(idx > 0);
  assert.equal(DiffModel.diffRowKey(parsed.rows[idx]), solo);
  assert.equal(DiffModel.diffRowKey(parsed.rows[idx]), DiffModel.diffRowKey(parsed.rows[idx]));
});

/* ---- S3: lineLabel ---------------------------------------------------- */

test("3 contiguous adds + 1 del label as +1–3, -1", () => {
  const rows = [
    { kind: "add", oldNo: null, newNo: 1, text: "a" },
    { kind: "add", oldNo: null, newNo: 2, text: "b" },
    { kind: "add", oldNo: null, newNo: 3, text: "c" },
    { kind: "del", oldNo: 1, newNo: null, text: "d" },
  ];
  assert.equal(DiffModel.lineLabel(rows), "+1–3, -1");
});

test("a single add labels as +12", () => {
  assert.equal(DiffModel.lineLabel([{ kind: "add", oldNo: null, newNo: 12, text: "x" }]), "+12");
});

test("oracle label examples: mixed and non-contiguous selections", () => {
  const delThenSpan = [
    { kind: "del", oldNo: 3, newNo: null, text: "x" },
    { kind: "add", oldNo: null, newNo: 3, text: "y" },
    { kind: "add", oldNo: null, newNo: 4, text: "z" },
  ];
  assert.equal(DiffModel.lineLabel(delThenSpan), "-3, +3–4");

  const gap = [
    { kind: "add", oldNo: null, newNo: 2, text: "a" },
    { kind: "add", oldNo: null, newNo: 10, text: "b" },
  ];
  assert.equal(DiffModel.lineLabel(gap), "+2, +10");
});

test("same-sign rows only merge when consecutive", () => {
  const rows = [
    { kind: "add", oldNo: null, newNo: 1, text: "a" },
    { kind: "add", oldNo: null, newNo: 3, text: "c" },
  ];
  assert.equal(DiffModel.lineLabel(rows), "+1, +3");
  assert.equal(DiffModel.lineLabel([]), "");
});

/* ---- S4: formatComment ------------------------------------------------ */

function rowsForQuote() {
  return [
    { kind: "add", oldNo: null, newNo: 12, text: "alpha" },
    { kind: "add", oldNo: null, newNo: 13, text: "beta" },
    { kind: "del", oldNo: 1, newNo: null, text: "omega" },
  ];
}

test("comment block: repo prefix, label, quoted lines and trimmed note, exactly", () => {
  const out = DiffModel.formatComment({ repo: "engine", path: "src/t.ts", rows: rowsForQuote(), note: "  fix this  " });
  assert.equal(out, "> `engine/src/t.ts` (+12–13, -1)\n> +alpha\n> +beta\n> -omega\n\nfix this");
});

test("repo '.' or absent means the bare path; trailing slashes on repo are stripped", () => {
  const dot = DiffModel.formatComment({ repo: ".", path: "src/t.ts", rows: rowsForQuote(), note: "n" });
  assert.ok(dot.startsWith("> `src/t.ts` ("));
  const absent = DiffModel.formatComment({ path: "src/t.ts", rows: rowsForQuote(), note: "n" });
  assert.ok(absent.startsWith("> `src/t.ts` ("));
  const slash = DiffModel.formatComment({ repo: "engine/", path: "src/t.ts", rows: rowsForQuote(), note: "n" });
  assert.ok(slash.startsWith("> `engine/src/t.ts` ("));
});

test("empty quoted add line becomes '> +'; empty context line keeps its space", () => {
/* The ctx row labels by its new-side number (oracle sign rule), so the
 * run merges into +1–2; its empty captured line keeps the sign space. */
  const out = DiffModel.formatComment({
    repo: "",
    path: "p.txt",
    rows: [
      { kind: "add", oldNo: null, newNo: 1, text: "" },
      { kind: "ctx", oldNo: 2, newNo: 2, text: "" },
    ],
    note: "look",
  });
  assert.equal(out, "> `p.txt` (+1–2)\n> +\n>  \n\nlook");
});

test("HTML in rows or note passes through as plain text, never as markup", () => {
  const out = DiffModel.formatComment({
    repo: "engine",
    path: "x.html",
    rows: [{ kind: "add", oldNo: null, newNo: 7, text: "<img src=x onerror=1>" }],
    note: "<script>alert(1)</script>",
  });
  assert.equal(out, "> `engine/x.html` (+7)\n> +<img src=x onerror=1>\n\n<script>alert(1)</script>");
  assert.ok(!/<(pre|div|span|p|br)\b/i.test(out));
});

/* ---- S5: splitLines + diffHasTwoSides --------------------------------- */

test("split pairs del/add runs row-for-row with null padding; hunk/meta span full", () => {
  const parsed = DiffModel.parseUnifiedDiff(RAW_MULTI);
  parsed.rows.push({ kind: "meta", oldNo: null, newNo: null, text: "\\ No newline at end of file" });
  const split = DiffModel.splitLines(parsed.rows);
  assert.deepEqual(split, [
    { kind: "full", i: 0 },
    { kind: "full", i: 1 },
    { kind: "full", i: 2 },
    { kind: "full", i: 3 },
    { kind: "full", i: 4 },
    { kind: "pair", left: 5, right: 5 },
    { kind: "pair", left: 6, right: 7 },
    { kind: "pair", left: null, right: 8 },
    { kind: "pair", left: 9, right: 9 },
    { kind: "pair", left: 10, right: 10 },
    { kind: "full", i: 11 },
    { kind: "pair", left: 12, right: 12 },
    { kind: "pair", left: 13, right: 13 },
    { kind: "pair", left: 14, right: 15 },
    { kind: "pair", left: 16, right: 16 },
    { kind: "full", i: 17 },
  ]);
});

test("pure-add diff: pairs hold only the right side", () => {
  const parsed = DiffModel.parseUnifiedDiff("@@ -0,0 +1,2 @@\n+a\n+b");
  const split = DiffModel.splitLines(parsed.rows);
  assert.deepEqual(split, [
    { kind: "full", i: 0 },
    { kind: "pair", left: null, right: 1 },
    { kind: "pair", left: null, right: 2 },
  ]);
  assert.equal(DiffModel.diffHasTwoSides(parsed.rows), false);
});

test("pure-del diff has no two sides either; empty rows split to nothing", () => {
  const dels = DiffModel.parseUnifiedDiff("@@ -1,2 +0,0 @@\n-a\n-b");
  assert.equal(DiffModel.diffHasTwoSides(dels.rows), false);
  assert.deepEqual(DiffModel.splitLines([]), []);
});

test("two sides: any context row, or both a del and an add", () => {
  assert.equal(DiffModel.diffHasTwoSides([{ kind: "ctx", oldNo: 1, newNo: 1, text: "x" }]), true);
  assert.equal(
    DiffModel.diffHasTwoSides([
      { kind: "del", oldNo: 1, newNo: null, text: "a" },
      { kind: "add", oldNo: null, newNo: 1, text: "b" },
    ]),
    true,
  );
  assert.equal(DiffModel.diffHasTwoSides([{ kind: "meta", oldNo: null, newNo: null, text: "diff --git" }]), false);
});

/* ---- module shape ------------------------------------------------------ */

test("the module exposes the full API for P132-24/25/27", () => {
  for (const fn of [
    "parseUnifiedDiff",
    "diffRowKey",
    "lineLabel",
    "formatComment",
    "captureDiffLines",
    "displayPath",
    "splitLines",
    "diffHasTwoSides",
  ]) {
    assert.equal(typeof DiffModel[fn], "function", fn);
  }
});

test("captureDiffLines prefixes rows like the oracle", () => {
  assert.deepEqual(DiffModel.captureDiffLines(rowsForQuote()), ["+alpha", "+beta", "-omega"]);
  assert.deepEqual(
    DiffModel.captureDiffLines([{ kind: "ctx", oldNo: 1, newNo: 1, text: "keep" }]),
    [" keep"],
  );
});
