"""P132-27 — split diff (>= 1280px) behind a per-device layout toggle (S1..S4).

Real Chromium geometry (boundingClientRect):

- S1: at 1280x720 with the split preference on, #files-diff-content holds
  two-half rows (div.diff-pair > .diff-half-old + .diff-half-new) whose
  halves share top and height, sit left/right of one continuous 1px center
  divider, with the del/add pair aligned and the shorter side padded by an
  empty cell; hunk and header rows span the full width; no overflow.
- S2: at 390x844 (and 1279px) #files-diff-split-toggle is display:none and
  the diff is one unified block; crossing 1280px re-renders.
- S3: the preference lives in localStorage, restores after a reload at
  >= 1280px, and the toggle itself issues zero requests (blocked_requests
  empty).
- S4: a new-file (add-only) and a deleted-file diff stay unified even with
  split active.

The harness's respond() map cannot hold several /workspace/changes payloads,
so this suite reuses test_diff_render's query-aware route and helpers.
Run in its own process, never mixed with the unit/API suite.
"""

from tests.browser.test_diff_render import (
    changes_payload,
    open_changes,
    per_file_answers,
    tap_file,
)

VIEWPORT_PHONE = {"width": 390, "height": 844}
VIEWPORT_EDGE = {"width": 1279, "height": 800}
VIEWPORT_WIDE = {"width": 1280, "height": 720}

SPLIT_KEY = "herdr_brain_diff_split"
SPLIT_PREF_ON = f"try {{ localStorage.setItem('{SPLIT_KEY}', '1'); }} catch (_) {{}}"


# ---- fixtures -------------------------------------------------------------

# del/add pair with a LONG removed line (it wraps at 1280px while the added
# line does not), plus a lone deletion (padded) and context rows.
PY_SPLIT = "\n".join([
    "diff --git a/src/app.py b/src/app.py",
    "index 1111111..2222222 100644",
    "--- a/src/app.py",
    "+++ b/src/app.py",
    "@@ -10,6 +10,5 @@ def one():",
    " def one(self, count=42):  # greeting",
    "-old = 'alpha' + \"" + "x" * 320 + "\"",
    "+new = 'alpha' + str(7)",
    "-removed second",
    " tail ctx",
])

NEW_FILE_PY = "\n".join([
    "diff --git a/src/fresh.py b/src/fresh.py",
    "new file mode 100644",
    "index 0000000..3333333",
    "--- /dev/null",
    "+++ b/src/fresh.py",
    "@@ -0,0 +1,3 @@",
    "+def fresh():",
    "+    return 'new'  # brand new",
    "+",
])

DELETED_PY = "\n".join([
    "diff --git a/src/gone.py b/src/gone.py",
    "deleted file mode 100644",
    "--- a/src/gone.py",
    "+++ /dev/null",
    "@@ -1,2 +0,0 @@",
    "-def gone():",
    "-    return 1",
])


# ---- probes ---------------------------------------------------------------

SPLIT_JS = """() => {
  const content = document.getElementById('files-diff-content');
  const rect = (el) => { const b = el.getBoundingClientRect();
    return {x: b.left, y: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; };
  const pairs = [...content.querySelectorAll('.diff-pair')].map((p) => {
    const old = p.querySelector('.diff-half-old');
    const neu = p.querySelector('.diff-half-new');
    const code = old.querySelector('.diff-code');
    return {
      pair: rect(p), old: rect(old), neu: rect(neu),
      oldText: old.textContent, newText: neu.textContent,
      oldEmpty: old.classList.contains('diff-half-empty'),
      newEmpty: neu.classList.contains('diff-half-empty'),
      oldCode: code ? rect(code) : null,
      lineHeight: code ? parseFloat(getComputedStyle(code).lineHeight) : null,
      border: getComputedStyle(neu).borderLeftWidth + ' ' + getComputedStyle(neu).borderLeftStyle
              + ' ' + getComputedStyle(neu).borderLeftColor,
      display: getComputedStyle(p).display,
      columns: getComputedStyle(p).gridTemplateColumns,
      oldData: old.getAttribute('data-old'), newData: neu.getAttribute('data-new'),
      oldGutter: old.querySelector('.diff-gutter').textContent,
      newGutter: neu.querySelector('.diff-gutter').textContent,
      oldSign: old.querySelector('.diff-sign').textContent,
      newSign: neu.querySelector('.diff-sign').textContent,
    };
  });
  const toggle = document.getElementById('files-diff-split-toggle');
  const tb = toggle.getBoundingClientRect();
  return {
    split: content.classList.contains('diff-split'),
    pairs,
    hunks: [...content.querySelectorAll('.diff-line-hunk')].map(rect),
    headers: [...content.querySelectorAll('.diff-line-header')].map(rect),
    rows: content.querySelectorAll('.diff-row').length,
    rowClasses: [...content.querySelectorAll('.diff-row')].map((r) => r.className),
    sw: content.scrollWidth, cw: content.clientWidth, box: rect(content),
    toggle: {
      display: getComputedStyle(toggle).display, w: tb.width, h: tb.height,
      pressed: toggle.getAttribute('aria-pressed'), title: toggle.title,
      aria: toggle.getAttribute('aria-label'), type: toggle.type,
      visible: toggle.getClientRects().length > 0,
      active: toggle.classList.contains('active'),
    },
  };
}"""

def wait_pairs(page, n):
    page.wait_for_function(
        "n => document.querySelectorAll('#files-diff-content .diff-pair').length === n", arg=n
    )


# ---- S1: two halves, center divider, aligned del/add pairs at >= 1280px ----


def test_s1_split_at_1280x720_two_halves_divider_and_aligned_pairs(karaoke_app):
    h = karaoke_app()
    page, diff_urls = open_changes(
        h, per_file_answers(aggregate=changes_payload(PY_SPLIT)), viewport=VIEWPORT_WIDE
    )

    # Default: unified, and the toggle is a >= 44px type=button, off, labelled.
    g0 = page.evaluate(SPLIT_JS)
    assert g0["toggle"]["visible"] and g0["toggle"]["display"] != "none", g0["toggle"]
    assert g0["toggle"]["w"] >= 44 and g0["toggle"]["h"] >= 44, g0["toggle"]
    assert g0["toggle"]["type"] == "button"
    assert g0["toggle"]["pressed"] == "false"
    assert g0["toggle"]["active"] is False
    assert g0["toggle"]["title"] == "Alternar diff en dos columnas"
    assert g0["toggle"]["aria"] == "Diff en dos columnas"
    assert g0["split"] is False and g0["pairs"] == [] and g0["rows"] > 0
    assert len(diff_urls) == 1

    page.locator("#files-diff-split-toggle").click()
    wait_pairs(page, 4)
    g = page.evaluate(SPLIT_JS)
    # The toggle re-renders the painted diff locally: zero new requests.
    assert len(diff_urls) == 1
    assert g["toggle"]["pressed"] == "true" and g["toggle"]["active"] is True
    assert g["split"] is True and g["rows"] == 0
    assert g["hunks"] and g["headers"]

    # Every pair: two halves on ONE row (same top and height), equal
    # width, old left of new, and the new half carries the divider.
    for p in g["pairs"]:
        assert p["display"] == "grid" and len(p["columns"].split()) == 2, p
        assert abs(p["old"]["y"] - p["neu"]["y"]) <= 1, p
        assert abs(p["old"]["h"] - p["neu"]["h"]) <= 1, p
        assert abs(p["old"]["w"] - p["neu"]["w"]) <= 1, p
        assert abs(p["old"]["r"] - p["neu"]["x"]) <= 1, p
        assert p["border"].startswith("1px solid") and "transparent" not in p["border"], p
        assert not p["border"].endswith(", 0)"), p  # a fully transparent rgba is no divider
        # The divider sits at the center of the row.
        assert abs(p["neu"]["x"] - (p["pair"]["x"] + p["pair"]["w"] / 2)) <= 1.5, p
    # One continuous center divider: every new half starts at the same x.
    assert len({round(p["neu"]["x"], 1) for p in g["pairs"]}) == 1, [p["neu"]["x"] for p in g["pairs"]]

    # The del/add pair is side by side: old (del, old gutter) | new (add, new gutter).
    pair = next(p for p in g["pairs"] if "old = 'alpha'" in p["oldText"])
    assert "new = 'alpha' + str(7)" in pair["newText"], pair
    assert pair["oldData"] == "11" and pair["newData"] == "11"
    assert pair["oldGutter"] == "11" and pair["newGutter"] == "11"
    assert pair["oldSign"] == "-" and pair["newSign"] == "+"
    # The long removed line wrapped inside its half while the pair still
    # shares one row height.
    assert pair["oldCode"]["h"] > 1.5 * pair["lineHeight"], pair["oldCode"]
    assert pair["oldCode"]["r"] <= pair["neu"]["x"], pair["oldCode"]
    # A lone deletion is padded by an EMPTY cell on the new side.
    lone = next(p for p in g["pairs"] if "removed second" in p["oldText"])
    assert lone["newEmpty"] is True and lone["newText"] == "" and lone["newSign"] == ""
    assert abs(lone["old"]["h"] - lone["neu"]["h"]) <= 1
    # Context rows show on both sides with their own gutters (10|10, 13|12).
    ctx = [p for p in g["pairs"] if "count=42" in p["oldText"]]
    assert len(ctx) == 1 and ctx[0]["oldGutter"] == "10" and ctx[0]["newGutter"] == "10"
    assert ctx[0]["oldText"] == ctx[0]["newText"]
    tail = next(p for p in g["pairs"] if "tail ctx" in p["oldText"])
    assert tail["oldGutter"] == "13" and tail["newGutter"] == "12"

    # Hunk and header rows span the full width (no halves).
    assert len(g["hunks"]) == 1 and len(g["headers"]) == 4
    pair_w = g["pairs"][0]["pair"]["w"]
    for full in g["hunks"] + g["headers"]:
        assert abs(full["w"] - pair_w) <= 1, (full, pair_w)
    # No horizontal overflow inside the panel.
    assert g["sw"] <= g["cw"], (g["sw"], g["cw"])


# ---- S2: phone (and < 1280px) is strictly unified, toggle absent ------------


def test_s2_phone_and_sub_1280_stay_unified_with_the_toggle_hidden(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h, per_file_answers(aggregate=changes_payload(PY_SPLIT)),
        viewport=VIEWPORT_PHONE, init_script=SPLIT_PREF_ON,
    )
    for vp in (VIEWPORT_PHONE, VIEWPORT_EDGE):
        page.set_viewport_size(vp)
        page.wait_for_function(
            """() => document.querySelectorAll('#files-diff-content .diff-pair').length === 0
                && document.querySelectorAll('#files-diff-content .diff-row').length > 0"""
        )
        g = page.evaluate(SPLIT_JS)
        assert g["toggle"]["display"] == "none" and g["toggle"]["visible"] is False, (vp, g["toggle"])
        assert g["split"] is False and g["pairs"] == [] and g["rows"] > 0, vp
        assert g["sw"] <= g["cw"], vp
        assert g["box"]["x"] >= -0.5 and g["box"]["r"] <= vp["width"] + 0.5, (vp, g["box"])
        assert page.locator("#files-diff-split-toggle").is_visible() is False

    # Crossing the threshold re-renders: wide splits, narrow unifies again.
    page.set_viewport_size(VIEWPORT_WIDE)
    wait_pairs(page, 4)
    assert page.locator("#files-diff-split-toggle").is_visible()
    page.set_viewport_size(VIEWPORT_PHONE)
    page.wait_for_function(
        """() => document.querySelectorAll('#files-diff-content .diff-pair').length === 0
            && document.querySelectorAll('#files-diff-content .diff-row').length > 0"""
    )
    assert page.locator("#files-diff-split-toggle").is_visible() is False
    assert h.blocked_requests == []


# ---- S3: localStorage preference survives a reload, zero new requests ------


def test_s3_preference_persists_over_reload_without_new_requests(karaoke_app):
    h = karaoke_app()
    handler = per_file_answers(aggregate=changes_payload(PY_SPLIT))
    page, diff_urls = open_changes(h, handler, viewport=VIEWPORT_WIDE)
    get_pref = f"() => localStorage.getItem('{SPLIT_KEY}')"
    assert page.evaluate(get_pref) is None
    assert page.evaluate(SPLIT_JS)["toggle"]["pressed"] == "false"

    page.locator("#files-diff-split-toggle").click()
    wait_pairs(page, 4)
    assert page.evaluate(get_pref) == "1"
    assert len(diff_urls) == 1, "the toggle is local: no request"
    assert h.blocked_requests == []

    # Reload at >= 1280px: the preference is restored on boot and the
    # next diff paints split — with empty blocked_requests.
    page = h.load().page
    assert page.evaluate(get_pref) == "1"
    assert page.evaluate(SPLIT_JS)["toggle"]["pressed"] == "true"
    page.locator("#tab-files").click()
    page.locator("#files-changes").click()
    wait_pairs(page, 4)
    assert page.evaluate(SPLIT_JS)["split"] is True
    assert h.blocked_requests == []
    assert h.page_errors == []

    # Turning it off persists too.
    page.locator("#files-diff-split-toggle").click()
    page.wait_for_function(
        """() => document.querySelectorAll('#files-diff-content .diff-pair').length === 0
            && document.querySelectorAll('#files-diff-content .diff-row').length > 0"""
    )
    assert page.evaluate(get_pref) == "0"
    page = h.load().page
    assert page.evaluate(SPLIT_JS)["toggle"]["pressed"] == "false"


# ---- S4: one-sided diffs stay unified even with split active ---------------


def test_s4_new_and_deleted_files_stay_unified_even_with_split_on(karaoke_app):
    h = karaoke_app()
    # The aggregate lists both one-sided files; the first chip (the new
    # file) is what the aggregate paints.
    handler = per_file_answers(
        aggregate=changes_payload(NEW_FILE_PY + "\n" + DELETED_PY),
        **{"src/gone.py": changes_payload(DELETED_PY, path="src/gone.py")},
    )
    page, _ = open_changes(h, handler, viewport=VIEWPORT_WIDE, init_script=SPLIT_PREF_ON)
    g = page.evaluate(SPLIT_JS)
    assert g["toggle"]["pressed"] == "true", "the preference is on"
    assert g["split"] is False and g["pairs"] == [], "an add-only file never splits"
    assert g["rows"] == 3 and all("diff-line-add" in c for c in g["rowClasses"])
    assert g["sw"] <= g["cw"]

    # A deleted file (del-only) is one-sided too.
    tap_file(page, "src/gone.py")
    page.wait_for_function(
        """() => document.getElementById('files-diff-title').textContent === 'src/gone.py'
            && document.querySelectorAll('#files-diff-content .diff-row').length === 2"""
    )
    g2 = page.evaluate(SPLIT_JS)
    assert g2["split"] is False and g2["pairs"] == []
    assert all("diff-line-del" in c for c in g2["rowClasses"])


