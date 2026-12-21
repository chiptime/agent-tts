"""Per-pane walky silencing (P132-68): OffStore, service gate, and HTTP route.

Covers S1..S5:
- S1: off=True stops agent message typing (0 pane_run calls) and moves
  queued/held agent messages to waiting_in_inbox (read=False), while
  operator messages still type normally.
- S2: off=False restores byte-for-byte identical delivery behavior compared
  to a service with no off.json (differential check).
- S3: corrupt off.json logs a fixed warning without exc_info=True or
  leaking raw contents/secrets/paths, reads as ON (unsilenced) without
  overwriting/deleting the file, and writes refuse loudly (StoreError /
  HTTP 500) without deleting the corrupt file.
- S4: flag persists across fresh WalkyService instances at
  <state_dir>/messages/off.json with mode 0600 (dir 0700) and atomic
  replace.
- S5: audit msg.off carries validated pane_id and device and survives
  audit_content="none"; invalid inputs are never audited; POST /msg/off
  uses manual JSON validation with zero-echo 422 (extra keys, non-bool
  off, invalid pane_id, malformed JSON); service call runs through
  asyncio.to_thread; GET /msg/off?pane_id=... is a read-only device-gated
  status route that never mutates ledger.json or off.json, while
  GET /msg/pane keeps its exact original response shape.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import stat
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import pairing
from herdr_brain.audit import AuditLog
from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo
from herdr_brain.walky import StoreError, WalkyRefusal, WalkyService
from herdr_brain.walky.off import OFF_FILENAME, OffStore
from herdr_brain.walky.store import MESSAGES_DIRNAME

from tests.conftest import ACTIVE_AGENT, SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK

SENDER_PANE = ACTIVE_AGENT.pane_id
SENDER_ADDR = f"{ACTIVE_AGENT.pane_id}#{ACTIVE_AGENT.session_value}"
RECEIVER_PANE = "w2:p2"
RECEIVER_TOKEN = "ses_recv0000session"
RECEIVER_ADDR = f"{RECEIVER_PANE}#{RECEIVER_TOKEN}"
ORIGIN_HEADER = {"Origin": LOOPBACK}


class StubMux:
    """Minimal mux capturing pane_run calls and returning configurable screens."""

    def __init__(self, agents, screen: str = ""):
        self._agents = list(agents)
        self._screen = screen
        self.run_lines: list[tuple[str, str]] = []
        self.screen_reads: list[str] = []

    def list_agents(self):
        return list(self._agents)

    def read_screen(self, pane_id, n_lines=None):
        self.screen_reads.append(pane_id)
        return self._screen

    def pane_run(self, pane_id, line):
        self.run_lines.append((pane_id, line))


def _agent(pane_id: str, token: str, status: str = "idle") -> AgentInfo:
    return AgentInfo(
        pane_id=pane_id,
        agent="claude",
        status=status,
        session_kind="id",
        session_value=token,
        cwd="/repo",
        title=f"Pane {pane_id}",
        focused=False,
    )


def _pair(state_dir: Path, label: str = "phone") -> str:
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


def _make_client(state_dir: Path, msg_service) -> TestClient:
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    app = server_module.create_app(
        settings=Settings(**kwargs), msg_service=msg_service
    )
    return TestClient(app, base_url=LOOPBACK)


def _read_audit(state_dir: Path) -> list[dict]:
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _off_path(state_dir: Path) -> Path:
    return state_dir / MESSAGES_DIRNAME / OFF_FILENAME


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_service(state_dir: Path, mux, *, audit_content: str = "preview") -> WalkyService:
    audit = AuditLog(state_dir / "audit.log", content=audit_content)
    return WalkyService(state_dir, mux=mux, audit=audit)


class TestS1Silencing:
    """S1: off=True silences agent typing; operator messages still type."""

    def test_agent_message_goes_to_inbox_without_typing_while_operator_types(self, tmp_path):
        state_dir = tmp_path / "state"
        mux = StubMux([
            _agent(SENDER_PANE, ACTIVE_AGENT.session_value),
            _agent(RECEIVER_PANE, RECEIVER_TOKEN),
        ])
        svc = _make_service(state_dir, mux)
        alice = svc.resolve_sender({"HERDR_ENV": "1", "HERDR_PANE_ID": SENDER_PANE})

        assert svc.set_off(RECEIVER_PANE, True, device="phone") is True
        assert svc.is_off(RECEIVER_PANE) is True

        agent_msg = svc.send(alice, RECEIVER_ADDR, "ping from agent")
        assert agent_msg.state == "waiting_in_inbox"
        assert agent_msg.read is False
        assert "silenced" in agent_msg.reason
        assert mux.run_lines == []

        # Operator message ignores off flag and still types normally.
        op_msg = svc.operator_send("phone", RECEIVER_ADDR, "ping from operator")
        assert op_msg.state == "typed"
        assert len(mux.run_lines) == 1
        assert mux.run_lines[0][0] == RECEIVER_PANE

        # Agent still finds the silenced message unread in its CLI inbox
        # alongside the operator message (both remain unread until read).
        inbox = svc.inbox(RECEIVER_PANE)
        assert [m.id for m in inbox] == [agent_msg.id, op_msg.id]

    def test_held_agent_message_moves_to_inbox_when_pane_silenced(self, tmp_path):
        state_dir = tmp_path / "state"
        busy = _agent(RECEIVER_PANE, RECEIVER_TOKEN, status="working")
        idle = _agent(RECEIVER_PANE, RECEIVER_TOKEN, status="idle")
        mux = StubMux([_agent(SENDER_PANE, ACTIVE_AGENT.session_value), busy])
        svc = _make_service(state_dir, mux)
        alice = svc.resolve_sender({"HERDR_ENV": "1", "HERDR_PANE_ID": SENDER_PANE})

        held = svc.send(alice, RECEIVER_ADDR, "wait while busy")
        assert held.state == "held"
        assert mux.run_lines == []

        svc.set_off(RECEIVER_PANE, True, device="phone")
        mux._agents = [_agent(SENDER_PANE, ACTIVE_AGENT.session_value), idle]
        changed = svc.tick()

        assert [m.id for m in changed] == [held.id]
        after = svc.status(held.id)
        assert after.state == "waiting_in_inbox"
        assert after.read is False
        assert mux.run_lines == []


class TestS2Differential:
    """S2: off=False restores byte-for-byte identical base delivery behavior."""

    def test_off_false_matches_missing_off_json_byte_for_byte(self, tmp_path):
        toggled_dir = tmp_path / "toggled"
        baseline_dir = tmp_path / "baseline"

        fixed_clock = lambda: 1_700_000_000.0  # noqa: E731
        toggled_ids = iter(["bm_0000000001", "bm_0000000002"])
        baseline_ids = iter(["bm_0000000001", "bm_0000000002"])

        toggled_mux = StubMux([
            _agent(SENDER_PANE, ACTIVE_AGENT.session_value),
            _agent(RECEIVER_PANE, RECEIVER_TOKEN),
        ])
        baseline_mux = StubMux([
            _agent(SENDER_PANE, ACTIVE_AGENT.session_value),
            _agent(RECEIVER_PANE, RECEIVER_TOKEN),
        ])

        toggled_svc = WalkyService(
            toggled_dir,
            toggled_mux,
            clock=fixed_clock,
            id_factory=lambda: next(toggled_ids),
        )
        baseline_svc = WalkyService(
            baseline_dir,
            baseline_mux,
            clock=fixed_clock,
            id_factory=lambda: next(baseline_ids),
        )

        # Toggle ON then back OFF; baseline never creates off.json.
        toggled_svc.set_off(RECEIVER_PANE, True, device="phone")
        toggled_svc.set_off(RECEIVER_PANE, False, device="phone")
        assert _off_path(toggled_dir).exists()
        assert not _off_path(baseline_dir).exists()

        alice_t = toggled_svc.resolve_sender({"HERDR_ENV": "1", "HERDR_PANE_ID": SENDER_PANE})
        alice_b = baseline_svc.resolve_sender({"HERDR_ENV": "1", "HERDR_PANE_ID": SENDER_PANE})

        toggled_svc.send(alice_t, RECEIVER_ADDR, "same agent body")
        baseline_svc.send(alice_b, RECEIVER_ADDR, "same agent body")
        toggled_svc.operator_send("phone", RECEIVER_ADDR, "same operator body")
        baseline_svc.operator_send("phone", RECEIVER_ADDR, "same operator body")

        assert toggled_mux.run_lines == baseline_mux.run_lines
        assert toggled_mux.screen_reads == baseline_mux.screen_reads
        toggled_ledger = (toggled_dir / MESSAGES_DIRNAME / "ledger.json").read_bytes()
        baseline_ledger = (baseline_dir / MESSAGES_DIRNAME / "ledger.json").read_bytes()
        assert toggled_ledger == baseline_ledger


class TestS3CorruptStore:
    """S3: corrupt off.json fails honestly without overwriting or leaking."""

    def test_corrupt_read_warns_without_exc_info_or_secrets_and_defaults_on(
        self, tmp_path, caplog
    ):
        state_dir = tmp_path / "state"
        off_file = _off_path(state_dir)
        off_file.parent.mkdir(parents=True, exist_ok=True)
        secret_sentinel = "sk-supersecret-corrupt-payload-99999"
        corrupt_bytes = f"{{broken:{secret_sentinel}".encode("utf-8")
        off_file.write_bytes(corrupt_bytes)
        digest_before = _sha256(off_file)

        mux = StubMux([
            _agent(SENDER_PANE, ACTIVE_AGENT.session_value),
            _agent(RECEIVER_PANE, RECEIVER_TOKEN),
        ])
        svc = _make_service(state_dir, mux)

        with caplog.at_level(logging.WARNING, logger="herdr_brain.walky.off"):
            assert svc.is_off(RECEIVER_PANE) is False
            # Second read on the same corrupt stat key must not spam warnings.
            assert svc.is_off(RECEIVER_PANE) is False

        warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert len(warnings) == 1
        assert warnings[0].exc_info is None
        rendered = warnings[0].getMessage()
        assert secret_sentinel not in rendered
        assert str(state_dir) not in rendered
        assert str(off_file) not in rendered

        # File is never overwritten or deleted on read.
        assert off_file.exists()
        assert _sha256(off_file) == digest_before

        # Delivery treats pane as ON (unsilenced) and continues working.
        alice = svc.resolve_sender({"HERDR_ENV": "1", "HERDR_PANE_ID": SENDER_PANE})
        msg = svc.send(alice, RECEIVER_ADDR, "still delivered")
        assert msg.state == "typed"
        assert len(mux.run_lines) == 1

    def test_corrupt_write_raises_store_error_and_preserves_file(self, tmp_path):
        state_dir = tmp_path / "state"
        off_file = _off_path(state_dir)
        off_file.parent.mkdir(parents=True, exist_ok=True)
        raw = b'{"version": 1, "panes": "not-a-list"}'
        off_file.write_bytes(raw)
        digest_before = _sha256(off_file)

        store = OffStore(state_dir)
        with pytest.raises(StoreError):
            store.set_off(RECEIVER_PANE, True)

        assert off_file.exists()
        assert _sha256(off_file) == digest_before

    def test_http_post_off_on_corrupt_store_returns_500_without_deleting(
        self, tmp_path, caplog
    ):
        state_dir = tmp_path / "state"
        off_file = _off_path(state_dir)
        off_file.parent.mkdir(parents=True, exist_ok=True)
        secret_sentinel = "ghp_corruptSecretToken1234567890"
        off_file.write_bytes(f"not-json-{secret_sentinel}".encode("utf-8"))
        digest_before = _sha256(off_file)

        svc = _make_service(state_dir, StubMux([]))
        client = _make_client(state_dir, svc)
        token = _pair(state_dir)

        with caplog.at_level(logging.ERROR):
            resp = client.post(
                "/msg/off",
                json={"pane_id": RECEIVER_PANE, "off": True},
                headers={"Authorization": f"Bearer {token}", **ORIGIN_HEADER},
            )

        assert resp.status_code == 500
        assert secret_sentinel not in resp.text
        assert str(off_file) not in resp.text
        assert off_file.exists()
        assert _sha256(off_file) == digest_before
        assert _read_audit(state_dir) == []
        for record in caplog.records:
            assert record.exc_info is None
            assert secret_sentinel not in record.getMessage()


class TestS4Persistence:
    """S4: off.json persists across service restarts with 0600 mode."""

    def test_flag_survives_restart_with_private_permissions_and_no_tmp_files(self, tmp_path):
        state_dir = tmp_path / "state"
        mux = StubMux([
            _agent(SENDER_PANE, ACTIVE_AGENT.session_value),
            _agent(RECEIVER_PANE, RECEIVER_TOKEN),
        ])
        svc1 = _make_service(state_dir, mux)
        svc1.set_off(RECEIVER_PANE, True, device="phone")

        off_file = _off_path(state_dir)
        assert off_file.exists()
        assert stat.S_IMODE(off_file.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(off_file.stat().st_mode) == 0o600
        assert list(off_file.parent.glob("*.tmp")) == []

        # Fresh service simulates restart against the same state_dir.
        svc2 = _make_service(state_dir, mux)
        assert svc2.is_off(RECEIVER_PANE) is True
        alice = svc2.resolve_sender({"HERDR_ENV": "1", "HERDR_PANE_ID": SENDER_PANE})
        msg = svc2.send(alice, RECEIVER_ADDR, "after restart")
        assert msg.state == "waiting_in_inbox"
        assert mux.run_lines == []

        # Turn back off on the restarted service.
        svc2.set_off(RECEIVER_PANE, False, device="phone")
        svc3 = _make_service(state_dir, mux)
        assert svc3.is_off(RECEIVER_PANE) is False


class TestS5AuditAndHttpContract:
    """S5: audit msg.off, C5 manual JSON validation zero echo, C8 asyncio.to_thread."""

    def test_audit_msg_off_survives_audit_content_none(self, tmp_path):
        state_dir = tmp_path / "state"
        svc = _make_service(state_dir, StubMux([]), audit_content="none")
        svc.set_off(RECEIVER_PANE, True, device="phone-a")
        svc.set_off(RECEIVER_PANE, False, device="phone-b")

        entries = _read_audit(state_dir)
        assert len(entries) == 2
        assert entries[0]["action"] == "msg.off"
        assert entries[0]["pane_id"] == RECEIVER_PANE
        assert entries[0]["device"] == "phone-a"
        assert entries[0]["detail"] == {"off": True, "outcome": "off"}

        assert entries[1]["action"] == "msg.off"
        assert entries[1]["pane_id"] == RECEIVER_PANE
        assert entries[1]["device"] == "phone-b"
        assert entries[1]["detail"] == {"off": False, "outcome": "on"}

    @pytest.mark.parametrize("bad_pane", ["", "   ", "p1\nbad", "p1\x00", "x" * 129])
    def test_invalid_pane_id_refused_and_never_audited(self, tmp_path, bad_pane):
        state_dir = tmp_path / "state"
        svc = _make_service(state_dir, StubMux([]))
        with pytest.raises(WalkyRefusal):
            svc.set_off(bad_pane, True, device="phone")
        assert _read_audit(state_dir) == []
        assert not _off_path(state_dir).exists()

    def test_http_post_off_succeeds_and_get_msg_off_reports_state_without_touching_pane(
        self, tmp_path
    ):
        state_dir = tmp_path / "state"
        svc = _make_service(state_dir, StubMux([]))
        client = _make_client(state_dir, svc)
        token = _pair(state_dir, label="tablet")
        headers = {"Authorization": f"Bearer {token}", **ORIGIN_HEADER}

        # Read before any write does not create off.json or ledger.json.
        read0 = client.get("/msg/off", params={"pane_id": RECEIVER_PANE}, headers=headers)
        assert read0.status_code == 200
        assert read0.json() == {"pane_id": RECEIVER_PANE, "off": False}
        assert not _off_path(state_dir).exists()
        assert not (state_dir / MESSAGES_DIRNAME / "ledger.json").exists()

        # GET /msg/pane keeps its exact original response shape (no "off" key).
        pane0 = client.get("/msg/pane", params={"pane_id": RECEIVER_PANE}, headers=headers)
        assert pane0.status_code == 200
        assert pane0.json() == {"pane_id": RECEIVER_PANE, "messages": []}

        # GET /msg/inbox keeps its exact original response shape (no "off" key).
        inbox0 = client.get("/msg/inbox", params={"pane_id": RECEIVER_PANE}, headers=headers)
        assert inbox0.status_code == 200
        assert inbox0.json() == {"pane_id": RECEIVER_PANE, "messages": []}

        resp = client.post(
            "/msg/off",
            json={"pane_id": RECEIVER_PANE, "off": True},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json() == {"pane_id": RECEIVER_PANE, "off": True}

        read1 = client.get("/msg/off", params={"pane_id": RECEIVER_PANE}, headers=headers)
        assert read1.status_code == 200
        assert read1.json() == {"pane_id": RECEIVER_PANE, "off": True}

        pane1 = client.get("/msg/pane", params={"pane_id": RECEIVER_PANE}, headers=headers)
        assert pane1.status_code == 200
        assert pane1.json() == {"pane_id": RECEIVER_PANE, "messages": []}

        entries = _read_audit(state_dir)
        assert len(entries) == 1
        assert entries[0]["action"] == "msg.off"
        assert entries[0]["pane_id"] == RECEIVER_PANE
        assert entries[0]["device"] == "tablet"
        assert entries[0]["detail"] == {"off": True, "outcome": "off"}

    @pytest.mark.parametrize(
        "bad_pane",
        ["", "   ", "sk-secret\nctrl", "sk-secret\x00", "s" * 129],
    )
    def test_http_get_msg_off_rejects_invalid_pane_id_with_zero_echo_422(
        self, tmp_path, bad_pane
    ):
        state_dir = tmp_path / "state"
        svc = _make_service(state_dir, StubMux([]))
        client = _make_client(state_dir, svc)
        token = _pair(state_dir)

        resp = client.get(
            "/msg/off",
            params={"pane_id": bad_pane},
            headers={"Authorization": f"Bearer {token}", **ORIGIN_HEADER},
        )
        assert resp.status_code == 422
        assert resp.json() == {"detail": "invalid pane_id"}
        if bad_pane.strip():
            assert bad_pane not in resp.text
        assert _read_audit(state_dir) == []
        assert not _off_path(state_dir).exists()

    def test_http_get_msg_off_returns_503_when_service_unavailable(self, tmp_path):
        state_dir = tmp_path / "state"
        ledger_file = state_dir / MESSAGES_DIRNAME / "ledger.json"
        ledger_file.parent.mkdir(parents=True, exist_ok=True)
        ledger_file.write_text("{corrupt-ledger", encoding="utf-8")
        client = _make_client(state_dir, msg_service=None)
        token = _pair(state_dir)
        resp = client.get(
            "/msg/off",
            params={"pane_id": RECEIVER_PANE},
            headers={"Authorization": f"Bearer {token}", **ORIGIN_HEADER},
        )
        assert resp.status_code == 503

    def test_http_post_off_uses_asyncio_to_thread(self, tmp_path):
        state_dir = tmp_path / "state"
        svc = _make_service(state_dir, StubMux([]))
        client = _make_client(state_dir, svc)
        token = _pair(state_dir)
        real_to_thread = asyncio.to_thread
        calls = []

        async def spy(func, *args, **kwargs):
            calls.append((func, args, kwargs))
            return await real_to_thread(func, *args, **kwargs)

        with patch.object(server_module.asyncio, "to_thread", side_effect=spy):
            resp = client.post(
                "/msg/off",
                json={"pane_id": RECEIVER_PANE, "off": True},
                headers={"Authorization": f"Bearer {token}", **ORIGIN_HEADER},
            )

        assert resp.status_code == 200
        assert len(calls) == 1
        assert calls[0][0] == svc.set_off

    @pytest.mark.parametrize(
        "raw_body,secret",
        [
            (b"{not-json-sk-secret-raw", "sk-secret-raw"),
            (b'["sk-secret-list"]', "sk-secret-list"),
            (json.dumps({"pane_id": RECEIVER_PANE}).encode(), "pane_id_only"),
            (
                json.dumps({
                    "pane_id": RECEIVER_PANE,
                    "off": True,
                    "extra_secret_key": "sk-secret-extra-val",
                }).encode(),
                "extra_secret_key",
            ),
            (
                json.dumps({
                    "pane_id": RECEIVER_PANE,
                    "off": True,
                    "extra_key": "sk-secret-extra-val",
                }).encode(),
                "sk-secret-extra-val",
            ),
            (json.dumps({"pane_id": "   ", "off": True}).encode(), "   "),
            (
                json.dumps({"pane_id": "sk-bad\nctrl", "off": True}).encode(),
                "sk-bad",
            ),
            (json.dumps({"pane_id": RECEIVER_PANE, "off": 1}).encode(), None),
            (json.dumps({"pane_id": RECEIVER_PANE, "off": 0}).encode(), None),
            (json.dumps({"pane_id": RECEIVER_PANE, "off": "true"}).encode(), "true"),
            (json.dumps({"pane_id": RECEIVER_PANE, "off": None}).encode(), None),
        ],
    )
    def test_http_post_off_rejects_bad_payload_with_zero_echo_422(
        self, tmp_path, raw_body, secret
    ):
        state_dir = tmp_path / "state"
        svc = _make_service(state_dir, StubMux([]))
        client = _make_client(state_dir, svc)
        token = _pair(state_dir)

        resp = client.post(
            "/msg/off",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                **ORIGIN_HEADER,
            },
        )
        assert resp.status_code == 422
        body = resp.json()
        assert isinstance(body.get("detail"), str)
        if secret and secret.strip():
            assert secret not in resp.text
        assert _read_audit(state_dir) == []
        assert not _off_path(state_dir).exists()

    def test_http_post_off_returns_503_when_service_unavailable(self, tmp_path):
        state_dir = tmp_path / "state"
        ledger_file = state_dir / MESSAGES_DIRNAME / "ledger.json"
        ledger_file.parent.mkdir(parents=True, exist_ok=True)
        ledger_file.write_text("{corrupt-ledger", encoding="utf-8")
        client = _make_client(state_dir, msg_service=None)
        token = _pair(state_dir)
        resp = client.post(
            "/msg/off",
            json={"pane_id": RECEIVER_PANE, "off": True},
            headers={"Authorization": f"Bearer {token}", **ORIGIN_HEADER},
        )
        assert resp.status_code == 503
