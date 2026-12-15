/* node --test suite for PN-43 S2: in-call announcement toasts name the
 * machine.
 *
 * During an active call, a relayed announcement's toasts render inside
 * call-engine.js (PN-09 AS-4 — declared off-surface then, in-surface
 * now): the pump's first-window teleprompter toast, the single-window
 * toast (html payload), and the timeupdate advance all read
 * "🔊 <label>: <text>" with NO machine label. The fix reuses PN-09's
 * seam — the herd.host_prefix i18n string, composed as PLAIN TEXT and
 * prepended — so the toast reads exactly like the out-of-call ones; an
 * announcement without host renders byte-for-byte as today (the helper
 * yields the empty string; concatenation is the identity). host is
 * untrusted text: it only ever rides the string the injected showToast
 * renders through textContent. The karaoke popup toast (a reading aid
 * for our own TTS turns, not an announcement) is NOT host-labelled.
 *
 * createCallEngine needs the speech.js/karaoke.js browser globals, so —
 * per the pn22-modules contract and the pn09-host-toast discipline —
 * the wiring is pinned by shape here; the browser harnesses own the
 * in-call rendering. No test ever starts or drives a live call.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const ceSrc = fs.readFileSync(path.join(staticDir, "call-engine.js"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

test("call-engine composes the host label through the SAME PN-09 formatting path", () => {
  const at = ceSrc.indexOf("function announcementHostPrefix(");
  assert.ok(at !== -1, "the helper must exist");
  const helper = ceSrc.slice(at, ceSrc.indexOf("\n  }", at) + 1);
  assert.ok(helper.includes("herd.host_prefix"),
    "the label must ride the herd.host_prefix i18n key (no second format)");
  assert.ok(helper.includes("ann.host"),
    "the helper must branch on the announcement's host field");
  assert.ok(helper.includes("String(ann.host)"),
    "the host is coerced once, as untrusted text");
  assert.ok(helper.includes(': ""'),
    "an announcement without host yields the EMPTY prefix (byte-for-byte)");
  assert.ok(!helper.includes("innerHTML"),
    "the host label must never ride innerHTML");
});

test("the pump's teleprompter toast prepends the host label and pins its group", () => {
  const at = ceSrc.indexOf('text: item.teleprompter[0]');
  assert.ok(at !== -1, "the first-window toast site exists");
  const call = ceSrc.indexOf("showToast(announcementHostPrefix(", at);
  assert.ok(call !== -1 && call - at < 300,
    "the teleprompter toast must prepend announcementHostPrefix(...)");
  const group = ceSrc.indexOf("announceToastGroup(", at);
  assert.ok(group !== -1 && group - at < 300,
    "the dismissal group is passed EXPLICITLY (derived from the " +
    "unprefixed text) — the host label can never defeat it");
});

test("the single-window toast (html payload) prepends the host label and pins its group", () => {
  const at = ceSrc.indexOf(
    'announcePlain = t("announce.toast", { label: item.announcement.label, text: item.announcement.text })');
  assert.ok(at !== -1, "the single-window toast site exists");
  const call = ceSrc.indexOf("showToast(announcementHostPrefix(", at);
  assert.ok(call !== -1 && call - at < 300,
    "the single-window toast must prepend announcementHostPrefix(...)");
  const group = ceSrc.indexOf("announceToastGroup(", at);
  assert.ok(group !== -1 && group - at < 300,
    "the dismissal group is passed EXPLICITLY at the html site too");
  const html = ceSrc.indexOf("item.announcement.html", at);
  assert.ok(html !== -1 && html < group,
    "the html payload still rides the body argument (unchanged)");
});

test("the timeupdate teleprompter advance prepends the host label and pins its group", () => {
  const at = ceSrc.indexOf("text: chunks[localIdx]");
  assert.ok(at !== -1, "the advance toast site exists");
  const call = ceSrc.indexOf("showToast(announcementHostPrefix(", at);
  assert.ok(call !== -1 && call - at < 300,
    "the teleprompter advance must prepend announcementHostPrefix(...)");
  const group = ceSrc.indexOf("announceToastGroup(", at);
  assert.ok(group !== -1 && group - at < 300,
    "the dismissal group is passed EXPLICITLY at the advance site too");
});

test("the group helper derives from the UNPREFIXED text (hostile hosts cannot reach it)", () => {
  const at = ceSrc.indexOf("function announceToastGroup(");
  assert.ok(at !== -1, "the group helper must exist");
  const helper = ceSrc.slice(at, ceSrc.indexOf("\n  }", at) + 1);
  assert.ok(helper.includes("plainText"),
    "the helper's input is the PLAIN (unprefixed) announce text");
  assert.ok(!helper.includes("announcementHostPrefix"),
    "the host label never enters the group derivation");
  assert.ok(helper.includes("plainText.slice(2, colon)"),
    "the group is the label between the marker and ': ', exactly as " +
    "the plain path computes it for no-host toasts");
});

test("the karaoke popup toast stays un-prefixed (it is not an announcement)", () => {
  const at = ceSrc.indexOf("snapshot.chunk.popupText");
  assert.ok(at !== -1, "the karaoke popup site exists");
  const call = ceSrc.lastIndexOf("showToast(announcementHostPrefix(", at);
  const plain = ceSrc.lastIndexOf("showToast(t(\"announce.toast\"", at);
  assert.ok(plain !== -1 && (call === -1 || call < plain - 1),
    "the reading-aid popup must not gain a host label");
});

test("es and en carry the prefix and the announcement toast strings", () => {
  for (const key of ["herd.host_prefix", "announce.toast"]) {
    assert.ok(key in esDict, `es.js must define ${key}`);
    assert.ok(key in enDict, `en.js must define ${key}`);
  }
});
