"""P132-27 + P132-28 — split diff (>= 1280px) + vanilla syntax highlighting (S1..S7).

Real Chromium geometry (boundingClientRect) for the side-by-side layout
and the DOM-safety proof for the syntax tokens:

- S1 (P132-27): at 1280x720 with the split preference on, #files-diff-content
  holds two-half rows (div.diff-pair > .diff-half-old + .diff-half-new) whose
  halves share top and height, sit left/right of one continuous 1px center
  divider, with the del/add pair aligned and the shorter side padded by an
  empty cell; hunk and header rows span the full width; no overflow.
- S2 (P132-27): at 390x844 (and 1279px) #files-diff-split-toggle is
  display:none and the diff is one unified block; crossing 1280px re-renders.
- S3 (P132-27): the preference lives in localStorage, restores after a
  reload at >= 1280px, and the toggle itself issues zero requests
  (blocked_requests empty).
- S4 (P132-27): a new-file (add-only) and a deleted-file diff stay unified
  even with split active.
- S5 (P132-28): code cells are painted by reusing FilesExplorer.highlightLine
  through textContent-only token spans: `<script>alert(1)</script>` and
  `<img src=x onerror=1>` create ZERO HTML elements, in both layouts.
- S6 (P132-28): more than 2000 rendered rows fall back to plain text.
- S7 (P132-28): TypeScript and Python diffs show >= 2 distinct token colours,
  and a re-render after the "poll" refresh (re-tap «⎇ Cambios», per-file tap,
  layout toggle) does not lose them.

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
# Counts alert() calls: a diff line carrying <script>alert(1)</script> must
# never run, so the counter has to stay at 0.
ALERT_PROBE = "window.__alerts = 0; window.alert = () => { window.__alerts += 1; };"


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

TS_DIFF = "\n".join([
    "diff --git a/src/ui.ts b/src/ui.ts",
    "index 8888888..9999999 100644",
    "--- a/src/ui.ts",
    "+++ b/src/ui.ts",
    "@@ -1,3 +1,3 @@",
    " export const limit = 10; // max",
    "-const label = 'old';",
    "+const label = \"new\" + String(3);",
    " export function run() {}",
])

PY_SYNTAX = "\n".join([
    "diff --git a/src/syntax.py b/src/syntax.py",
    "--- a/src/syntax.py",
    "+++ b/src/syntax.py",
    "@@ -1,3 +1,3 @@",
    " import os  # stdlib",
    "-def old(name): return \"a\"",
    "+def new(name, n=3): return f\"{name}{n}\"  # built",
    "+class Thing:",
])

# The dossier's hostile payloads, plus an iframe/srcdoc variant. Every line
# must survive as TEXT inside .diff-code and never become an element.
XSS_LINES = [
    'html = "<script>alert(1)</script>"',
    "html = \"<img src=x onerror=1>\" + '<script>window.__pwned=1</script>'",
    "tag = '<iframe srcdoc=\"<script>window.__pwned=2</script>\"></iframe>' & \"'\"",
]
XSS_PY = "\n".join([
    "diff --git a/src/hostile.py b/src/hostile.py",
    "--- a/src/hostile.py",
    "+++ b/src/hostile.py",
    "@@ -1,2 +1,4 @@",
    "-" + XSS_LINES[0],
    "+" + XSS_LINES[1],
    "+" + XSS_LINES[2],
    " keep = 1",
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


def big_diff(code_rows):
    """A Python diff with ``code_rows`` code rows plus 4 rows of header
    (diff --git, ---, +++) and hunk: big_diff(1996) renders exactly 2000
    rows, big_diff(1997) renders 2001."""
    lines = [
        "diff --git a/big.py b/big.py",
        "--- a/big.py",
        "+++ b/big.py",
        "@@ -1,2 +1," + str(code_rows) + " @@",
        "-old = 1",
    ]
    for i in range(code_rows - 2):
        lines.append("+value_{} = {}  # row {}".format(i, i, i))
    lines.append(" keep = 0")
    return "\n".join(lines)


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

SYNTAX_JS = """() => {
  const content = document.getElementById('files-diff-content');
  const codes = [...content.querySelectorAll('.diff-code')];
  const spans = codes.flatMap((c) => [...c.querySelectorAll('span')]);
  const bad = [...content.querySelectorAll(
      'script, img, iframe, object, embed, svg, link, style, video, audio, source, '
      + '[onerror], [onload], [srcdoc], a, form, input, button')]
    .map((e) => e.tagName + '.' + e.className);
  const nonToken = [...content.querySelectorAll('.diff-code *')]
    .filter((e) => e.tagName !== 'SPAN' || !/^tok-(cmt|key|str|kwd|val|num|fn)$/.test(e.className))
    .map((e) => e.tagName + '.' + e.className);
  return {
    codes: codes.length,
    spans: spans.length,
    classes: [...new Set(spans.map((s) => s.className))].sort(),
    colors: [...new Set(spans.map((s) => getComputedStyle(s).color))].sort(),
    bad, nonToken,
    pwned: window.__pwned === undefined ? null : window.__pwned,
    alerts: window.__alerts === undefined ? null : window.__alerts,
    texts: codes.map((c) => c.textContent),
    elementCount: content.querySelectorAll('*').length,
    splitPairs: content.querySelectorAll('.diff-pair').length,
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


# ---- S5: highlightLine reused with a textContent-only painter ---------------


def _assert_xss_safe(s, expected_texts):
    assert s["bad"] == [], s["bad"]
    assert s["nonToken"] == [], s["nonToken"]
    assert s["pwned"] is None and s["alerts"] == 0, (s["pwned"], s["alerts"])
    assert s["texts"] == expected_texts, s["texts"]
    assert s["spans"] > 0 and len(s["classes"]) >= 2, s["classes"]
    assert len(s["colors"]) >= 2, s["colors"]


def test_s5_syntax_tokens_never_create_html_elements_in_either_layout(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h, per_file_answers(aggregate=changes_payload(XSS_PY)),
        viewport=VIEWPORT_WIDE, init_script=SPLIT_PREF_ON + ALERT_PROBE,
    )
    # The parser strips a context line's leading space: "keep = 1".
    expected = list(XSS_LINES) + ["keep = 1"]
    # Split: del|add, pad|add, ctx|ctx — the padding cell is empty and a
    # context row shows on both sides.
    split = page.evaluate(SYNTAX_JS)
    assert split["splitPairs"] == 3, split["splitPairs"]
    _assert_xss_safe(split, [XSS_LINES[0], XSS_LINES[1], "", XSS_LINES[2], "keep = 1", "keep = 1"])

    # Same guarantees in the unified layout at 390x844.
    page.set_viewport_size(VIEWPORT_PHONE)
    page.wait_for_function(
        """() => document.querySelectorAll('#files-diff-content .diff-pair').length === 0
            && document.querySelectorAll('#files-diff-content .diff-row').length === 4"""
    )
    unified = page.evaluate(SYNTAX_JS)
    assert unified["splitPairs"] == 0
    _assert_xss_safe(unified, expected)
    # The hostile markup sits INSIDE a string token: a span whose text is
    # the literal markup, with no attribute or child element anywhere.
    assert "tok-str" in unified["classes"], unified["classes"]
    assert h.blocked_requests == []


# ---- S6: the 2000-row cap ---------------------------------------------------


def test_s6_over_2000_rendered_lines_fall_back_to_plain_text(karaoke_app):
    h = karaoke_app()
    state = {"diff": big_diff(1996)}   # 4 header/hunk + 1996 code = 2000 rows
    page, diff_urls = open_changes(
        h, lambda query: changes_payload(state["diff"]), viewport=VIEWPORT_PHONE
    )
    count_js = "() => document.querySelectorAll('#files-diff-content > *').length"
    assert page.evaluate(count_js) == 2000
    at_cap = page.evaluate(SYNTAX_JS)
    assert at_cap["codes"] == 1996
    # Numbers and comments: two token classes, two hues, right at the cap.
    assert at_cap["spans"] > 0 and {"tok-num", "tok-cmt"} <= set(at_cap["classes"]), at_cap["classes"]
    assert len(at_cap["colors"]) >= 2, at_cap["colors"]

    # One more rendered row: every code cell falls back to plain text.
    state["diff"] = big_diff(1997)     # 2001 rows
    page.locator("#files-changes").click()
    page.wait_for_function("() => document.querySelectorAll('#files-diff-content > *').length === 2001")
    over = page.evaluate(SYNTAX_JS)
    assert over["codes"] == 1997 and over["spans"] == 0 and over["classes"] == [], over
    assert over["texts"][0] == "old = 1" and over["texts"][1] == "value_0 = 0  # row 0"
    assert len(diff_urls) == 2
    assert page.evaluate(count_js) == 2001


# ---- S7: >= 2 tones, kept across re-renders --------------------------------


def _assert_tones(s, required):
    assert s["spans"] > 0 and len(s["classes"]) >= 2, s["classes"]
    assert len(s["colors"]) >= 2, s["colors"]
    assert required <= set(s["classes"]), (required, s["classes"])
    assert s["bad"] == [] and s["nonToken"] == []


def test_s7_syntax_tones_survive_poll_rerenders_for_ts_and_python(karaoke_app):
    h = karaoke_app()
    state = {"diff": TS_DIFF}

    def handler(query):
        path = (query.get("path") or [None])[0]
        return changes_payload(state["diff"], path=path)

    page, diff_urls = open_changes(
        h, handler, viewport=VIEWPORT_WIDE, init_script=SPLIT_PREF_ON
    )
    # TypeScript, split: keywords + strings + numbers + comments, >= 2 hues.
    first = page.evaluate(SYNTAX_JS)
    _assert_tones(first, {"tok-kwd", "tok-str"})
    assert first["splitPairs"] == 3

    # "Poll" refresh (re-tap «⎇ Cambios») with new content keeps the colour.
    state["diff"] = TS_DIFF.replace('"new" + String(3)', '"next" + String(4)')
    page.locator("#files-changes").click()
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('\"next\"')"
    )
    refreshed = page.evaluate(SYNTAX_JS)
    _assert_tones(refreshed, {"tok-kwd", "tok-str"})
    assert len(diff_urls) == 2

    # Layout toggles are re-renders too: colour survives unified AND split.
    page.locator("#files-diff-split-toggle").click()
    page.wait_for_function(
        """() => document.querySelectorAll('#files-diff-content .diff-pair').length === 0
            && document.querySelectorAll('#files-diff-content .diff-row').length === 4"""
    )
    _assert_tones(page.evaluate(SYNTAX_JS), {"tok-kwd", "tok-str"})
    page.locator("#files-diff-split-toggle").click()
    wait_pairs(page, 3)
    _assert_tones(page.evaluate(SYNTAX_JS), {"tok-kwd", "tok-str"})

    # Python, unified at 390x844, then a per-file tap (the per-file re-render).
    state["diff"] = PY_SYNTAX
    page.set_viewport_size(VIEWPORT_PHONE)
    page.locator("#files-changes").click()
    page.wait_for_function(
        """() => document.getElementById('files-diff-content').textContent.includes('def new')
            && document.querySelectorAll('#files-diff-content .diff-pair').length === 0"""
    )
    py = page.evaluate(SYNTAX_JS)
    _assert_tones(py, {"tok-kwd", "tok-cmt"})
    assert {"tok-fn", "tok-str"} <= set(py["classes"]), py["classes"]

    tap_file(page, "src/syntax.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/syntax.py'"
        " && document.querySelectorAll('#files-diff-content .diff-code span').length > 0"
    )
    _assert_tones(page.evaluate(SYNTAX_JS), {"tok-kwd", "tok-cmt"})
    assert h.blocked_requests == []
