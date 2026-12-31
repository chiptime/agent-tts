/* node --test suite for the Idle Lock state machine (P132-65, ADR 0007).
 *
 * Idle Lock is a polling PAUSE cover, never a security gate: after 30
 * visible minutes without a real interaction the 5 s beat stops and a
 * translucent cover goes up; any pointerdown/keydown, the Resume button
 * or simply coming back to the foreground resumes and refreshes at once.
 *
 * The pins drive the machine through its PUBLIC surface only — document
 * events in, isPaused()/callbacks/cover class out — with an injected
 * clock and timer queue plus a `document.hidden` stub, so S1-S5 are
 * proven without waiting a single real second. The static pins at the
 * bottom hold the registrations and the S6 cover contract. */

const test = require("node:test");
const assert = require("node:assert");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");

const ROOT = join(__dirname, "..", "..");
const STATIC = join(ROOT, "src", "herdr_brain", "static");
const IdleLock = require(join(STATIC, "idle.js"));

const MINUTE = 60 * 1000;
const THIRTY_MIN = 30 * MINUTE;

/* A minimal document: `hidden` is the stub S3 asks for, listeners are
 * recorded so a test can dispatch real event types and count them. */
function fakeDoc(hidden = false) {
  const listeners = {};
  return {
    hidden,
    addEventListener(type, fn) {
      (listeners[type] = listeners[type] || new Set()).add(fn);
    },
    removeEventListener(type, fn) {
      if (listeners[type]) listeners[type].delete(fn);
    },
    dispatch(type) {
      for (const fn of Array.from(listeners[type] || [])) fn({ type });
    },
    listenerCount(type) {
      return (listeners[type] || new Set()).size;
    },
  };
}

/* Deterministic clock + timer queue: a timer fires exactly when the
 * test advances past its due instant, in due order. */
function fakeClock(startAt = 1_700_000_000_000) {
  let now = startAt;
  let seq = 0;
  const timers = new Map();
  return {
    now: () => now,
    setTimeoutFn(fn, ms) {
      const id = ++seq;
      timers.set(id, { at: now + ms, fn });
      return id;
    },
    clearTimeoutFn(id) {
      timers.delete(id);
    },
    advance(ms) {
      const target = now + ms;
      for (;;) {
        const due = Array.from(timers)
          .filter(([, t]) => t.at <= target)
          .sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        timers.delete(due[0]);
        now = due[1].at;
        due[1].fn();
      }
      now = target;
    },
    pending: () => timers.size,
  };
}

function fakeCover() {
  const classes = new Set(["hidden"]);
  return {
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
    },
    shown: () => !classes.has("hidden"),
  };
}

function fakeButton() {
  const listeners = {};
  return {
    addEventListener(type, fn) {
      (listeners[type] = listeners[type] || new Set()).add(fn);
    },
    removeEventListener(type, fn) {
      if (listeners[type]) listeners[type].delete(fn);
    },
    click() {
      for (const fn of Array.from(listeners.click || [])) fn({ type: "click" });
    },
  };
}

/* One armed, running lock with every dependency injected. The fake
 * document is installed as the global `document`, so the module's
 * DEFAULT isHidden() reads the stub's `hidden` — the S3 stub, literally. */
function setup(overrides = {}) {
  const doc = fakeDoc();
  const clock = fakeClock();
  const cover = fakeCover();
  const resumeBtn = fakeButton();
  const calls = { pause: 0, resume: 0, pausedAtResume: null };
  const probe = { lock: null };
  const options = Object.assign({
    doc,
    cover,
    resumeBtn,
    now: clock.now,
    setTimeoutFn: clock.setTimeoutFn,
    clearTimeoutFn: clock.clearTimeoutFn,
    onPause: () => { calls.pause += 1; },
    onResume: () => {
      calls.resume += 1;
      calls.pausedAtResume = probe.lock.isPaused();
    },
  }, overrides);
  globalThis.document = doc;
  const lock = IdleLock.createIdleLock(options);
  probe.lock = lock;
  lock.start();
  return { lock, doc, clock, cover, resumeBtn, calls };
}

function pausedAfterThirtyMinutes(overrides) {
  const env = setup(overrides);
  env.clock.advance(THIRTY_MIN);
  assert.strictEqual(env.lock.isPaused(), true, "precondition: paused");
  return env;
}

/* ---- S1: 30 visible minutes -> pause cover + beat stopped --------------- */

test("S1: 30 visible minutes without interaction pause the beat and show the cover", () => {
  const { lock, clock, cover, calls } = setup();
  assert.strictEqual(lock.isPaused(), false, "a fresh visible tab is not paused");
  assert.strictEqual(cover.shown(), false);
  assert.strictEqual(clock.pending(), 1, "exactly one timer is armed");
  assert.strictEqual(lock.remainingMs(), THIRTY_MIN, "the default timeout is 30 * 60 * 1000 ms");

  clock.advance(THIRTY_MIN - 1);
  assert.strictEqual(lock.isPaused(), false, "one ms before the deadline nothing is paused");

  clock.advance(1);
  assert.strictEqual(lock.isPaused(), true);
  assert.strictEqual(cover.shown(), true, "the glass cover is up");
  assert.strictEqual(calls.pause, 1, "onPause fires exactly once");
  assert.strictEqual(calls.resume, 0);
  assert.strictEqual(clock.pending(), 0, "the timer is gone while paused: the beat has nothing to ride");
});

test("S1: the single timer is re-armed from the LAST interaction (no drift, no interval)", () => {
  const { lock, doc, clock, calls } = setup();
  assert.strictEqual(clock.pending(), 1);

  clock.advance(29 * MINUTE);
  doc.dispatch("pointerdown");
  assert.strictEqual(clock.pending(), 1, "still ONE timer, never a stack of them");
  assert.strictEqual(lock.remainingMs(), THIRTY_MIN, "the window restarts at the tap");

  clock.advance(2 * MINUTE);  // 31 min since the first arm, 2 since the tap
  assert.strictEqual(lock.isPaused(), false, "the tap restarted the 30 min window");

  clock.advance(28 * MINUTE);
  assert.strictEqual(lock.isPaused(), true);
  assert.strictEqual(calls.pause, 1);
});

/* ---- S2: interaction resumes + refreshes -------------------------------- */

test("S2: pointerdown resumes, hides the cover, re-arms and refreshes at once", () => {
  const { lock, doc, clock, cover, calls } = pausedAfterThirtyMinutes();

  doc.dispatch("pointerdown");

  assert.strictEqual(lock.isPaused(), false);
  assert.strictEqual(cover.shown(), false);
  assert.strictEqual(calls.resume, 1, "onResume fires exactly once");
  assert.strictEqual(calls.pausedAtResume, false, "onResume runs AFTER paused=false, so the refresh passes the gate");
  assert.strictEqual(clock.pending(), 1, "the timer is re-armed");
  assert.strictEqual(lock.remainingMs(), THIRTY_MIN, "re-armed from now");
});

test("S2: keydown resumes the same way", () => {
  const { lock, doc, cover, calls } = pausedAfterThirtyMinutes();

  doc.dispatch("keydown");

  assert.strictEqual(lock.isPaused(), false);
  assert.strictEqual(cover.shown(), false);
  assert.strictEqual(calls.resume, 1);
});

test("S2: tapping the Resume button resumes (its pointerdown bubbles, and so does a bare click)", () => {
  const byPointer = pausedAfterThirtyMinutes();
  byPointer.doc.dispatch("pointerdown");  // what a real tap on the button is
  assert.strictEqual(byPointer.lock.isPaused(), false);
  assert.strictEqual(byPointer.calls.resume, 1);

  // Assistive tech may raise `click` without pointer or key events.
  const byClick = pausedAfterThirtyMinutes();
  byClick.resumeBtn.click();
  assert.strictEqual(byClick.lock.isPaused(), false);
  assert.strictEqual(byClick.cover.shown(), false);
  assert.strictEqual(byClick.calls.resume, 1);
  assert.strictEqual(byClick.clock.pending(), 1, "re-armed behind the resume");
});

test("S2: an interaction while NOT paused only re-arms (never fires onResume)", () => {
  const { lock, doc, clock, calls } = setup();
  clock.advance(20 * MINUTE);
  doc.dispatch("keydown");
  assert.strictEqual(calls.resume, 0);
  assert.strictEqual(lock.remainingMs(), THIRTY_MIN);
  clock.advance(25 * MINUTE);
  assert.strictEqual(lock.isPaused(), false, "25 min after the key is inside the new window");
  clock.advance(5 * MINUTE);
  assert.strictEqual(lock.isPaused(), true);
});

/* ---- S3: a hidden tab NEVER arms or fires ------------------------------ */

test("S3 (document.hidden stub): hidden from the start, the timer never arms", () => {
  const doc = fakeDoc(true);
  const clock = fakeClock();
  const cover = fakeCover();
  const calls = { pause: 0 };
  globalThis.document = doc;  // the module's default isHidden() reads document.hidden
  const lock = IdleLock.createIdleLock({
    doc,
    cover,
    now: clock.now,
    setTimeoutFn: clock.setTimeoutFn,
    clearTimeoutFn: clock.clearTimeoutFn,
    onPause: () => { calls.pause += 1; },
  });
  lock.start();

  assert.strictEqual(clock.pending(), 0, "NEVER arms while hidden");
  clock.advance(6 * 60 * MINUTE);
  assert.strictEqual(lock.isPaused(), false, "six hidden hours never pause");
  assert.strictEqual(cover.shown(), false, "NEVER shows the cover while hidden");
  assert.strictEqual(calls.pause, 0);
});

test("S3 (document.hidden stub): hiding clears an armed timer, and a hidden fire is refused", () => {
  const { lock, doc, clock, cover, calls } = setup();
  assert.strictEqual(clock.pending(), 1, "visible: armed");

  clock.advance(10 * MINUTE);
  doc.hidden = true;
  doc.dispatch("visibilitychange");
  assert.strictEqual(clock.pending(), 0, "the timer is cleared the moment the tab hides");
  clock.advance(6 * 60 * MINUTE);
  assert.strictEqual(lock.isPaused(), false, "an hour hidden never fires");
  assert.strictEqual(cover.shown(), false);
  assert.strictEqual(calls.pause, 0);

  // Belt: document.hidden flips BEFORE visibilitychange is dispatched,
  // so a timer that fires in that gap must still be refused.
  doc.hidden = false;
  doc.dispatch("visibilitychange");
  assert.strictEqual(clock.pending(), 1, "visible again: armed");
  clock.advance(20 * MINUTE);
  doc.hidden = true;  // no visibilitychange dispatched yet
  clock.advance(10 * MINUTE);  // the timer fires into a hidden document
  assert.strictEqual(lock.isPaused(), false, "the fire handler re-checks document.hidden");
  assert.strictEqual(calls.pause, 0);
  assert.strictEqual(cover.shown(), false);
  assert.strictEqual(clock.pending(), 0, "and it does not re-arm behind a hidden tab");
});

/* ---- S4: returning to the foreground auto-resumes ---------------------- */

test("S4: visibilitychange to visible auto-resumes without a tap and re-arms from now", () => {
  const { lock, doc, clock, cover, calls } = pausedAfterThirtyMinutes();

  doc.hidden = true;
  doc.dispatch("visibilitychange");  // the user switches away while paused
  assert.strictEqual(lock.isPaused(), true, "hiding changes nothing: the pause state is kept");
  assert.strictEqual(calls.resume, 0);

  clock.advance(45 * MINUTE);
  doc.hidden = false;
  doc.dispatch("visibilitychange");  // back: NO pointerdown, NO keydown

  assert.strictEqual(lock.isPaused(), false, "auto-resumed");
  assert.strictEqual(cover.shown(), false);
  assert.strictEqual(calls.resume, 1);
  assert.strictEqual(calls.pausedAtResume, false);
  assert.strictEqual(clock.pending(), 1);
  assert.strictEqual(lock.remainingMs(), THIRTY_MIN, "re-armed from now, not from the old due instant");

  clock.advance(29 * MINUTE);
  assert.strictEqual(lock.isPaused(), false, "a fresh 30 min window after the return");
  clock.advance(1 * MINUTE);
  assert.strictEqual(lock.isPaused(), true, "and it still pauses after 30 visible minutes");
});

test("S4: time spent hidden is not idle-visible time (a long absence never fires on return)", () => {
  const { lock, doc, clock, calls } = setup();

  clock.advance(10 * MINUTE);
  doc.hidden = true;
  doc.dispatch("visibilitychange");
  clock.advance(3 * 60 * MINUTE);
  doc.hidden = false;
  doc.dispatch("visibilitychange");

  assert.strictEqual(lock.isPaused(), false, "not paused while away, not paused on return");
  assert.strictEqual(calls.pause, 0);
  assert.strictEqual(clock.pending(), 1);
  assert.strictEqual(lock.remainingMs(), THIRTY_MIN);
});

/* ---- S5 (Q25): an active voice call never arms and never pauses -------- */

test("S5 (Q25): an active voice call never arms and never pauses", () => {
  const call = { active: true };
  const { lock, doc, clock, cover, calls } = setup({ isCallActive: () => call.active });

  assert.strictEqual(clock.pending(), 0, "NEVER arms while the call is live");
  doc.dispatch("pointerdown");
  assert.strictEqual(clock.pending(), 0, "an interaction during the call does not arm either");
  clock.advance(90 * MINUTE);
  assert.strictEqual(lock.isPaused(), false, "90 min in call: no pause");
  assert.strictEqual(calls.pause, 0);
  assert.strictEqual(cover.shown(), false);

  // The call starts AFTER the timer was armed and is live when it fires.
  call.active = false;
  doc.dispatch("pointerdown");
  assert.strictEqual(clock.pending(), 1, "the call ended and a tap armed the timer");
  clock.advance(20 * MINUTE);
  call.active = true;
  clock.advance(10 * MINUTE);  // the timer fires mid-call
  assert.strictEqual(lock.isPaused(), false, "the fire handler re-checks the call: no pause");
  assert.strictEqual(calls.pause, 0);
  assert.strictEqual(clock.pending(), 0, "and it does not re-arm behind a live call");

  call.active = false;
  doc.dispatch("keydown");
  assert.strictEqual(clock.pending(), 1, "the call ended: the next real interaction arms again");
});

test("S5 (Q25): a paused lock is resumed by an interaction even mid-call", () => {
  // Pause first (no call), then take a call and tap: resuming is always allowed.
  const call = { active: false };
  const { lock, doc, clock, calls } = pausedAfterThirtyMinutes({ isCallActive: () => call.active });
  call.active = true;
  doc.dispatch("pointerdown");
  assert.strictEqual(lock.isPaused(), false);
  assert.strictEqual(calls.resume, 1);
  assert.strictEqual(clock.pending(), 0, "but nothing arms while the call is live");
});

/* ---- lifecycle (characterization of the module's own contract) -------- */

test("resume() is idempotent; stop() removes every listener and the timer", () => {
  const { lock, doc, clock, resumeBtn, calls } = setup();
  assert.strictEqual(lock.resume(), false, "not paused: nothing to resume");
  assert.strictEqual(calls.resume, 0);

  clock.advance(THIRTY_MIN);
  assert.strictEqual(lock.resume(), true);
  assert.strictEqual(lock.resume(), false, "a second resume changes nothing");
  assert.strictEqual(calls.resume, 1, "onResume fired once");

  lock.stop();
  assert.deepStrictEqual(
    [doc.listenerCount("pointerdown"), doc.listenerCount("keydown"), doc.listenerCount("visibilitychange")],
    [0, 0, 0],
  );
  assert.strictEqual(clock.pending(), 0, "stop() clears the timer");

  doc.dispatch("visibilitychange");
  assert.strictEqual(clock.pending(), 0, "and nothing re-arms after stop()");
});

/* ---- S6 + registration: static pins ------------------------------------ */

function idleRules(html) {
  return html.match(/#idle-[a-z-]+[^{]*\{[^}]*\}/g) || [];
}

test("S6: the cover is a fixed translucent blur layer and never hides the content", () => {
  const html = readFileSync(join(STATIC, "index.html"), "utf8");
  const rules = idleRules(html);
  assert.ok(rules.length >= 4, "index.html styles the idle cover, card, title, note and button");
  const cover = rules.find((r) => /^#idle-cover\s*\{/.test(r));
  assert.ok(cover, "#idle-cover has its own rule");
  assert.match(cover, /position:\s*fixed/);
  assert.match(cover, /inset:\s*0/);
  assert.match(cover, /backdrop-filter:\s*blur\(3px\)/);
  assert.match(cover, /display:\s*flex/);

  // The ONLY thing any idle rule may hide is nothing: the cover toggles
  // through the page's global `.hidden` class, the content is untouched.
  for (const rule of rules) {
    assert.doesNotMatch(rule, /display:\s*none/, rule);
    assert.doesNotMatch(rule, /visibility:\s*hidden/, rule);
    assert.doesNotMatch(rule, /#conversation|#call-drawer|\.turn|karaoke/, "idle rules never touch the cockpit selectors: " + rule);
    assert.doesNotMatch(rule, /--panel-2/, "the pinned var(--panel-2 count stays at 9: " + rule);
  }
  assert.strictEqual((html.match(/var\(--panel-2/g) || []).length, 9, "static-css-pins pins this count");

  const button = rules.find((r) => /^#idle-resume\s*\{/.test(r));
  assert.match(button, /min-height:\s*44px/);
  assert.match(button, /min-width:\s*44px/);

  // Markup: hidden at boot, a dialog that is explicitly NOT modal, a
  // >= 44px button, and copy painted through i18n.
  const markup = html.match(/<div id="idle-cover"[^>]*>[\s\S]*?<\/div>\s*<\/div>/);
  assert.ok(markup, "the cover markup exists");
  assert.match(markup[0], /^<div id="idle-cover" class="hidden"/);
  assert.match(markup[0], /aria-modal="false"/, "not a modal lock: the content stays in the accessibility tree");
  assert.doesNotMatch(markup[0], /aria-modal="true"/);
  assert.match(markup[0], /<button id="idle-resume" type="button" data-i18n="idle\.resume"/);
  assert.match(markup[0], /data-i18n="idle\.title"/);
  assert.match(markup[0], /data-i18n="idle\.note"/);
});

test("the module is registered everywhere the shell needs it", () => {
  const html = readFileSync(join(STATIC, "index.html"), "utf8");
  assert.match(html, /<script src="\/idle\.js"><\/script>/);
  assert.ok(html.indexOf('src="/idle.js"') < html.indexOf('src="/app.js"'), "idle.js loads BEFORE app.js, which consumes window.IdleLock at boot");

  globalThis.self = { addEventListener() {}, skipWaiting() {}, location: { origin: "https://brain.example" } };
  const sw = require(join(STATIC, "sw.js"));
  assert.ok(sw.SHELL_ASSETS.includes("/idle.js"), "sw.js precaches /idle.js");

  const server = readFileSync(join(ROOT, "src", "herdr_brain", "server.py"), "utf8");
  assert.match(server, /\('src="\/idle\.js"', 'src="\/idle\.js\?v=\{v\}"'\),/, "the 1-line _VERSIONED_REFS entry");

  const pwaStatic = readFileSync(join(ROOT, "tests", "browser", "pwa_static.py"), "utf8");
  assert.match(pwaStatic, /"idle\.js"/, "the browser harnesses serve it (fail-closed on undeclared traffic)");

  const harness = readFileSync(join(ROOT, "tests", "browser", "test_karaoke_harness.py"), "utf8");
  assert.match(harness, /"\/idle\.js": "[0-9a-f]{64}"/, "EXPECTED_DIGESTS pins /idle.js");
});

test("app.js gates the 5 s beat on the pause flag BEFORE the first fetch and exempts a live call", () => {
  const app = readFileSync(join(STATIC, "app.js"), "utf8");
  const start = app.indexOf("function refreshState() {");
  assert.ok(start > 0, "refreshState exists");
  const body = app.slice(start, app.indexOf("\n  function ", start + 1));
  const gate = body.indexOf("idleLock.isPaused()");
  assert.ok(gate > 0, "refreshState consults idleLock.isPaused()");
  assert.ok(gate < body.indexOf("refreshHerd()"), "the gate precedes the first fetch of the beat");

  assert.match(
    app,
    /isCallActive:\s*function\s*\(\)\s*\{\s*return CallEngineUI\.isInCallGet\(\);?\s*\}/,
    "the Q25 predicate is the live call engine's own state",
  );
});

test("both locales carry the same idle.* keys, and the copy never calls the pause a lock", () => {
  const es = require(join(STATIC, "i18n", "es.js"));
  const en = require(join(STATIC, "i18n", "en.js"));
  const keys = (d) => Object.keys(d).filter((k) => k.startsWith("idle.")).sort();
  assert.deepStrictEqual(keys(es), ["idle.note", "idle.resume", "idle.title"]);
  assert.deepStrictEqual(keys(es), keys(en), "es.js and en.js stay in sync");

  assert.strictEqual(es["idle.title"], "En pausa — toca para continuar");
  assert.strictEqual(en["idle.title"], "Paused — tap to resume");
  assert.ok(es["idle.resume"] && en["idle.resume"]);
  assert.ok(es["idle.note"] && en["idle.note"]);

  // ADR 0007 / Salvedad #3: not access control, in either language.
  const forbidden = /bloque|candado|seguridad|security|\block\b|access|acceso/i;
  for (const key of keys(es)) {
    assert.doesNotMatch(es[key], forbidden, "es " + key);
    assert.doesNotMatch(en[key], forbidden, "en " + key);
  }
});
