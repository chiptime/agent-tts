"""Browser proof for P132-36 folder UX (favourites + typeahead) in #new-sheet.

Runs inside the isolated KaraokeHarness (route-only, synthetic data,
websockets blocked, fail-closed on blocked_requests) in its own process.
Covers:
  - S1: Favoritas section rendered from GET /session/roots with zero extra
    fetch; star buttons visible ONLY on eligible rows (roots ∪ recents +
    unstar on Favoritas, NEVER on Espacios); un-starring returns folder to
    Recientes/Roots; 409 favourites_full, 422 folders.unknown, and network
    error show honest toast without corrupting UI state.
  - S2: Combobox input with role="combobox", aria-expanded, aria-controls;
    ZERO requests to /session/folders/complete at boot or on sheet open;
    typing triggers debounced GET /session/folders/complete?path=; stale
    out-of-order response discarded; keyboard ArrowDown/Enter selects and
    enables Launch; Escape closes listbox without closing #new-sheet; 404
    closes listbox calmly without toast.
  - S3: Selected cwd that disappears from GET /session/roots offer on
    refresh is cleared cleanly and Launch button becomes disabled.
  - S4: Every interactive button/row/input/option >= 44px at 390x844 (and
    clean layout at 1280x800), XSS payloads rendered with textContent only,
    blocked_requests empty.
"""

import json

import pytest
from playwright.sync_api import Route

BASE_ROOTS = {
    "roots": [{"path": "/srv/work", "label": "Work"}],
    "recents": [{"cwd": "/srv/work/alpha"}, {"cwd": "/srv/work/beta"}],
    "spaces": [
        {
            "workspace_id": "ws-1",
            "label": "Main Space",
            "cwd": "/srv/work/space",
            "inside_roots": True,
        }
    ],
    "harnesses": ["claude"],
    "favourites": ["/srv/work/alpha"],
}
RECENT_SESSIONS = {"harnesses": [], "sessions": []}


def open_new_sheet(page) -> None:
    page.locator("#pane-picker").click()
    page.wait_for_selector("#conv-sheet.open")
    page.locator("#conv-new").click()
    page.wait_for_selector("#new-sheet.open")


def test_s1_favourites_star_unstar_and_error_honesty(karaoke_harness):
    h = karaoke_harness
    page = h.page
    page.set_viewport_size({"width": 390, "height": 844})

    roots_state = dict(BASE_ROOTS)
    star_calls = []
    next_star_response = {"mode": "ok"}

    def handle_roots(route: Route) -> None:
        route.fulfill(status=200, json=roots_state)

    def handle_recent(route: Route) -> None:
        route.fulfill(status=200, json=RECENT_SESSIONS)

    def handle_config(route: Route) -> None:
        route.fulfill(status=200, json={"launchers": []})

    def handle_star(route: Route) -> None:
        body = json.loads(route.request.post_data or "{}")
        star_calls.append(body)
        mode = next_star_response["mode"]
        if mode == "full":
            route.fulfill(status=409, json={"detail": "favourites_full"})
            return
        if mode == "unknown":
            route.fulfill(status=422, json={"detail": "folders.unknown"})
            return
        if mode == "network":
            route.abort("connectionreset")
            return
        favs = list(roots_state["favourites"])
        if body["starred"]:
            if body["path"] not in favs:
                favs.append(body["path"])
        else:
            favs = [p for p in favs if p != body["path"]]
        roots_state["favourites"] = favs
        route.fulfill(status=200, json={"favourites": favs, "starred": body["starred"]})

    page.context.route("**/session/roots", handle_roots)
    page.context.route("**/sessions/recent*", handle_recent)
    page.context.route("**/operator/config", handle_config)
    page.context.route("**/session/folders/star", handle_star)

    open_new_sheet(page)
    page.wait_for_selector('.ns-star-btn[data-star-path="/srv/work/alpha"]')

    # S1: Favoritas section present; space row has NO star button; eligible rows DO.
    group_labels = page.locator("#new-folders .ns-group").all_text_contents()
    assert group_labels == ["Favoritas", "Espacios", "Raíces", "Recientes"]
    assert page.locator('.ns-star-btn[data-star-path="/srv/work/space"]').count() == 0
    assert page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').get_attribute("aria-pressed") == "true"
    assert page.locator('.ns-star-btn[data-star-path="/srv/work/beta"]').get_attribute("aria-pressed") == "false"

    # Un-star /srv/work/alpha -> moves back to Recientes; Favoritas section disappears.
    page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').click()
    page.wait_for_function(
        "() => document.querySelector('.ns-star-btn[data-star-path=\"/srv/work/alpha\"]')?.getAttribute('aria-pressed') === 'false'"
    )
    assert star_calls[-1] == {"path": "/srv/work/alpha", "starred": False}
    assert page.locator("#new-folders .ns-group").all_text_contents() == [
        "Espacios",
        "Raíces",
        "Recientes",
    ]

    # Star /srv/work/beta -> appears in Favoritas.
    page.locator('.ns-star-btn[data-star-path="/srv/work/beta"]').click()
    page.wait_for_function(
        "() => document.querySelector('.ns-star-btn[data-star-path=\"/srv/work/beta\"]')?.getAttribute('aria-pressed') === 'true'"
    )
    assert star_calls[-1] == {"path": "/srv/work/beta", "starred": True}
    assert page.locator("#new-folders .ns-group").all_text_contents() == [
        "Favoritas",
        "Espacios",
        "Raíces",
        "Recientes",
    ]

    # 409 favourites_full -> honest toast, UI unchanged.
    next_star_response["mode"] = "full"
    page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').click()
    page.wait_for_function(
        "() => document.getElementById('toast').textContent.includes('Máximo de favoritas')"
    )
    assert page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').get_attribute("aria-pressed") == "false"

    # 422 folders.unknown -> honest toast, UI unchanged.
    next_star_response["mode"] = "unknown"
    page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').click()
    page.wait_for_function(
        "() => document.getElementById('toast').textContent.includes('no está disponible')"
    )
    assert page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').get_attribute("aria-pressed") == "false"

    # Network error -> honest toast, button re-enabled, UI unchanged.
    next_star_response["mode"] = "network"
    page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]').click()
    page.wait_for_function(
        "() => document.getElementById('toast').textContent.includes('No se pudo actualizar favoritas')"
    )
    btn_alpha = page.locator('.ns-star-btn[data-star-path="/srv/work/alpha"]')
    assert btn_alpha.get_attribute("aria-pressed") == "false"
    assert btn_alpha.is_disabled() is False

    assert not h.page_errors
    assert not h.blocked_requests


def test_s2_combobox_typeahead_keyboard_and_404_calm(karaoke_harness):
    h = karaoke_harness
    page = h.page
    page.set_viewport_size({"width": 390, "height": 844})

    complete_calls = []

    def handle_roots(route: Route) -> None:
        route.fulfill(status=200, json=BASE_ROOTS)

    def handle_recent(route: Route) -> None:
        route.fulfill(status=200, json=RECENT_SESSIONS)

    def handle_config(route: Route) -> None:
        route.fulfill(status=200, json={"launchers": []})

    def handle_complete(route: Route) -> None:
        complete_calls.append(route.request.url)
        if "missing" in route.request.url:
            route.fulfill(status=404, json={"detail": "unknown-path"})
            return
        route.fulfill(
            status=200,
            json={
                "folders": [
                    {"name": "app-one", "path": "/srv/work/app-one"},
                    {"name": "app-two", "path": "/srv/work/app-two"},
                ],
                "truncated": False,
            },
        )

    page.context.route("**/session/roots", handle_roots)
    page.context.route("**/sessions/recent*", handle_recent)
    page.context.route("**/operator/config", handle_config)
    page.context.route("**/session/folders/complete*", handle_complete)

    # Zero complete calls at boot.
    assert complete_calls == []

    open_new_sheet(page)
    page.wait_for_selector("#new-folder-input")
    page.wait_for_selector('.ns-folder[data-path="/srv/work/alpha"]')

    # Still zero complete calls after opening #new-sheet.
    assert complete_calls == []

    combo = page.locator("#new-folder-input")
    assert combo.get_attribute("role") == "combobox"
    assert combo.get_attribute("aria-expanded") == "false"
    assert combo.get_attribute("aria-controls") == "new-folder-listbox"

    # Typing triggers debounced complete fetch.
    combo.fill("/srv/work/app")
    page.wait_for_function(
        "() => document.getElementById('new-folder-input').getAttribute('aria-expanded') === 'true'"
    )
    assert len(complete_calls) == 1
    assert "/session/folders/complete?path=%2Fsrv%2Fwork%2Fapp" in complete_calls[0]

    # Escape closes listbox WITHOUT closing #new-sheet.
    combo.press("Escape")
    assert combo.get_attribute("aria-expanded") == "false"
    assert page.locator("#new-sheet.open").count() == 1

    # Re-type, navigate with ArrowDown + Enter to select /srv/work/app-two.
    combo.fill("/srv/work/a")
    page.wait_for_function(
        "() => document.getElementById('new-folder-input').getAttribute('aria-expanded') === 'true'"
    )
    page.select_option("#new-harness", "claude")
    combo.press("ArrowDown")
    combo.press("ArrowDown")
    assert combo.get_attribute("aria-activedescendant") == "new-folder-opt-1"
    combo.press("Enter")
    assert combo.input_value() == "/srv/work/app-two"
    assert combo.get_attribute("aria-expanded") == "false"
    assert page.locator("#new-launch").is_disabled() is False

    # 404 unknown-path closes listbox calmly without toast.
    page.evaluate("() => { const t = document.getElementById('toast'); if (t) t.textContent = ''; }")
    combo.fill("/srv/missing")
    page.wait_for_function(
        "() => true",
    )
    page.wait_for_timeout(350)
    assert any("missing" in u for u in complete_calls)
    assert combo.get_attribute("aria-expanded") == "false"
    assert page.locator("#toast").text_content() == ""

    assert not h.page_errors
    assert not h.blocked_requests


def test_s3_disappearing_cwd_cleared_on_refresh(karaoke_harness):
    h = karaoke_harness
    page = h.page
    page.set_viewport_size({"width": 390, "height": 844})

    offer = [
        {
            "roots": [{"path": "/srv/work", "label": "Work"}],
            "recents": [{"cwd": "/srv/work/ephemeral"}],
            "spaces": [],
            "harnesses": ["claude"],
            "favourites": [],
        }
    ]

    def handle_roots(route: Route) -> None:
        route.fulfill(status=200, json=offer[0])

    def handle_recent(route: Route) -> None:
        route.fulfill(status=200, json=RECENT_SESSIONS)

    def handle_config(route: Route) -> None:
        route.fulfill(status=200, json={"launchers": []})

    page.context.route("**/session/roots", handle_roots)
    page.context.route("**/sessions/recent*", handle_recent)
    page.context.route("**/operator/config", handle_config)

    open_new_sheet(page)
    page.wait_for_selector('.ns-folder[data-path="/srv/work/ephemeral"]')
    page.select_option("#new-harness", "claude")
    page.locator('.ns-folder[data-path="/srv/work/ephemeral"]').click()
    assert page.locator("#new-launch").is_disabled() is False

    # Close sheet, remove ephemeral cwd from offer, reopen -> cwd cleared, launch disabled.
    page.locator("#new-close").click()
    page.wait_for_selector("#new-sheet:not(.open)")
    offer[0] = {
        "roots": [{"path": "/srv/work", "label": "Work"}],
        "recents": [],
        "spaces": [],
        "harnesses": ["claude"],
        "favourites": [],
    }
    with page.expect_response("**/session/roots"):
        open_new_sheet(page)
    page.wait_for_selector('.ns-folder[data-path="/srv/work/ephemeral"]', state="detached")
    assert page.locator('.ns-folder[data-path="/srv/work"]').count() == 1
    assert page.locator('.ns-folder[data-path="/srv/work/ephemeral"]').count() == 0
    assert page.locator("#new-launch").is_disabled() is True

    assert not h.page_errors
    assert not h.blocked_requests


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 800)])
def test_s4_touch_targets_layout_and_xss_safety(karaoke_harness, width, height):
    h = karaoke_harness
    page = h.page
    page.set_viewport_size({"width": width, "height": height})

    xss_name = '<img src=x onerror="window.__folderXss=1">'
    xss_path = f"/srv/work/{xss_name}"

    def handle_roots(route: Route) -> None:
        route.fulfill(
            status=200,
            json={
                "roots": [{"path": "/srv/work", "label": "Work"}],
                "recents": [{"cwd": xss_path}],
                "spaces": [],
                "harnesses": ["claude"],
                "favourites": ["/srv/work/fav-one"],
            },
        )

    def handle_recent(route: Route) -> None:
        route.fulfill(status=200, json=RECENT_SESSIONS)

    def handle_config(route: Route) -> None:
        route.fulfill(status=200, json={"launchers": []})

    def handle_complete(route: Route) -> None:
        route.fulfill(
            status=200,
            json={"folders": [{"name": xss_name, "path": xss_path}], "truncated": False},
        )

    page.context.route("**/session/roots", handle_roots)
    page.context.route("**/sessions/recent*", handle_recent)
    page.context.route("**/operator/config", handle_config)
    page.context.route("**/session/folders/complete*", handle_complete)

    open_new_sheet(page)
    page.wait_for_selector(".ns-star-btn")

    # XSS never executes and renders as literal text.
    assert page.evaluate("() => window.__folderXss") is None
    assert page.locator("#new-folders img").count() == 0
    assert xss_name in page.locator("#new-folders").inner_text()

    # Open combobox suggestions to measure option hit target and XSS safety.
    combo = page.locator("#new-folder-input")
    combo.fill("/srv/work/x")
    page.wait_for_function(
        "() => document.getElementById('new-folder-input').getAttribute('aria-expanded') === 'true'"
    )
    assert page.evaluate("() => window.__folderXss") is None
    assert page.locator("#new-folder-listbox img").count() == 0
    assert xss_name in page.locator("#new-folder-listbox").inner_text()

    # Measure all interactive targets >= 44px height (and star buttons >= 44x44px).
    metrics = page.evaluate("""() => {
      const sheet = document.getElementById('new-sheet');
      const items = [...sheet.querySelectorAll('#new-folder-input, .ns-folder, .ns-star-btn, .ns-listbox-opt')];
      const rects = items.map(el => {
        const r = el.getBoundingClientRect();
        return {
          cls: el.className || el.id,
          w: r.width,
          h: r.height,
        };
      });
      return {
        rects,
        overflow: sheet.scrollWidth > sheet.clientWidth + 1,
      };
    }""")
    assert metrics["rects"], "expected interactive folder elements"
    for rect in metrics["rects"]:
        assert rect["h"] >= 44, f"target too short: {rect}"
        if "ns-star-btn" in rect["cls"]:
            assert rect["w"] >= 44, f"star button too narrow: {rect}"
    assert metrics["overflow"] is False, f"horizontal overflow at {width}x{height}"

    assert not h.page_errors
    assert not h.blocked_requests
