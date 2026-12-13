"""PN-19b: a 10+ checkbox multiselect with unavailable rows, in real
Chromium.

The server marks a checkbox row it cannot answer safely with
``options[i].unavailable_reason`` (display-only; nothing executable
rides the payload). The card must render such a row DISABLED — the
terminal's own checked state, announced ``aria-disabled="true"``, a
short explanation in the page language — while every supported row
toggles and submits exactly as before. When a submit still reaches the
refusal (a prechecked unavailable row rides the honest payload), the
card shows the dedicated ``unsupported_checkbox`` line — never the
«el diálogo cambió» misread — while a string-detail 409 keeps it.

Measured at 390×844 (the phone the milestone names) on an ELEVEN-row
payload: geometry is read in ONE frame on a settled layout, booting
under ``prefers-reduced-motion`` like tests/browser/test_pn01_identity_first.py
so no in-flight transition can split the read across two layouts.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

VIEWPORT = {"width": 390, "height": 844}

BLOCKED_CLAUDE = [
    {
        "pane_id": "w1:p3",
        "agent": "claude",
        "agent_status": "blocked",
        "title": "Claude | multiselección",
        "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444444",
        "focused": True,
        "last_turn": None,
    }
]

UNAVAILABLE = "unsupported_checkbox"


def _eleven_rows():
    """Eleven checkbox rows plus the unnumbered walk row: rows 2 and 7
    carry the server's unavailable mark, row 7 PRECHECKED (the state
    the terminal shows must ride the honest payload)."""
    checkboxes = [
        {"label": f"Opción {i}", "description": "", "checked": False}
        for i in range(11)
    ]
    checkboxes[2] = {
        "label": "Opción 2 (no admitida)",
        "description": "",
        "checked": False,
        "unavailable_reason": UNAVAILABLE,
    }
    checkboxes[7] = {
        "label": "Opción 7 (no admitida, ya marcada)",
        "description": "",
        "checked": True,
        "unavailable_reason": UNAVAILABLE,
    }
    return checkboxes + [{"label": "Submit", "description": "", "checked": None}]


ELEVEN_ROWS = {
    "agent": "claude",
    "kind": "multiselect",
    "question": "¿Qué tipos de pruebas quieres ejecutar en este repo?",
    "options": _eleven_rows(),
    "fingerprint": "fp-pn19b",
    "recipe": "keys",
}

VIEW_ELEVEN = {
    "status": {"active": True, "pane_id": "w1:p3", "agent": "claude",
               "agent_status": "blocked"},
    "screen": "multiselect 11",
    "transcript": None,
    "structured": ELEVEN_ROWS,
    "pending": {"detected": True, "kind": "question", "excerpt": "multiselect 11"},
}

EXPLANATION = "no se puede cambiar desde aquí"


def _load(karaoke_app):
    """Boot under reduced motion (one settled layout, no in-flight
    transition) at the phone viewport, like the PN-01 harness."""
    harness = karaoke_app()
    harness.respond("/herd", BLOCKED_CLAUDE)
    harness.respond("/view", VIEW_ELEVEN, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    return harness, page


def _row(page, index):
    return page.locator(f'#dialog-buttons button[data-index="{index}"]')


# One frame, one read: the viewport, the animation tripwire and every
# row's rect come from the same settled layout (PN-01's discipline).
GEOMETRY_JS = """
() => {
  const rows = [...document.querySelectorAll('#dialog-buttons button')]
    .map(button => {
      const box = button.getBoundingClientRect();
      return { index: button.dataset.index ?? 'submit',
               top: box.top, height: box.height,
               left: box.left, right: box.right };
    });
  return {
    width: window.innerWidth,
    height: window.innerHeight,
    anims: document.querySelector("#dialog-buttons").getAnimations().length,
    rows,
  };
}
"""


def _view_reads(harness):
    return [r for r in harness.requests if r.url.endswith("/view")]


def _wait_for_view_reads(harness, minimum):
    import time

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if len(_view_reads(harness)) >= minimum:
            return
        harness.page.wait_for_timeout(250)
    raise AssertionError("the PWA never re-read /view")


def test_unavailable_rows_render_disabled_explained_and_settled(karaoke_app):
    """S1+S5: the two unavailable rows are disabled, announced
    aria-disabled, show the terminal's own state and the explanation;
    every supported row stays enabled. Eleven rows + the walk row lay
    out stacked at 390×844 in one settled frame."""
    _, page = _load(karaoke_app)

    locked_off = _row(page, 2)
    expect(locked_off).to_be_disabled()
    expect(locked_off).to_have_attribute("aria-disabled", "true")
    expect(locked_off).to_have_attribute("aria-pressed", "false")
    expect(locked_off).to_contain_text(EXPLANATION)
    expect(locked_off).to_contain_text("Opción 2 (no admitida)")

    locked_on = _row(page, 7)
    expect(locked_on).to_be_disabled()
    expect(locked_on).to_have_attribute("aria-disabled", "true")
    expect(locked_on).to_have_attribute("aria-pressed", "true")
    expect(locked_on).to_contain_text(EXPLANATION)

    for supported in (0, 1, 3, 10):
        expect(_row(page, supported)).to_be_enabled()
    walk_row = _row(page, 11)
    expect(walk_row).to_be_disabled()
    assert walk_row.get_attribute("aria-disabled") is None  # the old walk-row shape

    geometry = page.evaluate(GEOMETRY_JS)
    assert (geometry["width"], geometry["height"]) == (390, 844), geometry
    assert geometry["anims"] == 0, "no transition may run while geometry is read"
    rows = geometry["rows"]
    # Eleven checkbox rows + the walk row (data-index) + the explicit
    # submit button the card owns.
    assert len(rows) == 13
    assert rows[-1]["index"] == "submit", rows
    assert all(row["height"] >= 44 for row in rows), rows
    assert all(row["left"] >= 0 and row["right"] <= 390 for row in rows), rows
    tops = [row["top"] for row in rows]
    assert tops == sorted(tops) and len(set(tops)) == len(tops), rows


def test_unavailable_rows_never_toggle_and_submit_stays_honest(karaoke_app):
    """S1+S2: tapping an unavailable row moves nothing; the submit sends
    every checked row the terminal shows — the prechecked unavailable
    row rides, the unchecked one never enters."""
    harness, page = _load(karaoke_app)
    harness.respond(
        "/pane/dialog/answer", {"ok": True, "choices": [0, 7, 10]},
        method="POST")

    # A disabled row swallows the activation: no toggle, no POST.
    _row(page, 2).evaluate("button => button.click()")
    expect(_row(page, 2)).to_have_attribute("aria-pressed", "false")

    _row(page, 0).click()
    _row(page, 10).click()
    expect(_row(page, 0)).to_have_attribute("aria-pressed", "true")
    expect(_row(page, 10)).to_have_attribute("aria-pressed", "true")

    with page.expect_request(
        lambda request: request.url.endswith("/pane/dialog/answer")
        and request.method == "POST"
    ) as captured:
        page.locator("#dialog-buttons button[data-submit]").click()

    assert json.loads(captured.value.post_data) == {
        "pane_id": "w1:p3", "fingerprint": "fp-pn19b", "choices": [0, 7, 10],
    }
    posts = [r for r in harness.requests
             if r.method == "POST" and r.url.endswith("/pane/dialog/answer")]
    assert len(posts) == 1  # the locked row's tap never left


def test_structured_409_shows_the_dedicated_message(karaoke_app):
    """S3: the refusal naming unsupported_checkbox gets its own honest
    line — why (cannot be changed from here) and that nothing left —
    never the «el diálogo cambió» misread."""
    harness, page = _load(karaoke_app)
    # The REAL wire shape: FastAPI wraps HTTPException's detail, so the
    # body is {"detail": {reason, message}} (server.py:4454-4458 raises
    # with no custom handler; probe-verified with fastapi.testclient).
    harness.respond(
        "/pane/dialog/answer",
        {"detail": {"reason": UNAVAILABLE,
                    "message": "This checkbox cannot be answered safely."}},
        method="POST",
        status=409,
    )

    _row(page, 0).click()
    page.locator("#dialog-buttons button[data-submit]").click()

    status = page.locator("#dialog-status")
    expect(status).to_be_visible()
    expect(status).to_contain_text("no se envió nada")
    expect(status).to_contain_text("casilla")
    assert "cambió" not in (status.text_content() or "")


def test_string_detail_409_keeps_the_changed_message(karaoke_app):
    """S3: the drift refusal (a string detail, the real FastAPI shape)
    keeps today's «el diálogo cambió» message."""
    harness, page = _load(karaoke_app)
    # The real drift refusal rides wrapped too: {"detail": "..."}.
    harness.respond(
        "/pane/dialog/answer",
        {"detail": "El diálogo cambió antes de responder; nada se envió."},
        method="POST",
        status=409,
    )

    _row(page, 0).click()
    page.locator("#dialog-buttons button[data-submit]").click()

    status = page.locator("#dialog-status")
    expect(status).to_contain_text("cambió")
    assert "casilla" not in (status.text_content() or "")


def test_same_fingerprint_repaint_reapplies_the_unavailable_state(karaoke_app):
    """POST-06B proved the agent can redraw the SAME dialog without
    moving the fingerprint — so a re-read can carry a NEW unavailable
    mark on a row that used to be supported. The card must re-apply the
    row's disabled state (and drop it when the mark goes away): the DOM
    never invites a tap the model refuses."""
    harness, page = _load(karaoke_app)
    reads = len(_view_reads(harness))
    row0 = _row(page, 0)
    expect(row0).to_be_enabled()

    marked = {
        **ELEVEN_ROWS,
        "options": [
            {**ELEVEN_ROWS["options"][0], "unavailable_reason": UNAVAILABLE},
            *ELEVEN_ROWS["options"][1:],
        ],
    }
    harness.respond(
        "/view", {**VIEW_ELEVEN, "structured": marked}, query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)

    expect(row0).to_be_disabled()
    expect(row0).to_have_attribute("aria-disabled", "true")
    expect(row0).to_have_attribute("aria-pressed", "false")
    expect(row0).to_contain_text(EXPLANATION)

    harness.respond("/view", VIEW_ELEVEN, query=("pane_id",))
    _wait_for_view_reads(harness, reads + 2)

    expect(row0).to_be_enabled()
    assert row0.get_attribute("aria-disabled") is None
