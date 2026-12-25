"""On-demand load sparklines, alerts editor, and fleet census UI (P132-12).

S1: 24h sparkline SVG draws >= 1 polyline from /load/history mock;
    aria-label summarizes last / average / peak.
S2: active threshold draws a dashed <line stroke-dasharray> + textual legend.
S3: empty history window renders a placeholder with the EXACT same height as
    a populated chart (zero vertical layout jump).
S4: rules editor loads rows from GET /load/alerts, displays 422 issues inline
    under the form, and successful PUT /load/alerts re-renders {active}/{configured}.
S5: fleet census (/load/census) renders a row per machine with a compact
    sparkline and explicit honest unreachable peer rows (never dropped).
S6: zero boot fetches (blocked_requests clean), >= 44px tap targets at
    390x844 and 1280x800, and textContent-only XSS safety.
"""

from __future__ import annotations

import json
import re

from playwright.sync_api import expect

LOAD_OK = {
    "host": "lead-box",
    "available": True,
    "ts": 1766680000,
    "cpu_percent": 48.0,
    "ram_percent": 62.0,
    "disk_percent": 71.0,
    "net_rx_bps": 2048,
    "net_tx_bps": 512,
    "alerts": {"configured": 1, "active": 0},
}

LOAD_AFTER_SAVE = {
    **LOAD_OK,
    "alerts": {"configured": 2, "active": 1},
}

HISTORY_24H = {
    "host": "lead-box",
    "hours": 24.0,
    "count": 4,
    "samples": [
        {"ts": 1766670000, "cpu_percent": 20, "ram_percent": 50, "disk_percent": 70},
        {"ts": 1766673600, "cpu_percent": 45, "ram_percent": 55, "disk_percent": 70},
        {"ts": 1766677200, "cpu_percent": 82, "ram_percent": 60, "disk_percent": 71},
        {"ts": 1766680000, "cpu_percent": 48, "ram_percent": 62, "disk_percent": 71},
    ],
}

HISTORY_EMPTY = {
    "host": "lead-box",
    "hours": 24.0,
    "count": 0,
    "samples": [],
}

ALERTS_GET = {
    "path": "/home/bruno/.local/state/herdr-brain/load-alerts.toml",
    "rows": [
        {
            "metric": "cpu",
            "threshold": 80,
            "path": "/",
            "iface": None,
            "reannounce_s": 900,
            "enabled": True,
        }
    ],
    "issues": [],
}

CENSUS_FLEET = {
    "self_name": "lead-box",
    "role": "lead",
    "reason": None,
    "hours": 6.0,
    "machines": [
        {
            "name": "lead-box",
            "state": "fresh",
            "snapshot": {
                "host": "lead-box",
                "available": True,
                "cpu_percent": 48,
                "ram_percent": 62,
                "disk_percent": 71,
            },
            "history": {
                "hours": 6.0,
                "count": 3,
                "samples": [
                    {"ts": 1, "cpu_percent": 22},
                    {"ts": 2, "cpu_percent": 51},
                    {"ts": 3, "cpu_percent": 48},
                ],
            },
        },
        {
            "name": "worker-b",
            "state": "unreachable",
            "snapshot": None,
            "history": None,
        },
    ],
}


def _open_load(karaoke_app, *, viewport=None, load=LOAD_OK):
    harness = karaoke_app()
    harness.respond("/quotas", {"available": False, "reason": "none", "providers": []})
    harness.respond("/load", load)
    page = harness.load().page
    if viewport is not None:
        page.set_viewport_size(viewport)
    return harness, page


def _open_settings(page):
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator("#load-box .load-row")).to_have_count(3)


def test_sparkline_24h_polyline_aria_and_threshold(karaoke_app):
    harness, page = _open_load(karaoke_app)
    harness.respond("/load/history", HISTORY_24H, query=("hours",))
    harness.respond("/load/alerts", ALERTS_GET)
    _open_settings(page)

    page.locator("#load-box [data-load-mode='history']").click()
    cpu_svg = page.locator("#load-box [data-spark-metric='cpu'] svg.sparkline-svg")
    expect(cpu_svg).to_be_visible()
    expect(cpu_svg.locator("polyline")).to_have_count(1)

    aria = cpu_svg.get_attribute("aria-label") or ""
    assert "CPU" in aria
    assert "48%" in aria   # last
    assert "49%" in aria   # avg (20+45+82+48)/4 = 48.75 -> 49
    assert "82%" in aria   # peak

    # S2: active CPU threshold renders dashed line + textual legend
    thresh_line = cpu_svg.locator("line.sparkline-threshold")
    expect(thresh_line).to_have_count(1)
    assert thresh_line.get_attribute("stroke-dasharray")
    legend = page.locator("#load-box [data-spark-metric='cpu'] .sparkline-legend")
    expect(legend).to_contain_text("80%")

    assert harness.blocked_requests == harness.expected_blocks


def test_empty_window_placeholder_matches_populated_chart_height(karaoke_app):
    harness, page = _open_load(karaoke_app)
    harness.respond("/load/alerts", ALERTS_GET)

    # First measure populated chart height
    harness.respond("/load/history", HISTORY_24H, query=("hours",))
    _open_settings(page)
    page.locator("#load-box [data-load-mode='history']").click()
    populated_box = page.locator("#load-box [data-spark-metric='cpu'] .sparkline-svg").bounding_box()
    assert populated_box is not None and populated_box["height"] > 0

    # Switch to empty history via route override
    page.route(
        f"{harness.origin}/load/history?hours=24",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(HISTORY_EMPTY),
        ),
    )
    page.locator("#load-box [data-load-mode='now']").click()
    page.locator("#load-box [data-load-mode='history']").click()
    empty_el = page.locator("#load-box [data-spark-metric='cpu'] .sparkline-empty")
    expect(empty_el).to_be_visible()
    empty_box = empty_el.bounding_box()
    assert empty_box is not None
    assert abs(empty_box["height"] - populated_box["height"]) <= 1.0


def test_rules_editor_loads_shows_422_inline_and_saves_refreshing_load(karaoke_app):
    harness, page = _open_load(karaoke_app)
    harness.respond("/load/alerts", ALERTS_GET)
    _open_settings(page)
    expect(page.locator("#load-box .load-alerts")).to_contain_text("0/1")

    page.locator("#load-box [data-load-mode='rules']").click()
    expect(page.locator("#load-box .load-rule-row")).to_have_count(1)
    expect(page.locator("#load-box .load-rule-metric").first).to_have_value("cpu")
    expect(page.locator("#load-box .load-rule-threshold").first).to_have_value("80")

    # Add a second rule
    page.locator("#load-box .load-rule-add").click()
    expect(page.locator("#load-box .load-rule-row")).to_have_count(2)

    # First PUT returns 422 with inline validator issues
    calls = []

    def handle_alerts(route):
        if route.request.method == "PUT":
            calls.append(route.request.post_data_json)
            if len(calls) == 1:
                route.fulfill(
                    status=422,
                    content_type="application/json",
                    body=json.dumps({
                        "detail": {
                            "message": "alertas invalidas",
                            "issues": [{"file": "load-alerts.toml", "row": 2, "reason": "threshold out of range"}],
                        }
                    }),
                )
                return
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    **ALERTS_GET,
                    "rows": route.request.post_data_json["rows"],
                }),
            )
            return
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(ALERTS_GET),
        )

    page.route(f"{harness.origin}/load/alerts", handle_alerts)

    # Trigger 422
    page.locator("#load-box .load-rules-save").click()
    issues_box = page.locator("#load-box .load-alerts-issues")
    expect(issues_box).to_be_visible()
    expect(issues_box).to_contain_text("threshold out of range")
    # Edited rows preserved on 422
    expect(page.locator("#load-box .load-rule-row")).to_have_count(2)

    # Next /load fetch returns updated counts 1/2
    page.route(
        f"{harness.origin}/load",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(LOAD_AFTER_SAVE),
        ),
    )

    page.locator("#load-box .load-rules-save").click()
    expect(page.locator("#load-box .load-alerts")).to_contain_text("1/2")
    assert len(calls) == 2


def test_fleet_census_renders_compact_sparkline_and_unreachable_peer(karaoke_app):
    harness, page = _open_load(karaoke_app)
    harness.respond("/load/census", CENSUS_FLEET)
    _open_settings(page)

    page.locator("#load-box [data-load-mode='fleet']").click()
    rows = page.locator("#load-box .load-census-row")
    expect(rows).to_have_count(2)

    lead_row = rows.nth(0)
    expect(lead_row).to_contain_text("lead-box")
    expect(lead_row.locator("svg.sparkline-svg polyline")).to_have_count(1)

    peer_row = rows.nth(1)
    expect(peer_row).to_contain_text("worker-b")
    expect(peer_row).to_contain_text(re.compile(r"sin conexión|unreachable", re.I))


def test_load_controls_44px_and_xss_textcontent_only(karaoke_app):
    xss_name = "<img src=x onerror=window.__xss=1>"
    harness, page = _open_load(karaoke_app, viewport={"width": 390, "height": 844})
    harness.respond("/load/census", {
        "self_name": xss_name,
        "role": "solo",
        "reason": None,
        "hours": 6.0,
        "machines": [
            {
                "name": xss_name,
                "state": "fresh",
                "snapshot": {"available": True, "cpu_percent": 10},
                "history": {"hours": 6.0, "count": 1, "samples": [{"ts": 1, "cpu_percent": 10}]},
            }
        ],
    })

    for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
        page.set_viewport_size(viewport)
        if not page.locator("#settings-sheet").evaluate("el => el.classList.contains('open')"):
            _open_settings(page)
        for mode in ("now", "history", "fleet", "rules"):
            box = page.locator(f"#load-box [data-load-mode='{mode}']").bounding_box()
            assert box is not None and box["height"] >= 44, (viewport, mode, box)

    page.locator("#load-box [data-load-mode='fleet']").click()
    expect(page.locator("#load-box .load-census-row").first).to_contain_text(xss_name)
    assert page.evaluate("() => window.__xss || 0") == 0
    assert page.locator("#load-box img").count() == 0
