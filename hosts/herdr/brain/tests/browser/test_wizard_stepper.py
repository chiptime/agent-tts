"""PN-14: the wizard stepper in real Chromium at phone size (390×844).

The stepper's state machine (``static/dialogs.js`` ``wizardSession``)
already has a JS unit suite (``tests/js/dialogs.test.js``); these tests
drive the REAL page: what the stepper paints, its touch targets at
390×844, and the requests its buttons actually send. Dialog routes are
mocked here in-module (the browser conftest fails on any undeclared
request) and the ``/view`` payload carries synthetic wizard dialogs —
the same shapes the server derives from
``tests/fixtures/dialogs/claude-wizard*.txt`` (a ``1/2``/``2/2`` screen
marker becomes ``wizard: {step, steps}`` in ``DialogPayload.payload``,
``src/herdr_brain/dialogs/model.py:141-168``).

What each spec pins:

- S1 review then confirm: every step walked, the review sheet showing
  the collected answers, exactly one answer POST per path, and a double
  tap sends nothing more.
- S2 abort on drift: the 409 «changed» the server answers, or a new
  wizard step arriving without a send, paints the abort card with its
  status; nothing further is sent for the old dialog and nothing
  retries on its own.
- S3 Back and its reasons. PINNED PER THE CODE'S OWN CONTRACT: the
  milestone brief's S3 wording says Back «returns to the previous step
  with the answer kept», but the code never navigates steps — Back
  rewinds ONLY the current step's local marks (dialogs.js:563-575;
  unit-pinned in dialogs.test.js:448-471), and where there is nothing
  local to rewind it renders disabled with the reason as its title.
  See the contradiction notes in
  ``odd/tasks/pn-14-wizard-browser-harness.md``.
- S4 the submit row: with the step's answer still missing, tapping Next
  sends no POST and surfaces the «none selected» status; once the
  answer is valid it sends. The button is not literally ``disabled``
  in the DOM (app.js:4580-4585) — the product declines with a status
  message; second contradiction note in the milestone doc.
- S5 measured layout: ``boundingClientRect`` at 390×844 — controls
  inside the viewport, every tappable control at least 44×44 CSS px
  (the ``test_pn05_touch_targets.py`` rule, reused verbatim), and no
  horizontal overflow.
- S6 defects are reported, never hidden: the four probes PN-14 pinned
  as ``xfail(strict=True)`` — (a) the wizard multiselect's dead Submit
  walk-row, (b) a 409 on the wizard's FIRST step never painting the
  abort card, (c) Back staying disabled with a stale «nothing is
  marked» title after a local pick, and (d) a same-step re-read
  shipping a stale pick under the new fingerprint — lost their marker
  when PN-25 fixed the product; they now stand as ordinary tests
  asserting the fixed contract.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

VIEWPORT = {"width": 390, "height": 844}
PANE = "w1:p3"

HERD = [
    {
        "pane_id": PANE,
        "agent": "claude",
        "agent_status": "blocked",
        "title": "Claude | wizard",
        "cwd": "/repo",
        "session_id": "00000000-1111-2222-3333-444444444444",
        "focused": True,
        "last_turn": None,
    }
]

# A synthetic wizard step 1: a plain select the server would have read
# off fixtures/dialogs/claude-wizard-synthetic.txt ("1/2 Which fruit?").
SELECT_STEP1 = {
    "unread": False,
    "agent": "claude",
    "kind": "wizard_step",
    "wizard": {"step": 1, "steps": 2},
    "step": "1/2",
    "question": "Which fruit do you want?",
    "options": [
        {"label": "Manzana", "description": ""},
        {"label": "Pera", "description": ""},
    ],
    "fingerprint": "fp-wiz-1",
    "recipe": "keys",
}

# The last step as the server reads fixtures/dialogs/claude-wizard-multi-synthetic.txt
# ("2/2 Which toppings?"): three checkboxes plus the UNNUMBERED Submit
# walk-row (checked null) that is not a checkbox.
MULTI_STEP2 = {
    "unread": False,
    "agent": "claude",
    "kind": "multiselect",
    "wizard": {"step": 2, "steps": 2},
    "step": "2/2",
    "question": "Which toppings?",
    "options": [
        {"label": "Cheese", "checked": False},
        {"label": "Pepperoni", "checked": False},
        {"label": "Mushrooms", "checked": False},
        {"label": "Submit", "checked": None},
    ],
    "fingerprint": "fp-wiz-2",
    "recipe": "keys",
}

# The wizard chrome strings the page renders (the es dictionary is the
# source locale a fresh harness boot shows).
BACK_EMPTY_REASON = "No hay nada marcado en este paso."
BACK_SENT_REASON = (
    "Los pasos ya enviados no se pueden deshacer; "
    "Atrás solo limpia lo marcado en el paso actual."
)
NONE_SELECTED_STATUS = "Marca al menos una opción antes de enviar."
CHANGED_MESSAGE = (
    "El asistente cambió antes de terminar (la pantalla o los pasos "
    "difieren de lo revisado). No se envió nada más; mira la pantalla y "
    "responde al diálogo actual, o usa el teclado."
)
# PN-26: the honest review sheet (Edit only where it can) and the
# failed-send abort card.
EDIT_SENT_NOTE = "Los pasos ya enviados no se pueden editar."
SEND_FAILED_MESSAGE = (
    "La respuesta no se pudo enviar (error de red o del servidor). "
    "No se envió nada más; revisa la conexión y responde al diálogo "
    "actual, o usa el teclado."
)


def _view_for(structured):
    """The /view payload the PWA renders, blocked pane with a dialog."""
    question = structured["question"] if structured else ""
    return {
        "status": {
            "active": True, "pane_id": PANE, "agent": "claude",
            "agent_status": "blocked",
        },
        "screen": question,
        "transcript": None,
        "structured": structured,
        "pending": {
            "detected": bool(structured),
            "kind": "question" if structured else None,
            "excerpt": question or None,
        },
    }


def _load(karaoke_app, structured, answer=None, answer_status=200):
    """Boot the page with a wizard dialog on the blocked pane and the
    dialog routes this module needs registered in-module."""
    harness = karaoke_app()
    harness.respond("/herd", HERD)
    harness.respond("/view", _view_for(structured), query=("pane_id",))
    harness.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    if answer is not None:
        harness.respond(
            "/pane/dialog/answer", answer, method="POST", status=answer_status)
    harness.page.emulate_media(reduced_motion="reduce")
    harness.load()
    harness.page.set_viewport_size(VIEWPORT)
    return harness


def _answer_posts(harness):
    return [
        r for r in harness.requests
        if r.method == "POST" and urlsplit(r.url).path == "/pane/dialog/answer"
    ]


def _view_reads(harness):
    return [r for r in harness.requests if urlsplit(r.url).path == "/view"]


def _wait_for_view_reads(harness, minimum):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if len(_view_reads(harness)) >= minimum:
            return
        harness.page.wait_for_timeout(250)
    pytest.fail("the PWA never re-read /view")


def _tap_next_and_capture(page):
    with page.expect_request(
        lambda r: r.url.endswith("/pane/dialog/answer") and r.method == "POST"
    ) as captured:
        page.locator("button[data-wizard-next]").click()
    return captured.value


def _walk_to_step2(harness):
    """Step 1 picked and sent; the pane now shows the captured step 2."""
    page = harness.page
    page.locator('button[data-wizard-index="0"]').click()
    expect(page.locator('button[data-wizard-index="0"]')).to_have_attribute(
        "aria-current", "true")
    captured = _tap_next_and_capture(page)
    assert json.loads(captured.post_data) == {
        "pane_id": PANE, "fingerprint": "fp-wiz-1", "option": 0,
    }
    reads = len(_view_reads(harness))
    harness.respond("/view", _view_for(MULTI_STEP2), query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 2 de 2")
    return page


def _walk_to_review(harness):
    """Step 2 captured too; the review sheet is painted, nothing sent."""
    page = _walk_to_step2(harness)
    cheese = page.locator('button[data-wizard-index="0"]')
    pepperoni = page.locator('button[data-wizard-index="1"]')
    cheese.click()
    pepperoni.click()
    expect(cheese).to_have_attribute("aria-pressed", "true")
    expect(pepperoni).to_have_attribute("aria-pressed", "true")
    # The last step's Next only records the answer: no POST leaves.
    page.locator("button[data-wizard-next]").click()
    expect(page.locator("button[data-wizard-confirm]")).to_be_visible()
    return page


# ── S1: review then confirm, one answer ─────────────────────────────────


def test_review_shows_the_collected_answers_and_confirm_sends_once(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = harness.page

    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")
    page = _walk_to_review(harness)

    # The review sheet lists every collected answer in step order.
    answers = page.locator(".dlg-wizard-answer")
    expect(answers).to_have_count(2)
    expect(answers.nth(0)).to_contain_text("Paso 1 de 2 · Which fruit do you want?")
    expect(answers.nth(0)).to_contain_text("Manzana")
    expect(answers.nth(1)).to_contain_text("Paso 2 de 2 · Which toppings?")
    expect(answers.nth(1)).to_contain_text("Cheese, Pepperoni")
    expect(page.locator('button[data-wizard-edit="2"]')).to_be_visible()
    # PN-26 S1: a step already sent offers no Edit and says why.
    expect(page.locator('button[data-wizard-edit="1"]')).to_have_count(0)
    expect(answers.nth(0)).to_contain_text(EDIT_SENT_NOTE)

    # Confirm sends ONLY the pending last step, as the state machine
    # builds it — one synchronous double tap, one POST.
    with page.expect_request(
        lambda r: r.url.endswith("/pane/dialog/answer") and r.method == "POST"
    ) as captured:
        page.evaluate(
            "() => { const b = document.querySelector("
            "'button[data-wizard-confirm]'); b.click(); b.click(); }")
    assert json.loads(captured.value.post_data) == {
        "pane_id": PANE, "fingerprint": "fp-wiz-2", "choices": [0, 1],
    }

    # After the send the review is gone (waiting paints the progress
    # line alone); a late tap can only find nothing, and the periodic
    # re-reads of the SAME dialog never send again on their own.
    expect(page.locator("button[data-wizard-confirm]")).to_have_count(0)
    page.wait_for_timeout(300)
    page.evaluate(
        "() => document.querySelector('button[data-wizard-confirm]')?.click()")
    reads = len(_view_reads(harness))
    _wait_for_view_reads(harness, reads + 1)
    assert len(_answer_posts(harness)) == 2  # step-1 Next + the confirm

    # The dialog leaving the pane completes the wizard: the machine
    # resets and the plain dialog area hides. Still exactly two POSTs.
    reads = len(_view_reads(harness))
    harness.respond("/view", _view_for(None), query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)
    expect(page.locator("#dialog-buttons")).to_be_hidden()
    assert len(_answer_posts(harness)) == 2


# ── S2: the abort card on drift ──────────────────────────────────────────


def test_a_409_on_the_review_confirm_aborts_with_the_card_and_never_retries(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = _walk_to_review(harness)

    # The server refuses the pending last step with the 409 «changed».
    harness.respond(
        "/pane/dialog/answer",
        {"detail": "El diálogo cambió antes de responder; nada se envió."},
        method="POST", status=409,
    )
    with page.expect_request(
        lambda r: r.url.endswith("/pane/dialog/answer") and r.method == "POST"
    ) as captured:
        page.locator("button[data-wizard-confirm]").click()
    assert json.loads(captured.value.post_data) == {
        "pane_id": PANE, "fingerprint": "fp-wiz-2", "choices": [0, 1],
    }

    abort = page.locator(".dlg-wizard-abort")
    expect(abort).to_be_visible()
    expect(abort).to_contain_text("cambió")
    expect(abort).to_contain_text("No se envió nada más")
    expect(page.locator("#dialog-status")).to_have_text(CHANGED_MESSAGE)
    # The plain card keeps the dialog answerable exactly as before.
    expect(page.locator("#dialog-buttons button[data-index]")).to_have_count(4)
    expect(page.locator(".dlg-wizard-progress")).to_have_count(0)

    # Nothing more is sent for the old dialog, and re-reads never
    # retry on their own: the abort stands.
    posts = len(_answer_posts(harness))
    reads = len(_view_reads(harness))
    _wait_for_view_reads(harness, reads + 2)
    expect(abort).to_be_visible()
    assert len(_answer_posts(harness)) == posts
    expect(page.locator(".dlg-wizard-progress")).to_have_count(0)


def test_a_409_on_the_first_step_shows_the_abort_card(karaoke_app):
    harness = _load(
        karaoke_app, SELECT_STEP1,
        answer={"detail": "El diálogo cambió antes de responder; nada se envió."},
        answer_status=409,
    )
    page = harness.page
    page.locator('button[data-wizard-index="1"]').click()
    captured = _tap_next_and_capture(page)
    assert json.loads(captured.post_data) == {
        "pane_id": PANE, "fingerprint": "fp-wiz-1", "option": 1,
    }

    abort = page.locator(".dlg-wizard-abort")
    expect(abort).to_be_visible()
    expect(abort).to_contain_text("cambió")
    expect(page.locator("#dialog-status")).to_have_text(CHANGED_MESSAGE)


def test_a_new_step_without_a_send_aborts_mid_run_and_never_retries(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")

    # Drift the stepper itself sees: step 2 arrives with NO send ever
    # made. The abort card paints with its status; nothing was sent.
    reads = len(_view_reads(harness))
    harness.respond("/view", _view_for(MULTI_STEP2), query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)
    abort = page.locator(".dlg-wizard-abort")
    expect(abort).to_be_visible()
    expect(page.locator("#dialog-status")).to_have_text(CHANGED_MESSAGE)
    assert _answer_posts(harness) == []

    # It never retries on its own: further re-reads send nothing and
    # the abort card stays.
    _wait_for_view_reads(harness, reads + 2)
    expect(abort).to_be_visible()
    assert _answer_posts(harness) == []


# ── S3: Back and its reasons (the code's contract, see module docstring) ─


def test_back_disabled_on_a_pristine_step_shows_why_and_sends_nothing(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1)
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")

    back = page.locator("button[data-wizard-back]")
    expect(back).to_be_disabled()
    assert back.get_attribute("title") == BACK_EMPTY_REASON
    # A real tap on the disabled control sends nothing.
    back.click(force=True)
    page.wait_for_timeout(300)
    assert _answer_posts(harness) == []
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")


def test_back_after_local_marks_clears_only_the_current_step(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = harness.page

    row = page.locator('button[data-wizard-index="1"]')
    row.click()
    expect(row).to_have_attribute("aria-current", "true")
    # A local pick does not repaint the stepper: Back's enabled state
    # refreshes on the next render whose fingerprint changed (the
    # terminal redrew the dialog region).
    reads = len(_view_reads(harness))
    harness.respond(
        "/view", _view_for({**SELECT_STEP1, "fingerprint": "fp-wiz-1b"}),
        query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)
    back = page.locator("button[data-wizard-back]")
    expect(back).to_be_enabled()
    assert back.get_attribute("title") is None

    back.click()
    expect(row).not_to_have_attribute("aria-current", "true")
    page.wait_for_timeout(300)
    assert _answer_posts(harness) == []
    # Back never navigates steps: the SAME step stays on screen.
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")


def test_back_unlocks_right_after_a_local_pick(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1)
    page = harness.page
    row = page.locator('button[data-wizard-index="1"]')
    row.click()
    expect(row).to_have_attribute("aria-current", "true")
    # PN-25 S3: Back unlocks at once — the local pick refreshes Back in
    # place without waiting for any re-read.
    expect(page.locator("button[data-wizard-back]")).to_be_enabled()
    assert page.locator("button[data-wizard-back]").get_attribute(
        "title") is None


def test_back_disabled_after_a_sent_step_shows_the_sent_reason(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = _walk_to_step2(harness)

    back = page.locator("button[data-wizard-back]")
    expect(back).to_be_disabled()
    assert back.get_attribute("title") == BACK_SENT_REASON
    back.click(force=True)
    page.wait_for_timeout(300)
    # Only the step-1 send ever left; Back cannot un-send it.
    assert len(_answer_posts(harness)) == 1


# ── S4: the submit row holds until the step has an answer ────────────────


def test_the_submit_row_holds_until_the_step_has_an_answer(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 1})
    page = harness.page
    next_row = page.locator("button[data-wizard-next]")

    # The answer is missing: no POST on tap, the decline is announced.
    next_row.click()
    page.wait_for_timeout(400)
    assert _answer_posts(harness) == []
    expect(page.locator("#dialog-status")).to_have_text(NONE_SELECTED_STATUS)
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")

    # The step has a valid answer: the same row sends it.
    row = page.locator('button[data-wizard-index="1"]')
    row.click()
    expect(row).to_have_attribute("aria-current", "true")
    captured = _tap_next_and_capture(page)
    assert json.loads(captured.post_data) == {
        "pane_id": PANE, "fingerprint": "fp-wiz-1", "option": 1,
    }


# ── S5: measured phone layout at 390×844 ────────────────────────────────


def _measure_layout(page):
    """One settled frame: every visible wizard control with its
    boundingClientRect, plus the page's horizontal overflow — the
    measurement rule of tests/browser/test_pn05_touch_targets.py."""
    return page.evaluate(
        """() => {
          const visible = (el) => {
            const cs = getComputedStyle(el);
            const box = el.getBoundingClientRect();
            return cs.display !== 'none' && cs.visibility !== 'hidden'
              && box.width > 0 && box.height > 0;
          };
          const rect = (el) => {
            const b = el.getBoundingClientRect();
            return {label: (el.textContent || '').trim().slice(0, 18),
                    x: Math.round(b.x * 10) / 10,
                    y: Math.round(b.y * 10) / 10,
                    w: Math.round(b.width * 10) / 10,
                    h: Math.round(b.height * 10) / 10};
          };
          return {
            buttons: [...document.querySelectorAll('#dialog-buttons button')]
              .filter(visible).map(rect),
            chrome: [...document.querySelectorAll(
                '#dialog-buttons .dlg-wizard-progress, '
                + '#dialog-buttons .dlg-wizard-review, '
                + '#dialog-buttons .dlg-wizard-answer, '
                + '#dialog-buttons .dlg-wizard-abort')]
              .filter(visible).map(rect),
            overflowX: document.documentElement.scrollWidth,
            viewportW: window.innerWidth,
            viewportH: window.innerHeight,
          };
        }"""
    )


def _assert_phone_layout(boxes):
    assert boxes["viewportW"] == 390 and boxes["viewportH"] == 844, boxes
    assert boxes["buttons"], "no tappable wizard controls were measured"
    small = [b for b in boxes["buttons"] if b["w"] < 44 or b["h"] < 44]
    assert not small, f"{len(small)} control(s) below the 44 px floor: {small}"
    outside = [
        b for b in boxes["buttons"] + boxes["chrome"]
        if b["x"] < 0 or b["x"] + b["w"] > boxes["viewportW"]
        or b["y"] < 0 or b["y"] + b["h"] > boxes["viewportH"]
    ]
    assert not outside, f"{len(outside)} control(s) outside 390×844: {outside}"
    assert boxes["overflowX"] <= boxes["viewportW"], (
        f"horizontal overflow: scrollWidth {boxes['overflowX']} > 390")


def test_capture_state_measures_inside_the_phone_viewport(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1)
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")
    expect(page.locator("button[data-wizard-next]")).to_be_visible()
    _assert_phone_layout(_measure_layout(page))


def test_review_state_measures_inside_the_phone_viewport(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = _walk_to_review(harness)
    expect(page.locator("button[data-wizard-confirm]")).to_be_visible()
    _assert_phone_layout(_measure_layout(page))


def test_abort_state_measures_inside_the_phone_viewport(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = _walk_to_review(harness)
    harness.respond("/pane/dialog/answer", {"detail": "changed"},
                    method="POST", status=409)
    page.locator("button[data-wizard-confirm]").click()
    expect(page.locator(".dlg-wizard-abort")).to_be_visible()
    _assert_phone_layout(_measure_layout(page))


# ── S6: the defect, reported as a loud xfail ─────────────────────────────


def test_wizard_walk_row_matches_the_plain_cards_disabled_contract(karaoke_app):
    harness = _load(karaoke_app, MULTI_STEP2)
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 2 de 2")

    walk = page.locator('button[data-wizard-index="3"]')
    expect(walk).to_contain_text("Submit")
    box = walk.bounding_box()
    assert box and box["width"] >= 44 and box["height"] >= 44, (
        f"the walk-row misses the 44x44 floor: measured {box}")

    if not walk.is_disabled():
        # The defect, measured if it ever regresses: the enabled dead
        # row takes the tap and paints a false current mark the plain
        # card can never paint. PN-25 S4 renders the row disabled, so
        # this branch is skipped; a regression turns the tap evidence
        # into a loud failure with the measured rect.
        walk.click()
        expect(walk).to_have_attribute("aria-current", "true")
        pytest.fail(
            "the wizard walk-row renders enabled: measured "
            f"{box['width']}x{box['height']} at 390x844 on step 2/2 "
            "and the tap painted aria-current on it, while the plain "
            "card renders the same checked-null row disabled on purpose")

    # The fixed contract: the dead row is disabled, so no tap is
    # possible and no current mark ever lands on it.
    assert walk.is_disabled()
    expect(walk).not_to_have_attribute("aria-current", "true")


# The same-step stale-pick scenario (PN-14 same-step-stale-pick): a
# select step whose option list the model rewrites IN PLACE — the same
# question, the same step marker, a new fingerprint, and the operator's
# pick now living at a different index under a different name.
PROD_STEP_A = {
    "unread": False,
    "agent": "claude",
    "kind": "wizard_step",
    "wizard": {"step": 1, "steps": 2},
    "step": "1/2",
    "question": "Which environment do you target?",
    "options": [
        {"label": "Production", "description": ""},
        {"label": "Stage", "description": ""},
    ],
    "fingerprint": "fp-swap-a",
    "recipe": "keys",
}

PROD_STEP_B = {
    **PROD_STEP_A,
    "options": [
        {"label": "Stage_v2", "description": ""},
        {"label": "Production", "description": ""},
    ],
    "fingerprint": "fp-swap-b",
    "recipe": "keys",
}


def _label_at(payloads, fingerprint, option):
    """The label an option index names on the payload carrying that
    fingerprint — what a posted body actually told the server."""
    for payload in payloads:
        if payload["fingerprint"] == fingerprint:
            return payload["options"][option]["label"]
    return None


def test_a_same_step_repaint_with_new_options_never_ships_a_stale_pick(karaoke_app):
    harness = _load(karaoke_app, PROD_STEP_A, answer={"ok": True, "option": 0})
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")

    production = page.locator('button[data-wizard-index="0"]')
    production.click()
    expect(production).to_have_attribute("aria-current", "true")

    # The SAME step re-reads with the options swapped and a new
    # fingerprint: the refresh branch must not carry the local mark
    # over a screen whose options no longer name it.
    reads = len(_view_reads(harness))
    harness.respond("/view", _view_for(PROD_STEP_B), query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)

    # The rebuilt card paints NO mark: the stale pick is invisible...
    expect(page.locator('button[data-wizard-index="0"]')).not_to_have_attribute(
        "aria-current", "true")

    # ...yet whatever the next tap sends must still name the option
    # the operator picked, on the payload it references. Nothing
    # shipping at all is equally correct (the pick was reset).
    page.locator("button[data-wizard-next]").click()
    page.wait_for_timeout(400)
    posts = _answer_posts(harness)
    if not posts:
        return  # fixed: the stale pick was reset, the decline announced
    body = json.loads(posts[0].post_data)
    label = _label_at([PROD_STEP_A, PROD_STEP_B], body["fingerprint"],
                      body["option"])
    assert label == "Production", (
        "the stale pick ships silently: POST body "
        f"{body} resolves to {label!r} on fingerprint "
        f"{body['fingerprint']}, but the operator picked 'Production' "
        "(index 0 on fp-swap-a); the new screen names index 0 "
        "'Stage_v2'")


# ── PN-26 S1: Edit works where it can and is honest where it cannot ──────


def test_edit_then_next_returns_to_the_review_with_the_new_answer_and_no_post(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = _walk_to_review(harness)
    expect(page.locator('button[data-wizard-edit="2"]')).to_be_visible()

    # Edit returns to the last step's capture with its marks restored.
    page.locator('button[data-wizard-edit="2"]').click()
    expect(page.locator("button[data-wizard-confirm]")).to_have_count(0)
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 2 de 2")
    expect(page.locator('button[data-wizard-index="0"]')).to_have_attribute(
        "aria-pressed", "true")
    expect(page.locator('button[data-wizard-index="1"]')).to_have_attribute(
        "aria-pressed", "true")

    # The answer changes locally (Cheese off)…
    page.locator('button[data-wizard-index="0"]').click()
    expect(page.locator('button[data-wizard-index="0"]')).to_have_attribute(
        "aria-pressed", "false")

    # …and Next brings the review back with the updated answer, with
    # NO POST in between (only the step-1 send ever left).
    page.locator("button[data-wizard-next]").click()
    expect(page.locator("button[data-wizard-confirm]")).to_be_visible()
    answers = page.locator(".dlg-wizard-answer")
    expect(answers.nth(1)).to_contain_text("Pepperoni")
    expect(answers.nth(1)).not_to_contain_text("Cheese")
    assert len(_answer_posts(harness)) == 1


def test_a_sent_step_shows_the_note_and_no_edit_button(karaoke_app):
    harness = _load(karaoke_app, SELECT_STEP1, answer={"ok": True, "option": 0})
    page = _walk_to_review(harness)

    # Step 1 was sent (its POST left at the first Next): no Edit button,
    # the note in the page language instead.
    expect(page.locator('button[data-wizard-edit="1"]')).to_have_count(0)
    expect(page.locator(".dlg-wizard-answer").nth(0)).to_contain_text(
        EDIT_SENT_NOTE)
    # The unsent last step still offers Edit.
    expect(page.locator('button[data-wizard-edit="2"]')).to_be_visible()


# ── PN-26 S2: the raced accept shows the shipped label ──────────────────


def test_the_raced_accept_shows_the_shipped_label(karaoke_app):
    harness = _load(karaoke_app, PROD_STEP_A, answer={"ok": True, "option": 0})
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")

    production = page.locator('button[data-wizard-index="0"]')
    production.click()
    expect(production).to_have_attribute("aria-current", "true")

    # Hold the answer POST so the race is deterministic: while it is in
    # flight the step re-reads with swapped options, and only then does
    # the server accept what was posted.
    held = []
    page.route("**/pane/dialog/answer", lambda route: held.append(route))
    page.locator("button[data-wizard-next]").click()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not held:
        page.wait_for_timeout(100)
    assert held, "the answer POST never left"

    reads = len(_view_reads(harness))
    harness.respond("/view", _view_for(PROD_STEP_B), query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)
    # The re-seed happened under the POST: the screen shows the raced
    # options and the options-changed notice.
    expect(page.locator('button[data-wizard-index="0"]')).to_contain_text(
        "Stage_v2")

    # The server accepts what was posted; the machine moves to waiting.
    held[0].fallback()
    page.wait_for_timeout(300)

    reads = len(_view_reads(harness))
    harness.respond("/view", _view_for(MULTI_STEP2), query=("pane_id",))
    _wait_for_view_reads(harness, reads + 1)
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 2 de 2")
    page.locator('button[data-wizard-index="0"]').click()
    page.locator('button[data-wizard-index="1"]').click()
    page.locator("button[data-wizard-next]").click()
    expect(page.locator("button[data-wizard-confirm]")).to_be_visible()

    # The review shows the answer that actually shipped: the pick, with
    # its label on the options it was picked on — never the raced
    # screen's (re-seeded, empty) capture.
    answers = page.locator(".dlg-wizard-answer")
    expect(answers.nth(0)).to_contain_text("Production")
    expect(answers.nth(0)).not_to_contain_text("Stage_v2")


# ── PN-26 S3: a failed send says why ────────────────────────────────────


def test_a_failed_send_shows_the_failure_message(karaoke_app):
    harness = _load(
        karaoke_app, SELECT_STEP1, answer={"detail": "boom"},
        answer_status=500,
    )
    page = harness.page
    expect(page.locator(".dlg-wizard-progress")).to_have_text("Paso 1 de 2")
    page.locator('button[data-wizard-index="0"]').click()
    expect(page.locator('button[data-wizard-index="0"]')).to_have_attribute(
        "aria-current", "true")
    page.locator("button[data-wizard-next]").click()

    # The 500 is a failed send, not a dialog change: its own card, and
    # the status line agrees with it.
    abort = page.locator(".dlg-wizard-abort")
    expect(abort).to_be_visible()
    expect(abort).to_contain_text("no se pudo enviar")
    expect(abort).to_contain_text("No se envió nada más")
    expect(page.locator("#dialog-status")).to_have_text(SEND_FAILED_MESSAGE)
    assert len(_answer_posts(harness)) == 1
