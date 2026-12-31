"""P132-59 + P132-37: the QR pairing deep link (``?pair=<code>``) and the
«Otra vez» / «Again» row in ``#new-sheet``, in real Chromium.

P132-59 (S1-S3): ``herdr-brain pair`` prints ``<url>?pair=<code>`` and a
QR of it. An UNPAIRED device that opens that link gets Ajustes opened on
the pairing card with ``.pair-code`` pre-filled and focused, and the
address bar forgets the one-time code at once — ONLY ``pair`` goes, every
other query parameter survives. Without the link the input stays empty.

P132-37 (S5-S7): after a successful ``POST /session/new`` the sheet
remembers harness, folder and workspace under ``localStorage
brain.new.again`` and offers them back as one tap. The tap re-POSTs the
same parameters with a FRESH ``request_id`` (never the launch retry
hold, whose reuse-by-form would replay the server's receipt instead of
launching). When the live offer no longer lists the harness or the
folder the row is disabled with an honest reason and posts nothing.

The shared harness serves the shell only for the boot params it knows
(v/gate/pane_id/h), and its conftest is outside this milestone's edit
surface, so ``_shell_with_pair`` layers a PAGE route for the ``/?pair=``
navigation (page routes run before the context route; ``fallback()``
hands everything else back unchanged). Every undeclared request still
fails the test (``blocked_requests``). The launch boundary, the sheet
openers and the toast wait are reused from ``test_launch_retry.py``.

Runs from hosts/herdr/brain, in its own process:
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python \\
        -m pytest -p no:cacheprovider tests/browser/test_qr_again.py
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from tests.browser.pwa_static import STATIC
from tests.browser.test_launch_retry import (
    LAUNCHED_ES,
    LAUNCH_FAILED_ES,
    RECENT,
    ROOTS,
    LaunchBoundary,
    arm_launch_form,
    open_new_sheet,
    wait_for_toast,
)

PAIR_CODE = "AB23CD45"
TOKEN_KEY = "herdr_brain_device_token"
VIEWPORT = {"width": 390, "height": 844}
WIDE = {"width": 1280, "height": 800}
AGAIN_KEY = "brain.new.again"
AGAIN_FIELDS = {"v", "host", "harness", "cwd", "workspace_id", "label"}

PAIRED_DEVICES = {
    "enforced": True, "current": "móvil",
    "devices": [{"label": "móvil", "createdAt": 1, "lastSeenAt": 2, "current": True}],
}


# ---- helpers ----


def _shell_with_pair(harness):
    shell = (STATIC / "index.html").read_bytes()

    def serve(route):
        parsed = urlsplit(route.request.url)
        if route.request.method == "GET" and parsed.path == "/" and "pair" in parse_qs(parsed.query):
            return route.fulfill(
                body=shell,
                content_type="text/html",
                headers=harness.static_headers.get("/"),
            )
        route.fallback()

    harness.page.route(lambda url: url.startswith(harness.origin + "/?"), serve)


def _query(page):
    return parse_qs(urlsplit(page.url).query)


def _open_pair(harness, query: str):
    """Open the PWA on ``/<query>`` at the phone viewport and wait for
    the pairing card to settle."""
    page = harness.page
    page.set_viewport_size(VIEWPORT)
    _shell_with_pair(harness)
    page.goto(harness.origin + "/" + query, wait_until="load")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/devices')")
    page.wait_for_selector("#pairing-box .pair-status")
    return harness, page


def _code_holds_caret(page):
    return page.evaluate(
        "() => !!document.activeElement && document.activeElement.classList.contains('pair-code')"
    )


def _again(page):
    return page.locator("button.ns-again")


def _again_reason(page):
    return page.locator("[data-testid='new-again-reason']")


def _wait_sheet_closed(page):
    page.wait_for_function(
        "() => !document.getElementById('new-sheet').classList.contains('open')"
    )


@pytest.fixture
def phone_app(karaoke_app):
    """A booted harness at the phone's 390×844 viewport, with the sheet's
    offer declared (the same fixture test_launch_retry.py boots)."""
    harness = karaoke_app()
    harness.respond("/session/roots", ROOTS)
    harness.respond("/sessions/recent", RECENT, query=("harness",))
    harness.load()
    harness.page.set_viewport_size(VIEWPORT)
    return harness


def _launch_once(harness):
    """A real launch through the sheet's controls; returns the boundary."""
    mock = LaunchBoundary(harness)
    page = harness.page
    open_new_sheet(page)
    arm_launch_form(page)
    page.click("#new-launch")
    wait_for_toast(page, LAUNCHED_ES)
    _wait_sheet_closed(page)
    assert mock.launches == 1
    return mock


def _tap_again(page):
    open_new_sheet(page)
    row = _again(page)
    expect(row).to_be_enabled()
    row.click()
    wait_for_toast(page, LAUNCHED_ES)
    _wait_sheet_closed(page)


# ---- P132-59 S1: the deep link pre-fills and focuses ----


def test_s1_unpaired_device_opens_with_the_code_prefilled_and_focused(karaoke_app):
    harness, page = _open_pair(karaoke_app(), "?pair=" + PAIR_CODE)
    expect(page.locator("#settings-sheet")).to_have_class("open")
    code = page.locator(".pair-code")
    assert code.input_value() == PAIR_CODE
    assert _code_holds_caret(page), "the pre-filled input holds the caret"
    # Nothing was sent: the link pre-fills, it never pairs by itself.
    assert [r for r in harness.requests if r.method == "POST" and urlsplit(r.url).path == "/pair"] == []
    assert harness.blocked_requests == []
    assert harness.page_errors == []


def test_s1_a_paired_device_gets_no_form_and_still_forgets_the_code(karaoke_app):
    harness = karaoke_app()
    harness.context.add_init_script(f"localStorage.setItem('{TOKEN_KEY}', 'tok-1')")
    harness.respond("/devices", PAIRED_DEVICES)
    _, page = _open_pair(harness, "?pair=" + PAIR_CODE)
    assert page.locator(".pair-code").count() == 0, "a paired card has no claim form to pre-fill"
    assert "open" not in (page.locator("#settings-sheet").get_attribute("class") or "")
    assert "pair" not in _query(page), "the one-time code left the address bar regardless"
    assert harness.blocked_requests == []


def test_s1_the_prefill_survives_a_settings_close_and_reopen(karaoke_app):
    harness, page = _open_pair(karaoke_app(), "?pair=" + PAIR_CODE)
    page.click("#settings-close")
    page.wait_for_function(
        "() => !document.getElementById('settings-sheet').classList.contains('open')"
    )
    page.click("#settings-btn")
    page.wait_for_function(
        "() => document.getElementById('settings-sheet').classList.contains('open')"
    )
    assert page.locator(".pair-code").input_value() == PAIR_CODE


# ---- P132-59 S2: the negative case ----


def test_s2_without_the_link_the_code_input_stays_empty(karaoke_app):
    harness = karaoke_app()
    page = harness.page
    page.set_viewport_size(VIEWPORT)
    harness.load()
    page.wait_for_selector("#pairing-box .pair-status")
    assert page.locator(".pair-code").input_value() == ""
    assert not _code_holds_caret(page)
    assert "open" not in (page.locator("#settings-sheet").get_attribute("class") or "")
    assert urlsplit(page.url).query == "", "no link, no rewrite of the address bar"
    assert harness.blocked_requests == []


def test_s2_a_junk_pair_value_never_lands_in_the_input(karaoke_app):
    harness, page = _open_pair(karaoke_app(), "?pair=%3Cscript%3Ealert(1)%3C%2Fscript%3E")
    assert page.locator(".pair-code").input_value() == ""
    assert not _code_holds_caret(page)
    assert "pair" not in _query(page), "junk is forgotten all the same"
    assert harness.blocked_requests == []


# ---- P132-59 S3: only `pair` leaves the URL ----


def test_s3_only_pair_is_stripped_and_every_other_parameter_survives(karaoke_app):
    harness, page = _open_pair(karaoke_app(), "?pair=" + PAIR_CODE + "&v=7")
    assert _query(page) == {"v": ["7"]}
    assert page.locator(".pair-code").input_value() == PAIR_CODE, "the code was read before the strip"
    assert harness.blocked_requests == []


def test_s3_the_link_is_one_shot_a_reload_after_the_strip_finds_nothing(karaoke_app):
    harness, page = _open_pair(karaoke_app(), "?pair=" + PAIR_CODE)
    assert _query(page) == {}
    page.reload(wait_until="load")
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/devices')")
    page.wait_for_selector("#pairing-box .pair-status")
    assert page.locator(".pair-code").input_value() == "", "the code never comes back from history"
    assert harness.blocked_requests == []


# ---- P132-37 S5: the row after a successful launch ----


def test_s5_no_row_before_any_successful_launch(phone_app):
    LaunchBoundary(phone_app)
    open_new_sheet(phone_app.page)
    assert phone_app.page.locator("#new-again").is_hidden()
    assert _again(phone_app.page).count() == 0
    assert phone_app.page.evaluate(f"() => localStorage.getItem('{AGAIN_KEY}')") is None
    assert phone_app.blocked_requests == []


def test_s5_after_a_launch_the_row_shows_harness_and_folder_and_reposts_with_a_fresh_id(phone_app):
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)
    first = mock.requests[0]
    sent = len(mock.requests)

    open_new_sheet(page)
    row = _again(page)
    expect(row).to_be_visible()
    expect(row).to_be_enabled()
    text = row.text_content()
    assert "claude" in text, "the harness is named"
    assert "Work" in text, "the folder is named by its offered label"
    assert row.get_attribute("title") == "/srv/work"
    box = row.bounding_box()
    assert box is not None and box["height"] >= 44, box
    assert harness.blocked_requests == [], "the row costs no fetch of its own"

    # What is remembered — and what never is.
    stored = json.loads(page.evaluate(f"() => localStorage.getItem('{AGAIN_KEY}')"))
    assert set(stored) == AGAIN_FIELDS
    assert stored["harness"] == "claude" and stored["cwd"] == "/srv/work"

    row.click()
    wait_for_toast(page, LAUNCHED_ES)
    _wait_sheet_closed(page)
    assert len(mock.requests) == sent + 1
    assert mock.launches == 2, "the tap is a real second launch, not a replayed receipt"
    again = mock.requests[-1]
    assert again["request_id"] != first["request_id"], "S5: a NEW request id"
    assert again["harness"] == first["harness"] == "claude"
    assert again["cwd"] == first["cwd"] == "/srv/work"
    assert again["workspace_id"] == first["workspace_id"] is None
    assert again["task"] is None, "the typed task is per-session content, never replayed"
    assert again["title"] is None


def test_s5_the_row_keeps_its_44px_tap_target_on_a_wide_desktop(phone_app):
    harness = phone_app
    page = harness.page
    _launch_once(harness)
    page.set_viewport_size(WIDE)
    open_new_sheet(page)
    row = _again(page)
    expect(row).to_be_enabled()
    box = row.bounding_box()
    assert box is not None and box["height"] >= 44, box


def test_s5_a_space_launch_is_remembered_with_its_workspace(phone_app):
    harness = phone_app
    page = harness.page
    harness.respond("/session/roots", {
        "roots": ROOTS["roots"], "recents": [], "harnesses": ROOTS["harnesses"],
        "spaces": [{"workspace_id": "ws-1", "label": "Main", "cwd": "/srv/work", "inside_roots": True}],
    })
    mock = LaunchBoundary(harness)
    open_new_sheet(page)
    page.select_option("#new-harness", "claude")
    page.click("#new-folders button.ns-folder[data-space='ws-1']")
    page.wait_for_function("() => !document.getElementById('new-launch').disabled")
    page.click("#new-launch")
    wait_for_toast(page, LAUNCHED_ES)
    _wait_sheet_closed(page)
    assert mock.requests[0]["workspace_id"] == "ws-1"

    _tap_again(page)
    assert mock.requests[-1]["workspace_id"] == "ws-1", "the same targeting, not the current workspace"
    assert mock.requests[-1]["cwd"] == "/srv/work"
    assert mock.requests[-1]["request_id"] != mock.requests[0]["request_id"]
    open_new_sheet(page)
    assert "Main" in _again(page).text_content(), "the row names the space by its offered label"


# ---- P132-37 S7: fresh ids, never the retry hold ----


def test_s7_each_again_tap_mints_a_distinct_request_id(phone_app):
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)
    ids = [mock.requests[0]["request_id"]]
    for _ in range(2):
        _tap_again(page)
        ids.append(mock.requests[-1]["request_id"])
    assert len(set(ids)) == 3, ids
    assert mock.launches == 3, "every tap opened its own tab — none answered from a receipt"


def test_s7_again_is_not_the_launch_retry_hold(phone_app):
    """A launch whose answer is lost leaves the PN-17 hold carrying its
    id; the same form retried rides that id (one tab). «Again» shares
    the saved harness and folder with that held form — riding the hold
    would replay the receipt and launch nothing. It mints fresh."""
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)  # A: a success, remembered
    # B: the SAME form, answer lost after registering — the hold now
    # carries B's id and the sheet stays open for the PN-17 retry.
    mock.first_outcome = "lost"
    open_new_sheet(page)
    arm_launch_form(page)
    page.click("#new-launch")
    wait_for_toast(page, LAUNCH_FAILED_ES)
    held = mock.requests[-1]["request_id"]
    assert mock.launches == 2

    row = _again(page)
    expect(row).to_be_enabled()
    row.click()
    wait_for_toast(page, LAUNCHED_ES)
    _wait_sheet_closed(page)
    again = mock.requests[-1]["request_id"]
    assert again != held, "S7: Again never rides the hold's id"
    assert mock.launches == 3, (
        "a real third launch — had Again ridden the hold, B's receipt would "
        "have answered and nothing would have launched"
    )


# ---- P132-37 S6: honest reasons, never a launch ----


def test_s6_a_harness_no_longer_offered_disables_the_row_with_a_reason_and_posts_nothing(phone_app):
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)
    harness.respond("/session/roots", dict(ROOTS, harnesses=["opencode", "codex"]))

    open_new_sheet(page)
    row = _again(page)
    expect(row).to_be_disabled()
    reason = _again_reason(page)
    expect(reason).to_be_visible()
    assert "agente" in reason.text_content() and "ya no se ofrece" in reason.text_content()
    # A forced tap on the disabled row sends nothing (the live offer is
    # re-checked on click as well — the DOM's disabled is the first gate).
    page.evaluate("() => document.querySelector('button.ns-again').click()")
    page.wait_for_timeout(250)
    assert len(mock.requests) == 1
    assert mock.launches == 1
    assert harness.blocked_requests == []


def test_s6_a_folder_no_longer_offered_disables_the_row_with_its_reason(phone_app):
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)
    harness.respond("/session/roots", dict(ROOTS, roots=[{"path": "/elsewhere", "label": "Else"}]))

    open_new_sheet(page)
    expect(_again(page)).to_be_disabled()
    reason = _again_reason(page)
    expect(reason).to_be_visible()
    assert "carpeta" in reason.text_content()
    page.evaluate("() => document.querySelector('button.ns-again').click()")
    page.wait_for_timeout(250)
    assert len(mock.requests) == 1


def test_s6_when_the_offer_cannot_be_read_the_row_stays_disabled(phone_app):
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)
    harness.respond("/session/roots", {"detail": "boom"}, status=500)

    open_new_sheet(page)
    expect(_again(page)).to_be_disabled()
    reason = _again_reason(page)
    expect(reason).to_be_visible()
    assert "comprobar" in reason.text_content()
    page.evaluate("() => document.querySelector('button.ns-again').click()")
    page.wait_for_timeout(250)
    assert len(mock.requests) == 1


def test_s6_a_folder_still_offered_as_a_favourite_keeps_the_row_armed(phone_app):
    harness = phone_app
    page = harness.page
    mock = _launch_once(harness)
    # The folder left the roots but the operator starred it: still offered.
    harness.respond("/session/roots", dict(
        ROOTS, roots=[{"path": "/elsewhere", "label": "Else"}], favourites=["/srv/work"],
    ))

    _tap_again(page)
    assert mock.launches == 2
    assert mock.requests[-1]["cwd"] == "/srv/work"
