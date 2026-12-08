"""The PWA's dialog buttons, in real Chromium (S2).

A RECOGNIZED dialog renders as native buttons above the manual keypad:
text nodes only, so an injection-looking label stays literal. A tap
posts the exact answer payload to POST /pane/dialog/answer and shows
the outcome. A dialog the server could NOT read renders the explicit
"cannot read" card and keeps the keypad. The keypad itself gains the
digit row.
"""

from __future__ import annotations

import json
import time

import pytest
from playwright.sync_api import expect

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

STRUCTURED = {
    "agent": "claude",
    "kind": "select",
    "question": "¿Qué fruta quieres?",
    "options": [
        {"label": "Manzana", "description": "la roja"},
        {"label": "Pera", "description": ""},
    ],
    "fingerprint": "fp-abc123",
    "recipe": "keys",
}

EVIL_STRUCTURED = {
    **STRUCTURED,
    "question": '¿<img src=x onerror="window.__pwned=1">?',
    "options": [
        {"label": '<script>window.__pwned=1</script>', "description": "<b>no</b>"},
        {"label": '"><svg onload="window.__pwned=1">', "description": ""},
    ],
}

UNREAD = {"unread": True, "agent": "grok", "detail": "parked card"}

VIEW = {
    "status": {"active": True, "pane_id": "w1:p3", "agent": "claude",
               "agent_status": "blocked"},
    "screen": "Which fruit?",
    "transcript": None,
    "structured": STRUCTURED,
    "pending": {"detected": True, "kind": "question", "excerpt": "Which fruit?"},
}


def _load(karaoke_app, herd=None, view=None):
    harness = karaoke_app()
    harness.respond("/herd", herd or BLOCKED_CLAUDE)
    harness.respond("/view", view or VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    return harness.load()


def test_recognized_dialog_renders_one_button_per_option(karaoke_app):
    page = _load(karaoke_app).page

    expect(page.locator("#dialog-buttons")).to_be_visible()
    buttons = page.locator("#dialog-buttons button")
    expect(buttons).to_have_count(2)
    expect(buttons.nth(0)).to_contain_text("Manzana")
    expect(buttons.nth(0)).to_contain_text("la roja")
    expect(buttons.nth(1)).to_contain_text("Pera")


def test_tap_posts_the_exact_answer_payload_and_shows_the_outcome(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/pane/dialog/answer", {"ok": True, "option": 1}, method="POST")
    page = harness.load().page

    with page.expect_request(
        lambda request: request.url.endswith("/pane/dialog/answer")
        and request.method == "POST"
    ) as captured:
        page.locator("#dialog-buttons button").nth(1).click()

    assert json.loads(captured.value.post_data) == {
        "pane_id": "w1:p3", "fingerprint": "fp-abc123", "option": 1,
    }
    expect(page.locator("#dialog-status")).to_contain_text("Respondido: Pera")


def test_a_changed_dialog_shows_the_race_refusal(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond(
        "/pane/dialog/answer",
        {"detail": "El diálogo cambió antes de responder; nada se envió."},
        method="POST",
        status=409,
    )
    page = harness.load().page

    page.locator("#dialog-buttons button").nth(0).click()

    expect(page.locator("#dialog-status")).to_contain_text("cambió")
    expect(page.locator("#dialog-status")).to_contain_text("teclado")


def test_unknown_dialog_shows_the_card_and_keeps_the_keypad(karaoke_app):
    view = {**VIEW, "structured": UNREAD}
    page = _load(karaoke_app, view=view).page

    expect(page.locator("#dialog-unread")).to_be_visible()
    expect(page.locator("#dialog-unread")).to_contain_text("No puedo leer este diálogo")
    expect(page.locator("#dialog-buttons")).to_be_hidden()
    expect(page.locator("#pane-keys")).to_be_visible()


def test_injection_looking_labels_stay_literal_text(karaoke_app):
    view = {**VIEW, "structured": EVIL_STRUCTURED}
    page = _load(karaoke_app, view=view).page

    expect(page.locator("#dialog-buttons button")).to_have_count(2)
    # The markup never executes: the label renders as literal text.
    assert page.evaluate("() => window.__pwned") is None
    expect(page.locator("#dialog-buttons button").nth(0)).to_contain_text("<script>")


def test_the_keypad_gains_the_digit_row(karaoke_app):
    page = _load(karaoke_app).page

    keys = page.evaluate(
        "() => [...document.querySelectorAll('#pane-keys button')].map(b => b.dataset.key)"
    )
    assert keys == [
        "left", "right", "up", "down", "tab", "esc", "enter",
        "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
    ]


def test_a_digit_tap_posts_that_digit(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/pane/keys", {"ok": True}, method="POST")
    page = harness.load().page

    with page.expect_request(
        lambda request: request.url.endswith("/pane/keys") and request.method == "POST"
    ) as captured:
        page.locator('#pane-keys button[data-key="3"]').click()

    assert json.loads(captured.value.post_data) == {"pane_id": "w1:p3", "keys": ["3"]}


# POST-06B: the REAL Claude Code v2.1.328 multiselect (the shape
# fixtures/dialogs/claude-multi-v21328.txt pins server-side). Four
# checkbox rows plus the UNNUMBERED Submit row the walk commits on.
MULTI_V2 = {
    "agent": "claude",
    "kind": "multiselect",
    "question": "¿Qué tipos de pruebas quieres ejecutar en este repo?",
    "options": [
        {
            "label": "Engine (pytest)",
            "description": "Tests del motor TTS Python en engine/",
            "checked": False,
        },
        {
            "label": "Herdr Brain",
            "description": "Tests unitarios/API y JS de hosts/herdr/brain",
            "checked": False,
        },
        {
            "label": "TTS plugin (Bash)",
            "description": "Suite Bash de hosts/herdr/tts-plugin",
            "checked": False,
        },
        {"label": "Type something", "description": "", "checked": False},
        {"label": "Submit", "description": "", "checked": None},
    ],
    "fingerprint": "fp-multi-v2",
    "recipe": "keys",
}

VIEW_MULTI = {
    "status": {"active": True, "pane_id": "w1:p3", "agent": "claude",
               "agent_status": "blocked"},
    "screen": "multiselect",
    "transcript": None,
    "structured": MULTI_V2,
    "pending": {"detected": True, "kind": "question", "excerpt": "multiselect"},
}


def _view_reads(harness):
    return [r for r in harness.requests if r.url.endswith("/view")]


def _wait_for_view_reads(harness, minimum):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if len(_view_reads(harness)) >= minimum:
            return
        harness.page.wait_for_timeout(250)
    pytest.fail("the PWA never re-read /view")


def test_multiselect_marks_follow_the_agent_repaint(karaoke_app):
    """The v2.1.328 dialog flips ``[ ]``→``[✔]`` WITHOUT moving the
    fingerprint (POST-06 pins that invariance on purpose), so the card
    must re-sync its marks from every re-read — a box the AGENT checked
    shows checked even though the dialog identity never changed."""
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW_MULTI, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    page = harness.load().page

    reads = len(_view_reads(harness))
    engine = page.locator('#dialog-buttons button[data-index="0"]')
    expect(engine).to_have_attribute("aria-pressed", "false")

    flipped = {
        **MULTI_V2,
        "options": [
            {**MULTI_V2["options"][0], "checked": True},
            *MULTI_V2["options"][1:],
        ],
    }
    harness.respond(
        "/view", {**VIEW_MULTI, "structured": flipped}, query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)

    expect(engine).to_have_attribute("aria-pressed", "true")


def test_multiselect_local_edit_survives_a_same_fingerprint_repaint(karaoke_app):
    """Per-box merge (doc S2/S9): a box the user tapped keeps its mark
    on the next same-fingerprint re-read, while untouched boxes follow
    the agent."""
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW_MULTI, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    page = harness.load().page

    reads = len(_view_reads(harness))
    engine = page.locator('#dialog-buttons button[data-index="0"]')
    herdr = page.locator('#dialog-buttons button[data-index="1"]')
    herdr.click()  # local mark, nothing posted
    expect(herdr).to_have_attribute("aria-pressed", "true")

    flipped = {
        **MULTI_V2,
        "options": [
            {**MULTI_V2["options"][0], "checked": True},
            *MULTI_V2["options"][1:],
        ],
    }
    harness.respond(
        "/view", {**VIEW_MULTI, "structured": flipped}, query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)

    expect(engine).to_have_attribute("aria-pressed", "true")
    expect(herdr).to_have_attribute("aria-pressed", "true")


def test_multiselect_walk_row_renders_disabled(karaoke_app):
    """Doc S7: the unnumbered Submit walk-row (checked null) is not a
    checkbox — a dead checkbox-lookalike would invite a tap that can
    never do anything. The card's own «Enviar selección» is the commit
    affordance; the walk-row stays visible as a disabled row."""
    page = _load(karaoke_app, view=VIEW_MULTI).page

    walk_row = page.locator('#dialog-buttons button[data-index="4"]')
    expect(walk_row).to_be_disabled()
    expect(walk_row).to_contain_text("Submit")
    assert walk_row.get_attribute("aria-pressed") is None
    # Every real checkbox row stays enabled and toggle-styled.
    enabled = page.locator(
        '#dialog-buttons button[data-index]:not([data-index="4"])')
    for index in range(enabled.count()):
        assert enabled.nth(index).is_enabled()


def test_multiselect_tap_posts_nothing_and_submit_posts_the_selection(karaoke_app):
    """Doc S1/S3: a checkbox tap is LOCAL state only — the selection
    reaches the agent ONLY on Submit, as one exact {choices} POST."""
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW_MULTI, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond(
        "/pane/dialog/answer", {"ok": True, "choices": [0, 2]}, method="POST")
    page = harness.load().page

    page.locator('#dialog-buttons button[data-index="0"]').click()
    page.locator('#dialog-buttons button[data-index="2"]').click()
    # A wire-per-tap design (Plan B, out of scope) would have posted by now.
    page.wait_for_timeout(400)
    posts = [r for r in harness.requests
             if r.method == "POST" and r.url.endswith("/pane/dialog/answer")]
    assert posts == []

    with page.expect_request(
        lambda request: request.url.endswith("/pane/dialog/answer")
        and request.method == "POST"
    ) as captured:
        page.locator("#dialog-buttons button[data-submit]").click()

    assert json.loads(captured.value.post_data) == {
        "pane_id": "w1:p3", "fingerprint": "fp-multi-v2", "choices": [0, 2],
    }
