"""OpenCodePermissions: list a session's dialogs and answer them.

Transport is injected (httpx.MockTransport), so no opencode server runs and
no test touches the user's live sessions. The shapes encoded here are the
ones opencode 1.18.32 actually serves: v2, session-scoped, and a reply that
answers 204 with NO body.
"""

from __future__ import annotations

import base64

import httpx
import pytest

from herdr_brain.permissions import (
    OpenCodeError,
    OpenCodeNotFound,
    OpenCodePermissions,
    REPLY_ALWAYS,
    REPLY_ONCE,
    REPLY_REJECT,
)

BASE = "http://127.0.0.1:4096"
SESSION = "ses_test0000session"

PENDING = {
    "data": [
        {
            "id": "per_abc123",
            "sessionID": SESSION,
            "action": "edit",
            "resources": ["src/x.py"],
        }
    ]
}


def client_for(handler):
    return OpenCodePermissions(
        BASE, client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_list_pending_uses_the_session_scoped_route():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, json=PENDING)

    pending = client_for(handler).list_pending(session_id=SESSION)

    assert seen["url"] == f"{BASE}/api/session/{SESSION}/permission"
    assert [p.request_id for p in pending] == ["per_abc123"]


def test_list_pending_maps_opencode_names_onto_the_phone_words():
    def handler(request):
        return httpx.Response(200, json=PENDING)

    pending = client_for(handler).list_pending(session_id=SESSION)[0]

    assert pending.session_id == SESSION
    assert pending.permission == "edit"
    assert pending.patterns == ("src/x.py",)


def test_list_pending_reports_no_dialogs():
    def handler(request):
        return httpx.Response(200, json={"data": []})

    assert client_for(handler).list_pending(session_id=SESSION) == []


@pytest.mark.parametrize("status", [400, 401, 500])
def test_list_pending_raises_on_error_status(status):
    def handler(request):
        return httpx.Response(status, json={"error": "nope"})

    with pytest.raises(OpenCodeError):
        client_for(handler).list_pending(session_id=SESSION)


def test_list_pending_raises_when_the_server_is_unreachable():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(OpenCodeError):
        client_for(handler).list_pending(session_id=SESSION)


@pytest.mark.parametrize("payload", [{"unexpected": True}, [], {"data": "nope"}])
def test_list_pending_raises_on_a_payload_that_is_not_a_list(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    with pytest.raises(OpenCodeError):
        client_for(handler).list_pending(session_id=SESSION)


@pytest.mark.parametrize("reply", [REPLY_ONCE, REPLY_ALWAYS, REPLY_REJECT])
def test_reply_posts_the_exact_contract_and_reads_204_as_success(reply):
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        return httpx.Response(204)

    assert client_for(handler).reply("per_abc123", reply, SESSION) is True
    assert seen["method"] == "POST"
    assert seen["url"] == f"{BASE}/api/session/{SESSION}/permission/per_abc123/reply"
    assert seen["body"] == '{"reply":"%s"}' % reply


def test_reply_also_accepts_a_200_with_a_body():
    def handler(request):
        return httpx.Response(200, json=True)

    assert client_for(handler).reply("per_abc123", REPLY_ONCE, SESSION) is True


def test_reply_maps_404_to_a_distinct_not_found():
    def handler(request):
        return httpx.Response(
            404,
            json={"_tag": "PermissionNotFoundError", "requestID": "per_abc123", "message": "gone"},
        )

    with pytest.raises(OpenCodeNotFound) as exc:
        client_for(handler).reply("per_abc123", REPLY_ONCE, SESSION)

    assert "gone" in str(exc.value)


def test_reply_refuses_an_unknown_value_without_calling_http():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(204)

    with pytest.raises(OpenCodeError):
        client_for(handler).reply("per_abc123", "yes", SESSION)

    assert calls == []


def test_reply_requires_the_session():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(204)

    with pytest.raises(OpenCodeError):
        client_for(handler).reply("per_abc123", REPLY_ONCE, "")

    assert calls == []


def test_reply_raises_when_unreachable():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(OpenCodeError):
        client_for(handler).reply("per_abc123", REPLY_ONCE, SESSION)


# -- oc2p M4a: origin evidence + per-origin clients ---------------------------
#
# Sonda real (oc2p-realbin.m4abrain.p1, opencode 2.5.1 vía oc2p-sandbox-run):
# GET /openapi.json — POST /api/session/{sid}/permission/{rid}/reply wants
# {"decision": "once"|"always"|"reject", "message": string|null} (required
# "decision", additionalProperties false) and answers 204; {"reply": ...}
# is rejected with 400 InvalidRequestError `Missing key at ["decision"]`.
# GET .../permission returns {"data": [Permission.Request]} with required
# id/sessionID/action/resources — the same parse the v1 client already does.

from herdr_brain.permissions import (  # noqa: E402
    DEFAULT_OPENCODE2_DB,
    ORIGIN_OPENCODE,
    ORIGIN_OPENCODE2,
    OpenCodeOriginError,
    OriginPermissionRouter,
    REPLY_KEY_V1,
    REPLY_KEY_V2,
    SessionOriginResolver,
)

V1_BASE = "http://127.0.0.1:4096"
V2_BASE = "http://127.0.0.1:4097"


def _mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class RecordingClient:
    """A fake per-origin client that records every call it receives.

    Origin routing must send ZERO requests when the evidence is ambiguous:
    recording calls (not HTTP) proves nothing left the brain."""

    def __init__(self, origin):
        self.origin = origin
        self.calls = []

    def list_pending(self, session_id):
        self.calls.append(("list_pending", session_id))
        return []

    def reply(self, request_id, reply, session_id):
        self.calls.append(("reply", request_id, reply, session_id))
        return True


def make_db(path, table, ids):
    import sqlite3

    conn = sqlite3.connect(path)
    conn.execute(f"create table {table} (id text)")
    for sid in ids:
        conn.execute(f"insert into {table} (id) values (?)", (sid,))
    conn.commit()
    conn.close()


class TestReplyKey:
    def test_v1_body_keeps_the_reply_key(self):
        seen = {}

        def handler(request):
            seen["body"] = request.content.decode()
            return httpx.Response(204)

        client = OpenCodePermissions(V1_BASE, client=_mock_client(handler))
        assert client.reply("per_1", REPLY_ONCE, SESSION) is True
        assert seen["body"] == '{"reply":"once"}'
        assert REPLY_KEY_V1 == "reply"

    def test_v2_client_sends_the_decision_key(self):
        """Pins the real v2 probe: the v2 server validates `decision` and
        refuses `reply` with 400 InvalidRequestError."""
        seen = {}

        def handler(request):
            seen["body"] = request.content.decode()
            return httpx.Response(204)

        client = OpenCodePermissions(
            V2_BASE, reply_key=REPLY_KEY_V2, client=_mock_client(handler)
        )
        assert client.reply("per_1", REPLY_ONCE, SESSION) is True
        assert seen["body"] == '{"decision":"once"}'

    def test_v2_key_constant_names_the_probed_field(self):
        assert REPLY_KEY_V2 == "decision"


class TestSessionOriginResolver:
    """The SAME evidence the fleet uses: which DB holds the session id.

    v1 table `session`, v2 table `session_v2`. STRICT evidence (m4a-fix,
    C1): the resolver is only built when a v2 server is CONFIGURED, so BOTH
    stores must exist and be readable — an absent, unreadable, locked or
    wrong-schema store does NOT demonstrate the id is absent from it and
    refuses instead (zero sends). Never a title, port or Herdr label."""

    def resolver_for(self, tmp_path, v1_ids=(), v2_ids=(), garbage_v1=False, garbage_v2=False):
        v1 = tmp_path / "v1.db"
        v2 = tmp_path / "v2.db"
        if garbage_v1:
            v1.write_text("this is not a database")
        else:
            make_db(v1, "session", v1_ids)
        if garbage_v2:
            v2.write_text("this is not a database")
        else:
            make_db(v2, "session_v2", v2_ids)
        return SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))

    def test_session_in_v1_resolves_v1(self, tmp_path):
        resolver = self.resolver_for(tmp_path, v1_ids=[SESSION])
        assert resolver.resolve(SESSION) == ORIGIN_OPENCODE

    def test_session_in_v2_resolves_v2(self, tmp_path):
        resolver = self.resolver_for(tmp_path, v2_ids=[SESSION])
        assert resolver.resolve(SESSION) == ORIGIN_OPENCODE2

    def test_session_in_both_is_ambiguous(self, tmp_path):
        resolver = self.resolver_for(tmp_path, v1_ids=[SESSION], v2_ids=[SESSION])
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        assert "both" in str(exc.value)

    def test_session_in_neither_is_ambiguous(self, tmp_path):
        resolver = self.resolver_for(tmp_path, v1_ids=["ses_other"], v2_ids=["ses_other2"])
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        assert "neither" in str(exc.value)

    def test_missing_v2_db_refuses_when_v2_in_use(self, tmp_path):
        """m4a-fix: an ABSENT v2 store does not prove the id is absent from
        v2 (the store may live elsewhere) — evidence incomplete, refuse."""
        v1 = tmp_path / "v1.db"
        make_db(v1, "session", [SESSION])
        resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(tmp_path / "absent.db"))
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        assert "missing" in str(exc.value)
        assert "opencode2" in str(exc.value)

    def test_missing_v1_db_refuses_symmetrically(self, tmp_path):
        """m4a-fix: with a v2 server configured, a missing v1 store is just
        as incomplete — the id may live in v1, so nothing may be sent."""
        v2 = tmp_path / "v2.db"
        make_db(v2, "session_v2", [SESSION])
        absent = tmp_path / "absent.db"
        resolver = SessionOriginResolver(v1_db=str(absent), v2_db=str(v2))
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        message = str(exc.value)
        assert "missing" in message
        assert str(absent) in message  # names the store it could not read
        assert "opencode2" not in message  # the v1 store is the named one

    def test_unreadable_v1_db_refuses_without_sending(self, tmp_path):
        resolver = self.resolver_for(tmp_path, garbage_v1=True, v2_ids=[SESSION])
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        assert "unreadable" in str(exc.value)

    def test_unreadable_v2_db_refuses(self, tmp_path):
        resolver = self.resolver_for(tmp_path, v1_ids=[SESSION], garbage_v2=True)
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        assert "unreadable" in str(exc.value)

    def test_broken_schema_refuses(self, tmp_path):
        """A present DB without the expected table is evidence we cannot
        read — never silently "not there"."""
        v1 = tmp_path / "v1.db"
        make_db(v1, "unrelated_table", [])
        v2 = tmp_path / "v2.db"
        make_db(v2, "session_v2", [SESSION])
        resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))
        with pytest.raises(OpenCodeOriginError):
            resolver.resolve(SESSION)

    def test_v2_schema_without_session_v2_refuses(self, tmp_path):
        v1 = tmp_path / "v1.db"
        make_db(v1, "session", [SESSION])
        v2 = tmp_path / "v2.db"
        make_db(v2, "unrelated_table", [])
        resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))
        with pytest.raises(OpenCodeOriginError) as exc:
            resolver.resolve(SESSION)
        assert "unreadable" in str(exc.value)

    def test_locked_v2_db_refuses_bounded(self, tmp_path):
        """m4a-fix: a store locked by ANOTHER process of mine is evidence we
        cannot read — bounded refusal, never a hang."""
        import subprocess
        import sys
        import time

        v1 = tmp_path / "v1.db"
        v2 = tmp_path / "v2.db"
        make_db(v1, "session", [SESSION])
        make_db(v2, "session_v2", [])
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sqlite3, sys, time\n"
             "c = sqlite3.connect(sys.argv[1], timeout=10)\n"
             "c.execute('begin exclusive')\n"
             "time.sleep(30)\n",
             str(v2)],
        )
        try:
            time.sleep(0.5)  # let the child take the exclusive lock
            resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))
            with pytest.raises(OpenCodeOriginError) as exc:
                resolver.resolve(SESSION)
            assert "locked" in str(exc.value)
        finally:
            holder.terminate()
            holder.wait(timeout=10)

    def test_never_creates_a_database(self, tmp_path):
        """C2: read-only lookups; an absent store stays absent."""
        v1 = tmp_path / "v1.db"
        v2 = tmp_path / "v2.db"
        resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))
        with pytest.raises(OpenCodeOriginError):
            resolver.resolve(SESSION)
        assert not v1.exists()
        assert not v2.exists()

    def test_empty_session_id_refuses(self, tmp_path):
        resolver = self.resolver_for(tmp_path, v1_ids=[SESSION])
        with pytest.raises(OpenCodeOriginError):
            resolver.resolve("")


class TestConfiguredStoreGapsSendNothing:
    """m4a-fix (verifier's test): with a v2 URL configured, a store that
    cannot be read must refuse BEFORE anything reaches either client."""

    def resolver_v2_missing(self, tmp_path, v1_ids=("only1",)):
        v1 = tmp_path / "v1.db"
        make_db(v1, "session", list(v1_ids))
        return SessionOriginResolver(v1_db=str(v1), v2_db=str(tmp_path / "absent.db"))

    def resolver_v1_missing(self, tmp_path, v2_ids=(SESSION,)):
        v2 = tmp_path / "v2.db"
        make_db(v2, "session_v2", list(v2_ids))
        return SessionOriginResolver(v1_db=str(tmp_path / "absent.db"), v2_db=str(v2))

    def test_configured_missing_v2_db_refuses_without_sending(self, tmp_path):
        v1_client = RecordingClient(ORIGIN_OPENCODE)
        v2_client = RecordingClient(ORIGIN_OPENCODE2)
        router = OriginPermissionRouter(self.resolver_v2_missing(tmp_path), {
            ORIGIN_OPENCODE: v1_client, ORIGIN_OPENCODE2: v2_client,
        })
        with pytest.raises(OpenCodeOriginError):
            router.reply("req", REPLY_ONCE, "only1")
        with pytest.raises(OpenCodeOriginError):
            router.list_pending(session_id="only1")
        assert v1_client.calls == []
        assert v2_client.calls == []

    def test_configured_missing_v1_db_refuses_without_sending(self, tmp_path):
        v1_client = RecordingClient(ORIGIN_OPENCODE)
        v2_client = RecordingClient(ORIGIN_OPENCODE2)
        router = OriginPermissionRouter(self.resolver_v1_missing(tmp_path), {
            ORIGIN_OPENCODE: v1_client, ORIGIN_OPENCODE2: v2_client,
        })
        with pytest.raises(OpenCodeOriginError):
            router.reply("req", REPLY_ONCE, SESSION)
        with pytest.raises(OpenCodeOriginError):
            router.list_pending(session_id=SESSION)
        assert v1_client.calls == []
        assert v2_client.calls == []


class TestOriginPermissionRouter:
    def router_for(self, tmp_path, v1_ids=(), v2_ids=(), clients=None):
        v1 = tmp_path / "v1.db"
        v2 = tmp_path / "v2.db"
        make_db(v1, "session", list(v1_ids))
        make_db(v2, "session_v2", list(v2_ids))
        resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))
        return OriginPermissionRouter(resolver, clients or {
            ORIGIN_OPENCODE: RecordingClient(ORIGIN_OPENCODE),
            ORIGIN_OPENCODE2: RecordingClient(ORIGIN_OPENCODE2),
        })

    def test_v1_origin_uses_the_v1_client_only(self, tmp_path):
        v1_client = RecordingClient(ORIGIN_OPENCODE)
        v2_client = RecordingClient(ORIGIN_OPENCODE2)
        router = self.router_for(tmp_path, v1_ids=[SESSION], clients={
            ORIGIN_OPENCODE: v1_client, ORIGIN_OPENCODE2: v2_client,
        })
        assert router.list_pending(session_id=SESSION) == []
        assert v1_client.calls == [("list_pending", SESSION)]
        assert v2_client.calls == []

    def test_v2_origin_uses_the_v2_client_only(self, tmp_path):
        v1_client = RecordingClient(ORIGIN_OPENCODE)
        v2_client = RecordingClient(ORIGIN_OPENCODE2)
        router = self.router_for(tmp_path, v2_ids=[SESSION], clients={
            ORIGIN_OPENCODE: v1_client, ORIGIN_OPENCODE2: v2_client,
        })
        assert router.reply("per_1", REPLY_ONCE, SESSION) is True
        assert v2_client.calls == [("reply", "per_1", REPLY_ONCE, SESSION)]
        assert v1_client.calls == []

    def test_ambiguous_session_sends_nothing(self, tmp_path):
        v1_client = RecordingClient(ORIGIN_OPENCODE)
        v2_client = RecordingClient(ORIGIN_OPENCODE2)
        router = self.router_for(tmp_path, v1_ids=[SESSION], v2_ids=[SESSION], clients={
            ORIGIN_OPENCODE: v1_client, ORIGIN_OPENCODE2: v2_client,
        })
        with pytest.raises(OpenCodeOriginError):
            router.list_pending(session_id=SESSION)
        with pytest.raises(OpenCodeOriginError):
            router.reply("per_1", REPLY_ONCE, SESSION)
        assert v1_client.calls == []
        assert v2_client.calls == []

    def test_origin_without_a_configured_client_refuses(self, tmp_path):
        router = self.router_for(tmp_path, v2_ids=[SESSION], clients={ORIGIN_OPENCODE: RecordingClient(ORIGIN_OPENCODE)})
        with pytest.raises(OpenCodeOriginError) as exc:
            router.list_pending(session_id=SESSION)
        assert "opencode2" in str(exc.value)


def test_default_v2_db_matches_the_fleet_convention():
    """Same default the fleet and herdr-sync-opencode read
    (${OPENCODE2_DB:-~/.local/share/opencode2/opencode.db})."""
    assert DEFAULT_OPENCODE2_DB == "~/.local/share/opencode2/opencode.db"


class TestUrlCredentialHygiene:
    """m4a-fix: a v2 URL may embed Basic auth userinfo
    (http://opencode:<pw>@host). NO error message, HTTP detail or log line
    may ever quote the password (raw or base64)."""

    SECRET_URL = "http://opencode:SECRETPW@127.0.0.1:1"
    SECRET_B64 = base64.b64encode(b"opencode:SECRETPW").decode()

    def assert_no_secret(self, *texts):
        for text in texts:
            assert "SECRETPW" not in text
            assert self.SECRET_B64 not in text

    def test_transport_error_never_quotes_the_userinfo(self, caplog):
        with caplog.at_level("DEBUG"):
            with pytest.raises(OpenCodeError) as exc:
                OpenCodePermissions(self.SECRET_URL).reply("per_1", REPLY_ONCE, SESSION)
        self.assert_no_secret(str(exc.value))
        self.assert_no_secret(caplog.text)

    def test_router_wraps_errors_without_the_userinfo(self, tmp_path, caplog):
        """The routed error adds the origin prefix to a client error that
        was built from a credential-bearing URL: still no secret."""
        v1 = tmp_path / "v1.db"
        make_db(v1, "session", ["ses_other"])
        v2 = tmp_path / "v2.db"
        make_db(v2, "session_v2", [SESSION])
        resolver = SessionOriginResolver(v1_db=str(v1), v2_db=str(v2))
        router = OriginPermissionRouter(resolver, {
            ORIGIN_OPENCODE: OpenCodePermissions("http://127.0.0.1:1"),
            ORIGIN_OPENCODE2: OpenCodePermissions(
                "http://opencode:SECRETPW@127.0.0.1:2"
            ),
        })
        with caplog.at_level("DEBUG"):
            with pytest.raises(OpenCodeError) as exc:
                router.reply("per_1", REPLY_ONCE, SESSION)
        assert str(exc.value).startswith("origin[opencode2]:")
        self.assert_no_secret(str(exc.value))
        self.assert_no_secret(caplog.text)
