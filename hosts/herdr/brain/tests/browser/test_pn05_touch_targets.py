"""PN-05 S4: every secondary-toolbar control meets the 44 px touch floor.

The audit pinned the secondary toolbars well below it (32 px tab tools,
32 px history find, 24-28 px files rows/chips, 24 px terminal tools,
30 px narrow-screen mermaid buttons) — `title`-style affordances a
thumb misses on the phone. Every interactive control they list now
carries a hit area of at least 44×44 CSS px; the glyph may stay
smaller.

Measured in real Chromium at 390×844 (the phone the milestone names)
with boundingClientRect assertions, booting under
``prefers-reduced-motion`` and reading geometry on settled layouts.
"""

from __future__ import annotations

from urllib.parse import quote

from playwright.sync_api import expect

VIEWPORT = {"width": 390, "height": 844}
PANE = "w1:p1"

AGENT = [
    {
        "pane_id": PANE, "agent": "opencode", "agent_status": "working",
        "title": "OC | agent-tts", "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444444", "focused": True,
        "last_turn": None,
    }
]

VIEW = {
    "status": {"active": True, "pane_id": PANE, "agent": "opencode"},
    "screen": "$ pytest -q", "transcript": None,
    "pending": {"detected": False},
}

MIRROR = {
    "pane_id": PANE, "agent": "opencode", "status": "working",
    "runs": [[{"t": "$ pytest -q\n"}]],
    "text": "$ pytest -q\n",
}

TREE = {
    "available": True, "cwd": "/repo", "truncated": False,
    "entries": [
        {"path": "src", "type": "dir"},
        {"path": "app.js", "type": "file", "size": 1234},
        {"path": "index.html", "type": "file", "size": 4096},
    ],
}

SEARCH = {
    "available": True, "query": "app", "mode": "filename", "truncated": False,
    "results": [
        {"path": "src/app.js", "name": "app.js"},
        {"path": "src/appendix.md", "name": "appendix.md"},
    ],
}

DIFF = {
    "available": True, "is_git_repo": True, "truncated": False, "ref": None,
    "entries": [{"path": "app.js", "status": "modified"}],
    "commits": [
        {"sha": "abc1234", "message": "feat: touch targets", "time": "2026-12-13 11:30"},
        {"sha": "def5678", "message": "fix: steer radius", "time": "2026-12-13 11:00"},
    ],
    "diff": (
        "diff --git a/app.js b/app.js\n"
        "--- a/app.js\n"
        "+++ b/app.js\n"
        "@@ -1,2 +1,3 @@\n"
        " old line\n"
        "+new line\n"
    ),
}

MERMAID_HTML = (
    '<p>Diagrama:</p>'
    '<pre><code class="language-mermaid">graph TD\n  A[Inicio] --> B[Fin]</code></pre>'
)
MERMAID_MD = "```mermaid\ngraph TD\n  A[Inicio] --> B[Fin]\n```"

MERMAID_DATA = {
    "pane_id": PANE,
    "session_id": "00000000-1111-2222-3333-444444444444",
    "agent": "opencode",
    "turns": [{
        "turn_id": "turn-1", "role": "assistant", "text": MERMAID_MD,
        "html": MERMAID_HTML,
        "map": {"contract": "reader-pipeline/anchors@1", "total_sents": 1},
    }],
    "window": 20,
}


def _load(karaoke_app):
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond(f"/pane/{quote(PANE, safe='')}/mirror", MIRROR,
                    query=("lines",))
    harness.respond("/workspace/tree", TREE, query=("pane_id", "depth", "path"))
    harness.respond("/workspace/search", SEARCH,
                    query=("pane_id", "q", "mode"))
    harness.respond("/workspace/changes", DIFF, query=("pane_id", "ref"))
    # A mermaid turn in the glance: the lightbox opens from its card.
    harness.respond("/conversation", MERMAID_DATA, query=("pane_id",))
    harness.respond("/conversation/" + quote(PANE, safe="") + "/rendered",
                    MERMAID_DATA)
    harness.context.add_init_script(
        f"localStorage.setItem('herdr-brain-pane', '{PANE}');"
        f"localStorage.setItem('herdr-brain-session', "
        f"'{MERMAID_DATA['session_id']}');"
    )
    harness.page.emulate_media(reduced_motion="reduce")
    page = harness.load().page
    page.set_viewport_size(VIEWPORT)
    expect(page.locator("#agent-tabs")).to_be_visible()
    return harness, page


def _measure(page, selector):
    """One settled frame: every visible control matching the selector
    with its bounding box, so a single read pins the whole surface."""
    return page.evaluate(
        """(selector) => {
          return [...document.querySelectorAll(selector)]
            .filter(el => {
              const cs = getComputedStyle(el);
              const box = el.getBoundingClientRect();
              return cs.display !== 'none' && cs.visibility !== 'hidden'
                && box.width > 0 && box.height > 0;
            })
            .map(el => {
              const box = el.getBoundingClientRect();
              return {sel: selector, label: (el.textContent || '').trim().slice(0, 18),
                      w: Math.round(box.width * 10) / 10,
                      h: Math.round(box.height * 10) / 10};
            });
        }""",
        selector,
    )


def test_secondary_controls_meet_the_touch_floor(karaoke_app):
    """S4: tab tools, history find, terminal tools, files rows/chips and
    the narrow-screen mermaid buttons all measure ≥44×44 at 390×844."""
    harness, page = _load(karaoke_app)
    boxes = []

    # 1. Tab tools (find toggle + cockpit fullscreen), always in the bar.
    boxes += _measure(page, ".tab-tool-btn")

    # 2. History find bar: three buttons above the agent panel.
    page.locator("#history-find-toggle").click()
    expect(page.locator(".history-find-bar")).to_be_visible()
    boxes += _measure(page, ".history-find-bar button")
    page.locator("#history-find-close").click()

    # 3. The mermaid lightbox at 390 px: the ≤480 px media rule owns
    #    .mm-btn there (30×30 today — the audit's narrow-screen case).
    #    The lightbox opens from the agent panel's card, so it runs
    #    BEFORE the terminal/files tabs swap the panel away.
    card = page.locator("#glance-turns .mermaid-card")
    expect(card).to_be_visible(timeout=5000)
    card.locator(".mermaid-diagram-wrap").click()
    expect(page.locator("#mermaid-modal")).not_to_have_class(
        "mermaid-modal hidden")
    expect(page.locator("#mm-canvas svg")).to_be_visible()
    boxes += _measure(page, ".mm-btn")
    page.locator("#mm-close").click()

    # 4. Terminal tools on the live mirror panel.
    page.locator("#tab-terminal").click()
    expect(page.locator("#mirror-wrap")).to_be_visible()
    boxes += _measure(page, ".term-tool-btn")

    # 5. Files: tree rows, search mode chips, clear + result items,
    #    viewer head, diff chips and commit chips.
    page.locator("#tab-files").click()
    expect(page.locator("#files-panel")).to_be_visible()
    expect(page.locator(".files-row").first).to_be_visible()
    boxes += _measure(page, ".files-row")
    boxes += _measure(page, ".files-mode-chip")

    page.fill("#files-search-input", "app")
    clear = page.locator("#files-search-clear")
    expect(clear).to_be_visible()
    expect(page.locator(".files-result-item").first).to_be_visible()
    boxes += _measure(page, ".files-result-item")
    boxes += _measure(page, ".files-search-clear")

    page.locator("#files-changes").click()
    expect(page.locator("#files-diff")).to_be_visible()
    expect(page.locator(".files-diff-chip").first).to_be_visible()
    boxes += _measure(page, ".files-viewer-head button")
    boxes += _measure(page, ".files-diff-chip")
    expect(page.locator(".files-commit-chip").first).to_be_visible()
    boxes += _measure(page, ".files-commit-chip")

    assert boxes, "no controls were measured"
    small = [b for b in boxes if b["w"] < 44 or b["h"] < 44]
    assert not small, f"{len(small)} control(s) below the 44 px floor: {small}"
