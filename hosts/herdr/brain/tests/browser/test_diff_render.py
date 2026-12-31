"""P132-24 — structured per-file diff render in #files-diff (S1..S5).

The cockpit's «Cambios» view upgrades from the flat colored <pre> dump
to real diff rows: numeric old/new gutters matching DiffModel, 500-char
line wrap at both viewport classes, per-file diff on tap (?path=), a
visible localized truncation note and an honest error state that never
wipes the file chips. Zero boot-time fetches stay the harness contract
(`blocked_requests` empty is asserted by the karaoke_app teardown).

The harness's respond() map is keyed by (method, path) — it cannot hold
several payloads for /workspace/changes with different query shapes —
so this suite installs its own query-aware page route for that endpoint
and records every diff request URL it fulfils. The mock is path-aware
(it answers each ?path= with THAT file's diff only), so "renders ONLY
that file's diff" is proven by the client, not by a canned reply.

Run in its own process, never mixed with the unit/API suite.
"""

import re
from urllib.parse import parse_qs, urlsplit

VIEWPORT_PHONE = {"width": 390, "height": 844}
VIEWPORT_WIDE = {"width": 1280, "height": 800}

HERD = {
    "panes": [
        {
            "pane_id": "w1:p1", "agent": "opencode", "agent_status": "working",
            "title": "OC | repo uno", "cwd": "/repo/uno", "session_id": "ses_p1",
            "model": "claude-opus-5-5", "focused": True, "last_turn": None,
        },
    ],
    "peers": [],
}
VIEW = {
    "status": {
        "active": True, "pane_id": "w1:p1", "agent": "opencode",
        "agent_status": "working", "model": "claude-opus-5-5",
    },
    "screen": "$ pytest -q\n........",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}
CONVERSATION = {
    "pane_id": "w1:p1", "session_id": "ses_p1", "agent": "opencode",
    "turns": [
        {"role": "user", "text": "primera pregunta"},
        {"role": "assistant", "text": "primera respuesta del agente"},
    ],
    "window": 20,
}

DIFF_ONE = "\n".join([
    "diff --git a/src/one.py b/src/one.py",
    "index 1111111..2222222 100644",
    "--- a/src/one.py",
    "+++ b/src/one.py",
    "@@ -10,3 +10,4 @@ def one():",
    " context one",
    "-removed <img src=x onerror=alert(2)>",
    "+added <script>alert(3)</script>",
    "+second added",
    " tail ctx",
])

DIFF_TWO = "\n".join([
    "diff --git a/src/two.py b/src/two.py",
    "index 3333333..4444444 100644",
    "--- a/src/two.py",
    "+++ b/src/two.py",
    "@@ -1,2 +1,3 @@",
    " two ctx",
    "+two added",
])

DIFFS = {"src/one.py": DIFF_ONE, "src/two.py": DIFF_TWO}
BOTH = DIFF_ONE + "\n" + DIFF_TWO

ENTRIES = [
    {"path": "src/one.py", "status": "M"},
    {"path": "src/two.py", "status": "A"},
]
COMMITS = [
    {"sha": "abc1234", "author": "dev", "time": "1h ago", "message": "feat: x"},
]


def changes_payload(diff, *, truncated=False, path=None, available=True,
                    error=None, is_git_repo=True, ref=None, commits=()):
    payload = {
        "cwd": "/repo/uno", "available": available,
        "is_git_repo": is_git_repo, "entries": ENTRIES,
        "commits": list(commits), "diff": diff, "truncated": truncated,
        "ref": ref, "error": error,
    }
    if path is not None:
        payload["path"] = path
    return payload


class Http:
    """A non-default /workspace/changes answer (status, raw body or abort)."""

    def __init__(self, status=200, json=None, body=None, abort=False):
        self.status = status
        self.json = json
        self.body = body
        self.abort = abort


def per_file_answers(**overrides):
    """Handler: whole-diff aggregate, and a per-path answer that serves
    ONLY the requested file's diff (what the real backend does)."""

    def handler(query):
        path = (query.get("path") or [None])[0]
        if path is None:
            return overrides.get("aggregate") or changes_payload(BOTH)
        if path in overrides:
            return overrides[path]
        # Unknown path: git exits 0 with an empty diff (L2).
        return changes_payload(DIFFS.get(path, ""), path=path)

    return handler

def open_changes(h, handler, *, wait=True, viewport=VIEWPORT_PHONE, init_script=None):
    """Boot the app, open the Ficheros tab and tap «⎇ Cambios».

    ``handler(query)`` answers every /workspace/changes request with a
    payload dict (HTTP 200) or an ``Http``. Returns (page, diff_urls):
    diff_urls holds every request URL in order, fulfilled or not.
    ``viewport`` is applied after boot (the harness boots at Playwright's
    default size); ``init_script`` runs before every navigation of the
    page, so a suite can seed localStorage before the app reads it
    (P132-27 seeds the split preference this way).
    """

    h.respond("/herd", HERD)
    h.respond("/view", VIEW, query=("pane_id",))
    h.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    h.respond("/conversation", CONVERSATION, query=("pane_id",))
    h.respond("/call-history", {"turns": [], "has_more": False})
    h.respond("/calls", {"calls": []})
    h.respond("/conversation/w1%3Ap1/rendered", {"turns": []})
    h.respond("/pane/w1%3Ap1/mirror", {"text": "", "scrollback": []})
    h.respond("/workspace/tree", {"cwd": "/repo/uno", "tree": []},
              query=("pane_id", "depth"))
    diff_urls = []

    def _route_changes(route):
        diff_urls.append(route.request.url)
        answer = handler(parse_qs(urlsplit(route.request.url).query))
        if isinstance(answer, Http):
            if answer.abort:
                route.abort()
            elif answer.json is not None:
                route.fulfill(status=answer.status, json=answer.json)
            else:
                route.fulfill(status=answer.status, body=answer.body or "",
                              content_type="text/html")
        else:
            route.fulfill(status=200, json=answer)

    h.page.route(re.compile(r"/workspace/changes"), _route_changes)
    if init_script:
        h.page.add_init_script(init_script)
    page = h.load().page
    page.set_viewport_size(viewport)
    # Zero boot-time diff fetches: nothing asked for a diff yet.
    assert diff_urls == []
    page.locator("#tab-files").click()
    page.locator("#files-changes").click()
    if wait:
        page.wait_for_function(
            "() => document.querySelector('#files-diff-content').children.length > 0"
        )
    return page, diff_urls


def query_of(url):
    return parse_qs(urlsplit(url).query)


def content_text(page):
    return page.evaluate("() => document.getElementById('files-diff-content').textContent")


def row_count(page):
    return page.evaluate(
        "() => document.querySelectorAll('#files-diff-content .diff-row').length"
    )


def chip_names(page):
    return page.evaluate(
        """() => [...document.querySelectorAll(
            '#files-diff-files .files-diff-chip:not(.files-diff-back)')]
            .map(c => c.textContent)"""
    )


def tap_file(page, name):
    page.locator("#files-diff-files .files-diff-chip:not(.files-diff-back)",
                 has_text=name).click()


# ---- S1: structured rows with numeric data-old/data-new + textContent escaping


def test_s1_rows_match_diff_model_and_escape_html(karaoke_app):
    h = karaoke_app()
    page, diff_urls = open_changes(h, per_file_answers())

    # /workspace/changes fired exactly once, on the tap of «⎇ Cambios».
    assert len(diff_urls) == 1

    result = page.evaluate(
        """(diff) => {
            const parsed = window.DiffModel.parseUnifiedDiff(diff)
                .rows.filter(r => r.kind === 'add' || r.kind === 'del' || r.kind === 'ctx');
            const rows = [...document.querySelectorAll('#files-diff-content .diff-row')];
            return {
                expected: parsed.map(r => ({old: r.oldNo, new: r.newNo})),
                got: rows.map(r => ({
                    old: r.hasAttribute('data-old') ? Number(r.getAttribute('data-old')) : null,
                    new: r.hasAttribute('data-new') ? Number(r.getAttribute('data-new')) : null,
                })),
                gutters: rows.map(r => [...r.querySelectorAll('.diff-gutter')].map(g => g.textContent)),
                signs: rows.map(r => r.querySelector('.diff-sign').textContent),
                hunkRows: document.querySelectorAll('#files-diff-content .diff-line-hunk').length,
                headerRows: document.querySelectorAll('#files-diff-content .diff-line-header').length,
                scripts: document.querySelectorAll('#files-diff-content script').length,
                imgs: document.querySelectorAll('#files-diff-content img').length,
                handlers: document.querySelectorAll('#files-diff-content [onerror]').length,
                text: document.getElementById('files-diff-content').textContent,
            };
        }""",
        DIFF_ONE,
    )
    assert result["got"] == result["expected"]
    assert result["got"], "no structured diff rows rendered"
    # The visible gutters carry the same numbers as the data attributes.
    assert result["gutters"] == [
        ["10", "10"], ["11", ""], ["", "11"], ["", "12"], ["12", "13"],
    ]
    assert result["signs"] == [" ", "-", "+", "+", " "]
    assert result["hunkRows"] == 1
    assert result["headerRows"] == 4
    assert result["scripts"] == 0
    assert result["imgs"] == 0
    assert result["handlers"] == 0
    assert "<script>alert(3)</script>" in result["text"]
    assert "<img src=x onerror=alert(2)>" in result["text"]


# ---- S2: a 500-char unbroken line wraps at both viewport classes


def test_s2_long_line_wraps_without_widening_panel(karaoke_app):
    h = karaoke_app()
    long_line = "x" * 500
    diff = "\n".join([
        "diff --git a/src/long.txt b/src/long.txt",
        "rename from " + "h" * 500,  # a long meta/header line wraps too
        "--- a/src/long.txt",
        "+++ b/src/long.txt",
        "@@ -1,2 +1,2 @@",
        " " + long_line,
        "-short del",
        "+" + long_line,
    ])
    page, _ = open_changes(h, per_file_answers(aggregate=changes_payload(diff)))
    for size in (VIEWPORT_PHONE, VIEWPORT_WIDE):
        page.set_viewport_size(size)
        m = page.evaluate(
            """() => {
                const el = document.getElementById('files-diff-content');
                const box = el.getBoundingClientRect();
                const codes = [...el.querySelectorAll('.diff-code')];
                const long = codes.filter(c => c.textContent.length === 500);
                return {
                    sw: el.scrollWidth, cw: el.clientWidth,
                    longCount: long.length,
                    // The code cell stays inside the panel and spans
                    // several visual lines (it wrapped, it did not scroll).
                    insideRight: long.every(c => c.getBoundingClientRect().right <= box.right + 0.5),
                    wrapped: long.every(c =>
                        c.getBoundingClientRect().height >
                        2 * parseFloat(getComputedStyle(c).lineHeight)),
                    wrapStyle: getComputedStyle(long[0]).overflowWrap,
                    ws: getComputedStyle(long[0]).whiteSpace,
                    lig: getComputedStyle(long[0]).fontVariantLigatures,
                };
            }"""
        )
        assert m["cw"] > 0
        assert m["sw"] <= m["cw"], f"{size}: scrollWidth {m['sw']} > clientWidth {m['cw']}"
        assert m["longCount"] == 2
        assert m["insideRight"], size
        assert m["wrapped"], size
        assert m["wrapStyle"] == "anywhere"
        assert m["ws"] == "pre-wrap"
        assert m["lig"] == "none"


# ---- S3: tapping a file fetches ?path= and renders ONLY that file's diff


def test_s3_per_file_tap_fetches_path_and_back_restores_aggregate(karaoke_app):
    h = karaoke_app()
    page, diff_urls = open_changes(h, per_file_answers())

    assert chip_names(page) and len(chip_names(page)) == 2
    # No way back while the aggregate is showing.
    assert page.locator("#files-diff-files .files-diff-back").count() == 0

    tap_file(page, "src/two.py")
    page.wait_for_function(
        """() => document.querySelectorAll('#files-diff-content .diff-row').length === 2
            && document.getElementById('files-diff-content').textContent.includes('two added')"""
    )
    content = content_text(page)
    assert "src/one.py" not in content
    assert "one()" not in content  # file one's hunk heading never appears
    assert page.evaluate(
        "() => document.getElementById('files-diff-title').textContent"
    ) == "src/two.py"

    # The tap fetched the per-file endpoint with the encoded path.
    assert len(diff_urls) == 2
    assert "path=src%2Ftwo.py" in diff_urls[1]
    assert query_of(diff_urls[1])["path"] == ["src/two.py"]

    # The chips survive the per-file paint, plus a clean way back.
    assert len(chip_names(page)) == 2
    back = page.locator("#files-diff-files .files-diff-back")
    assert back.count() == 1
    assert back.is_visible()
    assert "Todos los ficheros" in back.text_content()

    # Switching files straight from the per-file view works and keeps
    # exactly one back chip.
    tap_file(page, "src/one.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('second added')"
    )
    assert "two added" not in content_text(page)
    assert page.locator("#files-diff-files .files-diff-back").count() == 1

    back.click()
    page.wait_for_function(
        """() => !document.querySelector('#files-diff-files .files-diff-back')
            && document.querySelectorAll('#files-diff-content .diff-row').length === 5"""
    )
    assert len(diff_urls) == 4
    assert "path" not in query_of(diff_urls[3])  # aggregate query, no path


def test_s3_tap_and_back_preserve_the_active_commit_ref(karaoke_app):
    """Inside a commit view a file tap re-requests under the same ref,
    and the way back returns to THAT commit's aggregate, not to the
    working tree."""
    h = karaoke_app()

    def handler(query):
        ref = (query.get("ref") or [None])[0]
        path = (query.get("path") or [None])[0]
        if path is not None:
            return changes_payload(DIFFS.get(path, ""), path=path, ref=ref,
                                   commits=COMMITS)
        return changes_payload(BOTH, ref=ref, commits=COMMITS)

    page, diff_urls = open_changes(h, handler)
    page.locator("#files-commit-bar .files-commit-chip", has_text="abc1234").click()
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent.includes('abc1234')"
    )
    assert query_of(diff_urls[1])["ref"] == ["abc1234"]

    tap_file(page, "src/two.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/two.py'"
    )
    tapped = query_of(diff_urls[2])
    assert tapped["path"] == ["src/two.py"]
    assert tapped["ref"] == ["abc1234"]
    assert tapped["pane_id"] == ["w1:p1"]

    page.locator("#files-diff-files .files-diff-back").click()
    page.wait_for_function(
        """() => !document.querySelector('#files-diff-files .files-diff-back')
            && document.getElementById('files-diff-title').textContent.includes('abc1234')"""
    )
    back = query_of(diff_urls[3])
    assert back["ref"] == ["abc1234"]
    assert "path" not in back
    assert row_count(page) == 5

    # A second per-file tap after coming back still carries the ref.
    tap_file(page, "src/one.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/one.py'"
    )
    assert query_of(diff_urls[4])["ref"] == ["abc1234"]


def test_s3_working_tree_taps_carry_no_ref(karaoke_app):
    h = karaoke_app()
    page, diff_urls = open_changes(h, per_file_answers())
    tap_file(page, "src/one.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/one.py'"
    )
    assert "ref" not in query_of(diff_urls[1])
    assert "repo" not in query_of(diff_urls[1])


# ---- S4: truncated payload renders a visible localized note


def test_s4_truncated_note_is_visible_next_to_the_content(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h, per_file_answers(aggregate=changes_payload(DIFF_TWO, truncated=True))
    )
    notice = page.locator("#files-diff-notice")
    assert notice.is_visible()
    text = notice.text_content().strip()
    # Localized (es default) and specific to the diff cap, not the generic
    # 64 KB file-read message.
    assert text == "Diff cortado por tamaño — falta el resto"
    placed = page.evaluate(
        """() => {
            const n = document.getElementById('files-diff-notice');
            const c = document.getElementById('files-diff-content');
            const nb = n.getBoundingClientRect();
            const cb = c.getBoundingClientRect();
            return {
                adjacent: n.nextElementSibling === c,
                above: nb.bottom <= cb.top + 1,
                sameColumn: Math.abs(nb.left - cb.left) < 16,
                w: nb.width, h: nb.height,
                status: document.getElementById('files-status').textContent,
            };
        }"""
    )
    assert placed["adjacent"] and placed["above"] and placed["sameColumn"]
    assert placed["w"] > 0 and placed["h"] > 0
    # The generic file-read "(64 KB)" copy no longer shadows the diff cap.
    assert "64 KB" not in placed["status"]


def test_s4_note_hidden_when_not_truncated_and_follows_per_file(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h,
        per_file_answers(**{
            "src/two.py": changes_payload(DIFF_TWO, path="src/two.py", truncated=True),
        }),
    )
    notice = page.locator("#files-diff-notice")
    assert not notice.is_visible()
    assert notice.text_content().strip() == ""

    # Per-file truncation shows the note too …
    tap_file(page, "src/two.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/two.py'"
    )
    assert notice.is_visible()
    assert "Diff" in notice.text_content()

    # … and a complete per-file diff clears it again.
    tap_file(page, "src/one.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/one.py'"
    )
    assert not notice.is_visible()


# ---- S5: honest error state keeps the file list intact


def test_s5_refused_path_shows_error_without_wiping_files(karaoke_app):
    h = karaoke_app()
    page, diff_urls = open_changes(
        h,
        per_file_answers(**{
            "src/two.py": changes_payload(
                None, available=False, path="src/two.py",
                error="the requested path escapes the workspace",
            ),
        }),
    )
    tap_file(page, "src/two.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('escapes the workspace')"
    )
    assert "No se pudo cargar el diff" in content_text(page)
    assert row_count(page) == 0
    assert not page.locator("#files-diff-notice").is_visible()

    # The file list survives intact: both chips + the way back, and
    # tapping the other file immediately re-fetches and renders.
    assert len(chip_names(page)) == 2
    assert page.locator("#files-diff-files .files-diff-back").count() == 1
    tap_file(page, "src/one.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('second added')"
    )
    assert len(diff_urls) == 3
    assert query_of(diff_urls[2])["path"] == ["src/one.py"]
    assert len(chip_names(page)) == 2


def test_s5_nonexistent_path_empty_diff_shows_honest_state(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h,
        per_file_answers(**{"src/two.py": changes_payload("", path="src/two.py")}),
    )
    tap_file(page, "src/two.py")
    page.wait_for_function(
        """() => document.getElementById('files-diff-content').textContent.length > 0
            && document.querySelectorAll('#files-diff-content .diff-row').length === 0"""
    )
    assert "Sin diff para este fichero" in content_text(page)
    # Not a crash page: the file list is still there.
    assert len(chip_names(page)) == 2


def test_s5_http_error_with_json_body_is_an_error_not_a_diff(karaoke_app):
    """A non-OK status whose body still parses as JSON (even one shaped
    like a success payload) must never paint as a diff."""
    h = karaoke_app()
    poisoned = changes_payload(DIFF_TWO, path="src/two.py")
    poisoned["detail"] = "boom internal"
    page, _ = open_changes(
        h, per_file_answers(**{"src/two.py": Http(500, json=poisoned)}),
    )
    tap_file(page, "src/two.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('No se pudo cargar el diff')"
    )
    assert "boom internal" in content_text(page)
    assert row_count(page) == 0
    assert "two added" not in content_text(page)
    assert len(chip_names(page)) == 2
    assert page.locator("#files-diff-files .files-diff-back").count() == 1


def test_s5_http_error_without_json_and_network_failure_are_readable(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(
        h,
        per_file_answers(**{
            "src/two.py": Http(502, body="<html>Bad gateway</html>"),
            "src/one.py": Http(abort=True),
        }),
    )
    tap_file(page, "src/two.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('No se pudo cargar el diff')"
    )
    assert "Bad gateway" not in content_text(page)  # raw HTML is never echoed
    assert len(chip_names(page)) == 2

    tap_file(page, "src/one.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-content').textContent.includes('No se pudo cargar el diff')"
    )
    assert row_count(page) == 0
    assert len(chip_names(page)) == 2


def test_s5_aggregate_http_error_with_json_body_is_an_error(karaoke_app):
    h = karaoke_app()
    poisoned = changes_payload(DIFF_ONE)
    poisoned["detail"] = "aggregate boom"
    page, _ = open_changes(
        h, lambda query: Http(503, json=poisoned), wait=False,
    )
    page.wait_for_function(
        "() => document.getElementById('files-status').textContent.includes('aggregate boom')"
    )
    assert page.locator("#files-diff-content .diff-row").count() == 0
    assert page.locator("#files-diff-content").text_content() == ""


# ---- DiffModel absent: degrade safely to plain colored text, never crash


def test_diff_model_absent_degrades_to_plain_text(karaoke_app):
    h = karaoke_app()
    page, _ = open_changes(h, per_file_answers())
    assert row_count(page) > 0  # structured while DiffModel is present
    page.evaluate("() => { delete window.DiffModel; }")
    assert page.evaluate("() => typeof window.DiffModel") == "undefined"
    # Reopen «Cambios» without it.
    page.locator("#files-changes").click()
    page.wait_for_function(
        """() => document.querySelectorAll('#files-diff-content .diff-row').length === 0
            && document.querySelectorAll('#files-diff-content .diff-line').length > 0"""
    )
    assert "second added" in content_text(page)
    assert not h.page_errors

    tap_file(page, "src/two.py")
    page.wait_for_function(
        "() => document.getElementById('files-diff-title').textContent === 'src/two.py'"
    )
    assert "two added" in content_text(page)
    assert row_count(page) == 0
    assert "second added" not in content_text(page)
    assert len(chip_names(page)) == 2
