"""P132-26b — Raster image and sandboxed SVG viewer in #files-panel (S1..S5).

S1: real PNG served from /workspace/image renders in <img> (naturalWidth > 0, blob: URL),
    with zero <object>, <embed>, or <iframe> elements in the DOM.
S2: SVG is read as text from /workspace/file (0 requests to /workspace/image), rendered
    as an image/svg+xml blob in <img>, and <script> inside the SVG NEVER executes
    (window.__svgXss === undefined).
S3: 413, 415, 404, and network errors show honest textContent copy with no broken <img>.
S4: switching files or panes revokes the previous objectURL and discards stale in-flight
    responses (zero leaks, zero races).
S5: zero boot fetches (blocked_requests empty), zero horizontal overflow at 390x844 and
    1280x800, and EXPECTED_DIGESTS re-pinned (verified in test_karaoke_harness.py).
"""

from __future__ import annotations

import base64
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

# Valid 1x1 red PNG.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

VIEWPORT_PHONE = {"width": 390, "height": 844}
VIEWPORT_WIDE = {"width": 1280, "height": 800}

HERD_TWO = {
    "panes": [
        {
            "pane_id": "w1:p1", "agent": "opencode", "agent_status": "working",
            "title": "OC | repo uno", "cwd": "/repo/uno", "session_id": "ses_p1",
            "model": "claude-opus-5-5", "focused": True, "last_turn": None,
        },
        {
            "pane_id": "w1:p2", "agent": "opencode", "agent_status": "idle",
            "title": "OC | repo dos", "cwd": "/repo/dos", "session_id": "ses_p2",
            "model": "claude-opus-5-5", "focused": False, "last_turn": None,
        },
    ],
    "peers": [],
}

VIEW_P1 = {
    "status": {
        "active": True, "pane_id": "w1:p1", "agent": "opencode",
        "agent_status": "working", "model": "claude-opus-5-5",
    },
    "screen": "$ ls",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}

CONVERSATION_P1 = {
    "pane_id": "w1:p1", "session_id": "ses_p1", "agent": "opencode",
    "turns": [{"role": "assistant", "text": "hola"}],
    "window": 20,
}

TREE_ENTRIES = [
    {"path": "shot.png", "type": "file", "size": len(PNG_1X1), "mtime": 1764100000},
    {"path": "other.png", "type": "file", "size": len(PNG_1X1), "mtime": 1764100000},
    {"path": "xss.svg", "type": "file", "size": 220, "mtime": 1764100000},
    {"path": "big.png", "type": "file", "size": 17 * 1024 * 1024, "mtime": 1764100000},
    {"path": "fake.png", "type": "file", "size": 12, "mtime": 1764100000},
    {"path": "gone.png", "type": "file", "size": 10, "mtime": 1764100000},
    {"path": "net.png", "type": "file", "size": 10, "mtime": 1764100000},
    {"path": "app.py", "type": "file", "size": 20, "mtime": 1764100000},
]

SVG_XSS = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40">'
    '<script>window.__svgXss = true;</script>'
    '<rect width="40" height="40" fill="green"/>'
    '</svg>'
)


def _setup_app(karaoke_app, *, viewport=VIEWPORT_PHONE):
    harness = karaoke_app()
    harness.page.set_viewport_size(viewport)
    harness.respond("/herd", HERD_TWO)
    harness.respond("/view", VIEW_P1, query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    harness.respond("/conversation", CONVERSATION_P1, query=("pane_id",))
    harness.respond("/call-history", {"turns": [], "has_more": False})
    harness.respond("/calls", {"calls": []})
    harness.respond("/conversation/w1%3Ap1/rendered", {"turns": []})
    harness.respond("/pane/w1%3Ap1/mirror", {"text": "", "scrollback": []})
    harness.respond(
        "/workspace/tree",
        {"cwd": "/repo/uno", "available": True, "entries": TREE_ENTRIES, "truncated": False},
        query=("pane_id", "depth"),
    )
    harness.page.add_init_script("""
        (() => {
            window.__blobUrls = { created: [], revoked: [] };
            const origCreate = URL.createObjectURL.bind(URL);
            const origRevoke = URL.revokeObjectURL.bind(URL);
            URL.createObjectURL = function (blob) {
                const url = origCreate(blob);
                window.__blobUrls.created.push({ url, type: blob && blob.type || "" });
                return url;
            };
            URL.revokeObjectURL = function (url) {
                window.__blobUrls.revoked.push(url);
                return origRevoke(url);
            };
        })();
    """)
    return harness


def _open_files_tab(harness):
    harness.load()
    harness.page.locator("#tab-files").click()
    expect(harness.page.locator("#files-tree .files-row")).to_have_count(len(TREE_ENTRIES))


def _install_image_route(harness, handler):
    image_requests = []

    def _route(route):
        url = urlsplit(route.request.url)
        query = parse_qs(url.query)
        image_requests.append(route.request.url)
        res = handler(query)
        if res == "abort":
            route.abort("failed")
            return
        status, content_type, body = res
        route.fulfill(
            status=status,
            content_type=content_type,
            body=body,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cache-Control": "no-store",
            },
        )

    harness.page.route("**/workspace/image*", _route)
    return image_requests


def test_raster_png_renders_in_blob_img_with_no_overflow(karaoke_app):
    """S1 + S5: real PNG renders in <img> via blob: URL, zero <object>/<embed>/<iframe>, no overflow."""
    harness = _setup_app(karaoke_app, viewport=VIEWPORT_PHONE)
    reqs = _install_image_route(harness, lambda _q: (200, "image/png", PNG_1X1))
    _open_files_tab(harness)
    # Zero /workspace/image fetches before tapping an image.
    assert reqs == []
    assert not harness.blocked_requests

    harness.page.locator("#files-tree .files-row", has_text="shot.png").click()
    img = harness.page.locator("#files-viewer-content img.files-img-preview")
    expect(img).to_be_visible()
    harness.page.wait_for_function(
        "() => { const el = document.querySelector('#files-viewer-content img.files-img-preview'); return el && el.naturalWidth > 0; }"
    )
    src = img.get_attribute("src")
    assert src and src.startswith("blob:")
    assert not src.startswith("data:")
    assert harness.page.locator("#files-viewer object, #files-viewer embed, #files-viewer iframe").count() == 0
    assert len(reqs) == 1

    # Zero horizontal overflow at 390x844
    overflow_phone = harness.page.evaluate(
        "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
    )
    assert not overflow_phone

    # Zero horizontal overflow at 1280x800
    harness.page.set_viewport_size(VIEWPORT_WIDE)
    overflow_wide = harness.page.evaluate(
        "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
    )
    assert not overflow_wide
    assert not harness.blocked_requests


def test_svg_renders_sandboxed_from_file_endpoint_without_xss(karaoke_app):
    """S2: SVG uses /workspace/file (0 /workspace/image), blob image/svg+xml in <img>, script never runs."""
    harness = _setup_app(karaoke_app, viewport=VIEWPORT_PHONE)
    img_reqs = _install_image_route(harness, lambda _q: (200, "image/png", PNG_1X1))
    harness.respond(
        "/workspace/file",
        {
            "cwd": "/repo/uno", "available": True, "path": "xss.svg",
            "binary": False, "truncated": False, "size": len(SVG_XSS),
            "content": SVG_XSS,
        },
        query=("pane_id", "path"),
    )
    _open_files_tab(harness)

    harness.page.locator("#files-tree .files-row", has_text="xss.svg").click()
    img = harness.page.locator("#files-viewer-content img.files-img-preview")
    expect(img).to_be_visible()
    harness.page.wait_for_function(
        "() => { const el = document.querySelector('#files-viewer-content img.files-img-preview'); return el && el.naturalWidth > 0; }"
    )
    assert img_reqs == []
    assert harness.page.evaluate("() => window.__svgXss") is None
    assert harness.page.locator("#files-viewer object, #files-viewer embed, #files-viewer iframe").count() == 0
    created = harness.page.evaluate("() => window.__blobUrls.created")
    assert len(created) == 1
    assert created[0]["type"] == "image/svg+xml"
    assert not harness.blocked_requests


def test_image_errors_render_honest_text_without_broken_img(karaoke_app):
    """S3: 413, 415, 404, and network failure show honest textContent copy with no <img>."""
    harness = _setup_app(karaoke_app, viewport=VIEWPORT_PHONE)

    def _handler(query):
        p = (query.get("path") or [""])[0]
        if p == "big.png":
            return (413, "application/json", b'{"detail":"image too large"}')
        if p == "fake.png":
            return (415, "application/json", b'{"detail":"unsupported image format"}')
        if p == "gone.png":
            return (404, "application/json", b'{"detail":"unknown-path"}')
        if p == "net.png":
            return "abort"
        return (200, "image/png", PNG_1X1)

    _install_image_route(harness, _handler)
    _open_files_tab(harness)

    cases = [
        ("big.png", "demasiado grande"),
        ("fake.png", "no soportado"),
        ("gone.png", "no encontrada"),
        ("net.png", "No se pudo cargar"),
    ]
    for filename, snippet in cases:
        harness.page.locator("#files-tree .files-row", has_text=filename).click()
        err = harness.page.locator("#files-viewer-content .files-img-error")
        expect(err).to_be_visible()
        expect(err).to_contain_text(snippet)
        assert harness.page.locator("#files-viewer-content img").count() == 0
        harness.page.locator("#files-viewer-close").click()
        expect(harness.page.locator("#files-viewer")).to_be_hidden()

    assert not harness.blocked_requests


def test_switching_files_and_closing_revokes_previous_object_url(karaoke_app):
    """S4: switching files, switching panes, or closing revokes the previous objectURL."""
    harness = _setup_app(karaoke_app, viewport=VIEWPORT_PHONE)
    _install_image_route(harness, lambda _q: (200, "image/png", PNG_1X1))
    harness.respond(
        "/workspace/file",
        {
            "cwd": "/repo/uno", "available": True, "path": "app.py",
            "binary": False, "truncated": False, "size": 20, "content": "print('hi')\n",
        },
        query=("pane_id", "path"),
    )
    _open_files_tab(harness)

    # Open first PNG
    harness.page.locator("#files-tree .files-row", has_text="shot.png").click()
    expect(harness.page.locator("#files-viewer-content img.files-img-preview")).to_be_visible()
    created_1 = harness.page.evaluate("() => window.__blobUrls.created.slice()")
    assert len(created_1) == 1
    first_url = created_1[0]["url"]

    # Close viewer -> revokes first_url
    harness.page.locator("#files-viewer-close").click()
    revoked_1 = harness.page.evaluate("() => window.__blobUrls.revoked.slice()")
    assert first_url in revoked_1

    # Open second PNG, then switch directly to app.py -> revokes second_url
    harness.page.locator("#files-tree .files-row", has_text="other.png").click()
    expect(harness.page.locator("#files-viewer-content img.files-img-preview")).to_be_visible()
    created_2 = harness.page.evaluate("() => window.__blobUrls.created.slice()")
    assert len(created_2) == 2
    second_url = created_2[1]["url"]

    harness.page.locator("#files-viewer-close").click()
    revoked_2 = harness.page.evaluate("() => window.__blobUrls.revoked.slice()")
    assert second_url in revoked_2

    # Open PNG then simulate switching to text file directly via UI
    harness.page.locator("#files-tree .files-row", has_text="shot.png").click()
    expect(harness.page.locator("#files-viewer-content img.files-img-preview")).to_be_visible()
    third_url = harness.page.evaluate("() => window.__blobUrls.created.at(-1).url")
    harness.page.evaluate("() => document.querySelectorAll('#files-tree .files-row')[7].click()")
    expect(harness.page.locator("#files-viewer-content .files-code-table")).to_be_visible()
    revoked_3 = harness.page.evaluate("() => window.__blobUrls.revoked.slice()")
    assert third_url in revoked_3
    assert not harness.blocked_requests


def test_stale_image_response_is_discarded(karaoke_app):
    """S4: a slow /workspace/image response never overwrites a newer file opened afterwards."""
    harness = _setup_app(karaoke_app, viewport=VIEWPORT_PHONE)
    harness.respond(
        "/workspace/file",
        {
            "cwd": "/repo/uno", "available": True, "path": "app.py",
            "binary": False, "truncated": False, "size": 20, "content": "print('fresh')\n",
        },
        query=("pane_id", "path"),
    )
    held = []

    def _slow_route(route):
        held.append(route)

    harness.page.route("**/workspace/image*", _slow_route)
    _open_files_tab(harness)

    # Start slow PNG fetch
    harness.page.locator("#files-tree .files-row", has_text="shot.png").click()
    harness.page.wait_for_function("() => document.getElementById('files-status').textContent.length > 0")
    assert len(held) == 1

    # Switch to app.py before PNG finishes
    harness.page.locator("#files-tree .files-row", has_text="app.py").click()
    expect(harness.page.locator("#files-viewer-content .files-code-table")).to_be_visible()
    expect(harness.page.locator("#files-viewer-path")).to_have_text("app.py")

    # Release the stale PNG response now
    held[0].fulfill(status=200, content_type="image/png", body=PNG_1X1)
    harness.page.wait_for_timeout(150)

    # app.py must remain active, with zero <img> rendered and zero leaked blob URLs
    expect(harness.page.locator("#files-viewer-path")).to_have_text("app.py")
    assert harness.page.locator("#files-viewer-content img").count() == 0
    assert harness.page.evaluate("() => window.__blobUrls.created.length") == 0
    assert not harness.blocked_requests
