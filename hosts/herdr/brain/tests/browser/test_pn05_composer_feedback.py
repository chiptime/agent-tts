"""PN-05: the composer's Steer gesture is visible and never accidental.

The long-press used to be the WHOLE steer surface (nothing in the UI
hinted at it) and the hold fired blindly at 600 ms: an imprecise tap
that slid a finger silently injected into a running turn. Now:

- the composer shows, in the page language, that HOLDING Enviar steers
  the running turn;
- a hold steers only after the full deliberate delay AND while the
  pointer stays put on the button — moving beyond a small radius,
  leaving the button, a pointercancel or a release before the delay
  never steers;
- a release before the delay submits normally (steer absent from the
  payload — the wire body is byte-identical to today's);
- the steer send shows its brief confirmation toast.

Measured at 390×844 (the phone the milestone names) on a settled
layout, booting under ``prefers-reduced-motion`` like
tests/browser/test_pn01_identity_first.py so no in-flight transition
can split the read across two layouts.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

VIEWPORT = {"width": 390, "height": 844}

HOLD_MS = 600          # the app's STEER_HOLD_MS
WAIT_AFTER_CANCEL = 900  # > HOLD_MS: a hold that survived must have fired

PANE = "w1:p5"

IDLE_OPENCODE_HERD = [
    {
        "pane_id": PANE,
        "agent": "opencode",
        "agent_status": "idle",
        "title": "OC | agent-tts",
        "cwd": "/home/user/repo",
        "session_id": "00000000-1111-2222-3333-444444444444",
        "focused": True,
        "last_turn": None,
        "model": "glm-4.7",
    }
]

IDLE_VIEW = {
    "status": {"active": False, "pane_id": PANE, "agent": "opencode",
               "agent_status": "idle"},
    "screen": None,
    "screen_runs": None,
    "transcript": None,
    "pending": {"detected": False},
}

TEXT = "prueba amable"  # never trips the destructive guard
HINT = "Mantén pulsado Enviar para dirigir el turno en curso"
STEERED = "Dirigido: inyectado en el turno en curso"


def _load(karaoke_app):
    """Boot under reduced motion (one settled layout, no in-flight
    transition) at the phone viewport, like the PN-01 harness."""
    harness = karaoke_app()
    harness.respond("/herd", IDLE_OPENCODE_HERD)
    harness.respond("/view", IDLE_VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    return harness, page


def _reply_posts(harness):
    return [r for r in harness.requests
            if r.method == "POST" and r.url.endswith("/pane/reply")]


def _await_posts(harness, minimum, timeout_s=5.0):
    """Bounded wait until harness.requests records the reply POSTs: the
    route handler appends after Playwright's request event fires, so the
    list lags behind expect_request by a beat."""
    import time

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if len(_reply_posts(harness)) >= minimum:
            return _reply_posts(harness)
        harness.page.wait_for_timeout(100)
    return _reply_posts(harness)


def _press(page, *, hold_ms=None, move_dx=0, cancel=False, leave=False):
    """One real pointer gesture on the send button, centered."""
    box = page.locator("#pane-reply-send").bounding_box()
    assert box, "the send button never laid out"
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    if move_dx:
        # A deliberate slide that stays ON the button (the button is
        # far wider than the cancel radius — pointerleave never fires).
        page.mouse.move(cx + move_dx, cy, steps=2)
    if hold_ms:
        page.wait_for_timeout(hold_ms)
    if cancel:
        page.locator("#pane-reply-send").dispatch_event("pointercancel")
        page.wait_for_timeout(WAIT_AFTER_CANCEL)
    if leave:
        page.mouse.move(cx, cy - (box["height"]), steps=2)  # off the button
        page.wait_for_timeout(WAIT_AFTER_CANCEL)
    page.mouse.up()


def test_the_composer_shows_the_steer_hint(karaoke_app):
    """S1: the composer carries, in the page language, the visible hint
    that holding Enviar steers the running turn — one settled frame at
    390×844, inside the composer's own row stack."""
    harness, page = _load(karaoke_app)
    hint = page.locator("#steer-hint")
    expect(hint).to_be_visible()
    expect(hint).to_have_text(HINT)

    geometry = page.evaluate(
        """() => {
          const hint = document.getElementById('steer-hint');
          const form = document.getElementById('pane-reply');
          const send = document.getElementById('pane-reply-send');
          const hb = hint.getBoundingClientRect();
          const fb = form.getBoundingClientRect();
          const sb = send.getBoundingClientRect();
          return {
            width: window.innerWidth,
            anims: hint.getAnimations().length,
            hint: {top: hb.top, height: hb.height, left: hb.left, right: hb.right},
            form: {top: fb.top, bottom: fb.bottom},
            send: {top: sb.top, bottom: sb.bottom, left: sb.left},
          };
        }"""
    )
    assert (geometry["width"]) == 390, geometry
    assert geometry["anims"] == 0, "no transition may run while geometry is read"
    assert geometry["hint"]["left"] >= 0 and geometry["hint"]["right"] <= 390
    assert geometry["hint"]["height"] > 0
    # The hint lives UNDER the input/send row, inside the composer.
    assert geometry["hint"]["top"] >= geometry["send"]["bottom"] - 2, geometry
    assert geometry["hint"]["top"] >= geometry["form"]["top"], geometry


def test_a_fast_tap_submits_normally_and_never_steers(karaoke_app):
    """S1: Steer is never the default action — a plain tap sends exactly
    today's body (no ``steer`` key anywhere on the wire)."""
    harness, page = _load(karaoke_app)
    page.fill("#pane-reply-input", TEXT)

    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ) as captured:
        page.locator("#pane-reply-send").click()

    assert json.loads(captured.value.post_data) == {"pane_id": PANE, "text": TEXT}
    assert len(_await_posts(harness, 1)) == 1  # the release never re-sends


def test_release_before_the_delay_submits_normally(karaoke_app):
    """S1: a hold released before the full deliberate delay is a plain
    submit — today's body, one POST."""
    harness, page = _load(karaoke_app)
    page.fill("#pane-reply-input", TEXT)

    box = page.locator("#pane-reply-send").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.wait_for_timeout(HOLD_MS // 2)
    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ):
        page.mouse.up()

    posts = _await_posts(harness, 1)
    assert len(posts) == 1, posts
    assert json.loads(posts[0].post_data) == {"pane_id": PANE, "text": TEXT}


def test_a_full_hold_steers_with_its_confirmation(karaoke_app):
    """S1: holding past the full delay injects into the running turn —
    the payload carries steer exactly as today — and the brief
    confirmation is visible."""
    harness, page = _load(karaoke_app)
    page.fill("#pane-reply-input", TEXT)

    box = page.locator("#pane-reply-send").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ) as captured:
        pass
    page.mouse.up()

    assert json.loads(captured.value.post_data) == {
        "pane_id": PANE, "text": TEXT, "steer": True,
    }
    # The successful steer confirms ITSELF, briefly and steer-specific.
    expect(page.locator("#toast")).to_contain_text(STEERED, timeout=3000)
    assert len(_await_posts(harness, 1)) == 1  # the release never re-sends


def test_moving_beyond_a_small_radius_never_steers(karaoke_app):
    """S1: a finger that slides beyond the small radius mid-hold cancels
    the steer — the release then submits normally (one plain POST)."""
    harness, page = _load(karaoke_app)
    page.fill("#pane-reply-input", TEXT)

    box = page.locator("#pane-reply-send").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    # A deliberate slide that stays ON the button (the button is far
    # wider than the cancel radius — pointerleave never fires).
    page.mouse.move(cx + 20, cy, steps=2)
    page.wait_for_timeout(WAIT_AFTER_CANCEL)  # the hold deadline, cancelled
    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ):
        page.mouse.up()

    posts = _await_posts(harness, 1)
    assert len(posts) == 1, posts
    assert json.loads(posts[0].post_data) == {"pane_id": PANE, "text": TEXT}
    assert STEERED not in (page.locator("#toast").text_content() or "")


def test_leaving_the_button_never_steers(karaoke_app):
    """S1: the hold dies when the pointer leaves the button — no POST
    from the hold; the later plain tap submits normally."""
    harness, page = _load(karaoke_app)
    page.fill("#pane-reply-input", TEXT)

    _press(page, hold_ms=HOLD_MS // 2, leave=True)

    assert _reply_posts(harness) == [], "the abandoned hold must never POST"
    page.wait_for_timeout(300)
    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ):
        page.locator("#pane-reply-send").click()
    posts = _await_posts(harness, 1)
    assert len(posts) == 1, posts
    assert json.loads(posts[0].post_data) == {"pane_id": PANE, "text": TEXT}


def test_a_pointercancel_never_steers(karaoke_app):
    """S1: a pointercancel mid-hold (the browser reclaiming the gesture,
    e.g. a scroll winning) kills the hold — the hold deadline passes
    silently and the release afterwards is a plain submit, never a
    steer."""
    harness, page = _load(karaoke_app)
    page.fill("#pane-reply-input", TEXT)

    box = page.locator("#pane-reply-send").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.wait_for_timeout(HOLD_MS // 2)
    page.locator("#pane-reply-send").dispatch_event("pointercancel")
    page.wait_for_timeout(WAIT_AFTER_CANCEL)  # the hold deadline, cancelled
    with page.expect_request(
        lambda r: r.url.endswith("/pane/reply") and r.method == "POST"
    ):
        page.mouse.up()

    posts = _await_posts(harness, 1)
    assert len(posts) == 1, posts  # only the plain submit of the release
    assert json.loads(posts[0].post_data) == {"pane_id": PANE, "text": TEXT}


# ── S2: a failed model switch is visible ────────────────────────────────
#
# The sheet's «Cambiar modelo» tap posts the SAME /pane/reply body as
# today; only the non-OK path changes: every swallowed failure now
# toasts its real cause exactly like a failed reply, and the pairing
# 403 keeps opening the recovery flow.

SWITCH_DETAIL = "el CLI no respondió"


def _load_switch(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", IDLE_OPENCODE_HERD)
    harness.respond("/view", IDLE_VIEW, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.respond("/session/roots", {
        "roots": [], "recents": [], "spaces": [], "harnesses": [],
        "mux": {"name": "herdr", "children": ["herdr"]},
    })
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    return harness, page


def _open_sheet_and_tap_switch(page):
    page.locator("#pane-picker").click()
    switch = page.locator("#conv-model")
    expect(switch).to_be_visible()
    switch.click()


def test_a_failed_switch_toasts_the_real_cause(karaoke_app):
    """S2: any non-OK switch answer toasts its real detail, the same way
    a failed reply does — never swallowed."""
    harness, page = _load_switch(karaoke_app)
    harness.respond(
        "/pane/reply", {"detail": SWITCH_DETAIL}, method="POST", status=500,
    )

    _open_sheet_and_tap_switch(page)

    expect(page.locator("#toast")).to_contain_text(
        "No se pudo enviar: " + SWITCH_DETAIL, timeout=3000,
    )


def test_a_403_switch_still_offers_pairing_and_names_the_lock(karaoke_app):
    """S2: the pairing 403 keeps opening the recovery flow AND names the
    lock — the offer is not the silence of the other failures."""
    harness, page = _load_switch(karaoke_app)
    harness.respond(
        "/pane/reply", {"detail": "dispositivo no emparejado"},
        method="POST", status=403,
    )

    _open_sheet_and_tap_switch(page)

    expect(page.locator("#toast")).to_contain_text(
        "No se pudo enviar: empareja este dispositivo", timeout=3000,
    )
    # The offer paints the pairing card INSIDE Ajustes and opens the
    # sheet: live (no inert), visible over the closed state.
    settings = page.locator("#settings-sheet")
    expect(settings).not_to_have_attribute("inert", "")
    assert "open" in (settings.get_attribute("class") or ""), (
        settings.get_attribute("class"))


# ── S3: rows carry their context without hover ──────────────────────────
#
# The sheet rows keep the last turn behind `title` — which does not
# exist on a phone. Working and blocked rows now paint a clipped
# in-row excerpt of the verbatim last-turn text; the full text still
# rides the existing `title` for desktop pointers.

LONG_TURN = ("Estoy refactorizando el módulo de audio y también revisando "
             "los tests de streaming antes de abrir el cambio a revisión")

HERD_WITH_CONTEXT = [
    {
        "pane_id": "w1:p1", "agent": "opencode", "agent_status": "working",
        "title": "OC | refactor", "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444444", "focused": True,
        "last_turn": {"text": LONG_TURN},
    },
    {
        "pane_id": "w1:p2", "agent": "claude", "agent_status": "blocked",
        "title": "Claude | pregunta", "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444445", "focused": False,
        "last_turn": {"text": "¿Confirmo el borrado de la rama vieja?"},
    },
    {
        "pane_id": "w1:p3", "agent": "codex", "agent_status": "idle",
        "title": "Codex | espera", "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444446", "focused": False,
        "last_turn": {"text": "Listo, sin cambios pendientes"},
    },
]


def _load_sheet(karaoke_app, herd=HERD_WITH_CONTEXT):
    harness = karaoke_app()
    harness.respond("/herd", herd)
    harness.respond("/view", IDLE_VIEW, query=("pane_id",))
    harness.respond("/session/roots", {
        "roots": [], "recents": [], "spaces": [], "harnesses": [],
        "mux": {"name": "herdr", "children": ["herdr"]},
    })
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    page.locator("#pane-picker").click()
    expect(page.locator("#conv-list")).to_be_visible()
    return harness, page


def test_working_and_blocked_rows_show_the_last_turn_in_row(karaoke_app):
    """S3: working and blocked rows paint the verbatim last turn inside
    the row, clipped (ellipsis), while the full text stays on title."""
    _, page = _load_sheet(karaoke_app)

    for pane, own_text in (("w1:p1", LONG_TURN),
                           ("w1:p2", "¿Confirmo el borrado de la rama vieja?")):
        row = page.locator(f'#conv-list .conv-row[data-pane="{pane}"]')
        excerpt = row.locator(".cr-last")
        expect(excerpt).to_be_visible()
        clip = page.evaluate(
            """() => {
              const el = document.querySelector(
                '#conv-list .conv-row[data-pane="w1:p1"] .cr-last');
              return {text: el.textContent,
                      clipped: el.scrollWidth > el.clientWidth,
                      overflow: getComputedStyle(el).textOverflow};
            }"""
        )
        assert clip["text"].startswith("Estoy refactorizando"), clip
        assert clip["clipped"] and clip["overflow"] == "ellipsis", clip
        title = row.get_attribute("title")
        assert own_text in title, title[:120]

    blocked = page.locator('#conv-list .conv-row[data-pane="w1:p2"]')
    assert "¿Confirmo el borrado de la rama vieja?" in blocked.get_attribute("title")


def test_idle_rows_keep_no_excerpt_and_rows_survive_repaints(karaoke_app):
    """S3: an idle row shows no excerpt (the spec names working and
    blocked), and a repainted working row keeps its excerpt — the 5s
    poll must never drop it."""
    harness, page = _load_sheet(karaoke_app)

    idle = page.locator('#conv-list .conv-row[data-pane="w1:p3"]')
    assert idle.locator(".cr-last").is_hidden()

    # A repaint with the same payload keeps the excerpt painted.
    harness.respond("/herd", HERD_WITH_CONTEXT)
    page.wait_for_timeout(300)
    working = page.locator('#conv-list .conv-row[data-pane="w1:p1"]')
    expect(working.locator(".cr-last")).to_be_visible()
    assert LONG_TURN in (working.get_attribute("title") or "")


# ── S5: diagnostics are reachable ───────────────────────────────────────
#
# Voice diagnostics hid behind an idle-only long-press on 📞. Ajustes
# now carries a visible entry that opens the SAME panel — the gesture
# keeps working and nothing new is fetched at boot.


def test_settings_opens_the_voice_diagnostics(karaoke_app):
    """S5: Ajustes has a visible entry; tapping it opens the diagnostics
    panel over one layer (Ajustes closes), with no new fetch."""
    harness, page = _load(karaoke_app)

    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    entry = page.locator("#diag-open")
    expect(entry).to_be_visible()

    entry.click()

    expect(page.locator("#diag-panel")).to_be_visible()
    settings_class = page.locator("#settings-sheet").get_attribute("class")
    assert "open" not in (settings_class or ""), settings_class
    # The panel opens from LOCAL state only: no request was made while
    # the sheet was open beyond the sheet's own declared fetches.
    assert [r for r in harness.requests
            if r.method != "GET" and r.url.endswith("/pane/reply")] == []


def test_the_longpress_gesture_still_opens_diagnostics(karaoke_app):
    """S5: the existing idle-only long-press on the call button keeps
    working (pinned, unchanged)."""
    _, page = _load(karaoke_app)

    btn = page.locator("#call-btn")
    box = btn.bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.wait_for_timeout(1000)  # the 800ms long-press fires
    page.mouse.up()

    expect(page.locator("#diag-panel")).to_be_visible()
