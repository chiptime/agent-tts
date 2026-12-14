/* node --test suite for PN-09 S3: `host` is visible on remote events.
 *
 * The compact host label rides the ANNOUNCEMENT TOAST: app.js wraps the
 * announcer's showToast seam so a transition carrying `host` (PN-11b —
 * only relayed crew events carry it) is prefixed with the machine name,
 * and events without host render byte-for-byte as today. app.js is a
 * browser-only IIFE, so the wiring is pinned by shape (the crew-herd
 * discipline) and the strings by the real dictionaries. The sheet row
 * half of S3 already exists (the .cr-host chip, PN-11b) — these pins
 * keep it from regressing.
 */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const staticDir = path.join(__dirname, "../../src/herdr_brain/static");
const appSrc = fs.readFileSync(path.join(staticDir, "app.js"), "utf8");
const esDict = require(path.join(staticDir, "i18n/es.js"));
const enDict = require(path.join(staticDir, "i18n/en.js"));

test("the announcer's toast seam prefixes the event's host when present", () => {
  /* The wrapper must key on the announcement's host field and compose
   * the label through the herd.host_prefix i18n key. The slice ends at
   * the pending-ledger marker, the next seam after the announcer block
   * (onDocumentGesture is declared BEFORE it). */
  const wrapper = appSrc.slice(
    appSrc.indexOf("PN-09 S3: a relayed crew announcement"),
    appSrc.indexOf("/* ---- pending announcements ledger"));
  assert.ok(wrapper.includes("ann.host"),
    "the toast wrapper must branch on ann.host");
  assert.ok(wrapper.includes("herd.host_prefix"),
    "the host label must ride the herd.host_prefix i18n key");
});

test("an event without host toasts exactly as today (no prefix branch)", () => {
  /* The prefix must be cleared around every handle() call, so a plain
   * event following a relayed one cannot inherit the label. */
  const wrapper = appSrc.slice(
    appSrc.indexOf("var announcer ="),
    appSrc.indexOf("/* ---- pending announcements ledger"));
  assert.ok(wrapper.includes('announcerHostPrefix = ""'),
    "the prefix must reset after each announcement");
});

test("the prefix is composed as text, never markup", () => {
  const wrapper = appSrc.slice(
    appSrc.indexOf("var announcer ="),
    appSrc.indexOf("/* ---- pending announcements ledger"));
  assert.ok(!wrapper.includes("innerHTML"),
    "the host label must never ride innerHTML (untrusted text)");
});

test("the sheet row half of S3 stays: the host chip on remote rows", () => {
  const sheetSrc = fs.readFileSync(path.join(staticDir, "herd-sheet.js"), "utf8");
  assert.ok(sheetSrc.includes("cr-host"),
    "remote rows must keep the host chip");
  assert.ok(sheetSrc.includes("agent.host || \"\""),
    "the chip text must be the untrusted host string via textContent");
});
