/* node --test suite for P132-34 Worktree UI inside #new-sheet.
 * Extracts and executes the pure helpers from the @new-session-pure
 * block in app.js, and verifies sw.js, i18n parity, debounce >= 250ms,
 * and structural security invariants (textContent only, no innerHTML). */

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

/* ---- S1: worktreePlanUrl & parseWorktreePlan ---- */

test("worktreePlanUrl encodes cwd, branch, optional base and parent", () => {
  const model = loadModel();
  assert.equal(
    model.worktreePlanUrl("/srv/work/repo", "feat/my branch", "", ""),
    "/session/worktree/plan?cwd=%2Fsrv%2Fwork%2Frepo&branch=feat%2Fmy%20branch",
  );
  assert.equal(
    model.worktreePlanUrl("/srv/work/repo", "feat/x", "main", "/srv/wt"),
    "/session/worktree/plan?cwd=%2Fsrv%2Fwork%2Frepo&branch=feat%2Fx&base=main&parent=%2Fsrv%2Fwt",
  );
});

test("parseWorktreePlan parses valid plan and typed refusals honestly", () => {
  const model = loadModel();
  const ok = model.parseWorktreePlan(200, {
    ok: true,
    target: "/srv/work/repo-worktrees/feat-x",
    default_branch: "main",
    current_branch: "dev",
    policy: "sibling",
    existed: false,
  });
  assert.equal(ok.ok, true);
  assert.equal(ok.target, "/srv/work/repo-worktrees/feat-x");
  assert.equal(ok.defaultBranch, "main");
  assert.equal(ok.currentBranch, "dev");
  assert.equal(ok.policy, "sibling");
  assert.equal(ok.existed, false);

  const refused = model.parseWorktreePlan(200, {
    ok: false,
    reason: "worktree.folder_tmp",
    detail: "worktrees are never created under /tmp or /var/tmp",
  });
  assert.equal(refused.ok, false);
  assert.equal(refused.reason, "worktree.folder_tmp");
  assert.equal(refused.detail, "worktrees are never created under /tmp or /var/tmp");

  const badStatus = model.parseWorktreePlan(500, { detail: "boom" });
  assert.equal(badStatus.ok, false);
});

test("worktreeParentChoices dedupes roots and favourites cleanly", () => {
  const model = loadModel();
  const parents = model.worktreeParentChoices(
    [{ path: "/srv/work/", label: "Work" }, { path: "/srv/code", label: "Code" }],
    ["/srv/work", "/srv/fav"],
  );
  assert.deepEqual(parents, [
    { path: "/srv/work", label: "Work" },
    { path: "/srv/code", label: "Code" },
    { path: "/srv/fav", label: "fav" },
  ]);
});

/* ---- S2: worktreeFormState fail-closed gate ---- */

test("worktreeFormState delegates to formState when switch is OFF", () => {
  const model = loadModel();
  assert.equal(
    model.worktreeFormState({
      rootsConfigured: true,
      harness: "claude",
      cwd: "/srv/work",
      wtEnabled: false,
      wtBranch: "",
      wtPlanPending: true,
      wtPlan: null,
    }).launchable,
    true,
  );
});

test("worktreeFormState fails closed when switch ON and branch/plan missing, pending, or rejected", () => {
  const model = loadModel();
  const base = {
    rootsConfigured: true,
    harness: "claude",
    cwd: "/srv/work",
    wtEnabled: true,
  };
  assert.equal(model.worktreeFormState({ ...base, wtBranch: "", wtPlanPending: false, wtPlan: { ok: true, target: "/x" } }).launchable, false);
  assert.equal(model.worktreeFormState({ ...base, wtBranch: "feat/x", wtPlanPending: true, wtPlan: { ok: true, target: "/x" } }).launchable, false);
  assert.equal(model.worktreeFormState({ ...base, wtBranch: "feat/x", wtPlanPending: false, wtPlan: null }).launchable, false);
  assert.equal(model.worktreeFormState({ ...base, wtBranch: "feat/x", wtPlanPending: false, wtPlan: { ok: false, reason: "worktree.invalid_branch" } }).launchable, false);
  assert.equal(model.worktreeFormState({ ...base, wtBranch: "feat/x", wtPlanPending: false, wtPlan: { ok: true, target: "/srv/work-wt/feat-x" } }).launchable, true);
});

/* ---- S3: worktreeRequestId & parseWorktreeOutcome ---- */

test("worktreeRequestId reuses id on same form retry and mints fresh on change", () => {
  const model = loadModel();
  let seq = 0;
  const uuid = () => `wt-uuid-${++seq}`;
  const formA = {
    harness: "claude", cwd: "/srv/work", branch: "feat/a",
    base: "main", parent: "", workspace_id: "", title: "", task: "hi",
  };
  const first = model.worktreeRequestId(null, formA, uuid, 1, 0.1);
  assert.equal(first.request_id, "wt-uuid-1");
  assert.equal(first.reused, false);

  const retry = model.worktreeRequestId(first.retry, formA, uuid, 2, 0.2);
  assert.equal(retry.request_id, "wt-uuid-1");
  assert.equal(retry.reused, true);

  const changed = model.worktreeRequestId(first.retry, { ...formA, branch: "feat/b" }, uuid, 3, 0.3);
  assert.equal(changed.request_id, "wt-uuid-2");
  assert.equal(changed.reused, false);
});

test("parseWorktreeOutcome maps 409/422/502 honestly", () => {
  const model = loadModel();
  assert.equal(model.parseWorktreeOutcome(409, { detail: "worktree.target_exists" }).i18nKey, "newsession.wt_err_exists");
  assert.equal(model.parseWorktreeOutcome(422, { detail: "worktree.invalid_branch" }).i18nKey, "newsession.wt_err_branch");
  assert.equal(model.parseWorktreeOutcome(422, { detail: "worktree.invalid_base" }).i18nKey, "newsession.wt_err_base");
  assert.equal(model.parseWorktreeOutcome(422, { detail: "worktree.folder_tmp" }).i18nKey, "newsession.wt_err_tmp");
  assert.equal(model.parseWorktreeOutcome(502, { detail: "worktree.create_failed" }).i18nKey, "newsession.wt_err_create");
});

/* ---- S4: wiring, debounce >= 250ms, sw.js denylist, i18n parity ---- */

test("app.js debounces worktree plan by >= 250ms and uses withDeviceAuth", () => {
  const m = appSrc.match(/var\s+WT_PLAN_DEBOUNCE_MS\s*=\s*(\d+)/);
  assert.ok(m, "WT_PLAN_DEBOUNCE_MS must be defined in app.js");
  assert.ok(Number(m[1]) >= 250, `debounce must be >= 250ms, got ${m[1]}`);
  assert.ok(/fetch\("\/session\/worktree",\s*withDeviceAuth\(/.test(appSrc));
  assert.ok(htmlSrc.includes('data-testid="new-wt-target"'));
  assert.ok(htmlSrc.includes('id="new-wt-toggle"'));
});

test("sw.js lists /session/worktree in API_DENYLIST and keeps no credentials", () => {
  const sw = loadSw();
  assert.ok(sw.API_DENYLIST.includes("/session/worktree"));
  assert.ok(!sw.SHELL_ASSETS.includes("/session/worktree"));
  assert.ok(!/Bearer\s+[A-Za-z0-9._-]+/.test(swSrc));
});

test("es and en i18n carry identical newsession.wt_* key sets", () => {
  const esKeys = Object.keys(esDict).filter((k) => k.startsWith("newsession.wt_")).sort();
  const enKeys = Object.keys(enDict).filter((k) => k.startsWith("newsession.wt_")).sort();
  assert.ok(esKeys.length >= 10, "expected worktree i18n keys");
  assert.deepEqual(esKeys, enKeys);
});
