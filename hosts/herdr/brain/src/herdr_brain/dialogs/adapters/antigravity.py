"""Antigravity (agy): pointed lists and the /model picker.

Two shapes this recognizer claims (fail-closed everywhere else):

- numbered options under a ``❯`` pointer with a footer naming
  ``enter select``/``enter to select``. No digit behavior is verified
  for this harness, so NO digit is ever synthesised — the recipe is the
  pointer walk the footer itself names (``up``/``down`` + ``enter``),
  exactly like the pointed trust lists of its family.
- the ``/model`` picker (POST-09, LIVE captures: agy 1.5.18 on
  2026-11-26, agy 1.5.20 on 2026-11-30): the ``Switch Model`` panel —
  a ``Search:`` row (empty, or carrying a query once filtered) with
  its own underline, unnumbered family rows whose pointer ``>`` sits
  in column 0, one ``(current)`` mark, and the single ``Keyboard:``
  footer naming ``↑/↓ Navigate``, ``enter Select`` and an ``esc``
  tail. Walk-class ALWAYS (ADR 0009): the rows print no key, so the
  recipe is arrows plus Enter, never a digit. What 1.5.20 taught: the
  panel BELOW the family rows mutates with the highlighted row —
  ``Orchestrator`` paints a Planner/Executor section and a ``←/→
  Planner  tab Next Field`` footer, single-effort models paint no
  section and drop the ``←/→ Effort`` hint, a Search query collapses
  the list to one narrowly-spaced ``(current)`` row under ``esc Clear
  search`` — so NONE of that region is part of the claim nor of the
  fingerprint (bounded to title + family rows); the quota statusline
  painted BELOW the footer churns on every read and was already
  outside. The ``←/→`` effort/planner hints are recorded nowhere:
  adjusting them is out of scope for this unit.
"""

from __future__ import annotations

import re
from typing import List, Optional

from ..model import DialogOption, StructuredDialog, fingerprint_region
from ..numbered import collect_numbered_block, question_above
from . import AdapterBase, dialog_region, footer_line

#: The footer words of this family's pointed list. ``esc cancel`` (in
#: this harness's clipped dialect) is part of the claim so another
#: harness's lookalike footer stays foreign.
_SELECT_FOOTER = re.compile(
    r"\benter(?:\s+to)?\s+select\b.*\besc(?:\s+to)?\s+cancel\b", re.IGNORECASE
)
_POINTER = re.compile(r"^\s*[❯›>]\s*\d{1,2}[\.\s]")

#: The picker's footer row (real captures: agy 1.5.18 2026-11-26, agy
#: 1.5.20 2026-11-30). EVERY segment is part of the claim: another agy
#: build's wording is another version's shape. The four shapes 1.5.20
#: paints: `←/→ Effort` (multi-effort row), `←/→ Planner  tab Next
#: Field` (the Orchestrator frame), no arrow hint at all (single-effort
#: model), and any of them with `esc Clear search` instead of
#: `esc Go Back` once a Search query filters the list. The Planner hint
#: never stands alone (it is followed by `tab Next Field`) and the
#: Effort hint is followed straight by `enter Select`.
_PICKER_FOOTER = re.compile(
    r"^Keyboard: ↑/↓ Navigate"
    r"(?:\s+←/→ Effort|\s+←/→ Planner\s+tab Next Field)?"
    r"\s+enter Select\s+esc (?P<esc>Go Back|Clear search)$"
)
_PICKER_TITLE = "Switch Model"
#: How many rows above the footer the picker's own panel may reach:
#: wide enough for the tallest section 1.5.20 paints below the family
#: rows (Effort slider or the two Planner/Executor rows), narrow enough
#: that a second echo above stays outside.
_PICKER_WINDOW = 40
#: The Search row: empty, or carrying the query once the user filtered.
_SEARCH_ROW = re.compile(r"^\s*Search:(?:\s+(?P<query>.*\S))?\s*$")
_SEARCH_RULE = re.compile(r"^\s*─+\s*$")
#: One family row: the pointer glyph (``>``) or two spaces, then the
#: name; a gap (one space filtered, many unfiltered) before
#: ``(current)`` marks the current model and is NOT part of the label.
_PICKER_ROW = re.compile(
    r"^(?P<pointer>>| ) (?P<label>\S.*?)(?: +(?P<current>\(current\)))?$"
)


class AntigravityAdapter(AdapterBase):
    agent = "antigravity"

    def detect(self, lines: List[str], styled) -> Optional[StructuredDialog]:
        picker = self._detect_model_picker(lines)
        if picker is not None:
            return picker

        footer = footer_line(lines)
        if not _SELECT_FOOTER.search(footer):
            return None
        block = collect_numbered_block(lines)
        if block is None:
            return None
        first, last, rows = block
        question = question_above(lines, first)
        if not question:
            return None
        return StructuredDialog(
            agent=self.agent,
            kind="select",
            question=question,
            options=tuple(
                DialogOption(label=label) for _number, label, _description, _p in rows
            ),
            fingerprint=fingerprint_region(dialog_region(lines, first)),
            hint=footer,
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=next(
                (position for position, row in enumerate(rows) if row[3]), None
            ),
        )

    def _detect_model_picker(self, lines: List[str]) -> Optional[StructuredDialog]:
        """The ``/model`` picker, pinned by the LIVE captures (1.5.18 +
        1.5.20).

        The evidence, all required: one of the four Keyboard footers
        1.5.20 paints; ONE ``Switch Model`` title within the bounded
        window above it; the ``Search:`` row — empty, or carrying the
        filter query — with its underline rule directly below; then the
        contiguous run of family rows up to the first blank line (a
        non-row line inside the run is a screen this read does not
        understand). The panel BELOW those rows mutates with the
        highlighted row in 1.5.20 (Effort slider, Planner/Executor
        section, or nothing at all) and is inspected no more than the
        quota statusline below the footer: never. Consistency the
        captures pin: ``esc Clear search`` only under a query,
        ``esc Go Back`` only with an empty Search, and an empty Search
        needs >= 2 rows (a query may legitimately filter down to one).
        The fingerprint covers ONLY the title + family rows — the
        moving pointer included — so the identity survives the walk
        across ``Orchestrator`` and the single-effort frames. Anything
        else is another version's screen and stays unclaimed.
        """
        texts = [line.rstrip() for line in lines]
        footer_matches = [
            (index, _PICKER_FOOTER.match(text.strip()))
            for index, text in enumerate(texts)
        ]
        footer_at, footer_match = next(
            (
                (index, match)
                for index, match in reversed(footer_matches)
                if match is not None
            ),
            (None, None),
        )
        if footer_at is None:
            return None
        start = max(0, footer_at + 1 - _PICKER_WINDOW)
        window = texts[start : footer_at + 1]

        titles = [
            index
            for index, text in enumerate(window)
            if text.strip() == _PICKER_TITLE
        ]
        if len(titles) != 1:
            return None
        title_at = titles[0]

        search_at = next(
            (
                index
                for index in range(title_at + 1, len(window))
                if _SEARCH_ROW.match(window[index])
            ),
            None,
        )
        if search_at is None or search_at + 1 >= len(window):
            return None
        if not _SEARCH_RULE.match(window[search_at + 1].strip()):
            return None
        search = _SEARCH_ROW.match(window[search_at])
        query = (search.group("query") or "").strip()
        clear_search = footer_match.group("esc") == "Clear search"
        if clear_search != bool(query):
            # The tails and the Search row must tell the same story:
            # `esc Clear search` only under a query, `esc Go Back` only
            # with the list unfiltered. A hybrid is a screen agy never
            # painted.
            return None

        # The rows: skip the blank gap under the rule, then the
        # contiguous run of family rows up to the FIRST blank line. A
        # non-row line before that gap is not understood; everything
        # after it (slider, Planner rows, footer) is not our block.
        block: List[int] = []
        index = search_at + 2
        while index < len(window) and not window[index].strip():
            index += 1
        while index < len(window) and window[index].strip():
            if _PICKER_ROW.match(window[index]) is None:
                return None
            block.append(index)
            index += 1
        if not block:
            return None
        if not query and len(block) < 2:
            # An unfiltered picker never paints a single family row;
            # one row is only honest under a Search query (the filtered
            # capture).
            return None

        rows = []
        selected: Optional[int] = None
        current_seen = False
        for index in block:
            match = _PICKER_ROW.match(window[index])
            label = match.group("label").strip()
            is_current = match.group("current") is not None
            if not label:
                return None
            if match.group("pointer") == ">":
                if selected is not None:
                    return None  # two pointers is not one list
                selected = len(rows)
            if is_current:
                if current_seen:
                    return None
                current_seen = True
            rows.append((label, is_current))
        if len({label for label, _current in rows}) != len(rows):
            return None
        if selected is None:
            # A frame without the pointer is not a live list: without a
            # `selected` the walk recipe is unverifiable, so the read
            # claims nothing (fail-closed, never half a dialog).
            return None

        return StructuredDialog(
            agent=self.agent,
            kind="model_picker",
            question=_PICKER_TITLE,
            options=tuple(
                DialogOption(label=label, current=is_current)
                for label, is_current in rows
            ),
            # ONLY the title + the family rows, moving pointer included:
            # the section below the rows mutates with the highlighted
            # row in 1.5.20 (Orchestrator, single-effort) and the quota
            # statusline below the footer churns every read — neither
            # may move this identity. The block indices are WINDOW
            # relative (the real read starts dozens of transcript lines
            # above the panel), so the region is hashed from `window`,
            # never from the absolute pane text.
            fingerprint=fingerprint_region(
                [window[title_at]] + [window[row] for row in block]
            ),
            hint=texts[footer_at].strip(),
            nav_keys=("up", "down"),
            commit_keys=("enter",),
            selected=selected,
        )
