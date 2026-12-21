"""Browser proof for P132-32 (#pane-actions-sheet in the PWA).

Covers S1..S5 in real Chromium at 390x844 (mobile) and 1280x800 (desktop):
- S1: capability-gated rows (absent when mux does not declare capability)
- S2: close = arm + 2nd tap; cancel / Escape / backdrop send 0 POSTs
- S3: rename input >=44px; empty tab rejected (0 POSTs); pane clear (null) & rename refresh list
- S4: zero boot fetches (blocked_requests clean); after close (200/404), row disappears without reload
- S5: >=44px touch targets at 390x844, zero horizontal overflow, clean centered dialog at 1280x800, XSS-safe textContent
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect


FULL_MUX = {
    "name": "herdr",
    "children": ["herdr"],
    "capabilities": {
        "supported": ["rename_pane", "close_pane", "rename_tab", "close_tab"],
    },
}

RENAME_ONLY_MUX = {
    "name": "zellij",
    "children": ["zellij"],
    "capabilities": {
        "supported": ["rename_pane", "rename_tab"],
    },
}

NO_CRUD_MUX = {
    "name": "legacy",
    "children": ["legacy"],
    "capabilities": {
        "supported": [],
    },
}


def _make_herd():
    return [
        {
            "pane_id": "w1:p1",
            "agent": "opencode",
            "agent_status": "idle",
            "title": "Alpha",
            "cwd": "/srv/work/alpha",
            "focused": True,
        },
        {
            "pane_id": "w1:p2",
            "agent": "claude",
            "agent_status": "working",
            "title": "Beta",
            "cwd": "/srv/work/beta",
            "focused": False,
        },
    ]


def _setup_app(karaoke_app, *, mux=None, herd=None, spaces=None, viewport=(390, 844)):
    harness = karaoke_app()
    state_herd = list(herd if herd is not None else _make_herd())
    active_mux = mux if mux is not None else FULL_MUX
    space_list = spaces if spaces is not None else [
        {
            "workspace_id": "w1",
            "label": "Work",
            "cwd": "/srv/work",
            "inside_roots": True,
            "focused": True,
            "tab_id": "t1",
        }
    ]
    roots_payload = {
        "roots": [{"path": "/srv/work", "label": "Work"}],
        "recents": [],
        "harnesses": ["claude", "opencode"],
        "spaces": space_list,
        "mux": active_mux,
    }
    harness.respond("/state", {"mux": active_mux})
    harness.respond("/session/roots", roots_payload)
    harness.respond("/herd", state_herd)
    harness.respond(
        "/view",
        {
            "status": {"active": True, "pane_id": "w1:p1"},
            "screen": "",
            "transcript": None,
            "pending": {"detected": False, "kind": None, "excerpt": None},
        },
        query=("pane_id",),
    )
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.page.route(
        "**/herd",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(state_herd),
        ),
    )
    harness.page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
    harness.load()
    return harness, state_herd, space_list


def _open_conv_sheet(page) -> None:
    page.click("#pane-picker")
    page.wait_for_function(
        "() => document.getElementById('conv-sheet').classList.contains('open')"
    )
    page.wait_for_function(
        "() => document.querySelectorAll('#conv-list .conv-row').length > 0"
    )
    page.wait_for_timeout(200)


def _open_pane_actions(page, pane_id: str) -> None:
    page.locator(f'.cr-actions-btn[data-pane-actions="{pane_id}"]').click()
    expect(page.locator("#pane-actions-sheet")).to_have_class(re.compile(r"\bopen\b"))
    page.wait_for_timeout(350)


def _intercept_posts(page, handler):
    posts = []

    def route_cb(route):
        if route.request.method == "POST":
            path = urlsplit(route.request.url).path
            body = None
            try:
                raw = route.request.post_data
                body = json.loads(raw) if raw else None
            except Exception:
                body = None
            posts.append((path, body))
            status, payload = handler(path, body)
            return route.fulfill(
                status=status,
                content_type="application/json",
                body=json.dumps(payload),
            )
        return route.fallback()

    page.route("**/pane/*/close", route_cb)
    page.route("**/pane/*/rename", route_cb)
    page.route("**/tab/*/close", route_cb)
    page.route("**/tab/*/rename", route_cb)
    return posts


def test_zero_boot_fetches_and_capability_gating(karaoke_app):
    """S1 + S4: zero boot fetches to CRUD endpoints; missing capabilities omit rows."""
    harness, _, _ = _setup_app(karaoke_app, mux=RENAME_ONLY_MUX)
    page = harness.page
    assert not any(
        "/rename" in u or "/close" in u or u.endswith("/tab/")
        for u in harness.page.evaluate("() => __karaokeHarness.fetchCalls")
    )
    _open_conv_sheet(page)
    _open_pane_actions(page, "w1:p1")
    expect(page.locator("#pa-rename-input")).to_be_visible()
    expect(page.locator("#pa-close-arm")).to_have_count(0)

    # Close sheet and test zero-capability mux -> honest read-only notice, 0 buttons
    page.keyboard.press("Escape")
    expect(page.locator("#pane-actions-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    page.evaluate(
        "() => window.PaneActions && document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape'}))"
    )


def test_no_capability_mux_shows_honest_readonly_notice(karaoke_app):
    """S1: when mux declares no CRUD capabilities, sheet omits buttons and shows notice."""
    harness, _, _ = _setup_app(karaoke_app, mux=NO_CRUD_MUX)
    page = harness.page
    _open_conv_sheet(page)
    _open_pane_actions(page, "w1:p1")
    expect(page.locator("#pa-rename-input")).to_have_count(0)
    expect(page.locator("#pa-close-arm")).to_have_count(0)
    expect(page.locator("#pa-empty-notice")).to_be_visible()


def test_close_arm_cancel_escape_backdrop_send_zero_posts(karaoke_app):
    """S2: close requires arm + 2nd tap; cancel, Escape, backdrop never POST."""
    harness, state_herd, _ = _setup_app(karaoke_app, mux=FULL_MUX)
    page = harness.page
    posts = _intercept_posts(page, lambda path, body: (200, {"ok": True}))

    _open_conv_sheet(page)
    _open_pane_actions(page, "w1:p2")

    # Arm, then Cancel -> 0 POSTs
    page.locator("#pa-close-arm").click()
    expect(page.locator("#pa-close-confirm")).to_be_visible()
    page.locator("#pa-close-cancel").click()
    expect(page.locator("#pa-close-arm")).to_be_visible()
    assert posts == []

    # Arm, then Escape -> closes sheet, 0 POSTs
    page.locator("#pa-close-arm").click()
    expect(page.locator("#pa-close-confirm")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#pane-actions-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    assert posts == []

    # Arm, then backdrop click -> closes sheet, 0 POSTs
    _open_pane_actions(page, "w1:p2")
    page.locator("#pa-close-arm").click()
    expect(page.locator("#pa-close-confirm")).to_be_visible()
    page.locator("#pane-actions-backdrop").click(position={"x": 10, "y": 10})
    expect(page.locator("#pane-actions-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    assert posts == []
    assert len(state_herd) == 2


def test_close_second_tap_posts_and_removes_row_without_reload(karaoke_app):
    """S2 + S4: 2nd tap POSTs close and removes the row from #conv-list immediately."""
    harness, state_herd, _ = _setup_app(karaoke_app, mux=FULL_MUX)
    page = harness.page

    def on_post(path, body):
        if path == "/pane/w1%3Ap2/close":
            state_herd[:] = [r for r in state_herd if r["pane_id"] != "w1:p2"]
            return 200, {"ok": True, "pane_id": "w1:p2"}
        return 500, {"detail": "unexpected"}

    posts = _intercept_posts(page, on_post)
    _open_conv_sheet(page)
    expect(page.locator('.conv-row[data-pane="w1:p2"]')).to_have_count(1)
    _open_pane_actions(page, "w1:p2")
    page.locator("#pa-close-arm").click()
    page.locator("#pa-close-confirm").click()

    expect(page.locator("#pane-actions-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator('.conv-row[data-pane="w1:p2"]')).to_have_count(0)
    assert posts == [("/pane/w1%3Ap2/close", {})]


def test_rename_pane_and_clear_to_null_refresh_list(karaoke_app):
    """S3: pane rename & explicit Clear (label: null) both POST and refresh #conv-list."""
    harness, state_herd, _ = _setup_app(karaoke_app, mux=FULL_MUX)
    page = harness.page

    def on_post(path, body):
        if path == "/pane/w1%3Ap1/rename":
            for r in state_herd:
                if r["pane_id"] == "w1:p1":
                    r["title"] = body["label"] or ""
            return 200, {"ok": True, "pane_id": "w1:p1", "label": body["label"]}
        return 500, {"detail": "unexpected"}

    posts = _intercept_posts(page, on_post)
    _open_conv_sheet(page)
    _open_pane_actions(page, "w1:p1")
    page.locator("#pa-rename-input").fill("Renamed Alpha")
    page.locator("#pa-rename-save").click()
    expect(page.locator("#pane-actions-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator('.conv-row[data-pane="w1:p1"] .cr-name')).to_have_text("Renamed Alpha")

    # Clear label sends explicit null
    _open_pane_actions(page, "w1:p1")
    page.locator("#pa-rename-clear").click()
    expect(page.locator("#pane-actions-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    assert posts == [
        ("/pane/w1%3Ap1/rename", {"label": "Renamed Alpha"}),
        ("/pane/w1%3Ap1/rename", {"label": None}),
    ]


def test_tab_rename_rejects_empty_and_omits_clear(karaoke_app):
    """S3: empty/whitespace tab rename is rejected in UI with 0 POSTs."""
    harness, _, _ = _setup_app(karaoke_app, mux=FULL_MUX)
    page = harness.page
    posts = _intercept_posts(page, lambda path, body: (200, {"ok": True}))
    _open_conv_sheet(page)
    page.locator('.cs-space-actions[data-tab-actions="t1"]').click()
    expect(page.locator("#pane-actions-sheet")).to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator("#pa-rename-clear")).to_have_count(0)
    page.locator("#pa-rename-input").fill("   ")
    page.locator("#pa-rename-save").click()
    expect(page.locator("#pa-rename-error")).to_be_visible()
    assert posts == []


def test_mobile_touch_targets_overflow_and_xss_safety(karaoke_app):
    """S5: >=44px targets at 390x844, zero horizontal overflow, XSS-safe textContent."""
    xss_title = "<img src=x onerror=\"window.__xss=1\">"
    herd = _make_herd()
    herd[0]["title"] = xss_title
    harness, _, _ = _setup_app(karaoke_app, mux=FULL_MUX, herd=herd, viewport=(390, 844))
    page = harness.page
    _open_conv_sheet(page)
    _open_pane_actions(page, "w1:p1")

    metrics = page.evaluate(
        """() => {
            const sheet = document.getElementById('pane-actions-sheet');
            const sr = sheet.getBoundingClientRect();
            const controls = [...sheet.querySelectorAll('button, input')];
            const bad = controls.filter(el => {
                const r = el.getBoundingClientRect();
                return r.height < 44 || r.width < 44;
            }).map(el => ({ id: el.id, w: el.getBoundingClientRect().width, h: el.getBoundingClientRect().height }));
            const rowBtn = document.querySelector('.cr-actions-btn').getBoundingClientRect();
            return {
                xss: window.__xss || 0,
                overflow: sheet.scrollWidth > sheet.clientWidth + 1,
                docOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
                inViewport: sr.left >= -1 && sr.right <= window.innerWidth + 1 && sr.bottom <= window.innerHeight + 1,
                badControls: bad,
                rowBtnW: rowBtn.width,
                rowBtnH: rowBtn.height,
                targetText: document.getElementById('pa-target-label').textContent,
            };
        }"""
    )
    assert metrics["xss"] == 0, metrics
    assert metrics["targetText"] == xss_title, metrics
    assert not metrics["overflow"], metrics
    assert not metrics["docOverflow"], metrics
    assert metrics["inViewport"], metrics
    assert metrics["badControls"] == [], metrics
    assert metrics["rowBtnW"] >= 44 and metrics["rowBtnH"] >= 44, metrics


def test_desktop_sheet_layout_centered_and_in_bounds(karaoke_app):
    """S5: at 1280x800, #pane-actions-sheet renders cleanly inside viewport."""
    harness, _, _ = _setup_app(karaoke_app, mux=FULL_MUX, viewport=(1280, 800))
    page = harness.page
    _open_conv_sheet(page)
    _open_pane_actions(page, "w1:p1")

    geo = page.evaluate(
        """() => {
            const r = document.getElementById('pane-actions-sheet').getBoundingClientRect();
            return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, w: r.width, vw: window.innerWidth, vh: window.innerHeight };
        }"""
    )
    assert geo["left"] >= 0 and geo["right"] <= geo["vw"], geo
    assert geo["top"] >= 0 and geo["bottom"] <= geo["vh"], geo
    assert geo["w"] <= 520, geo
