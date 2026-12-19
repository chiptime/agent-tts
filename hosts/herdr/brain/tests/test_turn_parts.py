"""P132-42 — structured ``Turn.parts`` (claude + codex) served by /history.

Acceptance (brief S1..S5): additive payload (S1), mask_text BEFORE truncation
on every parts string incl. ``+`` diff lines and multiline PEM (S2), diff rows
capped at 32 and part text capped after masking (S3), tool status mapping for
both connectors plus Edit/Write diffs and thinking parts (S4).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from herdr_brain.history_view import read_history_page
from herdr_brain.transcript_readers.base import (
    MAX_PARTS_PER_TURN,
    PART_MAX_CHARS,
    TOOL_DIFF_MAX_LINES,
    Turn,
    compute_edit_diff,
)
from herdr_brain.transcripts import ClaudeTranscript
from herdr_brain.transcript_readers.codex import CodexTranscript

#: sk- shaped secret whose mask placeholder keeps a short prefix hint.
SECRET = "sk-0123456789abcdef0123456789abcdef"


def write_jsonl(path: Path, events) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(event, ensure_ascii=False) for event in events),
        encoding="utf-8",
    )


def claude_fixture(tmp_path: Path, events):
    root = tmp_path / "claude"
    session = "0f1e2d3c-1111-2222-3333-444455556666"
    write_jsonl(root / "-home-proj" / f"{session}.jsonl", events)
    return ClaudeTranscript(root=str(root)), session


def codex_fixture(tmp_path: Path, events):
    root = tmp_path / "codex"
    session = "aaaaaaaa-1111-2222-3333-444444444444"
    stamp = "2026-01-02T10:00:00.000Z"
    lines = [
        {"timestamp": stamp, "type": "session_meta", "payload": {"id": session, "cwd": "/tmp/demo"}}
    ]
    lines.extend(events)
    write_jsonl(root / "2026" / "01" / "02" / f"rollout-2026-01-02-{session}.jsonl", lines)
    return CodexTranscript(root=str(root)), session


def claude_turn(*, role="assistant", text="hello", **kwargs):
    return Turn(role=role, text=text, created_at=None, **kwargs)


class FakePageReader:
    """Reader stub serving pre-built turns (history-page level tests)."""

    def __init__(self, turns):
        self._turns = turns

    def read(self, session_id, n_turns=10, skip_newest=0):
        window = self._turns[skip_newest:]
        return list(window[:n_turns])


# ── S1: strictly additive payload ────────────────────────────────────────


class TestAdditivePayload:
    def test_turn_without_parts_omits_the_key(self):
        payload = read_history_page(FakePageReader([claude_turn()]), "s", limit=5)
        assert payload["turns"] == [
            {"role": "assistant", "text": "hello", "created_at": None}
        ]
        assert all("parts" not in turn for turn in payload["turns"])

    def test_legacy_payload_is_byte_identical(self):
        """Differential: a no-parts page serializes to the exact legacy bytes."""
        payload = read_history_page(
            FakePageReader(
                [
                    claude_turn(role="user", text="fix the flaky test"),
                    claude_turn(text="Fixed. All green."),
                ]
            ),
            "s",
            limit=5,
        )
        assert json.dumps(payload, sort_keys=True) == json.dumps(
            {
                "turns": [
                    {
                        "role": "user",
                        "text": "fix the flaky test",
                        "created_at": None,
                    },
                    {"role": "assistant", "text": "Fixed. All green.", "created_at": None},
                ],
                "reason": None,
                "cursor": None,
                "has_more": False,
                "limit": 5,
            },
            sort_keys=True,
        )

    def test_text_only_claude_turn_gets_no_parts(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                {"type": "user", "message": {"role": "user", "content": "hi"}},
                {
                    "type": "assistant",
                    "message": {"role": "assistant", "content": [{"type": "text", "text": "hello there"}]},
                },
            ],
        )
        turns = source.read(session, 10)
        assert turns[-1].text == "hello there"
        assert turns[-1].parts is None

    def test_existing_turn_text_survives_parts(self, tmp_path):
        """Characterization: tool/thinking blocks never leak into Turn.text."""
        source, session = claude_fixture(
            tmp_path,
            [
                {"type": "user", "message": {"role": "user", "content": "go"}},
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "let me look"},
                            {"type": "text", "text": "Looking at the test now."},
                            {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "pytest"}},
                        ],
                    },
                },
            ],
        )
        turns = source.read(session, 10)
        assert [t.text for t in turns] == ["go", "Looking at the test now."]


# ── S4: extractor behavior (Claude) ─────────────────────────────────────


def assistant(*blocks):
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def user(*blocks, text=None):
    content = list(blocks)
    if text is not None:
        content.append({"type": "text", "text": text})
    return {"type": "user", "message": {"role": "user", "content": content}}


def tool_result(call_id, *, is_error=False, content="ok"):
    return {
        "type": "tool_result",
        "tool_use_id": call_id,
        "is_error": is_error,
        "content": content if isinstance(content, list) else [{"type": "text", "text": content}],
    }


class TestClaudeParts:
    def test_status_done_for_matched_result(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "pytest"}},
                    {"type": "text", "text": "running tests"},
                ),
                user(tool_result("toolu_1", content="3 passed")),
            ],
        )
        parts = source.read(session, 10)[-1].parts
        assert [p["kind"] for p in parts] == ["tool", "text"]
        assert parts[0]["status"] == "done"
        assert parts[0]["name"] == "Bash"
        assert parts[0]["summary"] == "pytest"

    def test_status_running_for_unmatched_tool_use(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {"type": "tool_use", "id": "toolu_9", "name": "Bash", "input": {"command": "sleep 100"}},
                    {"type": "text", "text": "waiting on it"},
                ),
            ],
        )
        parts = source.read(session, 10)[-1].parts
        assert parts[0]["status"] == "running"

    def test_status_failed_on_is_error(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "make"}},
                    {"type": "text", "text": "building"},
                ),
                user(tool_result("toolu_1", is_error=True, content="make: *** error 2")),
            ],
        )
        assert source.read(session, 10)[-1].parts[0]["status"] == "failed"

    def test_status_denied_on_permission_rejection(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "rm -rf /"}},
                    {"type": "text", "text": "cleaning up"},
                ),
                user(
                    tool_result(
                        "toolu_1",
                        is_error=True,
                        content="The user doesn't want to take this action. Stop what you're doing.",
                    )
                ),
            ],
        )
        assert source.read(session, 10)[-1].parts[0]["status"] == "denied"

    def test_edit_produces_diff_lines_and_counts(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Edit",
                        "input": {
                            "file_path": "/repo/app.py",
                            "old_string": "a = 1\nb = 2\nc = 3",
                            "new_string": "a = 1\nB = 22\nc = 3",
                        },
                    },
                    {"type": "text", "text": "editing app.py"},
                ),
                user(tool_result("toolu_1")),
            ],
        )
        part = source.read(session, 10)[-1].parts[0]
        assert part["status"] == "done"
        assert part["path"] == "/repo/app.py"
        assert part["added"] == 1
        assert part["removed"] == 1
        signs = [(line["sign"], line["text"]) for line in part["lines"]]
        assert ("ctx", "a = 1") in signs
        assert ("-", "b = 2") in signs
        assert ("+", "B = 22") in signs
        assert ("ctx", "c = 3") in signs

    def test_write_produces_all_added_lines(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Write",
                        "input": {"file_path": "/repo/new.py", "content": "x = 1\ny = 2"},
                    },
                    {"type": "text", "text": "writing new.py"},
                ),
                user(tool_result("toolu_1")),
            ],
        )
        part = source.read(session, 10)[-1].parts[0]
        assert part["added"] == 2
        assert part["removed"] == 0
        assert [line["sign"] for line in part["lines"]] == ["+", "+"]

    def test_thinking_part_with_interleaved_text(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {"type": "thinking", "thinking": "considering options"},
                    {"type": "text", "text": "Let me check."},
                    {"type": "thinking", "thinking": "actually, one more thing"},
                    {"type": "text", "text": "Done checking."},
                ),
            ],
        )
        turns = source.read(session, 10)
        parts = turns[-1].parts
        assert [(p["kind"], p.get("text")) for p in parts] == [
            ("thinking", "considering options"),
            ("text", "Let me check."),
            ("thinking", "actually, one more thing"),
            ("text", "Done checking."),
        ]
        # Turn.text stays the joined text blocks, verbatim.
        assert turns[-1].text == "Let me check.\nDone checking."


# ── S4: extractor behavior (Codex) ──────────────────────────────────────


def codex_reasoning(text):
    return {
        "timestamp": "2026-01-02T10:00:05.000Z",
        "type": "response_item",
        "payload": {"type": "reasoning", "summary": [{"type": "summary_text", "text": text}]},
    }


def codex_call(call_id, name="shell", arguments='{"command": ["git", "status"]}', ts="10:00:06"):
    return {
        "timestamp": f"2026-01-02T{ts}.000Z",
        "type": "response_item",
        "payload": {"type": "function_call", "call_id": call_id, "name": name, "arguments": arguments},
    }


def codex_output(call_id, output, ts="10:00:07"):
    return {
        "timestamp": f"2026-01-02T{ts}.000Z",
        "type": "response_item",
        "payload": {"type": "function_call_output", "call_id": call_id, "output": output},
    }


def codex_message(role, text, ts="10:00:10"):
    return {
        "timestamp": f"2026-01-02T{ts}.000Z",
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": role,
            "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": text}],
        },
    }


class TestCodexParts:
    def test_reasoning_and_tool_attach_to_following_assistant_turn(self, tmp_path):
        source, session = codex_fixture(
            tmp_path,
            [
                codex_message("user", "resume el estado"),
                codex_reasoning("plan: git status primero"),
                codex_call("call_1"),
                codex_output("call_1", '{"output": "12 files modified"}'),
                codex_message("assistant", "El repositorio esta limpio."),
            ],
        )
        turns = source.read(session, 10)
        assert [t.role for t in turns] == ["user", "assistant"]
        assert turns[0].parts is None
        assert turns[1].text == "El repositorio esta limpio."
        kinds = [p["kind"] for p in turns[1].parts]
        assert kinds == ["thinking", "tool", "text"]
        assert turns[1].parts[0] == {"kind": "thinking", "text": "plan: git status primero"}
        assert turns[1].parts[1]["status"] == "done"
        assert turns[1].parts[1]["name"] == "shell"

    def test_status_running_for_unmatched_call(self, tmp_path):
        source, session = codex_fixture(
            tmp_path,
            [
                codex_message("user", "go"),
                codex_call("call_x", arguments='{"command": ["sleep", "100"]}'),
                codex_message("assistant", "running it"),
            ],
        )
        parts = source.read(session, 10)[-1].parts
        assert [p["kind"] for p in parts] == ["tool", "text"]
        assert parts[0]["status"] == "running"

    def test_status_failed_on_error_output(self, tmp_path):
        source, session = codex_fixture(
            tmp_path,
            [
                codex_message("user", "go"),
                codex_call("call_1"),
                codex_output("call_1", '{"error": "command not found"}'),
                codex_message("assistant", "it failed"),
            ],
        )
        assert source.read(session, 10)[-1].parts[0]["status"] == "failed"

    def test_status_denied_on_permission_rejection(self, tmp_path):
        source, session = codex_fixture(
            tmp_path,
            [
                codex_message("user", "go"),
                codex_call("call_1"),
                codex_output(
                    "call_1",
                    "The user doesn't want to proceed with this command.",
                ),
                codex_message("assistant", "understood"),
            ],
        )
        assert source.read(session, 10)[-1].parts[0]["status"] == "denied"

    def test_apply_patch_produces_diff(self, tmp_path):
        patch = (
            "*** Begin Patch\n*** Update File: app.py\n@@\n-a = 1\n+a = 2\n ctx\n*** End Patch"
        )
        source, session = codex_fixture(
            tmp_path,
            [
                codex_message("user", "go"),
                codex_call(
                    "call_1",
                    name="shell",
                    arguments=json.dumps({"command": ["apply_patch", patch]}),
                ),
                codex_output("call_1", '{"output": "patch applied"}'),
                codex_message("assistant", "patched"),
            ],
        )
        parts = source.read(session, 10)[-1].parts
        assert [p["kind"] for p in parts] == ["tool", "text"]
        part = parts[0]
        assert part["added"] == 1
        assert part["removed"] == 1
        assert [(line["sign"], line["text"]) for line in part["lines"]] == [
            ("-", "a = 1"),
            ("+", "a = 2"),
            ("ctx", "ctx"),
        ]

    def test_developer_role_and_orphan_group_are_ignored(self, tmp_path):
        source, session = codex_fixture(
            tmp_path,
            [
                codex_message("user", "go"),
                codex_reasoning("stray plan"),
                codex_message("developer", "policy"),
                codex_message("assistant", "answer"),
            ],
        )
        turns = source.read(session, 10)
        # developer is not a conversation turn; the stray group (followed by
        # a developer message, not an assistant one) attaches to nothing.
        assert [t.role for t in turns] == ["user", "assistant"]
        assert turns[-1].parts is None or all(
            p["kind"] == "text" for p in (turns[-1].parts or [])
        )
        assert not any(
            p.get("text") == "stray plan"
            for turn in turns
            for p in (turn.parts or ())
        )


# ── S2: mask_text BEFORE truncation, every string field ─────────────────


class TestMaskingBeforeTruncation:
    def test_secret_in_plus_diff_line_is_masked(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Edit",
                        "input": {
                            "file_path": "/repo/.env",
                            "old_string": "x = 0",
                            "new_string": f"KEY = {SECRET}\nx = 1",
                        },
                    },
                    {"type": "text", "text": "editing .env"},
                ),
                user(tool_result("toolu_1")),
            ],
        )
        served = read_history_page(FakePageReader(source.read(session, 10)), "s")
        part = served["turns"][-1]["parts"][0]
        joined = json.dumps(part)
        assert SECRET not in joined
        assert "[masked]" in joined
        plus_lines = [line for line in part["lines"] if line["sign"] == "+"]
        assert "[masked]" in plus_lines[0]["text"]

    def test_multiline_pem_across_diff_rows_is_masked(self, tmp_path):
        pem = (
            "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\nh0vQmZyHh4=\n"
            "-----END PRIVATE KEY-----"
        )
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Write",
                        "input": {"file_path": "/repo/key.pem", "content": pem},
                    },
                    {"type": "text", "text": "writing key.pem"},
                ),
                user(tool_result("toolu_1")),
            ],
        )
        served = read_history_page(FakePageReader(source.read(session, 10)), "s")
        part = served["turns"][-1]["parts"][0]
        joined = json.dumps(part)
        assert "MIIEvQIBADANBg" not in joined
        assert "BEGIN PRIVATE KEY" not in joined

    def test_thinking_text_and_summary_and_path_masked(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text=f"deploy with {SECRET}"),
                assistant(
                    {"type": "thinking", "thinking": f"about to use {SECRET}"},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Bash",
                        "input": {"command": f"curl -H 'Authorization: {SECRET}' https://x", "path": f"/safe/{SECRET}"},
                    },
                    {"type": "text", "text": "calling the endpoint"},
                ),
                user(tool_result("toolu_1")),
            ],
        )
        served = read_history_page(FakePageReader(source.read(session, 10)), "s")
        assert SECRET not in json.dumps(served)

    def test_mask_runs_before_char_truncation(self):
        """A secret straddling the cap boundary never leaks a raw prefix."""
        raw = "word " * 400 + SECRET
        turn = claude_turn(
            parts=({"kind": "thinking", "text": raw},),
        )
        served = read_history_page(FakePageReader([turn]), "s")
        text = served["turns"][0]["parts"][0]["text"]
        assert len(text) <= PART_MAX_CHARS
        # neither the whole secret nor its recognizable raw prefix survives
        assert SECRET not in text
        assert "sk-0123456" not in text

    def test_multiline_secret_split_by_line_cap_is_masked(self):
        """A PEM whose body sits inside the row cap but whose END fence
        sits beyond it is still caught — masking happens before capping."""
        body = [f"MIIEvQIBADANBg{i:04d}" for i in range(30)]
        rows = (
            ["-----BEGIN PRIVATE KEY-----"]
            + body
            + ["pad filler line"] * 10
            + ["-----END PRIVATE KEY-----"]
        )
        raw_diff = {
            "kind": "tool",
            "name": "Edit",
            "status": "done",
            "lines": tuple({"sign": "ctx", "text": text} for text in rows),
        }
        turn = claude_turn(parts=(raw_diff,))
        served = read_history_page(FakePageReader([turn]), "s")
        part = served["turns"][0]["parts"][0]
        joined = json.dumps(part)
        assert "BEGIN PRIVATE KEY" not in joined
        assert "MIIEvQIBADANBg" not in joined
        assert len(part["lines"]) <= TOOL_DIFF_MAX_LINES


# ── S3: caps ────────────────────────────────────────────────────────────


class TestCaps:
    def test_diff_rows_capped_at_32_with_flag_and_total(self):
        rows = tuple({"sign": "ctx", "text": f"line {i}"} for i in range(50))
        turn = claude_turn(
            parts=({"kind": "tool", "name": "Edit", "status": "done", "lines": rows, "added": 50, "removed": 0},)
        )
        served = read_history_page(FakePageReader([turn]), "s")
        part = served["turns"][0]["parts"][0]
        assert len(part["lines"]) == TOOL_DIFF_MAX_LINES
        assert part["truncated"] is True
        assert part["total_lines"] == 50

    def test_under_cap_diff_not_flagged(self):
        rows = tuple({"sign": "ctx", "text": f"line {i}"} for i in range(10))
        turn = claude_turn(parts=({"kind": "tool", "name": "Edit", "status": "done", "lines": rows},))
        part = read_history_page(FakePageReader([turn]), "s")["turns"][0]["parts"][0]
        assert len(part["lines"]) == 10
        assert "truncated" not in part

    def test_part_text_capped_after_masking(self):
        raw = (SECRET + " ") * 500
        turn = claude_turn(parts=({"kind": "thinking", "text": raw},))
        served = read_history_page(FakePageReader([turn]), "s")
        text = served["turns"][0]["parts"][0]["text"]
        assert len(text) <= PART_MAX_CHARS
        assert SECRET not in text

    def test_parts_per_turn_capped(self):
        parts = tuple({"kind": "tool", "name": "t", "status": "done"} for _ in range(MAX_PARTS_PER_TURN + 10))
        turn = claude_turn(parts=parts)
        served = read_history_page(FakePageReader([turn]), "s")
        assert len(served["turns"][0]["parts"]) == MAX_PARTS_PER_TURN

    def test_unknown_part_keys_are_dropped(self):
        turn = claude_turn(
            parts=(
                {"kind": "tool", "name": "t", "status": "done", "evil": {"x": 1}, "blob": "junk"},
            )
        )
        served = read_history_page(FakePageReader([turn]), "s")
        part = served["turns"][0]["parts"][0]
        assert set(part) <= {"kind", "name", "summary", "status", "path", "added", "removed", "lines", "truncated", "total_lines", "text"}

    def test_build_diff_rows_are_bounded_at_the_connector(self):
        rows, added, removed, total = compute_edit_diff(
            "\n".join(f"line {i}" for i in range(2000)),
            "\n".join(f"line {i}" for i in range(2000, 4000)),
        )
        assert len(rows) <= TOOL_DIFF_MAX_LINES
        assert added == 2000
        assert removed == 2000
        assert total == 4000


# ── S1/S4 integration through the real connector fixtures ───────────────


class TestClaudeFixturePage:
    def test_parts_survive_the_history_page(self, tmp_path):
        source, session = claude_fixture(
            tmp_path,
            [
                user(text="go"),
                assistant(
                    {"type": "thinking", "thinking": "hmm"},
                    {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {"file_path": "/repo/a.py"}},
                    {"type": "text", "text": "Reading a.py"},
                ),
                user(tool_result("toolu_1", content="contents")),
                user(text="and now?"),
                assistant({"type": "text", "text": "All good."}),
            ],
        )
        served = read_history_page(FakePageReader(source.read(session, 10)), "s")
        by_role = [turn["role"] for turn in served["turns"]]
        assert by_role == ["user", "assistant", "user", "assistant"]
        parts_of = {
            (turn["role"], turn["text"]): turn.get("parts")
            for turn in served["turns"]
        }
        assert parts_of[("user", "and now?")] is None
        assert parts_of[("assistant", "All good.")] is None
        tool_turn = parts_of[("assistant", "Reading a.py")]
        assert [p["kind"] for p in tool_turn] == ["thinking", "tool", "text"]
        assert tool_turn[1]["name"] == "Read"
        assert tool_turn[1]["path"] == "/repo/a.py"
        assert tool_turn[1]["status"] == "done"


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
