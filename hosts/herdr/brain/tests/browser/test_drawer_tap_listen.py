"""Call history drawer tap-to-listen CSS affordances and audio-only activation."""

import pytest
from playwright.sync_api import expect


def _open_drawer_with_rendered_turns(karaoke_app, *, with_speech=True):
    user_turn = {"role": "user", "text": "User question.", "ts": "2026-01-01T00:00:00Z"}
    brain_turn = {
        "role": "brain",
        "text": "First sentence. Second sentence. See link and code.",
        "ts": "2026-01-01T00:00:01Z",
    }
    harness = karaoke_app(history=[user_turn, brain_turn])
    if not with_speech:
        harness.context.add_init_script(
            "Object.defineProperty(window, 'speechSynthesis', {get: () => undefined})"
        )
    harness.respond(
        "/call-history/rendered",
        {
            "turns": [
                {
                    "turn_id": "t0",
                    "role": "user",
                    "text": user_turn["text"],
                    "ts": user_turn["ts"],
                    "html": (
                        '<p><span class="tts-sent" data-sent-idx="0">User question.</span></p>'
                    ),
                    "map": {"contract": "reader-pipeline/anchors@1", "total_sents": 1},
                },
                {
                    "turn_id": "t1",
                    "role": "assistant",
                    "text": brain_turn["text"],
                    "ts": brain_turn["ts"],
                    "html": (
                        '<p><span class="tts-sent" data-sent-idx="0">First sentence.</span> '
                        '<span class="tts-sent" data-sent-idx="1">Second sentence.</span> '
                        '<span class="tts-sent" data-sent-idx="2">See '
                        '<a href="https://fixture.invalid/read" rel="noopener noreferrer">link</a> and '
                        '<code>code</code>.</span></p>'
                    ),
                    "map": {"contract": "reader-pipeline/anchors@1", "total_sents": 3},
                },
            ],
            "has_more": False,
        },
        query=("before", "limit"),
    )
    page = harness.load().page
    page.evaluate(
        """() => {
            const drawer = document.getElementById('call-drawer');
            drawer.classList.add('open');
            drawer.removeAttribute('inert');
        }"""
    )
    page.locator("#conversation .turn.brain .reader-content .tts-sent").first.wait_for(
        state="visible"
    )
    return harness, page


def test_drawer_sentence_css_affordances_and_geometry(karaoke_app):
    harness, page = _open_drawer_with_rendered_turns(karaoke_app)

    # Direct-child raw body stays hidden while formatted reader sentences render with nonzero box.
    raw_display = page.locator("#conversation .turn.brain > span:not(.who)").evaluate(
        "el => getComputedStyle(el).display"
    )
    assert raw_display == "none"

    brain_sent = page.locator('#conversation .turn.brain .reader-content .tts-sent[data-sent-idx="1"]')
    box = brain_sent.bounding_box()
    assert box is not None and box["width"] > 0 and box["height"] > 0

    # Actual drawer assistant sentence controls expose pointer cursor and focus-visible outline.
    assert brain_sent.get_attribute("role") == "button"
    assert brain_sent.get_attribute("tabindex") == "0"
    assert brain_sent.evaluate("el => getComputedStyle(el).cursor") == "pointer"

    brain_sent.focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    assert brain_sent.evaluate("el => el === document.activeElement")
    assert brain_sent.evaluate("el => getComputedStyle(el).outlineStyle") != "none"
    assert brain_sent.evaluate("el => parseFloat(getComputedStyle(el).outlineWidth)") > 0

    # User turn sentences are never promoted to button controls or styled with pointer cursor.
    user_sent = page.locator("#conversation .turn.user .reader-content .tts-sent").first
    assert user_sent.get_attribute("role") is None
    assert user_sent.get_attribute("tabindex") is None
    assert user_sent.evaluate("el => getComputedStyle(el).cursor") != "pointer"

    # Native link inside assistant reader content is not turned into a sentence button control.
    link = page.locator("#conversation .turn.brain .reader-content a").first
    assert link.get_attribute("role") is None


def test_drawer_tap_browser_speech_audio_only(karaoke_app):
    harness, page = _open_drawer_with_rendered_turns(karaoke_app, with_speech=True)
    brain_sent = page.locator('#conversation .turn.brain .reader-content .tts-sent[data-sent-idx="1"]')

    assert brain_sent.get_attribute("aria-pressed") == "false"
    brain_sent.click()

    expect(page.locator("#tts-bar")).to_have_class("tts-open")
    expect(page.locator("#tts-status-text")).to_contain_text("Frase 2 de 3")
    assert "/tts" not in page.evaluate("() => __karaokeHarness.fetchCalls")

    # Audio-only: no aria-pressed, tts-selected, or karaoke-active state mutation.
    assert brain_sent.get_attribute("aria-pressed") == "false"
    assert page.locator("#conversation .tts-selected, #conversation .karaoke-active").count() == 0


def test_drawer_tap_server_fallback_single_request_and_suffix(karaoke_app):
    harness, page = _open_drawer_with_rendered_turns(karaoke_app, with_speech=False)
    reply = harness.queue_tts(audio_url="/audio/drawer-tap.mp3")
    brain_sent = page.locator('#conversation .turn.brain .reader-content .tts-sent[data-sent-idx="1"]')

    brain_sent.click()
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/tts')")

    tts_requests = [r for r in harness.requests if r.url.endswith("/tts")]
    assert len(tts_requests) == 1
    assert reply.request.post_data_json == {"text": "Second sentence. See link and code."}
    assert brain_sent.get_attribute("aria-pressed") == "false"
    assert page.locator("#conversation .tts-selected, #conversation .tts-active, #conversation .karaoke-active").count() == 0


@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_drawer_keyboard_activation_replays_expected_suffix(karaoke_app, key):
    harness, page = _open_drawer_with_rendered_turns(karaoke_app, with_speech=True)
    reply = harness.queue_tts(audio_url="/audio/drawer-key.mp3")
    brain_sent = page.locator('#conversation .turn.brain .reader-content .tts-sent[data-sent-idx="1"]')

    brain_sent.focus()
    brain_sent.press(key)
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/tts')")

    tts_requests = [r for r in harness.requests if r.url.endswith("/tts")]
    assert len(tts_requests) == 1
    assert reply.request.post_data_json == {"text": "Second sentence. See link and code."}
    assert brain_sent.get_attribute("aria-pressed") == "false"


@pytest.mark.parametrize("operation", ["link", "code", "user", "selection", "modified", "double", "longpress"])
def test_drawer_native_controls_and_operations_do_not_trigger_audio(karaoke_app, operation):
    harness, page = _open_drawer_with_rendered_turns(karaoke_app, with_speech=False)
    brain_sent = page.locator('#conversation .turn.brain .reader-content .tts-sent[data-sent-idx="1"]')

    if operation == "link":
        harness.context.route(
            "https://fixture.invalid/read", lambda route: route.fulfill(body="fixture link")
        )
        with page.expect_popup() as popup:
            page.locator("#conversation .turn.brain .reader-content a").first.click()
        popup.value.close()
    elif operation == "code":
        page.locator("#conversation .turn.brain .reader-content code").first.click()
    elif operation == "user":
        page.locator("#conversation .turn.user .reader-content .tts-sent").first.click()
    elif operation == "selection":
        brain_sent.evaluate(
            """el => {
                const range = document.createRange();
                range.selectNodeContents(el);
                getSelection().removeAllRanges();
                getSelection().addRange(range);
                el.click();
            }"""
        )
    elif operation == "modified":
        brain_sent.click(modifiers=["Control"])
    elif operation == "double":
        brain_sent.dispatch_event("click", {"detail": 2, "button": 0})
    elif operation == "longpress":
        brain_sent.click(delay=600)

    page.wait_for_timeout(150)
    assert "/tts" not in page.evaluate("() => __karaokeHarness.fetchCalls")
    assert not page.locator("#tts-bar").evaluate("el => el.classList.contains('tts-open')")
    assert not harness.page_errors
