"""P132-49: SubagentSheet — a bottom sheet for the subagents a task card spawned.

S1: tapping the entry button of a task card opens the sheet (collapsible prompt,
    steps, status badge, report) after exactly ONE request; nothing is requested
    at boot (``blocked_requests`` clean, no ``/subagent`` fetch before the tap).
    A card without ``data-agent-id`` opens the pane's subagent list instead.
S2: a ``2000 ms`` poll runs ONLY while the sheet is open and the status is
    ``running``; closing it (button, backdrop, Escape) or a terminal status stops
    it at once — request counts are asserted over the real cadence.
S3: a pane change closes the sheet, stops the poll and drops the answer that was
    still in flight for the old pane.
S4: prompt, steps and report are textContent only (hostile strings stay text),
    and the parent turn's ``.reader-content`` karaoke markup is byte-identical
    before and after the sheet was opened and closed.
"""

from __future__ import annotations

import re
import time

import pytest
from playwright.sync_api import expect

HISTORY_QUERY = ("pane_id", "cursor", "limit")
CONVERSATION_QUERY = ("pane_id",)
SESSION = "ses_hist0000000000000session"
PANE = "w1:p1"
OTHER = "w1:p2"
AGENT_ID = "a1b2c3f"
DETAIL_PATH = f"/history/{PANE.replace(':', '%3A')}/subagent/{AGENT_ID}"
LIST_PATH = f"/history/{PANE.replace(':', '%3A')}/subagents"
HOSTILE = '<img src=x onerror="window.__p13249=1">'
OTHER_TITLE = "OtherPane"  # the other pane's display name once it is focused
OPEN = re.compile(r"\bopen\b")

CARD_TEXT = "Lancé un subagente para revisar el módulo."


def _agent(pane=PANE, *, focused=True, title="OC | SubagentSheet"):
    return {
        "pane_id": pane,
        "agent": "opencode",
        "agent_status": "working",
        "title": title,
        "cwd": "/repo",
        "session_id": SESSION if pane == PANE else "session" + pane,
        "focused": focused,
        "last_turn": None,
    }


def _detail(status="finished", *, hostile=False, extra_steps=0, agent_id=AGENT_ID):
    prompt = HOSTILE if hostile else "Revisá el módulo de autenticación y reportá."
    text = HOSTILE if hostile else "Encontré el problema en el middleware."
    steps = [
        {"kind": "thinking", "text": "Primero leo los tests.", "truncated": False},
        {
            "kind": "tool", "name": "Read", "input": "file_path: src/auth.py",
            "result": "contenido", "is_error": False, "matched": True, "truncated": False,
        },
        {"kind": "text", "text": text, "truncated": False},
    ]
    steps += [{"kind": "text", "text": f"paso extra {i}", "truncated": False} for i in range(extra_steps)]
    return {
        "pane_id": PANE,
        "agent_id": agent_id,
        "status": status,
        "prompt": prompt,
        "prompt_truncated": False,
        "steps": steps,
        "steps_truncated": bool(extra_steps),
        "steps_omitted": 0 if not extra_steps else 40,
        "report": f"Listo: {text}" if status == "finished" else None,
        "report_truncated": False,
        "skipped_lines": 0,
    }


LIST_ROWS = [
    {"agent_id": "b2c3d4e5", "description": "explora el repo", "status": "finished",
     "started_at": "2027-01-01T00:00:00Z"},
    {"agent_id": "c3d4e5f6", "description": HOSTILE, "status": "running",
     "started_at": "2027-01-01T00:00:05Z"},
]


def _task_part(agent_id=AGENT_ID):
    part = {"kind": "tool", "name": "Task", "summary": "revisa el módulo", "status": "done"}
    if agent_id:
        part["agent_id"] = agent_id
    return part


def _history_page(turns):
    return {
        "pane_id": PANE,
        "agent": "opencode",
        "session_id": SESSION,
        "title": "SubagentSheet",
        "turns": turns,
        "reason": None,
        "cursor": None,
        "has_more": False,
        "limit": 60,
    }


RENDERED_HTML = '<p>lanzó <span class="tts-sent" data-sent-idx="0">un subagente</span> seguro</p>'
RENDERED_TEXT = "lanzó un subagente seguro"


def _open_history(harness):
    harness.page.evaluate("() => window.openHistoryTab && window.openHistoryTab()")
    expect(harness.page.locator("#agent-panel")).to_be_visible()
    expect(harness.page.locator("#history-turns .hturn").first).to_be_visible()


def _harness(karaoke_app, *, task_part=None, detail=None, rows=None, rendered=False, two_panes=False):
    harness = karaoke_app()
    herd = [_agent()] + ([_agent(OTHER, focused=False)] if two_panes else [])
    harness.respond("/herd", herd)
    part = _task_part() if task_part is None else task_part
    turns = [{
        "role": "assistant", "text": RENDERED_TEXT if rendered else CARD_TEXT,
        "parts": [part, {"kind": "text", "text": RENDERED_TEXT if rendered else CARD_TEXT}],
    }]
    harness.respond("/history", _history_page(turns), query=HISTORY_QUERY)
    if detail is not None:
        harness.respond(DETAIL_PATH, detail)
    if rows is not None:
        harness.respond(LIST_PATH, {"pane_id": PANE, "subagents": rows})
    if rendered:
        harness.respond(
            "/conversation",
            {"pane_id": PANE, "agent": "opencode", "session_id": SESSION,
             "title": "SubagentSheet", "turns": turns, "window": 20},
            query=CONVERSATION_QUERY,
        )
        harness.respond(
            f"/conversation/{PANE.replace(':', '%3A')}/rendered",
            {"pane_id": PANE, "session_id": SESSION, "turns": [{
                "turn_id": "t-p13249", "role": "assistant", "text": RENDERED_TEXT,
                "html": RENDERED_HTML, "map": None,
            }]},
            status=200,
        )
    harness.load()
    harness.page.set_viewport_size({"width": 390, "height": 844})
    return harness


def _calls(page, needle="/subagent"):
    return page.evaluate(
        "(needle) => __karaokeHarness.fetchCalls.filter((p) => p.includes(needle)).length", needle
    )


def _wait_calls(page, count, needle="/subagent", timeout=10_000):
    page.wait_for_function(
        "([needle, count]) => __karaokeHarness.fetchCalls.filter((p) => p.includes(needle)).length >= count",
        arg=[needle, count], timeout=timeout,
    )


def _clean(harness):
    assert not harness.blocked_requests, harness.blocked_requests[-3:]
    assert not harness.page_errors, harness.page_errors[-3:]


def _open_sheet(harness, selector='#history-turns .tcard[data-part-kind="task"] .tcard-open'):
    page = harness.page
    _open_history(harness)
    expect(page.locator("#subagents-sheet")).not_to_have_class(OPEN)
    page.locator(selector).click()
    expect(page.locator("#subagents-sheet")).to_have_class(OPEN)
    expect(page.locator("#subagents-sheet")).not_to_have_attribute("inert", "")


def _closed(harness):
    sheet = harness.page.locator("#subagents-sheet")
    expect(sheet).not_to_have_class(OPEN)
    expect(sheet).to_have_attribute("inert", "")


def _discarded(harness):
    """Closed = empty: the sheet's dynamic surfaces hold nothing of any pane."""
    page = harness.page
    for selector in ("#subagents-steps", "#subagents-list", "#subagents-prompt", "#subagents-report-text"):
        expect(page.locator(selector)).to_have_text("")
    expect(page.locator("#subagents-message")).to_have_text("")
    expect(page.locator("#subagents-status")).to_have_text("")


def _hold_routes(page, pattern, method):
    """Park every matching request until the test answers it."""
    parked = []

    def park(route):
        if route.request.method != method:
            return route.fallback()
        parked.append(route)

    page.route(pattern, park)
    return parked


def _until(predicate, page, timeout=9_000, step=100):
    """Pump the page until ``predicate()`` holds (routes are served while
    waiting); the in-page fetch counter runs ahead of Python route handlers."""
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if predicate():
            return True
        page.wait_for_timeout(step)
    return bool(predicate())


def _box(page, selector):
    return page.locator(selector).bounding_box()


def _assert_tap_floor(page, selector):
    box = _box(page, selector)
    assert box is not None and box["height"] >= 44 and box["width"] >= 44, (selector, box)


# --------------------------------------------------------------------- S1


def test_s1_tap_on_task_card_opens_the_sheet_after_one_request_and_never_polls_a_finished_subagent(karaoke_app):
    harness = _harness(karaoke_app, detail=_detail("finished"))
    page = harness.page

    # Boot + the history tab: zero subagent traffic (the first request is the tap).
    assert _calls(page) == 0
    _open_history(harness)
    assert _calls(page) == 0
    assert _calls(page, "/subagents") == 0

    _assert_tap_floor(page, '#history-turns .tcard[data-part-kind="task"] .tcard-open')
    expect(page.locator('#history-turns .tcard[data-part-kind="tool"] .tcard-open')).to_have_count(0)

    page.locator('#history-turns .tcard[data-part-kind="task"] .tcard-open').click()
    expect(page.locator("#subagents-sheet")).to_have_class(OPEN)
    expect(page.locator("#subagents-status")).to_have_text("terminó")
    expect(page.locator("#subagents-status")).to_have_attribute("data-status", "finished")

    # Collapsible prompt, collapsed by default, on a >= 44px toggle.
    toggle = page.locator("#subagents-prompt-toggle")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(page.locator("#subagents-prompt")).to_be_hidden()
    _assert_tap_floor(page, "#subagents-prompt-toggle")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#subagents-prompt")).to_have_text("Revisá el módulo de autenticación y reportá.")
    toggle.click()
    expect(page.locator("#subagents-prompt")).to_be_hidden()

    # Steps: safe mini cards, collapsed by default, 44px toggles.
    steps = page.locator("#subagents-steps .ss-step")
    expect(steps).to_have_count(3)
    expect(steps.nth(0)).to_have_attribute("data-kind", "thinking")
    expect(steps.nth(1)).to_have_attribute("data-kind", "tool")
    expect(steps.nth(1).locator(".ss-status")).to_have_text("ok")
    expect(steps.nth(1).locator(".ss-toggle")).to_have_attribute("aria-expanded", "false")
    _assert_tap_floor(page, "#subagents-steps .ss-step:nth-child(2) .ss-toggle")
    steps.nth(1).locator(".ss-toggle").click()
    body = steps.nth(1).locator(".ss-body")
    expect(body).to_be_visible()
    expect(body).to_contain_text("file_path: src/auth.py")
    expect(body).to_contain_text("contenido")

    expect(page.locator("#subagents-report-text")).to_have_text("Listo: Encontré el problema en el middleware.")
    _assert_tap_floor(page, "#subagents-close")

    # Exactly ONE request; a terminal status never polls.
    assert _calls(page) == 1
    page.wait_for_timeout(2_600)
    assert _calls(page) == 1
    _clean(harness)


def test_s1_a_card_without_agent_id_opens_the_list_and_a_row_opens_the_detail(karaoke_app):
    row_id = LIST_ROWS[0]["agent_id"]
    row_path = f"/history/{PANE.replace(':', '%3A')}/subagent/{row_id}"
    harness = _harness(karaoke_app, task_part=_task_part(agent_id=None), rows=LIST_ROWS)
    harness.respond(row_path, _detail("finished", agent_id=row_id))
    page = harness.page
    _open_sheet(harness)
    expect(page.locator("#subagents-title")).to_have_text("Subagentes")
    assert _calls(page, LIST_PATH) == 1
    assert _calls(page, "/subagent/") == 0

    rows = page.locator("#subagents-list .ss-row")
    expect(rows).to_have_count(2)
    _assert_tap_floor(page, "#subagents-list .ss-row:nth-child(2)")
    # Hostile description stays text.
    expect(rows.nth(1)).to_contain_text(HOSTILE)
    expect(rows.nth(1).locator("img")).to_have_count(0)

    rows.nth(0).click()
    expect(page.locator("#subagents-title")).to_have_text("explora el repo")
    assert _calls(page, row_path) == 1
    expect(page.locator("#subagents-report-text")).to_contain_text("Listo:")
    _assert_tap_floor(page, "#subagents-back")
    page.locator("#subagents-back").click()
    expect(page.locator("#subagents-title")).to_have_text("Subagentes")
    assert _calls(page, LIST_PATH) == 2
    page.wait_for_timeout(2_300)
    assert _calls(page, "/subagent") == 3, "a list never polls"
    _clean(harness)


def test_s1_empty_list_and_a_404_are_honest_states_with_an_explicit_retry(karaoke_app):
    empty = _harness(karaoke_app, task_part=_task_part(agent_id=None), rows=[])
    page = empty.page
    _open_sheet(empty)
    expect(page.locator("#subagents-message")).to_have_text("Este panel no tiene subagentes.")
    assert _calls(page) == 1

    gone = _harness(karaoke_app, detail=None)
    gone.respond(DETAIL_PATH, {"detail": "subagent not found"}, status=404)
    page = gone.page
    _open_sheet(gone)
    expect(page.locator("#subagents-message")).to_have_text("El subagente ya no está disponible.")
    assert _calls(page) == 1
    gone.respond(DETAIL_PATH, _detail("finished"))
    page.locator("#subagents-retry").click()
    expect(page.locator("#subagents-status")).to_have_text("terminó")
    assert _calls(page) == 2
    _clean(gone)


def test_s1_the_pane_picker_and_the_sheet_coexist_without_blocking_the_history(karaoke_app):
    """Regression: an ordinary tool card (no task) gets no entry button and the
    P132-43 toggle still works beside it."""
    harness = _harness(karaoke_app)
    page = harness.page
    _open_history(harness)
    toggle = page.locator('#history-turns .tcard[data-part-kind="task"] .tcard-toggle')
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#subagents-sheet")).not_to_have_class(OPEN)
    assert _calls(page) == 0
    _clean(harness)


# --------------------------------------------------------------------- S2


def test_s2_a_running_subagent_polls_every_2s_and_the_poll_dies_on_a_terminal_status(karaoke_app):
    harness = _harness(karaoke_app, detail=_detail("running"))
    page = harness.page
    _open_sheet(harness)
    expect(page.locator("#subagents-status")).to_have_text("en curso")
    expect(page.locator("#subagents-report-text")).to_have_text("Todavía no hay reporte.")
    assert _calls(page) == 1

    # t = 0 open, 2 s, 4 s: three requests on the 2 s cadence.
    _wait_calls(page, 3)
    assert _calls(page) == 3

    harness.respond(DETAIL_PATH, _detail("finished"))
    _wait_calls(page, 4)
    expect(page.locator("#subagents-status")).to_have_text("terminó")
    expect(page.locator("#subagents-report-text")).to_contain_text("Listo:")

    # Terminal: clearInterval at once — nothing follows.
    page.wait_for_timeout(4_600)
    assert _calls(page) == 4
    _clean(harness)


@pytest.mark.parametrize("how", ["button", "backdrop", "escape"])
def test_s2_closing_the_sheet_stops_the_poll_at_once(karaoke_app, how):
    harness = _harness(karaoke_app, detail=_detail("running"))
    page = harness.page
    if how == "backdrop":
        # At 390 px the sheet is full height (no backdrop to tap); the wide
        # layout proves the backdrop path.
        page.set_viewport_size({"width": 1280, "height": 800})
    _open_sheet(harness)
    _wait_calls(page, 2)
    assert _calls(page) == 2

    if how == "button":
        page.locator("#subagents-close").click()
    elif how == "backdrop":
        page.locator("#subagents-backdrop").click(position={"x": 12, "y": 12})
    else:
        page.keyboard.press("Escape")
    _closed(harness)
    expect(page.locator("#subagents-steps .ss-step")).to_have_count(0)

    page.wait_for_timeout(4_600)
    assert _calls(page) == 2, "no poll request after close"
    _clean(harness)


# --------------------------------------------------------------------- S3


def _move_focus_to_other_pane(harness):
    """The pane under the cockpit changes the way it does while a sheet is
    open: the 5 s /herd poll reports another focused pane (the header's pane
    picker sits UNDER the sheet), renderHerd moves lastEffectivePane and
    historyFollowPane() runs historyPaneChanged(). The picker label — the
    effective pane's display name — is the proof the move landed."""
    harness.respond("/herd", [_agent(focused=False), _agent(OTHER, focused=True, title="OC | " + OTHER_TITLE)])
    expect(harness.page.locator("#pane-picker")).to_contain_text(OTHER_TITLE, timeout=9_000)


def test_s3_a_pane_change_closes_the_sheet_stops_the_poll_and_drops_the_in_flight_answer(karaoke_app):
    harness = _harness(karaoke_app, detail=_detail("running"), two_panes=True)
    page = harness.page
    _open_sheet(harness)
    expect(page.locator("#subagents-status")).to_have_text("en curso")
    parked = _hold_routes(page, re.compile(r".*/history/w1%3Ap1/subagent/a1b2c3f$"), "GET")
    assert _until(lambda: len(parked) == 1, page, timeout=10_000), "the second poll is parked (in flight)"
    assert _calls(page) == 2

    _move_focus_to_other_pane(harness)
    _closed(harness)
    _discarded(harness)
    assert _calls(page) == 2, "nothing is asked for the new pane on its own"

    # The old pane's answer lands now: it is dropped, never rendered.
    parked[0].fulfill(status=200, json=_detail("finished"))
    page.wait_for_timeout(4_600)
    _closed(harness)
    _discarded(harness)
    assert _calls(page) == 2, "no poll after the pane change, none for the new pane"
    assert page.evaluate(
        "() => __karaokeHarness.fetchCalls.filter((p) => p.includes('%3Ap2/subagent')).length"
    ) == 0
    _clean(harness)


def test_s3_the_sheet_reopens_on_the_new_pane_with_its_own_subagents(karaoke_app):
    harness = _harness(karaoke_app, detail=_detail("finished"), two_panes=True)
    page = harness.page
    _open_sheet(harness)
    assert _calls(page) == 1
    page.locator("#subagents-close").click()
    _closed(harness)

    _move_focus_to_other_pane(harness)
    _closed(harness)
    # The history of the new pane is whatever /history answers for it; its
    # task card names the same agent id, and the sheet asks THAT pane's route.
    other_detail = DETAIL_PATH.replace(PANE.replace(":", "%3A"), OTHER.replace(":", "%3A"))
    harness.respond(other_detail, _detail("finished", extra_steps=1))
    _open_history(harness)
    page.locator('#history-turns .tcard[data-part-kind="task"] .tcard-open').click()
    expect(page.locator("#subagents-status")).to_have_text("terminó")
    expect(page.locator("#subagents-steps .ss-step")).to_have_count(4)
    assert _calls(page, other_detail) == 1
    assert _calls(page, DETAIL_PATH) == 1, "the old pane's route is never asked for again"
    _clean(harness)


# --------------------------------------------------------------------- S4


def test_s4_hostile_strings_stay_text_and_the_parent_turn_karaoke_is_untouched(karaoke_app):
    harness = _harness(karaoke_app, detail=_detail("finished", hostile=True), rendered=True)
    page = harness.page
    _open_history(harness)
    row = page.locator("#history-turns .hturn.has-rendered")
    expect(row).to_have_count(1)
    before = page.evaluate(
        """() => {
            const turn = document.querySelector('#history-turns .hturn.has-rendered');
            const content = turn.querySelector('.reader-content');
            return {
              html: content.outerHTML,
              raw: turn.querySelector(':scope > .ht-text').textContent,
              sents: content.querySelectorAll('.tts-sent').length,
            };
        }"""
    )
    assert before["sents"] == 1 and "tts-sent" in before["html"]

    page.locator('#history-turns .tcard[data-part-kind="task"] .tcard-open').click()
    sheet = page.locator("#subagents-sheet")
    expect(sheet).to_have_class(OPEN)
    expect(page.locator("#subagents-prompt-toggle")).to_have_attribute("aria-expanded", "false")
    page.locator("#subagents-prompt-toggle").click()
    expect(page.locator("#subagents-prompt")).to_have_text(HOSTILE)
    expect(sheet.locator("img, script, iframe, b, svg, object, embed")).to_have_count(0)
    expect(sheet.locator("[onerror], [onclick], [onload], [src], [href], [style]")).to_have_count(0)
    assert page.evaluate("() => window.__p13249") is None
    expect(page.locator("#subagents-report-text")).to_have_text("Listo: " + HOSTILE)
    page.locator("#subagents-steps .ss-step[data-kind='tool'] .ss-toggle").click()
    expect(page.locator("#subagents-steps .ss-step[data-kind='tool'] .ss-body")).to_contain_text("src/auth.py")

    page.keyboard.press("Escape")
    _closed(harness)
    _discarded(harness)

    after = page.evaluate(
        """() => {
            const turn = document.querySelector('#history-turns .hturn.has-rendered');
            const content = turn.querySelector('.reader-content');
            return {
              html: content.outerHTML,
              raw: turn.querySelector(':scope > .ht-text').textContent,
              sents: content.querySelectorAll('.tts-sent').length,
            };
        }"""
    )
    assert after == before
    _clean(harness)


def test_s4_the_sheet_is_empty_when_closed_and_leaks_nothing_into_the_history(karaoke_app):
    harness = _harness(karaoke_app, detail=_detail("finished"))
    page = harness.page
    _open_history(harness)
    _closed(harness)
    _discarded(harness)
    assert page.evaluate("() => document.querySelectorAll('#history-turns [id^=subagents]').length") == 0
    before = page.locator("#history-turns .hturn").first.inner_html()
    _open_sheet(harness)
    page.keyboard.press("Escape")
    _closed(harness)
    _discarded(harness)
    assert page.locator("#history-turns .hturn").first.inner_html() == before
    _clean(harness)
