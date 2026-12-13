"""PN-01 correction 2: the locked header and the pairing offer hold.

Two defects the first delivery of PN-01 carried. Both are driven here
with their realistic scenario:

D1 — on a TRULY locked device (every polled read answers the pairing
403) a locale change in Ajustes repainted the header to the hard-coded
«sin agente»: renderHerd painted its fallback without any herd data and
flipped the header state to ready, and the back-off then skipped the
beat that would have corrected it (12.7 s observed at 64de488).

D2 — the boot /devices answer renders the pairing card; landing AFTER
the offer it rebuilt the card and detached the code input that had the
focus (activeElement fell to <body>).
"""

from __future__ import annotations

import re
import time

import pytest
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

LOCKED = {"es": "bloqueado: empareja este dispositivo", "en": "blocked: pair this device"}
OFFLINE = {"es": "sin conexión", "en": "no network"}

# The header as the click's OWN task left it. The language button's
# handler runs setLocale synchronously (static repaint, then every
# subscriber), so a listener registered later on the same button reads
# the label after all of them ran — before any later poll could repaint.
SNAPSHOT_JS = """
() => {
  document.querySelector("#language-btn").addEventListener("click", () => {
    window.__pn01HeaderAtClickEnd =
      document.querySelector("#pane-picker-label").textContent;
  }, { once: true });
}
"""


def _truly_locked(harness):
    """Every read the state beat polls answers the pairing 403."""
    for path, query in (("/herd", ()), ("/view", ("pane_id",)), ("/conversation", ("pane_id",))):
        harness.respond(path, NOT_PAIRED, status=403, query=query)


def _no_network(harness):
    """The polled reads never get an answer at all."""
    harness.context.route(
        re.compile(r"/(herd|view|conversation)(\?|$)"), lambda route: route.abort("failed"),
    )


def _boot(karaoke_app, configure):
    harness = karaoke_app()
    configure(harness)
    # No opening slide: every click below lands on a sheet at rest.
    harness.page.emulate_media(reduced_motion="reduce")
    return harness, harness.load().page


def _switch_language(page):
    page.evaluate(SNAPSHOT_JS)
    page.locator("#language-btn").click()          # es -> en
    return page.evaluate("() => window.__pn01HeaderAtClickEnd")


def _herd_polls(page):
    return page.evaluate(
        "() => __karaokeHarness.fetchCalls.filter((path) => path === '/herd').length",
    )


def _quiet(page, stable_ms):
    """Return once no polled read STARTED for `stable_ms`: the last beat's
    answers are in."""
    last = _herd_polls(page)
    stable_since = time.monotonic()
    for _ in range(100):
        page.wait_for_timeout(100)
        now = _herd_polls(page)
        if now != last:
            last, stable_since = now, time.monotonic()
        elif (time.monotonic() - stable_since) * 1000 >= stable_ms:
            return
    raise AssertionError("the poller never went quiet")


def _refused_beat(page):
    """One more refused beat, on demand: the resume/focus refresh is one
    refreshState() per second."""
    before = _herd_polls(page)
    page.evaluate("() => window.dispatchEvent(new Event('focus'))")
    page.wait_for_function(
        "([before]) => __karaokeHarness.fetchCalls.filter((path) => path === '/herd').length > before",
        arg=[before], timeout=10000,
    )


# ---- D1: the header keeps its verdict through a locale change ----

@pytest.mark.parametrize("scenario, labels", [("locked", LOCKED), ("offline", OFFLINE)])
def test_locale_change_keeps_the_header_state(karaoke_app, scenario, labels):
    """D1: with no herd data the header keeps its verdict through a locale
    change — re-translated, never «sin agente», never «connecting…»."""
    if scenario == "locked":
        page = _boot(karaoke_app, _truly_locked)[1]       # the offer opens Ajustes
    else:
        page = _boot(karaoke_app, _no_network)[1]
        page.locator("#settings-btn").click()             # no 403, no offer
    label = page.locator("#pane-picker-label")
    expect(label).to_have_text(labels["es"])

    assert _switch_language(page) == labels["en"]
    expect(label).to_have_text(labels["en"])

    # Every other label still follows the locale.
    expect(page.locator("#settings-sheet .s-title")).to_have_text("Settings")
    first_title = page.locator("#settings-sheet .s-body > .s-section-title").first
    expect(first_title).to_have_text("Identity")


def test_locale_change_stays_locked_while_the_back_off_skips_the_beat(karaoke_app):
    """D1, the persistent shape: once the back-off skips beats, nothing
    repaints the header for the operator — so the locale change itself
    must leave it right (12.7 s of «sin agente» before the fix)."""
    page = _boot(karaoke_app, _truly_locked)[1]
    label = page.locator("#pane-picker-label")
    expect(label).to_have_text(LOCKED["es"])

    # With the boot beat that makes three refused beats: the point where
    # the back-off starts skipping (1, 2, 4, 8 beats). The resume
    # refresh is throttled to one per second, hence the long first wait.
    _refused_beat(page)
    _quiet(page, 1100)
    _refused_beat(page)
    _quiet(page, 600)

    assert _switch_language(page) == LOCKED["en"]
    page.wait_for_timeout(500)                           # no beat came to help
    expect(label).to_have_text(LOCKED["en"])


def test_locale_change_with_herd_data_keeps_the_herd_label(karaoke_app):
    """S5 differential: with real herd data the label is painted exactly
    as before — the gate only changes the no-data path."""
    def paired(harness):
        harness.respond("/herd", WORKING_AGENT)
        harness.respond("/view", QUIET_VIEW, query=("pane_id",))

    page = _boot(karaoke_app, paired)[1]
    label = page.locator("#pane-picker-label")
    expect(label).not_to_have_text("conectando…")
    before = label.text_content()
    assert before and before != "sin agente", before

    page.locator("#settings-btn").click()
    assert _switch_language(page) == before
    expect(label).to_have_text(before)


# ---- D2: the pairing offer survives a late re-render ----

def test_a_late_devices_answer_keeps_the_offered_code_input_focused(karaoke_app):
    """D2: the boot /devices render lands AFTER the pairing offer."""
    held = []

    def offered_first(harness):
        # Registered after the harness's catch-all, so it runs first: the
        # boot /devices answer is released only once the offer has landed.
        harness.context.route("**/devices", lambda route: held.append(route))
        harness.respond("/herd", NOT_PAIRED, status=403)
        harness.respond("/view", QUIET_VIEW, query=("pane_id",))

    harness, page = _boot(karaoke_app, offered_first)
    page.set_viewport_size({"width": 390, "height": 844})

    expect(page.locator("#settings-sheet")).to_have_class("open")
    code = page.locator("#pairing-box .pair-code")
    expect(code).to_be_focused()
    for _ in range(50):                                  # /devices is in flight
        if held:
            break
        page.wait_for_timeout(100)
    assert len(held) == 1, "the boot /devices answer was intercepted"

    # Watch the card: the late answer rebuilds it (clear + re-append).
    page.evaluate(
        "() => { window.__pn01CardRebuilds = 0; "
        "new MutationObserver(() => { window.__pn01CardRebuilds += 1; })"
        ".observe(document.querySelector('#pairing-box'), { childList: true }); }",
    )
    held[0].fulfill(
        status=200, json={"enforced": False, "current": None, "devices": []},
    )
    page.wait_for_function("() => window.__pn01CardRebuilds > 0", timeout=10000)

    # The rebuilt input holds the focus again, and the form is in view.
    expect(code).to_be_focused()
    form = page.evaluate(
        "() => { const r = document.querySelector('#pairing-box .pair-form')"
        ".getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; }",
    )
    assert 0 <= form["top"] and form["bottom"] <= 844, form
