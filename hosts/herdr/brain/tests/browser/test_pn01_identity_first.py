"""PN-01 first run: locked header, honest copy, identity-first Ajustes.

On a pairing-enforced brain an unpaired device answers 403
«dispositivo no emparejado» on every poll. The PWA must say so — the
header shows the locked label (never «conectando…» forever), no toast
dresses the refusal up as «sin conexión», and the pairing offer lands
with the form in view at a phone-sized viewport (S1/S3/S4).

Measured live at 390×844 per the audit that opened PN-01: the old sheet
buried #pairing-box behind eight preference rows (Emparejar at y≈890,
off screen); the identity section now sits first.

Timing (correction 1): #settings-sheet opens with a 0.3 s transform
transition from translateY(105%). The settled layout is always the
same, but the rect a test reads DURING the slide is not: on a loaded
machine the composited transform lags the clock, so one and the same
pre-correction test measured the form top at 354.6 on one machine and
at 938 / 779 / 651 on another (the independent verifier's 6/6 failure).
Waiting on wall-clock time, animation frames or a stable rect cannot
make that deterministic. This file therefore boots the page under
prefers-reduced-motion, which the sheet's CSS honors with
`transition: none`: the open sheet lands at its FINAL geometry the
instant its class lands, in every environment. The in-viewport and the
focus assertions are unchanged.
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

LOCKED_LABEL = "bloqueado: empareja este dispositivo"
LOCKED_REPLY_TOAST = "No se pudo enviar: empareja este dispositivo"

# One frame, one read: the viewport, the sheet's in-flight animations and
# both rects come from the same layout, so the assertion never mixes two
# moments. `anims` is the tripwire for the reduced-motion premise: under
# "reduce" the sheet must open with no transition at all.
GEOMETRY_JS = """
() => {
  const rect = (selector) => {
    const box = document.querySelector(selector).getBoundingClientRect();
    return { top: box.top, bottom: box.bottom, left: box.left, right: box.right };
  };
  return {
    width: window.innerWidth,
    height: window.innerHeight,
    anims: document.querySelector("#settings-sheet").getAnimations().length,
    form: rect("#pairing-box .pair-form"),
    submit: rect("#pairing-box .pair-submit"),
  };
}
"""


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
    # Before the first navigation (see "Timing" in the module docstring):
    # booting under reduced motion removes the sheet's opening slide and
    # keeps its settled layout, so a geometry read does not depend on how
    # loaded the machine is.
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    return harness, page


def _assert_inside_viewport(box, name):
    assert 0 <= box["top"], (name, box)
    assert box["bottom"] <= VIEWPORT["height"], (name, box)
    assert 0 <= box["left"], (name, box)
    assert box["right"] <= VIEWPORT["width"], (name, box)


def test_locked_boot_shows_the_pairing_form_in_view_at_phone_size(karaoke_app):
    """S1+S4: /herd 403 → header locked (never conectando…), Ajustes
    auto-opens with the pairing card FIRST, form + Emparejar button
    fully inside the 390×844 viewport, code input focused."""
    _, page = _page(karaoke_app, herd_status=403, herd_payload=NOT_PAIRED)

    # The offer opened the sheet; under reduced motion it is already at
    # its final geometry.
    expect(page.locator("#settings-sheet")).to_have_class("open")
    code = page.locator("#pairing-box .pair-code")
    expect(code).to_be_visible()

    # The card and its submit button are reachable WITHOUT scrolling:
    # both fully inside the viewport (boundingClientRect assertion).
    geometry = page.evaluate(GEOMETRY_JS)
    assert geometry["anims"] == 0, "the sheet must open with no transition in flight"
    assert (geometry["width"], geometry["height"]) == (390, 844), geometry
    _assert_inside_viewport(geometry["form"], "pairing form")
    _assert_inside_viewport(geometry["submit"], "Emparejar button")

    # And the identity section title is the first content of the sheet.
    first_title = page.locator("#settings-sheet .s-body > .s-section-title").first
    expect(first_title).to_have_text("Identidad")

    # End state: the header states the lock and the code input has focus.
    expect(page.locator("#pane-picker-label")).to_have_text(LOCKED_LABEL)
    expect(code).to_be_focused()


def test_reply_403_toasts_the_lock_never_offline(karaoke_app):
    """S3: a refused reply names the pairing cause, never «sin conexión»."""
    _, page = _page(karaoke_app, reply_status=403, reply_payload=NOT_PAIRED)

    expect(page.locator("#pane-reply")).to_be_visible()
    page.locator("#pane-reply-input").fill("deploy the fix")
    page.locator("#pane-reply-send").click()

    # The expectation retries until the refusal toast's own text is on
    # screen, whatever the round trip cost; the read below is then the
    # final copy, never a transient one.
    toast = page.locator("#toast")
    expect(toast).to_be_visible()
    expect(toast).to_contain_text(LOCKED_REPLY_TOAST)
    assert "sin conexión" not in (toast.text_content() or "")
