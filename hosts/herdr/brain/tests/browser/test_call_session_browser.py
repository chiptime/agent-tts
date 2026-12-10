"""Browser proofs for the in-call session management glue (S5/S6/S7).

Real app bytes in route-stubbed Chromium: the call button reports
per-call start/end, opening the call drawer mounts the Llamadas list,
and a /ask response carrying ``switch_pane`` retargets the call through
the same selection path a chip tap takes (shared-context publish plus a
visible toast).
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

CALLS = {
    "calls": [
        {
            "call_id": "call-glue-1",
            "started_at": "2026-11-03T10:00:00Z",
            "ended_at": "2026-11-03T10:02:30Z",
            "duration_s": 150.0,
            "turn_count": 2,
            "status": "ended",
        }
    ],
    "has_more": False,
}


def _harness(karaoke_app):
    harness = karaoke_app()
    harness.static["/calls.js"] = "calls.js"
    harness.respond("/call/start", {"call_id": "call-glue-1", "started_at": "2026-11-03T10:00:00Z"}, method="POST")
    harness.respond("/call/end", {"call_id": "call-glue-1", "status": "ended"}, method="POST")
    harness.respond("/calls", CALLS, query=("before", "limit"))
    return harness.load()


def posted(harness, path):
    return [
        r for r in harness.requests
        if r.method == "POST" and path in r.url
    ]


def test_call_toggle_reports_start_and_end_and_mounts_calls(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page

    page.locator("#call-btn").click()

    # This harness blocks getUserMedia, so the call enters text-mode and
    # closes its drawer within milliseconds — assert the STABLE contract
    # only: the toggle POSTs its records, and the Llamadas module (now a
    # popup opened on demand from the drawer head) mounted at boot and
    # rendered the record from GET /calls.
    assert posted(harness, "/call/start")
    expect(page.locator("#calls-container .call-item")).to_have_count(1)

    page.locator("#call-btn").click()
    page.wait_for_function("() => true")  # let the end POST land
    assert posted(harness, "/call/end")
    assert not harness.blocked_requests, harness.blocked_requests
    assert not harness.page_errors, harness.page_errors


PAIRED_TOKEN = "SYNTHETIC_PAIRED_TOKEN"


def _paired_harness(karaoke_app):
    """Pairing enforced from the server's stance (the /devices poll says
    so) and this device already paired: its token sits in localStorage,
    where every data fetch — read or write — picks the bearer up."""
    harness = karaoke_app()
    harness.context.add_init_script(
        f"localStorage.setItem('herdr_brain_device_token', '{PAIRED_TOKEN}')"
    )
    harness.static["/calls.js"] = "calls.js"
    harness.respond("/call/start", {"call_id": "call-pc04-1", "started_at": "2026-12-10T10:00:00Z"}, method="POST")
    harness.respond("/call/end", {"call_id": "call-pc04-1", "status": "ended"}, method="POST")
    harness.respond("/calls", CALLS, query=("before", "limit"))
    # PC-04: the routes become writes — under enforcement the server
    # demands exactly this bearer on both POSTs (the HTTP gate itself is
    # proven by tests/test_security_access_regressions.py; this harness
    # stubs the routes and pins the PWA side of the contract).
    harness.respond("/devices", {"enforced": True, "current": "phone", "devices": []})
    return harness.load()


def _bearer_of(harness, path):
    return [
        (r.headers or {}).get("authorization", "")
        for r in harness.requests
        if r.method == "POST" and path in r.url
    ]


def test_paired_call_start_and_end_carry_the_device_bearer(karaoke_app):
    """PC-04 / D2: with pairing enforced, a paired device starts and ends
    a call from the PWA green — every call POST carries the device bearer
    (the same credential readFetch attaches for reads), so the new write
    classification needs no static/ change."""
    harness = _paired_harness(karaoke_app)
    page = harness.page

    page.locator("#call-btn").click()
    expect(page.locator("#calls-container .call-item")).to_have_count(1)
    page.locator("#call-btn").click()
    page.wait_for_function("() => true")  # let the toggle POSTs land

    # This mic-less harness falls into text-mode, so each dial also
    # closes its own record (the sequencing the live-engine suite pins);
    # the ACCESS contract is what matters here: both call routes, one
    # bearer, dial and hang-up both present.
    starts = _bearer_of(harness, "/call/start")
    ends = _bearer_of(harness, "/call/end")
    assert starts and ends
    assert set(starts) == {f"Bearer {PAIRED_TOKEN}"}
    assert set(ends) == {f"Bearer {PAIRED_TOKEN}"}
    assert not harness.blocked_requests, harness.blocked_requests
    assert not harness.page_errors, harness.page_errors


RESUME_CALL = {
    "call_id": "call-resume-1",
    "started_at": "2026-12-10T09:00:00Z",
    "ended_at": "2026-12-10T09:01:30Z",
    "duration_s": 90.0,
    "turn_count": 2,
    "status": "ended",
}

RESUME_DETAIL = {
    "call": RESUME_CALL,
    "turns": [
        {"ts": "2026-12-10T09:00:05Z", "role": "user", "text": "pregunta inicial"},
        {"ts": "2026-12-10T09:00:20Z", "role": "brain", "text": "respuesta inicial"},
    ],
    "has_more": False,
}


def test_paired_resume_from_the_calls_sheet_carries_the_bearer(karaoke_app):
    """PC-04b / D8: with pairing enforced, resuming a past call from the
    Llamadas popup drives the PWA's real resume flow and the
    POST /calls/{id}/resume carries the device bearer — the new write
    classification needs no static/ change."""
    harness = karaoke_app()
    harness.context.add_init_script(
        f"localStorage.setItem('herdr_brain_device_token', '{PAIRED_TOKEN}')"
    )
    harness.static["/calls.js"] = "calls.js"
    harness.respond("/calls", {"calls": [RESUME_CALL], "has_more": False}, query=("before", "limit"))
    harness.respond("/calls/call-resume-1", RESUME_DETAIL, query=("before", "limit"))
    harness.respond(
        "/calls/call-resume-1/resume",
        dict(RESUME_CALL, status="open", ended_at=None),
        method="POST",
    )
    # the resume redials: a refused resume falls back to a fresh start
    harness.respond("/call/start", {"call_id": "call-resume-2", "started_at": "2026-12-10T09:05:00Z"}, method="POST")
    harness.respond("/devices", {"enforced": True, "current": "phone", "devices": []})
    harness.load()

    page = harness.page
    page.locator("#calls-open").evaluate("el => el.click()")
    expect(page.locator("#calls-container .call-item")).to_have_count(1)
    page.locator("#calls-container .call-item").click()
    resume_btn = page.locator("#calls-container .calls-resume-btn")
    expect(resume_btn).to_be_visible()
    resume_btn.click()
    page.wait_for_function("() => true")  # let the resume POST land

    assert _bearer_of(harness, "/calls/call-resume-1/resume") == [
        f"Bearer {PAIRED_TOKEN}"
    ]
    assert not harness.blocked_requests, harness.blocked_requests
    assert not harness.page_errors, harness.page_errors


def test_ask_switch_pane_applies_the_selection(karaoke_app):
    harness = _harness(karaoke_app)
    page = harness.page
    harness.respond(
        "/ask",
        {
            "answer": "Cambiado.",
            "pane_id": "w1:p9",
            "session_id": "default",
            "switch_pane": {"pane_id": "w1:p2", "agent": "opencode", "title": "Other"},
        },
        method="POST",
    )

    page.locator("#text-input").evaluate("el => { el.value = 'cambiate al panel Other'; }")
    page.locator("#text-fallback").evaluate("form => form.requestSubmit()")

    # The toast names the new target...
    expect(page.locator("#toast")).to_contain_text("apuntando a Other")
    # ...and the shared-context publish carried the pane the server switched to.
    context_posts = posted(harness, "/call/context")
    bodies = [json.loads(r.post_data or "{}") for r in context_posts]
    assert any(body.get("pane_id") == "w1:p2" for body in bodies), bodies
    assert not harness.blocked_requests, harness.blocked_requests
    assert not harness.page_errors, harness.page_errors
