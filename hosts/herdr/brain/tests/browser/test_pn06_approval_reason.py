"""PN-06 S4 (client half): the approval card says why, in real Chromium.

A gate whose ``approval_payload`` carries the optional
``destructive_reason`` renders HIGHLIGHTED (``.ap-card.destructive``)
with the reason line visible; a gate without the field renders exactly
as before — no highlight, no reason line, nothing moved.

The gate arms through the boot recovery path (T7): the overridden
``GET /approval/current`` answers a LIVE gate, exactly the payload a
real /ask would have carried. Measured at 390×844 under
``prefers-reduced-motion`` like the other PN-06 probes.
"""

from __future__ import annotations

from playwright.sync_api import expect

VIEWPORT = {"width": 390, "height": 844}

DESTRUCTIVE = "rm -rf build"
MATCH_LABEL = "rm -r (borrado recursivo)"

COMPOSER_PANE = [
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
    "status": {"active": True, "pane_id": "w1:p2", "agent": "opencode", "agent_status": "working"},
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

APPROVAL_BASE = {
    "gate_id": "g-pn06",
    "tool": "send_to_session",
    "pane_id": "w1:p2",
    "agent": "opencode",
    "text": DESTRUCTIVE,
    "timeout_ms": 300000,
    "expires_in_s": 60,
}


def _approval_app(karaoke_app, approval):
    harness = karaoke_app()
    harness.respond("/herd", COMPOSER_PANE)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/approval/current", {"approval": approval}, query=("session_id",))
    harness.page.emulate_media(reduced_motion="reduce")
    harness.load()
    harness.page.set_viewport_size(VIEWPORT)
    return harness, harness.page


def test_approval_card_highlights_a_destructive_gate_and_shows_why(karaoke_app):
    """S4: a gate carrying destructive_reason renders the highlight and
    the reason line."""
    _, page = _approval_app(karaoke_app, {**APPROVAL_BASE, "destructive_reason": MATCH_LABEL})
    expect(page.locator("#approval-card")).to_be_visible()
    expect(page.locator("#approval-card.ap-card.destructive")).to_be_visible()
    expect(page.locator("#approval-card .ap-reason")).to_contain_text(MATCH_LABEL)


def test_approval_card_without_reason_stays_unhighlighted(karaoke_app):
    """S4: a non-destructive gate (no reason field) renders exactly as
    before — no highlight, no visible reason line."""
    _, page = _approval_app(karaoke_app, dict(APPROVAL_BASE))
    expect(page.locator("#approval-card")).to_be_visible()
    assert page.locator("#approval-card.ap-card.destructive").count() == 0
    reason = page.locator("#approval-card .ap-reason")
    assert not reason.is_visible()
    assert (reason.text_content() or "") == ""
