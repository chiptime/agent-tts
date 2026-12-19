"""HTTP wiring of brain messages (S13): operator send + pane inbox.

The state machine is covered by test_walky_*; these pins hold the
SERVER contract: ``POST /msg/send`` is a write (device gate + audit via
the service), refuses with the walky text as a 422, and
``GET /msg/inbox?pane_id=`` reads (and marks read) one pane's inbox.
The operator's read-only surfaces (P132-01) live here too:
``GET /msg/who`` and the non-mutating ``GET /msg/pane`` pane log, both
behind the ordinary device read gate. The hold exits (P132-02) ride
the write gate as well: ``POST /msg/cancel`` takes back the operator's
own in-flight message and ``POST /msg/drop`` releases any held message
for a pane into the agent's inbox, never typed.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import pairing
from herdr_brain.config import Settings
from herdr_brain.crew.client import CrewUnreachable
from herdr_brain.walky import WalkyService
from herdr_brain.walky.federation import FederatedWalkyService

from tests.conftest import SETTINGS_KWARGS, ACTIVE_AGENT
from tests.test_pairing_api import LOOPBACK

NOT_PAIRED = "dispositivo no emparejado"

ADDRESS = f"{ACTIVE_AGENT.pane_id}#{ACTIVE_AGENT.session_value}"


class StubMux:
    """The only surface the routes drive: list_agents, read_screen, pane_run."""

    def __init__(self, agents):
        self._agents = agents
        self.run_lines = []

    def list_agents(self):
        return list(self._agents)

    def read_screen(self, pane_id, n_lines=None):
        return ""

    def pane_run(self, pane_id, line):
        self.run_lines.append((pane_id, line))


def idle_agent():
    from herdr_brain.herdr import AgentInfo
    from tests.conftest import ACTIVE_AGENT as base

    return AgentInfo(
        pane_id=base.pane_id,
        agent=base.agent,
        status="idle",
        session_kind=base.session_kind,
        session_value=base.session_value,
        cwd=base.cwd,
        title=base.title,
        focused=True,
    )


def make_service(state_dir: Path, mux) -> WalkyService:
    return WalkyService(state_dir, mux=mux)


def make_client(state_dir, msg_service) -> TestClient:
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


def pair_device(client, state_dir, label="phone") -> str:
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


def read_audit(state_dir: Path) -> list:
    path = state_dir / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


@pytest.fixture
def state_dir(tmp_path) -> Path:
    return tmp_path / "state"


class TestSend:
    def test_operator_send_delivers_and_audits_the_device(self, state_dir):
        mux = StubMux([idle_agent()])
        client = make_client(state_dir, make_service(state_dir, mux))
        token = pair_device(client, state_dir)

        resp = client.post(
            "/msg/send",
            json={"address": ADDRESS, "body": "¿Cómo va el despliegue?"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["state"] == "typed"
        assert body["id"]
        assert len(mux.run_lines) == 1
        assert mux.run_lines[0][0] == ACTIVE_AGENT.pane_id

        lines = read_audit(state_dir)
        assert any(
            line["action"] == "msg.send"
            and line["device"] == "phone"
            and line["pane_id"] == ACTIVE_AGENT.pane_id
            for line in lines
        )

    def test_send_without_bearer_is_refused_once_paired(self, state_dir):
        mux = StubMux([idle_agent()])
        client = make_client(state_dir, make_service(state_dir, mux))
        pair_device(client, state_dir)

        resp = client.post("/msg/send", json={"address": ADDRESS, "body": "hola"})
        assert resp.status_code == 403
        assert resp.json()["detail"] == NOT_PAIRED

    def test_a_refusal_answers_422_with_its_text(self, state_dir):
        mux = StubMux([idle_agent()])
        client = make_client(state_dir, make_service(state_dir, mux))

        resp = client.post(
            "/msg/send", json={"address": "w9:p9#deadbeef", "body": "hola"}
        )
        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert "unknown pane" in detail

    def test_a_bad_address_shape_is_a_422(self, state_dir):
        client = make_client(state_dir, make_service(state_dir, StubMux([])))
        resp = client.post("/msg/send", json={"address": "no-hash", "body": "hola"})
        assert resp.status_code == 422

    def test_an_empty_body_is_a_422(self, state_dir):
        client = make_client(state_dir, make_service(state_dir, StubMux([])))
        resp = client.post("/msg/send", json={"address": ADDRESS, "body": "  "})
        assert resp.status_code == 422


class TestInbox:
    def test_inbox_lists_the_pane_messages_and_marks_them_read(self, state_dir):
        mux = StubMux([idle_agent()])
        service = make_service(state_dir, mux)
        client = make_client(state_dir, service)

        # A held message lands in the inbox: the receiver stays busy.
        busy_mux = StubMux([])
        service.operator_send("phone", ADDRESS, "mensaje en espera")
        sent = client.post("/msg/send", json={"address": ADDRESS, "body": "segundo"})
        assert sent.status_code == 200

        resp = client.get("/msg/inbox", params={"pane_id": ACTIVE_AGENT.pane_id})
        assert resp.status_code == 200
        messages = resp.json()["messages"]
        assert len(messages) == 2
        assert all(m["to_pane"] == ACTIVE_AGENT.pane_id for m in messages)

        # The inbox read marked them: a second call is empty.
        assert client.get(
            "/msg/inbox", params={"pane_id": ACTIVE_AGENT.pane_id}
        ).json()["messages"] == []

    def test_inbox_of_an_unknown_pane_is_empty_not_an_error(self, state_dir):
        client = make_client(state_dir, make_service(state_dir, StubMux([])))
        resp = client.get("/msg/inbox", params={"pane_id": "w1:none"})
        assert resp.status_code == 200
        assert resp.json()["messages"] == []


def ledger_digest(state_dir: Path) -> str:
    path = state_dir / "messages" / "ledger.json"
    if not path.exists():
        return hashlib.sha256(b"").hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def titled_agent(title: str):
    from herdr_brain.herdr import AgentInfo

    return AgentInfo(
        pane_id=ACTIVE_AGENT.pane_id,
        agent=ACTIVE_AGENT.agent,
        status="idle",
        session_kind=ACTIVE_AGENT.session_kind,
        session_value=ACTIVE_AGENT.session_value,
        cwd=ACTIVE_AGENT.cwd,
        title=title,
        focused=True,
    )


class StubCrewClient:
    def message(self, operation, payload):
        raise CrewUnreachable("beta", "offline")


class StubCrewGateway:
    """A one-peer crew whose only member never answers."""

    peers = ("beta",)
    role = "lead"
    self_name = "alpha"
    lead_name = "alpha"
    has_crew = True

    def roster(self):
        return self

    def client_for(self, host):
        return StubCrewClient()


class TestPaneLog:
    """GET /msg/pane: the operator's read-only window (S1, S2)."""

    RECEIVER_PANE = "w2:p2"
    RECEIVER_ADDRESS = "w2:p2#ses_recv0000session"

    def seed_two(self, state_dir):
        mux = StubMux([idle_agent(), self._idle_receiver()])
        service = make_service(state_dir, mux)
        client = make_client(state_dir, service)
        alice = service.resolve_sender(
            {"HERDR_ENV": "1", "HERDR_PANE_ID": ACTIVE_AGENT.pane_id}
        )
        service.send(alice, self.RECEIVER_ADDRESS, "agent question")
        client.post(
            "/msg/send", json={"address": self.RECEIVER_ADDRESS, "body": "operator note"}
        )
        return client, state_dir

    def _idle_receiver(self):
        from herdr_brain.herdr import AgentInfo

        return AgentInfo(
            pane_id=self.RECEIVER_PANE,
            agent="claude",
            status="idle",
            session_kind="id",
            session_value="ses_recv0000session",
            cwd="/repo",
            title="Receiver",
            focused=False,
        )

    def test_lists_the_pane_log_newest_first_without_touching_anything(self, state_dir):
        client, state_dir = self.seed_two(state_dir)
        digest_before = ledger_digest(state_dir)

        resp = client.get("/msg/pane", params={"pane_id": self.RECEIVER_PANE})
        assert resp.status_code == 200
        body = resp.json()
        assert body["pane_id"] == self.RECEIVER_PANE
        messages = body["messages"]
        assert len(messages) == 2
        # Newest first: the operator's send leads.
        assert messages[0]["body"] == "operator note"
        assert messages[0]["from_kind"] == "operator"
        assert messages[1]["body"] == "agent question"
        assert messages[1]["from_kind"] == "agent"
        # S1: every read field and the ledger file stay byte-identical.
        assert all(m["read"] is False for m in messages)
        assert ledger_digest(state_dir) == digest_before

    def test_unknown_pane_is_an_honest_empty_list(self, state_dir):
        client = make_client(state_dir, make_service(state_dir, StubMux([])))
        resp = client.get("/msg/pane", params={"pane_id": "w9:nobody"})
        assert resp.status_code == 200
        assert resp.json() == {"pane_id": "w9:nobody", "messages": []}

    def test_limit_is_clamped_and_cuts_newest_first(self, state_dir):
        mux = StubMux([idle_agent()])
        service = make_service(state_dir, mux)
        client = make_client(state_dir, service)
        for n in range(3):
            service.operator_send("phone", ADDRESS, f"note {n}")

        resp = client.get(
            "/msg/pane", params={"pane_id": ACTIVE_AGENT.pane_id, "limit": 2}
        )
        assert resp.status_code == 200
        messages = resp.json()["messages"]
        assert len(messages) == 2
        assert messages[0]["body"] == "note 2"

        # Clamp: 0 → one row, huge → every row.
        one = client.get("/msg/pane", params={"pane_id": ACTIVE_AGENT.pane_id, "limit": 0})
        assert len(one.json()["messages"]) == 1
        huge = client.get(
            "/msg/pane", params={"pane_id": ACTIVE_AGENT.pane_id, "limit": 10000}
        )
        assert len(huge.json()["messages"]) == 3

    def test_empty_pane_id_is_a_422(self, state_dir):
        client = make_client(state_dir, make_service(state_dir, StubMux([])))
        resp = client.get("/msg/pane", params={"pane_id": "  "})
        assert resp.status_code == 422

    def test_the_pane_log_never_consumes_the_inbox(self, state_dir):
        """S5 characterization: /msg/pane leaves /msg/inbox exactly as it was."""
        client, state_dir = self.seed_two(state_dir)

        log = client.get("/msg/pane", params={"pane_id": self.RECEIVER_PANE})
        assert len(log.json()["messages"]) == 2

        inbox = client.get("/msg/inbox", params={"pane_id": self.RECEIVER_PANE})
        assert inbox.status_code == 200
        assert len(inbox.json()["messages"]) == 2  # still unread
        # And the agent's own read still works as before.
        assert client.get(
            "/msg/inbox", params={"pane_id": self.RECEIVER_PANE}
        ).json()["messages"] == []


class TestMsgWho:
    """GET /msg/who: the fleet picker feed (S3)."""

    def test_without_crew_returns_local_rows_with_masked_labels(self, state_dir):
        secret_title = "deploy ghp_" + "A" * 36
        mux = StubMux([titled_agent(secret_title)])
        client = make_client(state_dir, make_service(state_dir, mux))

        resp = client.get("/msg/who")
        assert resp.status_code == 200
        rows = resp.json()["rows"]
        assert len(rows) == 1
        row = rows[0]
        assert row["address"] == ADDRESS
        assert row["harness"] == ACTIVE_AGENT.agent
        assert row["status"] == "idle"
        assert row["you"] is False
        assert "ghp_…[masked]" in row["label"]
        assert "A" * 36 not in json.dumps(resp.json())

    def test_crew_peer_unreachable_shows_the_honest_row(self, state_dir):
        mux = StubMux([idle_agent()])
        service = FederatedWalkyService(state_dir, mux=mux, gateway=StubCrewGateway())
        client = make_client(state_dir, service)

        resp = client.get("/msg/who")
        assert resp.status_code == 200
        rows = resp.json()["rows"]
        assert any(row["label"] == "[beta] unreachable" for row in rows)
        assert any(row["address"] == ADDRESS for row in rows)

    def test_mux_down_refuses_with_the_walky_text(self, state_dir):
        class DownMux:
            def list_agents(self):
                raise RuntimeError("tmux gone")

        client = make_client(state_dir, make_service(state_dir, DownMux()))
        resp = client.get("/msg/who")
        assert resp.status_code == 422
        assert "cannot see the panes" in resp.json()["detail"]


class TestReadGate:
    """S4: the operator reads sit behind the ordinary device gate."""

    def test_unpaired_reads_are_refused_exactly_like_load(self, state_dir):
        mux = StubMux([idle_agent()])
        client = make_client(state_dir, make_service(state_dir, mux))
        pair_device(client, state_dir)  # pairing now enforced, no bearer sent

        load = client.get("/load")
        who = client.get("/msg/who")
        pane = client.get("/msg/pane", params={"pane_id": ACTIVE_AGENT.pane_id})
        for resp in (who, pane):
            assert resp.status_code == load.status_code == 403
            assert resp.json()["detail"] == load.json()["detail"] == NOT_PAIRED

    def test_a_paired_bearer_reads_both(self, state_dir):
        mux = StubMux([idle_agent()])
        service = make_service(state_dir, mux)
        client = make_client(state_dir, service)
        token = pair_device(client, state_dir)
        service.operator_send("phone", ADDRESS, "hello from the operator")
        headers = {"Authorization": f"Bearer {token}"}

        who = client.get("/msg/who", headers=headers)
        assert who.status_code == 200
        assert who.json()["rows"]

        pane = client.get(
            "/msg/pane", params={"pane_id": ACTIVE_AGENT.pane_id}, headers=headers
        )
        assert pane.status_code == 200
        assert len(pane.json()["messages"]) == 1


def busy_agent():
    from herdr_brain.herdr import AgentInfo
    from tests.conftest import ACTIVE_AGENT as base

    return AgentInfo(
        pane_id=base.pane_id,
        agent=base.agent,
        status="working",
        session_kind=base.session_kind,
        session_value=base.session_value,
        cwd=base.cwd,
        title=base.title,
        focused=True,
    )


def seed_held(state_dir, device="phone"):
    """A paired client holding one operator message (receiver busy)."""
    mux = StubMux([busy_agent()])
    service = make_service(state_dir, mux)
    client = make_client(state_dir, service)
    token = pair_device(client, state_dir, label=device)
    resp = client.post(
        "/msg/send",
        json={"address": ADDRESS, "body": "nota retenida"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["state"] == "held"
    return client, service, token, resp.json()["id"]


class TestMsgCancel:
    """POST /msg/cancel: the operator's sender take-back (P132-02)."""

    def test_operator_cancels_own_held_via_the_route(self, state_dir):
        client, service, token, msg_id = seed_held(state_dir)
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.post("/msg/cancel", json={"id": msg_id}, headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == msg_id
        assert body["state"] == "canceled"
        assert body["reason"]  # recorded cleanly (S1)

        lines = read_audit(state_dir)
        assert any(
            line["action"] == "msg.cancel"
            and line["device"] == "phone"
            and line["pane_id"] == ACTIVE_AGENT.pane_id
            and "nota retenida" not in json.dumps(line)  # never the body
            for line in lines
        )

    def test_cancel_of_another_device_is_422_and_ledger_untouched(self, state_dir):
        client, service, _, msg_id = seed_held(state_dir, device="phone")
        other = pair_device(client, state_dir, label="tablet")

        digest_before = ledger_digest(state_dir)
        resp = client.post(
            "/msg/cancel", json={"id": msg_id}, headers={"Authorization": f"Bearer {other}"}
        )
        assert resp.status_code == 422
        assert resp.json()["detail"] == "you can only cancel your own messages"
        assert ledger_digest(state_dir) == digest_before  # S2: byte-identical

    def test_cancel_of_an_agent_message_is_422(self, state_dir):
        client, service, token, _ = seed_held(state_dir)
        headers = {"Authorization": f"Bearer {token}"}
        from herdr_brain.herdr import AgentInfo

        service._mux._agents.append(
            AgentInfo(
                pane_id="w9:other",
                agent="claude",
                status="idle",
                session_kind="id",
                session_value="other0000session",
                cwd="/repo",
                title="Other",
                focused=False,
            )
        )
        alice = service.resolve_sender(
            {"HERDR_ENV": "1", "HERDR_PANE_ID": "w9:other"}
        )
        agent_msg = service.send(alice, ADDRESS, "from the agent")

        resp = client.post("/msg/cancel", json={"id": agent_msg.id}, headers=headers)
        assert resp.status_code == 422
        assert resp.json()["detail"] == "you can only cancel your own messages"

    def test_cancel_typed_is_422_verbatim(self, state_dir):
        mux = StubMux([idle_agent()])
        service = make_service(state_dir, mux)
        client = make_client(state_dir, service)
        token = pair_device(client, state_dir)
        headers = {"Authorization": f"Bearer {token}"}
        sent = client.post(
            "/msg/send", json={"address": ADDRESS, "body": " delivered"}, headers=headers
        )
        assert sent.json()["state"] == "typed"

        resp = client.post(
            "/msg/cancel", json={"id": sent.json()["id"]}, headers=headers
        )
        assert resp.status_code == 422
        assert (
            resp.json()["detail"] == "already typed, nothing to take back"
        )

    def test_cancel_unknown_id_is_404(self, state_dir):
        client, _, token, _ = seed_held(state_dir)
        resp = client.post(
            "/msg/cancel",
            json={"id": "bm_deadbeef00"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 404


class TestMsgDrop:
    """POST /msg/drop: release a hold into the pane inbox (P132-02)."""

    def test_drop_moves_held_into_the_inbox(self, state_dir):
        client, service, token, msg_id = seed_held(state_dir)
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.post(
            "/msg/drop",
            json={"pane_id": ACTIVE_AGENT.pane_id, "id": msg_id},
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["state"] == "waiting_in_inbox"
        assert body["reason"] == "dropped by the operator"

        # S3: the agent's own inbox read still shows the message...
        listed = service.inbox(ACTIVE_AGENT.pane_id)
        assert [m.id for m in listed] == [msg_id]
        assert listed[0].state == "waiting_in_inbox"

        lines = read_audit(state_dir)
        assert any(
            line["action"] == "msg.drop"
            and line["device"] == "phone"
            and line["pane_id"] == ACTIVE_AGENT.pane_id
            and line["detail"]["id"] == msg_id
            and "nota retenida" not in json.dumps(line)  # never the body
            for line in lines
        )

    def test_drop_never_types_even_when_the_receiver_goes_idle(self, state_dir):
        client, service, token, msg_id = seed_held(state_dir)
        headers = {"Authorization": f"Bearer {token}"}
        assert (
            client.post(
                "/msg/drop",
                json={"pane_id": ACTIVE_AGENT.pane_id, "id": msg_id},
                headers=headers,
            ).status_code
            == 200
        )
        service._mux._agents[0] = idle_agent()
        service.tick()
        assert service.status(msg_id).state == "waiting_in_inbox"
        assert service._mux.run_lines == []

    def test_drop_typed_is_422_verbatim(self, state_dir):
        mux = StubMux([idle_agent()])
        service = make_service(state_dir, mux)
        client = make_client(state_dir, service)
        token = pair_device(client, state_dir)
        headers = {"Authorization": f"Bearer {token}"}
        sent = client.post(
            "/msg/send", json={"address": ADDRESS, "body": " delivered"}, headers=headers
        )
        msg_id = sent.json()["id"]
        assert sent.json()["state"] == "typed"

        digest_before = ledger_digest(state_dir)
        resp = client.post(
            "/msg/drop",
            json={"pane_id": ACTIVE_AGENT.pane_id, "id": msg_id},
            headers=headers,
        )
        assert resp.status_code == 422
        assert resp.json()["detail"] == "already typed, nothing to take back"
        assert ledger_digest(state_dir) == digest_before  # S6: untouched

    def test_drop_mismatched_pane_is_422_and_ledger_untouched(self, state_dir):
        client, _, token, msg_id = seed_held(state_dir)
        digest_before = ledger_digest(state_dir)
        resp = client.post(
            "/msg/drop",
            json={"pane_id": "w9:elsewhere", "id": msg_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 422
        assert ledger_digest(state_dir) == digest_before  # S4: untouched

    def test_drop_unknown_id_is_404(self, state_dir):
        client, _, token, _ = seed_held(state_dir)
        resp = client.post(
            "/msg/drop",
            json={"pane_id": ACTIVE_AGENT.pane_id, "id": "bm_deadbeef00"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 404


class TestMsgWriteGate:
    """S5: the hold exits are writes — the ordinary write denial."""

    def test_unpaired_writes_are_refused_exactly_like_msg_send(self, state_dir):
        client, _, token, msg_id = seed_held(state_dir)
        # A client WITHOUT the bearer, once pairing is enforced:
        send = client.post("/msg/send", json={"address": ADDRESS, "body": "x"})
        cancel = client.post("/msg/cancel", json={"id": msg_id})
        drop = client.post(
            "/msg/drop", json={"pane_id": ACTIVE_AGENT.pane_id, "id": msg_id}
        )
        for resp in (send, cancel, drop):
            assert resp.status_code == 403
            assert resp.json()["detail"] == NOT_PAIRED
