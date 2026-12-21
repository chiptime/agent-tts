"""CrewUI (P132-11): census with inline SVG health rings inside Ajustes.

S1: SVG health ring with accessible status word and distinct stroke-dasharray
    per peer from GET /crew/status.
S2: unreachable peer shows server-stamped sweep_age_s ("sin respuesta desde Ns"),
    never client clock.
S3: unreachable peer never disappears (explicit row preserved).
S4: solo host (role="solo") and corrupt roster (role="unknown") and network
    error render honest, non-spinning states.
S5: zero /crew/status fetches at boot and when opening Settings; fetch fires
    ONLY when opening the Crew section (or tapping refresh); blocked_requests
    stays clean.
"""

from __future__ import annotations

from playwright.sync_api import expect


def _mock_crew(harness, payload=None, status=200, abort=False):
    calls = []

    def handler(route):
        calls.append(route.request.url)
        if abort:
            return route.abort("failed")
        return route.fulfill(
            status=status,
            content_type="application/json",
            body=__import__("json").dumps(payload),
        )

    harness.page.route("**/crew/status", handler)
    return calls


def _open_crew(karaoke_app, payload=None, status=200, abort=False, viewport=None):
    harness = karaoke_app()
    calls = _mock_crew(harness, payload=payload, status=status, abort=abort)
    page = harness.load().page
    if viewport is not None:
        page.set_viewport_size(viewport)
    assert calls == [], f"boot must not fetch /crew/status, saw {calls}"
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    assert calls == [], f"opening Settings must not fetch /crew/status, saw {calls}"
    page.locator("#crew-box .crew-toggle").click()
    expect(page.locator("#crew-body")).to_be_visible()
    return harness, page, calls


def test_s1_s2_s3_rings_sweep_age_and_unreachable_preserved(karaoke_app):
    payload = {
        "self_name": "bluefin",
        "role": "lead",
        "reason": None,
        "peers": [
            {
                "name": "atlas",
                "state": "fresh",
                "sweep_age_s": 4,
                "added_at": "2026-12-01T08:00:00Z",
                "pane_count": 3,
            },
            {
                "name": "minibuch",
                "state": "unreachable",
                "sweep_age_s": 95,
                "added_at": "2026-12-02T09:30:00Z",
                "pane_count": 0,
            },
            {
                "name": "zephyr",
                "state": "pending",
                "sweep_age_s": None,
                "added_at": "2026-12-03T12:00:00Z",
                "pane_count": 0,
            },
        ],
    }
    harness, page, calls = _open_crew(karaoke_app, payload=payload)
    expect(page.locator("#crew-box .crew-peer")).to_have_count(3)
    assert len(calls) == 1

    dashes = page.evaluate(
        """() => [...document.querySelectorAll('#crew-box .crew-ring circle')].map(c => ({
            dash: c.getAttribute('stroke-dasharray'),
            stroke: c.getAttribute('stroke'),
        }))"""
    )
    assert dashes == [
        {"dash": "", "stroke": "currentColor"},
        {"dash": "4 3", "stroke": "currentColor"},
        {"dash": "1.5 2.5", "stroke": "currentColor"},
    ]

    # S2 & S3: unreachable peer stays visible with server-stamped sweep_age_s
    rows = page.locator("#crew-box .crew-peer")
    assert "atlas" in (rows.nth(0).text_content() or "")
    assert "activo" in (rows.nth(0).text_content() or "")
    minibuch = rows.nth(1).text_content() or ""
    assert "minibuch" in minibuch
    assert "sin respuesta desde 95s" in minibuch
    assert "sin conexión" in minibuch
    assert "2026-12-02" in minibuch
    assert "zephyr" in (rows.nth(2).text_content() or "")
    assert "pendiente" in (rows.nth(2).text_content() or "")

    # Manual refresh fetches again
    page.locator("#crew-box .crew-refresh").click()
    page.wait_for_timeout(150)
    assert len(calls) == 2
    assert harness.blocked_requests == harness.expected_blocks


def test_s4_solo_unknown_and_network_error(karaoke_app):
    # solo
    _, page, _ = _open_crew(
        karaoke_app,
        payload={"self_name": "solo-box", "role": "solo", "reason": None, "peers": []},
    )
    expect(page.locator("#crew-box .crew-solo")).to_be_visible()
    assert "solo-box" in (page.locator("#crew-box .crew-summary").text_content() or "")

    # corrupt/unknown roster
    page.unroute("**/crew/status")
    page.route(
        "**/crew/status",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body='{"self_name":"solo-box","role":"unknown","reason":"roster unreadable","peers":[]}',
        ),
    )
    page.locator("#crew-box .crew-refresh").click()
    expect(page.locator("#crew-box .crew-unknown")).to_be_visible()
    assert "roster unreadable" in (page.locator("#crew-box .crew-unknown").text_content() or "")

    # network error
    page.unroute("**/crew/status")
    page.route("**/crew/status", lambda route: route.abort("failed"))
    page.locator("#crew-box .crew-refresh").click()
    expect(page.locator("#crew-box .crew-refetch-fail")).to_be_visible()


def test_xss_untrusted_strings_rendered_as_text(karaoke_app):
    payload = {
        "self_name": "<img src=x onerror=window.__crewXss=1>",
        "role": "unknown",
        "reason": "<script>window.__crewXss=2</script>",
        "peers": [],
    }
    _, page, _ = _open_crew(karaoke_app, payload=payload)
    expect(page.locator("#crew-box .crew-unknown")).to_be_visible()
    assert page.evaluate("() => window.__crewXss || 0") == 0
    assert page.locator("#crew-box img, #crew-box script").count() == 0
    assert "<img src=x onerror=window.__crewXss=1>" in (
        page.locator("#crew-box .crew-summary").text_content() or ""
    )


def test_layout_touch_targets_390x844_and_1280x800(karaoke_app):
    payload = {
        "self_name": "bluefin",
        "role": "lead",
        "reason": None,
        "peers": [
            {
                "name": "minibuch",
                "state": "unreachable",
                "sweep_age_s": 120,
                "added_at": "2026-12-02T09:30:00Z",
                "pane_count": 0,
            }
        ],
    }
    for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
        harness, page, _ = _open_crew(karaoke_app, payload=payload, viewport=viewport)
        expect(page.locator("#crew-box .crew-peer")).to_have_count(1)
        boxes = page.evaluate(
            """() => {
                const toggle = document.querySelector('#crew-box .crew-toggle').getBoundingClientRect();
                const refresh = document.querySelector('#crew-box .crew-refresh').getBoundingClientRect();
                const box = document.querySelector('#crew-box').getBoundingClientRect();
                return {
                    toggleH: toggle.height,
                    refreshW: refresh.width,
                    refreshH: refresh.height,
                    overflow: box.right > window.innerWidth + 1,
                };
            }"""
        )
        assert boxes["toggleH"] >= 44, (viewport, boxes)
        assert boxes["refreshW"] >= 44 and boxes["refreshH"] >= 44, (viewport, boxes)
        assert boxes["overflow"] is False, (viewport, boxes)
        page.locator("#settings-close").click()
        assert harness.blocked_requests == harness.expected_blocks
