"""Operator dock (S3, PWA half): the four TOML surfaces behind the FIXED
GET /operator/config contract.

The dock is data-driven chrome with security edges, each pinned here:

- a 404 (no operator TOML) and an all-empty catalog keep the dock hidden;
- quick replies SEND through the composer's verified reply path (exact
  /pane/reply body); commands with a trailing space only FILL (no POST),
  complete commands send;
- key presets post EXACTLY {pane_id, id} to /operator/preset;
- launchers with no_prompts need a second tap (the first never posts);
  a server 409 confirmation_required re-arms, cwd_missing toasts an
  honest error;
- operator labels are TEXT: an injection-looking label renders literally.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

AGENT = [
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
    "status": {
        "active": True,
        "pane_id": "w1:p2",
        "agent": "opencode",
        "agent_status": "working",
    },
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

FULL_CONFIG = {
    "quick_replies": [
        {"id": "qr1", "label": "Adelante", "text": "sí, continúa"},
    ],
    "commands": [
        {"id": "cmd1", "label": "Compactar", "command": "/compact"},
        {"id": "cmd2", "label": "Buscar", "command": "/grep "},
    ],
    "key_presets": [{"id": "k1", "label": "Reintentar", "keys": ["up", "enter"]}],
    "launchers": [
        {"id": "l1", "label": "Shell aquí", "no_prompts": False},
        {"id": "l2", "label": "Todo el panel", "no_prompts": True},
    ],
}

# PN-20: the same catalog with operator markings on one command and one
# preset. Every unmarked row here is the differential: it must behave
# exactly as the FULL_CONFIG pins above.
MARKED_CONFIG = {
    "quick_replies": [],
    "commands": [
        {"id": "mc1", "label": "Compactar", "command": "/compact", "confirm": True},
        {"id": "mc2", "label": "Buscar", "command": "/grep "},
    ],
    "key_presets": [
        {"id": "mk1", "label": "Reintentar", "keys": ["up", "enter"]},
        {"id": "mk2", "label": "Limpiar", "keys": ["ctrl+u"], "danger": True},
    ],
    "launchers": [],
}


def dock_harness(karaoke_app, config, *, status=200, locale=None):
    harness = karaoke_app()
    if locale:
        # Render-time strings (dock titles, section labels) paint from the
        # persisted locale at LOAD; post-load setLocale only repaints
        # subscribed chrome, never the dock.
        harness.page.add_init_script(
            f"localStorage.setItem('brain:locale:v1', '{locale}')"
        )
    harness.respond("/herd", AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    if status == 404:
        harness.respond("/operator/config", {"detail": "none"}, status=404, query=("agent",))
    else:
        harness.respond("/operator/config", config, query=("agent",))
    # The action endpoints the dock posts to (ok-shaped minimal bodies;
    # the receipt contract itself is pinned by the S12 suite).
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.respond("/operator/preset", {"ok": True}, method="POST")
    harness.respond("/operator/launch", {"ok": True}, method="POST")
    return harness.load()


def dock_row(harness, row_id):
    return harness.page.locator(f'#operator-dock [data-row="{row_id}"]')


def posts_of(harness, path):
    return [
        request.post_data_json
        for request in harness.requests
        if request.method == "POST"
        and urlsplit(request.url).path == path
    ]


def test_missing_endpoint_keeps_dock_hidden(karaoke_app):
    harness = dock_harness(karaoke_app, None, status=404)
    assert harness.page.locator("#operator-dock").is_hidden()
    assert [r.url.split("?")[0] for r in harness.requests if "/operator/config" in r.url]


def test_empty_catalog_keeps_dock_hidden(karaoke_app):
    empty = {"quick_replies": [], "commands": [], "key_presets": [], "launchers": []}
    harness = dock_harness(karaoke_app, empty)
    harness.page.wait_for_timeout(300)
    assert harness.page.locator("#operator-dock").is_hidden()


def test_full_catalog_renders_four_sections(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    dock = harness.page.locator("#operator-dock")
    expect(dock).to_be_visible()
    for row_id in ("qr:qr1", "cmd:cmd1", "cmd:cmd2", "preset:k1", "launch:l1", "launch:l2"):
        expect(dock_row(harness, row_id)).to_be_visible()
    assert dock_row(harness, "qr:qr1").text_content() == "Adelante"
    sections = harness.page.locator("#operator-dock .dock-label").all_text_contents()
    assert sections == ["Respuestas rápidas", "Comandos", "Teclas", "Lanzadores"]


def test_quick_reply_sends_through_the_verified_reply_path(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    dock_row(harness, "qr:qr1").click()
    harness.page.wait_for_timeout(200)
    bodies = posts_of(harness, "/pane/reply")
    assert bodies == [{"pane_id": "w1:p2", "text": "sí, continúa"}]
    # The composer clears — the send owned it.
    assert harness.page.locator("#pane-reply-input").input_value() == ""


def test_command_with_trailing_space_only_fills(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    dock_row(harness, "cmd:cmd2").click()
    harness.page.wait_for_timeout(200)
    assert harness.page.locator("#pane-reply-input").input_value() == "/grep "
    assert posts_of(harness, "/pane/reply") == []


def test_complete_command_sends(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    dock_row(harness, "cmd:cmd1").click()
    harness.page.wait_for_timeout(200)
    assert posts_of(harness, "/pane/reply") == [{"pane_id": "w1:p2", "text": "/compact"}]


def test_key_preset_posts_the_exact_payload(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    with harness.page.expect_response("**/operator/preset") as sent:
        dock_row(harness, "preset:k1").click(timeout=3000)
    assert sent.value.ok
    assert posts_of(harness, "/operator/preset") == [{"pane_id": "w1:p2", "id": "k1"}]
    assert harness.page.locator("#toast").is_hidden()


@pytest.mark.parametrize(("locale", "message"), [
    ("es", "No se pudo enviar el preset — prueba otra vez"),
    ("en", "Could not send the preset — try again"),
])
def test_key_preset_send_failure_shows_localized_toast(karaoke_app, locale, message):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    harness.page.evaluate("locale => window.I18N.setLocale(locale)", locale)
    harness.respond("/operator/preset", {"detail": "send-keys failed"}, method="POST", status=502)
    with harness.page.expect_response("**/operator/preset") as sent:
        dock_row(harness, "preset:k1").click(timeout=3000)
    assert sent.value.status == 502
    assert posts_of(harness, "/operator/preset") == [{"pane_id": "w1:p2", "id": "k1"}]
    toast = harness.page.locator("#toast")
    expect(toast).to_be_visible(timeout=3000)
    expect(toast).to_have_text(message)


def test_no_prompts_launcher_needs_two_taps(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    launcher = dock_row(harness, "launch:l2")
    launcher.click()
    harness.page.wait_for_timeout(150)
    assert posts_of(harness, "/operator/launch") == []
    assert "dock-armed" in (launcher.get_attribute("class") or "")
    launcher.click()
    harness.page.wait_for_timeout(200)
    assert posts_of(harness, "/operator/launch") == [
        {"id": "l2", "confirm": True}
    ]


def test_plain_launcher_posts_on_first_tap(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    dock_row(harness, "launch:l1").click()
    harness.page.wait_for_timeout(200)
    assert posts_of(harness, "/operator/launch") == [{"id": "l1", "confirm": True}]


def test_confirmation_required_409_re_arms_the_row(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    harness.respond(
        "/operator/launch", {"detail": "confirmation_required"}, method="POST", status=409
    )
    launcher = dock_row(harness, "launch:l1")
    launcher.click()
    harness.page.wait_for_timeout(200)
    assert "dock-armed" in (launcher.get_attribute("class") or "")
    assert harness.page.locator("#toast").is_hidden()


def test_cwd_missing_409_toasts_an_honest_error(karaoke_app):
    harness = dock_harness(karaoke_app, FULL_CONFIG)
    harness.respond(
        "/operator/launch", {"detail": "cwd_missing"}, method="POST", status=409
    )
    launcher = dock_row(harness, "launch:l1")
    launcher.click()
    expect(harness.page.locator("#toast")).to_be_visible()
    assert "directorio" in (harness.page.locator("#toast").text_content() or "")
    assert "dock-armed" not in (launcher.get_attribute("class") or "")


def test_injection_looking_labels_render_literally(karaoke_app):
    hostile = {
        "quick_replies": [
            {"id": "evil", "label": '<img src=x onerror="window.__pwned=1">', "text": "x"},
            {"id": "evil2", "label": "<script>window.__pwned=2</script>", "text": "y"},
        ],
        "commands": [{"id": "evil3", "label": '<a href="javascript:alert(1)">enlace</a>',
                      "command": "/x"}],
        "key_presets": [],
        "launchers": [],
    }
    harness = dock_harness(karaoke_app, hostile)
    page = harness.page
    literal = page.locator('#operator-dock [data-row="qr:evil"]')
    expect(literal).to_be_visible()
    assert literal.text_content() == '<img src=x onerror="window.__pwned=1">'
    assert literal.locator("img").count() == 0
    assert page.locator('#operator-dock [data-row="qr:evil2"]').text_content() == \
        "<script>window.__pwned=2</script>"
    assert page.evaluate("() => window.__pwned") is None
    assert page.locator("#operator-dock a").count() == 0


# ── PN-20: operator markings (confirm on commands, danger on presets) ────


def test_confirm_marked_command_always_opens_the_card_first(karaoke_app):
    harness = dock_harness(karaoke_app, MARKED_CONFIG)
    page = harness.page
    dock_row(harness, "cmd:mc1").click()
    card = page.locator("#confirm-card")
    expect(card).to_be_visible()
    # The honest reason: the card appeared because of the marking.
    reason = page.locator("#confirm-card .cf-reason")
    expect(reason).to_contain_text("confirm")
    assert posts_of(harness, "/pane/reply") == []
    # The card's confirm is the deliberate second tap: exactly one send.
    page.locator("#confirm-card .cf-send").click()
    harness.page.wait_for_timeout(200)
    assert posts_of(harness, "/pane/reply") == [{"pane_id": "w1:p2", "text": "/compact"}]


def test_confirm_card_cancel_escape_and_backdrop_send_nothing(karaoke_app):
    for canceler in ("cancel_tap", "escape", "backdrop"):
        harness = dock_harness(karaoke_app, MARKED_CONFIG)
        page = harness.page
        dock_row(harness, "cmd:mc1").click()
        expect(page.locator("#confirm-card")).to_be_visible()
        if canceler == "cancel_tap":
            page.locator("#confirm-card .cf-cancel").click()
        elif canceler == "escape":
            page.keyboard.press("Escape")
        else:
            page.locator(".confirm-overlay").click(position={"x": 5, "y": 5})
        harness.page.wait_for_timeout(200)
        assert posts_of(harness, "/pane/reply") == []
        expect(page.locator("#confirm-card")).to_have_count(0)
        expect(page.locator("#toast")).to_contain_text("Nada enviado.")


@pytest.mark.parametrize(("locale", "title"), [
    ("es", "Marcado para confirmar: enviar pide confirmación antes"),
    ("en", "Marked for confirmation: sending asks for confirmation first"),
])
def test_marked_command_carries_an_honest_title(karaoke_app, locale, title):
    harness = dock_harness(karaoke_app, MARKED_CONFIG, locale=locale)
    assert dock_row(harness, "cmd:mc1").get_attribute("title") == title
    assert dock_row(harness, "cmd:mc2").get_attribute("title") in (None, "")


def test_confirm_marked_command_with_trailing_space_only_fills(karaoke_app):
    harness = dock_harness(karaoke_app, MARKED_CONFIG)
    dock_row(harness, "cmd:mc2").click()
    harness.page.wait_for_timeout(200)
    assert harness.page.locator("#pane-reply-input").input_value() == "/grep "
    assert posts_of(harness, "/pane/reply") == []
    assert harness.page.locator("#confirm-card").count() == 0


def test_danger_preset_needs_two_taps(karaoke_app):
    harness = dock_harness(karaoke_app, MARKED_CONFIG)
    preset = dock_row(harness, "preset:mk2")
    preset.click()
    harness.page.wait_for_timeout(150)
    assert posts_of(harness, "/operator/preset") == []
    assert "dock-armed" in (preset.get_attribute("class") or "")
    preset.click()
    harness.page.wait_for_timeout(200)
    assert posts_of(harness, "/operator/preset") == [{"pane_id": "w1:p2", "id": "mk2"}]


def test_unmarked_preset_keeps_one_tap_beside_marked_rows(karaoke_app):
    harness = dock_harness(karaoke_app, MARKED_CONFIG)
    with harness.page.expect_response("**/operator/preset") as sent:
        dock_row(harness, "preset:mk1").click(timeout=3000)
    assert sent.value.ok
    assert posts_of(harness, "/operator/preset") == [{"pane_id": "w1:p2", "id": "mk1"}]


def test_danger_preset_409_confirmation_required_re_arms(karaoke_app):
    harness = dock_harness(karaoke_app, MARKED_CONFIG)
    harness.respond(
        "/operator/preset", {"detail": "confirmation_required"}, method="POST", status=409
    )
    preset = dock_row(harness, "preset:mk2")
    preset.click()
    preset.click()
    harness.page.wait_for_timeout(200)
    assert "dock-armed" in (preset.get_attribute("class") or "")
    assert harness.page.locator("#toast").is_hidden()


def test_marked_rows_render_badges_and_meet_the_44px_target(karaoke_app):
    harness = dock_harness(karaoke_app, MARKED_CONFIG)
    page = harness.page
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(150)
    # The badge is paint (a ::before glyph), never a text child: labels
    # stay the button's only TEXT node.
    marks = page.evaluate("""() => {
      const probe = (sel) => {
        const btn = document.querySelector('#operator-dock [data-row="' + sel + '"]');
        if (!btn) return null;
        const rect = btn.getBoundingClientRect();
        const before = getComputedStyle(btn, '::before');
        return {
          text: btn.textContent,
          marked: btn.classList.contains('dock-marked'),
          glyph: before.content,
          height: rect.height,
          width: rect.width,
        };
      };
      return {
        markedCmd: probe('cmd:mc1'),
        markedPreset: probe('preset:mk2'),
        plainCmd: probe('cmd:mc2'),
        plainPreset: probe('preset:mk1'),
      };
    }""")
    for marked in (marks["markedCmd"], marks["markedPreset"]):
        assert marked["marked"] is True
        assert marked["glyph"] not in (None, "", "none", "normal")
        assert marked["height"] >= 44, marked
        assert marked["width"] >= 44, marked
    for plain in (marks["plainCmd"], marks["plainPreset"]):
        assert plain["marked"] is False
    assert marks["markedCmd"]["text"] == "Compactar"
    assert marks["markedPreset"]["text"] == "Limpiar"
    # The badge never becomes DOM: no element inside the button.
    assert dock_row(harness, "cmd:mc1").locator("*").count() == 0


@pytest.mark.parametrize(("locale", "title"), [
    ("es", "Marcado peligroso: el primer toque arma, el segundo envía"),
    ("en", "Marked dangerous: first tap arms, second tap sends"),
])
def test_marked_preset_rows_keep_danger_title_locales(karaoke_app, locale, title):
    harness = dock_harness(karaoke_app, MARKED_CONFIG, locale=locale)
    assert dock_row(harness, "preset:mk2").get_attribute("title") == title
