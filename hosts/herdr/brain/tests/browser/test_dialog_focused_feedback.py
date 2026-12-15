"""PN-21 S2: ``feedback.focused`` disables the dialog options with a
cause, in real Chromium.

The focused payload here is the REAL recognizer's output for the codex
notes fixture (``codex-ask-notes.txt``): the adapter seam states
``feedback.focused`` with the cause and strips every answer recipe, so
the card renders the options DISABLED under a stated cause line and
nothing answers — neither a real (disabled) button nor a synthetic
click that reaches the delegated handler. The absent-field
differential: the SAME dialog without the notes box
(``codex-ask.txt``) renders ENABLED buttons with no cause line —
every existing idiom (the wizard stepper included) untouched.
"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import expect

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "dialogs"

VIEWPORT = {"width": 390, "height": 844}

BLOCKED_CODEX = [
    {
        "pane_id": "w1:p7",
        "agent": "codex",
        "agent_status": "blocked",
        "title": "Codex | notas",
        "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444444",
        "focused": True,
        "last_turn": None,
    }
]

FOCUSED_CAUSE = (
    "El campo de notas del agente tiene el foco: ningún botón puede "
    "responder con seguridad. Ciérralo primero en el terminal."
)


def _focused_payload() -> dict:
    from herdr_brain.dialogs import recognize

    screen = (FIXTURES / "codex-ask-notes.txt").read_text(encoding="utf-8")
    model = recognize("codex", screen)
    assert model is not None and not model.unread
    return model.payload()


def _plain_payload() -> dict:
    from herdr_brain.dialogs import recognize

    screen = (FIXTURES / "codex-ask.txt").read_text(encoding="utf-8")
    model = recognize("codex", screen)
    assert model is not None and not model.unread
    return model.payload()


def _view(structured: dict) -> dict:
    return {
        "status": {"active": True, "pane_id": "w1:p7", "agent": "codex",
                   "agent_status": "blocked"},
        "screen": "codex ask",
        "transcript": None,
        "structured": structured,
        "pending": {"detected": True, "kind": "question", "excerpt": "codex ask"},
    }


def _load(karaoke_app, view: dict):
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CODEX)
    harness.respond("/view", view, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/pane/dialog/answer", {"ok": True}, method="POST")
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    return harness, page


def _buttons(page):
    return page.locator("#dialog-buttons button[data-index]")


def answer_posts(harness):
    return [
        r for r in harness.requests
        if r.method == "POST" and r.url.endswith("/pane/dialog/answer")
    ]


def test_the_focused_dialog_renders_disabled_buttons_with_the_cause(karaoke_app):
    harness, page = _load(karaoke_app, _view(_focused_payload()))

    expect(_buttons(page)).to_have_count(2)
    for i in range(2):
        expect(_buttons(page).nth(i)).to_be_disabled()
        expect(_buttons(page).nth(i)).to_have_attribute("aria-disabled", "true")
    # The labels stay readable (the dialog is honest, only disabled).
    expect(_buttons(page).nth(0)).to_contain_text("Tabs (Recommended)")
    expect(_buttons(page).nth(1)).to_contain_text("Spaces")
    # The stated cause, topmost in the page language.
    note = page.locator("#dialog-buttons .dlg-focused-note")
    expect(note).to_be_visible()
    expect(note).to_have_text(FOCUSED_CAUSE)
    assert answer_posts(harness) == []


def test_a_focused_card_answers_nothing_even_on_a_synthetic_click(karaoke_app):
    """The belt: the delegated handler refuses whatever reaches it —
    a synthetic event bypasses the native disabled swallow."""
    harness, page = _load(karaoke_app, _view(_focused_payload()))

    expect(_buttons(page).nth(0)).to_be_disabled()
    page.evaluate(
        """() => {
        const button = document.querySelector('#dialog-buttons button[data-index]');
        button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      }"""
    )
    page.wait_for_timeout(300)
    assert answer_posts(harness) == []


def test_the_same_dialog_without_notes_renders_enabled_and_unchanged(karaoke_app):
    """Absent field: the card renders exactly as before — enabled
    options, no cause line."""
    harness, page = _load(karaoke_app, _view(_plain_payload()))

    expect(_buttons(page)).to_have_count(3)
    for i in range(3):
        expect(_buttons(page).nth(i)).to_be_enabled()
    expect(page.locator("#dialog-buttons .dlg-focused-note")).to_have_count(0)
    assert answer_posts(harness) == []
