"""Composer attachments (P132-15): paste / camera, chips with a real preview,
``[Imagen #N]`` markers and the marker→path substitution on send.

Everything is route-mocked through the shared harness. ``POST /pane/upload``
is answered by a per-test handler that records the multipart body; NOTHING at
all is requested at boot, and an attachment never POSTs ``/pane/reply`` by
itself. The refusal texts mirror the REAL backend (``server.py``
``_upload_refusal``: 413 too large, 415 unsupported media, 400 empty/invalid)
and the 415/413/400 cases are the S4 evidence.
"""

from __future__ import annotations

import ast
import base64
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

PANE = "w1:p2"
MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}
SERVER_SOURCE = Path(__file__).resolve().parents[2] / "src/herdr_brain/server.py"

# A real 1x1 PNG: the chip preview must actually decode (naturalWidth > 0).
PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

WORKING_AGENT = [
    {
        "pane_id": PANE,
        "agent": "opencode",
        "agent_status": "working",
        "title": "OC | Trabajando",
        "cwd": "/repo",
        "session_id": "ses_test0000session",
        "focused": True,
        "last_turn": None,
    }
]

VIEW = {
    "status": {"active": True, "pane_id": PANE, "agent": "opencode",
               "agent_status": "working", "session_id": "ses_test0000session"},
    "screen": "$ pytest -q",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

# The exact fixed texts the real route answers (server.py _upload_refusal).
REFUSALS = {
    415: "Tipo de archivo no permitido.",
    413: "El archivo supera el máximo permitido (10 MB).",
    400: "Archivo vacío o inválido.",
}

URL_SPY = """
window.__urls = {created: [], revoked: []};
(() => {
  const create = URL.createObjectURL.bind(URL);
  const revoke = URL.revokeObjectURL.bind(URL);
  URL.createObjectURL = function (blob) { const u = create(blob); window.__urls.created.push(u); return u; };
  URL.revokeObjectURL = function (u) { window.__urls.revoked.push(u); return revoke(u); };
})();
window.__csp = [];
document.addEventListener("securitypolicyviolation", (e) => {
  window.__csp.push({directive: e.violatedDirective, blocked: e.blockedURI});
});
"""

PASTE_JS = """
([b64, name, mime, withText]) => {
  const input = document.getElementById("pane-reply-input");
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const dt = new DataTransfer();
  dt.items.add(new File([bytes], name, {type: mime}));
  if (withText) dt.setData("text/plain", withText);
  const ev = new ClipboardEvent("paste", {clipboardData: dt, bubbles: true, cancelable: true});
  input.dispatchEvent(ev);
  return ev.defaultPrevented;
}
"""


class Uploads:
    """Per-test ``POST /pane/upload`` double: records bodies, can hold answers."""

    def __init__(self, page, *, status=200, hold=False, path=None):
        self.posts = []
        self.status = status
        self.hold = hold
        self.path = path
        self.held = []
        page.route("**/pane/upload", self._handle)

    def _answer(self, route):
        n = self.posts.index(route.request)  # 0-based, in arrival order
        if self.status == 200:
            body = {
                "ok": True, "pane_id": PANE, "filename": f"w1p2-up-{n}.png",
                "path": self.path or f"/state/uploads/w1p2-up-{n}.png",
                "mime": "image/png", "size_bytes": 70, "sha256_prefix": "abcd",
                "created_at": "2026-12-20T10:00:00Z",
            }
        else:
            body = {"detail": REFUSALS.get(self.status, "x")}
        route.fulfill(status=self.status, json=body)

    def _handle(self, route):
        self.posts.append(route.request)
        if self.hold:
            self.held.append(route)
            return
        self._answer(route)

    def release(self):
        self.hold = False
        held, self.held = self.held, []
        for route in held:
            self._answer(route)


def _app(karaoke_app, *, viewport=None, csp=None):
    harness = karaoke_app()
    if csp:
        harness.static_headers["/"] = {"Content-Security-Policy": csp}
    harness.page.add_init_script(URL_SPY)
    harness.page.add_init_script("localStorage.setItem('herdr-brain-settings-v1', '{\"sentSuggest\":false}')")
    if viewport:
        harness.page.set_viewport_size(viewport)
    harness.respond("/herd", WORKING_AGENT)
    harness.respond("/view", VIEW, query=("pane_id",))
    harness.respond("/pane/reply", {"ok": True}, method="POST")
    harness.load()
    expect(harness.page.locator("#pane-reply")).to_be_visible()
    return harness


def _paste(page, name="shot.png", mime="image/png", text=""):
    return page.evaluate(PASTE_JS, [PNG_B64, name, mime, text])


def _value(page):
    return page.locator("#pane-reply-input").input_value()


def _reply_posts(harness):
    return [r for r in harness.requests if r.method == "POST" and r.url.endswith("/pane/reply")]


def _reply_text(request):
    return json.loads(request.post_data)["text"]


def _chips(page):
    return page.locator("#attach-chips .attach-chip")


def _rect(page, selector):
    return page.evaluate(
        "(s) => { const r = document.querySelector(s).getBoundingClientRect();"
        " return {x: r.x, y: r.y, w: r.width, h: r.height, r: r.right, b: r.bottom}; }",
        selector,
    )


def _server_csp():
    """READER_CSP read from the source (no import: the harness must not load the server)."""
    tree = ast.parse(SERVER_SOURCE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "READER_CSP" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("READER_CSP not found")


# ---------------------------------------------------------------- boot / S2


def test_boot_is_silent_and_the_idle_composer_has_no_chip_row(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page)
    page.wait_for_timeout(200)
    assert uploads.posts == []
    expect(page.locator("#attach-row")).to_be_hidden()
    expect(page.locator("#attach-error")).to_be_hidden()
    # The camera lives in the strip that exists while the composer is focused:
    # idle, the composer keeps the row it always had.
    expect(page.locator("#attach-camera")).to_be_hidden()
    page.locator("#pane-reply-input").focus()
    expect(page.locator("#attach-camera")).to_be_visible()
    page.wait_for_timeout(150)
    assert uploads.posts == []


def test_s2_camera_opens_a_file_input_with_capture(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page)
    file_input = page.locator("#attach-file")
    expect(file_input).to_have_attribute("type", "file")
    expect(file_input).to_have_attribute("capture", "environment")
    expect(file_input).to_have_attribute("accept", "image/*")
    page.locator("#pane-reply-input").focus()
    with page.expect_file_chooser() as chooser:
        page.locator("#attach-camera").click()
    assert chooser.value.is_multiple() is False
    chooser.value.set_files({"name": "photo.png", "mimeType": "image/png",
                             "buffer": base64.b64decode(PNG_B64)})
    expect(_chips(page)).to_have_count(1)
    expect(page.locator("#pane-reply-input")).to_have_value("[Imagen #1] ")
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    assert len(uploads.posts) == 1
    # The tap did not steal the composer's focus (the strip would vanish).
    assert page.evaluate("document.activeElement.id") == "pane-reply-input"
    # Choosing the same photo again must fire `change` again (input reset).
    with page.expect_file_chooser() as chooser:
        page.locator("#attach-camera").click()
    chooser.value.set_files({"name": "photo.png", "mimeType": "image/png",
                             "buffer": base64.b64decode(PNG_B64)})
    expect(_chips(page)).to_have_count(2)
    assert "[Imagen #2]" in _value(page)


# ---------------------------------------------------------------- S1


def test_s1_paste_creates_a_chip_with_a_preview_and_a_marker_at_the_caret(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, hold=True)
    box = page.locator("#pane-reply-input")
    box.fill("hello world")
    box.evaluate("el => el.setSelectionRange(5, 5)")
    assert _paste(page) is True  # the browser's own paste is suppressed
    assert _value(page) == "hello [Imagen #1] world"
    expect(_chips(page)).to_have_count(1)
    expect(_chips(page).first).to_have_attribute("data-state", "uploading")
    expect(_chips(page).first.locator(".attach-label")).to_have_text("Imagen #1…")
    caret = box.evaluate("el => el.selectionStart")
    assert caret == len("hello [Imagen #1] ")
    # A real preview: an <img> on a blob: URL that decodes.
    thumb = _chips(page).first.locator("img.attach-thumb")
    expect(thumb).to_have_attribute("src", re.compile(r"^blob:"))
    page.wait_for_function("document.querySelector('.attach-thumb').naturalWidth > 0")
    # The upload carried the exact pane and the bytes (multipart, field `file`).
    assert len(uploads.posts) == 1
    body = uploads.posts[0].post_data_buffer
    assert b'name="pane_id"' in body and PANE.encode() in body
    assert b'name="file"; filename="shot.png"' in body and b"\x89PNG" in body
    uploads.release()
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    expect(_chips(page).first.locator(".attach-label")).to_have_text("Imagen #1")
    # Pasting alone never sends.
    assert _reply_posts(harness) == []


def test_s1_second_paste_numbers_on_and_a_selection_is_replaced(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page)
    box = page.locator("#pane-reply-input")
    box.fill("abcdef")
    box.evaluate("el => el.setSelectionRange(2, 4)")
    _paste(page)
    assert _value(page) == "ab [Imagen #1] ef"
    _paste(page, "two.png")
    assert "[Imagen #2]" in _value(page)
    expect(_chips(page)).to_have_count(2)


def test_paste_of_text_with_an_image_stays_a_text_paste(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page)
    # A spreadsheet cell: text plus a rendering of it. Text wins.
    assert _paste(page, text="1;2;3") is False
    page.wait_for_timeout(150)
    assert uploads.posts == []
    expect(_chips(page)).to_have_count(0)
    # A non-image file on the clipboard is not an attachment either.
    _paste(page, "notes.txt", "text/plain")
    page.wait_for_timeout(150)
    assert uploads.posts == []
    assert _value(page) == ""


# ---------------------------------------------------------------- S3


def test_s3_the_post_carries_the_returned_path_not_the_marker(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page)
    box = page.locator("#pane-reply-input")
    box.fill("mira ")
    _paste(page)
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    box.press("End")
    box.type("ya")
    assert _value(page) == "mira [Imagen #1] ya"
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    posts = _reply_posts(harness)
    assert len(posts) == 1
    assert _reply_text(posts[0]) == "mira /state/uploads/w1p2-up-0.png ya"
    assert "[Imagen" not in posts[0].post_data
    # The confirmed send takes the chips (and their blob URLs) with it.
    expect(_chips(page)).to_have_count(0)
    expect(page.locator("#attach-row")).to_be_hidden()
    urls = page.evaluate("window.__urls")
    assert sorted(urls["created"]) == sorted(urls["revoked"]) and len(urls["created"]) == 1


def test_s3_the_guard_runs_on_the_final_text_with_the_path(karaoke_app):
    """The mocked path holds a destructive command: the marker alone is
    harmless, so the confirmation card proves the guard read the COMPOSED text."""
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page, path="/tmp/x rm -rf build/shot.png")
    box = page.locator("#pane-reply-input")
    _paste(page)
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    assert "rm -rf" not in _value(page)
    page.locator("#pane-reply-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    page.wait_for_timeout(250)
    assert _reply_posts(harness) == []
    # Cancel: nothing sent, the draft AND the chip survive.
    page.locator("#confirm-card .cf-cancel").click()
    expect(page.locator("#confirm-card")).not_to_be_visible()
    assert _reply_posts(harness) == []
    expect(_chips(page)).to_have_count(1)
    assert "[Imagen #1]" in box.input_value()
    # Confirm: the unchanged payload goes out with the path.
    page.locator("#pane-reply-send").click()
    expect(page.locator("#confirm-card")).to_be_visible()
    page.locator("#confirm-card .cf-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    posts = _reply_posts(harness)
    assert len(posts) == 1
    assert "/tmp/x rm -rf build/shot.png" in _reply_text(posts[0])


def test_send_waits_while_an_upload_is_still_running(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, hold=True)
    _paste(page)
    page.locator("#pane-reply-input").press("End")
    page.locator("#pane-reply-input").type("ver")
    page.locator("#pane-reply-send").click()
    expect(page.locator("#toast")).to_contain_text("Espera a que terminen")
    page.wait_for_timeout(200)
    assert _reply_posts(harness) == []
    assert "[Imagen #1]" in _value(page)  # the draft is intact
    uploads.release()
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    assert _reply_text(_reply_posts(harness)[0]) == "/state/uploads/w1p2-up-0.png ver"


def test_a_plain_reply_is_untouched_by_the_attachments(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page)
    page.locator("#pane-reply-input").fill("pytest -q")
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    posts = _reply_posts(harness)
    assert len(posts) == 1 and _reply_text(posts[0]) == "pytest -q"
    assert uploads.posts == []


def test_a_hand_typed_marker_without_a_chip_is_sent_literally(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page)
    page.locator("#pane-reply-input").fill("mira [Imagen #7]")
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    assert _reply_text(_reply_posts(harness)[0]) == "mira [Imagen #7]"


# ---------------------------------------------------------------- S4


@pytest.mark.parametrize("status", [415, 413, 400])
@pytest.mark.parametrize(
    "name,mime",
    [("logo.svg", "image/svg+xml"), ("notes-as-image.png", "image/png")],
    ids=["svg", "text-as-png"],
)
def test_s4_a_refused_upload_is_visible_and_leaves_no_chip_or_marker(karaoke_app, status, name, mime):
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page, status=status)
    page.locator("#pane-reply-input").fill("mira")
    page.locator("#pane-reply-input").press("End")
    _paste(page, name, mime)
    error = page.locator("#attach-error")
    expect(error).to_be_visible()
    expect(error).to_have_attribute("role", "alert")
    expect(error).to_have_text(f"Adjunto rechazado ({status}): {REFUSALS[status]}")
    expect(page.locator("#toast")).to_contain_text(f"({status})")
    expect(_chips(page)).to_have_count(0)
    assert "[Imagen" not in _value(page)
    # The refused file's preview URL was released.
    urls = page.evaluate("window.__urls")
    assert len(urls["created"]) == 1 and urls["revoked"] == urls["created"]
    # Nothing was sent, and the next attach clears the stale refusal.
    assert _reply_posts(harness) == []


def test_s4_the_refusal_clears_on_the_next_attach(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, status=415)
    _paste(page, "logo.svg", "image/svg+xml")
    expect(page.locator("#attach-error")).to_be_visible()
    uploads.status = 200
    _paste(page)
    expect(_chips(page)).to_have_count(1)
    expect(page.locator("#attach-error")).to_be_hidden()


def test_s4_the_client_does_not_prefilter_svg_the_server_decides(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, status=415)
    _paste(page, "logo.svg", "image/svg+xml")
    expect(page.locator("#attach-error")).to_contain_text("415")
    assert len(uploads.posts) == 1


def test_an_offline_upload_says_so_and_a_garbled_answer_is_not_a_path(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    page.route("**/pane/upload", lambda route: route.abort("failed"))
    _paste(page)
    expect(page.locator("#attach-error")).to_contain_text("sin conexión")
    expect(_chips(page)).to_have_count(0)
    assert "[Imagen" not in _value(page)
    page.unroute("**/pane/upload")
    page.route("**/pane/upload", lambda route: route.fulfill(status=200, json={"ok": True}))
    _paste(page)
    expect(page.locator("#attach-error")).to_contain_text("Adjunto rechazado (200)")
    expect(_chips(page)).to_have_count(0)


# ---------------------------------------------------------------- S5


def test_s5_removing_a_chip_revokes_its_object_url_and_its_marker(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page)
    page.locator("#pane-reply-input").fill("a b")
    page.locator("#pane-reply-input").evaluate("el => el.setSelectionRange(1, 1)")
    _paste(page)
    _paste(page, "two.png")
    expect(_chips(page)).to_have_count(2)
    created = page.evaluate("window.__urls.created")
    assert len(created) == 2 and page.evaluate("window.__urls.revoked") == []
    first_src = _chips(page).first.locator("img").get_attribute("src")
    assert first_src == created[0]
    _chips(page).first.locator(".attach-remove").click()
    expect(_chips(page)).to_have_count(1)
    assert page.evaluate("window.__urls.revoked") == [created[0]]
    assert "[Imagen #1]" not in _value(page) and "[Imagen #2]" in _value(page)
    # The sent text can no longer reach the removed file.
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    text = _reply_text(_reply_posts(harness)[0])
    assert "/state/uploads/w1p2-up-1.png" in text and "up-0" not in text


def test_s5_a_late_answer_after_the_chip_is_removed_never_resurrects_it(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, hold=True)
    _paste(page)
    _chips(page).first.locator(".attach-remove").click()
    expect(_chips(page)).to_have_count(0)
    uploads.release()
    page.wait_for_timeout(200)
    expect(_chips(page)).to_have_count(0)
    assert page.evaluate("window.__urls.revoked") == page.evaluate("window.__urls.created")


@pytest.mark.parametrize("status", [200, 415, 413, 400])
def test_s5_an_answer_for_a_removed_chip_is_silent(karaoke_app, status):
    """Verifier regression: remove the chip DURING the upload; the late 200 or
    refusal belongs to an attachment that no longer exists, so it paints no
    error line and no toast."""
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, hold=True, status=status)
    _paste(page)
    expect(_chips(page)).to_have_count(1)
    _chips(page).first.locator(".attach-remove").click()
    expect(_chips(page)).to_have_count(0)
    assert page.locator("#toast").evaluate("el => el.classList.contains('hidden')")
    uploads.release()
    page.wait_for_timeout(300)
    expect(page.locator("#attach-error")).to_be_hidden()
    assert page.locator("#attach-error").inner_text() == ""
    assert page.locator("#toast").evaluate("el => el.classList.contains('hidden')")
    assert page.locator("#toast").inner_text() == ""
    expect(page.locator("#attach-row")).to_be_hidden()
    assert "[Imagen" not in _value(page)


def test_a_removed_chip_does_not_swallow_the_refusal_of_a_live_one(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page, hold=True, status=415)
    _paste(page)
    _paste(page, "two.png")
    expect(_chips(page)).to_have_count(2)
    _chips(page).first.locator(".attach-remove").click()
    uploads.release()
    # Only the live chip's refusal is shown (one error, not two).
    expect(page.locator("#attach-error")).to_have_text(f"Adjunto rechazado (415): {REFUSALS[415]}")
    expect(_chips(page)).to_have_count(0)


class HeldReplies:
    """``POST /pane/reply`` double that keeps the answer until released."""

    def __init__(self, page):
        self.posts = []
        self.held = []
        page.route("**/pane/reply", self._handle)

    def _handle(self, route):
        self.posts.append(route.request)
        self.held.append(route)

    def release(self):
        held, self.held = self.held, []
        for route in held:
            route.fulfill(status=200, json={"ok": True})


@pytest.mark.parametrize("second_ready", [True, False], ids=["ready", "still-uploading"])
def test_an_attachment_added_while_a_send_is_in_flight_survives_its_confirmation(karaoke_app, second_ready):
    """Verifier advisory: the confirmed send takes ITS chips with it, never a
    chip added after the send started."""
    harness = _app(karaoke_app)
    page = harness.page
    uploads = Uploads(page)
    replies = HeldReplies(page)
    _paste(page)
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-send').disabled")
    assert len(replies.posts) == 1
    assert _reply_text(replies.posts[0]) == "/state/uploads/w1p2-up-0.png"
    # A second image arrives while the first send is still in flight.
    uploads.hold = not second_ready
    _paste(page, "two.png")
    expect(_chips(page)).to_have_count(2)
    replies.release()
    page.wait_for_function("() => !document.getElementById('pane-reply-send').disabled")
    # The sent chip is gone; the new one (and its marker) is still here.
    expect(_chips(page)).to_have_count(1)
    expect(_chips(page).first.locator(".attach-label")).to_contain_text("Imagen #2")
    assert "[Imagen #2]" in _value(page) and "[Imagen #1]" not in _value(page)
    urls = page.evaluate("window.__urls")
    assert len(urls["created"]) == 2 and len(urls["revoked"]) == 1  # only the sent chip's
    if not second_ready:
        uploads.release()
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    # And it still goes out, as its own path, on the next send.
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-send').disabled")
    assert _reply_text(replies.posts[1]) == "/state/uploads/w1p2-up-1.png"
    replies.release()
    expect(_chips(page)).to_have_count(0)
    urls = page.evaluate("window.__urls")
    assert sorted(urls["created"]) == sorted(urls["revoked"])


def test_a_chip_whose_marker_was_deleted_is_dropped_by_the_next_send_not_revived(karaoke_app):
    harness = _app(karaoke_app)
    page = harness.page
    Uploads(page)
    box = page.locator("#pane-reply-input")
    _paste(page)
    expect(_chips(page).first).to_have_attribute("data-state", "ready")
    box.fill("solo texto")  # the operator erased the marker
    page.locator("#pane-reply-send").click()
    page.wait_for_function("() => document.getElementById('pane-reply-input').value === ''")
    assert _reply_text(_reply_posts(harness)[0]) == "solo texto"
    expect(_chips(page)).to_have_count(0)
    assert _value(page) == ""


# ----------------------------------------------- module behaviour: epoch / cap


MODULE_JS = """
async () => {
  const mk = () => {
    const el = (tag) => document.body.appendChild(document.createElement(tag));
    const input = el("input"); input.type = "text";
    const row = el("div"), chips = el("div"), err = el("div");
    return {input, row, chips, err};
  };
  const t = (k, v) => k + JSON.stringify(v || {});
  const out = {};
  const answers = [];
  const dom = mk();
  let pane = "a";
  const api = Attachments.create({
    doc: document, input: dom.input, chips: dom.chips, row: dom.row, errorEl: dom.err,
    camera: null, fileInput: null, t, toast() {}, getPane: () => pane,
    writeFetch: () => new Promise((res) => answers.push(res)),
  });
  const file = () => new File([new Uint8Array([1, 2, 3])], "x.png", {type: "image/png"});
  api.setPane("a");
  api.attach([file()]);
  out.chipsBefore = dom.chips.children.length;
  out.valueBefore = dom.input.value;
  api.setPane("b");
  out.chipsAfterPaneChange = dom.chips.children.length;
  // The answer of the old draft arrives late: it must change nothing.
  answers[0](new Response(JSON.stringify({path: "/late.png"}), {status: 200}));
  await new Promise((r) => setTimeout(r, 30));
  out.chipsAfterLate = dom.chips.children.length;
  out.composeAfterLate = api.compose("[Imagen #1]");
  out.revokedAfterPane = window.__urls.revoked.length === window.__urls.created.length;
  // The cap: the 11th attachment is refused with a visible message.
  pane = "b";
  api.setPane("b");
  for (let i = 0; i < 11; i++) api.attach([file()]);
  out.count = api.count();
  out.errorText = dom.err.textContent;
  out.errorVisible = !dom.err.classList.contains("hidden");
  return out;
}
"""


def test_module_pane_change_drops_chips_and_ignores_a_late_answer_and_caps_at_ten(karaoke_app):
    harness = _app(karaoke_app)
    out = harness.page.evaluate(MODULE_JS)
    assert out["chipsBefore"] == 1 and out["valueBefore"] == "[Imagen #1] "
    assert out["chipsAfterPaneChange"] == 0
    assert out["chipsAfterLate"] == 0
    assert out["composeAfterLate"] == "[Imagen #1]"  # the late path was not adopted
    assert out["revokedAfterPane"] is True
    assert out["count"] == 10
    assert out["errorVisible"] is True and "attach.limit" in out["errorText"]


# ---------------------------------------------------------------- layout


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP], ids=["390x844", "1280x800"])
def test_layout_chips_error_and_controls_fit_and_are_touch_sized(karaoke_app, viewport):
    harness = _app(karaoke_app, viewport=viewport)
    page = harness.page
    Uploads(page)
    idle = _rect(page, "#pane-reply")
    idle_input = _rect(page, "#pane-reply-input")
    page.locator("#pane-reply-input").focus()
    camera = _rect(page, "#attach-camera")
    assert camera["w"] >= 44 and camera["h"] >= 44
    assert camera["r"] <= viewport["width"] and camera["b"] <= viewport["height"]
    assert camera["x"] >= 0 and camera["y"] >= 0
    for _ in range(3):
        _paste(page)
    expect(_chips(page)).to_have_count(3)
    form = _rect(page, "#pane-reply")
    row = _rect(page, "#attach-row")
    box = _rect(page, "#pane-reply-input")
    send = _rect(page, "#pane-reply-send")
    remove = _rect(page, "#attach-chips .attach-remove")
    thumb = _rect(page, "#attach-chips .attach-thumb")
    assert remove["w"] >= 44 and remove["h"] >= 44
    assert thumb["w"] >= 32 and thumb["h"] >= 32
    # The chip row sits above the input inside the composer, never outside it.
    assert row["b"] <= box["y"] + 1 and row["y"] >= form["y"] - 1
    assert row["x"] >= form["x"] - 1 and row["r"] <= form["r"] + 1
    # The input row is exactly what it was: the feature costs it no width.
    assert abs(box["w"] - idle_input["w"]) <= 1 and abs(box["x"] - idle_input["x"]) <= 1
    assert send["r"] <= viewport["width"] and send["b"] <= viewport["height"]
    # No horizontal page overflow with the chips present.
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # A long refusal wraps inside the composer instead of overflowing.
    page.unroute("**/pane/upload")
    page.route("**/pane/upload", lambda r: r.fulfill(status=415, json={"detail": "x" * 190}))
    _paste(page)
    err = _rect(page, "#attach-error")
    assert err["r"] <= viewport["width"] and err["x"] >= 0
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # The idle composer was not made taller by the feature's mere presence.
    assert idle["h"] > 0 and idle["h"] < 100


def test_idle_composer_height_is_unchanged_when_no_chip_exists(karaoke_app):
    harness = _app(karaoke_app, viewport=MOBILE)
    page = harness.page
    Uploads(page)
    before = _rect(page, "#pane-reply")
    _paste(page)
    expect(_chips(page)).to_have_count(1)
    assert _rect(page, "#pane-reply")["h"] > before["h"]
    _chips(page).first.locator(".attach-remove").click()
    expect(page.locator("#attach-row")).to_be_hidden()
    assert abs(_rect(page, "#pane-reply")["h"] - before["h"]) <= 1


# ---------------------------------------------------------------- real CSP


def test_the_chip_preview_decodes_under_the_real_index_csp(karaoke_app):
    """The harness serves static files bare; the real server sends READER_CSP
    on the index. Under THAT policy a blob: <img> needs img-src to allow it."""
    harness = _app(karaoke_app, csp=_server_csp())
    page = harness.page
    Uploads(page)
    _paste(page)
    expect(_chips(page)).to_have_count(1)
    page.wait_for_timeout(300)
    assert page.evaluate("window.__csp") == []
    assert page.evaluate("document.querySelector('.attach-thumb').naturalWidth") > 0
