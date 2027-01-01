"""P132-45: OutputZoom — the read-only full-screen terminal overlay.

Collie's ``output-zoom.tsx`` as a vanilla PWA: a ``#terminal-zoom-btn`` in
the terminal toolbar opens a ``position: fixed; inset: 0`` dialog over the
live mirror. Its viewport (``overscroll-behavior: contain``,
``touch-action: pan-x pan-y``) pans natively; a two-finger pinch scales a
``white-space: pre`` box by ``transform: scale(k)`` around the pinch
midpoint — a wrapper sized ``natural * scale`` gives the browser its scroll
bounds, so the line count never changes; a double-tap toggles ``1× ↔ 2.5×``;
the range is ``[0.5, 4.0]``. Opening pushes ``{outputZoom: true}``, so the
phone's Back button closes the overlay instead of leaving the app. The
content is the SAME safe run paint as ``#mirror-screen`` and the overlay is
strictly read-only: no key or reply POST can start here.

The harness context has no touch emulation: the gesture tests enable it
through CDP (``Emulation.setTouchEmulationEnabled`` +
``Input.dispatchTouchEvent``, the pattern ``test_hold_to_approve.py`` uses),
so the real non-passive touch listeners a phone hits are the ones driven.
"""

from __future__ import annotations

from playwright.sync_api import expect

MIRROR_PATH = "/pane/w1%3Ap1/mirror"

PHONE = {"width": 390, "height": 844}

AGENT = [{
    "pane_id": "w1:p1",
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | Terminal",
    "cwd": "/repo",
    "session_id": "ses_zm000000000000000session",
    "focused": True,
    "last_turn": None,
}]

# 80 lines of ~120 columns: wider than 390 px at 1x, taller than the phone
# viewport once scaled, so both pan axes are real.
RUNS = [[{"t": "ERROR ", "fg": "#ff0000"}, {"t": "wide " + "w" * 110}]] + [
    [{"t": f"line {i:02d} " + "w" * 110}] for i in range(1, 80)
]
LINE_COUNT = len(RUNS)


def _mirror(runs):
    return {"pane_id": "w1:p1", "agent": "opencode", "status": "working",
            "runs": runs, "text": "\n".join("".join(r["t"] for r in line) for line in runs)}


def _taller(marker, extra=30):
    """The same screen plus ``extra`` new tail lines carrying ``marker``."""
    return RUNS + [[{"t": f"{marker} tail {i:02d} " + "w" * 110}] for i in range(extra)]


def _harness(karaoke_app, runs=None):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(MIRROR_PATH, _mirror(RUNS if runs is None else runs),
                    status=200, query=("lines",))
    return harness.load()


def _open_terminal(page, text="ERROR wide"):
    page.locator("#tab-terminal").click()
    expect(page.locator("#terminal-panel")).to_be_visible()
    expect(page.locator("#mirror-screen")).to_contain_text(text)


def _open_zoom(page):
    page.locator("#terminal-zoom-btn").click()
    expect(page.locator("#output-zoom")).to_be_visible()
    expect(page.locator("#terminal-zoom-scale")).to_have_text("100%")


def _state(page):
    """Everything the S1/S2/S5 assertions read, in one evaluate."""
    return page.evaluate("""() => {
        const root = document.getElementById('output-zoom');
        const box = document.getElementById('terminal-zoom-box');
        const sizer = document.getElementById('terminal-zoom-sizer');
        const vp = document.getElementById('terminal-zoom-viewport');
        const m = /scale\\(([^)]+)\\)/.exec(box.style.transform);
        const range = document.createRange();
        range.selectNodeContents(box);
        const tops = Array.from(range.getClientRects()).map(r => r.top).sort((a, b) => a - b);
        let lines = 0, last = -1e9;
        for (const top of tops) { if (top - last > 3) { lines++; last = top; } }
        const br = box.getBoundingClientRect();
        const vr = vp.getBoundingClientRect();
        return {
            open: !root.classList.contains('hidden'),
            scale: m ? parseFloat(m[1]) : null,
            percent: document.getElementById('terminal-zoom-scale').textContent,
            box: {w: br.width, h: br.height},
            sizer: {w: sizer.getBoundingClientRect().width,
                    h: sizer.getBoundingClientRect().height},
            vp: {l: vr.left, t: vr.top, w: vp.clientWidth, h: vp.clientHeight,
                 sl: vp.scrollLeft, st: vp.scrollTop,
                 sw: vp.scrollWidth, sh: vp.scrollHeight},
            lines, history: history.state,
        };
    }""")


def _touch(page):
    """CDP touch driver: real touch events through Chromium's pipeline."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})

    def send(kind, points):
        cdp.send("Input.dispatchTouchEvent",
                 {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in points]})

    return send


def _pinch(page, send, cx, cy, start_half, end_half, steps=6):
    """Two fingers on (cx, cy), ``start_half`` px apart each side, spread to ``end_half``."""
    send("touchStart", [(cx - start_half, cy), (cx + start_half, cy)])
    page.wait_for_timeout(20)
    for i in range(1, steps + 1):
        half = start_half + (end_half - start_half) * i / steps
        send("touchMove", [(cx - half, cy), (cx + half, cy)])
        page.wait_for_timeout(20)
    send("touchEnd", [])
    page.wait_for_timeout(60)


def _tap(page, send, x, y, hold=25):
    send("touchStart", [(x, y)])
    page.wait_for_timeout(hold)
    send("touchEnd", [])
    page.wait_for_timeout(40)


def _center(state):
    return state["vp"]["l"] + state["vp"]["w"] / 2, state["vp"]["t"] + state["vp"]["h"] / 2


def _at_bottom(state, tolerance=50):
    vp = state["vp"]
    return vp["sh"] - vp["st"] - vp["h"] < tolerance


def _wait_mirror_painted(page, marker, fetches):
    page.wait_for_function(
        "([p, n, text]) => __karaokeHarness.fetchCalls.filter(x => x === p).length >= n"
        " && document.getElementById('terminal-zoom-box').textContent.includes(text)",
        arg=[MIRROR_PATH, fetches, marker], timeout=20000)


def _write_posts(harness):
    return [r for r in harness.requests if r.method == "POST"]


# --- opens as a read-only copy of the mirror --------------------------------


def test_open_is_a_read_only_copy_of_the_mirror_with_zero_fetches(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    before = page.evaluate("() => __karaokeHarness.fetchCalls.length")

    _open_zoom(page)
    state = _state(page)
    assert state["open"] and state["scale"] == 1
    # The same safe paint: the exact text, the ANSI spans, no marks, no path links.
    expect(page.locator("#terminal-zoom-box")).to_have_text(page.locator("#mirror-screen").text_content())
    spans = page.evaluate("""() => Array.from(
        document.querySelectorAll('#terminal-zoom-box span')).slice(0, 2).map(s => ({
            text: s.textContent.slice(0, 12), color: s.style.color}))""")
    assert spans[0]["color"] == "rgb(255, 0, 0)", spans
    assert page.locator("#terminal-zoom-box mark, #terminal-zoom-box button").count() == 0
    # The untouched mirror is still under the overlay.
    expect(page.locator("#mirror-screen")).to_be_attached()
    # Opening and reading cost zero network requests.
    assert page.evaluate("() => __karaokeHarness.fetchCalls.length") == before
    assert _write_posts(harness) == []


# --- S1: pinch scales around the midpoint with zero reflow ------------------


def test_s1_pinch_scales_around_the_midpoint_with_zero_reflow(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)
    send = _touch(page)

    # Not at the tail: both axes anchor on the pinch midpoint.
    page.evaluate("() => { document.getElementById('terminal-zoom-viewport').scrollTop = 100; }")
    before = _state(page)
    assert before["lines"] == LINE_COUNT, before["lines"]
    cx, cy = _center(before)
    rel = {"x": cx - before["vp"]["l"], "y": cy - before["vp"]["t"]}

    _pinch(page, send, cx, cy, 40, 80)   # distance ratio 2.0

    after = _state(page)
    assert abs(after["scale"] - 2) < 0.01, after["scale"]
    assert after["percent"] == "200%"
    # Zero measurable reflow: the same number of visual lines.
    assert after["lines"] == before["lines"] == LINE_COUNT, (before["lines"], after["lines"])
    # The wrapper is sized natural * scale (so the browser can pan the whole box).
    assert abs(after["sizer"]["w"] - before["box"]["w"] * 2) < 3, (before["box"], after["sizer"])
    assert abs(after["sizer"]["h"] - before["box"]["h"] * 2) < 3, (before["box"], after["sizer"])
    assert abs(after["box"]["w"] - before["box"]["w"] * 2) < 3
    # The content under the midpoint before is the content under it after.
    for axis, key in (("sl", "x"), ("st", "y")):
        was = (before["vp"][axis] + rel[key]) / before["scale"]
        now = (after["vp"][axis] + rel[key]) / after["scale"]
        assert abs(was - now) < 4, (axis, was, now)

    # The CSS contract the reflow-free pinch rests on.
    css = page.evaluate("""() => {
        const box = getComputedStyle(document.getElementById('terminal-zoom-box'));
        return [box.whiteSpace, box.transformOrigin, box.width];
    }""")
    assert css[0] == "pre" and css[1] == "0px 0px", css


def test_s1_pinch_from_the_tail_keeps_the_tail(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)
    send = _touch(page)

    before = _state(page)
    assert _at_bottom(before), "the overlay opens stuck to the tail"
    cx, _ = _center(before)
    _pinch(page, send, cx, before["vp"]["t"] + before["vp"]["h"] / 2, 40, 100)   # x2.5

    after = _state(page)
    assert abs(after["scale"] - 2.5) < 0.01, after["scale"]
    assert _at_bottom(after), "zooming in at the tail keeps the tail in view"
    assert after["lines"] == LINE_COUNT


def test_s1_pinch_is_clamped_to_the_0_5_4_0_range(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)
    send = _touch(page)
    cx, cy = _center(_state(page))

    _pinch(page, send, cx, cy, 10, 190)             # ratio 19 -> clamped
    assert _state(page)["scale"] == 4
    page.locator("#terminal-zoom-reset").click()
    assert _state(page)["scale"] == 1
    _pinch(page, send, cx, cy, 190, 4)              # ratio ~0.02 -> clamped
    state = _state(page)
    assert state["scale"] == 0.5 and state["percent"] == "50%"
    assert state["lines"] == LINE_COUNT


# --- S2: double-tap toggles 1x <-> 2.5x --------------------------------------


def test_s2_double_tap_toggles_1x_and_2_5x_anchored_at_the_tap(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)
    send = _touch(page)

    page.evaluate("() => { document.getElementById('terminal-zoom-viewport').scrollTop = 120; }")
    before = _state(page)
    tap = (before["vp"]["l"] + before["vp"]["w"] * 0.7, before["vp"]["t"] + before["vp"]["h"] * 0.4)
    rel = {"x": tap[0] - before["vp"]["l"], "y": tap[1] - before["vp"]["t"]}

    _tap(page, send, *tap)
    page.wait_for_timeout(450)
    assert _state(page)["scale"] == 1, "a single tap never zooms"

    _tap(page, send, *tap)
    _tap(page, send, *tap)
    after = _state(page)
    assert after["scale"] == 2.5 and after["percent"] == "250%", after
    assert after["lines"] == LINE_COUNT
    # Anchored near the tapped point.
    for axis, key in (("sl", "x"), ("st", "y")):
        was = (before["vp"][axis] + rel[key]) / before["scale"]
        now = (after["vp"][axis] + rel[key]) / after["scale"]
        assert abs(was - now) < 4, (axis, was, now)

    _tap(page, send, *tap)
    _tap(page, send, *tap)
    back = _state(page)
    assert back["scale"] == 1 and back["percent"] == "100%", back

    # Two slow taps are two single taps: nothing toggles.
    _tap(page, send, *tap)
    page.wait_for_timeout(450)
    _tap(page, send, *tap)
    assert _state(page)["scale"] == 1


def test_s2_double_tap_from_the_tail_keeps_the_tail(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)
    send = _touch(page)
    state = _state(page)
    assert _at_bottom(state)
    cx, cy = _center(state)

    _tap(page, send, cx, cy)
    _tap(page, send, cx, cy)
    state = _state(page)
    assert state["scale"] == 2.5
    assert _at_bottom(state)


# --- header, keyboard and touch targets at 390x844 --------------------------


def test_header_controls_and_keyboard_at_phone_size(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)

    boxes = page.evaluate("""() => ['terminal-zoom-btn'].map(id => {
        const r = document.getElementById(id).getBoundingClientRect();
        return {id, w: r.width, h: r.height};
    })""")
    assert all(b["w"] >= 44 and b["h"] >= 44 for b in boxes), boxes
    toolbar = page.evaluate(
        "() => document.getElementById('terminal-zoom-btn').closest('.terminal-toolbar') !== null")
    assert toolbar, "the entry button lives in .terminal-toolbar"

    _open_zoom(page)
    boxes = page.evaluate("""() => ['terminal-zoom-close', 'terminal-zoom-out',
        'terminal-zoom-scale', 'terminal-zoom-reset', 'terminal-zoom-in'].map(id => {
            const r = document.getElementById(id).getBoundingClientRect();
            return {id, w: r.width, h: r.height};
        })""")
    for box in boxes:
        assert box["w"] >= 44 and box["h"] >= 44, box
    # A full-screen fixed overlay covering the whole phone viewport.
    assert page.evaluate("""() => {
        const el = document.getElementById('output-zoom');
        const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
        return [cs.position, cs.inset, r.left, r.top, r.width, r.height];
    }""") == ["fixed", "0px", 0, 0, PHONE["width"], PHONE["height"]]
    expect(page.locator("#terminal-zoom-scale")).to_have_attribute("role", "status")

    # Keyboard: + / = in, - out, 0 reset; browser-zoom chords are not ours.
    def scale():
        return _state(page)["scale"]

    page.keyboard.press("+")
    assert scale() == 1.25
    page.keyboard.press("=")
    assert scale() == 1.5
    page.keyboard.press("-")
    assert scale() == 1.25
    page.keyboard.press("Shift+-")
    assert scale() == 1
    page.keyboard.press("NumpadAdd")
    page.keyboard.press("NumpadSubtract")
    assert scale() == 1
    page.keyboard.press("Control+=")
    page.keyboard.press("Control+-")
    page.keyboard.press("Control+0")
    assert scale() == 1, "Ctrl chords stay the browser's own zoom"
    page.locator("#terminal-zoom-in").click()
    page.locator("#terminal-zoom-in").click()
    assert scale() == 1.5
    page.locator("#terminal-zoom-out").click()
    assert scale() == 1.25
    page.keyboard.press("0")
    assert scale() == 1 and _state(page)["percent"] == "100%"

    # Focus is trapped inside the modal, in both directions.
    for key in ["Tab"] * 9 + ["Shift+Tab"] * 9:
        page.keyboard.press(key)
        assert page.evaluate(
            "() => document.getElementById('output-zoom').contains(document.activeElement)"), key


# --- S3: browser Back closes through pushState ------------------------------


def test_s3_open_pushes_history_and_browser_back_closes_inside_the_app(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_zoom(page)
    assert page.evaluate("() => history.state") == {"outputZoom": True}

    page.go_back()

    expect(page.locator("#output-zoom")).to_be_hidden()
    assert not (page.evaluate("() => history.state") or {}).get("outputZoom")
    # Still the app, on the same terminal: Back closed the overlay, nothing else.
    assert page.url.startswith(harness.origin)
    expect(page.locator("#terminal-panel")).to_be_visible()
    expect(page.locator("#mirror-screen")).to_contain_text("ERROR wide")
    assert page.evaluate("() => document.activeElement.id") == "terminal-zoom-btn"


def test_s3_close_and_escape_reconcile_their_own_history_entry(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)

    _open_zoom(page)
    page.locator("#terminal-zoom-close").click()
    expect(page.locator("#output-zoom")).to_be_hidden()
    # Exactly our entry was popped: nothing of ours is left on the stack top,
    # and the page did not travel.
    assert not (page.evaluate("() => history.state") or {}).get("outputZoom")
    assert page.url.startswith(harness.origin)

    _open_zoom(page)
    page.keyboard.press("Escape")
    expect(page.locator("#output-zoom")).to_be_hidden()
    assert not (page.evaluate("() => history.state") or {}).get("outputZoom")
    assert page.evaluate("() => document.activeElement.id") == "terminal-zoom-btn"

    # A third open after two reconciled closes still pushes exactly one entry.
    _open_zoom(page)
    assert page.evaluate("() => history.state") == {"outputZoom": True}
    page.locator("#terminal-zoom-close").click()
    expect(page.locator("#output-zoom")).to_be_hidden()


def test_s3_a_stale_entry_left_by_a_reload_never_costs_a_second_back(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_zoom(page)
    assert page.evaluate("() => history.state") == {"outputZoom": True}

    page.reload(wait_until="load")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/call-history')")
    expect(page.locator("#output-zoom")).to_be_hidden()
    assert page.evaluate("() => history.state") == {"outputZoom": True}, "the entry survives a reload"

    _open_terminal(page)
    length = page.evaluate("() => history.length")
    _open_zoom(page)
    assert page.evaluate("() => history.length") == length, "the stale entry is reused, not stacked"

    page.locator("#terminal-zoom-close").click()
    expect(page.locator("#output-zoom")).to_be_hidden()
    assert not (page.evaluate("() => history.state") or {}).get("outputZoom")
    assert page.url.startswith(harness.origin)


# --- S4: overscroll containment ---------------------------------------------


def test_s4_viewport_contains_overscroll_and_never_moves_the_page(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)

    css = page.evaluate("""() => {
        const cs = getComputedStyle(document.getElementById('terminal-zoom-viewport'));
        return [cs.overscrollBehavior, cs.touchAction, cs.overflow];
    }""")
    assert css == ["contain", "pan-x pan-y", "auto"], css

    # At the top-left edge of the zoomed content, scrolling further out
    # chains nowhere: the document behind does not move and nothing closes.
    page.locator("#terminal-zoom-in").click()
    page.locator("#terminal-zoom-in").click()
    page.evaluate("""() => { const vp = document.getElementById('terminal-zoom-viewport');
                              vp.scrollTop = 0; vp.scrollLeft = 0; }""")
    box = page.locator("#terminal-zoom-viewport").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(4):
        page.mouse.wheel(0, -600)
        page.mouse.wheel(-600, 0)
    page.wait_for_timeout(200)

    assert page.evaluate("() => [document.scrollingElement.scrollTop, document.scrollingElement.scrollLeft]") == [0, 0]
    expect(page.locator("#output-zoom")).to_be_visible()
    vp = _state(page)["vp"]
    assert vp["st"] == 0 and vp["sl"] == 0
    assert _write_posts(harness) == []


# --- S5: live repaint, tail following, strictly read-only --------------------


def test_s5_live_repaint_follows_the_tail_and_respects_a_scrolled_up_viewport(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page)
    _open_zoom(page)
    page.locator("#terminal-zoom-in").click()   # 1.25x: the tail is off-screen
    state = _state(page)
    assert _at_bottom(state)

    # Tail: new lines arrive, the view stays glued to the end.
    harness.respond(MIRROR_PATH, _mirror(_taller("v2")), query=("lines",))
    _wait_mirror_painted(page, "v2 tail 29", 2)
    state = _state(page)
    assert state["lines"] == LINE_COUNT + 30
    assert state["scale"] == 1.25, "a repaint never resets the zoom"
    assert _at_bottom(state), "still following the tail"

    # Scrolled up: the repaint does not yank the viewport back down.
    page.evaluate("() => { document.getElementById('terminal-zoom-viewport').scrollTop = 0; }")
    harness.respond(MIRROR_PATH, _mirror(_taller("v3")), query=("lines",))
    _wait_mirror_painted(page, "v3 tail 29", 3)
    state = _state(page)
    assert state["vp"]["st"] < 5, "a poll beat must not yank a viewport the user scrolled up"
    assert state["scale"] == 1.25

    # Back at the tail, following resumes.
    page.evaluate("() => { const vp = document.getElementById('terminal-zoom-viewport');"
                  " vp.scrollTop = vp.scrollHeight; }")
    harness.respond(MIRROR_PATH, _mirror(_taller("v4")), query=("lines",))
    _wait_mirror_painted(page, "v4 tail 29", 4)
    state = _state(page)
    assert _at_bottom(state)
    assert "v2 tail" not in page.locator("#terminal-zoom-box").text_content()
    assert _write_posts(harness) == []


def test_s5_no_key_or_reply_post_can_originate_and_hostile_runs_stay_text(karaoke_app):
    hostile = '<img src=x onerror="window.__pwned=1">'
    harness = _harness(karaoke_app, [[{"t": hostile}], [{"t": "plain line"}]])
    page = harness.page
    page.set_viewport_size(PHONE)
    _open_terminal(page, "plain line")
    _open_zoom(page)
    send = _touch(page)

    # The paint is the mirror's safe renderer: markup stays literal text.
    expect(page.locator("#terminal-zoom-box")).to_contain_text(hostile)
    assert page.locator("#terminal-zoom-box img, #terminal-zoom-box script").count() == 0
    assert page.evaluate("() => window.__pwned") is None

    # Every input the overlay accepts: keys, buttons, taps, a pinch, a drag.
    state = _state(page)
    cx, cy = _center(state)
    for key in ["+", "-", "0", "Enter", "a", "ArrowUp", "ArrowDown", "PageUp", "Tab"]:
        page.keyboard.press(key)
    for control in ["terminal-zoom-in", "terminal-zoom-out", "terminal-zoom-reset"]:
        page.locator("#" + control).click()
    _tap(page, send, cx, cy)
    _tap(page, send, cx, cy)
    _pinch(page, send, cx, cy, 40, 70)
    box = page.locator("#terminal-zoom-viewport").bounding_box()
    page.mouse.move(box["x"] + 50, box["y"] + 50)
    page.mouse.down()
    page.mouse.move(box["x"] + 90, box["y"] + 90, steps=5)
    page.mouse.up()

    writes = [path for path in page.evaluate("() => __karaokeHarness.fetchCalls")
              if path in ("/pane/keys", "/pane/reply")]
    assert writes == [], writes
    assert _write_posts(harness) == [], "the overlay never issues a POST"
    assert harness.blocked_requests == []
    assert page.evaluate("() => window.__pwned") is None
