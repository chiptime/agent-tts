"""Tarjeta «No molestar» (Snooze/DND) in Ajustes (P132-61, S1..S5).

Server-backed via GET/POST /push/snooze (NO localStorage source of truth).
All tests run against the fail-closed `karaoke_app` fixture without
modifying `tests/browser/conftest.py`.
"""

from __future__ import annotations

import json
import time

from playwright.sync_api import expect

PUBLIC_KEY = (
    "BJyWsP1xktp0JFgftGcYQf5P1O_r-WnpHwX4xkyY4BWalHuNcl9j3TZpIeRHAl6gxlIIkG6RRIllcOXY8Rt7m7M"
)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _snooze_harness(karaoke_app, *, initial_snooze=None):
    harness = karaoke_app()
    harness.respond("/push/key", {"enabled": True, "public_key": PUBLIC_KEY})
    state = dict(initial_snooze or {"muted_until_ms": None, "muted": False})
    harness.respond("/push/snooze", state)
    harness.respond("/push/cache-watch", {"panes": [], "global_enabled": False})
    # P132-62b: the same Settings-open seam also reads the subscriptions list.
    harness.respond("/push/subscriptions", {"subscriptions": []})
    page = harness.load().page
    return harness, page, state


def _open_settings(page):
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator("#push-box .push-snooze")).to_be_visible()


def test_s1_presets_post_snooze_and_show_status_and_resume(karaoke_app):
    """S1: presets 30 min / 1 h / 4 h POST /push/snooze and flip to Reanudar."""
    cases = [
        ("30m", "30 min", 30 * 60 * 1000),
        ("1h", "1 h", 60 * 60 * 1000),
        ("4h", "4 h", 4 * 60 * 60 * 1000),
    ]
    for preset_key, label, duration_ms in cases:
        harness, page, _state = _snooze_harness(karaoke_app)
        expected_until = _now_ms() + duration_ms
        harness.respond(
            "/push/snooze",
            {"muted_until_ms": expected_until, "muted": True},
            method="POST",
        )
        _open_settings(page)
        btn = page.locator(f'#push-box .push-snooze-preset[data-preset="{preset_key}"]')
        expect(btn).to_be_visible()
        expect(btn).to_have_text(label)
        before_ms = _now_ms()
        btn.click()

        status = page.locator('#push-box .push-snooze-status[role="status"]')
        expect(status).to_be_visible()
        expect(status).to_contain_text("Silenciado hasta las")
        expect(page.locator("#push-box .push-snooze-resume")).to_be_visible()
        expect(page.locator("#push-box .push-snooze-resume")).to_have_text("Reanudar")
        assert page.locator("#push-box .push-snooze-preset").count() == 0

        posts = [
            r for r in harness.requests
            if r.method == "POST" and r.url.endswith("/push/snooze")
        ]
        assert len(posts) == 1
        sent = json.loads(posts[0].post_data)
        assert set(sent.keys()) == {"until"}
        assert isinstance(sent["until"], int)
        # Tolerance for execution time between click and request capture.
        assert abs(sent["until"] - (before_ms + duration_ms)) < 15_000
        assert harness.blocked_requests == harness.expected_blocks


def test_s2_resume_posts_null_and_returns_to_presets(karaoke_app):
    """S2: «Reanudar» posts {until: null} and returns to the 3 presets."""
    until = _now_ms() + 30 * 60 * 1000
    harness, page, _state = _snooze_harness(
        karaoke_app, initial_snooze={"muted_until_ms": until, "muted": True}
    )
    harness.respond(
        "/push/snooze",
        {"muted_until_ms": None, "muted": False},
        method="POST",
    )
    _open_settings(page)
    resume = page.locator("#push-box .push-snooze-resume")
    expect(resume).to_be_visible()
    resume.click()

    expect(page.locator("#push-box .push-snooze-preset")).to_have_count(3)
    assert page.locator('#push-box .push-snooze-status[role="status"]').count() == 0
    posts = [
        r for r in harness.requests
        if r.method == "POST" and r.url.endswith("/push/snooze")
    ]
    assert len(posts) == 1
    assert json.loads(posts[0].post_data) == {"until": None}
    assert harness.blocked_requests == harness.expected_blocks


def test_s3_deadline_restored_from_server_after_reload(karaoke_app):
    """S3: active deadline persists across page reload via GET /push/snooze, not localStorage."""
    until = _now_ms() + 60 * 60 * 1000
    harness, page, _state = _snooze_harness(
        karaoke_app, initial_snooze={"muted_until_ms": until, "muted": True}
    )
    _open_settings(page)
    status_before = page.locator('#push-box .push-snooze-status[role="status"]')
    expect(status_before).to_be_visible()
    deadline_text = status_before.text_content()

    # Clear localStorage to prove it is NOT the source of truth.
    page.evaluate("() => localStorage.clear()")
    page.reload(wait_until="load")
    _open_settings(page)

    status_after = page.locator('#push-box .push-snooze-status[role="status"]')
    expect(status_after).to_be_visible()
    assert status_after.text_content() == deadline_text
    expect(page.locator("#push-box .push-snooze-resume")).to_be_visible()
    assert harness.blocked_requests == harness.expected_blocks


def test_s4_http_error_preserves_state_with_inline_error(karaoke_app):
    """S4: HTTP 500 on POST /push/snooze keeps previous state and shows inline error."""
    harness, page, _state = _snooze_harness(karaoke_app)
    harness.api[("POST", "/push/snooze")] = (
        {"detail": "No se pudo guardar el estado de silencio push."},
        500,
        set(),
    )
    _open_settings(page)
    page.locator('#push-box .push-snooze-preset[data-preset="30m"]').click()

    err = page.locator('#push-box .push-snooze-error[role="alert"]')
    expect(err).to_be_visible()
    expect(err).to_contain_text("No se pudo")
    # Previous unmuted state intact: still 3 presets, no fake deadline.
    expect(page.locator("#push-box .push-snooze-preset")).to_have_count(3)
    assert page.locator("#push-box .push-snooze-status").count() == 0
    assert harness.blocked_requests == harness.expected_blocks


def test_s4_network_abort_preserves_active_snooze_state(karaoke_app):
    """S4: network abort on resume keeps active deadline and shows honest inline error."""
    until = _now_ms() + 60 * 60 * 1000
    harness, page, _state = _snooze_harness(
        karaoke_app, initial_snooze={"muted_until_ms": until, "muted": True}
    )

    def _abort_post(route):
        if route.request.method == "POST":
            route.abort("failed")
        else:
            route.fallback()

    page.route("**/push/snooze", _abort_post)
    _open_settings(page)
    expect(page.locator('#push-box .push-snooze-status[role="status"]')).to_be_visible()
    page.locator("#push-box .push-snooze-resume").click()

    err = page.locator('#push-box .push-snooze-error[role="alert"]')
    expect(err).to_be_visible()
    expect(err).to_contain_text("No se pudo reanudar")
    # Active snooze stays intact (no false resume).
    expect(page.locator('#push-box .push-snooze-status[role="status"]')).to_be_visible()
    expect(page.locator("#push-box .push-snooze-resume")).to_be_visible()
    assert harness.blocked_requests == harness.expected_blocks


def test_s5_no_boot_fetch_and_44px_targets_at_both_viewports(karaoke_app):
    """S5: zero /push/snooze fetch at boot; >=44px targets at 390x844 and 1280x800."""
    harness, page, _state = _snooze_harness(karaoke_app)
    boot_snooze_calls = [r for r in harness.requests if "/push/snooze" in r.url]
    assert boot_snooze_calls == [], f"unexpected boot snooze calls: {boot_snooze_calls}"

    for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
        page.set_viewport_size(viewport)
        _open_settings(page)
        rects = page.eval_on_selector_all(
            "#push-box .push-snooze-preset",
            """els => els.map(e => {
                const r = e.getBoundingClientRect();
                return { preset: e.dataset.preset, w: r.width, h: r.height };
            })""",
        )
        assert len(rects) == 3
        for rect in rects:
            assert rect["h"] >= 44, (viewport, rect)
            assert rect["w"] >= 44, (viewport, rect)
        page.locator("#settings-close").click()

    # Also verify the Reanudar button meets >=44px at both viewports.
    until = _now_ms() + 30 * 60 * 1000
    harness.respond(
        "/push/snooze", {"muted_until_ms": until, "muted": True}, method="POST"
    )
    for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
        page.set_viewport_size(viewport)
        harness.respond("/push/snooze", {"muted_until_ms": until, "muted": True})
        _open_settings(page)
        resume_box = page.locator("#push-box .push-snooze-resume").bounding_box()
        assert resume_box is not None
        assert resume_box["height"] >= 44, (viewport, resume_box)
        assert resume_box["width"] >= 44, (viewport, resume_box)
        page.locator("#settings-close").click()

    assert harness.blocked_requests == harness.expected_blocks
