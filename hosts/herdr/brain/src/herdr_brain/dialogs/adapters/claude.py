"""Claude Code dialogs: numbered prompts whose footer names the recipe.

The shapes this recognizer claims (each pinned by a synthesized
fixture in the same layout Claude draws):

- ``select`` — AskUserQuestion: options ``❯ 1. Label``, footer
  ``Enter to select · ↑/↓ to navigate · Esc to cancel``. The digit
  moves the pointer; Enter commits. Recipe: ``(digit, enter)``. A
  printed number of TWO OR MORE digits claims NO keys (S1): the key
  dialect is one key per digit, so the row is answered by the walk —
  the footer's own arrows plus Enter — never a multi-digit recipe the
  answer path would refuse with the 422 lie. A
  free-text row (``Type something.``, S3) is KEPT as an option with
  ``free_text=True`` whose digit alone focuses the   field — the answer
  is typed by the server's recipe, never committed on the digit. The
  word-form multiselect keeps its closed grammar (checkbox rows + one
  numbered submit row): a free-text row inside it still declines.
  The REAL v2.1.328+ shape (claude-single-v21328.txt, provenance.md,
  PC-07): the SAME footer under an ``Ask · <title>`` header frame,
  numbered rows whose descriptions ride on their OWN rows, no boxes
  and no submit row. The header is the frame this shape is claimed
  by (the legacy synthetic select shares the footer); its TEXT is
  not carried by the model — parity with the multi-v21328 header.
  Same ``(digit, enter)`` recipe; the free-text row (v2.1.328+ draws
  it WITHOUT the period, ``Type something else``) keeps the
  digit-only recipe.
- ``multiselect`` — AskUserQuestion with multiple selections allowed:
  checkbox rows plus one submit row, in THREE pinned shapes. The
  synthesized word-form (claude-multi-synthetic.txt): rows ``Empty
  checkbox``/``Filled checkbox`` (or the ``[ ]``/``[✔]`` glyph pair)
  with the NUMBERED ``Submit`` row, footer ``Space to select · Enter
  to submit · … · Esc to cancel``. The REAL v2.1.328 shape
  (claude-multi-v21328.txt, provenance.md): the single-select's OWN
  footer (``Enter to select · ↑/↓ to navigate · Esc to cancel``),
  ``[ ]``/``[✔]`` glyph rows with each description on its OWN row, and
  ONE UNNUMBERED submit row (``Submit``; ``Next`` on a wizard's
  intermediate step) closing the block — there the free-text row is a
  plain checkbox row (``4. [ ] Type something``) that the digit
  toggles like any box; no typing recipe is claimed for it. The REAL
  v2.1.345 shape (claude-multi-v21345.txt, provenance.md, PN-15): the
  tab-header chips are gone (the ``Ask · <title>`` header instead,
  parity with the single-select), the free-text row draws WITH its box
  (``4. [ ] Type something else``), and the footer names the toggle
  verb — ``↑/↓ to navigate · space to toggle · esc to cancel``. Both
  real shapes share the MEASURED recipe: the digit ALONE toggles its
  box (re-measured live on 2.1.345: pressing ``1`` flipped its own
  box); the pointer walks to the submit row and Enter commits there
  (verified in the harness's own key handler for 2.1.328). The
  fingerprint is taken over the region with pointer and checkbox state
  NORMALIZED — including the header tab chip the harness flips
  ``☐``→``☒`` when its question becomes answered mid-choreography: the
  answer flips boxes and moves the pointer on purpose, so the raw
  digest would falsify the race guard with the screen's own movements
  (state transitions are verified by re-reading).
- ``permission`` — the tool permission dialog: footer
  ``Tab to amend …`` (or a bare ``Esc to cancel`` under a
  "Do you want to" question). The digit alone commits — on the ONE-SHOT
  rows. The REAL v2.1.345 shape (claude-permission-v21345.txt,
  provenance.md, PN-15) draws FOUR rows, and the standing-policy
  consents (``Yes, and …``: a permanent path allowlist, a mode switch)
  carry NO digit and no button: one tap would change standing
  permissions or the session mode (the rule codex's persistent row and
  hermes's allowlist rows follow). Where the pointer stands ON a
  policy row, NO button is selected — a tap refreshes instead of
  walking into the grant.
- ``trust`` — the folder-trust prompt, TWO pinned shapes. The legacy
  numbered shape (claude-trust-synthetic.txt): ``Enter to confirm``
  footer under a "Do you trust" question, digit alone commits — older
  builds only. The REAL v2.1.345 shape (claude-trust-v21345.txt,
  provenance.md, PN-15): an ``Accessing workspace:`` header, TWO
  UNNUMBERED rows (``No, exit`` — the pointer's safe default — and
  ``Yes, I trust this folder``) under the exact footer pair ``enter to
  confirm · esc to cancel``. No digit is printed, so no digit is
  offered: the recipe is the walk (arrows + Enter), like kiro's trust.
  The footer pair alone marks the screen family-owned: a mutated or
  truncated trust frame declines — never the generic menu's
  fabricated Confirm/Cancel, which on the moved frame would grant
  trust.
- wizard steps — a ``1/2`` step marker above the question makes the
  same select shape a ``wizard_step`` (answering may advance).
- ``model_picker`` (parity-f7d S2) — the ``/model`` family, pinned by
  real reference captures (fixtures/dialogs/provenance.md):

  - the ``Select model`` list: numbered rows under the footer
    ``Enter to set as default · s to use this session only · Esc to
    cancel``. The rows ARE numbered, but a digit CONFIRMS and
    rewrites the default model (ADR 0009), so the options carry NO
    keys — the recipe is the footer's own arrows plus Enter, walked
    from the ``❯`` pointer.
  - the ``Switch model?`` confirmation Claude draws after the picker
    when the conversation is cached: a modal under the ``▔`` edge
    (NOT a ``─`` rule), rows ``1. Yes, switch to <model>`` /
    ``2. No, go back`` and NO key-hint footer. Same walk recipe; the
    list wraps, so both ends move.

A pointer sitting on a free-text row (``Type something.``) means the
field owns the keyboard and every digit becomes text — which is exactly
why the row is modelled ``free_text=True`` (S3): its digit recipe only
FOCUSES the field, and the typed answer rides the server's verified
typing recipe, never a digit commit.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..model import DialogOption, StructuredDialog, fingerprint_region
from .. import menu_hints
from ..numbered import (
    _SUBMIT_TAIL_ROW,
    collect_numbered_block,
    is_free_text_label,
    parse_option_row,
    question_above,
    split_checked,
    step_marker_above,
    strip_gutter,
)
from . import AdapterBase, dialog_region, footer_line

#: Claude's own footer words. ``Esc to cancel`` is the discriminator
#: that keeps this from claiming another harness's lookalike footer
#: (Muse's select footer ends ``Esc to interrupt`` and its digits move
#: a pointer under a live notes row).
_SELECT_FOOTER = re.compile(r"\benter to select\b.*\besc to cancel\b", re.IGNORECASE)
_PERMISSION_FOOTER = re.compile(r"\btab to amend\b", re.IGNORECASE)
_BARE_ESC_FOOTER = re.compile(r"^\s*esc to cancel\s*$", re.IGNORECASE)
_TRUST_FOOTER = re.compile(r"\benter to confirm\b", re.IGNORECASE)
_PERMISSION_QUESTION = re.compile(r"\bdo you want to\b", re.IGNORECASE)
_TRUST_QUESTION = re.compile(r"\bdo you trust\b", re.IGNORECASE)

#: The v2.1.345 folder-trust footer pair (the LIVE capture, PN-15): the
#: EXACT two-hint row — anything longer (the effort slider's ``Enter to
#: confirm`` fragment) or shorter is another screen's footer.
_TRUST_V2_FOOTER = re.compile(
    r"^enter to confirm\s*·\s*esc to cancel$", re.IGNORECASE
)

#: The live trust dialog's own frame: the workspace header, the two
#: UNNUMBERED rows (the pointer's safe default is ``No, exit``), and
#: the guide link row between the question paragraphs and the rows.
_TRUST_V2_HEADER = "Accessing workspace:"
_TRUST_V2_NO = "No, exit"
_TRUST_V2_YES = "Yes, I trust this folder"
_TRUST_V2_GUIDE_ROW = "Security guide"

#: How far above the rows the header may sit (the safety-check
#: paragraphs live between them; a bound, not a measurement).
_TRUST_V2_LOOKBACK = 15

#: A standing-policy consent row (PN-15, LIVE 2.1.345): ``Yes, and …``
#: names a change that outlives this one execution — a permanent
#: allowlist entry, a mode switch. Its digit is never offered: one tap
#: would change standing permissions (the rule codex's persistent row
#: and hermes's allowlist rows follow). The row stays displayed with
#: the stated cause; the answer travels through the remaining rows.
_POLICY_ROW = re.compile(r"^yes,\s+and\s+", re.IGNORECASE)

#: The multi-select footer: the SAME family rhythm as select but naming
#: space (the toggle key) and ``enter to submit`` — both phrases the
#: single-select footer never carries, so the two footers cannot be
#: confused in either direction.
_MULTI_FOOTER = re.compile(
    r"\bspace to select\b.*\benter to submit\b.*\besc to cancel\b", re.IGNORECASE
)

#: The v2.1.345 AskUserQuestion multi's own footer (the LIVE capture,
#: PN-15): the toggle verb instead of ``Enter to select`` — a phrase the
#: single-select footer never carries, so the two remain exclusive in
#: both directions. The 2.1.328 capture's footer (the single-select's
#: own) stays accepted beside it.
_MULTI_V2_FOOTER = re.compile(
    r"\bspace to toggle\b.*\besc to cancel\b", re.IGNORECASE
)

#: The v2.1.328+ single-select's header frame (``Ask · <title>``): the
#: one row that separates this shape from the legacy synthetic select,
#: which shares the footer. The title text stays on the screen — the
#: model does not carry it (parity with the multi-v21328 header).
_ASK_HEADER = re.compile(r"^Ask\s*·\s*(\S.*)$")

#: How far above the first option the ``Ask · `` header may sit (the
#: capture draws it three rows up; a bound, not a measurement — and
#: always inside the fingerprint region's lookback).
_ASK_HEADER_LOOKBACK = 8

#: The word-form checkbox glyphs Claude's TUI draws between the number
#: and the label (the ``[ ]``/``[✔]`` glyph pair is read by
#: :func:`~herdr_brain.dialogs.numbered.split_checked`).
_CHECKED_WORD = "filled checkbox"
_UNCHECKED_WORD = "empty checkbox"

#: The one row that submits a multi-select (muse draws the same tail
#: row: ``N. Submit answer (M checked)``).
_SUBMIT_ROW = re.compile(r"^submit$", re.IGNORECASE)

#: Pointer glyphs the family draws on the highlighted row.
_POINTER_GLYPHS = "❯›>→►▸"

#: A step marker the stepper can trust (S4): ``N/M`` with a sane ratio.
#: Anything else keeps today's model (marker string, no step metadata)
#: and the PWA renders the dialog as a plain one.
_STEP_META = re.compile(r"^(\d{1,2})/(\d{1,2})$")


def _step_meta(marker: str) -> Tuple[Optional[int], Optional[int]]:
    """``"1/2"`` → ``(1, 2)``; every other shape → ``(None, None)``."""
    match = _STEP_META.match(marker)
    if not match:
        return None, None
    step, total = int(match.group(1)), int(match.group(2))
    if step < 1 or total < 1 or step > total:
        return None, None
    return step, total


#: The ``/model`` list's own footer words (the real capture's, verbatim
#: in the phrases that pin the family): ``Enter`` sets the DEFAULT and
#: ``s`` is the session-only verb — neither word appears in any other
#: Claude footer this recognizer knows.
_MODEL_LIST_FOOTER = re.compile(
    r"\benter to set as default\b.*\bs to use this session only\b"
    r".*\besc to cancel\b",
    re.IGNORECASE,
)

#: The confirmation's own title and row shapes. The list WRAPS, and the
#: modal edge is ``▔`` — a ``─`` rule is another widget.
_SWITCH_TITLE = "Switch model?"
_SWITCH_YES_PREFIX = "Yes, switch to "
_SWITCH_NO_LABEL = "No, go back"

#: How many rows above row 1 the ``▔`` modal edge may sit (prose
#: paragraphs plus wrapped label rows; a bound, not a measurement).
_SWITCH_EDGE_LOOKBACK = 10

#: How many continuation rows row 1's label may wrap onto.
_MAX_WRAPPED_ROWS = 3


def _row_recipe(number: str, label: str, suffix: Tuple[str, ...]) -> Tuple[str, ...]:
    """One numbered row's HONEST recipe (S1).

    The key dialect sends ONE key per digit (``herdr.py``: a digit is
    ONE key, never a multi-digit number — the tenth option stays out of
    reach of a digit recipe), so a row whose printed number has two or
    more digits claims NO keys: the dialog's own arrows plus Enter
    answer it by the walk, and the answer path refuses it honestly
    rather than minting a recipe it would refuse with the 422 lie
    "Esa opción no está en este diálogo". A single-digit row keeps the
    exact printed recipe; a free-text row's digit alone focuses the
    field (S3), and a multi-digit free-text row claims no digit at all.
    """
    if len(number) > 1:
        return ()
    if is_free_text_label(label):
        return (number,)
    return (number, *suffix)


def _family_option(
    number: str, label: str, suffix: Tuple[str, ...], permission: bool
) -> DialogOption:
    """One family row → its option.

    On permission dialogs a standing-policy row (``Yes, and …``, the
    LIVE 2.1.345 grammar) carries NO keys and states the cause — the
    digit would change standing permissions or the session mode.
    Everything else keeps the exact printed recipe.
    """
    if permission and _POLICY_ROW.match(label):
        return DialogOption(label=label, keys=(), unavailable_reason="policy_row")
    return DialogOption(
        label=label,
        keys=_row_recipe(number, label, suffix),
        free_text=is_free_text_label(label),
    )

# ---------------------------------------------------------------------------
# The LAST-RESORT generic menu (S11): the full-screen pickers no specific
# grammar owns — the /config panel, /rewind, the resume picker, whatever
# Claude ships next. The screen NAMES ITS OWN KEYS in its tail footer; the
# grammar up-levels exactly those hints plus nothing (never a digit,
# ADR 0009 — the ban lives in menu_hints.menu_key_for).
# ---------------------------------------------------------------------------

#: How far above the footer a ``─`` rule / box border may open the
#: region: generous for a tall picker, bounded so a borderless buffer
#: can't be claimed unboundedly (ref claude/region-top.ts:30).
_REGION_SCAN_WINDOW = 30

#: How far above the footer a ``▔`` MODAL EDGE may open the region: the
#: tall /config panel puts its edge rows above any rule in reach.
_MODAL_EDGE_WINDOW = 60

#: A modal edge: ``▔`` from the row start, optionally one label spliced
#: in between ``▔`` runs, closed by ``▔`` again (ref claude/region-top.ts).
_MODAL_EDGE = re.compile(r"^▔+(?:\s+\S.*?\s+▔+)?$")

#: Every edge in the capture corpus spans the pane; a short ``▔`` run
#: inside prose is not an edge.
_MODAL_EDGE_MIN_WIDTH = 8

#: The window a live composer's shape may sit in: Claude paints its
#: input box as a ``─`` rule / ``❯`` draft row / ``─`` rule sandwich
#: right above the statusline (real capture claude-live-composer.txt,
#: from claude-lab--statusline-3row--w82). A modal owns the tail
#: instead, so this shape under a hint-like footer is a PROMPT screen,
#: never a menu — claiming one would put fake buttons under a live
#: composer.
_BOX_WINDOW = 8

#: The one pointer row shape the live box paints (the draft prompt).
_BOX_PROMPT = "❯"


def _is_rule(text: str) -> bool:
    """A ``─`` rule row: rule glyphs only, spanning the screen."""
    stripped = text.strip()
    return len(stripped) >= 8 and set(stripped) == {"─"}


def _is_box_border(text: str) -> bool:
    """A closed BOX border row (corners or side walls), not a rule."""
    stripped = text.strip()
    if len(stripped) < 4 or any(ch not in "─│┃╭╮╰╯├┤╋┬┴" for ch in stripped):
        return False
    return any(ch in "│┃╭╮╰╯├┤╋┬┴" for ch in stripped)


def _strip_ansi_width(text: str) -> int:
    """The row's terminal width. Fixtures are ANSI-stripped and the
    captures carry one-column glyphs, so ``len`` is the width."""
    return len(text.rstrip())


class ClaudeAdapter(AdapterBase):
    agent = "claude"

    def detect(self, lines: List[str], styled) -> Optional[StructuredDialog]:
        dialog = self._families(lines)
        if dialog is not None:
            return dialog
        return self._generic_menu(lines)

    def _families(self, lines: List[str]) -> Optional[StructuredDialog]:
        footer = footer_line(lines)
        block = collect_numbered_block(lines)
        if block is None:
            # v2.1.328's own-row layout ends every default run early:
            # the claims left are the real multiselect shape, the
            # real single-select shape, and the real v2.1.345 trust
            # dialog, which carry their own (much stricter) frames.
            return (
                self._multiselect_v2(footer, lines)
                or self._select_v2(footer, lines)
                or self._trust_v2(footer, lines)
            )
        first, last, rows = block

        picker = self._model_picker(lines, footer, block)
        if picker is not None:
            return picker

        if _MULTI_FOOTER.search(footer):
            return self._multiselect(footer, lines, first, rows)
        if _SELECT_FOOTER.search(footer):
            # The v2.1.328 multi prints the SELECT's own footer, and its
            # own-row descriptions are OPTIONAL: without them the default
            # block exists and the legacy path below would misread the
            # screen as a select (digit+enter would commit one "answer").
            # The real shapes are tried first; box rows that failed both
            # are another version's multi, or a truncated one — fail
            # closed, never a select guess.
            multi = self._multiselect_v2(footer, lines)
            if multi is not None:
                return multi
            single = self._select_v2(footer, lines)
            if single is not None:
                return single
            if any(_checkbox_state(row[1])[1] is not None for row in rows):
                return None
            kind = "select"
            suffix = ("enter",)
        elif _PERMISSION_FOOTER.search(footer) or (
            _BARE_ESC_FOOTER.match(footer)
            and _PERMISSION_QUESTION.search("\n".join(lines[:first]))
        ):
            kind = "permission"
            suffix = ()
        elif _TRUST_FOOTER.search(footer) and _TRUST_QUESTION.search(
            "\n".join(lines[:first])
        ):
            kind = "confirm"
            suffix = ()
        else:
            return None

        question = question_above(lines, first)
        if not question:
            return None
        step = step_marker_above(lines, first)
        step_number, step_total = _step_meta(step)
        # S3: the select family keeps the free-text rows of the block —
        # re-collect with them counted as rows instead of block-enders.
        # The multiselect above keeps the default (its closed checkbox
        # grammar pins nothing about a free-text row's glyph there).
        free_block = collect_numbered_block(lines, keep_free_text=True)
        if free_block is not None:
            first, _last, rows = free_block
        # PN-15 (LIVE 2.1.345): the pointer standing ON a standing-policy
        # consent row selects NO button — a walk that committed there
        # would grant the standing change. A tap refreshes instead.
        selected = next(
            (position for position, row in enumerate(rows) if row[3]), None
        )
        if (
            kind == "permission"
            and selected is not None
            and _POLICY_ROW.match(rows[selected][1])
        ):
            selected = None
        return StructuredDialog(
            agent=self.agent,
            kind="wizard_step" if (step and kind == "select") else kind,
            question=question,
            options=tuple(
                _family_option(number, label, suffix, kind == "permission")
                for number, label, _description, _pointed in rows
            ),
            fingerprint=fingerprint_region(dialog_region(lines, first)),
            hint=footer,
            step=step,
            step_number=step_number,
            step_total=step_total,
            # S1: the select's own footer names the arrows and Enter, so
            # the walk facts ride the model — the keys-less multi-digit
            # rows stay answerable by the guard's walk. The permission
            # and confirm kinds keep their digit-commit recipe and carry
            # no walk facts.
            nav_keys=("up", "down") if kind == "select" else (),
            commit_keys=("enter",) if kind == "select" else (),
            selected=selected,
        )

    def _multiselect(
        self, footer, lines, first, rows
    ) -> Optional[StructuredDialog]:
        """The checkbox shape — fail-closed unless EVERY row is a
        checkbox or the one trailing Submit row."""
        question = question_above(lines, first)
        if not question:
            return None

        options: List[DialogOption] = []
        boxes = 0
        submit = False
        for number, label, description, _pointed in rows:
            # A wide gap after the glyph would split the label from its
            # own description: the checkbox state belongs to the whole
            # row, so the parts are read as one.
            text = f"{label} {description}".strip() if description else label
            clean, checked = _checkbox_state(text)
            if checked is None:
                if submit or not options or not _SUBMIT_ROW.match(clean):
                    # Neither a checkbox nor the single trailing submit
                    # row: another widget's shape, never a guess.
                    return None
                submit = True
                options.append(DialogOption(label=clean, keys=()))
            else:
                if submit:
                    return None  # nothing rides below the submit row
                boxes += 1
                options.append(
                    DialogOption(
                        label=clean,
                        keys=_row_recipe(number, clean, ()),
                        checked=checked,
                        unavailable_reason="unsupported_checkbox" if len(number) > 1 else "",
                    )
                )
        if boxes < 2 or not submit:
            return None

        # A multi-select step of a wizard keeps its answering kind and
        # gains the marker + stepper metadata (S4): the PWA drives it
        # with the same choices path, one step at a time.
        step = step_marker_above(lines, first)
        step_number, step_total = _step_meta(step)
        return StructuredDialog(
            agent=self.agent,
            kind="multiselect",
            question=question,
            options=tuple(options),
            fingerprint=fingerprint_region(
                _state_normalized(dialog_region(lines, first))
            ),
            hint=footer,
            step=step,
            step_number=step_number,
            step_total=step_total,
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=next(
                (position for position, row in enumerate(rows) if row[3]), None
            ),
        )

    def _multiselect_v2(
        self, footer, lines
    ) -> Optional[StructuredDialog]:
        """The REAL v2.1.328 multi-select (the LIVE capture pinned by
        fixtures/dialogs/claude-multi-v21328.txt, provenance.md): the
        single-select's OWN footer, ``[ ]``/``[✔]`` glyph rows with each
        description on its OWN row, and ONE unnumbered submit row
        (``Submit``; ``Next`` on a wizard's intermediate step) closing
        the block.

        Fail-closed: the footer gate is the select's own phrase, the
        block must come from the own-row-description collector, every
        numbered row must carry a box (the ``Type something`` input row
        draws one too), and exactly one unnumbered submit tail may
        close it. A partial shape declines — never a select guess, and
        never a loan of the legacy word-form grammar.

        The measured recipe (the harness's own key handler, read from
        the installed 2.1.328 build; the digit toggle re-measured LIVE
        on 2.1.345, PN-15): the digit ALONE toggles its box wherever
        the pointer stands; ↓ from the last option focuses the submit
        row and Enter commits there — the same walk the guard drives
        for the legacy shape, so this model feeds the existing
        ``choices`` choreography unchanged.
        """
        if not (_SELECT_FOOTER.search(footer) or _MULTI_V2_FOOTER.search(footer)):
            return None
        block = collect_numbered_block(
            lines, keep_free_text=True, keep_descriptions=True, submit_tail=True
        )
        if block is None:
            return None
        first, _last, rows = block
        if rows[0][0] != "1":
            # A run starting at any other number is a truncated or
            # scrolled-off fragment: its question would be fabricated
            # from body text above a mid-list row.
            return None
        question = question_above(lines, first)
        if not question:
            return None

        options: List[DialogOption] = []
        boxes = 0
        submit = False
        for number, label, description, _pointed in rows:
            clean, checked = _checkbox_state(label)
            if not clean and description:
                # A wide gap split the box off its own label (``1. [ ]
                # Engine``): the row is one text run and the box state
                # belongs to the whole of it — recombine the way the
                # legacy shape reads.
                clean, checked = _checkbox_state(
                    f"{label} {description}".strip()
                )
                description = ""
            if checked is not None and not clean:
                return None  # a bare box is not a label
            if checked is None:
                # No box on this row: only the single unnumbered submit
                # tail is allowed; a NUMBERED row without a box is
                # another widget's shape, never a guess.
                if number or submit or not _SUBMIT_TAIL_ROW.match(clean):
                    return None
                submit = True
                options.append(DialogOption(label=clean, keys=()))
            else:
                if submit:
                    return None  # nothing rides below the submit row
                boxes += 1
                options.append(
                    DialogOption(
                        label=clean,
                        keys=_row_recipe(number, clean, ()),
                        checked=checked,
                        description=description,
                        unavailable_reason="unsupported_checkbox" if len(number) > 1 else "",
                    )
                )
        if boxes < 2 or not submit:
            return None

        step = step_marker_above(lines, first)
        step_number, step_total = _step_meta(step)
        return StructuredDialog(
            agent=self.agent,
            kind="multiselect",
            question=question,
            options=tuple(options),
            fingerprint=fingerprint_region(
                _state_normalized(dialog_region(lines, first))
            ),
            hint=footer,
            step=step,
            step_number=step_number,
            step_total=step_total,
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=next(
                (position for position, row in enumerate(rows) if row[3]), None
            ),
        )

    def _select_v2(self, footer, lines) -> Optional[StructuredDialog]:
        """The REAL v2.1.328+ SINGLE-select with own-row descriptions
        (the LIVE capture pinned by
        fixtures/dialogs/claude-single-v21328.txt, provenance.md, PC-07):
        the select's own footer, an ``Ask · <title>`` header frame under
        a ``─`` rule, numbered rows whose descriptions ride on their
        OWN rows, no checkbox glyphs, and no submit row.

        Fail-closed: the ``Ask · `` header is the frame this shape is
        claimed by (the legacy synthetic select shares the footer), the
        block must start at row 1, a box row belongs to the multi
        grammar, and nothing but blanks may sit between the block and
        the footer. The header's TEXT is not carried by the model —
        parity with the multi-v21328 header (lead decision, PC-07).

        The recipe is the single-select's own, unchanged from the
        legacy shape: the digit moves the pointer and Enter commits —
        ``(digit, enter)``; the free-text row (v2.1.328+ draws it
        WITHOUT the period, ``Type something else``) keeps the digit-
        only recipe, so the typed answer rides the server's verified
        typing recipe.
        """
        if not _SELECT_FOOTER.search(footer):
            return None
        # submit_tail CONSUMES a multi-style ``Submit``/``Next`` tail
        # row (so the collector cannot mistake it for the last option's
        # description); the gate below then declines it — this shape
        # never draws one.
        block = collect_numbered_block(
            lines, keep_free_text=True, keep_descriptions=True, submit_tail=True
        )
        if block is None:
            return None
        first, last, rows = block
        if rows[0][0] != "1":
            # A run starting at any other number is a truncated or
            # scrolled-off fragment: its question would be fabricated
            # from body text above a mid-list row.
            return None
        if self._ask_header_above(lines, first) < 0:
            return None
        # Nothing but blanks between the block and the footer: any
        # straggler row keeps this shape unclaimed.
        after = [text.strip() for text in lines[last + 1 :] if text.strip()]
        if after != [footer.strip()]:
            return None
        for number, label, _description, _pointed in rows:
            if not number:
                return None  # the multi's submit tail is not this shape's
            if _checkbox_state(label)[1] is not None:
                return None  # a box row is the multi grammar's business
        question = question_above(lines, first)
        if not question:
            return None
        step = step_marker_above(lines, first)
        step_number, step_total = _step_meta(step)
        return StructuredDialog(
            agent=self.agent,
            kind="wizard_step" if step else "select",
            question=question,
            options=tuple(
                DialogOption(
                    label=label,
                    description=description,
                    keys=_row_recipe(number, label, ("enter",)),
                    free_text=is_free_text_label(label),
                )
                for number, label, description, _pointed in rows
            ),
            fingerprint=fingerprint_region(dialog_region(lines, first)),
            hint=footer,
            step=step,
            step_number=step_number,
            step_total=step_total,
            # S1: the footer names the arrows and Enter — the walk facts
            # ride the model so the keys-less multi-digit rows stay
            # answerable by the guard's walk.
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=next(
                (position for position, row in enumerate(rows) if row[3]), None
            ),
        )

    @staticmethod
    def _ask_header_above(lines: List[str], first_option: int) -> int:
        """The ``Ask · <title>`` header row above the question (the
        v2.1.328+ frame), or ``-1``. The walk is bounded and stops at
        the frame's rule or box border: the header lives INSIDE the
        dialog's frame, under the rule."""
        for index in range(
            first_option - 1, max(-1, first_option - 1 - _ASK_HEADER_LOOKBACK), -1
        ):
            text = strip_gutter(lines[index]).strip()
            if not text:
                continue
            if _ASK_HEADER.match(text):
                return index
            if _is_rule(text) or _is_box_border(text):
                return -1
        return -1

    def _trust_v2(self, footer, lines) -> Optional[StructuredDialog]:
        """The REAL v2.1.345 folder-trust dialog (the LIVE capture
        pinned by fixtures/dialogs/claude-trust-v21345.txt,
        provenance.md, PN-15): an ``Accessing workspace:`` header over
        the safety-check paragraphs, then TWO UNNUMBERED rows —
        ``No, exit`` (where the pointer defaults: the safe answer) and
        ``Yes, I trust this folder`` — under the exact footer pair
        ``enter to confirm · esc to cancel``.

        The rows print no digit, so no digit is offered: the recipe is
        the walk (arrows + Enter, verified at the landing), exactly
        like kiro's trust. Fail-closed: the footer pair alone marks the
        screen family-owned (``_known_family_footer``), so a mutated or
        truncated trust frame declines — never the generic menu's
        fabricated Confirm/Cancel, which on the moved frame would grant
        trust. The legacy numbered shape (the synthetic pin) keeps its
        own digit-commit grammar for older builds.
        """
        if not _TRUST_V2_FOOTER.match(footer.strip()):
            return None
        stripped = [(index, strip_gutter(text).strip()) for index, text in enumerate(lines)]
        nonblank = [(index, text) for index, text in stripped if text]
        if len(nonblank) < 3 or nonblank[-1][1] != footer.strip():
            return None

        def bare(text: str) -> str:
            return text.lstrip("".join(_POINTER_GLYPHS) + " \t").strip()

        # The two rows: No above Yes (the live draw), exactly one
        # pointer on either of them and none anywhere else in the pair.
        no_at, no_text = nonblank[-3]
        yes_at, yes_text = nonblank[-2]
        if bare(no_text) != _TRUST_V2_NO or bare(yes_text) != _TRUST_V2_YES:
            return None
        pointers = sum(
            1
            for _index, text in (nonblank[-3], nonblank[-2])
            if text[:1] in _POINTER_GLYPHS
        )
        if pointers != 1:
            return None
        selected = 0 if no_text[:1] in _POINTER_GLYPHS else 1

        # The header frame above the rows, bounded, stopping at the
        # dialog's top rule or box border.
        header_at = -1
        for index in range(no_at - 1, max(-1, no_at - 1 - _TRUST_V2_LOOKBACK), -1):
            text = stripped[index][1]
            if not text:
                continue
            if text == _TRUST_V2_HEADER:
                header_at = index
                break
            if _is_rule(text) or _is_box_border(text):
                return None
        if header_at < 0:
            return None

        # The question: the non-blank rows strictly between the header
        # and the rows, minus the guide link row the live frame draws
        # (a footer-grade link, not question text).
        question = " ".join(
            text
            for _index, text in stripped[header_at + 1 : no_at]
            if text and text != _TRUST_V2_GUIDE_ROW and text != footer.strip()
        ).strip()
        if not question:
            return None

        return StructuredDialog(
            agent=self.agent,
            kind="confirm",
            question=question,
            options=(
                DialogOption(label=_TRUST_V2_NO, keys=()),
                DialogOption(label=_TRUST_V2_YES, keys=()),
            ),
            fingerprint=fingerprint_region(dialog_region(lines, no_at)),
            hint=footer.strip(),
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=selected,
        )


    # -- last-resort generic menu (S11) --------------------------------

    def _known_family_footer(self, footer_text: str, texts: List[str]) -> bool:
        """Whether the footer phrase belongs to a family this adapter
        already claims: the known dialog families keep their own
        grammars, which encode VERIFIED recipes the generic one cannot
        reproduce, so the whole screen goes to that family (or fails
        closed) — never to ``·``-hint parsing (ref claude/menu.ts:91,
        ADR 0053's lesson)."""
        if (
            _SELECT_FOOTER.search(footer_text)
            or _MULTI_FOOTER.search(footer_text)
            or _MULTI_V2_FOOTER.search(footer_text)
            or _PERMISSION_FOOTER.search(footer_text)
            or _MODEL_LIST_FOOTER.search(footer_text)
            or _TRUST_V2_FOOTER.match(footer_text)
        ):
            return True
        above = "\n".join(texts)
        if _TRUST_FOOTER.search(footer_text) and _TRUST_QUESTION.search(above):
            return True
        if _BARE_ESC_FOOTER.match(footer_text) and _PERMISSION_QUESTION.search(above):
            return True
        return False

    @staticmethod
    def _live_box_at_tail(texts: List[str]) -> bool:
        """Whether a LIVE composer's shape sits at the tail: Claude
        paints the input box as a ``─`` rule / ``❯`` draft row / ``─``
        rule sandwich right above the statusline (real capture
        claude-live-composer.txt). A claimed modal owns the tail
        instead, so this shape is a prompt screen — claiming it would
        put fake buttons under a live composer (ref menu.ts bail 3)."""
        non_blank = [text for text in texts if text.strip()]
        window = non_blank[-_BOX_WINDOW:]
        for below_top, top in enumerate(window[:-2]):
            if not _is_rule(top):
                continue
            prompt = window[below_top + 1].strip()
            if not prompt.startswith(_BOX_PROMPT):
                continue
            if _is_rule(window[below_top + 2]):
                return True
        return False

    @staticmethod
    def _is_modal_edge(texts: List[str], index: int, footer_index: int) -> bool:
        """Whether row ``index`` is a ``▔`` MODAL EDGE: the edge shape,
        at least eight cells, and FULL width — no row between it and the
        footer is wider (ref claude/region-top.ts:isModalEdge)."""
        row = texts[index].rstrip()
        if not _MODAL_EDGE.match(row):
            return False
        width = _strip_ansi_width(row)
        if width < _MODAL_EDGE_MIN_WIDTH:
            return False
        for later in texts[index + 1 : footer_index + 1]:
            if _strip_ansi_width(later) > width:
                return False
        return True

    def _region_top(self, texts: List[str], footer_index: int):
        """The nearest of: a ``─`` rule within :data:`_REGION_SCAN_WINDOW`,
        or a ``▔`` edge within :data:`_MODAL_EDGE_WINDOW`. A box border
        past the rule window ends the search: it belongs to something
        drawn before the modal, so a ``▔`` above it is not this modal's
        edge. ``(top index, is_edge)`` or ``None``."""
        for back in range(1, _MODAL_EDGE_WINDOW + 1):
            index = footer_index - back
            if index < 0:
                return None
            if self._is_modal_edge(texts, index, footer_index):
                return index, True
            row = texts[index]
            if back <= _REGION_SCAN_WINDOW and (
                _is_rule(row) or _is_box_border(row)
            ):
                # A CORNERED box border (the resume picker's search box,
                # the config panel's filter field) is INTERIOR structure,
                # not a modal top: its rows sit mid-region and the first
                # non-blank under it is a group header, not a title.
                # Claude opens its modals with either a `─` rule or the
                # `▔` edge — the top claim takes only those.
                if _is_box_border(row) and not _is_rule(row):
                    if back > _REGION_SCAN_WINDOW:
                        return None
                    continue
                return index, False
            if back > _REGION_SCAN_WINDOW and _is_box_border(row):
                return None
        return None

    def _generic_menu(self, lines: List[str]) -> Optional[StructuredDialog]:
        """The generic modal contract, last resort (S11).

        Ordered bails, cheapest and most decisive first — anything not
        confidently recognised stays RAW (fail-closed; ref
        HARNESS_CONTRIBUTING.md:136):

        1. the last non-blank row must read as a key-hint footer group
           (or a single ``Esc`` hint, which later needs the ``▔``
           edge);
        2. that footer must NOT belong to a family this adapter claims;
        3. no live composer at the tail;
        4. the region's top must exist (rule or modal edge) and carry a
           non-blank title under it.

        The options are exactly the footer's actions — the keys the
        screen itself printed, NEVER a digit (ADR 0009 lives in
        :func:`~herdr_brain.dialogs.menu_hints.menu_key_for`). A footer
        hint naming a key outside the guarded dialect (``ctrl+a`` on the
        resume picker, ``shift+tab``) yields NO button for that verb,
        honestly; the region fingerprint keeps the pointer so a moved
        highlight refuses the tap (refresh), because the footer keys
        act on the highlight AS IT STANDS.
        """
        texts = [line.rstrip() for line in lines]

        footer_index = len(texts) - 1
        while footer_index >= 0 and not texts[footer_index].strip():
            footer_index -= 1
        if footer_index < 0:
            return None
        footer_text = texts[footer_index].strip()
        if self._known_family_footer(footer_text, texts):
            return None
        if self._live_box_at_tail(texts):
            return None

        found = self._region_top(texts, footer_index)
        if found is None:
            return None
        top, is_edge = found

        group = menu_hints.read_key_hint_footer(texts)
        if group is not None:
            # S2 (the PC-07 advisory): the claimed group must be the
            # footer's OWN rows. Printable junk printed below the true
            # hint footer glues into the tail group through the ``·``
            # separator and names the buttons. When a SHORTER footer
            # still parses without the group's last row, the footer's
            # extent is ambiguous (a wrap row vs junk riding the tail)
            # — fail closed, never claim a footer the screen may not
            # have drawn. A genuine wrapped footer breaks without its
            # last row (a dangling ``to``/``for`` or a lone segment).
            if menu_hints.read_key_hint_footer(texts[: group.end_line]) is not None:
                return None
            actions = group.actions
            hint = group.text
        else:
            # ONE hint is too little to claim a screen by itself —
            # unless the screen's own modal edge (``▔``) is above it,
            # the mark Claude draws for its modals and nothing else
            # (ref menu.ts escOnlyFooter).
            single = menu_hints.parse_single_hint(texts[footer_index])
            if single is None or single[0] != "esc" or not is_edge:
                return None
            actions = [
                menu_hints.MenuAction(
                    label=menu_hints.capitalize_menu_label(single[1]),
                    keys=(single[0],),
                    cancel=True,
                )
            ]
            hint = footer_text

        title = ""
        for index in range(top + 1, footer_index):
            if texts[index].strip():
                title = texts[index].strip()
                break
        if not title:
            return None

        # Affordances advertised INSIDE the region (never assumed, and
        # never the footer itself — ref menu.ts scans top+1..footer): a
        # body row naming ``<value> ←/→ to <verb>`` is the leftRight
        # fact, carried model-only in this unit (Q2, no buttons).
        adjust_verb = adjust_label = ""
        for index in range(top + 1, footer_index):
            arrow = menu_hints.MENU_ARROW_ROW.match(texts[index])
            if arrow:
                adjust_verb = arrow[2].strip()
                adjust_label = arrow[1].strip()
                break

        return StructuredDialog(
            agent=self.agent,
            kind="menu",
            question=title,
            options=tuple(
                DialogOption(label=action.label, keys=action.keys, cancel=action.cancel)
                for action in actions
            ),
            fingerprint=fingerprint_region(lines[top : footer_index + 1]),
            hint=hint,
            adjust_verb=adjust_verb,
            adjust_label=adjust_label,
        )

    def _model_picker(self, lines, footer, block) -> Optional[StructuredDialog]:
        """The ``/model`` family (parity-f7d S2): the ``Select model``
        list and the ``Switch model?`` confirmation.

        Both are walk-class ALWAYS: the rows may be numbered, but a
        digit confirms and rewrites the default model (ADR 0009), so
        the options carry no keys and the model carries the screen's
        own arrows plus Enter.
        """
        if _MODEL_LIST_FOOTER.search(footer):
            first, _last, rows = block
            # The title row sits above the description paragraph and
            # the block; anything else above the rows is not this list.
            if not any(
                line.strip() == "Select model"
                for line in lines[max(0, first - 6) : first]
            ):
                return None
            return StructuredDialog(
                agent=self.agent,
                kind="model_picker",
                question="Select model",
                options=tuple(
                    DialogOption(label=label, description=description)
                    for _number, label, description, _pointed in rows
                ),
                fingerprint=fingerprint_region(dialog_region(lines, first)),
                hint=footer,
                nav_keys=("up", "down"),
                commit_keys=("enter",),
                selected=next(
                    (position for position, row in enumerate(rows) if row[3]), None
                ),
            )
        return self._switch_confirmation(lines)

    def _switch_confirmation(self, lines) -> Optional[StructuredDialog]:
        """The ``Switch model?`` modal under the ``▔`` edge.

        Plain-text port of the reference grammar: the tail is the
        numbered run ``1. Yes, switch to <model>`` / ``2. No, go
        back`` with nothing under it (no footer), the region's top is
        the MODAL EDGE (``▔``, not ``─``), the first non-blank row
        under it is exactly the title, and exactly one ``❯`` points at
        one of the two rows. Row 1's label may wrap onto indented
        continuation rows.
        """
        texts = [line.rstrip() for line in lines]

        # 1. The tail: the last non-blank row is the plain row 2.
        last = len(texts) - 1
        while last >= 0 and not texts[last].strip():
            last -= 1
        if last < 0:
            return None
        two = parse_option_row(texts[last])
        if two is None or two[0] != "2" or two[1] != _SWITCH_NO_LABEL:
            return None

        # 2. Row 1 above it, possibly wrapped onto continuation rows.
        one_at = -1
        for index in range(last - 1, max(-1, last - 1 - _MAX_WRAPPED_ROWS), -1):
            text = texts[index]
            if not text.strip():
                return None
            if parse_option_row(text) is not None:
                one_at = index
                break
        if one_at < 0:
            return None
        one = parse_option_row(texts[one_at])
        if one is None or one[0] != "1":
            return None
        wrapped = " ".join(
            text.strip() for text in texts[one_at + 1 : last]
        ).strip()
        yes_label = " ".join(part for part in (one[1], wrapped) if part)
        if not yes_label.startswith(_SWITCH_YES_PREFIX) or yes_label == _SWITCH_YES_PREFIX:
            return None

        # 3. The region's top is the MODAL EDGE, and the title is the
        #    first non-blank row under it, exactly.
        edge_at = -1
        for index in range(one_at - 1, max(-1, one_at - 1 - _SWITCH_EDGE_LOOKBACK), -1):
            text = texts[index].strip()
            if not text:
                continue
            if text.startswith("▔"):
                edge_at = index
                break
        if edge_at < 0:
            return None
        # The first non-blank row UNDER the edge is the title, exactly.
        probe = edge_at + 1
        while probe < one_at and not texts[probe].strip():
            probe += 1
        if probe >= one_at or texts[probe].strip() != _SWITCH_TITLE:
            return None

        # 4. Exactly one pointer, on row 1 or row 2.
        pointers = sum(
            text.count("❯") for text in texts[edge_at : last + 1]
        )
        if pointers != 1 or one[3] == two[3]:
            return None

        return StructuredDialog(
            agent=self.agent,
            kind="model_picker",
            question=_SWITCH_TITLE,
            options=(
                DialogOption(label=yes_label),
                DialogOption(label=_SWITCH_NO_LABEL),
            ),
            fingerprint=fingerprint_region(dialog_region(lines, one_at)),
            hint="",
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=0 if one[3] else 1,
        )


def _checkbox_state(text: str) -> Tuple[str, Optional[bool]]:
    """One option row → ``(clean label, checked)``.

    ``checked`` is ``None`` when the row carries no box at all (the
    submit row, or a row this shape does not own).
    """
    low = text.lower()
    if _CHECKED_WORD in low:
        return re.sub(_CHECKED_WORD, "", text, flags=re.IGNORECASE).strip(), True
    if _UNCHECKED_WORD in low:
        return re.sub(_UNCHECKED_WORD, "", text, flags=re.IGNORECASE).strip(), False
    return split_checked(text)


def _state_normalized(lines: List[str]) -> List[str]:
    """The region with pointer and checkbox state erased.

    Only the multiselect fingerprint uses this: its answer flips boxes
    and walks the pointer BY DESIGN, so the raw digest would report the
    screen's own choreography as drift. Everything else in the region
    — question, labels, footer — still feeds the digest.
    """
    normalized = []
    for line in lines:
        text = re.sub(
            rf"\b(?:{_CHECKED_WORD}|{_UNCHECKED_WORD})\b", "#", line, flags=re.IGNORECASE
        )
        text = re.sub(r"\[[ xX✔✓×√]?\]", "#", text)
        # The header tab chip the harness flips ☐→☒ when its question
        # becomes answered — mid-choreography, inside this region.
        text = re.sub("[☐☒]", "#", text)
        text = re.sub(f"[{re.escape(_POINTER_GLYPHS)}]", "", text)
        normalized.append(re.sub(r"\s{2,}", " ", text).rstrip())
    return normalized
