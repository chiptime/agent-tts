/* node --test suite for the P132-24 structured diff render plan.
 *
 * cockpit.js owns fetching and painting (P132-24); the pure part —
 * DiffModel rows → paint descriptors with exact old/new line numbers,
 * sign cells and the gutter width in ch — is exported as
 * `Cockpit.DiffRender.plan` so tests/js can pin it without a browser,
 * the same discipline as TermFind (P132-44).
 *
 * The DOM safety half (textContent escaping, wrap measurement) is the
 * Playwright suite's job (tests/browser/test_diff_render.py). */

const test = require("node:test");
const assert = require("node:assert");

const Cockpit = require("../../src/herdr_brain/static/cockpit.js");
const DiffModel = require("../../src/herdr_brain/static/diff-model.js");

const RAW = [
  "diff --git a/src/app.js b/src/app.js",
  "index 1111111..2222222 100644",
  "--- a/src/app.js",
  "+++ b/src/app.js",
  "@@ -10,3 +10,4 @@ def f() {",
  " const a = 1;",
  "-const b = 2;",
  "+const b = 20;",
  "+const b2 = 21;",
  " const c = 3;",
].join("\n");

/* ---- plan rows ------------------------------------------------------- */

test("plan maps parsed rows to paint descriptors with exact gutters", () => {
  const parsed = DiffModel.parseUnifiedDiff(RAW);
  const plan = Cockpit.DiffRender.plan(parsed);

  /* Non-code rows carry no numbers (the view omits the attributes). */
  assert.deepEqual(
    plan.rows.slice(0, 4).map((r) => r.kind),
    ["header", "header", "header", "header"]
  );
  assert.deepEqual(plan.rows[4], {
    kind: "hunk", old: null, new: null, sign: "", text: "@@ -10,3 +10,4 @@ def f() {",
  });

  /* Code rows: numeric old/new, one-sided null, sign cell per kind. */
  assert.deepEqual(plan.rows[5], { kind: "ctx", old: 10, new: 10, sign: " ", text: "const a = 1;" });
  assert.deepEqual(plan.rows[6], { kind: "del", old: 11, new: null, sign: "-", text: "const b = 2;" });
  assert.deepEqual(plan.rows[7], { kind: "add", old: null, new: 11, sign: "+", text: "const b = 20;" });
  assert.deepEqual(plan.rows[8], { kind: "add", old: null, new: 12, sign: "+", text: "const b2 = 21;" });
  assert.deepEqual(plan.rows[9], { kind: "ctx", old: 12, new: 13, sign: " ", text: "const c = 3;" });
});

test("plan preserves the DiffModel kinds 1:1 (meta becomes the header token)", () => {
  const parsed = DiffModel.parseUnifiedDiff(RAW);
  const plan = Cockpit.DiffRender.plan(parsed);
  const parsedKinds = parsed.rows.map((r) => (r.kind === "meta" ? "header" : r.kind));
  assert.deepEqual(plan.rows.map((r) => r.kind), parsedKinds);
});

test("plan passes text through verbatim (textContent is the painter's job)", () => {
  const hostile = [
    "diff --git a/x.js b/x.js",
    "--- a/x.js",
    "+++ b/x.js",
    "@@ -1,1 +1,2 @@",
    "-<img src=x onerror=alert(1)>",
    "+<script>alert(2)</script>",
  ].join("\n");
  const plan = Cockpit.DiffRender.plan(DiffModel.parseUnifiedDiff(hostile));
  assert.equal(plan.rows[4].text, "<img src=x onerror=alert(1)>");
  assert.equal(plan.rows[5].text, "<script>alert(2)</script>");
});

/* ---- gutter sizing ---------------------------------------------------- */

function planWithMaxLineNo(n) {
  const lines = ["@@ -1,1 +1,1 @@"];
  for (let i = 1; i <= n; i++) lines.push("-l" + i);
  return Cockpit.DiffRender.plan(DiffModel.parseUnifiedDiff(lines.join("\n")));
}

test("gutter width sizes in ch from maxLineNo (min 2ch)", () => {
  assert.equal(planWithMaxLineNo(1050).gutterCh, 4);
  assert.equal(planWithMaxLineNo(100).gutterCh, 3);
  assert.equal(planWithMaxLineNo(99).gutterCh, 2);
  assert.equal(planWithMaxLineNo(8).gutterCh, 2);
  const empty = Cockpit.DiffRender.plan(DiffModel.parseUnifiedDiff(""));
  assert.equal(empty.gutterCh, 2);
  assert.deepEqual(empty.rows, []);
});

test("plan tolerates a null/undefined parse result", () => {
  assert.deepEqual(Cockpit.DiffRender.plan(null).rows, []);
  assert.equal(Cockpit.DiffRender.plan(null).gutterCh, 2);
});

/* ---- scope query (ref/repo preserved on tap and on the way back) ------ */

test("scopeQuery carries the active ref/repo and the tapped path", () => {
  assert.deepEqual(
    Cockpit.DiffRender.scopeQuery({ ref: "abc1234", repo: "engine" }, "src/a.js"),
    { path: "src/a.js", ref: "abc1234", repo: "engine" }
  );
  /* The way back: the scope alone, no path. */
  assert.deepEqual(
    Cockpit.DiffRender.scopeQuery({ ref: "abc1234", repo: null }),
    { ref: "abc1234" }
  );
});

test("scopeQuery omits empty values: the working tree has no ref/repo", () => {
  assert.deepEqual(Cockpit.DiffRender.scopeQuery(null), {});
  assert.deepEqual(Cockpit.DiffRender.scopeQuery({ ref: null, repo: "" }, ""), {});
  assert.deepEqual(
    Cockpit.DiffRender.scopeQuery({ ref: null, repo: null }, "x.js"),
    { path: "x.js" }
  );
  /* A DOM click event is not a scope (the toolbar button passes one). */
  assert.deepEqual(Cockpit.DiffRender.scopeQuery({ type: "click" }), {});
});

/* ---- error detail extraction ------------------------------------------ */

test("errorDetail returns only a readable string reason", () => {
  const { errorDetail } = Cockpit.DiffRender;
  assert.equal(errorDetail({ error: "the requested path escapes the workspace" }),
    "the requested path escapes the workspace");
  assert.equal(errorDetail({ error: null, detail: "boom" }), "boom");
  assert.equal(errorDetail({ detail: { reason: "structured" } }), "");
  assert.equal(errorDetail({ error: 5 }), "");
  assert.equal(errorDetail(null), "");
  assert.equal(errorDetail("<html>Bad gateway</html>"), "");
});
