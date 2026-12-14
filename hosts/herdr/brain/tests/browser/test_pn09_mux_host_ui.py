"""PN-09: the mux explanation, the localized dead child, and the ``?h=``
deep link — browser side (S1, S2, and the S4 page half).

The service-worker half of S4 is pinned by tests/js/pn09-host-deeplink.test.js
(real clickPlan/pushNotificationOptions); this file proves the PAGE:

* S1 — opening the conversation sheet fetches /state ONCE (never at
  boot) and renders the localized, non-error explanation of what the
  active multiplexer cannot do, derived from the declared capabilities;
  an absent mux (older server) or a fully-capable herdr renders nothing.
* S2 — an ``unreachable`` pane's chip is localized («sin conexión
  (tmux)») with its own chip class, and the sheet names the dead child
  with one informational row, next to (never replacing) the crew-peer
  rows.
* S4 — the boot consumes ``?pane_id=<id>&h=<member>`` once: a known
  host selects the (qualified) pane, an unknown or unreachable host
  gets the honest localized toast and NOTHING is sent (no selection
  publish POST), and the URL is cleaned either way.
"""

from __future__ import annotations

from playwright.sync_api import expect

LOCAL_PANE = {
    "pane_id": "w1:p9", "agent": "opencode", "agent_status": "working",
    "title": "OpenCode", "cwd": "/repo", "focused": True,
}
UNREACHABLE_TMUX_PANE = {
    "pane_id": "tmux:%3", "agent": "bash", "agent_status": "unreachable",
    "title": "shell", "cwd": "/srv",
}
REMOTE_PANE = {
    "pane_id": "w1:p1", "agent": "claude", "agent_status": "blocked",
    "title": "Claude", "cwd": "/repo", "host": "host-b",
}

ZELLIJ_ONLY_STATE = {
    "active": False,
    "mux": {
        "name": "zellij",
        "children": [{"name": "zellij", "reachable": True}],
        "reachable": True,
        "detail": "zellij: yes (session answered)",
        "capabilities": {
            "supported": ["pane_grid", "ansi_screen", "prompt_submit", "keys"],
            "facts": {"topology_latency": "bounded:12000", "spaces": "one"},
        },
        "last_probe_ts": 1_000.0,
    },
}

FULL_HERDR_STATE = {
    "active": False,
    "mux": {
        "name": "herdr",
        "children": [{"name": "herdr", "reachable": True}],
        "reachable": True,
        "detail": "herdr: yes",
        "capabilities": {
            "supported": [
                "pane_grid", "ansi_screen", "scrollback", "prompt_submit",
                "keys", "tabs", "agent_start", "agent_detection", "session_ref",
            ],
            "facts": {"topology_latency": "push", "spaces": "many"},
        },
        "last_probe_ts": 1_000.0,
    },
}

COMPOSITE_DEAD_TMUX_STATE = {
    "active": False,
    "mux": {
        "name": "composite",
        "children": [
            {"name": "herdr", "reachable": True},
            {"name": "tmux", "reachable": False},
        ],
        "reachable": True,
        "detail": "herdr: yes (daemon); tmux: no (no server running)",
        "capabilities": {
            "supported": [
                "pane_grid", "ansi_screen", "scrollback", "prompt_submit",
                "keys", "tabs", "agent_start", "agent_detection", "session_ref",
            ],
            "facts": {"children": "herdr, tmux"},
        },
        "last_probe_ts": 1_000.0,
    },
}


def _load(karaoke_app, herd=(), state=None):
    harness = karaoke_app()
    # A crewed lead answers {panes, peers}; a solo one the plain list.
    harness.respond("/herd", herd if isinstance(herd, dict) else list(herd))
    if state is not None:
        harness.respond("/state", state)
    return harness.load()


def test_mux_note_explains_the_missing_capabilities(karaoke_app):
    harness = _load(karaoke_app, state=ZELLIJ_ONLY_STATE)
    page = harness.page
    # ON DEMAND: no /state traffic until the operator opens the sheet.
    assert not [r for r in harness.requests if "/state" in r.url], \
        "the mux note must never fetch /state at boot"
    page.locator("#pane-picker").click()  # open the conversation sheet
    note = page.locator("#conv-mux")
    expect(note).to_be_visible()
    expect(note).to_contain_text("Multiplexer activo: zellij")
    expect(note).to_contain_text("Sin historial")         # no scrollback
    expect(note).to_contain_text("Sin sesiones nuevas")   # no tabs
    expect(note).to_contain_text("Sin estados de agente")  # no agent_detection
    # Exactly ONE /state read per sheet open.
    states = [r for r in harness.requests if "/state" in r.url]
    assert len(states) == 1, "one on-open /state read, never a poll"


def test_mux_note_renders_nothing_when_there_is_nothing_to_say(karaoke_app):
    # A fully-capable herdr mux: every known cell declared → no note.
    harness = _load(karaoke_app, state=FULL_HERDR_STATE)
    page = harness.page
    page.locator("#pane-picker").click()
    expect(page.locator("#conv-mux")).to_be_hidden()
    # An older server (no mux key — the conftest default): hidden too.
    harness2 = _load(karaoke_app)
    page2 = harness2.page
    page2.locator("#pane-picker").click()
    expect(page2.locator("#conv-mux")).to_be_hidden()


def test_unreachable_pane_chip_is_localized_and_names_the_child(karaoke_app):
    harness = _load(
        karaoke_app,
        herd=[LOCAL_PANE, UNREACHABLE_TMUX_PANE],
        state=COMPOSITE_DEAD_TMUX_STATE,
    )
    page = harness.page
    row = page.locator('.conv-row[data-pane="tmux:%3"]')
    chip = row.locator(".cr-status")
    expect(chip).to_have_text("sin conexión (tmux)")
    assert "unreachable" in (chip.get_attribute("class") or ""), \
        "the chip must carry its own unreachable class"
    assert "unreachable" not in (chip.text_content() or ""), \
        "the raw English status is never painted"

    # The sheet NAMES the dead child with one informational row.
    page.locator("#pane-picker").click()
    child_row = page.locator('[data-head="mux-child:tmux"]')
    expect(child_row).to_have_count(1)
    expect(child_row).to_contain_text("tmux")
    expect(child_row).to_contain_text("sin conexión")


def test_unreachable_chip_without_snapshot_still_localizes(karaoke_app):
    # The default /state (older server, no mux): the chip still derives
    # the child from the pane id's origin prefix and localizes the text.
    harness = _load(karaoke_app, herd=[UNREACHABLE_TMUX_PANE])
    page = harness.page
    chip = page.locator('.conv-row[data-pane="tmux:%3"] .cr-status')
    expect(chip).to_have_text("sin conexión (tmux)")


def test_crew_peer_unreachable_row_survives_next_to_mux_rows(karaoke_app):
    # S6 differential: the crew-peer path renders exactly as before,
    # alongside (never replaced by) the mux-child rows.
    herd = {
        "panes": [LOCAL_PANE],
        "peers": [{"name": "host-dead", "state": "unreachable"}],
    }
    harness = _load(karaoke_app, herd=herd, state=COMPOSITE_DEAD_TMUX_STATE)
    page = harness.page
    page.locator("#pane-picker").click()
    expect(page.locator('[data-head="peer:host-dead"]')).to_have_count(1)
    expect(page.locator('[data-head="peer:host-dead"]')).to_contain_text(
        "host-dead")
    expect(page.locator('[data-head="mux-child:tmux"]')).to_have_count(1)


def test_unknown_host_deep_link_shows_honest_message_and_sends_nothing(karaoke_app):
    harness = _load(karaoke_app, herd=[LOCAL_PANE])
    page = harness.page
    page.goto(harness.origin + "/?pane_id=w1:p9&h=ghost", wait_until="load")
    expect(page.locator("#toast")).to_contain_text("no está en tu crew")
    # Nothing was sent: the selection never moved, so no publish POST.
    posts = [r for r in harness.requests
             if r.method == "POST" and "/call/context" in r.url]
    assert posts == [], "an unknown host must never publish a selection"
    # Consumed once: the URL is cleaned either way.
    assert page.evaluate("() => window.location.search") == ""


def test_unreachable_host_deep_link_never_selects(karaoke_app):
    herd = {
        "panes": [LOCAL_PANE],
        "peers": [{"name": "host-dead", "state": "unreachable"}],
    }
    harness = _load(karaoke_app, herd=herd)
    page = harness.page
    page.goto(harness.origin + "/?pane_id=host-dead:p9&h=host-dead",
              wait_until="load")
    expect(page.locator("#toast")).to_contain_text("sin conexión")
    posts = [r for r in harness.requests
             if r.method == "POST" and "/call/context" in r.url]
    assert posts == [], "an unreachable host must never publish a selection"


def test_known_host_deep_link_selects_the_qualified_pane(karaoke_app):
    harness = _load(karaoke_app, herd=[LOCAL_PANE, REMOTE_PANE])
    page = harness.page
    page.goto(harness.origin + "/?pane_id=host-b:w1:p1&h=host-b",
              wait_until="load")
    # The qualified pane is selected through the ordinary flow.
    expect(page.locator("#pane-picker")).to_contain_text("Claude",
                                                         timeout=11000)
    viewed = [r for r in harness.requests
              if r.method == "GET" and "/view?" in r.url
              and "pane_id=host-b%3Aw1%3Ap1" in r.url]
    assert viewed, "the known-host link must address the qualified pane"
    assert page.evaluate("() => window.location.search") == ""


def test_plain_pane_link_keeps_its_boot_behavior(karaoke_app):
    # S6 differential: ?pane_id= without h= applies exactly as before —
    # even a pane the herd does not know degrades through the fallback.
    harness = _load(karaoke_app, herd=[LOCAL_PANE])
    page = harness.page
    page.goto(harness.origin + "/?pane_id=w1:p9", wait_until="load")
    expect(page.locator("#pane-picker")).to_contain_text("OpenCode")
    assert page.evaluate("() => window.location.search") == ""
