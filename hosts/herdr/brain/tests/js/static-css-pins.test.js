/* node --test static CSS pins for the Ajustes surfaces (POST-04B T1).
 *
 * Two pins the browser suite cannot make cheaply:
 * - S6: the per-card ↻ refresh keeps a 44px minimum touch target
 *   (WCAG 2.5.8 / the 44px Apple+Android guideline the sheet's other
 *   controls already honor).
 * - S9: the LIGHT theme (:root) accent/warn/danger tokens clear the
 *   SAME v1 WCAG 2.1 matrix fase A validates imports against
 *   (≥ 4.5:1 text pairs, ≥ 3.0:1 control pairs) — measured evidence
 *   that they do NOT need adjustment, pinned so a future token edit
 *   that breaks the light palette goes red here instead of silently
 *   diverging from the `claro` preset (which mirrors these bytes).
 *
 * Reading the real stylesheet bytes (not a copy) keeps the pin honest:
 * drift in index.html is what this suite is watching. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const INDEX_PATH = path.join(
  __dirname, "..", "..", "src", "herdr_brain", "static", "index.html"
);
const INDEX = fs.readFileSync(INDEX_PATH, "utf8");

function ruleBlock(selector) {
  const at = INDEX.indexOf(selector + " {");
  if (at === -1) return null;
  const end = INDEX.indexOf("}", at);
  return INDEX.slice(at, end + 1);
}

function rootTokens() {
  const block = ruleBlock(":root");
  assert.ok(block, "the :root token block exists");
  const tokens = {};
  const re = /--([a-z][a-z0-9-]*):\s*([^;]+);/g;
  let match;
  while ((match = re.exec(block))) tokens[match[1]] = match[2].trim();
  return tokens;
}

/* ---- WCAG 2.1 relative luminance / contrast (same math as fase A) ---- */

function channels(color) {
  const hex = color.toLowerCase();
  const full = hex.length === 4
    ? "#" + hex[1] + hex[1] + hex[2] + hex[2] + hex[3] + hex[3]
    : hex;
  return [1, 3, 5].map((at) => parseInt(full.slice(at, at + 2), 16) / 255);
}

function luminance(color) {
  const [r, g, b] = channels(color).map((v) =>
    v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(a, b) {
  const l1 = luminance(a);
  const l2 = luminance(b);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

test(".cards-refresh keeps a 44px minimum touch target (S6)", () => {
  const block = ruleBlock(".cards-refresh");
  assert.ok(block, ".cards-refresh rule exists");
  assert.match(block, /min-height:\s*44px/);
});

test("the light theme clears the same v1 WCAG matrix imports face (S9)", () => {
  const t = rootTokens();
  const textPairs = [
    ["text", "bg"], ["text", "panel"], ["text", "chip-bg"],
    ["muted", "panel"], ["accent", "panel"], ["danger", "panel"],
    ["warn", "panel"], ["blue", "panel"],
    /* the warn wash carries banner text in light mode */
    ["text", "warn-wash"],
  ];
  for (const [fg, bg] of textPairs) {
    const r = ratio(t[fg], t[bg]);
    assert.ok(r >= 4.5, `${fg}/${bg} measured ${r.toFixed(2)}:1 must be >= 4.5:1`);
  }
  const controlPairs = [
    ["accent", "bg"], ["muted", "bg"], ["muted", "chip-bg"], ["danger", "bg"],
  ];
  for (const [fg, bg] of controlPairs) {
    const r = ratio(t[fg], t[bg]);
    assert.ok(r >= 3.0, `${fg}/${bg} measured ${r.toFixed(2)}:1 must be >= 3.0:1`);
  }
});
