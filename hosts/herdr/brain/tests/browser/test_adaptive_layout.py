"""POST-03 adaptive layout: two columns (rail + cockpit) on wide viewports.

The operator approved (this tab, 2026-11-28): a persistent LEFT RAIL from
≥768px (tablet portrait 768×1024, foldable open ~840×700, PC 1280×800+),
fed by the SAME /herd poll with ZERO new fetches; a two-finger tap
(vanilla Pointer Events) plus accessible equivalents (picker / ✕ / Ctrl+B)
collapse and expand it; <768px stays untouched; and the POST-07 REV2
760px card centers in the READING COLUMN while the rail is open, restoring
the exact legacy (viewport-centered) geometry when it is collapsed.

Everything here measures real boundingClientRect geometry in Chromium
(the AGENTS.md rule: curl and unit tests alone do not prove layout).
"""

from __future__ import annotations

from playwright.sync_api import expect

AGENT = [
    {
        "pane_id": "w1:p2",
        "agent": "opencode",
        "agent_status": "working",
        "title": "OC | Trabajando",
        "cwd": "/repo",
        "session_id": "ses_test0000session",
        "model": "claude-opus-5-5",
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
        "model": "claude-opus-5-5",
    },
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

TURNS = {
    "pane_id": None,
    "session_id": None,
    "agent": "opencode",
    "turns": [
        {"role": "user", "text": "pregunta"},
        {"role": "assistant", "text": "respuesta del agente"},
    ],
    "window": 20,
}

GEOMETRY_JS = """() => {
  const rect = (sel) => {
    const el = document.querySelector(sel);
    return el ? el.getBoundingClientRect() : null;
  };
  const visible = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  return {
    rail: rect('#conv-sheet'),
    railVisible: visible('#conv-sheet'),
    railInert: document.getElementById('conv-sheet').hasAttribute('inert'),
    pickerAria: document.getElementById('pane-picker').getAttribute('aria-expanded'),
    composer: rect('#pane-reply'),
    tabs: rect('#agent-tabs'),
    turns: rect('#glance-turns'),
    footer: rect('footer'),
    drawerPosition: getComputedStyle(document.getElementById('call-drawer')).position,
    viewport: { w: innerWidth, h: innerHeight },
  };
}"""

TWO_FINGER_TAP_JS = """([x, y, interactive]) => {
  const target = interactive
    ? document.querySelector('#settings-btn')
    : document.body;
  const opts = (id) => ({
    bubbles: true, cancelable: true, composed: true,
    pointerId: id, pointerType: 'touch', isPrimary: id === 1,
    clientX: x + id * 24, clientY: y + id * 8,
  });
  target.dispatchEvent(new PointerEvent('pointerdown', opts(1)));
  target.dispatchEvent(new PointerEvent('pointerdown', opts(2)));
  target.dispatchEvent(new PointerEvent('pointerup', opts(1)));
  target.dispatchEvent(new PointerEvent('pointerup', opts(2)));
  return document.body.classList.contains('rail-collapsed');
}"""


def _load(karaoke_app, viewport):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/conversation", TURNS, query=("pane_id",))
    page = harness.load().page
    page.set_viewport_size(viewport)
    expect(page.locator("#status-chip")).to_have_text("working")
    expect(page.locator("#pane-reply")).to_be_visible()
    expect(page.locator("#agent-tabs")).to_be_visible()
    return page


def _assert_two_columns(m, rail_w):
    """Shared wide-viewport invariants: the rail sits left of an
    unobstructed cockpit, the card centers in the reading column, and
    the footer clears the rail."""
    assert m["railVisible"], m
    assert abs(m["rail"]["width"] - rail_w) <= 2, m
    assert m["rail"]["left"] == 0, m
    assert not m["railInert"], m
    # S4 honesty (verifier R1 blocker B1): on a wide viewport the picker
    # IS the rail's expand control, so aria-expanded mirrors the RAIL.
    assert m["pickerAria"] == "true", m

    # No overlap: the cockpit card starts at or right of the rail edge.
    assert m["composer"]["left"] >= m["rail"]["right"] - 1, m

    # The 760px card centers in the READING COLUMN (D2), stays ≤762px,
    # and the compact stack stays adjacent.
    column_center = (m["rail"]["right"] + m["viewport"]["w"]) / 2
    for name in ("composer", "tabs"):
        row = m[name]
        assert row["width"] <= 762, m
        assert abs((row["left"] + row["right"]) / 2 - column_center) <= 8, m
    assert abs(m["composer"]["bottom"] - m["tabs"]["top"]) <= 2, m
    assert abs(m["tabs"]["bottom"] - m["turns"]["top"]) <= 2, m

    # The call footer clears the rail and still spans to the right edge.
    assert m["footer"]["left"] >= m["rail"]["right"] - 1, m
    assert m["footer"]["right"] >= m["viewport"]["w"] - 1, m

    # The floating call drawer keeps its fixed overlay position.
    assert m["drawerPosition"] == "fixed", m


def test_mobile_360_stays_exactly_as_today(karaoke_app):
    """<768px: no rail, the compact cockpit stack under the header."""
    page = _load(karaoke_app, {"width": 360, "height": 740})
    # The page boots at Playwright's 1280×720 default and resizes down:
    # the sheet's own 0.28s hide transition (base CSS) must settle before
    # the closed state is measured. Real phones boot narrow directly.
    page.wait_for_timeout(350)
    m = page.evaluate(GEOMETRY_JS)

    assert not m["railVisible"], m
    assert m["composer"]["top"] <= 100, m
    assert abs(m["composer"]["bottom"] - m["tabs"]["top"]) <= 2, m
    assert abs(m["tabs"]["bottom"] - m["turns"]["top"]) <= 2, m
    zone = m["composer"]["height"] + m["tabs"]["height"]
    # PN-05 S1 (operator-approved): the composer carries the visible
    # steer hint line — the compact zone grows by exactly that line
    # (~24px: hint ~14px + its 8px flex gap) plus the PN-05 S4 tab-tool
    # floor (44px tabs, was 40px). The anti-bloat intent survives: the
    # cap tracks the new accepted budget, the adjacency asserts above
    # are untouched.
    assert zone <= 130, m
    assert m["turns"]["height"] > 100, m


def test_tablet_768_lays_the_rail_beside_the_cockpit(karaoke_app):
    """768×1024 tablet portrait: rail 280px, two columns, no overlap."""
    page = _load(karaoke_app, {"width": 768, "height": 1024})
    _assert_two_columns(page.evaluate(GEOMETRY_JS), rail_w=280)


def test_foldable_open_840_lays_the_rail_beside_the_cockpit(karaoke_app):
    """~840×700 foldable open: the same width-based two columns."""
    page = _load(karaoke_app, {"width": 840, "height": 700})
    _assert_two_columns(page.evaluate(GEOMETRY_JS), rail_w=280)


def test_desktop_1280_uses_the_wide_rail(karaoke_app):
    """1280×800: rail 320px, reading column, floating call intact."""
    page = _load(karaoke_app, {"width": 1280, "height": 800})
    _assert_two_columns(page.evaluate(GEOMETRY_JS), rail_w=320)


def test_ctrl_b_toggles_and_collapse_restores_legacy_geometry(karaoke_app):
    """Ctrl+B b collapses; the collapsed card centers in the VIEWPORT again
    (the exact POST-07 REV2 legacy look), and expands back.

    P132-53 (Q1): the rail chord is the Ctrl+B PREFIX followed by b —
    bare Ctrl+B only arms the prefix now (tests/browser/test_shortcuts.py
    pins that it no longer touches the rail)."""
    page = _load(karaoke_app, {"width": 1280, "height": 800})
    page.locator("#conv-close").click()
    expect(page.locator("#conv-sheet")).not_to_be_visible()
    m = page.evaluate(GEOMETRY_JS)
    assert not m["railVisible"], m
    # Collapsed rail: the picker no longer claims an expanded panel.
    assert m["pickerAria"] == "false", m

    center = m["viewport"]["w"] / 2
    for name in ("composer", "tabs"):
        row = m[name]
        assert row["width"] <= 762, m
        assert abs((row["left"] + row["right"]) / 2 - center) <= 8, m

    # Ctrl+B then b brings the rail back (the picker route also works, tested below).
    page.keyboard.press("Control+b")
    page.keyboard.press("b")
    expect(page.locator("#conv-sheet")).to_be_visible()
    m = page.evaluate(GEOMETRY_JS)
    assert m["railVisible"] and abs(m["rail"]["width"] - 320) <= 2, m
    assert m["pickerAria"] == "true", m


def test_closed_rail_survives_reload_and_picker_reopens_it(karaoke_app):
    """The preference persists per device (localStorage) and the picker
    expands the rail again with the sheet's own open semantics."""
    page = _load(karaoke_app, {"width": 1280, "height": 800})
    page.locator("#conv-close").click()
    expect(page.locator("#conv-sheet")).not_to_be_visible()

    page.reload()
    expect(page.locator("#status-chip")).to_have_text("working")
    expect(page.locator("#conv-sheet")).not_to_be_visible()

    page.locator("#pane-picker").click()
    page.wait_for_function(
        "() => document.getElementById('conv-sheet').classList.contains('open')"
    )
    expect(page.locator("#conv-sheet")).to_be_visible()
    m = page.evaluate(GEOMETRY_JS)
    assert m["railVisible"] and not m["railInert"], m


def test_row_tap_selects_the_agent_and_keeps_the_rail_open(karaoke_app):
    """A rail row tap keeps the sheet class semantics (open removed, focus
    restored) but the rail stays visible and interactive — S2."""
    page = _load(karaoke_app, {"width": 1280, "height": 800})
    row = page.locator("#conv-list [data-pane='w1:p2']")
    row.click()
    expect(page.locator("#pane-picker-label")).to_have_text("Trabajando")
    page.wait_for_function(
        "() => !document.getElementById('conv-sheet').classList.contains('open')"
    )
    m = page.evaluate(GEOMETRY_JS)
    assert m["railVisible"] and not m["railInert"], m
    # A rail row tap closes the sheet but the RAIL stays expanded: the
    # picker must keep claiming it (verifier R1 blocker B1).
    assert m["pickerAria"] == "true", m


def test_crossing_to_mobile_resyncs_the_picker_state(karaoke_app):
    """Narrow again: aria-expanded reverts to the sheet's own semantics
    (convSheetOpen), never the wide rail's."""
    page = _load(karaoke_app, {"width": 1280, "height": 800})
    assert page.evaluate(
        "document.getElementById('pane-picker').getAttribute('aria-expanded')"
    ) == "true"
    page.set_viewport_size({"width": 360, "height": 740})
    # Let the sheet's 0.28s hide transition settle (boot at 1280 default).
    page.wait_for_timeout(350)
    assert page.evaluate(
        "document.getElementById('pane-picker').getAttribute('aria-expanded')"
    ) == "false"


def test_desktop_1440_uses_the_wide_rail(karaoke_app):
    """1440×900 (S7 matrix addition, verifier R1 recommendation): the
    same two-column invariants at the wide PC size."""
    page = _load(karaoke_app, {"width": 1440, "height": 900})
    _assert_two_columns(page.evaluate(GEOMETRY_JS), rail_w=320)


def test_two_finger_tap_toggles_the_rail(karaoke_app):
    """Vanilla Pointer Events: a clean two-finger tap on a passive surface
    collapses (and would re-expand); the same tap on a BUTTON must not."""
    page = _load(karaoke_app, {"width": 1280, "height": 800})

    collapsed = page.evaluate(TWO_FINGER_TAP_JS, [400, 300, False])
    assert collapsed is True
    expect(page.locator("#conv-sheet")).not_to_be_visible()

    expanded = page.evaluate(TWO_FINGER_TAP_JS, [400, 300, False])
    assert expanded is False
    expect(page.locator("#conv-sheet")).to_be_visible()

    # A two-finger tap starting on an interactive target is ignored.
    still_open = page.evaluate(TWO_FINGER_TAP_JS, [400, 300, True])
    assert still_open is False
    expect(page.locator("#conv-sheet")).to_be_visible()
