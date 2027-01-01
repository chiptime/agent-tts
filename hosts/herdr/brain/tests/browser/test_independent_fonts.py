"""P132-55: independent text sizes (chat / terminal / composer) in Ajustes.

The single global --font-scale setting becomes three rows, each cycling
small / normal / large over its own CSS variable:

- S1: a row moves ONLY its zone's computed font-size — chat owns the
  glance / history / reader type scale, the terminal owns the mirror
  (``#mirror-screen`` + scrollback), the composer owns ``#pane-reply-input``.
  Measured with getComputedStyle, never with the variable alone.
- S2: a persisted legacy ``font: "large"`` blob migrates on reload to
  chat large with terminal / composer normal, and the legacy key stays as a
  mirror of ``fonts.chat`` (additive + reversible storage).
- S3: the global ``--font-scale`` is gone from the inline style and from the
  served ``:root``; karaoke/reader keep riding the chat scale.
"""

from __future__ import annotations

import re

from playwright.sync_api import expect

FONT_ROWS = {
    "chat": "#font-btn",
    "terminal": "#font-terminal-btn",
    "composer": "#font-composer-btn",
}

SCALE = {"small": "0.9", "normal": "1", "large": "1.15"}

# Computed font sizes of the three zones (plus history, which rides chat)
# and the three inline variables, in one round trip.
ZONES_JS = """() => {
  const fs = (sel) => getComputedStyle(document.querySelector(sel)).fontSize;
  const v = (name) => document.documentElement.style.getPropertyValue(name);
  return {
    glance: fs('#glance-turns'),
    history: fs('#history-turns'),
    mirror: fs('#mirror-screen'),
    backlog: fs('#screen-backlog-text'),
    reply: fs('#pane-reply-input'),
    vars: {
      chat: v('--font-scale-chat'),
      terminal: v('--font-scale-term'),
      composer: v('--font-scale-composer'),
    },
  };
}"""

RECTS_JS = """(selectors) => Object.fromEntries(
  selectors.map((sel) => {
    const r = document.querySelector(sel).getBoundingClientRect();
    return [sel, { width: r.width, height: r.height }];
  })
)"""


def _open_settings(karaoke_app, viewport=None):
    harness = karaoke_app()
    page = harness.load().page
    if viewport is not None:
        page.set_viewport_size(viewport)
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    return harness, page


def _px(value):
    return float(re.sub(r"[^0-9.]", "", value))


def _row_for(page, zone):
    return page.locator(FONT_ROWS[zone])


def _settings_blob(page):
    return page.evaluate(
        "() => JSON.parse(localStorage.getItem('herdr-brain-settings-v1') || 'null')"
    )


# ---- S1: three rows, independent zones ----


def test_three_rows_present_with_44px_targets_at_390x844(karaoke_app):
    _, page = _open_settings(karaoke_app, {"width": 390, "height": 844})
    rects = page.evaluate(RECTS_JS, list(FONT_ROWS.values()))
    for zone, selector in FONT_ROWS.items():
        expect(page.locator(selector)).to_be_visible()
        assert rects[selector]["height"] >= 44, (zone, rects[selector])
        assert rects[selector]["width"] >= 44, (zone, rects[selector])
    # the three labels are distinct rows (not one button reused)
    texts = [page.locator(sel).text_content() for sel in FONT_ROWS.values()]
    assert len(set(texts)) == 3, texts


def test_each_row_cycles_small_normal_large_and_moves_only_its_zone(karaoke_app):
    _, page = _open_settings(karaoke_app)
    base = page.evaluate(ZONES_JS)
    assert base["vars"] == {"chat": "1", "terminal": "1", "composer": "1"}, base

    # chat -> large: glance + history move, mirror + composer do not
    _row_for(page, "chat").click()
    after_chat = page.evaluate(ZONES_JS)
    assert after_chat["vars"] == {"chat": "1.15", "terminal": "1", "composer": "1"}, after_chat
    assert _px(after_chat["glance"]) > _px(base["glance"])
    assert _px(after_chat["history"]) > _px(base["history"])
    assert after_chat["mirror"] == base["mirror"]
    assert after_chat["backlog"] == base["backlog"]
    assert after_chat["reply"] == base["reply"]

    # terminal -> large: mirror + backlog move, glance + composer do not
    _row_for(page, "terminal").click()
    after_terminal = page.evaluate(ZONES_JS)
    assert after_terminal["vars"] == {"chat": "1.15", "terminal": "1.15", "composer": "1"}, after_terminal
    assert _px(after_terminal["mirror"]) > _px(base["mirror"])
    assert _px(after_terminal["backlog"]) > _px(base["backlog"])
    assert after_terminal["glance"] == after_chat["glance"]
    assert after_terminal["history"] == after_chat["history"]
    assert after_terminal["reply"] == base["reply"]

    # composer -> large: reply moves, the other two zones keep their own size
    _row_for(page, "composer").click()
    after_composer = page.evaluate(ZONES_JS)
    assert after_composer["vars"] == {"chat": "1.15", "terminal": "1.15", "composer": "1.15"}, after_composer
    assert _px(after_composer["reply"]) > _px(base["reply"])
    assert after_composer["glance"] == after_chat["glance"]
    assert after_composer["mirror"] == after_terminal["mirror"]

    # the steps are the documented scale factors, measured on the computed sizes
    for zone, key in (("chat", "glance"), ("terminal", "mirror"), ("composer", "reply")):
        ratio = _px(after_composer[key]) / _px(base[key])
        assert abs(ratio - 1.15) < 0.02, (zone, ratio)

    # back to normal: each row walks large -> small -> normal
    for zone in FONT_ROWS:
        _row_for(page, zone).click()  # small
        small = page.evaluate(ZONES_JS)
        assert small["vars"][zone] == SCALE["small"], (zone, small)
        _row_for(page, zone).click()  # normal
    final = page.evaluate(ZONES_JS)
    assert final["vars"] == {"chat": "1", "terminal": "1", "composer": "1"}, final
    assert final["glance"] == base["glance"]
    assert final["mirror"] == base["mirror"]
    assert final["reply"] == base["reply"]


def test_terminal_does_not_inherit_the_chat_scale(karaoke_app):
    """The pre-P132-55 behaviour: one --font-scale moved the terminal too."""
    _, page = _open_settings(karaoke_app)
    base = page.evaluate(ZONES_JS)
    _row_for(page, "chat").click()
    _row_for(page, "chat").click()  # small
    small = page.evaluate(ZONES_JS)
    assert small["vars"]["chat"] == "0.9"
    assert _px(small["glance"]) < _px(base["glance"])
    assert small["mirror"] == base["mirror"]
    assert small["backlog"] == base["backlog"]


# ---- S1 (verifier round 1): each zone is SCOPED, not merely independent ----
#
# The first implementation re-derived --fs-* on :root (the chat row rescaled
# body, header, the sheets and the call drawer chrome) and put the terminal
# step on .view-screen (shared with the Files panel's code surfaces). The
# chat scale belongs to the turn containers only, the terminal step to the
# mirror + scrollback only, the composer step to its textarea only.

FONT_SIZES_JS = """(selectors) => Object.fromEntries(
  selectors.map((sel) => [sel, getComputedStyle(document.querySelector(sel)).fontSize])
)"""

# Computed font-size of every element OUTSIDE ``scope`` (and outside the
# ``ignore`` boxes), keyed by a structural path (tag#id or tag:nth-of-type
# among same-tag siblings).
OUTSIDE_SIZES_JS = """({ scope, ignore }) => {
  const path = (el) => {
    const parts = [];
    for (let node = el; node && node.nodeType === 1 && node !== document.documentElement; node = node.parentElement) {
      let key = node.tagName.toLowerCase();
      if (node.id) key += '#' + node.id;
      else if (node.parentElement) {
        const same = Array.from(node.parentElement.children).filter((c) => c.tagName === node.tagName);
        if (same.length > 1) key += ':' + (same.indexOf(node) + 1);
      }
      parts.unshift(key);
    }
    return parts.join('>');
  };
  const out = {};
  for (const el of document.querySelectorAll('*')) {
    if (!el.closest(scope) && !el.closest(ignore)) out[path(el)] = getComputedStyle(el).fontSize;
  }
  return out;
}"""

ZONE_SCOPES = {
    "chat": "#conversation, #glance-turns, #history-turns",
    "terminal": "#terminal-panel .view-screen",
    "composer": "#pane-reply-input",
}

# The sheet's status cards render asynchronously once it opens (their own
# fetches), so their structure may change between two snapshots; the sheet
# itself and its preference rows stay in the snapshot.
ASYNC_CARDS = "#quotas-box, #load-box, #themes-box, #crew-box, #push-box, #pairing-box"

CHAT_MUST_NOT_MOVE = (
    "header", "#settings-sheet", "#call-drawer",
    "#files-viewer-content", "#mirror-screen", "#pane-reply-input",
)
TERMINAL_MUST_NOT_MOVE = ("#files-viewer-content", "#files-diff-content")


def _outside(page, zone):
    return page.evaluate(OUTSIDE_SIZES_JS, {"scope": ZONE_SCOPES[zone], "ignore": ASYNC_CARDS})


def _assert_nothing_outside_moved(before, after, zone):
    """Whole-DOM check: no element outside the zone's scope changes size.
    Only paths present in both snapshots are compared, and the snapshot
    must be the page, not a stub."""
    common = before.keys() & after.keys()
    assert len(common) > 100, (zone, len(common))
    moved = {path: (before[path], after[path]) for path in common if before[path] != after[path]}
    assert moved == {}, (zone, moved)


def test_chat_scale_leaves_the_shell_and_the_other_zones_alone(karaoke_app):
    _, page = _open_settings(karaoke_app)
    named = page.evaluate(FONT_SIZES_JS, list(CHAT_MUST_NOT_MOVE))
    outside = _outside(page, "chat")
    base = page.evaluate(ZONES_JS)
    seen = {}
    for step in ("large", "small"):
        _row_for(page, "chat").click()
        assert page.evaluate(FONT_SIZES_JS, list(CHAT_MUST_NOT_MOVE)) == named, step
        _assert_nothing_outside_moved(outside, _outside(page, "chat"), f"chat {step}")
        seen[step] = page.evaluate(ZONES_JS)
    # … while the chat zone itself did move, both ways
    assert _px(seen["large"]["glance"]) > _px(base["glance"])
    assert _px(seen["large"]["history"]) > _px(base["history"])
    assert _px(seen["small"]["glance"]) < _px(base["glance"])
    assert seen["small"]["vars"]["chat"] == "0.9"


def test_terminal_scale_leaves_the_files_panel_alone(karaoke_app):
    """``.view-screen`` is also the Files panel's code surface: only the
    mirror + scrollback inside #terminal-panel ride --font-scale-term."""
    _, page = _open_settings(karaoke_app)
    files = page.evaluate(FONT_SIZES_JS, list(TERMINAL_MUST_NOT_MOVE))
    outside = _outside(page, "terminal")
    base = page.evaluate(ZONES_JS)
    _row_for(page, "terminal").click()  # large
    assert page.evaluate(FONT_SIZES_JS, list(TERMINAL_MUST_NOT_MOVE)) == files
    _assert_nothing_outside_moved(outside, _outside(page, "terminal"), "terminal large")
    after = page.evaluate(ZONES_JS)
    assert _px(after["mirror"]) > _px(base["mirror"])
    assert _px(after["backlog"]) > _px(base["backlog"])
    _row_for(page, "terminal").click()  # small
    _assert_nothing_outside_moved(outside, _outside(page, "terminal"), "terminal small")


def test_each_zone_moves_only_elements_inside_its_scope(karaoke_app):
    _, page = _open_settings(karaoke_app)
    for zone in FONT_ROWS:
        before = _outside(page, zone)
        _row_for(page, zone).click()  # large
        _assert_nothing_outside_moved(before, _outside(page, zone), zone)
        _row_for(page, zone).click()
        _row_for(page, zone).click()  # back to normal


def test_quick_filter_finds_the_three_rows_and_separates_them(karaoke_app):
    _, page = _open_settings(karaoke_app)
    box = page.locator("#settings-filter")
    box.fill("texto")
    for selector in FONT_ROWS.values():
        expect(page.locator(selector)).to_be_visible()
    box.fill("terminal")
    expect(_row_for(page, "terminal")).to_be_visible()
    expect(_row_for(page, "chat")).to_be_hidden()
    box.fill("composer")
    expect(_row_for(page, "composer")).to_be_visible()
    expect(_row_for(page, "chat")).to_be_hidden()
    expect(_row_for(page, "terminal")).to_be_hidden()
    page.locator("#settings-filter-clear").click()
    for selector in FONT_ROWS.values():
        expect(page.locator(selector)).to_be_visible()


def test_every_zone_persists_across_reload(karaoke_app):
    harness = karaoke_app()
    page = harness.load().page
    page.locator("#settings-btn").click()
    _row_for(page, "chat").click()       # large
    _row_for(page, "terminal").click()   # large
    _row_for(page, "terminal").click()   # small
    _row_for(page, "composer").click()   # large
    page.reload(wait_until="load")
    # the sheet's open state is not persisted (same sync as test_settings_ia)
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_have_class("open")
    state = page.evaluate(ZONES_JS)
    assert state["vars"] == {"chat": "1.15", "terminal": "0.9", "composer": "1.15"}, state


# ---- S2: legacy migration ----


def test_legacy_font_large_migrates_to_chat_on_reload(karaoke_app):
    harness = karaoke_app()
    page = harness.load().page
    page.evaluate(
        "() => localStorage.setItem('herdr-brain-settings-v1', JSON.stringify({font: 'large'}))"
    )
    page.reload(wait_until="load")
    page.locator("#settings-btn").click()
    state = page.evaluate(ZONES_JS)
    assert state["vars"] == {"chat": "1.15", "terminal": "1", "composer": "1"}, state
    assert re.search(r"Grande|Large", _row_for(page, "chat").text_content() or "")
    assert re.search(r"Normal", _row_for(page, "terminal").text_content() or "")
    assert re.search(r"Normal", _row_for(page, "composer").text_content() or "")
    # the stored blob is left alone until the operator acts (reversible) …
    assert _settings_blob(page) == {"font": "large"}
    # … and the first write keeps the legacy key as a mirror of fonts.chat
    _row_for(page, "terminal").click()
    blob = _settings_blob(page)
    assert blob["fonts"] == {"chat": "large", "terminal": "large", "composer": "normal"}, blob
    assert blob["font"] == "large", blob


def test_legacy_font_small_migrates_to_chat_small(karaoke_app):
    harness = karaoke_app()
    page = harness.load().page
    page.evaluate(
        "() => localStorage.setItem('herdr-brain-settings-v1', JSON.stringify({font: 'small'}))"
    )
    page.reload(wait_until="load")
    page.locator("#settings-btn").click()
    state = page.evaluate(ZONES_JS)
    assert state["vars"] == {"chat": "0.9", "terminal": "1", "composer": "1"}, state


# ---- S3: the global --font-scale is gone ----


def test_global_font_scale_variable_is_gone_everywhere(karaoke_harness):
    harness = karaoke_harness
    page = harness.page
    page.locator("#settings-btn").click()
    for _ in range(3):
        _row_for(page, "chat").click()
    assert page.evaluate(
        "() => document.documentElement.style.getPropertyValue('--font-scale')"
    ) == ""
    assert page.evaluate(
        "() => getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim()"
    ) == ""
    # and the served stylesheet neither declares nor consumes the legacy name
    # (``--font-scale:`` with the colon cannot match ``--font-scale-chat:``)
    html = harness.static_responses["/"].body()
    assert b"--font-scale:" not in html
    assert b"var(--font-scale)" not in html
