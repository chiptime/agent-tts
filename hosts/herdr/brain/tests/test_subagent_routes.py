"""Subagent read routes over history (P132-48b, S1..S5).

``GET /history/{pane_id}/subagents`` and
``GET /history/{pane_id}/subagent/{agent_id}`` wrap the pure core of
``subagents.py``. The HTTP layer owns what the core cannot: the session
comes ONLY from the pane's connector (never from the request), an
invalid id is a 404 before anything touches the filesystem, the routes
sit behind the device gate, and every access leaves an audit line with
no content. Fixtures are synthetic files under ``tmp_path``.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import audit, subagents
from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo
from tests.conftest import SETTINGS_KWARGS
from tests.test_history_page import StubHerdr, make_agent
from tests.test_read_token_gate import pair_device

SESSION = "00000000-1111-2222-3333-444444444444"
OTHER_SESSION = "99999999-1111-2222-3333-444444444444"
AID = "a1b2c3d4e5f60718"
AID_B = "abcdef0123456789"
FOREIGN_AID = "a0f0f0f0f0f0f0f0"
SECRET = "sk-ant-" + "Zq9" * 12
PEM_HEAD = "-----BEGIN RSA PRIVATE KEY-----"
PEM_TAIL = "-----END RSA PRIVATE KEY-----"
PEM_BODY = "MIIEowIBAAKCAQEA" + "x7Qz" * 14


# -- fixture helpers ----------------------------------------------------------


def _jsonl(events: list) -> str:
    return "\n".join(json.dumps(e) for e in events) + "\n"


def _user(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


def _assistant(*blocks: dict) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _tool_use(tool_id: str, name: str, **input_data) -> dict:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": input_data}


def _tool_result(tool_id: str, content: str) -> dict:
    return {
        "type": "user",
        "message": {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": content}],
        },
    }


def write_session(root: Path, session: str, project: str = "-repo-") -> Path:
    """The connector's session log plus its (empty) subagents folder."""
    project_dir = root / project
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / f"{session}.jsonl").write_text(
        _jsonl([_user("hola"), _assistant(_text("que tal"))]), encoding="utf-8"
    )
    folder = project_dir / session / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    return project_dir / session


def write_agent(
    session_dir: Path,
    agent_id: str,
    events: list | None = None,
    meta: dict | None = None,
    age_seconds: float = 0.0,
) -> Path:
    folder = session_dir / "subagents"
    log = folder / f"agent-{agent_id}.jsonl"
    log.write_text(
        _jsonl(events if events is not None else [_user("investiga esto"), _assistant(_text("listo"))]),
        encoding="utf-8",
    )
    if meta is not None:
        (folder / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    stamp = time.time() - age_seconds
    os.utime(log, (stamp, stamp))
    return log


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    projects = tmp_path / "claude-projects"
    projects.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECTS_ROOT", str(projects))
    return projects


@pytest.fixture
def state_dir(tmp_path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def client_factory(state_dir, monkeypatch):
    def _make(agents, **settings_overrides):
        from herdr_brain.tools import BrainTools

        stub = StubHerdr(agents)

        resolve_calls: list = []

        class ToolsWithStub(BrainTools):
            def __init__(self, cfg):
                super().__init__(cfg, herdr=stub)

            def resolve_target(self, pane_id=None):
                resolve_calls.append(pane_id)
                return super().resolve_target(pane_id)

        monkeypatch.setattr(server_module, "BrainTools", ToolsWithStub)
        cfg = Settings(
            **{**SETTINGS_KWARGS, "state_dir": str(state_dir), "audio_dir": str(state_dir / "audio"),
               **settings_overrides}
        )
        client = TestClient(server_module.create_app(settings=cfg))
        client.resolve_calls = resolve_calls
        return client

    return _make


def list_url(pane: str = "w1:p1") -> str:
    return f"/history/{pane}/subagents"


def detail_url(agent_id: str, pane: str = "w1:p1") -> str:
    return f"/history/{pane}/subagent/{agent_id}"


# -- the happy path -----------------------------------------------------------


def test_list_and_detail_come_from_the_connectors_session(root, client_factory):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID, meta={"description": "mapear el repo", "finished": True})
    client = client_factory([make_agent()])

    listed = client.get(list_url())
    assert listed.status_code == 200
    body = listed.json()
    assert body["pane_id"] == "w1:p1"
    assert [row["agent_id"] for row in body["subagents"]] == [AID]
    assert body["subagents"][0]["description"] == "mapear el repo"
    assert body["subagents"][0]["status"] == "finished"

    detail = client.get(detail_url(AID))
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["pane_id"] == "w1:p1"
    assert payload["agent_id"] == AID
    assert payload["prompt"] == "investiga esto"
    assert payload["report"] == "listo"
    assert payload["status"] == "finished"


def test_a_pane_without_a_subagents_folder_lists_nothing(root, client_factory):
    project = root / "-repo-"
    project.mkdir()
    (project / f"{SESSION}.jsonl").write_text(_jsonl([_user("hola")]), encoding="utf-8")
    client = client_factory([make_agent()])
    response = client.get(list_url())
    assert response.status_code == 200
    assert response.json()["subagents"] == []
    assert client.get(detail_url(AID)).status_code == 404


def test_a_harness_without_subagents_lists_nothing(root, client_factory):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent(agent="codex")])
    response = client.get(list_url())
    assert response.status_code == 200
    assert response.json()["subagents"] == []
    assert client.get(detail_url(AID)).status_code == 404


# -- S1: invalid agent id → 404, no path ever built ---------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "foo",
        "a12",  # too short
        "A1B2C3D4E5F60718",  # uppercase
        "b1b2c3d4e5f60718",  # wrong lead
        "a" + "0" * 33,  # too long
        "a1b2c3d4e5f6071g",  # non-hex
        "a1b2c3d4e5f60718.jsonl",
        "..",
        "%2e%2e",
        "a1b2c3d4e5f60718%0A",
        "..%2F..%2Fetc%2Fpasswd",
        "a1b2c3d4%5Cevil",
    ],
)
def test_an_invalid_agent_id_is_a_404_before_anything_is_resolved(
    root, client_factory, monkeypatch, bad
):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent()])

    def boom(*args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("an invalid agent id reached the filesystem layer")

    monkeypatch.setattr(subagents, "read_subagent", boom)
    monkeypatch.setattr(subagents, "_contained_file", boom)
    monkeypatch.setattr(subagents, "_session_root", boom)
    response = client.get(detail_url(bad))
    assert response.status_code == 404


@pytest.mark.parametrize("length", [129, 500, 5_000])
@pytest.mark.parametrize("shape", ["junk", "valid_prefix"])
def test_a_long_invalid_agent_id_is_a_404_not_a_422(root, client_factory, length, shape):
    """S1: ANY id off the subagent shape is a 404 — the path-length
    validation of the framework must not turn it into a 422."""
    write_session(root, SESSION)
    client = client_factory([make_agent()])
    bad = "x" * length if shape == "junk" else "a" + "0" * (length - 1)
    response = client.get(detail_url(bad))
    assert response.status_code == 404
    assert client.resolve_calls == []  # still rejected before the pane is resolved


def test_an_invalid_agent_id_never_resolves_the_pane(root, client_factory):
    write_session(root, SESSION)
    client = client_factory([make_agent()])
    assert client.get(detail_url("not-an-id")).status_code == 404
    assert client.resolve_calls == []
    assert client.get(detail_url(AID)).status_code == 404  # valid shape, no such agent
    assert client.resolve_calls == ["w1:p1"]


# -- S2: the session ALWAYS comes from the connector --------------------------


def test_an_agent_of_another_session_is_a_404(root, client_factory):
    mine = write_session(root, SESSION)
    other = write_session(root, OTHER_SESSION)
    write_agent(mine, AID)
    write_agent(other, FOREIGN_AID)
    client = client_factory([make_agent(value=SESSION)])

    assert client.get(detail_url(AID)).status_code == 200
    assert client.get(detail_url(FOREIGN_AID)).status_code == 404
    listed = client.get(list_url()).json()["subagents"]
    assert [row["agent_id"] for row in listed] == [AID]


@pytest.mark.parametrize("param", ["session_id", "session", "root", "path", "dir"])
def test_the_request_cannot_choose_the_session_or_root(root, client_factory, param, tmp_path):
    mine = write_session(root, SESSION)
    other = write_session(root, OTHER_SESSION)
    write_agent(mine, AID)
    write_agent(other, FOREIGN_AID)
    client = client_factory([make_agent(value=SESSION)])

    for value in (OTHER_SESSION, str(other), str(tmp_path)):
        forged = client.get(detail_url(FOREIGN_AID) + f"?{param}={value}")
        assert forged.status_code == 404
        listed = client.get(list_url() + f"?{param}={value}").json()["subagents"]
        assert [row["agent_id"] for row in listed] == [AID]


def test_an_unknown_pane_is_a_404_never_the_focused_one(root, client_factory):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent(pane="w1:p1", focused=True)])
    assert client.get(list_url("w9:p9")).status_code == 404
    assert client.get(detail_url(AID, pane="w9:p9")).status_code == 404


def test_a_remote_looking_pane_is_a_404(root, client_factory):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent(pane="w1:p1")])
    assert client.get(list_url("remote-host:w1:p1")).status_code == 404
    assert client.get(detail_url(AID, pane="remote-host:w1:p1")).status_code == 404


def test_a_session_value_that_is_not_an_id_never_builds_a_path(root, client_factory):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    for hostile in ("../" + SESSION, SESSION + "/..", SESSION + "\n", "*"):
        client = client_factory([make_agent(value=hostile)])
        assert client.get(list_url()).json()["subagents"] == []
        assert client.get(detail_url(AID)).status_code == 404


def test_a_session_folder_symlinked_outside_the_root_is_ignored(root, client_factory, tmp_path):
    write_session(root, SESSION)
    # Named exactly like the session so only the root containment can refuse it.
    escape = tmp_path / "outside" / SESSION
    (escape / "subagents").mkdir(parents=True)
    write_agent(escape, AID)
    real = root / "-repo-" / SESSION
    for child in list(real.iterdir()):
        child.rmdir()
    real.rmdir()
    real.symlink_to(escape)
    client = client_factory([make_agent()])
    assert client.get(list_url()).json()["subagents"] == []
    assert client.get(detail_url(AID)).status_code == 404


# -- S3: masked fields + caps -------------------------------------------------


def test_every_outgoing_text_field_is_masked(root, client_factory):
    session_dir = write_session(root, SESSION)
    events = [
        _user(f"usa la clave {SECRET} para entrar"),
        _assistant(_tool_use("t1", "Bash", command=f"curl -H 'x-api-key: {SECRET}' https://x")),
        _tool_result("t1", f"respuesta con {SECRET}"),
        _assistant(_text(f"{PEM_HEAD}\n{PEM_BODY}\n{PEM_TAIL}")),
        _assistant(_text(f"informe final {SECRET}")),
    ]
    write_agent(session_dir, AID, events=events, meta={"description": f"clave {SECRET}", "finished": True})
    client = client_factory([make_agent()])

    listed = client.get(list_url())
    detail = client.get(detail_url(AID))
    for response in (listed, detail):
        assert response.status_code == 200
        dump = response.text
        assert "sk-ant-" not in dump
        assert PEM_BODY not in dump


def test_the_detail_is_capped(root, client_factory):
    session_dir = write_session(root, SESSION)
    events = [_user("p" * 20_000)]
    for index in range(300):
        events.append(_assistant(_text(f"paso {index} " + "z" * 2_500)))
    write_agent(session_dir, AID, events=events, meta={"finished": False})
    client = client_factory([make_agent()])
    payload = client.get(detail_url(AID)).json()
    assert len(payload["steps"]) <= subagents.MAX_STEPS
    assert payload["steps_truncated"] is True
    assert payload["steps_omitted"] > 0
    assert len(payload["prompt"]) <= subagents.MAX_PROMPT_CHARS
    assert payload["prompt_truncated"] is True
    assert all(len(step["text"]) <= subagents.MAX_FIELD_CHARS for step in payload["steps"])


def test_the_list_is_capped(root, client_factory):
    session_dir = write_session(root, SESSION)
    for index in range(subagents.MAX_SUBAGENTS + 10):
        write_agent(session_dir, f"a{index:08x}")
    client = client_factory([make_agent()])
    assert len(client.get(list_url()).json()["subagents"]) == subagents.MAX_SUBAGENTS


# -- S4: finished meta + quiet window -----------------------------------------


def test_status_follows_meta_and_the_quiet_window(root, client_factory):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID, meta={"finished": True}, age_seconds=0)
    write_agent(session_dir, AID_B, meta={"finished": False}, age_seconds=60)
    write_agent(session_dir, "a0000000000000aa", meta={"finished": False}, age_seconds=31 * 60)
    write_agent(session_dir, "a0000000000000bb", meta=None, age_seconds=5)
    client = client_factory([make_agent()])

    rows = {row["agent_id"]: row["status"] for row in client.get(list_url()).json()["subagents"]}
    assert rows == {
        AID: "finished",
        AID_B: "running",
        "a0000000000000aa": "stale",
        "a0000000000000bb": "running",
    }
    for agent_id, status in rows.items():
        assert client.get(detail_url(agent_id)).json()["status"] == status


# -- S5: device auth + audit --------------------------------------------------


def test_the_routes_are_behind_the_device_gate(root, client_factory, state_dir):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent()], allow_any_host=False)
    client.base_url = "http://127.0.0.1:8741"
    token = pair_device(client, state_dir)
    auth = {"Authorization": f"Bearer {token}"}

    for url in (list_url(), detail_url(AID), detail_url("not-an-id")):
        refused = client.get(url)
        assert refused.status_code == 403, url
        forged = client.get(url, headers={"Authorization": "Bearer NOT-A-DEVICE"})
        assert forged.status_code == 403, url
    assert client.get(list_url(), headers=auth).status_code == 200
    assert client.get(detail_url(AID), headers=auth).status_code == 200
    assert client.get(detail_url("not-an-id"), headers=auth).status_code == 404


def _audit_lines(state_dir: Path) -> list:
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_every_access_is_audited_without_content(root, client_factory, state_dir):
    session_dir = write_session(root, SESSION)
    events = [_user(f"secreto {SECRET} PROMPT-UNICO"), _assistant(_text("PASO-UNICO"))]
    write_agent(session_dir, AID, events=events, meta={"description": "DESC-UNICA", "finished": True})
    client = client_factory([make_agent()])

    client.get(list_url())
    client.get(detail_url(AID))
    client.get(detail_url(FOREIGN_AID))
    client.get(detail_url("not-an-id"))
    client.get(list_url("w9:p9"))

    lines = [e for e in _audit_lines(state_dir) if e["action"].startswith("subagents.")]
    by_action = [(e["action"], e["detail"].get("outcome")) for e in lines]
    assert by_action == [
        ("subagents.list", "ok"),
        ("subagents.read", "ok"),
        ("subagents.read", "not_found"),
        ("subagents.read", "invalid_id"),
        ("subagents.list", "no_pane"),
    ]
    assert lines[0]["pane_id"] == "w1:p1"
    assert lines[0]["session_id"] == SESSION
    assert lines[0]["detail"]["count"] == 1
    assert lines[1]["detail"]["agent_id"] == AID
    assert "agent_id" not in lines[3]["detail"]  # an invalid id is never echoed
    raw = (state_dir / "audit.log").read_text(encoding="utf-8")
    for content in ("PROMPT-UNICO", "PASO-UNICO", "DESC-UNICA", "sk-ant-", "secreto"):
        assert content not in raw


def test_an_unresolved_pane_never_reaches_the_audit_log(root, client_factory, state_dir):
    """The URL's pane id is attacker/typo text until a real pane matched
    it: the invalid_id / no_pane events must not carry it (a secret in
    the path must never reach audit.log); resolved events still do."""
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent()])
    hostile = SECRET  # also what a typo'd paste of a credential looks like

    assert client.get(list_url(hostile)).status_code == 404
    assert client.get(detail_url(AID, pane=hostile)).status_code == 404
    assert client.get(detail_url("zzz", pane=hostile)).status_code == 404
    assert client.get(detail_url("zzz", pane="w1:p1")).status_code == 404  # real pane, bad id
    assert client.get(detail_url("x" * 500, pane=hostile)).status_code == 404

    entries = [e for e in _audit_lines(state_dir) if e["action"].startswith("subagents.")]
    assert [(e["action"], e["detail"]["outcome"]) for e in entries] == [
        ("subagents.list", "no_pane"),
        ("subagents.read", "no_pane"),
        ("subagents.read", "invalid_id"),
        ("subagents.read", "invalid_id"),
        ("subagents.read", "invalid_id"),
    ]
    for entry in entries:
        assert "pane_id" not in entry
        assert "session_id" not in entry
        assert "agent_id" not in entry["detail"] or entry["detail"]["outcome"] == "no_pane"
    assert entries[1]["detail"]["agent_id"] == AID  # a validated id may be kept
    raw = (state_dir / "audit.log").read_text(encoding="utf-8")
    assert "sk-ant-" not in raw
    assert "Zq9" not in raw


def test_a_resolved_pane_keeps_its_audit_attribution(root, client_factory, state_dir):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent()])
    client.get(list_url())
    client.get(detail_url(AID))
    client.get(detail_url(FOREIGN_AID))  # resolved pane, nothing to read
    entries = [e for e in _audit_lines(state_dir) if e["action"].startswith("subagents.")]
    assert [e["detail"]["outcome"] for e in entries] == ["ok", "ok", "not_found"]
    assert all(e["pane_id"] == "w1:p1" and e["session_id"] == SESSION for e in entries)


def test_the_audit_attributes_the_paired_device(root, client_factory, state_dir):
    session_dir = write_session(root, SESSION)
    write_agent(session_dir, AID)
    client = client_factory([make_agent()], allow_any_host=False)
    client.base_url = "http://127.0.0.1:8741"
    token = pair_device(client, state_dir, label="phone")
    client.get(detail_url(AID), headers={"Authorization": f"Bearer {token}"})
    lines = [e for e in _audit_lines(state_dir) if e["action"] == "subagents.read"]
    assert [e["device"] for e in lines] == ["phone"]


def test_the_agent_id_survives_the_none_audit_mode():
    line = audit.format_audit_line(
        {
            "action": "subagents.read",
            "pane_id": "w1:p1",
            "detail": {"outcome": "ok", "agent_id": AID, "count": 3, "text": "SECRETO"},
        },
        now=1_800_000_000.0,
        content="none",
    )
    detail = json.loads(line)["detail"]
    assert detail["agent_id"] == AID
    assert detail["outcome"] == "ok"
    assert detail["text"] == audit.REDACTED


# -- characterization: the previous history route is untouched ----------------


def test_the_plain_history_route_keeps_its_behavior(root, client_factory):
    write_session(root, SESSION)
    client = client_factory([make_agent()])
    body = client.get("/history").json()
    assert body["pane_id"] == "w1:p1"
    assert [turn["text"] for turn in body["turns"]] == ["hola", "que tal"]
    assert body["reason"] is None


def test_history_keeps_working_for_an_agent_the_subagent_routes_ignore(root, client_factory):
    write_session(root, SESSION)
    client = client_factory([make_agent(agent="codex")])
    body = client.get("/history").json()
    assert body["pane_id"] == "w1:p1"
    assert body["agent"] == "codex"
