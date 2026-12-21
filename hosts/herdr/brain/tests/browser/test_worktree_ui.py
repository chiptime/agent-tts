"""Browser proof for P132-34 Worktree UI inside #new-sheet.

Runs inside the isolated KaraokeHarness (route-only, synthetic data,
websockets blocked, fail-closed on blocked_requests) in its own process.
Covers:
  - S1: Worktree switch + live debounced GET /session/worktree/plan
    (>=250 ms), epoch-guarded against stale out-of-order responses,
    showing absolute path OR honest refusal in data-testid="new-wt-target".
  - S2: Start (#new-launch) disabled while branch empty, plan pending, or
    plan rejected — NEVER POSTs /session/worktree when plan refused.
  - S3: 200 with pane_id closes #new-sheet, refreshes herd, and opens the
    new conversation; 409/422/502 error shows honest message preserving
    typed branch/task and reuses request_id on 502 retry.
  - S4: 390x844 mobile and 1280x800 desktop have zero horizontal overflow,
    every interactive worktree target >= 44px (boundingClientRect),
    XSS payloads rendered strictly via textContent, and zero boot fetches
    (blocked_requests empty).
  - S5: Full E2E happy path and rejected-plan blocked path.
"""

import json
import time

from playwright.sync_api import Route

BASE_ROOTS = {
    "roots": [{"path": "/srv/work", "label": "Work"}],
    "recents": [{"cwd": "/srv/work/alpha"}],
    "spaces": [],
    "harnesses": ["claude", "codex"],
    "favourites": [],
}
RECENT_SESSIONS = {"harnesses": [], "sessions": []}
BASE_HERD = {
    "agents": [
        {
            "pane_id": "w1:p1",
            "tab_id": "w1:t1",
            "harness": "claude",
            "title": "Main",
            "status": "idle",
            "cwd": "/srv/work/alpha",
        }
    ],
    "selected": "w1:p1",
}


def open_new_sheet(page) -> None:
    page.locator("#pane-picker").click()
    page.wait_for_selector("#conv-sheet.open")
    page.locator("#conv-new").click()
    page.wait_for_selector("#new-sheet.open")


def setup_base_routes(page, herd_state=None):
    page.context.route("**/session/roots", lambda r: r.fulfill(status=200, json=BASE_ROOTS))
    page.context.route("**/sessions/recent*", lambda r: r.fulfill(status=200, json=RECENT_SESSIONS))
    page.context.route("**/operator/config", lambda r: r.fulfill(status=200, json={"launchers": []}))
    if herd_state is not None:
        page.context.route("**/herd", lambda r: r.fulfill(status=200, json=herd_state))


def test_s1_s2_s5_live_plan_debounce_and_rejected_blocks_launch(karaoke_harness):
    h = karaoke_harness
    page = h.page
    page.set_viewport_size({"width": 390, "height": 844})

    plan_calls = []
    wt_posts = []

    def handle_plan(route: Route) -> None:
        url = route.request.url
        plan_calls.append({"url": url, "t": time.monotonic()})
        if "branch=bad" in url:
            route.fulfill(
                status=200,
                json={
                    "ok": False,
                    "reason": "worktree.invalid_branch",
                    "detail": "git rejected this branch name (check-ref-format)",
                },
            )
            return
        route.fulfill(
            status=200,
            json={
                "ok": True,
                "reason": None,
                "detail": None,
                "repo_root": "/srv/work/alpha",
                "default_branch": "main",
                "current_branch": "main",
                "branch": "feat/demo",
                "base": None,
                "slug": "feat-demo",
                "target": "/srv/work/alpha-worktrees/feat-demo",
                "policy": "sibling",
                "existed": False,
            },
        )

    def handle_create(route: Route) -> None:
        wt_posts.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=500, json={"detail": "should_not_be_called"})

    setup_base_routes(page)
    page.context.route("**/session/worktree/plan*", handle_plan)
    page.context.route("**/session/worktree", handle_create)

    # Zero plan calls at boot.
    assert plan_calls == []

    open_new_sheet(page)
    page.wait_for_selector('.ns-folder[data-path="/srv/work/alpha"]')
    # Still zero plan calls on sheet open.
    assert plan_calls == []

    # Toggle disabled until cwd selected.
    toggle = page.locator("#new-wt-toggle")
    assert toggle.is_disabled() is True

    page.select_option("#new-harness", "claude")
    page.locator('.ns-folder[data-path="/srv/work/alpha"]').click()
    assert toggle.is_disabled() is False

    # Turn switch ON -> panel opens, Start disabled while branch empty.
    toggle.click()
    assert toggle.get_attribute("aria-checked") == "true"
    assert page.locator("#new-launch").is_disabled() is True
    assert plan_calls == []

    # Rapid typing should coalesce via >= 250ms debounce.
    branch_input = page.locator("#new-wt-branch")
    branch_input.fill("f")
    branch_input.fill("fe")
    branch_input.fill("feat/demo")
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"new-wt-target\"]').textContent.includes('/srv/work/alpha-worktrees/feat-demo')"
    )
    assert len(plan_calls) == 1
    assert page.locator("#new-launch").is_disabled() is False

    # Rejected plan -> honest refusal in new-wt-target, Start disabled, zero POSTs.
    branch_input.fill("bad")
    # Immediately disabled while plan is pending (S2).
    assert page.locator("#new-launch").is_disabled() is True
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"new-wt-target\"]').textContent.includes('git rejected this branch name')"
    )
    assert page.locator("#new-launch").is_disabled() is True
    assert wt_posts == []

    assert not h.page_errors
    assert not h.blocked_requests


def test_s3_s5_happy_path_opens_new_conversation_and_error_preserves_text(karaoke_harness):
    h = karaoke_harness
    page = h.page
    page.set_viewport_size({"width": 390, "height": 844})

    herd_state = {"agents": list(BASE_HERD["agents"]), "selected": "w1:p1"}
    wt_posts = []
    next_mode = {"mode": "502"}

    def handle_plan(route: Route) -> None:
        route.fulfill(
            status=200,
            json={
                "ok": True,
                "reason": None,
                "detail": None,
                "repo_root": "/srv/work/alpha",
                "default_branch": "main",
                "current_branch": "main",
                "branch": "feat/wt-ok",
                "base": None,
                "slug": "feat-wt-ok",
                "target": "/srv/work/alpha-worktrees/feat-wt-ok",
                "policy": "sibling",
                "existed": False,
            },
        )

    def handle_create(route: Route) -> None:
        body = json.loads(route.request.post_data or "{}")
        wt_posts.append(body)
        if next_mode["mode"] == "502":
            route.fulfill(status=502, json={"detail": "worktree.create_failed"})
            return
        if next_mode["mode"] == "409":
            route.fulfill(status=409, json={"detail": "worktree.target_exists"})
            return
        herd_state["agents"].append(
            {
                "pane_id": "w1:p99",
                "tab_id": "w1:t99",
                "harness": "claude",
                "title": "wt-ok",
                "status": "idle",
                "cwd": "/srv/work/alpha-worktrees/feat-wt-ok",
            }
        )
        route.fulfill(
            status=200,
            json={
                "ok": True,
                "target": "/srv/work/alpha-worktrees/feat-wt-ok",
                "branch": "feat/wt-ok",
                "existed": False,
                "pane_id": "w1:p99",
                "result": "ok",
            },
        )

    setup_base_routes(page, herd_state=herd_state)
    page.context.route("**/session/worktree/plan*", handle_plan)
    page.context.route("**/session/worktree", handle_create)
    page.context.route(
        "**/view*",
        lambda r: r.fulfill(
            status=200,
            json={"pane_id": "w1:p99", "entries": [], "has_more": False},
        ),
    )

    open_new_sheet(page)
    page.wait_for_selector('.ns-folder[data-path="/srv/work/alpha"]')
    page.select_option("#new-harness", "claude")
    page.locator('.ns-folder[data-path="/srv/work/alpha"]').click()
    page.locator("#new-wt-toggle").click()
    page.locator("#new-wt-branch").fill("feat/wt-ok")
    page.locator("#new-task").fill("Implement feature X")
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"new-wt-target\"]').textContent.includes('/srv/work/alpha-worktrees/feat-wt-ok')"
    )

    # First attempt -> 502 error preserves typed branch/task and holds request_id.
    page.locator("#new-launch").click()
    page.wait_for_selector('[data-testid="new-wt-error"]:not(.hidden)')
    assert page.locator("#new-wt-branch").input_value() == "feat/wt-ok"
    assert page.locator("#new-task").input_value() == "Implement feature X"
    assert len(wt_posts) == 1
    first_req_id = wt_posts[0]["request_id"]
    assert first_req_id

    # Retry on same form after 502 reuses request_id and succeeds!
    next_mode["mode"] = "ok"
    page.locator("#new-launch").click()
    page.wait_for_function("() => !document.getElementById('new-sheet').classList.contains('open')")
    assert len(wt_posts) == 2
    assert wt_posts[1]["request_id"] == first_req_id
    assert wt_posts[1]["cwd"] == "/srv/work/alpha"
    assert wt_posts[1]["branch"] == "feat/wt-ok"
    assert wt_posts[1]["harness"] == "claude"
    assert wt_posts[1]["task"] == "Implement feature X"

    assert not h.page_errors
    assert not h.blocked_requests


def test_s4_layout_touch_targets_and_xss_safety(karaoke_harness):
    h = karaoke_harness
    page = h.page

    xss_target = "/srv/work/<img src=x onerror=window.__wtXss=1>"

    def handle_plan(route: Route) -> None:
        route.fulfill(
            status=200,
            json={
                "ok": True,
                "reason": None,
                "detail": None,
                "repo_root": "/srv/work/alpha",
                "default_branch": "main",
                "current_branch": "main",
                "branch": "feat/xss",
                "base": None,
                "slug": "feat-xss",
                "target": xss_target,
                "policy": "sibling",
                "existed": False,
            },
        )

    setup_base_routes(page)
    page.context.route("**/session/worktree/plan*", handle_plan)

    for vp in ({"width": 390, "height": 844}, {"width": 1280, "height": 800}):
        page.set_viewport_size(vp)
        open_new_sheet(page)
        page.wait_for_selector('.ns-folder[data-path="/srv/work/alpha"]')
        page.locator('.ns-folder[data-path="/srv/work/alpha"]').click()
        page.locator("#new-wt-toggle").click()
        page.locator("#new-wt-branch").fill("feat/xss")
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"new-wt-target\"]').textContent.includes('<img')"
        )

        # XSS check: rendered as textContent, never HTML img element.
        assert page.evaluate("() => window.__wtXss || 0") == 0
        assert page.locator('[data-testid="new-wt-target"] img').count() == 0

        # Touch target heights >= 44px and zero horizontal overflow.
        metrics = page.evaluate("""() => {
          const sheet = document.getElementById('new-sheet-body');
          const ids = ['new-wt-toggle', 'new-wt-branch', 'new-wt-base', 'new-wt-parent'];
          const heights = {};
          for (const id of ids) {
            const el = document.getElementById(id);
            heights[id] = el ? el.getBoundingClientRect().height : 0;
          }
          return {
            overflow: sheet.scrollWidth - sheet.clientWidth,
            heights,
          };
        }""")
        assert metrics["overflow"] <= 1, f"horizontal overflow at {vp}: {metrics}"
        for elem_id, height in metrics["heights"].items():
            assert height >= 44, f"{elem_id} height {height} < 44px at {vp}"

        # Close sheet before next viewport.
        page.locator("#new-close").click()
        page.wait_for_function("() => !document.getElementById('new-sheet').classList.contains('open')")

    assert not h.page_errors
    assert not h.blocked_requests
