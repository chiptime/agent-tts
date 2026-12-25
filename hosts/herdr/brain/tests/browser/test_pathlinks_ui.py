"""P132-41: active verified path autolinks in history, glance, and terminal.

S1: verified path in .ht-text renders as <button class="path-link"> with full textContent (no innerHTML).
S2: tapping button.path-link opens the Files tab and file viewer with target line highlighted (.is-target).
S3: non-existent path stays plain text (not a button).
S4: blocked_requests stays empty at boot and when turns have no path candidates.
"""

from __future__ import annotations

from playwright.sync_api import expect

HISTORY_QUERY = ("pane_id", "cursor", "limit")
EXIST_PATH = "/workspace/exist"
FILE_PATH = "/workspace/file"
MIRROR_PATH = "/pane/w1%3Ap1/mirror"
SCREEN_PATH = "/screen"

AGENT = [{
    "pane_id": "w1:p1",
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | PathLinks",
    "cwd": "/repo",
    "session_id": "ses_pl000000000000000session",
    "focused": True,
    "last_turn": None,
}]


def _history_page(turns):
    return {
        "pane_id": "w1:p1",
        "agent": "opencode",
        "session_id": "ses_pl000000000000000session",
        "title": "PathLinks",
        "turns": turns,
        "reason": None,
        "cursor": None,
        "has_more": False,
        "limit": 60,
    }


def _open_history(harness):
    harness.page.evaluate("() => window.openHistoryTab && window.openHistoryTab()")
    expect(harness.page.locator("#agent-panel")).to_be_visible()


def test_boot_and_plain_turns_emit_zero_exist_requests(karaoke_app):
    """S4: zero POST /workspace/exist requests at boot or on turns without candidates."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(
        "/history",
        _history_page([{"role": "assistant", "text": "todo listo, sin rutas aqui"}]),
        query=HISTORY_QUERY,
    )
    harness.load()
    _open_history(harness)
    expect(harness.page.locator("#history-turns .hturn")).to_have_count(1)
    assert not harness.blocked_requests
    assert not any(EXIST_PATH in r.url for r in harness.requests)


def test_verified_path_is_button_and_missing_path_stays_text(karaoke_app):
    """S1 + S3: verified path in .ht-text becomes button.path-link; missing stays plain text."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(
        "/history",
        _history_page([
            {
                "role": "assistant",
                "text": "revisa src/app.py:3 y tampoco missing/gone.py porfa",
            }
        ]),
        query=HISTORY_QUERY,
    )
    harness.respond(
        EXIST_PATH,
        {"cwd": "/repo", "available": True, "exists": ["src/app.py"]},
        method="POST",
        query=("pane_id",),
    )
    harness.load()
    _open_history(harness)

    btn = harness.page.locator("#history-turns .ht-text button.path-link")
    expect(btn).to_have_count(1)
    expect(btn).to_have_text("src/app.py:3")
    expect(btn).to_have_attribute("type", "button")
    expect(harness.page.locator("#history-turns .ht-text")).to_contain_text("missing/gone.py")
    expect(harness.page.locator("#history-turns .ht-text")).to_have_text(
        "revisa src/app.py:3 y tampoco missing/gone.py porfa"
    )
    exist_reqs = [r for r in harness.requests if EXIST_PATH in r.url]
    assert len(exist_reqs) == 1
    assert exist_reqs[0].post_data_json == {"paths": ["src/app.py", "missing/gone.py"]}
    assert not harness.blocked_requests


def test_tap_path_link_opens_files_tab_at_target_line(karaoke_app):
    """S2: tapping button.path-link activates Files tab and highlights target line (.is-target)."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(
        "/history",
        _history_page([{"role": "assistant", "text": "mira src/app.py:2 ahora"}]),
        query=HISTORY_QUERY,
    )
    harness.respond(
        EXIST_PATH,
        {"cwd": "/repo", "available": True, "exists": ["src/app.py"]},
        method="POST",
        query=("pane_id",),
    )
    harness.respond(
        FILE_PATH,
        {
            "cwd": "/repo",
            "available": True,
            "path": "src/app.py",
            "size": 30,
            "mtime": 1,
            "truncated": False,
            "binary": False,
            "content": "line 1\nline 2 target\nline 3",
        },
        query=("pane_id", "path"),
    )
    harness.load()
    _open_history(harness)

    btn = harness.page.locator("#history-turns .ht-text button.path-link")
    expect(btn).to_have_count(1)
    btn.click()

    expect(harness.page.locator("#tab-files")).to_have_attribute("aria-selected", "true")
    expect(harness.page.locator("#files-panel")).to_be_visible()
    expect(harness.page.locator("#files-viewer")).to_be_visible()
    expect(harness.page.locator("#files-viewer-path")).to_have_text("src/app.py")
    target = harness.page.locator("#files-viewer-content .files-code-row.is-target")
    expect(target).to_have_count(1)
    expect(target).to_contain_text("line 2 target")
    assert not harness.blocked_requests


def test_history_find_still_works_with_path_links_and_restores_them(karaoke_app):
    """History find marks matches cleanly and restores verified links when cleared."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(
        "/history",
        _history_page([{"role": "assistant", "text": "cambio en src/app.py:4 hoy"}]),
        query=HISTORY_QUERY,
    )
    harness.respond(
        EXIST_PATH,
        {"cwd": "/repo", "available": True, "exists": ["src/app.py"]},
        method="POST",
        query=("pane_id",),
    )
    harness.load()
    _open_history(harness)

    expect(harness.page.locator("#history-turns .ht-text button.path-link")).to_have_count(1)
    search = harness.page.locator("#history-find")
    search.fill("cambio")
    expect(harness.page.locator("#history-find-count")).to_have_text("1 de 1")
    expect(harness.page.locator("#history-turns mark.current")).to_have_text("cambio")

    search.fill("")
    expect(harness.page.locator("#history-turns mark")).to_have_count(0)
    expect(harness.page.locator("#history-turns .ht-text button.path-link")).to_have_count(1)


def test_terminal_scrollback_and_mirror_linkify_verified_paths(karaoke_app):
    """Verified paths in #screen-backlog-text and #mirror-screen become tappable buttons."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(
        MIRROR_PATH,
        {
            "pane_id": "w1:p1",
            "agent": "opencode",
            "status": "working",
            "runs": [[{"t": "error in src/app.py:2", "fg": "#ff5555"}]],
            "text": "error in src/app.py:2",
        },
        query=("lines",),
    )
    harness.respond(
        SCREEN_PATH,
        {"pane_id": "w1:p1", "agent": "opencode", "screen": "prev src/old.py:1\n"},
        query=("pane_id",),
    )
    harness.respond(
        EXIST_PATH,
        {"cwd": "/repo", "available": True, "exists": ["src/app.py", "src/old.py"]},
        method="POST",
        query=("pane_id",),
    )
    harness.load()
    harness.page.locator("#tab-terminal").click()

    mirror_btn = harness.page.locator("#mirror-screen button.path-link")
    expect(mirror_btn).to_have_count(1)
    expect(mirror_btn).to_have_text("src/app.py:2")

    harness.page.locator("#terminal-scrollback").click()
    back_btn = harness.page.locator("#screen-backlog-text button.path-link")
    expect(back_btn).to_have_count(1)
    expect(back_btn).to_have_text("src/old.py:1")
    assert not harness.blocked_requests


def test_path_link_has_no_horizontal_overflow_at_phone_and_desktop(karaoke_app):
    """Responsive layout check at 390x844 and 1280x800 with inline path link."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond(
        "/history",
        _history_page([{
            "role": "assistant",
            "text": "verificado hosts/herdr/brain/src/herdr_brain/static/pathlinks.js:12",
        }]),
        query=HISTORY_QUERY,
    )
    harness.respond(
        EXIST_PATH,
        {
            "cwd": "/repo",
            "available": True,
            "exists": ["hosts/herdr/brain/src/herdr_brain/static/pathlinks.js"],
        },
        method="POST",
        query=("pane_id",),
    )
    harness.load()
    for vw, vh in [(390, 844), (1280, 800)]:
        harness.page.set_viewport_size({"width": vw, "height": vh})
        _open_history(harness)
        btn = harness.page.locator("#history-turns .ht-text button.path-link")
        expect(btn).to_have_count(1)
        overflow = harness.page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"
        )
        assert not overflow, f"horizontal overflow at {vw}x{vh}"
