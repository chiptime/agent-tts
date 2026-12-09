"""The PWA support-report offer (POST-13B).

Three consecutive composer send failures for a pane paint the
"¿Preparar informe?" card next to the tracker: a volatile counter that
a success resets and a dismissal holds until a NEW full streak. The
card's Prepare tap is the ONLY place GET /support/report is fetched
(never at boot); the modal renders the server-masked report_md as one
text node, warns when masking is off, and its Copy button rides the
clipboard — zero network. The raw JSON pane_id echo is never rendered.
"""

from __future__ import annotations

from playwright.sync_api import expect

WORKING_AGENT = {
    "pane_id": "w1:p2",
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | Trabajando",
    "cwd": "/repo",
    "session_id": "ses_test0000session",
    "focused": True,
    "last_turn": None,
}

SENT_RECEIPT = {
    "id": "rct-support01",
    "pane_id": "w1:p2",
    "outcome": "sent",
    "detail": "sin confirmación aún",
    "text_hint": "",
    "created_at": 1,
    "resolved_at": None,
}


def _view(pane_id):
    return {
        "status": {"active": True, "pane_id": pane_id, "agent": "opencode",
                   "agent_status": "working"},
        "screen": "$ pytest -q",
        "transcript": None,
        "pending": {"detected": False, "kind": None, "excerpt": None},
    }


def _report(**overrides):
    body = {
        "pane_id": "w1:p2",
        "build": "brain-test",
        "generated_at": "2026-12-08T10:00:00Z",
        "platform": "Linux-test",
        "masking_active": True,
        "herd": {"count": 1, "panes": ["w1:p2"]},
        "pane": {"receipts": [], "audit_events": []},
        "report_md": "# herdr-brain support report\n\n- herd: 1 pane\n- receipts: none",
    }
    body.update(overrides)
    return body


def _page(karaoke_app, reply=None):
    harness = karaoke_app()
    harness.respond("/herd", [WORKING_AGENT])
    harness.respond("/view", _view("w1:p2"), query=("pane_id",))
    if reply is None:
        harness.respond("/pane/reply", {"detail": "agente no respondió"},
                        method="POST", status=500)
    else:
        harness.respond("/pane/reply", reply, method="POST")
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    return harness, page


def _send(page):
    page.locator("#pane-reply-input").fill("run the tests please")
    page.locator("#pane-reply-send").click()


def test_three_consecutive_failures_offer_support_report(karaoke_app):
    harness, page = _page(karaoke_app)
    card = page.locator("#pane-support-report")
    expect(card).to_be_hidden()

    _send(page)
    expect(card).to_be_hidden()
    _send(page)
    expect(card).to_be_hidden()

    # C3: before the user asks, the endpoint was NEVER fetched — not at
    # boot, not on the failures themselves.
    assert not [r for r in harness.requests if "/support/report" in r.url]

    _send(page)
    expect(card).to_be_visible()
    expect(page.locator("#pane-support-fails")).to_contain_text("3")


def test_success_resets_and_a_dismissal_holds_until_a_new_streak(karaoke_app):
    harness, page = _page(karaoke_app)
    # A success receipt engages the tracker's receipts poll — declare it.
    harness.respond("/pane/receipts", {"receipts": []}, query=("pane_id",))
    card = page.locator("#pane-support-report")

    for _ in range(3):
        _send(page)
    expect(card).to_be_visible()

    # Dismiss: hidden, and the 4th/5th failures do not re-nag.
    page.locator("#pane-support-discard").click()
    expect(card).to_be_hidden()
    _send(page)
    _send(page)
    expect(card).to_be_hidden()

    # A success resets the streak AND the dismissal…
    harness.respond("/pane/reply",
                    {"ok": True, "pane_id": "w1:p2", "receipt": SENT_RECEIPT},
                    method="POST")
    _send(page)
    expect(page.locator("#pane-track")).to_be_visible()

    # …so a NEW full streak offers again.
    harness.respond("/pane/reply", {"detail": "agente no respondió"},
                    method="POST", status=500)
    _send(page)
    expect(card).to_be_hidden()
    _send(page)
    expect(card).to_be_hidden()
    _send(page)
    expect(card).to_be_visible()


def test_prepare_opens_modal_copies_offline_and_never_leaks_pane_id(karaoke_app):
    harness, page = _page(karaoke_app)
    report = _report()
    harness.respond("/support/report", report, query=("pane_id",))
    for _ in range(3):
        _send(page)
    expect(page.locator("#pane-support-report")).to_be_visible()

    page.locator("#pane-support-prepare").click()
    modal = page.locator("#support-report-modal")
    expect(modal).to_be_visible()
    # The report arrives over the mocked route — wait for it, then
    # assert the EXACT text node content (C1: one text node, no markup).
    expect(page.locator("#support-report-text")).to_contain_text(
        "herdr-brain support report")
    rendered = page.locator("#support-report-text").evaluate("el => el.textContent")
    assert rendered == report["report_md"]
    expect(page.locator("#support-report-warning")).to_be_hidden()
    # Fase A advisory: the raw JSON pane_id echo is never displayed.
    assert "w1:p2" not in modal.inner_text()

    # Copy rides the clipboard, not the network: no new request fires.
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    before = len(harness.requests)
    page.locator("#support-report-copy").click()
    page.wait_for_timeout(300)
    assert page.evaluate("() => navigator.clipboard.readText()") == report["report_md"]
    assert not [r for r in harness.requests[before:] if "/support/report" in r.url]

    page.locator("#support-report-close").click()
    expect(modal).to_be_hidden()


def test_masking_off_shows_the_banner(karaoke_app):
    harness, page = _page(karaoke_app)
    harness.respond("/support/report", _report(masking_active=False),
                    query=("pane_id",))
    for _ in range(3):
        _send(page)
    page.locator("#pane-support-prepare").click()
    expect(page.locator("#support-report-modal")).to_be_visible()
    expect(page.locator("#support-report-warning")).to_be_visible()


def test_report_fetch_failure_says_so_in_the_modal(karaoke_app):
    harness, page = _page(karaoke_app)
    harness.respond("/support/report", {"detail": "boom"}, status=500,
                    query=("pane_id",))
    for _ in range(3):
        _send(page)
    page.locator("#pane-support-prepare").click()
    expect(page.locator("#support-report-modal")).to_be_visible()
    expect(page.locator("#support-report-text")).to_contain_text(
        "No se pudo preparar el informe")


def test_ok_with_invalid_json_counts_as_failure(karaoke_app):
    harness, page = _page(karaoke_app)
    # Override /pane/reply to answer HTTP 200 with invalid JSON (e.g. proxy HTML).
    page.route(
        "**/pane/reply",
        lambda route: route.fulfill(
            status=200, body="<html>not json</html>", content_type="text/html"
        ),
    )
    card = page.locator("#pane-support-report")
    expect(card).to_be_hidden()

    for _ in range(3):
        _send(page)

    expect(card).to_be_visible()
    expect(page.locator("#pane-support-fails")).to_contain_text("3")
