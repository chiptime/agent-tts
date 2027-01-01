"""P132-20 — the key-sequence staging strip (static/keys-queue.js).

Behind a «Secuencia» toggle on the blocked pane's key pad, each tap adds a
chip (tap a chip to drop it, «Limpiar» empties) and «Enviar secuencia»
sends the WHOLE list as ONE `POST /pane/keys` over the server's existing
`1..MAX_SEND_KEYS` allowlist contract — zero allowlist change. A chip
holding a line-killing chord (`ctrl+u`, `ctrl+k`) wears the destructive
tint and its sequence arms the send like the Stop button (first tap arms,
the second sends; edit / clear / pane switch / timeout disarm).

Oracle parity: collie:web/src/components/key-queue-strip.tsx.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from herdr_brain.herdr import MAX_SEND_KEYS, SEND_KEY_ALLOWLIST

PHONE = {"width": 390, "height": 844}
A, B = "w1:p2", "w1:p9"


def herd(focus=A):
    """Two blocked panes (the shape test_pane_keys.py drives the pad with)."""
    return [
        dict(
            pane_id=pane,
            agent="opencode",
            agent_status="blocked",
            title=pane,
            cwd="/repo",
            session_id="fake" + pane,
            focused=pane == focus,
            last_turn=None,
        )
        for pane in (A, B)
    ]

PAD_KEYS = ["left", "right", "up", "down", "tab", "esc", "enter",
            "1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]

DOCK_CONFIG = {
    "quick_replies": [],
    "commands": [],
    "key_presets": [{"id": "k1", "label": "Reintentar", "keys": ["up", "enter"]}],
    "launchers": [],
}


def _view(pane=A, screen=None):
    return {
        "status": {"active": True, "pane_id": pane, "agent_status": "blocked"},
        "screen": "PERMISSION FOR " + pane if screen is None else screen,
        "transcript": None,
        "pending": {"detected": True, "kind": "permission", "excerpt": pane},
    }


def blocked_app(karaoke_app, *, focus=A, dock=None, screen="PERMISSION FOR " + A):
    """Two blocked panes, the cockpit shows `focus`'s key pad at 390x844."""
    harness = karaoke_app()
    harness.page.set_viewport_size(PHONE)
    harness.respond("/herd", herd(focus))
    harness.respond("/view", _view(focus, screen), query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    if dock:
        harness.respond("/operator/config", dock, query=("agent",))
        harness.respond("/operator/preset", {"ok": True}, method="POST")
    harness.load()
    expect(harness.page.locator("#pane-keys")).to_be_visible()
    return harness


def _staging(page):
    page.locator("#keys-queue-toggle").click()
    expect(page.locator("#keys-queue-toggle")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#keys-queue-send")).to_be_visible()


def _tap(page, key):
    page.locator(f'#pane-keys [data-key="{key}"]').click()


def _chips(page):
    return page.locator("#keys-queue-chips .kq-chip")


def _send(page):
    return page.locator("#keys-queue-send")


def _posts(harness, path="/pane/keys"):
    return [
        json.loads(r.post_data)
        for r in harness.requests
        if r.method == "POST" and urlsplit(r.url).path == path
    ]


def _box(page, selector):
    return page.locator(selector).bounding_box()


# ---- constants: the server's exact allowlist and cap (S4) ----------------


def test_the_strip_mirrors_the_server_allowlist_and_cap_exactly(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    assert page.evaluate("() => typeof window.KeysQueue.createKeysQueue") == "function"
    assert page.evaluate("() => window.KeysQueue.MAX_KEYS") == MAX_SEND_KEYS == 8
    assert page.evaluate("() => window.KeysQueue.ALLOWLIST") == list(SEND_KEY_ALLOWLIST)
    assert set(page.evaluate("() => window.KeysQueue.DESTRUCTIVE_KEYS")) <= set(SEND_KEY_ALLOWLIST)
    # The pad keeps exactly its 17 direct buttons; the strip offers ONLY
    # the allowlist keys the pad lacks (nothing the server would bounce).
    assert page.locator("#pane-keys button").evaluate_all("bs => bs.map(b => b.dataset.key)") == PAD_KEYS
    extra = page.locator("#keys-queue-extra button").evaluate_all("bs => bs.map(b => b.dataset.key)")
    assert extra == [k for k in SEND_KEY_ALLOWLIST if k not in PAD_KEYS] == ["ctrl+u", "ctrl+k"]


# ---- S1: tap adds chip, tap on chip removes it ---------------------------


def test_s1_direct_mode_is_the_default_and_still_sends_one_key_per_tap(karaoke_app):
    """Characterization: the strip changes nothing until it is toggled on."""
    harness = blocked_app(karaoke_app)
    page = harness.page
    expect(page.locator("#keys-queue-toggle")).to_have_attribute("aria-pressed", "false")
    expect(_send(page)).to_be_hidden()
    expect(page.locator("#keys-queue-extra")).to_be_hidden()
    held = []
    harness.context.route("**/pane/keys", lambda route: held.append(route))

    _tap(page, "enter")

    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_disabled()
    assert len(held) == 1
    assert held[0].request.post_data_json == {"pane_id": A, "keys": ["enter"]}
    assert _chips(page).count() == 0
    held[0].fulfill(json={"ok": True, "pane_id": A})
    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_enabled()


def test_s1_each_tap_adds_a_chip_with_zero_posts_and_a_tap_on_the_chip_removes_it(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    before = len(harness.requests)
    _staging(page)
    expect(page.locator("#keys-queue")).to_have_class(re.compile(r"\bkq-staging\b"))
    expect(page.locator("#keys-queue-count")).to_have_text("Secuencia 0/8")
    expect(_send(page)).to_be_disabled()

    _tap(page, "down")
    _tap(page, "enter")
    _tap(page, "left")

    assert _chips(page).count() == 3
    assert _chips(page).evaluate_all("cs => cs.map(c => c.dataset.key)") == ["down", "enter", "left"]
    assert _chips(page).all_text_contents() == ["1 ↓", "2 Enter", "3 ←"]
    expect(page.locator("#keys-queue-count")).to_have_text("Secuencia 3/8")
    expect(_send(page)).to_be_enabled()
    # S1: staging is local — ZERO requests left the phone.
    assert _posts(harness) == []
    assert [r for r in harness.requests[before:] if r.method == "POST"] == []
    # Every chip names its key for assistive tech and is a real button.
    assert _chips(page).evaluate_all("cs => cs.map(c => c.type)") == ["button"] * 3
    expect(_chips(page).nth(1)).to_have_attribute("aria-label", "Quitar Intro de la secuencia")

    _chips(page).nth(1).click()  # drop «Intro»

    assert _chips(page).evaluate_all("cs => cs.map(c => c.dataset.key)") == ["down", "left"]
    assert _chips(page).evaluate_all("cs => cs.map(c => c.dataset.index)") == ["0", "1"]
    expect(page.locator("#keys-queue-count")).to_have_text("Secuencia 2/8")
    assert _posts(harness) == []


def test_s1_limpiar_empties_the_strip_and_leaving_staging_mode_clears_it(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    _tap(page, "down")
    _tap(page, "esc")
    page.locator("#keys-queue-clear").click()
    assert _chips(page).count() == 0
    expect(_send(page)).to_be_disabled()
    expect(page.locator("#keys-queue-clear")).to_be_disabled()
    assert _posts(harness) == []

    _tap(page, "tab")
    assert _chips(page).count() == 1
    page.locator("#keys-queue-toggle").click()
    expect(page.locator("#keys-queue-toggle")).to_have_attribute("aria-pressed", "false")
    expect(_send(page)).to_be_hidden()
    # What you see is what will be sent: no staged key survives hidden.
    _staging(page)
    assert _chips(page).count() == 0
    assert _posts(harness) == []


def test_s1_chips_and_controls_are_44px_targets_at_390x844(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    _tap(page, "down")
    _tap(page, "enter")
    page.locator('#keys-queue-extra [data-key="ctrl+u"]').click()
    for selector in ("#keys-queue-toggle", "#keys-queue-clear", "#keys-queue-send",
                     "#keys-queue-chips .kq-chip", "#keys-queue-extra button"):
        for box in [page.locator(selector).nth(i).bounding_box()
                    for i in range(page.locator(selector).count())]:
            assert box["height"] >= 44 and box["width"] >= 44, (selector, box)


def test_s1_a_dock_key_preset_keeps_dispatching_unchanged_in_staging_mode(karaoke_app):
    """The TOML presets ride their own door (/operator/preset): the staging
    toggle never captures them and they never touch the strip."""
    harness = blocked_app(karaoke_app, dock=DOCK_CONFIG)
    page = harness.page
    _staging(page)
    _tap(page, "down")
    preset = page.locator('#operator-dock [data-row="preset:k1"]')
    with page.expect_response("**/operator/preset") as sent:
        preset.click(timeout=3000)
    assert sent.value.ok
    assert _posts(harness, "/operator/preset") == [{"pane_id": A, "id": "k1"}]
    assert _posts(harness) == []
    assert _chips(page).evaluate_all("cs => cs.map(c => c.dataset.key)") == ["down"]


# ---- S2: «Enviar secuencia» -> ONE POST with the whole list ---------------


def test_s2_enviar_secuencia_posts_the_whole_list_once_and_repaints_the_dialog_echo(karaoke_app):
    harness = blocked_app(karaoke_app, screen="PERMISSION FOR w1:p2\n[1/2] Allow?")
    page = harness.page
    expect(page.locator("#pane-keys-dialog")).to_have_text("PERMISSION FOR w1:p2\n[1/2] Allow?")
    _staging(page)
    _tap(page, "down")
    _tap(page, "enter")
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))
    held = []
    harness.context.route("**/pane/keys", lambda route: held.append(route))
    # The dialog the keys advance to: the echo must repaint to THIS text.
    harness.respond("/view", _view(A, "PERMISSION FOR w1:p2\n[done] thanks"),
                    query=("pane_id",))

    _send(page).click()

    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_disabled()
    assert len(held) == 1
    assert held[0].request.post_data_json == {"pane_id": A, "keys": ["down", "enter"]}
    with page.expect_response(lambda r: urlsplit(r.url).path == "/view") as repainted:
        held[0].fulfill(json={"ok": True, "pane_id": A})
    assert repainted.value.ok
    # S2: the strip cleared and the dialog echo repainted cleanly — the
    # new text, once, no stale line, no armed state left behind.
    expect(_chips(page)).to_have_count(0)
    expect(page.locator("#keys-queue-count")).to_have_text("Secuencia 0/8")
    expect(_send(page)).to_be_disabled()
    expect(page.locator("#pane-keys-dialog")).to_have_text("PERMISSION FOR w1:p2\n[done] thanks")
    assert page.locator("#pane-keys-dialog .dlg").count() == 0
    expect(page.locator("#pane-keys-hint")).to_have_text("Secuencia enviada (2) · esperando al agente…")
    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_enabled()
    _send(page).dispatch_event("click")
    assert len(held) == 1, "ONE POST for the whole sequence"


@pytest.mark.parametrize("failure, message", [
    ("http", "No se pudo enviar la secuencia: synthetic failure"),
    ("network", "No se pudo enviar la secuencia: sin conexión con el brain"),
])
def test_s2_a_failed_send_keeps_the_sequence_and_says_why(karaoke_app, failure, message):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    _tap(page, "down")
    _tap(page, "enter")
    held = []
    harness.context.route("**/pane/keys", lambda route: held.append(route))
    _send(page).click()
    assert len(held) == 1
    if failure == "http":
        held[0].fulfill(status=502, json={"detail": "synthetic failure"})
    else:
        held[0].abort("failed")
    expect(page.locator("#toast")).to_contain_text(message)
    # Nothing is lost: the sequence stays staged, the pad is live again.
    assert _chips(page).evaluate_all("cs => cs.map(c => c.dataset.key)") == ["down", "enter"]
    expect(_send(page)).to_be_enabled()
    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_enabled()
    expect(page.locator("#pane-keys-hint")).to_have_text("El agente espera — respóndele con teclas:")
    assert len(held) == 1


# ---- S3: ctrl+u destructive tint + the existing arming -------------------


def test_s3_a_ctrl_u_chip_is_tinted_destructive_and_arms_the_send(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    page.locator('#keys-queue-extra [data-key="ctrl+u"]').click()
    _tap(page, "enter")
    chip = page.locator('#keys-queue-chips .kq-chip[data-key="ctrl+u"]')
    expect(chip).to_have_class(re.compile(r"\bkq-destructive\b"))
    expect(chip).to_have_text("1 Ctrl+U")
    expect(page.locator('#keys-queue-chips .kq-chip[data-key="enter"]')).not_to_have_class(
        re.compile(r"\bkq-destructive\b"))
    expect(_send(page)).to_have_class(re.compile(r"\bkq-destructive\b"))
    sends = []
    harness.context.route("**/pane/keys", lambda route: (
        sends.append(route.request.post_data_json), route.fulfill(json={"ok": True, "pane_id": A}),
    ))

    _send(page).click()  # first tap: arms, nothing leaves

    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))
    expect(_send(page)).to_have_text("Vuelve a tocar para enviar")
    assert sends == []
    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_enabled()

    _send(page).click()  # second tap inside the window: ONE send

    expect(page.locator("#toast")).to_be_hidden()
    assert sends == [{"pane_id": A, "keys": ["ctrl+u", "enter"]}]
    expect(_chips(page)).to_have_count(0)
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))


def test_s3_an_edit_a_clear_or_a_pane_switch_disarms(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    sends = []
    harness.context.route("**/pane/keys", lambda route: (
        sends.append(route.request.post_data_json), route.fulfill(json={"ok": True, "pane_id": A}),
    ))
    extra = page.locator('#keys-queue-extra [data-key="ctrl+u"]')
    extra.click()
    _send(page).click()
    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))

    _tap(page, "down")  # an edit disarms
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))
    _send(page).click()
    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))
    assert sends == []

    _chips(page).nth(1).click()  # removing a chip disarms too
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))
    _send(page).click()
    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))

    page.locator("#keys-queue-clear").click()  # «Limpiar» disarms
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))
    expect(_send(page)).to_be_disabled()
    assert sends == []

    extra.click()
    _send(page).click()
    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))
    # The pane on screen moves: staged keys never cross panes, and the
    # armed send dies with them.
    harness.respond("/herd", herd(B))
    harness.respond("/view", _view(B), query=("pane_id",))
    page.locator("#pane-picker").click()
    page.locator(f'.conv-row[data-pane="{B}"]').click()
    expect(page.locator("#pane-picker-label")).to_have_text(B, timeout=7000)
    expect(page.locator("#pane-reply-keys")).to_have_attribute("data-pane", B)
    expect(page.locator("#pane-keys-dialog")).to_contain_text("PERMISSION FOR " + B)
    expect(_chips(page)).to_have_count(0)
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))
    expect(_send(page)).to_be_disabled()
    # Staging mode itself is the operator's choice and stays on.
    expect(page.locator("#keys-queue-toggle")).to_have_attribute("aria-pressed", "true")
    assert sends == []


def test_s3_the_arm_expires_and_a_stale_arm_never_fires(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    sends = []
    harness.context.route("**/pane/keys", lambda route: (
        sends.append(route.request.post_data_json), route.fulfill(json={"ok": True, "pane_id": A}),
    ))
    page.locator('#keys-queue-extra [data-key="ctrl+u"]').click()
    _send(page).click()
    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))
    page.wait_for_timeout(3300)
    expect(_send(page)).not_to_have_class(re.compile(r"\barmed\b"))
    expect(_send(page)).to_have_text("Enviar secuencia")
    assert sends == []
    _send(page).click()  # outside the window: re-arms, never fires
    expect(_send(page)).to_have_class(re.compile(r"\barmed\b"))
    assert sends == []


# ---- S4: the cap ---------------------------------------------------------


def test_s4_the_ninth_key_is_refused_with_honest_feedback(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    for _ in range(MAX_SEND_KEYS):
        _tap(page, "down")
    assert _chips(page).count() == 8
    expect(page.locator("#keys-queue-count")).to_have_text("Secuencia 8/8 — máximo")
    expect(page.locator("#keys-queue")).to_have_class(re.compile(r"\bkq-full\b"))

    _tap(page, "enter")

    assert _chips(page).count() == 8, "the 9th key never stages"
    assert _chips(page).evaluate_all("cs => cs.every(c => c.dataset.key === 'down')")
    expect(page.locator("#toast")).to_have_text("Máximo 8 teclas por secuencia")
    assert _posts(harness) == []


def test_s4_a_server_422_is_reported_honestly_and_the_sequence_stays(karaoke_app):
    """The client cap is the first net; a brain with another constant or
    allowlist answers 422 — said out loud, nothing silently dropped."""
    harness = blocked_app(karaoke_app)
    page = harness.page
    harness.respond("/pane/keys", {"detail": "unsupported key(s): down"}, method="POST", status=422)
    _staging(page)
    _tap(page, "down")
    _tap(page, "enter")

    _send(page).click()

    expect(page.locator("#toast")).to_contain_text(
        "El brain rechazó la secuencia (unsupported key(s): down)")
    assert _posts(harness) == [{"pane_id": A, "keys": ["down", "enter"]}]
    assert _chips(page).evaluate_all("cs => cs.map(c => c.dataset.key)") == ["down", "enter"]
    expect(_send(page)).to_be_enabled()
    expect(page.locator('#pane-keys [data-key="enter"]')).to_be_enabled()
    expect(page.locator("#pane-keys-hint")).to_have_text("El agente espera — respóndele con teclas:")


def test_switching_the_active_pane_clears_the_staged_keys(karaoke_app):
    harness = blocked_app(karaoke_app)
    page = harness.page
    _staging(page)
    _tap(page, "down")
    _tap(page, "enter")
    _tap(page, "left")
    assert _chips(page).count() == 3
    sends = []
    harness.context.route("**/pane/keys", lambda route: (
        sends.append(route.request.post_data_json), route.fulfill(json={"ok": True, "pane_id": B}),
    ))
    harness.respond("/herd", herd(B))
    harness.respond("/view", _view(B), query=("pane_id",))

    page.locator("#pane-picker").click()
    page.locator(f'.conv-row[data-pane="{B}"]').click()

    expect(page.locator("#pane-reply-keys")).to_have_attribute("data-pane", B)
    expect(page.locator("#pane-keys-dialog")).to_contain_text("PERMISSION FOR " + B)
    expect(_chips(page)).to_have_count(0)
    expect(page.locator("#keys-queue-count")).to_have_text("Secuencia 0/8")
    expect(_send(page)).to_be_disabled()
    assert sends == [], "no cross-pane send"
