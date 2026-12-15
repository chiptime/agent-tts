"""PN-43: the focus path honors the host and ``?gate=``+``&h=`` keeps the
gate — browser side (S1 page half + S3).

S1 — the already-open window's message handler: the worker half is pinned
by tests/js/pn43-focus-host.test.js (real ``focusOrOpen`` driving the
posted message byte-for-byte); this file proves the PAGE. The harness
blocks service-worker REGISTRATION, but ``navigator.serviceWorker`` itself
stays real, so the page's own ``message`` listeners are driven directly by
dispatching a MessageEvent on the container — the same listener the
worker's ``postMessage`` would hit. A hostId-bearing message applies the
SAME bounded host verdict as the boot deep link: an unknown host gets the
honest localized toast and nothing is sent; a known host selects through
the ordinary flow; a message without hostId applies exactly as before.

S3 — a hand-crafted ``/?gate=<id>&h=<member>`` keeps BOTH parameters: the
gate card still opens while the host verdict runs, and the URL is cleaned
once. Previous ``?gate=``-alone behavior is re-pinned here and owned by
test_push_gate_deeplink.py.
"""

from __future__ import annotations

from playwright.sync_api import expect

LOCAL_PANE = {
    "pane_id": "w1:p9", "agent": "opencode", "agent_status": "working",
    "title": "OpenCode", "cwd": "/repo", "focused": True,
}
REMOTE_PANE = {
    "pane_id": "w1:p1", "agent": "claude", "agent_status": "blocked",
    "title": "Claude", "cwd": "/repo", "host": "host-b",
}

GATE = {
    "gate_id": "g_live_123",
    "tool": "send_to_session",
    "pane_id": "w1:p1",
    "agent": "opencode",
    "text": "git push origin main",
    "timeout_ms": 300000,
    "expires_in_s": 120,
}


def _load(karaoke_app, herd=()):
    harness = karaoke_app()
    # A crewed lead answers {panes, peers}; a solo one the plain list.
    harness.respond("/herd", herd if isinstance(herd, dict) else list(herd))
    harness.load()
    return harness


def _dispatch_pane_message(page, data):
    page.evaluate(
        """(data) => {
            navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data }));
        }""",
        data,
    )


def _publish_posts(harness):
    return [r for r in harness.requests
            if r.method == "POST" and "/call/context" in r.url]


def test_unknown_host_message_shows_honest_message_and_sends_nothing(karaoke_app):
    harness = _load(karaoke_app, herd=[LOCAL_PANE])
    page = harness.page
    _dispatch_pane_message(page, {
        "type": "brain-open-pane", "paneId": "w1:p9", "hostId": "ghost",
    })
    expect(page.locator("#toast")).to_contain_text("no está en tu crew")
    assert _publish_posts(harness) == [], \
        "an unknown host must never publish a selection"
    assert page.evaluate("() => window.location.search") == "", \
        "the focus message never touches the URL"


def test_known_host_message_selects_the_tapped_pane(karaoke_app):
    harness = _load(karaoke_app, herd=[LOCAL_PANE, REMOTE_PANE])
    page = harness.page
    _dispatch_pane_message(page, {
        "type": "brain-open-pane", "paneId": "host-b:w1:p1", "hostId": "host-b",
    })
    expect(page.locator("#pane-picker")).to_contain_text("Claude",
                                                         timeout=11000)
    viewed = [r for r in harness.requests
              if r.method == "GET" and "/view?" in r.url
              and "pane_id=host-b%3Aw1%3Ap1" in r.url]
    assert viewed, "the known-host message must address the qualified pane"


def test_message_without_host_keeps_today_behavior(karaoke_app):
    harness = _load(karaoke_app, herd=[LOCAL_PANE])
    page = harness.page
    _dispatch_pane_message(page, {"type": "brain-open-pane", "paneId": "w1:p9"})
    expect(page.locator("#pane-picker")).to_contain_text("OpenCode")


def test_gate_plus_unknown_host_keeps_the_gate_and_the_honest_host(karaoke_app):
    harness = _load(karaoke_app, herd=[LOCAL_PANE])
    harness.respond("/approval/current", {"approval": GATE},
                    query=("session_id",))
    page = harness.page
    page.goto(harness.origin + "/?gate=g_live_123&h=ghost", wait_until="load")
    # The gate card still opens…
    expect(page.locator("#approval-card")).to_be_visible()
    # …and the host verdict still answers honestly.
    expect(page.locator("#toast")).to_contain_text("no está en tu crew")
    # Both consumed once: the URL is cleaned either way.
    assert page.evaluate("() => window.location.search") == ""


def test_gate_plus_known_host_opens_the_gate_without_selection(karaoke_app):
    # gate+h without a pane_id: the verdict runs (no honest toast for a
    # known host) and there is NO pane to select — the gate card is the
    # whole outcome.
    harness = _load(karaoke_app, herd=[LOCAL_PANE, REMOTE_PANE])
    harness.respond("/approval/current", {"approval": GATE},
                    query=("session_id",))
    page = harness.page
    page.goto(harness.origin + "/?gate=g_live_123&h=host-b", wait_until="load")
    expect(page.locator("#approval-card")).to_be_visible()
    expect(page.locator("#toast")).not_to_contain_text("no está en tu crew")
    assert _publish_posts(harness) == [], \
        "a gate+h link without pane_id never publishes a selection"
    assert page.evaluate("() => window.location.search") == ""


def test_gate_link_without_host_stays_exactly_as_pn08(karaoke_app):
    # Differential: applyPaneDeepLink only consumes a gate when `h` is
    # present; the plain ?gate= cold start keeps its PN-08 behavior.
    harness = _load(karaoke_app)
    harness.respond("/approval/current", {"approval": GATE},
                    query=("session_id",))
    page = harness.page
    page.goto(harness.origin + "/?gate=g_live_123", wait_until="load")
    expect(page.locator("#approval-card")).to_be_visible()
    expect(page.locator("#approval-card .ap-text")).to_contain_text(
        "git push origin main")
    assert page.evaluate("() => window.location.search") == ""


def test_gate_host_link_resolves_the_requested_gate_not_another_live_gate(karaoke_app):
    # S3 differential (verifier regression probe): the card handling must
    # come from the REQUESTED gate id — never be mistaken for ordinary
    # boot recovery of the session's own live gate. A DIFFERENT gate is
    # live on the session: the requested g_live_123 is gone, so the
    # honest message for THE REQUESTED gate must show, and any card that
    # exists is the session's own live gate (pre-existing recovery),
    # never the requested id rendered wrong.
    harness = _load(karaoke_app, herd=[LOCAL_PANE])
    other = dict(GATE, gate_id="g_other_live", text="tarea de otro gate")
    harness.respond("/approval/current", {"approval": other},
                    query=("session_id",))
    page = harness.page
    page.goto(harness.origin + "/?gate=g_live_123&h=ghost", wait_until="load")
    # The requested gate resolves honestly…
    expect(page.locator("#toast")).to_contain_text("ya no está activa")
    # …and the host verdict still answers for the link's machine.
    expect(page.locator("#toast")).to_contain_text("no está en tu crew")
    assert page.evaluate("() => window.location.search") == ""
