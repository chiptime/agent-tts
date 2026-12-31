/* Structural wiring pins for the hook-permission card (P132-66b).
 *
 * LIMITS, stated plainly (the push-deeplink-wiring convention): app.js
 * is a single browser-only IIFE that node --test cannot load, so the
 * card's behaviour (0 POST inside the guard, >= 44px targets, the error
 * note) is EXECUTED by tests/browser/test_push_hook_ui.py in a real
 * browser. These tests pin the wiring SHAPE that makes that behaviour
 * safe by construction: the holds block writes tool_input, option
 * labels/descriptions and notes with textContent only (never
 * innerHTML), the guard window is 400 ms and re-arms on a request_id
 * change, the <pre> is capped to 8 lines with an honest «+N» footer,
 * and the markup carries the nodes the block paints into. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "src", "herdr_brain", "static");
const appSrc = fs.readFileSync(path.join(STATIC, "app.js"), "utf8");
const indexSrc = fs.readFileSync(path.join(STATIC, "index.html"), "utf8");

/* The held-hook block: from its banner comment to the pane-dialog
 * section that follows it. Every pin below reads only this slice, so a
 * distant innerHTML elsewhere in app.js (rendered markdown, etc.) is
 * not mistaken for the card. */
const HOLD_START = appSrc.indexOf("/* ---------------- held Claude hook permissions");
const HOLD_END = appSrc.indexOf("holdDeny.addEventListener(\"click\"");
assert.ok(HOLD_START !== -1 && HOLD_END !== -1 && HOLD_END > HOLD_START, "holds block anchors");
const holds = appSrc.slice(HOLD_START, HOLD_END);

test("the tap guard window is 400 ms and re-arms when the top hold's request_id changes", () => {
  assert.ok(/var HOLD_TAP_GUARD_MS = 400;/.test(holds), "the constant is literally 400");
  assert.ok(holds.includes("holdShownId"), "the card remembers which request it showed");
  assert.ok(/key !== holdShownId/.test(holds), "a new request_id restarts the guard");
  assert.ok(holds.includes("holdShownAt = holdsClock()"), "the guard stamps show time");
  assert.ok(/holdsClock\(\) - holdShownAt < HOLD_TAP_GUARD_MS/.test(holds),
    "a tap inside the window is detected by the clock");
});

test("a guarded tap never reaches fetch: the guard returns before the POST is built", () => {
  const guard = holds.indexOf("holdsClock() - holdShownAt < HOLD_TAP_GUARD_MS");
  const post = holds.indexOf('fetch("/hook/permissions/"');
  assert.ok(guard !== -1 && post !== -1 && guard < post, "guard sits before the POST");
  const between = holds.slice(guard, post);
  assert.ok(/return;/.test(between), "the guarded branch returns without posting");
});

test("tool_input, options and notes are textContent only — zero innerHTML in the holds block", () => {
  assert.ok(!/innerHTML/.test(holds), "no innerHTML anywhere in the holds block");
  assert.ok(/holdInput\.textContent = view\.shown;/.test(holds), "tool_input lands via textContent");
  assert.ok(/insertAdjacentHTML/.test(holds) === false, "no insertAdjacentHTML");
  assert.ok(/\.title\s*=/.test(holds) === false, "no title= markup assignment");
});

test("the <pre> is capped client-side to 8 lines and the footer counts every omitted line", () => {
  assert.ok(/var HOLD_INPUT_MAX_LINES = 8;/.test(holds));
  assert.ok(holds.includes("lines.slice(0, HOLD_INPUT_MAX_LINES).join(\"\\n\")"), "8 lines shown");
  assert.ok(/tool_input_extra_lines/.test(holds), "the server's count is read");
  assert.ok(/lines\.length - HOLD_INPUT_MAX_LINES/.test(holds), "client-side cuts are counted too");
  assert.ok(holds.includes('"holdpermission.more_lines"'), "the «+N líneas» footer");
});

test("options become per-option buttons; a decision-less option is never answered", () => {
  assert.ok(holds.includes('"hp-option"'), "one button per option");
  assert.ok(/opt\.decision === "allow" \|\| opt\.decision === "deny"/.test(holds),
    "only an explicit allow/deny is a usable decision");
  assert.ok(/btn\.disabled = true;/.test(holds), "a decision-less option is disabled");
  assert.ok(holds.includes('"holdpermission.option_no_decision"'), "and says why");
  assert.ok(holds.includes('holdBinary.classList.toggle("hidden", sawAllow && sawDeny)'),
    "the binary pair hides only when both decisions are covered");
});

test("a failed answer keeps the card, re-enables the buttons and leaves a note", () => {
  assert.ok(holds.includes('"holdpermission.fail_option"'), "per-option error note");
  assert.ok(holds.includes('"holdpermission.fail_locked_option"'));
  assert.ok(holds.includes('"holdpermission.fail_offline_option"'));
  assert.ok(/holdsBusy = false;\s*renderHolds\(\);/.test(holds), "busy clears and re-renders after the attempt");
  assert.ok(holds.includes("setHoldButtonsDisabled(holdsBusy)"), "render restores the buttons from the busy flag");
  assert.ok(/data-undecided"\) === "1"/.test(holds), "an undecided option stays disabled regardless");
  /* Only the SUCCESS branch clears the pending list: a failed POST must
   * leave holdsPending untouched so the card stays on screen (S6). */
  const answer = holds.slice(holds.indexOf("function answerHold("), holds.indexOf('fetch("/hook/permissions/"')) +
    holds.slice(holds.indexOf('fetch("/hook/permissions/"'));
  const clears = answer.match(/holdsPending = \[\];/g) || [];
  assert.strictEqual(clears.length, 1, "exactly one clear inside answerHold");
  const clearAt = answer.indexOf("holdsPending = [];");
  assert.ok(/if \(resp\.ok\) \{[\s\S]*?holdsPending = \[\];/.test(answer.slice(0, clearAt + 20)),
    "and it sits inside the resp.ok branch");
});

test("index.html carries the card's nodes: a <pre>, a footer, an options row, a binary row and a status note", () => {
  for (const id of ["hook-permission-input", "hook-permission-more", "hook-permission-options",
                    "hook-permission-binary", "hook-permission-note", "hook-permission-option-hint"]) {
    assert.ok(indexSrc.includes(`id="${id}"`), `#${id} present`);
  }
  assert.ok(/<pre id="hook-permission-input"/.test(indexSrc), "tool_input renders in a <pre>");
  assert.ok(/id="hook-permission-note"[^>]*role="status"/.test(indexSrc), "the note is a status region");
  assert.ok(/id="hp-allow"/.test(indexSrc) && /id="hp-deny"/.test(indexSrc), "binary pair kept");
});

test("the option buttons are >= 44px tap targets in CSS, with defined tokens only", () => {
  const css = indexSrc.slice(indexSrc.indexOf("#hook-permission {"), indexSrc.indexOf(".dlg-q {"));
  assert.ok(/\.hp-option\s*\{[^}]*min-height:\s*44px/.test(css), ".hp-option min-height 44px");
  assert.ok(!/var\(--panel-2/.test(css), "no --panel-2 in the card CSS");
  assert.ok(/#hook-permission-input\s*\{[^}]*overflow:\s*auto/.test(css), "the <pre> scrolls, never grows the card");
});

test("both dictionaries carry every new card string (es/en in sync)", () => {
  const keys = ["holdpermission.more_lines", "holdpermission.guard", "holdpermission.option_no_decision",
                "holdpermission.option_no_decision_hint", "holdpermission.fail_option",
                "holdpermission.fail_locked_option", "holdpermission.fail_offline_option"];
  for (const lang of ["es", "en"]) {
    const src = fs.readFileSync(path.join(STATIC, "i18n", `${lang}.js`), "utf8");
    for (const key of keys) assert.ok(src.includes(`"${key}"`), `${lang}: ${key}`);
  }
});
