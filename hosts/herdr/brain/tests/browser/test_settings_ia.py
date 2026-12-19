"""Ajustes sheet IA (P132-54): collapsible sections + quick filter + wide layout.

S1: the client-side filter hides non-matching rows, auto-expands the
sections holding matches, shows the honest localized empty state at zero
matches, and clearing restores every row AND the prior collapse state.
S2: a section header is an accessible `<button aria-expanded>` whose
toggle persists per device (localStorage) across a reload.
S3: opening #settings-sheet fires EXACTLY the pre-existing on-open seam
(push/quotas/load/themes — app.js:591-598) and nothing new; the
fail-closed `blocked_requests` guard stays empty (asserted by the
`karaoke_app` fixture teardown).
S4: at 1280×720 the sections render in TWO columns (boundingClientRect
evidence); at 768×900 and 390×844 they stay single-column with the
interactive controls (filter input, section buttons) at ≥44px.

All data is the harness's synthetic defaults: zero extra route mocks, so
this suite also proves the sheet still boots and opens on the bare
install shape.
"""

from __future__ import annotations

from collections import Counter

from playwright.sync_api import expect

TITLES = {
    "identity": 'button.s-section-title[data-settings-section="identity"]',
    "prefs": 'button.s-section-title[data-settings-section="prefs"]',
    "system": 'button.s-section-title[data-settings-section="system"]',
}

SEAM_PATHS = {"/push/key", "/quotas", "/load", "/themes"}


def _open_settings(karaoke_app, viewport=None):
    harness = karaoke_app()
    page = harness.load().page
    if viewport is not None:
        page.set_viewport_size(viewport)
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    return harness, page


# ---- S1: the quick filter ----


def test_filter_hides_non_matching_rows_and_auto_expands(karaoke_app):
    _, page = _open_settings(karaoke_app)
    prefs_title = page.locator(TITLES["prefs"])
    identity_title = page.locator(TITLES["identity"])

    page.fill("#settings-filter", "tema")
    expect(page.locator("#mute-btn")).to_be_hidden()          # non-matching row hides
    expect(page.locator("#theme-btn")).to_be_visible()        # matching row stays
    expect(identity_title).to_be_hidden()                     # matchless section hides
    expect(page.locator("#pairing-box")).to_be_hidden()
    expect(prefs_title).to_be_visible()
    expect(prefs_title).to_have_attribute("aria-expanded", "true")  # auto-expanded
    expect(page.locator("#settings-section-prefs")).to_be_visible()
    expect(page.locator("#settings-empty")).to_be_hidden()
    expect(page.locator("#settings-filter-clear")).to_be_visible()


def test_filter_matches_diacritic_folded_and_keyword_text(karaoke_app):
    _, page = _open_settings(karaoke_app)
    # «Tamaño» folds like "tamano": the query carries no diacritics.
    page.fill("#settings-filter", "tamano texto")
    expect(page.locator("#font-btn")).to_be_visible()
    expect(page.locator("#mute-btn")).to_be_hidden()
    # "apariencia colores" only exists in data-settings-keywords on the
    # theme row — not in any visible text.
    page.fill("#settings-filter", "colores")
    expect(page.locator("#theme-btn")).to_be_visible()


def test_zero_matches_shows_the_localized_empty_state(karaoke_app):
    _, page = _open_settings(karaoke_app)
    page.fill("#settings-filter", "zzzz")
    empty = page.locator("#settings-empty")
    expect(empty).to_be_visible()
    assert empty.text_content().strip() == "Sin resultados"
    expect(page.locator("#mute-btn")).to_be_hidden()
    expect(page.locator(TITLES["identity"])).to_be_hidden()
    expect(page.locator(TITLES["prefs"])).to_be_hidden()
    expect(page.locator(TITLES["system"])).to_be_hidden()
    expect(page.locator("#settings-filter-clear")).to_be_visible()


def test_clearing_restores_rows_and_prior_collapse_state(karaoke_app):
    _, page = _open_settings(karaoke_app)
    prefs_title = page.locator(TITLES["prefs"])
    prefs_title.click()  # prior state: prefs COLLAPSED
    expect(page.locator("#settings-section-prefs")).to_be_hidden()

    page.fill("#settings-filter", "tema")
    expect(page.locator("#settings-section-prefs")).to_be_visible()  # auto-expanded
    page.locator("#settings-filter-clear").click()
    # prefs returns to its PRIOR collapsed state, so its rows are inside
    # a hidden body again — the filter-level restore is proven by the
    # row's own hidden attribute being gone and identity being visible.
    expect(page.locator("#settings-section-prefs")).to_be_hidden()
    assert page.evaluate("() => document.getElementById('mute-btn').hidden") is False
    expect(page.locator("#pairing-box")).to_be_visible()      # rows come back
    expect(page.locator(TITLES["identity"])).to_be_visible()
    expect(prefs_title).to_have_attribute("aria-expanded", "false")  # prior state
    expect(page.locator("#settings-section-prefs")).to_be_hidden()
    expect(page.locator("#settings-empty")).to_be_hidden()
    expect(page.locator("#settings-filter-clear")).to_be_hidden()
    assert page.locator("#settings-filter").input_value() == ""


# ---- S2: accessible collapse + per-device persistence ----


def test_section_header_toggle_updates_aria_and_persists_across_reload(karaoke_app):
    harness, page = _open_settings(karaoke_app)
    prefs_title = page.locator(TITLES["prefs"])

    expect(prefs_title).to_have_attribute("aria-expanded", "true")
    prefs_title.click()
    expect(prefs_title).to_have_attribute("aria-expanded", "false")
    expect(page.locator("#settings-section-prefs")).to_be_hidden()
    stored = page.evaluate(
        "() => localStorage.getItem('herdr-brain-settings-sections-v1')"
    )
    assert "prefs" in stored, stored

    page.reload(wait_until="load")
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator(TITLES["prefs"])).to_have_attribute("aria-expanded", "false")
    expect(page.locator("#settings-section-prefs")).to_be_hidden()
    # The other sections stayed expanded.
    expect(page.locator(TITLES["identity"])).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#pairing-box")).to_be_visible()
    assert harness.blocked_requests == harness.expected_blocks


# ---- S3: the on-open request seam is unchanged ----

# Endpoints the UNCHANGED app already polls in the background; the open
# window may overlap a beat. Anything outside SEAM_PATHS ∪ POLLS fired
# while opening is a NEW fetch this milestone must never add.
POLL_PATHS = {
    "/herd", "/view", "/conversation", "/approval/current", "/devices",
    "/hook/permissions", "/build", "/operator/config", "/call/context",
    "/calls", "/call-history", "/call-history/rendered", "/push/key",
}


def test_opening_settings_fires_exactly_the_existing_seam(karaoke_app):
    harness = karaoke_app()
    page = harness.load().page

    def api_paths():
        return [
            req.url.split("?")[0].split(harness.origin)[-1]
            for req in harness.requests
            if not req.url.endswith((".js", ".html", ".webmanifest", ".svg", ".png"))
            and req.url.startswith(harness.origin)
        ]

    before = Counter(api_paths())
    # the open-seam-only cards have NOT been fetched at boot
    assert before["/quotas"] == 0 and before["/load"] == 0 and before["/themes"] == 0

    page.locator("#settings-btn").click()
    expect(page.locator("#themes-box .themes-list")).to_be_visible()  # seam settled
    page.wait_for_timeout(200)
    opened = Counter(api_paths()) - before
    # every seam endpoint fired on open (push/key again: boot + seam)
    for path in SEAM_PATHS:
        assert opened[path] >= 1, f"{path} did not fire on open"
    # and NOTHING outside the seam + the known background polls
    assert set(opened) - (SEAM_PATHS | POLL_PATHS) == set(), set(opened)

    page.locator("#settings-close").click()
    page.wait_for_timeout(200)
    closed = Counter(api_paths()) - before - opened
    assert set(closed) - POLL_PATHS == set(), set(closed)
    assert harness.blocked_requests == harness.expected_blocks


def test_boot_fires_no_seam_fetch_and_the_sheet_stays_client_side(karaoke_app):
    """S3's other half: BEFORE any open, the boot never fires
    /quotas + /load + /themes (they are open-seam-only), and typing in
    the filter afterwards adds zero requests of any kind."""
    harness = karaoke_app()
    page = harness.load().page
    counts = Counter(
        req.url.split("?")[0].split(harness.origin)[-1]
        for req in harness.requests
        if not req.url.endswith((".js", ".html", ".webmanifest", ".svg", ".png"))
        and req.url.startswith(harness.origin)
    )
    assert counts["/quotas"] == 0
    assert counts["/load"] == 0
    assert counts["/themes"] == 0

    page.set_viewport_size({"width": 1280, "height": 720})
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    expect(page.locator("#themes-box .themes-list")).to_be_visible()  # seam settled
    page.fill("#settings-filter", "tema")
    expect(page.locator("#theme-btn")).to_be_visible()
    page.fill("#settings-filter", "zzzz")
    expect(page.locator("#settings-empty")).to_be_visible()
    page.fill("#settings-filter", "")
    expect(page.locator("#mute-btn")).to_be_visible()
    after_filter = Counter(
        req.url.split("?")[0].split(harness.origin)[-1]
        for req in harness.requests
        if not req.url.endswith((".js", ".html", ".webmanifest", ".svg", ".png"))
        and req.url.startswith(harness.origin)
    )
    # typing/clearing the filter fired NOTHING beyond the open seam itself
    # (the background polls keep beating; POLL_PATHS is their whitelist)
    assert set(after_filter) - (set(counts) | SEAM_PATHS | POLL_PATHS) == set()
    assert harness.blocked_requests == harness.expected_blocks


# ---- S4: layout at the three viewports ----

RECTS_JS = """
(keys) => {
  const out = {};
  for (const key of keys) {
    const el = document.querySelector(key);
    const box = el.getBoundingClientRect();
    out[key] = { top: box.top, left: box.left, right: box.right,
                 bottom: box.bottom, width: box.width, height: box.height };
  }
  return out;
}
"""


def test_two_columns_at_1280x720(karaoke_app):
    _, page = _open_settings(karaoke_app, {"width": 1280, "height": 720})
    rects = page.evaluate(
        RECTS_JS,
        [TITLES["identity"], TITLES["prefs"], TITLES["system"],
         "#settings-section-identity", "#settings-section-prefs",
         "#settings-section-system", "#settings-filter"],
    )
    ident, prefs, system = rects[TITLES["identity"]], rects[TITLES["prefs"]], rects[TITLES["system"]]
    # prefs sits in the RIGHT column: its left edge is past identity's.
    assert prefs["left"] > ident["right"] - 1, rects
    # both columns start at the same top (a real 2-column grid, not a stack)
    assert abs(prefs["top"] - ident["top"]) < 4, rects
    # identity and system STACK in the left column
    assert rects["#settings-section-system"]["top"] >= rects["#settings-section-identity"]["bottom"] - 1
    # the filter spans both columns
    assert rects["#settings-filter"]["width"] > ident["width"] + prefs["width"] - 20, rects
    for key in (TITLES["identity"], TITLES["prefs"], TITLES["system"]):
        assert rects[key]["width"] > 300, rects  # each column is substantial


def test_single_column_and_44px_targets_below_1280(karaoke_app):
    for viewport in ({"width": 768, "height": 900}, {"width": 390, "height": 844}):
        _, page = _open_settings(karaoke_app, viewport)
        rects = page.evaluate(
            RECTS_JS,
            [TITLES["identity"], TITLES["prefs"], TITLES["system"],
             "#settings-section-identity", "#settings-filter"],
        )
        ident, prefs = rects[TITLES["identity"]], rects[TITLES["prefs"]]
        # single column: identical left edges, prefs stacked BELOW identity
        assert abs(prefs["left"] - ident["left"]) < 1, (viewport, rects)
        assert prefs["top"] > rects["#settings-section-identity"]["bottom"], (viewport, rects)
        assert rects["#settings-filter"]["width"] > ident["width"] - 4, (viewport, rects)
        # ≥44px interactive targets (S4)
        assert rects["#settings-filter"]["height"] >= 44, (viewport, rects)
        for key in (TITLES["identity"], TITLES["prefs"], TITLES["system"]):
            assert rects[key]["height"] >= 44, (viewport, key, rects)
        page.locator("#settings-close").click()
