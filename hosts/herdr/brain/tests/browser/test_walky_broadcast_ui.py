"""WalkyUI Broadcast sheet (P132-05): S1..S5 in real Chromium.

Every request is mocked per test (tests/browser/conftest.py stays
fail-closed with zero global /msg/* routes). Nothing is fetched at boot.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

OPEN = re.compile(r"\bopen\b")
PANE = "w1:p2"
SESSION = "ses_bcast0000session"

WORKING_AGENT = [
    {
        "pane_id": PANE,
        "agent": "opencode",
        "agent_status": "working",
        "title": "OC | Broadcast test",
        "cwd": "/repo",
        "session_id": SESSION,
        "focused": True,
        "last_turn": None,
    }
]


def _view():
    return {
        "status": {
            "active": True,
            "pane_id": PANE,
            "agent": "opencode",
            "agent_status": "working",
            "session_id": SESSION,
        },
        "screen": "$ pytest -q",
        "transcript": None,
        "pending": {"detected": False, "kind": None, "excerpt": None},
    }


def _who_row(address, pane_id="w1:p1", harness="claude", status="working", label="agent", you=False):
    return {
        "address": address,
        "pane_id": pane_id,
        "harness": harness,
        "status": status,
        "label": label,
        "you": you,
    }


THREE_ON_TWO = [
    _who_row("w1:p1#s1", pane_id="w1:p1", label="local-1"),
    _who_row("peer1/w2:p1#s2", pane_id="w2:p1", label="peer1-1"),
    _who_row("peer1/w2:p2#s3", pane_id="w2:p2", label="peer1-2"),
]


def _app(karaoke_app, who_rows=THREE_ON_TWO, *, viewport=None, locale="es"):
    harness = karaoke_app()
    if locale:
        harness.page.add_init_script(f"localStorage.setItem('brain:locale:v1', '{locale}')")
    if viewport:
        harness.page.set_viewport_size(viewport)
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", _view(), query=("pane_id",))
    harness.respond("/msg/pane", {"pane_id": PANE, "messages": []}, query=("pane_id", "limit"))
    if who_rows is not None:
        harness.respond("/msg/who", {"rows": list(who_rows)})
    harness.load()
    return harness


def _posts(harness, suffix):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith(suffix)]


def _gets(harness, prefix):
    return [r for r in harness.requests if r.method == "GET" and prefix in r.url]


def _open_walky(harness):
    harness.page.locator("#walky-btn").click()
    expect(harness.page.locator("#walky-sheet")).to_have_class(OPEN)
    return harness.page


def _open_broadcast(harness):
    page = _open_walky(harness)
    page.locator("#walky-bcast-open").click()
    expect(page.locator("#walky-broadcast")).to_have_class(OPEN)
    return page


def _rect(page, selector):
    return page.evaluate(
        """sel => { const r = document.querySelector(sel).getBoundingClientRect();
                   return {x: r.x, y: r.y, w: r.width, h: r.height, r: r.right, b: r.bottom}; }""",
        selector,
    )


# ---------------------------------------------------------------- S1 & S4


def test_boot_makes_zero_msg_requests(karaoke_app):
    harness = _app(karaoke_app)
    expect(harness.page.locator("#walky-btn")).to_be_visible()
    assert _gets(harness, "/msg/") == []


def test_s1_s4_confirm_exact_count_back_focus_and_single_post(karaoke_app):
    harness = _app(karaoke_app, THREE_ON_TWO, locale="es")
    harness.respond(
        "/msg/broadcast",
        {
            "target": "all",
            "targets": 3,
            "sent": 3,
            "delivered": 2,
            "held": 1,
            "refused": 0,
            "unreachable": [],
            "receipts": [
                {"address": "w1:p1#s1", "id": "bm_1", "state": "typed", "reason": ""},
                {"address": "peer1/w2:p1#s2", "id": "bm_2", "state": "typed", "reason": "", "host": "peer1"},
                {"address": "peer1/w2:p2#s3", "id": "bm_3", "state": "held", "reason": "working", "host": "peer1"},
            ],
        },
        method="POST",
    )
    page = _open_broadcast(harness)

    expect(page.locator("#walky-bcast-next")).to_have_text("Enviar")
    expect(page.locator("#walky-bcast-next")).to_be_disabled()
    expect(page.locator("#walky-bcast-scope")).to_contain_text("3 agentes en 2 máquinas")

    page.locator("#walky-bcast-input").fill("Paren todo")
    expect(page.locator("#walky-bcast-counter")).to_have_text("10 / 4000")
    expect(page.locator("#walky-bcast-next")).to_be_enabled()

    # Tapping Enviar in compose opens confirm step WITHOUT posting
    page.locator("#walky-bcast-next").click()
    assert _posts(harness, "/msg/broadcast") == []
    expect(page.locator("#walky-bcast-confirm")).to_be_visible()
    expect(page.locator("#walky-bcast-question")).to_have_text("¿Enviar a 3 agentes en 2 máquinas?")

    # S4: initial focus is on Back ("Atrás")
    assert page.evaluate("document.activeElement.id") == "walky-bcast-back"
    expect(page.locator("#walky-bcast-back")).to_have_text("Atrás")

    # Pressing Enter on focused Back cancels with zero POST and preserves draft
    page.keyboard.press("Enter")
    assert _posts(harness, "/msg/broadcast") == []
    expect(page.locator("#walky-bcast-compose")).to_be_visible()
    expect(page.locator("#walky-bcast-input")).to_have_value("Paren todo")

    # Re-enter confirm and switch target to peer1 (2 agents on 1 machine)
    page.locator("#walky-bcast-target").select_option("peer1")
    expect(page.locator("#walky-bcast-scope")).to_contain_text("2 agentes en 1 máquina")
    page.locator("#walky-bcast-next").click()
    expect(page.locator("#walky-bcast-question")).to_have_text("¿Enviar a 2 agentes en 1 máquina?")
    assert page.evaluate("document.activeElement.id") == "walky-bcast-back"

    # Switch back to all and confirm once
    page.locator("#walky-bcast-back").click()
    page.locator("#walky-bcast-target").select_option("all")
    page.locator("#walky-bcast-next").click()
    page.locator("#walky-bcast-send").click()

    expect(page.locator("#walky-bcast-receipts")).to_be_visible()
    posts = _posts(harness, "/msg/broadcast")
    assert len(posts) == 1
    assert posts[0].post_data_json == {"body": "Paren todo", "target": "all"}


# ---------------------------------------------------------------- S2


def test_s2_scope_line_always_present_and_button_never_shifts(karaoke_app):
    harness = karaoke_app()
    harness.page.add_init_script("localStorage.setItem('brain:locale:v1', 'es')")
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", _view(), query=("pane_id",))
    harness.respond("/msg/pane", {"pane_id": PANE, "messages": []}, query=("pane_id", "limit"))

    held_who = []

    def who_route(route):
        harness.requests.append(route.request)
        held_who.append(route)

    harness.page.route(re.compile(r".*/msg/who(\?.*)?$"), who_route)
    harness.load()

    page = _open_broadcast(harness)
    page.wait_for_timeout(350)  # wait for slide-in transition

    # Scope line visible with reserved height even BEFORE /msg/who resolves
    scope_loading = _rect(page, "#walky-bcast-scope")
    btn_loading = _rect(page, "#walky-bcast-next")
    assert scope_loading["h"] >= 40, scope_loading

    # Resolve /msg/who with 3 agents on 2 machines + 1 unreachable host
    rows = THREE_ON_TWO + [_who_row("-", pane_id="-", status="unreachable", label="[peer2] unreachable")]
    held_who[0].fulfill(json={"rows": rows})
    expect(page.locator("#walky-bcast-scope")).to_contain_text("3 agentes en 2 máquinas")
    scope_loaded = _rect(page, "#walky-bcast-scope")
    btn_loaded = _rect(page, "#walky-bcast-next")

    assert abs(scope_loaded["h"] - scope_loading["h"]) <= 0.5, (scope_loading, scope_loaded)
    assert abs(btn_loaded["y"] - btn_loading["y"]) <= 0.5, (btn_loading, btn_loaded)

    # Switch target to peer1: primary button y-position must NOT move
    page.locator("#walky-bcast-target").select_option("peer1")
    expect(page.locator("#walky-bcast-scope")).to_contain_text("2 agentes en 1 máquina")
    btn_peer = _rect(page, "#walky-bcast-next")
    assert abs(btn_peer["y"] - btn_loading["y"]) <= 0.5, (btn_loading, btn_peer)


# ---------------------------------------------------------------- S3


def test_s3_receipts_and_unreachable_use_textcontent_only(karaoke_app):
    harness = _app(karaoke_app, THREE_ON_TWO, locale="es")
    xss_addr = '<img src=x onerror="window.__xss=1">'
    xss_reason = '<script>window.__xss=2</script>'
    xss_host = '<b onmouseover="window.__xss=3">peer-evil</b>'
    harness.respond(
        "/msg/broadcast",
        {
            "target": "all",
            "targets": 2,
            "sent": 1,
            "delivered": 1,
            "held": 0,
            "refused": 1,
            "unreachable": [xss_host],
            "receipts": [
                {"address": "w1:p1#s1", "id": "bm_1", "state": "typed", "reason": ""},
                {"address": xss_addr, "id": None, "state": "refused", "reason": xss_reason, "host": xss_host},
            ],
        },
        method="POST",
    )
    page = _open_broadcast(harness)
    page.locator("#walky-bcast-input").fill("hola")
    page.locator("#walky-bcast-next").click()
    page.locator("#walky-bcast-send").click()

    expect(page.locator("#walky-bcast-receipts")).to_be_visible()
    expect(page.locator("#walky-bcast-receipts")).to_contain_text("Entregado")
    expect(page.locator("#walky-bcast-receipts")).to_contain_text("Rechazado")
    expect(page.locator("#walky-bcast-receipts")).to_contain_text(xss_addr)
    expect(page.locator("#walky-bcast-receipts")).to_contain_text(xss_reason)
    expect(page.locator("#walky-bcast-receipts")).to_contain_text(xss_host)
    assert page.evaluate("() => window.__xss || 0") == 0
    assert page.locator("#walky-bcast-receipts img, #walky-bcast-receipts script, #walky-bcast-receipts b").count() == 0


# ---------------------------------------------------------------- S5


def test_s5_offline_and_http_errors_preserve_draft(karaoke_app):
    harness = _app(karaoke_app, THREE_ON_TWO, locale="es")
    harness.expect_blocked(harness.origin + "/msg/broadcast", method="POST")
    page = _open_broadcast(harness)
    page.locator("#walky-bcast-input").fill("no perder este texto")
    page.locator("#walky-bcast-next").click()
    page.locator("#walky-bcast-send").click()

    expect(page.locator("#walky-bcast-compose")).to_be_visible()
    expect(page.locator("#walky-bcast-error")).to_contain_text("sin conexión")
    expect(page.locator("#walky-bcast-input")).to_have_value("no perder este texto")

    # Now mock HTTP 422
    harness.page.unroute(harness.origin + "/msg/broadcast")
    harness.respond(
        "/msg/broadcast",
        {"detail": "unknown broadcast target; nothing was sent"},
        method="POST",
        status=422,
    )
    page.locator("#walky-bcast-next").click()
    page.locator("#walky-bcast-send").click()
    expect(page.locator("#walky-bcast-compose")).to_be_visible()
    expect(page.locator("#walky-bcast-error")).to_contain_text("unknown broadcast target")
    expect(page.locator("#walky-bcast-input")).to_have_value("no perder este texto")


def test_escape_closes_broadcast_without_closing_walky_sheet(karaoke_app):
    harness = _app(karaoke_app, THREE_ON_TWO, locale="es")
    page = _open_broadcast(harness)
    page.keyboard.press("Escape")
    expect(page.locator("#walky-broadcast")).not_to_have_class(OPEN)
    expect(page.locator("#walky-sheet")).to_have_class(OPEN)
    assert page.evaluate("document.activeElement.id") == "walky-bcast-open"


def test_stale_who_response_discarded_after_close_and_reopen(karaoke_app):
    harness = karaoke_app()
    harness.page.add_init_script("localStorage.setItem('brain:locale:v1', 'es')")
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", _view(), query=("pane_id",))
    harness.respond("/msg/pane", {"pane_id": PANE, "messages": []}, query=("pane_id", "limit"))

    held = []

    def who_route(route):
        harness.requests.append(route.request)
        held.append(route)

    harness.page.route(re.compile(r".*/msg/who(\?.*)?$"), who_route)
    harness.load()

    page = _open_broadcast(harness)
    page.wait_for_function("() => true")
    assert len(held) == 1
    page.locator("#walky-bcast-close").click()
    expect(page.locator("#walky-broadcast")).not_to_have_class(OPEN)

    page.locator("#walky-bcast-open").click()
    expect(page.locator("#walky-broadcast")).to_have_class(OPEN)
    assert len(held) == 2

    # Fulfill second (fresh) request with 1 local agent
    held[1].fulfill(json={"rows": [_who_row("w1:p1#s1")]})
    expect(page.locator("#walky-bcast-scope")).to_contain_text("1 agente en 1 máquina")

    # Fulfill first (stale) request with 3 agents on 2 machines: must be discarded
    held[0].fulfill(json={"rows": THREE_ON_TWO})
    page.wait_for_timeout(150)
    expect(page.locator("#walky-bcast-scope")).to_contain_text("1 agente en 1 máquina")


def test_double_submit_guard_issues_only_one_post(karaoke_app):
    harness = _app(karaoke_app, THREE_ON_TWO, locale="es")
    held = []

    def bcast_route(route):
        harness.requests.append(route.request)
        held.append(route)

    harness.page.route(re.compile(r".*/msg/broadcast$"), bcast_route)
    page = _open_broadcast(harness)
    page.locator("#walky-bcast-input").fill("una sola vez")
    page.locator("#walky-bcast-next").click()
    page.locator("#walky-bcast-send").click()
    expect(page.locator("#walky-bcast-send")).to_be_disabled()
    page.locator("#walky-bcast-send").click(force=True)
    assert len(held) == 1
    held[0].fulfill(json={
        "target": "all", "targets": 3, "sent": 3, "delivered": 3,
        "held": 0, "refused": 0, "unreachable": [], "receipts": [],
    })
    expect(page.locator("#walky-bcast-receipts")).to_be_visible()


@pytest.mark.parametrize(
    "viewport",
    [{"width": 390, "height": 844}, {"width": 1280, "height": 800}],
    ids=["mobile-390x844", "desktop-1280x800"],
)
def test_s5_touch_targets_and_no_overflow(karaoke_app, viewport):
    harness = _app(karaoke_app, THREE_ON_TWO, viewport=viewport, locale="es")
    page = _open_walky(harness)
    page.wait_for_timeout(350)
    open_btn = _rect(page, "#walky-bcast-open")
    assert open_btn["w"] >= 43.9 and open_btn["h"] >= 43.9, open_btn

    page.locator("#walky-bcast-open").click()
    expect(page.locator("#walky-broadcast")).to_have_class(OPEN)
    page.wait_for_timeout(350)

    for selector in ("#walky-bcast-close", "#walky-bcast-target", "#walky-bcast-next"):
        rect = _rect(page, selector)
        assert rect["w"] >= 43.9 and rect["h"] >= 43.9, (selector, rect)
        assert 0 <= rect["x"] and rect["r"] <= viewport["width"] + 0.5, (selector, rect)

    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert page.evaluate(
        "() => { const s = document.getElementById('walky-broadcast'); return s.scrollWidth <= s.clientWidth + 1; }"
    )

    page.locator("#walky-bcast-input").fill("check targets")
    page.locator("#walky-bcast-next").click()
    for selector in ("#walky-bcast-back", "#walky-bcast-send"):
        rect = _rect(page, selector)
        assert rect["w"] >= 43.9 and rect["h"] >= 43.9, (selector, rect)
        assert 0 <= rect["x"] and rect["r"] <= viewport["width"] + 0.5, (selector, rect)
