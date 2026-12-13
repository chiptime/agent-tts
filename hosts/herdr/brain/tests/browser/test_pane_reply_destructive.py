"""The destructive-command guard on the typed reply (destructive guard).

``POST /pane/reply`` types into a real terminal, so a reply matching one of
the reviewed destructive patterns (``static/destructive.js``) needs a second,
explicit confirmation before it is sent. An ordinary reply keeps the single
tap. The guard runs on the final composer text at send time, so typed and
dictated text take the same path.

PN-06 moved the confirmation to the product's OWN card
(``static/confirm.js``): the send tap arms the action, the card's confirm
tap is the deliberate second one, and no native ``window.confirm`` is ever
requested (a suppressed native dialog used to eat the action silently).
These tests moved to the new contract: the cancel tap sends nothing, the
confirm tap sends the unchanged payload, and an ordinary reply is
untouched.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

WORKING_AGENT = [
    {
        "pane_id": "w1:p2",
        "agent": "opencode",
        "agent_status": "working",
        "title": "OC | Trabajando",
        "cwd": "/repo",
        "session_id": "ses_test0000session",
        "focused": True,
        "last_turn": None,
    }
]

QUIET_VIEW = {
    "status": {"active": True, "pane_id": "w1:p2", "agent": "opencode", "agent_status": "working"},
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}


def _page(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    return harness, page


def _reply_posts(harness):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith("/pane/reply")]


def test_a_cancelled_confirmation_sends_nothing(karaoke_app):
    """PN-06 contract: the own card opens (never a native dialog) and its
    cancel tap closes the guard — nothing sent, the draft kept."""
    harness, page = _page(karaoke_app)
    dialogs = []

    def dismiss(dialog):
        dialogs.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", dismiss)
    page.locator("#pane-reply-input").fill("rm -rf build")
    page.locator("#pane-reply-send").click()

    expect(page.locator("#confirm-card")).to_be_visible()
    page.wait_for_timeout(300)
    assert dialogs == []  # PN-06: no native dialog is ever requested
    assert _reply_posts(harness) == []
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    page.wait_for_timeout(300)
    assert _reply_posts(harness) == []
    expect(page.locator("#pane-reply-input")).to_have_value("rm -rf build")
    expect(page.locator("#toast")).to_contain_text("Nada enviado")


def test_a_confirmed_confirmation_sends_the_reply_unchanged(karaoke_app):
    """PN-06 contract: the card's confirm tap sends the exact composer
    text, once — the wire shape never changed."""
    harness, page = _page(karaoke_app)
    page.locator("#pane-reply-input").fill("git push --force origin main")
    page.locator("#pane-reply-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()

    with page.expect_request(
        lambda request: request.url.endswith("/pane/reply") and request.method == "POST"
    ) as captured:
        page.locator("#confirm-card .cf-send").click()

    assert json.loads(captured.value.post_data) == {
        "pane_id": "w1:p2", "text": "git push --force origin main",
    }
    expect(page.locator("#pane-reply-input")).to_have_value("")
    page.wait_for_timeout(300)
    assert len(_reply_posts(harness)) == 1


def test_an_ordinary_reply_sends_with_one_tap_and_no_dialog(karaoke_app):
    """Previous behavior holds: an ordinary reply never opens the card."""
    harness, page = _page(karaoke_app)
    dialogs = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    page.locator("#pane-reply-input").fill("run the tests please")

    with page.expect_request(
        lambda request: request.url.endswith("/pane/reply") and request.method == "POST"
    ) as captured:
        page.locator("#pane-reply-send").click()

    assert json.loads(captured.value.post_data) == {"pane_id": "w1:p2", "text": "run the tests please"}
    assert dialogs == []
    assert len(_reply_posts(harness)) == 1
    assert page.locator("#confirm-card").count() == 0
