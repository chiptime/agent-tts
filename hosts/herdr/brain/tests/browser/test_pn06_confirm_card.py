"""PN-06: the product's own confirmation card replaces the native
``window.confirm`` on every destructive-command guard, in real Chromium.

Fail-closed contract (read every probe as fail-closed): a destructive
send in each of the three places — composer, free-text dialog answer,
new-task launch — opens the OWN card naming the matched rule and the
text, and NOTHING leaves the page until the operator taps the card's
confirm action. Cancel, backdrop dismissal, Escape, a double tap and a
suppressed native dialog all leave the guard closed.

S3 evidence: native dialogs are RECORDED here and every probe asserts
none was ever requested — before PN-06 the same probes opened a native
dialog (and with it auto-dismissed, silently ate the action).

Measured at 390×844 (the phone the milestone names), booting under
``prefers-reduced-motion`` so geometry is read on one settled layout.
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

VIEWPORT = {"width": 390, "height": 844}

DESTRUCTIVE = "rm -rf build"
MATCH_LABEL = "rm -r (borrado recursivo)"

COMPOSER_PANE = [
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

FREE_TEXT_OPTION = {"label": "Escribe tu respuesta", "description": "", "free_text": True}
DIALOG = {
    "agent": "claude",
    "kind": "select",
    "question": "¿Cómo seguimos?",
    "options": [FREE_TEXT_OPTION, {"label": "Cancelar", "description": ""}],
    "fingerprint": "fp-pn06",
    "recipe": "keys",
}
DIALOG_VIEW = {
    "status": {"active": True, "pane_id": "w1:p3", "agent": "claude",
               "agent_status": "blocked"},
    "screen": "dialog",
    "transcript": None,
    "structured": DIALOG,
    "pending": {"detected": True, "kind": "question", "excerpt": "dialog"},
}
DIALOG_PANE = [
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

ROOTS = {
    "roots": [{"path": "/srv/work", "label": "Work"}],
    "recents": [],
    "harnesses": ["claude", "opencode"],
    "spaces": [],
}
RECENT = {"harnesses": [], "sessions": []}


class DialogRecorder:
    """Records every native dialog the page requests. A native dialog on
    any PN-06 path is itself a failure (S1/S3): the own card replaces it."""

    def __init__(self, page):
        self.page = page
        self.messages: list[str] = []
        page.on("dialog", self._on_dialog)

    def _on_dialog(self, dialog):
        self.messages.append(dialog.message)
        dialog.dismiss()

    def assert_none(self):
        assert self.messages == [], (
            "a native dialog was requested; the own card must replace it: "
            + " | ".join(self.messages)
        )


def _record(page):
    return DialogRecorder(page)


def _posts(harness, path):
    return [
        r for r in harness.requests
        if r.method == "POST" and r.url.endswith(path)
    ]


# ── composer ─────────────────────────────────────────────────────────────

@pytest.fixture
def composer(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", COMPOSER_PANE)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    expect(page.locator("#pane-reply")).to_be_visible()
    return harness, page, _record(page)


def _open_card(page):
    page.locator("#pane-reply-input").fill(DESTRUCTIVE)
    page.locator("#pane-reply-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()


def test_composer_destructive_shows_own_card_without_native_dialog(composer):
    """S1+S3: the destructive send opens the OWN card naming the rule and
    the text, and never requests a native dialog."""
    harness, page, dialogs = composer
    _open_card(page)
    dialogs.assert_none()
    card = page.locator("#confirm-card")
    expect(card).to_contain_text(MATCH_LABEL)
    expect(card).to_contain_text(DESTRUCTIVE)
    assert _posts(harness, "/pane/reply") == []


def test_composer_cancel_sends_nothing_and_reports_it(composer):
    """S1: cancel closes the card, sends nothing and the status line says
    nothing was sent."""
    harness, page, dialogs = composer
    _open_card(page)
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    dialogs.assert_none()
    assert _posts(harness, "/pane/reply") == []
    expect(page.locator("#pane-reply-input")).to_have_value(DESTRUCTIVE)
    expect(page.locator("#toast")).to_contain_text("Nada enviado")


def test_composer_confirm_sends_the_reply_exactly_once(composer):
    """S1+S5: the confirm tap sends the unchanged composer text once."""
    harness, page, dialogs = composer
    _open_card(page)
    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ) as captured:
        page.locator("#confirm-card .cf-send").click()
    assert json.loads(captured.value.post_data) == {
        "pane_id": "w1:p2", "text": DESTRUCTIVE,
    }
    dialogs.assert_none()
    page.wait_for_timeout(300)
    assert len(_posts(harness, "/pane/reply")) == 1
    expect(page.locator("#pane-reply-input")).to_have_value("")


def test_composer_confirm_double_tap_sends_once(composer):
    """S1: a double tap on the confirm action sends exactly once."""
    harness, page, dialogs = composer
    _open_card(page)
    page.locator("#confirm-card .cf-send").dblclick()
    page.wait_for_timeout(300)
    assert len(_posts(harness, "/pane/reply")) == 1
    assert json.loads(_posts(harness, "/pane/reply")[0].post_data) == {
        "pane_id": "w1:p2", "text": DESTRUCTIVE,
    }
    dialogs.assert_none()


def test_composer_escape_dismissal_sends_nothing(composer):
    """S1: dismissing the card (Escape) leaves the guard closed."""
    harness, page, dialogs = composer
    _open_card(page)
    page.keyboard.press("Escape")
    expect(page.locator("#confirm-card")).not_to_be_visible()
    dialogs.assert_none()
    assert _posts(harness, "/pane/reply") == []
    expect(page.locator("#toast")).to_contain_text("Nada enviado")


def test_composer_enter_never_confirms(composer):
    """S1: the card needs its explicit tap — Enter never confirms."""
    harness, page, dialogs = composer
    _open_card(page)
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    dialogs.assert_none()
    assert _posts(harness, "/pane/reply") == []
    expect(page.locator("#confirm-card")).to_be_visible()


def test_composer_card_controls_inside_viewport_and_44px(composer):
    """S2: at 390×844 the card and its two actions sit inside the
    viewport with a hit area of at least 44×44 CSS px."""
    _, page, _ = composer
    _open_card(page)
    geo = page.evaluate(
        """() => {
          const card = document.getElementById('confirm-card');
          const box = card.getBoundingClientRect();
          const ctrls = [...card.querySelectorAll('button')].map(b => {
            const r = b.getBoundingClientRect();
            return {label: b.className, w: r.width, h: r.height,
                    top: r.top, bottom: r.bottom, left: r.left, right: r.right};
          });
          return {vw: window.innerWidth, vh: window.innerHeight,
                  card: {top: box.top, bottom: box.bottom,
                         left: box.left, right: box.right}, ctrls};
        }"""
    )
    assert geo["card"]["top"] >= 0 and geo["card"]["left"] >= 0
    assert geo["card"]["bottom"] <= geo["vh"] and geo["card"]["right"] <= geo["vw"]
    for ctrl in geo["ctrls"]:
        assert ctrl["w"] >= 44 and ctrl["h"] >= 44, ctrl
        assert ctrl["top"] >= 0 and ctrl["bottom"] <= geo["vh"]
    print("PN06_CARD_LAYOUT", geo)


# ── free-text dialog answer ──────────────────────────────────────────────

@pytest.fixture
def dialog_card(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", DIALOG_PANE)
    harness.respond("/view", DIALOG_VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/pane/dialog/answer", {"ok": True, "option": 0}, method="POST")
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    expect(page.locator("#dialog-buttons")).to_be_visible()
    return harness, page, _record(page)


def _open_dialog_editor(page):
    page.locator('#dialog-buttons button[data-free-text="1"]').click()
    expect(page.locator("input[data-free-text-input]")).to_be_visible()


def test_dialog_free_text_destructive_card_flow(dialog_card):
    """S1: the free-text answer rides the same card — cancel sends
    nothing and says so; confirm sends the answer exactly once."""
    harness, page, dialogs = dialog_card

    _open_dialog_editor(page)
    page.locator("input[data-free-text-input]").fill("git push --force")
    page.locator("button[data-free-text-send]").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    dialogs.assert_none()
    assert _posts(harness, "/pane/dialog/answer") == []

    # Cancel: nothing sent, the dialog status line says so.
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    assert _posts(harness, "/pane/dialog/answer") == []
    expect(page.locator("#dialog-status")).to_contain_text("Nada enviado")
    expect(page.locator("input[data-free-text-input]")).to_be_visible()

    # Confirm: the answer leaves exactly once, uncensored.
    page.locator("button[data-free-text-send]").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    with page.expect_request(
        lambda r: r.url.endswith("/pane/dialog/answer") and r.method == "POST"
    ) as captured:
        page.locator("#confirm-card .cf-send").click()
    body = json.loads(captured.value.post_data)
    assert body["text"] == "git push --force"
    assert body["option"] == 0
    page.wait_for_timeout(200)
    assert len(_posts(harness, "/pane/dialog/answer")) == 1
    dialogs.assert_none()


# ── new-task launch ──────────────────────────────────────────────────────

@pytest.fixture
def launch_sheet(karaoke_app):
    harness = karaoke_app()
    harness.respond("/session/roots", ROOTS)
    harness.respond("/sessions/recent", RECENT, query=("harness",))
    harness.respond("/session/new", {"ok": True, "result": "Panel creado"}, method="POST")
    harness.page.emulate_media(reduced_motion="reduce")
    harness.load()
    harness.page.set_viewport_size(VIEWPORT)
    page = harness.page
    page.click("#pane-picker")
    page.wait_for_function(
        "() => document.getElementById('conv-sheet').classList.contains('open')"
    )
    page.click("#conv-new")
    page.wait_for_function(
        "() => document.getElementById('new-sheet').classList.contains('open')"
    )
    page.select_option("#new-harness", "claude")
    page.click("#new-folders button.ns-folder[data-path='/srv/work']")
    return harness, page, _record(page)


def test_new_task_destructive_card_flow(launch_sheet):
    """S1: the new-task launch rides the same card — cancel sends
    nothing; confirm launches exactly once."""
    harness, page, dialogs = launch_sheet
    page.fill("#new-task", DESTRUCTIVE)
    page.wait_for_function(
        "() => !document.getElementById('new-launch').disabled"
    )
    page.click("#new-launch")
    expect(page.locator("#confirm-card")).to_be_visible()
    dialogs.assert_none()
    assert _posts(harness, "/session/new") == []

    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    assert _posts(harness, "/session/new") == []
    expect(page.locator("#toast")).to_contain_text("Nada enviado")

    # The sheet stayed open; the same form still launches after cancel.
    page.click("#new-launch")
    expect(page.locator("#confirm-card")).to_be_visible()
    with page.expect_request(
        lambda r: r.url.endswith("/session/new") and r.method == "POST"
    ) as captured:
        page.locator("#confirm-card .cf-send").click()
    assert json.loads(captured.value.post_data)["task"] == DESTRUCTIVE
    page.wait_for_timeout(200)
    assert len(_posts(harness, "/session/new")) == 1
    dialogs.assert_none()
