"""P132-49: ``history_view`` serves the additive ``agent_id`` of a task part.

The SubagentSheet (``static/subagents.js``) opens from a task card in
``#history-turns``; the card can only name its subagent when the served part
carries ``agent_id``. The pass-through is strictly additive:

* only a ``tool`` part (or a raw ``task`` kind) may carry it;
* only in the subagent id shape ``subagents.py`` validates
  (``^a[0-9a-f]{6,32}$``) — anything else a store puts there is dropped;
* a part without it serializes byte-identically to before.

Every test reads a page through the public ``read_history_page``.
"""

from __future__ import annotations

import json

import pytest

from herdr_brain.history_view import read_history_page
from herdr_brain.subagents import is_valid_agent_id
from herdr_brain.transcript_readers.base import Turn

GOOD_ID = "a1b2c3f"


class FakePageReader:
    """Reader stub serving pre-built turns (history-page level tests)."""

    def __init__(self, turns):
        self._turns = turns

    def read(self, session_id, n_turns=10, skip_newest=0):
        window = self._turns[skip_newest:]
        return list(window[:n_turns])


def _page(*parts, role="assistant", text="lancé un subagente"):
    turn = Turn(role=role, text=text, created_at=None, parts=tuple(parts))
    return read_history_page(FakePageReader([turn]), "s", limit=5)


def _first_part(page):
    return page["turns"][0]["parts"][0]


class TestAgentIdPassThrough:
    def test_a_tool_part_with_a_valid_agent_id_is_served(self):
        page = _page({
            "kind": "tool", "name": "Task", "summary": "revisa el módulo",
            "status": "done", "agent_id": GOOD_ID,
        })
        part = _first_part(page)
        assert part["agent_id"] == GOOD_ID
        assert set(part) == {"kind", "name", "summary", "status", "agent_id"}

    @pytest.mark.parametrize("agent_id", ["a1b2c3d", "a" + "f" * 32, "a000000", GOOD_ID])
    def test_every_length_the_subagent_validator_accepts_is_served(self, agent_id):
        assert is_valid_agent_id(agent_id)
        part = _first_part(_page({"kind": "tool", "name": "Task", "agent_id": agent_id}))
        assert part["agent_id"] == agent_id

    @pytest.mark.parametrize("agent_id", [
        "toolu_01ABC", "a1b2c", "a" + "f" * 33, "b1b2c3f", "A1B2C3F", "a1b2c3f\n", "a1b2c3f/..",
        "a1b2c3f x", "", "constructor", 42, None, True, ["a1b2c3f"], {"id": "a1b2c3f"},
    ])
    def test_anything_off_the_subagent_id_shape_is_dropped(self, agent_id):
        part = _first_part(_page({"kind": "tool", "name": "Task", "status": "done", "agent_id": agent_id}))
        assert "agent_id" not in part
        assert set(part) == {"kind", "name", "status"}

    @pytest.mark.parametrize("kind", ["text", "thinking", "task"])
    def test_parts_that_are_not_tool_parts_never_carry_an_agent_id(self, kind):
        """``task`` is not a schema kind yet: it degrades to ``text`` exactly as
        before (P132-43 reads the tool name), so it cannot name a subagent."""
        part = _first_part(_page({"kind": kind, "text": "hola", "agent_id": GOOD_ID}))
        assert "agent_id" not in part
        assert part["kind"] == ("thinking" if kind == "thinking" else "text")

    def test_an_ordinary_tool_part_may_carry_it_only_in_the_valid_shape(self):
        """The server does not know the Task tool's spellings (toolcards.js
        owns that list): the id shape is the gate, for any tool part."""
        part = _first_part(_page({"kind": "tool", "name": "Read", "path": "docs/a.md", "agent_id": "toolu_9"}))
        assert "agent_id" not in part
        assert part["path"] == "docs/a.md"


class TestPartsUnchanged:
    def test_parts_without_agent_id_are_byte_identical(self):
        """Characterization: the P132-43 card inputs serialize exactly as before."""
        payload = _page(
            {"kind": "tool", "name": "Edit", "path": "src/app.py", "status": "done",
             "added": 1, "removed": 0, "lines": [{"sign": "+", "text": "x"}]},
            {"kind": "thinking", "text": "piensa"},
            {"kind": "tool", "name": "Bash", "summary": "ls", "status": "failed"},
        )
        assert json.dumps(payload, sort_keys=True) == json.dumps(
            {
                "turns": [{
                    "role": "assistant",
                    "text": "lancé un subagente",
                    "created_at": None,
                    "parts": [
                        {"kind": "tool", "name": "Edit", "path": "src/app.py", "status": "done",
                         "added": 1, "removed": 0,
                         "lines": [{"sign": "+", "text": "x"}]},
                        {"kind": "thinking", "text": "piensa"},
                        {"kind": "tool", "name": "Bash", "summary": "ls", "status": "failed"},
                    ],
                }],
                "reason": None, "cursor": None, "has_more": False, "limit": 5,
            },
            sort_keys=True,
        )

    def test_a_turn_without_parts_still_omits_the_key(self):
        payload = _page()
        assert payload["turns"] == [{"role": "assistant", "text": "lancé un subagente", "created_at": None}]
