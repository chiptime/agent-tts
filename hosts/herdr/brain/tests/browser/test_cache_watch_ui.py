"""Cache watch UI: per-pane toggle + watched list in Ajustes (P132-64, S1..S4).

Server-backed via GET/POST /push/cache-watch (NO localStorage source of
truth, ZERO boot fetches). Runs against the fail-closed `karaoke_app`
fixture without modifying `tests/browser/conftest.py`.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

PUBLIC_KEY = (
    "BJyWsP1xktp0JFgftGcYQf5P1O_r-WnpHwX4xkyY4BWalHuNcl9j3TZpIeRHAl6gxlIIkG6RRIllcOXY8Rt7m7M"
)

LIVE_HERD = {
    "focused": "pane-live-1",
    "panes": [
        {
            "pane_id": "pane-live-1",
            "label": "alpha-agent",
            "agent": "claude",
            "status": "idle",
            "title": "alpha-agent",
        }
    ],
    "blocked": [],
    "unread": [],
    "spaces": [],
}


def _watch_harness(karaoke_app, *, herd=None, initial_panes=None):
    harness = karaoke_app()
    harness.respond("/herd", herd if herd is not None else LIVE_HERD)
    harness.respond("/push/key", {"enabled": True, "public_key": PUBLIC_KEY})
    harness.respond("/push/snooze", {"muted_until_ms": None, "muted": False})
    harness.respond(
        "/push/cache-watch",
        {"panes": list(initial_panes or []), "global_enabled": False},
    )
    page = harness.load().page
    return harness, page


def _open_settings(page):
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator("#push-box .push-watch")).to_be_visible()


def test_s1_toggle_hidden_without_live_pane_and_visible_with_live_pane(karaoke_app):
    """S1: #cache-watch-btn is hidden when no live pane is active, visible with a live pane."""
    empty_herd = {"focused": None, "panes": [], "blocked": [], "unread": [], "spaces": []}
    harness, page = _watch_harness(karaoke_app, herd=empty_herd)
    expect(page.locator("#cache-watch-btn")).to_be_hidden()
    assert harness.blocked_requests == harness.expected_blocks

    harness2, page2 = _watch_harness(karaoke_app, herd=LIVE_HERD)
    btn = page2.locator("#cache-watch-btn")
    expect(btn).to_be_visible()
    expect(btn).to_have_attribute("aria-pressed", "false")
    assert harness2.blocked_requests == harness2.expected_blocks


def test_s1_toggle_posts_cache_watch_and_updates_aria_pressed(karaoke_app):
    """S1: tapping #cache-watch-btn posts /push/cache-watch and updates aria-pressed."""
    harness, page = _watch_harness(karaoke_app, initial_panes=[])
    watched_row = {
        "pane_id": "pane-live-1",
        "label": "alpha-agent",
        "last_seen_ms": 1700000000000,
        "last_sent_ms": None,
    }
    harness.respond(
        "/push/cache-watch",
        {
            "pane_id": "pane-live-1",
            "watched": True,
            "panes": [watched_row],
            "global_enabled": False,
        },
        method="POST",
    )

    btn = page.locator("#cache-watch-btn")
    expect(btn).to_be_visible()
    expect(btn).to_have_attribute("aria-pressed", "false")
    btn.click()

    expect(btn).to_have_attribute("aria-pressed", "true")
    posts = [
        r for r in harness.requests
        if r.method == "POST" and r.url.endswith("/push/cache-watch")
    ]
    assert len(posts) == 1
    assert json.loads(posts[0].post_data) == {
        "pane_id": "pane-live-1",
        "watched": True,
        "label": "alpha-agent",
    }
    assert harness.blocked_requests == harness.expected_blocks


def test_s2_state_restored_from_server_after_reload_without_localstorage(karaoke_app):
    """S2: reload restores watched state from GET /push/cache-watch with empty localStorage."""
    watched_row = {
        "pane_id": "pane-live-1",
        "label": "alpha-agent",
        "last_seen_ms": 1700000000000,
        "last_sent_ms": None,
    }
    harness, page = _watch_harness(karaoke_app, initial_panes=[watched_row])
    page.evaluate("() => localStorage.clear()")
    page.reload(wait_until="load")

    # Zero boot fetch: GET /push/cache-watch fires only on demand.
    boot_calls = [r for r in harness.requests if "/push/cache-watch" in r.url]
    # Note: requests accumulate across reload; verify none occurred before opening Settings
    # by checking count before and after opening Settings.
    before_open = len(boot_calls)

    _open_settings(page)
    after_open = [r for r in harness.requests if "/push/cache-watch" in r.url]
    assert len(after_open) == before_open + 1
    expect(page.locator("#cache-watch-btn")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#push-box .push-watch-label")).to_have_text("alpha-agent")
    assert harness.blocked_requests == harness.expected_blocks


def test_s3_watched_list_textcontent_only_remove_empty_and_error(karaoke_app):
    """S3: watched list paints textContent-only, removes rows, shows empty & honest error."""
    xss = "<img src=x onerror=window.__xss=1>"
    watched_row = {
        "pane_id": "pane-live-1",
        "label": xss,
        "last_seen_ms": 1700000000000,
        "last_sent_ms": None,
    }
    harness, page = _watch_harness(karaoke_app, initial_panes=[watched_row])
    _open_settings(page)

    label = page.locator("#push-box .push-watch-label")
    expect(label).to_have_text(xss)
    assert page.evaluate("() => window.__xss === undefined") is True
    assert page.locator("#push-box .push-watch-label img").count() == 0

    # First simulate HTTP 500 on remove: row stays, inline role=alert appears.
    harness.api[("POST", "/push/cache-watch")] = (
        {"detail": "No se pudo guardar la lista de vigilancia de caché."},
        500,
        set(),
    )
    page.locator("#push-box .push-watch-remove").click()
    err = page.locator('#push-box .push-watch-error[role="alert"]')
    expect(err).to_be_visible()
    expect(err).to_contain_text("No se pudo")
    expect(page.locator("#push-box .push-watch-row")).to_have_count(1)
    expect(page.locator("#cache-watch-btn")).to_have_attribute("aria-pressed", "true")

    # Now succeed on remove: row disappears, empty state shows, toggle flips false.
    harness.respond(
        "/push/cache-watch",
        {
            "pane_id": "pane-live-1",
            "watched": False,
            "panes": [],
            "global_enabled": False,
        },
        method="POST",
    )
    page.locator("#push-box .push-watch-remove").click()
    expect(page.locator("#push-box .push-watch-row")).to_have_count(0)
    expect(page.locator("#push-box .push-watch-empty")).to_be_visible()
    expect(page.locator("#cache-watch-btn")).to_have_attribute("aria-pressed", "false")
    assert harness.blocked_requests == harness.expected_blocks


def test_s4_no_boot_fetch_44px_targets_and_no_overflow(karaoke_app):
    """S4: zero /push/cache-watch fetch at boot; >=44px targets & no overflow at 390x844 and 1280x800."""
    watched_row = {
        "pane_id": "pane-live-1",
        "label": "alpha-agent",
        "last_seen_ms": 1700000000000,
        "last_sent_ms": None,
    }
    harness, page = _watch_harness(karaoke_app, initial_panes=[watched_row])
    boot_calls = [r for r in harness.requests if "/push/cache-watch" in r.url]
    assert boot_calls == [], f"unexpected boot cache-watch calls: {boot_calls}"

    for viewport in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
        page.set_viewport_size(viewport)
        toggle_box = page.locator("#cache-watch-btn").bounding_box()
        assert toggle_box is not None, viewport
        assert toggle_box["width"] >= 44 and toggle_box["height"] >= 44, (viewport, toggle_box)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth <= window.innerWidth"
        )
        assert overflow is True, f"horizontal overflow at {viewport}"

        _open_settings(page)
        rm_box = page.locator("#push-box .push-watch-remove").bounding_box()
        assert rm_box is not None, viewport
        assert rm_box["width"] >= 44 and rm_box["height"] >= 44, (viewport, rm_box)
        overflow_settings = page.evaluate(
            "() => document.documentElement.scrollWidth <= window.innerWidth"
        )
        assert overflow_settings is True, f"horizontal overflow with settings open at {viewport}"
        page.locator("#settings-close").click()

    assert harness.blocked_requests == harness.expected_blocks
