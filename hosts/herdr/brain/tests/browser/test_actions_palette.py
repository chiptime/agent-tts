"""Global Actions Palette (P132-52, S1..S6): real DOM in Chromium.

One keyboard / one-tap door to every place the operator can go, built
ONLY from state already in memory (the polled herd, the /session/roots
cache the sheets already filled, the dock's OWN model). Pinned here:

- S1: Ctrl+K opens it from any view without the composer focused; the
  chord stays the field's inside a text field; the header button is a
  ≥44 px target at 390×844 and its aria-expanded is honest;
- S2: the empty query renders the brief's grouped sections from memory
  and opening costs ZERO requests (the page's own periodic beats
  aside) and zero blocked traffic;
- S3: a pane pick runs the conv-sheet's selectAgent path and closes; a
  space pick POSTs /workspace/focus exactly once; views and dock rows
  dispatch through their verified openers;
- S4: Escape / backdrop close with nothing dispatched; a danger or
  confirm row is never the first highlighted row (with only such rows
  nothing is highlighted and Enter does nothing);
- S5: the composer's «/» palette still opens with the dock's rows;
- S6: typed queries filter with palette.js's accent folding («ÑANDÚ»
  matches «Ñandú»), the honest empty state, Arrow/Enter navigation,
  the panel top-anchored and at most 560 px wide.

Runs from hosts/herdr/brain in its own process, under the PN-23 sandbox.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from playwright.sync_api import expect

HERD = [
    {
        "pane_id": "w1:p0", "agent": "opencode", "agent_status": "blocked",
        "title": "OC | Pagos", "cwd": "/repo/pagos", "session_id": "ses_pagos00000000",
        "last_turn_age_s": 600, "last_turn": {"text": "¿apruebo?"},
    },
    {
        "pane_id": "w1:p1", "agent": "claude", "agent_status": "working", "focused": True,
        "title": "OC | Motor", "cwd": "/repo/motor", "session_id": "ses_motor00000000",
        "last_turn_age_s": 120, "last_turn": None,
    },
    {
        "pane_id": "w1:p2", "agent": "codex", "agent_status": "idle",
        "title": "OC | Ñandú migrations", "cwd": "/repo/nandu", "session_id": "ses_nandu00000000",
        "last_turn_age_s": 90000, "last_turn": None,
    },
]

QUIET_VIEW = {
    "status": {
        "active": True,
        "pane_id": "w1:p1",
        "agent": "claude",
        "agent_status": "working",
    },
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

ROOTS = {
    "roots": [{"path": "/srv", "label": "srv"}],
    "recents": [],
    "harnesses": ["claude", "opencode"],
    "spaces": [
        {"workspace_id": "w1", "label": "workspace-01", "cwd": "/srv/s", "inside_roots": True, "focused": True},
        {"workspace_id": "w2", "label": "workspace-02", "cwd": "/srv/t", "inside_roots": True, "focused": False},
    ],
    "mux": {"name": "herdr", "children": ["herdr"]},
}

CONFIG = {
    "quick_replies": [{"id": "qr1", "label": "Adelante", "text": "sí, continúa"}],
    "commands": [
        {"id": "cmd1", "label": "Compactar", "command": "/compact"},
        {"id": "cmd3", "label": "Reiniciar", "command": "/reboot", "confirm": True},
    ],
    "key_presets": [
        {"id": "k1", "label": "Reintentar", "keys": ["up", "enter"]},
        {"id": "k2", "label": "Peligro", "keys": ["ctrl", "c"], "danger": True},
    ],
    "launchers": [{"id": "l1", "label": "Shell aquí", "no_prompts": True}],
}

SECTIONS = ["Te esperan", "Recientes", "Panes", "Espacios", "Vistas y acciones", "Comandos del dock"]

# The page's own periodic beats (the 5 s /herd poll, the pairing card,
# the held-permission card): never the palette's, with or without it.
PERIODIC = {"/herd", "/view", "/hook/permissions", "/devices", "/approval/current",
            "/sent", "/call-history", "/calls", "/build"}


def palette_app(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", HERD)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/session/roots", ROOTS)
    harness.respond("/operator/config", CONFIG, query=("agent",))
    harness.respond("/operator/claude-commands", {"detail": "no claude commands"},
                    status=404, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.respond("/operator/preset", {"ok": True}, method="POST")
    harness.respond("/operator/launch", {"ok": True}, method="POST")
    harness.respond("/workspace/focus", {"ok": True, "workspace_id": "w2"}, method="POST")
    harness.respond("/pane/w1%3Ap1/mirror", {"screen_runs": [], "text": "$ ", "pane_id": "w1:p1"})
    harness.respond("/workspace/tree", {"cwd": "/repo/motor", "entries": []},
                    query=("pane_id", "depth"))
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    expect(page.locator("#operator-dock")).to_be_visible()
    expect(page.locator("#pane-picker-label")).to_have_text("Motor")
    return harness, page


def palette(page):
    return page.locator("#actions-palette")


def rows(page):
    return page.locator("#actions-palette .palette-item")


def current_rows(page):
    return page.locator("#actions-palette .palette-item.palette-current")


def section_titles(page):
    return [node.text_content() for node in page.locator("#actions-palette .palette-section").all()]


def row(page, kind, id_):
    return page.locator(f'#actions-palette .palette-item[data-kind="{kind}"][data-id="{id_}"]')


def labels(page):
    return [rows(page).nth(i).locator(".palette-label").inner_text() for i in range(rows(page).count())]


def posts(harness, path):
    return [r for r in harness.requests
            if r.method == "POST" and urlsplit(r.url).path == path]


def gets(harness, path):
    return [r for r in harness.requests if urlsplit(r.url).path == path]


def open_via_shortcut(page):
    # Nothing focused: the chord arrives at the document, not at a field.
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press("Control+k")
    expect(palette(page)).to_be_visible()


def open_via_button(page):
    page.locator("#actions-palette-btn").click()
    expect(palette(page)).to_be_visible()


def cache_spaces(page):
    """The palette reads the /session/roots cache the sheets fill: the
    conversation sheet's own open fetches it once; Escape closes it
    (its history entry pops — the one close signal that holds on both
    the bottom sheet and the wide rail)."""
    page.locator("#pane-picker").click()
    page.wait_for_function(
        "() => document.querySelectorAll('#conv-spaces button.cs-space').length === 2")
    page.keyboard.press("Escape")
    page.wait_for_function("() => !(history.state && history.state.herdrConvSheet)")
    page.wait_for_timeout(100)  # let the sheet's own on-open reads settle


def assert_no_palette_requests(harness, start):
    window = harness.requests[start:]
    stray = sorted({urlsplit(r.url).path for r in window} - PERIODIC)
    assert stray == [], f"opening the palette requested {stray}"
    assert harness.blocked_requests == []


# ---- S1: the two doors -------------------------------------------------------

def test_ctrl_k_opens_the_palette_from_any_view_without_the_composer_focused(karaoke_app):
    harness, page = palette_app(karaoke_app)
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "false")
    open_via_shortcut(page)
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "true")
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "actions-palette-input"
    # ...from any view: the Files tab too (the spaces were cached first).
    page.keyboard.press("Escape")
    expect(palette(page)).to_be_hidden()
    cache_spaces(page)
    page.locator("#tab-files").click()
    expect(page.locator("#tab-files")).to_have_attribute("aria-selected", "true")
    open_via_shortcut(page)
    assert section_titles(page) == SECTIONS


def test_ctrl_k_inside_a_text_field_belongs_to_the_field(karaoke_app):
    harness, page = palette_app(karaoke_app)
    page.locator("#pane-reply-input").focus()
    page.keyboard.press("Control+k")
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "false")


def test_ctrl_k_in_the_palettes_own_field_closes_it(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_shortcut(page)
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "actions-palette-input"
    page.keyboard.type("mo")
    page.keyboard.press("Control+k")
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "false")
    # The chord never reached the field as text: the query is as typed.
    assert page.locator("#actions-palette-input").input_value() == "mo"


def test_the_header_button_opens_the_palette_and_is_a_44px_target_on_a_phone(karaoke_app):
    harness, page = palette_app(karaoke_app)
    page.set_viewport_size({"width": 390, "height": 844})
    box = page.locator("#actions-palette-btn").bounding_box()
    assert box["height"] >= 44, box
    assert box["width"] >= 44, box
    open_via_button(page)
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "true")
    # Every row is an honest touch target at the phone viewport.
    assert rows(page).count() >= 10
    for i in range(rows(page).count()):
        rbox = rows(page).nth(i).bounding_box()
        assert rbox["height"] >= 44, f"row {i} is {rbox['height']}px tall"
    # The top-anchored sheet covers the header on a phone: the backdrop
    # is the touch way out, and the trigger's state follows.
    page.locator("#actions-palette-backdrop").click(position={"x": 20, "y": 800})
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "false")
    # The button toggles it open again.
    open_via_button(page)
    page.keyboard.press("Escape")
    expect(palette(page)).to_be_hidden()


# ---- S2: grouped, pre-typed, zero requests ------------------------------------

def test_pre_typed_sections_render_from_memory_with_zero_new_requests(karaoke_app):
    harness, page = palette_app(karaoke_app)
    cache_spaces(page)
    start = len(harness.requests)
    open_via_button(page)
    assert section_titles(page) == SECTIONS
    # «Te esperan»: exactly the blocked pane.
    waiting = page.locator('#actions-palette .palette-item[data-kind="pane"][data-section="waiting"]')
    assert waiting.count() == 1
    assert waiting.first.get_attribute("data-id") == "w1:p0"
    # «Recientes»: most recent first; the old pane is not recent.
    recent = page.locator('#actions-palette .palette-item[data-kind="pane"][data-section="recent"]')
    assert [recent.nth(i).get_attribute("data-id") for i in range(recent.count())] == ["w1:p1", "w1:p0"]
    panes = page.locator('#actions-palette .palette-item[data-kind="pane"][data-section="panes"]')
    assert [panes.nth(i).locator(".palette-label").inner_text() for i in range(panes.count())] == [
        "Pagos", "Motor", "Ñandú migrations"]
    assert panes.nth(1).get_attribute("aria-current") == "true"
    spaces = page.locator('#actions-palette .palette-item[data-kind="space"]')
    assert [spaces.nth(i).get_attribute("data-id") for i in range(spaces.count())] == ["w1", "w2"]
    views = page.locator('#actions-palette .palette-item[data-kind="view"]')
    assert [views.nth(i).locator(".palette-label").inner_text() for i in range(views.count())] == [
        "Ficheros", "Terminal", "Historial", "Nueva sesión", "Llamadas", "Pendientes", "Ajustes"]
    # Dock commands keep their paint-only markings.
    commands = page.locator('#actions-palette .palette-item[data-section="commands"]')
    assert commands.count() == 6
    assert page.locator('#actions-palette .palette-item.palette-danger[data-id="k2"]').count() == 1
    assert page.locator('#actions-palette .palette-item.palette-confirm[data-id="cmd3"]').count() == 1
    assert "⚠" not in page.locator("#actions-palette").inner_text()
    page.wait_for_timeout(250)  # an accidental on-open fetch would land here
    assert_no_palette_requests(harness, start)


# ---- S3: verified dispatch paths ----------------------------------------------

def test_a_pane_pick_runs_the_conv_sheet_select_agent_path_and_closes(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_button(page)
    views_before = len(gets(harness, "/view"))
    row(page, "pane", "w1:p2").click()
    expect(palette(page)).to_be_hidden()
    # selectAgent: persisted selection, picker label, and the pane's own reads.
    assert page.evaluate("() => localStorage.getItem('herdr-brain-pane')") == "w1:p2"
    expect(page.locator("#pane-picker-label")).to_have_text("Ñandú migrations")
    page.wait_for_function(
        "n => __karaokeHarness.fetchCalls.filter(p => p === '/view').length > n", arg=views_before)
    assert any("w1%3Ap2" in r.url or "w1:p2" in r.url for r in gets(harness, "/view")[-3:])
    assert posts(harness, "/pane/reply") == []
    assert "open" not in (page.locator("#conv-sheet").get_attribute("class") or "")


def test_a_space_pick_posts_workspace_focus_exactly_once(karaoke_app):
    harness, page = palette_app(karaoke_app)
    cache_spaces(page)
    open_via_button(page)
    row(page, "space", "w2").click()
    expect(palette(page)).to_be_hidden()
    focus = posts(harness, "/workspace/focus")
    assert len(focus) == 1
    assert focus[0].post_data_json == {"workspace_id": "w2"}


def test_a_dock_command_pick_dispatches_through_the_dock(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_shortcut(page)
    page.keyboard.type("compact")
    assert labels(page) == ["Compactar"]
    page.keyboard.press("Enter")
    expect(palette(page)).to_be_hidden()
    replies = posts(harness, "/pane/reply")
    assert len(replies) == 1
    assert replies[0].post_data_json["text"] == "/compact"
    assert replies[0].post_data_json["pane_id"] == "w1:p1"


def test_view_picks_dispatch_through_the_verified_openers(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_shortcut(page)
    page.keyboard.type("terminal")
    # The safe prefix match ranks first (the launcher's description
    # mentions the terminal too — an inner match stays behind).
    assert labels(page)[0] == "Terminal"
    assert current_rows(page).get_attribute("data-id") == "terminal"
    page.keyboard.press("Enter")
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#tab-terminal")).to_have_attribute("aria-selected", "true")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/pane/w1%3Ap1/mirror')")
    open_via_shortcut(page)
    page.keyboard.type("ficheros")
    page.keyboard.press("Enter")
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#tab-files")).to_have_attribute("aria-selected", "true")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/workspace/tree')")
    open_via_shortcut(page)
    page.keyboard.type("ajustes")
    page.keyboard.press("Enter")
    expect(palette(page)).to_be_hidden()
    expect(page.locator("#settings-sheet")).to_have_class(re.compile(r"\bopen\b"))


# ---- S4: safe close, destructive never first ---------------------------------

def test_escape_and_backdrop_close_without_dispatching_anything(karaoke_app):
    harness, page = palette_app(karaoke_app)
    views_before = len(gets(harness, "/view"))
    open_via_shortcut(page)
    page.keyboard.press("Escape")
    expect(palette(page)).to_be_hidden()
    # Escape closed the palette alone: no sheet underneath moved and the
    # selection is exactly what it was.
    expect(page.locator("#settings-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator("#pane-picker-label")).to_have_text("Motor")
    open_via_button(page)
    page.locator("#actions-palette-backdrop").click(position={"x": 640, "y": 660})
    expect(palette(page)).to_be_hidden()
    assert len(gets(harness, "/view")) - views_before <= 2  # the periodic beat, at most
    assert posts(harness, "/pane/reply") == []
    assert posts(harness, "/workspace/focus") == []
    assert posts(harness, "/operator/preset") == []


def test_destructive_rows_are_never_the_first_highlighted_row(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_button(page)
    first = current_rows(page)
    assert first.count() == 1
    assert first.get_attribute("data-id") == "w1:p0"
    assert first.count() == page.locator("#actions-palette .palette-item.palette-current:not(.palette-danger):not(.palette-confirm)").count()
    # A destructive-only result: listed, never highlighted, Enter does nothing.
    page.locator("#actions-palette-input").fill("reinici")
    assert labels(page) == ["Reiniciar"]
    assert current_rows(page).count() == 0
    page.keyboard.press("Enter")
    expect(palette(page)).to_be_visible()
    assert posts(harness, "/pane/reply") == []
    # Mixed: the safe row ranks first and takes the highlight.
    page.locator("#actions-palette-input").fill("rein")
    assert labels(page) == ["Reintentar", "Reiniciar"]
    assert current_rows(page).get_attribute("data-id") == "k1"


# ---- S5: the composer's «/» palette is untouched ----------------------------

def test_the_composer_slash_palette_still_opens_with_the_dock_rows(karaoke_app):
    harness, page = palette_app(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    assert [page.locator("#cmd-palette .palette-item").nth(i).locator(".palette-label").inner_text()
            for i in range(page.locator("#cmd-palette .palette-item").count())] == [
        "Adelante", "Compactar", "Reiniciar", "Reintentar", "Peligro", "Shell aquí"]
    expect(palette(page)).to_be_hidden()


# ---- S6: typed queries, keyboard, layout --------------------------------------

def test_a_typed_query_filters_with_accent_folding_and_says_when_empty(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_shortcut(page)
    page.keyboard.type("ÑANDÚ")
    assert labels(page) == ["Ñandú migrations"]
    assert row(page, "pane", "w1:p2").locator(".palette-badge").inner_text() == "Panes"
    page.locator("#actions-palette-input").fill("nandu")
    assert labels(page) == ["Ñandú migrations"]
    page.locator("#actions-palette-input").fill("zzz")
    assert rows(page).count() == 0
    expect(page.locator("#actions-palette .palette-empty")).to_have_text("Nada coincide con lo que buscas")
    assert current_rows(page).count() == 0


def test_arrow_keys_move_and_wrap_the_highlight(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_shortcut(page)
    total = rows(page).count()
    assert current_rows(page).get_attribute("data-id") == "w1:p0"
    page.keyboard.press("ArrowDown")
    assert current_rows(page).get_attribute("data-id") == "w1:p1"
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    assert current_rows(page).get_attribute("data-id") == "l1"
    assert rows(page).count() == total
    assert posts(harness, "/pane/reply") == []


def test_the_panel_is_top_anchored_and_at_most_560px_wide(karaoke_app):
    harness, page = palette_app(karaoke_app)
    open_via_button(page)
    wide = palette(page).bounding_box()
    assert wide["y"] <= 1, wide
    assert wide["width"] <= 560, wide
    assert wide["height"] <= 0.75 * 720, wide
    assert abs((wide["x"] + wide["width"] / 2) - 640) <= 1, wide
    page.set_viewport_size({"width": 390, "height": 844})
    phone = palette(page).bounding_box()
    assert phone["y"] <= 1, phone
    assert phone["width"] <= 560, phone
    assert phone["x"] >= 0 and phone["x"] + phone["width"] <= 390, phone
    assert phone["height"] <= 0.75 * 844, phone
