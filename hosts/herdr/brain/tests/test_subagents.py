"""Pure subagent discovery + masked reads (P132-48a, S1..S5).

Fixtures are synthetic files under ``tmp_path``; no operator data. The
module under test knows nothing about HTTP: the session root and the
clock arrive as parameters.
"""

from __future__ import annotations

import builtins
import json
import os
import pathlib
import time
from datetime import datetime, timezone

import pytest

from herdr_brain import subagents
from herdr_brain.subagents import (
    InvalidAgentId,
    SubagentNotFound,
    list_subagents,
    read_subagent,
)

NOW = 1_800_000_000.0
AID = "a1b2c3d4e5f60718"
AID2 = "a0f0f0f0f0f0f0f0f"


# -- fixture helpers ----------------------------------------------------------


def _session(tmp_path: pathlib.Path, name: str = "sess-1") -> pathlib.Path:
    session = tmp_path / name
    (session / "subagents").mkdir(parents=True)
    return session


def _jsonl(events: list) -> str:
    return "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events) + "\n"


def _user(text, **extra) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}, **extra}


def _assistant(*blocks) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _tool_use(tool_id: str, name: str, **input_data) -> dict:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": input_data}


def _tool_result(tool_id: str, content, is_error: bool = False) -> dict:
    return {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": tool_id,
                    "content": content,
                    "is_error": is_error,
                }
            ],
        },
    }


def _write_agent(
    session: pathlib.Path,
    agent_id: str,
    events: list,
    meta=None,
    log_age: float = 10.0,
    raw_meta: str | None = None,
) -> pathlib.Path:
    """Writes ``agent-<id>.jsonl`` (+ meta) with the log ``log_age`` s old at NOW."""
    folder = session / "subagents"
    log = folder / f"agent-{agent_id}.jsonl"
    log.write_text(_jsonl(events), encoding="utf-8")
    os.utime(log, (NOW - log_age, NOW - log_age))
    if raw_meta is not None:
        (folder / f"agent-{agent_id}.meta.json").write_text(raw_meta, encoding="utf-8")
    elif meta is not None:
        (folder / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return log


def _simple_events(prompt: str = "Do the thing") -> list:
    return [
        _user(prompt, timestamp="2026-12-19T10:00:00.000Z"),
        _assistant(_text("working")),
        _assistant(_text("All done, here is the report.")),
    ]


class _FsSpy:
    """Counts every filesystem entry point the module could use."""

    NAMES_OS = ("stat", "lstat", "scandir", "listdir", "open", "readlink")

    def __init__(self, monkeypatch):
        self.calls: list = []
        for name in self.NAMES_OS:
            real = getattr(os, name)
            monkeypatch.setattr(os, name, self._wrap(f"os.{name}", real))
        monkeypatch.setattr(os.path, "realpath", self._wrap("os.path.realpath", os.path.realpath))
        monkeypatch.setattr(builtins, "open", self._wrap("open", builtins.open))
        for name in ("stat", "resolve", "open", "iterdir", "exists", "is_file"):
            real = getattr(pathlib.Path, name)
            monkeypatch.setattr(pathlib.Path, name, self._wrap(f"Path.{name}", real, method=True))

    def _wrap(self, label, real, method=False):
        calls = self.calls

        def spy(*args, **kwargs):
            calls.append(label)
            return real(*args, **kwargs)

        return spy


# -- S1: strict id validation, before any filesystem access ---------------------


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "../x",
        "../../etc/passwd",
        "A1b2c3d4",
        "a1B2c3d4",
        "a12345",  # one hex digit short of the 6 minimum
        "a" + "1" * 33,  # one over the 32 maximum
        "a1b2c3d4\n",  # `$` would accept a trailing newline
        "a1b2c3\x00",
        "agent-a1b2c3d4",
        "b1b2c3d4",
        "a1b2c3d4.jsonl",
        "a1b2c3d4/..",
        " a1b2c3d4",
        None,
        1234567,
        b"a1b2c3d4",
    ],
)
def test_s1_invalid_agent_id_is_typed_error_without_touching_the_filesystem(
    tmp_path, monkeypatch, bad_id
):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={"finished": True})
    spy = _FsSpy(monkeypatch)
    with pytest.raises(InvalidAgentId):
        read_subagent(session, bad_id, now=NOW)
    assert spy.calls == []


def test_s1_error_types_are_distinct_and_carry_no_raw_id(tmp_path):
    session = _session(tmp_path)
    with pytest.raises(subagents.SubagentError):
        read_subagent(session, "../x", now=NOW)
    with pytest.raises(subagents.SubagentError):
        read_subagent(session, AID, now=NOW)
    assert not issubclass(SubagentNotFound, InvalidAgentId)
    assert not issubclass(InvalidAgentId, SubagentNotFound)
    with pytest.raises(InvalidAgentId) as info:
        read_subagent(session, "../../secret-path", now=NOW)
    assert "secret-path" not in str(info.value)


@pytest.mark.parametrize("good_id", ["a123456", "a" + "f" * 32, AID])
def test_s1_boundary_valid_ids_pass_validation_and_reach_the_filesystem(tmp_path, good_id):
    session = _session(tmp_path)
    with pytest.raises(SubagentNotFound):
        read_subagent(session, good_id, now=NOW)


# -- S2: containment ------------------------------------------------------------


def test_s2_symlinked_log_escaping_the_root_is_not_found(tmp_path):
    session = _session(tmp_path)
    outside = tmp_path / "outside.jsonl"
    outside.write_text(_jsonl([_user("TOPSECRETOUTSIDE")]), encoding="utf-8")
    link = session / "subagents" / f"agent-{AID}.jsonl"
    link.symlink_to(outside)
    (session / "subagents" / f"agent-{AID}.meta.json").write_text(
        json.dumps({"finished": True}), encoding="utf-8"
    )
    with pytest.raises(SubagentNotFound):
        read_subagent(session, AID, now=NOW)
    assert list_subagents(session, now=NOW) == []


def test_s2_symlinked_meta_escaping_the_root_is_ignored(tmp_path):
    session = _session(tmp_path)
    outside = tmp_path / "outside.meta.json"
    outside.write_text(json.dumps({"finished": True, "description": "LEAKED-DESC"}), encoding="utf-8")
    _write_agent(session, AID, _simple_events(), log_age=60 * 60)
    (session / "subagents" / f"agent-{AID}.meta.json").symlink_to(outside)
    rows = list_subagents(session, now=NOW)
    assert [r["agent_id"] for r in rows] == [AID]
    assert rows[0]["description"] == ""
    assert rows[0]["status"] == "stale"  # the escaping meta never said `finished`
    assert "LEAKED-DESC" not in json.dumps(rows)


def test_s2_symlink_inside_the_root_to_a_sibling_is_still_contained(tmp_path):
    session = _session(tmp_path)
    real = _write_agent(session, AID, _simple_events("inner prompt"), meta={"finished": True})
    alias = session / "subagents" / f"agent-{AID2}.jsonl"
    alias.symlink_to(real)
    # Inside the folder: allowed by containment, yet only real ids are served.
    assert read_subagent(session, AID, now=NOW)["prompt"] == "inner prompt"


def test_s2_subagents_folder_symlinked_out_of_the_session_is_empty(tmp_path):
    session = tmp_path / "sess-evil"
    session.mkdir()
    foreign = tmp_path / "foreign" / "subagents"
    foreign.mkdir(parents=True)
    other_session = tmp_path / "foreign"
    _write_agent(other_session, AID, _simple_events("FOREIGN"), meta={"finished": True})
    (session / "subagents").symlink_to(foreign)
    assert list_subagents(session, now=NOW) == []
    with pytest.raises(SubagentNotFound):
        read_subagent(session, AID, now=NOW)


def test_s2_id_from_another_session_is_not_found(tmp_path):
    mine = _session(tmp_path, "mine")
    theirs = _session(tmp_path, "theirs")
    _write_agent(theirs, AID, _simple_events("not yours"), meta={"finished": True})
    with pytest.raises(SubagentNotFound):
        read_subagent(mine, AID, now=NOW)
    assert list_subagents(mine, now=NOW) == []


def test_s2_only_reads_under_the_given_session_dir(tmp_path, monkeypatch):
    session = _session(tmp_path, "mine")
    _write_agent(session, AID, _simple_events(), meta={"finished": True})
    _session(tmp_path, "theirs")
    opened: list = []
    real_open = builtins.open

    def recording_open(file, *args, **kwargs):
        opened.append(os.fspath(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", recording_open)
    real_os_open = os.open

    def recording_os_open(path, *args, **kwargs):
        opened.append(os.fspath(path))
        return real_os_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", recording_os_open)
    read_subagent(session, AID, now=NOW)
    list_subagents(session, now=NOW)
    root = os.path.realpath(session)
    assert opened
    assert all(os.path.realpath(p).startswith(root + os.sep) for p in opened)


def test_s2_non_agent_files_and_foreign_names_are_ignored(tmp_path):
    session = _session(tmp_path)
    folder = session / "subagents"
    for name in (
        "agent-ABCDEF1234.jsonl",
        "agent-zzzzzzzz.jsonl",
        "acompact-a1b2c3d4.jsonl",
        "agent-a1b2c3d4.txt",
        "notes.md",
        "agent-a1b2.jsonl",
    ):
        (folder / name).write_text("{}\n", encoding="utf-8")
    (folder / "agent-a1b2c3d4").mkdir()
    assert list_subagents(session, now=NOW) == []


# -- S3: masking + caps -----------------------------------------------------------


SECRET = "sk-ant-" + "Zq9" * 12
PEM_HEAD = "-----BEGIN RSA PRIVATE KEY-----"
PEM_TAIL = "-----END RSA PRIVATE KEY-----"


def test_s3_secrets_in_every_outgoing_field_are_masked(tmp_path):
    session = _session(tmp_path)
    events = [
        _user(f"Use key {SECRET} for the job"),
        _assistant(_text(f"I will export {SECRET}"), _tool_use("t1", "Bash", command=f"curl -H 'x: {SECRET}'")),
        _tool_result("t1", f"echo {SECRET}"),
        _assistant(_text(f"Final: {SECRET}")),
    ]
    _write_agent(session, AID, events, meta={"finished": True, "description": f"deploy with {SECRET}"})
    rows = list_subagents(session, now=NOW)
    detail = read_subagent(session, AID, now=NOW)
    dump = json.dumps(rows) + json.dumps(detail)
    assert "Zq9Zq9" not in dump
    assert SECRET not in dump
    assert "[masked]" in rows[0]["description"]
    assert "[masked]" in detail["prompt"]
    assert "[masked]" in detail["report"]
    # hint prefix is dropped too: excerpts are unhinted
    assert "sk-ant-" not in dump


def test_s3_pem_split_across_steps_is_masked(tmp_path):
    session = _session(tmp_path)
    body1 = "MIIEowIBAAKCAQEAunique1body1line"
    body2 = "Qm9keVR3b1VuaXF1ZUJvZHlMaW5l"
    events = [
        _user("go"),
        _assistant(_text(f"{PEM_HEAD}\n{body1}")),
        _assistant(_text("middle step\n" + body2)),
        _assistant(_text(f"tail\n{PEM_TAIL}\nafter the key")),
        _assistant(_text("report")),
    ]
    _write_agent(session, AID, events, meta={"finished": True})
    detail = read_subagent(session, AID, now=NOW)
    dump = json.dumps(detail)
    assert body1 not in dump
    assert body2 not in dump
    assert PEM_HEAD not in dump
    assert "[masked:private-key]" in dump
    assert "after the key" in dump  # text outside the block survives
    assert len(detail["steps"]) == 3


def test_s3_tool_input_keeps_newlines_so_embedded_pem_is_masked(tmp_path):
    session = _session(tmp_path)
    key = f"{PEM_HEAD}\nQUJDREVGR0hJSktMTU5PUA==\n{PEM_TAIL}"
    events = [
        _user("go"),
        _assistant(_tool_use("t1", "Write", file_path="/tmp/k.pem", content=key)),
        _tool_result("t1", "ok"),
        _assistant(_text("done")),
    ]
    _write_agent(session, AID, events, meta={"finished": True})
    dump = json.dumps(read_subagent(session, AID, now=NOW))
    assert "QUJDREVGR0hJSktMTU5PUA" not in dump
    assert "[masked:private-key]" in dump


def test_s3_secret_straddling_the_field_cap_does_not_leak(tmp_path):
    session = _session(tmp_path)
    cap = subagents.MAX_FIELD_CHARS
    for offset in (-4, -2, 0, 3, 8, 20):
        lead = "x" * (cap + offset)
        events = [
            _user("go"),
            _assistant(_text(f"{lead} {SECRET} tail")),
            _assistant(_text("end")),
        ]
        _write_agent(session, AID, events, meta={"finished": True})
        detail = read_subagent(session, AID, now=NOW)
        dump = json.dumps(detail)
        assert "Zq9Zq9" not in dump
        assert "sk-ant" not in dump


def test_s3_secret_straddling_the_prompt_and_description_caps_does_not_leak(tmp_path):
    session = _session(tmp_path)
    lead_prompt = "p" * (subagents.MAX_PROMPT_CHARS - 5)
    lead_desc = "d" * (subagents.MAX_DESCRIPTION_CHARS - 5)
    _write_agent(
        session,
        AID,
        [_user(f"{lead_prompt}{SECRET}"), _assistant(_text("x"))],
        meta={"finished": True, "description": f"{lead_desc}{SECRET}"},
    )
    dump = json.dumps(read_subagent(session, AID, now=NOW)) + json.dumps(list_subagents(session, now=NOW))
    assert "Zq9Zq9" not in dump
    assert "sk-ant" not in dump


def test_s3_oversized_fields_are_truncated_with_explicit_flags(tmp_path):
    session = _session(tmp_path)
    huge = "w" * (subagents.MAX_PROMPT_CHARS * 3)
    events = [
        _user(huge),
        _assistant(_text("y" * (subagents.MAX_FIELD_CHARS * 2))),
        _assistant(_tool_use("t1", "Bash", command="c" * (subagents.MAX_FIELD_CHARS * 2))),
        _tool_result("t1", "r" * (subagents.MAX_FIELD_CHARS * 2)),
        _assistant(_text("z" * (subagents.MAX_REPORT_CHARS * 2))),
    ]
    _write_agent(session, AID, events, meta={"finished": True, "description": "D" * 5000})
    detail = read_subagent(session, AID, now=NOW)
    assert detail["prompt_truncated"] is True
    assert len(detail["prompt"]) <= subagents.MAX_PROMPT_CHARS
    assert detail["prompt"].endswith("…")
    text_step, tool_step = detail["steps"]
    assert text_step["truncated"] is True
    assert len(text_step["text"]) <= subagents.MAX_FIELD_CHARS
    assert tool_step["kind"] == "tool"
    assert tool_step["truncated"] is True
    assert len(tool_step["input"]) <= subagents.MAX_FIELD_CHARS
    assert len(tool_step["result"]) <= subagents.MAX_FIELD_CHARS
    assert detail["report_truncated"] is True
    assert len(detail["report"]) <= subagents.MAX_REPORT_CHARS
    row = list_subagents(session, now=NOW)[0]
    assert len(row["description"]) <= subagents.MAX_DESCRIPTION_CHARS
    assert row["description"].endswith("…")


def test_s3_short_fields_are_not_flagged(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events("short"), meta={"finished": True})
    detail = read_subagent(session, AID, now=NOW)
    assert detail["prompt_truncated"] is False
    assert detail["report_truncated"] is False
    assert detail["steps_truncated"] is False
    assert all(step["truncated"] is False for step in detail["steps"])


def test_s3_step_count_is_capped_keeping_the_newest(tmp_path):
    session = _session(tmp_path)
    total = subagents.MAX_STEPS + 25
    events = [_user("go")] + [_assistant(_text(f"step-{i}")) for i in range(total)]
    _write_agent(session, AID, events, meta=None, log_age=5)
    detail = read_subagent(session, AID, now=NOW)
    assert len(detail["steps"]) == subagents.MAX_STEPS
    assert detail["steps_truncated"] is True
    assert detail["steps_omitted"] == 25
    assert detail["steps"][-1]["text"] == f"step-{total - 1}"
    assert detail["steps"][0]["text"] == "step-25"


def test_s3_huge_log_reads_head_prompt_and_tail_window(tmp_path):
    session = _session(tmp_path)
    log = session / "subagents" / f"agent-{AID}.jsonl"
    filler = json.dumps(_assistant(_text("f" * 4000)))
    with open(log, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(_user("first prompt kept")) + "\n")
        for _ in range(900):  # ~3.6 MB > the whole-file limit
            fh.write(filler + "\n")
        fh.write(json.dumps(_assistant(_text("latest step visible"))) + "\n")
    os.utime(log, (NOW - 5, NOW - 5))
    assert log.stat().st_size > subagents.MAX_WHOLE_READ_BYTES
    detail = read_subagent(session, AID, now=NOW)
    assert detail["prompt"] == "first prompt kept"
    assert detail["steps"][-1]["text"] == "latest step visible"
    assert detail["steps_truncated"] is True
    assert len(detail["steps"]) <= subagents.MAX_STEPS


def test_s3_masking_switch_off_is_respected(tmp_path, monkeypatch):
    monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "off")
    session = _session(tmp_path)
    _write_agent(session, AID, [_user(f"key {SECRET}"), _assistant(_text("x"))], meta={"finished": True})
    assert SECRET in read_subagent(session, AID, now=NOW)["prompt"]


# -- S4: states with an injected clock ------------------------------------------


def test_s4_finished_meta_wins_even_with_an_old_log(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={"finished": True}, log_age=10 * 3600)
    assert list_subagents(session, now=NOW)[0]["status"] == "finished"
    assert read_subagent(session, AID, now=NOW)["status"] == "finished"


def test_s4_unfinished_recent_log_is_running(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={"description": "d"}, log_age=60)
    assert list_subagents(session, now=NOW)[0]["status"] == "running"
    assert read_subagent(session, AID, now=NOW)["status"] == "running"


def test_s4_unfinished_old_log_is_stale_ghost(tmp_path):
    session = _session(tmp_path)
    window = subagents.QUIET_RUNNING_SECONDS
    _write_agent(session, AID, _simple_events(), meta={"finished": False}, log_age=window + 60)
    assert list_subagents(session, now=NOW)[0]["status"] == "stale"
    assert read_subagent(session, AID, now=NOW)["status"] == "stale"


def test_s4_window_edge_and_clock_injection(tmp_path):
    session = _session(tmp_path)
    window = subagents.QUIET_RUNNING_SECONDS
    assert window == 30 * 60
    _write_agent(session, AID, _simple_events(), meta={}, log_age=0)
    mtime = NOW
    assert list_subagents(session, now=mtime + window - 1)[0]["status"] == "running"
    assert list_subagents(session, now=mtime + window)[0]["status"] == "stale"
    assert list_subagents(session, now=mtime + window + 5)[0]["status"] == "stale"


def test_s4_finished_must_be_literally_true(tmp_path):
    session = _session(tmp_path)
    window = subagents.QUIET_RUNNING_SECONDS
    _write_agent(session, AID, _simple_events(), meta={"finished": "true"}, log_age=window + 1)
    _write_agent(session, AID2, _simple_events(), meta={"finished": 1}, log_age=window + 1)
    statuses = {r["agent_id"]: r["status"] for r in list_subagents(session, now=NOW)}
    assert statuses == {AID: "stale", AID2: "stale"}


def test_s4_default_clock_is_wall_time(tmp_path):
    session = _session(tmp_path)
    log = _write_agent(session, AID, _simple_events(), meta={})
    os.utime(log, None)  # touched just now
    assert list_subagents(session)[0]["status"] == "running"
    old = time.time() - 3 * 3600
    os.utime(log, (old, old))
    assert list_subagents(session)[0]["status"] == "stale"


def test_s4_resumed_subagent_with_unfinished_meta_is_running_again(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={"description": "resumed"}, log_age=30)
    assert read_subagent(session, AID, now=NOW)["status"] == "running"
    assert read_subagent(session, AID, now=NOW)["report"] is None


def test_s4_listing_rows_shape_and_order(tmp_path):
    session = _session(tmp_path)
    _write_agent(
        session,
        AID,
        [_user("p", timestamp="2026-12-19T10:00:00.000Z"), _assistant(_text("x"))],
        meta={"finished": True, "description": "first"},
    )
    _write_agent(
        session,
        AID2,
        [_user("p", timestamp="2026-12-19T11:30:00.000Z"), _assistant(_text("x"))],
        meta={"description": "second"},
    )
    rows = list_subagents(session, now=NOW)
    assert [r["agent_id"] for r in rows] == [AID2, AID]  # newest first
    assert set(rows[0]) == {"agent_id", "description", "status", "started_at"}
    assert rows[0]["started_at"] == "2026-12-19T11:30:00Z"
    assert rows[1]["description"] == "first"
    assert rows[1]["status"] == "finished"


def test_s4_started_at_falls_back_to_the_log_mtime(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, [_user("no timestamp here"), _assistant(_text("x"))], meta={}, log_age=100)
    expected = datetime.fromtimestamp(NOW - 100, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert list_subagents(session, now=NOW)[0]["started_at"] == expected


def test_s4_list_is_capped(tmp_path):
    session = _session(tmp_path)
    for i in range(subagents.MAX_SUBAGENTS + 7):
        _write_agent(session, f"a{i:08x}", _simple_events(), meta={"finished": True})
    assert len(list_subagents(session, now=NOW)) == subagents.MAX_SUBAGENTS


def test_s4_log_without_meta_is_listed_never_finished(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta=None, log_age=60)
    _write_agent(session, AID2, _simple_events(), meta=None, log_age=3 * 3600)
    rows = {r["agent_id"]: r for r in list_subagents(session, now=NOW)}
    assert rows[AID]["status"] == "running" and rows[AID]["description"] == ""
    assert rows[AID2]["status"] == "stale"


# -- reading shape ---------------------------------------------------------------


def test_read_finished_returns_prompt_steps_report(tmp_path):
    session = _session(tmp_path)
    events = [
        {"type": "summary", "summary": "ignored"},
        _user("Investigate the flaky test"),
        _assistant({"type": "thinking", "thinking": "hmm"}, _text("Let me look"), _tool_use("t1", "Read", file_path="/a/b.py")),
        _tool_result("t1", [{"type": "text", "text": "file body"}]),
        _assistant(_tool_use("t2", "Bash", command="false")),
        _tool_result("t2", "boom", is_error=True),
        _user("follow-up from parent"),
        _assistant(_text("Root cause: a race.")),
    ]
    _write_agent(session, AID, events, meta={"finished": True, "description": "flaky"})
    detail = read_subagent(session, AID, now=NOW)
    assert detail["agent_id"] == AID
    assert detail["status"] == "finished"
    assert detail["prompt"] == "Investigate the flaky test"
    assert detail["report"] == "Root cause: a race."
    kinds = [s["kind"] for s in detail["steps"]]
    assert kinds == ["thinking", "text", "tool", "tool", "user"]
    read_step = detail["steps"][2]
    assert read_step["name"] == "Read"
    assert "file_path: /a/b.py" in read_step["input"]
    assert read_step["result"] == "file body"
    assert read_step["is_error"] is False and read_step["matched"] is True
    bash_step = detail["steps"][3]
    assert bash_step["is_error"] is True and bash_step["result"] == "boom"
    assert detail["steps"][4]["text"] == "follow-up from parent"
    assert detail["skipped_lines"] == 0
    # the report is not repeated as the last step
    assert all(s.get("text") != "Root cause: a race." for s in detail["steps"])


def test_read_running_has_no_report_and_keeps_last_text_step(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={}, log_age=5)
    detail = read_subagent(session, AID, now=NOW)
    assert detail["report"] is None
    assert detail["steps"][-1]["text"] == "All done, here is the report."


def test_read_unmatched_tool_use_is_pending(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, [_user("p"), _assistant(_tool_use("t9", "Bash", command="sleep 1"))], meta={}, log_age=5)
    step = read_subagent(session, AID, now=NOW)["steps"][0]
    assert step["matched"] is False and step["result"] == ""


def test_read_prompt_accepts_content_block_lists(tmp_path):
    session = _session(tmp_path)
    events = [{"type": "user", "message": {"role": "user", "content": [_text("block prompt")]}}, _assistant(_text("ok"))]
    _write_agent(session, AID, events, meta={})
    assert read_subagent(session, AID, now=NOW)["prompt"] == "block prompt"


# -- S5: robustness ---------------------------------------------------------------


def test_s5_missing_or_empty_dirs_yield_empty_lists(tmp_path):
    assert list_subagents(tmp_path / "does-not-exist", now=NOW) == []
    bare = tmp_path / "bare-session"
    bare.mkdir()
    assert list_subagents(bare, now=NOW) == []
    assert list_subagents(_session(tmp_path), now=NOW) == []
    for junk in (None, "", 42):
        assert list_subagents(junk, now=NOW) == []
    with pytest.raises(SubagentNotFound):
        read_subagent(tmp_path / "does-not-exist", AID, now=NOW)
    with pytest.raises(SubagentNotFound):
        read_subagent(None, AID, now=NOW)


@pytest.mark.parametrize("raw", ["{not json", "[]", "null", '"text"', "", "\x00\x01", "{" * 5000])
def test_s5_corrupt_meta_still_lists_the_row_and_never_raises(tmp_path, raw):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), raw_meta=raw, log_age=30)
    rows = list_subagents(session, now=NOW)
    assert [(r["agent_id"], r["status"], r["description"]) for r in rows] == [(AID, "running", "")]
    assert read_subagent(session, AID, now=NOW)["status"] == "running"


def test_s5_meta_with_odd_field_types_is_tolerated(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={"description": {"x": 1}, "finished": ["y"]}, log_age=5)
    row = list_subagents(session, now=NOW)[0]
    assert row["description"] == "" and row["status"] == "running"


def test_s5_invalid_lines_are_skipped_and_counted(tmp_path):
    session = _session(tmp_path)
    events = [
        _user("prompt survives"),
        "{this is not json",
        _assistant(_text("step one")),
        "[1, 2, 3]",
        '{"type": "assistant", "message": 5}',
        '{"type": "assistant", "message": {"content": [7, null, {"type": "tool_use"}]}}',
        _assistant(_text("step two")),
    ]
    _write_agent(session, AID, events, meta={"finished": True})
    detail = read_subagent(session, AID, now=NOW)
    assert detail["prompt"] == "prompt survives"
    assert [s["text"] for s in detail["steps"] if s["kind"] == "text"] == ["step one"]
    assert detail["report"] == "step two"
    assert detail["skipped_lines"] >= 1


def test_s5_half_written_last_line_and_non_utf8_bytes(tmp_path):
    session = _session(tmp_path)
    log = _write_agent(session, AID, _simple_events("first"), meta={}, log_age=5)
    with open(log, "ab") as fh:
        fh.write(b'\xff\xfe{"type":"assistant","mess')
    detail = read_subagent(session, AID, now=NOW)
    assert detail["prompt"] == "first"
    assert detail["skipped_lines"] >= 1


def test_s5_empty_and_binary_logs_do_not_raise(tmp_path):
    session = _session(tmp_path)
    folder = session / "subagents"
    (folder / f"agent-{AID}.jsonl").write_bytes(b"")
    (folder / f"agent-{AID2}.jsonl").write_bytes(bytes(range(256)) * 50)
    ids = {r["agent_id"] for r in list_subagents(session, now=NOW)}
    assert ids == {AID, AID2}
    for agent in (AID, AID2):
        detail = read_subagent(session, agent, now=NOW)
        assert detail["steps"] == [] and detail["prompt"] == ""


def test_s5_unreadable_log_is_not_found_not_an_exception(tmp_path):
    session = _session(tmp_path)
    log = _write_agent(session, AID, _simple_events(), meta={})
    log.chmod(0)
    try:
        if os.access(log, os.R_OK):  # running as root: permissions do not bite
            pytest.skip("cannot make the file unreadable")
        with pytest.raises(SubagentNotFound):
            read_subagent(session, AID, now=NOW)
        assert [r["agent_id"] for r in list_subagents(session, now=NOW)] == [AID]
    finally:
        log.chmod(0o644)


def test_s5_session_dir_may_be_str_or_path(tmp_path):
    session = _session(tmp_path)
    _write_agent(session, AID, _simple_events(), meta={"finished": True})
    assert list_subagents(str(session), now=NOW) == list_subagents(session, now=NOW)
    assert read_subagent(str(session), AID, now=NOW)["status"] == "finished"


def test_s5_module_adds_no_dependencies_and_no_http():
    source = pathlib.Path(subagents.__file__).read_text(encoding="utf-8")
    for forbidden in ("fastapi", "starlette", "aiohttp", "requests", "httpx", "import server", "from . import server"):
        assert forbidden not in source
