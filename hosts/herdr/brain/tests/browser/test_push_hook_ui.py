"""P132-62b + P132-66b, browser-side: the active push subscriptions list in
Ajustes and the Collie-parity hook-permission card.

S1  (62b) GET /push/subscriptions is read ONLY when Ajustes opens (zero
     boot traffic — the fail-closed harness proves it), rows are painted
     with textContent (a markup payload stays literal text), the empty
     and error states are honest, and the list re-reads after a
     subscribe/unsubscribe mutation.
S2  (66b) tool_input renders in a <pre> (textContent, 8 lines) with the
     «+N líneas» footer when tool_input_extra_lines > 0.
S3  (66b) markup in tool_input/options never becomes a node.
S4  (66b) options paint >= 44px buttons (390x844 and 1280x800); without
     options the binary Permitir/Denegar pair stays intact.
S5  (66b) the 400 ms tap-guard ignores the first tap after the card
     appears or the top hold changes (0 POST) and says so on screen.
S6  (66b) a failed answer POST keeps the card, re-enables the buttons and
     leaves a visible error note — never a fake OK.

All tests run against the fail-closed `karaoke_app` fixture without
modifying `tests/browser/conftest.py`.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

PUBLIC_KEY = (
    "BJyWsP1xktp0JFgftGcYQf5P1O_r-WnpHwX4xkyY4BWalHuNcl9j3TZpIeRHAl6gxlIIkG6RRIllcOXY8Rt7m7M"
)

SUBS = {
    "subscriptions": [
        {"id": "a1", "device": "Pixel 8", "endpoint_host": "fcm.googleapis.com",
         "last_status": "ok", "created_at": 1.0, "last_at": 2.0, "failures": 0},
        {"id": "b2", "device": "Tablet", "endpoint_host": "web.push.apple.com",
         "last_status": "failing", "created_at": 1.0, "last_at": 0.0, "failures": 3},
    ]
}

VIEWPORTS = ({"width": 390, "height": 844}, {"width": 1280, "height": 800})


# ---------------------------------------------------------------- 62b (S1)


def _subs_harness(karaoke_app, subs=None):
    harness = karaoke_app()
    harness.respond("/push/key", {"enabled": True, "public_key": PUBLIC_KEY})
    harness.respond("/push/snooze", {"muted_until_ms": None, "muted": False})
    harness.respond("/push/cache-watch", {"panes": [], "global_enabled": False})
    state = subs if subs is not None else SUBS
    harness.respond("/push/subscriptions", state)
    return harness, state


def _subs_requests(harness):
    return [r for r in harness.requests if "/push/subscriptions" in r.url]


def _open_settings(page):
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator("#push-box .push-subs")).to_be_visible()


def test_s1_zero_boot_fetch_then_one_read_on_settings_open(karaoke_app):
    harness, _ = _subs_harness(karaoke_app)
    page = harness.load().page
    assert _subs_requests(harness) == [], "GET /push/subscriptions must not run at boot"
    _open_settings(page)
    expect(page.locator("#push-box .push-subs-row")).to_have_count(2)
    assert len(_subs_requests(harness)) == 1


def test_s1_rows_show_device_host_and_status_as_text(karaoke_app):
    harness, _ = _subs_harness(karaoke_app)
    page = harness.load().page
    _open_settings(page)
    rows = page.locator("#push-box .push-subs-row")
    expect(rows.nth(0)).to_contain_text("Pixel 8")
    expect(rows.nth(0)).to_contain_text("fcm.googleapis.com")
    expect(rows.nth(0).locator(".push-subs-status")).to_have_attribute("data-status", "ok")
    expect(rows.nth(1).locator(".push-subs-status")).to_have_attribute("data-status", "failing")
    # No endpoint path/token, no key, no id ever reaches the DOM.
    body = page.locator("#push-box").inner_text()
    for secret in ("/f/", "p256dh", "auth", "a1", "b2"):
        assert secret not in body, secret


def test_s1_markup_payload_stays_literal_text(karaoke_app):
    payload = {"subscriptions": [
        {"id": "x", "device": '<img src=x onerror="window.__pwned=1">',
         "endpoint_host": "<b>host</b>", "last_status": "unconfirmed"},
    ]}
    harness, _ = _subs_harness(karaoke_app, payload)
    page = harness.load().page
    _open_settings(page)
    row = page.locator("#push-box .push-subs-row")
    expect(row).to_have_count(1)
    assert page.locator("#push-box .push-subs img, #push-box .push-subs b").count() == 0
    assert page.evaluate("() => String(window.__pwned)") == "undefined"
    expect(row).to_contain_text('<img src=x onerror="window.__pwned=1">')
    expect(row).to_contain_text("<b>host</b>")


def test_s1_empty_state_and_honest_error_state(karaoke_app):
    harness, state = _subs_harness(karaoke_app, {"subscriptions": []})
    page = harness.load().page
    _open_settings(page)
    expect(page.locator("#push-box .push-subs-empty")).to_be_visible()
    assert "Ningún dispositivo suscrito" in page.locator("#push-box .push-subs-empty").inner_text()
    page.locator("#settings-close").click()

    # A 403 (unpaired) is an inline alert, never the empty state.
    harness.respond("/push/subscriptions", {"detail": "empareja este dispositivo"}, status=403)
    _open_settings(page)
    err = page.locator("#push-box .push-subs-error")
    expect(err).to_have_attribute("role", "alert")
    expect(err).to_contain_text("empareja este dispositivo")
    assert page.locator("#push-box .push-subs-empty").count() == 0
    assert page.locator("#push-box .push-subs-row").count() == 0
    del state


def test_s1_reloads_after_subscribe_and_unsubscribe(karaoke_app):
    harness, state = _subs_harness(karaoke_app)
    harness.respond("/push/subscribe", {"endpoint": "https://push.example.invalid/f/abc",
                                        "device": "phone"}, method="POST")
    harness.respond("/push/unsubscribe", {"ok": True}, method="POST")
    page = harness.load().page
    _stub_push_stack(page)
    _open_settings(page)
    before = len(_subs_requests(harness))
    page.locator("#push-box .push-enable").click()
    expect(page.locator("#toast")).to_contain_text("activados", timeout=8000)
    after_sub = len(_subs_requests(harness))
    assert after_sub == before + 1, (before, after_sub)
    page.locator("#push-box .push-disable").click()
    expect(page.locator("#toast")).to_contain_text("desactivados", timeout=8000)
    assert len(_subs_requests(harness)) == after_sub + 1
    del state


def _stub_push_stack(page, endpoint="https://push.example.invalid/f/abc"):
    """The fake PushManager + permission surface the card reads lazily
    (the same double test_push_card.py installs)."""
    page.evaluate(
        """([endpoint]) => {
            window.Notification = {
              permission: "default",
              requestPermission: () => Promise.resolve("granted"),
            };
            const subscription = {
              endpoint: endpoint,
              keys: { p256dh: "BROWSER-P256DH", auth: "BROWSER-AUTH" },
              toJSON() { return { endpoint: this.endpoint, keys: this.keys }; },
              unsubscribe() { window.__pushStub.subscribedWith = null; return Promise.resolve(true); },
            };
            window.__pushStub = { subscription, subscribedWith: null };
            Object.defineProperty(navigator, "serviceWorker", {
              configurable: true,
              value: {
                getRegistration: () => Promise.resolve({
                  pushManager: {
                    getSubscription: () => Promise.resolve(
                      window.__pushStub.subscribedWith ? subscription : null
                    ),
                    subscribe: (options) => {
                      window.__pushStub.subscribedWith = options;
                      return Promise.resolve(subscription);
                    },
                  },
                }),
              },
            });
        }""",
        [endpoint],
    )


# ---------------------------------------------------------------- 66b (S2..S6)

HELD_ID = "hp-fixed-request-id-000001"

HELD = {
    "request_id": HELD_ID,
    "tool_name": "Bash",
    "summary": "command: echo hook-probe",
    "session_id": "ses-abc",
    "cwd": "/repo",
    "pane_id": "w1:p3",
    "agent": "claude",
    "created_at": 0.0,
    "expires_in_s": 119.0,
}

EIGHT_LINES = "\n".join(f"line {i}: echo step-{i}" for i in range(1, 9))


def _with(payload, **fields):
    item = dict(HELD, **fields)
    item.update(payload)
    return item


def _card(karaoke_app, pending):
    harness = karaoke_app()
    state = {"pending": pending}
    harness.respond("/hook/permissions", state)
    page = harness.load().page
    expect(page.locator("#hook-permission")).to_be_visible()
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


def _rects(page, selector):
    return page.eval_on_selector_all(
        selector,
        """els => els.map(e => {
            const r = e.getBoundingClientRect();
            const label = e.querySelector(".hp-option-label");
            return { text: (label ? label.textContent : e.textContent).trim(), w: r.width, h: r.height };
        })""",
    )


def test_s2_tool_input_in_a_pre_with_more_lines_footer(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_with({"tool_input": EIGHT_LINES,
                                                  "tool_input_extra_lines": 5, "options": []})])
    pre = page.locator("#hook-permission-input")
    expect(pre).to_be_visible()
    assert pre.evaluate("e => e.tagName") == "PRE"
    assert pre.text_content() == EIGHT_LINES
    more = page.locator("#hook-permission-more")
    expect(more).to_be_visible()
    assert "+5" in more.inner_text()


def test_s2_no_extra_lines_hides_the_footer_and_caps_client_side(karaoke_app):
    ten = "\n".join(f"l{i}" for i in range(10))
    # Server says 0 extra but ships 10 lines: the client still caps to 8
    # and reports the 2 it cut itself (defence in depth, A2).
    harness, page, _ = _card(karaoke_app, [_with({"tool_input": ten,
                                                  "tool_input_extra_lines": 0, "options": []})])
    pre = page.locator("#hook-permission-input")
    assert pre.text_content() == "\n".join(f"l{i}" for i in range(8))
    assert "+2" in page.locator("#hook-permission-more").inner_text()


def test_s2_legacy_payload_without_tool_input_keeps_the_old_card(karaoke_app):
    harness, page, _ = _card(karaoke_app, [HELD])
    expect(page.locator("#hook-permission-input")).to_be_hidden()
    expect(page.locator("#hook-permission-more")).to_be_hidden()
    expect(page.locator("#hook-permission-what")).to_contain_text("echo hook-probe")
    expect(page.locator("#hp-allow")).to_be_visible()
    expect(page.locator("#hp-deny")).to_be_visible()
    assert page.locator("#hook-permission .hp-option").count() == 0


def test_s3_markup_in_tool_input_and_options_is_inert(karaoke_app):
    evil = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script>'
    item = _with({
        "tool_input": "command: " + evil,
        "tool_input_extra_lines": 0,
        "options": [
            {"id": "1", "label": evil, "description": "<b>desc</b>", "decision": "allow"},
        ],
    })
    harness, page, _ = _card(karaoke_app, [item])
    expect(page.locator("#hook-permission .hp-option")).to_have_count(1)
    assert page.locator("#hook-permission img, #hook-permission script, #hook-permission b").count() == 0
    assert page.evaluate("() => String(window.__pwned)") == "undefined"
    expect(page.locator("#hook-permission-input")).to_contain_text("<script>")
    expect(page.locator("#hook-permission .hp-option")).to_contain_text("<img src=x")
    expect(page.locator("#hook-permission .hp-option-desc")).to_have_text("<b>desc</b>")


OPTIONS_BOTH = [
    {"id": "1", "label": "Sí, ejecutar", "description": "Runs the command once", "decision": "allow"},
    {"id": "2", "label": "No, parar", "description": None, "decision": "deny"},
]


def test_s4_option_buttons_are_44px_and_replace_the_pair_when_both_are_covered(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_with({"tool_input": "ls -la", "options": OPTIONS_BOTH})])
    assert page.locator("#hook-permission-binary").is_hidden()
    assert page.locator("#hp-allow").is_hidden() and page.locator("#hp-deny").is_hidden()
    for viewport in VIEWPORTS:
        page.set_viewport_size(viewport)
        rects = _rects(page, "#hook-permission .hp-option")
        assert [r["text"].split("\n")[0] for r in rects] == ["Sí, ejecutar", "No, parar"]
        for rect in rects:
            assert rect["h"] >= 44 and rect["w"] >= 44, (viewport, rect)
    # The option's own decision is what goes on the wire — once the guard is past.
    _answer_route(harness)
    page.wait_for_timeout(450)
    page.locator("#hook-permission .hp-option").nth(1).click()
    expect(page.locator("#toast")).to_contain_text("Permiso rechazado", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1
    assert json.loads(posts[0].post_data) == {"decision": "deny"}


def test_s4_no_options_keeps_the_binary_pair(karaoke_app):
    harness, page, _ = _card(karaoke_app, [_with({"tool_input": "ls", "tool_input_extra_lines": 0, "options": []})])
    assert page.locator("#hook-permission-binary").is_visible()
    assert page.locator("#hook-permission .hp-option").count() == 0
    for viewport in VIEWPORTS:
        page.set_viewport_size(viewport)
        for rect in _rects(page, "#hp-allow, #hp-deny"):
            assert rect["h"] >= 44 and rect["w"] >= 44, (viewport, rect)


def test_s4_option_without_decision_is_disabled_and_the_pair_stays(karaoke_app):
    item = _with({"options": [
        {"id": "1", "label": "Tal vez", "description": None, "decision": None},
        {"id": "2", "label": "Sí", "description": None, "decision": "allow"},
    ]})
    harness, page, _ = _card(karaoke_app, [item])
    buttons = page.locator("#hook-permission .hp-option")
    expect(buttons).to_have_count(2)
    expect(buttons.nth(0)).to_be_disabled()
    assert buttons.nth(0).get_attribute("data-decision") in (None, "", "null")
    expect(buttons.nth(1)).to_be_enabled()
    # Only `allow` is covered by the options: the operator must keep a deny path.
    assert page.locator("#hook-permission-binary").is_visible()
    expect(page.locator("#hook-permission-option-hint")).to_be_visible()
    _answer_route(harness)
    page.wait_for_timeout(450)
    buttons.nth(0).click(force=True)  # a forced tap on the disabled button decides nothing
    assert _answer_posts(harness) == []


def test_s5_first_tap_after_appear_is_ignored_with_zero_posts_and_says_so(karaoke_app):
    harness, page, _ = _card(karaoke_app, [HELD])
    _answer_route(harness)
    page.locator("#hp-allow").click()
    note = page.locator("#hook-permission-note")
    expect(note).to_be_visible()
    assert note.get_attribute("role") == "status"
    assert "otra vez" in note.inner_text()
    assert _answer_posts(harness) == [], "the guarded tap must not reach the network"
    expect(page.locator("#hook-permission")).to_be_visible()
    assert "Permiso concedido" not in page.locator("#toast").inner_text()
    # Past 400 ms the same button answers.
    page.wait_for_timeout(450)
    page.locator("#hp-allow").click()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and json.loads(posts[0].post_data) == {"decision": "allow"}


def test_s5_guard_rearms_when_the_top_hold_changes(karaoke_app):
    other = dict(HELD, request_id="hp-second", tool_name="Edit", summary="file: x.py")
    harness, page, state = _card(karaoke_app, [HELD])
    _answer_route(harness, "hp-second")
    page.wait_for_timeout(450)  # the first card is past its guard
    state["pending"] = [other]
    expect(page.locator("#hook-permission-what")).to_contain_text("Edit", timeout=10000)
    page.locator("#hp-allow").click()  # lands within 400 ms of the swap
    expect(page.locator("#hook-permission-note")).to_be_visible()
    assert _answer_posts(harness) == []
    page.wait_for_timeout(450)
    page.locator("#hp-allow").click()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    posts = _answer_posts(harness)
    assert len(posts) == 1 and posts[0].url.endswith("/hook/permissions/hp-second/answer")


def test_s5_guard_note_clears_once_a_real_answer_goes_through(karaoke_app):
    harness, page, _ = _card(karaoke_app, [HELD])
    _answer_route(harness)
    page.locator("#hp-allow").click()
    expect(page.locator("#hook-permission-note")).to_be_visible()
    page.wait_for_timeout(450)
    page.locator("#hp-allow").click()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    expect(page.locator("#hook-permission-note")).to_be_hidden()


def test_s6_failed_post_keeps_the_card_reenables_and_shows_the_error(karaoke_app):
    # P132-67: a destructive tool_input ("rm -rf build") now earns the
    # 1.5 s hold gate; this test is about the S6 error note, so it uses a
    # benign command. The destructive path (hold -> failed POST -> the
    # gated button re-enabled and retryable) lives in
    # test_hold_to_approve.py.
    harness, page, _ = _card(karaoke_app, [_with({"tool_input": "make build", "options": OPTIONS_BOTH})])
    _answer_route(harness, body={"detail": "brain says no"}, status=500)
    page.wait_for_timeout(450)
    buttons = page.locator("#hook-permission .hp-option")
    buttons.nth(0).click()
    note = page.locator("#hook-permission-note")
    expect(note).to_be_visible()
    assert note.get_attribute("role") in ("alert", "status")
    assert "brain says no" in note.inner_text()
    assert "Sí, ejecutar" in note.inner_text(), "the note names the attempted option"
    # No fake OK, no vanishing card, buttons usable again.
    assert "Permiso concedido" not in page.locator("#toast").inner_text()
    expect(page.locator("#hook-permission")).to_be_visible()
    expect(buttons.nth(0)).to_be_enabled()
    assert _answer_posts(harness) and len(_answer_posts(harness)) == 1


def test_s6_network_error_and_403_leave_a_note_on_the_binary_card(karaoke_app):
    harness, page, _ = _card(karaoke_app, [HELD])
    page.route("**/hook/permissions/*/answer", lambda route: route.abort())
    page.wait_for_timeout(450)
    page.locator("#hp-allow").click()
    note = page.locator("#hook-permission-note")
    expect(note).to_be_visible()
    assert "sin conexión" in note.inner_text() and "Permitir" in note.inner_text()
    expect(page.locator("#hp-allow")).to_be_enabled()
    expect(page.locator("#hook-permission")).to_be_visible()
    assert "Permiso concedido" not in page.locator("#toast").inner_text()

    # A page-level route beats the harness's context-level reply: drop it first.
    page.unroute("**/hook/permissions/*/answer")
    harness.respond(f"/hook/permissions/{HELD_ID}/answer", {"detail": "locked"}, method="POST", status=403)
    page.wait_for_timeout(450)
    page.locator("#hp-deny").click()
    expect(note).to_contain_text("empareja este dispositivo", timeout=8000)
    expect(page.locator("#hook-permission")).to_be_visible()
    assert "Permiso rechazado" not in page.locator("#toast").inner_text()


def test_guard_is_400ms_boundary(karaoke_app):
    """The guard window is 400 ms: a tap at ~200 ms is ignored, the same
    tap at ~450 ms later goes through (S5 says 400)."""
    harness, page, _ = _card(karaoke_app, [HELD])
    _answer_route(harness)
    page.wait_for_timeout(200)
    page.locator("#hp-allow").click()
    assert _answer_posts(harness) == []
    page.wait_for_timeout(350)
    page.locator("#hp-allow").click()
    expect(page.locator("#toast")).to_contain_text("Permiso concedido", timeout=8000)
    assert len(_answer_posts(harness)) == 1
