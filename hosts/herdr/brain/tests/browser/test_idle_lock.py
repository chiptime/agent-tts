"""P132-65 — Idle Lock as a PAUSE cover (ADR 0007), proven in real Chromium.

Idle Lock is a polling pause, NEVER a security gate: after 30 visible
minutes without an interaction the 5 s state beat stops and a translucent
glass cover goes up; any tap, the Resume button, or simply coming back to
the foreground resumes and refreshes at once. Every assertion here is an
observable effect: computed CSS and ``boundingClientRect`` (S6), the
cover's class, and the ``/herd`` fetch counter of the isolated harness
(the beat). The 30 minutes never elapse for real — ``page.clock`` jumps
them, and each due timer fires at most once per jump, so a gated beat
provably costs zero fetches.
"""

from __future__ import annotations

import pytest

THIRTY_MIN_MS = 30 * 60 * 1000
MINUTE_MS = 60 * 1000

# The beat, counted: every /herd read goes through refreshState().
HERD_COUNT = "() => __karaokeHarness.fetchCalls.filter(p => p === '/herd').length"

# document.hidden flips BEFORE visibilitychange is dispatched; the stub
# lets one page play both sides of a real tab switch.
_HIDDEN_STUB = """
window.__idleHidden = %(initial)s;
Object.defineProperty(document, 'hidden', {
  get: () => window.__idleHidden, configurable: true,
});
Object.defineProperty(document, 'visibilityState', {
  get: () => (window.__idleHidden ? 'hidden' : 'visible'), configurable: true,
});
"""

_SET_HIDDEN = """
hidden => {
  window.__idleHidden = hidden;
  document.dispatchEvent(new Event('visibilitychange'));
}
"""

_COVER_SHOWN = "() => !document.getElementById('idle-cover').classList.contains('hidden')"

# Computed contract of the cover and of the content underneath it.
_GEOMETRY = """
() => {
  const cover = document.getElementById('idle-cover');
  const button = document.getElementById('idle-resume');
  const card = document.getElementById('idle-card');
  // The content underneath: the header and the cockpit panels are the
  // always-visible surfaces; main#conversation is the bottom sheet,
  // which is `visibility: hidden` WHENEVER IT IS CLOSED (baseline) —
  // so for it the proof is "the cover changed nothing", not "visible".
  const contentEls = [
    document.querySelector('header'),
    document.getElementById('cockpit-panels'),
    document.querySelector('main#conversation'),
  ];
  const cs = (el) => getComputedStyle(el);
  const rect = (el) => {
    const r = el.getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height };
  };
  const alpha = (bg) => {
    let m = /^rgba?\\(([^)]+)\\)$/.exec(bg);
    if (m) {
      const p = m[1].split(/[\\s,\\/]+/).filter(Boolean).map(Number);
      return p.length === 4 ? p[3] : 1;
    }
    m = /^color\\(srgb\\s+([\\d.]+)\\s+([\\d.]+)\\s+([\\d.]+)(?:\\s*\\/\\s*([\\d.]+))?\\)$/.exec(bg);
    if (m) return m[4] === undefined ? 1 : Number(m[4]);
    throw new Error('unparsed background ' + bg);
  };
  return {
    cover: {
      display: cs(cover).display,
      position: cs(cover).position,
      backdropFilter: cs(cover).backdropFilter || cs(cover).webkitBackdropFilter,
      backgroundAlpha: alpha(cs(cover).backgroundColor),
      ariaModal: cover.getAttribute('aria-modal'),
      rect: rect(cover),
    },
    card: rect(card),
    button: { ...rect(button), minHeight: cs(button).minHeight, text: button.textContent },
    title: document.getElementById('idle-title').textContent,
    note: document.getElementById('idle-note').textContent,
    content: contentEls.map((el) => ({
      tag: el.tagName.toLowerCase(),
      id: el.id,
      display: cs(el).display,
      visibility: cs(el).visibility,
      opacity: cs(el).opacity,
      rect: rect(el),
    })),
    viewport: { width: innerWidth, height: innerHeight },
  };
}
"""

VIEWPORTS = [
    pytest.param({"width": 390, "height": 844}, id="phone-390x844"),
    pytest.param({"width": 1280, "height": 800}, id="wide-1280x800"),
]


def _loaded(karaoke_app, *, hidden_at_boot=False, viewport=None):
    """A booted harness page under a controllable clock."""
    harness = karaoke_app()
    page = harness.page
    page.clock.install()
    page.add_init_script(_HIDDEN_STUB % {"initial": "true" if hidden_at_boot else "false"})
    if viewport:
        page.set_viewport_size(viewport)
    harness.load()
    page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/herd')")
    return harness, page


def _pause(page):
    page.clock.fast_forward(THIRTY_MIN_MS + 1000)
    assert page.evaluate(_COVER_SHOWN), "precondition: 30 visible minutes paused the app"


# ---- S1 + S6: the cover, the stopped beat, and the content that stays -----

@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_s1_s6_thirty_visible_minutes_pause_the_beat_under_a_translucent_cover(karaoke_app, viewport):
    _, page = _loaded(karaoke_app, viewport=viewport)
    assert not page.evaluate(_COVER_SHOWN), "a fresh visible tab is not paused"
    content_before = page.evaluate(_GEOMETRY)["content"]
    before_boot = page.evaluate(HERD_COUNT)
    assert before_boot > 0

    page.clock.fast_forward(THIRTY_MIN_MS + 1000)

    assert page.evaluate(_COVER_SHOWN), "S1: the cover is up after 30 visible minutes"
    g = page.evaluate(_GEOMETRY)
    vw, vh = g["viewport"]["width"], g["viewport"]["height"]

    # S6: a fixed, full-viewport glass layer that blurs and tints — the
    # content underneath is still laid out and painted.
    cover = g["cover"]
    assert cover["display"] == "flex"
    assert cover["position"] == "fixed"
    assert "blur(3px)" in cover["backdropFilter"], cover["backdropFilter"]
    assert 0 < cover["backgroundAlpha"] < 1, "translucent, never opaque"
    assert cover["ariaModal"] == "false", "not a modal lock: the content stays reachable"
    assert (cover["rect"]["x"], cover["rect"]["y"]) == (0, 0)
    assert (cover["rect"]["width"], cover["rect"]["height"]) == (vw, vh)

    # S6: the cover changes NOTHING about how the content is laid out or
    # painted — display, visibility, opacity and geometry are identical
    # to the instant before the cover went up (differential, so the
    # closed bottom sheet's baseline `visibility: hidden` is not mistaken
    # for a cover effect). And real content is rendered under the glass.
    assert g["content"] == content_before, "the cover altered the content underneath"
    header, panels, sheet = g["content"]
    assert header["tag"] == "header" and panels["id"] == "cockpit-panels"
    for visible in (header, panels):
        assert visible["display"] != "none", visible
        assert visible["visibility"] != "hidden", visible
        assert visible["opacity"] == "1", visible
        assert visible["rect"]["width"] > 0 and visible["rect"]["height"] > 0, visible
    for content in g["content"]:
        assert content["display"] != "none", "never display:none of the content: %s" % (content,)

    # The centered card and its >= 44px Resume button.
    card = g["card"]
    assert abs((card["x"] + card["width"] / 2) - vw / 2) <= 2, "the card is centered horizontally"
    assert abs((card["y"] + card["height"] / 2) - vh / 2) <= 2, "the card is centered vertically"
    assert card["width"] <= vw and card["height"] <= vh
    button = g["button"]
    assert button["minHeight"] == "44px"
    assert button["height"] >= 44 and button["width"] >= 44, button
    assert button["text"] == "Reanudar"
    assert g["title"] == "En pausa — toca para continuar"
    assert "en pausa" in g["note"].lower()

    # ADR 0007 / Salvedad #3: the copy never calls the pause a lock.
    copy_ = f"{g['title']} {g['note']} {button['text']}".lower()
    for word in ("bloque", "candado", "seguridad", "lock", "security", "acceso"):
        assert word not in copy_, f"the pause copy must not say {word!r}: {copy_}"

    # S1: the 5 s beat is stopped while paused. fast_forward fires each
    # due timer at most once: an ungated beat would read /herd once.
    before = page.evaluate(HERD_COUNT)
    page.clock.fast_forward(MINUTE_MS)
    assert page.evaluate(HERD_COUNT) == before, "no beat fetch while paused"
    assert page.evaluate(_COVER_SHOWN), "still paused: one jump is not an interaction"


# ---- S2: interaction resumes and the beat refreshes immediately ----------

def test_s2_the_resume_button_resumes_and_refreshes_the_beat_at_once(karaoke_app):
    _, page = _loaded(karaoke_app)
    _pause(page)
    before = page.evaluate(HERD_COUNT)

    page.locator("#idle-resume").click()

    assert not page.evaluate(_COVER_SHOWN), "S2: the cover is gone"
    # The refresh is synchronous with the tap: onResume runs inside the
    # pointerdown dispatch, before click() even returns.
    assert page.evaluate(HERD_COUNT) == before + 1, "S2: one immediate state refresh"

    # The timer re-armed behind the resume: 30 more visible minutes pause again.
    page.clock.fast_forward(THIRTY_MIN_MS - 1000)
    assert not page.evaluate(_COVER_SHOWN), "re-armed from the tap, not from the old due instant"
    page.clock.fast_forward(2000)
    assert page.evaluate(_COVER_SHOWN)


def test_s2_a_pointerdown_anywhere_on_the_cover_resumes(karaoke_app):
    _, page = _loaded(karaoke_app)
    _pause(page)
    before = page.evaluate(HERD_COUNT)

    # «toca para continuar»: the cover itself, away from the centered card.
    page.locator("#idle-cover").click(position={"x": 8, "y": 8})

    assert not page.evaluate(_COVER_SHOWN)
    assert page.evaluate(HERD_COUNT) == before + 1, "S2: the beat refreshed at once"


def test_s2_a_keydown_resumes(karaoke_app):
    _, page = _loaded(karaoke_app)
    _pause(page)
    before = page.evaluate(HERD_COUNT)

    page.keyboard.press("Shift")

    assert not page.evaluate(_COVER_SHOWN)
    assert page.evaluate(HERD_COUNT) == before + 1, "S2: the beat refreshed at once"


# ---- S3: a hidden tab NEVER shows the cover ------------------------------

def test_s3_a_tab_hidden_from_boot_never_shows_the_cover(karaoke_app):
    _, page = _loaded(karaoke_app, hidden_at_boot=True)
    assert not page.evaluate(_COVER_SHOWN)

    page.clock.fast_forward(THIRTY_MIN_MS + 5 * MINUTE_MS)

    assert not page.evaluate(_COVER_SHOWN), "S3: 35 hidden minutes never pause"
    assert page.evaluate("() => document.hidden") is True


def test_s3_hiding_clears_the_timer_so_it_never_fires_hidden(karaoke_app):
    _, page = _loaded(karaoke_app)

    # Visible and armed for 10 minutes, then the tab hides.
    page.clock.fast_forward(10 * MINUTE_MS)
    page.evaluate(_SET_HIDDEN, True)
    page.clock.fast_forward(THIRTY_MIN_MS + 5 * MINUTE_MS)
    assert not page.evaluate(_COVER_SHOWN), "S3: the armed timer was cleared on hide"

    # Back to the foreground: re-armed from now, the long absence is not idle time.
    page.evaluate(_SET_HIDDEN, False)
    page.clock.fast_forward(THIRTY_MIN_MS - 1000)
    assert not page.evaluate(_COVER_SHOWN), "A1: re-armed from the return"
    page.clock.fast_forward(2000)
    assert page.evaluate(_COVER_SHOWN), "and 30 fresh visible minutes still pause"


# ---- S4: returning to the foreground auto-resumes without a tap ---------

def test_s4_returning_to_the_foreground_auto_resumes_without_a_tap(karaoke_app):
    _, page = _loaded(karaoke_app)
    _pause(page)

    # The user switches away while paused, and comes back much later.
    page.evaluate(_SET_HIDDEN, True)
    assert page.evaluate(_COVER_SHOWN), "hiding changes nothing: still paused"
    page.clock.fast_forward(45 * MINUTE_MS)
    before = page.evaluate(HERD_COUNT)

    # Back — no pointerdown, no keydown anywhere.
    page.evaluate(_SET_HIDDEN, False)

    assert not page.evaluate(_COVER_SHOWN), "S4: auto-resumed on visibilitychange"
    assert page.evaluate(HERD_COUNT) > before, "S4: the beat refreshed at once on return"

    # Re-armed from now: the stale due instant does not re-pause immediately.
    page.clock.fast_forward(1000)
    assert not page.evaluate(_COVER_SHOWN)
    page.clock.fast_forward(THIRTY_MIN_MS)
    assert page.evaluate(_COVER_SHOWN), "30 fresh visible minutes pause again"
