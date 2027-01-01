"""Composer multiline + expanded layer (P132-13), driven through the
route-only harness.

The composer is a ``<textarea rows="1">`` that grows with its text up to a
~6-line cap and scrolls internally past it (S1); the expand trigger opens a
``100dvh`` layer under ``document.body`` that edits the SAME element (S2),
closes through Escape / Collapse / Send and never through a tap outside
(S3), and a pane change collapses it while the draft survives (S4).

Every request is mocked. The only route written is ``POST /pane/reply``
(the composer's verified path); nothing happens at boot.
"""

from __future__ import annotations

import json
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

WORKING_AGENT = [
    {
        "pane_id": PANE,
        "agent": "opencode",
        "agent_status": "working",
        "title": "OC | Trabajando",
        "cwd": "/repo",
        "session_id": "ses_test0000session",
        "focused": True,
        "last_turn": None,
    }
]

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


def _app(karaoke_app, *, viewport=None, two_panes=False):
    harness = karaoke_app()
    harness.page.add_init_script(
        "localStorage.setItem('herdr-brain-settings-v1', '{\"sentSuggest\":false}')")
    if viewport:
        harness.page.set_viewport_size(viewport)
    herd = [dict(WORKING_AGENT[0])]
    if two_panes:
        herd.append(dict(WORKING_AGENT[0], pane_id=PANE_B, session_id="ses_other0000sess",
                         focused=False, title="OC | Otro"))
    harness.respond("/herd", herd)

    def view(route):
        pane = parse_qs(urlsplit(route.request.url).query).get("pane_id", [PANE])[0]
        route.fulfill(json=dict(VIEW, status=dict(VIEW["status"], pane_id=pane)))

    harness.page.route(re.compile(r".*/view(\?.*)?$"), view)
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


def _reply_posts(harness):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith("/pane/reply")]


def _expect_reply(page):
    return page.expect_request(
        lambda request: request.url.endswith("/pane/reply") and request.method == "POST")


def _expand(harness, text=None):
    """Focus the composer (the bar with the trigger exists only then) and tap ⤢."""
    page = harness.page
    if text is not None:
        _box(page).fill(text)
    _box(page).focus()
    expect(page.locator("#reply-expand")).to_be_visible()
    page.locator("#reply-expand").click()
    expect(page.locator("#composer-expanded")).to_be_visible()
    return page


def _collapsed(page):
    expect(page.locator("#composer-expanded")).to_be_hidden()
    assert page.evaluate(
        "() => document.getElementById('pane-reply-input').parentElement.id") == "pane-reply"


# ---------------------------------------------------------------- S1


@pytest.mark.parametrize("viewport", VIEWPORTS, ids=IDS)
def test_s1_the_textarea_grows_with_its_lines_and_scrolls_past_the_cap(karaoke_app, viewport):
    page = _app(karaoke_app, viewport=viewport).page
    box = _box(page)
    assert box.evaluate("el => el.tagName") == "TEXTAREA"
    assert box.evaluate("el => el.rows") == 1
    idle = _rect(page, "#pane-reply-input")["h"]
    assert 44 <= idle <= 46, idle  # exactly the single-line input's row height
    assert box.evaluate("el => getComputedStyle(el).overflowY") == "hidden"

    box.fill("una línea")
    one = _rect(page, "#pane-reply-input")["h"]
    assert abs(one - idle) <= 1, (one, idle)

    box.fill("uno\ndos\ntres")
    three = _rect(page, "#pane-reply-input")["h"]
    assert three >= one + 2 * 20, (three, one)  # 3 lines: two more rows of text
    assert box.evaluate("el => getComputedStyle(el).overflowY") == "hidden"

    box.fill("\n".join(f"línea {i}" for i in range(14)))
    capped = _rect(page, "#pane-reply-input")["h"]
    assert 140 <= capped <= 160, capped  # ~6 lines
    assert box.evaluate("el => el.scrollHeight > el.clientHeight + 4")  # internal scroll
    assert box.evaluate("el => getComputedStyle(el).overflowY") == "auto"
    assert box.evaluate("el => getComputedStyle(el).resize") == "none"

    box.fill("")
    assert abs(_rect(page, "#pane-reply-input")["h"] - idle) <= 1
    assert box.evaluate("el => getComputedStyle(el).overflowY") == "hidden"


def test_s1_a_sent_reply_resets_the_height_and_posts_the_multiline_text(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    box = _box(page)
    idle = _rect(page, "#pane-reply-input")["h"]
    box.fill("primera\nsegunda\ntercera")
    grown = _rect(page, "#pane-reply-input")["h"]
    assert grown > idle + 20
    with _expect_reply(page) as captured:
        page.locator("#pane-reply-send").click()
    assert json.loads(captured.value.post_data) == {"pane_id": PANE, "text": "primera\nsegunda\ntercera"}
    expect(box).to_have_value("")
    page.wait_for_function(
        "() => document.getElementById('pane-reply-input').getBoundingClientRect().height <= 46")
    assert len(_reply_posts(harness)) == 1


def test_s1_enter_sends_and_shift_enter_breaks_a_line(karaoke_app):
    """The single-line contract holds: Enter sends, Shift+Enter is a newline."""
    harness = _app(karaoke_app, viewport=DESKTOP)
    page = harness.page
    box = _box(page)
    box.focus()
    box.press_sequentially("hola")
    box.press("Shift+Enter")
    box.press_sequentially("mundo")
    assert box.input_value() == "hola\nmundo"
    assert _reply_posts(harness) == []
    with _expect_reply(page) as captured:
        box.press("Enter")
    assert json.loads(captured.value.post_data) == {"pane_id": PANE, "text": "hola\nmundo"}
    expect(box).to_have_value("")


def test_s1_an_ime_composition_enter_never_sends(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    box = _box(page)
    box.focus()
    box.evaluate("el => el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true})))")
    box.evaluate("el => el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', keyCode: 229, bubbles: true})))")
    page.wait_for_timeout(200)
    assert _reply_posts(harness) == []


def test_s1_composer_draft_append_keeps_real_line_breaks_and_the_height_follows(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    box = _box(page)
    box.fill("borrador")
    assert page.evaluate(
        "p => window.ComposerDraft.append(p, 'línea uno\\nlínea dos')", PANE) is True
    assert box.input_value() == "borrador\n\nlínea uno\nlínea dos"
    # Four lines now: the box grew with the appended text, no keystroke needed.
    assert _rect(page, "#pane-reply-input")["h"] >= 44 + 3 * 20
    assert _reply_posts(harness) == []


def test_s1_a_paste_into_the_textarea_still_lands_in_the_draft(karaoke_app):
    """Compatibility: the paste seam (attachments.js) reads the same node."""
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    box = _box(page)
    box.focus()
    page.evaluate("""() => {
        const el = document.getElementById('pane-reply-input');
        const dt = new DataTransfer();
        dt.setData('text/plain', 'pegado\\ncon salto');
        el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true}));
    }""")
    expect(box).to_have_value("pegado\ncon salto")


# ---------------------------------------------------------------- S2


@pytest.mark.parametrize("viewport", VIEWPORTS, ids=IDS)
def test_s2_the_layer_spans_the_viewport_with_safe_area_and_shares_the_draft(karaoke_app, viewport):
    page = _app(karaoke_app, viewport=viewport).page
    box = _box(page)
    # Idle: no layer, no trigger (the bar exists only while the composer has the focus).
    expect(page.locator("#composer-expanded")).to_be_hidden()
    expect(page.locator("#reply-expand")).to_be_hidden()

    box.fill("borrador\ncon dos líneas")
    box.focus()
    trigger = _rect(page, "#reply-expand")
    assert trigger["w"] >= 44 and trigger["h"] >= 44, trigger
    page.locator("#reply-expand").click()
    layer = page.locator("#composer-expanded")
    expect(layer).to_be_visible()
    assert page.locator("#pane-reply-input").count() == 1  # the SAME element moved, never a copy
    assert page.evaluate("""() => document.getElementById('composer-expanded-slot')
        .contains(document.getElementById('pane-reply-input'))""")
    assert page.locator("#reply-expand").get_attribute("aria-expanded") == "true"

    rect = _rect(page, "#composer-expanded")
    assert abs(rect["y"]) <= 1 and abs(rect["h"] - viewport["height"]) <= 1, rect  # 100dvh
    if viewport is MOBILE:
        assert abs(rect["x"]) <= 1 and abs(rect["w"] - viewport["width"]) <= 1, rect
    else:
        assert abs(rect["w"] - 760) <= 1, rect  # the reading column width
        assert abs(rect["x"] - (viewport["width"] - 760) / 2) <= 1, rect  # centered
    # env(safe-area-inset-top) resolves to 0 on a device without a notch; the
    # declaration itself is pinned in tests/js.
    assert page.evaluate(
        "() => getComputedStyle(document.getElementById('composer-expanded')).paddingTop") == "0px"
    assert page.evaluate("() => getComputedStyle(document.getElementById('pane-reply-input')).resize") == "none"
    box_rect = _rect(page, "#pane-reply-input")
    assert box_rect["y"] >= 44  # under the bar
    assert box_rect["h"] >= viewport["height"] / 2, box_rect  # the editor owns the layer
    assert box_rect["b"] <= viewport["height"]

    # Typing continues in the same draft; Enter is a newline inside the layer.
    page.keyboard.press("Control+End")
    page.keyboard.press("Enter")
    page.keyboard.press_sequentially("y tercera")
    assert box.input_value() == "borrador\ncon dos líneas\ny tercera"

    collapse = _rect(page, "#composer-expanded-collapse")
    assert collapse["w"] >= 44 and collapse["h"] >= 44, collapse
    page.locator("#composer-expanded-collapse").click()
    _collapsed(page)
    expect(box).to_have_value("borrador\ncon dos líneas\ny tercera")  # identical text
    assert page.locator("#reply-expand").get_attribute("aria-expanded") == "false"
    assert _rect(page, "#pane-reply-input")["h"] > 44  # the inline height followed the draft


# ---------------------------------------------------------------- S3


def test_s3_escape_collapses_and_a_tap_outside_never_does(karaoke_app):
    page = _expand(_app(karaoke_app, viewport=MOBILE), text="se queda")
    expect(_box(page)).to_have_value("se queda")
    # Taps on the layer's chrome, on the page behind it, on the body: nothing closes.
    page.locator("#composer-expanded-title").click()
    page.locator("#composer-expanded-hint").click()
    page.evaluate("""() => {
        for (const type of ['pointerdown', 'mousedown', 'click']) {
            document.body.dispatchEvent(new MouseEvent(type, {bubbles: true}));
        }
    }""")
    expect(page.locator("#composer-expanded")).to_be_visible()
    page.keyboard.press("Escape")
    _collapsed(page)
    expect(_box(page)).to_have_value("se queda")


def test_s3_the_send_button_collapses_and_posts_the_exact_text(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = _expand(harness, text="primera\nsegunda")
    send = _rect(page, "#composer-expanded-send")
    assert send["w"] >= 44 and send["h"] >= 44, send
    with _expect_reply(page) as captured:
        page.locator("#composer-expanded-send").click()
    _collapsed(page)
    assert json.loads(captured.value.post_data) == {"pane_id": PANE, "text": "primera\nsegunda"}
    expect(_box(page)).to_have_value("")
    assert len(_reply_posts(harness)) == 1


@pytest.mark.parametrize("chord", ["Control+Enter", "Meta+Enter"], ids=["ctrl", "cmd"])
def test_s3_enter_breaks_a_line_in_the_layer_and_the_chord_sends(karaoke_app, chord):
    harness = _app(karaoke_app, viewport=DESKTOP)
    page = _expand(harness, text="a")
    page.keyboard.press_sequentially(" y b")
    page.keyboard.press("Enter")  # a newline, NOT a send
    assert _box(page).input_value() == "a y b\n"
    assert _reply_posts(harness) == []
    page.keyboard.press("Shift+Enter")
    assert _box(page).input_value() == "a y b\n\n"
    page.keyboard.press_sequentially("c")
    page.keyboard.press(chord)
    _collapsed(page)
    posts = _reply_posts(harness)
    assert [json.loads(p.post_data) for p in posts] == [{"pane_id": PANE, "text": "a y b\n\nc"}]


def test_s3_an_expanded_send_runs_the_destructive_guard(karaoke_app):
    """The layer's Send rides the composer's verified path: the own card
    opens over the INLINE composer, nothing is sent until its second tap,
    and the draft survives the collapse either way."""
    harness = _app(karaoke_app, viewport=MOBILE)
    page = _expand(harness, text="rm -rf build")
    dialogs = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    page.locator("#composer-expanded-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    _collapsed(page)
    page.wait_for_timeout(300)
    assert _reply_posts(harness) == []
    assert dialogs == []  # never a native dialog
    expect(_box(page)).to_have_value("rm -rf build")
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    page.wait_for_timeout(300)
    assert _reply_posts(harness) == []
    expect(_box(page)).to_have_value("rm -rf build")

    # The deliberate second tap sends the exact text, once.
    page = _expand(harness)
    page.locator("#composer-expanded-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    with _expect_reply(page) as captured:
        page.locator("#confirm-card .cf-send").click()
    assert json.loads(captured.value.post_data) == {"pane_id": PANE, "text": "rm -rf build"}
    expect(_box(page)).to_have_value("")
    page.wait_for_timeout(300)
    assert len(_reply_posts(harness)) == 1


# ---------------------------------------------------------------- S4


def _switch(page, pane):
    page.locator(f'.conv-row[data-pane="{pane}"]').click()
    expect(page.locator("#pane-reply")).to_have_attribute("data-pane", pane)


def test_s4_a_pane_change_collapses_the_layer_and_keeps_the_draft(karaoke_app):
    page = _expand(_app(karaoke_app, two_panes=True), text="borrador largo\nlínea dos")
    _switch(page, PANE_B)
    _collapsed(page)
    expect(_box(page)).to_have_value("")  # B's composer starts clean
    assert page.locator("#reply-expand").get_attribute("aria-expanded") == "false"
    _switch(page, PANE)
    expect(_box(page)).to_have_value("borrador largo\nlínea dos")  # nothing was wiped
    assert _rect(page, "#pane-reply-input")["h"] > 44


def test_s4_a_collapsed_draft_survives_a_pane_round_trip(karaoke_app):
    """The same per-pane rule without the layer: no silent wipe either way."""
    page = _app(karaoke_app, two_panes=True).page
    _box(page).fill("solo para A")
    _switch(page, PANE_B)
    expect(_box(page)).to_have_value("")
    _box(page).fill("respuesta para B")
    _switch(page, PANE)
    expect(_box(page)).to_have_value("solo para A")
    _switch(page, PANE_B)
    expect(_box(page)).to_have_value("respuesta para B")


# ---------------------------------------------------------------- S5 / boot


def test_boot_is_silent_and_the_layer_module_is_loaded(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    assert page.evaluate("() => typeof window.ComposerExpanded.create") == "function"
    assert page.evaluate("() => typeof window.ComposerDraft.append") == "function"
    assert _reply_posts(harness) == []
    expect(page.locator("#composer-expanded")).to_be_hidden()
    assert page.locator("#composer-expanded-send").count() == 1
    assert page.locator("#reply-expand").count() == 1
    # The default labels come from the dictionary (Spanish is the source locale).
    assert page.locator("#reply-expand").get_attribute("aria-label") == "Expandir el editor"
    assert page.locator("#composer-expanded-collapse").get_attribute("aria-label") == "Contraer el editor"
