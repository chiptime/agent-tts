"""WalkyUI (P132-03): the operator's message sheet, live composer, hold exits
and header badge, driven through the route-only browser harness.

Every request is mocked: the sheet reads ONLY ``GET /msg/pane`` (never the
consuming ``/msg/inbox`` — it is not registered, so touching it would be
undeclared traffic and fail the run), writes through ``POST /msg/send``,
``/msg/cancel`` and ``/msg/drop``, and nothing at all happens at boot.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

STATIC = Path(__file__).resolve().parents[2] / "src/herdr_brain/static"
OPEN = re.compile(r"\bopen\b")
PANE = "w1:p2"
SESSION = "ses_test0000session"

WORKING_AGENT = [
    {
        "pane_id": PANE,
        "agent": "opencode",
        "agent_status": "working",
        "title": "OC | Trabajando",
        "cwd": "/repo",
        "session_id": SESSION,
        "focused": True,
        "last_turn": None,
    }
]


def _view(session=SESSION):
    return {
        "status": {
            "active": True,
            "pane_id": PANE,
            "agent": "opencode",
            "agent_status": "working",
            "session_id": session,
        },
        "screen": "$ pytest -q",
        "transcript": None,
        "pending": {"detected": False, "kind": None, "excerpt": None},
    }


def msg(mid, *, state="typed", created=1_000_000.0, from_kind="agent", from_key="w1:p9",
        from_label="claude@repo", to_pane=PANE, body="hello", reason="", from_device=None):
    return {
        "id": mid, "from_kind": from_kind, "from_key": from_key,
        "from_address": None if from_kind == "operator" else f"{from_key}#tok",
        "from_harness": "claude", "from_label": from_label, "from_device": from_device,
        "to_pane": to_pane, "to_token": SESSION, "body": body, "state": state,
        "created": created, "updated": created, "hops": 0, "parent_id": None,
        "read": False, "reason": reason,
    }


def operator_msg(mid, **kw):
    kw.setdefault("from_key", "operator:phone")
    kw.setdefault("from_label", "phone")
    kw.setdefault("from_device", "phone")
    return msg(mid, from_kind="operator", **kw)


def _app(karaoke_app, messages=(), *, viewport=None, session=SESSION, locale=None):
    harness = karaoke_app()
    if locale:
        harness.page.add_init_script(f"localStorage.setItem('brain:locale:v1', '{locale}')")
    if viewport:
        harness.page.set_viewport_size(viewport)
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", _view(session), query=("pane_id",))
    harness.respond("/msg/pane", {"pane_id": PANE, "messages": list(messages)},
                    query=("pane_id", "limit"))
    harness.load()
    return harness


def _posts(harness, suffix):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith(suffix)]


def _gets(harness, prefix):
    return [r for r in harness.requests if r.method == "GET" and prefix in r.url]


def _open(harness):
    harness.page.locator("#walky-btn").click()
    expect(harness.page.locator("#walky-sheet")).to_have_class(OPEN)
    return harness.page


# ---------------------------------------------------------------- S1 / boot


def test_button_shows_only_with_a_live_session_and_boot_is_silent(karaoke_app):
    harness = _app(karaoke_app)
    expect(harness.page.locator("#walky-btn")).to_be_visible()
    expect(harness.page.locator("#walky-badge")).to_be_hidden()
    # S6: no /msg/* traffic until the operator opens the sheet.
    assert _gets(harness, "/msg/") == []

    bare = _app(karaoke_app, session=None)
    expect(bare.page.locator("#walky-btn")).to_be_hidden()
    assert _gets(bare, "/msg/") == []


def test_sheet_opens_and_closes_by_x_backdrop_and_escape(karaoke_app):
    harness = _app(karaoke_app)
    page = _open(harness)
    expect(page.locator("#walky-sheet")).to_have_attribute("role", "dialog")
    assert page.evaluate("document.activeElement.id") == "walky-close"

    page.locator("#walky-close").click()
    expect(page.locator("#walky-sheet")).not_to_have_class(OPEN)
    assert page.evaluate("document.activeElement.id") == "walky-btn"

    _open(harness)
    page.keyboard.press("Escape")
    expect(page.locator("#walky-sheet")).not_to_have_class(OPEN)

    _open(harness)
    page.mouse.click(5, 5)  # backdrop
    expect(page.locator("#walky-sheet")).not_to_have_class(OPEN)


def test_send_posts_the_pane_session_address_and_speaks_the_real_outcome(karaoke_app):
    harness = _app(karaoke_app)
    harness.respond("/msg/send", {"id": "bm_new", "state": "typed", "reason": ""}, method="POST")
    page = _open(harness)
    page.locator("#walky-input").fill("¿Cómo va el despliegue?")
    harness.respond(
        "/msg/pane",
        {"pane_id": PANE, "messages": [operator_msg("bm_new", body="¿Cómo va el despliegue?")]},
        query=("pane_id", "limit"),
    )
    page.locator("#walky-send").click()

    expect(page.locator("#toast")).to_contain_text("Mensaje entregado al agente")
    expect(page.locator("#walky-strip")).to_contain_text("Mensaje entregado al agente")
    expect(page.locator("#walky-input")).to_have_value("")
    posts = _posts(harness, "/msg/send")
    assert len(posts) == 1
    assert posts[0].post_data_json == {
        "address": f"{PANE}#{SESSION}", "body": "¿Cómo va el despliegue?"}
    # The list refreshed from the server: the new row is there.
    expect(page.locator("#walky-list .walky-row")).to_have_count(1)


def test_a_held_outcome_says_it_waits_and_stays_as_a_strip(karaoke_app):
    harness = _app(karaoke_app)
    harness.respond("/msg/send", {"id": "bm_h", "state": "held", "reason": "receiver is working"},
                    method="POST")
    page = _open(harness)
    page.locator("#walky-input").fill("avísame al terminar")
    page.locator("#walky-send").click()
    expect(page.locator("#walky-strip")).to_contain_text("cuando esté libre")
    expect(page.locator("#toast")).to_contain_text("cuando esté libre")


def test_a_refusal_never_fakes_success_and_keeps_the_draft(karaoke_app):
    harness = _app(karaoke_app)
    harness.respond(
        "/msg/send",
        {"detail": "unknown pane w1:p2; get live addresses from: herdr-brain msg who"},
        method="POST", status=422)
    page = _open(harness)
    page.locator("#walky-input").fill("hola")
    page.locator("#walky-send").click()

    expect(page.locator("#toast")).to_contain_text("unknown pane")
    expect(page.locator("#walky-strip")).to_contain_text("unknown pane")
    assert "entregado" not in page.locator("#walky-strip").inner_text().lower()
    assert page.locator("#walky-input").input_value() == "hola"
    expect(page.locator("#walky-send")).to_be_enabled()


def test_a_dead_connection_keeps_the_draft_and_says_so(karaoke_app):
    harness = _app(karaoke_app)
    harness.expect_blocked(harness.origin + "/msg/send", method="POST")
    page = _open(harness)
    page.locator("#walky-input").fill("borrador largo")
    page.locator("#walky-send").click()

    expect(page.locator("#walky-strip")).to_contain_text("sin conexión")
    assert page.locator("#walky-input").input_value() == "borrador largo"


def test_blank_text_sends_nothing(karaoke_app):
    harness = _app(karaoke_app)
    page = _open(harness)
    page.locator("#walky-input").fill("   ")
    page.locator("#walky-send").click()
    assert _posts(harness, "/msg/send") == []


def test_android_back_closes_the_sheet_without_leaving_the_app(karaoke_app):
    harness = _app(karaoke_app)
    page = _open(harness)
    page.go_back()
    expect(page.locator("#walky-sheet")).not_to_have_class(OPEN)
    assert page.evaluate("document.activeElement.id") == "walky-btn"
    assert page.url.startswith(harness.origin)


# ---------------------------------------------------------------------- S2


def test_the_sheet_reads_msg_pane_never_the_consuming_inbox(karaoke_app):
    harness = _app(karaoke_app, [msg("bm_a")])
    _open(harness)
    pane_gets = _gets(harness, "/msg/pane")
    assert len(pane_gets) == 1
    assert "pane_id=w1%3Ap2" in pane_gets[0].url or "pane_id=w1:p2" in pane_gets[0].url
    assert "limit=50" in pane_gets[0].url
    assert _gets(harness, "/msg/inbox") == []


def test_messages_list_newest_first_with_readable_state_words(karaoke_app):
    rows = [
        msg("old", created=1_000_000.0, state="typed", body="first"),
        msg("new", created=1_000_900.0, state="held", body="third", reason="receiver is working"),
        msg("mid", created=1_000_500.0, state="waiting_in_inbox", body="second",
            reason="never went idle"),
    ]
    harness = _app(karaoke_app, rows)
    page = _open(harness)
    items = page.locator("#walky-list .walky-row")
    expect(items).to_have_count(3)
    assert [r.get_attribute("data-id") for r in items.all()] == ["new", "mid", "old"]
    states = page.locator("#walky-list .walky-state")
    assert [s.inner_text().strip() for s in states.all()] == ["Retenido", "En bandeja", "Entregado"]
    # The reason rides next to the word, not only a colour.
    expect(page.locator('#walky-list .walky-row[data-id="new"]')).to_contain_text("receiver is working")
    expect(page.locator('#walky-list .walky-row[data-id="old"]')).not_to_contain_text("receiver")


def test_the_sheet_speaks_english_when_the_locale_is_english(karaoke_app):
    rows = [operator_msg("op_held", state="held", created=1_000_300.0, body="mine"),
            msg("done", state="typed", created=1_000_000.0)]
    harness = _app(karaoke_app, rows, locale="en")
    page = _open(harness)
    expect(page.locator("#walky-list .walky-row")).to_have_count(2)
    expect(page.locator('#walky-list [data-id="op_held"] .walky-state')).to_have_text("Held")
    expect(page.locator('#walky-list [data-id="done"] .walky-state')).to_have_text("Delivered")
    expect(page.locator('#walky-list [data-id="op_held"] .walky-cancel')).to_have_text("Cancel")
    expect(page.locator('#walky-list [data-id="op_held"] .walky-drop')).to_have_text("Discard")
    expect(page.locator("#walky-send")).to_have_text("Send")
    expect(page.locator("#walky-btn")).to_have_attribute("aria-label", "Messages with the agent: 1 pending")


def test_every_ledger_state_has_a_word(karaoke_app):
    expected = {
        "typed": "Entregado", "queued": "En camino", "held": "Retenido",
        "waiting_in_inbox": "En bandeja", "refused": "Rechazado",
        "uncertain": "Incierto", "canceled": "Cancelado",
    }
    rows = [msg(s, state=s, created=1_000_000.0 + i) for i, s in enumerate(expected)]
    harness = _app(karaoke_app, rows)
    page = _open(harness)
    for state, word in expected.items():
        expect(page.locator(f'#walky-list .walky-row[data-id="{state}"] .walky-state')).to_have_text(word)


def test_hostile_text_is_rendered_inert(karaoke_app):
    hostile_body = '<script>window.__xss = 1</script><img src=x onerror="window.__xss = 2">'
    rows = [msg("evil", body=hostile_body, from_label='<b onmouseover="window.__xss=3">x</b>',
                state="refused", reason='<img src=y onerror="window.__xss=4">')]
    harness = _app(karaoke_app, rows)
    page = _open(harness)
    row = page.locator("#walky-list .walky-row")
    expect(row).to_have_count(1)
    assert page.locator("#walky-list script").count() == 0
    assert page.locator("#walky-list img").count() == 0
    assert page.locator("#walky-list b").count() == 0
    assert hostile_body in row.inner_text()
    page.wait_for_timeout(150)
    assert page.evaluate("window.__xss === undefined")


def test_an_empty_log_and_a_failed_read_are_honest(karaoke_app):
    harness = _app(karaoke_app, [])
    page = _open(harness)
    expect(page.locator("#walky-list")).to_contain_text("Sin mensajes")

    harness2 = _app(karaoke_app, [])
    harness2.respond("/msg/pane", {"detail": "boom"}, query=("pane_id", "limit"), status=500)
    page2 = _open(harness2)
    expect(page2.locator("#walky-list")).to_contain_text("boom")
    expect(page2.locator("#walky-form")).to_be_visible()


# ------------------------------------------------------------------ S3 / S4


def _hold_scenario(karaoke_app):
    rows = [
        operator_msg("op_held", state="held", created=1_000_300.0, body="mine, held",
                     reason="receiver is working"),
        msg("ag_held", state="held", created=1_000_200.0, body="theirs, held"),
        operator_msg("op_queued", state="queued", created=1_000_100.0, body="mine, queued"),
        msg("ag_done", state="typed", created=1_000_000.0, body="done"),
    ]
    return _app(karaoke_app, rows)


def test_buttons_follow_ownership_and_state(karaoke_app):
    harness = _hold_scenario(karaoke_app)
    page = _open(harness)
    expect(page.locator("#walky-list .walky-row")).to_have_count(4)  # the read landed

    def has(mid, cls):
        return page.locator(f'#walky-list .walky-row[data-id="{mid}"] {cls}').count()

    assert (has("op_held", ".walky-cancel"), has("op_held", ".walky-drop")) == (1, 1)
    assert (has("ag_held", ".walky-cancel"), has("ag_held", ".walky-drop")) == (0, 1)
    assert (has("op_queued", ".walky-cancel"), has("op_queued", ".walky-drop")) == (1, 0)
    assert (has("ag_done", ".walky-cancel"), has("ag_done", ".walky-drop")) == (0, 0)


def test_cancel_posts_the_id_and_the_row_becomes_canceled(karaoke_app):
    harness = _hold_scenario(karaoke_app)
    harness.respond(
        "/msg/cancel",
        {"id": "op_held", "state": "canceled", "reason": "", "outcome": "canceled"},
        method="POST")
    page = _open(harness)
    row = page.locator('#walky-list .walky-row[data-id="op_held"]')
    row.locator(".walky-cancel").click()

    expect(row.locator(".walky-state")).to_have_text("Cancelado")
    posts = _posts(harness, "/msg/cancel")
    assert len(posts) == 1 and posts[0].post_data_json == {"id": "op_held"}
    expect(row.locator(".walky-cancel")).to_have_count(0)
    expect(row.locator(".walky-drop")).to_have_count(0)
    # The other rows are untouched.
    expect(page.locator('#walky-list .walky-row[data-id="ag_held"] .walky-state')).to_have_text("Retenido")


def test_drop_posts_pane_and_id_and_the_row_waits_in_the_inbox(karaoke_app):
    harness = _hold_scenario(karaoke_app)
    harness.respond(
        "/msg/drop",
        {"id": "ag_held", "state": "waiting_in_inbox", "reason": "dropped by the operator",
         "outcome": "dropped"},
        method="POST")
    page = _open(harness)
    row = page.locator('#walky-list .walky-row[data-id="ag_held"]')
    row.locator(".walky-drop").click()

    expect(row.locator(".walky-state")).to_have_text("En bandeja")
    posts = _posts(harness, "/msg/drop")
    assert len(posts) == 1 and posts[0].post_data_json == {"pane_id": PANE, "id": "ag_held"}
    expect(row).to_contain_text("dropped by the operator")
    expect(row.locator(".walky-drop")).to_have_count(0)


def test_a_refused_hold_exit_is_shown_without_breaking_the_list(karaoke_app):
    harness = _hold_scenario(karaoke_app)
    harness.respond("/msg/drop", {"detail": "message is not held; nothing to drop"},
                    method="POST", status=422)
    page = _open(harness)
    page.locator('#walky-list .walky-row[data-id="ag_held"] .walky-drop').click()

    expect(page.locator("#toast")).to_contain_text("nothing to drop")
    expect(page.locator("#walky-strip")).to_contain_text("nothing to drop")
    expect(page.locator("#walky-list .walky-row")).to_have_count(4)
    expect(page.locator('#walky-list .walky-row[data-id="ag_held"] .walky-state')).to_have_text("Retenido")
    expect(page.locator('#walky-list .walky-row[data-id="ag_held"] .walky-drop')).to_be_enabled()


def test_a_dead_connection_on_cancel_keeps_the_row(karaoke_app):
    harness = _hold_scenario(karaoke_app)
    harness.expect_blocked(harness.origin + "/msg/cancel", method="POST")
    page = _open(harness)
    page.locator('#walky-list .walky-row[data-id="op_held"] .walky-cancel').click()
    expect(page.locator("#walky-strip")).to_contain_text("sin conexión")
    expect(page.locator('#walky-list .walky-row[data-id="op_held"] .walky-state')).to_have_text("Retenido")


def test_badge_counts_held_plus_queued_and_clears_after_the_exits(karaoke_app):
    harness = _hold_scenario(karaoke_app)
    harness.respond(
        "/msg/drop",
        {"id": "ag_held", "state": "waiting_in_inbox", "reason": "dropped by the operator",
         "outcome": "dropped"}, method="POST")
    harness.respond(
        "/msg/cancel",
        {"id": "op_held", "state": "canceled", "reason": "", "outcome": "canceled"}, method="POST")
    page = harness.page
    expect(page.locator("#walky-badge")).to_be_hidden()
    _open(harness)
    expect(page.locator("#walky-badge")).to_have_text("3")  # op_held, ag_held, op_queued

    page.locator('#walky-list .walky-row[data-id="ag_held"] .walky-drop').click()
    expect(page.locator("#walky-badge")).to_have_text("2")
    page.locator('#walky-list .walky-row[data-id="op_held"] .walky-cancel').click()
    expect(page.locator("#walky-badge")).to_have_text("1")

    harness.respond(
        "/msg/cancel",
        {"id": "op_queued", "state": "canceled", "reason": "", "outcome": "canceled"}, method="POST")
    page.locator('#walky-list .walky-row[data-id="op_queued"] .walky-cancel').click()
    expect(page.locator("#walky-badge")).to_be_hidden()
    assert page.locator("#walky-badge").inner_text().strip() == ""


# ---------------------------------------------------------------------- S5


def test_dead_pane_msg_code_is_gone():
    assert (STATIC / "app.js").read_text(encoding="utf-8").count("pane-msg") == 0
    assert (STATIC / "index.html").read_text(encoding="utf-8").count("pane-msg") == 0


# ---------------------------------------------------------------------- S7


def _rect(page, selector):
    return page.evaluate(
        """sel => { const r = document.querySelector(sel).getBoundingClientRect();
                   return {x: r.x, y: r.y, w: r.width, h: r.height, r: r.right, b: r.bottom}; }""",
        selector)


@pytest.mark.parametrize("viewport", [{"width": 390, "height": 844}, {"width": 1280, "height": 800}],
                         ids=["mobile-390x844", "desktop-1280x800"])
def test_touch_targets_and_geometry(karaoke_app, viewport):
    rows = [
        operator_msg("op_held", state="held", created=1_000_300.0, body="x " * 300),
        msg("ag_held", state="held", created=1_000_200.0, body="y"),
    ]
    harness = _app(karaoke_app, rows, viewport=viewport)
    page = harness.page

    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    btn = _rect(page, "#walky-btn")
    assert btn["w"] >= 43.9 and btn["h"] >= 43.9, btn
    assert btn["r"] <= viewport["width"] + 0.5

    _open(harness)
    page.wait_for_timeout(350)  # the slide-in transition
    for selector in ("#walky-close", "#walky-send", ".walky-cancel", ".walky-drop"):
        rect = _rect(page, selector)
        assert rect["w"] >= 43.9 and rect["h"] >= 43.9, (selector, rect)
        assert 0 <= rect["x"] and rect["r"] <= viewport["width"] + 0.5, (selector, rect)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    sheet = _rect(page, "#walky-sheet")
    assert sheet["w"] <= 560.5
    assert abs((sheet["x"] + sheet["w"] / 2) - viewport["width"] / 2) <= 1.5  # centered
    assert sheet["b"] <= viewport["height"] + 0.5 and sheet["y"] >= -0.5
    if viewport["width"] <= 480:
        assert sheet["h"] >= viewport["height"] - 1  # full height on a phone
        assert sheet["w"] >= viewport["width"] - 1
    # The list is the scroll surface: the composer stays on screen.
    assert _rect(page, "#walky-send")["b"] <= viewport["height"] + 0.5
    assert page.evaluate("""() => { const s = document.getElementById('walky-sheet');
                                    return s.scrollWidth <= s.clientWidth + 1; }""")


def test_a_draft_survives_a_close_and_reopen(karaoke_app):
    harness = _app(karaoke_app)
    page = _open(harness)
    page.locator("#walky-input").fill("a draft")
    page.locator("#walky-close").click()
    _open(harness)
    assert page.locator("#walky-input").input_value() == "a draft"


# ------------------------------------------------- stale answers across panes

PANE_B = "w1:p3"
SESSION_B = "ses_other0000sess"


def _two_panes(karaoke_app):
    """Two live agents; /view answers per pane; the pane-A answers are held.

    ``held`` collects ``(kind, route)`` pairs for the A-side /msg/pane and
    /msg/send requests so a test can release them AFTER switching panes.
    """
    harness = karaoke_app()
    herd = [dict(WORKING_AGENT[0]),
            dict(WORKING_AGENT[0], pane_id=PANE_B, session_id=SESSION_B, focused=False,
                 title="OC | Otro")]
    harness.respond("/herd", herd)
    held = []

    def view(route):
        pane = parse_qs(urlsplit(route.request.url).query).get("pane_id", [PANE])[0]
        session = SESSION if pane == PANE else SESSION_B
        body = _view(session)
        body["status"]["pane_id"] = pane
        route.fulfill(json=body)

    def msg_route(route):
        pane = parse_qs(urlsplit(route.request.url).query).get("pane_id", [None])[0]
        if route.request.method == "GET" and pane == PANE_B:
            return route.fulfill(json={"pane_id": PANE_B, "messages": [
                msg("b_row", to_pane=PANE_B, body="only for B", state="typed")]})
        harness.requests.append(route.request)
        held.append((route.request.method, route))

    harness.page.route(re.compile(r".*/view(\?.*)?$"), view)
    harness.page.route(re.compile(r".*/msg/(pane\?.*|send)$"), msg_route)
    harness.load()
    return harness, held


def _switch_to_b(harness):
    harness.page.locator(f'.conv-row[data-pane="{PANE_B}"]').click()
    expect(harness.page.locator("#pane-picker")).to_contain_text("Otro")


def test_a_late_log_for_the_previous_pane_never_paints_into_the_new_one(karaoke_app):
    harness, held = _two_panes(karaoke_app)
    page = _open(harness)
    page.wait_for_function("() => document.querySelector('#walky-list').textContent.length > 0")
    assert [m for m, _ in held] == ["GET"]  # pane A's read is in flight
    page.keyboard.press("Escape")
    _switch_to_b(harness)

    # A late answer for pane A that, if it were painted, would also count toward B's badge.
    stale = {"pane_id": PANE, "messages": [
        msg("a_late", state="held", to_pane=PANE_B, body="for A, too late")]}
    held[0][1].fulfill(json=stale)
    page.wait_for_timeout(200)
    expect(page.locator("#walky-badge")).to_be_hidden()  # nothing from A leaked into B's badge
    assert "too late" not in page.evaluate("document.getElementById('walky-list').textContent")

    _open(harness)
    expect(page.locator('#walky-list .walky-row[data-id="b_row"]')).to_have_count(1)
    expect(page.locator("#walky-list")).not_to_contain_text("too late")
    expect(page.locator("#walky-badge")).to_be_hidden()


def test_a_late_send_answer_leaves_the_new_panes_composer_alone(karaoke_app):
    harness, held = _two_panes(karaoke_app)
    page = _open(harness)
    page.locator("#walky-input").fill("for A")
    page.locator("#walky-send").click()
    page.wait_for_function("() => document.querySelector('#walky-send').disabled")
    page.keyboard.press("Escape")
    _switch_to_b(harness)

    _open(harness)
    page.locator("#walky-input").fill("draft for B")
    sends = [route for method, route in held if method == "POST"]
    assert len(sends) == 1
    sends[0].fulfill(json={"id": "bm_a", "state": "typed", "reason": ""})
    expect(page.locator("#toast")).to_contain_text("Mensaje entregado")
    assert page.locator("#walky-input").input_value() == "draft for B"
    expect(page.locator("#walky-send")).to_be_enabled()
    expect(page.locator("#walky-strip")).to_be_hidden()
