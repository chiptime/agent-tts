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

function themeTokens(selector) {
  const block = ruleBlock(selector);
  assert.ok(block, `the ${selector} token block exists`);
  const tokens = {};
  const re = /--([a-z][a-z0-9-]*):\s*([^;]+);/g;
  let match;
  while ((match = re.exec(block))) tokens[match[1]] = match[2].trim();
  return tokens;
}

function rootTokens() {
  return themeTokens(":root");
}

/* ---- WCAG 2.1 relative luminance / contrast (same math as fase A) ---- */

function channels(color) {
  if (Array.isArray(color)) return color;
  const hex = color.toLowerCase();
  const full = hex.length === 4
    ? "#" + hex[1] + hex[1] + hex[2] + hex[2] + hex[3] + hex[3]
    : hex;
  return [1, 3, 5].map((at) => parseInt(full.slice(at, at + 2), 16) / 255);
}

function resolveColorExpr(expr, tokens) {
  const trimmed = expr.trim();
  const varMatch = trimmed.match(/^var\(--([a-z0-9-]+)\)$/);
  if (varMatch) {
    assert.ok(tokens[varMatch[1]], `token --${varMatch[1]} exists`);
    return channels(tokens[varMatch[1]]);
  }
  const mixMatch = trimmed.match(
    /^color-mix\(\s*in\s+srgb\s*,\s*([^,]+?)\s*(?:(\d+(?:\.\d+)?)%)?\s*,\s*([^,]+?)\s*(?:(\d+(?:\.\d+)?)%)?\s*\)$/
  );
  if (mixMatch) {
    const [, c1Expr, p1Str, c2Expr, p2Str] = mixMatch;
    const c1 = resolveColorExpr(c1Expr, tokens);
    const c2 = resolveColorExpr(c2Expr, tokens);
    let p1, p2;
    if (p1Str !== undefined && p2Str !== undefined) {
      const sum = parseFloat(p1Str) + parseFloat(p2Str);
      p1 = parseFloat(p1Str) / sum;
      p2 = parseFloat(p2Str) / sum;
    } else if (p2Str !== undefined) {
      p2 = parseFloat(p2Str) / 100;
      p1 = 1 - p2;
    } else if (p1Str !== undefined) {
      p1 = parseFloat(p1Str) / 100;
      p2 = 1 - p1;
    } else {
      p1 = 0.5;
      p2 = 0.5;
    }
    return [0, 1, 2].map((i) => c1[i] * p1 + c2[i] * p2);
  }
  return channels(trimmed);
}

function declaredColorForSelector(targetSelector) {
  const styleStart = INDEX.indexOf("<style>");
  const styleEnd = INDEX.indexOf("</style>", styleStart);
  const css = INDEX.slice(styleStart, styleEnd).replace(/\/\*[\s\S]*?\*\//g, "");
  const ruleRe = /([^{}]+)\{([^{}]*)\}/g;
  let colorExpr = null;
  let match;
  while ((match = ruleRe.exec(css))) {
    const selectors = match[1].split(",").map((s) => s.trim().replace(/\s+/g, " "));
    if (selectors.includes(targetSelector)) {
      const colorMatch = match[2].match(/(?:^|;)\s*color\s*:\s*([^;]+)/);
      if (colorMatch) colorExpr = colorMatch[1].trim();
    }
  }
  assert.ok(colorExpr, `color declaration found for ${targetSelector}`);
  return colorExpr;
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

test("every var(--panel-2) usage in index.html carries a fallback (exactly 9)", () => {
  const usages = INDEX.match(/var\(--panel-2\b[^)]*\)/g) || [];
  assert.strictEqual(usages.length, 9, `expected 9 var(--panel-2...) usages, found ${usages.length}`);
  for (const u of usages) {
    assert.match(u, /^var\(--panel-2,/, `${u} must provide a fallback`);
  }
});

test("secondary texts on --chip-bg clear 4.5:1 WCAG AA in both light and dark themes", () => {
  const light = themeTokens(":root");
  const dark = { ...light, ...themeTokens(':root[data-theme="dark"]') };
  const selectors = [
    "#pane-receipt .receipt-detail",
    "#pane-track .track-elapsed",
    "#pane-support-fails",
  ];
  for (const [themeName, tokens] of [["light", light], ["dark", dark]]) {
    for (const sel of selectors) {
      const expr = declaredColorForSelector(sel);
      const fg = resolveColorExpr(expr, tokens);
      const bg = resolveColorExpr("var(--chip-bg)", tokens);
      const r = ratio(fg, bg);
      assert.ok(
        r >= 4.5,
        `${themeName} ${sel} (${expr}) on --chip-bg measured ${r.toFixed(2)}:1 must be >= 4.5:1`
      );
    }
  }
});
