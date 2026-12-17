"""OpenCode permission dialogs: list what is pending and answer it.

An agent waiting at an approval dialog cannot be reached with
``herdr agent prompt`` (herdr refuses it with ``agent_blocked`` before
writing any input), so the answer travels through opencode's own permission
API instead.

Which surface is LIVE was settled by experiment, not by reading the spec
(opencode 1.18.32): a real pending request created with
``effect: "ask"`` did NOT appear in the legacy ``GET /permission`` list at
all, while the session-scoped v2 routes listed it and answered it. So this
client uses v2 only:

    GET  /api/session/{sessionID}/permission            -> {"data": [...]}
    POST /api/session/{sessionID}/permission/{id}/reply -> 204, NO body

The wire names differ from the user-facing ones and are mapped here:
opencode says ``action``/``resources``, the phone says permission/patterns.
Note the reply answers with **204 No Content**, so success is the status
code and never a JSON body — reading a body there would report failure on a
perfectly good answer.

This module holds transport only. It is deliberately NOT reachable from the
LLM: the same capability as a model tool would let an agent approve its own
permission request, which is exactly what the dialog exists to prevent.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from typing import Optional

import httpx

REPLY_ONCE = "once"
REPLY_ALWAYS = "always"
REPLY_REJECT = "reject"
REPLIES = (REPLY_ONCE, REPLY_ALWAYS, REPLY_REJECT)

#: The reply body key the server validates. v1 (opencode 1.18.32) takes
#: ``{"reply": ...}``; the REAL v2 probe (opencode 2.5.1 binary through
#: oc2p-sandbox-run, sandbox oc2p-realbin.m4abrain.p1) showed its reply
#: route requires ``{"decision": ...}`` and refuses ``reply`` with
#: ``400 InvalidRequestError "Missing key at [\"decision\"]"`` — same enum
#: values, different key. Values were never guessed: the body shape comes
#: from that server's own ``/openapi.json`` plus live 400/404 probes.
REPLY_KEY_V1 = "reply"
REPLY_KEY_V2 = "decision"

#: Runtime origins. Evidence, never labels: which opencode DATABASE holds
#: the session id decides (the same rule the oc2p fleet uses), never a
#: pane title, port or Herdr label.
ORIGIN_OPENCODE = "opencode"
ORIGIN_OPENCODE2 = "opencode2"

#: The v2 store's default location, matching the fleet convention
#: (``${OPENCODE2_DB:-~/.local/share/opencode2/opencode.db}``).
DEFAULT_OPENCODE2_DB = "~/.local/share/opencode2/opencode.db"

#: Session ids quoted in bounded error messages.
_ID_EXCERPT_CHARS = 120

DEFAULT_TIMEOUT_S = 10.0
#: How much of an error body ever reaches a log line or an HTTP detail.
ERROR_EXCERPT_CHARS = 200


class OpenCodeError(RuntimeError):
    """An opencode permission call could not be completed.

    Covers transport failure, a non-2xx status and a payload that does not
    match the documented shape: never silently degraded into "no pending
    permissions", which would read as "nothing to answer".
    """


class OpenCodeNotFound(OpenCodeError):
    """The request is gone: already answered elsewhere, or expired.

    Kept distinct from a transport failure so the phone learns that its tap
    came too late instead of "opencode is unreachable".
    """


class OpenCodeOriginError(OpenCodeError):
    """The session's origin could not be resolved to exactly one runtime.

    Raised BEFORE any request leaves the brain: ambiguous evidence (the id
    lives in both stores, in neither, or a store is unreadable) must send
    nothing — an answer landing on the wrong runtime's server would approve
    the wrong agent's dialog.
    """


@dataclass(frozen=True)
class PermissionRequest:
    """One dialog waiting for an answer.

    ``permission``/``patterns`` are the phone's words for opencode's
    ``action``/``resources``.
    """

    request_id: str
    session_id: str
    permission: str
    patterns: tuple


class OpenCodePermissions:
    """Thin client over the opencode server's permission routes.

    ``client`` is injectable so tests drive a MockTransport and never touch
    a live opencode server.
    """

    def __init__(
        self,
        base_url: str,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        client: Optional[httpx.Client] = None,
        reply_key: str = REPLY_KEY_V1,
    ):
        self._base = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout_s)
        self._reply_key = reply_key

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # -- reads --------------------------------------------------------------

    def list_pending(self, session_id: str) -> list[PermissionRequest]:
        """The session's pending dialogs.

        Session-scoped on purpose: the legacy global list is not the live
        registry (see the module docstring), and a pane always knows its
        session.
        """
        response = self._request("GET", f"/api/session/{session_id}/permission")
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise OpenCodeError(
                "opencode permission list is not shaped like {data: [...]}"
            )
        return [_to_request(item) for item in payload["data"]]

    # -- writes -------------------------------------------------------------

    def reply(self, request_id: str, reply: str, session_id: str) -> bool:
        """Answers one dialog. ``reply`` is the exact contract value.

        Validated locally before any request: an unknown word must never
        reach opencode as a guess. The route answers **204 No Content**, so
        a 2xx with no body IS the success signal.
        """
        if reply not in REPLIES:
            raise OpenCodeError(
                f"reply must be one of {', '.join(REPLIES)}, got {reply!r}"
            )
        if not request_id or not session_id:
            raise OpenCodeError("request_id and session_id are both required")
        self._request(
            "POST",
            f"/api/session/{session_id}/permission/{request_id}/reply",
            json={self._reply_key: reply},
        )
        return True

    # -- plumbing -----------------------------------------------------------

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        url = f"{self._base}{path}"
        try:
            response = self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise OpenCodeError(f"opencode {method} {path} failed: {exc}") from exc
        if response.status_code == 404:
            raise OpenCodeNotFound(
                f"opencode {method} {path} returned 404: {_error_detail(response)}"
            )
        if response.status_code >= 400:
            raise OpenCodeError(
                f"opencode {method} {path} returned {response.status_code}:"
                f" {_error_detail(response)}"
            )
        return response


def _error_detail(response: httpx.Response) -> str:
    """Best-effort message from an error body, bounded and never raw-dumped."""
    try:
        payload = response.json()
    except ValueError:
        text = (response.text or "").strip()
        return text[:ERROR_EXCERPT_CHARS]
    if isinstance(payload, dict):
        for key in ("message", "error", "_tag"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value[:ERROR_EXCERPT_CHARS]
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("message"), str):
            return data["message"][:ERROR_EXCERPT_CHARS]
    return response.text[:ERROR_EXCERPT_CHARS]


def _to_request(item: object) -> PermissionRequest:
    """Rebuilds one request, failing loud on a payload that is not shaped
    like opencode's permission entry."""
    if not isinstance(item, dict):
        raise OpenCodeError(
            f"opencode permission entry is {type(item).__name__}, expected an object"
        )
    try:
        return PermissionRequest(
            request_id=item["id"],
            session_id=item["sessionID"],
            permission=item.get("action", ""),
            patterns=tuple(item.get("resources") or ()),
        )
    except (KeyError, TypeError) as exc:
        raise OpenCodeError(f"opencode permission entry is malformed: {exc}") from exc


def _bounded_id(session_id: str) -> str:
    """A session id quoted in an error: metadata, bounded, never raw-dumped."""
    return session_id[:_ID_EXCERPT_CHARS]


class SessionOriginResolver:
    """Which runtime origin owns a session id: the DB that holds it.

    The SAME evidence the oc2p fleet reads (herdr-fleet resolves the lead
    runtime by looking the session id up in BOTH stores read-only): v1 rows
    live in ``session`` (opencode.db), v2 rows in ``session_v2``
    (opencode2/opencode.db, ``OPENCODE2_DB`` overrides).

    STRICT evidence (m4a-fix, C1 "sin pruebas, no mutar"): the resolver is
    only built when a v2 server is CONFIGURED, so a store that cannot be
    READ proves nothing about the id — an absent, unreadable, locked or
    wrong-schema store raises :class:`OpenCodeOriginError` and nothing is
    sent to either server. Only when both stores answer does exactly one
    hit decide; zero or two hits are ambiguous. Lookups are read-only
    (``mode=ro``): nothing is ever created, written or migrated.
    """

    def __init__(self, v1_db: str, v2_db: str):
        self._v1_db = v1_db
        self._v2_db = v2_db

    def resolve(self, session_id: str) -> str:
        """The one origin whose store holds ``session_id``.

        Exactly one hit decides. Zero or two hits, or a store that cannot
        be read, raise :class:`OpenCodeOriginError` before anything is sent.
        """
        if not session_id:
            raise OpenCodeOriginError(
                "cannot resolve an opencode origin: the session id is empty"
            )
        found = []
        if self._holds(self._v1_db, "session", session_id, ORIGIN_OPENCODE):
            found.append(ORIGIN_OPENCODE)
        if self._holds(self._v2_db, "session_v2", session_id, ORIGIN_OPENCODE2):
            found.append(ORIGIN_OPENCODE2)
        if len(found) == 1:
            return found[0]
        if not found:
            raise OpenCodeOriginError(
                f"opencode origin unknown: session {_bounded_id(session_id)}"
                " is in neither opencode database"
            )
        raise OpenCodeOriginError(
            f"opencode origin ambiguous: session {_bounded_id(session_id)}"
            " is in both opencode databases"
        )

    def _holds(self, db_path: str, table: str, session_id: str, origin: str) -> bool:
        path = os.path.expanduser(db_path or "")
        if not path or not os.path.isfile(path):
            # m4a-fix: an absent store does NOT demonstrate the id is
            # absent from this origin — the evidence is simply incomplete.
            raise OpenCodeOriginError(
                f"opencode origin evidence incomplete: {origin} store"
                f" missing at {path or '(unset)'}"
            )
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                row = conn.execute(
                    f"select 1 from {table} where id = ?", (session_id,)
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise OpenCodeOriginError(
                f"opencode origin db {path} unreadable: {exc}"
            ) from exc
        return row is not None


class OriginPermissionRouter:
    """Chooses the per-origin client from origin evidence, per call.

    Built only when a second (v2) server is configured. The resolver names
    the origin from the DB that holds the session id — never a title, port
    or Herdr label — and exactly that origin's client sees the call; any
    other client never learns the session existed. Ambiguous evidence
    raises :class:`OpenCodeOriginError` before anything is sent.

    Duck-types :class:`OpenCodePermissions` so the permission routes stay
    untouched: they call ``list_pending``/``reply`` on whatever the boot
    wiring built. Errors re-surface with an ``origin[<name>]:`` prefix so a
    routed failure names the server it tried; 404s keep their exact type
    and message (the tap-came-too-late signal must not drift).
    """

    def __init__(self, resolver: SessionOriginResolver, clients) -> None:
        self._resolver = resolver
        self._clients = dict(clients)

    def client_for(self, session_id: str):
        origin = self._resolver.resolve(session_id)
        client = self._clients.get(origin)
        if client is None:
            raise OpenCodeOriginError(
                f"opencode origin {origin} has no permission server configured"
            )
        return client

    def list_pending(self, session_id: str) -> list[PermissionRequest]:
        return self._call(session_id, lambda c: c.list_pending(session_id=session_id))

    def reply(self, request_id: str, reply: str, session_id: str) -> bool:
        return self._call(session_id, lambda c: c.reply(request_id, reply, session_id))

    def close(self) -> None:
        for client in self._clients.values():
            client.close()

    def _call(self, session_id: str, call):
        origin = self._resolver.resolve(session_id)
        client = self._clients.get(origin)
        if client is None:
            raise OpenCodeOriginError(
                f"opencode origin {origin} has no permission server configured"
            )
        try:
            return call(client)
        except (OpenCodeOriginError, OpenCodeNotFound):
            raise
        except OpenCodeError as exc:
            raise OpenCodeError(f"origin[{origin}]: {exc}") from exc
