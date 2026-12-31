"""P132-51 — Wide-viewport cockpit internal split (Fase A).

Verifies S1..S4 with real Chromium boundingClientRect geometry:
- S1: at 1280x720, #cockpit-split-toggle (>= 44px) appears in .tab-actions;
  activating it lays out #agent-panel and the secondary panel in a 2-track
  CSS grid, both > 300px wide and sharing a row.
- S2: at 768x900 and 390x844, the toggle is hidden and layout has no overlap
  or horizontal overflow.
- S3: body.rail-collapsed + split active coexist with no overlap and
  scrollWidth <= clientWidth.
- S4: localStorage persistence restores split on reload at 1280x720 with
  zero new network requests (blocked_requests empty).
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

WORKSPACE_FILES = {
    "cwd": "/repo",
    "entries": [
        {"name": "README.md", "path": "README.md", "kind": "file", "size": 120},
    ],
}

SPLIT_GEOMETRY_JS = """() => {
  const rect = (sel) => {
    const el = document.querySelector(sel);
    return el ? el.getBoundingClientRect() : null;
  };
  const visible = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && !el.classList.contains('hidden');
  };
  const panels = document.getElementById('cockpit-panels');
  return {
    toggleVisible: visible('#cockpit-split-toggle'),
    toggleRect: rect('#cockpit-split-toggle'),
    togglePressed: document.getElementById('cockpit-split-toggle')?.getAttribute('aria-pressed'),
    bodySplit: document.body.classList.contains('cockpit-split'),
    railCollapsed: document.body.classList.contains('rail-collapsed'),
    panelsDisplay: panels ? getComputedStyle(panels).display : null,
    panelsCols: panels ? getComputedStyle(panels).gridTemplateColumns : null,
    agentPanel: rect('#agent-panel'),
    filesPanel: rect('#files-panel'),
    terminalPanel: rect('#terminal-panel'),
    rail: rect('#conv-sheet'),
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  };
}"""


def _load(karaoke_app, viewport, *, init_script: str | None = None):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/conversation", TURNS, query=("pane_id",))
    harness.respond("/workspace/tree", WORKSPACE_FILES, query=("pane_id", "depth"))
    harness.respond("/pane/w1%3Ap2/mirror", {"screen_runs": [], "text": "$ pytest -q", "pane_id": "w1:p2"})
    harness.respond("/workspace/changes", {"files": [], "error": None}, query=("pane_id",))
    if init_script:
        harness.page.add_init_script(init_script)
    harness.page.set_viewport_size(viewport)
    page = harness.load().page
    expect(page.locator("#status-chip")).to_have_text("working")
    expect(page.locator("#agent-tabs")).to_be_visible()
    return harness, page


def test_s1_split_toggle_and_grid_at_1280x720(karaoke_app):
    """S1: toggle >= 44px in .tab-actions; active split shows 2 columns > 300px."""
    _, page = _load(karaoke_app, {"width": 1280, "height": 720})
    toggle = page.locator(".tab-actions #cockpit-split-toggle")
    expect(toggle).to_be_visible()
    box = toggle.bounding_box()
    assert box is not None
    assert box["width"] >= 44 and box["height"] >= 44, box
    assert toggle.get_attribute("aria-pressed") == "false"

    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#agent-panel")).to_be_visible()
    expect(page.locator("#files-panel")).to_be_visible()

    m = page.evaluate(SPLIT_GEOMETRY_JS)
    assert m["bodySplit"] is True, m
    assert m["panelsDisplay"] == "grid", m
    assert len(m["panelsCols"].split()) == 2, m
    assert m["agentPanel"]["width"] > 300, m
    assert m["filesPanel"]["width"] > 300, m
    # Same row and non-overlapping
    assert abs(m["agentPanel"]["top"] - m["filesPanel"]["top"]) <= 2, m
    assert m["filesPanel"]["left"] >= m["agentPanel"]["right"] - 1, m
    assert m["scrollWidth"] <= m["clientWidth"], m

    # Switching to Terminal tab swaps the right panel while keeping #agent-panel visible
    page.locator("#tab-terminal").click()
    expect(page.locator("#agent-panel")).to_be_visible()
    expect(page.locator("#terminal-panel")).to_be_visible()
    expect(page.locator("#files-panel")).to_be_hidden()
    m_term = page.evaluate(SPLIT_GEOMETRY_JS)
    assert m_term["agentPanel"]["width"] > 300, m_term
    assert m_term["terminalPanel"]["width"] > 300, m_term
    assert abs(m_term["agentPanel"]["top"] - m_term["terminalPanel"]["top"]) <= 2, m


def test_s2_toggle_hidden_and_unchanged_below_1280(karaoke_app):
    """S2: at 768x900 and 390x844 toggle is hidden and layout has no overflow."""
    for vp in ({"width": 768, "height": 900}, {"width": 390, "height": 844}):
        _, page = _load(
            karaoke_app,
            vp,
            init_script="try { localStorage.setItem('herdr_brain_cockpit_split', '1'); } catch (_) {}",
        )
        m = page.evaluate(SPLIT_GEOMETRY_JS)
        assert m["toggleVisible"] is False, (vp, m)
        assert m["bodySplit"] is False, (vp, m)
        assert m["panelsDisplay"] == "flex", (vp, m)
        assert m["scrollWidth"] <= m["clientWidth"], (vp, m)
        expect(page.locator("#agent-panel")).to_be_visible()
        expect(page.locator("#files-panel")).to_be_hidden()
        expect(page.locator("#terminal-panel")).to_be_hidden()


def test_s3_rail_collapsed_coexists_with_split(karaoke_app):
    """S3: body.rail-collapsed + split active coexist without overlap or overflow."""
    _, page = _load(karaoke_app, {"width": 1280, "height": 720})
    page.locator("#cockpit-split-toggle").click()
    expect(page.locator("#files-panel")).to_be_visible()

    # Collapse rail via Ctrl+B (existing shortcut)
    page.evaluate("() => document.body.classList.add('rail-collapsed')")
    m = page.evaluate(SPLIT_GEOMETRY_JS)
    assert m["railCollapsed"] is True, m
    assert m["bodySplit"] is True, m
    assert m["agentPanel"]["width"] > 300, m
    assert m["filesPanel"]["width"] > 300, m
    assert m["filesPanel"]["left"] >= m["agentPanel"]["right"] - 1, m
    assert m["scrollWidth"] <= m["clientWidth"], m


def test_s4_local_storage_persistence_without_boot_fetches(karaoke_app):
    """S4: reload with split pref='1' restores split with empty blocked_requests."""
    harness, page = _load(
        karaoke_app,
        {"width": 1280, "height": 720},
        init_script="try { localStorage.setItem('herdr_brain_cockpit_split', '1'); } catch (_) {}",
    )
    m = page.evaluate(SPLIT_GEOMETRY_JS)
    assert m["bodySplit"] is True, m
    assert m["togglePressed"] == "true", m
    assert m["panelsDisplay"] == "grid", m
    assert m["agentPanel"]["width"] > 300, m
    assert m["filesPanel"]["width"] > 300, m
    assert harness.blocked_requests == [], harness.blocked_requests
