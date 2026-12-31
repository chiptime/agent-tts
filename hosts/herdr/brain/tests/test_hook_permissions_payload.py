"""Hook-permission payload (P132-66a): masked ``tool_input`` + ``options``.

The PWA card used to show one masked line per held request. The list
payload now carries the tool's REAL input — masked on the whole text
BEFORE the 8-line cut — and the structured options the hook request
declared, both strictly additive: every pre-existing field keeps its
value and the binary allow/deny answer contract is untouched. These pins
hold: mask-before-truncate (a PEM block inside, straddling and beyond
line 8; a provider key bisected by the per-line cap), zero raw secret
bytes in the serialized route response, outbound-only masking (the
stored record keeps its bytes), the option shape rules, and that the
voice/LLM context never ingests the new field.
"""

from __future__ import annotations

import hashlib
import json
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.hook_permissions import (
    DECISION_ALLOW,
    DECISION_DENY,
    OPTION_DESCRIPTION_MAX_CHARS,
    OPTION_LABEL_MAX_CHARS,
    OPTIONS_MAX,
    TOOL_INPUT_LINE_MAX_CHARS,
    TOOL_INPUT_MAX_LINES,
    HookPermissionBroker,
    HookPermissionSocketServer,
    normalize_options,
    project_tool_input,
    run_hook,
)
from tests.conftest import SETTINGS_KWARGS

SECRET_COMMAND = "export API_KEY=sk-ant-api03-real-secret-value-123456 && deploy"
LEGACY_KEYS = {
    "request_id",
    "tool_name",
    "summary",
    "session_id",
    "cwd",
    "pane_id",
    "agent",
    "created_at",
    "expires_in_s",
}
NEW_KEYS = {"tool_input", "tool_input_extra_lines", "options"}


def _pem(label: str, body_lines: int = 10) -> str:
    """A realistic multi-line RSA private key block with a distinctive body."""
    body = [
        hashlib.sha256(f"{label}-{i}".encode()).hexdigest() * 2 for i in range(body_lines)
    ]
    return (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        + "\n".join(body)
        + "\n-----END RSA PRIVATE KEY-----"
    )


def _pem_body(pem: str) -> list:
    return [line for line in pem.split("\n") if not line.startswith("-----")]


def make_broker(**kwargs) -> HookPermissionBroker:
    return HookPermissionBroker(**kwargs)


# -- S4: tool_input capped at 8 lines + tool_input_extra_lines, additive ----


def test_payload_adds_the_new_fields_and_keeps_every_legacy_field():
    broker = make_broker(timeout_s=10)
    held = broker.hold(
        tool_name="Bash",
        tool_input={"command": "echo hi"},
        session_id="ses-abc",
        cwd="/repo",
        pane_id="w1:p2",
        agent="claude",
    )
    item = broker.pending()[0]
    assert set(item) == LEGACY_KEYS | NEW_KEYS
    # Every pre-existing field keeps its value (additive only).
    assert item["request_id"] == held.request_id
    assert item["tool_name"] == "Bash"
    assert item["summary"] == "command: echo hi"
    assert item["session_id"] == "ses-abc"
    assert item["cwd"] == "/repo"
    assert item["pane_id"] == "w1:p2"
    assert item["agent"] == "claude"
    assert item["created_at"] == held.created_at
    assert item["expires_in_s"] == 10.0
    # The new fields.
    assert item["tool_input"] == "command: echo hi"
    assert item["tool_input_extra_lines"] == 0
    assert item["options"] == []


def test_tool_input_renders_the_real_input_one_entry_per_line():
    broker = make_broker()
    broker.hold(
        tool_name="Edit",
        tool_input={
            "file_path": "/repo/app.py",
            "old_string": "def foo():\n    pass",
            "replace_all": False,
        },
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    assert item["tool_input"] == (
        "file_path: /repo/app.py\n"
        "old_string: def foo():\n"
        "    pass\n"
        "replace_all: false"
    )
    assert item["tool_input_extra_lines"] == 0
    # The one-line summary is untouched by the new field.
    assert item["summary"] == "file_path: /repo/app.py"


@pytest.mark.parametrize(
    "lines, extra",
    [(1, 0), (7, 0), (8, 1), (12, 5)],
)
def test_tool_input_is_capped_at_eight_lines_with_an_extra_count(lines, extra):
    broker = make_broker()
    content = "\n".join(f"line-{i}" for i in range(lines))
    broker.hold(
        tool_name="Write",
        tool_input={"file_path": "/repo/out.txt", "content": content},
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    shown = item["tool_input"].split("\n")
    assert len(shown) == min(lines + 1, TOOL_INPUT_MAX_LINES)
    assert shown[0] == "file_path: /repo/out.txt"
    assert shown[1] == "content: line-0"
    assert item["tool_input_extra_lines"] == extra


def test_a_huge_single_line_is_capped_per_line_after_masking():
    broker = make_broker()
    broker.hold(
        tool_name="Bash",
        tool_input={"command": "x" * 60_000},
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    # The cap is the line's total length, ellipsis included.
    assert item["tool_input"] == (
        "command: " + "x" * (TOOL_INPUT_LINE_MAX_CHARS - 10) + "…"
    )
    assert len(item["tool_input"]) == TOOL_INPUT_LINE_MAX_CHARS
    assert item["tool_input_extra_lines"] == 0
    # The whole card stays bounded: 8 lines at most, each one capped.
    assert len(item["tool_input"]) <= TOOL_INPUT_MAX_LINES * (TOOL_INPUT_LINE_MAX_CHARS + 1)


@pytest.mark.parametrize(
    "tool_input, expected",
    [(None, ""), ({}, ""), ([1, "b"], '[1, "b"]'), ("raw", '"raw"')],
)
def test_non_dict_inputs_render_as_json_or_empty(tool_input, expected):
    broker = make_broker()
    broker.hold(tool_name="X", tool_input=tool_input, session_id="s", cwd="/")
    item = broker.pending()[0]
    assert item["tool_input"] == expected
    assert item["tool_input_extra_lines"] == 0


def test_project_tool_input_is_a_pure_function():
    text, extra = project_tool_input({"command": "a\nb\nc"})
    assert (text, extra) == ("command: a\nb\nc", 0)


# -- S5: mask BEFORE truncate, outbound-only ---------------------------------


def test_pem_inside_the_first_lines_is_masked():
    pem = _pem("inside")
    broker = make_broker()
    broker.hold(
        tool_name="Write",
        tool_input={"file_path": "/home/op/.ssh/id_rsa", "content": pem},
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    assert item["tool_input"] == (
        "file_path: /home/op/.ssh/id_rsa\ncontent: [masked:private-key]"
    )
    assert item["tool_input_extra_lines"] == 0
    assert "-----BEGIN" not in item["tool_input"]
    for line in _pem_body(pem):
        assert line not in item["tool_input"]


def test_pem_straddling_line_8_is_masked_before_the_cut():
    pem = _pem("straddle")
    before = "\n".join(f"head-{i}" for i in range(6))
    after = "\n".join(f"tail-{i}" for i in range(4))
    broker = make_broker()
    broker.hold(
        tool_name="Write",
        tool_input={
            "file_path": "/tmp/k.pem",
            "content": f"{before}\n{pem}\n{after}",
        },
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    shown = item["tool_input"].split("\n")
    # 7 lines, then the whole block collapsed onto ONE masked line...
    assert len(shown) == TOOL_INPUT_MAX_LINES
    assert shown[:7] == ["file_path: /tmp/k.pem"] + [
        f"content: head-{i}" if i == 0 else f"head-{i}" for i in range(6)
    ]
    assert shown[7] == "[masked:private-key]"
    # ...and the 4 lines after END are the omitted ones.
    assert item["tool_input_extra_lines"] == 4
    assert "-----BEGIN" not in item["tool_input"]
    assert "-----END" not in item["tool_input"]
    for line in _pem_body(pem):
        assert line not in item["tool_input"]
    for i in range(4):
        assert f"tail-{i}" not in item["tool_input"]


def test_pem_starting_beyond_line_8_never_leaks():
    pem = _pem("beyond")
    before = "\n".join(f"head-{i}" for i in range(10))
    broker = make_broker()
    broker.hold(
        tool_name="Write",
        tool_input={"file_path": "/tmp/k.pem", "content": f"{before}\n{pem}\nafter"},
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    shown = item["tool_input"].split("\n")
    assert len(shown) == TOOL_INPUT_MAX_LINES
    assert shown[-1] == "head-6"
    # file_path + 10 heads + 1 collapsed block + 1 after = 13 masked
    # lines → 5 omitted.
    assert item["tool_input_extra_lines"] == 5
    for needle in ("-----BEGIN", "-----END", "after", *_pem_body(pem)):
        assert needle not in item["tool_input"]


def test_provider_key_bisected_by_the_line_cap_is_masked_first():
    # The key starts inside the cap and ends beyond it: cut FIRST, the
    # fragment would be too short for the detector and leak raw.
    key = "sk-ant-" + "A1b2C3d4" * 6
    command = "x" * 395 + " " + key + " tail"
    assert len(command) > TOOL_INPUT_LINE_MAX_CHARS
    broker = make_broker()
    broker.hold(
        tool_name="Bash", tool_input={"command": command}, session_id="s", cwd="/"
    )
    item = broker.pending()[0]
    assert len(item["tool_input"]) == TOOL_INPUT_LINE_MAX_CHARS
    assert item["tool_input"].endswith("…")
    assert key not in item["tool_input"]
    assert "sk-a" not in item["tool_input"]  # not even the bisected fragment
    assert "A1b2C3d4" not in item["tool_input"]


def test_tool_input_masking_is_unhinted_like_every_excerpt():
    # No KEY=value assignment here, so the provider detector is the one
    # that fires — and only it carries the optional prefix hint.
    command = "deploy --key sk-ant-api03-real-secret-value-123456"
    broker = make_broker()
    broker.hold(tool_name="Bash", tool_input={"command": command}, session_id="s", cwd="/")
    item = broker.pending()[0]
    assert item["tool_input"] == "command: deploy --key [masked]"
    assert "sk-ant-api03-real-secret-value-123456" not in item["tool_input"]
    assert "sk-ant-" not in item["tool_input"]
    # The pre-existing summary keeps its hinted placeholder.
    assert item["summary"] == "command: deploy --key sk-ant-…[masked]"


def test_every_detector_fires_on_the_whole_input():
    pem = _pem("all")
    before = "\n".join(f"h{i}" for i in range(6))
    tool_input = {
        "command": (
            "curl -H 'Authorization: Bearer abcdef1234567890' "
            "https://user:hunter2pass@example.invalid/x "
            "&& export T=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJlLXZhbHVl "
            "&& echo github_pat_abcdefghijklmnopqrstuvwx"
        ),
        "content": f"{before}\n{pem}\n.tail",
    }
    broker = make_broker()
    broker.hold(tool_name="Bash", tool_input=tool_input, session_id="s", cwd="/")
    text, extra = project_tool_input(tool_input)
    for needle in (
        "abcdef1234567890",
        "hunter2pass",
        "eyJzdWIiOiIxMjM0In0",
        "c2lnbmF0dXJlLXZhbHVl",
        "github_pat_abcdefghijklmnopqrstuvwx",
        "-----BEGIN",
        *_pem_body(pem),
    ):
        assert needle not in text
    assert "[masked:bearer]" in text
    assert "[masked:url-credentials]" in text
    assert "[masked:jwt]" in text
    assert "[masked]" in text
    assert "[masked:private-key]" in text


def test_unterminated_pem_fence_fails_closed():
    pem = _pem("unterminated")
    head = pem.split("\n")[:4]  # BEGIN + 3 body lines, no END fence
    broker = make_broker()
    broker.hold(
        tool_name="Write",
        tool_input={"file_path": "/tmp/k.pem", "content": "\n".join(head) + "\necho done"},
        session_id="s",
        cwd="/",
    )
    item = broker.pending()[0]
    assert item["tool_input"] == (
        "file_path: /tmp/k.pem\ncontent: [masked:private-key]"
    )
    for line in head[1:]:
        assert line not in item["tool_input"]
    assert "echo done" not in item["tool_input"]


def test_masking_is_outbound_only_the_stored_record_keeps_its_bytes():
    pem = _pem("stored")
    tool_input = {"command": SECRET_COMMAND, "content": pem}
    broker = make_broker()
    held = broker.hold(tool_name="Bash", tool_input=tool_input, session_id="s", cwd="/")

    first = broker.pending()[0]
    second = broker.pending()[0]

    # The stored record is the same object with the same raw bytes.
    stored = broker.get(held.request_id)
    assert stored.tool_input is tool_input
    assert stored.tool_input["command"] == SECRET_COMMAND
    assert stored.tool_input["content"] == pem
    # The legacy summary is masked its own way (the assignment detector
    # fires first here) — untouched by the new field.
    assert held.summary.startswith("command: export API_KEY=…[masked]")
    assert "sk-ant-api03-real-secret-value-123456" not in held.summary
    # Serializing twice yields the same view: nothing was masked "into" the record.
    assert first == second
    assert "sk-ant-api03-real-secret-value-123456" not in first["tool_input"]
    # The raw bytes never reach a log through the dataclass repr either.
    held_with_options = broker.hold(
        tool_name="Bash",
        tool_input={"command": SECRET_COMMAND},
        session_id="s",
        cwd="/",
        options=[{"label": "Yes " + SECRET_COMMAND}],
    )
    for leaky in (repr(stored), repr(held_with_options), str(held_with_options)):
        assert "sk-ant-api03" not in leaky
        assert "PRIVATE KEY" not in leaky
    assert "tool_input=" not in repr(stored)


def test_masking_switch_is_read_at_serialization_time(monkeypatch):
    broker = make_broker()
    broker.hold(
        tool_name="Bash", tool_input={"command": SECRET_COMMAND}, session_id="s", cwd="/"
    )
    from herdr_brain.secrets_mask import ENV_VAR

    monkeypatch.setenv(ENV_VAR, "off")
    assert SECRET_COMMAND in broker.pending()[0]["tool_input"]
    monkeypatch.setenv(ENV_VAR, "on")
    assert "sk-ant-" not in broker.pending()[0]["tool_input"]


# -- S6: structured options, additive, binary Allow/Deny untouched ----------


def test_options_are_exposed_additively_and_binary_answer_still_works():
    broker = make_broker(timeout_s=10)
    held = broker.hold(
        tool_name="Bash",
        tool_input={"command": "rm -rf build"},
        session_id="s",
        cwd="/",
        options=[
            {"label": "Yes", "decision": "allow"},
            {"label": "No", "description": "Refuse the command", "decision": "deny"},
            "Yes, and don't ask again for: rm -rf build",
        ],
    )
    item = broker.pending()[0]
    assert set(item) == LEGACY_KEYS | NEW_KEYS
    assert item["options"] == [
        {"id": "1", "label": "Yes", "description": None, "decision": "allow"},
        {"id": "2", "label": "No", "description": "Refuse the command", "decision": "deny"},
        {
            "id": "3",
            "label": "Yes, and don't ask again for: rm -rf build",
            "description": None,
            "decision": None,
        },
    ]
    # The binary contract: a client that only knows allow/deny is unaffected.
    resolved, applied = broker.answer(held.request_id, DECISION_DENY, by="pwa")
    assert applied is True and resolved.decision == DECISION_DENY


def test_no_declared_options_is_an_empty_list():
    broker = make_broker()
    broker.hold(tool_name="Bash", tool_input={}, session_id="s", cwd="/")
    assert broker.pending()[0]["options"] == []


def test_option_shape_rules_drop_what_cannot_be_labelled():
    raw = [
        None,
        42,
        "",
        "   ",
        {"label": ""},
        {"label": 7},
        {"description": "no label"},
        {"label": "ok", "decision": "maybe"},
        {"label": "fine", "decision": "allow", "extra": 1},
        ["nested"],
    ]
    assert [dict(o) for o in normalize_options(raw)] == [
        {"id": "1", "label": "ok", "description": None, "decision": None},
        {"id": "2", "label": "fine", "description": None, "decision": "allow"},
    ]
    for garbage in ("Yes", {"label": "x"}, 7, None):
        assert normalize_options(garbage) == ()


def test_option_count_is_bounded():
    raw = [{"label": f"opt-{i}"} for i in range(OPTIONS_MAX + 4)]
    options = normalize_options(raw)
    assert len(options) == OPTIONS_MAX
    assert [o["label"] for o in options] == [f"opt-{i}" for i in range(OPTIONS_MAX)]


def test_option_labels_and_descriptions_are_masked_then_capped():
    broker = make_broker()
    key = "sk-proj-" + "Zz9Yy8Xx" * 5
    broker.hold(
        tool_name="Bash",
        tool_input={"command": "deploy"},
        session_id="s",
        cwd="/",
        options=[
            {
                "label": "Yes for " + key + " " + "L" * 300,
                "description": "D" * 10 + " " + key + " " + "D" * 300,
            }
        ],
    )
    option = broker.pending()[0]["options"][0]
    assert key not in option["label"] and "sk-proj-" not in option["label"]
    assert key not in option["description"] and "sk-proj-" not in option["description"]
    assert "[masked]" in option["label"]
    assert len(option["label"]) <= OPTION_LABEL_MAX_CHARS + 1
    assert len(option["description"]) <= OPTION_DESCRIPTION_MAX_CHARS + 1
    assert option["label"].endswith("…") and option["description"].endswith("…")


# -- the hook wire: options reach the broker ---------------------------------


def _connect(path) -> socket.socket:
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.connect(str(path))
    return conn


def _read_line(conn) -> dict:
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = conn.recv(4096)
        if not chunk:
            break
        buf += chunk
    return json.loads(buf.decode("utf-8").strip())


def test_socket_request_options_reach_the_payload(tmp_path):
    broker = make_broker(timeout_s=10)
    server = HookPermissionSocketServer(tmp_path, broker)
    server.start()
    try:
        conn = _connect(server.path)
        conn.sendall(
            json.dumps(
                {
                    "v": 1,
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": "rm -rf build"},
                    "session_id": "s",
                    "cwd": "/",
                    "options": ["Yes", {"label": "No", "decision": "deny"}],
                }
            ).encode("utf-8")
            + b"\n"
        )
        deadline = time.time() + 5
        while not broker.pending() and time.time() < deadline:
            time.sleep(0.02)
        item = broker.pending()[0]
        assert item["tool_input"] == "command: rm -rf build"
        assert item["options"] == [
            {"id": "1", "label": "Yes", "description": None, "decision": None},
            {"id": "2", "label": "No", "description": None, "decision": "deny"},
        ]
        broker.answer(item["request_id"], DECISION_DENY, by="pwa")
        reply = _read_line(conn)
        conn.close()
        assert reply["decision"] == DECISION_DENY
    finally:
        server.stop()


def _fake_brain_capturing(tmp_path, reply: bytes):
    """A one-shot fake brain that records the request line it received."""
    captured = {}
    path = str(tmp_path / "hook.sock")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(1)

    def serve():
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        with conn:
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
            captured["line"] = buf
            conn.sendall(reply)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return listener, thread, captured, path


DENY_REPLY = json.dumps({"v": 1, "decision": "deny", "reason": "test"}).encode() + b"\n"


def test_run_hook_forwards_declared_options(tmp_path):
    listener, thread, captured, path = _fake_brain_capturing(tmp_path, DENY_REPLY)
    try:
        stdin = json.dumps(
            {
                "session_id": "s",
                "cwd": "/",
                "tool_name": "Bash",
                "tool_input": {"command": "ls"},
                "options": [{"label": "Yes", "decision": "allow"}, "No"],
            }
        )
        code, payload = run_hook(stdin, socket_path=path, timeout_s=5)
        assert code == 0
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    finally:
        listener.close()
        thread.join(timeout=5)
    wire = json.loads(captured["line"])
    assert wire["options"] == [{"label": "Yes", "decision": "allow"}, "No"]


def test_run_hook_wire_is_unchanged_when_no_options_are_declared(tmp_path):
    listener, thread, captured, path = _fake_brain_capturing(tmp_path, DENY_REPLY)
    try:
        stdin = json.dumps(
            {
                "session_id": "ses-abc",
                "cwd": "/repo",
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "echo hook-probe"},
            }
        )
        run_hook(stdin, socket_path=path, timeout_s=5)
    finally:
        listener.close()
        thread.join(timeout=5)
    wire = json.loads(captured["line"])
    assert wire == {
        "v": 1,
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "echo hook-probe"},
        "session_id": "ses-abc",
        "cwd": "/repo",
    }


# -- HTTP route: the serialized response carries zero secret bytes -----------


def _client(tmp_path, broker):
    app = server_module.create_app(
        settings=Settings(**{**SETTINGS_KWARGS, "state_dir": str(tmp_path)}),
        hook_broker=broker,
    )
    return TestClient(app)


def test_route_serializes_the_new_fields_with_zero_secret_bytes(tmp_path):
    pem = _pem("route")
    before = "\n".join(f"h{i}" for i in range(6))
    provider = "sk_live_" + "Qq7Ww5Ee" * 4
    option_key = "ghp_" + "Kk3Jj4Hh" * 6
    broker = make_broker(timeout_s=10)
    broker.hold(
        tool_name="Bash",
        tool_input={
            "command": f"curl -H 'Authorization: Bearer s3cr3tbearer123' https://u:p4ss@h/x && export K={provider}",
            "content": f"{before}\n{pem}\n.after",
        },
        session_id="s",
        cwd="/",
        options=[{"label": "Yes " + option_key, "decision": "allow"}, "No"],
    )
    client = _client(tmp_path, broker)
    resp = client.get("/hook/permissions")
    assert resp.status_code == 200
    text = resp.text
    # The legacy ``summary`` keeps its public prefix hint (sk_live_…[masked])
    # by design; the key BODY and every other secret byte must be gone.
    for needle in (
        "s3cr3tbearer123",
        "p4ss@",
        provider,
        "Qq7Ww5Ee",
        option_key,
        "ghp_",
        "-----BEGIN",
        *_pem_body(pem),
    ):
        assert needle not in text, needle

    item = resp.json()["pending"][0]
    assert set(item) == LEGACY_KEYS | NEW_KEYS
    assert item["tool_input"].split("\n")[-1] == "[masked:private-key]"
    assert item["tool_input_extra_lines"] == 1
    assert "[masked]" in item["tool_input"]
    # The NEW fields are unhinted: not even the provider prefix survives.
    assert "sk_live_" not in item["tool_input"]
    assert item["options"][0]["label"] == "Yes [masked]"
    assert item["options"][1]["label"] == "No"

    # Binary answer through the route is untouched.
    answer = client.post(
        f"/hook/permissions/{item['request_id']}/answer", json={"decision": "allow"}
    )
    assert answer.status_code == 200
    assert answer.json() == {"ok": True, "decision": "allow"}
    assert client.get("/hook/permissions").json() == {"pending": []}


def test_exotic_line_breaks_count_as_lines_for_the_cap():
    # splitlines semantics: every Unicode line boundary is a line for the
    # 8-line window (conservative: less text per line reaches the card).
    text, extra = project_tool_input({"command": "a\r\nb\x0bc\u2028d"})
    assert (text, extra) == ("command: a\nb\nc\nd", 0)
    nine = "\x0b".join(f"L{i}" for i in range(9))
    text, extra = project_tool_input({"command": nine})
    assert len(text.split("\n")) == TOOL_INPUT_MAX_LINES
    assert extra == 1


def test_unserializable_values_never_break_the_list():
    # One odd hold must not 500 the whole /hook/permissions poll.
    circular = []
    circular.append(circular)
    text, extra = project_tool_input({"command": "echo ok", "note": circular, "x": object()})
    assert text.startswith("command: echo ok\nnote: ")
    assert "x: " in text
    assert extra == 0


def test_route_list_stays_json_serializable_for_odd_inputs(tmp_path):
    broker = make_broker()
    broker.hold(
        tool_name="Bash",
        tool_input={"command": "a\r\nb\x0bc\u2028d", "note": object()},
        session_id="s",
        cwd="/",
    )
    client = _client(tmp_path, broker)
    resp = client.get("/hook/permissions")
    assert resp.status_code == 200
    item = resp.json()["pending"][0]
    assert item["tool_input"].startswith("command: a\nb\nc\nd\nnote: ")
    assert item["tool_input_extra_lines"] == 0


# -- existing consumers are untouched ----------------------------------------


def test_voice_context_and_answer_hold_never_ingest_the_new_field():
    from herdr_brain.tools import BrainTools

    broker = make_broker()
    tools = BrainTools.__new__(BrainTools)
    tools.attach_hook_broker(broker)
    broker.hold(
        tool_name="Write",
        tool_input={
            "file_path": "/repo/out.txt",
            "content": "\n".join(f"NEVER-IN-CONTEXT-{i}" for i in range(12)),
        },
        session_id="s",
        cwd="/",
        options=[{"label": "Yes", "decision": "allow"}, "No"],
    )
    lines = tools.held_permissions_context()
    joined = "\n".join(lines)
    assert "HOLD 1:" in joined
    assert "file_path: /repo/out.txt" in joined
    assert "NEVER-IN-CONTEXT" not in joined
    assert "[masked" not in joined

    outcome = json.loads(tools.answer_hold("dale", turn_text="dale"))
    assert outcome["outcome"] == "answered"
    assert outcome["decision"] == DECISION_ALLOW
