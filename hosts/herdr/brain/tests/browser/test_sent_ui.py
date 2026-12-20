"""SentUI (P132-07): the sent-line history sheet, the suggestion chips above
the composer and the Ajustes toggle, driven through the route-only harness.

Every request is mocked. The only routes touched are ``GET /sent`` (read),
``DELETE /sent/entry?id=`` (forget one) and ``DELETE /sent`` (wipe, behind a
confirmation card); NOTHING at all happens at boot, and filling the composer
from a row or a chip never POSTs.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

STATIC = Path(__file__).resolve().parents[2] / "src/herdr_brain/static"
OPEN = re.compile(r"\bopen\b")
PANE = "w1:p2"
OTHER = "w1:p9"
MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}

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


def eid(n):
    return f"{n:016x}"


def entry(n, line, *, minutes_ago=None, pane=PANE, kind="reply"):
    # Newest first by construction: entry n is n minutes old unless told otherwise
    # (equal-millisecond stamps would make the row order depend on the clock).
    stamp = datetime.now(timezone.utc) - timedelta(minutes=n if minutes_ago is None else minutes_ago)
    return {"id": eid(n), "ts": stamp.isoformat(), "kind": kind, "pane_id": pane,
            "device": "phone", "line": line}


def _app(karaoke_app, entries=(), *, viewport=None, locale=None, storage=None, serve_log=True,
         chips=False):
    harness = karaoke_app()
    if locale:
        harness.page.add_init_script(f"localStorage.setItem('brain:locale:v1', '{locale}')")
    if not chips:
        storage = '{"sentSuggest":false}'
    if storage:
        harness.page.add_init_script(
            f"localStorage.setItem('herdr-brain-settings-v1', '{storage}')")
    if viewport:
        harness.page.set_viewport_size(viewport)
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", VIEW, query=("pane_id",))
    if serve_log:
        harness.respond("/sent", {"pane_id": PANE, "entries": list(entries)},
                        query=("pane_id", "limit"))
    else:
        harness.api.pop(("GET", "/sent"))  # drop the conftest default: the log is unreachable
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.respond("/pane/w1%3Ap2/mirror", {
        "pane_id": PANE, "agent": "opencode", "status": "working",
        "runs": [[{"t": "$ pytest -q\n"}]], "text": "$ pytest -q\n"}, query=("lines",))
    harness.load()
    return harness


def _sent(harness, method=None):
    out = []
    for r in harness.requests:
        path = urlsplit(r.url).path
        if path in ("/sent", "/sent/entry") and (method is None or r.method == method):
            out.append(r)
    return out


def _query(request):
    return parse_qs(urlsplit(request.url).query)


def _posts(harness):
    return [r for r in harness.requests if r.method == "POST"]


def _open(harness):
    # The 🕘 sits in the bar that exists while the composer has the focus.
    harness.page.locator("#pane-reply-input").focus()
    harness.page.locator("#sent-open").click()
    expect(harness.page.locator("#sent-sheet")).to_have_class(OPEN)
    expect(harness.page.locator("#sent-list")).to_have_attribute("aria-busy", "false")
    return harness.page


def _rows(page):
    return page.locator("#sent-list .sent-row")


def _row_lines(page):
    return [n.inner_text() for n in page.locator("#sent-list .sent-row .sent-line").all()]


# ---------------------------------------------------------------- S1 / boot


def test_boot_is_silent_and_the_open_button_rides_the_focused_composer(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")], chips=True)
    page = harness.page
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)
    # Idle: the composer keeps its pinned height, so the bar is not there yet.
    expect(page.locator("#sent-bar")).to_be_hidden()
    expect(page.locator("#sent-open")).to_be_hidden()
    assert _sent(harness) == []
    # Focusing the composer brings the 🕘 (and the chips) in; still no sheet.
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-open")).to_be_visible()
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)
    assert [r.method for r in _sent(harness)] == ["GET"]  # the single chips read


def test_the_open_button_follows_the_composer(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", [])
    harness.load()
    expect(harness.page.locator("#pane-reply")).to_be_hidden()
    expect(harness.page.locator("#sent-open")).to_be_hidden()
    assert _sent(harness) == []


def test_sheet_opens_by_tap_and_reads_this_pane_only(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status", minutes_ago=5),
                                 entry(2, "pytest -q", minutes_ago=90)])
    page = _open(harness)
    reads = _sent(harness, "GET")
    assert len(reads) == 1
    assert _query(reads[0]) == {"pane_id": [PANE], "limit": ["100"]}
    expect(page.locator("#sent-sheet")).to_have_attribute("role", "dialog")
    assert _row_lines(page) == ["git status", "pytest -q"]
    expect(page.locator("#sent-list .sent-time").first).to_have_text("hace 5 min")
    expect(page.locator("#sent-scope-pane")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#sent-scope-all")).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("document.activeElement.id") == "sent-close"


def test_sheet_closes_by_x_backdrop_escape_and_android_back(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")])
    page = _open(harness)
    page.locator("#sent-close").click()
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)
    assert page.evaluate("document.activeElement.id") == "pane-reply-input"

    _open(harness)
    page.keyboard.press("Escape")
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)

    _open(harness)
    page.mouse.click(5, 5)  # backdrop
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)

    _open(harness)
    page.go_back()
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)
    assert page.url.startswith(harness.origin)


def test_duplicates_collapse_into_one_row_with_a_count(karaoke_app):
    harness = _app(karaoke_app, [
        entry(1, "git status", minutes_ago=1),
        entry(2, "ls", minutes_ago=2),
        entry(3, "git status", minutes_ago=3),
        entry(4, "git status", minutes_ago=4),
    ])
    page = _open(harness)
    assert _row_lines(page) == ["git status", "ls"]
    expect(page.locator("#sent-list .sent-row").first.locator(".sent-count")).to_have_text("×3")
    expect(page.locator("#sent-list .sent-row").nth(1).locator(".sent-count")).to_have_count(0)


def test_key_presses_are_never_listed(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "Enter", kind="keys"), entry(2, "pytest -q")])
    page = _open(harness)
    assert _row_lines(page) == ["pytest -q"]


def test_scope_all_reads_every_pane_and_names_the_pane(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")])
    harness.respond("/sent", {"pane_id": None, "entries": [
        entry(1, "git status"), entry(2, "make deploy", pane=OTHER)]}, query=("pane_id", "limit"))
    page = _open(harness)
    page.locator("#sent-scope-all").click()
    expect(page.locator("#sent-scope-all")).to_have_attribute("aria-pressed", "true")
    expect(_rows(page)).to_have_count(2)
    reads = _sent(harness, "GET")
    assert len(reads) == 2
    assert "pane_id" not in _query(reads[1])
    assert _query(reads[1])["limit"] == ["300"]
    expect(page.locator('#sent-list .sent-row[data-id="%s"] .sent-pane' % eid(2))).to_have_text(OTHER)


def test_search_filters_in_the_client_without_new_requests(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "pytest -q tests"),
                                 entry(3, "git push")])
    page = _open(harness)
    page.locator("#sent-search").fill("git")
    assert _row_lines(page) == ["git status", "git push"]
    page.locator("#sent-search").fill("zzz")
    expect(page.locator("#sent-list")).to_contain_text("Sin coincidencias")
    page.locator("#sent-search").fill("")
    expect(_rows(page)).to_have_count(3)
    assert len(_sent(harness)) == 1


# ---------------------------------------------------------------------- S2


def test_tapping_a_row_fills_the_composer_and_sends_nothing(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "pytest -q tests")])
    page = _open(harness)
    page.locator("#sent-list .sent-row .sent-use").first.click()
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)
    expect(page.locator("#pane-reply-input")).to_have_value("pytest -q tests")
    assert page.evaluate("document.activeElement.id") == "pane-reply-input"
    assert _posts(harness) == []


def test_tapping_a_chip_fills_the_composer_and_sends_nothing(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "pytest -q tests"), entry(2, "git status")], chips=True)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)
    page.locator("#sent-chips .sent-chip", has_text="git status").click()
    expect(page.locator("#pane-reply-input")).to_have_value("git status")
    assert _posts(harness) == []


# ---------------------------------------------------------------------- S3


def test_forget_deletes_the_entry_by_id_and_the_row_goes(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "pytest -q")])
    harness.respond("/sent/entry", {"ok": True, "deleted": True, "id": eid(1)},
                    method="DELETE", query=("id", "pane_id"))
    page = _open(harness)
    page.locator('#sent-list .sent-row[data-id="%s"] .sent-forget' % eid(1)).click()
    expect(_rows(page)).to_have_count(1)
    assert _row_lines(page) == ["pytest -q"]
    deletes = _sent(harness, "DELETE")
    assert len(deletes) == 1
    assert urlsplit(deletes[0].url).path == "/sent/entry"
    assert _query(deletes[0])["id"] == [eid(1)]
    assert _posts(harness) == []


def test_forgetting_a_grouped_row_removes_every_member(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "ls", minutes_ago=1), entry(2, "ls", minutes_ago=2)])
    harness.respond("/sent/entry", {"ok": True}, method="DELETE", query=("id", "pane_id"))
    page = _open(harness)
    page.locator("#sent-list .sent-row .sent-forget").first.click()
    expect(_rows(page)).to_have_count(0)
    assert sorted(_query(r)["id"][0] for r in _sent(harness, "DELETE")) == [eid(1), eid(2)]


def test_a_failed_forget_keeps_the_row_and_says_so(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")])
    harness.respond("/sent/entry", {"detail": "no se pudo borrar la entrada"},
                    method="DELETE", status=500, query=("id", "pane_id"))
    page = _open(harness)
    page.locator("#sent-list .sent-forget").first.click()
    expect(page.locator("#sent-strip")).to_contain_text("no se pudo borrar la entrada")
    expect(_rows(page)).to_have_count(1)


def test_a_missing_entry_is_gone_from_the_list_honestly(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")])
    harness.respond("/sent/entry", {"detail": "entrada no encontrada"},
                    method="DELETE", status=404, query=("id", "pane_id"))
    page = _open(harness)
    page.locator("#sent-list .sent-forget").first.click()
    expect(_rows(page)).to_have_count(0)


def test_wipe_asks_for_confirmation_before_deleting_anything(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "pytest -q")])
    harness.respond("/sent", {"ok": True, "removed": 2}, method="DELETE")
    page = _open(harness)

    page.locator("#sent-clear").click()
    card = page.locator("#sent-confirm-card")
    expect(card).to_be_visible()
    assert _sent(harness, "DELETE") == []
    # Cancel: nothing deleted.
    page.locator("#sent-confirm-no").click()
    expect(card).to_have_count(0)
    assert _sent(harness, "DELETE") == []
    expect(_rows(page)).to_have_count(2)
    # Escape: nothing deleted.
    page.locator("#sent-clear").click()
    page.keyboard.press("Escape")
    expect(card).to_have_count(0)
    assert _sent(harness, "DELETE") == []
    expect(page.locator("#sent-sheet")).to_have_class(OPEN)
    # Confirm: exactly one DELETE /sent, no pane filter.
    page.locator("#sent-clear").click()
    page.locator("#sent-confirm-yes").click()
    expect(card).to_have_count(0)
    expect(_rows(page)).to_have_count(0)
    deletes = _sent(harness, "DELETE")
    assert len(deletes) == 1
    assert urlsplit(deletes[0].url).path == "/sent"
    assert urlsplit(deletes[0].url).query == ""


def test_wipe_says_what_it_erases_in_honest_words(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")])
    page = _open(harness)
    page.locator("#sent-clear").click()
    text = page.locator("#sent-confirm-card").inner_text().lower()
    assert "todo el historial" in text
    assert "enviar" not in text.replace("enviados", "")  # never the send-guard wording


def test_a_failed_wipe_keeps_the_list(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")])
    harness.respond("/sent", {"detail": "boom"}, method="DELETE", status=500)
    page = _open(harness)
    page.locator("#sent-clear").click()
    page.locator("#sent-confirm-yes").click()
    expect(page.locator("#sent-strip")).to_contain_text("boom")
    expect(_rows(page)).to_have_count(1)


# ---------------------------------------------------------------------- S4


def test_hostile_and_masked_lines_are_painted_as_inert_text(karaoke_app):
    hostile = '<img src=x onerror="window.__pwn=1">'
    masked = "export TOKEN=…[masked] now"
    harness = _app(karaoke_app, [entry(1, hostile), entry(2, masked)], chips=True)
    page = _open(harness)
    assert _row_lines(page) == [hostile, masked]
    assert page.locator("#sent-list img").count() == 0
    assert page.evaluate("window.__pwn") is None
    # And the same in the chips.
    page.locator("#sent-close").click()
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)
    assert page.locator("#sent-chips img").count() == 0
    assert page.evaluate("window.__pwn") is None


# ---------------------------------------------------------------------- S5


def test_chips_read_once_on_first_focus_and_filter_in_the_client(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "git push"),
                                 entry(3, "pytest -q")], chips=True)
    page = harness.page
    assert _sent(harness) == []
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(3)
    reads = _sent(harness, "GET")
    assert len(reads) == 1
    assert _query(reads[0]) == {"pane_id": [PANE], "limit": ["100"]}

    page.locator("#pane-reply-input").fill("git")
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)
    page.locator("#pane-reply-input").fill("zzz")
    expect(page.locator("#sent-chips")).to_be_hidden()
    page.locator("#pane-reply-input").fill("")
    page.locator("#pane-reply-input").blur()
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(3)
    assert len(_sent(harness, "GET")) == 1, "typing and refocusing never re-read the log"


def test_at_most_twelve_chips(karaoke_app):
    harness = _app(karaoke_app, [entry(n, f"command {n}", minutes_ago=n) for n in range(1, 21)], chips=True)
    harness.page.locator("#pane-reply-input").focus()
    expect(harness.page.locator("#sent-chips .sent-chip")).to_have_count(12)


def test_chips_refresh_after_a_confirmed_send(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")], chips=True)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(1)
    harness.respond("/sent", {"pane_id": PANE, "entries": [
        entry(2, "make test"), entry(1, "git status")]}, query=("pane_id", "limit"))
    page.locator("#pane-reply-input").fill("make test")
    page.locator("#pane-reply-send").click()
    expect(page.locator("#pane-reply-input")).to_have_value("")
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)
    assert len(_sent(harness, "GET")) == 2


def test_a_failed_send_does_not_refresh_the_chips(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")], chips=True)
    harness.respond("/pane/reply", {"detail": "boom"}, method="POST", status=500)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(1)
    page.locator("#pane-reply-input").fill("make test")
    page.locator("#pane-reply-send").click()
    expect(page.locator("#toast")).to_contain_text("boom")
    assert len(_sent(harness, "GET")) == 1


def test_a_dead_log_offers_no_chips_and_no_noise(karaoke_app):
    harness = _app(karaoke_app, serve_log=False, chips=True)
    harness.expect_blocked(harness.origin + "/sent?pane_id=w1%3Ap2&limit=100")
    harness.page.locator("#pane-reply-input").focus()
    expect(harness.page.locator("#sent-chips")).to_be_hidden()


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP], ids=["mobile-390x844", "desktop-1280x800"])
def test_touch_targets_and_geometry(karaoke_app, viewport):
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "pytest -q")],
                   viewport=viewport, chips=True)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)

    def box(selector):
        return page.locator(selector).first.bounding_box()

    for selector in ("#sent-open", "#sent-chips .sent-chip"):
        rect = box(selector)
        assert rect["height"] >= 44 and rect["width"] >= 44, (selector, rect)
    overflow = page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 0

    _open(harness)
    for selector in ("#sent-close", "#sent-scope-pane", "#sent-scope-all", "#sent-search",
                     "#sent-clear", "#sent-list .sent-use", "#sent-list .sent-forget"):
        rect = box(selector)
        assert rect["height"] >= 44 and rect["width"] >= 44, (selector, rect)
    sheet = box("#sent-sheet")
    assert sheet["width"] <= viewport["width"] + 0.5
    if viewport is MOBILE:
        assert sheet["height"] >= viewport["height"] - 1
    else:
        assert sheet["width"] <= 560.5
    assert page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0


# ---------------------------------------------------------------------- S6


def _toggle(page):
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class(OPEN)
    page.locator("#sent-suggest-btn").click()


def test_the_toggle_turns_chips_off_without_touching_the_server_log(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")], chips=True)
    page = harness.page
    expect(page.locator("#settings-btn")).to_be_visible()
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(1)

    before = len(harness.requests)
    page.locator("#settings-btn").click()
    expect(page.locator("#sent-suggest-btn")).to_contain_text("Sí")
    page.locator("#sent-suggest-btn").click()
    expect(page.locator("#sent-suggest-btn")).to_contain_text("No")
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(0)
    new = [r for r in harness.requests[before:] if urlsplit(r.url).path.startswith("/sent")]
    assert [r for r in new if r.method != "GET"] == [], "no write route is called by the toggle"

    # Off means off: typing and focusing offer nothing and read nothing.
    page.locator("#settings-close").click()
    reads_before = len(_sent(harness, "GET"))
    page.locator("#pane-reply-input").blur()
    page.locator("#pane-reply-input").focus()
    page.locator("#pane-reply-input").fill("git")
    expect(page.locator("#sent-chips")).to_be_hidden()
    assert len(_sent(harness, "GET")) == reads_before
    assert [r for r in _sent(harness) if r.method != "GET"] == []


def test_the_toggle_persists_across_a_reload_and_the_sheet_still_works(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")], chips=True)
    page = harness.page
    _toggle(page)
    expect(page.locator("#sent-suggest-btn")).to_contain_text("No")
    page.reload(wait_until="load")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/call-history')")
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips")).to_be_hidden()
    assert _sent(harness) == []
    # The history sheet is a deliberate gesture: it still opens and reads.
    page.locator("#sent-open").click()
    expect(page.locator("#sent-sheet")).to_have_class(OPEN)
    expect(_rows(page)).to_have_count(1)
    # Back on: chips return.
    page.locator("#sent-close").click()
    page.locator("#settings-btn").click()
    page.locator("#sent-suggest-btn").click()
    expect(page.locator("#sent-suggest-btn")).to_contain_text("Sí")
    page.locator("#settings-close").click()
    page.locator("#pane-reply-input").blur()
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(1)


# ------------------------------------------------------------ honest states


def test_empty_log_and_failed_read_are_honest(karaoke_app):
    harness = _app(karaoke_app, [])
    page = _open(harness)
    expect(page.locator("#sent-list")).to_contain_text("Nada enviado todavía")
    page.locator("#sent-close").click()

    harness.api.pop(("GET", "/sent"))
    harness.expect_blocked(harness.origin + "/sent?pane_id=w1%3Ap2&limit=100")
    page.locator("#sent-open").click()
    expect(page.locator("#sent-sheet")).to_have_class(OPEN)
    expect(page.locator("#sent-list")).to_contain_text("sin conexión")
    expect(_rows(page)).to_have_count(0)
    expect(page.locator("#sent-close")).to_be_enabled()


def test_a_server_error_names_itself(karaoke_app):
    harness = _app(karaoke_app, [])
    harness.respond("/sent", {"detail": "boom"}, status=500, query=("pane_id", "limit"))
    page = _open(harness)
    expect(page.locator("#sent-list")).to_contain_text("boom")


def test_the_sheet_speaks_english_when_the_locale_is_english(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status", minutes_ago=5),
                                 entry(2, "git status", minutes_ago=6)], locale="en", chips=True)
    page = _open(harness)
    expect(page.locator("#sent-scope-pane")).to_have_text("This pane")
    expect(page.locator("#sent-scope-all")).to_have_text("All")
    expect(page.locator("#sent-clear")).to_have_text("Clear all")
    expect(page.locator("#sent-list .sent-time").first).to_have_text("5 min ago")
    expect(page.locator("#sent-open")).to_have_attribute("aria-label", "Sent lines")
    page.locator("#sent-close").click()
    page.locator("#settings-btn").click()
    expect(page.locator("#sent-suggest-btn")).to_contain_text("Sent-line suggestions: On")


# ------------------------------------------------- stale answers across panes

PANE_B = "w1:p3"


def _two_panes(karaoke_app, *, chips):
    """Two live agents; pane A's /sent reads are HELD so a test can release
    them AFTER switching panes. Pane B's reads answer immediately."""
    harness = karaoke_app()
    if not chips:
        harness.page.add_init_script(
            "localStorage.setItem('herdr-brain-settings-v1', '{\"sentSuggest\":false}')")
    herd = [dict(WORKING_AGENT[0]),
            dict(WORKING_AGENT[0], pane_id=PANE_B, session_id="ses_other0000sess",
                 focused=False, title="OC | Otro")]
    harness.respond("/herd", herd)
    held = []

    def view(route):
        pane = parse_qs(urlsplit(route.request.url).query).get("pane_id", [PANE])[0]
        body = dict(VIEW, status=dict(VIEW["status"], pane_id=pane))
        route.fulfill(json=body)

    def sent_route(route):
        pane = parse_qs(urlsplit(route.request.url).query).get("pane_id", [None])[0]
        harness.requests.append(route.request)
        if pane == PANE_B:
            return route.fulfill(json={"pane_id": PANE_B, "entries": [
                entry(9, "only for B", pane=PANE_B)]})
        held.append(route)

    harness.page.route(re.compile(r".*/view(\?.*)?$"), view)
    harness.page.route(re.compile(r".*/sent(\?.*)?$"), sent_route)
    harness.load()
    return harness, held


def _switch_to_b(harness):
    harness.page.locator(f'.conv-row[data-pane="{PANE_B}"]').click()
    expect(harness.page.locator("#pane-picker")).to_contain_text("Otro")
    # The composer follows the next render of the viewed pane.
    expect(harness.page.locator("#pane-reply")).to_have_attribute("data-pane", PANE_B)


def test_a_late_sheet_read_for_the_previous_pane_never_paints_into_the_new_one(karaoke_app):
    harness, held = _two_panes(karaoke_app, chips=False)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    page.locator("#sent-open").click()
    deadline = 50
    while not held and deadline:
        page.wait_for_timeout(50)
        deadline -= 1
    assert len(held) == 1  # pane A's read is in flight
    page.keyboard.press("Escape")
    _switch_to_b(harness)
    expect(page.locator("#sent-sheet")).not_to_have_class(OPEN)

    page.locator("#pane-reply-input").focus()
    page.locator("#sent-open").click()
    expect(page.locator("#sent-list")).to_have_attribute("aria-busy", "false")
    assert _row_lines(page) == ["only for B"]
    # Pane A's answer finally lands while B's sheet is open: it must not paint.
    held[0].fulfill(json={"pane_id": PANE, "entries": [entry(1, "for A, too late")]})
    page.wait_for_timeout(300)
    assert _row_lines(page) == ["only for B"]


def test_late_chips_for_the_previous_pane_never_reach_the_new_composer(karaoke_app):
    harness, held = _two_panes(karaoke_app, chips=True)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    deadline = 50
    while not held and deadline:
        page.wait_for_timeout(50)
        deadline -= 1
    assert len(held) == 1  # pane A's chips read is in flight
    _switch_to_b(harness)

    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(1)
    # Pane A's answer finally lands while B's chips are showing: it must not paint.
    held[0].fulfill(json={"pane_id": PANE, "entries": [entry(1, "for A, too late")]})
    page.wait_for_timeout(300)
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(1)
    expect(page.locator("#sent-chips")).to_contain_text("only for B")


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP], ids=["mobile-390x844", "desktop-1280x800"])
def test_the_strip_floats_so_focusing_the_composer_shifts_nothing(karaoke_app, viewport):
    # A layout change on focus used to swallow the tap on Stop/Send that caused
    # it: the strip must never move the composer, its buttons or the tabs.
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "pytest -q")],
                   viewport=viewport, chips=True)
    page = harness.page
    selectors = ("#pane-reply", "#pane-reply-input", "#pane-reply-send", "#pane-stop", "#agent-tabs")

    def rects():
        return {s: page.locator(s).bounding_box() for s in selectors}

    before = rects()
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)
    assert rects() == before
    page.locator("#pane-reply-input").blur()
    expect(page.locator("#sent-bar")).to_be_hidden()
    assert rects() == before
    # The strip sits below the tab row (never over it), inside the viewport.
    page.locator("#pane-reply-input").focus()
    bar = page.locator("#sent-bar").bounding_box()
    tabs = before["#agent-tabs"]
    assert bar["y"] >= tabs["y"] + tabs["height"] - 1, (bar, tabs)
    assert bar["x"] >= -0.5 and bar["x"] + bar["width"] <= viewport["width"] + 0.5


CONTROLS = ("#tab-agent", "#tab-terminal", "#tab-files", ".tab-tool-btn", "#pane-stop",
            "#pane-reply-send", "#pane-reply-input", "#call-btn", "#settings-btn", "#walky-btn")


@pytest.mark.parametrize("chips", [True, False], ids=["chips-on", "chips-off"])
@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP], ids=["mobile-390x844", "desktop-1280x800"])
def test_the_focused_strip_never_covers_a_control(karaoke_app, viewport, chips):
    harness = _app(karaoke_app, [entry(1, "git status"), entry(2, "pytest -q")],
                   viewport=viewport, chips=chips)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-open")).to_be_visible()
    if chips:
        expect(page.locator("#sent-chips .sent-chip")).to_have_count(2)
    # No control's centre is under the strip (call-btn is only measured, never tapped).
    hits = page.evaluate("""(selectors) => {
        const bar = document.getElementById('sent-bar');
        const out = [];
        for (const sel of selectors) {
          for (const el of document.querySelectorAll(sel)) {
            const r = el.getBoundingClientRect();
            if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
            const x = r.left + r.width / 2, y = r.top + r.height / 2;
            const top = document.elementFromPoint(x, y);
            if (top && bar.contains(top)) out.push(sel);
          }
        }
        return out;
    }""", list(CONTROLS))
    assert hits == [], hits
    # And the tap the strip used to swallow lands: Terminal tab with the composer focused.
    page.locator("#tab-terminal").click()
    expect(page.locator("#tab-terminal")).to_have_attribute("aria-selected", "true")
    page.locator("#tab-agent").click()
    expect(page.locator("#tab-agent")).to_have_attribute("aria-selected", "true")


def test_alone_the_strip_is_unpainted_and_click_through(karaoke_app):
    harness = _app(karaoke_app, [entry(1, "git status")], chips=False)
    page = harness.page
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#sent-open")).to_be_visible()
    expect(page.locator("#sent-chips .sent-chip")).to_have_count(0)
    assert page.evaluate("getComputedStyle(document.getElementById('sent-bar')).pointerEvents") == "none"
    assert page.evaluate("getComputedStyle(document.getElementById('sent-bar')).backgroundColor") == "rgba(0, 0, 0, 0)"


def test_tapping_stop_or_send_from_an_idle_composer_still_lands(karaoke_app):
    # The strip appears on that very tap (focus-within): the click must survive.
    harness = _app(karaoke_app, [entry(1, "git status")], chips=True)
    page = harness.page
    page.locator("#pane-reply-input").fill("hola")
    page.locator("#pane-reply-input").blur()
    page.locator("#pane-reply-send").click()
    expect(page.locator("#pane-reply-input")).to_have_value("")
    assert len([r for r in _posts(harness) if r.url.endswith("/pane/reply")]) == 1
