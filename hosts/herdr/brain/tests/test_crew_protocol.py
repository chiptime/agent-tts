"""PN-11a S3: a crew protocol version, fail-closed on mismatch.

Every ``/crew/v1/*`` request and response carries
``x-crew-protocol-version``. The peer-side dispatcher refuses a PRESENT
header naming another version with one typed 400 that names both
versions — before any route runs, enrolment included. The lead-side
client sends the header on every call and refuses a mismatched ANSWER
with a typed error before any payload is processed. The lead ruling
holds everywhere: an ABSENT header means the protocol as it is today,
version 1, and proceeds; same-version traffic is unchanged apart from
the added header. The bearer, the mTLS pin and the crew secret are
untouched — the version header is not a credential.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain.config import Settings
from herdr_brain.crew.client import (
    CrewClient,
    CrewHttpResponse,
    CrewProtocolMismatch,
)
from herdr_brain.crew.roster import CrewRoster
from herdr_brain.crew.service import (
    CREW_PROTOCOL_VERSION,
    PROTOCOL_VERSION_HEADER,
    CrewService,
)
from herdr_brain.crew_runtime import CrewGateway, create_crew_app

from tests.conftest import SETTINGS_KWARGS
from tests.test_crew_integration import write_lead_roster
from tests.test_crew_service import PEER_DER, getter, headers

FIXTURES = Path(__file__).parent / "fixtures" / "crew"
PEER_PEM = (FIXTURES / "peer.pem").read_text(encoding="utf-8")
SECRET = "crew-secret-1"

VHEADER = PROTOCOL_VERSION_HEADER


def roster(state_dir: Path) -> CrewRoster:
    state = CrewRoster.load(state_dir, now=lambda: 1_000.0)
    state.init_lead("host-a", SECRET, now=1.0)
    state.record_peer("host-b", "https://b.example:8747", PEER_PEM, now=1.0)
    return state


def make_service(roster_: CrewRoster, calls: list) -> CrewService:
    def handler(**_kwargs):
        calls.append(1)
        return {"ok": True}

    return CrewService(
        lambda: roster_,
        {"herd": handler},
        now=lambda: 1_000.0,
    )


# ── the peer side: refuse present mismatches before any route ────────────────


def test_absent_header_means_version_one_and_proceeds(tmp_path):
    calls: list = []
    service = make_service(roster(tmp_path / "state"), calls)
    status, payload = service.handle(
        "GET", "/crew/v1/herd", None, None,
        getter(headers(SECRET)), PEER_DER,
    )
    assert status == 200 and payload == {"ok": True}
    assert calls == [1]


def test_matching_header_proceeds(tmp_path):
    calls: list = []
    service = make_service(roster(tmp_path / "state"), calls)
    h = headers(SECRET)
    h[VHEADER] = str(CREW_PROTOCOL_VERSION)
    status, payload = service.handle(
        "GET", "/crew/v1/herd", None, None, getter(h), PEER_DER
    )
    assert status == 200 and payload == {"ok": True}
    assert calls == [1]


def test_present_mismatch_is_a_typed_refusal_naming_both_versions(tmp_path):
    calls: list = []
    service = make_service(roster(tmp_path / "state"), calls)
    h = headers(SECRET)
    h[VHEADER] = "2"
    status, payload = service.handle(
        "GET", "/crew/v1/herd", None, None, getter(h), PEER_DER
    )
    assert status == 400
    assert payload["error"] == "crew_protocol_mismatch"
    assert payload["expected"] == 1
    assert payload["received"] == 2
    assert "2" in payload["detail"] and "1" in payload["detail"]
    assert calls == []  # before any call proceeds


def test_mismatch_refuses_enrol_without_burning_the_join_token(tmp_path):
    from herdr_brain.crew.enrol import JoinTokens

    state_dir = tmp_path / "state"
    roster_ = roster(state_dir)
    tokens = JoinTokens(state_dir / "tokens", now=lambda: 1_000.0)
    minted = tokens.mint()
    service = CrewService(
        lambda: roster_, {}, join_tokens=tokens, now=lambda: 1_000.0
    )
    body = {"name": "host-new", "url": "https://new.example:8747", "cert_pem": PEER_PEM}
    status, payload = service.handle(
        "POST", "/crew/v1/enrol", None, body,
        getter({VHEADER: "9", "authorization": f"Bearer {minted}"}), None,
    )
    assert status == 400 and payload["error"] == "crew_protocol_mismatch"
    # The token survives: a correct-version enrolment can still use it.
    status2, _ = service.handle(
        "POST", "/crew/v1/enrol", None, body,
        getter({"authorization": f"Bearer {minted}"}), None,
    )
    assert status2 == 200


def test_unparsable_header_is_refused_as_a_mismatch(tmp_path):
    calls: list = []
    service = make_service(roster(tmp_path / "state"), calls)
    h = headers(SECRET)
    h[VHEADER] = "banana"
    status, payload = service.handle(
        "GET", "/crew/v1/herd", None, None, getter(h), PEER_DER
    )
    assert status == 400
    assert payload["error"] == "crew_protocol_mismatch"
    assert "banana" in str(payload["received"])
    assert calls == []


# ── the adapter: responses carry the version header ──────────────────────────


def test_responses_carry_the_protocol_version_header(tmp_path):
    state_dir = tmp_path / "state"
    roster_ = roster(state_dir)
    app = create_crew_app(
        {"herd": lambda: {"ok": True}},
        lambda: roster_,
        now=lambda: 1_000.0,
    )
    client = TestClient(app)
    ok = client.get("/crew/v1/herd", headers=headers(SECRET))
    assert ok.headers[VHEADER] == str(CREW_PROTOCOL_VERSION)
    mismatch = client.get(
        "/crew/v1/herd", headers={**headers(SECRET), VHEADER: "2"}
    )
    assert mismatch.status_code == 400
    assert mismatch.headers[VHEADER] == str(CREW_PROTOCOL_VERSION)


# ── the lead side: send the header, refuse mismatched answers ────────────────


class RecordingTransport:
    """Canned wire that records headers and answers with given ones."""

    def __init__(self, response_headers=None, status=200, body=None):
        self.response_headers = response_headers or {}
        self.status = status
        self.body = body if body is not None else {"ok": True}
        self.calls: list[dict] = []

    def request(self, method, url, *, headers, json_body=None, timeout_s=None):
        self.calls.append({"headers": dict(headers), "url": url})
        return CrewHttpResponse(self.status, self.body, dict(self.response_headers))


def make_client_(transport) -> CrewClient:
    return CrewClient(
        "host-b", "https://b.example:8747", PEER_PEM,
        secret_provider=lambda: SECRET, transport=transport,
    )


def test_client_sends_the_version_header_on_every_call():
    """Every /crew/v1 call — reads, writes, receipts, approvals and
    brain-messages — carries the version header with the right value."""
    transport = RecordingTransport()
    client = make_client_(transport)
    client.herd()
    client.view("p-1")
    client.history("p-1")
    client.mirror("p-2")
    client.reply("p-1", "hello")
    client.keys("p-1", ["enter"])
    client.receipt_submit("p-1", "hint")
    client.receipt_discard("p-1", "hint")
    client.dialog_answer("p-1", {"option": 2})
    client.approval_current("p-1")
    client.approval_resolve("g1", "approve")
    client.message("send", {"body": "hello"})
    assert len(transport.calls) == 12
    assert all(
        call["headers"][VHEADER] == str(CREW_PROTOCOL_VERSION)
        for call in transport.calls
    )


def test_version_header_is_absent_from_non_crew_requests(tmp_path, monkeypatch):
    """The protocol version is crew-wire-only: the brain's ordinary
    HTTP surface never carries it."""
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))

    class Tools:
        def __init__(self, cfg):
            self.last_active = None

        def status_payload(self):
            from herdr_brain.tools import status_payload

            return status_payload(None)

        def herd(self):
            return []

    monkeypatch.setattr(server_module, "BrainTools", Tools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / "app-state"),
        "audio_dir": str(tmp_path / "audio"),
    })
    app = server_module.create_app(settings=settings)
    client = TestClient(app)
    for path in ("/state", "/herd", "/health"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert VHEADER not in resp.headers


def test_client_refuses_a_mismatched_answer_with_a_typed_error():
    transport = RecordingTransport(response_headers={VHEADER: "2"})
    client = make_client_(transport)
    with pytest.raises(CrewProtocolMismatch) as exc:
        client.herd()
    assert exc.value.ours == CREW_PROTOCOL_VERSION
    assert exc.value.theirs == "2"
    assert exc.value.peer == "host-b"
    assert "2" in str(exc.value) and "1" in str(exc.value)


def test_client_accepts_absent_and_matching_answer_headers():
    absent = make_client_(RecordingTransport())
    assert absent.herd() == {"ok": True}
    matching = make_client_(RecordingTransport({VHEADER: "1"}))
    assert matching.herd() == {"ok": True}


def test_mismatch_is_an_answer_not_an_outage():
    transport = RecordingTransport(response_headers={VHEADER: "3"})
    client = make_client_(transport)
    with pytest.raises(CrewProtocolMismatch):
        client.herd()
    assert client.health.state == "fresh"  # the peer IS reachable


def test_sweep_treats_a_mismatched_peer_as_unreachable(tmp_path):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))
    transport = RecordingTransport(response_headers={VHEADER: "2"})
    gateway = CrewGateway(
        state, secret_provider=lambda: SECRET,
        transport_factory=lambda *a: transport, now=lambda: 1_000.0,
    )
    gateway.sweep_herd()  # must not raise
    body = gateway.cached_herd([])
    assert body["peers"] == [
        {"name": "host-b", "state": "unreachable", "sweep_age_s": 0.0}
    ]


# ── proxied calls surface the mismatch legibly ────────────────────────────────


def test_proxied_call_maps_mismatch_to_a_legible_502(tmp_path, monkeypatch):
    state = tmp_path / "state"
    write_lead_roster(state, peers=("host-b",))

    class Tools:
        def __init__(self, cfg):
            self.last_active = None

        def pane_info(self, pane_id):
            return None

        def agent_view(self, pane_id=None):
            return {}

    monkeypatch.setattr(server_module, "BrainTools", Tools)
    transport = RecordingTransport(response_headers={VHEADER: "2"})
    gateway = CrewGateway(
        state, secret_provider=lambda: SECRET,
        transport_factory=lambda *a: transport, now=lambda: 1_000.0,
    )
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / "app-state"),
        "audio_dir": str(tmp_path / "audio"),
    })
    app = server_module.create_app(settings=settings, crew=gateway)
    resp = TestClient(app).get("/view", params={"pane_id": "host-b:p1"})
    assert resp.status_code == 502
    assert "2" in resp.json()["detail"] and "1" in resp.json()["detail"]
