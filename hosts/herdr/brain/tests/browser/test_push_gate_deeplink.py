"""PN-08 S1: the approval card opens from /?gate=<id> — browser side.

The cold start navigates to the deep link; the boot must consume the
parameter once (URL cleaned), resolve it against /approval/current and
open THE approval card only when THAT gate is still live. An unknown,
resolved or expired gate gets the honest localized toast — never a
wrong gate, never a silent nothing. The tap-never-approves contract
lives in tests/js/sw-push.test.js (the worker plan) and the recoverGate
unit pins in tests/js/approval.test.js; the worker message path for an
already-open window cannot run here (the harness blocks service
workers) and rides the structural pins in push-deeplink-wiring.test.js.
"""

from __future__ import annotations

GATE = {
    "gate_id": "g_live_123",
    "tool": "send_to_session",
    "pane_id": "w1:p1",
    "agent": "opencode",
    "text": "git push origin main",
    "timeout_ms": 300000,
    "expires_in_s": 120,
}


def _load_gate_link(karaoke_app, approval_body):
    harness = karaoke_app()
    harness.respond("/approval/current", approval_body, query=("session_id",))
    harness.load()
    # Cold start ON the deep link (load() boots the bare "/" first, so
    # this second navigation is the ?gate= cold start the spec names).
    harness.page.goto(harness.origin + "/?gate=g_live_123", wait_until="load")
    harness.page.wait_for_function(
        "() => __karaokeHarness.fetchCalls.some((c) => c.startsWith('/approval/current'))"
    )
    return harness


def test_a_live_gate_opens_the_card_and_consumes_the_parameter(karaoke_app):
    harness = _load_gate_link(karaoke_app, {"approval": GATE})
    page = harness.page
    from playwright.sync_api import expect

    expect(page.locator("#approval-card")).to_be_visible()
    expect(page.locator("#approval-card .ap-text")).to_contain_text(
        "git push origin main"
    )
    # Consumed once: the parameter never survives the handling.
    assert page.evaluate("() => window.location.search") == ""


def test_an_unknown_gate_shows_the_honest_message_and_no_card(karaoke_app):
    harness = _load_gate_link(karaoke_app, {"approval": None})
    page = harness.page
    from playwright.sync_api import expect

    expect(page.locator("#toast")).to_contain_text("ya no está activa")
    assert page.locator("#approval-card").count() == 0
    assert page.evaluate("() => window.location.search") == ""


def test_a_different_live_gate_never_renders_as_the_requested_one(karaoke_app):
    other = dict(GATE, gate_id="g_someone_else", text="tarea de otro gate")
    harness = _load_gate_link(karaoke_app, {"approval": other})
    page = harness.page
    from playwright.sync_api import expect

    # The honest message for the REQUESTED gate still shows…
    expect(page.locator("#toast")).to_contain_text("ya no está activa")
    # …and the only card that may exist is the session's own live gate
    # (the pre-existing boot recovery) — never the requested one.
    if page.locator("#approval-card").count():
        expect(page.locator("#approval-card .ap-text")).to_contain_text(
            "tarea de otro gate"
        )
