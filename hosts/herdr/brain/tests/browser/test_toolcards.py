"""P132-43: V2 tool / thinking cards (Tarjetas V2) in #history-turns.

S1: an Edit card shows +N/−M counters, a status badge and sign-tinted diff rows,
    collapsed by default (aria-expanded="false") on a >= 44px tap target.
S2: a thinking part is a Disclosure collapsed by default (>= 44px); task cards
    carry the data-part-kind="task" / data-agent-id hook P132-49 will wire.
S3: cards are a sibling of .ht-text OUTSIDE .reader-content and
    reader.readableReplay is unchanged with them mounted (karaoke intact).
S4: history find over .ht-text keeps working with cards mounted.
S5: a turn without parts (or with card-less parts) renders byte-identically:
    zero .hturn-cards / .tcard nodes (the row HTML is pinned against the base
    commit 1f3194e7).

Every string of a part is transcript data: cards are built with
createElement/textContent only, and no card interaction sends anything.
"""

from __future__ import annotations

from playwright.sync_api import expect

HISTORY_QUERY = ("pane_id", "cursor", "limit")
CONVERSATION_QUERY = ("pane_id",)
CONVERSATION_PATH = "/conversation"
RENDERED_PATH = "/conversation/w1%3Ap1/rendered"
SESSION = "ses_hist0000000000000session"

MINUS = "\u2212"   # the dossier's +N/−M typography

AGENT = [{
    "pane_id": "w1:p1",
    "agent": "opencode",
    "agent_status": "working",
    "title": "OC | ToolCards",
    "cwd": "/repo",
    "session_id": SESSION,
    "focused": True,
    "last_turn": None,
}]

EDIT_PART = {
    "kind": "tool", "name": "Edit", "path": "src/app.py", "status": "done",
    "added": 3, "removed": 1,
    "lines": [
        {"sign": "ctx", "text": "def run():"},
        {"sign": "-", "text": "    return None"},
        {"sign": "+", "text": "    value = compute()"},
        {"sign": "+", "text": "    log(value)"},
        {"sign": "+", "text": "    return value"},
    ],
}
EDIT_ROWS = [
    ["diff-ctx", " def run():"],
    ["diff-del", "-    return None"],
    ["diff-add", "+    value = compute()"],
    ["diff-add", "+    log(value)"],
    ["diff-add", "+    return value"],
]
THINKING_PART = {"kind": "thinking", "text": "Primero reviso el módulo.\nLuego decido el parche."}
CARD_TEXT = "Listo: edité el módulo para devolver el valor calculado."

RENDERED_HTML = '<p>respuesta <span class="tts-sent" data-sent-idx="0">renderizada</span> segura</p>'

# S5 differential: the exact rows the base commit (1f3194e7) renders for these
# turns, captured by running this module against a scratch copy of the base.
PLAIN_TURNS = [
    {"role": "assistant", "text": "texto plano sin partes"},
    {"role": "user", "text": "hola"},
    {"role": "assistant", "text": "solo texto estructurado",
     "parts": [{"kind": "text", "text": "solo texto estructurado"}]},
    {"role": "assistant", "text": "parts vacío", "parts": []},
]
BASE_ROW_HTML = [
    '<div class="hturn assistant"><span class="ht-role">agente</span>'
    '<span class="ht-text">texto plano sin partes</span></div>',
    '<div class="hturn user"><span class="ht-role">tú</span>'
    '<span class="ht-text">hola</span></div>',
    '<div class="hturn assistant"><span class="ht-role">agente</span>'
    '<span class="ht-text">solo texto estructurado</span></div>',
    '<div class="hturn assistant"><span class="ht-role">agente</span>'
    '<span class="ht-text">parts vacío</span></div>',
]


def _part_turn(*parts, text=CARD_TEXT, role="assistant"):
    return {"role": role, "text": text, "parts": list(parts)}


def _history_page(turns):
    return {
        "pane_id": "w1:p1",
        "agent": "opencode",
        "session_id": SESSION,
        "title": "ToolCards",
        "turns": turns,
        "reason": None,
        "cursor": None,
        "has_more": False,
        "limit": 60,
    }


def _open_history(harness):
    harness.page.evaluate("() => window.openHistoryTab && window.openHistoryTab()")
    expect(harness.page.locator("#agent-panel")).to_be_visible()


def _harness(karaoke_app, turns, *, rendered=False):
    """History page for ``turns``; ``rendered`` also holds the glance's
    rendered snapshot so the assistant turn mounts a .reader-content card
    (the PN-07 route), the surface the cards must stay out of."""
    harness = karaoke_app()
    harness.respond("/herd", AGENT)
    harness.respond("/history", _history_page(turns), query=HISTORY_QUERY)
    if rendered:
        harness.respond(
            CONVERSATION_PATH,
            {
                "pane_id": "w1:p1",
                "agent": "opencode",
                "session_id": SESSION,
                "title": "ToolCards",
                "turns": turns,
                "window": 20,
            },
            query=CONVERSATION_QUERY,
        )
        harness.respond(
            RENDERED_PATH,
            {
                "pane_id": "w1:p1",
                "session_id": SESSION,
                "turns": [{
                    "turn_id": "t-p13243",
                    "role": "assistant",
                    "text": CARD_TEXT,
                    "html": RENDERED_HTML,
                    "map": None,
                }],
            },
            status=200,
        )
    harness.load()
    harness.page.set_viewport_size({"width": 390, "height": 844})
    return harness


# A card tap is read-only: nothing it does may reach the network. The harness
# fails closed on undeclared traffic, so an unmocked card request would land
# in blocked_requests.
def _assert_no_traffic(harness):
    assert not harness.blocked_requests, harness.blocked_requests[-3:]


def test_s1_edit_card_is_collapsed_with_counters_badge_and_tap_floor(karaoke_app):
    """S1: +N/−M counters, status badge, rows by sign, aria-expanded="false"
    and a >= 44px toggle at 390x844 and 1280x800."""
    harness = _harness(
        karaoke_app,
        [_part_turn(THINKING_PART, EDIT_PART, {"kind": "text", "text": CARD_TEXT})],
    )
    page = harness.page
    _open_history(harness)

    cards = page.locator("#history-turns .hturn .hturn-cards")
    expect(cards).to_have_count(1)
    card = cards.locator('.tcard[data-part-kind="tool"]')
    expect(card).to_have_count(1)
    expect(card).to_have_attribute("data-tool-name", "Edit")
    expect(card).to_have_attribute("data-status", "ok")
    toggle = card.locator(".tcard-toggle")
    expect(toggle).to_have_attribute("type", "button")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(card.locator(".tcard-name")).to_have_text("Edit")
    expect(card.locator(".tcard-summary")).to_have_text("src/app.py")
    expect(card.locator(".tcard-add")).to_have_text("+3")
    expect(card.locator(".tcard-del")).to_have_text(MINUS + "1")
    expect(card.locator(".tcard-status")).to_have_attribute("data-status", "ok")
    expect(card.locator(".tcard-status")).to_have_text("ok")
    body = card.locator(".tcard-body")
    expect(body).to_be_hidden()

    for width, height in ((390, 844), (1280, 800)):
        page.set_viewport_size({"width": width, "height": height})
        box = toggle.bounding_box()
        assert box is not None and box["height"] >= 44, f"tap target at {width}x{height}: {box}"
        assert box["width"] >= 44, f"tap target at {width}x{height}: {box}"

    page.set_viewport_size({"width": 390, "height": 844})
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(body).to_be_visible()
    expect(toggle).to_have_attribute("aria-controls", body.get_attribute("id"))
    rows = card.locator(".tcard-diff > span")
    expect(rows).to_have_count(len(EDIT_ROWS))
    assert rows.evaluate_all("els => els.map((e) => [e.className, e.textContent])") == EDIT_ROWS
    box = toggle.bounding_box()
    assert box["height"] >= 44, f"expanded tap target: {box}"

    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(body).to_be_hidden()
    _assert_no_traffic(harness)


def test_s1_status_badges_cover_running_failed_and_denied(karaoke_app):
    """S1: the badge reads running / ok / failed / denied; a non-diff tool has
    no counters and reveals its summary when expanded."""
    harness = _harness(karaoke_app, [_part_turn(
        {"kind": "tool", "name": "Bash", "summary": "sleep 1", "status": "running"},
        {"kind": "tool", "name": "Bash", "summary": "false", "status": "failed"},
        {"kind": "tool", "name": "Bash", "summary": "make check", "status": "denied"},
        {"kind": "tool", "name": "Write", "path": "docs/new.md", "status": "done", "added": 4, "removed": 0},
    )])
    page = harness.page
    _open_history(harness)

    cards = page.locator("#history-turns .hturn-cards")
    assert cards.locator(".tcard").evaluate_all("els => els.map((e) => e.dataset.status)") == [
        "running", "failed", "denied", "ok",
    ]
    assert cards.locator(".tcard-status").evaluate_all(
        "els => els.map((e) => [e.dataset.status, e.textContent])") == [
        ["running", "en curso"], ["failed", "falló"], ["denied", "denegado"], ["ok", "ok"],
    ]
    bash = cards.locator('.tcard[data-tool-name="Bash"]')
    expect(bash.locator(".tcard-counts")).to_have_count(0)
    expect(cards.locator('.tcard[data-tool-name="Write"] .tcard-add')).to_have_text("+4")
    expect(cards.locator('.tcard[data-tool-name="Write"] .tcard-del')).to_have_text(MINUS + "0")

    first = bash.nth(0)
    first.locator(".tcard-toggle").click()
    expect(first.locator(".tcard-body")).to_have_text("sleep 1")
    _assert_no_traffic(harness)


def test_s2_thinking_is_a_collapsed_disclosure(karaoke_app):
    """S2: thinking block as a Disclosure, collapsed by default, >= 44px."""
    harness = _harness(karaoke_app, [_part_turn(THINKING_PART, EDIT_PART)])
    page = harness.page
    _open_history(harness)

    card = page.locator('#history-turns .tcard[data-part-kind="thinking"]')
    expect(card).to_have_count(1)
    toggle = card.locator(".tcard-toggle")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(card.locator(".tcard-name")).to_have_text("Pensando")
    body = card.locator(".tcard-body")
    expect(body).to_be_hidden()
    box = toggle.bounding_box()
    assert box is not None and box["height"] >= 44, f"thinking tap target: {box}"

    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(body).to_be_visible()
    expect(card.locator(".tcard-text")).to_have_text(THINKING_PART["text"])

    # Cards follow the parts' order inside one sibling container.
    assert page.locator("#history-turns .hturn-cards .tcard").evaluate_all(
        "els => els.map((e) => e.dataset.partKind)") == ["thinking", "tool"]
    _assert_no_traffic(harness)


def test_s2_task_card_carries_the_subagent_hook(karaoke_app):
    """S2: data-part-kind="task" / data-agent-id hook for P132-49; ordinary
    tools never wear it."""
    harness = _harness(karaoke_app, [_part_turn(
        {"kind": "tool", "name": "Task", "summary": "explora el repo",
         "status": "running", "agent_id": "a1b2c3f"},
        {"kind": "tool", "name": "Read", "path": "docs/readme.md", "status": "done"},
    )])
    page = harness.page
    _open_history(harness)

    task = page.locator('#history-turns .tcard[data-part-kind="task"]')
    expect(task).to_have_count(1)
    expect(task).to_have_attribute("data-agent-id", "a1b2c3f")
    expect(task).to_have_attribute("data-tool-name", "Task")
    expect(task.locator(".tcard-name")).to_have_text("Subagente")
    expect(task.locator(".tcard-summary")).to_have_text("explora el repo")
    expect(page.locator("#history-turns .tcard").nth(1)).to_have_attribute("data-part-kind", "tool")
    expect(page.locator("#history-turns .tcard[data-agent-id]")).to_have_count(1)


def test_part_strings_render_as_text_never_markup(karaoke_app):
    """Transcript strings are data: no element, no handler, no script."""
    hostile = '<img src=x onerror="window.__p13243=1">'
    harness = _harness(karaoke_app, [_part_turn(
        {"kind": "tool", "name": hostile, "path": hostile, "status": "done",
         "added": 1, "removed": 0, "lines": [{"sign": "+", "text": hostile}]},
        {"kind": "thinking", "text": hostile},
    )])
    page = harness.page
    _open_history(harness)

    cards = page.locator("#history-turns .hturn-cards")
    expect(cards.locator("img, script, b, iframe, svg")).to_have_count(0)
    expect(cards.locator("[onerror], [onclick], [src]")).to_have_count(0)
    tool = cards.locator(".tcard").nth(0)
    expect(tool.locator(".tcard-name")).to_have_text(hostile)
    expect(tool.locator(".tcard-summary")).to_have_text(hostile)
    expect(tool.locator(".diff-add")).to_have_text("+" + hostile)
    expect(cards.locator(".tcard").nth(1).locator(".tcard-text")).to_have_text(hostile)
    assert page.evaluate("() => window.__p13243 || 0") == 0


def test_s3_cards_stay_outside_reader_content_and_replay_is_unchanged(karaoke_app):
    """S3: sibling of .ht-text inside .hturn, never inside .reader-content;
    reader.readableReplay is byte-identical with cards mounted, collapsed or
    expanded (karaoke intact)."""
    harness = _harness(
        karaoke_app,
        [_part_turn(THINKING_PART, EDIT_PART, {"kind": "text", "text": CARD_TEXT})],
        rendered=True,
    )
    page = harness.page
    _open_history(harness)

    row = page.locator("#history-turns .hturn")
    expect(row).to_have_count(1)
    expect(row).to_have_class("hturn assistant has-rendered")
    content = row.locator(".reader-content")
    expect(content).to_contain_text("respuesta renderizada segura")
    expect(row.locator(".ht-text")).to_be_hidden()
    expect(row.locator(".hturn-cards .tcard")).to_have_count(2)

    # Direct child of .hturn: after .ht-text, before the reader surface.
    assert row.evaluate("r => [...r.children].map((c) => c.className)") == [
        "ht-role", "ht-text", "hturn-cards", "reader-content",
    ]
    expect(page.locator("#history-turns .reader-content .hturn-cards, "
                        "#history-turns .reader-content .tcard")).to_have_count(0)
    # A card never receives a karaoke anchor.
    expect(row.locator(".hturn-cards [data-sent-idx]")).to_have_count(0)
    expect(content.locator(".tts-sent")).to_have_count(1)

    replay = """() => {
        const row = document.querySelector('#history-turns .hturn.has-rendered');
        const rc = row.querySelector('.reader-content');
        const cards = row.querySelector('.hturn-cards');
        const reader = Reader.createReader({fetch: () => Promise.resolve(), paneOf: () => null});
        const snap = (r) => JSON.stringify([r.rawText, r.sentences]);
        const take = () => ({
            // the production replay surface: sentence 0 and the whole turn
            rc: [snap(reader.readableReplay(rc, 0)), snap(reader.readableReplay(rc))],
            // a replay of the WHOLE row: only meaningful while cards collapse
            row: snap(reader.readableReplay(row, 0)),
        });
        const before = take();
        const next = cards.nextSibling;
        cards.remove();
        const without = take();
        row.insertBefore(cards, next);
        return {
            before, without, mountedAgain: take(),
            sentence: reader.readableReplay(rc, 0).rawText,
            whole: reader.readableReplay(rc).rawText,
        };
    }"""
    collapsed = page.evaluate(replay)
    # From the sentence-0 anchor on, the replay really read text (guards
    # against an all-empty comparison); the whole-turn replay adds the lead.
    assert collapsed["sentence"] == "renderizada segura", collapsed
    assert collapsed["whole"] == "respuesta renderizada segura", collapsed
    # Collapsed cards are invisible even to a replay of the whole row (the
    # reader skips buttons and hidden bodies).
    assert collapsed["before"] == collapsed["without"] == collapsed["mountedAgain"]

    page.locator("#history-turns .hturn-cards .tcard-toggle").evaluate_all("els => els.forEach((e) => e.click())")
    expect(page.locator('#history-turns .hturn-cards .tcard-toggle[aria-expanded="true"]')).to_have_count(2)
    expanded = page.evaluate(replay)
    # The reader surface is untouched in every state.
    assert expanded["before"]["rc"] == expanded["without"]["rc"] == expanded["mountedAgain"]["rc"]
    assert expanded["before"]["rc"] == collapsed["before"]["rc"]
    _assert_no_traffic(harness)


def test_s4_history_find_keeps_working_with_cards_mounted(karaoke_app):
    """S4: find paints marks only inside .ht-text and keeps the cards."""
    text = "Primero pienso, cambio uno; después ejecuto la herramienta, cambio dos."
    harness = _harness(karaoke_app, [
        _part_turn(THINKING_PART, EDIT_PART, {"kind": "text", "text": text}, text=text),
        {"role": "user", "text": "otro cambio del usuario"},
    ])
    page = harness.page
    _open_history(harness)
    expect(page.locator("#history-turns .hturn-cards .tcard")).to_have_count(2)

    search = page.locator("#history-find")
    search.fill("cambio")
    expect(page.locator("#history-find-count")).to_have_text("1 de 3")
    expect(page.locator("#history-turns mark.current")).to_have_text("cambio")
    expect(page.locator("#history-turns .ht-text mark")).to_have_count(3)
    expect(page.locator("#history-turns .hturn-cards mark")).to_have_count(0)
    first = page.locator("#history-turns .hturn").nth(0)
    expect(first.locator(".ht-text")).to_have_text(text)

    page.locator("#history-find-next").click()
    expect(page.locator("#history-find-count")).to_have_text("2 de 3")

    search.fill("")
    expect(page.locator("#history-turns mark")).to_have_count(0)
    expect(page.locator("#history-turns .hturn-cards .tcard")).to_have_count(2)
    expect(first.locator(".ht-text")).to_have_text(text)
    _assert_no_traffic(harness)


def test_s5_turn_without_parts_renders_byte_identical(karaoke_app):
    """S5: no parts, empty parts or text-only parts -> the exact base rows,
    zero .hturn-cards / .tcard nodes."""
    harness = _harness(karaoke_app, PLAIN_TURNS)
    page = harness.page
    _open_history(harness)

    rows = page.locator("#history-turns .hturn")
    expect(rows).to_have_count(len(PLAIN_TURNS))
    expect(page.locator("#history-turns .hturn-cards, #history-turns .tcard")).to_have_count(0)
    assert rows.evaluate_all("els => els.map((e) => e.outerHTML)") == BASE_ROW_HTML
    assert page.evaluate("() => typeof window.ToolCards") == "object"
    _assert_no_traffic(harness)


def test_cards_never_overflow_horizontally_at_phone_and_desktop(karaoke_app):
    """Long paths and long diff rows wrap inside the card; the page and the
    history scroller gain no horizontal overflow at 390x844 or 1280x800."""
    long_path = ("hosts/herdr/brain/src/herdr_brain/static/very/long/directory/"
                 "path/for/the/toolcards/overflow/probe/file_name.py")
    long_line = "x" * 220
    harness = _harness(karaoke_app, [_part_turn(
        {"kind": "tool", "name": "Edit", "path": long_path, "status": "done",
         "added": 1, "removed": 1,
         "lines": [{"sign": "-", "text": long_line}, {"sign": "+", "text": long_line}]},
    )])
    page = harness.page
    _open_history(harness)
    page.locator("#history-turns .tcard-toggle").click()
    expect(page.locator("#history-turns .tcard-body")).to_be_visible()

    overflow = """() => {
        const list = document.querySelector('#history-turns');
        return [
            document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
            list.scrollWidth > list.clientWidth + 1,
        ];
    }"""
    for width, height in ((390, 844), (1280, 800)):
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate(overflow) == [False, False], f"horizontal overflow at {width}x{height}"
