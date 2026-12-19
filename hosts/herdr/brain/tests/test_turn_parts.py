"""P132-42 — structured ``Turn.parts`` (claude + codex) served by /history.

Acceptance (brief S1..S5): additive payload (S1), mask_text BEFORE truncation
on every parts string incl. ``+`` diff lines and multiline PEM (S2), diff rows
capped at 32 and part text capped after masking (S3), tool status mapping for
both connectors plus Edit/Write diffs and thinking parts (S4).
"""

from __future__ import annotations

from herdr_brain.transcript_readers.base import (
    TOOL_DIFF_MAX_LINES,
    compute_edit_diff,
)


# ── diff helper unit ────────────────────────────────────────────────────


class TestComputeEditDiff:
    def test_counts_and_signs(self):
        rows, added, removed, _total = compute_edit_diff("a\nb\nc", "a\nB\nc")
        assert added == 1
        assert removed == 1
        signs = {row["sign"] for row in rows}
        assert signs == {"ctx", "+", "-"}

    def test_empty_old_string_is_all_added(self):
        rows, added, removed, _total = compute_edit_diff("", "one\ntwo")
        assert added == 2
        assert removed == 0
        assert all(row["sign"] == "+" for row in rows)
