"""«@» file-path autocomplete in the composer (P132-16), real DOM.

Typing ``@<token>`` in the composer (inline or inside the expanded layer)
asks the EXISTING ``GET /workspace/search?mode=filename&q=<token>&pane_id=``
after a ~250 ms debounce and offers the matching relative paths; a tap,
Enter or Tab swaps the token for the path. Pinned here with real Chromium:

- S1: ``@sr`` opens the list with the fixture's paths, every row a >=44 px
  target at 390x844 (rendered boundingClientRect) and on desktop, inside
  the expanded layer too; nothing is requested at boot; rows are text.
- S2: the pick replaces the token with the relative path (quoted only when
  it holds whitespace), closes the list, keeps the focus and the caret
  right after the path, and the inline box re-measures its height.
- S3: an unfocused composer, a bare «@», an email, a blur or a pane change
  mean ZERO requests, a cancelled timer and a discarded stale answer.
- S4: 4xx/5xx/network failures close the list silently — no toast.

Every request is mocked; the harness fails closed on undeclared traffic.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

PANE = "w1:p2"
PANE_B = "w1:p3"
MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}
VIEWPORTS = [MOBILE, DESKTOP]
IDS = ["390x844", "1280x800"]

WORKING_AGENT = {
    "pane_id": PANE,
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | Trabajando",
    "cwd": "/repo",
    "session_id": "ses_test0000session",
    "focused": True,
    "last_turn": None,
}

VIEW = {
    "status": {
        "active": True,
        "pane_id": PANE,
        "agent": "opencode",
        "agent_status": "working",
        "session_id": "ses_test0000session",
    },
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

LONG_PATH = "src/herdr_brain/static/i18n/strings_report_generator_with_a_long_name.js"


def _result(path):
    return {"path": path, "name": path.rsplit("/", 1)[-1], "size": 1, "mtime": 0}


# The fixture workspace: every path contains «sr». The list orders them
# directories first, then shallower, then lexicographic (at-complete.js).
RESULTS = [
    _result("src/herdr_brain/static/app.js"),
    _result("srv/README.md"),
    _result("src/herdr_brain/server.py"),
    _result("tests/js/csr.test.js"),
    _result("docs/sre guide.md"),
    _result(LONG_PATH),
]
EXPECTED_ORDER = [
    "docs/sre guide.md",
    "srv/README.md",
    "src/herdr_brain/server.py",
    "tests/js/csr.test.js",
    "src/herdr_brain/static/app.js",
    LONG_PATH,
]

SEARCH = {
    "cwd": "/repo", "available": True, "query": "sr", "mode": "filename",
    "results": RESULTS, "truncated": False,
}


def _app(karaoke_app, *, viewport=None, two_panes=False, search=SEARCH, status=200):
    harness = karaoke_app()
    if viewport:
        harness.page.set_viewport_size(viewport)
    herd = [dict(WORKING_AGENT)]
    if two_panes:
        herd.append(dict(WORKING_AGENT, pane_id=PANE_B, session_id="ses_other0000sess",
                         focused=False, title="OC | Otro"))
    harness.respond("/herd", herd)

    def view(route):
        pane = parse_qs(urlsplit(route.request.url).query).get("pane_id", [PANE])[0]
        route.fulfill(json=dict(VIEW, status=dict(VIEW["status"], pane_id=pane)))

    harness.page.route(re.compile(r".*/view(\?.*)?$"), view)
    harness.respond("/workspace/search", search, status=status,
                    query=("pane_id", "q", "mode"))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.load()
    expect(harness.page.locator("#pane-reply")).to_have_attribute("data-pane", PANE)
    return harness


def _rect(page, selector):
    return page.locator(selector).evaluate(
        "el => { const r = el.getBoundingClientRect();"
        " return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }")


def _box(page):
    return page.locator("#pane-reply-input")


def _list(page):
    return page.locator("#at-complete")


def _rows(page):
    return page.locator("#at-complete .at-item")


def _paths(page):
    return _rows(page).evaluate_all("els => els.map(el => el.getAttribute('data-path'))")


def _search_requests(harness):
    return [r for r in harness.requests
            if r.method == "GET" and urlsplit(r.url).path == "/workspace/search"]


def _reply_posts(harness):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith("/pane/reply")]


def _type(page, text):
    _box(page).press_sequentially(text)


def _wait_list(page):
    expect(_list(page)).to_be_visible()
    return _paths(page)


def _quiet(page, ms=600):
    """Outlive the 250 ms debounce: whatever was pending had time to fire."""
    page.wait_for_timeout(ms)


def _switch(page, pane):
    page.locator(f'.conv-row[data-pane="{pane}"]').click()
    expect(page.locator("#pane-reply")).to_have_attribute("data-pane", pane)


def _expand(page):
    _box(page).focus()
    expect(page.locator("#reply-expand")).to_be_visible()
    page.locator("#reply-expand").click()
    expect(page.locator("#composer-expanded")).to_be_visible()


def _assert_rows_are_targets(page, viewport):
    count = _rows(page).count()
    assert count >= 3
    for i in range(count):
        box = _rows(page).nth(i).bounding_box()
        assert box["height"] >= 44, f"row {i} is {box['height']}px tall"
        assert box["width"] >= 44
    _assert_list_fits(page, viewport)


def _assert_list_fits(page, viewport):
    """The whole list sits inside the viewport (its height cap follows the
    room it has), whatever side of the composer box it landed on."""
    whole = _rect(page, "#at-complete")
    assert whole["y"] >= 0 and whole["b"] <= viewport["height"], whole
    assert whole["x"] >= 0 and whole["r"] <= viewport["width"], whole
    assert whole["w"] >= 140, whole  # never narrower than a narrow box
    return whole


def _assert_list_clears_the_box(page):
    """Inline: the list hangs above or below the short box, never over it."""
    box, area = _rect(page, "#at-complete"), _rect(page, "#pane-reply-input")
    assert box["b"] <= area["y"] + 1 or box["y"] >= area["b"] - 1, (box, area)


# ---------------------------------------------------------------- boot / S1


def test_boot_loads_the_module_and_requests_nothing(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    assert page.evaluate("() => typeof window.AtComplete.createAtComplete") == "function"
    assert page.evaluate("() => typeof window.AtComplete.detectToken") == "function"
    assert page.locator("#at-complete").count() == 1
    expect(_list(page)).to_be_hidden()
    assert _search_requests(harness) == []
    assert page.locator("#at-complete").get_attribute("role") == "listbox"
    assert page.locator("#at-complete").get_attribute("aria-label") == (
        "Rutas del espacio de trabajo que coinciden")


@pytest.mark.parametrize("viewport", VIEWPORTS, ids=IDS)
def test_s1_typing_an_at_token_opens_the_list_with_matching_paths(karaoke_app, viewport):
    harness = _app(karaoke_app, viewport=viewport)
    page = harness.page
    _type(page, "@sr")
    assert _wait_list(page) == EXPECTED_ORDER
    # One request, the real route contract, the active pane.
    requests = _search_requests(harness)
    assert len(requests) == 1
    query = parse_qs(urlsplit(requests[0].url).query)
    assert query == {"mode": ["filename"], "q": ["sr"], "pane_id": [PANE]}
    _assert_rows_are_targets(page, viewport)
    # Inline, the list hangs ABOVE or BELOW the composer box (the side with
    # room: the phone composer sits on top of the screen, the desktop one
    # at the bottom), never over it.
    _assert_list_clears_the_box(page)
    # The typed fragment is a text node inside the label, never markup.
    first = _rows(page).first
    assert first.locator(".at-path").text_content() == "docs/sre guide.md"
    assert first.locator("b.at-hit").text_content() == "sr"  # the typed fragment
    assert first.locator("b.at-hit").count() == 1
    # The «/» palette owns nothing here.
    expect(page.locator("#cmd-palette")).to_be_hidden()
    expect(page.locator("#cmd-palette-backdrop")).to_be_hidden()
    assert _reply_posts(harness) == []


def test_s1_the_list_opens_inside_the_expanded_composer(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _expand(page)
    _type(page, "@sr")
    assert _wait_list(page) == EXPECTED_ORDER
    _assert_rows_are_targets(page, MOBILE)
    # Over the lower end of the fullscreen draft, never outside the layer's box.
    box, area = _rect(page, "#at-complete"), _rect(page, "#pane-reply-input")
    assert box["b"] <= area["b"] + 1, (box, area)
    assert page.evaluate(
        "() => document.getElementById('composer-expanded-slot').contains("
        "document.getElementById('pane-reply-input'))")
    assert len(_search_requests(harness)) == 1


def test_s1_rows_are_text_nodes_never_markup(karaoke_app):
    hostile = _result("<img onerror=alert(1)>.md")
    harness = _app(karaoke_app, viewport=MOBILE,
                   search={**SEARCH, "results": [hostile]})
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    assert _rows(page).count() == 1
    assert _rows(page).first.get_attribute("data-path") == hostile["path"]
    assert _rows(page).first.locator(".at-path").text_content() == hostile["path"]
    assert page.locator("#at-complete img").count() == 0
    # button > label span > one text span: nothing in the path became an element.
    assert page.locator("#at-complete *").evaluate_all(
        "els => els.map(el => el.tagName).join()") == "BUTTON,SPAN,SPAN"


def test_s1_typing_more_narrows_through_one_new_request(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    _type(page, "v")
    page.wait_for_function(
        "() => __karaokeHarness.fetchCalls.filter(u => u.includes('/workspace/search')).length === 2")
    page.wait_for_function(
        "() => document.querySelector('#at-complete .at-hit') !== null"
        " && document.querySelector('#at-complete .at-hit').textContent === 'srv'")
    queries = [parse_qs(urlsplit(r.url).query)["q"] for r in _search_requests(harness)]
    assert queries == [["sr"], ["srv"]]


# ---------------------------------------------------------------- S2


def test_s2_a_tap_inserts_the_relative_path_and_closes(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    _rows(page).filter(has_text="src/herdr_brain/server.py").first.click()
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == "src/herdr_brain/server.py "
    assert page.evaluate("() => document.activeElement.id") == "pane-reply-input"
    assert _box(page).evaluate("el => [el.selectionStart, el.selectionEnd]") == [26, 26]
    assert _reply_posts(harness) == []
    assert len(_search_requests(harness)) == 1


def test_s2_the_tap_inserts_the_relative_path_inside_the_expanded_composer(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _expand(page)
    _type(page, "mira @sr")  # text before the token, the caret inside it
    assert _wait_list(page) == EXPECTED_ORDER
    _rows(page).filter(has_text="srv/README.md").first.click()
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == "mira srv/README.md "
    assert _box(page).evaluate("el => [el.selectionStart, el.selectionEnd]") == [19, 19]
    assert page.evaluate("() => document.activeElement.id") == "pane-reply-input"
    expect(page.locator("#composer-expanded")).to_be_visible()
    assert _reply_posts(harness) == []


def test_s2_enter_inserts_the_highlighted_row_and_never_sends(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    assert _rows(page).first.get_attribute("aria-selected") == "true"
    page.keyboard.press("ArrowDown")
    assert _rows(page).nth(1).get_attribute("aria-selected") == "true"
    assert _rows(page).nth(0).get_attribute("aria-selected") == "false"
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Enter")
    expect(_list(page)).to_be_hidden()
    # Enter belonged to the list: the second row was picked, nothing was posted.
    assert _box(page).input_value() == "srv/README.md "
    assert _reply_posts(harness) == []


def test_s2_tab_inserts_the_highlighted_row_and_keeps_the_focus(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    page.keyboard.press("Tab")
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == '"docs/sre guide.md" '
    assert page.evaluate("() => document.activeElement.id") == "pane-reply-input"
    assert _reply_posts(harness) == []


def test_s2_a_path_with_whitespace_is_inserted_quoted(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    _rows(page).filter(has_text="docs/sre guide.md").first.click()
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == '"docs/sre guide.md" '
    assert _box(page).evaluate("el => el.selectionStart") == 20


def test_s2_the_insertion_replaces_only_the_token_and_keeps_the_text_before_it(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "mira @sr")  # text before the token, the caret inside it
    _wait_list(page)
    page.keyboard.press("Enter")
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == 'mira "docs/sre guide.md" '
    assert _box(page).evaluate("el => [el.selectionStart, el.selectionEnd]") == [25, 25]
    assert _reply_posts(harness) == []


def test_s2_a_long_path_grows_the_inline_box_without_a_keystroke(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    before = _rect(page, "#pane-reply-input")["h"]
    _rows(page).filter(has_text="strings_report_generator").first.click()
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == LONG_PATH + " "
    after = _rect(page, "#pane-reply-input")["h"]
    assert after > before + 15, (before, after)  # the box re-measured: the path wraps


def test_s2_escape_closes_the_list_and_keeps_the_draft(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    page.keyboard.press("Escape")
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == "@sr"
    assert page.evaluate("() => document.activeElement.id") == "pane-reply-input"
    assert _reply_posts(harness) == []


def test_s2_escape_inside_the_expanded_composer_closes_the_list_first(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _expand(page)
    _type(page, "@sr")
    _wait_list(page)
    page.keyboard.press("Escape")
    expect(_list(page)).to_be_hidden()
    # The layer's own Escape handler honours defaultPrevented: only the list went.
    expect(page.locator("#composer-expanded")).to_be_visible()
    assert _box(page).input_value() == "@sr"
    page.keyboard.press("Escape")
    expect(page.locator("#composer-expanded")).to_be_hidden()
    assert _box(page).input_value() == "@sr"
    assert _reply_posts(harness) == []


# ---------------------------------------------------------------- S3


def test_s3_a_bare_at_makes_no_request(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@")
    _quiet(page)
    assert _search_requests(harness) == []
    expect(_list(page)).to_be_hidden()


def test_s3_an_unfocused_composer_makes_no_request(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    page.evaluate("""() => {
        const el = document.getElementById('pane-reply-input');
        el.value = '@sr';
        el.dispatchEvent(new Event('input', {bubbles: true}));
    }""")
    assert page.evaluate(
        "() => document.activeElement !== document.getElementById('pane-reply-input')")
    _quiet(page)
    assert _search_requests(harness) == []
    expect(_list(page)).to_be_hidden()


def test_s3_an_email_address_is_never_a_token(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "escribile a foo@bar.com")
    _quiet(page)
    assert _search_requests(harness) == []
    expect(_list(page)).to_be_hidden()


def test_s3_blur_cancels_the_pending_debounce(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    page.evaluate("() => document.getElementById('pane-reply-input').blur()")
    _quiet(page)
    assert _search_requests(harness) == []
    expect(_list(page)).to_be_hidden()


def test_s3_blur_aborts_the_in_flight_request_and_discards_its_answer(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    held = []

    def hold(route):
        held.append(route)

    page.route(re.compile(r".*/workspace/search(\?.*)?$"), hold)
    with page.expect_request(lambda r: urlsplit(r.url).path == "/workspace/search"):
        _type(page, "@sr")
    page.evaluate("() => document.getElementById('pane-reply-input').blur()")
    assert len(held) == 1
    held[0].fulfill(json=SEARCH)
    _quiet(page, 300)
    expect(_list(page)).to_be_hidden()
    assert _box(page).input_value() == "@sr"


def test_s3_a_pane_change_discards_the_stale_answer(karaoke_app):
    # Desktop: the conversation rows (the pane switch) are visible there.
    harness = _app(karaoke_app, viewport=DESKTOP, two_panes=True)
    page = harness.page
    held = []

    def hold(route):
        held.append(route)

    page.route(re.compile(r".*/workspace/search(\?.*)?$"), hold)
    with page.expect_request(lambda r: urlsplit(r.url).path == "/workspace/search"):
        _type(page, "@sr")
    _switch(page, PANE_B)
    expect(_box(page)).to_have_value("")  # B's composer starts clean
    assert len(held) == 1
    held[0].fulfill(json=SEARCH)
    _quiet(page, 300)
    expect(_list(page)).to_be_hidden()
    expect(_box(page)).to_have_value("")  # the stale rows never landed in B's draft


def test_s3_typing_past_the_token_closes_the_list_and_opens_nothing_more(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    _type(page, "@sr")
    _wait_list(page)
    _type(page, " ")
    expect(_list(page)).to_be_hidden()
    _quiet(page)
    assert len(_search_requests(harness)) == 1


def test_s3_an_answer_with_no_match_leaves_the_list_closed(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE,
                   search={**SEARCH, "available": True, "results": []})
    page = harness.page
    with page.expect_request(lambda r: urlsplit(r.url).path == "/workspace/search"
                             and parse_qs(urlsplit(r.url).query)["q"] == ["zz"]):
        _type(page, "@zz")
    _quiet(page, 300)
    expect(_list(page)).to_be_hidden()


# ---------------------------------------------------------------- S4


@pytest.mark.parametrize("status", [404, 500])
def test_s4_an_http_error_closes_silently_without_a_toast(karaoke_app, status):
    harness = _app(karaoke_app, viewport=MOBILE, search={"detail": "nope"}, status=status)
    page = harness.page
    _type(page, "@sr")
    page.wait_for_function(
        "() => __karaokeHarness.fetchCalls.filter(u => u.includes('/workspace/search')).length === 1")
    _quiet(page, 300)
    expect(_list(page)).to_be_hidden()
    expect(page.locator("#toast")).to_be_hidden()
    assert _box(page).input_value() == "@sr"
    assert page.evaluate("() => document.activeElement.id") == "pane-reply-input"


def test_s4_a_network_failure_closes_silently_without_a_toast(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    page.route(re.compile(r".*/workspace/search(\?.*)?$"), lambda route: route.abort("failed"))
    _type(page, "@sr")
    _quiet(page)
    expect(_list(page)).to_be_hidden()
    expect(page.locator("#toast")).to_be_hidden()
    assert _box(page).input_value() == "@sr"
    # The next token still works once the network is back (the harness route).
    page.unroute(re.compile(r".*/workspace/search(\?.*)?$"))
    _type(page, "v")
    assert _wait_list(page) == EXPECTED_ORDER
