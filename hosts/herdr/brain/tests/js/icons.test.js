/* PN-05 S6: the PWA installs with real PNG icons.
 *
 * The manifest used to declare only /icon.svg with sizes "any" — no
 * 192px or 512px PNG. The generated PNGs (tools/gen_icons.py, dev-only
 * rasterizer) must EXIST at exactly those dimensions — pinned here by
 * reading the PNG IHDR headers, the cheapest byte-exact proof — and
 * the manifest must declare each of them with its size and purpose.
 *
 * The maskable safe zone is enforced at GENERATION time (the maskable
 * variant is a full-bleed background with the artwork scaled inside
 * the central safe circle — see tools/gen_icons.py for the math);
 * this test pins the artifacts and the manifest contract. */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "src", "herdr_brain", "static");

const EXPECTED_PNGS = {
  "icons/icon-192.png": { size: "192x192", purpose: "any" },
  "icons/icon-512.png": { size: "512x512", purpose: "any" },
  "icons/icon-maskable-192.png": { size: "192x192", purpose: "maskable" },
  "icons/icon-maskable-512.png": { size: "512x512", purpose: "maskable" },
};

function pngHeaderSize(file) {
  const buf = fs.readFileSync(path.join(STATIC, file));
  assert.ok(buf.length > 24, file + " is too small to carry a PNG header");
  assert.deepEqual(
    [...buf.subarray(0, 8)],
    [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a],
    file + " does not open with the PNG signature",
  );
  assert.equal(buf.toString("ascii", 12, 16), "IHDR",
    file + " first chunk is not IHDR");
  return [buf.readUInt32BE(16), buf.readUInt32BE(20)];
}

test("every declared PNG icon exists at exactly its dimensions", () => {
  for (const [file, meta] of Object.entries(EXPECTED_PNGS)) {
    const [w, h] = pngHeaderSize(file);
    const [wantW, wantH] = meta.size.split("x").map(Number);
    assert.equal(w, wantW, file + " header width");
    assert.equal(h, wantH, file + " header height");
  }
});

test("the manifest declares the PNG icons with size and purpose", () => {
  const manifest = JSON.parse(
    fs.readFileSync(path.join(STATIC, "manifest.webmanifest"), "utf8"));
  const icons = manifest.icons || [];

  for (const [file, meta] of Object.entries(EXPECTED_PNGS)) {
    const src = "/" + file;
    const entry = icons.find((icon) => icon.src === src);
    assert.ok(entry, "manifest is missing " + src);
    assert.equal(entry.sizes, meta.size, src + " sizes");
    assert.equal(entry.purpose, meta.purpose, src + " purpose");
    assert.equal(entry.type, "image/png", src + " type");
  }

  // The SVG stays declared too: scalable fallback for older browsers.
  assert.ok(icons.some((icon) => icon.src === "/icon.svg"),
    "the SVG icon must stay declared");
});
