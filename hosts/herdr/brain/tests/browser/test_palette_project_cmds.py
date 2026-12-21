"""P132-18 — Project `.claude/commands` section in the «/» command palette.

Real Chromium coverage for S1..S4:
- S1: on-open fetch to GET /operator/claude-commands?pane_id= (ZERO boot
  fetch, blocked_requests clean) renders the project section with badges.
- S2: command with non-empty argument_hint inserts "/cmd " into the
  composer and focuses at end WITHOUT sending.
- S3: command without argument_hint dispatches through POST /pane/reply
  (verified reply path) and runs the destructive guard normally.
- S4: fetch failure (404 / 500) leaves the TOML dock catalog intact;
  XSS payloads render strictly as textContent; touch targets >=44px at
  390x844.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

AGENT = [
    {
        "pane_id": "w1:p2",
        "agent": "claude",
        "agent_status": "working",
        "title": "CC | Repo",
        "cwd": "/repo",
        "session_id": "ses_p132_18",
        "focused": True,
        "last_turn": None,
    }
]
QUIET_VIEW = {
    "status": {
        "active": True,
        "pane_id": "w1:p2",
        "agent": "claude",
        "agent_status": "working",
    },
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}
CONFIG = {
    "quick_replies": [{"id": "qr1", "label": "Adelante", "text": "sí, continúa"}],
    "commands": [{"id": "cmd1", "label": "Compactar", "command": "/compact"}],
    "key_presets": [],
    "launchers": [],
}
CLAUDE_CMDS = {
    "pane_id": "w1:p2",
    "truncated": False,
    "commands": [
        {
            "name": "review",
            "description": "Revisar diff actual",
            "argument_hint": "<pr>",
            "scope": "project",
        },
        {
            "name": "status",
            "description": "Estado del proyecto",
            "argument_hint": "",
            "scope": "user",
        },
        {
            "name": "rm",
            "description": "rf /tmp/demo",
            "argument_hint": "",
            "scope": "project",
        },
    ],
}


def cmd_get_requests(harness):
    return [
        r for r in harness.requests
        if r.method == "GET" and urlsplit(r.url).path == "/operator/claude-commands"
    ]


def reply_posts(harness):
    return [
        r for r in harness.requests
        if r.method == "POST" and urlsplit(r.url).path == "/pane/reply"
    ]


def items(page):
    return page.locator("#cmd-palette .palette-item")


def setup_palette(karaoke_app, claude_payload=CLAUDE_CMDS, claude_status=200):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/view", QUIET_VIEW, query=("pane_id",))
    harness.respond("/operator/config", CONFIG, query=("agent",))
    harness.respond(
        "/operator/claude-commands",
        claude_payload,
        status=claude_status,
        query=("pane_id",),
    )
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    expect(page.locator("#operator-dock")).to_be_visible()
    return harness, page


def test_s1_on_open_fetch_only_no_boot_fetch_and_renders_section(karaoke_app):
    harness, page = setup_palette(karaoke_app)
    # Zero boot fetch while palette is closed.
    assert cmd_get_requests(harness) == []

    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    expect(page.locator("#cmd-palette .palette-section")).to_have_text("Comandos del proyecto")

    reqs = cmd_get_requests(harness)
    assert len(reqs) == 1
    assert "pane_id=w1%3Ap2" in reqs[0].url or "pane_id=w1:p2" in reqs[0].url

    proj_items = page.locator("#cmd-palette .palette-item[data-kind='project_cmd']")
    expect(proj_items).to_have_count(3)
    assert proj_items.nth(0).locator(".palette-label").text_content() == "/review"
    assert proj_items.nth(0).locator(".palette-badge").text_content() == "proyecto"
    assert proj_items.nth(1).locator(".palette-label").text_content() == "/status"
    assert proj_items.nth(1).locator(".palette-badge").text_content() == "usuario"


def test_s2_argument_hint_inserts_slash_cmd_space_and_focuses_without_sending(karaoke_app):
    harness, page = setup_palette(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    review = page.locator("#cmd-palette .palette-item[data-kind='project_cmd'][data-id='review']")
    expect(review).to_be_visible()
    review.click()

    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []
    inp = page.locator("#pane-reply-input")
    expect(inp).to_have_value("/review ")
    is_focused_at_end = inp.evaluate(
        "el => document.activeElement === el && el.selectionStart === el.value.length"
    )
    assert is_focused_at_end is True


def test_s3_command_without_hint_dispatches_via_verified_reply_path(karaoke_app):
    harness, page = setup_palette(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    status_item = page.locator("#cmd-palette .palette-item[data-kind='project_cmd'][data-id='status']")
    expect(status_item).to_be_visible()
    status_item.click()

    expect(page.locator("#cmd-palette")).to_be_hidden()
    posts = reply_posts(harness)
    assert len(posts) == 1
    body = posts[0].post_data_json
    assert body["pane_id"] == "w1:p2"
    assert body["text"] == "/status"
    expect(page.locator("#pane-reply-input")).to_have_value("")


def test_s3_destructive_guard_runs_for_project_commands(karaoke_app):
    payload = {
        "pane_id": "w1:p2",
        "truncated": False,
        "commands": [
            {
                "name": "deploy --force",
                "description": "Force deploy",
                "argument_hint": "",
                "scope": "project",
            },
        ],
    }
    harness, page = setup_palette(karaoke_app, claude_payload=payload)
    page.locator("#pane-reply-input").press_sequentially("/")
    danger_item = page.locator("#cmd-palette .palette-item[data-kind='project_cmd']").first
    expect(danger_item).to_be_visible()
    danger_item.click()

    expect(page.locator("#cmd-palette")).to_be_hidden()
    assert reply_posts(harness) == []
    expect(page.locator("#confirm-card")).to_be_visible()
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    assert reply_posts(harness) == []


@pytest.mark.parametrize("status_code", [404, 500])
def test_s4_fetch_failure_leaves_toml_catalog_intact(karaoke_app, status_code):
    harness, page = setup_palette(
        karaoke_app,
        claude_payload={"detail": "boom"},
        claude_status=status_code,
    )
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    labels = [
        items(page).nth(i).locator(".palette-label").inner_text()
        for i in range(items(page).count())
    ]
    assert labels == ["Adelante", "Compactar"]
    assert page.locator("#cmd-palette .palette-section").count() == 0


def test_s4_xss_rendered_as_text_and_44px_targets_on_phone(karaoke_app):
    payload = {
        "pane_id": "w1:p2",
        "truncated": False,
        "commands": [
            {
                "name": "xss_cmd",
                "description": "<img src=x onerror=\"window.__p132Xss=1\">",
                "argument_hint": "<script>window.__p132Xss=2</script>",
                "scope": "project",
            },
        ],
    }
    harness, page = setup_palette(karaoke_app, claude_payload=payload)
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()

    xss_item = page.locator("#cmd-palette .palette-item[data-kind='project_cmd'][data-id='xss_cmd']")
    expect(xss_item).to_be_visible()
    assert page.evaluate("() => window.__p132Xss || 0") == 0
    assert xss_item.locator("img, script").count() == 0
    assert "<img src=x" in (xss_item.locator(".palette-desc").text_content() or "")

    count = items(page).count()
    assert count >= 3
    for i in range(count):
        box = items(page).nth(i).bounding_box()
        assert box is not None
        assert box["height"] >= 44, f"entry {i} height={box['height']}"
        assert box["width"] >= 44


def test_s4_network_abort_leaves_toml_catalog_intact(karaoke_app):
    harness, page = setup_palette(karaoke_app)
    aborted = []

    def _abort(route):
        aborted.append(route.request.url)
        route.abort("failed")

    page.route("**/operator/claude-commands*", _abort)
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    page.wait_for_function("() => true")
    assert len(aborted) == 1
    labels = [
        items(page).nth(i).locator(".palette-label").inner_text()
        for i in range(items(page).count())
    ]
    assert labels == ["Adelante", "Compactar"]
    assert page.locator("#cmd-palette .palette-section").count() == 0


def test_s4_stale_rows_cleared_on_later_fetch_failure_same_pane(karaoke_app):
    harness, page = setup_palette(karaoke_app)
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette .palette-item[data-kind='project_cmd']")).to_have_count(3)
    expect(page.locator("#cmd-palette .palette-section")).to_have_text("Comandos del proyecto")

    # Dismiss palette, then make the next fetch on the SAME pane fail with 500.
    page.keyboard.press("Escape")
    expect(page.locator("#cmd-palette")).to_be_hidden()

    page.route(
        "**/operator/claude-commands*",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body='{"detail":"gone"}',
        ),
    )
    page.locator("#pane-reply-input").fill("")
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    expect(page.locator("#cmd-palette .palette-item[data-kind='project_cmd']")).to_have_count(0)
    expect(page.locator("#cmd-palette .palette-section")).to_have_count(0)
    labels = [
        items(page).nth(i).locator(".palette-label").inner_text()
        for i in range(items(page).count())
    ]
    assert labels == ["Adelante", "Compactar"]


def test_s4_pane_switch_closes_palette_and_ignores_delayed_response(karaoke_app):
    two_agents = [
        {
            "pane_id": "w1:p2",
            "agent": "claude",
            "agent_status": "working",
            "title": "CC | Pane A",
            "cwd": "/repo-a",
            "session_id": "ses_p132_a",
            "focused": True,
            "last_turn": None,
        },
        {
            "pane_id": "w1:p3",
            "agent": "claude",
            "agent_status": "working",
            "title": "CC | Pane B",
            "cwd": "/repo-b",
            "session_id": "ses_p132_b",
            "focused": False,
            "last_turn": None,
        },
    ]
    pane_b_view = {
        "status": {
            "active": True,
            "pane_id": "w1:p3",
            "agent": "claude",
            "agent_status": "working",
        },
        "screen": "$ pane b",
        "transcript": None,
        "pending": {"detected": False, "kind": None, "excerpt": None},
    }
    harness = karaoke_app()
    harness.respond("/herd", two_agents)
    harness.respond("/view", pane_b_view, query=("pane_id",))
    harness.respond("/operator/config", CONFIG, query=("agent",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    page = harness.load().page
    expect(page.locator("#pane-reply")).to_be_visible()
    expect(page.locator("#operator-dock")).to_be_visible()

    # Hold Pane A's /operator/claude-commands response until after pane switch.
    held = []

    def _hold_pane_a(route):
        if "pane_id=w1%3Ap2" in route.request.url or "pane_id=w1:p2" in route.request.url:
            held.append(route)
            return
        route.fulfill(
            status=200,
            content_type="application/json",
            body='{"pane_id":"w1:p3","truncated":false,"commands":[]}',
        )

    page.route("**/operator/claude-commands*", _hold_pane_a)

    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    page.wait_for_function("() => true")
    assert len(held) == 1

    # Switch to Pane B while Pane A's response is still in flight (trigger
    # the handlers directly so the test exercises pane-switch state reset
    # rather than clicking through the backdrop overlay).
    page.locator("#pane-picker").evaluate("el => el.click()")
    expect(page.locator('.conv-row[data-pane="w1:p3"]')).to_be_visible()
    page.locator('.conv-row[data-pane="w1:p3"] button').first.evaluate("el => el.click()")
    expect(page.locator("#pane-picker")).to_contain_text("Pane B")

    # Palette must close on pane switch.
    expect(page.locator("#cmd-palette")).to_be_hidden()

    # Now resolve the delayed Pane A response.
    held[0].fulfill(
        status=200,
        content_type="application/json",
        body=(
            '{"pane_id":"w1:p2","truncated":false,"commands":['
            '{"name":"only_a","description":"Pane A only","argument_hint":"","scope":"project"}'
            ']}'
        ),
    )
    page.wait_for_function("() => true")

    # Reopen palette on Pane B: Pane A's delayed command must NOT appear.
    page.locator("#pane-reply-input").fill("")
    page.locator("#pane-reply-input").press_sequentially("/")
    expect(page.locator("#cmd-palette")).to_be_visible()
    expect(page.locator("#cmd-palette .palette-item[data-id='only_a']")).to_have_count(0)
    expect(page.locator("#cmd-palette .palette-item[data-kind='project_cmd']")).to_have_count(0)
    assert reply_posts(harness) == [], f"entry {i} width={box['width']}"
