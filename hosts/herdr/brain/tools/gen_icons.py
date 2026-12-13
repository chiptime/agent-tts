"""Generate the PWA's installable PNG icons from the SVG artwork (dev only).

PN-05 S6: the manifest gains 192px and 512px PNG icons — including
maskable variants whose artwork sits inside the maskable safe zone.
The rasterizer is the dev dependency Playwright already installs
(Chromium): each SVG is rendered at the exact size and screenshotted;
no runtime dependency, nothing downloaded.

Usage (from hosts/herdr/brain):
    uv run --extra dev python tools/gen_icons.py

Outputs (served static files AT THE STATIC ROOT — the device-token
guard exempts assets by shape only at the root (access.py), and the
browser fetches manifest icons without any credential; pinned by
tests/js/icons.test.js and tests/browser/test_karaoke_harness.py
EXPECTED_DIGESTS):
    src/herdr_brain/static/icon-192.png / icon-512.png                  (any)
    src/herdr_brain/static/icon-maskable-192.png / ...-512.png          (maskable)

Maskable safe-zone math: Chrome may mask a maskable icon with a circle
of radius 40% of the edge (512 * 0.4 = 204.8px around the center). The
waveform artwork spans 113..399 horizontally (30px round caps add 15px
per side over the 128..384 lines) and 97..415 vertically — a corner
radius of sqrt(143² + 159²) ≈ 213.8px, which pokes 9px past the safe
circle. The maskable variant therefore scales the artwork to 0.88
about the center (≈ 188.1px radius, ~17px of margin) on a FULL-BLEED
background so no mask ever reveals a hole.
"""

from __future__ import annotations

import base64
import pathlib

from playwright.sync_api import sync_playwright

STATIC = pathlib.Path(__file__).resolve().parents[1] / "src" / "herdr_brain" / "static"
OUT = STATIC
SIZES = (192, 512)

# The "any" purpose keeps the artwork EXACTLY as the served icon.svg
# (rounded-rect plate with transparent corners) — the manifest already
# declares the SVG; the PNGs are its raster twins.
ANY_SVG = (STATIC / "icon.svg").read_text(encoding="utf-8")

MASKABLE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <rect width="512" height="512" fill="#0f1115"/>
  <g transform="translate(256 256) scale(0.88) translate(-256 -256)"
     stroke="#4ade80" stroke-width="30" stroke-linecap="round">
    <line x1="128" y1="216" x2="128" y2="296"/>
    <line x1="192" y1="160" x2="192" y2="352"/>
    <line x1="256" y1="112" x2="256" y2="400"/>
    <line x1="320" y1="176" x2="320" y2="336"/>
    <line x1="384" y1="232" x2="384" y2="280"/>
  </g>
</svg>"""


def _data_url(svg: str) -> str:
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return "data:image/svg+xml;base64," + encoded


def generate() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(
            viewport={"width": 600, "height": 600},
            device_scale_factor=1,
        )
        for size in SIZES:
            for stem, svg in (("icon", ANY_SVG), ("icon-maskable", MASKABLE_SVG)):
                page.set_content(
                    '<body style="margin:0;background:transparent">'
                    f'<img id="i" width="{size}" height="{size}" src="{_data_url(svg)}">'
                    "</body>",
                    wait_until="networkidle",
                )
                target = OUT / f"{stem}-{size}.png"
                page.locator("#i").screenshot(
                    path=str(target),
                    # The rounded-rect "any" plate keeps its transparent
                    # corners; the maskable plate is full-bleed opaque.
                    omit_background=(stem == "icon"),
                )
                print(f"wrote {target.relative_to(STATIC.parent.parent)}")
        browser.close()


if __name__ == "__main__":
    generate()
