"""P132-44: the Terminal FindBar over the live mirror + scrollback.

Mirrors the history find (`#history-find`) and Collie's `find-bar.tsx`:
a ⌕ toggle in the terminal toolbar reveals a one-row bar (input + n/m
counter + prev/next + close, 44px floor); matches are wrapped in
`<mark class="term-match">` by walking the painted text nodes — never
innerHTML, ANSI span classes and the exact textContent survive. Enter
next / Shift+Enter previous (wrapping), Escape or ✕ closes and restores
the clean DOM. A live mirror repaint re-applies the marks without
duplicating anything. Zero fetches: the find is a pure DOM walk.
"""

from __future__ import annotations

from playwright.sync_api import expect

MIRROR_PATH = "/pane/w1%3Ap1/mirror"
SCREEN_PATH = "/screen"

AGENT = [{
    "pane_id": "w1:p1",
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | Terminal",
    "cwd": "/repo",
    "session_id": "ses_mir00000000000000session",
    "focused": True,
    "last_turn": None,
}]

RUNS = [
    [{"t": "ERROR ", "fg": "#ff0000"}, {"t": "boom happened", "b": True}],
    [{"t": "ok first", "fg": "#00ff00"}],
    [{"t": "ok second plain"}],
]
MIRROR_TEXT = "ERROR boom happened\nok first\nok second plain"

RUNS_V2 = [
    [{"t": "after refresh ok", "fg": "#ff8800"}],
]
MIRROR_V2_TEXT = "after refresh ok"


def _mirror(runs, text=None):
    if text is None:
        text = "\n".join("".join(run["t"] for run in line) for line in runs)
    return {"pane_id": "w1:p1", "agent": "opencode", "status": "working",
            "runs": runs, "text": text}


def _harness(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(MIRROR_PATH, _mirror(RUNS), status=200, query=("lines",))
    return harness.load()


def _open_terminal(page):
    page.locator("#tab-terminal").click()
    expect(page.locator("#terminal-panel")).to_be_visible()
    expect(page.locator("#mirror-screen")).to_have_text(MIRROR_TEXT)


def _open_find(page):
    page.locator("#terminal-find-toggle").click()
    expect(page.locator("#terminal-find-bar")).to_be_visible()
    page.locator("#terminal-find").fill("ok")


def _marks(page):
    return page.evaluate(
        "() => Array.from(document.querySelectorAll("
        "'#terminal-panel mark.term-match')).map(m => m.textContent)")


# --- S1: marks across ANSI runs, exact text, accurate counter ------------


def test_typing_wraps_matches_in_marks_across_runs_and_counts(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_find(page)

    marks = _marks(page)
    assert marks == ["ok", "ok"], marks
    # The exact textContent survives the splitting — no character lost.
    expect(page.locator("#mirror-screen")).to_have_text(MIRROR_TEXT)
    # The ANSI classes survive: the red run and the green run keep theirs.
    spans = page.evaluate("""() => {
        const el = document.getElementById('mirror-screen');
        return Array.from(el.querySelectorAll('span')).map(s => ({
            text: s.textContent, color: s.style.color,
            weight: s.style.fontWeight}));
    }""")
    assert spans[0]["color"] == "rgb(255, 0, 0)"
    assert spans[2]["color"] == "rgb(0, 255, 0)"
    assert spans[1]["weight"] == "700"
    # Accurate n/m counter: the first match is active.
    expect(page.locator("#terminal-find-count")).to_have_text("1/2")


def test_absent_matches_show_0_of_0_and_disable_navigation(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_find(page)
    page.locator("#terminal-find").fill("zzz")

    assert _marks(page) == []
    expect(page.locator("#terminal-find-count")).to_have_text("0/0")
    assert page.locator("#terminal-find-prev").is_disabled()
    assert page.locator("#terminal-find-next").is_disabled()


def test_scrollback_is_searched_together_with_the_mirror(karaoke_app):
    harness = _harness(karaoke_app)
    harness.respond(SCREEN_PATH, {"pane_id": "w1:p1", "agent": "opencode",
                                  "screen": "scrolled ok tail\nmore"},
                    query=("pane_id",))
    page = harness.page
    _open_terminal(page)
    page.locator("#terminal-scrollback").click()
    expect(page.locator("#screen-backlog-text")).to_be_visible()
    _open_find(page)

    # Backlog match first (it sits above the mirror), then the mirror's.
    expect(page.locator("#terminal-find-count")).to_have_text("1/3")
    first = page.evaluate(
        "() => document.querySelector('#terminal-panel mark.term-match.active')"
        ".closest('#screen-backlog-text, #mirror-screen').id")
    assert first == "screen-backlog-text"


# --- S2: Enter / Shift+Enter / Escape / ✕ --------------------------------


def test_enter_advances_wraps_and_shift_enter_goes_back(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_find(page)

    expect(page.locator("#terminal-find-count")).to_have_text("1/2")
    page.keyboard.press("Enter")
    expect(page.locator("#terminal-find-count")).to_have_text("2/2")
    # Wrapping cleanly: past the last match lands back on the first.
    page.keyboard.press("Enter")
    expect(page.locator("#terminal-find-count")).to_have_text("1/2")
    active = page.evaluate(
        "() => document.querySelector('#terminal-panel mark.term-match.active')"
        ".textContent")
    assert active == "ok"
    page.keyboard.press("Shift+Enter")
    expect(page.locator("#terminal-find-count")).to_have_text("2/2")


def test_escape_and_close_button_restore_clean_dom(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_find(page)
    expect(page.locator("#terminal-find-count")).to_have_text("1/2")

    page.keyboard.press("Escape")
    expect(page.locator("#terminal-find-bar")).to_be_hidden()
    assert _marks(page) == []
    expect(page.locator("#mirror-screen")).to_have_text(MIRROR_TEXT)
    # Toolbar focus restored.
    assert page.evaluate(
        "() => document.activeElement && document.activeElement.id"
        ) == "terminal-find-toggle"

    # Reopen: clean input; ✕ closes the same way.
    page.locator("#terminal-find-toggle").click()
    page.locator("#terminal-find").fill("ok")
    expect(page.locator("#terminal-find-count")).to_have_text("1/2")
    page.locator("#terminal-find-close").click()
    expect(page.locator("#terminal-find-bar")).to_be_hidden()
    assert _marks(page) == []


# --- S3: live mirror repaint re-applies marks ----------------------------


def test_live_repaint_reapplies_marks_without_duplicates(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    _open_terminal(page)
    _open_find(page)
    expect(page.locator("#terminal-find-count")).to_have_text("1/2")

    harness.respond(MIRROR_PATH, _mirror(RUNS_V2), query=("lines",))
    page.wait_for_function(
        "([p, text]) => __karaokeHarness.fetchCalls.filter(x => x === p).length >= 2"
        " && document.getElementById('mirror-screen').textContent.includes(text)",
        arg=[MIRROR_PATH, "after refresh"], timeout=15000)

    # The input survives; marks re-applied exactly once each.
    expect(page.locator("#terminal-find")).to_have_value("ok")
    assert _marks(page) == ["ok"], _marks(page)
    expect(page.locator("#terminal-find-count")).to_have_text("1/1")
    expect(page.locator("#mirror-screen")).to_have_text(MIRROR_V2_TEXT)


# --- S4: 390×844 touch floor + zero new fetches --------------------------


def test_touch_targets_and_no_new_fetches_at_phone_size(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    page.set_viewport_size({"width": 390, "height": 844})
    _open_terminal(page)

    mirror_fetches = page.evaluate(
        "p => __karaokeHarness.fetchCalls.filter(x => x === p).length",
        MIRROR_PATH)
    _open_find(page)
    expect(page.locator("#terminal-find-count")).to_have_text("1/2")

    boxes = page.evaluate("""() => {
        const ids = ['terminal-find-toggle', 'terminal-find-prev',
                     'terminal-find-next', 'terminal-find-close'];
        return ids.map(id => {
            const r = document.getElementById(id).getBoundingClientRect();
            return { id, w: r.width, h: r.height };
        });
    }""")
    for box in boxes:
        assert box["w"] >= 44 and box["h"] >= 44, box

    # Navigating and typing cost zero network fetches; the harness also
    # fails the test if any undeclared request ever fired.
    page.keyboard.press("Enter")
    expect(page.locator("#terminal-find-count")).to_have_text("2/2")
    assert page.evaluate(
        "p => __karaokeHarness.fetchCalls.filter(x => x === p).length",
        MIRROR_PATH) == mirror_fetches
    assert harness.blocked_requests == []
