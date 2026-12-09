"""Measure computed contrast of secondary texts on chip backgrounds in Playwright."""

from __future__ import annotations

import re

import pytest


def _parse_css_rgb(value: str) -> tuple[float, float, float]:
    m = re.match(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)", value)
    if m:
        return tuple(float(m.group(i)) / 255.0 for i in (1, 2, 3))
    m = re.match(r"color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", value)
    if m:
        return tuple(float(m.group(i)) for i in (1, 2, 3))
    raise AssertionError(f"Unrecognized CSS color format: {value!r}")


def _luminance(rgb: tuple[float, float, float]) -> float:
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _luminance(_parse_css_rgb(fg))
    l2 = _luminance(_parse_css_rgb(bg))
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_chip_secondary_texts_meet_wcag_aa(karaoke_app, theme):
    harness = karaoke_app()
    page = harness.load().page
    page.evaluate(
        "(t) => { document.documentElement.dataset.theme = t; }",
        theme,
    )
    measured = page.evaluate(
        """() => {
            const bg = getComputedStyle(document.querySelector('#pane-receipt')).backgroundColor;
            const fg = {
                receipt: getComputedStyle(document.querySelector('#pane-receipt .receipt-detail')).color,
                track: getComputedStyle(document.querySelector('#pane-track .track-elapsed')).color,
                support: getComputedStyle(document.querySelector('#pane-support-fails')).color,
            };
            return { bg, fg };
        }"""
    )
    bg = measured["bg"]
    for name, fg in measured["fg"].items():
        ratio = _contrast_ratio(fg, bg)
        print(f"{theme} {name}: fg={fg} bg={bg} ratio={ratio:.2f}:1")
        assert ratio >= 4.5, (
            f"{theme} {name} fg={fg} on bg={bg} contrast={ratio:.2f}:1 < 4.5:1"
        )
