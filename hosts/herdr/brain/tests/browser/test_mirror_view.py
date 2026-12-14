"""The cockpit's Terminal tab (doc 05): the live pane mirror.

/pane/{id}/mirror serves the visible window as ANSI runs (masked
server-side); the view paints them with paintRunsInto — spans built by
createElement + textContent, foreground colour, weight and reverse
video, never markup. The mirror rides the existing 5s poll ONLY while
its tab is visible: a hidden tab issues no fetch at all.
"""

from __future__ import annotations

from playwright.sync_api import expect

MIRROR_PATH = "/pane/w1%3Ap1/mirror"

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

RUNS_V1 = [
    [{"t": "ok ", "fg": "#00ff00"}, {"t": "bold", "b": True}],
    [{"t": "sel", "rev": True}, {"t": " plain"}],
]
RUNS_V2 = [
    [{"t": "after ", "fg": "#ff8800"}, {"t": "refresh", "b": True}],
]


def _mirror(runs, text=None):
    if text is None:
        text = "\n".join("".join(run["t"] for run in line) for line in runs)
    return {"pane_id": "w1:p1", "agent": "opencode", "status": "working",
            "runs": runs, "text": text}


def _harness(karaoke_app, payload, status=200):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(MIRROR_PATH, payload, status=status, query=("lines",))
    return harness.load()


def _fetch_count(page):
    return page.evaluate(
        "p => __karaokeHarness.fetchCalls.filter(x => x === p).length", MIRROR_PATH)


def test_the_mirror_paints_styled_runs_as_text(karaoke_app):
    harness = _harness(karaoke_app, _mirror(RUNS_V1))
    page = harness.page

    page.locator("#tab-terminal").click()
    expect(page.locator("#terminal-panel")).to_be_visible()
    expect(page.locator("#mirror-screen")).to_have_text("ok bold\nsel plain")

    spans = page.evaluate("""() => {
        const el = document.getElementById('mirror-screen');
        return Array.from(el.querySelectorAll('span')).map(s => ({
            text: s.textContent, color: s.style.color,
            weight: s.style.fontWeight, bg: s.style.backgroundColor}));
    }""")
    assert [s["text"] for s in spans] == ["ok ", "bold", "sel", " plain"]
    assert spans[0]["color"] == "rgb(0, 255, 0)"
    assert spans[1]["weight"] == "700"
    assert spans[2]["bg"] != "", "reverse video paints its own background"
    assert page.evaluate(
        "() => document.querySelectorAll('#mirror-screen b, #mirror-screen img').length") == 0
    # The mirror is not fetched while its tab stays hidden in other tests.
    assert _fetch_count(page) >= 1


def test_a_blank_mirror_is_an_ordinary_empty_state(karaoke_app):
    harness = _harness(karaoke_app, _mirror([], text=None))
    page = harness.page

    page.locator("#tab-terminal").click()
    expect(page.locator("#mirror-empty")).to_be_visible()
    expect(page.locator("#mirror-empty")).to_contain_text("terminal")


def test_the_mirror_refreshes_while_visible_and_stops_when_hidden(karaoke_app):
    harness = _harness(karaoke_app, _mirror(RUNS_V1))
    page = harness.page

    page.locator("#tab-terminal").click()
    expect(page.locator("#mirror-screen")).to_have_text("ok bold\nsel plain")

    # The existing 5s poll re-reads the mirror while the tab is visible.
    harness.respond(MIRROR_PATH, _mirror(RUNS_V2), query=("lines",))
    page.wait_for_function(
        "([p, text]) => __karaokeHarness.fetchCalls.filter(x => x === p).length >= 2"
        " && document.getElementById('mirror-screen').textContent.includes(text)",
        arg=[MIRROR_PATH, "after refresh"], timeout=15000)
    expect(page.locator("#mirror-screen")).to_have_text("after refresh")

    # Hidden tab: the poll beats on, the mirror does not — no fetch at all.
    page.locator("#tab-agent").click()
    expect(page.locator("#terminal-panel")).to_be_hidden()
    before = _fetch_count(page)
    page.wait_for_timeout(5500)
    assert _fetch_count(page) == before

    # Coming back re-reads immediately instead of waiting a whole beat.
    page.locator("#tab-terminal").click()
    assert _fetch_count(page) == before + 1


# --- PN-07: the Terminal scrollback loader (/screen) ---------------------
#
# /screen already serves ~120 masked scrollback lines but no JS consumed
# it: what scrolled past was unreachable from the phone. The loader is
# USER-INVOKED (no boot-time fetch — the conftest harness fails closed on
# undeclared traffic and boot must stay silent), paints the masked text
# as data (textContent), keeps the live mirror painting, and its state
# survives tab switches within the session until the pane changes.

SCREEN_PATH = "/screen"
SCREENBACK_TEXT = "scrolled past line one\nscrolled past line two\nlast visible line"


def _screen_payload(text):
    return {"pane_id": "w1:p1", "agent": "opencode", "screen": text}


def _screen_count(page):
    return page.evaluate(
        "p => __karaokeHarness.fetchCalls.filter(x => x === p).length", SCREEN_PATH)


def _screen_harness(karaoke_app, screen_payload, status=200):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(MIRROR_PATH, _mirror(RUNS_V1), query=("lines",))
    harness.respond(SCREEN_PATH, screen_payload, status=status, query=("pane_id",))
    return harness.load()


def _open_terminal(page):
    page.locator("#tab-terminal").click()
    expect(page.locator("#terminal-panel")).to_be_visible()
    expect(page.locator("#mirror-screen")).to_have_text("ok bold\nsel plain")


def test_the_loader_is_user_invoked_and_never_loses_the_live_mirror(karaoke_app):
    harness = _screen_harness(karaoke_app, _screen_payload(SCREENBACK_TEXT))
    page = harness.page
    _open_terminal(page)

    # Boot stays silent: no /screen fetch until the operator asks.
    assert _screen_count(page) == 0
    page.locator("#terminal-scrollback").click()

    expect(page.locator("#screen-backlog")).to_be_visible()
    expect(page.locator("#screen-backlog-text")).to_have_text(SCREENBACK_TEXT)
    assert _screen_count(page) == 1
    # The live mirror keeps its runs; a further poll beat repaints it.
    expect(page.locator("#mirror-screen")).to_have_text("ok bold\nsel plain")
    harness.respond(MIRROR_PATH, _mirror(RUNS_V2), query=("lines",))
    page.wait_for_function(
        "([p, text]) => __karaokeHarness.fetchCalls.filter(x => x === p).length >= 2"
        " && document.getElementById('mirror-screen').textContent.includes(text)",
        arg=[MIRROR_PATH, "after refresh"], timeout=15000)
    expect(page.locator("#screen-backlog-text")).to_have_text(SCREENBACK_TEXT)
    # The scrollback text is painted as DATA: no markup from the payload.
    assert page.evaluate(
        "() => document.querySelectorAll('#screen-backlog-text img,"
        " #screen-backlog-text script').length") == 0


def test_the_scrollback_state_survives_tab_switches_within_the_session(karaoke_app):
    harness = _screen_harness(karaoke_app, _screen_payload(SCREENBACK_TEXT))
    page = harness.page
    _open_terminal(page)

    page.locator("#terminal-scrollback").click()
    expect(page.locator("#screen-backlog-text")).to_have_text(SCREENBACK_TEXT)

    page.locator("#tab-agent").click()
    expect(page.locator("#terminal-panel")).to_be_hidden()
    page.locator("#tab-terminal").click()
    expect(page.locator("#terminal-panel")).to_be_visible()
    # Still there, and no refetch: the session state was kept.
    expect(page.locator("#screen-backlog-text")).to_have_text(SCREENBACK_TEXT)
    assert _screen_count(page) == 1


def test_an_empty_or_failing_screen_is_an_ordinary_soft_state(karaoke_app):
    harness = _screen_harness(karaoke_app, _screen_payload(None))
    page = harness.page
    _open_terminal(page)

    page.locator("#terminal-scrollback").click()
    expect(page.locator("#screen-backlog")).to_be_visible()
    expect(page.locator("#screen-backlog-text")).to_contain_text("Sin scrollback")
    expect(page.locator("#mirror-screen")).to_have_text("ok bold\nsel plain")

    # A failing read keeps everything on screen and reports softly.
    harness.respond(SCREEN_PATH, {"detail": "boom"}, status=500, query=("pane_id",))
    page.locator("#terminal-scrollback").click()
    expect(page.locator("#screen-backlog-text")).to_contain_text("No se pudo")
    expect(page.locator("#mirror-screen")).to_have_text("ok bold\nsel plain")


def test_selecting_another_pane_drops_the_previous_scrollback(karaoke_app):
    other = [{
        "pane_id": "w1:p2", "agent": "pi", "agent_status": "working",
        "title": "PI | Otro", "cwd": "/repo", "session_id": "ses_p2",
        "focused": True, "last_turn": None,
    }]
    harness = _screen_harness(karaoke_app, _screen_payload(SCREENBACK_TEXT))
    harness.respond("/herd", AGENT + other)
    harness.respond("/pane/w1%3Ap2/mirror", _mirror(RUNS_V1), query=("lines",))
    harness.respond("/history", {"pane_id": "w1:p2", "agent": "pi",
                                 "session_id": "ses_p2", "title": None,
                                 "turns": [], "reason": "no-session",
                                 "cursor": None, "has_more": False, "limit": 60},
                    query=("pane_id", "cursor", "limit"))
    page = harness.page
    _open_terminal(page)

    page.locator("#terminal-scrollback").click()
    expect(page.locator("#screen-backlog-text")).to_have_text(SCREENBACK_TEXT)

    page.locator('.conv-row[data-pane="w1:p2"]').click()
    # The pane changed: the stale scrollback must not survive into the
    # other pane's terminal view.
    expect(page.locator("#screen-backlog")).to_be_hidden()
    assert _screen_count(page) == 1


def test_the_scrollback_button_and_block_measure_right_at_phone_size(karaoke_app):
    """PN-05 S4 lesson: layout claims need real measurements. At the
    phone viewport (390×844) the new touch target keeps the 44 px floor
    and the backlog sits ABOVE the live mirror (what scrolled past,
    then what is on screen now)."""
    harness = _screen_harness(karaoke_app, _screen_payload(SCREENBACK_TEXT))
    page = harness.page
    page.set_viewport_size({"width": 390, "height": 844})
    _open_terminal(page)

    box = page.evaluate("""() => {
        const r = document.getElementById('terminal-scrollback')
          .getBoundingClientRect();
        return { w: r.width, h: r.height };
    }""")
    assert box["w"] >= 44 and box["h"] >= 44, box

    page.locator("#terminal-scrollback").click()
    expect(page.locator("#screen-backlog-text")).to_have_text(SCREENBACK_TEXT)
    order = page.evaluate("""() => {
        const back = document.getElementById('screen-backlog')
          .getBoundingClientRect();
        const mirror = document.getElementById('mirror-wrap')
          .getBoundingClientRect();
        return { backTop: back.top, backBottom: back.bottom, mirrorTop: mirror.top };
    }""")
    assert order["backBottom"] <= order["mirrorTop"] + 1, order
    # The live mirror stays fully on the phone viewport: the backlog's
    # 40vh cap keeps the mirror reachable without scrolling past it.
    assert order["mirrorTop"] < 844, order
