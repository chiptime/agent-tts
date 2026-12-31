"""P132-67 — Hold-to-Approve for destructive approval options, browser-side.

Collie parity (ADR 0156): the yes to a destructive approval — a hook
permission whose command the reviewed lexicon flags, a dialog option that
names a destructive act or a standing permission — is no longer a single
tap. It is a hold of 1.5 s on the button (S1/S2/S5) or a second press of
Enter/Space (S4). Every other option stays an instant tap (S3), and the
brake (a deny decision, a refusal label) is never held. The fail-closed
`karaoke_app` fixture proves no undeclared traffic: a hold that cancels
is ZERO requests on the wire.

S1  a release before 1500 ms cancels with ZERO POSTs.
S2  a full hold posts the answer EXACTLY once (the lift and its click add
    nothing); a tap never posts.
S3  non-destructive options (ls, echo, a fruit picker) never get the gate.
S4  Enter/Space: the first press arms ("Pulsa de nuevo para confirmar"),
    the second posts once; Escape, blur and the 3 s timeout cancel.
S5  touch-action: pan-y — a vertical swipe that starts on the button
    cancels the hold (pointermove past 10 px, pointercancel) and never
    approves.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

HELD_ID = "hp-fixed-request-id-000001"

VIEWPORTS = ({"width": 390, "height": 844}, {"width": 1280, "height": 800})


def _hold(request_id=HELD_ID, **fields):
    item = {
        "request_id": request_id,
        "tool_name": "Bash",
        "summary": "command: echo hook-probe",
        "tool_input": "command: echo hook-probe",
        "tool_input_extra_lines": 0,
        "session_id": "ses-abc",
        "cwd": "/repo",
        "pane_id": "w1:p3",
        "agent": "claude",
        "created_at": 0.0,
        "expires_in_s": 119.0,
    }
    item.update(fields)
    return item


RM = {
    "summary": "command: rm -rf build",
    "tool_input": "command: rm -rf build",
}

ALLOW_DENY = [
    {"id": "1", "label": "Sí, ejecutar", "description": "Runs the command once", "decision": "allow"},
    {"id": "2", "label": "No, parar", "description": None, "decision": "deny"},
]

REST = "Mantén 1,5 s para confirmar"
HOLDING = "Sigue manteniendo…"
ARMED = "Pulsa de nuevo para confirmar"


# ------------------------------------------------------------ the harness


def _card(karaoke_app, pending):
    harness = karaoke_app()
    state = {"pending": pending}
    harness.respond("/hook/permissions", state)
    page = harness.load().page
    expect(page.locator("#hook-permission")).to_be_visible()
    page.wait_for_timeout(450)  # past the 400 ms tap-guard (P132-66b S5)
    return harness, page, state


def _answer_posts(harness):
    return [
        r for r in harness.requests
        if r.method == "POST" and "/hook/permissions/" in r.url and "/answer" in r.url
    ]


def _answer_route(harness, request_id=HELD_ID, body=None, status=200):
    harness.respond(
        f"/hook/permissions/{request_id}/answer",
        body if body is not None else {"ok": True},
        method="POST",
        status=status,
    )


def _allow(page):
    return page.locator("#hook-permission .hp-option[data-hold='1']")


def _center(locator):
    box = locator.bounding_box()
    assert box, "the button is laid out"
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def _press(page, locator):
    """The finger goes down on the button's center and stays there."""
    x, y = _center(locator)
    page.mouse.move(x, y)
    page.mouse.down()
    return x, y


def _phase(locator):
    return locator.get_attribute("data-hold-phase")


def _no_fake_ok(page):
    assert "Permiso concedido" not in page.locator("#toast").inner_text()


# ------------------------------------------- which options get the gate (S3)


def test_s3_a_benign_command_keeps_every_option_instant(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**{"tool_input": "command: ls -la",
                                                      "summary": "command: ls -la",
                                                      "options": ALLOW_DENY})])
    assert page.locator("#hook-permission [data-hold]").count() == 0
    assert page.locator("#hook-permission .hold-btn").count() == 0
    assert page.locator("#hook-permission .hold-hint").count() == 0
    assert page.locator("#hp-allow").get_attribute("data-hold") is None
    _answer_route(harness)
    page.locator("#hook-permission .hp-option").nth(0).click()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "allow"}


def test_a_destructive_command_gates_the_allow_option_and_never_the_deny(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    allow = page.locator("#hook-permission .hp-option").nth(0)
    deny = page.locator("#hook-permission .hp-option").nth(1)
    assert allow.get_attribute("data-hold") == "1"
    assert allow.evaluate("e => e.classList.contains('hold-btn')")
    assert _phase(allow) == "rest"
    expect(allow.locator(".hold-hint")).to_have_text(REST)
    assert "rm -r" in allow.get_attribute("title"), "the reason is on the button"
    assert allow.get_attribute("aria-describedby") == allow.locator(".hold-hint").get_attribute("id")
    # The brake stays instant: no gate, one tap, one post.
    assert deny.get_attribute("data-hold") is None
    assert deny.locator(".hold-hint").count() == 0
    _answer_route(harness)
    deny.click()
    expect(page.locator("#toast")).to_contain_text("Permiso rechazado", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "deny"}


def test_the_binary_permitir_is_gated_when_the_command_is_destructive(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=[])])
    assert page.locator("#hook-permission-binary").is_visible()
    allow = page.locator("#hp-allow")
    assert allow.get_attribute("data-hold") == "1"
    assert _phase(allow) == "rest"
    expect(allow.locator(".hold-hint")).to_have_text(REST)
    assert page.locator("#hp-deny").get_attribute("data-hold") is None
    _answer_route(harness)
    # A plain tap on the gated Permitir decides nothing…
    allow.click()
    page.wait_for_timeout(1700)
    assert _answer_posts(harness) == []
    assert _phase(allow) == "rest"
    # …and Denegar stays instant.
    page.locator("#hp-deny").click()
    expect(page.locator("#toast")).to_contain_text("Permiso rechazado", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "deny"}


def test_a_standing_permission_label_is_gated_even_for_a_benign_command(karaoke_app):
    options = [
        {"id": "1", "label": "Permitir siempre", "description": None, "decision": "allow"},
        {"id": "2", "label": "No, parar", "description": None, "decision": "deny"},
    ]
    harness, page, _ = _card(karaoke_app, [_hold(options=options)])
    buttons = page.locator("#hook-permission .hp-option")
    assert buttons.nth(0).get_attribute("data-hold") == "1"
    assert buttons.nth(1).get_attribute("data-hold") is None


def test_the_gate_leaves_the_card_when_the_next_command_is_benign(karaoke_app):
    """resetKey: the binary Permitir is upgraded per card and restored
    when the next hold needs no gate."""
    harness, page, state = _card(karaoke_app, [_hold(**RM, options=[])])
    assert page.locator("#hp-allow").get_attribute("data-hold") == "1"
    state["pending"] = [_hold("hp-second", tool_name="Edit", summary="file: x.py",
                              tool_input="file: x.py")]
    expect(page.locator("#hook-permission-what")).to_contain_text("Edit", timeout=10000)
    allow = page.locator("#hp-allow")
    assert allow.get_attribute("data-hold") is None
    assert allow.locator(".hold-hint").count() == 0
    assert allow.locator(".hold-fill").count() == 0
    _answer_route(harness, "hp-second")
    page.wait_for_timeout(450)
    allow.click()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and posts[0].url.endswith("/hook/permissions/hp-second/answer")


# ------------------------------------------------------- S1: early release


def test_s1_a_release_before_1500ms_cancels_with_zero_posts(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    _press(page, allow)
    expect(allow).to_have_attribute("data-hold-phase", "holding")
    expect(allow.locator(".hold-hint")).to_have_text(HOLDING)
    # The visual fill: width growing over 1.5 s, linear.
    transition = allow.locator(".hold-fill").evaluate(
        "e => { const s = getComputedStyle(e); return [s.transitionProperty, s.transitionDuration, s.transitionTimingFunction]; }"
    )
    assert transition == ["width", "1.5s", "linear"]
    page.wait_for_timeout(600)
    page.mouse.up()
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    expect(allow.locator(".hold-hint")).to_have_text(REST)
    page.wait_for_timeout(1600)
    assert _answer_posts(harness) == [], "an early release must not reach the network"
    expect(page.locator("#hook-permission")).to_be_visible()
    _no_fake_ok(page)


def test_s1_a_tap_on_the_gated_button_never_posts(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    allow.click()  # down and up within a few ms: a cancelled hold
    page.wait_for_timeout(1700)
    assert _answer_posts(harness) == []
    assert _phase(allow) == "rest"
    _no_fake_ok(page)


# --------------------------------------------------- S2: exactly one post


def test_s2_a_full_hold_posts_exactly_once_and_the_lift_adds_nothing(karaoke_app):
    harness, page, state = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    _press(page, allow)
    page.wait_for_timeout(1700)  # past the 1500 ms hold, finger still down
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    # "done" right after the yes; busy resets it to "rest" on the repaint.
    assert _phase(allow) in ("done", "rest")
    page.mouse.up()  # the lift and the click it makes add nothing
    page.wait_for_timeout(400)
    state["pending"] = []
    expect(page.locator("#hook-permission")).to_be_hidden(timeout=10000)
    posts = _answer_posts(harness)
    assert len(posts) == 1
    assert json.loads(posts[0].post_data) == {"decision": "allow"}


def test_s2_a_failed_post_keeps_the_card_reenables_and_the_hold_is_retryable(karaoke_app):
    """The destructive path of P132-66b S6: no fake OK, the card stays,
    the gated button comes back at rest and a new full hold retries."""
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness, body={"detail": "brain says no"}, status=500)
    allow = _allow(page)
    _press(page, allow)
    page.wait_for_timeout(1700)
    page.mouse.up()
    note = page.locator("#hook-permission-note")
    expect(note).to_be_visible()
    assert note.get_attribute("role") in ("alert", "status")
    assert "brain says no" in note.inner_text()
    assert "Sí, ejecutar" in note.inner_text(), "the note names the attempted option"
    _no_fake_ok(page)
    expect(page.locator("#hook-permission")).to_be_visible()
    expect(allow).to_be_enabled()
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    assert len(_answer_posts(harness)) == 1
    # Retry: a fresh full hold posts again and the note clears.
    _answer_route(harness)
    _press(page, allow)
    page.wait_for_timeout(1700)
    page.mouse.up()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 2
    expect(page.locator("#hook-permission-note")).to_be_hidden()


# ------------------------------------------------------- S4: the keyboard


def test_s4_a_second_enter_posts_exactly_once(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    allow.focus()
    page.keyboard.press("Enter")
    expect(allow).to_have_attribute("data-hold-phase", "armed")
    expect(allow.locator(".hold-hint")).to_have_text(ARMED)
    assert _answer_posts(harness) == []
    page.keyboard.press("Enter")
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "allow"}


def test_s4_space_arms_and_confirms_too(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=[])])
    _answer_route(harness)
    allow = page.locator("#hp-allow")
    assert allow.get_attribute("data-hold") == "1"
    allow.focus()
    page.keyboard.press("Space")
    expect(allow).to_have_attribute("data-hold-phase", "armed")
    assert _answer_posts(harness) == []
    page.keyboard.press("Space")
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "allow"}


def test_s4_escape_blur_and_the_timeout_cancel_the_arm(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    allow.focus()

    page.keyboard.press("Enter")
    expect(allow).to_have_attribute("data-hold-phase", "armed")
    page.keyboard.press("Escape")
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    page.keyboard.press("Enter")
    expect(allow).to_have_attribute("data-hold-phase", "armed"), "after Escape a press arms again"
    assert _answer_posts(harness) == []

    allow.evaluate("e => e.blur()")
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    allow.focus()
    page.keyboard.press("Enter")
    expect(allow).to_have_attribute("data-hold-phase", "armed"), "after blur a press arms again"
    assert _answer_posts(harness) == []

    page.wait_for_timeout(3100)
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    expect(allow.locator(".hold-hint")).to_have_text(REST)
    assert _answer_posts(harness) == []
    _no_fake_ok(page)


# ----------------------------------------------- S5: scrolling never approves


def test_s5_the_gated_button_is_pan_y_and_a_vertical_swipe_cancels(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    assert allow.evaluate("e => getComputedStyle(e).touchAction") == "pan-y"
    x, y = _press(page, allow)
    expect(allow).to_have_attribute("data-hold-phase", "holding")
    page.wait_for_timeout(300)
    for dy in (6, 12, 24, 40):  # the thumb scrolls the card
        page.mouse.move(x, y + dy)
        page.wait_for_timeout(30)
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    page.mouse.up()
    page.wait_for_timeout(1600)
    assert _answer_posts(harness) == []
    _no_fake_ok(page)


def test_s5_a_real_touch_swipe_is_taken_by_the_browser_and_cancels(karaoke_app):
    """A real touch: Chromium takes the vertical pan (touch-action: pan-y)
    and fires pointercancel — the hold ends with no yes."""
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    x, y = _center(allow)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    expect(allow).to_have_attribute("data-hold-phase", "holding")
    for dy in (8, 20, 40, 70):
        cdp.send("Input.dispatchTouchEvent",
                 {"type": "touchMove", "touchPoints": [{"x": x, "y": y + dy}]})
        page.wait_for_timeout(40)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect(allow).to_have_attribute("data-hold-phase", "rest")
    page.wait_for_timeout(1600)
    assert _answer_posts(harness) == []
    _no_fake_ok(page)


def test_s5_a_still_touch_finger_holds_and_approves_once(karaoke_app):
    """The other half of pan-y: a finger that does NOT move holds."""
    harness, page, state = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    _answer_route(harness)
    allow = _allow(page)
    x, y = _center(allow)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    expect(allow).to_have_attribute("data-hold-phase", "holding")
    page.wait_for_timeout(1700)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    state["pending"] = []
    expect(page.locator("#hook-permission")).to_be_hidden(timeout=10000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "allow"}


# ------------------------------------------------------------------ resetKey


def _beat_now(page):
    """Reconcile the state beat immediately instead of waiting up to 5 s
    for its next tick: the harness's stream 'errors' and 'reopens' (the
    poller reads once after a recovery — test_history_view.py's
    precedent), so the card changes WITHIN the 1500 ms hold under test."""
    page.evaluate(
        "() => { const s = __karaokeHarness.eventSources[0]; s.emit('error'); s.emit('open'); }")


def test_a_changed_hold_cancels_the_in_flight_hold(karaoke_app):
    harness, page, state = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    other = _hold("hp-second", tool_name="Bash", summary="command: rm -rf dist",
                  tool_input="command: rm -rf dist", options=ALLOW_DENY)
    _answer_route(harness)
    _answer_route(harness, "hp-second")
    allow = _allow(page)
    _press(page, allow)
    expect(allow).to_have_attribute("data-hold-phase", "holding")
    page.wait_for_timeout(300)
    state["pending"] = [other]  # the card swaps under the finger, mid-hold
    _beat_now(page)
    expect(page.locator("#hook-permission-what")).to_contain_text("rm -rf dist", timeout=10000)
    expect(page.locator("#hook-permission .hp-option[data-hold='1']")).to_have_attribute(
        "data-hold-phase", "rest")
    page.wait_for_timeout(1700)
    page.mouse.up()
    page.wait_for_timeout(400)
    assert _answer_posts(harness) == [], "the stale hold and its lift post nothing"
    allow = _allow(page)
    assert _phase(allow) == "rest"
    # The new card's own gate answers the new hold, once (past its guard).
    page.wait_for_timeout(450)
    _press(page, allow)
    page.wait_for_timeout(1700)
    page.mouse.up()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and posts[0].url.endswith("/hook/permissions/hp-second/answer")


# --------------------------------------------------------- the pane dialog

BLOCKED_CLAUDE = [
    {
        "pane_id": "w1:p3",
        "agent": "claude",
        "agent_status": "blocked",
        "title": "Claude | pregunta",
        "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444444",
        "focused": True,
        "last_turn": None,
    }
]


def _structured(question, options, fingerprint):
    return {
        "agent": "claude",
        "kind": "select",
        "question": question,
        "options": options,
        "fingerprint": fingerprint,
        "recipe": "keys",
    }


FRUIT = _structured("¿Qué fruta quieres?", [
    {"label": "Manzana", "description": "la roja"},
    {"label": "Pera", "description": ""},
], "fp-abc123")

FORCE_PUSH = _structured("¿Proceder con git push --force origin main?", [
    {"label": "Sí", "description": ""},
    {"label": "No", "description": ""},
], "fp-force")


def _view(structured):
    return {
        "status": {"active": True, "pane_id": "w1:p3", "agent": "claude",
                   "agent_status": "blocked"},
        "screen": structured["question"],
        "transcript": None,
        "structured": structured,
        "pending": {"detected": True, "kind": "question", "excerpt": structured["question"]},
    }


def _dialog_page(karaoke_app, structured):
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", _view(structured), query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    page = harness.load().page
    expect(page.locator("#dialog-buttons")).to_be_visible()
    return harness, page


def _dialog_posts(harness):
    return [
        r for r in harness.requests
        if r.method == "POST" and r.url.endswith("/pane/dialog/answer")
    ]


def test_s3_a_dialog_with_benign_options_stays_instant(karaoke_app):
    harness, page = _dialog_page(karaoke_app, FRUIT)
    harness.respond("/pane/dialog/answer", {"ok": True, "option": 1}, method="POST")
    buttons = page.locator("#dialog-buttons button")
    expect(buttons).to_have_count(2)
    assert page.locator("#dialog-buttons [data-hold]").count() == 0
    assert page.locator("#dialog-buttons .hold-hint").count() == 0
    buttons.nth(1).click()
    expect(page.locator("#dialog-status")).to_contain_text("Respondido: Pera")
    posts = _dialog_posts(harness)
    assert len(posts) == 1
    assert json.loads(posts[0].post_data) == {"pane_id": "w1:p3", "fingerprint": "fp-abc123", "option": 1}


def test_the_yes_to_a_destructive_question_is_held_and_the_no_stays_instant(karaoke_app):
    harness, page = _dialog_page(karaoke_app, FORCE_PUSH)
    harness.respond("/pane/dialog/answer", {"ok": True, "option": 0}, method="POST")
    yes = page.locator("#dialog-buttons button").nth(0)
    no = page.locator("#dialog-buttons button").nth(1)
    assert yes.get_attribute("data-hold") == "1"
    expect(yes.locator(".hold-hint")).to_have_text(REST)
    assert "git push --force" in yes.get_attribute("title")
    assert no.get_attribute("data-hold") is None
    assert no.locator(".hold-hint").count() == 0
    # S1: an early release posts nothing…
    _press(page, yes)
    expect(yes).to_have_attribute("data-hold-phase", "holding")
    page.wait_for_timeout(500)
    page.mouse.up()
    page.wait_for_timeout(1600)
    assert _dialog_posts(harness) == []
    # S2: a full hold posts the exact answer payload once.
    _press(page, yes)
    page.wait_for_timeout(1700)
    page.mouse.up()
    page.wait_for_timeout(300)
    expect(page.locator("#dialog-status")).to_contain_text("Respondido: Sí")
    posts = _dialog_posts(harness)
    assert len(posts) == 1
    assert json.loads(posts[0].post_data) == {"pane_id": "w1:p3", "fingerprint": "fp-force", "option": 0}


def test_an_option_that_names_a_destructive_act_is_held_by_its_own_words(karaoke_app):
    structured = _structured("¿Qué hacemos con la rama?", [
        {"label": "Delete the branch", "description": ""},
        {"label": "Keep it", "description": ""},
    ], "fp-delete")
    harness, page = _dialog_page(karaoke_app, structured)
    buttons = page.locator("#dialog-buttons button")
    assert buttons.nth(0).get_attribute("data-hold") == "1"
    assert buttons.nth(1).get_attribute("data-hold") is None


def test_s4_the_dialog_yes_arms_and_confirms_from_the_keyboard(karaoke_app):
    harness, page = _dialog_page(karaoke_app, FORCE_PUSH)
    harness.respond("/pane/dialog/answer", {"ok": True, "option": 0}, method="POST")
    yes = page.locator("#dialog-buttons button").nth(0)
    yes.focus()
    page.keyboard.press("Enter")
    expect(yes).to_have_attribute("data-hold-phase", "armed")
    expect(yes.locator(".hold-hint")).to_have_text(ARMED)
    assert _dialog_posts(harness) == []
    page.keyboard.press("Enter")
    expect(page.locator("#dialog-status")).to_contain_text("Respondido: Sí")
    posts = _dialog_posts(harness)
    assert len(posts) == 1


def test_a_changed_dialog_cancels_the_in_flight_hold(karaoke_app):
    harness, page = _dialog_page(karaoke_app, FORCE_PUSH)
    harness.respond("/pane/dialog/answer", {"ok": True, "option": 0}, method="POST")
    yes = page.locator("#dialog-buttons button").nth(0)
    _press(page, yes)
    expect(yes).to_have_attribute("data-hold-phase", "holding")
    page.wait_for_timeout(300)
    # The screen moves on: the next beat paints a different dialog (new
    # fingerprint) under the finger, mid-hold.
    other = _structured("¿Proceder con git push --force origin main?", [
        {"label": "Sí", "description": ""}, {"label": "No", "description": ""},
    ], "fp-force-2")
    harness.respond("/view", _view(other), query=("pane_id",))
    _beat_now(page)
    expect(page.locator("#dialog-buttons button[data-hold='1']")).to_have_attribute(
        "data-hold-phase", "rest", timeout=10000)
    page.wait_for_timeout(1700)
    page.mouse.up()
    page.wait_for_timeout(400)
    assert _dialog_posts(harness) == [], "the stale dialog's hold posts nothing"
    yes = page.locator("#dialog-buttons button").nth(0)
    assert _phase(yes) == "rest"
    _press(page, yes)
    page.wait_for_timeout(1700)
    page.mouse.up()
    expect(page.locator("#dialog-status")).to_contain_text("Respondido: Sí")
    posts = _dialog_posts(harness)
    assert len(posts) == 1
    assert json.loads(posts[0].post_data)["fingerprint"] == "fp-force-2"


# ------------------------------------------------------------- touch target


def test_the_gated_buttons_are_44px_targets_in_both_viewports(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_hold(**RM, options=ALLOW_DENY)])
    for viewport in VIEWPORTS:
        page.set_viewport_size(viewport)
        box = _allow(page).bounding_box()
        assert box["height"] >= 44 and box["width"] >= 44, (viewport, box)
    harness, page = _dialog_page(karaoke_app, FORCE_PUSH)
    for viewport in VIEWPORTS:
        page.set_viewport_size(viewport)
        box = page.locator("#dialog-buttons button[data-hold='1']").bounding_box()
        assert box["height"] >= 44 and box["width"] >= 44, (viewport, box)
