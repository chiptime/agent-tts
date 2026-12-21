"""PinsSheet UI (P132-47): hold → Pin, the 🔖 mark, the bottom sheet and
«Mostrar en el chat», driven through the route-only harness.

Every request is mocked. The only routes touched are the P132-46b ones:
``GET/POST /pane/{id}/pins`` and ``DELETE /pane/{id}/pins/{pin}``. NOTHING
about pins happens at boot (S4), and a tap on a turn asks nothing: the first
request is a hold / right-click on a turn row, or the sheet opening.

S1 hold → Pin, mark, sheet newest first with excerpt + age.
S2 «Mostrar en el chat» reveals an old turn (``revealHistoryThrough``) and scrolls to it.
S3 optimistic unpin with rollback and a notice on refusal.
S4 no pins traffic at boot (``blocked_requests`` stays clean).
"""

from __future__ import annotations

import json
import re
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

PANE = "w1:p2"
PINS_PATH = "/pane/w1%3Ap2/pins"
RENDERED_PATH = "/conversation/w1%3Ap2/rendered"
HISTORY_QUERY = ("pane_id", "cursor", "limit")
OPEN = re.compile(r"\bopen\b")
MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}
SESSION = "ses_test0000session"

AGENT = [{
    "pane_id": PANE,
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | Pins",
    "cwd": "/repo",
    "session_id": SESSION,
    "focused": True,
    "last_turn": None,
}]

VIEW = {
    "status": {"active": True, "pane_id": PANE, "agent": "opencode",
               "agent_status": "working", "session_id": SESSION},
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

GLANCE = [
    {"role": "user", "text": "¿qué hace el parser?"},
    {"role": "assistant", "text": "El parser lee tokens y arma el árbol."},
]


def _history_page(turns, cursor=None):
    return {
        "pane_id": PANE, "agent": "opencode", "session_id": SESSION, "title": "Pins",
        "turns": turns, "reason": None, "cursor": cursor,
        "has_more": bool(cursor), "limit": 60,
    }


def _app(karaoke_app, *, history=None, glance=GLANCE, viewport=MOBILE, rendered=None):
    harness = karaoke_app()
    harness.page.set_viewport_size(viewport)
    harness.respond("/herd", AGENT)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/conversation", {
        "pane_id": PANE, "session_id": SESSION, "agent": "opencode",
        "turns": glance, "window": 20,
    }, query=("pane_id",))
    harness.respond(RENDERED_PATH, {
        "pane_id": PANE, "session_id": SESSION,
        "turns": rendered if rendered is not None else [
            {"turn_id": f"t{i}", "role": t["role"], "text": t["text"], "html": None, "map": None}
            for i, t in enumerate(glance)
        ],
    })
    harness.respond("/history", _history_page(history or []), query=HISTORY_QUERY)
    harness.respond(PINS_PATH, {"pins": [], "max_pins": 100})
    harness.load()
    expect(harness.page.locator("#glance-turns .gturn")).to_have_count(len(glance))
    return harness


def _item_id(page, role, text):
    return page.evaluate("([r, t]) => window.Pins.itemId(r, t)", [role, text])


def _pin(page, pid, role, text, *, ago=60, ts=None):
    pin = {
        "id": pid,
        "item_id": _item_id(page, role, text),
        "kind": "user" if role == "user" else "reply",
        "text": text,
        "pinned_at": time.time() - ago,
        "anchor": text[:80],
    }
    if ts:
        pin["ts"] = ts
    return pin


def _serve_pins(harness, pins):
    harness.respond(PINS_PATH, {"pins": pins, "max_pins": 100})


def _pins_requests(harness, method=None):
    """The pins ROUTES only (``/pins.js`` is the static asset, not traffic)."""
    return [r for r in harness.requests
            if re.match(r"^/pane/[^/]+/pins(/|$)", urlsplit(r.url).path)
            and (method is None or r.method == method)]


def _hold(page, locator, ms=700):
    box = locator.bounding_box()
    x = box["x"] + min(box["width"] / 2, 60)
    y = box["y"] + min(box["height"] / 2, 14)
    page.mouse.move(x, y)
    page.mouse.down()
    page.wait_for_timeout(ms)
    page.mouse.up()


def _glance(page, n):
    return page.locator("#glance-turns .gturn").nth(n)


def _open_history(page):
    page.evaluate("() => window.openHistoryTab && window.openHistoryTab()")
    expect(page.locator("#history-turns")).to_be_visible()


def _inside(page, row, container):
    """The row's rendered box lies within its scroll container's box."""
    return row.evaluate(
        """(el, sel) => {
            const r = el.getBoundingClientRect();
            const c = document.querySelector(sel).getBoundingClientRect();
            return r.top >= c.top - 1 && r.bottom <= c.bottom + 1 && r.height > 0;
        }""",
        container,
    )


def _box(locator):
    return locator.bounding_box()


# --------------------------------------------------------------------- S4


def test_boot_is_silent_and_everything_starts_closed(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    expect(page.locator("#pins-sheet")).not_to_have_class(OPEN)
    expect(page.locator("#pins-sheet")).to_have_attribute("inert", "")
    expect(page.locator("#pins-menu")).to_be_hidden()
    expect(page.locator("#pins-notice")).to_be_hidden()
    assert _pins_requests(harness) == []
    assert page.locator(".pin-mark").count() == 0
    _open_history(page)  # reading the history is not asking for pins either
    assert _pins_requests(harness) == []


def test_taps_ask_nothing_and_the_first_hold_reads_the_pins_once(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    row = _glance(page, 1)
    row.locator(".gt-role").click()  # a plain tap on a card: read-only, no traffic
    page.wait_for_timeout(150)
    assert _pins_requests(harness) == []
    expect(page.locator("#pins-menu")).to_be_hidden()
    _hold(page, row.locator(".gt-role"))
    expect(page.locator("#pins-menu")).to_be_visible()
    page.keyboard.press("Escape")
    _hold(page, row.locator(".gt-role"))
    expect(page.locator("#pins-menu")).to_be_visible()
    reads = _pins_requests(harness, "GET")
    assert len(reads) == 1 and urlsplit(reads[0].url).path == PINS_PATH


def test_a_short_press_or_a_scroll_never_opens_the_menu(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    row = _glance(page, 1).locator(".gt-role")
    box = row.bounding_box()
    page.mouse.move(box["x"] + 20, box["y"] + 6)
    page.mouse.down()
    page.mouse.move(box["x"] + 20, box["y"] + 80, steps=4)  # drags away: a scroll
    page.wait_for_timeout(700)
    page.mouse.up()
    expect(page.locator("#pins-menu")).to_be_hidden()


# --------------------------------------------------------------------- S1


def test_hold_on_a_glance_turn_pins_it_and_marks_it(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    text = GLANCE[1]["text"]
    harness.respond(PINS_PATH, {"pin": _pin(page, "Pn0001", "assistant", text)}, method="POST")

    _hold(page, _glance(page, 1).locator(".gt-role"))
    menu = page.locator("#pins-menu")
    expect(menu).to_be_visible()
    toggle = page.locator("#pins-menu-toggle")
    expect(toggle).to_have_text("Fijar mensaje")
    expect(toggle).to_be_enabled()
    assert page.locator(".pin-mark").count() == 0
    toggle.click()

    expect(menu).to_be_hidden()
    expect(_glance(page, 1)).to_have_class(re.compile(r"\bpinned\b"))
    mark = _glance(page, 1).locator(":scope > .pin-mark")
    expect(mark).to_be_visible()
    expect(mark).to_have_attribute("aria-label", "Mensaje fijado")
    expect(_glance(page, 0)).not_to_have_class(re.compile(r"\bpinned\b"))
    expect(page.locator("#pins-notice")).to_have_text("Mensaje fijado")

    posts = _pins_requests(harness, "POST")
    assert len(posts) == 1
    body = posts[0].post_data_json
    assert body == {"item_id": _item_id(page, "assistant", text), "kind": "reply", "text": text}
    # The mark lives beside the reader content, never inside it (karaoke).
    assert page.locator("#glance-turns .reader-content .pin-mark").count() == 0


def test_right_click_opens_the_same_menu_and_a_user_turn_pins_as_user(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    text = GLANCE[0]["text"]
    harness.respond(PINS_PATH, {"pin": _pin(page, "Pn0002", "user", text)}, method="POST")
    _glance(page, 0).locator(".gt-text").click(button="right")
    expect(page.locator("#pins-menu")).to_be_visible()
    page.locator("#pins-menu-toggle").click()
    expect(_glance(page, 0)).to_have_class(re.compile(r"\bpinned\b"))
    assert _pins_requests(harness, "POST")[0].post_data_json["kind"] == "user"


def test_hold_on_a_history_turn_sends_its_time_and_marks_the_row(karaoke_app):
    turns = [
        {"role": "user", "text": "hola historial", "created_at": "2026-12-20T10:00:00+00:00"},
        {"role": "assistant", "text": "respuesta vieja", "created_at": "2026-12-20T10:00:05+00:00"},
    ]
    harness = _app(karaoke_app, history=turns)
    page = harness.page
    _open_history(page)
    expect(page.locator("#history-turns .hturn")).to_have_count(2)
    harness.respond(PINS_PATH, {"pin": _pin(page, "Pn0003", "assistant", "respuesta vieja",
                                            ts="2026-12-20T10:00:05+00:00")}, method="POST")

    _hold(page, page.locator("#history-turns .hturn").nth(1).locator(".ht-role"))
    page.locator("#pins-menu-toggle").click()
    row = page.locator("#history-turns .hturn").nth(1)
    expect(row).to_have_class(re.compile(r"\bpinned\b"))
    expect(row.locator(":scope > .pin-mark")).to_be_visible()
    expect(page.locator("#history-turns .hturn").nth(0)).not_to_have_class(re.compile(r"\bpinned\b"))
    body = _pins_requests(harness, "POST")[0].post_data_json
    assert body["ts"] == "2026-12-20T10:00:05+00:00"
    assert body["kind"] == "reply"
    # Cards and raw text of the row are untouched by the mark.
    expect(row.locator(".ht-text")).to_have_text("respuesta vieja")


def test_an_already_pinned_turn_is_marked_after_the_first_hold_and_offers_unpin(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    _serve_pins(harness, [_pin(page, "Pn0004", "assistant", GLANCE[1]["text"])])
    assert page.locator(".pin-mark").count() == 0  # nothing read yet: no guess
    _hold(page, _glance(page, 1).locator(".gt-role"))
    expect(_glance(page, 1)).to_have_class(re.compile(r"\bpinned\b"))
    expect(page.locator("#pins-menu-toggle")).to_have_text("Quitar pin")


def test_a_turn_that_cannot_be_pinned_says_so_and_sends_nothing(karaoke_app):
    harness = _app(karaoke_app, glance=[{"role": "assistant", "text": "   "},
                                        {"role": "user", "text": "hola"}])
    page = harness.page
    _hold(page, _glance(page, 0).locator(".gt-role"))
    toggle = page.locator("#pins-menu-toggle")
    expect(toggle).to_have_text("Este mensaje no se puede fijar")
    expect(toggle).to_be_disabled()
    assert _pins_requests(harness, "POST") == []


def test_the_sheet_lists_newest_first_with_a_three_line_excerpt_and_age(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    long_text = "\n".join(f"línea {n}" for n in range(1, 7))
    _serve_pins(harness, [
        _pin(page, "PnOld001", "user", "el más viejo", ago=3 * 86400),
        _pin(page, "PnNew001", "assistant", long_text, ago=5 * 60),
        _pin(page, "PnMid001", "assistant", "uno del medio", ago=2 * 3600),
    ])
    page.locator("#pins-open").click()
    expect(page.locator("#pins-sheet")).to_have_class(OPEN)
    expect(page.locator("#pins-list")).to_have_attribute("aria-busy", "false")
    rows = page.locator("#pins-list .pin-row")
    expect(rows).to_have_count(3)
    assert [r.get_attribute("data-pin-id") for r in rows.all()] == ["PnNew001", "PnMid001", "PnOld001"]
    first = rows.nth(0)
    # Three lines, and an ellipsis on the last one because the pin had six.
    assert first.locator(".pin-excerpt").inner_text().split("\n") == ["línea 1", "línea 2", "línea 3 …"]
    expect(first.locator(".pin-time")).to_have_text("hace 5 min")
    expect(rows.nth(1).locator(".pin-time")).to_have_text("hace 2 h")
    expect(rows.nth(2).locator(".pin-time")).to_have_text("hace 3 d")
    expect(rows.nth(2).locator(".pin-who")).to_have_text(re.compile("tú", re.I))
    assert page.evaluate("document.activeElement.id") == "pins-close"
    assert len(_pins_requests(harness, "GET")) == 1


def test_an_empty_sheet_says_how_to_pin(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    page.locator("#pins-open").click()
    expect(page.locator("#pins-list .pin-state")).to_contain_text("Mantén pulsado")


def test_pin_text_is_data_never_markup(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    evil = '<img src=x onerror="window.__pwned=1"> **no** <b>negrita</b>'
    _serve_pins(harness, [_pin(page, "PnEvil01", "assistant", evil)])
    page.locator("#pins-open").click()
    expect(page.locator("#pins-list .pin-excerpt")).to_have_text(evil)
    page.locator("#pins-list .pin-open").click()
    expect(page.locator("#pins-detail-text")).to_have_text(evil)
    assert page.locator("#pins-sheet img, #pins-sheet b").count() == 0
    assert page.evaluate("window.__pwned") is None


def test_the_sheet_closes_by_x_backdrop_escape_and_android_back(karaoke_app):
    harness = _app(karaoke_app, viewport=DESKTOP)
    page = harness.page
    sheet = page.locator("#pins-sheet")
    page.locator("#pins-open").click()
    page.locator("#pins-close").click()
    expect(sheet).not_to_have_class(OPEN)
    assert page.evaluate("document.activeElement.id") == "pins-open"

    page.locator("#pins-open").click()
    page.keyboard.press("Escape")
    expect(sheet).not_to_have_class(OPEN)

    page.locator("#pins-open").click()
    page.mouse.click(5, 5)  # backdrop
    expect(sheet).not_to_have_class(OPEN)

    page.locator("#pins-open").click()
    expect(sheet).to_have_class(OPEN)
    page.go_back()
    expect(sheet).not_to_have_class(OPEN)
    assert page.url.startswith(harness.origin)


def test_escape_leaves_the_detail_before_it_leaves_the_sheet(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnDet001", "assistant", "contenido completo\ncon dos líneas")])
    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-open").click()
    expect(page.locator("#pins-detail")).to_be_visible()
    expect(page.locator("#pins-detail-text")).to_have_text("contenido completo\ncon dos líneas")
    expect(page.locator("#pins-list")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator("#pins-detail")).to_be_hidden()
    expect(page.locator("#pins-sheet")).to_have_class(OPEN)
    page.keyboard.press("Escape")
    expect(page.locator("#pins-sheet")).not_to_have_class(OPEN)


# ----------------------------------------------------------- layout / touch


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP], ids=["390x844", "1280x800"])
def test_touch_targets_and_geometry(karaoke_app, viewport):
    harness = _app(karaoke_app, viewport=viewport)
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnGeo001", "assistant", "uno\ndos\ntres\ncuatro", ago=30)])

    opener = _box(page.locator("#pins-open"))
    assert opener["width"] >= 44 and opener["height"] >= 44
    # Nothing covers the opener: the tap lands on it, not on a sibling.
    assert page.evaluate(
        """() => { const b = document.getElementById('pins-open').getBoundingClientRect();
                   const el = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
                   return el && el.id; }""") == "pins-open"
    for other in ("#history-find-toggle", "#cockpit-fullscreen-toggle"):
        o = _box(page.locator(other))
        assert opener["x"] + opener["width"] <= o["x"] + 0.5 or o["x"] + o["width"] <= opener["x"] + 0.5

    page.locator("#pins-open").click()
    sheet = _box(page.locator("#pins-sheet"))
    assert sheet["x"] >= -0.5 and sheet["x"] + sheet["width"] <= viewport["width"] + 0.5
    if viewport["width"] <= 480:
        assert round(sheet["width"]) == viewport["width"]
    else:
        assert sheet["width"] <= 560.5
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for selector in ("#pins-close", ".pin-open", ".pin-unpin"):
        b = _box(page.locator(selector).first)
        assert b["height"] >= 44 and b["width"] >= 44, selector
    page.locator("#pins-list .pin-open").click()
    for selector in ("#pins-detail-back", "#pins-show", "#pins-detail-unpin"):
        b = _box(page.locator(selector))
        assert b["height"] >= 44 and b["width"] >= 44, selector


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP], ids=["390x844", "1280x800"])
def test_menu_stays_inside_the_viewport_with_44px_items(karaoke_app, viewport):
    harness = _app(karaoke_app, viewport=viewport)
    page = harness.page
    _hold(page, _glance(page, 1).locator(".gt-role"))
    menu = page.locator("#pins-menu")
    expect(menu).to_be_visible()
    box = _box(menu)
    assert box["x"] >= 0 and box["y"] >= 0
    assert box["x"] + box["width"] <= viewport["width"] + 0.5
    assert box["y"] + box["height"] <= viewport["height"] + 0.5
    for selector in ("#pins-menu-toggle", "#pins-menu-list"):
        assert _box(page.locator(selector))["height"] >= 44
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()


def test_marks_leave_the_reader_surface_alone(karaoke_app):
    text = GLANCE[1]["text"]
    harness = _app(
        karaoke_app,
        rendered=[
            {"turn_id": "a", "role": "user", "text": GLANCE[0]["text"], "html": None, "map": None},
            {"turn_id": "b", "role": "assistant", "text": text,
             "html": "<p>El <strong>parser</strong> lee tokens y arma el árbol.</p>", "map": None},
        ],
    )
    page = harness.page
    row = _glance(page, 1)
    expect(row.locator(".reader-content")).to_contain_text("El parser lee tokens")
    before = row.locator(".reader-content").inner_html()
    _serve_pins(harness, [_pin(page, "PnRdr001", "assistant", text)])
    _hold(page, row.locator(".gt-role"))
    expect(row).to_have_class(re.compile(r"\bpinned\b"))
    assert row.locator(".reader-content").inner_html() == before
    assert row.locator(".reader-content .pin-mark").count() == 0
    # The mark is a direct child, painted over the card, never in flow.
    assert row.locator(":scope > .pin-mark").evaluate("el => getComputedStyle(el).position") == "absolute"


# --------------------------------------------------------------------- S2


def _numbered(n, prefix="Turno"):
    return [{"role": "user" if i % 2 == 0 else "assistant", "text": f"{prefix} {i}",
             "created_at": f"2026-12-20T10:{i % 60:02d}:00+00:00"} for i in range(n)]


def test_show_in_chat_reveals_an_old_turn_scrolls_and_flashes_the_mark(karaoke_app):
    turns = _numbered(70)  # the render window is the last 60: turns 0-9 start hidden
    harness = _app(karaoke_app, history=turns)
    page = harness.page
    target = turns[3]
    _serve_pins(harness, [_pin(page, "PnOld0003", target["role"], target["text"], ts=target["created_at"])])
    history_reads = lambda: [r for r in harness.requests if urlsplit(r.url).path == "/history"]
    assert history_reads() == []  # the history list was never opened

    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-open").click()
    expect(page.locator("#pins-detail-text")).to_have_text("Turno 3")
    page.locator("#pins-show").click()

    expect(page.locator("#pins-sheet")).not_to_have_class(OPEN)
    rows = page.locator("#history-turns .hturn")
    # revealHistoryThrough(3) extended the window upward: turns 3..69 now render.
    expect(rows).to_have_count(67)
    expect(page.locator("#tab-agent")).to_have_attribute("aria-selected", "true")
    row = rows.nth(0)
    expect(row.locator(".ht-text")).to_have_text("Turno 3")
    expect(row).to_have_class(re.compile(r"\bpinned\b"))
    expect(row).to_have_class(re.compile(r"\bpin-flash\b"))
    expect(row.locator(":scope > .pin-mark")).to_be_visible()
    assert _inside(page, row, "#history-turns")
    assert len(history_reads()) == 1  # no more pages were needed
    # The temporary flash goes away; the pin mark stays.
    expect(row).not_to_have_class(re.compile(r"\bpin-flash\b"), timeout=5000)
    expect(row).to_have_class(re.compile(r"\bpinned\b"))
    expect(page.locator("#pins-notice")).to_be_hidden()


def test_show_in_chat_walks_the_older_pages_to_find_a_pinned_turn(karaoke_app):
    page_two = _numbered(30, "Viejo")
    page_one = _numbered(60, "Reciente")
    harness = _app(karaoke_app, history=page_one)
    page = harness.page
    seen = []

    def serve(route):
        query = parse_qs(urlsplit(route.request.url).query)
        seen.append(query.get("cursor", [None])[0])
        if query.get("cursor"):
            payload = _history_page(page_two)
        else:
            payload = _history_page(page_one, cursor="c-older")
        route.fulfill(status=200, json=payload)

    page.route(re.compile(r"/history(\?|$)"), serve)
    target = page_two[4]
    _serve_pins(harness, [_pin(page, "PnFar0004", target["role"], target["text"], ts=target["created_at"])])

    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-open").click()
    page.locator("#pins-show").click()

    row = page.locator("#history-turns .hturn", has_text="Viejo 4")
    expect(row).to_have_count(1)
    expect(row).to_have_class(re.compile(r"\bpinned\b"))
    assert _inside(page, row, "#history-turns")
    assert seen == [None, "c-older"]
    expect(page.locator("#pins-notice")).to_be_hidden()


def test_show_in_chat_for_a_turn_that_is_gone_says_so(karaoke_app):
    harness = _app(karaoke_app, history=_numbered(5))
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnGone001", "assistant", "esto ya no está en ninguna página")])
    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-open").click()
    page.locator("#pins-show").click()
    expect(page.locator("#pins-notice")).to_have_text("El mensaje ya no está en el historial cargado.")
    expect(page.locator("#pins-sheet")).not_to_have_class(OPEN)


def test_show_in_chat_finds_the_first_member_of_a_pinned_glance_run(karaoke_app):
    turns = [
        {"role": "user", "text": "pregunta"},
        {"role": "assistant", "text": "parte uno"},
        {"role": "assistant", "text": "parte dos"},
    ]
    harness = _app(karaoke_app, history=turns)
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnRun0001", "assistant", "parte uno\n\nparte dos")])
    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-open").click()
    page.locator("#pins-show").click()
    row = page.locator("#history-turns .hturn").nth(1)
    expect(row.locator(".ht-text")).to_have_text("parte uno")
    expect(row).to_have_class(re.compile(r"\bpin-flash\b"))


# --------------------------------------------------------------------- S3


def _hold_routes(page, pattern, method):
    """Park every matching request until the test answers it."""
    parked = []

    def park(route):
        if route.request.method != method:
            return route.fallback()
        parked.append(route)

    page.route(pattern, park)
    return parked


def test_unpin_is_optimistic_and_a_refusal_rolls_it_back_with_a_notice(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    _serve_pins(harness, [
        _pin(page, "PnA00001", "assistant", "primero", ago=10),
        _pin(page, "PnB00001", "assistant", "segundo", ago=20),
        _pin(page, "PnC00001", "user", "tercero", ago=30),
    ])
    parked = _hold_routes(page, re.compile(r"/pane/w1%3Ap2/pins/[^/]+$"), "DELETE")
    page.locator("#pins-open").click()
    rows = page.locator("#pins-list .pin-row")
    expect(rows).to_have_count(3)

    rows.nth(1).locator(".pin-unpin").click()
    # The server has not answered yet, and the row is already gone.
    expect(rows).to_have_count(2)
    assert [r.get_attribute("data-pin-id") for r in rows.all()] == ["PnA00001", "PnC00001"]
    page.wait_for_timeout(100)
    assert len(parked) == 1
    assert parked[0].request.url.endswith("/pane/w1%3Ap2/pins/PnB00001")

    parked[0].fulfill(status=500, json={"detail": "No se pudo quitar el pin."})
    expect(rows).to_have_count(3)
    assert [r.get_attribute("data-pin-id") for r in rows.all()] == ["PnA00001", "PnB00001", "PnC00001"]
    notice = page.locator("#pins-notice")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("No se pudo quitar el pin.")
    expect(notice).to_have_attribute("data-kind", "error")


def test_a_refusal_restores_the_mark_on_the_turn_too(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnMark001", "assistant", GLANCE[1]["text"])])
    parked = _hold_routes(page, re.compile(r"/pane/w1%3Ap2/pins/[^/]+$"), "DELETE")
    _hold(page, _glance(page, 1).locator(".gt-role"))
    expect(_glance(page, 1)).to_have_class(re.compile(r"\bpinned\b"))
    page.locator("#pins-menu-toggle").click()  # «Quitar pin»
    expect(_glance(page, 1)).not_to_have_class(re.compile(r"\bpinned\b"))
    assert page.locator(".pin-mark").count() == 0
    page.wait_for_timeout(100)
    parked[0].fulfill(status=409, json={"detail": "El panel no tiene una sesión identificada."})
    expect(_glance(page, 1)).to_have_class(re.compile(r"\bpinned\b"))
    expect(_glance(page, 1).locator(":scope > .pin-mark")).to_be_visible()
    expect(page.locator("#pins-notice")).to_contain_text("El panel no tiene una sesión identificada.")


def test_an_accepted_unpin_stays_gone_and_the_request_is_a_delete(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnOk00001", "assistant", "adiós"),
                          _pin(page, "PnOk00002", "user", "queda", ago=999)])
    harness.respond(f"{PINS_PATH}/PnOk00001", {"ok": True, "removed": True}, method="DELETE")
    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-row").first.locator(".pin-unpin").click()
    expect(page.locator("#pins-list .pin-row")).to_have_count(1)
    page.wait_for_timeout(300)
    deletes = _pins_requests(harness, "DELETE")
    assert [urlsplit(r.url).path for r in deletes] == [f"{PINS_PATH}/PnOk00001"]
    expect(page.locator("#pins-list .pin-row")).to_have_count(1)
    expect(page.locator("#pins-notice")).to_be_hidden()


def test_unpin_from_the_detail_returns_to_the_list(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    _serve_pins(harness, [_pin(page, "PnDt00001", "assistant", "detalle")])
    harness.respond(f"{PINS_PATH}/PnDt00001", {"ok": True, "removed": True}, method="DELETE")
    page.locator("#pins-open").click()
    page.locator("#pins-list .pin-open").click()
    page.locator("#pins-detail-unpin").click()
    expect(page.locator("#pins-detail")).to_be_hidden()
    expect(page.locator("#pins-list .pin-row")).to_have_count(0)
    expect(page.locator("#pins-list .pin-state")).to_contain_text("Mantén pulsado")


def test_a_refused_pin_shows_the_servers_words_and_marks_nothing(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    detail = "Esta sesión ya tiene el máximo de pins (100); desfija alguno antes."
    harness.respond(PINS_PATH, {"detail": detail}, method="POST", status=409)
    _hold(page, _glance(page, 1).locator(".gt-role"))
    page.locator("#pins-menu-toggle").click()
    notice = page.locator("#pins-notice")
    expect(notice).to_contain_text("No se pudo fijar.")
    expect(notice).to_contain_text(detail)
    assert page.locator(".pin-mark").count() == 0
    expect(_glance(page, 1)).not_to_have_class(re.compile(r"\bpinned\b"))


def test_a_failed_read_offers_a_retry(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    harness.respond(PINS_PATH, {"detail": "boom"}, status=500)
    page.locator("#pins-open").click()
    expect(page.locator("#pins-list .pin-state")).to_have_text("No se pudieron cargar los fijados.")
    _serve_pins(harness, [_pin(page, "PnRtr001", "assistant", "ya sí")])
    page.locator("#pins-list .pin-retry").click()
    expect(page.locator("#pins-list .pin-row")).to_have_count(1)


# ------------------------------------------------------------------- i18n


def test_the_whole_surface_speaks_english_when_the_locale_is_english(karaoke_app):
    harness = karaoke_app()
    harness.page.add_init_script("localStorage.setItem('brain:locale:v1', 'en')")
    harness.page.set_viewport_size(MOBILE)
    harness.respond("/herd", AGENT)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/conversation", {"pane_id": PANE, "session_id": SESSION, "agent": "opencode",
                                      "turns": GLANCE, "window": 20}, query=("pane_id",))
    harness.respond(RENDERED_PATH, {"pane_id": PANE, "session_id": SESSION, "turns": []})
    harness.respond(PINS_PATH, {"pins": [], "max_pins": 100})
    harness.load()
    page = harness.page
    expect(page.locator("#pins-open")).to_have_attribute("aria-label", "Pinned messages")
    expect(page.locator("#pins-sheet .cs-title")).to_have_text("Pinned")
    _hold(page, _glance(page, 1).locator(".gt-role"))
    expect(page.locator("#pins-menu-toggle")).to_have_text("Pin message")
    expect(page.locator("#pins-menu-list")).to_have_text("Show pinned")
