"""Ctrl+B prefix shortcuts (P132-53, S1..S5): real DOM in Chromium.

The approved default Q1 (2026-12-19): Ctrl+B / Cmd+B is now a PREFIX. It
arms for ~1 s, paints the follow-up key on every visible control carrying
``data-hint``, and one key then runs ONE action through the SAME verified
opener its visible control uses. The old bare Ctrl+B rail toggle moved to
``prefix+b``; the first time the prefix times out (or the rail chord is
used) a teaching toast explains it once per device. Pinned here:

- S1: the arm paints badges on the controls on screen (and never on a
  control inside a closed/inert sheet), times out after ~1 s, and
  ``g``/``s``/``q``/``/``/``i``/``z`` reach the palette, settings, the
  conversation sheet, the history find bar, the composer and zen;
- S2: with the focus in a text field nothing is captured — neither the
  prefix nor a follow-up typed into the composer (the letter lands);
- S4: every action with a default key resolves to a control whose
  ``data-hint`` carries it (the table walked against the live DOM);
- S5: with the call drawer open and focused no chord fires, the drawer
  keeps its class and the focus stays inside it;
- Q1: bare Ctrl+B no longer collapses the rail; ``prefix+b`` does, on wide
  viewports only; the boot stays clean (no blocked traffic, no page errors).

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
    "key_presets": [{"id": "k1", "label": "Reintentar", "keys": ["up", "enter"]}],
    "launchers": [{"id": "l1", "label": "Shell aquí", "no_prompts": True}],
}

TURNS = {
    "pane_id": None,
    "session_id": None,
    "agent": "claude",
    "turns": [
        {"role": "user", "text": "pregunta"},
        {"role": "assistant", "text": "respuesta del agente"},
    ],
    "window": 20,
}

# The page's own periodic beats: never the shortcuts', armed or fired.
# /call-history/rendered is the harness's own default boot read of the
# rendered call page (conftest), not always finished when load() returns.
PERIODIC = {"/herd", "/view", "/hook/permissions", "/devices", "/approval/current",
            "/sent", "/call-history", "/call-history/rendered", "/calls", "/build"}

PREFIX = "Control+b"
TAUGHT = "herdr-brain-shortcuts-taught"
PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}

ARMED_JS = "() => document.body.classList.contains('prefix-armed')"


def shortcuts_app(karaoke_app, viewport):
    harness = karaoke_app()
    harness.respond("/herd", HERD)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/session/roots", ROOTS)
    harness.respond("/operator/config", CONFIG, query=("agent",))
    harness.respond("/operator/claude-commands", {"detail": "no claude commands"},
                    status=404, query=("pane_id",))
    harness.respond("/conversation", TURNS, query=("pane_id",))
    # The history reading view's own first page: openHistoryTab() (the
    # verified find opener) loads it on entry — pre-existing traffic.
    harness.respond("/history", {"pane_id": "w1:p1", "agent": "claude", "session_id": "ses_motor00000000",
                                 "title": "Motor", "turns": TURNS["turns"], "reason": None,
                                 "cursor": None, "has_more": False}, query=("pane_id", "cursor", "limit"))
    harness.respond("/pane/w1%3Ap1/mirror", {"screen_runs": [], "text": "$ ", "pane_id": "w1:p1"})
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.respond("/workspace/focus", {"ok": True, "workspace_id": "w2"}, method="POST")
    page = harness.load().page
    page.set_viewport_size(viewport)
    expect(page.locator("#status-chip")).to_have_text("working")
    expect(page.locator("#pane-reply")).to_be_visible()
    return harness, page


def phone(karaoke_app):
    return shortcuts_app(karaoke_app, PHONE)


def desktop(karaoke_app):
    return shortcuts_app(karaoke_app, DESKTOP)


def blur(page):
    # Nothing focused: the prefix arrives at the document, not at a field.
    page.evaluate("() => document.activeElement && document.activeElement.blur()")


def chord(page, key):
    blur(page)
    page.keyboard.press(PREFIX)
    page.keyboard.press(key)


def hints(page):
    return page.locator("#shortcuts-hints")


def hint_for(page, selector):
    """The keycaps of the badge painted for one control, or None."""
    return page.evaluate(
        """(sel) => {
            const b = document.querySelector(`#shortcuts-hints .shortcut-hint[data-for="${sel}"]`);
            return b ? Array.from(b.querySelectorAll('.shortcut-key')).map(k => k.textContent) : null;
        }""", selector)


def badge_sits_on(page, selector):
    """The badge's box touches the control's box (top-right corner)."""
    return page.evaluate(
        """(sel) => {
            const el = document.querySelector(sel);
            const b = document.querySelector(`#shortcuts-hints .shortcut-hint[data-for="${sel}"]`);
            if (!el || !b) return null;
            const r = el.getBoundingClientRect(), q = b.getBoundingClientRect();
            return { touches: q.left <= r.right + 6 && q.right >= r.left - 6 && q.top <= r.bottom + 6 && q.bottom >= r.top - 6,
                     w: q.width, h: q.height, inView: q.left >= 0 && q.right <= innerWidth && q.top >= 0 && q.bottom <= innerHeight };
        }""", selector)


def active_id(page):
    return page.evaluate("() => document.activeElement && document.activeElement.id")


def drawer_open(page):
    return page.evaluate("() => document.getElementById('call-drawer').classList.contains('open')")


def assert_clean(harness):
    assert harness.blocked_requests == []
    assert harness.page_errors == []


# ---- S1: the prefix ----------------------------------------------------------

def test_ctrl_b_arms_paints_hints_on_the_visible_controls_and_times_out(karaoke_app):
    harness, page = phone(karaoke_app)
    assert drawer_open(page) is False
    expect(hints(page)).to_be_hidden()
    blur(page)
    before = len(harness.requests)
    page.keyboard.press(PREFIX)
    expect(page.locator("body")).to_have_class(re.compile(r"\bprefix-armed\b"))
    expect(hints(page)).to_be_visible()
    # On the phone's agent view: the header's three carriers and the composer.
    assert hint_for(page, "#pane-picker") == ["q", "b"]
    assert hint_for(page, "#actions-palette-btn") == ["g"]
    assert hint_for(page, "#settings-btn") == ["s"]
    assert hint_for(page, "#pane-reply-input") == ["i"]
    # Never on a control inside a closed sheet, nor on a keyless entry.
    assert hint_for(page, "#zen-btn") is None
    assert hint_for(page, "#conv-new") is None
    for sel in ("#pane-picker", "#actions-palette-btn", "#settings-btn"):
        geo = badge_sits_on(page, sel)
        assert geo and geo["touches"] and geo["inView"] and geo["w"] >= 16 and geo["h"] >= 16, (sel, geo)
    # Arming costs nothing.
    stray = sorted({urlsplit(r.url).path for r in harness.requests[before:]} - PERIODIC)
    assert stray == [], f"arming the prefix requested {stray}"
    # ~1 s later the prefix is gone and the Q1 move was taught once.
    page.wait_for_function("() => !document.body.classList.contains('prefix-armed')", timeout=2500)
    expect(hints(page)).to_be_hidden()
    expect(page.locator("#toast")).to_be_visible()
    expect(page.locator("#toast")).to_contain_text("Ctrl+B b")
    assert page.evaluate(f"() => localStorage.getItem('{TAUGHT}')") == "1"
    assert drawer_open(page) is False
    assert_clean(harness)


def test_the_teaching_toast_is_a_one_time_per_device_event(karaoke_app):
    harness, page = phone(karaoke_app)
    page.evaluate(f"() => localStorage.setItem('{TAUGHT}', '1')")
    page.reload()
    expect(page.locator("#status-chip")).to_have_text("working")
    blur(page)
    page.keyboard.press(PREFIX)
    page.wait_for_function("() => !document.body.classList.contains('prefix-armed')", timeout=2500)
    expect(page.locator("#toast")).to_be_hidden()
    assert_clean(harness)


def test_prefix_g_opens_the_palette_with_zero_new_requests(karaoke_app):
    harness, page = phone(karaoke_app)
    before = len(harness.requests)
    chord(page, "g")
    expect(page.locator("#actions-palette")).to_be_visible()
    expect(page.locator("#actions-palette-btn")).to_have_attribute("aria-expanded", "true")
    assert active_id(page) == "actions-palette-input"
    expect(hints(page)).to_be_hidden()
    assert page.evaluate(ARMED_JS) is False
    stray = sorted({urlsplit(r.url).path for r in harness.requests[before:]} - PERIODIC)
    assert stray == [], f"the palette chord requested {stray}"
    assert drawer_open(page) is False
    assert_clean(harness)


def test_prefix_s_opens_settings_and_z_toggles_zen(karaoke_app):
    harness, page = phone(karaoke_app)
    expect(page.locator("#settings-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    chord(page, "s")
    expect(page.locator("#settings-sheet")).to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator("#settings-sheet")).not_to_have_attribute("inert", "")
    assert "zen" not in (page.evaluate("() => document.body.className") or "")
    # With the sheet open its zen row is on screen: the arm now hints it.
    page.locator("#zen-btn").scroll_into_view_if_needed()
    blur(page)
    page.keyboard.press(PREFIX)
    expect(hints(page)).to_be_visible()
    assert hint_for(page, "#zen-btn") == ["z"]
    page.keyboard.press("z")
    assert "zen" in page.evaluate("() => document.body.className")
    # Escape stays the sheets' (the app.js cascade): the settings sheet
    # on top closes first, zen exits on the next one.
    page.keyboard.press("Escape")
    expect(page.locator("#settings-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    assert "zen" in page.evaluate("() => document.body.className")
    page.keyboard.press("Escape")
    assert "zen" not in page.evaluate("() => document.body.className")
    assert drawer_open(page) is False
    assert_clean(harness)


def test_prefix_q_opens_the_conv_sheet_on_the_phone(karaoke_app):
    harness, page = phone(karaoke_app)
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    chord(page, "q")
    expect(page.locator("#conv-sheet")).to_be_visible()
    expect(page.locator("#pane-picker")).to_have_attribute("aria-expanded", "true")
    assert active_id(page) == "conv-close"
    assert page.evaluate(ARMED_JS) is False
    assert drawer_open(page) is False
    assert_clean(harness)


def test_prefix_slash_opens_the_history_find_bar_and_focuses_it(karaoke_app):
    harness, page = phone(karaoke_app)
    expect(page.locator(".history-find-bar")).to_be_hidden()
    chord(page, "/")
    expect(page.locator(".history-find-bar")).to_be_visible()
    assert active_id(page) == "history-find"
    expect(page.locator("#history-find-toggle")).to_be_visible()
    assert drawer_open(page) is False
    assert_clean(harness)


def test_prefix_i_focuses_the_shared_composer_even_from_another_tab(karaoke_app):
    harness, page = phone(karaoke_app)
    page.locator("#tab-terminal").click()
    expect(page.locator("#tab-terminal")).to_have_attribute("aria-selected", "true")
    chord(page, "i")
    # The composer is shared by every reading view: the tab stays, the
    # caret lands in the draft.
    expect(page.locator("#tab-terminal")).to_have_attribute("aria-selected", "true")
    assert active_id(page) == "pane-reply-input"
    # The composer stays a text field: the next letters are typed, not chords.
    page.keyboard.press(PREFIX)
    page.keyboard.type("bg")
    assert page.locator("#pane-reply-input").input_value() == "bg"
    assert page.evaluate(ARMED_JS) is False
    assert_clean(harness)


# ---- Q1: the rail migration ---------------------------------------------------

def test_prefix_b_toggles_the_rail_on_a_wide_viewport(karaoke_app):
    harness, page = desktop(karaoke_app)
    expect(page.locator("#conv-sheet")).to_be_visible()
    assert "rail-collapsed" not in page.evaluate("() => document.body.className")
    chord(page, "b")
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    assert "rail-collapsed" in page.evaluate("() => document.body.className")
    chord(page, "b")
    expect(page.locator("#conv-sheet")).to_be_visible()
    assert "rail-collapsed" not in page.evaluate("() => document.body.className")
    assert drawer_open(page) is False
    assert_clean(harness)


def test_q1_bare_ctrl_b_no_longer_collapses_the_rail(karaoke_app):
    harness, page = desktop(karaoke_app)
    expect(page.locator("#conv-sheet")).to_be_visible()
    blur(page)
    page.keyboard.press(PREFIX)
    page.wait_for_function("() => !document.body.classList.contains('prefix-armed')", timeout=2500)
    # Still expanded: bare Ctrl+B only armed the prefix and timed out.
    expect(page.locator("#conv-sheet")).to_be_visible()
    assert "rail-collapsed" not in page.evaluate("() => document.body.className")
    expect(page.locator("#toast")).to_contain_text("Ctrl+B b")
    assert drawer_open(page) is False
    assert_clean(harness)


def test_prefix_b_on_a_phone_is_a_no_op_that_never_opens_a_sheet(karaoke_app):
    harness, page = phone(karaoke_app)
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    chord(page, "b")
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    expect(page.locator("#settings-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator("#actions-palette")).to_be_hidden()
    assert drawer_open(page) is False
    assert_clean(harness)


# ---- S2: the text-field guard -------------------------------------------------

def test_s2_inside_the_composer_the_prefix_and_chords_are_never_captured(karaoke_app):
    harness, page = phone(karaoke_app)
    page.locator("#pane-reply-input").focus()
    page.keyboard.press(PREFIX)
    assert page.evaluate(ARMED_JS) is False
    expect(hints(page)).to_be_hidden()
    page.keyboard.press("g")
    page.keyboard.press("b")
    expect(page.locator("#actions-palette")).to_be_hidden()
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    assert page.locator("#pane-reply-input").input_value() == "gb"
    assert_clean(harness)


def test_s2_a_chord_typed_into_the_composer_after_arming_inserts_the_letter(karaoke_app):
    harness, page = desktop(karaoke_app)
    expect(page.locator("#conv-sheet")).to_be_visible()
    blur(page)
    page.keyboard.press(PREFIX)
    assert page.evaluate(ARMED_JS) is True
    page.locator("#pane-reply-input").focus()
    page.keyboard.type("b")
    # The letter landed; the rail (prefix+b) never moved; the prefix is spent.
    assert page.locator("#pane-reply-input").input_value() == "b"
    expect(page.locator("#conv-sheet")).to_be_visible()
    assert "rail-collapsed" not in page.evaluate("() => document.body.className")
    assert page.evaluate(ARMED_JS) is False
    expect(hints(page)).to_be_hidden()
    assert_clean(harness)


def test_s2_select_and_contenteditable_fields_are_guarded_too(karaoke_app):
    harness, page = phone(karaoke_app)
    page.evaluate("""() => {
        const ce = document.createElement('div');
        ce.id = 'probe-ce'; ce.contentEditable = 'true'; ce.tabIndex = 0;
        ce.textContent = 'x';
        const sel = document.createElement('select'); sel.id = 'probe-select';
        sel.appendChild(document.createElement('option'));
        const host = document.getElementById('pane-reply');
        host.appendChild(ce); host.appendChild(sel);
    }""")
    for sel in ("#probe-ce", "#probe-select", "#pane-reply-input"):
        page.locator(sel).focus()
        page.keyboard.press(PREFIX)
        assert page.evaluate(ARMED_JS) is False, sel
        expect(hints(page)).to_be_hidden()
        expect(page.locator("#actions-palette")).to_be_hidden()
    page.locator("#probe-ce").focus()
    page.keyboard.press(PREFIX)
    page.keyboard.type("b")
    # The letter landed as text (the caret starts wherever the browser puts
    # it); no chord fired and nothing else opened.
    assert page.locator("#probe-ce").text_content() in ("xb", "bx")
    assert page.evaluate(ARMED_JS) is False
    assert_clean(harness)


# ---- S4: visible-control coverage ---------------------------------------------

def test_s4_every_default_key_has_a_control_carrying_its_data_hint(karaoke_app):
    harness, page = phone(karaoke_app)
    table = page.evaluate(
        "() => window.Shortcuts.ACTIONS.map(a => ({ id: a.id, key: a.defaults.length ? a.defaults[0].slice(-1) : null, sel: a.controlSelector }))")
    keyed = [a for a in table if a["key"]]
    assert len(keyed) >= 7
    for action in keyed:
        tokens = page.evaluate(
            "(sel) => { const el = document.querySelector(sel); return el ? (el.dataset.hint || '').split(/\\s+/) : null; }",
            action["sel"])
        assert tokens is not None, f"{action['id']}: no control {action['sel']}"
        assert action["key"] in tokens, f"{action['id']}: #{action['sel']} carries {tokens}"
    # Each carrier is a real interactive control.
    for action in table:
        tag = page.evaluate("(sel) => document.querySelector(sel).tagName", action["sel"])
        assert tag in ("BUTTON", "TEXTAREA", "INPUT", "SELECT"), (action["id"], tag)
    assert_clean(harness)


# ---- S5: the active-call guard ------------------------------------------------

def test_s5_with_the_call_drawer_open_and_focused_no_chord_fires(karaoke_app):
    harness, page = phone(karaoke_app)
    # The DOM state openDrawer() leaves: the drawer shown, interactive,
    # with the focus on its close button.
    page.evaluate("""() => {
        const d = document.getElementById('call-drawer');
        d.classList.add('open'); d.removeAttribute('inert');
        document.getElementById('drawer-close').focus({ preventScroll: true });
    }""")
    for key in ("g", "s", "q", "b", "i", "z", "/"):
        page.keyboard.press(PREFIX)
        assert page.evaluate(ARMED_JS) is False, key
        expect(hints(page)).to_be_hidden()
        page.keyboard.press(key)
    expect(page.locator("#actions-palette")).to_be_hidden()
    expect(page.locator("#settings-sheet")).not_to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    expect(page.locator(".history-find-bar")).to_be_hidden()
    assert "zen" not in page.evaluate("() => document.body.className")
    # The drawer keeps its class and the focus never left it.
    assert drawer_open(page) is True
    assert active_id(page) == "drawer-close"
    # A chord fired while the drawer is closed never opens it either.
    assert_clean(harness)


def test_s5_no_shortcut_ever_opens_or_closes_the_call_drawer(karaoke_app):
    harness, page = desktop(karaoke_app)
    assert drawer_open(page) is False
    for key in ("g", "s", "q", "b", "i", "z"):
        chord(page, key)
        assert drawer_open(page) is False, key
        page.keyboard.press("Escape")
    assert_clean(harness)


# ---- the boot -----------------------------------------------------------------

def test_the_module_is_loaded_armed_css_present_and_the_boot_clean(karaoke_app):
    harness, page = phone(karaoke_app)
    assert page.evaluate("() => typeof window.Shortcuts.createShortcuts") == "function"
    assert page.evaluate("() => window.Shortcuts.ACTIONS.length") >= 8
    assert page.evaluate("() => document.getElementById('shortcuts-hints').hidden") is True
    assert page.evaluate("() => getComputedStyle(document.querySelector('#shortcuts-hints')).position") == "fixed"
    assert_clean(harness)
