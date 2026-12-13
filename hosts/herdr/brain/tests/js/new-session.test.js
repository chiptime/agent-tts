/* node --test suite for the "New" session sheet (parity-f7c S1, doc 03
 * §1–§2 — the PWA half).
 *
 * app.js is a single browser-only IIFE that node --test cannot load, so
 * the sheet's PURE model (folder list building, form validation gating
 * the Launch button, the destructive-task guard wiring) lives in one
 * explicitly marked block that this file extracts and evaluates — the
 * same discipline as the wiring suites, extended with real execution of
 * the pure parts. The DOM wiring itself is pinned by shape: the sheet
 * must post /session/new through withDeviceAuth, reuse the composer's
 * destructive second tap (reply.destructive_confirm) and ride the dock
 * launcher functions for the shortcuts, never a duplicate flow. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const htmlSrc = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

/* ---- extract and evaluate the pure block ---- */

function loadModel() {
  const START = "/* @new-session-pure-start */";
  const END = "/* @new-session-pure-end */";
  const start = appSrc.indexOf(START);
  const end = appSrc.indexOf(END);
  assert.notEqual(start, -1, "app.js must mark the pure model block");
  assert.notEqual(end, -1, "app.js must close the pure model block");
  const block = appSrc.slice(start + START.length, end);
  /* The block declares the factory; evaluate it and build the model. */
  const factory = new Function(block + "\nreturn newSessionModel();");
  return factory();
}

const model = loadModel();

/* ---- folderChoices: roots + recents, deduped, labeled ---- */

test("roots render with explicit labels, basename fallback", () => {
  const choices = model.folderChoices(
    [
      { path: "/srv/work", label: "Trabajo" },
      { path: "/srv/code/personal", label: "" },
    ],
    [],
  );
  assert.deepEqual(choices.roots, [
    { path: "/srv/work", label: "Trabajo", kind: "root" },
    { path: "/srv/code/personal", label: "personal", kind: "root" },
  ]);
  assert.deepEqual(choices.recents, []);
});

test("recents are deduped and a recent equal to a root is not repeated", () => {
  const choices = model.folderChoices(
    [{ path: "/srv/work", label: "" }],
    [
      { cwd: "/srv/work" },            // already a root: dropped
      { cwd: "/srv/work/proj" },
      { cwd: "/srv/work/proj" },       // duplicate: kept once
      { cwd: "/srv/other" },           // server already filtered, but a
                                       // proxy could lie: kept as-is (the
                                       // server re-validates on launch)
    ],
  );
  assert.deepEqual(choices.recents, [
    { path: "/srv/work/proj", label: "proj", kind: "recent" },
    { path: "/srv/other", label: "other", kind: "recent" },
  ]);
});

test("malformed rows never become buttons", () => {
  const choices = model.folderChoices(
    [{ path: "/srv/ok", label: "" }, { label: "no path" }, "junk"],
    [{ cwd: "" }, 7, null, { cwd: "/srv/ok/deep" }],
  );
  assert.deepEqual(choices.roots, [{ path: "/srv/ok", label: "ok", kind: "root" }]);
  assert.deepEqual(choices.recents, [
    { path: "/srv/ok/deep", label: "deep", kind: "recent" },
  ]);
});

/* ---- formState: the Launch button gate ---- */

test("launch requires a harness and a cwd", () => {
  assert.equal(model.formState({ harness: "", cwd: "" }).launchable, false);
  assert.equal(model.formState({ harness: "claude", cwd: "" }).launchable, false);
  assert.equal(model.formState({ harness: "", cwd: "/srv/work" }).launchable, false);
  assert.equal(
    model.formState({ harness: "claude", cwd: "/srv/work" }).launchable,
    true,
  );
  /* No roots configured: nothing can be launched from the sheet, no
   * matter what the client thinks it selected. */
  assert.equal(
    model.formState({ harness: "claude", cwd: "/srv/work", rootsConfigured: false })
      .launchable,
    false,
  );
});

/* ---- taskGuard: the destructive second tap, same as the composer ---- */

test("a clean task needs no confirm", () => {
  const guard = model.taskGuard("corre los tests", (t) => (/rm -rf/.test(t) ? "rm -rf" : null));
  assert.deepEqual(guard, { confirm: false });
});

test("a destructive task demands the second tap with the match", () => {
  const guard = model.taskGuard("rm -rf /srv/work", (t) => (/rm -rf/.test(t) ? "rm -rf" : null));
  assert.deepEqual(guard, { confirm: true, match: "rm -rf" });
});

test("an empty task and a missing analyzer never block the launch", () => {
  assert.deepEqual(model.taskGuard("", (t) => "always"), { confirm: false });
  assert.deepEqual(model.taskGuard("   ", (t) => "always"), { confirm: false });
  assert.deepEqual(model.taskGuard("rm -rf /", null), { confirm: false });
});

/* ---- mintRequestId: one id per launch tap (S2, doc 03 §4) ---- */

test("the request id rides crypto's uuid when the page offers one", () => {
  assert.equal(
    model.mintRequestId(() => "11111111-2222-4333-8444-555555555555", 1000, 0.5),
    "11111111-2222-4333-8444-555555555555",
  );
});

test("a missing or throwing randomUUID falls back to time+random", () => {
  /* 1000 → "rs" and 0.5 → "0.i" in base 36: the fallback is a plain
   * ns-<time>-<rand> shape — client-uniqueness is all idempotency
   * needs, not cryptographic identity. */
  assert.equal(model.mintRequestId(null, 1000, 0.5), "ns-rs-i");
  assert.equal(
    model.mintRequestId(() => { throw new Error("insecure context"); }, 1000, 0.5),
    "ns-rs-i",
  );
});

/* ---- resumeRequestId: same-operation retry reuses the id (S4, doc 14) ---- */

test("a retry of the same resume operation reuses its request id", () => {
  let n = 0;
  const uuid = () => "u" + ++n;
  const first = model.resumeRequestId(null, "abc-123", uuid, 1000, 0.5);
  assert.equal(first.reused, false);
  assert.equal(first.request_id, "u1");
  const again = model.resumeRequestId(first.retry, "abc-123", uuid, 2000, 0.25);
  assert.deepEqual(again, { request_id: "u1", retry: first.retry, reused: true });
});

test("a different session or a cleared retry starts a NEW explicit operation", () => {
  let n = 0;
  const uuid = () => "u" + (++n);
  const prior = { session_id: "abc-123", request_id: "held-elsewhere" };
  const other = model.resumeRequestId(prior, "def-456", uuid, 1000, 0.5);
  assert.equal(other.reused, false);
  assert.equal(other.request_id, "u1");
  assert.deepEqual(other.retry, { session_id: "def-456", request_id: "u1" });
  const cleared = model.resumeRequestId(null, "abc-123", uuid, 1000, 0.5);
  assert.equal(cleared.reused, false);
  assert.equal(cleared.request_id, "u2");
  assert.deepEqual(cleared.retry, { session_id: "abc-123", request_id: "u2" });
});

test("a malformed retry entry never freezes the id", () => {
  for (const state of [
    null, undefined, 7, {},
    { session_id: "abc" },
    { session_id: "abc-123", request_id: "" },
    { session_id: "abc-123", request_id: 7 },
  ]) {
    const op = model.resumeRequestId(state, "abc-123", null, 1000, 0.5);
    assert.equal(op.reused, false);
    assert.equal(op.request_id, "ns-rs-i");
  }
});

/* ---- resumeRows: the "Retomar" list (parity-f7c S3) ---- */

test("resume rows keep well-formed sessions and drop malformed ones", () => {
  const rows = model.resumeRows([
    { session_id: "abc-123", title: "Fix login", cwd: "/srv/work/api" },
    { session_id: "def-456", title: "", cwd: "/srv/other" },  // label falls back
    { session_id: "", title: "x", cwd: "/srv" },              // no id: dropped
    { title: "no id", cwd: "/srv" },                          // dropped
    null, "junk", 7,                                           // dropped
    { session_id: "ghi-789" },                                 // no cwd: kept, empty cwd
  ]);
  assert.deepEqual(rows, [
    { session_id: "abc-123", label: "Fix login", cwd: "/srv/work/api" },
    { session_id: "def-456", label: "other · def-456", cwd: "/srv/other" },
    { session_id: "ghi-789", label: "ghi-789", cwd: "" },
  ]);
});

test("the fallback label uses the folder name and a short id", () => {
  const rows = model.resumeRows([
    { session_id: "0123456789abcdef", cwd: "/srv/work/deep/proj" },
  ]);
  assert.equal(rows[0].label, "proj · 01234567");
});

test("a title is trimmed before it wins over the fallback", () => {
  const rows = model.resumeRows([
    { session_id: "abc", title: "   ", cwd: "/srv/x" },
    { session_id: "def", title: "  Kept  ", cwd: "/srv/x" },
  ]);
  assert.equal(rows[0].label, "x · abc");
  assert.equal(rows[1].label, "Kept");
});

/* ---- launchRequestId: a retried launch is one tab (PN-17 S1) ---- */

const LAUNCH_FORM = {
  harness: "claude",
  cwd: "/srv/work",
  workspace_id: "",
  title: "",
  task: "corre los tests",
};

test("a retry of the same launch reuses its request id", () => {
  let n = 0;
  const uuid = () => "l" + ++n;
  const first = model.launchRequestId(null, LAUNCH_FORM, uuid, 1000, 0.5);
  assert.equal(first.reused, false);
  assert.equal(first.request_id, "l1");
  const again = model.launchRequestId(
    first.retry,
    { ...LAUNCH_FORM },
    uuid,
    2000,
    0.25,
  );
  assert.deepEqual(again, { request_id: "l1", retry: first.retry, reused: true });
});

test("a changed agent, folder, workspace, title or task mints a fresh id", () => {
  let n = 0;
  const uuid = () => "l" + (++n);
  const held = { launch: { ...LAUNCH_FORM }, request_id: "held-1" };
  const variants = [
    { ...LAUNCH_FORM, harness: "codex" },
    { ...LAUNCH_FORM, cwd: "/srv/other" },
    { ...LAUNCH_FORM, workspace_id: "w1" },
    { ...LAUNCH_FORM, title: "Fix login" },
    { ...LAUNCH_FORM, task: "otra tarea" },
    // A fresh start over an empty form is a NEW launch, never a replay.
    { harness: "", cwd: "", workspace_id: "", title: "", task: "" },
  ];
  for (const form of variants) {
    const op = model.launchRequestId(held, form, uuid, 1000, 0.5);
    assert.equal(op.reused, false, JSON.stringify(form));
    assert.equal(op.request_id, "l" + (n === 0 ? 1 : n), JSON.stringify(form));
    assert.deepEqual(op.retry, { launch: form, request_id: op.request_id });
  }
});

test("a malformed hold never freezes the launch id", () => {
  for (const state of [
    null,
    undefined,
    7,
    {},
    { request_id: "x" },
    { launch: null, request_id: "x" },
    { launch: { ...LAUNCH_FORM, task: "otra" }, request_id: "x" },
    { launch: LAUNCH_FORM, request_id: "" },
    { launch: LAUNCH_FORM, request_id: 7 },
  ]) {
    const op = model.launchRequestId(state, LAUNCH_FORM, null, 1000, 0.5);
    assert.equal(op.reused, false, JSON.stringify(state));
    assert.equal(op.request_id, "ns-rs-i");
  }
});

/* ---- wiring pins (shape, the pending-wiring discipline) ---- */

test("the sheet and its entry exist in the shell", () => {
  /* Header ✚ dedup (2026-11-19): #new-open left the header — the
   * conversation sheet's "Nueva conversación" row is the sheet's ONE
   * entry (see header-new-dedup.test.js). */
  for (const id of [
    "conv-new", "new-sheet", "new-backdrop", "new-close",
    "new-harness", "new-folders", "new-title", "new-task", "new-launch",
    "new-launchers", "new-roots-empty",
    "new-resume-harness", "new-resume-list",
  ]) {
    assert.ok(htmlSrc.includes(`id="${id}"`), `index.html must carry #${id}`);
  }
  assert.ok(!htmlSrc.includes('id="new-open"'), "the header ✚ is gone");
});

test("opening the sheet from the conversation sheet reuses its history entry (S8)", () => {
  /* parity T8/S8: the conv->new tap used to run closeConvSheet()'s
   * history.back() and the launch sheet's pushState inside one gesture;
   * the pending traversal's popstate closed the just-opened sheet. The
   * open path must hand the entry over with replaceState and skip the
   * extra push — the same shape openPendingSheet uses taking over
   * Ajustes. */
  const openWindow = appSrc.slice(
    appSrc.indexOf("function openNewSheet()"),
    appSrc.indexOf("function closeNewSheet()")
  );
  assert.ok(openWindow.length > 0, "openNewSheet must exist");
  assert.ok(!/\bcloseConvSheet\(\)/.test(openWindow),
    "openNewSheet must not close the conversation sheet via its own " +
    "history.back() — the pending traversal races the sheet's open");
  assert.match(openWindow, /history\.replaceState\(\{\s*herdrNewSheet:\s*true\s*\}/,
    "the conversation sheet's history entry must be handed over in place");
  assert.match(openWindow, /if \(!handedOver\)\s*\{[\s\S]*?history\.pushState\(\{\s*herdrNewSheet/,
    "the pushState must ride only when no entry was handed over");
});

test("the launch posts /session/new through withDeviceAuth", () => {
  assert.ok(appSrc.includes('"/session/new"'));
  assert.ok(/fetch\("\/session\/new",\s*withDeviceAuth\(/.test(appSrc),
    "the launch must ride withDeviceAuth like every write");
});

function launchBodyWindow() {
  const at = appSrc.indexOf('"/session/new"');
  assert.ok(at !== -1, "/session/new must be posted from the sheet wiring");
  /* The reuse decision (nsModel.launchRequestId) rides ON TAP, just
   * before the fetch; the body carries the decided id. */
  return appSrc.slice(Math.max(0, at - 500), at + 700);
}

test("a retried launch rides the held request id (PN-17 S1)", () => {
  const window = launchBodyWindow();
  assert.match(window, /var op = nsModel\.launchRequestId\(/,
    "the launch tap must decide reuse through the pure model");
  assert.match(window, /request_id:\s*op\.request_id/,
    "the launch body must carry the held request id — a lost answer or an " +
    "in-flight repeat reaches the SAME server receipt instead of opening " +
    "a second tab");
  /* The hold rides between taps: the SAME launch keeps its id until the
   * outcome is known; any changed input mints fresh. */
  assert.match(appSrc, /newLaunchRetry = op\.retry/);
});

test("the launch hold clears on success, on a parsed refusal and on sheet close (S1)", () => {
  assert.ok(appSrc.split("newLaunchRetry = null").length - 1 >= 3,
    "the hold must clear on a confirmed success, a parsed refusal and a " +
    "closed sheet — only an answer still unknown may keep it");
  const closeWin = appSrc.slice(
    appSrc.indexOf("function closeNewSheet()"),
    appSrc.indexOf("newCloseBtn.addEventListener")
  );
  assert.match(closeWin, /newLaunchRetry = null/,
    "a closed sheet ends the launch operation: the next tap mints fresh");
});

test("a harness that vanished from the offer retires the stale selection (PN-17 S2)", () => {
  /* The picker renders exactly the server's offer; when a refresh
   * drops the picked harness (opencode unstartable on this host), the
   * stale choice must not survive — the gate re-evaluates so the
   * Launch button can never ride a harness the sheet no longer
   * offers. Mirrors renderNewResumeHarnesses. */
  const win = appSrc.slice(
    appSrc.indexOf("function renderNewHarnesses"),
    appSrc.indexOf("function folderButton")
  );
  assert.ok(win.length > 0, "renderNewHarnesses must exist");
  assert.match(win, /newSessionState\.harness = ""/,
    "a vanished harness must retire the stale selection");
  assert.match(win, /updateNewLaunchGate\(\)/,
    "the gate must re-evaluate after the retirement");
});

test("the destructive guard rides the PN-06 confirmation card", () => {
  // PN-06 moved the guard from window.confirm to the own card: the
  // launch passes the SAME matched rule and task text the composer's
  // guard captured, and the raw dialog copy key is gone from the file.
  assert.ok(appSrc.includes('id: "newtask:" + taskText'),
    "the sheet must open the confirmation card for the task text");
  assert.ok(appSrc.includes("match: guard.match") && appSrc.includes("text: taskText"),
    "the card must name the matched rule and the task text");
  assert.ok(!appSrc.includes('t("reply.destructive_confirm"'),
    "no native dialog copy may remain in app.js");
});

test("the Launch button is gated by the pure form state", () => {
  assert.ok(appSrc.includes("newLaunchBtn.disabled"),
    "the wiring must disable the Launch button from the form state");
});

test("launcher shortcuts ride the dock functions, never a duplicate flow", () => {
  assert.ok(/OperatorDock\.launcherTap/.test(appSrc),
    "the arm/send decision must be OperatorDock.launcherTap");
  assert.ok(/OperatorDock\.launchOutcome/.test(appSrc),
    "the outcome handling must be OperatorDock.launchOutcome");
  assert.ok(appSrc.includes('"/operator/launch"'));
});

/* ---- resume wiring pins (parity-f7c S3 + parity T4/S4) ---- */

test("the resume list fetches /sessions/recent through the read path", () => {
  assert.ok(/readFetch\("\/sessions\/recent\?harness="\s*\+/.test(appSrc),
    "the recent list must ride readFetch like every read");
});

test("a resume tap posts /session/resume through withDeviceAuth", () => {
  assert.ok(/fetch\("\/session\/resume",\s*withDeviceAuth\(/.test(appSrc),
    "the resume must ride withDeviceAuth like every write");
});

function resumeBodyWindow() {
  const at = appSrc.indexOf('"/session/resume"');
  assert.ok(at !== -1, "/session/resume must be posted from the sheet wiring");
  /* The reuse decision (nsModel.resumeRequestId) rides ON TAP, just
   * before the fetch; the body carries the decided id. */
  return appSrc.slice(Math.max(0, at - 450), at + 700);
}

test("a same-operation retry reuses the id; a new operation mints a fresh one (S4)", () => {
  const window = resumeBodyWindow();
  assert.match(window, /var op = nsModel\.resumeRequestId\(/,
    "the resume tap must decide reuse through the pure model");
  assert.match(window, /request_id:\s*op\.request_id/,
    "the resume body must carry the operation's request id — a lost response " +
    "or an in-flight re-tap reaches the SAME server receipt instead of " +
    "minting a second launch");
  /* The retry state is held between taps and cleared on success and on
   * sheet close, so a later tap is never a silent replay of an old op. */
  assert.match(appSrc, /newResumeRetry = op\.retry/);
  assert.ok(appSrc.split("newResumeRetry = null").length - 1 >= 2,
    "the retry state must be cleared on success AND on sheet close");
});

test("the resume body carries the picked workspace_id (S4)", () => {
  const body = resumeBodyWindow();
  assert.match(body, /workspace_id:\s*newSessionState\.workspaceId \|\| null/,
    "POST /session/resume must send the sheet's picked workspace (null keeps " +
    "the current-workspace destination, exactly as before)");
  assert.match(appSrc, /detail === "unknown_workspace"/,
    "the server's validated refusal must get its own honest toast");
  assert.ok(appSrc.includes('t("newsession.err_resume_workspace")'),
    "the unknown_workspace refusal must ride the i18n key");
});

test("only server-offered resume harnesses become options", () => {
  /* The harness picker renders exactly what /sessions/recent's
   * `harnesses` array said — a disabled harness has no code path that
   * could add it locally. */
  assert.ok(/renderNewResumeHarnesses\(body\.harnesses \|\| \[\]\)/.test(appSrc),
    "the picker must render the server's enabled list verbatim");
});

/* ---- spaceRows: every workspace is offered (parity-f7c S1b, L11) ---- */

test("space rows list EVERY workspace, panes or not", () => {
  const rows = model.spaceRows([
    { workspace_id: "w1", label: "main", cwd: "/srv/work", inside_roots: true },
    { workspace_id: "w9", label: "vacía", cwd: null, inside_roots: false },
  ]);
  assert.deepEqual(rows, [
    {
      workspace_id: "w1", label: "main", cwd: "/srv/work",
      pickable: true, reason: "", kind: "space",
    },
    {
      workspace_id: "w9", label: "vacía", cwd: null,
      pickable: false, reason: "cwd_unknown", kind: "space",
    },
  ]);
});

test("a known cwd outside the roots is listed but unpickable", () => {
  const rows = model.spaceRows([
    { workspace_id: "w2", label: "lab", cwd: "/srv/elsewhere", inside_roots: false },
  ]);
  assert.equal(rows[0].pickable, false);
  assert.equal(rows[0].reason, "outside_roots");
  assert.equal(rows[0].cwd, "/srv/elsewhere");
});

test("malformed space rows never become buttons", () => {
  const rows = model.spaceRows([
    null, "junk", 7,
    { label: "no id" },
    { workspace_id: "" , label: "empty id" },
    { workspace_id: "w3", label: "", cwd: "/srv/work", inside_roots: true },
  ]);
  assert.deepEqual(rows, [{
    workspace_id: "w3", label: "w3", cwd: "/srv/work",
    pickable: true, reason: "", kind: "space",
  }]);
});

test("an absent spaces array degrades to no rows", () => {
  assert.deepEqual(model.spaceRows(undefined), []);
  assert.deepEqual(model.spaceRows(null), []);
});

/* ---- space wiring pins (S1b) ---- */

test("the sheet renders the server's spaces alongside roots and recents", () => {
  assert.ok(
    /renderNewFolders\(body\.roots \|\| \[\], body\.recents \|\| \[\], body\.spaces \|\| \[\]\)/.test(appSrc),
    "renderNewFolders must receive the /session/roots spaces",
  );
  assert.ok(/t\("newsession\.folder_spaces"\)/.test(appSrc),
    "the Espacios group must carry its own i18n key");
});

test("a space selection sets both cwd and workspace_id", () => {
  assert.ok(/newSessionState\.workspaceId = /.test(appSrc),
    "selecting a space must set newSessionState.workspaceId");
  assert.ok(/newSessionState\.workspaceId = ""/.test(appSrc),
    "selecting a root/recent must clear the workspace targeting");
});

test("an unpickable space renders disabled with its reason badge", () => {
  assert.ok(/btn\.disabled = true/.test(appSrc),
    "spaces without a pickable cwd must render disabled");
  assert.ok(/newsession\.space_cwd_unknown|newsession\.space_outside_roots/.test(appSrc),
    "the reason badge must ride the i18n keys");
});

test("the launch body carries the picked workspace_id", () => {
  assert.ok(/workspace_id:\s*newSessionState\.workspaceId \|\| null/.test(appSrc),
    "POST /session/new must send the picked space's workspace_id (null when none)");
});

/* ---- i18n: every new key exists in both locales ---- */

const NEW_KEYS = [
  "newsession.aria", "newsession.title", "newsession.harness",
  "newsession.harness_pick", "newsession.folder", "newsession.folder_roots",
  "newsession.folder_recents", "newsession.title_label", "newsession.task",
  "newsession.task_placeholder", "newsession.launch", "newsession.launched",
  "newsession.launch_failed", "newsession.err_harness", "newsession.err_cwd",
  "newsession.roots_empty",
  "newsession.resume", "newsession.resume_pick", "newsession.resume_empty",
  "newsession.resumed", "newsession.resume_failed",
  "newsession.err_resume_harness", "newsession.err_resume_cwd",
  "newsession.err_resume_workspace",
  "newsession.folder_spaces", "newsession.space_cwd_unknown",
  "newsession.space_outside_roots",
];

test("es and en carry the full newsession key set", () => {
  for (const key of NEW_KEYS) {
    assert.ok(key in esDict, `es.js must define ${key}`);
    assert.ok(key in enDict, `en.js must define ${key}`);
  }
});
