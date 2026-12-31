"""P132-58: the pair-request / pair-approve 1-of-3 challenge in the PWA.

The asker (an unpaired device) asks a paired device to let it in; the
approver must tap the code the asker's screen shows among three choices
(P132-57 backend, Collie ADR 0139). Everything here runs in real
Chromium at 390x844 against the route-only harness: the DOM, the
stylesheets and pairing.js are the served bytes, only the brain is
doubled.

The shared harness serves the shell for the boot params it knows
(v/gate/pane_id/h) and its conftest is outside this milestone's edit
surface, so ``_shell_with_r`` layers a PAGE route for the ``?r=``
navigation: page routes run before the context route and
``fallback()`` hands everything else back to the harness unchanged.
Every undeclared request still fails the test (``blocked_requests``).
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.browser.pwa_static import STATIC

PUBLIC_ID = "pub-1234567890abcdef"
POLL_SECRET = "sec-polL-456"
TOKEN_KEY = "herdr_brain_device_token"
APPROVE_PATH = f"/pair/approve/{PUBLIC_ID}"
REQUEST_PATH = f"/pair/request/{PUBLIC_ID}"
VIEWPORT = {"width": 390, "height": 844}

# The real code rides the middle slot; the other two are decoys.
CHOICES = ["ZZ99QQ", "AB23CD", "KK11MM"]

# The exact POST /pair/request answer the P132-57 store returns.
REQUEST_ANSWER = {
    "public_id": PUBLIC_ID, "poll_secret": POLL_SECRET, "code": "AB23CD",
    "expires_in_s": 120, "network_class": "lan", "caution": False,
    "asker": "Chrome on Linux",
}

PAIRED_DEVICES = {
    "enforced": True, "current": "móvil",
    "devices": [{"label": "móvil", "createdAt": 1, "lastSeenAt": 2, "current": True}],
}


def approve_view(**overrides):
    """The exact GET /pair/approve/{id} view (get_approve_view)."""
    view = {
        "asker": "Chrome on Android", "network_class": "internet", "caution": True,
        "claim": "tailnet", "expires_in_s": 119, "choices": list(CHOICES),
        "status": "pending",
    }
    view.update(overrides)
    return view


def _shell_with_r(harness):
    shell = (STATIC / "index.html").read_bytes()

    def serve(route):
        parsed = urlsplit(route.request.url)
        if route.request.method == "GET" and parsed.path == "/" and "r" in parse_qs(parsed.query):
            return route.fulfill(
                body=shell,
                content_type="text/html",
                headers=harness.static_headers.get("/"),
            )
        route.fallback()

    # Only the `/?...` document navigation is intercepted; assets keep
    # riding the harness route untouched.
    harness.page.route(lambda url: url.startswith(harness.origin + "/?"), serve)


def _load_r(karaoke_app, *, paired, view=None, view_status=200):
    """Open the PWA on /?r=<id> at the phone viewport."""
    harness = karaoke_app()
    page = harness.page
    page.set_viewport_size(VIEWPORT)
    if paired:
        harness.context.add_init_script(f"localStorage.setItem('{TOKEN_KEY}', 'tok-1')")
        harness.respond("/devices", PAIRED_DEVICES)
    if view is not None:
        harness.respond(APPROVE_PATH, view, status=view_status)
    _shell_with_r(harness)
    page.goto(harness.origin + "/?r=" + PUBLIC_ID, wait_until="load")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/devices')")
    return harness, page


def _sent(harness, method, path):
    return [r for r in harness.requests if r.method == method and urlsplit(r.url).path == path]


def _query(page):
    return parse_qs(urlsplit(page.url).query)


def _choice(page, code):
    return page.locator(".pair-approve-choice", has_text=code)


def _assert_zero_approval_controls(page):
    assert page.locator(".pair-approve-choice").count() == 0
    assert page.locator(".pair-approve-label").count() == 0
    assert page.locator(".pair-approve-deny").count() == 0


# ---- S1: an unpaired device can approve nothing ----

def test_s1_unpaired_device_shows_not_paired_and_zero_controls(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=False)
    expect(page.locator("#settings-sheet")).to_have_class("open")
    hint = page.locator(".pair-hint-approve")
    expect(hint).to_be_visible()
    assert "No emparejado" in hint.text_content()
    _assert_zero_approval_controls(page)
    # The server would refuse the read: it is never attempted.
    assert _sent(harness, "GET", APPROVE_PATH) == []
    assert _sent(harness, "POST", APPROVE_PATH) == []
    # Nothing was answered, so the link stays for a reload after pairing.
    assert _query(page) == {"r": [PUBLIC_ID]}


# ---- S2 / S7: the approver's challenge ----

def test_s2_paired_device_fetches_the_view_with_the_bearer_and_renders_the_challenge(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=True, view=approve_view())
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    assert [b.text_content() for b in page.locator(".pair-approve-choice").all()] == CHOICES

    # Asker family, network class line, front-door claim word.
    assert page.locator(".pair-approve-asker").text_content() == "Chrome on Android"
    assert "internet" in page.locator(".pair-approve-route").text_content()
    assert "tailnet" in page.locator(".pair-approve-claim").text_content()

    # Countdown carries role="timer"; name input is 48-bound with a
    # sensible default (the asker family).
    assert page.locator(".pair-approve [role='timer']").count() == 1
    label = page.locator(".pair-approve-label")
    assert label.get_attribute("maxlength") == "48"
    assert label.input_value() == "Chrome on Android"
    assert page.locator(".pair-approve-deny").text_content() == "No es mi dispositivo"

    # On-demand read with the device bearer; never a query secret.
    reads = _sent(harness, "GET", APPROVE_PATH)
    assert len(reads) == 1
    assert reads[0].headers["authorization"] == "Bearer tok-1"
    assert urlsplit(reads[0].url).query == ""


def test_s7_caution_banner_rides_caution_true_and_is_absent_otherwise(karaoke_app):
    cautious, page = _load_r(
        karaoke_app, paired=True, view=approve_view(caution=True, network_class="internet"),
    )
    banner = page.locator(".pair-approve-caution")
    expect(banner).to_be_visible()
    assert banner.get_attribute("role") == "alert"
    assert "fuera de tu propia red" in banner.text_content()
    # The banner renders ABOVE the codes: it is read before a tap.
    banner_y = banner.bounding_box()["y"]
    choices_y = page.locator(".pair-approve-choice").first.bounding_box()["y"]
    assert banner_y < choices_y

    calm, page = _load_r(
        karaoke_app, paired=True, view=approve_view(caution=False, network_class="lan"),
    )
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    assert page.locator(".pair-approve-caution").count() == 0


def test_s2_without_r_the_boot_never_touches_pair_approve(karaoke_app):
    harness = karaoke_app()
    harness.context.add_init_script(f"localStorage.setItem('{TOKEN_KEY}', 'tok-1')")
    harness.respond("/devices", PAIRED_DEVICES)
    page = harness.load().page
    expect(page.locator(".pair-status")).to_have_text("📱 Emparejado como «móvil»")
    page.wait_for_timeout(300)
    assert _sent(harness, "GET", APPROVE_PATH) == []
    assert page.locator(".pair-approve").count() == 0
    assert "open" not in (page.locator("#settings-sheet").get_attribute("class") or "")
    assert page.locator(".pair-ask-start").count() == 0  # a paired device never asks


# ---- S8: tap targets at 390x844 ----

def test_s8_choice_and_deny_buttons_are_at_least_56px_at_390x844(karaoke_app):
    _, page = _load_r(karaoke_app, paired=True, view=approve_view())
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    assert page.viewport_size == VIEWPORT

    rects = page.locator(".pair-approve-choice").evaluate_all(
        "els => els.map(e => { const r = e.getBoundingClientRect();"
        " return {x: r.x, y: r.y, w: r.width, h: r.height}; })"
    )
    assert len(rects) == 3
    for rect in rects:
        assert rect["h"] >= 56, rect
        assert rect["w"] >= 44, rect
    # grid-cols-1: one column, stacked — never side by side on a phone.
    assert len({round(rect["x"]) for rect in rects}) == 1
    assert len({round(rect["w"]) for rect in rects}) == 1
    assert [rect["y"] for rect in rects] == sorted(rect["y"] for rect in rects)

    deny = page.locator(".pair-approve-deny").evaluate(
        "e => { const r = e.getBoundingClientRect(); return {w: r.width, h: r.height}; }"
    )
    assert deny["h"] >= 56, deny
    assert deny["w"] >= 44, deny


def test_s8_choice_buttons_keep_56px_on_a_wide_desktop_too(karaoke_app):
    """Collie keeps the single column on desktop; so does the card."""
    harness = karaoke_app()
    page = harness.page
    page.set_viewport_size({"width": 1280, "height": 800})
    harness.context.add_init_script(f"localStorage.setItem('{TOKEN_KEY}', 'tok-1')")
    harness.respond("/devices", PAIRED_DEVICES)
    harness.respond(APPROVE_PATH, approve_view())
    _shell_with_r(harness)
    page.goto(harness.origin + "/?r=" + PUBLIC_ID, wait_until="load")
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    rects = page.locator(".pair-approve-choice").evaluate_all(
        "els => els.map(e => { const r = e.getBoundingClientRect();"
        " return {x: r.x, w: r.width, h: r.height}; })"
    )
    for rect in rects:
        assert rect["h"] >= 56, rect
    assert len({round(rect["x"]) for rect in rects}) == 1


# ---- S3-S6: the answer ----

def test_s3_matching_code_approves_confirms_and_strips_the_link(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=True, view=approve_view())
    harness.respond(APPROVE_PATH, {
        "status": "approved", "label": "tablet", "expires_at": None, "collect_grace_s": 30,
    }, method="POST")
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    page.locator(".pair-approve-label").fill("tablet")
    _choice(page, "AB23CD").click()

    result = page.locator(".pair-approve-result-ok")
    expect(result).to_be_visible()
    assert "«tablet» ya puede usar Brain" in result.text_content()
    assert result.get_attribute("role") == "status"
    _assert_zero_approval_controls(page)

    posts = _sent(harness, "POST", APPROVE_PATH)
    assert len(posts) == 1
    assert posts[0].post_data_json == {"decision": "approve", "code": "AB23CD", "label": "tablet"}
    assert posts[0].headers["authorization"] == "Bearer tok-1"
    # history.replaceState dropped ?r= (a reload must not re-answer).
    assert "r" not in _query(page)
    assert urlsplit(page.url).path == "/"


def test_s4_decoy_tap_shows_wrong_code_and_kills_the_request(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=True, view=approve_view())
    harness.respond(APPROVE_PATH, {
        "error": "wrong-code", "detail": "incorrect code; request terminated",
    }, method="POST", status=409)
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    _choice(page, "ZZ99QQ").click()

    result = page.locator(".pair-approve-result-bad")
    expect(result).to_be_visible()
    assert "Código incorrecto" in result.text_content()
    assert "anulada" in result.text_content()
    # The request is dead server-side: nothing is left that could answer.
    _assert_zero_approval_controls(page)
    assert "r" not in _query(page)
    posts = _sent(harness, "POST", APPROVE_PATH)
    assert [p.post_data_json for p in posts] == [
        {"decision": "approve", "code": "ZZ99QQ", "label": "Chrome on Android"},
    ]
    page.wait_for_timeout(300)
    assert len(_sent(harness, "POST", APPROVE_PATH)) == 1


def test_s5_not_my_device_denies_and_ends_the_request(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=True, view=approve_view())
    harness.respond(APPROVE_PATH, {"status": "refused"}, method="POST")
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    page.locator(".pair-approve-deny").click()

    result = page.locator(".pair-approve-result")
    expect(result).to_be_visible()
    assert "no entró" in result.text_content()
    _assert_zero_approval_controls(page)
    posts = _sent(harness, "POST", APPROVE_PATH)
    assert [p.post_data_json for p in posts] == [{"decision": "deny"}]
    assert posts[0].headers["authorization"] == "Bearer tok-1"
    assert "r" not in _query(page)


def test_s6_a_404_view_is_gone_with_zero_active_controls(karaoke_app):
    harness, page = _load_r(
        karaoke_app, paired=True, view={"detail": "not found"}, view_status=404,
    )
    result = page.locator(".pair-approve-result")
    expect(result).to_be_visible()
    assert "terminó" in result.text_content()
    _assert_zero_approval_controls(page)
    assert page.locator(".pair-approve [role='timer']").count() == 0
    assert _sent(harness, "POST", APPROVE_PATH) == []
    assert "r" not in _query(page)


def test_s6_an_already_answered_view_is_gone_too(karaoke_app):
    _, page = _load_r(
        karaoke_app, paired=True,
        view=approve_view(status="expired", choices=[], expires_in_s=0),
    )
    result = page.locator(".pair-approve-result")
    expect(result).to_be_visible()
    assert "terminó" in result.text_content()
    _assert_zero_approval_controls(page)


def test_s6_countdown_reaching_zero_ends_the_challenge_before_any_answer(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=True, view=approve_view(expires_in_s=2))
    expect(page.locator(".pair-approve-choice")).to_have_count(3)
    timer = page.locator(".pair-approve [role='timer']")
    expect(timer).to_be_visible()
    # The view said 2 s: the first paint shows 0:02 and ticks down.
    assert re.search(r"Termina en 0:0[0-2]", timer.text_content())

    result = page.locator(".pair-approve-result")
    expect(result).to_be_visible(timeout=10_000)
    assert "terminó" in result.text_content()
    _assert_zero_approval_controls(page)
    assert _sent(harness, "POST", APPROVE_PATH) == []


def test_s3_a_blank_name_sends_nothing_and_a_duplicate_name_keeps_the_challenge(karaoke_app):
    harness, page = _load_r(karaoke_app, paired=True, view=approve_view())
    harness.respond(APPROVE_PATH, {
        "error": "duplicate-label", "detail": "device label already in use",
    }, method="POST", status=409)
    expect(page.locator(".pair-approve-choice")).to_have_count(3)

    page.locator(".pair-approve-label").fill("   ")
    _choice(page, "AB23CD").click()
    expect(page.locator(".pair-approve-name-error")).to_be_visible()
    assert _sent(harness, "POST", APPROVE_PATH) == []
    assert page.locator(".pair-approve-choice").count() == 3

    page.locator(".pair-approve-label").fill("móvil")
    _choice(page, "AB23CD").click()
    error = page.locator(".pair-approve-name-error")
    expect(error).to_be_visible()
    assert "en uso" in error.text_content()
    # The server put the request back: the challenge stays open.
    assert page.locator(".pair-approve-choice").count() == 3
    posts = _sent(harness, "POST", APPROVE_PATH)
    assert [p.post_data_json for p in posts] == [
        {"decision": "approve", "code": "AB23CD", "label": "móvil"},
    ]


def test_server_text_renders_as_text_never_markup(karaoke_app):
    """The asker family is server text: it lands as text, and only the
    fixed "Browser on OS" shape may pre-fill the name."""
    hostile = "<img src=x onerror=window.__p13258=1>"
    _, page = _load_r(karaoke_app, paired=True, view=approve_view(asker=hostile))
    expect(page.locator(".pair-approve-asker")).to_have_text(hostile)
    assert page.locator(".pair-approve-asker img").count() == 0
    assert page.evaluate("() => window.__p13258") is None
    assert page.locator(".pair-approve-label").input_value() == "Dispositivo nuevo"


# ---- S9: the asker ----

def _load_asker(karaoke_app, *, answer=REQUEST_ANSWER, status=200):
    harness = karaoke_app()
    page = harness.page
    page.set_viewport_size(VIEWPORT)
    harness.respond("/pair/request", answer, method="POST", status=status)
    # The request's own traffic is always declared: a pending poll and
    # the cancel, so a test that simply runs past the 2 s tick — or
    # closes with a live request (pagehide cancels it) — never trips the
    # fail-closed traffic guard. Suites override the poll per scenario.
    harness.respond(REQUEST_PATH, {"status": "pending", "expires_in_s": 118})
    harness.respond(REQUEST_PATH, {"status": "cancelled"}, method="DELETE")
    harness.load()
    expect(page.locator(".pair-status")).to_have_text(
        "Sin emparejar (escritura y lectura siguen abiertas)"
    )
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    return harness, page


def test_s9_the_asker_posts_renders_the_code_and_polls_with_the_header_secret(karaoke_app):
    harness, page = _load_asker(karaoke_app)
    start = page.locator(".pair-ask-start")
    expect(start).to_be_visible()
    assert start.get_attribute("type") == "button"
    start.click()

    expect(page.locator(".pair-ask-code")).to_have_text("AB23CD")
    assert page.locator(".pair-ask [role='timer']").count() == 1
    expect(page.locator(".pair-ask [role='timer']")).to_contain_text("Termina en ")
    link = page.locator(".pair-ask-url")
    assert link.input_value() == harness.origin + "/?r=" + PUBLIC_ID
    assert POLL_SECRET not in link.input_value()
    assert POLL_SECRET not in page.locator("#pairing-box").text_content()
    # The claim form yields to the request.
    assert page.locator(".pair-form").count() == 0
    assert page.locator(".pair-ask-cancel").is_visible()

    posts = _sent(harness, "POST", "/pair/request")
    assert [p.post_data_json for p in posts] == [{}]

    # The 2 s poll carries the secret in the header, never in the URL.
    page.wait_for_function(
        "() => __karaokeHarness.fetchCalls.filter(p => p === '/pair/request/" + PUBLIC_ID + "').length >= 1",
        timeout=10_000,
    )
    polls = _sent(harness, "GET", REQUEST_PATH)
    assert polls[0].headers["x-brain-pair-poll"] == POLL_SECRET
    assert urlsplit(polls[0].url).query == ""

    page.locator(".pair-ask-cancel").click()
    expect(page.locator(".pair-ask")).to_have_count(0)
    expect(page.locator(".pair-form")).to_be_visible()
    cancels = _sent(harness, "DELETE", REQUEST_PATH)
    assert [c.headers["x-brain-pair-poll"] for c in cancels] == [POLL_SECRET]
    assert urlsplit(cancels[0].url).query == ""


def test_s9_an_approved_poll_pairs_the_device_in_the_browser(karaoke_app):
    harness, page = _load_asker(karaoke_app)
    harness.respond(REQUEST_PATH, {
        "status": "approved", "token": "tok-new", "label": "tablet", "expires_at": None,
    })
    harness.respond("/devices", {
        "enforced": True, "current": "tablet",
        "devices": [{"label": "tablet", "createdAt": 1, "lastSeenAt": 2, "current": True}],
    })
    page.locator(".pair-ask-start").click()
    expect(page.locator(".pair-ask-code")).to_have_text("AB23CD")
    # The next poll (2 s) collects the token: same persistence path as POST /pair.
    expect(page.locator(".pair-status")).to_have_text("📱 Emparejado como «tablet»", timeout=10_000)
    assert page.evaluate(f"() => localStorage.getItem('{TOKEN_KEY}')") == "tok-new"
    assert page.locator(".pair-ask").count() == 0
    assert page.locator(".pair-ask-start").count() == 0
    # Polling stopped with the approval.
    page.wait_for_timeout(2500)
    assert len(_sent(harness, "GET", REQUEST_PATH)) == 1


def test_s9_correction_an_answering_poll_keeps_the_request_alive_and_the_token_is_collected(karaoke_app):
    """Verifier finding against the live P132-57 backend: while the
    approver's enrolment runs (asyncio.to_thread) the poll answers 200
    {"status": "answering"} BEFORE "approved". That answer is in progress:
    the asker must keep polling and collect the token on a later poll,
    never treat it as gone (the uncollected token is revoked at 30 s)."""
    harness, page = _load_asker(karaoke_app)
    harness.respond(REQUEST_PATH, {"status": "answering"})
    harness.respond("/devices", {
        "enforced": True, "current": "tablet",
        "devices": [{"label": "tablet", "createdAt": 1, "lastSeenAt": 2, "current": True}],
    })
    page.locator(".pair-ask-start").click()
    expect(page.locator(".pair-ask-code")).to_have_text("AB23CD")
    polls = ("() => __karaokeHarness.fetchCalls.filter(p => p === '" + REQUEST_PATH + "').length")

    # TWO polls answer "answering" (2 s apart): the request stays open
    # with the code showing — a second poll only happens if the first
    # answering answer did not end the request.
    page.wait_for_function(polls + " >= 2", timeout=15_000)
    page.wait_for_timeout(400)  # let the second answer land
    card = page.locator(".pair-ask")
    expect(card).to_have_attribute("data-state", "open")
    assert page.locator(".pair-ask-code").text_content() == "AB23CD"
    assert "ya no existe" not in page.locator("#pairing-box").text_content()
    assert "caducó" not in page.locator("#pairing-box").text_content()
    assert page.evaluate(f"() => localStorage.getItem('{TOKEN_KEY}')") is None

    # The enrolment finishes: the next poll collects the token.
    harness.respond(REQUEST_PATH, {
        "status": "approved", "token": "tok-new", "label": "tablet", "expires_at": None,
    })
    expect(page.locator(".pair-status")).to_have_text("📱 Emparejado como «tablet»", timeout=10_000)
    assert page.evaluate(f"() => localStorage.getItem('{TOKEN_KEY}')") == "tok-new"
    assert page.locator(".pair-ask").count() == 0
    # Polling stopped with the collection.
    page.wait_for_timeout(2500)
    assert 3 <= len(_sent(harness, "GET", REQUEST_PATH)) <= 4


def test_s9_no_approver_is_an_honest_message_with_zero_polling(karaoke_app):
    harness, page = _load_asker(
        karaoke_app,
        answer={"error": "no-approver", "detail": "no live paired device to approve request"},
        status=409,
    )
    page.locator(".pair-ask-start").click()
    card = page.locator(".pair-ask")
    expect(card).to_contain_text("herdr-brain pair")
    assert page.locator(".pair-ask-cancel").count() == 0
    page.wait_for_timeout(2500)
    assert _sent(harness, "GET", REQUEST_PATH) == []
    page.locator(".pair-ask-close").click()
    expect(page.locator(".pair-form")).to_be_visible()


def test_s9_rate_limit_is_an_honest_message_with_zero_polling(karaoke_app):
    # The harness answers from a fixed payload; the Retry-After header
    # is pinned by the node suite (respond() carries no headers). Here:
    # the 429 answer still lands as an honest message, with no polling.
    harness, page = _load_asker(
        karaoke_app,
        answer={"error": "rate-source", "detail": "too many pairing requests"},
        status=429,
    )
    page.locator(".pair-ask-start").click()
    card = page.locator(".pair-ask")
    expect(card).to_contain_text("Demasiadas solicitudes")
    assert page.locator(".pair-ask-cancel").count() == 0
    page.wait_for_timeout(2500)
    assert _sent(harness, "GET", REQUEST_PATH) == []


def test_s9_asker_buttons_are_at_least_44px_at_390x844(karaoke_app):
    _, page = _load_asker(karaoke_app)
    page.locator(".pair-ask-start").click()
    expect(page.locator(".pair-ask-code")).to_have_text("AB23CD")
    rects = page.locator(".pair-ask-cancel, .pair-ask-copy").evaluate_all(
        "els => els.map(e => { const r = e.getBoundingClientRect();"
        " return {w: r.width, h: r.height}; })"
    )
    assert len(rects) == 2
    for rect in rects:
        assert rect["h"] >= 44, rect
        assert rect["w"] >= 44, rect
    # The big code is the thing the approver reads across the room.
    code = page.locator(".pair-ask-code").evaluate(
        "e => { const r = e.getBoundingClientRect(); return {w: r.width, h: r.height}; }"
    )
    assert code["h"] >= 44, code
    page.locator(".pair-ask-cancel").click()
    expect(page.locator(".pair-ask")).to_have_count(0)
