"""P132-25 — diff comments in #files-diff (S1..S5).

Row selection (unified AND split), the comment sheet (quote <pre> +
<textarea rows=4> + Guardar/Cancelar/Eliminar), anchored chips painted
with textContent only, the per-pane sessionStorage basket
(`herdr:diff-comments:v1:<pane-id>`), delivery to the composer through
window.ComposerDraft.append (never auto-sending), the 200-comment cap
with honest feedback, and the pairing wipe clearing every basket key.

The harness contract stays: zero boot-time fetches (`blocked_requests`
empty is asserted by the karaoke_app teardown). Run in its own process,
never mixed with the unit/API suite.
"""

import json
import re

from tests.browser.test_diff_render import (
    DIFF_ONE,
    changes_payload,
    open_changes,
    per_file_answers,
)

VIEWPORT_PHONE = {"width": 390, "height": 844}
VIEWPORT_WIDE = {"width": 1280, "height": 720}

SPLIT_KEY = "herdr_brain_diff_split"
SPLIT_PREF_ON = f"try {{ localStorage.setItem('{SPLIT_KEY}', '1'); }} catch (_) {{}}"
# Counts alert() calls: a note or a diff line carrying <script> must never
# run, so the counter has to stay at 0.
ALERT_PROBE = "window.__alerts = 0; window.alert = () => { window.__alerts += 1; };"
PURGE_KEY = "herdr_brain_purge_pending"
PANE = "w1:p1"
BASKET = f"herdr:diff-comments:v1:{PANE}"

# del/add pair plus context rows with two sides (splittable at 1280px).
PY_SPLIT = "\n".join([
    "diff --git a/src/app.py b/src/app.py",
    "index 1111111..2222222 100644",
    "--- a/src/app.py",
    "+++ b/src/app.py",
    "@@ -10,4 +10,4 @@ def one():",
    " def one(self, count=42):",
    "-old = 'alpha'",
    "+new = 'alpha' + str(7)",
    " return count",
])

# ---- helpers -------------------------------------------------------------


def basket(page):
    return page.evaluate("key => sessionStorage.getItem(key)", BASKET)


def basket_count(page):
    return page.evaluate("() => window.DiffComments.count('w1:p1')")


def select_rows(page, selector):
    """Tap every row matching a full #files-diff-content selector."""
    rows = page.locator(selector)
    assert rows.count() >= 1, selector
    for i in range(rows.count()):
        rows.nth(i).click()
    return rows.count()


def open_sheet_and_save(page, note):
    page.locator("#diff-cmt-add").click()
    page.locator("#diff-comment-sheet.open").wait_for()
    page.locator("#diff-cmt-note").fill(note)
    page.locator("#diff-cmt-save").click()


def element_after(page, row_selector):
    """The element right after a (unified) row or after its split pair."""
    return page.evaluate(
        """(sel) => {
            const row = document.querySelector(sel);
            const end = row.parentElement.classList.contains('diff-pair') ? row.parentElement : row;
            const next = end.nextElementSibling;
            return next ? {cls: next.className, text: next.textContent} : null;
        }""",
        row_selector,
    )


def bounding_height(page, selector):
    box = page.locator(selector).bounding_box()
    assert box is not None, selector
    return box["height"]


# ---- S1: selection → sheet → anchored chip --------------------------------


def test_s1_two_rows_sheet_save_anchors_chip_under_second_row(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers(), init_script=ALERT_PROBE)

    # BEFORE: no chip, no pressed row, the bar's deliver is disabled.
    assert page.locator("#files-diff-content .diff-comment-chip").count() == 0
    assert page.locator('#files-diff-content [data-row-key][aria-pressed="true"]').count() == 0
    assert page.locator("#diff-cmt-add").is_disabled()
    assert page.locator("#diff-cmt-deliver").is_disabled()

    # Tap two code rows: both toggle pressed, the bar counts them and
    # every action clears the 44px touch floor at 390x844.
    first = '#files-diff-content .diff-row[data-new="11"]'
    second = '#files-diff-content .diff-row[data-new="12"]'
    page.locator(first).click()
    page.locator(second).click()
    assert page.locator(first).get_attribute("aria-pressed") == "true"
    assert page.locator(second).get_attribute("aria-pressed") == "true"
    assert page.locator(first).get_attribute("role") == "button"
    assert page.locator("#diff-cmt-clear").inner_text().endswith("(2)")
    assert page.locator("#diff-cmt-add").inner_text().endswith("(2)")
    for sel in ("#diff-cmt-clear", "#diff-cmt-add", "#diff-cmt-deliver"):
        assert bounding_height(page, sel) >= 44, sel

    # Tapping again un-selects; then re-select for the comment.
    page.locator(first).click()
    assert page.locator(first).get_attribute("aria-pressed") == "false"
    assert page.locator("#diff-cmt-add").inner_text().endswith("(1)")
    page.locator(first).click()

    # «Comentar» opens the sheet with the quoted lines as TEXT.
    page.locator("#diff-cmt-add").click()
    sheet = page.locator("#diff-comment-sheet.open")
    sheet.wait_for()
    assert sheet.get_attribute("inert") is None
    quote = page.locator("#diff-comment-quote").text_content()
    assert quote == "+added <script>alert(3)</script>\n+second added"
    assert page.locator("#diff-cmt-note").get_attribute("rows") == "4"
    assert page.locator("#diff-cmt-delete").is_hidden()

    # Cancel keeps nothing: no basket, no chip, selection intact.
    page.locator("#diff-cmt-cancel").click()
    assert page.locator("#diff-comment-sheet.open").count() == 0
    assert basket(page) is None
    assert page.locator('#files-diff-content [aria-pressed="true"]').count() == 2

    # Save: the chip lands right under the 2nd row, the basket is in
    # sessionStorage, the selection is cleared.
    open_sheet_and_save(page, "ojo acá <b>no html</b>")
    assert page.locator("#diff-comment-sheet.open").count() == 0
    assert page.locator('#files-diff-content [aria-pressed="true"]').count() == 0
    after = element_after(page, second)
    assert "diff-comment-chip" in after["cls"]
    assert "ojo acá <b>no html</b>" in after["text"]
    stored = json.loads(basket(page))
    assert len(stored) == 1
    assert stored[0]["path"] == "src/one.py"
    assert stored[0]["note"] == "ojo acá <b>no html</b>"
    assert [r["newNo"] for r in stored[0]["rows"]] == [11, 12]
    assert page.locator("#diff-cmt-deliver").inner_text().endswith("(1)")

    # textContent only: no element was ever parsed out of the note or the
    # diff text, and nothing executed.
    assert page.locator("#files-diff-content b, #files-diff-content script").count() == 0
    assert page.evaluate("() => window.__alerts") == 0

    # The chip re-opens the sheet in edit mode; Eliminar removes it.
    page.locator("#files-diff-content .diff-comment-chip").click()
    page.locator("#diff-comment-sheet.open").wait_for()
    assert page.locator("#diff-cmt-note").input_value() == "ojo acá <b>no html</b>"
    assert page.locator("#diff-cmt-delete").is_visible()
    page.locator("#diff-cmt-note").fill("editado")
    page.locator("#diff-cmt-save").click()
    assert "editado" in element_after(page, second)["text"]
    page.locator("#files-diff-content .diff-comment-chip").click()
    page.locator("#diff-cmt-delete").click()
    assert page.locator("#files-diff-content .diff-comment-chip").count() == 0
    assert basket_count(page) == 0


def test_s1_split_rows_select_and_anchor_under_the_pair(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h, per_file_answers(aggregate=changes_payload(PY_SPLIT)),
        viewport=VIEWPORT_WIDE, init_script=SPLIT_PREF_ON + ALERT_PROBE,
    )
    assert "diff-split" in (page.locator("#files-diff-content").get_attribute("class") or "")

    old = '#files-diff-content .diff-half-old[data-old="11"]'
    new = '#files-diff-content .diff-half-new[data-new="11"]'
    page.locator(old).click()
    page.locator(new).click()
    assert page.locator(old).get_attribute("aria-pressed") == "true"
    assert page.locator(new).get_attribute("aria-pressed") == "true"
    assert page.locator("#diff-cmt-add").inner_text().endswith("(2)")

    open_sheet_and_save(page, "par del/add")
    after = element_after(page, new)
    assert "diff-comment-chip" in after["cls"]
    assert "par del/add" in after["text"]
    stored = json.loads(basket(page))
    assert [(r["kind"], r["oldNo"], r["newNo"]) for r in stored[0]["rows"]] == [
        ("del", 11, None), ("add", None, 11),
    ]
    assert page.evaluate("() => window.__alerts") == 0


def test_s1_unanchored_comments_show_in_the_top_banner(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers(), init_script=ALERT_PROBE)

    # One comment on a row that no longer exists, one on another file.
    page.evaluate(
        """() => {
            const add = (path, key, note) => window.DiffComments.add('w1:p1', {
                path, note, rows: [{key, kind: 'add', oldNo: null, newNo: 99, text: 'gone'}],
            });
            add('src/one.py', 'add::99:gone', 'la línea ya no está');
            add('src/other.py', 'add::98:other', 'otro fichero');
        }""",
    )
    page.locator("#files-diff-files .files-diff-chip").first.click()  # re-paint the diff
    page.wait_for_function(
        "() => document.querySelectorAll('#files-diff-unanchored .diff-comment-chip').length === 2"
    )
    assert page.locator("#files-diff-unanchored").is_visible()
    assert page.locator("#files-diff-content .diff-comment-chip").count() == 0
    # The banner sits above the diff content and its chips still edit.
    top = page.evaluate(
        """() => document.getElementById('files-diff-unanchored').compareDocumentPosition(
            document.getElementById('files-diff-content')) & Node.DOCUMENT_POSITION_FOLLOWING"""
    )
    assert top
    page.locator("#files-diff-unanchored .diff-comment-chip").first.click()
    page.locator("#diff-comment-sheet.open").wait_for()
    assert page.locator("#diff-cmt-note").input_value() == "la línea ya no está"
    assert page.evaluate("() => window.__alerts") == 0


# ---- S2: tab switch keeps the basket -------------------------------------


def test_s2_tab_switch_keeps_the_basket_and_chips(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    second = '#files-diff-content .diff-row[data-new="12"]'
    select_rows(page, second)
    open_sheet_and_save(page, "persiste")
    assert basket_count(page) == 1

    # Files → Terminal → Files, then Conversation → Files: the basket is
    # sessionStorage, not DOM state of #files-panel.
    for away in ("#tab-terminal", "#tab-agent"):
        page.locator(away).click()
        page.locator("#tab-files").click()
        assert basket_count(page) == 1, away
        page.locator("#files-changes").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#files-diff-content .diff-row').length > 0"
        )
        after = element_after(page, second)
        assert "diff-comment-chip" in after["cls"], away
        assert "persiste" in after["text"]


# ---- S3: deliver through ComposerDraft.append ----------------------------


def test_s3_deliver_appends_the_quote_to_the_composer_and_empties_the_basket(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    replies = []
    page.route(re.compile(r"/pane/reply"),
               lambda route: (replies.append(route.request.post_data), route.fulfill(status=200, json={})))

    select_rows(page, '#files-diff-content .diff-row[data-new="11"]')
    select_rows(page, '#files-diff-content .diff-row[data-new="12"]')
    open_sheet_and_save(page, "ojo acá")
    select_rows(page, '#files-diff-content .diff-row[data-old="11"]')
    open_sheet_and_save(page, "y esto se fue")
    assert basket_count(page) == 2

    # A draft already in the composer stays first, a blank line between.
    page.fill("#pane-reply-input", "borrador")
    page.locator("#diff-cmt-deliver").click()

    expected = "\n\n".join([
        "> `src/one.py` (+11–12)\n> +added <script>alert(3)</script>\n> +second added\n\nojo acá",
        "> `src/one.py` (-11)\n> -removed <img src=x onerror=alert(2)>\n\ny esto se fue",
    ])
    # Today's composer is a single-line <input>: the seam collapses the
    # line breaks to one space (a textarea would keep them verbatim).
    one_line = re.sub(r"\s*\n\s*", " ", expected).strip()
    assert page.locator("#pane-reply-input").input_value() == "borrador " + one_line
    # The conversation/composer view is showing and nothing was sent.
    assert page.locator("#tab-agent").get_attribute("aria-selected") == "true"
    assert page.locator("#pane-reply-input").evaluate("el => document.activeElement === el")
    assert replies == []
    assert basket(page) is None
    assert page.locator("#files-diff-content .diff-comment-chip").count() == 0
    assert page.locator("#diff-cmt-deliver").is_disabled()

    # Reload: the delivered basket does NOT come back.
    h.load()
    page.locator("#tab-files").click()
    page.locator("#files-changes").click()
    page.wait_for_function(
        "() => document.querySelectorAll('#files-diff-content .diff-row').length > 0"
    )
    assert basket(page) is None
    assert page.locator("#files-diff-content .diff-comment-chip").count() == 0
    assert page.locator("#files-diff-unanchored").is_hidden()


def test_s3_deliver_refuses_another_panes_composer_and_keeps_the_basket(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    select_rows(page, '#files-diff-content .diff-row[data-new="11"]')
    open_sheet_and_save(page, "no te pierdas")
    assert page.evaluate(
        "() => window.ComposerDraft.append('w9:other', '> cita')"
    ) is False
    assert page.locator("#pane-reply-input").input_value() == ""
    assert basket_count(page) == 1
    assert page.evaluate("() => window.ComposerDraft.append('w1:p1', '')") is False


# ---- S4: cap 200 & empty validation --------------------------------------


def test_s4_cap_200_rejects_the_201st_with_feedback(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    assert page.evaluate(
        """() => {
            const row = document.querySelector('#files-diff-content .diff-row[data-new="11"]');
            const key = row.getAttribute('data-row-key');
            for (let i = 0; i < 200; i += 1) {
                window.DiffComments.add('w1:p1', {path: 'src/one.py', note: 'n' + i,
                    rows: [{key, kind: 'add', oldNo: null, newNo: 11, text: 'x'}]});
            }
            return window.DiffComments.count('w1:p1');
        }"""
    ) == 200

    page.locator('#files-diff-content .diff-row[data-new="12"]').click()
    page.locator("#diff-cmt-add").click()
    page.locator("#diff-comment-sheet.open").wait_for()
    page.locator("#diff-cmt-note").fill("el 201")
    page.locator("#diff-cmt-save").click()

    # Rejected: the sheet stays open with the note, honest feedback shows.
    assert page.locator("#diff-comment-sheet.open").count() == 1
    assert page.locator("#diff-cmt-note").input_value() == "el 201"
    assert "200" in page.locator("#files-status").text_content()
    assert basket_count(page) == 200
    page.locator("#diff-cmt-cancel").click()


def test_s4_empty_or_whitespace_note_never_saves(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    # Cancel keeps the selection, so one tap serves every attempt.
    select_rows(page, '#files-diff-content .diff-row[data-new="11"]')
    for note in ("", "   ", "\n\t"):
        page.locator("#diff-cmt-add").click()
        page.locator("#diff-comment-sheet.open").wait_for()
        page.locator("#diff-cmt-note").fill(note)
        page.locator("#diff-cmt-save").click()
        assert page.locator("#diff-comment-sheet.open").count() == 1, repr(note)
        assert "vacío" in page.locator("#files-status").text_content(), repr(note)
        assert page.locator("#diff-cmt-note").evaluate("el => document.activeElement === el")
        assert basket(page) is None, repr(note)
        page.locator("#diff-cmt-cancel").click()
    assert page.locator("#files-diff-content .diff-comment-chip").count() == 0


# ---- S5: pairing wipe clears sessionStorage ------------------------------


def test_s5_pairing_wipe_clears_every_basket_key(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    page.evaluate(
        """() => {
            sessionStorage.setItem('herdr:diff-comments:v1:w1:p1', '[]');
            sessionStorage.setItem('herdr:diff-comments:v1:w2:p2', '[]');
            sessionStorage.setItem('herdr:diff-comments:v1:', '[]');
            sessionStorage.setItem('unrelated:keep', '1');
            // A purge that died mid-way: the write-ahead mark completes on
            // the next boot (POST-11 S4) — that is the pairing wipe.
            localStorage.setItem('herdr_brain_purge_pending', '1');
        }"""
    )
    assert page.evaluate(
        "() => Object.keys(sessionStorage).filter(k => k.startsWith('herdr:diff-comments:v1:')).length"
    ) == 3

    h.load()
    page.wait_for_function(
        "() => Object.keys(sessionStorage).every(k => !k.startsWith('herdr:diff-comments:v1:'))"
    )
    assert page.evaluate("() => localStorage.getItem('herdr_brain_purge_pending')") is None
