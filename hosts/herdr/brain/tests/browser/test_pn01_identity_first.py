"""PN-01 first run: locked header, honest copy, identity-first Ajustes.

On a pairing-enforced brain an unpaired device answers 403
«dispositivo no emparejado» on every poll. The PWA must say so — the
header shows the locked label (never «conectando…» forever), no toast
dresses the refusal up as «sin conexión», and the pairing offer lands
with the form in view at a phone-sized viewport (S1/S3/S4).

Measured live at 390×844 per the audit that opened PN-01: the old sheet
buried #pairing-box behind eight preference rows (Emparejar at y≈890,
off screen); the identity section now sits first.
"""

from __future__ import annotations

from playwright.sync_api import expect

WORKING_AGENT = [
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

NOT_PAIRED = {"detail": "dispositivo no emparejado"}

VIEWPORT = {"width": 390, "height": 844}


def _page(karaoke_app, *, herd_status=200, herd_payload=None, reply_status=200,
          reply_payload=None):
    harness = karaoke_app()
    harness.respond(
        "/herd",
        herd_payload if herd_payload is not None else WORKING_AGENT,
        status=herd_status,
    )
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond(
        "/pane/reply",
        reply_payload if reply_payload is not None else {"ok": True},
        method="POST",
        status=reply_status,
    )
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    return harness, page


def test_locked_boot_shows_the_pairing_form_in_view_at_phone_size(karaoke_app):
    """S1+S4: /herd 403 → header locked (never conectando…), Ajustes
    auto-opens with the pairing card FIRST, form + Emparejar button
    fully inside the 390×844 viewport, code input focused."""
    _, page = _page(karaoke_app, herd_status=403, herd_payload=NOT_PAIRED)

    # The offer opened the sheet and the header states the lock.
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator("#pane-picker-label")).to_have_text(
        "bloqueado: empareja este dispositivo"
    )

    code = page.locator("#pairing-box .pair-code")
    expect(code).to_be_visible()
    expect(code).to_be_focused()

    # The card and its submit button are reachable WITHOUT scrolling:
    # both fully inside the viewport (boundingClientRect assertion).
    form = page.locator("#pairing-box .pair-form").bounding_box()
    submit = page.locator("#pairing-box .pair-submit").bounding_box()
    assert form is not None, "the pairing form rendered"
    assert submit is not None, "the Emparejar button rendered"
    assert form["y"] >= 0, form
    assert form["y"] + form["height"] <= VIEWPORT["height"], form
    assert submit["y"] >= 0, submit
    assert submit["y"] + submit["height"] <= VIEWPORT["height"], submit

    # And the identity section title is the first content of the sheet.
    first_title = page.locator("#settings-sheet .s-body > .s-section-title").first
    expect(first_title).to_have_text("Identidad")


def test_reply_403_toasts_the_lock_never_offline(karaoke_app):
    """S3: a refused reply names the pairing cause, never «sin conexión»."""
    _, page = _page(karaoke_app, reply_status=403, reply_payload=NOT_PAIRED)

    expect(page.locator("#pane-reply")).to_be_visible()
    page.locator("#pane-reply-input").fill("deploy the fix")
    page.locator("#pane-reply-send").click()

    toast = page.locator("#toast")
    expect(toast).to_be_visible()
    text = toast.text_content() or ""
    assert "empareja este dispositivo" in text, text
    assert "sin conexión" not in text, text
