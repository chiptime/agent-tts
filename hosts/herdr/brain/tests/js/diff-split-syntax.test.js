/* node --test suite for P132-27 (split diff layout).
 *
 * cockpit.js owns fetching and painting; the pure halves are exported so
 * tests/js can pin them without a browser — the same discipline as
 * DiffRender.plan (P132-24) and Cockpit.Split (P132-51):
 *  - Cockpit.DiffSplit: the per-device preference (localStorage with
 *    try/catch) and the layout rule (>= 1280px AND two-sided diff).
 *
 * The real-DOM half (boundingClientRect geometry at 1280x720 and
 * 390x844) is the Playwright
 * suite's job (tests/browser/test_diff_split_syntax.py). */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "src", "herdr_brain", "static");
const read = (name) => fs.readFileSync(path.join(STATIC, name), "utf8");
const requireStatic = (name) => require(path.join(STATIC, name));

const DiffModel = requireStatic("diff-model.js");
const Files = requireStatic("files.js").FilesExplorer;

/* ---- module surface ---------------------------------------------------- */

test("Cockpit.DiffSplit exports the split-layout pure surface", () => {
  const Cockpit = requireStatic("cockpit.js");
  assert.ok(Cockpit.DiffSplit, "Cockpit.DiffSplit namespace exists");
  assert.strictEqual(Cockpit.DiffSplit.MIN_WIDTH, 1280);
  assert.strictEqual(Cockpit.DiffSplit.STORAGE_KEY, "herdr_brain_diff_split");
  for (const fn of ["readPref", "writePref", "resolve"]) {
    assert.strictEqual(typeof Cockpit.DiffSplit[fn], "function", fn);
  }
  /* The pn22-modules contract still holds: the export stays one line. */
  assert.match(read("cockpit.js"), /var api = \{ createCockpit: [^\n]*DiffSplit: \{/);
});

/* ---- Cockpit.DiffSplit: preference + layout rule ------------------------ */

const Cockpit = requireStatic("cockpit.js");
const DiffSplit = Cockpit.DiffSplit;

test("S3: readPref / writePref persist '1'/'0' and survive throwing or absent storage", () => {
  const data = {};
  const ok = { getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v); } };
  assert.strictEqual(DiffSplit.readPref(ok), false);
  DiffSplit.writePref(ok, true);
  assert.strictEqual(data[DiffSplit.STORAGE_KEY], "1");
  assert.strictEqual(DiffSplit.readPref(ok), true);
  DiffSplit.writePref(ok, false);
  assert.strictEqual(data[DiffSplit.STORAGE_KEY], "0");
  assert.strictEqual(DiffSplit.readPref(ok), false);

  const throwing = { getItem: () => { throw new Error("SecurityError"); }, setItem: () => { throw new Error("QuotaExceededError"); } };
  assert.strictEqual(DiffSplit.readPref(throwing), false);
  assert.doesNotThrow(() => DiffSplit.writePref(throwing, true));
  assert.strictEqual(DiffSplit.readPref(null), false);
  assert.doesNotThrow(() => DiffSplit.writePref(null, true));
  assert.strictEqual(DiffSplit.readPref({ getItem: () => "yes" }), false, "only '1' means on");
});

test("S1/S2: resolve splits only with the pref on AND >= 1280px AND a two-sided diff", () => {
  assert.strictEqual(DiffSplit.resolve(true, 1280, true), "split");
  assert.strictEqual(DiffSplit.resolve(true, 1920, true), "split");
  assert.strictEqual(DiffSplit.resolve(true, 1279, true), "unified");
  assert.strictEqual(DiffSplit.resolve(true, 390, true), "unified");
  assert.strictEqual(DiffSplit.resolve(true, undefined, true), "unified");
  assert.strictEqual(DiffSplit.resolve(false, 1280, true), "unified");
  /* S4: a one-sided diff never splits, whatever the preference. */
  assert.strictEqual(DiffSplit.resolve(true, 1280, false), "unified");
  assert.strictEqual(DiffSplit.resolve(true, 1280, undefined), "unified");
});

test("S4: DiffModel.diffHasTwoSides is the one-sided predicate the layout rule consumes", () => {
  const added = DiffModel.parseUnifiedDiff("@@ -0,0 +1,2 @@\n+a\n+b");
  assert.strictEqual(DiffModel.diffHasTwoSides(added.rows), false);
  assert.strictEqual(DiffSplit.resolve(true, 1280, DiffModel.diffHasTwoSides(added.rows)), "unified");
  const deleted = DiffModel.parseUnifiedDiff("@@ -1,2 +0,0 @@\n-a\n-b");
  assert.strictEqual(DiffSplit.resolve(true, 1280, DiffModel.diffHasTwoSides(deleted.rows)), "unified");
  const edited = DiffModel.parseUnifiedDiff("@@ -1,2 +1,2 @@\n-a\n+b\n c");
  assert.strictEqual(DiffSplit.resolve(true, 1280, DiffModel.diffHasTwoSides(edited.rows)), "split");
});

/* ---- static pins: the toggle, its media rule and the i18n keys ---------- */

test("index.html ships #files-diff-split-toggle in the diff head as a type=button aria-pressed toggle", () => {
  const html = read("index.html");
  const at = html.indexOf('id="files-diff-split-toggle"');
  assert.ok(at !== -1, "the toggle exists");
  const tag = html.slice(html.lastIndexOf("<button", at), html.indexOf("</button>", at) + 9);
  assert.match(tag, /^<button id="files-diff-split-toggle" type="button"/);
  assert.match(tag, /aria-pressed="false"/);
  assert.match(tag, /data-i18n-title="files\.diff_split_title"/);
  assert.match(tag, /data-i18n-aria-label="files\.diff_split"/);
  assert.match(tag, /aria-label="[^"]+"/);
  /* Inside the #files-diff head, before the fullscreen button. */
  const diffAt = html.indexOf('<div id="files-diff"');
  const headAt = html.indexOf('<div class="files-viewer-head">', diffAt);
  const fsAt = html.indexOf('id="files-diff-fullscreen"');
  assert.ok(diffAt < headAt && headAt < at && at < fsAt, "toggle sits in the diff head before fullscreen");
  /* Only one toggle in the document. */
  assert.strictEqual(html.split('id="files-diff-split-toggle"').length - 1, 1);
});

test("S2: index.html hides the toggle with @media (max-width: 1279px) { display: none }", () => {
  const html = read("index.html");
  const re = /@media \(max-width:\s*1279px\) \{[^}]*#files-diff-split-toggle \{ display: none; \}/;
  assert.match(html, re);
});

test("index.html carries the split-pair grid CSS and no new var(--panel-2) usage", () => {
  const html = read("index.html");
  assert.match(html, /\.diff-pair \{\s*display: grid;\s*grid-template-columns: minmax\(0, 1fr\) minmax\(0, 1fr\);/);
  assert.match(html, /\.diff-half-new \{[^}]*border-left: 1px solid var\(--line\);/);
  const usages = html.match(/var\(--panel-2\b[^)]*\)/g) || [];
  assert.strictEqual(usages.length, 9, "static-css-pins: exactly 9 var(--panel-2...) usages");
});

test("es and en i18n carry the same files.diff_split keys", () => {
  const es = requireStatic(path.join("i18n", "es.js"));
  const en = requireStatic(path.join("i18n", "en.js"));
  for (const key of ["files.diff_split", "files.diff_split_title"]) {
    assert.ok(es[key], `es has ${key}`);
    assert.ok(en[key], `en has ${key}`);
    assert.notStrictEqual(es[key], en[key], `${key} is translated, not copied`);
  }
});

/* ---- integration: the painter against a small fake DOM ------------------ */

function makeNode(tag, text) {
  if (tag === "#text") return { nodeType: 3, text: String(text), get textContent() { return this.text; } };
  const classes = new Set();
  const el = {
    nodeType: 1, tagName: String(tag || "div").toUpperCase(), children: [], parentNode: null, _text: "",
    attrs: {}, listeners: {},
    style: {
      props: {},
      setProperty(k, v) { this.props[k] = String(v); },
      getPropertyValue(k) { return this.props[k] || ""; },
      removeProperty(k) { delete this.props[k]; },
    },
    classList: {
      add: (...c) => c.forEach((x) => classes.add(x)),
      remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle(c, force) {
        const on = force === undefined ? !classes.has(c) : !!force;
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
      contains: (c) => classes.has(c),
    },
    get className() { return [...classes].join(" "); },
    set className(v) { classes.clear(); String(v).split(/\s+/).filter(Boolean).forEach((x) => classes.add(x)); },
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
    set textContent(v) { this.children.forEach((c) => { c.parentNode = null; }); this.children = []; this._text = String(v); },
    appendChild(c) {
      if (c._fragment) { c.children.slice().forEach((x) => this.appendChild(x)); c.children = []; return c; }
      c.parentNode = this; this.children.push(c); return c;
    },
    insertBefore(n, ref) {
      n.parentNode = this;
      const at = ref ? this.children.indexOf(ref) : -1;
      if (at === -1) this.children.push(n); else this.children.splice(at, 0, n);
      return n;
    },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    click() { (this.listeners.click || []).forEach((fn) => fn({ type: "click", preventDefault() {} })); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  return el;
}

function descendants(el) {
  return el.children.flatMap((c) => (c.nodeType === 1 ? [c, ...descendants(c)] : []));
}
const byClass = (el, cls) => descendants(el).filter((n) => n.classList.contains(cls));

function fakeEnv(width, initialStore) {
  const els = {};
  const store = { ...(initialStore || {}) };
  const winListeners = {};
  globalThis.window = globalThis;
  globalThis.innerWidth = width;
  globalThis.addEventListener = (ev, fn) => { (winListeners[ev] ||= []).push(fn); };
  globalThis.document = {
    getElementById: (id) => (els[id] ||= makeNode("div")),
    querySelector: (sel) => (els[sel] ||= makeNode("div")),
    querySelectorAll: () => [],
    createElement: (tag) => makeNode(tag),
    createTextNode: (text) => makeNode("#text", text),
    createDocumentFragment: () => { const f = makeNode("#fragment"); f._fragment = true; return f; },
    addEventListener() {},
    body: makeNode("body"), documentElement: makeNode("html"), head: makeNode("head"),
    currentScript: null, baseURI: "http://localhost/",
  };
  globalThis.localStorage = {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: (k) => { delete store[k]; },
  };
  globalThis.DiffModel = DiffModel;
  globalThis.FilesExplorer = Files;
  return {
    els, store,
    resize(w) { globalThis.innerWidth = w; (winListeners.resize || []).forEach((fn) => fn({ type: "resize" })); },
  };
}

const MIXED_PY = [
  "diff --git a/src/app.py b/src/app.py",
  "index 1111111..2222222 100644",
  "--- a/src/app.py",
  "+++ b/src/app.py",
  "@@ -10,4 +10,4 @@ def one():",
  " def one(self, count=42):  # greeting",
  "-old = 'alpha'",
  "+new = 'alpha' + str(7)",
  "-removed second",
  " return True",
].join("\n");
const NEW_PY = [
  "diff --git a/src/fresh.py b/src/fresh.py",
  "new file mode 100644",
  "--- /dev/null",
  "+++ b/src/fresh.py",
  "@@ -0,0 +1,2 @@",
  "+def fresh():",
  "+    return 'new'",
].join("\n");

function payload(diff) {
  return { available: true, is_git_repo: true, entries: [], commits: [], diff, truncated: false, ref: null };
}

async function bootDiff(env, diff, { width = 1280 } = {}) {
  delete require.cache[require.resolve(path.join(STATIC, "cockpit.js"))];
  const CockpitModule = require(path.join(STATIC, "cockpit.js"));
  const api = CockpitModule.createCockpit({
    t: (k) => k,
    readFetch: (url) => {
      const body = url.startsWith("/workspace/changes") ? payload(diff) : { available: false };
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
    },
    maybeOfferPairing: () => {}, attachReplay: () => {}, paintRunsInto: () => {},
    safeRender: (_n, fn) => fn(), mermaidViewer: null, reader: null,
    chip: makeNode("chip"), replyKeys: makeNode("replyKeys"), TAB_KEY: "herdr-brain-agent-tab",
    syncGlanceReplay: () => {}, prepareReaderControls: () => {},
    herdRowMatches: () => false, agentDisplayName: () => "?", formatContextWindow: () => "",
    selectedPane: () => "w1:p1", lastEffectivePane: () => "w1:p1", lastView: () => null,
  });
  env.els["files-changes"].click();
  await new Promise((r) => setTimeout(r, 0));
  await new Promise((r) => setTimeout(r, 0));
  return { api, content: env.els["files-diff-content"], toggle: env.els["files-diff-split-toggle"] };
}

test("S1: at 1280px the toggle splits the painted diff into aligned pairs and re-renders on toggle", async () => {
  const env = fakeEnv(1280);
  const { content, toggle } = await bootDiff(env, MIXED_PY);
  /* Default: unified rows, toggle present and off. */
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
  assert.ok(byClass(content, "diff-row").length > 0);
  assert.strictEqual(byClass(content, "diff-pair").length, 0);
  assert.strictEqual(content.classList.contains("diff-split"), false);

  toggle.click();
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "true");
  assert.strictEqual(env.store[DiffSplit.STORAGE_KEY], "1");
  assert.strictEqual(content.classList.contains("diff-split"), true);
  const pairs = byClass(content, "diff-pair");
  assert.strictEqual(pairs.length, 4, "ctx + del/add + del/pad + ctx");
  assert.strictEqual(byClass(content, "diff-row").length, 0, "no unified rows while split");
  /* Pair 1: the del/add pair, old on the left, new on the right. */
  const halves = pairs[1].children;
  assert.strictEqual(halves.length, 2);
  assert.ok(halves[0].classList.contains("diff-half-old") && halves[0].classList.contains("diff-line-del"));
  assert.ok(halves[1].classList.contains("diff-half-new") && halves[1].classList.contains("diff-line-add"));
  assert.strictEqual(halves[0].getAttribute("data-old"), "11");
  assert.strictEqual(halves[1].getAttribute("data-new"), "11");
  assert.strictEqual(byClass(halves[0], "diff-code")[0].textContent, "old = 'alpha'");
  assert.strictEqual(byClass(halves[1], "diff-code")[0].textContent, "new = 'alpha' + str(7)");
  /* Pair 2: a lone del gets an empty padding cell on the new side. */
  assert.ok(pairs[2].children[0].classList.contains("diff-line-del"));
  assert.ok(pairs[2].children[1].classList.contains("diff-half-empty"));
  assert.strictEqual(pairs[2].children[1].textContent, "");
  /* Hunk and header rows still span the full width as plain lines. */
  assert.strictEqual(byClass(content, "diff-line-hunk").length, 1);
  assert.strictEqual(byClass(content, "diff-line-header").length, 4);
  /* The gutter width is set once per paint. */
  assert.strictEqual(content.style.getPropertyValue("--diff-gutter-ch"), "2ch");

  toggle.click();
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
  assert.strictEqual(env.store[DiffSplit.STORAGE_KEY], "0");
  assert.strictEqual(byClass(content, "diff-pair").length, 0);
  assert.ok(byClass(content, "diff-row").length > 0);
});

test("S3: a stored preference is restored at boot (wide) and a resize across 1280px re-renders", async () => {
  const env = fakeEnv(1280, { [DiffSplit.STORAGE_KEY]: "1" });
  const { toggle } = await bootDiff(env, MIXED_PY);
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "true", "restored before any paint");
  const content = env.els["files-diff-content"];
  assert.strictEqual(byClass(content, "diff-pair").length, 4, "split on the first paint");

  env.resize(390);
  assert.strictEqual(byClass(content, "diff-pair").length, 0, "S2: below 1280px the same diff is unified");
  assert.ok(byClass(content, "diff-row").length > 0);
  assert.strictEqual(content.classList.contains("diff-split"), false);
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "true", "the preference itself is untouched");

  env.resize(1280);
  assert.strictEqual(byClass(content, "diff-pair").length, 4, "back above 1280px it splits again");

  /* A resize that stays on the same side of the threshold is a no-op. */
  env.els["files-diff-content"]._marker = true;
  env.resize(1400);
  assert.strictEqual(env.els["files-diff-content"]._marker, true, "no re-render inside the same viewport class");
});

test("S2: with the preference on, a phone-width boot never splits", async () => {
  const env = fakeEnv(390, { [DiffSplit.STORAGE_KEY]: "1" });
  const { content, toggle } = await bootDiff(env, MIXED_PY, { width: 390 });
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "true");
  assert.strictEqual(byClass(content, "diff-pair").length, 0);
  assert.ok(byClass(content, "diff-row").length > 0);
  assert.strictEqual(content.classList.contains("diff-split"), false);
});

test("S4: a new-file (add-only) diff stays unified even with split active at 1280px", async () => {
  const env = fakeEnv(1280, { [DiffSplit.STORAGE_KEY]: "1" });
  const { content, toggle } = await bootDiff(env, NEW_PY);
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "true");
  assert.strictEqual(byClass(content, "diff-pair").length, 0, "one-sided: no pairs");
  assert.strictEqual(content.classList.contains("diff-split"), false);
  const rows = byClass(content, "diff-row");
  assert.strictEqual(rows.length, 2);
  assert.ok(rows.every((r) => r.classList.contains("diff-line-add")));
});

