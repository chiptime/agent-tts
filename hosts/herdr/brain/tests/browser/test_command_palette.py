"""Command palette (PN-21 S1): the composer's «/» surface, real DOM.

The palette offers the SAME rows the dock renders (it reads the dock's
own model — the boot /operator/config fetch stays the only source) and
every selection dispatches through the dock's verified paths. Pinned
here with real Chromium:

- typing «/» as the first character opens the palette; other text
  closes it;
- each entry is an honest ≥44 px touch target at 390×844 (rendered
  boundingClientRect, never CSS reading);
- a complete command sends through the verified reply path (the exact
  /pane/reply POST, destructive guard included); an argument-hint
  command only fills the composer (no POST);
- Escape and the transparent backdrop dismiss with ZERO sends;
- a confirm-marked command from the palette opens the card first.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

AGENT = [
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
    "status": {
        "active": True,
        "pane_id": "w1:p2",
        "agent": "opencode",
        "agent_status": "working",
    },
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

CONFIG = {
    "quick_replies": [{"id": "qr1", "label": "Adelante", "text": "sí, continúa"}],
    "commands": [
        {"id": "cmd1", "label": "Compactar", "command": "/compact"},
        {"id": "cmd2", "label": "Buscar", "command": "/grep "},
        {"id": "cmd3", "label": "Reiniciar", "command": "/reboot", "confirm": True},
    ],
    "key_presets": [{"id": "k1", "label": "Reintentar", "keys": ["up", "enter"]}],
    "launchers": [{"id": "l1", "label": "Shell aquí", "no_prompts": True}],
}


def palette_harness(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/operator/config", CONFIG, query=("agent",))
    harness.respond("/operator/claude-commands", {"detail": "no claude commands"},
                    status=404, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.respond("/operator/preset", {"ok": True}, method="POST")
    harness.respond("/operator/launch", {"ok": True}, method="POST")
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    expect(page.locator("#operator-dock")).to_be_visible()
    return harness, page


def reply_posts(harness):
    return [
        r for r in harness.requests
        if r.method == "POST" and urlsplit(r.url).path == "/pane/reply"
    ]


def items(page):
    return page.locator("#cmd-palette .palette-item")


def test_typing_slash_opens_the_palette_with_the_dock_rows(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    expect(page.locator("#cmd-palette")).to_be_hidden()
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    labels = [items(page).nth(i).locator(".palette-label").inner_text()
              for i in range(items(page).count())]
    # The dock's OWN rows, in the dock's own section order.
    assert labels == [
        "Adelante", "Compactar", "Buscar", "Reiniciar", "Reintentar", "Shell aquí",
    ]
    descriptions = [items(page).nth(i).locator(".palette-desc").text_content()
                    for i in range(items(page).count())]
    assert descriptions == [
        "sí, continúa", "/compact", "/grep ", "/reboot", "up+enter",
        "Lanza un programa en el terminal",
    ]


def test_typing_away_from_the_slash_closes_the_palette(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    page.locator("#pane-reply-input").fill("hola")
    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []


def test_filtering_narrows_the_entries(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/comp")
    expect(page.locator("#cmd-palette")).to_be_visible()
    assert items(page).count() == 1
    assert items(page).first.locator(".palette-label").inner_text() == "Compactar"


def test_every_entry_is_at_least_44px_at_the_phone_viewport(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    count = items(page).count()
    assert count >= 5
    for i in range(count):
        box = items(page).nth(i).bounding_box()
        assert box["height"] >= 44, f"entry {i} is {box['height']}px tall"
        assert box["width"] >= 44


def test_a_complete_command_sends_through_the_verified_reply_path(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    items(page).filter(has_text="Compactar").first.click()
    expect(page.locator("#cmd-palette")).to_be_hidden()
    posts = reply_posts(harness)
    assert len(posts) == 1
    body = posts[0].post_data_json
    assert body["pane_id"] == "w1:p2"
    assert body["text"] == "/compact"
    # The send cleared the composer (the reply path's own contract);
    # the clearing lands when the response is processed, so wait for it.
    expect(page.locator("#pane-reply-input")).to_have_value("")


def test_an_argument_hint_command_only_fills_the_composer(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    items(page).filter(has_text="Buscar").first.click()
    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []
    assert page.locator("#pane-reply-input").input_value() == "/grep "


def test_a_confirm_marked_command_from_the_palette_opens_the_card_first(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    items(page).filter(has_text="Reiniciar").first.click()
    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []
    expect(page.locator("#confirm-card")).to_be_visible()
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    assert reply_posts(harness) == []


def test_escape_dismisses_with_zero_sends(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []
    # The draft is kept honestly: the typed text stays.
    assert page.locator("#pane-reply-input").input_value() == "/"


def test_backdrop_tap_dismisses_with_zero_sends(karaoke_app):
    harness, page = palette_harness(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    page.locator("#cmd-palette-backdrop").click(position={"x": 10, "y": 10})
    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []


def test_a_hidden_dock_leaves_nothing_to_open(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/operator/config", {"detail": "none"}, status=404, query=("agent",))
    page = harness.load().page
    expect(page.locator("#operator-dock")).to_be_hidden()
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_hidden()
