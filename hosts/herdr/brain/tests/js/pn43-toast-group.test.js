/* node --test suite for PN-43 S4: host-prefixed announcement toasts keep
 * their dismissal group.
 *
 * app.js's showToast derives the dismissal group from the toast text:
 * an announcement reads "🔊 <label>: <phrase>" and the label (the slice
 * between the marker and ": ") is the group, so closing one phrase toast
 * suppresses the rest of THAT announcement. PN-09's host label prepends
 * "[host] " in front (app.js announcer wrapper, herd.host_prefix), which
 * defeated the marker check (PN-09 AS-3): host-carrying announcement
 * toasts became ungrouped.
 *
 * The fix does NOT parse the composed text: the announcement composition
 * sites (the announcer wrapper in app.js and call-engine's announcement
 * toasts) derive the group from the UNPREFIXED announcement text and
 * pass it to showToast through an explicit group argument — the
 * untrusted host label can never pollute or defeat the grouping, no
 * matter what characters it carries. Every OTHER call site still derives
 * the group from the text itself (the fallback branch), byte-for-byte
 * the pre-PN-43 rule. app.js is a browser-only IIFE, so the wiring is
 * pinned by shape (the pn09-host-toast discipline) while toast.js's own
 * suppression is real-tested in toast.test.js.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

function showToastSlice() {
  return appSrc.slice(
    appSrc.indexOf("function showToast(text, durationMs, kind, html, action, group)"),
    appSrc.indexOf("function hideToast()"));
}

test("showToast accepts an explicit dismissal group and only derives as a fallback", () => {
  const slice = showToastSlice();
  assert.ok(slice.includes("function showToast(text, durationMs, kind, html, action, group)"),
    "the group rides an explicit argument");
  assert.ok(slice.includes("if (group === undefined)"),
    "the text-derived group is a FALLBACK, not the announcement path");
  /* The fallback is byte-for-byte the pre-PN-43 rule. */
  assert.ok(slice.includes('text.indexOf("\\ud83d\\udd0a ") === 0'),
    "the fallback still keys on the leading 🔊 marker");
  assert.ok(slice.includes("text.slice(2, colon)"),
    "the fallback still slices the label between the marker and ': ' — " +
    "byte-identical to the pre-PN-43 group for every other call site");
});

test("the group derivation never sees the host label: it runs on the UNPREFIXED text", () => {
  const wrapper = appSrc.slice(
    appSrc.indexOf("var announcer ="),
    appSrc.indexOf("/* ---- pending announcements ledger"));
  assert.ok(wrapper.includes("announcerToastGroup(text)"),
    "the wrapper derives the group from the UNPREFIXED text argument");
  const helper = appSrc.slice(
    appSrc.indexOf("function announcerToastGroup("),
    appSrc.indexOf("var announcer ="));
  assert.ok(helper.includes('text.indexOf("\\ud83d\\udd0a ")'),
    "the helper keys on the marker in the unprefixed announcement text");
  assert.ok(helper.includes("text.slice(2, colon)"),
    "the helper still yields the label group exactly as the plain path");
  assert.ok(!helper.includes("announcerHostPrefix"),
    "the host label never enters the group derivation — a hostile " +
    "host (any '[' / ']' / marker characters) cannot pollute or " +
    "defeat the grouping");
});

test("hostile prefixes cannot change the actual announcement group", () => {
  /* Execution pin (verifier recheck proposal): drive the REAL helper,
   * extracted from app.js, and prove the group for the announcement is
   * computed from the unprefixed text alone — the rendered string may
   * carry any hostile host label, the group stays " label". */
  const vm = require("node:vm");
  const start = appSrc.indexOf("function announcerToastGroup(");
  const end = appSrc.indexOf("var announcer =", start);
  assert.ok(start !== -1 && end !== -1 && end > start,
    "the helper is extractable for a real execution pin");
  const group = vm.runInNewContext(`(${appSrc.slice(start, end).trim()})`);
  const plain = "\ud83d\udd0a label: text";
  for (const host of ["host", "] \ud83d\udd0a forged: [", "[[]]: \ud83d\udd0a "]) {
    const rendered = `[${host}] ${plain}`;
    assert.ok(rendered.endsWith(plain),
      `the host label "${host}" only ever rides in FRONT of the text`);
    assert.strictEqual(group(plain), " label",
      `host "${host}" cannot change the dismissal group`);
  }
  assert.strictEqual(group("ordinary toast"), null,
    "a non-announcement text stays ungrouped");
});

test("the toast payload itself is never cut: the FULL text (prefix included) shows", () => {
  const slice = showToastSlice();
  assert.ok(slice.includes("toast.show(text,"),
    "the group must not touch the rendered text — the host label stays " +
    "visible in the toast");
});

test("a host-carrying announcement still rides the PN-09 prefix seam", () => {
  /* Differential: the prefix composition is unchanged (pn09-host-toast
   * pins the wrapper); the grouping fix must not move it. */
  const wrapper = appSrc.slice(
    appSrc.indexOf("var announcer ="),
    appSrc.indexOf("/* ---- pending announcements ledger"));
  assert.ok(wrapper.includes("announcerHostPrefix + text"),
    "the announcer wrapper still prepends the label through showToast");
});

test("es and en still carry the host prefix and announcement strings", () => {
  for (const key of ["herd.host_prefix", "announce.toast"]) {
    assert.ok(key in esDict, `es.js must define ${key}`);
    assert.ok(key in enDict, `en.js must define ${key}`);
  }
});
