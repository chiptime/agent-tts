"""P132-19 — the composer's local Held queue (static/hold-queue.js).

While the composer's pane is `working`, «Retener» stages the draft as a
row above the composer with ZERO HTTP requests; each row then offers
«Enviar ahora» (the verified sendComposerReply path: destructive guard,
POST /pane/reply, receipt, one tracker card per pane), «Steer» (the same
path with `steer: true`, honest about a 422) and «Cancelar» (the text
returns to the box). At most 3 rows / 8000 chars per pane, persisted in
`sessionStorage` so a reload restores them.

Oracle parity: collie:web/src/components/composer-held.tsx (rows from
the store, Cancel returns the words to the box, collapse with Show all).
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

PHONE = {"width": 390, "height": 844}
KEY = "herdr:hold-queue:v1:w1:p2"

WORKING_AGENT = {
    "pane_id": "w1:p2",
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | Trabajando",
    "cwd": "/repo",
    "session_id": "ses_test0000session",
    "focused": True,
    "last_turn": None,
}

OTHER_AGENT = dict(WORKING_AGENT, pane_id="w1:p3", agent="claude", title="CL | Otro")

SENT_RECEIPT = {
    "id": "rct-hold00001",
    "pane_id": "w1:p2",
    "outcome": "sent",
    "detail": "sin confirmación aún",
    "text_hint": "",
    "created_at": 1,
    "resolved_at": None,
}


def _view(pane_id, status="working"):
    return {
        "status": {"active": True, "pane_id": pane_id, "agent": "opencode",
                   "agent_status": status},
        "screen": "$ pytest -q",
        "transcript": None,
        "pending": {"detected": False, "kind": None, "excerpt": None},
    }


def _app(karaoke_app, *, herd=None, view=None, reply=None, reply_status=200, viewport=PHONE, two_panes=False):
    harness = karaoke_app()
    if viewport:
        harness.page.set_viewport_size(viewport)
    harness.respond("/herd", herd if herd is not None else [WORKING_AGENT])
    harness.respond("/view", view if view is not None else _view("w1:p2"), query=("pane_id",))
    if two_panes:
        harness.respond("/session/roots", {
            "roots": [], "recents": [], "spaces": [], "harnesses": [],
            "mux": {"name": "herdr", "children": ["herdr"]},
        })
    if reply is not None:
        harness.respond("/pane/reply", reply, method="POST", status=reply_status)
    harness.respond("/pane/receipts", {"receipts": []}, query=("pane_id",))
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    return harness, page


def _posts(harness, suffix):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith(suffix)]


def _bodies(harness):
    return [json.loads(r.post_data) for r in _posts(harness, "/pane/reply")]


def _rows(page):
    return page.locator("#hold-strip .hold-row")


def _type(page, text):
    """Focus the composer (the #sent-bar strip is focus-within) and type."""
    box = page.locator("#pane-reply-input")
    box.click()
    box.fill(text)
    expect(box).to_have_value(text)


def _retain(page, text):
    _type(page, text)
    page.locator("#pane-hold").click()


def _stored(page, pane="w1:p2"):
    return page.evaluate(
        "key => JSON.parse(sessionStorage.getItem('herdr:hold-queue:v1:' + key) || '[]')", pane,
    )


def _box(page, selector):
    return page.locator(selector).bounding_box()


def _select_pane(page, pane):
    page.locator("#pane-picker").click()
    page.locator('.conv-row[data-pane="' + pane + '"]').click()


def _idle_herd():
    return [dict(WORKING_AGENT, agent_status="idle", title="OC | Libre")]


# ---- S1: Retener when working, zero POSTs ---------------------------------


def test_s1_retener_is_offered_only_while_the_pane_is_working(karaoke_app):
    harness, page = _app(karaoke_app, herd=_idle_herd(), view=_view("w1:p2", "idle"))
    _type(page, "borrador")
    expect(page.locator("#pane-hold")).to_be_hidden()
    assert page.evaluate("() => typeof window.HoldQueue.createHoldQueue") == "function"

    harness.respond("/herd", [WORKING_AGENT])
    harness.respond("/view", _view("w1:p2"), query=("pane_id",))
    _select_pane(page, "w1:p2")
    expect(page.locator("#pane-reply")).to_be_visible()
    _type(page, "borrador")
    expect(page.locator("#pane-hold")).to_be_visible()
    assert _box(page, "#pane-hold")["height"] >= 44
    assert _box(page, "#pane-hold")["width"] >= 44


def test_s1_retener_stages_a_row_with_zero_posts_and_clears_the_input(karaoke_app):
    harness, page = _app(karaoke_app)
    expect(page.locator("#hold-strip")).to_be_hidden()
    before = len(harness.requests)

    _retain(page, "corre los tests y avísame")

    expect(page.locator("#hold-strip")).to_be_visible()
    expect(_rows(page)).to_have_count(1)
    expect(page.locator("#hold-strip .hold-text")).to_have_text("corre los tests y avísame")
    expect(page.locator("#pane-reply-input")).to_have_value("")
    # S1: ZERO HTTP POSTs — nothing left the phone.
    assert _posts(harness, "/pane/reply") == []
    assert [r for r in harness.requests[before:] if r.method == "POST"] == []
    assert [i["text"] for i in _stored(page)] == ["corre los tests y avísame"]
    expect(page.locator("#hold-strip")).to_have_attribute("role", "group")
    expect(page.locator("#hold-strip .hold-row")).to_have_attribute("data-id", _stored(page)[0]["id"])
    # The floating 🕘📷⤢ strip is placed at the composer's bottom edge
    # (sent.js): the new row moved that edge, and the strip must have
    # followed — never on top of the textarea (it intercepted the box's
    # tap before the strip announced its paint).
    bar = _box(page, "#sent-bar")
    if bar is not None:
        ta = _box(page, "#pane-reply-input")
        assert bar["y"] >= ta["y"] + ta["height"], ("bar overlaps the box", bar, ta)


def test_s1_the_guard_runs_on_retain_fail_closed(karaoke_app):
    """A destructive draft needs the deliberate second tap BEFORE it is held:
    a cancelled card stages nothing and the draft stays in the box."""
    harness, page = _app(karaoke_app)
    _type(page, "rm -rf /tmp/build")
    page.locator("#pane-hold").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    assert _posts(harness, "/pane/reply") == []

    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    expect(page.locator("#hold-strip")).to_be_hidden()
    expect(page.locator("#pane-reply-input")).to_have_value("rm -rf /tmp/build")
    # The card held the focus: the 🕘📷⤢ strip (focus-within) is back once
    # the operator touches the box again — the real flow.
    page.locator("#pane-reply-input").click()
    page.locator("#pane-hold").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    page.locator("#confirm-card .cf-send").click()
    expect(_rows(page)).to_have_count(1)
    expect(page.locator("#pane-reply-input")).to_have_value("")
    assert _posts(harness, "/pane/reply") == [], "holding is still not sending"


def test_s1_two_rows_collapse_to_the_top_row_with_a_44px_toggle_at_390(karaoke_app):
    harness, page = _app(karaoke_app)
    _retain(page, "primero")
    _retain(page, "segundo")
    expect(_rows(page)).to_have_count(1)
    expect(page.locator("#hold-strip .hold-text")).to_have_text("primero")
    toggle = page.locator("#hold-strip .hold-toggle")
    expect(toggle).to_be_visible()
    expect(toggle).to_have_text("Ver todas (2)")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    box = _box(page, "#hold-strip .hold-toggle")
    assert box["height"] >= 44, box
    assert box["width"] >= 44, box

    # Every action is a >=44px target inside the 390px viewport.
    for cls in (".hold-send", ".hold-steer", ".hold-cancel"):
        rect = _box(page, "#hold-strip .hold-row " + cls)
        assert rect["height"] >= 44, (cls, rect)
        assert rect["width"] >= 44, (cls, rect)
        assert rect["x"] >= 0 and rect["x"] + rect["width"] <= 390, (cls, rect)

    toggle.click()
    expect(_rows(page)).to_have_count(2)
    expect(toggle).to_have_text("Ver menos")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    toggle.click()
    expect(_rows(page)).to_have_count(1)


def test_s1_a_long_row_is_clamped_to_three_lines_and_is_never_markup(karaoke_app):
    harness, page = _app(karaoke_app)
    hostile = "<img src=x onerror=alert(1)>\n" + "línea larga " * 40
    _retain(page, hostile)
    text = page.locator("#hold-strip .hold-text")
    expect(text).to_contain_text("<img src=x onerror=alert(1)>")
    assert page.locator("#hold-strip img, #hold-strip script").count() == 0
    clamp = text.evaluate(
        "el => ({clamp: getComputedStyle(el).webkitLineClamp,"
        " overflow: getComputedStyle(el).overflow, hidden: el.scrollHeight > el.clientHeight + 1 })"
    )
    assert clamp["clamp"] == "3", clamp
    assert clamp["overflow"] == "hidden", clamp
    assert clamp["hidden"], "the text is actually clamped"
    assert _posts(harness, "/pane/reply") == []


def test_s1_wide_viewport_keeps_the_targets_and_the_collapse_rule(karaoke_app):
    harness, page = _app(karaoke_app, viewport={"width": 1280, "height": 800})
    _retain(page, "uno")
    _retain(page, "dos")
    expect(_rows(page)).to_have_count(1)
    assert _box(page, "#hold-strip .hold-toggle")["height"] >= 44
    page.locator("#hold-strip .hold-toggle").click()
    expect(_rows(page)).to_have_count(2)


# ---- S2: Enviar ahora through the verified path --------------------------


def test_s2_send_now_goes_through_the_guard_and_yields_one_receipt_and_one_card(karaoke_app):
    harness, page = _app(
        karaoke_app,
        reply={"ok": True, "pane_id": "w1:p2", "receipt": dict(SENT_RECEIPT, id="rct-hold00001")},
    )
    _retain(page, "corre los tests")
    # A draft typed AFTER the hold: the held send must not touch it.
    _type(page, "borrador nuevo")
    page.locator("#hold-strip .hold-send").click()

    expect(page.locator("#pane-receipt")).to_be_visible()
    expect(page.locator("#pane-track")).to_have_count(1)
    expect(page.locator("#pane-track")).to_be_visible()
    bodies = _bodies(harness)
    assert len(bodies) == 1
    # Receipts.replyPayload adds `steer` only when true: the wire shape of
    # an ordinary send, byte for byte.
    assert bodies[0] == {"pane_id": "w1:p2", "text": "corre los tests"}
    expect(page.locator("#pane-reply-input")).to_have_value("borrador nuevo")
    expect(_rows(page)).to_have_count(0)
    expect(page.locator("#hold-strip")).to_be_hidden()
    assert _stored(page) == []


def test_s2_send_now_runs_the_destructive_guard_on_the_final_text(karaoke_app):
    harness, page = _app(
        karaoke_app,
        reply={"ok": True, "pane_id": "w1:p2", "receipt": SENT_RECEIPT},
    )
    # Hold it (the card confirms the hold)…
    _type(page, "git push --force origin main")
    page.locator("#pane-hold").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    page.locator("#confirm-card .cf-send").click()
    expect(_rows(page)).to_have_count(1)
    # …and deliver it: the guard asks AGAIN (fail-closed, twice).
    page.locator("#hold-strip .hold-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    page.wait_for_timeout(250)
    assert _bodies(harness) == []
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    expect(_rows(page)).to_have_count(1), "a cancelled card keeps the item"
    page.locator("#hold-strip .hold-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    page.locator("#confirm-card .cf-send").click()
    expect(page.locator("#pane-receipt")).to_be_visible()
    bodies = _bodies(harness)
    assert [b["text"] for b in bodies] == ["git push --force origin main"]
    expect(_rows(page)).to_have_count(0)


def test_s2_a_failed_post_keeps_the_row_and_says_so(karaoke_app):
    harness, page = _app(
        karaoke_app,
        reply={"detail": "agent_blocked"}, reply_status=409,
    )
    _retain(page, "corre los tests")
    page.locator("#hold-strip .hold-send").click()
    expect(page.locator("#toast")).to_contain_text("sigue retenido")
    expect(_rows(page)).to_have_count(1)
    assert [i["text"] for i in _stored(page)] == ["corre los tests"]
    assert len(_bodies(harness)) == 1
    # The server came back: the same row goes out.
    harness.respond("/pane/reply", {"ok": True, "pane_id": "w1:p2", "receipt": SENT_RECEIPT}, method="POST")
    page.locator("#hold-strip .hold-send").click()
    expect(page.locator("#pane-receipt")).to_be_visible()
    expect(_rows(page)).to_have_count(0)


# ---- S3: Steer ---------------------------------------------------------------


def test_s3_steer_sends_steer_true_and_respects_a_422(karaoke_app):
    harness, page = _app(
        karaoke_app,
        reply={"detail": "este harness no admite steer"}, reply_status=422,
    )
    _retain(page, "mira también los tests")
    page.locator("#hold-strip .hold-steer").click()
    expect(page.locator("#toast")).to_contain_text("Steer")
    expect(page.locator("#toast")).to_contain_text("sigue retenido")
    bodies = _bodies(harness)
    assert len(bodies) == 1
    assert bodies[0] == {"pane_id": "w1:p2", "text": "mira también los tests", "steer": True}
    expect(_rows(page)).to_have_count(1), "S3: the 422 keeps the item"
    assert [i["text"] for i in _stored(page)] == ["mira también los tests"]
    expect(page.locator("#pane-track")).to_be_hidden(), "nothing is in flight to track"

    # A steerable harness takes it: the row leaves, one tracker card starts.
    harness.respond("/pane/reply", {"ok": True, "pane_id": "w1:p2", "receipt": SENT_RECEIPT}, method="POST")
    page.locator("#hold-strip .hold-steer").click()
    expect(page.locator("#pane-track")).to_be_visible()
    expect(_rows(page)).to_have_count(0)
    assert [b["steer"] for b in _bodies(harness)] == [True, True]


# ---- S4: Cancelar ------------------------------------------------------------


def test_s4_cancel_returns_the_text_to_an_empty_input(karaoke_app):
    harness, page = _app(karaoke_app)
    _retain(page, "vuelve al cuadro")
    page.locator("#pane-reply-input").click()
    page.locator("#hold-strip .hold-cancel").click()
    expect(page.locator("#pane-reply-input")).to_have_value("vuelve al cuadro")
    expect(_rows(page)).to_have_count(0)
    expect(page.locator("#hold-strip")).to_be_hidden()
    assert _posts(harness, "/pane/reply") == []


def test_s4_cancel_appends_after_an_existing_draft_and_grows_the_box(karaoke_app):
    harness, page = _app(karaoke_app)
    _retain(page, "y también esto\ncon dos líneas")
    _type(page, "lo que estaba escribiendo")
    one_line = _box(page, "#pane-reply-input")["height"]
    page.locator("#hold-strip .hold-cancel").click()
    expect(page.locator("#pane-reply-input")).to_have_value(
        "lo que estaba escribiendo\n\ny también esto\ncon dos líneas"
    )
    grown = _box(page, "#pane-reply-input")["height"]
    assert grown > one_line, (one_line, grown)
    expect(_rows(page)).to_have_count(0)


# ---- S5: limits --------------------------------------------------------------


def test_s5_the_fourth_item_is_refused_with_a_message(karaoke_app):
    harness, page = _app(karaoke_app)
    for text in ("uno", "dos", "tres"):
        _retain(page, text)
    expect(page.locator("#hold-strip .hold-toggle")).to_have_text("Ver todas (3)")
    _retain(page, "cuatro")
    expect(page.locator("#toast")).to_contain_text("3")
    expect(page.locator("#pane-reply-input")).to_have_value("cuatro"), "nothing dropped silently"
    assert [i["text"] for i in _stored(page)] == ["uno", "dos", "tres"]
    assert _posts(harness, "/pane/reply") == []


def test_s5_an_item_over_8000_chars_is_refused_with_a_message(karaoke_app):
    harness, page = _app(karaoke_app)
    long_text = "x" * 8001
    _retain(page, long_text)
    expect(page.locator("#toast")).to_contain_text("8000")
    expect(page.locator("#pane-reply-input")).to_have_value(long_text)
    expect(page.locator("#hold-strip")).to_be_hidden()
    assert _stored(page) == []
    # 8000 exactly is held.
    _retain(page, "y" * 8000)
    expect(_rows(page)).to_have_count(1)
    assert _stored(page)[0]["text"] == "y" * 8000


# ---- S6: persistence ---------------------------------------------------------


def test_s6_a_reload_restores_the_rows_from_session_storage(karaoke_app):
    harness, page = _app(karaoke_app)
    _retain(page, "primero")
    _retain(page, "segundo")
    assert len(_stored(page)) == 2

    page.reload()
    expect(page.locator("#pane-reply")).to_be_visible()
    expect(page.locator("#hold-strip")).to_be_visible()
    expect(_rows(page)).to_have_count(1)
    expect(page.locator("#hold-strip .hold-text")).to_have_text("primero")
    expect(page.locator("#hold-strip .hold-toggle")).to_have_text("Ver todas (2)")
    page.locator("#hold-strip .hold-toggle").click()
    expect(_rows(page)).to_have_count(2)
    assert _posts(harness, "/pane/reply") == []


def test_s6_each_pane_shows_its_own_queue(karaoke_app):
    harness, page = _app(karaoke_app, herd=[WORKING_AGENT, OTHER_AGENT], two_panes=True)
    _retain(page, "de p2")
    expect(_rows(page)).to_have_count(1)

    harness.respond("/view", _view("w1:p3"), query=("pane_id",))
    _select_pane(page, "w1:p3")
    expect(page.locator("#hold-strip")).to_be_hidden()
    assert _stored(page, "w1:p3") == []

    _retain(page, "de p3")
    expect(page.locator("#hold-strip .hold-text")).to_have_text("de p3")

    harness.respond("/view", _view("w1:p2"), query=("pane_id",))
    _select_pane(page, "w1:p2")
    expect(page.locator("#hold-strip .hold-text")).to_have_text("de p2")
    assert [i["text"] for i in _stored(page, "w1:p2")] == ["de p2"]
    assert [i["text"] for i in _stored(page, "w1:p3")] == ["de p3"]


def test_s6_zero_boot_fetches_and_the_module_is_cached_by_the_shell(karaoke_app):
    harness, page = _app(karaoke_app)
    before = len(harness.requests)
    _retain(page, "uno")
    assert [r for r in harness.requests[before:] if r.method != "GET"] == []
    # The page loaded the module from the served shell.
    assert any(r.url.endswith("/hold-queue.js") for r in harness.requests)
