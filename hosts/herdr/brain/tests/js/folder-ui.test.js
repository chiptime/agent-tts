/* node --test suite for P132-36 folder UX (favourites + typeahead combobox)
 * inside #new-sheet. Extracts and executes the pure helpers from the
 * @new-session-pure block in app.js, and verifies sw.js, i18n parity, and
 * structural security invariants. */

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const htmlSrc = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");
const swSrc = fs.readFileSync(path.join(staticDir, "sw.js"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

function loadSw() {
  const prevSelf = global.self;
  global.self = {
    location: { origin: "https://brain.local" },
    addEventListener: () => {},
  };
  try {
    const swPath = path.join(staticDir, "sw.js");
    delete require.cache[swPath];
    return require(swPath);
  } finally {
    if (prevSelf === undefined) delete global.self;
    else global.self = prevSelf;
  }
}

function loadModel() {
  const START = "/* @new-session-pure-start */";
  const END = "/* @new-session-pure-end */";
  const start = appSrc.indexOf(START);
  const end = appSrc.indexOf(END);
  assert.notEqual(start, -1, "app.js must mark the pure model block");
  assert.notEqual(end, -1, "app.js must close the pure model block");
  const block = appSrc.slice(start + START.length, end);
  return new Function(block + "\nreturn newSessionModel();")();
}

/* ---- S1: folderSections separates favourites cleanly ---- */

test("folderSections puts starred roots/recents into favourites and omits duplicates", () => {
  const model = loadModel();
  const sections = model.folderSections(
    [
      { path: "/srv/work", label: "Trabajo" },
      { path: "/srv/other", label: "" },
    ],
    [
      { cwd: "/srv/work/alpha" },
      { cwd: "/srv/work/beta" },
    ],
    ["/srv/work/alpha", "/srv/work/"],
  );
  assert.deepEqual(sections.favourites, [
    { path: "/srv/work/alpha", label: "alpha", kind: "favourite", starred: true },
    { path: "/srv/work", label: "Trabajo", kind: "favourite", starred: true },
  ]);
  assert.deepEqual(sections.roots, [
    { path: "/srv/other", label: "other", kind: "root", starred: false, starrable: true },
  ]);
  assert.deepEqual(sections.recents, [
    { path: "/srv/work/beta", label: "beta", kind: "recent", starred: false, starrable: true },
  ]);
});

test("folderSections keeps stale favourites (not in roots/recents) so operator can unstar them", () => {
  const model = loadModel();
  const sections = model.folderSections(
    [{ path: "/srv/work", label: "Work" }],
    [],
    ["/srv/gone/project"],
  );
  assert.deepEqual(sections.favourites, [
    { path: "/srv/gone/project", label: "project", kind: "favourite", starred: true },
  ]);
  assert.equal(sections.roots.length, 1);
  assert.equal(sections.recents.length, 0);
});

test("folderSections un-starring returns folder to recents or roots cleanly", () => {
  const model = loadModel();
  const roots = [{ path: "/srv/work", label: "Work" }];
  const recents = [{ cwd: "/srv/work/app" }];
  const withFav = model.folderSections(roots, recents, ["/srv/work/app"]);
  assert.equal(withFav.favourites.length, 1);
  assert.equal(withFav.recents.length, 0);

  const withoutFav = model.folderSections(roots, recents, []);
  assert.equal(withoutFav.favourites.length, 0);
  assert.equal(withoutFav.recents.length, 1);
  assert.equal(withoutFav.recents[0].path, "/srv/work/app");
  assert.equal(withoutFav.recents[0].starrable, true);
});

/* ---- S1: parseStarOutcome handles ok, 409, 422, network errors ---- */

test("parseStarOutcome maps server outcomes honestly", () => {
  const model = loadModel();
  assert.deepEqual(
    model.parseStarOutcome(200, { favourites: ["/srv/a"], starred: true }),
    { ok: true, favourites: ["/srv/a"], starred: true },
  );
  assert.deepEqual(
    model.parseStarOutcome(409, { detail: "favourites_full" }),
    { ok: false, code: "favourites_full", i18nKey: "newsession.fav_full" },
  );
  assert.deepEqual(
    model.parseStarOutcome(422, { detail: "folders.unknown" }),
    { ok: false, code: "folders.unknown", i18nKey: "newsession.fav_unknown" },
  );
  assert.deepEqual(
    model.parseStarOutcome(500, { detail: "boom" }),
    { ok: false, code: "error", i18nKey: "newsession.fav_failed" },
  );
  assert.deepEqual(
    model.parseStarOutcome(200, { favourites: "not-an-array" }),
    { ok: false, code: "error", i18nKey: "newsession.fav_failed" },
  );
});

/* ---- S2: completeRows shapes typeahead responses safely ---- */

test("completeRows drops malformed rows and preserves truncated flag", () => {
  const model = loadModel();
  const parsed = model.completeRows({
    folders: [
      { name: "alpha", path: "/srv/work/alpha" },
      { name: "", path: "/srv/work/beta" },
      { name: "bad" },
      null,
    ],
    truncated: true,
  });
  assert.deepEqual(parsed, {
    folders: [
      { name: "alpha", path: "/srv/work/alpha" },
      { name: "beta", path: "/srv/work/beta" },
    ],
    truncated: true,
  });
  assert.deepEqual(model.completeRows(null), { folders: [], truncated: false });
});

/* ---- S3: isCwdStillOffered detects disappearing cwd ---- */

test("isCwdStillOffered checks favourites, roots, recents, and spaces", () => {
  const model = loadModel();
  const sections = model.folderSections(
    [{ path: "/srv/work", label: "Work" }],
    [{ cwd: "/srv/work/app" }],
    ["/srv/pinned"],
  );
  const spaces = [{ workspace_id: "w1", label: "Main", cwd: "/srv/space", pickable: true }];
  assert.equal(model.isCwdStillOffered("/srv/work", sections, spaces), true);
  assert.equal(model.isCwdStillOffered("/srv/work/app", sections, spaces), true);
  assert.equal(model.isCwdStillOffered("/srv/pinned", sections, spaces), true);
  assert.equal(model.isCwdStillOffered("/srv/space", sections, spaces), true);
  assert.equal(model.isCwdStillOffered("/srv/gone", sections, spaces), false);
  assert.equal(model.isCwdStillOffered("", sections, spaces), false);
});

/* ---- S4: sw.js denylist, i18n parity, HTML combobox semantics ---- */

test("sw.js API_DENYLIST includes /session/folders prefix", () => {
  const sw = loadSw();
  assert.ok(
    sw.API_DENYLIST.includes("/session/folders"),
    "sw.js API_DENYLIST must contain /session/folders",
  );
});

test("i18n es and en define all P132-36 folder UX keys", () => {
  const keys = [
    "newsession.folder_favourites",
    "newsession.folder_placeholder",
    "newsession.folder_suggestions",
    "newsession.fav_add",
    "newsession.fav_remove",
    "newsession.fav_full",
    "newsession.fav_unknown",
    "newsession.fav_failed",
  ];
  for (const key of keys) {
    assert.equal(typeof esDict[key], "string", `missing es key: ${key}`);
    assert.ok(esDict[key].length > 0, `empty es key: ${key}`);
    assert.equal(typeof enDict[key], "string", `missing en key: ${key}`);
    assert.ok(enDict[key].length > 0, `empty en key: ${key}`);
  }
});

test("index.html declares combobox markup for #new-folder-input", () => {
  assert.match(htmlSrc, /id="new-folder-input"[^>]*role="combobox"/);
  assert.match(htmlSrc, /id="new-folder-input"[^>]*aria-expanded="false"/);
  assert.match(htmlSrc, /id="new-folder-input"[^>]*aria-controls="new-folder-listbox"/);
  assert.match(htmlSrc, /id="new-folder-listbox"[^>]*role="listbox"/);
});

test("app.js never calls /session/folders/complete inside refreshNewSheet or openNewSheet", () => {
  const openStart = appSrc.indexOf("function openNewSheet()");
  const closeStart = appSrc.indexOf("function closeNewSheet()");
  const refreshStart = appSrc.indexOf("function refreshNewSheet()");
  const harnessesStart = appSrc.indexOf("function renderNewHarnesses(");
  assert.ok(openStart > 0 && closeStart > openStart);
  assert.ok(refreshStart > 0 && harnessesStart > refreshStart);
  const openBody = appSrc.slice(openStart, closeStart);
  const refreshBody = appSrc.slice(refreshStart, harnessesStart);
  assert.doesNotMatch(openBody, /\/session\/folders\/complete/);
  assert.doesNotMatch(refreshBody, /\/session\/folders\/complete/);
});
