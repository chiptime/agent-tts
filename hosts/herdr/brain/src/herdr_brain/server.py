"""HTTP surface of the brain: /ask, /approval/*, /tts, /audio/<file>, /health.

POST /ask runs the LLM tool loop, renders the answer to MP3 through the
herdr-tts CLI surface (contract v1) and returns an audio_url; playback
happens on the CLIENT, never on PC speakers. POST /tts is plain TTS for
the PWA's local echo. POST /speech/{id}/cancel aborts an in-flight
speech job (VS1.3) — verdict-shaped, idempotent, token-redacted. The
/approval/* endpoints resolve the action gates /ask opens: approve
replays the frozen send, reject cancels, resolve maps a voice utterance
through the lexicon, PATCH edits the text, and /approval/current
recovers a live gate after reload (PRD-action-approval-gate §5).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import glob
import hmac
import json
import logging
import math
import os
import queue as queue_module
import re
import subprocess
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Callable, List, Literal, Optional
from urllib.parse import parse_qs, unquote_plus, urlsplit

from fastapi import BackgroundTasks, Body, Depends, FastAPI, File, HTTPException, Path as PathParam, Query, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import __version__
from .approval import (
    CREATE_SESSION,
    DECISION_APPROVE,
    DECISION_REJECT,
    DECISION_REPROMPT,
    PROPOSED,
    SEND_TO_SESSION,
    ApprovalGate,
    ApprovalGateStore,
)
from .approval_lexicon import (
    OUTCOME_APPROVE,
    OUTCOME_REJECT,
    OUTCOME_REPLACE_INTENT,
    destructive_text_reason,
    resolve_utterance,
)
from . import access as access_module
from . import folder_store as folder_store_module
from . import launchers_added as launchers_added_module
from . import recipes as recipes_module
from . import session_launcher
from . import pins_store as pins_store_module
from . import uploads as uploads_module
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from . import subagents as subagents_module
from . import workspace
from . import worktree_service
from .audit import AuditLog
from .claude_commands import (
    MAX_COMMANDS as MAX_CLAUDE_COMMANDS,
    ClaudeCommandCache,
    cache_key as claude_command_cache_key,
    discover_commands as discover_claude_commands,
)
from .config import Settings
from .consult import ConsultService
from .crew.aggregate import remote_pane_id, split_pane_id
from .crew.census import ROLE_UNKNOWN, UNKNOWN_REASON, build_crew_census
from .crew.load_surface import (
    build_peer_load_payload,
    collect_load_census,
    parse_load_hours,
)
from .crew.client import CrewProtocolMismatch, CrewRemoteRefused, CrewUnreachable
from .crew_runtime import (
    ROLE_PEER,
    CrewEventInbox,
    CrewEventRelay,
    CrewGateway,
    create_crew_app,
    load_roster as load_crew_roster,
)
from .herdr import MAX_SEND_KEYS, SEND_KEY_ALLOWLIST, HerdrError
from .history import HistoryStore, default_history_path
from .history_view import HISTORY_DEFAULT_LIMIT, clamp_limit
from .llm import STOP_AGENT, BrainLLM, BrainLLMError, TurnCancelled
from .launch_receipts import LaunchReceiptStore
from .memory import DEFAULT_SESSION, MAX_MESSAGES, ConversationStore
from .mux import TmuxAdapter, ZellijAdapter, create_mux
from .operator_config import (
    LaunchRefusedError,
    OperatorConfig,
    UnknownRowError,
)
from .pairing import (
    ClaimRateLimiter,
    PairingStore,
    bearer_token,
    normalize_label as normalize_device_label,
    pair_limit_key,
    to_device_wire,
)
from .pair_request import (
    POLL_HEADER as PAIR_POLL_HEADER,
    PairRequestStore,
    front_door_claim as pair_front_door_claim,
    has_live_approver as pair_has_live_approver,
)
from .reader import ReaderCache, turn_id
from .sdk import register_sdk_surface
from .secrets_mask import mask_text, masking_enabled
from .send_tracking import TRACKED_OUTCOMES, SendTracker
from .send_receipts import SendReceiptStore
from .sent_log import ID_PATTERN, SentLog, SentLogError
from .support_report import build_support_report
from .spoken_lexicon import (
    DEFAULT_LOCALE,
    LOCALES as SPOKEN_LOCALES,
    approval_closer as locale_approval_closer,
    locale_provider_from,
    reprompt_line as locale_reprompt_line,
)
from .speech import (
    PHASE_CANCELLED,
    PHASE_COMPLETE,
    PHASE_FAILED,
    PHASE_RENDERING,
    DuplicateActiveJob,
    JobAlreadyTerminal,
    RegistryFull,
    SegmentedSpeechProducer,
    SentenceSpeechProducer,
    StreamingSentenceSpeechProducer,

    SpeechJob,
    SpeechRegistry,
    build_registry,
    choose_speech_path,
    is_terminal_phase,
    sweep_unconsumed,
    validate_speech_request_id,
)
# Module handle onto speech: the VS2.5 transport constants below are
# read at USE time so monkeypatching them in speech affects this server.
from . import speech as _speech
from .permissions import (
    DEFAULT_OPENCODE2_DB,
    OpenCodeError,
    OpenCodeNotFound,
    OpenCodeOriginError,
    OpenCodePermissions,
    ORIGIN_OPENCODE,
    ORIGIN_OPENCODE2,
    OriginPermissionRouter,
    REPLY_KEY_V2,
    REPLIES as PERMISSION_REPLIES,
    SessionOriginResolver,
)
from .stt import STATE_READY, STATE_UNAVAILABLE, UNAVAILABLE_HINT, LiveTranscriber, Transcriber
from .stt_engine import EngineTranscriber
from .tools import (
    RESUME_COMMANDS,
    RESUME_SESSION,
    SWITCH_MODEL,
    BrainTools,
    CrewTargetRefused,
)
from .tools import status_payload as _status_payload
from .transcripts import (
    DEFAULT_OPENCODE_DB,
    ClaudeTranscript,
    connector_for,
    recent_sessions,
    resume_target,
)
from .tts import (
    TTS_BACKEND_MISSING,
    TTS_BACKEND_OK,
    new_audio_path,
    render_html,
    render_mp3,
    render_mp3_cancellable,
    tts_backend_status,
)
from .loadmon import (
    AlertConfigError,
    LoadMonitor,
    alerts_path,
    read_alert_config,
    write_alert_rows,
)
from .operator_config import Issue
from .themes import BUILTIN_IDS, MAX_FILE_BYTES, ThemeStore, ThemeValidationError
from .tts_daemon import DAEMON_UP, DaemonWatcher, daemon_status
from .walky import (
    LIST_DEFAULT_LIMIT,
    MessageNotFound as MsgNotFound,
    StoreError as MsgStoreError,
    WalkyRefusal,
    WalkyService,
)
from .watcher import AgentWatcher, CycleCache
from .webpush import StoreError as PushStoreError, WebPushService
from .webpush.vapid import VapidError
from .hook_permissions import HookPermissionBroker, HookPermissionSocketServer

_TTSRenderer = Callable[[Settings, str, Path], Path]
_ReaderRenderer = Callable[[Settings, str, Path], "tuple[str, dict]"]
_LLMFactory = Callable[[Settings, BrainTools], BrainLLM]

_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9._-]+$")

logger = logging.getLogger("herdr_brain.server")
STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_SESSION_ID_CHARS = 128
# Serving cap for GET /call-history: the PWA boot repaint only needs the
# recent transcript, not the whole persisted call.
CALL_HISTORY_TURNS = 200
# How often the watcher cycle re-sweeps expired uploads (P132-14b).
UPLOADS_SWEEP_INTERVAL_S = 3600.0

# Deterministic approval closer (PRD-action-approval-gate §7): appended
# server-side to the spoken answer whenever a gate opens — the question
# wording never depends on the model. Product copy; keep verbatim. The
# Spanish value is the DEFAULT; the spoken-lexicon carries the same
# string plus the other locales' wording.
APPROVAL_CLOSER = "¿Se envía?"

# Spoken re-prompt after one ambiguous confirming utterance
# (PRD-action-approval-gate §4). Product copy; keep verbatim.
REPROMPT_LINE = "¿Sí o no?"

# Speech clip for the clarify restate (S14): long frozen texts stay
# speakable; the full text is on the card and in the transcript.
CLARIFY_TEXT_CLIP_CHARS = 160


def _clip_for_speech(text: str) -> str:
    text = " ".join((text or "").split())
    if len(text) <= CLARIFY_TEXT_CLIP_CHARS:
        return text
    return text[: CLARIFY_TEXT_CLIP_CHARS - 1] + "…"


# ntfy action buttons (F5 / HT-04) can only fire a plain HTTP request with a
# free-form body, so the action route accepts the decision in any of the
# shapes a phone can send. Only these two words are ever accepted.
_ACTION_DECISIONS = {"approve": DECISION_APPROVE, "reject": DECISION_REJECT}


def _decision_word(value: object) -> Optional[str]:
    if isinstance(value, str) and value.strip().lower() in _ACTION_DECISIONS:
        return value.strip().lower()
    return None


def parse_action_decision(raw: bytes, query_decision: Optional[str] = None) -> Optional[str]:
    """Extracts approve/reject from an ntfy action request, or ``None``.

    Accepted: ``?decision=``, a bare word body (``approve``), a JSON object
    (``{"decision": "approve"}``) or a JSON string, and a form body
    (``decision=approve``) regardless of the Content-Type the phone sent.
    """
    if query_decision is not None:
        return _decision_word(query_decision)
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    word = _decision_word(text)
    if word is not None:
        return word
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        return _decision_word(payload.get("decision"))
    if isinstance(payload, str):
        return _decision_word(payload)
    values = parse_qs(text).get("decision")
    return _decision_word(values[0]) if values else None


def bearer_or_query_token(request: Request) -> str:
    """The credential a request presents: ``Authorization: Bearer`` first,
    ``?token=`` as the fallback ntfy ``view``-less clients can use. Returns
    "" when none is presented."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        return value.strip()
    return request.query_params.get("token", "")


class AccessMiddleware:
    """Raw ASGI access gate (F1 security; see ``access.py``).

    Deliberately NOT BaseHTTPMiddleware: the pass-through ``__call__``
    leaves /events streaming and /ask's disconnect detection exactly as
    they are — a security wrapper must not change transport behavior.
    On success the resolved paired-device label lands in
    ``scope["state"]["device"]`` (surfaced to handlers as
    ``request.state.device``; the audit log, T3, consumes it). On
    refusal a plain 403 JSON body — the same ``{"detail": …}`` shape
    every other refusal in this app uses — with one text per gate.

    The ``device_token`` query parameter (S11.2) is extracted here and
    handed to the guard, which confines it to the two headerless GET
    transports (/events, /audio/{name}); everywhere else it is inert.
    """

    def __init__(self, app, cfg: Settings, pairing: PairingStore):
        self.app = app
        self.cfg = cfg
        self.pairing = pairing
        if cfg.identity_header:
            from .identity_gate import IdentityGate

            self.identity_gate = IdentityGate(cfg)
        else:
            self.identity_gate = None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        from urllib.parse import parse_qsl

        query = dict(parse_qsl(scope.get("query_string", b"").decode("latin-1")))
        method = scope.get("method", "GET")
        identity_label = None
        if self.identity_gate is not None:
            client = scope.get("client")
            peer = client[0] if client else None
            identity_result = await asyncio.to_thread(self.identity_gate.verify, headers, peer)
            if not identity_result.accepted:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                body = json.dumps({"detail": identity_result.refusal}, ensure_ascii=False).encode("utf-8")
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": body})
                return
            if identity_result.identity:
                identity_label = identity_result.identity
                scope.setdefault("state", {})["identity"] = identity_label
        label, refusal = access_module.guard(
            headers, method, scope["path"], self.cfg, self.pairing,
            query_token=query.get("device_token"),
        )
        if refusal is not None:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            # POST-11: a REVOKED token's 403 carries the purge
            # directive — body flag plus header — born here in the auth
            # flow, never from page content. Every other refusal keeps
            # its body byte-identical to doc 01 §5.
            purge = refusal in access_module.PURGE_REFUSALS
            payload = {"detail": refusal}
            if purge:
                payload["purge"] = True
            response_headers = [(b"content-type", b"application/json")]
            if purge:
                response_headers.append((b"x-herdr-purge", b"revoked"))
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            await send({
                "type": "http.response.start",
                "status": 403,
                "headers": response_headers,
            })
            await send({"type": "http.response.body", "body": body})
            return
        if label is not None:
            scope.setdefault("state", {})["device"] = label
        from .audit import request_identity

        token = request_identity.set(identity_label)
        try:
            await self.app(scope, receive, send)
        finally:
            request_identity.reset(token)


# The device token can ride a query parameter (S11.2), and uvicorn's
# access log echoes request lines WITH query strings — the one log we
# control that would otherwise persist the credential. Redaction walks
# the query string's actual key=value pairs, decoding each key exactly
# as parse_qsl does, so EVERY spelling the server accepts is caught:
# percent-encoded (device%5Ftoken), repeated keys, and the ntfy action
# route's ``token``. Spellings the server does NOT accept (e.g.
# double-encoded) cannot carry a live credential, and every other
# argument survives byte-identical.
_REDACTED_QUERY_VALUE = "⟨redactado⟩"
_SENSITIVE_QUERY_KEYS = frozenset({"device_token", "token"})


def _redact_query_pair(pair: str) -> str:
    """One ``key=value`` pair of a query string, its value replaced when
    the percent-decoded key is a credential the server accepts."""
    key, sep, _value = pair.partition("=")
    if sep and unquote_plus(key) in _SENSITIVE_QUERY_KEYS:
        return key + sep + _REDACTED_QUERY_VALUE
    return pair


def redact_query_tokens(text: str) -> str:
    """Replace the value of every credential-carrying query parameter in
    ``text`` — plain, percent-encoded or repeated — leaving the rest of
    the line untouched. Pure — the logging filter and the tests share
    it."""
    words = text.split(" ")
    changed = False
    for index, word in enumerate(words):
        base, mark, query = word.partition("?")
        if not mark or not query:
            continue
        pairs = [_redact_query_pair(pair) for pair in query.split("&")]
        redone = "&".join(pairs)
        if redone != query:
            words[index] = base + mark + redone
            changed = True
    return " ".join(words) if changed else text


class RedactQueryToken(logging.Filter):
    """uvicorn.access filter: no access line leaves the process carrying
    a device token. Mutates the record in place (msg collapsed, args
    cleared) so any later formatting is safe too."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact_query_tokens(message)
        if redacted != message:
            record.msg = redacted
            record.args = None
        return True


def approval_payload(gate: ApprovalGate, timeout_s: int, now: Optional[float] = None) -> dict:
    """Shapes the ``approval{}`` object of /ask (and approval endpoints).

    ``expires_in_s`` follows the lazy expiry model: remaining seconds from
    the gate's ``created_at`` plus the configured timeout, no timers. It
    counts down (ceil, clamped at 0) so the client can render its ring.
    Send gates carry the frozen prompt (``text``/``pane_id``); create
    gates carry the frozen panel spec (``title``/``task``/``cwd``) with
    the agent kind in ``agent`` — no pane exists yet.

    PN-06 S4, additive only: a gate whose exposed action text is
    destructive under the SAME server-side classifier the guard already
    uses (``approval_lexicon.destructive_text_reason``) also carries
    ``destructive_reason`` — the first matched rule's reason — so the
    PWA's card can say why. The key is ABSENT for a non-destructive
    gate: its payload is byte-identical to before.
    """
    elapsed = (time.time() if now is None else now) - gate.created_at
    payload = _approval_payload_shape(gate, timeout_s - elapsed)
    reason = destructive_text_reason(payload.get("text") or payload.get("task") or "")
    if reason is not None:
        payload["destructive_reason"] = reason
    return payload


def _approval_payload_shape(gate: ApprovalGate, remaining: float) -> dict:
    """The pre-PN-06 payload shape per gate tool (countdown included)."""
    if gate.tool == CREATE_SESSION:
        return {
            "gate_id": gate.gate_id,
            "tool": gate.tool,
            "agent": gate.action.agent_kind,
            "title": gate.action.title,
            "task": gate.action.task,
            "cwd": gate.action.cwd,
            "timeout_ms": gate.action.timeout_ms,
            "expires_in_s": max(0, math.ceil(remaining)),
        }
    if gate.tool == RESUME_SESSION:
        # The resume gate (parity-f7c S3) rides the CREATE card shape:
        # the harness in ``agent``, the frozen session id in ``task`` —
        # no pane exists yet, and the folder is re-derived at replay.
        return {
            "gate_id": gate.gate_id,
            "tool": gate.tool,
            "agent": gate.action.agent_kind,
            "title": gate.action.title or "",
            "task": gate.action.task,
            "cwd": gate.action.cwd,
            "timeout_ms": gate.action.timeout_ms,
            "expires_in_s": max(0, math.ceil(remaining)),
        }
    if gate.tool == STOP_AGENT:
        # The stop gate rides the SEND card shape (the approval flow's
        # second variant): a fixed Spanish marker instead of the frozen
        # prompt — there is no prompt, only the interrupt about to run.
        return {
            "gate_id": gate.gate_id,
            "tool": gate.tool,
            "pane_id": gate.action.pane_id,
            "agent": gate.action.agent,
            "text": "⏹ detener el turno en curso",
            "timeout_ms": gate.action.timeout_ms,
            "expires_in_s": max(0, math.ceil(remaining)),
        }
    if gate.tool == SWITCH_MODEL:
        # The switch gate (parity-f7d S3) rides the same SEND card
        # shape: a fixed Spanish marker naming the frozen model — the
        # replay reads the model from the gate's frozen task, so an
        # edited marker can never retarget the switch.
        return {
            "gate_id": gate.gate_id,
            "tool": gate.tool,
            "pane_id": gate.action.pane_id,
            "agent": gate.action.agent,
            "text": f"⚙ cambiar el modelo a {gate.action.task or '?'}",
            "timeout_ms": gate.action.timeout_ms,
            "expires_in_s": max(0, math.ceil(remaining)),
        }
    return {
        "gate_id": gate.gate_id,
        "tool": gate.tool,
        "pane_id": gate.action.pane_id,
        "agent": gate.action.agent,
        "text": gate.action.text,
        "timeout_ms": gate.action.timeout_ms,
        "expires_in_s": max(0, math.ceil(remaining)),
    }


def announcement_event_payload(announcement: dict) -> dict:
    """SSE ``data:`` payload of one announcement event (VS1.4, additive).

    The watcher's announcements now carry a brain-minted
    ``speech_request_id`` (``ann-<uuid4>``); this construction seam
    passes the dict through VERBATIM, so the field rides the wire when
    present and an announcement lacking it (a legacy or third-party hub
    publisher) serializes EXACTLY like the v1 payload — no key is ever
    injected, dropped, or renamed here.
    """
    return dict(announcement)

# The phone MUST be able to tell which build it runs: index.html is served
# with no-cache and every asset reference carries ?v=<git short hash>.
_NO_CACHE_HEADERS = {"Cache-Control": "no-cache"}
# Pinned CSP for the index response ONLY (design CSP audit): every JS file
# is same-origin, no inline <script>, no eval — but the inline <style>
# block and two style="…" attributes REQUIRE style-src 'unsafe-inline'.
# Do NOT tighten it away: the PWA breaks. Asset routes keep plain
# no-cache headers; the policy never leaks off the index.
READER_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' blob:; "
    "media-src 'self' blob:; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'"
)
_INDEX_HEADERS = {**_NO_CACHE_HEADERS, "Content-Security-Policy": READER_CSP}
_VERSIONED_REFS = (
    # consult.js loads BEFORE app.js (index.html script order): a stale
    # cached Consult module makes the new app.js call methods that do
    # not exist, so /ask aborts locally before any POST.
    ('src="/consult.js"', 'src="/consult.js?v={v}"'),
    ('src="/app.js"', 'src="/app.js?v={v}"'),
    ('src="/endpointing.js"', 'src="/endpointing.js?v={v}"'),
    ('src="/vad.js"', 'src="/vad.js?v={v}"'),
    ('src="/approval.js"', 'src="/approval.js?v={v}"'),
    ('src="/pairing.js"', 'src="/pairing.js?v={v}"'),
    ('src="/destructive.js"', 'src="/destructive.js?v={v}"'),
    ('src="/history.js"', 'src="/history.js?v={v}"'),
    ('src="/calls.js"', 'src="/calls.js?v={v}"'),
    ('src="/dialogs.js"', 'src="/dialogs.js?v={v}"'),
    ('src="/receipts.js"', 'src="/receipts.js?v={v}"'),
    ('src="/send-track.js"', 'src="/send-track.js?v={v}"'),
    ('src="/files.js"', 'src="/files.js?v={v}"'),
    ('src="/reader.js"', 'src="/reader.js?v={v}"'),
    ('src="/toast.js"', 'src="/toast.js?v={v}"'),
    ('src="/push.js"', 'src="/push.js?v={v}"'),
    ('src="/i18n.js"', 'src="/i18n.js?v={v}"'),
    ('src="/i18n/es.js"', 'src="/i18n/es.js?v={v}"'),
    ('src="/i18n/en.js"', 'src="/i18n/en.js?v={v}"'),
    ('src="/sparkline.js"', 'src="/sparkline.js?v={v}"'),
    ('src="/settings.js"', 'src="/settings.js?v={v}"'),
    ('src="/crew.js"', 'src="/crew.js?v={v}"'),
    ('src="/updates.js"', 'src="/updates.js?v={v}"'),
    ('src="/dock.js"', 'src="/dock.js?v={v}"'),
    # PN-21: the command palette loads BEFORE app.js (index.html script
    # order). Like dock.js it must carry the build stamp: a bare ref is
    # cached cache-first by sw.js under a stable URL (L55), so a page
    # still controlled by the previous worker would serve the OLD helper.
    ('src="/palette.js"', 'src="/palette.js?v={v}"'),
    # PN-22: the three app.js partitions load BEFORE app.js (index.html
    # script order: call-engine, cockpit, herd-sheet). app.js creates them
    # with injected deps at boot, so a stale cached module next to a NEW
    # app.js means a factory or api member that does not exist — the same
    # L55 mixed-shell failure consult.js and dock.js are stamped against.
    ('src="/call-engine.js"', 'src="/call-engine.js?v={v}"'),
    ('src="/cockpit.js"', 'src="/cockpit.js?v={v}"'),
    ('src="/pane-actions.js"', 'src="/pane-actions.js?v={v}"'),
    ('src="/herd-sheet.js"', 'src="/herd-sheet.js?v={v}"'),
    ('src="/mermaid.min.js"', 'src="/mermaid.min.js?v={v}"'),
    ('src="/mermaid-viewer.js"', 'src="/mermaid-viewer.js?v={v}"'),
    # herd-group.js loads BEFORE app.js (same reason as consult.js): the
    # renderer degrades to a flat list when the module is missing, so a
    # stale cached copy is not fatal — but the grouping must not silently
    # disappear behind a cached index.
    ('src="/herd-group.js"', 'src="/herd-group.js?v={v}"'),
    # P132-23 / P132-39 / P132-03: static modules versioned ahead of their
    # index.html wiring so Carril S stays disjoint from server.py while PN-42
    # stamps every <script src> automatically.
    ('src="/diff-model.js"', 'src="/diff-model.js?v={v}"'),
    ('src="/pathlinks.js"', 'src="/pathlinks.js?v={v}"'),
    ('src="/pins.js"', 'src="/pins.js?v={v}"'),
    ('src="/walky.js"', 'src="/walky.js?v={v}"'),
    ('src="/sent.js"', 'src="/sent.js?v={v}"'),
    ('src="/attachments.js"', 'src="/attachments.js?v={v}"'),
    ('src="/toolcards.js"', 'src="/toolcards.js?v={v}"'),
    ('src="/subagents.js"', 'src="/subagents.js?v={v}"'),
    ('src="/zoom.js"', 'src="/zoom.js?v={v}"'),
    ('src="/diff-comments.js"', 'src="/diff-comments.js?v={v}"'),
    ('src="/composer-expanded.js"', 'src="/composer-expanded.js?v={v}"'),
    ('src="/at-complete.js"', 'src="/at-complete.js?v={v}"'),
    ('src="/hold-queue.js"', 'src="/hold-queue.js?v={v}"'),
    ('src="/keys-queue.js"', 'src="/keys-queue.js?v={v}"'),
    ('src="/actions-palette.js"', 'src="/actions-palette.js?v={v}"'),
    ('src="/shortcuts.js"', 'src="/shortcuts.js?v={v}"'),
    # L55: every shell asset must carry the build stamp. A bare ref is
    # cached cache-first by sw.js under a stable URL, so a page still
    # controlled by the previous worker serves the OLD helper next to the
    # NEW app.js (the 2026-11-06 device mix: old stream-uplink.js without
    # LiveTranscriptTracker/buildDiag -> no on-screen interim text and the
    # diag fell back to a payload without `queued`). Stamped refs change
    # with the build, so even a stale worker misses its cache and fetches
    # the served bytes.
    ('src="/stream-uplink.js"', 'src="/stream-uplink.js?v={v}"'),
    ('src="/announce.js"', 'src="/announce.js?v={v}"'),
    ('src="/karaoke.js"', 'src="/karaoke.js?v={v}"'),
    ('src="/speech.js"', 'src="/speech.js?v={v}"'),
    ('src="/tts-engine.js"', 'src="/tts-engine.js?v={v}"'),
    ('src="/idle.js"', 'src="/idle.js?v={v}"'),

    ('href="/manifest.webmanifest"', 'href="/manifest.webmanifest?v={v}"'),
    ('href="/icon.svg"', 'href="/icon.svg?v={v}"'),
)
_VERSION_PLACEHOLDER = '<span id="app-version">dev</span>'
_HEADER_VERSION_PLACEHOLDER = '<span id="app-version-header">?</span>'


@lru_cache(maxsize=1)
def _static_shell_digest() -> Optional[str]:
    """First 8 hex chars of a content digest over every static shell file.

    The PWA's offline shell (sw.js) caches assets under their ``?v=<build>``
    URL, so the build stamp must reflect the SERVED bytes. With a dirty
    static tree the plain HEAD hash would keep the phone serving the
    previous shell from Cache Storage after every restart. Failures here
    degrade to no suffix — stamping must never break boot.
    """
    try:
        hasher = hashlib.sha256()
        for path in sorted(STATIC_DIR.rglob("*")):
            if path.is_file():
                hasher.update(path.relative_to(STATIC_DIR).as_posix().encode())
                hasher.update(path.read_bytes())
        return hasher.hexdigest()[:8]
    except Exception:  # noqa: BLE001 — a missing/unreadable static dir
        return None


@lru_cache(maxsize=1)
def resolve_version() -> str:
    """Git short hash of the running build, cached at startup ('dev' fallback).

    On a DIRTY static tree the stamp appends ``-s<digest>`` of the served
    static bytes, so every uncommitted shell edit becomes a new build and
    the phone's service worker fetches it instead of replaying the stale
    precache. A clean tree keeps the plain hash, byte-identical to
    deployed builds.
    """
    repo = Path(__file__).resolve().parents[2]
    base = "dev"
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=str(repo),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            base = proc.stdout.strip()
    except Exception:  # noqa: BLE001 — a missing git must never break the server
        return "dev"
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain", "--", str(STATIC_DIR)],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=str(repo),
        )
        if status.returncode == 0 and status.stdout.strip():
            digest = _static_shell_digest()
            if digest:
                return f"{base}-s{digest}"
    except Exception:  # noqa: BLE001 — no git metadata: plain hash serves
        pass
    return base


def render_index(version: str) -> str:
    """Static index.html with versioned asset refs and the visible version."""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for old, new in _VERSIONED_REFS:
        html = html.replace(old, new.format(v=version))
    html = html.replace(_VERSION_PLACEHOLDER, f'<span id="app-version">v{version}</span>')
    html = html.replace(_HEADER_VERSION_PLACEHOLDER, f'<span id="app-version-header">v{version}</span>')
    return html


class TextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8_000)
    session_id: Optional[str] = Field(default=None, max_length=MAX_SESSION_ID_CHARS)
    pane_id: Optional[str] = Field(default=None, max_length=MAX_SESSION_ID_CHARS)
    reset: bool = False
    conversation: bool = False
    # Voice-stack VS1.1: optional speech job admission. Absent fields =
    # legacy turn, byte-comparable with the pre-speech surface (extra
    # fields are ignored, so old and new clients interoperate).
    speech_request_id: Optional[str] = Field(default=None, max_length=64)
    speech_cancel_token: Optional[str] = None


class ResetRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=MAX_SESSION_ID_CHARS)


class CallEndRequest(BaseModel):
    call_id: Optional[str] = Field(default=None, max_length=MAX_SESSION_ID_CHARS)


class CallContextRequest(BaseModel):
    """FR-13 shared-selection update: the pane one client picked. A
    missing/blank value clears the shared selection (back to each
    client's focused-pane fallback).

    ``locale`` (S4) publishes the call's SPOKEN locale: ``es`` (the
    default) or ``en``. A value the lexicon does not know is IGNORED —
    the previous locale survives — and a non-string fails edge
    validation like every other field here."""

    pane_id: Optional[str] = Field(default=None, max_length=MAX_SESSION_ID_CHARS)
    locale: Optional[str] = Field(default=None, max_length=8)


class SpeechCancelRequest(BaseModel):
    """VS1.3 cancel body. Both fields are required and non-empty (422).

    The token travels here ONLY to reach the registry's constant-time
    digest check — it is never logged, echoed, or stored plain.
    """

    session_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    speech_cancel_token: str = Field(min_length=1)


class ResolveRequest(BaseModel):
    # Empty STT captures are allowed: the lexicon resolves them to
    # unknown, which feeds the reprompt budget (safe direction).
    utterance: str = Field(default="", max_length=8_000)
    # S14 spoken-approval binding: the speech job whose PLAYBACK explained
    # the gate (sent only when the client drained that audio). Absent or
    # unproven receipts never execute — the endpoint clarifies instead.
    speech_request_id: Optional[str] = Field(default=None, max_length=64)


#: Most ``[[alerts]]`` rows one PUT may carry. The metric set is tiny
#: (cpu/ram/disk/net) so this is a body cap, not a product limit.
MAX_LOAD_ALERT_ROWS = 100


async def load_alerts_rows(request: Request) -> list:
    """PUT /load/alerts body (P132-08b): ``{"rows": [...]}``.

    Validated by hand, not by a Pydantic model: FastAPI's default 422
    echoes the offending client value in ``input`` (and ``ctx``), which
    would put an unmasked secret on an outbound surface (C5). Every
    envelope refusal here is a fixed message that carries no client
    value. ``rows`` stays untyped: ``loadmon.validate_alerts`` is the one
    judge of a row, so its findings reach the client verbatim (masked by
    the route). An unknown top-level key is refused, never ignored."""
    refusal = HTTPException(
        status_code=422,
        detail={
            "message": (
                'cuerpo invalido: se espera {"rows": [...]} con a lo sumo '
                f"{MAX_LOAD_ALERT_ROWS} filas y ninguna otra clave"
            ),
            "issues": [],
        },
    )
    try:
        payload = await request.json()
    except ValueError:  # JSONDecodeError and UnicodeDecodeError
        raise refusal from None
    if (
        not isinstance(payload, dict)
        or set(payload) != {"rows"}
        or not isinstance(payload["rows"], list)
        or len(payload["rows"]) > MAX_LOAD_ALERT_ROWS
    ):
        raise refusal
    return payload["rows"]


class ApprovalPatchRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8_000)


class WorkspaceExistRequest(BaseModel):
    """POST /workspace/exist body (P132-22 S4): the ≤64 relative paths
    to verify under one pane's workspace root. More than
    ``MAX_EXIST_PATHS`` is refused with HTTP 400 by the route."""

    paths: List[str]


#: Longest pin text the route will even read (the store keeps 20,000 of
#: it, masked first). Anything above is a request-size refusal — the
#: masking pass must not run over an unbounded body.
MAX_PIN_REQUEST_CHARS = 200_000

#: A pin id the route accepts in its path: the store's minted ids are
#: url-safe base64, so nothing else can name a pin (and nothing but
#: that shape ever reaches the audit line).
PIN_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


# ── pins text guard (P132-46b) ───────────────────────────────────────────────
# An OVER-REDACTION scoped to pins by operator decision, run on the
# request text BEFORE the store masks and truncates it (mask-before-
# truncate and the 20,000-char cap are the store's and stay as they are).
# It does two things the shared masker (secrets_mask.py, not edited here)
# does not do for a pin:
#
# 1. An INCOMPLETE private-key fence is hidden from the fence to the end
#    of the text, prose included. The masker only masks a fence it can
#    close, so a BEGIN without a matching END would otherwise be stored
#    and answered raw. Complete blocks become the masker's own
#    ``[masked:private-key]``; the scan is linear (no lazy ``[\s\S]*?``
#    retried per BEGIN, which is what made repeated fences quadratic).
# 2. A delimiter-free run longer than ``PIN_RUN_MAX`` that names a secret
#    is replaced whole. The masker re-reads such a run once per key it
#    finds inside it (quadratic: 200k of ``password=`` took 16 s); with
#    runs capped at ``PIN_RUN_MAX`` the work per run is bounded, so it is
#    bounded in total. This bounds the SHAPES measured in
#    tests/test_pins_routes.py, not every possible input, and it claims
#    no completeness: it is not a secret detector.
#
# The run delimiters and the secret words mirror the masker's
# ``_VALUE_RE`` class and key names; tests fail if they drift apart.
#
# The operator's masking switch (``HERDR_BRAIN_SECRET_MASKING=off``) is
# honoured, with ONE floor: an INCOMPLETE private-key fence is hidden
# even with masking off (operator-authorised, fail-closed). Everything
# else follows the masker: with the switch off a complete block and a
# long run are left exactly as the 46a store keeps them (raw). The switch
# is read per call, like the masker's own.
#
# ``item_id`` and ``ts`` are NOT guarded: the 46a store keeps them as
# given (the reader's turn id and an ISO time) and only the pin ``text``
# is masked; the route does not validate their shape either.

#: Longest delimiter-free run kept when it names a secret.
PIN_RUN_MAX = 1024
PIN_PEM_PLACEHOLDER = "[masked:private-key]"
PIN_RUN_PLACEHOLDER = "[masked:long-token]"

#: A character of an unquoted value run: the masker's own ``_VALUE_RE``.
_PIN_RUN_CLASS = r"[^\s" + '"' + "'(){}" + r"\[\];,<>&|]"
#: Run start (previous char is a delimiter or the start) + more than
#: PIN_RUN_MAX run characters. Anchoring the start keeps the scan linear.
_PIN_LONG_RUN = re.compile(
    rf"(?<!{_PIN_RUN_CLASS}){_PIN_RUN_CLASS}{{{PIN_RUN_MAX + 1},}}"
)
#: Over-approximation of the key names the masker treats as secrets
#: (``_SECRET_KEY_SEGMENTS`` and ``_SECRET_KEY_COMPOUNDS``).
_PIN_SECRET_WORD = re.compile(
    r"pass(?:word|wd)|secret|token"
    r"|api[^A-Za-z0-9]*key|private[^A-Za-z0-9]*key|access[^A-Za-z0-9]*key",
    re.IGNORECASE,
)
#: Any private-key BEGIN fence, loosely (no closing dashes needed), and
#: the exact END fence the masker needs to close a block.
_PIN_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY")
_PIN_PEM_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")


def _scrub_pin_pem(text: str, hide_complete: bool) -> str:
    """Hides incomplete fences always; complete blocks only when
    ``hide_complete`` (masking on) — otherwise they stay as the masker
    leaves them."""
    if "-----BEGIN " not in text:
        return text
    out: List[str] = []
    pos = 0
    while True:
        begin = _PIN_PEM_BEGIN.search(text, pos)
        if begin is None:
            out.append(text[pos:])
            break
        out.append(text[pos:begin.start()])
        end = _PIN_PEM_END.search(text, begin.end())
        if end is None:
            out.append(PIN_PEM_PLACEHOLDER)  # incomplete: hidden to the end
            break
        out.append(PIN_PEM_PLACEHOLDER if hide_complete else text[begin.start():end.end()])
        pos = end.end()
    return "".join(out)


def _redact_pin_long_runs(text: str) -> str:
    return _PIN_LONG_RUN.sub(
        lambda m: PIN_RUN_PLACEHOLDER if _PIN_SECRET_WORD.search(m.group()) else m.group(),
        text,
    )


def scrub_pin_text(text: str) -> str:
    """The pins guard. Masking on: private-key fences (complete and
    incomplete), then long secret-bearing runs. Masking off: only the
    incomplete-fence floor. Pure, linear, idempotent per mode."""
    enabled = masking_enabled()
    text = _scrub_pin_pem(text, hide_complete=enabled)
    return _redact_pin_long_runs(text) if enabled else text


class PinCreateRequest(BaseModel):
    """POST /pane/{pane_id}/pins body (P132-46b): a COPY of one block of
    the conversation. ``item_id`` is the reader's stable turn id; the
    text is masked and truncated by the store, not here."""

    item_id: str = Field(min_length=1, max_length=256)
    kind: str
    text: str = Field(max_length=MAX_PIN_REQUEST_CHARS)
    ts: Optional[str] = Field(default=None, max_length=64)

    @field_validator("kind")
    @classmethod
    def _known_kind(cls, value: str) -> str:
        if value not in pins_store_module.VALID_PIN_KINDS:
            raise ValueError("not a pin kind")
        return value


class PaneReplyRequest(BaseModel):
    """User-typed reply to one exact pane (POST /pane/reply).

    ``steer`` (S12) asks to inject the text into a RUNNING turn; the
    server refuses it for harnesses outside the steer table (a 422, no
    byte written). Default false: the plain reply stays the only
    default path.
    """

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    text: str = Field(min_length=1, max_length=8_000)
    steer: bool = False

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


#: The ONE refusal every non-steerable surface answers — a local pane
#: outside the steer table, a pre-S12 tool double, and now a remote crew
#: owner that cannot honor the flag either (parity wave 2, S1): the
#: operator hears the same words no matter where the pane lives.
STEER_REFUSAL_DETAIL = (
    "Ese agente no admite inyectar mensajes en un turno "
    "en curso; envía la respuesta normal y espera a que "
    "termine."
)

#: The closed outcome set a remote draft follow-up may resolve a receipt
#: with — any other peer answer resolves nothing (the receipt is never
#: corrupted by a peer this lead cannot reason about).
CREW_FOLLOWUP_OUTCOMES = {
    "submit": ("sent", "typed_not_submitted", "unknown"),
    "discard": ("discarded", "typed_not_submitted", "unknown"),
}


class PaneStopRequest(BaseModel):
    """POST /pane/stop body: the exact pane whose turn to interrupt."""

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)


class PaneKeysRequest(BaseModel):
    """User-tapped keys to one exact pane (POST /pane/keys).

    ``keys`` is a CLOSED set: a blocked agent's dialog is answered by
    navigating and confirming, never by free text, so any key outside the
    client's allowlist — or an empty or oversized sequence — is a 422 before
    any CLI work happens.
    """

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    keys: list[str] = Field(min_length=1, max_length=MAX_SEND_KEYS)

    @field_validator("keys")
    @classmethod
    def _keys_allowed(cls, value: list[str]) -> list[str]:
        unsupported = sorted({key for key in value if key not in SEND_KEY_ALLOWLIST})
        if unsupported:
            raise ValueError(
                f"unsupported key(s): {', '.join(unsupported)} "
                f"(allowed: {', '.join(SEND_KEY_ALLOWLIST)})"
            )
        return value


class PermissionReplyRequest(BaseModel):
    """Answer to one opencode approval dialog, for one exact pane.

    ``reply`` is the exact contract value; an invented word is a 422 at
    the edge and never reaches opencode as a guess. ``pane_id`` is required
    because opencode's reply route is session-scoped: the answer must name
    the session it belongs to, and the pane is how the brain knows it.
    """

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    request_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    reply: Literal["once", "always", "reject"]


class HookPermissionAnswerRequest(BaseModel):
    """Answer to one held Claude hook permission (parity-f7e S3).

    ``decision`` is the closed enum the socket protocol speaks; an
    invented word is a 422 at the edge and never decides anything.
    """

    decision: Literal["allow", "deny"]


class PaneDialogAnswerRequest(BaseModel):
    """One tapped option of a RECOGNIZED dialog (POST /pane/dialog/answer).

    ``fingerprint`` is the dialog identity the /view render carried:
    the server re-reads the pane and refuses (409) when the screen
    moved under the tap, so a stale render can never fire keys.
    ``option`` is the tapped option's index in that render; ``choices``
    (S1) is the multi-select form — the indices of the boxes that must
    end up checked, submitted through one explicit send; ``text`` (S3)
    rides WITH ``option`` and answers that row's free-text field — the
    server then types it through the verified recipe. ``model_name``
    (+ ``provider_name``) answers an opencode model picker by NAME —
    the PWA's full catalog lists models the picker never painted —
    through the same search-first flow, Enter only when the first
    filtered row on the real screen is that model. Exactly one answer
    form travels per request: ``option``, ``choices``, ``option`` +
    ``text``, or ``model_name`` (+ ``provider_name``).
    """

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    fingerprint: str = Field(min_length=1, max_length=64)
    option: Optional[int] = Field(default=None, ge=0, le=99)
    choices: Optional[list[int]] = Field(default=None, min_length=1, max_length=8)
    text: Optional[str] = Field(default=None, min_length=1, max_length=8_000)
    model_name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    provider_name: Optional[str] = Field(default=None, min_length=1, max_length=200)

    @field_validator("text", "model_name", "provider_name")
    @classmethod
    def _text_not_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("text must not be blank")
        return value

    @model_validator(mode="after")
    def _exactly_one_answer(self) -> "PaneDialogAnswerRequest":
        if self.model_name is not None:
            if (
                self.option is not None
                or self.choices is not None
                or self.text is not None
            ):
                raise ValueError(
                    "model_name answers a model picker by name: never "
                    "together with option, choices or text"
                )
            return self
        if self.provider_name is not None:
            raise ValueError("provider_name rides only with model_name")
        if self.text is not None:
            if self.choices is not None or self.option is None:
                raise ValueError(
                    "text answers one option: provide option with text, "
                    "never choices"
                )
        elif (self.option is None) == (self.choices is None):
            raise ValueError("provide exactly one of option or choices")
        if self.choices is not None and len(set(self.choices)) != len(self.choices):
            raise ValueError("choices must not repeat an option")
        return self


class PairRequest(BaseModel):
    """POST /pair body: the one-time code read off the operator's
    terminal plus this device's label (the revoke handle)."""

    code: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=64)


class DeviceRevokeRequest(BaseModel):
    """POST /devices/revoke body: the paired device's label."""

    label: str = Field(min_length=1, max_length=64)


class PushKeysRequest(BaseModel):
    """The browser PushSubscription's encryption keys."""

    p256dh: str = Field(min_length=1, max_length=256)
    auth: str = Field(min_length=1, max_length=256)


class PushSubscribeRequest(BaseModel):
    """POST /push/subscribe body: one browser PushSubscription.

    The service re-validates and owns persistence; the edge model only
    pins the shape (a 422 before any store write on a bad payload).
    ``replaces`` names the endpoint a re-subscribing browser retired.
    """

    endpoint: str = Field(min_length=1, max_length=2048)
    keys: PushKeysRequest
    user_agent: Optional[str] = Field(default=None, max_length=160)
    replaces: Optional[str] = Field(default=None, max_length=2048)


class PushUnsubscribeRequest(BaseModel):
    """POST /push/unsubscribe body: the endpoint being dropped."""

    endpoint: str = Field(min_length=1, max_length=2048)


# -- P132-62a: the secret-free projection of the push subscriptions ---------
#
# ``GET /push/subscriptions`` lists what ``SubscriptionStore.list()``
# holds through an ALLOWLIST, never ``asdict(record)``: the endpoint's
# path and token, both delivery keys and the device bearer stay home.
# The id is a one-way fingerprint (a stable per-row key with zero
# endpoint bytes); ``endpoint_host`` is the parsed hostname only — no
# userinfo, port, path or query.

#: Hex digits of the endpoint's SHA-256 fingerprint kept as the row id.
_SUBSCRIPTION_ID_HEX = 16


def _subscription_status(failures: int, last_success: float) -> str:
    """The delivery state the store's own counters prove.

    The store keeps no last HTTP status: it counts consecutive non-gone
    failures and stamps the last success (``record_result``). ``ok`` =
    delivered, no failure since; ``failing`` = the last send(s) failed
    (the endpoint is still registered — a 404/410 prunes it instead);
    ``unconfirmed`` = subscribed, never delivered to.
    """
    if failures > 0:
        return "failing"
    if last_success > 0:
        return "ok"
    return "unconfirmed"


def _endpoint_host(endpoint: str) -> str:
    """The endpoint's hostname only; ``""`` when it will not parse."""
    try:
        return urlsplit(endpoint).hostname or ""
    except ValueError:  # a malformed IPv6 literal, an unmatched "["
        return ""


def project_subscription(record) -> dict:
    """One ``Subscription`` as the safe row — the allowlist IS the contract."""
    endpoint = str(record.endpoint or "")
    failures = int(record.failures or 0)
    last_success = float(record.last_success or 0.0)
    return {
        "id": hashlib.sha256(
            endpoint.encode("utf-8", "surrogatepass")
        ).hexdigest()[:_SUBSCRIPTION_ID_HEX],
        "endpoint_host": _endpoint_host(endpoint),
        "device": str(record.device or ""),
        "created_at": float(record.created_at or 0.0),
        "last_status": _subscription_status(failures, last_success),
        "last_at": last_success,
        "failures": failures,
    }


def _push_subscription_rows(push: WebPushService) -> List:
    """The store rows behind the push facade, oldest first.

    ``SubscriptionStore.list()`` is the one reader of the subscriptions
    file; the facade only publishes endpoints (``subscriptions()``), so
    the read reaches the store it owns. In-memory: the file is parsed
    once at construction, so this performs no disk I/O (the route still
    offloads it — C8 — should that ever change). Raises ``StoreError``
    on a corrupt store, like every other listing.
    """
    return push._store.list()


class MsgSendRequest(BaseModel):
    """POST /msg/send body: one operator message to one pane.

    ``address`` is the walky address ``<pane>#<session-token>`` — the
    token pins WHICH conversation the operator meant, so a replaced
    agent never receives a message meant for its predecessor.
    """

    address: str = Field(min_length=3, max_length=MAX_SESSION_ID_CHARS * 2 + 1)
    body: str = Field(min_length=1, max_length=8_000)

    @field_validator("body")
    @classmethod
    def _body_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("body must not be blank")
        return value


class MsgCancelRequest(BaseModel):
    """POST /msg/cancel body: the operator's own in-flight message.

    ``id`` names the message record; ownership is decided by the
    service against the calling device's ``operator:<device>`` sender
    identity — never by what the body claims.
    """

    id: str = Field(min_length=1, max_length=64)


class MsgDropRequest(BaseModel):
    """POST /msg/drop body: release a held message into the pane inbox.

    ``pane_id`` must match the message's target — a mismatched pair is
    a refusal, not a redirect, so a stale sheet can never drop a
    message it was not looking at.
    """

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    id: str = Field(min_length=1, max_length=64)


class OperatorLaunchRequest(BaseModel):
    """Launcher execution request (S3): the client NAMES a row.

    ``id`` is the operator-authored row id; ``confirm`` is the second
    tap a ``no_prompts`` row demands. A command line can never arrive
    here — the body has no field for one."""

    id: str = Field(min_length=1, max_length=128)
    confirm: bool = False


class OperatorPresetRequest(BaseModel):
    """Key-preset request (S3): the keys are resolved SERVER-side from
    the operator's ``keys.toml`` against the pane's agent family —
    never supplied by the client."""

    pane_id: str = Field(min_length=1, max_length=MAX_SESSION_ID_CHARS)
    id: str = Field(min_length=1, max_length=128)


class SessionNewRequest(BaseModel):
    """PWA session launch (parity-f7c S1, doc 03 §2): the client names a
    harness from the server's CLOSED list and a cwd inside the
    operator's roots; everything else is derived server-side. No
    command line, no agent argv — the launch itself is
    ``BrainTools.create_session``, byte-identical to the voice path.
    ``request_id`` (S2, doc 03 §4) is the client-minted idempotency
    key: present, a repeat replays the first successful response.
    ``workspace_id`` (S1b) optionally targets the tab INSIDE a listed
    herdr workspace — the cwd-inside-roots gate stays the launch
    authority; the workspace only says WHERE the tab lands."""

    harness: str = Field(min_length=1, max_length=64)
    cwd: str = Field(min_length=1, max_length=1024)
    title: Optional[str] = Field(default=None, max_length=200)
    task: Optional[str] = Field(default=None, max_length=8_000)
    request_id: Optional[str] = Field(default=None, max_length=128)
    workspace_id: Optional[str] = Field(default=None, max_length=128)


class SessionResumeRequest(BaseModel):
    """PWA session resume (parity-f7c S3, doc 03 §3): the client names a
    harness whose resume form is VERIFIED (``RESUME_COMMANDS``) and one
    of its own session ids. The folder is NEVER client input — it is
    read from the transcript store and must fall inside the operator's
    roots, or the resume is refused rather than guessed.
    ``request_id`` is the same S2 idempotency key as /session/new;
    ``workspace_id`` (S1b) optionally targets the tab inside a listed
    herdr workspace."""

    harness: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=256)
    request_id: Optional[str] = Field(default=None, max_length=128)
    workspace_id: Optional[str] = Field(default=None, max_length=128)


class WorkspaceFocusRequest(BaseModel):
    """PWA space switch (f7f S4, audit 03 §5): the client names ONE
    herdr workspace — nothing else. The id must be one the live
    listing named (the launch-gate discipline of /session/new: a
    workspace the server cannot vouch for targets nothing), and the
    focus itself rides the SAME degraded mux seam list_workspaces
    uses, so a multiplexer with no herdr child answers an honest
    refusal instead of an error."""

    workspace_id: str = Field(min_length=1, max_length=128)


#: Live-pane cwds the "New" sheet's folder picker offers, at most.
SESSION_ROOTS_RECENTS_CAP = 8

#: Conversations /sessions/recent serves per harness, at most (S3).
SESSIONS_RECENT_CAP = 10

#: Masked title budget for a /sessions/recent row (mask BEFORE clip).
SESSIONS_TITLE_CHARS = 80


def _resolved_within_roots(cwd: str, roots) -> Optional[str]:
    """The resolved cwd when it is a real directory inside (or equal to)
    one configured root; None otherwise.

    ``Path.resolve()`` collapses ``..`` and symlinks BEFORE the
    containment comparison, so neither spelling can escape; a path that
    does not exist on disk is not "a directory inside a root" and is
    refused with the same word."""
    try:
        resolved = Path(cwd).expanduser().resolve()
    except OSError:
        return None
    if not resolved.is_dir():
        return None
    for root in roots:
        root_path = Path(root.path)
        if resolved == root_path or root_path in resolved.parents:
            return str(resolved)
    return None


def _recent_cwds(herd_entries, roots, cap: int = SESSION_ROOTS_RECENTS_CAP) -> list:
    """Deduplicated live-pane cwds INSIDE a configured root, newest first.

    "Newest" is the pane's smallest ``last_turn_age_s`` (a cwd several
    panes share keeps its freshest age); an unknown age sorts last,
    stable against the herd's listing order."""
    root_paths = [Path(root.path) for root in roots]
    newest: dict = {}
    for entry in herd_entries or []:
        cwd = str((entry or {}).get("cwd") or "").strip()
        if not cwd:
            continue
        try:
            resolved = Path(cwd).resolve()
        except OSError:
            continue
        if not any(
            resolved == root_path or root_path in resolved.parents
            for root_path in root_paths
        ):
            continue
        age = (entry or {}).get("last_turn_age_s")
        if not isinstance(age, (int, float)):
            age = None
        key = str(resolved)
        known = newest.get(key)
        if key not in newest or (age is not None and (known is None or age < known)):
            newest[key] = age
    ordered = sorted(
        newest.items(),
        key=lambda item: (item[1] is None, item[1] if item[1] is not None else 0.0),
    )
    return [{"cwd": path} for path, _ in ordered[:cap]]


def _space_cwd(candidates: list) -> Optional[str]:
    """The resolved cwd of a workspace's best live pane, or None.

    Ranking (S1b): the focused pane first, then the freshest
    ``last_turn_age_s`` (an unknown age sorts last), stable against the
    herd's listing order. The cwd is resolved like :func:`_recent_cwds`
    resolves one; an unresolvable path yields None — never a guess.
    """
    if not candidates:
        return None

    def rank(entry: dict) -> tuple:
        age = (entry or {}).get("last_turn_age_s")
        if not isinstance(age, (int, float)):
            age = None
        return (
            0 if (entry or {}).get("focused") else 1,
            age is None,
            age if age is not None else 0.0,
        )

    best = min(candidates, key=rank)
    cwd = str((best or {}).get("cwd") or "").strip()
    if not cwd:
        return None
    try:
        return str(Path(cwd).resolve())
    except OSError:
        return None


def _pane_cwd(panes) -> Optional[str]:
    """The resolved cwd of a workspace's panes, or None (T5b).

    Source is ``herdr pane list``, where EVERY pane carries a cwd —
    agent or not. Ranking: the focused pane first, else the FIRST
    pane with a usable cwd in the CLI's own listing order (a stable
    sort keeps that order within each rank). An unresolvable or empty
    cwd is skipped, never guessed."""
    ranked = sorted(panes or [], key=lambda pane: not getattr(pane, "focused", False))
    for pane in ranked:
        cwd = str(getattr(pane, "cwd", "") or "").strip()
        if not cwd:
            continue
        try:
            return str(Path(cwd).resolve())
        except OSError:
            continue
    return None


def _listed_panes(tools) -> Optional[list]:
    """Every live pane through ONE ``herdr pane list`` call, or None.

    The pane surface lives on the herdr client; the mux adapter has no
    delegation for it yet, so this reaches the client behind
    ``tools._herdr`` (``_client`` when the adapter wraps one — an
    injected client double IS the client). None — a non-herdr mux
    without the surface, or a :class:`HerdrError` — falls the cwd
    derivation back to the T5 agent-pane path; a read never 500s.
    """
    mux = getattr(tools, "_herdr", None)
    client = getattr(mux, "_client", mux)
    getter = getattr(client, "list_panes", None)
    if getter is None:
        return None
    try:
        return list(getter())
    except HerdrError:
        return None


def _workspace_spaces(workspaces, panes, herd_entries, roots) -> list:
    """EVERY workspace as a picker space (parity-f7c S1b, L11).

    T5b: each space's folder is derived from ``herdr pane list`` —
    every pane carries a cwd, so a workspace with NO running agent
    still resolves its folder (the pane id's workspace prefix, e.g.
    ``w11:p2`` ↔ workspace ``w11``). When the pane listing is
    unavailable (``panes is None``) the T5 agent-pane ranking derives
    it instead. A workspace with no live pane at all is still listed —
    with ``cwd: null`` and ``inside_roots: false`` (the flag is only
    meaningful when the cwd is known); so is a workspace whose pane
    sits outside the roots: hiding spaces is never this listing's
    job, pickability is the PWA's. Order: the listing's own (sorted
    by workspace number).
    """
    root_paths = [Path(root.path) for root in roots]
    herd_by_workspace: dict = {}
    for entry in herd_entries or []:
        pane_id = str((entry or {}).get("pane_id") or "")
        cwd = str((entry or {}).get("cwd") or "").strip()
        if not pane_id or ":" not in pane_id or not cwd:
            continue
        herd_by_workspace.setdefault(pane_id.split(":", 1)[0], []).append(entry)
    panes_by_workspace: dict = {}
    for pane in panes or []:
        pane_id = str(getattr(pane, "pane_id", "") or "")
        if not pane_id or ":" not in pane_id:
            continue
        panes_by_workspace.setdefault(pane_id.split(":", 1)[0], []).append(pane)
    spaces = []
    for workspace in workspaces or []:
        if panes is None:
            cwd = _space_cwd(herd_by_workspace.get(workspace.workspace_id, []))
        else:
            cwd = _pane_cwd(panes_by_workspace.get(workspace.workspace_id, []))
        inside = bool(
            cwd
            and any(Path(cwd) == root_path or root_path in Path(cwd).parents
                    for root_path in root_paths)
        )
        spaces.append({
            "workspace_id": workspace.workspace_id,
            "label": workspace.label,
            "cwd": cwd,
            "inside_roots": inside,
            "focused": workspace.focused,
        })
    return spaces


def _mux_summary(tools) -> dict:
    """Which multiplexer serves this brain: ``{name, children}`` (f7f S4).

    Additive payload field for the sheet's Espacios section — derived
    structurally from the adapter the tools hold, never from a second
    config read: a composite names its children in config order, the
    herdr adapter (and any client double behind it — the
    :func:`_listed_panes` precedent) is herdr, the alternates identify
    by class. Unknown doubles degrade to the herdr default so an
    injected test seam never fabricates a composite.
    """
    mux = getattr(tools, "_herdr", None)
    names = getattr(mux, "names", None)  # CompositeMux publishes config order
    if names is not None:
        return {"name": "composite", "children": list(names)}
    if hasattr(mux, "list_workspaces"):
        return {"name": "herdr", "children": ["herdr"]}
    if isinstance(mux, TmuxAdapter):
        return {"name": "tmux", "children": ["tmux"]}
    if isinstance(mux, ZellijAdapter):
        return {"name": "zellij", "children": ["zellij"]}
    return {"name": "herdr", "children": ["herdr"]}


def _mux_state_snapshot(tools) -> Optional[dict]:
    """The mux's own facts for /state (PN-11a S1), or None.

    Runs OFF the request path: the watcher cycle builds it once per
    cycle into a :class:`~herdr_brain.watcher.CycleCache` and /state
    answers from that cache — a request never waits on a multiplexer
    binary. The facts are the adapter's own: the mux name, one
    reachability entry per child (per-child probes on a composite, the
    adapter's own probe otherwise), the declared capability cells and
    facts, and the aggregate probe verdict with its detail. A tools
    double without a mux, or an adapter that does not implement the
    port's probe/capabilities pair, builds NOTHING — /state then simply
    carries no mux key (absence IS the null, never a fabricated state).
    """
    mux = getattr(tools, "_herdr", None)
    if mux is None:
        return None
    names = getattr(mux, "names", None)  # CompositeMux publishes config order
    caps_get = getattr(mux, "capabilities", None)
    probe_get = getattr(mux, "probe", None)
    if caps_get is None or probe_get is None:
        return None
    summary = _mux_summary(tools)
    if names is not None:
        outcomes = mux.child_probes()
        children = [
            {"name": name, "reachable": bool(outcomes[name].reachable)}
            for name in names
        ]
        reachable = any(outcome.reachable for outcome in outcomes.values())
        detail = "; ".join(
            f"{name}: {'yes' if outcomes[name].reachable else 'no'} "
            f"({outcomes[name].detail})"
            for name in names
        )
    else:
        outcome = probe_get()
        children = [
            {"name": summary["children"][0], "reachable": bool(outcome.reachable)}
        ]
        reachable = bool(outcome.reachable)
        detail = outcome.detail
    caps = caps_get()
    return {
        "name": summary["name"],
        "children": children,
        "reachable": reachable,
        "detail": detail,
        "capabilities": {
            "supported": sorted(caps.supported),
            "facts": dict(caps.facts),
        },
    }


def _known_workspace(tools, workspace_id: str) -> bool:
    """Whether the workspace id is one the live listing named.

    The listing itself degrades (:meth:`BrainTools.list_workspaces`
    never raises); this guard only fail-closes the launch — a workspace
    the server cannot vouch for targets nothing."""
    try:
        return any(
            workspace.workspace_id == workspace_id
            for workspace in (tools.list_workspaces() or [])
        )
    except Exception:  # noqa: BLE001 — a read never 500s the launch gate
        return False


def _opencode_http_error(exc: OpenCodeError) -> HTTPException:
    """Maps an opencode permission failure onto the phone's HTTP surface.

    A request that is already gone is a 404 (the tap came too late); origin
    evidence that cannot name exactly one runtime is a 422 — nothing was
    sent (oc2p M4a S4), so the tap went nowhere and the phone must know;
    every other failure — transport, status, payload shape — is a 502, so
    the PWA never reports success it did not get.
    """
    if isinstance(exc, OpenCodeNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, OpenCodeOriginError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))

def default_llm_factory(settings: Settings, tools: BrainTools) -> BrainLLM:
    return BrainLLM(settings, tools)


def _admit_speech_job(
    body: TextRequest, registry: SpeechRegistry
) -> tuple[Optional[SpeechJob], Optional[str]]:
    """Validates and registers the /ask speech job, BEFORE the LLM runs.

    Returns ``(job, degraded_reason)``: ``(None, None)`` on legacy turns
    (no id — zero registry interaction), ``(job, None)`` when admitted,
    ``(None, "registry-full")`` when the ACTIVE bound is hit — that turn
    must run text-only degraded, never an uncancellable legacy render.
    HTTP failures raise here so ask() side effects never start for a
    malformed or duplicate request.
    """
    if body.speech_request_id is None:
        return None, None
    if not validate_speech_request_id(body.speech_request_id):
        raise HTTPException(
            status_code=422,
            detail="speech_request_id must match [A-Za-z0-9._-]{8,64}",
        )
    if not body.speech_cancel_token:
        raise HTTPException(
            status_code=422,
            detail="speech_cancel_token is required when speech_request_id is set",
        )
    try:
        job = registry.register(
            body.speech_request_id, body.speech_cancel_token, body.session_id
        )
    except DuplicateActiveJob as exc:
        raise HTTPException(
            status_code=409, detail="an active speech job already holds this id"
        ) from exc
    except RegistryFull:
        return None, "registry-full"
    return job, None


# Broken-terminal set for GET /speech/{id}/next (VS2.5): a job that
# ended cancelled/degraded/failed/expired NEVER serves another segment,
# no matter what its buffer still holds. Complete is terminal but NOT
# broken — the consumer keeps draining what was already staged.
def _next_terminal_broken(phase: str) -> bool:
    return is_terminal_phase(phase) and phase != PHASE_COMPLETE


# Client-disconnect watch for POST /ask (FR-06): how often the event
# loop polls Starlette's is_disconnected() while the turn runs in the
# executor, and how long an abandoned turn gets to observe the abort
# before the (unreadable) response is given up on. The worker keeps
# running either way — it stops at its own next cooperative check.
ASK_DISCONNECT_POLL_S = 0.25
ASK_CANCEL_GRACE_S = 1.0

# W3-P1: bounded wait for the streamed first segment so the /ask
# response can still carry its audio_url when synthesis keeps pace with
# generation; a slow render never wedges the response — /next (VS2.5)
# serves the segment whenever it lands. Read at use time
# (monkeypatch-friendly in tests).
FIRST_SEGMENT_WAIT_S = 2.0


def _mark_phase_quietly(
    registry: SpeechRegistry, job_id: str, phase: str
) -> Optional[SpeechJob]:
    """Registry mark that tolerates a concurrent terminal landing.

    The disconnect path may cancel the job while the abandoned turn is
    still shaping its response; whoever lands second must not turn a
    honest cancelled/complete job into a 500. The registry's
    terminal-once invariant is untouched — this only swallows the
    loser's JobAlreadyTerminal.
    """
    try:
        return registry.mark(job_id, phase)
    except JobAlreadyTerminal:
        return None


def _log_abandoned_turn(future: "asyncio.Future") -> None:
    """Retrieves (and logs) an abandoned turn's outcome so a late worker
    exception never surfaces as an unretrieved-exception warning."""
    if future.cancelled():
        return
    exc = future.exception()
    if exc is not None:
        logger.warning("abandoned ask turn ended with %r", exc)


# Validates+applies one /next ack against the job's watermark without
# an interleaved concurrent poll regressing it (validate and advance in
# one critical section; never held during a long-poll hold).
_SPEECH_NEXT_ACK_LOCK = threading.Lock()


class CallContextStore:
    """The ONE call's shared context seam (FR-13).

    Desktop and mobile are two interfaces to the same call: the call
    identity is the default session — the namespace the global call
    history, the boot ring seed and id-less clients already share — and
    this store adds only what the baseline lacked, the SELECTED pane
    published by whichever client picked it last (last writer wins; the
    monotonic ``revision`` lets a client tell a fresh snapshot from one
    it already saw). In-memory by design: a restart simply returns to no
    shared selection and every client falls back to its own last choice,
    exactly like the per-device baseline. It holds NO conversation
    content and NO approval authority — gates stay in the per-session
    ApprovalGateStore keyed by the shared call id.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pane_id: Optional[str] = None
        self._revision = 0
        # Spoken locale (S4): the one spoken language of THIS call,
        # published like the pane selection (last writer wins). The
        # default is the product default — Spanish — and stays until a
        # client publishes a known locale.
        self._locale: str = DEFAULT_LOCALE

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "call_id": DEFAULT_SESSION,
                "pane_id": self._pane_id,
                "revision": self._revision,
                "locale": self._locale,
            }

    def locale(self) -> str:
        """The call's spoken locale (read by the watcher and the gate
        closers)."""
        with self._lock:
            return self._locale

    def select(
        self, pane_id: Optional[str], locale: Optional[str] = None
    ) -> dict:
        """Publishes (or, with None, clears) the shared pane selection.

        ``locale`` changes the spoken locale ONLY when it names a
        locale the lexicon knows; anything else leaves it untouched
        (the "else ignored" contract — a typo never resets the call to
        a language nobody chose)."""
        with self._lock:
            self._pane_id = pane_id
            if locale in SPOKEN_LOCALES:
                self._locale = locale
            self._revision += 1
            return {
                "call_id": DEFAULT_SESSION,
                "pane_id": self._pane_id,
                "revision": self._revision,
                "locale": self._locale,
            }


class HerdNotifier:
    """The watcher hook's fan-out (S5/S13): one poll beat, two services.

    Rides the watcher's existing cycle — the brain never grows a second
    timer. Each half is isolated: a push failure must not stop brain
    message delivery (the watcher already tolerates a total failure, but
    one failing backend should not take the other down with it).
    """

    def __init__(self, push: Optional[WebPushService], msg: Optional[WalkyService],
                 gate_tick: Optional[Callable[[], None]] = None):
        self._push = push
        self._msg = msg
        # PN-10: drives the approval store's lazy expiry from THIS poll —
        # a gate nobody touches still loses its notification on time.
        # Must run before the push tick so the retraction it queues is
        # dispatched in the same beat.
        self._gate_tick = gate_tick

    def transition(self, pane_id, label, status, text=None, question=None,
                   gate_id=None, host=None) -> None:
        if self._push is None:
            return
        try:
            self._push.notify_transition(
                pane_id, label, status, text=text, question=question,
                gate_id=gate_id, host=host,
            )
        except Exception:  # noqa: BLE001 — push is an advisory channel
            logger.warning("web push transition hook failed", exc_info=True)

    def handled(self, pane_id, label=None) -> None:
        if self._push is None:
            return
        try:
            self._push.notify_handled(pane_id, label)
        except Exception:  # noqa: BLE001
            logger.warning("web push handled hook failed", exc_info=True)

    def tick(self, panes=()) -> None:
        if self._gate_tick is not None:
            try:
                self._gate_tick()
            except Exception:  # noqa: BLE001 — expiry is advisory for the poll
                logger.warning("gate expiry tick failed", exc_info=True)
        if self._push is not None:
            try:
                self._push.tick(panes=panes)
            except Exception:  # noqa: BLE001
                logger.warning("web push tick failed", exc_info=True)
        if self._msg is not None:
            try:
                self._msg.tick()
            except Exception:  # noqa: BLE001
                logger.warning("brain message delivery tick failed", exc_info=True)

    def send_track(self, pane_id, label, state, error=None) -> None:
        """A tracked send's no_start / stalled / store-error push (f7g S7).

        The tracked-send contract (copy, tag rules, immediate dispatch)
        lives on the coordinator next to the rest of the push copy; the
        facade stays transport-only for it, so this is the one call site
        that reaches through to the coordinator the facade composes.
        """
        if self._push is None:
            return
        coordinator = getattr(self._push, "_coordinator", None)
        dispatch = getattr(coordinator, "send_track", None)
        if dispatch is None:
            return
        try:
            dispatch(pane_id, label, state, error=error)
        except Exception:  # noqa: BLE001 — push is an advisory channel
            logger.warning("web push send-track hook failed", exc_info=True)


def create_app(
    settings: Optional[Settings] = None,
    llm_factory: Optional[_LLMFactory] = None,
    tts_renderer: Optional[_TTSRenderer] = None,
    reader_renderer: Optional[_ReaderRenderer] = None,
    watcher: Optional[AgentWatcher] = None,
    sse_heartbeat_s: float = 15.0,
    sse_stream_limit: Optional[int] = None,
    version: Optional[str] = None,
    transcriber: Optional[Transcriber] = None,
    live_transcriber: Optional[Transcriber] = None,
    vad_engine: Optional["SileroVadEngine"] = None,
    daemon_probe: Optional[Callable[[], str]] = None,
    speech_registry: Optional[SpeechRegistry] = None,
    permissions: Optional[OpenCodePermissions] = None,
    push_service: Optional[WebPushService] = None,
    hook_broker: Optional[HookPermissionBroker] = None,
    msg_service: Optional[WalkyService] = None,
    operator_config: Optional[OperatorConfig] = None,
    crew: Optional[CrewGateway] = None,
    loadmon: Optional[LoadMonitor] = None,
    themes: Optional[ThemeStore] = None,
) -> FastAPI:
    """Builds the FastAPI app with injectable backends for tests.

    An injected ``watcher`` is NOT started as a thread (tests drive
    ``poll_once`` manually); without one, a watcher thread is created and
    started for production. ``sse_stream_limit`` ends the /events stream
    after N events/heartbeats — a test hook only (starlette's TestClient
    buffers whole responses, so infinite streams cannot be asserted);
    production never sets it. An injected ``transcriber`` skips the STT boot
    path entirely (tests fake the engine); without one, the real engine is
    created and warmed in the background ONLY when the model files are
    already local and ``settings.stt_warmup`` is on (default in production,
    off in tests) — the server never downloads the model by itself.
    ``live_transcriber`` is an injection seam for the live engine. Hub mode
    shares the batch transcriber; builtin explicitly selects local models.
    ``vad_engine`` is an injection seam for framing; hub mode defaults to
    the client energy fallback without loading local model weights.
    ``tts_renderer`` keeps its classic 3-arg contract; a double that
    declares ``takes_cancel_event = True`` additionally receives the
    speech job's cancel event (4th arg) on identified /ask turns, so
    tests can model mid-render cancellation (VS1.3) without subprocesses.
    """
    if settings is None:
        from .config import load_settings

        settings = load_settings()
    cfg = settings

    # Consult (on-demand context, T9): the composition root is built
    # HERE — the one place BrainTools is constructed for production —
    # so the model's tool surface gains the read-only consult tools
    # (FR-02 on-demand surface). Attached after construction with the
    # same hasattr convention as attach_store below, so injected test
    # doubles keep working. The service's model client is lazy, so boot
    # still works without GLM_API_KEY. Zero changes to the conversation
    # ring, system prompt focus semantics, or approval flow.
    consult = ConsultService(settings=cfg)
    tools = BrainTools(cfg)
    if hasattr(tools, "attach_consult"):
        tools.attach_consult(consult)
    # POST-02 S2: warm the quota cache in the background so the first
    # voice ask never waits on the ~5-15s cold ai-quotas run. Doubles
    # without the seam (test stubs) keep booting untouched.
    quota_prewarm = getattr(tools, "quota_prewarm", None)
    if callable(quota_prewarm):
        quota_prewarm()
    synth = tts_renderer or render_mp3
    # One reader cache per app instance (mirrors the tts_renderer seam):
    # production rides the real herdr-tts --render-html surface, tests
    # inject a counting fake to prove cache hits spawn no subprocess.
    reader_cache = ReaderCache(cfg, renderer=reader_renderer or render_html)
    store = ConversationStore()
    history = HistoryStore(default_history_path(cfg))
    # In-memory holder for the active call id (T5). Set by POST /call/start,
    # cleared by POST /call/end. A server restart loses it (turns logged
    # afterwards without a new /call/start will have call_id=NULL, exactly
    # the legacy shape).
    active_call: dict[str, Optional[str]] = {"call_id": None}
    # Boot seed: restore the conversation ring from the persisted call
    # history so LLM context survives service restarts. Only the default
    # session is seeded — the call history is one global call. This is
    # also the opportunistic compaction point (load_and_compact), so a
    # long-lived file is trimmed at boot, never on the append path.
    for record in history.load_and_compact(last_n=MAX_MESSAGES):
        store.append(None, record["role"], record["text"])
    approval_store = ApprovalGateStore(timeout_s=cfg.approval_timeout_s)

    # Verified-send receipts (S12): bounded, in-memory, newest first —
    # phone-side UI state, not a log (the audit trail owns who-did-what).
    # A restart returns to no receipts, exactly like the gates above.
    receipt_store = SendReceiptStore()

    # FR-13 shared call context: the identity + selection desktop and
    # mobile hand over (see CallContextStore).
    call_context_store = CallContextStore()
    # Voice session switching (S5/S7): the tools publish every voice
    # switch into the SAME shared selection a chip tap writes.
    if hasattr(tools, "attach_call_context"):
        tools.attach_call_context(call_context_store)

    # Speech job registry (voice-stack VS1.1): bounded, in-process, and
    # injectable like every other seam — tests drive small bounds and
    # fake clocks through the same object the handlers use.
    speech_jobs = speech_registry if speech_registry is not None else build_registry()

    # Device pairing (F1 security): lazy — nothing is read at boot,
    # the registry is re-stat'ed per request so a CLI revocation in
    # another process applies without a restart. With an empty registry
    # every route behaves exactly as before (S7).
    pairing_store = PairingStore(cfg.state_dir)

    # S11: the /pair claim budget — in-process, bounded, per bucket
    # (see pairing.ClaimRateLimiter): the Tailscale identity the gate
    # accepts (PN-12 S1), else the direct peer address. Lives with the
    # app, never in the pairing files.
    pair_limiter = ClaimRateLimiter()

    # P132-57: in-memory 1-of-3 pair-request / pair-approve challenge
    # store (cleared on restart, matching Collie ADR 0139).
    pair_requests = PairRequestStore()

    # Idempotent launches (parity-f7c S2, doc 03 §4): on-disk receipts
    # under <state_dir>/launch-receipts.json. Lazy like the pairing
    # store — boot reads nothing; the first receipted launch loads.
    launch_receipts = LaunchReceiptStore(cfg.state_dir)

    # Operator surfaces (S3): the four validated TOML files, reloaded by
    # mtime per request. Injectable like every seam; the default reads
    # HERDR_BRAIN_CONFIG_DIR / XDG like config.env.
    if operator_config is None:
        operator_config = OperatorConfig()

    # P132-38: recipe-only added launchers (launchers_added.py), bound to
    # THIS app's state dir. Lazy: nothing is read or created at boot. The
    # rows merge READ-ONLY into the launcher allowlist above, so they list
    # in /operator/config and launch through the UNCHANGED /operator/launch
    # gate (no_prompts confirmation included); launchers.toml is never
    # touched. Injected catalogs take the same attach seam as the tools.
    added_launchers = launchers_added_module.AddedLaunchersStore(cfg.state_dir)
    if hasattr(operator_config, "attach_added_launchers"):
        operator_config.attach_added_launchers(added_launchers)

    # Claude slash-command discovery cache (P132-17b): 30 s TTL memo
    # guarded by a threading.Lock because discovery runs off the event
    # loop via asyncio.to_thread.
    claude_commands_cache = ClaudeCommandCache(ttl_s=30.0)
    claude_commands_lock = threading.Lock()

    # Crew federation (S7): the lead-side gateway exists ONLY when this
    # host declared a crew (roster role lead/peer). Injectable for
    # tests; a corrupt roster disables crew routing loudly while the
    # local brain keeps serving byte-identically (S9).
    crew_gateway: Optional[CrewGateway] = crew
    if crew_gateway is None:
        try:
            roster_probe = load_crew_roster(cfg.state_dir)
        except Exception as exc:  # noqa: BLE001 — CrewRosterCorrupt, loudly
            logger.error("crew roster unreadable — serving solo: %s", exc)
            roster_probe = None
        if roster_probe is not None and roster_probe.has_crew:
            crew_gateway = CrewGateway(cfg.state_dir)

    # Crew voice targeting (S1): the tools refuse a crew-shaped remote
    # pane explicitly instead of the focused-pane fallback. The router
    # binds only when a crew gateway exists — solo keeps the legacy
    # fallback (zero-tax solo, S6). Same hasattr attach convention as
    # the consult/call-context seams above, so test doubles stay free.
    if crew_gateway is not None and hasattr(tools, "attach_crew_router"):
        tools.attach_crew_router(crew_gateway.route_pane)

    # Audit trail (F1 security): one JSONL line per write
    # action at <state_dir>/audit.log. Lazy like the pairing store —
    # boot touches no disk — and record() never raises, so the audited
    # action can never be failed by it.
    audit_log = AuditLog(cfg.state_dir / "audit.log", content=cfg.audit_content)

    # POST-14 (doc 13 §13): the sent-line log — the operator's actual
    # lines to panes, masked before persisting (C1), 7-day retention,
    # its own wipe. Lazy like the audit log: boot touches no disk.
    sent_log = SentLog(cfg.state_dir / "sent.jsonl")

    # P132-46b: the persistent per-session pins (pins_store.py), bound to
    # THIS app's state dir. Lazy: nothing is read or created at boot.
    pin_store = pins_store_module.PinsStore(cfg.state_dir / "pins")

    # P132-35b: persisted folder favourites (folder_store.py), bound to
    # THIS app's state dir. Lazy: nothing is read or created at boot.
    folder_favourites = folder_store_module.FolderFavouritesStore(cfg.state_dir)

    # The verbal dialog tools share the same trail (T3/S3): the voice
    # answer_dialog records its own line per verified-live-dialog call.
    # Same attach-after-construction seam as attach_hook_broker —
    # injected doubles without it simply keep the old behavior.
    if hasattr(tools, "attach_audit"):
        tools.attach_audit(audit_log)

    def audit_device(request: Optional[Request]) -> Optional[str]:
        """The paired-device label the access middleware resolved for
        this request, or None on channels that carry no device identity
        (the ntfy action route never presents a device bearer)."""
        return getattr(request.state, "device", None) if request is not None else None

    def _dialog_sent_line(body: PaneDialogAnswerRequest) -> str:
        """The line a key-recipe dialog answer represents (POST-14):
        the multi-select choices, the tapped option's index, or an
        empty string — the free-text case never reaches here."""
        if body.choices:
            return " ".join(str(choice) for choice in body.choices)
        if body.option is not None:
            return f"opción {body.option}"
        return ""

    def audit_gate_decision(
        action: str,
        gate: ApprovalGate,
        device: Optional[str],
        extra: Optional[dict] = None,
    ) -> None:
        """One audit line for a gate decision: gate_id, tool and the
        revision the decision applied to (the NEW revision on patch)."""
        detail = {"gate_id": gate.gate_id, "tool": gate.tool, "revision": gate.revision}
        if extra:
            detail.update(extra)
        audit_log.record({
            "action": action,
            "pane_id": gate.action.pane_id,
            "device": device,
            "detail": detail,
        })

    # ── Crew routing helpers (S7; all no-ops while this brain is solo) ──

    def crew_remote_peer(pane_id: Optional[str]) -> Optional[str]:
        """The enrolled peer a pane id routes to, or None → local.

        ``<host>:<pane>`` with an ENROLLED host proxies through the
        crew link. A host-shaped prefix naming no member is only local
        when the full id names a real local pane (local ids can look
        host-shaped: ``w1:p9``); otherwise it is an explicit unknown
        crew host — an error, never a silent local fallback that would
        strip the prefix and write to the wrong pane.
        """
        if crew_gateway is None or not pane_id:
            return None
        peer = crew_gateway.route_pane(pane_id)
        if peer is not None:
            return peer
        host, _rest = split_pane_id(pane_id)
        if host is None:
            return None
        if tools.pane_info(pane_id) is not None:
            return None  # a genuinely local pane that merely looks prefixed
        raise HTTPException(
            status_code=422,
            detail=(
                f"'{host}' no es un host del crew: el id no es local ni "
                "enrutable; nada se envió."
            ),
        )

    def _audit_crew_call_failure(
        peer: str,
        op: Optional[str],
        outcome: str,
        status: Optional[int],
        detail_message: Optional[str],
        extra: Optional[dict] = None,
    ) -> None:
        """One trail line for a failed proxied WRITE attempt (T3-fu/U6).

        Write ops only (reply/keys/dialog_answer/gate_forward); the
        refusal detail is the peer's own HTTP error detail — the same
        string the route already surfaces — and unreachable failures
        carry the FACT, not the transport text (the 503 response and
        the ops logger do). record() is fire-and-forget, never altering
        the failure path."""
        if op is None:
            return
        detail: dict = {"peer": peer, "op": op, "outcome": outcome}
        if status is not None:
            detail["status"] = status
        if detail_message:
            detail["detail"] = detail_message
        if extra:
            detail.update(extra)
        audit_log.record({"action": "crew.call", "detail": detail})
        # One bounded, metadata-only ops line for every failed WRITE
        # attempt — no transport text, no tokens (the 503 response
        # already owns the full diagnostic for the caller).
        logger.warning(
            "crew call failed: peer=%s op=%s outcome=%s status=%s",
            peer, op, outcome, status,
        )

    def crew_call(peer: str, call, op: Optional[str] = None):
        """Runs one ``CrewClient`` call with uniform failure mapping:
        the peer's refusal status travels back as-is, an unreachable
        peer is a 503 that names it.

        T3-fu: a FAILED proxied WRITE attempt (``op`` set) records one
        ``crew.call`` audit line so the lead's trail answers what was
        attempted across the link — refused (the peer's own status and
        error detail, exactly what the route surfaces in its 4xx), or
        unreachable (no transport text in the trail; the 503 and the
        ops logger carry it). Read proxies pass no ``op``: reads are
        not write actions and record nothing. Successes record nothing
        here — the routes' own ``crew: True`` lines already own them.
        """
        client = crew_gateway.client_for(peer) if crew_gateway else None
        if client is None:
            _audit_crew_call_failure(peer, op, "unavailable", None, None)
            raise HTTPException(
                status_code=503,
                detail=f"el peer del crew '{peer}' no está disponible",
            )
        try:
            return call(client)
        except CrewProtocolMismatch as exc:
            # PN-11a S3: the peer speaks another crew protocol version.
            # Legible, typed, naming both versions — never a generic 500.
            _audit_crew_call_failure(peer, op, "refused", None, str(exc))
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except CrewRemoteRefused as exc:
            detail = (
                exc.body.get("detail") if isinstance(exc.body, dict) else None
            ) or f"el peer del crew '{peer}' rechazó la operación"
            _audit_crew_call_failure(peer, op, "refused", int(exc.status), detail)
            raise HTTPException(status_code=int(exc.status), detail=detail) from exc
        except CrewUnreachable as exc:
            _audit_crew_call_failure(peer, op, "unreachable", None, None)
            raise HTTPException(status_code=503, detail=str(exc)) from exc


    # Approval dialogs (opencode): the agent cannot be reached with a prompt
    # while it waits at one, so the PWA answers through opencode's own
    # permission API. Injectable like every other seam; the client is inert
    # until called, so boot works with no opencode server running.
    # oc2p M4a: with a SECOND (v2) opencode server configured
    # (cfg.opencode2_url / HERDR_BRAIN_OPENCODE2_URL) the client is chosen
    # per call by ORIGIN EVIDENCE — which opencode database holds the
    # session id (v1 `session`, v2 `session_v2`) — the same rule the fleet
    # uses, never a title, port or Herdr label. Without v2 nothing changes:
    # the single v1 client is built exactly as before and no DB is read.
    if permissions is not None:
        permissions_client = permissions
    elif not cfg.opencode2_url:
        permissions_client = OpenCodePermissions(cfg.opencode_url)
    else:
        origin_resolver = SessionOriginResolver(
            v1_db=cfg.opencode_db or os.environ.get("OPENCODE_DB") or DEFAULT_OPENCODE_DB,
            v2_db=os.environ.get("OPENCODE2_DB") or DEFAULT_OPENCODE2_DB,
        )
        permissions_client = OriginPermissionRouter(origin_resolver, {
            ORIGIN_OPENCODE: OpenCodePermissions(cfg.opencode_url),
            # The real v2 probe (2.5.1, oc2p-realbin sandbox) validated the
            # reply body key `decision`, not v1's `reply`.
            ORIGIN_OPENCODE2: OpenCodePermissions(
                cfg.opencode2_url, reply_key=REPLY_KEY_V2
            ),
        })

    # Web Push (S5): soft-off without VAPID keys — the server runs,
    # nothing sends. A PRESENT but broken key configuration is loud but
    # never fatal to the rest of the brain (S9): the routes answer 503
    # until the operator repairs the keys. The corrupt-subscription case
    # needs no guard here — the store refuses writes and the routes map
    # that refusal to a 500 without resetting a byte.
    if push_service is not None:
        push_service_ = push_service
    else:
        try:
            push_service_ = WebPushService(
                cfg.state_dir,
                audit_log=audit_log,
                cachewarn_ttl_s=cfg.cachewarn_ttl_s,
            )
        except VapidError as exc:
            logger.error("web push misconfigured — routes answer 503: %s", exc)
            push_service_ = None

    # POST-11: a device revocation prunes that device's WebPush
    # subscriptions through the pairing store's on_revoke hook — the
    # revoking device must not keep a live wake channel. Best-effort by
    # design: the hook failure is logged inside PairingStore and never
    # un-does the revocation; a CLI revocation in another process has
    # no hook wired here and converges later (the purged phone
    # unsubscribes browser-side, the push service answers 410, the
    # existing GONE prune drops the row).
    if push_service_ is not None:
        pairing_store.on_revoke = push_service_.revoke_device

    # Brain messages (S13): the operator/PWA half of the walky service,
    # sharing the audit log. A corrupt ledger must not take the whole
    # brain down (S9): the msg routes answer 503 until it is repaired.
    if msg_service is not None:
        msg_service_ = msg_service
    else:
        try:
            from .walky.federation import create_message_service

            msg_service_ = create_message_service(
                cfg.state_dir, mux=create_mux(cfg), audit=audit_log, gateway=crew_gateway
            )
        except MsgStoreError as exc:
            logger.error("brain messages unavailable — routes answer 503: %s", exc)
            msg_service_ = None

    # Send tracking (parity-f7g): one bounded in-memory tracker per
    # receipt, fed by the watcher's EXISTING poll (never a second herdr
    # timer). Wall clock by design — the only domain comparable with
    # the opencode store's epochs and the receipts' created_at. The
    # notify hook rides the same HerdrNotifier fan-out as the watcher.
    # Gate pushes (PN-10): the approval store's observer hands gate
    # lifecycle events to the push service's serial feed. The closure
    # derives display facts from the SAME approval_payload the routes
    # serve (never a second description of a gate) and can never fail a
    # transition: it only enqueues — the watcher's tick dispatches, so
    # the /ask turn that opens a gate waits for no push network I/O.
    if push_service_ is not None:
        def _gate_push_observer(gate: ApprovalGate, event: str) -> None:
            try:
                card = approval_payload(gate, cfg.approval_timeout_s)
                push_service_.notify_gate_event(
                    event,
                    gate_id=card["gate_id"],
                    tool=card["tool"],
                    summary=str(card.get("text") or card.get("task") or ""),
                    pane_id=card.get("pane_id"),
                    agent=card.get("agent"),
                )
            except Exception:  # noqa: BLE001 — push is an advisory channel
                logger.warning("gate push observer failed", exc_info=True)

        approval_store.set_observer(_gate_push_observer)

    herd_notifier = HerdNotifier(
        push_service_, msg_service_, gate_tick=approval_store.expire_due
    )
    send_tracker = SendTracker(notify=herd_notifier.send_track)

    # Held Claude hook permissions (parity-f7e S3): the broker the
    # socket server, these routes and the voice tools all share. An
    # injected broker (tests) carries NO socket server here — the socket
    # tests build their own against a tmp state dir.
    def _audit_hook_hold(held) -> None:
        audit_log.record({
            "action": "hook.hold",
            "pane_id": held.pane_id,
            "session_id": held.session_id or None,
            "detail": {
                "request_id": held.request_id,
                "tool_name": held.tool_name,
                "summary": held.summary,  # masked at the broker, pre-cut
                "cwd": held.cwd,
            },
        })
        if push_service_ is not None:
            try:
                push_service_.notify_held_permission(
                    held.tool_name,
                    held.summary,
                    pane_id=held.pane_id,
                    agent=held.agent,
                    expires_in_s=max(0.0, held.deadline_at - time.time()),
                )
            except Exception:  # noqa: BLE001 — push is advisory
                logger.warning("held-permission push failed", exc_info=True)

    def _audit_hook_resolved(held, decision: str) -> None:
        audit_log.record({
            "action": "hook.permission.answer",
            "pane_id": held.pane_id,
            "session_id": held.session_id or None,
            "detail": {
                "request_id": held.request_id,
                "tool_name": held.tool_name,
                "decision": decision,
                "by": held.decided_by,
            },
        })

    if hook_broker is not None:
        hook_broker_ = hook_broker
        # Adopted brokers gain the app's audit/push wiring unless they
        # carry their own listeners already.
        hook_broker_.attach_listeners(
            on_hold=_audit_hook_hold, on_resolved=_audit_hook_resolved
        )
        hook_socket = None
    else:
        hook_broker_ = HookPermissionBroker(
            on_hold=_audit_hook_hold, on_resolved=_audit_hook_resolved
        )
        # Same hasattr convention as every other tools seam: injected
        # test doubles keep the old behavior (no pane attribution).
        hook_socket = HookPermissionSocketServer(
            cfg.state_dir,
            hook_broker_,
            pane_resolver=getattr(tools, "find_pane_by_session", None),
        )
        try:
            hook_socket.start()
        except OSError as exc:
            logger.error(
                "held-permission socket unavailable — hooks will deny: %s", exc
            )
            hook_socket = None
    # Same attach-after-construction seam as the consult sink: test tool
    # doubles without the seam simply keep the old behavior.
    if hasattr(tools, "attach_hook_broker"):
        tools.attach_hook_broker(hook_broker_)

    if watcher is None:
        def _render_announcement_html(text: str) -> Optional[str]:
            pair = reader_cache.render_turn(text)
            return pair[0] if pair else None

        watcher = AgentWatcher(
            cfg,
            tts_renderer=synth,
            notifier=herd_notifier,
            locale_provider=locale_provider_from(call_context_store),
            send_tracker=send_tracker,
            html_renderer=_render_announcement_html,
        )
        watcher.start()

    # Same attach-after-construction seam as the consult sink below:
    # injected test watchers gain the feed when they offer it, and hub
    # fakes without publish simply never receive tracker events.
    if hasattr(watcher, "attach_send_tracker"):
        watcher.attach_send_tracker(send_tracker)
    if hasattr(watcher.hub, "publish"):
        send_tracker.attach_event_sink(watcher.hub.publish)

    # Mux facts for /state (PN-11a S1): the watcher cycle probes ONCE
    # per loop into this cache; the route answers from it and never
    # waits on a multiplexer binary. Exposed on app.state so tests (and
    # embeddings) can drive a refresh deterministically.
    mux_state_cache = CycleCache()
    if hasattr(watcher, "attach_cycle_job"):
        watcher.attach_cycle_job(
            lambda: mux_state_cache.refresh(lambda: _mux_state_snapshot(tools))
        )
    # The crew herd sweep (PN-11a S2) joins the SAME serial cycle — only
    # when this host declared a crew (solo starts nothing, zero tax).
    # The hasattr guard keeps duck-typed gateway doubles working (the
    # same convention as every other attach seam here).
    if (
        crew_gateway is not None
        and hasattr(crew_gateway, "sweep_herd")
        and hasattr(watcher, "attach_cycle_job")
    ):
        watcher.attach_cycle_job(crew_gateway.sweep_herd)

    # Consulting-state events (FR-18 seam): consult start/end rides the
    # SAME SSE announcement hub as agent transitions; the PWA renders
    # the "consulting" state in T10. Attached after the watcher exists
    # either way (injected test watchers carry their own hub; hub fakes
    # without publish simply leave the seam unset).
    if hasattr(watcher.hub, "publish"):
        consult.attach_event_sink(watcher.hub.publish)

    if transcriber is None:
        # All backends expose the same duck-typed transcription surface.
        if cfg.stt_backend == "builtin":
            transcriber = Transcriber(cfg)
        elif cfg.stt_backend == "engine":
            transcriber = EngineTranscriber(cfg)
        else:
            from .stt_hub import HubTranscriber

            transcriber = HubTranscriber(cfg.whisper_ws_url, cfg.whisper_health_url)
        if cfg.stt_warmup or cfg.stt_backend == "hub":
            # Warm from local files only; flips to unavailable (with the
            # pull hint) when the model was never pulled. NEVER downloads.
            # In engine mode this fires only the CLI status probe.
            transcriber.maybe_start_warmup()

    if live_transcriber is None:
        # Engine's CLI has no in-memory live interface; use the hub.
        if cfg.stt_backend == "builtin":
            live_transcriber = LiveTranscriber(cfg)
            if cfg.stt_warmup:
                live_transcriber.maybe_start_warmup()
        elif cfg.stt_backend == "hub":
            live_transcriber = transcriber
        else:
            from .stt_hub import HubTranscriber

            live_transcriber = HubTranscriber(cfg.whisper_ws_url, cfg.whisper_health_url)

    if vad_engine is None and cfg.stt_backend == "builtin":
        # S6 (PRD-05 FR-01): Silero speech/silence framing over the live
        # socket. Cheap to build, loaded lazily ONCE on the first
        # opted-in connection (off the event loop); reuses faster-whisper's
        # bundled weights with onnxruntime CPU — no download, no new
        # dependency. A failed load reports the energy fallback (FR-06).
        from .stream_vad import SileroVadEngine

        vad_engine = SileroVadEngine()

    # Speech backend contract (fail-soft): a missing herdr-tts must never
    # crash the server — text answers keep working, only speech degrades.
    tts_status, tts_detail = tts_backend_status(cfg)
    if tts_status != TTS_BACKEND_OK:
        logger.warning("speech backend MISSING: %s", tts_detail)
    else:
        logger.info("speech backend contract ok: %s", tts_detail)

    # herdr-tts DAEMON liveness (the PC-speaker announcement channel): the
    # probe is fail-soft and injectable; the watcher warns on the surviving
    # channel (SSE) when the daemon dies. Both announce channels are
    # always-on BY DESIGN (fail-noisy for approval flows).
    daemon_probe_fn: Callable[[], str] = daemon_probe or daemon_status
    try:
        _daemon_now = daemon_probe_fn()
    except Exception:  # noqa: BLE001 — a broken probe must never kill boot
        _daemon_now = "down"
    logger.info(
        "herdr-tts daemon probe: %s (PC announcement channel %s)",
        _daemon_now,
        "alive" if _daemon_now == DAEMON_UP else "DEAD — brain will warn over SSE",
    )
    daemon_watcher = DaemonWatcher(
        cfg, hub=watcher.hub, tts_renderer=synth, probe=daemon_probe_fn
    )
    daemon_watcher.start()

    # Machine load monitor (POST-01): rides the SAME announcement hub as
    # the agent watcher, so a threshold crossing reaches SSE and the
    # spoken channel like any other system announcement. Its own minute
    # beat is deliberate — agent polls stop when every agent is dead,
    # exactly when a starving machine is worth announcing. Off /proc
    # hosts start no thread and /load reports the degradation.
    if loadmon is None:
        loadmon = LoadMonitor(cfg, hub=watcher.hub, tts_renderer=synth)
        # Isolation gate (read at call time, like the masking switch):
        # HERDR_BRAIN_LOADMON=off keeps the hermetic test suite and any
        # embedding host from sampling /proc, reading the operator's
        # load-alerts.toml or writing the state history. An INJECTED
        # monitor is never auto-started — its owner owns its lifecycle.
        if os.environ.get("HERDR_BRAIN_LOADMON", "").strip().lower() != "off":
            if hasattr(loadmon, "start"):
                loadmon.start()
    # an INJECTED monitor is never auto-started: its owner owns its
    # lifecycle (tests inject stubs; hosts inject pre-started monitors)

    # The LLM client is built lazily: /health and /tts work without
    # GLM_API_KEY, and /ask reports the missing configuration as a 503.
    llm_holder: dict = {}

    def get_llm() -> BrainLLM:
        if "instance" not in llm_holder:
            llm = (llm_factory or default_llm_factory)(cfg, tools)
            # Custom factories may not wire a store; bind the shared ones so
            # /reset and /ask always see the same conversation memory, and
            # every send_to_session interception opens its gate in the SAME
            # approval store the approval endpoints resolve against.
            if hasattr(llm, "attach_store"):
                llm.attach_store(store)
            if hasattr(llm, "attach_approval_store"):
                llm.attach_approval_store(approval_store)
            llm_holder["instance"] = llm
        return llm_holder["instance"]

    app = FastAPI(title="herdr-brain", version=__version__)
    app.add_middleware(AccessMiddleware, cfg=cfg, pairing=pairing_store)
    app.state.watcher = watcher
    app.state.pairing_store = pairing_store
    app.state.pair_requests = pair_requests
    app.state.send_tracker = send_tracker
    app.state.hook_broker = hook_broker_
    if hook_socket is not None:
        # Same router-level API as loadmon.stop below: FastAPI removed
        # add_event_handler, and the old hasattr guard silently dropped
        # this registration, leaking the hook socket's accept thread
        # and unix path past shutdown.
        app.router.on_shutdown.append(hook_socket.stop)
    app.state.daemon_watcher = daemon_watcher
    app.state.loadmon = loadmon
    if hasattr(loadmon, "stop"):
        # a monitor that outlives the process leaks a sampler thread per
        # create_app; the lifespan shutdown stops it (router-level API:
        # FastAPI removed add_event_handler)
        app.router.on_shutdown.append(loadmon.stop)
    # POST-04 themes: the store resolves the config dir lazily (no disk
    # touch at boot); an injected store is how tests stay hermetic.
    if themes is None:
        themes = ThemeStore()
    app.state.themes = themes
    app.state.transcriber = transcriber
    app.state.live_transcriber = live_transcriber
    app.state.approval_store = approval_store
    # PN-10: the notifier is the serial tick path the gate pushes ride —
    # tests drive it directly instead of waiting on the watcher thread.
    app.state.herd_notifier = herd_notifier
    app.state.call_context = call_context_store
    app.state.speech_jobs = speech_jobs
    app.state.sse_heartbeat_s = sse_heartbeat_s
    app.state.sse_stream_limit = sse_stream_limit

    # P132-14b: TTL sweep of <state_dir>/uploads (48 h, uploads.py owns
    # the rule). One pass at boot plus a throttled job on the watcher's
    # existing serial cycle — no scheduler of its own. A failing sweep is
    # logged and swallowed: housekeeping must never take the server down.
    # The clock is read at call time so tests can inject it.
    app.state.uploads_clock = time.time
    uploads_sweep_last: dict = {"at": None}

    def run_uploads_sweep() -> int:
        try:
            return uploads_module.sweep_expired_uploads(
                uploads_module.uploads_dir(cfg.state_dir),
                now=app.state.uploads_clock(),
            )
        except Exception as exc:  # noqa: BLE001 — housekeeping never raises
            logger.warning("uploads sweep failed: %s", type(exc).__name__)
            return 0

    def uploads_sweep_job() -> None:
        try:
            now = app.state.uploads_clock()
            last = uploads_sweep_last["at"]
            if last is not None and now - last < UPLOADS_SWEEP_INTERVAL_S:
                return
            uploads_sweep_last["at"] = now
        except Exception as exc:  # noqa: BLE001 — a broken clock skips the turn
            logger.warning("uploads sweep skipped: %s", type(exc).__name__)
            return
        run_uploads_sweep()

    app.state.uploads_sweep = run_uploads_sweep
    app.state.uploads_sweep_job = uploads_sweep_job
    if hasattr(watcher, "attach_cycle_job"):
        watcher.attach_cycle_job(uploads_sweep_job)
    run_uploads_sweep()

    # The peer→lead event relay (PN-11b S1/S3): on a crew PEER, the
    # watcher's announced transitions are relayed to the lead over the
    # pinned link. Solo wires nothing (zero crew bytes); a LEAD never
    # relays (it has no upstream, and the lead's inbox never forwards
    # a relayed event again — no loops). The relay re-reads the roster
    # per attempt, so a promote/leave mid-run lands without a restart.
    app.state.crew_event_relay = None
    if crew_gateway is not None and hasattr(watcher, "attach_relay"):
        try:
            boot_roster = crew_gateway.roster()
        except Exception:  # noqa: BLE001 — a broken crew stays a no-op here
            boot_roster = None
        if (
            boot_roster is not None
            and boot_roster.role == ROLE_PEER
            and boot_roster.lead_name
        ):
            event_relay = CrewEventRelay(crew_gateway)
            watcher.attach_relay(event_relay)
            app.state.crew_event_relay = event_relay

    build = version if version is not None else resolve_version()
    app.state.build = build

    @app.get("/", include_in_schema=False)
    def index() -> HTMLResponse:
        # Re-read per request: caching the rendered HTML at boot served a
        # stale page after static edits, so the phone mixed fresh JS with
        # an old DOM and rendered nothing. Page loads are rare (PWA), the
        # file is small, and the no-cache header already promises fresh.
        return HTMLResponse(
            content=render_index(build),
            headers=dict(_INDEX_HEADERS),
        )

    @app.get("/app.js", include_in_schema=False)
    def app_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "app.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/endpointing.js", include_in_schema=False)
    def endpointing_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "endpointing.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/vad.js", include_in_schema=False)
    def vad_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "vad.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/approval.js", include_in_schema=False)
    def approval_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "approval.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/pairing.js", include_in_schema=False)
    def pairing_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "pairing.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/history.js", include_in_schema=False)
    def history_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "history.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/calls.js", include_in_schema=False)
    def calls_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "calls.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/dialogs.js", include_in_schema=False)
    def dialogs_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "dialogs.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/receipts.js", include_in_schema=False)
    def receipts_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "receipts.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/send-track.js", include_in_schema=False)
    def send_track_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "send-track.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/destructive.js", include_in_schema=False)
    def destructive_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "destructive.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/reader.js", include_in_schema=False)
    def reader_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "reader.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/toast.js", include_in_schema=False)
    def toast_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "toast.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/files.js", include_in_schema=False)
    def files_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "files.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/mermaid.min.js", include_in_schema=False)
    def mermaid_min_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "mermaid.min.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/mermaid-viewer.js", include_in_schema=False)
    def mermaid_viewer_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "mermaid-viewer.js", media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )
    @app.get("/sw.js", include_in_schema=False)
    def sw_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/push.js", include_in_schema=False)
    def push_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "push.js",
            media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    def _static_js(name: str) -> FileResponse:
        return FileResponse(
            STATIC_DIR / name,
            media_type="text/javascript",
            headers=dict(_NO_CACHE_HEADERS),
        )

    for _name in ("i18n.js", "i18n/es.js", "i18n/en.js", "settings.js", "updates.js", "dock.js"):
        app.add_api_route(
            "/" + _name,
            (lambda _n=_name: _static_js(_n)),
            methods=["GET"],
            include_in_schema=False,
        )

    @app.get("/build", include_in_schema=False)
    def build_stamp() -> dict:
        # The build this process serves (the same stamp as every ?v= ref
        # and the footer); the PWA compares it to notice a new deploy.
        return {"build": build}

    @app.get("/load", include_in_schema=False)
    def load_snapshot() -> dict:
        """One machine-load snapshot from the minute sampler (POST-01).

        The payload is the monitor's own view: an honest
        ``{"available": false, ...}`` off /proc hosts, ``None`` metrics
        before the first minute closes. Device-gated read via classify().
        """
        return app.state.loadmon.snapshot()

    @app.get("/load/history", include_in_schema=False)
    def load_history(
        host: Optional[str] = Query(default=None),
        hours: float = Query(default=24.0, gt=0, le=24),
    ) -> dict:
        """The rotating window of load samples (POST-01).

        ``host`` defaults to the local machine; an unknown host answers
        an honest empty window — v1 is single-machine (doc 13 §2 leaves
        the peer relay to doc 10).
        """
        return app.state.loadmon.history_view(host=host, hours=hours)

    @app.get("/load/census", include_in_schema=False)
    async def load_census(hours: Optional[str] = Query(default=None)) -> dict:
        """Fleet load census (P132-10): local machine + enrolled crew peers.

        Device-gated read (never exempt). Validates ``hours`` manually with a
        fixed 422 message (zero input echo) and offloads blocking peer fan-out
        via ``asyncio.to_thread`` so the event loop never stalls.
        """
        try:
            parsed_hours = parse_load_hours(hours, clamp_max=False)
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid hours") from None
        return await asyncio.to_thread(
            collect_load_census,
            app.state.loadmon,
            state_dir=cfg.state_dir,
            crew_gateway=crew_gateway,
            hours=parsed_hours,
        )

    # ── Alert thresholds: GET/PUT /load/alerts (P132-08b) ───────────────
    #
    # The data half lives in loadmon.py (P132-08a): ``read_alert_config``
    # and ``write_alert_rows`` share ``validate_alerts`` with the running
    # ``AlertStore``, so what a PUT accepts is exactly what the monitor
    # will serve, picked up by its mtime check with no restart. The GET
    # rides the ordinary read gate; PUT is a write in access.py's
    # _WRITE_RULES and audited as ``load.alerts.write``.

    def _alerts_file():
        """The file the RUNNING monitor's store reads (its config dir),
        falling back to the default location for a monitor without one."""
        store = getattr(app.state.loadmon, "_alerts", None)
        return alerts_path(getattr(store, "_dir", None))

    def _alerts_payload(rows, issues, path) -> dict:
        # C5: the rows and issues echo operator-authored text (paths,
        # interface names, field names) — masked on the way out like
        # every other outbound surface.
        return {
            "rows": [
                {
                    "metric": row.metric,
                    "threshold": row.threshold,
                    "path": mask_text(row.path),
                    "iface": mask_text(row.iface) if row.iface is not None else None,
                    "reannounce_s": row.reannounce_s,
                    "enabled": row.enabled,
                }
                for row in rows
            ],
            "issues": [
                {
                    "file": issue.file,
                    "row": issue.row,
                    "reason": mask_text(issue.reason),
                }
                for issue in issues
            ],
            "path": mask_text(str(path)),
        }

    @app.get("/load/alerts", include_in_schema=False)
    def load_alerts_read() -> dict:
        """The thresholds ``load-alerts.toml`` holds right now (S1).

        ``rows`` are exactly what ``validate_alerts`` accepts, ``issues``
        its findings verbatim (a malformed row is discarded with one
        reason while its siblings keep serving), ``path`` the file. A
        missing file is an honest empty answer; the read never writes."""
        path = _alerts_file()
        try:
            config = read_alert_config(path)
        except OverflowError:
            # An operator-edited number too large for a float: the same
            # file-level finding as an unparsable file, never a 500.
            return _alerts_payload(
                (), (Issue(path.name, 0, "a number is too large"),), path
            )
        return _alerts_payload(config.rows, config.issues, path)

    @app.put("/load/alerts", include_in_schema=False)
    def load_alerts_write(
        request: Request, rows: list = Depends(load_alerts_rows)
    ) -> dict:
        """Replaces the ``[[alerts]]`` table with ``rows`` (S2-S4).

        Every row goes through the SAME ``validate_alerts`` as the store:
        one invalid row is a 422 carrying the validator's issues and the
        file is not touched. A valid batch is written atomically (only
        the documented ``[[alerts]]`` table is regenerated, Q22) and the
        answer is what a fresh GET would return. Audited as
        ``load.alerts.write`` with the outcome and counts only — never
        the row content or the path."""
        path = _alerts_file()
        count = len(rows)
        device = audit_device(request)

        def _audit(outcome: str, issues: int) -> None:
            audit_log.record({
                "action": "load.alerts.write",
                "device": device,
                "detail": {"outcome": outcome, "count": count, "issues": issues},
            })

        try:
            write_alert_rows(path, rows)
        except (AlertConfigError, OverflowError) as exc:
            issues = (
                exc.issues
                if isinstance(exc, AlertConfigError)
                else (Issue(path.name, 0, "a number is too large"),)
            )
            _audit("rejected", len(issues))
            payload = _alerts_payload((), issues, path)
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "alertas invalidas",
                    "issues": payload["issues"],
                },
            )
        except OSError:
            _audit("error", 0)
            raise HTTPException(
                status_code=500, detail="no se pudo guardar las alertas"
            )
        _audit("written", 0)
        config = read_alert_config(path)
        return _alerts_payload(config.rows, config.issues, path)

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/icon.svg", include_in_schema=False)
    def icon() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "icon.svg", media_type="image/svg+xml",
            headers=dict(_NO_CACHE_HEADERS),
        )

    @app.get("/events")
    async def events(request: Request) -> StreamingResponse:
        """SSE stream of agent transition announcements.

        Event payload: {type, pane_id, agent, status, label, text,
        audio_url} plus speech_request_id ("ann-<uuid4>", VS1.4) when the
        announcement carries it — an announcement without the field
        serializes with the v1 key set only. Comment heartbeats keep
        intermediaries from closing the stream.
        """
        hub = app.state.watcher.hub
        heartbeat = app.state.sse_heartbeat_s
        stream_limit = app.state.sse_stream_limit
        sub_id, announcements = hub.subscribe()
        loop = asyncio.get_running_loop()

        def _next_event():
            try:
                return announcements.get(timeout=heartbeat)
            except queue_module.Empty:
                return None

        async def generator():
            try:
                yield ": connected\n\n"
                emitted = 0
                while stream_limit is None or emitted < stream_limit:
                    announcement = await loop.run_in_executor(None, _next_event)
                    if announcement is None:
                        yield ": heartbeat\n\n"
                    else:
                        yield "data: " + json.dumps(
                            announcement_event_payload(announcement),
                            ensure_ascii=False,
                        ) + "\n\n"
                    emitted += 1
            finally:
                hub.unsubscribe(sub_id)

        return StreamingResponse(
            generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/health")
    def health() -> dict:
        # Three-state tts: 'missing' (surface contract unmet — computed once
        # at boot, the CLI version is static per run) dominates; with the
        # contract present, daemon liveness splits ok | degraded
        # (degraded = PC-speaker channel dead, phone channel still alive).
        if tts_status != TTS_BACKEND_OK:
            tts_field: str = tts_status
        else:
            try:
                tts_field = "ok" if daemon_probe_fn() == DAEMON_UP else "degraded"
            except Exception:  # noqa: BLE001 — health must never raise
                tts_field = "degraded"
        return {
            "status": "ok",
            "version": __version__,
            "stt": transcriber.state,
            "tts": tts_field,
        }

    @app.post("/transcribe")
    async def transcribe(request: Request, audio: UploadFile = File(...)) -> dict:
        """Server-side STT: multipart field 'audio' (webm/opus from
        MediaRecorder, or any media faster-whisper decodes via PyAV) ->
        ``{"text": "..."}``."""
        if transcriber.state == STATE_UNAVAILABLE:
            unavailable_hint = getattr(transcriber, "unavailable_hint", UNAVAILABLE_HINT)
            raise HTTPException(
                status_code=503,
                detail="Transcripción no disponible: " + unavailable_hint + ".",
            )
        if transcriber.state != STATE_READY:
            raise HTTPException(
                status_code=503,
                detail="El modelo de voz se está cargando — prueba de nuevo "
                "en unos segundos.",
            )
        data = await audio.read()
        if not data:
            raise HTTPException(status_code=400, detail="Audio vacío.")
        loop = asyncio.get_running_loop()
        try:
            text = await loop.run_in_executor(None, transcriber.transcribe_bytes, data)
        except Exception as exc:  # noqa: BLE001 — decode/transcribe failures → 503
            raise HTTPException(
                status_code=503, detail=f"No se pudo transcribir el audio: {exc}"
            ) from exc
        clean = text.strip()
        # Sizes only — never the transcript or the audio (same rule as /ask).
        audit_log.record({
            "action": "stt.transcribe",
            "device": audit_device(request),
            "detail": {"bytes": len(data), "chars": len(clean)},
        })
        return {"text": clean}

    @app.post("/reset")
    def reset(request: Request, body: ResetRequest) -> dict:
        store.reset(body.session_id)
        # A new conversation drops the persisted call transcript too —
        # the history file is one global call, so the clear is global.
        history.clear()
        session_id = ConversationStore.normalize(body.session_id)
        audit_log.record({
            "action": "session.reset",
            "session_id": session_id,
            "device": audit_device(request),
            "detail": {},
        })
        return {"ok": True, "session_id": session_id}

    @app.get("/call-history")
    def call_history(before: Optional[str] = None, limit: int = 25) -> dict:
        """Persisted call transcript for the PWA, one page at a time.

        Oldest-first turns plus ``has_more`` (at least one record exists
        strictly older than the oldest returned turn). ``before`` is the
        pagination cursor (the oldest ts already rendered); ``limit``
        defaults to 25 and is clamped to [1, CALL_HISTORY_TURNS]. No
        params → the newest page, so the boot repaint paints only the
        recent transcript and offers "Ver más" for the rest.
        """
        capped = max(1, min(limit, CALL_HISTORY_TURNS))
        turns = history.load_before(before, capped)
        has_more = bool(turns) and bool(history.load_before(turns[0]["ts"], 1))
        return {"turns": turns, "has_more": has_more}

    @app.get("/call-history/rendered")
    def call_history_rendered(
        before: Optional[str] = None, limit: int = 25
    ) -> dict:
        """Rendered page of the call transcript (call-chat-formatted).

        The call drawer paints /call-history; this endpoint serves the
        SAME page (same pagination contract, masked S14 text) with the
        reader html/map rendered by the shared ReaderCache. Fail-soft:
        html/map null TOGETHER with text always present, so the drawer
        never loses its raw surface.
        """
        capped = max(1, min(limit, CALL_HISTORY_TURNS))
        turns = history.load_before(before, capped)
        has_more = bool(turns) and bool(history.load_before(turns[0]["ts"], 1))
        rendered = reader_cache.render_snapshot(
            [{"role": t["role"], "text": t["text"]} for t in turns]
        )
        return {
            "turns": [
                {
                    "turn_id": turn_id(None, index, turn.get("role", ""), turn.get("text", "")),
                    "role": turn.get("role"),
                    "text": turn.get("text"),
                    "ts": turns[index].get("ts"),
                    "html": turn.get("html"),
                    "map": turn.get("map"),
                }
                for index, turn in enumerate(rendered)
            ],
            "has_more": has_more,
        }

    @app.websocket("/call/stream")
    async def call_stream_endpoint(websocket: WebSocket) -> None:
        """PRD-03 streaming uplink carrying PCM16 mono frames from an AudioWorklet."""
        from .call_stream import handle_call_stream

        # Both surfaces share the hub client unless explicitly overridden.
        await handle_call_stream(
            websocket=websocket,
            pairing_store=pairing_store,
            transcriber=live_transcriber if live_transcriber is not None else transcriber,
            active_call=active_call,
            vad_engine=vad_engine,
            # 2026-11-17: an explicitly enabled Smart Turn detector is an
            # explicit local-model opt-in — the CPU ONNX auxiliaries
            # (Silero framing, Smart Turn) must not stay gated off for a
            # hub-backend deployment that asked for them (the device
            # regression: st=off, no deferral, mid-phrase cuts).
            local_models_allowed=(
                cfg.stt_backend == "builtin" or cfg.smart_turn_enabled
            ),
        )

    @app.post("/call/start")
    def call_start(request: Request) -> dict:
        """Starts a call and records it as the server-side ACTIVE call.

        A restart loses the active call holder; subsequent turns outside
        a call will have call_id=NULL, preserving the legacy shape.
        """
        call_id = history.start_call()
        active_call["call_id"] = call_id
        call = history.get_call(call_id)
        # PC-04b (D7): audited like every other write, after the
        # successful mutation, attributed to the paired device.
        audit_log.record({
            "action": "call.start",
            "device": audit_device(request),
            "detail": {"call_id": call_id},
        })
        return {
            "call_id": call_id,
            "started_at": call["started_at"] if call is not None else _utc_now_iso(),
        }

    @app.post("/call/end")
    def call_end(request: Request, body: Optional[CallEndRequest] = None) -> dict:
        """Finalizes the ACTIVE call (or a body call_id if given).

        Fails 404 if no call is active or the specified call is unknown.
        Fails 409 if the call is already closed.
        """
        target_id = (body.call_id if body and body.call_id else None) or active_call.get("call_id")
        if not target_id:
            raise HTTPException(status_code=404, detail="no active call to end")
        call = history.get_call(target_id)
        if call is None:
            raise HTTPException(status_code=404, detail=f"call '{target_id}' not found")
        if call.get("status") != "open":
            raise HTTPException(
                status_code=409,
                detail=f"call '{target_id}' is already closed ({call.get('status')})",
            )
        finalized = history.end_call(target_id)
        if active_call.get("call_id") == target_id:
            active_call["call_id"] = None
        # PC-04b (D7): audited like every other write — the sibling
        # convention audits the successful mutation only, so the 404/409
        # refusals above raise before any line exists.
        audit_log.record({
            "action": "call.end",
            "device": audit_device(request),
            "detail": {
                "call_id": target_id,
                "turn_count": finalized.get("turn_count"),
                "duration_s": finalized.get("duration_s"),
            },
        })
        return finalized

    @app.post("/calls/{call_id}/resume")
    def call_resume(call_id: str, request: Request) -> dict:
        """Reopens a PREVIOUS call as the ACTIVE call and reseeds the
        conversation ring from its turns («volver a una llamada
        anterior»): the agent answers with that call's context, and new
        turns append to that same call record."""
        try:
            call, turns = history.resume_call(call_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"call '{call_id}' not found")
        active_call["call_id"] = call_id
        # Reseed the ring exactly like the boot seed: the default session
        # resets and the call's RAW turns replay into it. A longer call
        # than the ring simply evicts its oldest turns (same semantics
        # as load_and_compact at boot).
        store.reset(None)
        for turn in turns:
            store.append(None, turn["role"], turn["text"])
        # PC-04b (D7/D8): a write since D8 — reopened record + new active
        # call — audited like start/end after the successful mutation.
        audit_log.record({
            "action": "call.resume",
            "device": audit_device(request),
            "detail": {"call_id": call_id, "turns": len(turns)},
        })
        return call

    @app.get("/calls")
    def list_calls(before: Optional[str] = None, limit: int = 25) -> dict:
        """Newest-first metadata pages of calls, clamped to CALL_HISTORY_TURNS."""
        capped = max(1, min(limit, CALL_HISTORY_TURNS))
        calls = history.list_calls(before, capped)
        has_more = bool(calls) and bool(history.list_calls(calls[-1]["started_at"], 1))
        return {"calls": calls, "has_more": has_more}

    @app.get("/calls/{call_id}")
    def get_call_detail(call_id: str, before: Optional[str] = None, limit: int = 25) -> dict:
        """Oldest-first masked turn pages for one call, clamped to CALL_HISTORY_TURNS."""
        call = history.get_call(call_id)
        if call is None:
            raise HTTPException(status_code=404, detail=f"call '{call_id}' not found")
        capped = max(1, min(limit, CALL_HISTORY_TURNS))
        try:
            turns = history.call_turns(call_id, before, capped)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"call '{call_id}' not found")
        has_more = bool(turns) and bool(history.call_turns(call_id, turns[0]["ts"], 1))
        return {"call": call, "turns": turns, "has_more": has_more}

    @app.get("/call/context")
    def call_context() -> dict:
        """The ONE call's shared context (FR-13): the call identity every
        client — phone or laptop — adopts as its session id, plus the
        pane selection published by whichever client chose last. Read
        at boot by the PWA; never carries approval authority."""
        payload = call_context_store.snapshot()
        # W3-P1 capability hint (additive): this build streams GLM
        # tokens server-side for conversational turns. A client that
        # sees it may start its /speech/{id}/next polling as soon as it
        # dispatches /ask, so first audio can land mid-generation.
        # Older brains omit the key — clients keep the response-time
        # start and every test stub stays free of new traffic.
        payload["streaming_ask"] = True
        return payload

    @app.post("/call/context")
    def call_context_select(body: CallContextRequest) -> dict:
        """Publishes one client's pane selection to the whole call.

        Last writer wins and ``revision`` only grows: a stale snapshot is
        recognizably old, never a conflict — two live clients converge on
        whatever was selected last, mirroring how the tmux focus itself
        behaves. The pane id is validated (short, single line) so the
        shared slot can never smuggle a newline into a pane target.
        The optional ``locale`` names the call's spoken language; a
        value the lexicon does not know changes nothing.
        """
        pane = body.pane_id
        if pane is not None:
            pane = pane.strip()
            if not pane:
                pane = None
            elif len(pane) > MAX_SESSION_ID_CHARS or re.search(r"[\r\n\t]", pane):
                raise HTTPException(
                    status_code=422,
                    detail="pane_id must be a short single-line pane identifier",
                )
        locale = body.locale.strip().lower() if body.locale else None
        payload = call_context_store.select(pane, locale=locale)
        # W3-P1: the POST response IS the applied snapshot — it must carry
        # the same capability hint as the GET, or a client's pane publish
        # would flip its streaming awareness back off.
        payload["streaming_ask"] = True
        return payload

    @app.get("/state")
    def state() -> dict:
        """Active agent pane snapshot for the PWA header (read-only).

        PN-11a S1 (additive): once the watcher cycle has probed the mux,
        the payload carries a ``mux`` object built from the adapter's own
        facts — mux name, per-child reachability, declared capability
        cells and facts, and the epoch time of the last probe. The probe
        NEVER runs here: the route answers from the watcher's cache, and
        before the first cycle there is simply no ``mux`` key (absence
        IS the null)."""
        try:
            payload = tools.status_payload()
        except Exception:  # noqa: BLE001 — a polling endpoint never 500s
            payload = _status_payload(None)
        mux_value, mux_probed_at = mux_state_cache.snapshot()
        if mux_value is not None:
            payload["mux"] = {**mux_value, "last_probe_ts": mux_probed_at}
        return payload

    @app.get("/quotas")
    def quotas() -> dict:
        """AI provider usage quotas (POST-02 S4, read-only).

        The quota service's cached snapshot of the host's ``ai-quotas``
        CLI — never a fresh subprocess here, so the endpoint answers in
        microseconds even mid-call. String fields pass through
        ``mask_text`` before leaving (S5); the numeric quota fields and
        the ``provider`` key stay exact for the PWA to key on.
        """
        try:
            snap = tools.quota_snapshot()
        except Exception:  # noqa: BLE001 — a polling endpoint never 500s
            snap = {"providers": [], "reason": "unavailable", "fetched_at": None, "stale": False}
        masked = []
        for record in snap.get("providers") or []:
            clean = dict(record)
            for field in (
                "display_name",
                "kind",
                "label",
                "resets_at",
                "state",
                "status_indicator",
                "status_summary",
                "detail",
            ):
                value = clean.get(field)
                if isinstance(value, str):
                    clean[field] = mask_text(value)
            masked.append(clean)
        return {
            "available": bool(masked),
            "reason": snap.get("reason", ""),
            "stale": bool(snap.get("stale")),
            "fetched_at": snap.get("fetched_at"),
            "providers": masked,
        }

    # -- Importable themes (POST-04 fase A, doc 13 §5) -----------------------
    # Backend contract only: catalog, export, import and delete. Applying a
    # theme in the PWA is fase B (static/, deliberately untouched here).
    # POST/DELETE are classified write in access.py (device gate + audit);
    # the reads stay device-gated reads, never exempt.

    @app.get("/themes")
    def themes_catalog() -> dict:
        """Importable theme catalog (read-only): built-in presets first,
        then validated user themes; corrupt files are skipped with a
        reason instead of breaking the surface."""
        return app.state.themes.list_catalog()

    @app.get("/themes/{theme_id}")
    def theme_detail(theme_id: str) -> dict:
        """One theme document with its tokens — the export shape fase B
        consumes. Unknown or invalid ids are an honest 404."""
        doc = app.state.themes.get_theme(theme_id)
        if doc is None:
            raise HTTPException(
                status_code=404, detail=f"tema no encontrado: {theme_id}"
            )
        return doc

    @app.post("/themes/import")
    async def themes_import(request: Request) -> dict:
        """Import one theme (write, audited): schema v1 + WCAG matrix
        validated before anything is stored. The size cap bounds MEMORY,
        not just the parsed object: a numeric Content-Length over the
        cap is refused before reading, and the stream accumulates with
        an early 413 abort — a spoofed or chunked body never lands whole.
        A failing theme answers 422 with the pair and measured ratio and
        writes no byte."""
        declared = request.headers.get("content-length", "")
        try:
            if int(declared) > MAX_FILE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"el tema supera {MAX_FILE_BYTES} bytes",
                )
        except ValueError:
            pass  # absent or non-numeric: the stream cap decides below
        buffer = bytearray()
        async for chunk in request.stream():
            buffer.extend(chunk)
            if len(buffer) > MAX_FILE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"el tema supera {MAX_FILE_BYTES} bytes",
                )
        try:
            doc = json.loads(bytes(buffer))
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail=f"JSON inválido: {exc}"
            ) from exc
        try:
            stored = app.state.themes.import_theme(doc)
        except ThemeValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.reason) from exc
        audit_log.record(
            {
                "action": "themes.import",
                "device": audit_device(request),
                "detail": {"id": stored["id"]},
            }
        )
        return {**stored, "built_in": False}

    @app.delete("/themes/{theme_id}")
    def themes_delete(request: Request, theme_id: str) -> dict:
        """Delete one USER theme (write, audited). Built-in presets are
        code, not files: deleting one is a 422, not a silent no-op."""
        if theme_id in BUILTIN_IDS:
            raise HTTPException(
                status_code=422,
                detail=f"{theme_id} es un preset integrado: no se puede borrar",
            )
        if not app.state.themes.delete_theme(theme_id):
            raise HTTPException(
                status_code=404, detail=f"tema no encontrado: {theme_id}"
            )
        audit_log.record(
            {
                "action": "themes.delete",
                "device": audit_device(request),
                "detail": {"id": theme_id},
            }
        )
        return {"ok": True}

    @app.get("/herd")
    def herd() -> object:
        """All agent panes with status and their latest transcript turn.

        In a crew (S7) the LEAD merges its peers from the watcher
        cycle's latest sweep (PN-11a S2): the route NEVER probes a peer
        — remote panes carry their ``host`` tag from the cache, a peer
        that cannot be reached appears explicitly under ``peers`` with
        the sweep's age, and a peer not yet swept is reported
        ``pending`` instead of blocking the phone. Solo keeps the exact
        list shape every installed PWA already consumes."""
        try:
            local = tools.herd()
        except Exception:  # noqa: BLE001 — the herd endpoint never 500s
            local = []
        if crew_gateway is None:
            return local
        try:
            return crew_gateway.cached_herd(local)
        except Exception:  # noqa: BLE001 — a broken crew never 500s the herd
            logger.warning("crew herd merge failed — serving the local herd",
                           exc_info=True)
            return local

    @app.get("/crew/status")
    def crew_status() -> dict:
        """The crew census (P132-09b): who is enrolled, who answered the
        latest watcher sweep and how long ago, how many panes each peer
        holds. A device-gated READ like ``/herd``.

        It only projects what the brain already holds — the persisted
        roster plus the gateway's cached sweep — and never probes a
        peer. The allowlisted projection (``crew/census.py``) is the
        only thing that shapes a peer row, so no endpoint, pin or
        secret hash can ride along. An unreadable roster is answered
        honestly as ``role == "unknown"`` with HTTP 200: a polling UI
        must never see a 500 loop."""
        herd_cache = None
        if crew_gateway is not None:
            try:
                # Empty local herd: the census only counts REMOTE panes
                # per peer, and the mux is not consulted for it.
                herd_cache = crew_gateway.cached_herd([])
            except Exception as exc:  # noqa: BLE001 — a broken cache never 500s
                logger.warning("crew census: sweep cache unreadable (%s)", type(exc).__name__)
        try:
            return build_crew_census(cfg.state_dir, herd=herd_cache)
        except Exception as exc:  # noqa: BLE001 — the census never 500s
            logger.error("crew census failed (%s)", type(exc).__name__)
            return {
                "self_name": "",
                "role": ROLE_UNKNOWN,
                "reason": UNKNOWN_REASON,
                "peers": [],
                "counts": {"total": 0, "fresh": 0, "unreachable": 0, "pending": 0},
            }

    @app.get("/view")
    def view(pane_id: Optional[str] = None, modal: int = 0) -> dict:
        """Superset of /state for one pane (default: focused).

        A remote crew pane (``<host>:<pane>``) proxies to its owner's
        ``/crew/v1/view``; an unknown host prefix is a 422, never a
        local fallback.

        ``modal=1`` (the PWA model-switch flow) is an additive read
        flag: the structured dialog recognition runs REGARDLESS of pane
        status — a USER-opened model picker leaves the pane ``idle`` —
        and its read is the full window. Same route, same auth; absent
        the flag the payload is byte-identical to the legacy contract.
        """
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            _, rest = split_pane_id(pane_id or "")
            return crew_call(peer, lambda client: client.view(rest))
        try:
            if modal:
                # The flag is additive: legacy calls pass one argument
                # exactly as before.
                return tools.agent_view(pane_id, modal=True)
            return tools.agent_view(pane_id)
        except Exception:  # noqa: BLE001 — the view endpoint never 500s
            # No `structured` key here: a recognizer's claim is the only
            # thing that adds it (additive field, pre-S2 shape kept).
            return {
                "status": _status_payload(None),
                "transcript": None,
                "screen": None,
                "screen_runs": None,
                "dialog": None,
                "pending": {"detected": False, "kind": None, "excerpt": None},
            }

    @app.get("/conversation")
    def conversation(pane_id: Optional[str] = None) -> dict:
        """Full-text recent conversation of one pane (last 20 turns)."""
        try:
            return tools.conversation(pane_id)
        except Exception:  # noqa: BLE001
            return {"pane_id": pane_id, "agent": None, "session_id": None,
                    "turns": [], "window": 20}

    @app.get("/history")
    def transcript_history(
        pane_id: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: int = HISTORY_DEFAULT_LIMIT,
    ) -> dict:
        """Full transcript of one pane, one cursor page at a time (doc 05).

        Reading complement to /conversation: unclipped turns walking
        older through the opaque cursor (newest page first). An agent
        without a readable history is an ordinary ``no-session`` page,
        never an error. (Named ``transcript_history`` because the
        /call-history store owns the ``history`` name in this scope.)
        Remote crew panes proxy to their owner (S7).
        """
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            _, rest = split_pane_id(pane_id or "")
            return crew_call(
                peer,
                lambda client: client.history(
                    rest, cursor=cursor, limit=limit
                ),
            )
        try:
            return tools.history_page(pane_id, cursor, limit)
        except Exception:  # noqa: BLE001 — a reading endpoint never 500s
            return {
                "pane_id": pane_id,
                "agent": None,
                "session_id": None,
                "title": None,
                "turns": [],
                "reason": "no-session",
                "cursor": None,
                "has_more": False,
                "limit": clamp_limit(limit),
            }

    # ── Subagent reads (P132-48b) ─────────────────────────────────────
    # Discovery + masked detail of the subagents a Claude session spawned
    # (the pure core is subagents.py). The session folder is derived ONLY
    # from the pane's own connector — nothing in the request (query,
    # body, agent id) can name a session or a root — and an agent id that
    # is not the subagent id shape is a 404 before the pane is even
    # resolved. Both routes are plain READS behind the ordinary device
    # gate (never device-exempt) and leave an audit line without content.

    _SESSION_ID_RE = re.compile(r"[0-9a-fA-F-]{16,}")

    def _subagent_session_dir(pane_id: str):
        """``(target, session_dir)`` of a LOCAL pane; ``session_dir`` is
        None when the pane's harness keeps no readable subagent store.

        Raises 404 for a pane that is not exactly a local pane: the
        focused-pane fallback of ``resolve_target`` would hand another
        pane's subagents to the caller.
        """
        try:
            peer = crew_remote_peer(pane_id)
        except HTTPException:
            peer = pane_id  # a host-shaped id that names nothing local
        if peer is not None:
            raise HTTPException(status_code=404, detail="pane not found")
        try:
            target = tools.resolve_target(pane_id)
        except Exception:  # noqa: BLE001 — a reading endpoint never 500s
            target = None
        if target is None or target.pane_id != pane_id:
            raise HTTPException(status_code=404, detail="pane not found")
        session_id = target.session_value or ""
        if not _SESSION_ID_RE.fullmatch(session_id):
            return target, None
        try:
            reader = connector_for(target.agent, session_id)
        except Exception:  # noqa: BLE001
            reader = None
        if not isinstance(reader, ClaudeTranscript):
            return target, None
        try:
            root_real = os.path.realpath(reader.root)
            logs = sorted(glob.glob(os.path.join(reader.root, "*", f"{session_id}.jsonl")))
            if not logs:
                return target, None
            session_real = os.path.realpath(
                os.path.join(os.path.dirname(logs[0]), session_id)
            )
        except (OSError, ValueError):
            return target, None
        # A session folder that resolves outside the connector's root
        # (or under another name) is an escape, not a store.
        if (
            os.path.basename(session_real) != session_id
            or os.path.dirname(os.path.dirname(session_real)) != root_real
        ):
            return target, None
        return target, session_real

    def _audit_subagents(
        request: Request,
        action: str,
        pane_id: Optional[str],
        session_id: Optional[str],
        detail: dict,
    ) -> None:
        """``pane_id`` is only ever a pane herdr resolved (``None`` for
        an unresolved request: arbitrary URL text never reaches the log)."""
        entry = {
            "action": action,
            "device": audit_device(request),
            "detail": detail,
        }
        if pane_id is not None:
            entry["pane_id"] = pane_id
        if session_id:
            entry["session_id"] = session_id
        audit_log.record(entry)

    @app.get("/history/{pane_id}/subagents")
    def history_subagents(
        request: Request,
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """Subagents of one pane's Claude session, newest first (masked,
        capped). A pane whose harness has no subagent store lists none."""
        try:
            target, session_dir = _subagent_session_dir(pane_id)
        except HTTPException:
            # The pane id is request text no pane matched: never audited.
            _audit_subagents(request, "subagents.list", None, None, {"outcome": "no_pane"})
            raise
        rows = subagents_module.list_subagents(session_dir) if session_dir else []
        _audit_subagents(
            request, "subagents.list", target.pane_id, target.session_value or None,
            {"outcome": "ok", "count": len(rows)},
        )
        return {"pane_id": target.pane_id, "subagents": rows}

    @app.get("/history/{pane_id}/subagent/{agent_id}")
    def history_subagent(
        request: Request,
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
        # No length cap here: ANY string off the subagent id shape is a
        # 404 (S1), never the framework's 422 for a long one.
        agent_id: str = PathParam(),
    ) -> dict:
        """One subagent's masked, bounded ``{prompt, steps, report?, status}``.

        An id off the subagent shape is a 404 BEFORE the pane is resolved
        or any path exists; an id of another session (or one that is not
        safely readable) is the same 404.
        """
        if not subagents_module.is_valid_agent_id(agent_id):
            # Neither the pane (unresolved request text) nor the invalid id
            # is audited.
            _audit_subagents(request, "subagents.read", None, None, {"outcome": "invalid_id"})
            raise HTTPException(status_code=404, detail="subagent not found")
        try:
            target, session_dir = _subagent_session_dir(pane_id)
        except HTTPException:
            _audit_subagents(
                request, "subagents.read", None, None,
                {"outcome": "no_pane", "agent_id": agent_id},
            )
            raise
        session_id = target.session_value or None
        payload = None
        if session_dir:
            try:
                payload = subagents_module.read_subagent(session_dir, agent_id)
            except subagents_module.SubagentError:
                payload = None
            except Exception:  # noqa: BLE001 — a reading endpoint never 500s
                payload = None
        if payload is None:
            _audit_subagents(
                request, "subagents.read", target.pane_id, session_id,
                {"outcome": "not_found", "agent_id": agent_id},
            )
            raise HTTPException(status_code=404, detail="subagent not found")
        _audit_subagents(
            request, "subagents.read", target.pane_id, session_id,
            {"outcome": "ok", "agent_id": agent_id, "count": len(payload.get("steps") or [])},
        )
        return {"pane_id": target.pane_id, **payload}

    @app.get("/conversation/{pane_id}/rendered")
    def conversation_rendered(
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """Rendered conversation snapshot for the reader surface.

        Same resolution convention as /conversation but STRICTER on the
        unknown-pane case: an unresolved pane is a 404 (an addressed
        resource that does not exist), never a reader fallback body — the
        client must distinguish "pane gone" from "nothing rendered".
        Rendered fields are fail-soft: html/map null TOGETHER with text
        always present; the reader cache logs failure classes with the
        cache-key prefix only.
        """
        data = tools.conversation(pane_id)
        if not data.get("agent"):
            raise HTTPException(status_code=404, detail="conversation not found")
        session_id = data.get("session_id")
        rendered = reader_cache.render_snapshot(data.get("turns") or [])
        return {
            "pane_id": data.get("pane_id", pane_id),
            "session_id": session_id,
            "turns": [
                {
                    "turn_id": turn_id(
                        session_id, index, turn.get("role", ""), turn.get("text", "")
                    ),
                    "role": turn.get("role"),
                    "text": turn.get("text"),
                    "html": turn.get("html"),
                    "map": turn.get("map"),
                }
                for index, turn in enumerate(rendered)
            ],
        }

    @app.get("/screen")
    def screen(pane_id: Optional[str] = None) -> dict:
        """Full screen tail (~120 scrollback lines) of one pane."""
        try:
            return tools.screen_full(pane_id)
        except Exception:  # noqa: BLE001
            return {"pane_id": pane_id, "agent": None, "screen": None}

    # ── Workspace explorer (W3-P2, doc 13 §1) ─────────────────────────
    # Read-only file/git surface over ONE pane's cwd: the workspace
    # module refuses any escape from that directory and bounds every
    # read. These routes ride the default device-gated READ class (no
    # device-exempt entry is ever added for them) and never 500s — a
    # missing pane, an empty cwd or a git failure is an ordinary
    # ``available: False`` payload. Remote crew panes are refused
    # outright: the local brain cannot read another machine's
    # filesystem, and a local fallback would read the WRONG workspace.

    def _local_workspace_target(pane_id: Optional[str]) -> dict:
        """Resolve ONLY a local pane's workspace root (never forwards)."""
        try:
            target = tools.resolve_target(pane_id)
        except CrewTargetRefused as exc:
            return {
                "pane_id": pane_id,
                "available": False,
                "error": str(exc),
            }
        except Exception:  # noqa: BLE001 — a listing failure never 500s
            return {
                "pane_id": pane_id,
                "available": False,
                "error": "cannot list agent panes",
            }
        if target is None:
            return {
                "pane_id": pane_id,
                "available": False,
                "error": "no agent pane found",
            }
        if not target.cwd:
            return {
                "pane_id": target.pane_id,
                "available": False,
                "error": "the pane has no working directory",
            }
        return {"pane_id": target.pane_id, "cwd": target.cwd, "available": True}

    def _remote_local_only_refusal(pane_id: Optional[str]) -> dict:
        return {
            "pane_id": pane_id,
            "available": False,
            "error": (
                "workspace explorer is local-only: a remote crew "
                "pane's files are not readable from this brain"
            ),
        }

    def _workspace_target(pane_id: Optional[str]) -> dict:
        """Shared pane resolution for the /workspace/* routes."""
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            return _remote_local_only_refusal(pane_id)
        return _local_workspace_target(pane_id)

    def _crew_workspace_client(peer: str):
        """Enrolled CrewClient for ``peer``, or None (fail-closed)."""
        if crew_gateway is None:
            return None
        client_for = getattr(crew_gateway, "client_for", None)
        if not callable(client_for):
            return None
        return client_for(peer)

    def _mask_workspace_payload(value):
        """Lead-side defense-in-depth masking for proxied workspace JSON.

        Runs ``mask_text(..., hinted=False)`` over every string field
        (including ``content``, ``diff``, ``error``, and multiline PEM
        secrets) even when the peer sent unmasked data (P132-29 S4).
        """
        if isinstance(value, str):
            return mask_text(value, hinted=False)
        if isinstance(value, list):
            return [_mask_workspace_payload(item) for item in value]
        if isinstance(value, dict):
            return {k: _mask_workspace_payload(v) for k, v in value.items()}
        return value

    async def _crew_workspace_call(peer: str, call):
        """Run a read-only crew workspace RPC off the event loop (C8).

        Passes no ``op`` to ``crew_call`` so neither success nor
        transport/auth failure ever writes an audit line (P132-29 S6,
        T3-fu). Masks error detail strings with ``hinted=False`` so a
        member refusal can never leak a secret (S3).
        """
        try:
            return await asyncio.to_thread(crew_call, peer, call)
        except HTTPException as exc:
            detail = exc.detail
            if isinstance(detail, str):
                detail = mask_text(detail, hinted=False)
            raise HTTPException(status_code=exc.status_code, detail=detail) from exc

    @app.get("/workspace/tree")
    async def workspace_tree(
        pane_id: Optional[str] = None,
        path: str = "",
        depth: Optional[int] = None,
    ) -> dict:
        """Bounded file tree (size + mtime) of one pane's workspace."""
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            if _crew_workspace_client(peer) is None:
                return {**_remote_local_only_refusal(pane_id), "entries": [], "truncated": False}
            _, rest = split_pane_id(pane_id or "")
            payload = await _crew_workspace_call(
                peer, lambda client: client.workspace_tree(rest, path=path, depth=depth)
            )
            if not isinstance(payload, dict):
                raise HTTPException(status_code=502, detail="invalid peer workspace response")
            masked = _mask_workspace_payload(payload)
            masked["pane_id"] = pane_id
            return masked
        base = _local_workspace_target(pane_id)
        if not base.get("available"):
            return {**base, "entries": [], "truncated": False}
        payload = workspace.list_tree(base["cwd"], subpath=path, depth=depth)
        return {**base, **payload}

    @app.get("/workspace/file")
    async def workspace_file(
        pane_id: Optional[str] = None, path: str = ""
    ) -> dict:
        """Traversal-safe, 64 KB-capped read of ONE workspace file."""
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            if _crew_workspace_client(peer) is None:
                return {**_remote_local_only_refusal(pane_id), "path": path, "content": None}
            _, rest = split_pane_id(pane_id or "")
            payload = await _crew_workspace_call(
                peer, lambda client: client.workspace_file(rest, path=path)
            )
            if not isinstance(payload, dict):
                raise HTTPException(status_code=502, detail="invalid peer workspace response")
            masked = _mask_workspace_payload(payload)
            masked["pane_id"] = pane_id
            return masked
        base = _local_workspace_target(pane_id)
        if not base.get("available"):
            return {**base, "path": path, "content": None}
        payload = workspace.read_file(base["cwd"], path)
        return {**base, **payload}

    _IMAGE_SECURITY_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "same-origin",
    }

    @app.get("/workspace/image")
    async def workspace_image(request: Request) -> Response:
        """Fail-closed raster image read for one pane's workspace (P132-26a).

        Device-gated read (never exempt). Query parameters are validated
        manually so 422/404/413/415 responses return fixed strings with
        zero path, input, or secret echo. Blocking disk I/O runs via
        ``asyncio.to_thread``. SVG is never served here (415).
        """
        pane_id = request.query_params.get("pane_id")
        path = request.query_params.get("path")
        if path is None or not path.strip():
            return JSONResponse(status_code=422, content={"detail": "missing path"})
        if pane_id is not None and not pane_id.strip():
            pane_id = None
        if pane_id is not None and (
            len(pane_id) > MAX_SESSION_ID_CHARS or re.search(r"[\r\n\t\x00]", pane_id)
        ):
            return JSONResponse(status_code=422, content={"detail": "invalid pane_id"})

        peer = crew_remote_peer(pane_id)
        if peer is not None:
            if _crew_workspace_client(peer) is None:
                return JSONResponse(status_code=404, content={"detail": "unknown-path"})
            _, rest = split_pane_id(pane_id or "")
            payload = await _crew_workspace_call(
                peer, lambda client: client.workspace_image(rest, path)
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("data_b64"), str):
                return JSONResponse(status_code=502, content={"detail": "invalid image response"})
            data_b64 = payload["data_b64"]
            max_b64 = ((workspace.MAX_IMAGE_BYTES + 2) // 3) * 4
            if len(data_b64) > max_b64:
                return JSONResponse(status_code=413, content={"detail": "image too large"})
            try:
                raw = base64.b64decode(data_b64, validate=True)
            except (ValueError, binascii.Error):
                return JSONResponse(status_code=502, content={"detail": "invalid image response"})
            if len(raw) > workspace.MAX_IMAGE_BYTES:
                return JSONResponse(status_code=413, content={"detail": "image too large"})
            sniffed = workspace._sniff_image_mime(raw[:16])
            if sniffed is None:
                return JSONResponse(
                    status_code=415, content={"detail": "unsupported image format"}
                )
            return Response(
                content=raw,
                media_type=sniffed,
                headers=_IMAGE_SECURITY_HEADERS,
            )

        base = _local_workspace_target(pane_id)
        if not base.get("available"):
            return JSONResponse(status_code=404, content={"detail": "unknown-path"})

        result = await asyncio.to_thread(workspace.read_image, base["cwd"], path)
        if not result.get("ok"):
            status = int(result.get("status", 404))
            if status == 413:
                return JSONResponse(
                    status_code=413, content={"detail": "image too large"}
                )
            if status == 415:
                return JSONResponse(
                    status_code=415, content={"detail": "unsupported image format"}
                )
            return JSONResponse(
                status_code=404, content={"detail": "unknown-path"}
            )
        return Response(
            content=result["data"],
            media_type=result["media_type"],
            headers=_IMAGE_SECURITY_HEADERS,
        )

    @app.get("/workspace/search")
    def workspace_search(
        pane_id: Optional[str] = None,
        q: str = "",
        mode: str = "filename",
        limit: int = 50,
    ) -> dict:
        """VS Code-style workspace search by filename or text content."""
        base = _workspace_target(pane_id)
        if not base.get("available"):
            return {**base, "query": q, "mode": mode, "results": [], "truncated": False}
        payload = workspace.search_workspace(
            base["cwd"], query=q, mode=mode, limit=limit
        )
        return {**base, **payload}

    @app.get("/workspace/changes")
    async def workspace_changes(
        pane_id: Optional[str] = None,
        ref: Optional[str] = None,
        repo: Optional[str] = None,
        path: Optional[str] = None,
        view: Optional[str] = None,
        depth: Optional[int] = None,
        nested: Optional[bool] = None,
    ) -> dict:
        """``git status`` + ``git diff`` inside one pane's workspace.

        Additive params (P132-22 S3): ``repo`` scopes git to a contained
        subrepo (``"."`` is the pane root), ``path`` serves ONLY that
        file's diff, ``view=commit`` (with ``ref``) serves a commit's
        diff, and ``nested``/``depth`` control the bounded multi-repo
        discovery listed under ``repos``. With none of the new params
        the payload is byte-compatible with the legacy callers (``ref``
        alone is legacy too).
        """
        new_params = any(
            value not in (None, "") for value in (repo, path, view)
        ) or depth is not None or nested is not None
        include_repos = new_params and nested is not False
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            if _crew_workspace_client(peer) is None:
                payload = {
                    **_remote_local_only_refusal(pane_id),
                    "is_git_repo": False,
                    "entries": [],
                    "commits": [],
                    "diff": None,
                    "truncated": False,
                    "ref": None,
                }
                if include_repos:
                    payload["repos"] = []
                return payload
            _, rest = split_pane_id(pane_id or "")
            payload = await _crew_workspace_call(
                peer,
                lambda client: client.workspace_changes(
                    rest,
                    ref=ref,
                    repo=repo,
                    path=path,
                    view=view,
                    depth=depth,
                    nested=nested,
                ),
            )
            if not isinstance(payload, dict):
                raise HTTPException(status_code=502, detail="invalid peer workspace response")
            masked = _mask_workspace_payload(payload)
            masked["pane_id"] = pane_id
            return masked
        base = _local_workspace_target(pane_id)
        if not base.get("available"):
            payload = {
                **base,
                "is_git_repo": False,
                "entries": [],
                "commits": [],
                "diff": None,
                "truncated": False,
                "ref": None,
            }
            if include_repos:
                payload["repos"] = []
            return payload
        result = workspace.git_changes(
            base["cwd"], ref=ref, repo=repo, path=path, view=view
        )
        if include_repos:
            result["repos"] = workspace.list_repos(
                base["cwd"],
                depth=depth if depth is not None else workspace.DEFAULT_LIST_DEPTH,
            ).get("repos", [])
        return {**base, **result}

    @app.post("/workspace/exist")
    def workspace_exist(
        pane_id: Optional[str] = None,
        body: WorkspaceExistRequest = Body(...),
    ) -> dict:
        """Fail-closed batch existence under one pane's workspace root.

        P132-22 S4: which of the ≤64 requested relative paths name a
        real file/dir (the P132-40 helper — shape checks, realpath
        containment, one nofollow ``lstat`` each, nothing opened).
        More than :data:`MAX_EXIST_PATHS` paths is HTTP 400; an
        unavailable pane answers ``{"exists": []}`` with HTTP 200,
        never a 500. The route is a READ behind the ordinary device
        gate — no device-exempt entry — and a remote crew pane refuses
        like every other /workspace/* surface (S5, fail-closed until
        P132-29).
        """
        if len(body.paths) > workspace.MAX_EXIST_PATHS:
            raise HTTPException(status_code=400, detail="too many paths")
        base = _workspace_target(pane_id)
        if not base.get("available"):
            return {**base, "exists": []}
        try:
            payload = workspace.existing_paths(base["cwd"], body.paths)
        except ValueError:
            raise HTTPException(status_code=400, detail="too many paths")
        return {**base, **payload}

    @app.get("/pane/{pane_id}/mirror")
    def pane_mirror(
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
        lines: Optional[int] = None,
    ) -> dict:
        """The pane's visible window as ANSI runs plus plain text (doc 05).

        One styled read parsed by the same ``ansi_runs`` the blocked
        dialog path uses — NO terminal emulation (herdr already renders
        the grid). Line counts clamp to the visible-window cap. An
        unknown pane is a 404; a failed or blank read degrades to empty
        runs, never to an error. A remote crew pane proxies to its
        owner (S7).
        """
        peer = crew_remote_peer(pane_id)
        if peer is not None:
            _, rest = split_pane_id(pane_id)
            return crew_call(
                peer, lambda client: client.mirror(rest, lines=lines)
            )
        try:
            payload = tools.pane_mirror(pane_id, lines)
        except Exception:  # noqa: BLE001 — the mirror degrades, never 500s
            payload = None
        if payload is None:
            raise HTTPException(status_code=404, detail="pane not found")
        return payload

    # -- answer shaping + approval resolution (shared by /ask and approve) --

    def speak_answer(
        answer: Optional[str], cancel_event: Optional["threading.Event"] = None
    ) -> Optional[str]:
        """Renders an answer to MP3, fail-soft: TTS never breaks answers.

        ``cancel_event`` (identified speech jobs, VS1.3) switches the
        render to the ABORTABLE path. Renderer seam contract:

        - no ``tts_renderer`` injected (production): the identified-job
          render rides ``render_mp3_cancellable`` so a concurrent
          cancel aborts the speech job mid-render;
        - an injected renderer stays AUTHORITATIVE at its classic
          3-arg signature — EXCEPT when the double declares
          ``takes_cancel_event = True``, in which case it receives the
          job's event as a 4th argument and models the cancel/abort
          itself (the marker keeps every existing 3-arg fake green).

        A cancel-driven TTSError("cancelled") lands in the same
        fail-soft except as any render failure: the caller decides the
        job's terminal phase from ``cancel_requested``.
        """
        if not answer:
            return None
        out_path = new_audio_path(cfg)
        try:
            if cancel_event is None:
                synth(cfg, answer, out_path)
            elif tts_renderer is None:
                render_mp3_cancellable(cfg, answer, out_path, cancel_event)
            elif getattr(tts_renderer, "takes_cancel_event", False):
                tts_renderer(cfg, answer, out_path, cancel_event)
            else:
                tts_renderer(cfg, answer, out_path)
            return f"/audio/{out_path.name}"
        except Exception as exc:  # noqa: BLE001 — TTS must never break the answer
            # Degrade to a text-only answer, but never silently: the log
            # names the speech backend contract when that is the cause.
            logger.warning("TTS render failed — answer degrades to text-only: %s", exc)
            return None

    def speakable_answer(result: dict) -> Optional[str]:
        """The answer text exactly as speech would render it: the
        deterministic approval closer appended AFTER the model's echo
        when a gate opened. Shared by the audio render path and the
        segmented producer (VS2.4) so both speak the SAME shaped text.
        The closer's wording follows the call's spoken locale (S4);
        the default keeps the historical Spanish string verbatim."""
        answer = result.get("answer")
        if result.get("approval") is not None:
            closer = locale_approval_closer(call_context_store.locale())
            return f"{answer} {closer}" if answer else closer
        return answer

    def shape_ask_response(
        result: dict, speak: bool = True, cancel_event: Optional["threading.Event"] = None
    ) -> dict:
        """Shapes an LLM turn the /ask way: approval{}, deterministic
        closer, TTS audio_url. The approve replay reuses this so its
        response follows the exact /ask conventions. ``speak=False``
        suppresses only the audio render (cancelled or degraded speech
        jobs) — text and approval shaping are untouched. ``cancel_event``
        forwards to speak_answer's abortable render path (VS1.3)."""
        answer = speakable_answer(result)
        approval: Optional[dict] = None
        if result.get("approval") is not None:
            approval = approval_payload(result["approval"], cfg.approval_timeout_s)
            # (The closer was already folded into ``answer`` above,
            # appended after the model's echo so the approval question
            # never depends on it.)
        response = {
            "answer": answer,
            "pane_id": result.get("pane_id"),
            "agent": result.get("agent"),
            "session_id": result.get("session_id"),
            "audio_url": speak_answer(answer, cancel_event) if speak else None,
            "approval": approval,
        }
        # Additive routing payload (S5/S7): a voice switch that must
        # reach the client's selection, passed through verbatim.
        if result.get("switch_pane") is not None:
            response["switch_pane"] = result["switch_pane"]
        return response

    def gate_gone() -> HTTPException:
        """404 for unknown, expired, superseded or already-resolved gates.

        Lazy expiry fires on the get() touch, so an elapsed window surfaces
        here exactly like an unknown id — silent, toward cancel (PRD §6).
        """
        return HTTPException(
            status_code=404,
            detail="approval gate not found or no longer active",
        )

    def live_gate_or_404(gate_id: str) -> ApprovalGate:
        gate = approval_store.get(gate_id)
        if gate is None or gate.state != PROPOSED:
            raise gate_gone()
        return gate

    def replay_and_report(
        gate: ApprovalGate, speak: bool = True, device: Optional[str] = None
    ) -> dict:
        """Executes the frozen action and reports the outcome.

        This is THE approve execution (AC6 — exactly once, guaranteed by
        the store's approve-once resolve): the replay rides the exact path
        a live tool call would take — ``dispatch(gate.tool, ...)`` with the
        frozen args, so sanitization and error handling match the ungated
        flow; then the model reports the completion through the normal
        loop entry and the answer is shaped like /ask. ``device`` rides
        the switch replay's audit line (who approved is who switched).
        """
        if gate.tool == CREATE_SESSION:
            return _replay_create_and_report(gate, speak)
        if gate.tool == RESUME_SESSION:
            return _replay_resume_and_report(gate, speak)
        if gate.tool == STOP_AGENT:
            return _replay_stop_and_report(gate, speak)
        if gate.tool == SWITCH_MODEL:
            return _replay_switch_model_and_report(gate, speak, device)
        target = tools.resolve_target(gate.action.pane_id)
        tool_result = tools.dispatch(
            SEND_TO_SESSION,
            {"text": gate.action.text, "timeout_ms": gate.action.timeout_ms},
            target=target,
        )
        report_prompt = (
            f"The approved prompt was delivered to {gate.action.agent or 'the agent'} "
            f"(pane {gate.action.pane_id or 'unknown'}). Tool result:\n\n{tool_result}\n\n"
            "Report the outcome to the user in one or two short spoken sentences. "
            'If the tool result status is "timeout" or "stalled": the message WAS '
            "delivered and the agent is still working on it — say that, and do NOT "
            "offer to resend or retry (it would duplicate the prompt). "
            'Only "blocked" means the message did not go through.'
        )
        try:
            result = get_llm().ask(
                report_prompt,
                session_id=gate.session_id,
                pane_id=gate.action.pane_id,
            )
        except BrainLLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return shape_ask_response(result, speak=speak)

    def _replay_stop_and_report(gate: ApprovalGate, speak: bool = True) -> dict:
        """Approve execution for stop gates (S12): the frozen interrupt
        runs against the exact pane the gate named, then the model
        reports. A refusal outcome (unknown harness, mux failure) is
        reported as what it is — the turn was NOT stopped."""
        stopped = tools.stop_pane(gate.action.pane_id or "")
        report_prompt = (
            f"The approved interrupt ran on {gate.action.agent or 'the agent'} "
            f"(pane {gate.action.pane_id or 'unknown'}). Result:\n\n"
            f"{stopped['outcome']}"
            + (f" ({stopped['detail']})" if stopped.get("detail") else "")
            + ".\n\nReport the outcome to the user in one or two short "
            "spoken sentences. Only 'stopped' means the turn was "
            "interrupted; anything else means it was NOT — say that. "
            "'dialog_open' says the agent was waiting at a dialog — tell "
            "the user there is an open dialog and they must answer it "
            "first («hay un diálogo abierto; respóndelo primero»; "
            "\"There's an open dialog; answer it first.\") and never "
            "offer to interrupt again, "
            "'idle' says there was no running turn at all, and "
            "'unverified'/'unknown' say the stop was not confirmed — "
            "report exactly what the outcome says."
        )
        try:
            result = get_llm().ask(
                report_prompt,
                session_id=gate.session_id,
                pane_id=gate.action.pane_id,
            )
        except BrainLLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return shape_ask_response(result, speak=speak)

    def _replay_create_and_report(gate: ApprovalGate, speak: bool = True) -> dict:
        """Approve execution for create gates: dispatch the frozen panel
        spec (no target — the tool creates its own pane), then report.

        S5/S7: an approved creation points the CALL at the new panel —
        the same shared selection a chip tap publishes — and the
        response carries ``switch_pane`` so the approving client applies
        it locally too. A failed creation (tool error) switches nothing."""
        tool_result = tools.dispatch(
            CREATE_SESSION,
            {
                "agent_kind": gate.action.agent_kind or "",
                "title": gate.action.title or "",
                "task": gate.action.task or "",
                "cwd": gate.action.cwd or "",
            },
        )
        created = getattr(tools, "last_created", None)
        created = created() if callable(created) else None
        if created is not None:
            call_context_store.select(created.pane_id)
        report_prompt = (
            f"The approved panel creation ran: agent kind "
            f"{gate.action.agent_kind or 'unknown'}, title "
            f"{gate.action.title or 'unknown'}. Tool result:\n\n{tool_result}\n\n"
            "Report the outcome to the user in one or two short spoken sentences. "
            "The tool result names the created tab/pane ids and whether the task "
            "was delivered."
        )
        try:
            result = get_llm().ask(
                report_prompt,
                session_id=gate.session_id,
                pane_id=created.pane_id if created is not None else None,
            )
        except BrainLLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        response = shape_ask_response(result, speak=speak)
        if created is not None:
            response["switch_pane"] = {
                "pane_id": created.pane_id,
                "agent": created.agent,
                "title": created.title or "",
            }
        return response

    def _replay_resume_and_report(gate: ApprovalGate, speak: bool = True) -> dict:
        """Approve execution for resume gates (parity-f7c S3): dispatch
        the frozen (harness, session_id) — the pane's cwd is re-derived
        from the transcript store at dispatch, never trusted from the
        frozen gate — then report and switch the call to the reopened
        panel, exactly like a create gate."""
        tool_result = tools.dispatch(
            RESUME_SESSION,
            {
                "harness": gate.action.agent_kind or "",
                "session_id": gate.action.task or "",
            },
        )
        created = getattr(tools, "last_created", None)
        created = created() if callable(created) else None
        if created is not None:
            call_context_store.select(created.pane_id)
        report_prompt = (
            f"The approved session resume ran: harness "
            f"{gate.action.agent_kind or 'unknown'}, session id "
            f"{gate.action.task or 'unknown'}. Tool result:\n\n{tool_result}\n\n"
            "Report the outcome to the user in one or two short spoken sentences. "
            "The tool result names the reopened tab/pane ids and the folder."
        )
        try:
            result = get_llm().ask(
                report_prompt,
                session_id=gate.session_id,
                pane_id=created.pane_id if created is not None else None,
            )
        except BrainLLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        response = shape_ask_response(result, speak=speak)
        if created is not None:
            response["switch_pane"] = {
                "pane_id": created.pane_id,
                "agent": created.agent,
                "title": created.title or "",
            }
        return response

    def _replay_switch_model_and_report(
        gate: ApprovalGate, speak: bool = True, device: Optional[str] = None
    ) -> dict:
        """Approve execution for switch gates (parity-f7d S3): the frozen
        (pane, model) runs through the guarded picker choreography, the
        outcome is audited as ``model.switch`` — the model NAME is
        metadata, not content; nothing beyond it rides the line — and
        the model reports. A refused outcome (ambiguous name, picker
        that never appeared, drift) is reported as what it is: the
        model was NOT switched."""
        result = tools.switch_model(gate.action.pane_id or "", gate.action.task or "")
        audit_log.record({
            "action": "model.switch",
            "pane_id": gate.action.pane_id,
            "device": device,
            "detail": {
                "model": gate.action.task or "",
                "outcome": result.get("outcome", ""),
                "reason": result.get("reason", ""),
            },
        })
        outcome = result.get("outcome", "")
        report_prompt = (
            f"The approved model switch ran on {gate.action.agent or 'the agent'} "
            f"(pane {gate.action.pane_id or 'unknown'}) targeting "
            f"{gate.action.task or 'unknown'}. Result:\n\n{outcome}"
            + (f" ({result.get('reason', '')})" if result.get("reason") else "")
            + ".\n\nReport the outcome to the user in one or two short spoken "
            "sentences. Only 'switched' means the model changed; anything "
            "else means it did NOT — say that."
        )
        try:
            reported = get_llm().ask(
                report_prompt,
                session_id=gate.session_id,
                pane_id=gate.action.pane_id,
            )
        except BrainLLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return shape_ask_response(reported, speak=speak)

    @app.get("/approval/current")
    def approval_current(session_id: Optional[str] = None) -> dict:
        """The session's live gate or ``{approval: null}`` — reload
        recovery for the PWA (PRD §5). Same session-id source as /ask:
        absent id normalizes to the default session.

        In a crew (S7) a lead with no local gate asks the fresh peers:
        the first live REMOTE gate comes back tagged with its ``host``
        and its id is indexed so the decision routes forward to the
        owner — the gate is never resolved locally."""
        gate = approval_store.current(session_id)
        approval = (
            approval_payload(gate, cfg.approval_timeout_s) if gate is not None else None
        )
        if approval is None and crew_gateway is not None:
            try:
                remote = crew_gateway.remote_current_gate()
            except Exception:  # noqa: BLE001 — crew probing never 500s here
                logger.warning("crew approval probe failed", exc_info=True)
                remote = None
            if remote is not None:
                payload, host = remote
                approval = dict(payload)
                approval["host"] = host
        return {"approval": approval}

    @app.post("/ask")
    async def ask(request: Request, body: TextRequest) -> dict:
        """One conversational turn, watched for client disconnect (FR-06).

        The whole turn body runs in the executor exactly as it did when
        this endpoint was sync (Starlette's threadpool worker); this
        coroutine only adds the disconnect watch around it. The abort
        signal is REQUEST-scoped and separate from the speech job's
        cancel event: /speech/{id}/cancel mid-flight keeps the VS1.3
        contract (full textual answer, cancelled speech), while a dead
        connection stops the ACTUAL LLM/TTS work — the provider loop
        checks the event before every round, tool and store write.
        """
        if body.conversation and body.speech_request_id is None:
            raise HTTPException(status_code=422, detail="conversation requires speech_request_id and speech_cancel_token")
        # Speech admission (VS1.1) precedes EVERY side effect: malformed
        # ids and duplicate actives fail fast, and the job sits in
        # waiting_llm before the LLM loop starts so a cancel can land
        # while the model is still thinking.
        job, degraded = _admit_speech_job(body, speech_jobs)
        # Voice-channel traceability (doc 02 §3): exactly one line per
        # accepted turn, with the utterance LENGTH and the target pane —
        # never the transcript (same rule as the stt route).
        audit_log.record({
            "action": "ask",
            "pane_id": body.pane_id,
            "session_id": body.session_id,
            "device": audit_device(request),
            "detail": {"chars": len(body.text)},
        })
        disconnect_event = threading.Event()

        def run_turn() -> dict:
            # Queued-worker guard (S7): the disconnect may already have
            # been observed while this executor task sat queued behind a
            # saturated pool. A turn whose client is gone before it even
            # starts must not open — no reset, no gate retirement, no
            # provider round.
            if disconnect_event.is_set():
                if job is not None:
                    _mark_phase_quietly(speech_jobs, job.id, PHASE_CANCELLED)
                raise HTTPException(
                    status_code=499, detail="client disconnected during ask"
                )
            if body.reset:
                store.reset(body.session_id)
            # Turn opening vs the session's live gate (PRD §4 + S13):
            # deliberate new work retires the unanswered gate exactly as
            # always — but a VOICE DECISION the approval lexicon
            # recognizes («adelante», «no», a replace intent — never a
            # model guess) aimed at a gate another client opened after
            # this one's context snapshot re-explains that gate instead
            # of discarding it. The decision is atomic under the store's
            # lock (begin_turn), so no interleaved ask can slip between
            # the check and the retirement.
            decision_intent = resolve_utterance(body.text) in (
                OUTCOME_APPROVE, OUTCOME_REJECT, OUTCOME_REPLACE_INTENT,
            )
            pending = approval_store.begin_turn(body.session_id, decision_intent)
            if pending is not None:
                return _pending_gate_turn(pending, body, job, degraded)
            # W3-P1 streaming producer (None unless this turn streams).
            # Created BEFORE llm.ask so its sentence sink is live while
            # the model is still generating — synthesis starts at the
            # first complete sentence boundary, not after the answer.
            streaming_producer = None
            try:
                # Inside the guarded zone: get_llm() itself raises
                # BrainLLMError (missing GLM_API_KEY) and must keep
                # mapping to the same 503 as any turn failure.
                llm = get_llm()
                # takes_cancel_event marker (same convention as the TTS
                # seam): the real BrainLLM opts into the disconnect
                # event; classic 3-arg doubles keep their exact legacy
                # call shape.
                ask_kwargs = (
                    {"cancel_event": disconnect_event}
                    if getattr(llm, "takes_cancel_event", False)
                    else {}
                )
                # T3-fu: the authenticated device rides the turn as a
                # structural parameter so voice audit lines attribute it.
                # Passed only when it resolved — legacy ask doubles keep
                # their exact call shape on unpaired channels.
                turn_device = audit_device(request)
                if turn_device:
                    ask_kwargs["device"] = turn_device
                # W3-P1 (same marker convention): only a sink-capable LLM
                # streams. A registry-degraded turn has no job to stage
                # segments into and keeps the legacy text-only shape.
                if (
                    body.conversation
                    and job is not None
                    and getattr(llm, "takes_sentence_sink", False)
                ):
                    streaming_producer = StreamingSentenceSpeechProducer(
                        cfg, speech_jobs, job, speak_answer
                    )
                    job.segments = streaming_producer.buffer
                    job.producer = streaming_producer
                    streaming_producer.start()
                    ask_kwargs["sentence_sink"] = streaming_producer.enqueue
                result = llm.ask(
                    body.text,
                    session_id=body.session_id,
                    pane_id=body.pane_id,
                    **ask_kwargs,
                )
            except TurnCancelled:
                # Only the disconnect watch sets that event: the turn is
                # abandoned. Converge the job on cancelled — abandon's
                # request_cancel may have landed first; quiet either way.
                if streaming_producer is not None:
                    streaming_producer.abort()
                if job is not None:
                    _mark_phase_quietly(speech_jobs, job.id, PHASE_CANCELLED)
                raise HTTPException(
                    status_code=499, detail="client disconnected during ask"
                )
            except BrainLLMError as exc:
                if streaming_producer is not None:
                    streaming_producer.abort()
                if job is not None:
                    # The turn died before shaping: failed is terminal, so the
                    # id frees for the client's retry instead of sticking.
                    # Quiet mark: a concurrent disconnect-cancel may have
                    # landed the terminal phase first.
                    _mark_phase_quietly(speech_jobs, job.id, PHASE_FAILED)
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            # Post-answer disconnect check (S7): the answer existed, but
            # the client is already gone — the re-dispatched whole
            # utterance must not find a phantom persisted turn, and the
            # grace window below must not hand a dead connection a
            # response nobody can read. This is the turn's COMMIT
            # BOUNDARY: the staged ring pair is aborted (it never
            # landed, so NOTHING is evicted — not even at full
            # capacity), the gate this turn proposed is retired by
            # identity, and nothing further persists. Past this check
            # the turn is committed everywhere and a later disconnect
            # never un-commits it.
            if disconnect_event.is_set():
                staged = result.get("ring_commit")
                if staged is not None:
                    staged.abort()  # the ring keeps exactly what it had
                opened = result.get("approval")
                if opened is not None:
                    approval_store.cancel_proposed(
                        opened.gate_id, expected_revision=opened.revision
                    )
                if streaming_producer is not None:
                    streaming_producer.abort()
                if job is not None:
                    _mark_phase_quietly(speech_jobs, job.id, PHASE_CANCELLED)
                raise HTTPException(
                    status_code=499, detail="client disconnected during ask"
                )
            # Land the staged ring pair (L34): the lock-held commit is
            # the memory-side half of the boundary — bounded eviction of
            # the oldest messages happens HERE, only for an accepted
            # turn — and the history rows follow immediately, so ring
            # and SQLite agree on both sides of this line.
            staged = result.get("ring_commit")
            if staged is not None:
                staged.commit()
            # Persist the turn exactly once, mirroring the ring (raw question
            # + raw answer — the approval closer is response shaping, not
            # content). The seam is deliberately HERE, not inside llm.ask:
            # the approve replay also calls llm.ask with a synthetic report
            # prompt, and that must never enter the call history.
            history.append("user", body.text, call_id=active_call.get("call_id"))
            history.append("assistant", result.get("answer") or "", call_id=active_call.get("call_id"))
            # S14 spoken-approval binding: when the gate-opening turn
            # carried a speech identity, THAT job is the explanation a
            # later spoken «adelante» must prove (complete delivery, not
            # a first sentence). The bind states the revision it
            # explained, so a PATCH racing the response leaves the gate
            # unbound instead of mis-binding the revised action.
            # Legacy text turns leave it unbound.
            opened = result.get("approval")
            if opened is not None and job is not None:
                approval_store.bind_explanation(
                    opened.gate_id, job.id, expected_revision=opened.revision
                )
            if job is None and degraded is None:
                # Legacy turn: no registry interaction, no speech key —
                # byte-comparable with the pre-speech surface.
                return shape_ask_response(result)
            if degraded is not None:
                # Registry full: text-only degraded. Answer and history behave
                # exactly as always; audio is skipped because an unregistered
                # render could never be cancelled.
                response = shape_ask_response(result, speak=False)
                response["speech"] = {"status": "degraded", "reason": degraded}
                return response
            if job.cancel_requested:
                # Cancel landed mid-flight: it touches ONLY speech — the
                # textual answer and history are returned exactly as always.
                _mark_phase_quietly(speech_jobs, job.id, PHASE_CANCELLED)
                response = shape_ask_response(result, speak=False)
                response["speech"] = {"id": job.id, "status": job.phase}
                return response
            if body.conversation:
                if streaming_producer is not None:
                    # W3-P1 streaming turn: the producer was started
                    # BEFORE llm.ask and the sentences already reached
                    # synthesis during generation. Close the stream —
                    # the approval closer rides as the final spoken
                    # sentence so the gate question keeps the exact
                    # batch-path wording — then shape the response from
                    # the producer's ACTUAL progress. A bounded wait
                    # lets a fast render carry audio_url in the
                    # response; a slow one never wedges the turn, /next
                    # (VS2.5) serves the segment later.
                    closer = None
                    if result.get("approval") is not None:
                        closer = locale_approval_closer(call_context_store.locale())
                    streaming_producer.finish(closer)
                    streaming_producer.wait_first_segment(FIRST_SEGMENT_WAIT_S)
                    broken = _next_terminal_broken(job.phase)
                    response = shape_ask_response(result, speak=False)
                    response["audio_url"] = (
                        None if broken else streaming_producer.first_audio_url
                    )
                    response["speech"] = {
                        "id": job.id,
                        # "delivering" is the contract's dispatch literal
                        # (T5): active or already-complete jobs stream
                        # through /next; only a BROKEN terminal phase
                        # (cancel/failed/degraded) is reported verbatim.
                        "status": job.phase if broken else "delivering",
                        "first_seq": 0,
                        "first_is_final": (
                            False if broken else streaming_producer.is_final_first()
                        ),
                        # PRD-02/FR-07 improvement timings (ms from turn
                        # start; -1 when the stage never ran).
                        "first_sentence_ms": streaming_producer.first_sentence_ms(),
                        "first_segment_ms": streaming_producer.first_segment_ms(),
                    }
                    return response
                producer = SentenceSpeechProducer(
                    cfg, speech_jobs, job, speakable_answer(result), speak_answer,
                )
                job.segments = producer.buffer
                job.producer = producer
                producer.start()
                response = shape_ask_response(result, speak=False)
                response["audio_url"] = producer.first_audio_url
                response["speech"] = {
                    "id": job.id, "status": "delivering" if producer.first_audio_url else job.phase,
                    "first_seq": 0,
                    "first_is_final": len(producer._sentences) == 1,
                }
                return response
            # Identified, non-degraded, non-cancelled turn (VS2.4): pick the
            # speech path per contract tts-brain-v2.md — the probe is cached
            # per tts_bin, so this adds one host check per binary, not per
            # turn.
            path, reason = choose_speech_path(cfg)
            if path == "segmented":
                # ASYNC segmented dispatch: the response returns right after
                # the LLM while a per-job producer thread drives the host
                # subprocess (render → segment moves → bounded staging).
                producer = SegmentedSpeechProducer(
                    cfg, speech_jobs, job, speakable_answer(result)
                )
                job.segments = producer.buffer
                job.producer = producer
                producer.start()
                response = shape_ask_response(result, speak=False)
                # "delivering" is the LITERAL contract dispatch status (T5),
                # NOT an echo of the job's phase — internally the job rides
                # rendering→delivering inside the registry while segments
                # stream; /next (VS2.5) serves them from the registry.
                # audio_url stays None: segments arrive via /next, never as
                # one full file on this path.
                response["speech"] = {"id": job.id, "status": "delivering"}
                return response
            _mark_phase_quietly(speech_jobs, job.id, PHASE_RENDERING)
            response = shape_ask_response(result, cancel_event=job.cancel_event)
            # speak_answer is fail-soft: a missing audio_url on a turn that
            # had an answer means the render threw. WHICH throw decides the
            # terminal phase honestly (VS1.3): audio won → complete; no
            # audio + a cancel mark → cancelled (the abort landed mid-render
            # — or raced the render, which the audio branch resolved first);
            # any other render failure → failed.
            if response.get("audio_url"):
                _mark_phase_quietly(speech_jobs, job.id, PHASE_COMPLETE)
            elif job.cancel_requested:
                _mark_phase_quietly(speech_jobs, job.id, PHASE_CANCELLED)
            else:
                _mark_phase_quietly(speech_jobs, job.id, PHASE_FAILED)
            # v1-only host (or failed probe) on an identified turn: the
            # legacy full-file flow above stays EXACTLY as-is, plus the
            # contract's VISIBLE degradation marker — the textual answer is
            # never blocked (tts-brain-v2.md, Negotiation).
            response["speech"] = {"id": job.id, "status": job.phase, "degraded": reason}
            return response

        future = asyncio.get_running_loop().run_in_executor(None, run_turn)
        while True:
            done, _ = await asyncio.wait(
                {future}, timeout=ASK_DISCONNECT_POLL_S
            )
            if done:
                return future.result()
            if await request.is_disconnected():
                break
        # The connection died mid-turn: stop the ACTUAL work. The event
        # aborts the provider loop at its next cooperative check, and the
        # speech job dies through the ONE existing cancel path
        # (token-verdict, idempotent) so renders and producers observe
        # the same cancel any explicit /speech cancel produces.
        disconnect_event.set()
        if job is not None:
            speech_jobs.request_cancel(
                job.id, body.speech_cancel_token, body.session_id
            )
        logger.info(
            "ask abandoned: client disconnected (%s)",
            f"speech job {job.id}" if job is not None else "legacy turn",
        )
        try:
            # Bounded grace for the worker to land its cooperative abort;
            # after that the turn is discarded — nobody can read it. A
            # returned connection closing NORMALLY never reaches here:
            # the watch ends with run_turn, and the intentionally
            # background remainder producer (conversation mode) lives on.
            return await asyncio.wait_for(
                asyncio.shield(future), timeout=ASK_CANCEL_GRACE_S
            )
        except asyncio.TimeoutError:
            future.add_done_callback(_log_abandoned_turn)
            raise HTTPException(
                status_code=499, detail="client disconnected during ask"
            )
        except Exception as exc:  # noqa: BLE001 — the turn ended after abandon
            logger.info("abandoned ask turn outcome: %r", exc)
            raise HTTPException(
                status_code=499, detail="client disconnected during ask"
            )

    @app.post("/speech/{speech_request_id}/cancel")
    def speech_cancel(speech_request_id: str, body: SpeechCancelRequest) -> dict:
        """Honest, idempotent speech cancel (VS1.3).

        The registry returns a verdict; this maps it to the wire:
        forbidden → 403, unknown → 200 ``unknown-or-expired`` (a purged,
        retention-expired job answers EXACTLY like a never-seen id —
        same shape, same code path, no enumeration), already-terminal →
        200 ``already-complete``, cancelled → 200 ``cancelled``.
        Repeated cancels converge: while the job is still active the
        verdict stays ``cancelled`` (Event.set is idempotent); once
        terminal it is ``already-complete``. Only verdicts are logged
        or returned — the capability token never appears anywhere.
        """
        verdict = speech_jobs.request_cancel(
            speech_request_id, body.speech_cancel_token, body.session_id
        )
        if verdict == "forbidden":
            raise HTTPException(status_code=403, detail="forbidden")
        status = {
            "unknown": "unknown-or-expired",
            "already-terminal": "already-complete",
            "cancelled": "cancelled",
        }[verdict]
        return {"status": status}

    @app.get("/speech/{speech_request_id}/next")
    def speech_next(
        speech_request_id: str,
        after: int = -1,
        ack: int = -1,
        session_id: Optional[str] = None,
    ) -> dict:
        """Dual-watermark long-poll segment transport (VS2.5, design T5).

        ``after`` is the consumption cursor — the endpoint serves seq
        ``after+1`` and nothing else, so a served (and surely acked)
        seq can never be re-served and dedup is inherent. ``ack`` is
        the playback watermark: capacity is released ONLY by a valid
        monotone ack (an equal re-poll is idempotent and releases
        nothing); any violation — ``ack > after``, ``ack < -1``, or
        ``ack < job.ack_watermark`` — is a TYPED 422, never silent.

        Active jobs with nothing ready long-poll up to
        SPEECH_NEXT_HOLD_S (module constant, read at use time); a job
        that went terminal answers its status IMMEDIATELY (T5: next()
        returns the state, never a silent skip). A connection-level
        abort cancels NOTHING — only POST /speech/{id}/cancel may end a
        job; a vanished consumer is reclaimed later, visibly, by the
        lazy sweep at entry.
        """
        sweep_unconsumed(speech_jobs)
        job = speech_jobs.get(speech_request_id)
        if job is None:
            # Unknown id: honest 404, no enumeration of live vs purged.
            raise HTTPException(status_code=404, detail="speech job not found")
        if (
            session_id is not None
            and job.session_id is not None
            and session_id != job.session_id
        ):
            # Session ROUTING (PRD 02 §2C), not a new auth scheme: a
            # mismatched session gets the unknown-id 404 — same shape.
            raise HTTPException(status_code=404, detail="speech job not found")
        with _SPEECH_NEXT_ACK_LOCK:
            if not (-1 <= ack <= after) or ack < job.ack_watermark:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": "invalid-ack",
                        "ack": ack,
                        "after": after,
                        "job_ack": job.ack_watermark,
                    },
                )
            if ack > job.ack_watermark:
                # Monotone progress: advance the watermark and release
                # ONLY here (equal/idempotent re-polls release nothing).
                job.ack_watermark = ack
                if job.segments is not None:
                    job.segments.ack_upto(ack)
        buffer = job.segments  # None on every non-segmented path
        want = after + 1
        deadline = time.monotonic() + _speech.SPEECH_NEXT_HOLD_S
        while True:
            staged = buffer.snapshot() if buffer is not None else []
            segment = next((seg for seg in staged if seg["seq"] == want), None)
            if segment is not None and not _next_terminal_broken(job.phase):
                return {
                    "seq": want,
                    "audio_url": f"/audio/{segment['file']}",
                    # Final ONLY when this is the last staged seq AND the
                    # job finished complete (an active job always has a
                    # "maybe more coming" answer).
                    "is_final": (
                        job.phase == PHASE_COMPLETE
                        and want == max(seg["seq"] for seg in staged)
                    ),
                    "mime": "audio/mpeg",
                }
            if is_terminal_phase(job.phase):
                # Terminal answers immediately, no hold: broken jobs
                # never serve new segments; a complete job with every
                # segment consumed reports its terminal status.
                return {"wait": True, "status": job.phase}
            if time.monotonic() >= deadline:
                return {"wait": True}
            time.sleep(_speech.SPEECH_NEXT_POLL_S)

    @app.post("/pane/reply")
    def pane_reply(request: Request, body: PaneReplyRequest) -> dict:
        """Delivers a user-typed reply straight to one exact pane, VERIFIED.

        No LLM and no approval gate: the text is the user's own keyboard
        input. The pane must exist (an unknown one is a 404, never
        redirected); a pane already waiting at a dialog is a 409 — herdr
        refuses that prompt before writing any input — and any herdr
        failure is a 502.

        S12 adds the read-back: the screen read before and after the send
        classifies what the terminal actually did, and every response
        gains a ``receipt`` (closed outcome set). The receipt never
        re-sends text: a ``typed_not_submitted`` draft is finished with
        the dedicated submit/discard routes below. ``steer`` asks to
        inject into a RUNNING turn and is refused (422) for harnesses
        outside the steer table — the plain reply stays the only default.
        A remote crew pane (``<host>:<pane>``) proxies to its owner's
        /crew/v1/reply — ``steer`` included, and a peer that cannot
        honor it (an owner predating the field, or its own
        unsupported_steer verdict) answers the SAME canonical 422 a
        local non-steerable pane gets, never a silent ordinary send.
        The owner's receipt evidence is recorded HERE as a lead-side
        receipt (parity wave 2, S1): an id and a tracker the PWA can
        follow, with Submit/Discard forwarded to the owner where the
        draft lives. The write is audited with the owner's REAL outcome.
        parity-f7g: a receipt outcome of ``sent``/``effective``/
        ``unknown`` starts one send tracker keyed by the receipt id.
        """
        crew_peer = crew_remote_peer(body.pane_id)
        if crew_peer is not None:
            _, remote_id = split_pane_id(body.pane_id)
            try:
                result = crew_call(
                    crew_peer,
                    lambda client: client.reply(
                        remote_id, body.text, steer=body.steer
                    ),
                    op="reply",
                )
            except HTTPException as exc:
                # A steer a remote owner cannot honor is refused with
                # the SAME canonical refusal a local non-steerable pane
                # gets — it is never retried as an ordinary send. 400 is
                # an owner predating the steer field (its dispatcher
                # rejects the unknown kwarg); 422 is the owner's own
                # unsupported_steer verdict.
                if body.steer and exc.status_code in (400, 422):
                    raise HTTPException(
                        status_code=422, detail=STEER_REFUSAL_DETAIL,
                    ) from exc
                raise
            payload = result if isinstance(result, dict) else {}
            # The owner's receipt evidence (its verified read-back,
            # masked on its side) becomes a LEAD-side receipt: an id and
            # a tracker the PWA can follow, with the host-qualified pane
            # id every remote surface speaks.
            receipt_fields = payload.get("receipt")
            receipt = None
            if isinstance(receipt_fields, dict) and receipt_fields.get("outcome"):
                receipt = receipt_store.record(
                    body.pane_id,
                    receipt_fields["outcome"],
                    detail=receipt_fields.get("detail", ""),
                    text_hint=receipt_fields.get("text_hint", ""),
                    line_hint=receipt_fields.get("line_hint", ""),
                )
            if receipt is not None and receipt["outcome"] in TRACKED_OUTCOMES:
                send_tracker.start(
                    receipt["id"],
                    body.pane_id,
                    receipt["outcome"],
                    sent_at=receipt["created_at"],
                    pane_status=(
                        watcher.last_known_status(body.pane_id)
                        if hasattr(watcher, "last_known_status") else None
                    ),
                )
            # The audit carries the peer's REAL outcome (S1: a peer 200
            # whose receipt says typed_not_submitted is not a
            # ``delivered``), plus the steer flag and the actionable
            # receipt id the local route records.
            outcome = (
                receipt["outcome"] if receipt is not None else "delivered"
            )
            detail = {"outcome": outcome, "text": body.text, "crew": True}
            if body.steer:
                detail["steer"] = True
            if receipt is not None and receipt["outcome"] in (
                "typed_not_submitted", "refused", "unknown"
            ):
                detail["receipt"] = {
                    "id": receipt["id"], "outcome": receipt["outcome"],
                }
            audit_log.record({
                "action": "pane.reply",
                "pane_id": body.pane_id,
                "device": audit_device(request),
                "detail": detail,
            })
            if outcome in ("delivered", "sent", "effective"):
                # POST-14: the owner accepted the send — the line is in.
                sent_log.record(
                    "reply", body.pane_id, audit_device(request), body.text
                )
            if receipt is not None:
                return {
                    "ok": bool(payload.get("ok", True)),
                    "pane_id": body.pane_id,
                    "receipt": receipt,
                }
            # Legacy owner double without receipt evidence: the exact
            # verbatim passthrough this route has always answered.
            return result if isinstance(result, dict) else {"ok": True}
        verified = getattr(tools, "verified_reply_to_pane", None)
        if verified is not None:
            result = verified(body.pane_id, body.text, steer=body.steer)
        else:
            # Pre-S12 tool doubles (the same hasattr convention as
            # attach_consult): no read-back exists and steer — a
            # capability those surfaces cannot vouch for — is refused.
            if body.steer:
                raise HTTPException(
                    status_code=422,
                    detail=STEER_REFUSAL_DETAIL,
                )
            result = tools.reply_to_pane(body.pane_id, body.text)
            # A pre-S12 double models the pre-S12 surface: legacy
            # envelope, legacy body — no receipt key is added.
        outcome = result["outcome"]
        receipt_fields = result.get("receipt")
        receipt = None
        if receipt_fields is not None:
            receipt = receipt_store.record(
                body.pane_id,
                receipt_fields["outcome"],
                detail=receipt_fields["detail"],
                text_hint=receipt_fields["text_hint"],
                line_hint=receipt_fields.get("line_hint", ""),
            )
        if receipt is not None and receipt["outcome"] in TRACKED_OUTCOMES:
            # parity-f7g S1: one tracker per receipt follows the send to
            # its outcome. ``effective`` is born terminal (done); the
            # watcher's poll drives everything in flight. The pane's
            # last-known status rides along as the SEND-TIME status the
            # S1 evidence rule measures transitions from (a pre-existing
            # ``done`` Herdr keeps until the pane is viewed is not
            # completion evidence).
            send_tracker.start(
                receipt["id"],
                body.pane_id,
                receipt["outcome"],
                sent_at=receipt["created_at"],
                pane_status=(
                    watcher.last_known_status(body.pane_id)
                    if hasattr(watcher, "last_known_status") else None
                ),
            )
        # The pane.reply audit line keeps its pinned shape for the plain
        # reply ({"outcome", "text"}); the S12 additions ride along only
        # when they carry NEW facts — a steer is a different send, and a
        # draft that needs follow-up names the receipt the phone holds.
        detail = {"outcome": outcome, "text": body.text}
        if body.steer:
            detail["steer"] = True
        if receipt is not None and receipt["outcome"] in (
            "typed_not_submitted", "refused", "unknown"
        ):
            detail["receipt"] = {"id": receipt["id"], "outcome": receipt["outcome"]}
        audit_log.record({
            "action": "pane.reply",
            "pane_id": body.pane_id,
            "device": audit_device(request),
            "detail": detail,
        })
        if outcome == "delivered" and not (
            receipt is not None and receipt["outcome"] == "typed_not_submitted"
        ):
            # POST-14: only a line the terminal actually took — a
            # typed-not-submitted draft is a receipt card, not a send.
            sent_log.record(
                "reply", body.pane_id, audit_device(request), body.text
            )
        if outcome == "unsupported_steer":
            raise HTTPException(
                status_code=422,
                detail=STEER_REFUSAL_DETAIL,
            )
        if outcome == "delivered":
            if receipt is not None and receipt["outcome"] == "typed_not_submitted":
                # Typed, but the terminal never took it: NOT ok — the
                # phone keeps the composer's receipt card with Submit/
                # Discard instead of clearing it as sent.
                return {"ok": False, "pane_id": body.pane_id, "receipt": receipt}
            if receipt is None:
                # Legacy tool double: legacy body, byte for byte.
                return {"ok": True, "pane_id": body.pane_id}
            return {"ok": True, "pane_id": body.pane_id, "receipt": receipt}
        if outcome == "blocked":
            raise HTTPException(
                status_code=409,
                detail=(
                    "El agente está esperando en un diálogo: respóndele con "
                    "teclas desde la terminal, no acepta texto escrito."
                ),
            )
        status = 404 if outcome == "unknown_pane" else 502
        raise HTTPException(
            status_code=status,
            detail=result.get("detail") or "No se pudo entregar la respuesta.",
        )

    @app.get("/pane/receipts")
    def pane_receipts(
        pane_id: Optional[str] = Query(default=None, max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """The pane's recent send receipts, newest first (S12).

        Read-only and bounded like every receipt surface: an optional
        ``pane_id`` filters, no parameter lists everything the in-memory
        store still holds. No text ever travels — the receipt carries
        the outcome, a masked detail and a masked text tail.

        parity-f7g S4 (additive): a receipt whose send is/was tracked
        gains a ``track`` object (state, elapsed, activity, error).
        Receipts without trackers — the pre-f7g universe — serialize
        exactly as before, byte for byte."""
        receipts = receipt_store.list(pane_id)
        for receipt in receipts:
            track = send_tracker.snapshot(receipt["id"])
            if track is not None:
                receipt["track"] = track
        return {"pane_id": pane_id, "receipts": receipts}

    def _live_typed_receipt_or_error(receipt_id: str) -> dict:
        """The receipt a submit/discard may act on, or its HTTP error.

        Only a ``typed_not_submitted`` receipt is actionable: any other
        outcome is a 409 (the draft is gone — finished, discarded or
        never typed), an unknown id a 404."""
        receipt = receipt_store.get(receipt_id)
        if receipt is None:
            raise HTTPException(
                status_code=404, detail="recibo no encontrado"
            )
        if receipt["outcome"] != "typed_not_submitted":
            raise HTTPException(
                status_code=409,
                detail=(
                    "Ese recibo ya no tiene un texto pendiente de enviar "
                    f"(estado: {receipt['outcome']})."
                ),
            )
        return receipt

    def _resolve_receipt_and_audit(
        request: Request, action: str, receipt: dict, result: dict
    ) -> dict:
        """Applies one submit/discard result to its receipt, audited.

        A key failure is a 502 with the receipt UNTOUCHED (nothing was
        written); every other outcome resolves the receipt — ``sent`` /
        ``discarded`` on success, ``typed_not_submitted`` when the echo
        survived (the card stays re-offerable), ``unknown`` when the
        screen could not be read. ``ok`` is true only for the resolved
        outcome the action wanted."""
        outcome = result["outcome"]
        if outcome == "error":
            audit_log.record({
                "action": action,
                "pane_id": receipt["pane_id"],
                "device": audit_device(request),
                "detail": {"id": receipt["id"], "outcome": outcome,
                           "reason": result.get("detail", "")},
            })
            raise HTTPException(
                status_code=502,
                detail=result.get("detail") or "No se pudo completar la acción.",
            )
        resolved = receipt_store.resolve(
            receipt["id"], outcome, detail=result.get("detail", "")
        )
        audit_log.record({
            "action": action,
            "pane_id": receipt["pane_id"],
            "device": audit_device(request),
            "detail": {"id": receipt["id"], "outcome": outcome},
        })
        return {
            "ok": outcome in ("sent", "discarded"),
            "pane_id": receipt["pane_id"],
            "receipt": resolved,
        }

    def _forward_receipt_followup(request: Request, action: str, receipt: dict):
        """Acts on one remote draft ON its owner (parity wave 2, S1).

        The lead-side receipt identifies the card, but the terminal and
        the draft live on the owner — its own handler runs the same
        tools the local routes run, against the same S2 binding. The
        owner's verdict resolves the receipt exactly as a local
        follow-up would; an owner predating the follow-up routes (its
        dispatcher answers 404) is a clear 502 with the receipt
        untouched. None means the pane was not remote."""
        peer = crew_remote_peer(receipt["pane_id"])
        if peer is None:
            return None
        _, remote_id = split_pane_id(receipt["pane_id"])
        hints = (receipt["text_hint"], receipt.get("line_hint", ""))
        try:
            payload = crew_call(
                peer,
                lambda client: (
                    client.receipt_submit(remote_id, *hints)
                    if action == "submit"
                    else client.receipt_discard(remote_id, *hints)
                ),
                op=f"receipt.{action}",
            )
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        "el peer del crew no admite completar este "
                        "borrador; termínalo desde su terminal."
                    ),
                ) from exc
            raise
        outcome = payload.get("outcome") if isinstance(payload, dict) else None
        if outcome not in CREW_FOLLOWUP_OUTCOMES[action]:
            raise HTTPException(
                status_code=502,
                detail="el peer del crew respondió un estado desconocido.",
            )
        return _resolve_receipt_and_audit(
            request, f"pane.receipt.{action}", receipt,
            {"outcome": outcome,
             "detail": payload.get("detail", "") if isinstance(payload, dict) else ""},
        )

    @app.post("/pane/receipt/{receipt_id}/submit")
    def pane_receipt_submit(request: Request, receipt_id: str) -> dict:
        """Presses Enter on one typed-but-not-submitted draft (S12).

        The ONE follow-up the receipt protocol allows: no text is ever
        re-sent (that would duplicate the draft) — only the commit key,
        then the same read-back decides the outcome. The receipt flips
        to ``sent`` when the echo left the input line, stays
        ``typed_not_submitted`` (re-offerable) when it did not. A draft
        on a remote crew pane is keyed ON its owner (parity wave 2, S1)
        with the same binding.
        """
        receipt = _live_typed_receipt_or_error(receipt_id)
        forwarded = _forward_receipt_followup(request, "submit", receipt)
        if forwarded is not None:
            return forwarded
        result = tools.submit_typed_text(
            receipt["pane_id"], receipt["text_hint"], receipt.get("line_hint", "")
        )
        return _resolve_receipt_and_audit(request, "pane.receipt.submit", receipt, result)

    @app.post("/pane/receipt/{receipt_id}/discard")
    def pane_receipt_discard(request: Request, receipt_id: str) -> dict:
        """Clears one typed draft with the safe key recipe (S12).

        ``esc`` for every harness: it never types a character and never
        executes anything — on chat TUIs it drops the draft. The receipt
        flips to ``discarded`` once the read-back sees the input line
        clean; a surviving echo keeps it ``typed_not_submitted``. A
        draft on a remote crew pane is cleared ON its owner (parity
        wave 2, S1) with the same binding.
        """
        receipt = _live_typed_receipt_or_error(receipt_id)
        forwarded = _forward_receipt_followup(request, "discard", receipt)
        if forwarded is not None:
            return forwarded
        result = tools.discard_typed_text(
            receipt["pane_id"], "", receipt["text_hint"], receipt.get("line_hint", "")
        )
        return _resolve_receipt_and_audit(request, "pane.receipt.discard", receipt, result)

    @app.post("/pane/stop")
    def pane_stop(request: Request, body: PaneStopRequest) -> dict:
        """Interrupts one pane's RUNNING turn (S12, S2).

        The interrupt key comes from the per-harness table (``esc`` for
        the claude/codex/opencode chat TUIs); a harness outside it is a
        422 — the brain refuses to guess an interrupt into a terminal it
        cannot reason about. Exact pane as everywhere (unknown = 404,
        never the focused fallback), keys ride the closed allowlist, and
        every attempt is audited.

        S2: the outcome is evidence, not the sent keys — the tools
        verdict checks the pane's state before the keys and the pane
        leaving its running state after them, so only a verified stop
        answers ``stopped``; every other outcome (dialog open, nothing
        running, unverified, unknown) rides the fail-closed branch below
        with its own truthful detail. When the store holds an
        actionable draft receipt for the pane, its masked text hint
        rides along so the stop can report whether that draft survived.

        S3: the dialog-open refusal keeps its zero-keys contract and
        names its reason explicitly — a stable ``reason:
        "dialog_open"`` field beside the truthful detail, so the PWA
        localizes the message instead of interpolating the raw Spanish
        detail. Every other refusal keeps the plain detail shape.
        """
        drafts = [
            r for r in receipt_store.list(body.pane_id)
            if r["outcome"] == "typed_not_submitted"
        ]
        draft_hint = drafts[0]["text_hint"] if drafts else ""
        draft_line = drafts[0].get("line_hint", "") if drafts else ""
        result = tools.stop_pane(body.pane_id, draft_hint, draft_line)
        outcome = result["outcome"]
        audit_log.record({
            "action": "pane.stop",
            "pane_id": body.pane_id,
            "device": audit_device(request),
            "detail": {"outcome": outcome, "keys": result.get("keys", [])},
        })
        if outcome == "stopped":
            return {"ok": True, "pane_id": body.pane_id, "keys": result["keys"]}
        if outcome == "unknown_pane":
            raise HTTPException(status_code=404, detail="pane no encontrado")
        if outcome == "unsupported_harness":
            raise HTTPException(
                status_code=422,
                detail=(
                    "No sé interrumpir ese agente con seguridad; usa su "
                    "propio atajo de teclado en la terminal."
                ),
            )
        if outcome == "dialog_open":
            # S3 «Rechazar explicando»: the refusal stays keyless and
            # now names its reason with a stable token the PWA can
            # localize; the truthful detail rides unchanged.
            return JSONResponse(
                status_code=502,
                content={
                    "detail": (
                        result.get("detail") or "No se pudo detener el agente."
                    ),
                    "reason": "dialog_open",
                },
            )
        raise HTTPException(
            status_code=502,
            detail=result.get("detail") or "No se pudo detener el agente.",
        )

    # ── POST /pane/upload (P132-14b) ─────────────────────────────────────
    # The HTTP wiring of uploads.py: that module decides what a file IS
    # and where it lives; this route only reads the wire, maps the typed
    # refusals onto honest statuses and audits the attempt.

    def _upload_refusal(exc: uploads_module.UploadError, cap: int) -> tuple:
        """``(status, outcome, detail)`` for a typed refusal. The detail is
        FIXED text: the module's own messages may carry the client's
        filename, so they never reach the response or the trail."""
        if isinstance(exc, uploads_module.UploadTooLargeError):
            return (
                413,
                "too_large",
                f"El archivo supera el máximo permitido ({cap // (1024 * 1024)} MB).",
            )
        if isinstance(exc, uploads_module.UploadUnsupportedMediaError):
            return 415, "unsupported_type", "Tipo de archivo no permitido."
        if isinstance(exc, uploads_module.UploadInvalidError):
            return 400, "invalid", "Archivo vacío o inválido."
        return exc.http_status, "invalid", "Subida rechazada."

    @app.post("/pane/upload")
    async def pane_upload(request: Request) -> dict:
        """Saves one attachment for an exact pane and answers its path.

        Multipart: field ``file`` (the bytes) and ``pane_id``. The handler
        declares no ``File(...)`` parameter on purpose — FastAPI would
        spool the whole body before this code ran. Instead the declared
        ``Content-Length`` is checked FIRST (413, body never read), and
        the body is streamed through the multipart parser under a byte
        cap (file cap + framing slack), so a body with no or a lying
        length is abandoned the moment it crosses it. The blocking part
        (pane lookup, sniff, atomic write) runs in a worker thread.

        The saved name is built by the server; the response carries the
        absolute path the agent will read. Refusals use fixed texts (no
        echo of the client's filename, the content or a server path) and
        every attempt leaves an ``upload`` audit line with metadata only.
        """
        device = audit_device(request)
        cap = uploads_module.max_upload_bytes()

        def refuse(
            status: int,
            outcome: str,
            detail: str,
            pane_id: Optional[str] = None,
            size: Optional[int] = None,
        ):
            fields: dict = {"outcome": outcome}
            if size is not None:
                fields["bytes"] = size
            audit_log.record({
                "action": "upload",
                "pane_id": pane_id,
                "device": device,
                "detail": fields,
            })
            return HTTPException(status_code=status, detail=detail)

        try:
            uploads_module.check_content_length(
                request.headers.get("content-length"),
                cap,
                overhead_bytes=uploads_module.MULTIPART_OVERHEAD_BYTES,
            )
        except uploads_module.UploadError as exc:
            status, outcome, detail = _upload_refusal(exc, cap)
            raise refuse(status, outcome, detail) from None
        if not request.headers.get("content-type", "").lower().startswith(
            "multipart/form-data"
        ):
            raise refuse(
                415, "unsupported_type", "Se espera una subida multipart/form-data."
            )

        wire_cap = cap + uploads_module.MULTIPART_OVERHEAD_BYTES

        async def capped_stream():
            total = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > wire_cap:
                    raise uploads_module.UploadTooLargeError("body over the wire cap")
                yield chunk

        form = None
        try:
            form = await MultiPartParser(
                request.headers,
                capped_stream(),
                max_files=1,
                max_fields=4,
                max_part_size=4096,
            ).parse()
            upload = form.get("file")
            pane_id = form.get("pane_id")
            if not isinstance(upload, StarletteUploadFile):
                raise refuse(422, "invalid", "Falta el archivo (campo «file»).")
            if (
                not isinstance(pane_id, str)
                or not pane_id
                or len(pane_id) > MAX_SESSION_ID_CHARS
            ):
                raise refuse(422, "invalid", "Falta el pane_id.")
            data = await upload.read()
            filename = upload.filename or ""
            content_type = upload.content_type
        except uploads_module.UploadError as exc:
            status, outcome, detail = _upload_refusal(exc, cap)
            raise refuse(status, outcome, detail) from None
        except MultiPartException:
            raise refuse(422, "invalid", "Formulario de subida inválido.") from None
        finally:
            if form is not None:
                await form.close()

        try:
            peer = await asyncio.to_thread(crew_remote_peer, pane_id)
        except HTTPException as exc:
            raise refuse(exc.status_code, "unknown_pane", str(exc.detail), pane_id) from None
        if peer is not None:
            raise refuse(
                422,
                "remote_pane",
                "Las subidas a paneles de otro host del crew no están soportadas.",
                pane_id,
            )
        pane_lookup = getattr(tools, "pane_info", None)
        known = await asyncio.to_thread(pane_lookup, pane_id) if pane_lookup else None
        if known is None:
            raise refuse(404, "unknown_pane", "Panel no encontrado.", pane_id)

        try:
            saved = await asyncio.to_thread(
                uploads_module.save_upload,
                state_dir=Path(os.path.abspath(cfg.state_dir)),
                pane_id=pane_id,
                filename=filename,
                content_type=content_type,
                content=data,
                max_bytes=cap,
            )
        except uploads_module.UploadError as exc:
            status, outcome, detail = _upload_refusal(exc, cap)
            raise refuse(status, outcome, detail, pane_id, len(data)) from None
        except Exception as exc:  # noqa: BLE001 — disk/IO: generic, never echoed
            logger.warning("upload save failed: %s", type(exc).__name__)
            raise refuse(
                500, "error", "No se pudo guardar el archivo.", pane_id, len(data)
            ) from None

        audit_log.record({
            "action": "upload",
            "pane_id": pane_id,
            "device": device,
            "detail": {
                "outcome": "saved",
                "bytes": saved.size_bytes,
                "ext": saved.path.suffix.lstrip("."),
                "mime": saved.mime,
            },
        })
        return {
            "ok": True,
            "pane_id": pane_id,
            "path": str(saved.path),
            "filename": saved.filename,
            "mime": saved.mime,
            "size_bytes": saved.size_bytes,
            "sha256_prefix": saved.sha256_prefix,
            "created_at": saved.created_at,
        }

    # ── /pane/{pane_id}/pins (P132-46b) ──────────────────────────────────
    # The HTTP wiring of pins_store.py. The store keys pins on the SESSION
    # (they outlive the pane, a restart and the journal's paging), so every
    # verb first resolves the pane to its session; the store decides what
    # a pin is (mask → truncate → cap) and this layer maps its typed
    # refusals onto honest statuses and audits each mutation with
    # metadata only — never the pinned text, never the item id.
    app.state.pins_store = pin_store

    class _PinRefusal(Exception):
        """A refusal with its audit outcome: (status, outcome, detail)."""

        def __init__(self, status: int, outcome: str, detail: str) -> None:
            super().__init__(outcome)
            self.status = status
            self.outcome = outcome
            self.detail = detail

    def _pin_session_key(pane_id: str) -> str:
        """The session key a local pane's pins live under, or a typed
        refusal. Blocking (pane lookup): callers are sync handlers."""
        try:
            peer = crew_remote_peer(pane_id)
        except HTTPException as exc:
            raise _PinRefusal(exc.status_code, "unknown_pane", str(exc.detail)) from None
        if peer is not None:
            raise _PinRefusal(
                422,
                "remote_pane",
                "Los pins de paneles de otro host del crew no están soportados.",
            )
        pane_lookup = getattr(tools, "pane_info", None)
        known = pane_lookup(pane_id) if pane_lookup else None
        if known is None:
            raise _PinRefusal(404, "unknown_pane", "Panel no encontrado.")
        session_id = known.get("session_id")
        if (
            not isinstance(session_id, str)
            or pins_store_module.SESSION_KEY_RE.fullmatch(session_id) is None
        ):
            raise _PinRefusal(
                409,
                "no_session",
                "El panel no tiene una sesión identificada; no se puede fijar.",
            )
        return session_id

    #: Refusals raised before the pane resolved to a local herdr pane: the
    #: id is whatever the client typed, so the trail omits it (the 48b
    #: pattern, d55b6efb). Resolved panes keep pane_id and session_id.
    unresolved_pin_outcomes = ("unknown_pane", "remote_pane")

    def _pin_audit(
        action: str,
        pane_id: str,
        device: Optional[str],
        detail: dict,
        session_id: Optional[str] = None,
    ) -> None:
        resolved = detail.get("outcome") not in unresolved_pin_outcomes
        audit_log.record({
            "action": action,
            "pane_id": pane_id if resolved else None,
            "session_id": session_id,
            "device": device,
            "detail": detail,
        })

    @app.get("/pane/{pane_id}/pins")
    def pane_pins_list(
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """The pane's SESSION pins, newest first (already masked on
        disk). A READ behind the ordinary device gate; a corrupt pins
        file lists as empty and is not touched."""
        try:
            session_key = _pin_session_key(pane_id)
        except _PinRefusal as refusal:
            raise HTTPException(status_code=refusal.status, detail=refusal.detail) from None
        return {
            "pins": pin_store.list_pins(session_key),
            "max_pins": pins_store_module.MAX_PINS,
        }

    @app.post("/pane/{pane_id}/pins")
    def pane_pin_add(
        body: PinCreateRequest,
        request: Request,
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """Keeps a COPY of one block under the pane's session. Pinning an
        already-pinned item answers the existing pin; the 101st pin is a
        409 refusal (never a silent drop); a failed write is a 500 with
        memory untouched. Every attempt leaves one ``pin.add`` line with
        the kind and outcome only."""
        device = audit_device(request)
        detail: dict = {"kind": body.kind}
        session_key: Optional[str] = None
        try:
            session_key = _pin_session_key(pane_id)
            already = any(
                pin["item_id"] == body.item_id for pin in pin_store.list_pins(session_key)
            )
            try:
                pin = pin_store.add_pin(
                    session_key,
                    body.item_id,
                    body.kind,
                    # Over-redaction BEFORE the store's mask → truncate,
                    # and before its lock (bounded work, no raw fence).
                    scrub_pin_text(body.text),
                    ts=body.ts,
                )
            except pins_store_module.PinStoreLimitError:
                raise _PinRefusal(
                    409,
                    "limit",
                    f"Esta sesión ya tiene el máximo de pins ({pins_store_module.MAX_PINS}); "
                    "desfija alguno antes.",
                ) from None
            except pins_store_module.PinStoreWriteError:
                raise _PinRefusal(500, "error", "No se pudo guardar el pin.") from None
            except pins_store_module.PinStoreError:
                raise _PinRefusal(422, "invalid", "Pin no válido.") from None
        except _PinRefusal as refusal:
            _pin_audit(
                "pin.add", pane_id, device, {"outcome": refusal.outcome, **detail}, session_key
            )
            raise HTTPException(status_code=refusal.status, detail=refusal.detail) from None
        _pin_audit(
            "pin.add",
            pane_id,
            device,
            {"outcome": "exists" if already else "added", **detail, "pin_id": pin["id"]},
            session_key,
        )
        return {"pin": pin}

    @app.delete("/pane/{pane_id}/pins/{pin_id}")
    def pane_pin_remove(
        request: Request,
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
        pin_id: str = PathParam(pattern=PIN_ID_PATTERN),
    ) -> dict:
        """Unpins one pin of the pane's session. Idempotent: an absent
        pin answers 200 ``removed: false``. One ``pin.remove`` line."""
        device = audit_device(request)
        session_key: Optional[str] = None
        try:
            session_key = _pin_session_key(pane_id)
            try:
                removed = pin_store.delete_pin(session_key, pin_id)
            except pins_store_module.PinStoreWriteError:
                raise _PinRefusal(500, "error", "No se pudo quitar el pin.") from None
            except pins_store_module.PinStoreError:
                raise _PinRefusal(422, "invalid", "Pin no válido.") from None
        except _PinRefusal as refusal:
            _pin_audit(
                "pin.remove",
                pane_id,
                device,
                {"outcome": refusal.outcome, "pin_id": pin_id},
                session_key,
            )
            raise HTTPException(status_code=refusal.status, detail=refusal.detail) from None
        _pin_audit(
            "pin.remove",
            pane_id,
            device,
            {"outcome": "removed" if removed else "absent", "pin_id": pin_id},
            session_key,
        )
        return {"ok": True, "removed": removed}

    @app.post("/pane/keys")
    def pane_keys(request: Request, body: PaneKeysRequest) -> dict:
        """Answers a BLOCKED agent's dialog with logical key presses.

        ``herdr agent prompt`` refuses an agent waiting at an approval or
        question dialog (``agent_blocked``, before any input is written), so
        keys are the only way to answer it. The pane must exist (an unknown
        one is a 404, never redirected — answering the wrong agent's
        permission dialog would be silent and hard to undo); every key comes
        from the closed allowlist the request model enforces (422 otherwise);
        any herdr failure is a 502. A remote crew pane proxies to its owner
        (S7) with the keys riding the owner's identical code path.
        """
        crew_peer = crew_remote_peer(body.pane_id)
        if crew_peer is not None:
            _, remote_id = split_pane_id(body.pane_id)
            result = crew_call(
                crew_peer, lambda client: client.keys(remote_id, body.keys),
                op="keys",
            )
            audit_log.record({
                "action": "pane.keys",
                "pane_id": body.pane_id,
                "device": audit_device(request),
                "detail": {"outcome": "sent", "keys": body.keys, "crew": True},
            })
            sent_log.record(
                "keys",
                body.pane_id,
                audit_device(request),
                " ".join(body.keys),
            )
            return result if isinstance(result, dict) else {"ok": True}
        result = tools.send_keys_to_pane(body.pane_id, body.keys)
        outcome = result["outcome"]
        # The keys come from a closed allowlist of 7 values — metadata,
        # not content — so they survive redaction like every other
        # allowlisted field.
        audit_log.record({
            "action": "pane.keys",
            "pane_id": body.pane_id,
            "device": audit_device(request),
            "detail": {"outcome": outcome, "keys": body.keys},
        })
        if outcome == "sent":
            sent_log.record(
                "keys",
                body.pane_id,
                audit_device(request),
                " ".join(body.keys),
            )
            return {"ok": True, "pane_id": body.pane_id}
        status = 404 if outcome == "unknown_pane" else 502
        raise HTTPException(
            status_code=status,
            detail=result.get("detail") or "No se pudieron enviar las teclas.",
        )

    @app.post("/pane/dialog/answer")
    def pane_dialog_answer(request: Request, body: PaneDialogAnswerRequest) -> dict:
        """Answers one RECOGNIZED dialog option a button was tapped for.

        The guarded button-tap path (S2): the server RE-READS the pane,
        re-derives the structured dialog and refuses with 409 when the
        fingerprint changed under the tap — no key ever leaves on the
        strength of a stale render. A keys recipe (the numbering the
        screen printed) goes out as one sequence after the entry guard;
        a walk recipe is walked by the guard with a re-read after every
        arrow. The pane is resolved exactly (unknown pane = 404, never
        the focused fallback), a refused option index is a 422, a
        multiplexer without logical keys is a 502 with its own
        explanation, and every attempt is audited. A remote crew pane
        proxies to its owner's identical code path (S7).
        """
        crew_peer = crew_remote_peer(body.pane_id)
        if crew_peer is not None:
            _, remote_id = split_pane_id(body.pane_id)
            if body.model_name is not None:
                answer_payload = {
                    "fingerprint": body.fingerprint,
                    "model_name": body.model_name,
                }
                if body.provider_name is not None:
                    answer_payload["provider_name"] = body.provider_name
            elif body.choices is not None:
                answer_payload = {
                    "fingerprint": body.fingerprint, "choices": body.choices
                }
            else:
                answer_payload = {
                    "fingerprint": body.fingerprint, "option": body.option
                }
            if body.text is not None:
                answer_payload["text"] = body.text
            result = crew_call(
                crew_peer,
                lambda client: client.dialog_answer(remote_id, answer_payload),
                op="dialog_answer",
            )
            crew_detail = {
                "outcome": "answered",
                "option": body.option,
                "choices": body.choices,
                "fingerprint": body.fingerprint, "crew": True,
            }
            if body.text is not None:
                crew_detail["text"] = body.text
            if body.model_name is not None:
                crew_detail["model_name"] = body.model_name
            audit_log.record({
                "action": "pane.dialog.answer",
                "pane_id": body.pane_id,
                "device": audit_device(request),
                "detail": crew_detail,
            })
            sent_log.record(
                "dialog",
                body.pane_id,
                audit_device(request),
                body.text if body.text is not None else _dialog_sent_line(body),
            )
            return result if isinstance(result, dict) else {"ok": True}
        result = tools.answer_structured_dialog(
            body.pane_id,
            body.fingerprint,
            option=body.option,
            choices=body.choices,
            text=body.text,
            model_name=body.model_name,
            provider_name=body.provider_name,
        )
        outcome = result["outcome"]
        # The fingerprint names the answered dialog and the option index
        # is metadata — neither carries terminal content. The free-text
        # answer is user content and rides the same audit discipline as
        # pane.reply's text: bounded preview by default, redacted in
        # "none" mode.
        detail = {
            "outcome": outcome,
            "reason": result.get("reason", ""),
            "option": body.option,
            "choices": body.choices,
            "fingerprint": body.fingerprint,
        }
        if body.text is not None:
            detail["text"] = body.text
        if body.model_name is not None:
            # A model's display name is catalog metadata, not terminal
            # content: it rides the audit like the option index does.
            detail["model_name"] = body.model_name
            if body.provider_name is not None:
                detail["provider_name"] = body.provider_name
        audit_log.record({
            "action": "pane.dialog.answer",
            "pane_id": body.pane_id,
            "device": audit_device(request),
            "detail": detail,
        })
        if outcome == "answered":
            sent_log.record(
                "dialog",
                body.pane_id,
                audit_device(request),
                body.text
                if body.text is not None
                else (result.get("label") or _dialog_sent_line(body)),
            )
            answered = {
                "ok": True,
                "pane_id": body.pane_id,
                "option": body.option,
                "choices": body.choices,
                "label": result.get("label", ""),
            }
            if body.model_name is not None:
                answered["model_name"] = body.model_name
            if result.get("next"):
                # The switch opened a follow-up list (opencode's Select
                # variant): the client keeps watching the modal read.
                answered["next"] = result["next"]
            return answered
        reason = result.get("reason", "")
        if reason == "unknown_pane":
            raise HTTPException(status_code=404, detail="pane no encontrado")
        if reason == "invalid_target":
            raise HTTPException(
                status_code=422, detail="Esa opción no está en este diálogo."
            )
        if reason == "unsupported_checkbox":
            raise HTTPException(
                status_code=409,
                detail={"reason": "unsupported_checkbox", "message": result.get("detail")},
            )
        if reason in ("changed", "no_progress", "unreachable_option"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "El diálogo cambió antes de responder; nada se envió. "
                    "Mira la pantalla de nuevo y responde al diálogo nuevo."
                ),
            )
        if reason == "wrong-model":
            # Enter left and the picker closed, but the composer names
            # another model: never reported as success.
            raise HTTPException(
                status_code=502,
                detail=(
                    "El modelo no quedó como elegiste: "
                    f"{result.get('detail') or 'opencode muestra otro'}."
                ),
            )
        raise HTTPException(
            status_code=502,
            detail=result.get("detail") or "No se pudo responder el diálogo.",
        )

    @app.get("/pane/models")
    def pane_models(
        pane_id: str = Query(..., max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """Every model the viewed opencode pane could switch to.

        Read-only and PWA-only (never an LLM tool): the on-screen model
        picker paints a window of its list, so the PWA card asks for the
        FULL connected catalog here (``opencode models`` + opencode's own
        display names, cached for minutes) and answers a tap by NAME
        through POST /pane/dialog/answer. An unknown pane is a 404, never
        the focused fallback; a missing CLI or any failure is an empty
        list with a ``reason`` — the card then keeps the picker's own
        options. A crew pane's catalog is its owner's, not ours.
        """
        if crew_remote_peer(pane_id) is not None:
            return {"models": [], "reason": "remote-pane"}
        result = tools.pane_models(pane_id)
        if result is None:
            raise HTTPException(status_code=404, detail="pane no encontrado")
        return result

    @app.get("/pane/permission")
    def pane_permission(
        pane_id: str = Query(..., max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """The opencode approval dialog the viewed pane is waiting at.

        Read-only and PWA-only. An unknown pane is a 404 and never falls back
        to the focused one: the answer would land on the wrong agent. An
        unreachable opencode server is a 502, never a silent "nothing
        pending" — that would read as "there is nothing to answer".
        """
        info = tools.pane_info(pane_id)
        if info is None:
            raise HTTPException(status_code=404, detail="pane no encontrado")
        session_id = info.get("session_id")
        if not session_id:
            return {"pending": None}
        try:
            pending = permissions_client.list_pending(session_id=session_id)
        except OpenCodeError as exc:
            raise _opencode_http_error(exc) from exc
        if not pending:
            return {"pending": None}
        first = pending[0]
        return {
            "pending": {
                "request_id": first.request_id,
                "permission": first.permission,
                "patterns": list(first.patterns),
            }
        }

    @app.post("/pane/permission/reply")
    def pane_permission_reply(request: Request, body: PermissionReplyRequest) -> dict:
        """Answers one opencode approval dialog, for one exact pane.

        PWA-only by construction — the same capability as an LLM tool would
        let an agent approve its own permission request. The pane is resolved
        exactly (never the focused fallback) and its session becomes part of
        the opencode URL, so opencode itself refuses a request that does not
        belong to that session. ``reply`` is validated at the edge (422), a
        request that is already gone is a 404 and an unreachable opencode
        server is a 502.
        """
        info = tools.pane_info(body.pane_id)
        if info is None:
            raise HTTPException(status_code=404, detail="pane no encontrado")
        session_id = info.get("session_id")
        if not session_id:
            raise HTTPException(
                status_code=409,
                detail="Ese pane no tiene una sesión de opencode que pueda responder.",
            )
        try:
            permissions_client.reply(body.request_id, body.reply, session_id)
        except OpenCodeError as exc:
            raise _opencode_http_error(exc) from exc
        # ``reply`` comes from a closed enum and ``request_id`` names the
        # answered dialog — metadata, never content.
        audit_log.record({
            "action": "pane.permission.reply",
            "pane_id": body.pane_id,
            "device": audit_device(request),
            "detail": {"reply": body.reply, "request_id": body.request_id},
        })
        return {"ok": True}

    # ── Held Claude hook permissions (parity-f7e S3) ─────────────────────
    #
    # The PreToolUse hook blocks on the brain socket; these routes are
    # the PWA half of the decision. PWA-only by construction, like the
    # opencode permission surface above: the same capability as an LLM
    # tool would let an agent approve its own held request (the voice
    # path is separately bound to the operator's spoken words).

    @app.get("/hook/permissions")
    def hook_permissions_list() -> dict:
        """The undecided holds, oldest first (masked previews only)."""
        return {"pending": hook_broker_.pending()}

    @app.post("/hook/permissions/{request_id}/answer")
    def hook_permission_answer(
        request_id: str, body: HookPermissionAnswerRequest, request: Request
    ) -> dict:
        """Applies the operator's decision to one held request, once.

        404 names a request this brain never held (or long retired);
        409 means it was already decided or expired — the PWA treats
        both as "the card is gone", never as success.
        """
        held, applied = hook_broker_.answer(
            request_id, body.decision, by=audit_device(request) or "pwa"
        )
        if held is None:
            raise HTTPException(status_code=404, detail="esa solicitud no existe")
        if not applied:
            raise HTTPException(
                status_code=409,
                detail="esa solicitud ya fue respondida o caducó",
            )
        return {"ok": True, "decision": body.decision}

    # ── Sent-line log (POST-14, doc 13 §13) ─────────────────────────────
    #
    # A pane-send history separate from the audit trail: the audit
    # previews who-did-what in bounded detail; the sent log keeps the
    # operator's actual line (already masked before persisting, C1)
    # with its own 7-day retention. The read rides the ordinary read
    # gate (device-gated once pairing is enforced); the wipe is a
    # write (DELETE /sent in access.py's _WRITE_RULES) and audited.

    @app.get("/sent")
    def sent_log_read(
        pane_id: Optional[str] = Query(
            default=None, max_length=MAX_SESSION_ID_CHARS
        ),
        limit: int = Query(default=100),
    ) -> dict:
        """The lines sent to panes, newest first (POST-14).

        An optional ``pane_id`` filters, ``limit`` is CLAMPED to
        1..500 (an out-of-range page size shrinks, never a 422). The
        store holds lines that were masked BEFORE persisting and the
        read masks again on the way out (C1); a corrupt line is
        skipped, never an error."""
        return {
            "pane_id": pane_id,
            "entries": sent_log.read(
                pane_id=pane_id, limit=max(1, min(limit, 500))
            ),
        }

    @app.delete("/sent")
    def sent_log_delete(
        request: Request,
        pane_id: Optional[str] = Query(
            default=None, max_length=MAX_SESSION_ID_CHARS
        ),
    ) -> dict:
        """Wipes the sent log — everything, or one pane's lines.

        Idempotent by design: wiping an empty log is still ``ok``
        (D2). The wipe is audited as ``sent.delete`` through the
        existing audit API — audit.py itself is untouched."""
        removed = sent_log.delete(pane_id=pane_id)
        audit_log.record({
            "action": "sent.delete",
            "pane_id": pane_id,
            "device": audit_device(request),
            "detail": {"removed": removed},
        })
        return {"ok": True, "removed": removed}

    @app.delete("/sent/entry")
    def sent_entry_delete(
        request: Request,
        id: str = Query(default="", max_length=64),
        pane_id: Optional[str] = Query(
            default=None, max_length=MAX_SESSION_ID_CHARS
        ),
    ) -> dict:
        """Forgets ONE sent-log entry by the ``id`` ``GET /sent`` returned.

        The id must be exactly 16 lowercase hex characters BEFORE it is
        used for anything — a blank, malformed or oversized id is a 400/422
        that never reaches the log or the audit trail, so arbitrary
        request text cannot be written into either. A well-formed id
        that matches nothing (or sits outside the optional ``pane_id``
        scope) is an honest 404 that leaves the log untouched; a storage
        failure is a 500, never a fake 404. Audited as
        ``sent.entry.delete`` with the id and the outcome only — never
        the line text (P132-06)."""
        if not ID_PATTERN.fullmatch(id):
            raise HTTPException(status_code=400, detail="id invalido")
        try:
            deleted = sent_log.delete_entry(id, pane_id=pane_id)
        except SentLogError:
            outcome = "error"
        else:
            outcome = "deleted" if deleted else "not_found"
        audit_log.record({
            "action": "sent.entry.delete",
            "device": audit_device(request),
            "detail": {"entry_id": id, "outcome": outcome},
        })
        if outcome == "error":
            raise HTTPException(
                status_code=500, detail="no se pudo borrar la entrada"
            )
        if outcome == "not_found":
            raise HTTPException(
                status_code=404, detail="entrada no encontrada"
            )
        return {"ok": True, "deleted": True, "id": id}

    # ── Support report (POST-13 Fase A, doc 13 §12) ─────────────────────
    #
    # A locally composed, ready-to-copy problem report: build stamp,
    # herd/pane status, recent receipts and audit events for one pane —
    # every section masked (C1) BEFORE truncating and the final
    # markdown re-masked and capped on the way out. Nothing ever leaves
    # the machine: the PWA (Fase B) will show it for the operator to
    # paste into an issue manually. Read-only: it rides the ordinary
    # read gate (device-gated once pairing is enforced).

    @app.get("/support/report")
    def support_report(
        pane_id: Optional[str] = Query(
            default=None, max_length=MAX_SESSION_ID_CHARS
        ),
    ) -> dict:
        """The copyable support report (POST-13 Fase A, doc 13 §12)."""
        return build_support_report(
            pane_id,
            build=build,
            receipt_store=receipt_store,
            send_tracker=send_tracker,
            audit_path=cfg.state_dir / "audit.log",
            herd_fn=tools.herd,
        )

    # ── Device pairing (F1 security; access.py classifies the
    # levels: /pair takes the write Host/Origin gate but no device
    # gates — a device that never paired holds no token, so gating the
    # bootstrap on one would make pairing unreachable. ──────────────

    @app.post("/pair")
    def pair(request: Request, body: PairRequest) -> dict:
        """Exchange ``{code,label}`` for a one-time bearer token.

        The credential this route hands out is worthless without a code
        the operator read off their own terminal within the last ten
        minutes, behind a five-attempt counter. Failures are one bare
        reason word (no timing or count leaks back — the attempts left
        are the operator's business, on the operator's terminal). The
        token is returned exactly once and never stored in the clear.

        Rate limited (S11): at most 10 claim attempts per bucket per
        minute, then a 429 with a Retry-After — checked BEFORE the
        claim so a refused attempt consumes nothing and touches no
        pairing file. The bucket (PN-12 S1) is the request's Tailscale
        identity when the access gate's own trust rule accepts it, and
        the direct peer address otherwise — exactly as before.
        """
        client = pair_limit_key(
            request.headers,
            cfg.trusted_user,
            request.client.host if request.client else "unknown",
        )
        retry_after = pair_limiter.check(client)
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail="demasiados intentos de emparejamiento",
                headers={"Retry-After": str(retry_after)},
            )
        label = normalize_device_label(body.label)
        if label is None:
            raise HTTPException(status_code=422, detail="label must be 1-48 usable characters")
        status, outcome = pairing_store.claim(body.code, label)
        if status != "ok":
            raise HTTPException(status_code=400, detail=outcome)
        detail = {"label": outcome["label"]}
        if outcome.get("recovered"):
            # Parity wave 2 S2 (O2): the claim rewrote a CORRUPT
            # registry — the audit trail and the phone both learn which
            # backup file holds the lost devices.
            detail["recovered"] = True
            detail["backup"] = outcome["backup"]
        audit_log.record({
            "action": "pair",
            "device": audit_device(request),  # set only when a paired device re-pairs
            "detail": detail,
        })
        # The valid-registry shape is exactly {token, label}; the
        # recovery fields ride additively only when a backup was made.
        response = {"token": outcome["token"], "label": outcome["label"]}
        if outcome.get("recovered"):
            response["recovered"] = True
            response["backup"] = outcome["backup"]
        return response

    # ── P132-57: 1-of-3 pair-request / pair-approve challenge flow ─────────

    _PAIR_QUERY_SECRET_KEYS = frozenset({"poll_secret", "secret", "token", "poll"})
    _PAIR_APPROVE_KEYS = frozenset({"decision", "code", "label", "deny"})

    async def _sweep_pair_requests() -> None:
        to_revoke = pair_requests.sweep()
        for item in to_revoke:
            await asyncio.to_thread(pairing_store.revoke, item["label"])
            audit_log.record({
                "action": "pair.request.refused",
                "detail": {
                    "reason": item["reason"],
                    "network_class": item["network_class"],
                },
            })

    def _reject_pair_query_secrets(request: Request) -> None:
        for key in _PAIR_QUERY_SECRET_KEYS:
            if key in request.query_params:
                raise HTTPException(
                    status_code=400,
                    detail="poll secret must be sent in header",
                )

    @app.post("/pair/request")
    async def pair_request_create(request: Request) -> dict:
        """Create an in-memory 1-of-3 pair-request challenge (P132-57).

        Manual JSON validation (C5): optional empty body or empty JSON
        object; malformed JSON or extra keys return fixed 422 detail
        with zero input echo.
        """
        await _sweep_pair_requests()
        raw = await request.body()
        if raw.strip():
            try:
                payload = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                raise HTTPException(
                    status_code=422, detail="invalid JSON body"
                ) from None
            if not isinstance(payload, dict):
                raise HTTPException(
                    status_code=422, detail="body must be a JSON object"
                )
            if payload:
                raise HTTPException(
                    status_code=422, detail="unexpected fields in request body"
                )

        source_ip = request.client.host if request.client else "unknown"
        ua = request.headers.get("user-agent")
        host_claim = pair_front_door_claim(request.headers.get("host"))
        live = pair_has_live_approver(pairing_store.registry(), pair_requests._now())
        status, result = pair_requests.create(
            source_ip,
            ua,
            has_live_approver=live,
            host_claim=host_claim,
        )
        if status == "no-approver":
            audit_log.record({
                "action": "pair.request.refused",
                "detail": {"reason": "no-approver", "network_class": result},
            })
            return JSONResponse(
                status_code=409,
                content={
                    "error": "no-approver",
                    "detail": "no live paired device to approve request",
                },
            )
        if status in ("rate-source", "rate-global", "too-many-open"):
            from .pair_request import classify_network

            net_class, _ = classify_network(source_ip)
            audit_log.record({
                "action": "pair.request.refused",
                "detail": {"reason": "rate", "network_class": net_class},
            })
            return JSONResponse(
                status_code=429,
                content={
                    "error": status,
                    "detail": "too many pairing requests",
                },
                headers={"Retry-After": str(result)},
            )
        audit_log.record({
            "action": "pair.request",
            "detail": {"network_class": result["network_class"]},
        })
        return result

    @app.get("/pair/request/{public_id}")
    async def pair_request_poll(public_id: str, request: Request) -> dict:
        """Poll a pair-request status using ``x-brain-pair-poll`` header."""
        _reject_pair_query_secrets(request)
        await _sweep_pair_requests()
        poll_secret = request.headers.get(PAIR_POLL_HEADER)
        outcome = pair_requests.get_poll(public_id, poll_secret)
        if outcome is None:
            raise HTTPException(status_code=404, detail="not found")
        return outcome

    @app.delete("/pair/request/{public_id}")
    async def pair_request_cancel(public_id: str, request: Request) -> dict:
        """Cancel a pair-request using ``x-brain-pair-poll`` header."""
        _reject_pair_query_secrets(request)
        await _sweep_pair_requests()
        poll_secret = request.headers.get(PAIR_POLL_HEADER)
        status, info = pair_requests.cancel(public_id, poll_secret)
        if status == "not-found":
            raise HTTPException(status_code=404, detail="not found")
        if status == "ok-revoke" and info and info.get("label"):
            await asyncio.to_thread(pairing_store.revoke, info["label"])
        if status in ("ok", "ok-revoke") and info:
            audit_log.record({
                "action": "pair.request.refused",
                "detail": {
                    "reason": info["reason"],
                    "network_class": info["network_class"],
                },
            })
            return {"status": "cancelled"}
        return {"status": info["status"] if info else "gone"}

    @app.get("/pair/approve/{public_id}")
    async def pair_approve_view(public_id: str) -> dict:
        """Read-only approver view for a pending pair request (device-gated)."""
        await _sweep_pair_requests()
        view = pair_requests.get_approve_view(public_id)
        if view is None:
            raise HTTPException(status_code=404, detail="not found")
        return view

    @app.post("/pair/approve/{public_id}")
    async def pair_approve_submit(public_id: str, request: Request) -> dict:
        """Approve or deny a pending pair request (write + device gated).

        Manual JSON validation (C5) rejects malformed payloads, extra
        keys, and invalid types with fixed 422 messages and zero echo.
        Pairing store writes offload via ``asyncio.to_thread`` (C8).
        """
        await _sweep_pair_requests()
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(
                status_code=422, detail="invalid JSON body"
            ) from None
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422, detail="body must be a JSON object"
            )
        if not set(payload).issubset(_PAIR_APPROVE_KEYS):
            raise HTTPException(
                status_code=422, detail="unexpected fields in request body"
            )

        deny_flag = payload.get("deny")
        if deny_flag is not None and not isinstance(deny_flag, bool):
            raise HTTPException(status_code=422, detail="invalid deny")
        raw_decision = payload.get("decision")
        if raw_decision is not None and raw_decision not in ("approve", "deny"):
            raise HTTPException(status_code=422, detail="invalid decision")

        if deny_flag is True:
            if raw_decision == "approve":
                raise HTTPException(status_code=422, detail="invalid decision")
            decision = "deny"
        elif raw_decision == "deny":
            decision = "deny"
        elif raw_decision == "approve" or (
            raw_decision is None and "code" in payload
        ):
            decision = "approve"
        else:
            raise HTTPException(status_code=422, detail="invalid decision")

        code: Optional[str] = None
        label: Optional[str] = None
        if decision == "approve":
            raw_code = payload.get("code")
            if not isinstance(raw_code, str) or not raw_code.strip():
                raise HTTPException(status_code=422, detail="invalid code")
            code = raw_code
            label = normalize_device_label(payload.get("label"))
            if label is None:
                raise HTTPException(
                    status_code=422, detail="label must be 1-48 usable characters"
                )

        approver_token = bearer_token(request.headers.get)
        approver_device = (
            pairing_store.peek(approver_token) if approver_token else None
        )
        claim_status, claim_info = pair_requests.claim_for_answer(
            public_id,
            decision=decision,
            code=code,
        )
        if claim_status == "not-found":
            raise HTTPException(status_code=404, detail="not found")
        if claim_status == "expired":
            return JSONResponse(
                status_code=409,
                content={"error": "expired", "detail": "pairing request expired"},
            )
        if claim_status == "already-answered":
            return JSONResponse(
                status_code=409,
                content={
                    "error": "answered",
                    "detail": "pairing request already answered",
                },
            )
        if claim_status == "refused":
            audit_log.record({
                "action": "pair.request.refused",
                "device": audit_device(request),
                "detail": {
                    "reason": "denied",
                    "network_class": claim_info["network_class"],
                },
            })
            return {"status": "refused"}
        if claim_status == "wrong-code":
            audit_log.record({
                "action": "pair.request.refused",
                "device": audit_device(request),
                "detail": {
                    "reason": "wrong-code",
                    "network_class": claim_info["network_class"],
                },
            })
            return JSONResponse(
                status_code=409,
                content={
                    "error": "wrong-code",
                    "detail": "incorrect code; request terminated",
                },
            )

        enrol_status, outcome = await asyncio.to_thread(
            pairing_store.enrol_approved,
            label,
            approver_device=approver_device,
        )
        if enrol_status != "ok":
            if outcome == "duplicate-label":
                pair_requests.release_answer(public_id)
                return JSONResponse(
                    status_code=409,
                    content={
                        "error": "duplicate-label",
                        "detail": "device label already in use",
                    },
                )
            pair_requests.mark_refused(public_id)
            return JSONResponse(
                status_code=409,
                content={
                    "error": "approver-expired",
                    "detail": "approver device cannot enrol",
                },
            )

        approved = pair_requests.finish_approval(
            public_id,
            token=outcome["token"],
            label=outcome["label"],
            expires_at=outcome.get("expiresAt"),
        )
        audit_log.record({
            "action": "pair.approve",
            "device": audit_device(request),
            "detail": {
                "network_class": approved["network_class"],
                "reason": "approved",
            },
        })
        return {
            "status": "approved",
            "label": approved["label"],
            "expires_at": approved["expires_at"],
            "collect_grace_s": approved["collect_grace_s"],
        }

    def _devices_payload(request: Request) -> dict:
        # "current" is resolved at RESPONSE time, not from the
        # middleware's request-time label: a device that just revoked
        # itself must already read as current=None (the bearer is
        # resolved after the revocation for the same reason). An
        # EXPIRED token resolves to no current device either — the PWA
        # learns it is unpaired from the state, or from the read 403
        # the gate answers with (S11).
        from .pairing import bearer_token as _bearer

        token = _bearer(request.headers.get)
        current = None
        if token:
            status, device = pairing_store.resolve_status(token)
            if status == "ok":
                current = device["label"]
        return {
            "enforced": pairing_store.enforced(),
            "current": current,
            "devices": to_device_wire(pairing_store.registry(), current),
        }

    @app.get("/devices")
    def devices(request: Request) -> dict:
        """Read-only on purpose: an unpaired device can still see whether
        pairing is on and which devices hold credentials. The token
        hashes never reach this shape."""
        return _devices_payload(request)

    @app.post("/devices/revoke")
    def devices_revoke(request: Request, body: DeviceRevokeRequest) -> dict:
        """Drop one device's credential (write-gated by the access
        middleware). Revoking YOURSELF is allowed — that is how a device
        un-pairs — and the last device leaving switches enforcement back
        off, the one ordering that cannot strand the operator."""
        label = normalize_device_label(body.label)
        if label is None:
            raise HTTPException(status_code=422, detail="label must be 1-48 usable characters")
        if not pairing_store.revoke(label):
            raise HTTPException(status_code=404, detail="no paired device with that label")
        audit_log.record({
            "action": "device.revoke",
            "device": audit_device(request),
            "detail": {"label": label},
        })
        return _devices_payload(request)

    # -- Web Push (S5) ------------------------------------------------------

    def _push_or_503() -> WebPushService:
        if push_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Web Push no está disponible en este brain: falta o falla "
                    "la configuración VAPID (revisa el arranque o `herdr-brain "
                    "push import`)."
                ),
            )
        return push_service_

    @app.get("/push/key")
    def push_key() -> dict:
        """The VAPID public key the PWA subscribes with (read-only).

        ``enabled: false`` is the soft-off state — no keys configured,
        nothing was ever sent. The public key is a publication, not a
        secret: it only names the sender to the push service.
        """
        push = _push_or_503()
        return {"enabled": push.enabled, "public_key": push.public_key()}

    @app.post("/push/subscribe")
    def push_subscribe(request: Request, body: PushSubscribeRequest) -> dict:
        """Stores one browser PushSubscription, attributed to the paired
        device that presented it.

        The service validates and owns persistence (atomic write, bound
        of 8, ``replaces`` retirement) and writes the audit line itself.
        A corrupt store answers 500 WITHOUT resetting a single byte —
        the file holds per-device delivery keys.
        """
        push = _push_or_503()
        payload = {
            "endpoint": body.endpoint,
            "keys": {
                "p256dh": body.keys.p256dh,
                "auth": body.keys.auth,
            },
            "user_agent": body.user_agent or "",
            "replaces": body.replaces,
        }
        try:
            record = push.subscribe(payload, device=audit_device(request))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except PushStoreError as exc:
            # Loud, never a silent reset (risk item 1).
            logger.error("push subscribe refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=(
                    "El almacén de suscripciones push está dañado; arréglalo "
                    "o elimínalo a mano — no se ha tocado ni un byte."
                ),
            ) from exc
        return record

    @app.post("/push/unsubscribe")
    def push_unsubscribe(request: Request, body: PushUnsubscribeRequest) -> dict:
        """Drops one endpoint. Idempotent: an unknown endpoint is ok."""
        push = _push_or_503()
        try:
            removed = push.unsubscribe(body.endpoint, device=audit_device(request))
        except PushStoreError as exc:
            logger.error("push unsubscribe refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El almacén de suscripciones push está dañado.",
            ) from exc
        return {"ok": removed}

    @app.post("/push/test")
    def push_test(request: Request) -> dict:
        """One round-trip notification per subscribed device.

        The service refuses to send on a corrupt store (its honest
        ``sent: 0``); this route adds the audit line the interactive
        test deserves — the operator pressed the button.
        """
        push = _push_or_503()
        try:
            result = push.test_notification()
        except PushStoreError as exc:
            logger.error("push test refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El almacén de suscripciones push está dañado.",
            ) from exc
        audit_log.record({
            "action": "push.test",
            "device": audit_device(request),
            "detail": {"sent": result["sent"]},
        })
        return result

    @app.get("/push/snooze")
    def push_snooze_get() -> dict:
        """Read-only push snooze/DND state (P132-60b). Device-gated read."""
        push = _push_or_503()
        return push.snooze_state()

    @app.post("/push/snooze")
    async def push_snooze_set(request: Request) -> dict:
        """Set or clear the global push snooze/DND deadline (P132-60b).

        Manual JSON validation (C5) rejects malformed payloads, extra
        keys, booleans, strings, and non-finite floats with a fixed 422
        detail and zero input echo. Disk writes offload via
        ``asyncio.to_thread`` (C8).
        """
        push = _push_or_503()
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(
                status_code=422, detail="invalid JSON body"
            ) from None
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422, detail="body must be a JSON object"
            )
        if set(payload) != {"until"}:
            raise HTTPException(
                status_code=422, detail="request body must contain only until"
            )
        raw_until = payload["until"]
        if raw_until is None:
            until_ms: Optional[int] = None
        elif isinstance(raw_until, bool) or not isinstance(
            raw_until, (int, float)
        ):
            raise HTTPException(status_code=422, detail="invalid until")
        elif isinstance(raw_until, float) and not math.isfinite(raw_until):
            raise HTTPException(status_code=422, detail="invalid until")
        else:
            until_ms = int(raw_until)
        device = audit_device(request) or ""
        try:
            return await asyncio.to_thread(
                push.set_snooze, until_ms, device=device
            )
        except PushStoreError:
            logger.error("push snooze refused: store error")
            raise HTTPException(
                status_code=500,
                detail="No se pudo guardar el estado de silencio push.",
            ) from None

    @app.get("/push/cache-watch")
    def push_cache_watch_get() -> dict:
        """Read-only per-pane cache-watch list (P132-60b). Device-gated read."""
        push = _push_or_503()
        return push.list_cache_watch()

    @app.post("/push/cache-watch")
    async def push_cache_watch_set(request: Request) -> dict:
        """Add or remove one pane from the cache-watch list (P132-60b).

        Manual JSON validation (C5) rejects malformed payloads, extra
        keys, invalid ``pane_id``, non-boolean ``watched``, and non-str
        ``label`` with a fixed 422 detail, zero input echo, and zero
        audit entry. Disk writes offload via ``asyncio.to_thread`` (C8).
        """
        push = _push_or_503()
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(
                status_code=422, detail="invalid JSON body"
            ) from None
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422, detail="body must be a JSON object"
            )
        keys = set(payload)
        if not ({"pane_id", "watched"} <= keys <= {"pane_id", "watched", "label"}):
            raise HTTPException(
                status_code=422,
                detail="request body must contain pane_id, watched, and optional label",
            )
        pane_id = payload["pane_id"]
        if (
            not isinstance(pane_id, str)
            or not pane_id.strip()
            or len(pane_id) > MAX_SESSION_ID_CHARS
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in pane_id)
        ):
            raise HTTPException(status_code=422, detail="invalid pane_id")
        watched = payload["watched"]
        if not isinstance(watched, bool):
            raise HTTPException(
                status_code=422, detail="watched must be a boolean"
            )
        label = payload.get("label", "")
        if not isinstance(label, str):
            raise HTTPException(
                status_code=422, detail="label must be a string"
            )
        device = audit_device(request) or ""
        try:
            return await asyncio.to_thread(
                push.set_cache_watch,
                pane_id,
                watched,
                label=label,
                device=device,
            )
        except PushStoreError:
            logger.error("push cache-watch refused: store error")
            raise HTTPException(
                status_code=500,
                detail="No se pudo guardar la lista de vigilancia de caché.",
            ) from None

    @app.get("/push/subscriptions")
    async def push_subscriptions_list() -> dict:
        """The active push subscriptions as a safe projection (P132-62a).

        Device-gated read (never exempt in ``access.py``): 403 unpaired
        once pairing is enforced. Each row is the ALLOWLIST of
        ``project_subscription`` — endpoint hostname, device label, age
        and delivery state — never the endpoint path/token, the delivery
        keys or any bearer. The store read runs off the event loop
        (``asyncio.to_thread``, C8); a corrupt store is a loud 500, never
        an empty list that would read as "nothing subscribed".
        """
        push = _push_or_503()
        try:
            records = await asyncio.to_thread(_push_subscription_rows, push)
        except PushStoreError:
            logger.error("push subscriptions list refused: store error")
            raise HTTPException(
                status_code=500,
                detail="El almacén de suscripciones push está dañado.",
            ) from None
        return {
            "subscriptions": [project_subscription(record) for record in records]
        }

    # -- Brain messages, operator half (S13) --------------------------------

    @app.post("/msg/send")
    def msg_send(request: Request, body: MsgSendRequest) -> dict:
        """One operator message to one pane, through the walky service.

        The sender identity is the paired device label — the same
        authority every other write here carries — and the service owns
        delivery (hold while busy, type when idle, 60-minute give-up)
        plus its own ``msg.send`` audit line with the masked preview.
        Refusals answer 422 with the walky text verbatim: they are
        operator-readable by design.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        device = audit_device(request) or "pwa"
        try:
            message = msg_service_.operator_send(device, body.address, body.body)
        except WalkyRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MsgStoreError as exc:
            logger.error("msg send refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El registro de mensajes del brain está dañado.",
            ) from exc
        return {
            "id": message.id,
            "state": message.state,
            "reason": message.reason,
        }

    @app.post("/msg/broadcast")
    async def msg_broadcast(request: Request) -> dict:
        """Broadcast one operator message to active agent panes (P132-04).

        Manual JSON validation (C5) ensures malformed payloads, blank
        bodies, or oversized strings never echo ``detail[0].input`` on
        422. Offloads the synchronous walky fan-out via
        ``asyncio.to_thread`` (C8) so the event loop never stalls.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(
                status_code=422, detail="invalid JSON body"
            ) from None
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422, detail="body must be a JSON object"
            )
        if set(payload) - {"body", "target"}:
            raise HTTPException(
                status_code=422, detail="unsupported fields in request body"
            )
        text = payload.get("body")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(
                status_code=422, detail="refusing to send an empty message"
            )
        raw_target = payload.get("target", "all")
        if raw_target is not None and not isinstance(raw_target, str):
            raise HTTPException(
                status_code=422, detail="unknown broadcast target; nothing was sent"
            )
        device = audit_device(request) or "pwa"
        try:
            return await asyncio.to_thread(
                msg_service_.broadcast,
                device,
                text,
                "all" if raw_target is None else raw_target,
            )
        except WalkyRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MsgStoreError as exc:
            logger.error("msg broadcast refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El registro de mensajes del brain está dañado.",
            ) from exc

    @app.get("/msg/inbox")
    def msg_inbox(
        pane_id: str = Query(default="", max_length=MAX_SESSION_ID_CHARS),
    ) -> dict:
        """One pane's unread messages, marking them read (S13).

        The pane's own agent reads this through the CLI; the PWA view is
        the operator's window into the same inbox. An unknown pane is an
        ordinary empty inbox, never an error.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        if not pane_id.strip():
            raise HTTPException(
                status_code=422, detail="pane_id es obligatorio"
            )
        try:
            messages = msg_service_.inbox(pane_id)
        except MsgStoreError as exc:
            logger.error("msg inbox refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El registro de mensajes del brain está dañado.",
            ) from exc
        return {
            "pane_id": pane_id,
            "messages": [m.as_dict() for m in messages],
        }

    @app.get("/msg/who")
    def msg_who() -> dict:
        """The addressable fleet, local first (P132-01).

        ``WalkyService.who()`` (crew-aware through the federated
        service: local rows, crew peers, ``[host] unreachable``) with
        ``mask_text`` on every label — the same C1 uniformity the
        audit previews already carry. A read: device-gated like every
        read once pairing is enforced, never exempt.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        try:
            rows = msg_service_.who()
        except WalkyRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "rows": [
                {
                    "address": row.address,
                    "pane_id": row.pane_id,
                    "harness": row.harness,
                    "status": row.status,
                    "label": mask_text(row.label),
                    "you": row.you,
                }
                for row in rows
            ],
        }

    @app.get("/msg/pane")
    def msg_pane(
        pane_id: str = Query(default="", max_length=MAX_SESSION_ID_CHARS),
        limit: int = Query(default=LIST_DEFAULT_LIMIT),
    ) -> dict:
        """One pane's bidirectional message log, newest first (P132-01).

        The operator's window into the conversation: everything the
        pane received plus its own agent's sends. Read-only by
        contract — the pane log never touches the ``read`` field and
        never saves, so it cannot consume the agent's inbox the way
        ``GET /msg/inbox`` (the agent's CLI surface, unchanged) does.
        An unknown pane is an honest empty list, never an error.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        if not pane_id.strip():
            raise HTTPException(
                status_code=422, detail="pane_id es obligatorio"
            )
        try:
            messages = msg_service_.list_for_pane(pane_id, limit)
        except MsgStoreError as exc:
            logger.error("msg pane log refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El registro de mensajes del brain está dañado.",
            ) from exc
        return {
            "pane_id": pane_id,
            "messages": [m.as_dict() for m in messages],
        }

    @app.post("/msg/cancel")
    def msg_cancel(request: Request, body: MsgCancelRequest) -> dict:
        """Take back the operator's own in-flight message (P132-02).

        The sender identity is the paired device, exactly like
        ``POST /msg/send``: only the message ``operator_send`` recorded
        for THIS device may be withdrawn. A held (or queued) message
        becomes ``canceled`` and never reaches the pane; a typed one is
        past recall — the walky refusal answers 422 verbatim, and a
        message nobody knows is an honest 404.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        device = audit_device(request) or "pwa"
        try:
            outcome = msg_service_.operator_cancel(device, body.id)
        except MsgNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except WalkyRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MsgStoreError as exc:
            logger.error("msg cancel refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El registro de mensajes del brain está dañado.",
            ) from exc
        message = msg_service_.status(body.id)
        return {
            "id": message.id,
            "state": message.state,
            "reason": message.reason,
            "outcome": outcome,
        }

    @app.post("/msg/drop")
    def msg_drop(request: Request, body: MsgDropRequest) -> dict:
        """Release a held message into the pane's inbox (P132-02).

        The operator's honest close of a hold that would never deliver:
        ``held → waiting_in_inbox`` with the drop reason recorded, so
        the agent still finds the message in its CLI inbox while
        ``tick`` never types it. Any held message for the named pane
        may be dropped — the device gate on this route is the
        authority — and every refusal keeps the ledger untouched.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        device = audit_device(request) or "pwa"
        try:
            outcome = msg_service_.drop(body.pane_id, body.id, device=device)
        except MsgNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except WalkyRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MsgStoreError as exc:
            logger.error("msg drop refused: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="El registro de mensajes del brain está dañado.",
            ) from exc
        message = msg_service_.status(body.id)
        return {
            "id": message.id,
            "state": message.state,
            "reason": message.reason,
            "outcome": outcome,
        }

    @app.get("/msg/off")
    def msg_off_status(pane_id: str = Query(default="")) -> dict:
        """Read-only per-pane walky silencing state (P132-68).

        Device-gated read (never exempt). Validates ``pane_id`` manually so
        blank, oversized, or control-character values return a fixed 422
        detail with zero echo. Never mutates ``off.json`` or ``ledger.json``.
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        if (
            not pane_id.strip()
            or len(pane_id) > MAX_SESSION_ID_CHARS
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in pane_id)
        ):
            raise HTTPException(status_code=422, detail="invalid pane_id")
        return {
            "pane_id": pane_id,
            "off": msg_service_.is_off(pane_id),
        }

    @app.post("/msg/off")
    async def msg_off(request: Request) -> dict:
        """Silence or re-enable agent walky typing for one pane (P132-68).

        Manual JSON validation (C5) ensures malformed payloads, extra
        keys, invalid ``pane_id``, or non-boolean ``off`` values return a
        fixed 422 message with zero input echo. Offloads synchronous disk
        and lock operations via ``asyncio.to_thread`` (C8).
        """
        if msg_service_ is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Los mensajes del brain no están disponibles: el registro "
                    "de mensajes está dañado (revisa el arranque)."
                ),
            )
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(
                status_code=422, detail="invalid JSON body"
            ) from None
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422, detail="body must be a JSON object"
            )
        if set(payload) != {"pane_id", "off"}:
            raise HTTPException(
                status_code=422,
                detail="request body must contain only pane_id and off",
            )
        pane_id = payload["pane_id"]
        if (
            not isinstance(pane_id, str)
            or not pane_id.strip()
            or len(pane_id) > MAX_SESSION_ID_CHARS
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in pane_id)
        ):
            raise HTTPException(status_code=422, detail="invalid pane_id")
        off = payload["off"]
        if not isinstance(off, bool):
            raise HTTPException(status_code=422, detail="off must be a boolean")
        device = audit_device(request) or "pwa"
        try:
            result = await asyncio.to_thread(
                msg_service_.set_off,
                pane_id,
                off,
                device=device,
            )
        except WalkyRefusal as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MsgStoreError:
            logger.error("msg off refused: store corrupt")
            raise HTTPException(
                status_code=500,
                detail="El registro de silencio de walky está dañado.",
            ) from None
        return {
            "pane_id": pane_id,
            "off": bool(result),
        }

    # ── Operator surfaces (S3, doc 06) — read dock + two writes ──────

    @app.get("/operator/config")
    def operator_config_route(agent: Optional[str] = Query(default=None)) -> dict:
        """The four operator surfaces resolved for one agent family.

        The contract is FROZEN for the PWA: quick replies carry their
        verbatim text, commands their slash text, key presets their
        key sequence, and launchers ONLY their identity — the argv of a
        launcher row NEVER crosses this route. Scoped rows REPLACE the
        global catalog for their family (doc 06 substitution rule);
        files reload by mtime on the next request, no restart.
        """
        pane = operator_config.for_pane(agent or "")
        return {
            "quick_replies": [
                {"id": row.id, "label": row.label, "text": row.text}
                for row in pane.quick_replies
            ],
            "commands": [
                # PN-20 (B1 seam, lead-adjudicated): the operator's
                # confirm marking rides additively, no_prompts style —
                # an explicit boolean per row; old clients ignore it.
                {"id": row.id, "label": row.label, "command": row.command,
                 "confirm": row.confirm}
                for row in pane.commands
            ],
            "key_presets": [
                # PN-20: the operator's danger marking rides additively.
                {"id": row.id, "label": row.label, "keys": list(row.keys),
                 "danger": row.danger}
                for row in pane.key_presets
            ],
            "launchers": [
                {"id": row.id, "label": row.label, "no_prompts": row.no_prompts}
                for row in operator_config.launchers()
            ],
        }

    _claude_cmd_control_re = re.compile(r"[\x00-\x1f\x7f-\x9f]")

    @app.get("/operator/claude-commands")
    async def operator_claude_commands_route(
        pane_id: Optional[str] = Query(default=None),
    ) -> dict:
        """Bounded `.claude/commands` discovery for one live pane (P132-17b).

        Resolves ``cwd`` and ``harness`` strictly server-side from the live
        pane — any client-supplied ``cwd`` query parameter is ignored. Runs
        pane lookup and bounded disk discovery off the event loop via
        ``asyncio.to_thread`` with a 30 s thread-safe TTL cache.
        """
        def _resolve_and_load() -> tuple[Optional[str], list[dict]]:
            raw_pane = pane_id if isinstance(pane_id, str) else None
            if raw_pane:
                if (
                    len(raw_pane) > MAX_SESSION_ID_CHARS
                    or _claude_cmd_control_re.search(raw_pane)
                ):
                    raise HTTPException(status_code=404, detail="unknown_pane")
                try:
                    peer = crew_remote_peer(raw_pane)
                except HTTPException:
                    raise HTTPException(
                        status_code=404, detail="unknown_pane"
                    ) from None
                if peer is not None:
                    raise HTTPException(status_code=404, detail="unknown_pane")
                pane_lookup = getattr(tools, "pane_info", None)
                info = pane_lookup(raw_pane) if callable(pane_lookup) else None
                if not isinstance(info, dict) or info.get("pane_id") != raw_pane:
                    raise HTTPException(status_code=404, detail="unknown_pane")
                resolved_id: Optional[str] = info.get("pane_id")
                raw_cwd = info.get("cwd")
                harness = info.get("agent")
            else:
                resolve_fn = getattr(tools, "resolve_target", None)
                try:
                    target = resolve_fn(None) if callable(resolve_fn) else None
                except Exception:  # noqa: BLE001 — fail-soft when no pane focused
                    target = None
                if target is None:
                    return None, []
                resolved_id = getattr(target, "pane_id", None)
                raw_cwd = getattr(target, "cwd", None)
                harness = getattr(target, "agent", None)

            if not raw_cwd or not isinstance(raw_cwd, str):
                return resolved_id, []
            cwd_path = Path(raw_cwd)
            home_path = Path.home()
            key = claude_command_cache_key(cwd_path, harness, home_path)
            with claude_commands_lock:
                rows = claude_commands_cache.get_or_load(
                    key,
                    lambda: discover_claude_commands(
                        cwd=cwd_path,
                        harness=harness,
                        home_dir=home_path,
                    ),
                )
            return resolved_id, rows

        try:
            resolved_id, rows = await asyncio.to_thread(_resolve_and_load)
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001 — never 500 or leak paths/secrets
            logger.warning("claude-commands discovery failed unexpectedly")
            return {"commands": [], "pane_id": None, "truncated": False}
        return {
            "commands": rows,
            "pane_id": resolved_id,
            "truncated": len(rows) >= MAX_CLAUDE_COMMANDS,
        }

    @app.post("/operator/launch")
    def operator_launch(request: Request, body: OperatorLaunchRequest) -> dict:
        """Executes ONE allowlisted launcher row in a fresh shell tab.

        The client names a row by id; the plan (argv → shell line, cwd)
        is derived ONLY from the operator's validated file. An unknown
        id is a 404; a ``no_prompts`` row without the explicit
        confirmation and a configured cwd that no longer exists are
        409s with their reason words; a multiplexer failure is a 502.
        Every attempt is audited as ``operator.launch``.
        """
        try:
            plan = operator_config.launch_plan(body.id, confirm=body.confirm)
        except UnknownRowError:
            audit_log.record({
                "action": "operator.launch",
                "device": audit_device(request),
                "detail": {"outcome": "unknown", "id": body.id},
            })
            raise HTTPException(status_code=404, detail="unknown launcher row")
        except LaunchRefusedError as exc:
            audit_log.record({
                "action": "operator.launch",
                "device": audit_device(request),
                "detail": {"outcome": exc.reason, "id": body.id},
            })
            raise HTTPException(status_code=409, detail=exc.reason)
        try:
            created = tools.launch_operator_tab(
                plan.label, plan.cwd, plan.command_line
            )
        except Exception as exc:  # noqa: BLE001 — the mux surfaces its failure
            audit_log.record({
                "action": "operator.launch",
                "device": audit_device(request),
                "detail": {"outcome": "error", "id": body.id},
            })
            raise HTTPException(
                status_code=502,
                detail=f"No se pudo lanzar {plan.label!r}: {exc}",
            ) from exc
        audit_log.record({
            "action": "operator.launch",
            "pane_id": created.get("pane_id"),
            "device": audit_device(request),
            "detail": {
                "outcome": "executed", "id": body.id,
                "pane_id": created.get("pane_id"),
            },
        })
        # POST-14: the executed shell line, verbatim from the plan.
        sent_log.record(
            "launch",
            created.get("pane_id"),
            audit_device(request),
            plan.command_line,
        )
        return {
            "ok": True,
            "id": body.id,
            "label": plan.label,
            "tab_id": created.get("tab_id"),
            "pane_id": created.get("pane_id"),
        }

    # ── Session launch from the PWA (parity-f7c S1, doc 03 §1–§2) ──────

    @app.get("/session/roots")
    def session_roots() -> dict:
        """The "New" sheet's pickers in one read: roots + spaces +
        recents + harnesses.

        Roots come from the operator's validated ``roots.toml`` (row by
        row, mtime reload); spaces are EVERY herdr workspace (S1b, L11)
        with a cwd derived from its own live panes — every pane carries
        one (T5b), so a workspace with no running agent resolves too,
        and the ones with no live pane at all keep ``cwd: null``;
        recents are the deduplicated cwds of live panes that fall
        INSIDE a configured root, newest first, capped; the harness
        list is the CLOSED registry list, folded here so the sheet
        opens with a single round-trip. Unconfigured roots or a failed
        workspace listing degrade honestly to empty lists — the WRITE
        route is the one that fails closed. ``mux`` (f7f S4, additive)
        names the active multiplexer and its children so the
        conversation sheet's Espacios section can explain what the
        declared capabilities do not carry."""
        roots = operator_config.roots()
        herd = tools.herd()
        workspaces = tools.list_workspaces()
        panes = _listed_panes(tools) if workspaces else None
        recents = _recent_cwds(herd, roots) if roots else []
        spaces = _workspace_spaces(workspaces, panes, herd, roots)
        return {
            "roots": [{"path": root.path, "label": root.label} for root in roots],
            "spaces": spaces,
            "recents": recents,
            "harnesses": list(session_launcher.launchable_harnesses()),
            "mux": _mux_summary(tools),
            "favourites": folder_favourites.list(),
        }

    # ── Folder favourites & roots-bounded browsing (P132-35b) ─────────

    @app.get("/session/folders")
    def session_folders() -> dict:
        """Offered folder pickers in one strings-only read: roots,
        recents and persisted favourites. Listing favourites never stats
        or checks existence of stored paths."""
        roots = operator_config.roots()
        herd = tools.herd()
        recents = _recent_cwds(herd, roots) if roots else []
        return {
            "roots": [{"path": root.path, "label": root.label} for root in roots],
            "recents": recents,
            "favourites": folder_favourites.list(),
        }

    @app.post("/session/folders/star")
    async def session_folders_star(request: Request) -> dict:
        """Star or unstar one already-offered folder path (roots ∪ recents).

        Body is validated manually so 422 refusals never echo raw client
        values (C5). Every attempt is audited as ``session.folders.star``
        with outcome, ``starred`` bool and path length only."""
        device = audit_device(request)

        def _audit(
            outcome: str,
            *,
            starred: Optional[bool] = None,
            chars: Optional[int] = None,
        ) -> None:
            detail: dict = {"outcome": outcome}
            if starred is not None:
                detail["starred"] = starred
            if chars is not None:
                detail["chars"] = chars
            audit_log.record({
                "action": "session.folders.star",
                "device": device,
                "detail": detail,
            })

        try:
            payload = await request.json()
        except ValueError:
            _audit("invalid_body")
            raise HTTPException(
                status_code=422,
                detail='cuerpo invalido: se espera {"path": "<str>", "starred": <bool>}',
            ) from None
        if (
            not isinstance(payload, dict)
            or set(payload) != {"path", "starred"}
            or not isinstance(payload["path"], str)
            or not isinstance(payload["starred"], bool)
        ):
            _audit("invalid_body")
            raise HTTPException(
                status_code=422,
                detail='cuerpo invalido: se espera {"path": "<str>", "starred": <bool>}',
            )
        raw_path: str = payload["path"]
        starred: bool = payload["starred"]
        chars = len(raw_path)

        roots = operator_config.roots()
        herd = tools.herd() if starred else []
        offered = (
            [root.path for root in roots]
            + [row["cwd"] for row in (_recent_cwds(herd, roots) if roots else [])]
            if starred
            else ()
        )
        try:
            favourites = folder_favourites.star(
                raw_path, starred=starred, offered_paths=offered
            )
        except folder_store_module.FolderUnknownError:
            _audit("folders.unknown", starred=starred, chars=chars)
            raise HTTPException(status_code=422, detail="folders.unknown") from None
        except folder_store_module.FavouritesFullError:
            _audit("favourites_full", starred=starred, chars=chars)
            raise HTTPException(status_code=409, detail="favourites_full") from None
        except folder_store_module.FolderWriteError:
            _audit("write_failed", starred=starred, chars=chars)
            raise HTTPException(
                status_code=500, detail="no se pudo guardar las favoritas"
            ) from None

        _audit("starred" if starred else "unstarred", starred=starred, chars=chars)
        return {"favourites": favourites, "starred": starred}

    @app.get("/session/folders/complete")
    def session_folders_complete(path: str = Query(default="")) -> dict:
        """Roots-bounded folder typeahead; every refusal is uniform 404."""
        roots = operator_config.roots()
        try:
            return folder_store_module.complete_folders(path, roots)
        except folder_store_module.UnknownPathError:
            raise HTTPException(status_code=404, detail="unknown-path") from None

    @app.get("/session/folders/browse")
    def session_folders_browse(path: str = Query(default="")) -> dict:
        """Roots-bounded folder listing; every refusal is uniform 404."""
        roots = operator_config.roots()
        try:
            return folder_store_module.browse_folders(path, roots)
        except folder_store_module.UnknownPathError:
            raise HTTPException(status_code=404, detail="unknown-path") from None

    # ── Added launchers (P132-38): recipe rows, never client argv ─────

    # Fixed 422 strings (C5): a refusal never echoes a client key or value.
    _ADDED_ADD_INVALID = (
        'cuerpo invalido: se espera {"label": "<str>", "harness": "<str>", "options": {}}'
    )
    _ADDED_REMOVE_INVALID = 'cuerpo invalido: se espera {"id": "<str>"}'
    _ADDED_RENAME_INVALID = (
        'cuerpo invalido: se espera {"id": "<str>", "label": "<str>"}'
    )
    _ADDED_WRITE_FAILED = "no se pudo guardar el lanzador añadido"

    def _added_public(entry: launchers_added_module.AddedLauncher) -> dict:
        """One added launcher as a client sees it: its identity and its own
        recipe choices. The argv NEVER crosses a read route (the row
        launches by id through /operator/launch like any other)."""
        return {
            "id": entry.id,
            "label": entry.label,
            "harness": entry.harness,
            "options": dict(entry.options),
            "no_prompts": entry.no_prompts,
        }

    def _added_audit(action: str, request: Request, outcome: str, **meta) -> None:
        """One line per attempt: outcome plus the metadata that is KNOWN
        (the minted entry id, a canonical harness name, a label LENGTH) —
        never the label text, an option value or the argv (S5)."""
        detail: dict = {"outcome": outcome}
        for key in ("entry_id", "harness", "label_len"):
            if meta.get(key) is not None:
                detail[key] = meta[key]
        audit_log.record({
            "action": action,
            "device": audit_device(request),
            "detail": detail,
        })

    @app.get("/session/launchers/added")
    def session_launchers_added() -> dict:
        """The added launchers, the recipe catalog a client may choose from,
        the corrupt flag and the cap (device-gated read, never exempt).

        A corrupt file reads as no entries with ``corrupt: true``; a
        tampered or stale row is simply absent (re-verified on read)."""
        entries, corrupt = added_launchers.snapshot()
        return {
            "entries": [_added_public(entry) for entry in entries],
            "recipes": recipes_module.recipe_catalog(),
            "corrupt": corrupt,
            "max_entries": launchers_added_module.MAX_ADDED_LAUNCHERS,
        }

    @app.post("/session/launchers/added")
    async def session_launchers_added_add(request: Request) -> dict:
        """Append one RECIPE row: ``{label, harness, options}`` and nothing
        else — a client-supplied ``argv`` or ``command`` is an unexpected
        key (422). The command line is built server-side from the
        versioned table; the store write runs off the event loop via
        ``asyncio.to_thread`` (C8). Every attempt is audited as
        ``launcher.added.add``."""
        def _audit(outcome: str, **meta) -> None:
            _added_audit("launcher.added.add", request, outcome, **meta)

        try:
            payload = await request.json()
        except ValueError:
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail=_ADDED_ADD_INVALID) from None
        if not (
            isinstance(payload, dict)
            and set(payload) == {"label", "harness", "options"}
            and isinstance(payload["label"], str)
            and isinstance(payload["harness"], str)
            and isinstance(payload["options"], dict)
        ):
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail=_ADDED_ADD_INVALID)
        label: str = payload["label"]
        harness: str = payload["harness"]
        options: dict = payload["options"]
        label_len = len(label)
        # Only a CANONICAL table name is ever audited — never raw input.
        known = recipes_module.canonical_harness(harness)
        try:
            entry = await asyncio.to_thread(
                added_launchers.add_entry, label, harness, options
            )
        except launchers_added_module.InvalidLabelError:
            _audit("invalid_label", label_len=label_len)
            raise HTTPException(
                status_code=422, detail="launchers.invalid_label"
            ) from None
        except recipes_module.RecipeError as exc:
            _audit(exc.reason, harness=known, label_len=label_len)
            raise HTTPException(
                status_code=422, detail=f"launchers.{exc.reason}"
            ) from None
        except launchers_added_module.DuplicateLauncherError:
            _audit("duplicate", harness=known, label_len=label_len)
            raise HTTPException(
                status_code=409, detail="launchers.duplicate"
            ) from None
        except launchers_added_module.LaunchersLimitError:
            _audit("limit_reached", harness=known, label_len=label_len)
            raise HTTPException(
                status_code=409, detail="launchers.limit_reached"
            ) from None
        except launchers_added_module.CorruptStoreError:
            _audit("corrupt", harness=known, label_len=label_len)
            raise HTTPException(
                status_code=409, detail="launchers.corrupt"
            ) from None
        except launchers_added_module.LauncherWriteError:
            _audit("write_failed", harness=known, label_len=label_len)
            raise HTTPException(
                status_code=500, detail=_ADDED_WRITE_FAILED
            ) from None
        _audit("added", entry_id=entry.id, harness=entry.harness, label_len=label_len)
        return {"ok": True, "entry": _added_public(entry)}

    @app.post("/session/launchers/added/remove")
    async def session_launchers_added_remove(request: Request) -> dict:
        """Remove one added launcher by its minted id (``{id}`` only). A
        corrupt store refuses without touching the file; an id that is
        not there (or no longer reconstructs) is a 404. Audited as
        ``launcher.added.remove``; the write runs via ``asyncio.to_thread``."""
        def _audit(outcome: str, **meta) -> None:
            _added_audit("launcher.added.remove", request, outcome, **meta)

        try:
            payload = await request.json()
        except ValueError:
            _audit("invalid_body")
            raise HTTPException(
                status_code=422, detail=_ADDED_REMOVE_INVALID
            ) from None
        if not (
            isinstance(payload, dict)
            and set(payload) == {"id"}
            and launchers_added_module.valid_entry_id(payload["id"])
        ):
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail=_ADDED_REMOVE_INVALID)
        entry_id: str = payload["id"]
        try:
            await asyncio.to_thread(added_launchers.remove_entry, entry_id)
        except launchers_added_module.CorruptStoreError:
            _audit("corrupt", entry_id=entry_id)
            raise HTTPException(status_code=409, detail="launchers.corrupt") from None
        except launchers_added_module.UnknownEntryError:
            _audit("unknown", entry_id=entry_id)
            raise HTTPException(
                status_code=404, detail="launchers.unknown"
            ) from None
        except launchers_added_module.LauncherWriteError:
            _audit("write_failed", entry_id=entry_id)
            raise HTTPException(status_code=500, detail=_ADDED_WRITE_FAILED) from None
        _audit("removed", entry_id=entry_id)
        return {"ok": True, "id": entry_id}

    @app.post("/session/launchers/added/rename")
    async def session_launchers_added_rename(request: Request) -> dict:
        """Relabel one added launcher (``{id, label}`` only — the recipe
        is untouched). Audited as ``launcher.added.rename``; the write runs
        via ``asyncio.to_thread``."""
        def _audit(outcome: str, **meta) -> None:
            _added_audit("launcher.added.rename", request, outcome, **meta)

        try:
            payload = await request.json()
        except ValueError:
            _audit("invalid_body")
            raise HTTPException(
                status_code=422, detail=_ADDED_RENAME_INVALID
            ) from None
        if not (
            isinstance(payload, dict)
            and set(payload) == {"id", "label"}
            and launchers_added_module.valid_entry_id(payload["id"])
            and isinstance(payload["label"], str)
        ):
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail=_ADDED_RENAME_INVALID)
        entry_id: str = payload["id"]
        label: str = payload["label"]
        label_len = len(label)
        try:
            entry = await asyncio.to_thread(
                added_launchers.rename_entry, entry_id, label
            )
        except launchers_added_module.InvalidLabelError:
            _audit("invalid_label", entry_id=entry_id, label_len=label_len)
            raise HTTPException(
                status_code=422, detail="launchers.invalid_label"
            ) from None
        except launchers_added_module.CorruptStoreError:
            _audit("corrupt", entry_id=entry_id)
            raise HTTPException(status_code=409, detail="launchers.corrupt") from None
        except launchers_added_module.UnknownEntryError:
            _audit("unknown", entry_id=entry_id)
            raise HTTPException(
                status_code=404, detail="launchers.unknown"
            ) from None
        except launchers_added_module.LauncherWriteError:
            _audit("write_failed", entry_id=entry_id)
            raise HTTPException(status_code=500, detail=_ADDED_WRITE_FAILED) from None
        _audit("renamed", entry_id=entry.id, label_len=label_len)
        return {"ok": True, "entry": _added_public(entry)}

    # ── Hardened git worktrees (P132-33b, Q18) ────────────────────────

    @app.get("/session/worktree/plan")
    def session_worktree_plan(
        cwd: str = Query(default=""),
        branch: str = Query(default=""),
        base: Optional[str] = Query(default=None),
        parent: Optional[str] = Query(default=None),
        folder: Optional[str] = Query(default=None),
    ) -> dict:
        """Strictly read-only Q18 worktree plan preview (device-gated read).

        Never creates directories, branches, or git state; always answers
        HTTP 200 with the structured plan or typed refusal payload."""
        p_clean = (parent or "").strip() or None
        f_clean = (folder or "").strip() or None
        if p_clean is not None and f_clean is not None and p_clean != f_clean:
            return {
                "ok": False,
                "reason": worktree_service.FOLDER_INVALID,
                "detail": "specify either parent or folder, not both",
            }
        effective_parent = p_clean if p_clean is not None else f_clean
        roots = [r.path for r in operator_config.roots()]
        return worktree_service.plan_worktree(
            cwd,
            branch,
            base=base or None,
            parent=effective_parent,
            roots=roots,
        )

    @app.post("/session/worktree")
    async def session_worktree_create(request: Request) -> dict:
        """Create a Q18-bounded git worktree and optionally launch an agent.

        Body is validated manually so 422 refusals never echo raw client
        values/secrets (C5). Preflight gates (roots, harness, workspace)
        run BEFORE touching disk. When ``request_id`` is provided, the
        whole operation is wrapped in ``launch_receipts.launch_once``
        under the ``worktree:<id>`` namespace so it cannot collide with
        ``/session/new`` receipts and failures remain retryable."""
        device = audit_device(request)

        def _audit(
            outcome: str,
            *,
            existed: Optional[bool] = None,
            harness_name: Optional[str] = None,
            pane_id: Optional[str] = None,
            chars: Optional[dict] = None,
        ) -> None:
            detail: dict = {"outcome": outcome}
            if existed is not None:
                detail["existed"] = bool(existed)
            if harness_name is not None:
                detail["harness"] = harness_name
            if chars is not None:
                detail["chars"] = chars
            entry: dict = {
                "action": "session.worktree",
                "device": device,
                "detail": detail,
            }
            if pane_id is not None:
                entry["pane_id"] = pane_id
            audit_log.record(entry)

        allowed_keys = {
            "cwd",
            "branch",
            "base",
            "parent",
            "folder",
            "request_id",
            "harness",
            "title",
            "task",
            "workspace_id",
        }
        optional_str_keys = allowed_keys - {"cwd", "branch"}

        try:
            payload = await request.json()
        except ValueError:
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail="invalid_body") from None
        if (
            not isinstance(payload, dict)
            or not set(payload).issubset(allowed_keys)
            or not isinstance(payload.get("cwd"), str)
            or not isinstance(payload.get("branch"), str)
        ):
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail="invalid_body")
        for key in optional_str_keys:
            if key in payload and payload[key] is not None and not isinstance(payload[key], str):
                _audit("invalid_body")
                raise HTTPException(status_code=422, detail="invalid_body")

        raw_cwd: str = payload["cwd"]
        raw_branch: str = payload["branch"]
        raw_parent = payload.get("parent")
        raw_folder = payload.get("folder")
        p_clean = raw_parent.strip() if isinstance(raw_parent, str) and raw_parent.strip() else None
        f_clean = raw_folder.strip() if isinstance(raw_folder, str) and raw_folder.strip() else None
        if p_clean is not None and f_clean is not None and p_clean != f_clean:
            _audit("invalid_body")
            raise HTTPException(status_code=422, detail="invalid_body")
        effective_parent = p_clean if p_clean is not None else f_clean

        raw_base = payload.get("base")
        base_arg = raw_base.strip() if isinstance(raw_base, str) and raw_base.strip() else None
        raw_request_id = payload.get("request_id")
        request_id = (
            raw_request_id.strip()
            if isinstance(raw_request_id, str) and raw_request_id.strip()
            else None
        )
        raw_harness = payload.get("harness")
        harness_in = (
            raw_harness.strip()
            if isinstance(raw_harness, str) and raw_harness.strip()
            else None
        )
        raw_title = payload.get("title")
        title_in = raw_title.strip() if isinstance(raw_title, str) else ""
        raw_task = payload.get("task")
        task_in = raw_task.strip() if isinstance(raw_task, str) else ""
        raw_workspace_id = payload.get("workspace_id")
        workspace_id = (
            raw_workspace_id.strip()
            if isinstance(raw_workspace_id, str) and raw_workspace_id.strip()
            else None
        )

        # Preflight gates BEFORE creating anything on disk.
        roots = operator_config.roots()
        if not roots:
            _audit("roots_unconfigured", chars={"branch": len(raw_branch)})
            raise HTTPException(status_code=422, detail="roots_unconfigured")

        harness: Optional[str] = None
        if harness_in is not None:
            harness = session_launcher.resolve_launch_harness(harness_in)
            if harness is None:
                _audit("unknown_harness", chars={"branch": len(raw_branch)})
                raise HTTPException(status_code=422, detail="unknown_harness")

        if workspace_id is not None and not await asyncio.to_thread(
            _known_workspace, tools, workspace_id
        ):
            _audit("unknown_workspace", harness_name=harness, chars={"branch": len(raw_branch)})
            raise HTTPException(status_code=422, detail="unknown_workspace")

        root_paths = [r.path for r in roots]

        def do_worktree() -> dict:
            created = worktree_service.create_worktree(
                raw_cwd,
                raw_branch,
                base=base_arg,
                parent=effective_parent,
                roots=root_paths,
            )
            if not created.get("ok"):
                reason = str(created.get("reason") or worktree_service.CREATE_FAILED)
                if reason == worktree_service.TARGET_EXISTS:
                    status = 409
                elif reason == worktree_service.CREATE_FAILED:
                    status = 502
                else:
                    status = 422
                _audit(
                    reason,
                    existed=False,
                    harness_name=harness,
                    chars={"branch": len(raw_branch)},
                )
                raise HTTPException(status_code=status, detail=reason)

            existed = bool(created.get("existed"))
            target = created["target"]
            branch_name = created["branch"]
            pane_id: Optional[str] = None
            result: Optional[str] = None

            if harness is not None:
                title = title_in or f"{harness} · {Path(target).name}"
                if workspace_id:
                    result = tools.create_session(
                        harness, title, task_in, target, workspace_id=workspace_id
                    )
                else:
                    result = tools.create_session(harness, title, task_in, target)
                created_agent = getattr(tools, "last_created", None)
                created_agent = created_agent() if callable(created_agent) else None
                pane_id = created_agent.pane_id if created_agent is not None else None
                outcome = (
                    "error"
                    if isinstance(result, str) and result.startswith("error")
                    else "executed"
                )
                _audit(
                    outcome,
                    existed=existed,
                    harness_name=harness,
                    pane_id=pane_id,
                    chars={
                        "branch": len(branch_name),
                        "title": len(title),
                        "task": len(task_in),
                    },
                )
                if outcome == "executed":
                    sent_log.record("session", pane_id, device, task_in or title)
                else:
                    raise HTTPException(status_code=502, detail=result)
            else:
                _audit(
                    "executed",
                    existed=existed,
                    chars={"branch": len(branch_name)},
                )

            return {
                "ok": True,
                "target": target,
                "branch": branch_name,
                "existed": existed,
                "pane_id": pane_id,
                "result": result,
            }

        if request_id is None:
            return await asyncio.to_thread(do_worktree)
        return await asyncio.to_thread(
            launch_receipts.launch_once, f"worktree:{request_id}", do_worktree
        )

    @app.post("/session/new")
    def session_new(request: Request, body: SessionNewRequest) -> dict:
        """Launches a new session through the SAME create_session as voice.

        The PWA never composes a launch: ``harness`` must be one of the
        registry's canonical names (aliases are refused — the closed
        list answers which connectors this build has), and ``cwd`` must
        resolve to an existing directory inside a configured root, so
        ``..`` and symlink escapes die at the resolve. With no roots
        configured the route refuses EVERYTHING (fail-closed: the
        operator configures roots first). ``task`` is free text — the
        destructive guard is the PWA's second tap (doc 03), the server
        does not censor. The route is PWA-only: voice already has its
        own gated ``create_session`` tool, so nothing here joins
        ``TOOLS_SCHEMA``. Audited as ``session.new`` with device
        attribution and LENGTHS, never content.

        Idempotent when ``request_id`` is present (S2, doc 03 §4): the
        receipt store registers the id only AFTER every refusal passed
        and only on SUCCESS, so a repeated (or concurrent) request
        replays the cached first response — one tab, one audit line —
        while a failed launch stays retryable under the same id."""
        def refuse(reason: str) -> None:
            audit_log.record({
                "action": "session.new",
                "device": audit_device(request),
                "detail": {"outcome": reason},
            })
            raise HTTPException(status_code=422, detail=reason)

        roots = operator_config.roots()
        if not roots:
            refuse("roots_unconfigured")
        harness = session_launcher.resolve_launch_harness(body.harness)
        if harness is None:
            refuse("unknown_harness")
        resolved = _resolved_within_roots(body.cwd, roots)
        if resolved is None:
            refuse("root_not_allowed")
        workspace_id = (body.workspace_id or "").strip() or None
        if workspace_id is not None and not _known_workspace(tools, workspace_id):
            # S1b: after the unchanged cwd gate — a workspace the
            # listing never named targets nothing.
            refuse("unknown_workspace")
        title = (body.title or "").strip() or f"{harness} · {Path(resolved).name}"
        task = (body.task or "").strip()
        request_id = (body.request_id or "").strip() or None

        def do_launch() -> dict:
            if workspace_id:
                result = tools.create_session(
                    harness, title, task, resolved, workspace_id=workspace_id
                )
            else:
                result = tools.create_session(harness, title, task, resolved)
            # The same pane handle the approve replay reads: the created
            # AgentInfo, when the double kept the property.
            created = getattr(tools, "last_created", None)
            created = created() if callable(created) else None
            pane_id = created.pane_id if created is not None else None
            outcome = "error" if result.startswith("error") else "executed"
            detail = {
                "outcome": outcome,
                "harness": harness,
                "cwd": resolved,
                # Lengths only — the same discipline as /ask (doc 02 §3).
                "chars": {"title": len(title), "task": len(task)},
                "pane_id": pane_id,
            }
            if workspace_id:
                detail["workspace_id"] = workspace_id
            audit_log.record({
                "action": "session.new",
                "pane_id": pane_id,
                "device": audit_device(request),
                "detail": detail,
            })
            if outcome == "executed":
                # POST-14: the operator's task line, or the composed
                # title when the launch carried no task.
                sent_log.record(
                    "session",
                    pane_id,
                    audit_device(request),
                    task or title,
                )
            if outcome == "error":
                raise HTTPException(status_code=502, detail=result)
            return {"ok": True, "result": result, "pane_id": pane_id}

        if request_id is None:
            return do_launch()
        return launch_receipts.launch_once(request_id, do_launch)

    @app.get("/sessions/recent")
    def sessions_recent(harness: Optional[str] = None) -> dict:
        """The "Retomar" picker's data (parity-f7c S3, doc 03 §3): the
        resume-ENABLED harness list (evidence-backed argv forms only —
        criterion 3: don't offer what you can't resume) plus that
        harness's recent conversations from the EXISTING transcript
        readers. Every row carries a cwd the store itself recorded AND
        that resolves inside a configured root (a conversation you
        cannot reopen in an allowed folder is not offered), the title
        masked then clipped, newest first, capped. Unknown, disabled or
        unconfigured all degrade to an EMPTY list — a read never
        errors."""
        name = (harness or "").strip().lower()
        roots = operator_config.roots()
        sessions: list = []
        if name and name in RESUME_COMMANDS and roots:
            for row in recent_sessions(name, cap=SESSIONS_RECENT_CAP):
                resolved = _resolved_within_roots(str(row.get("cwd") or ""), roots)
                if resolved is None:
                    continue
                sessions.append({
                    "session_id": row.get("session_id") or "",
                    # Mask BEFORE clipping (S14): a secret spanning the
                    # cut must not leak its surviving half.
                    "title": mask_text(str(row.get("title") or ""))[:SESSIONS_TITLE_CHARS],
                    "cwd": resolved,
                    "last_ts": row.get("last_ts"),
                })
                if len(sessions) >= SESSIONS_RECENT_CAP:
                    break
        return {"harnesses": sorted(RESUME_COMMANDS), "sessions": sessions}

    @app.post("/session/resume")
    def session_resume(request: Request, body: SessionResumeRequest) -> dict:
        """Reopens one past conversation in its own folder (S3, doc 03 §3).

        The PWA names a harness from the VERIFIED resume table and one
        of its own session ids; the server alone resolves the folder —
        ``resume_target`` reads it from the transcript store, and a cwd
        the store cannot name (or one outside the operator's roots) is
        a 422, never a guess. The launch itself rides the SAME seams
        ``create_session`` rides (``BrainTools.resume_session``:
        ``create_tab`` + the typed verified argv), under the SAME
        receipt idempotency as /session/new. Audited as
        ``session.resume`` with device attribution; the detail carries
        the harness, the session id and the outcome — ids, never
        conversation content."""
        def refuse(reason: str) -> None:
            audit_log.record({
                "action": "session.resume",
                "device": audit_device(request),
                "detail": {"outcome": reason},
            })
            raise HTTPException(status_code=422, detail=reason)

        roots = operator_config.roots()
        if not roots:
            refuse("roots_unconfigured")
        harness = session_launcher.resolve_launch_harness(body.harness)
        session_id = (body.session_id or "").strip()
        if harness is None:
            refuse("unknown_harness")
        if harness not in RESUME_COMMANDS:
            refuse("resume_not_enabled")
        target = resume_target(harness, session_id)
        if target is None:
            refuse("unknown_session")
        raw_cwd = str(target.get("cwd") or "").strip()
        resolved = _resolved_within_roots(raw_cwd, roots) if raw_cwd else None
        if resolved is None:
            # A folder the store does not name, or one outside the
            # operator's roots: both refused — the session's folder is
            # never guessed and never client input.
            refuse("cwd_unknown" if not raw_cwd else "root_not_allowed")
        workspace_id = (body.workspace_id or "").strip() or None
        if workspace_id is not None and not _known_workspace(tools, workspace_id):
            # S1b, after the unchanged validation order: an unlisted
            # workspace targets nothing.
            refuse("unknown_workspace")
        title = str(target.get("title") or "")
        request_id = (body.request_id or "").strip() or None

        def do_resume() -> dict:
            if workspace_id:
                result = tools.resume_session(
                    harness, session_id, resolved, title, workspace_id=workspace_id
                )
            else:
                result = tools.resume_session(harness, session_id, resolved, title)
            created = getattr(tools, "last_created", None)
            created = created() if callable(created) else None
            pane_id = created.pane_id if created is not None else None
            outcome = "error" if result.startswith("error") else "executed"
            detail = {
                "outcome": outcome,
                "harness": harness,
                "session_id": session_id,
                "pane_id": pane_id,
            }
            if workspace_id:
                detail["workspace_id"] = workspace_id
            audit_log.record({
                "action": "session.resume",
                "pane_id": pane_id,
                "device": audit_device(request),
                "detail": detail,
            })
            if outcome == "executed":
                # POST-14: the resumed conversation's identity — the
                # argv itself is composed inside the tool seam.
                sent_log.record(
                    "session",
                    pane_id,
                    audit_device(request),
                    f"{harness} {session_id}",
                )
            if outcome == "error":
                raise HTTPException(status_code=502, detail=result)
            return {"ok": True, "result": result, "pane_id": pane_id}

        if request_id is None:
            return do_resume()
        return launch_receipts.launch_once(request_id, do_resume)

    @app.post("/workspace/focus")
    def workspace_focus(request: Request, body: WorkspaceFocusRequest) -> dict:
        """Focuses one herdr workspace from the PWA (f7f S4, doc 03 §5).

        The client names exactly one workspace the live listing must
        have shown (unknown ⇒ 422 ``unknown_workspace``, the same
        fail-closed discipline as /session/new's workspace targeting —
        a workspace the server cannot vouch for targets nothing). The
        focus rides ``BrainTools.focus_workspace`` — the same degraded
        mux seam ``list_workspaces`` rides — so a multiplexer with no
        herdr child answers 422 ``workspaces_unsupported`` (the PWA
        explains this from the declared capabilities BEFORE posting;
        this is the backstop) and a CLI failure answers 502 with the
        detail. Every attempt is audited as ``workspace.focus`` with
        device attribution, the outcome and the workspace id — ids
        never content. PWA-only: the voice tools keep their own gated
        surface; nothing here joins ``TOOLS_SCHEMA``.
        """
        def refuse(reason: str) -> None:
            audit_log.record({
                "action": "workspace.focus",
                "device": audit_device(request),
                "detail": {"outcome": reason, "workspace_id": body.workspace_id},
            })
            raise HTTPException(status_code=422, detail=reason)

        workspace_id = (body.workspace_id or "").strip()
        if not workspace_id or not _known_workspace(tools, workspace_id):
            refuse("unknown_workspace")

        result = tools.focus_workspace(workspace_id)
        outcome = str(result.get("outcome") or "error")
        audit_log.record({
            "action": "workspace.focus",
            "device": audit_device(request),
            "detail": {"outcome": outcome, "workspace_id": workspace_id},
        })
        if outcome == "focused":
            return {"ok": True, "workspace_id": workspace_id}
        if outcome == "unsupported":
            raise HTTPException(status_code=422, detail="workspaces_unsupported")
        raise HTTPException(
            status_code=502,
            detail=str(result.get("detail") or "No se pudo cambiar de espacio."),
        )

    # ── P132-31: mux tab/pane CRUD write routes ──────────────────────────────
    _CRUD_ID_MAX = 128
    _CRUD_LABEL_MAX = 200

    def _has_ctrl(value: str) -> bool:
        return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)

    def _valid_crud_id(raw_id: str) -> bool:
        if not raw_id or not raw_id.strip():
            return False
        if len(raw_id) > _CRUD_ID_MAX:
            return False
        return not _has_ctrl(raw_id)

    def _audit_mux_crud(
        request: Request,
        action: str,
        outcome: str,
        *,
        tab_id: Optional[str] = None,
        pane_id: Optional[str] = None,
        chars: Optional[int] = None,
    ) -> None:
        detail: dict = {"outcome": outcome}
        if tab_id is not None:
            detail["tab_id"] = tab_id
        if chars is not None:
            detail["chars"] = chars
        entry: dict = {
            "action": action,
            "device": audit_device(request),
            "detail": detail,
        }
        if pane_id is not None:
            entry["pane_id"] = pane_id
        audit_log.record(entry)

    async def _parse_rename_label(
        request: Request,
        *,
        allow_null: bool,
    ) -> tuple[bool, Optional[str]]:
        """Parse and validate ``{"label": ...}`` manually (no 422 input echo)."""
        try:
            payload = await request.json()
        except ValueError:
            return False, None
        if not isinstance(payload, dict) or set(payload) != {"label"}:
            return False, None
        raw_label = payload["label"]
        if raw_label is None:
            if allow_null:
                return True, None
            return False, None
        if not isinstance(raw_label, str):
            return False, None
        if len(raw_label) > _CRUD_LABEL_MAX or _has_ctrl(raw_label):
            return False, None
        clean = raw_label.strip()
        if not clean:
            return False, None
        return True, clean

    def _raise_for_crud_outcome(
        outcome: str,
        *,
        action: str,
        clearing: bool = False,
    ) -> None:
        if outcome == "not_found":
            raise HTTPException(status_code=404, detail="not_found")
        if outcome == "unsupported":
            raise HTTPException(
                status_code=501,
                detail="clear_unsupported" if clearing else "unsupported",
            )
        if outcome == "refused":
            if clearing:
                raise HTTPException(status_code=501, detail="clear_unsupported")
            raise HTTPException(status_code=422, detail="refused")
        logger.warning("mux crud %s failed", action)
        raise HTTPException(status_code=502, detail="mux_error")

    @app.post("/tab/{tab_id}/close")
    async def tab_close(request: Request, tab_id: str) -> dict:
        if not _valid_crud_id(tab_id):
            _audit_mux_crud(request, "tab.close", "invalid_id")
            raise HTTPException(status_code=422, detail="invalid_id")
        try:
            result = await asyncio.to_thread(tools.close_tab, tab_id)
        except Exception:  # noqa: BLE001 — honest 502 without exc_info leak
            _audit_mux_crud(request, "tab.close", "error")
            _raise_for_crud_outcome("error", action="tab.close")
        outcome = str(result.get("outcome") or "error")
        _audit_mux_crud(
            request,
            "tab.close",
            outcome,
            tab_id=tab_id if outcome == "ok" else None,
        )
        if outcome != "ok":
            _raise_for_crud_outcome(outcome, action="tab.close")
        return {"ok": True, "tab_id": tab_id}

    @app.post("/tab/{tab_id}/rename")
    async def tab_rename(request: Request, tab_id: str) -> dict:
        if not _valid_crud_id(tab_id):
            _audit_mux_crud(request, "tab.rename", "invalid_id")
            raise HTTPException(status_code=422, detail="invalid_id")
        ok, clean_label = await _parse_rename_label(request, allow_null=False)
        if not ok or clean_label is None:
            _audit_mux_crud(request, "tab.rename", "invalid_body")
            raise HTTPException(status_code=422, detail="invalid_body")
        chars = len(clean_label)
        try:
            result = await asyncio.to_thread(tools.rename_tab, tab_id, clean_label)
        except Exception:  # noqa: BLE001 — honest 502 without exc_info leak
            _audit_mux_crud(request, "tab.rename", "error", chars=chars)
            _raise_for_crud_outcome("error", action="tab.rename")
        outcome = str(result.get("outcome") or "error")
        _audit_mux_crud(
            request,
            "tab.rename",
            outcome,
            tab_id=tab_id if outcome == "ok" else None,
            chars=chars,
        )
        if outcome != "ok":
            _raise_for_crud_outcome(outcome, action="tab.rename")
        return {"ok": True, "tab_id": tab_id, "label": clean_label}

    @app.post("/pane/{pane_id}/close")
    async def pane_close(request: Request, pane_id: str) -> dict:
        if not _valid_crud_id(pane_id):
            _audit_mux_crud(request, "pane.close", "invalid_id")
            raise HTTPException(status_code=422, detail="invalid_id")
        info = await asyncio.to_thread(tools.pane_info, pane_id)
        if info is None:
            _audit_mux_crud(request, "pane.close", "not_found")
            raise HTTPException(status_code=404, detail="not_found")
        try:
            result = await asyncio.to_thread(tools.close_pane, pane_id)
        except Exception:  # noqa: BLE001 — honest 502 without exc_info leak
            _audit_mux_crud(request, "pane.close", "error")
            _raise_for_crud_outcome("error", action="pane.close")
        outcome = str(result.get("outcome") or "error")
        _audit_mux_crud(
            request,
            "pane.close",
            outcome,
            pane_id=pane_id if outcome == "ok" else None,
        )
        if outcome != "ok":
            _raise_for_crud_outcome(outcome, action="pane.close")
        return {"ok": True, "pane_id": pane_id}

    @app.post("/pane/{pane_id}/rename")
    async def pane_rename(request: Request, pane_id: str) -> dict:
        if not _valid_crud_id(pane_id):
            _audit_mux_crud(request, "pane.rename", "invalid_id")
            raise HTTPException(status_code=422, detail="invalid_id")
        ok, clean_label = await _parse_rename_label(request, allow_null=True)
        if not ok:
            _audit_mux_crud(request, "pane.rename", "invalid_body")
            raise HTTPException(status_code=422, detail="invalid_body")
        info = await asyncio.to_thread(tools.pane_info, pane_id)
        if info is None:
            _audit_mux_crud(request, "pane.rename", "not_found")
            raise HTTPException(status_code=404, detail="not_found")
        clearing = clean_label is None
        mux_label = "" if clearing else clean_label
        chars = 0 if clearing else len(clean_label)
        try:
            result = await asyncio.to_thread(tools.rename_pane, pane_id, mux_label)
        except Exception:  # noqa: BLE001 — honest 502 without exc_info leak
            _audit_mux_crud(request, "pane.rename", "error", chars=chars)
            _raise_for_crud_outcome("error", action="pane.rename", clearing=clearing)
        outcome = str(result.get("outcome") or "error")
        _audit_mux_crud(
            request,
            "pane.rename",
            outcome,
            pane_id=pane_id if outcome == "ok" else None,
            chars=chars,
        )
        if outcome != "ok":
            _raise_for_crud_outcome(outcome, action="pane.rename", clearing=clearing)
        return {"ok": True, "pane_id": pane_id, "label": clean_label}

    @app.post("/operator/preset")
    def operator_preset(request: Request, body: OperatorPresetRequest) -> dict:
        """Sends one labelled key preset to one exact pane.

        The keys are resolved SERVER-side from ``keys.toml`` against the
        pane's agent family (scope substitution, same rule as the dock)
        and ride the exact /pane/keys code path — same allowlist, same
        unknown-pane 404, same herdr-failure 502. The client never
        supplies keys. Audited as ``operator.preset``.
        """
        info = tools.pane_info(body.pane_id)
        if info is None:
            raise HTTPException(status_code=404, detail="pane no encontrado")
        family = info.get("agent") or ""
        catalog = operator_config.for_pane(family).key_presets
        preset = next((row for row in catalog if row.id == body.id), None)
        if preset is None:
            audit_log.record({
                "action": "operator.preset",
                "pane_id": body.pane_id,
                "device": audit_device(request),
                "detail": {"outcome": "unknown", "id": body.id},
            })
            raise HTTPException(
                status_code=404,
                detail=f"unknown key preset {body.id!r} for {family or 'this agent'}",
            )
        result = tools.send_keys_to_pane(
            body.pane_id, list(preset.keys), preset=True
        )
        outcome = result["outcome"]
        audit_log.record({
            "action": "operator.preset",
            "pane_id": body.pane_id,
            "device": audit_device(request),
            "detail": {"outcome": outcome, "id": body.id, "keys": list(preset.keys)},
        })
        if outcome == "sent":
            sent_log.record(
                "keys",
                body.pane_id,
                audit_device(request),
                " ".join(preset.keys),
            )
            return {"ok": True, "pane_id": body.pane_id}
        status = 404 if outcome == "unknown_pane" else 502
        raise HTTPException(
            status_code=status,
            detail=result.get("detail") or "No se pudieron enviar las teclas.",
        )

    def _forward_remote_gate(gate_id: str, decision: str, request: Request):
        """A REMOTE crew gate's decision forwarded to its owner through
        the gateway's GateRouter (S7). Returns the route-shaped reply
        when the gate was remote, or None so the caller's LOCAL
        handling continues untouched. The owner's verdict travels back
        verbatim — its 404 for a dead gate is the answer."""
        if crew_gateway is None:
            return None
        try:
            forwarded = crew_gateway.forward_gate(gate_id, decision)
        except CrewUnreachable as exc:
            # T3-fu2: the ONE forward failure mode that returns no
            # answer — the client raises on transport. Same
            # failed-attempt line and metadata-only ops warning as
            # every crew write (crew_call's policy), mapped to the same
            # 503. Returned outcomes (applied, the owner's refusal, the
            # dead-gate 404) keep their single approval.forward line.
            _audit_crew_call_failure(
                exc.peer, "gate_forward", "unreachable", None, None,
                extra={"gate_id": gate_id, "decision": decision},
            )
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if forwarded is None:
            return None
        audit_log.record({
            "action": "approval.forward",
            "device": audit_device(request),
            "detail": {
                "gate_id": gate_id,
                "decision": decision,
                "owner": forwarded.owner,
            },
        })
        if forwarded.status >= 400:
            raise HTTPException(
                status_code=forwarded.status,
                detail=(
                    forwarded.payload.get("detail")
                    if isinstance(forwarded.payload, dict)
                    else "el dueño del gate rechazó la decisión"
                ),
            )
        body = forwarded.payload if isinstance(forwarded.payload, dict) else {}
        body.setdefault("ok", True)
        body.setdefault("decision", decision)
        return body

    @app.post("/approval/{gate_id}/approve")
    def approval_approve(gate_id: str, request: Request) -> dict:
        """Replays the frozen send exactly once and reports the outcome.

        Same response shape as /ask (report answer + TTS audio_url). The
        replay IS the single approve execution; a second approve finds a
        terminal gate and 404s (approve-once, AC6). A REMOTE crew gate
        (S7) forwards the decision to its owner — the owner replays and
        reports; this store never held the gate.
        """
        forwarded = _forward_remote_gate(gate_id, "approve", request)
        if forwarded is not None:
            return forwarded
        live_gate_or_404(gate_id)
        resolved, applied = approval_store.resolve(gate_id, DECISION_APPROVE)
        if not applied:
            raise gate_gone()
        audit_gate_decision("approval.approve", resolved, audit_device(request))
        return replay_and_report(resolved, device=audit_device(request))

    @app.post("/approval/{gate_id}/reject")
    def approval_reject(gate_id: str, request: Request) -> dict:
        """Silent cancellation: no TTS is generated server-side (PRD §5).
        A REMOTE crew gate forwards the cancel to its owner (S7)."""
        forwarded = _forward_remote_gate(gate_id, "reject", request)
        if forwarded is not None:
            return forwarded
        live_gate_or_404(gate_id)
        resolved, applied = approval_store.resolve(gate_id, DECISION_REJECT)
        if not applied:
            raise gate_gone()
        audit_gate_decision("approval.reject", resolved, audit_device(request))
        return {"ok": True, "state": resolved.state}

    @app.post("/approval/{gate_id}/action")
    async def approval_action(
        gate_id: str, request: Request, background: BackgroundTasks
    ) -> dict:
        """ntfy ``http`` action button endpoint (F5 / HT-04).

        The phone POSTs ``approve`` or ``reject`` (bare word, JSON or form
        body). When ``HERDR_BRAIN_APPROVAL_TOKEN`` is set the request must
        carry it (Bearer header or ``?token=``): a bad or missing token is a
        401 BEFORE any gate lookup, so the gate stays untouched and its
        existence is not revealed. The gate resolves immediately; on approve
        the frozen send replays in the background (it can take minutes, far
        past a phone's HTTP timeout) and no TTS is rendered (nobody is
        listening on the phone). Dead gates 404 like the PWA routes.
        """
        # AC8 lives on the HEADERLESS channel: ntfy cannot attach a
        # device bearer, so its route demands the ntfy token instead.
        # The /sdk/v1 route (POST-05) is the opposite shape — a WRITE
        # classified path behind the full doc-01 matrix with NO ntfy
        # exemption, so the paired device bearer IS its credential;
        # demanding the ntfy token there too would deadlock scripted
        # decisions (the bearer would fail this 401, ?token= would fail
        # the middleware). Each channel answers with its own factor.
        if cfg.approval_token and not request.url.path.startswith("/sdk/"):
            presented = bearer_or_query_token(request).encode("utf-8")
            if not hmac.compare_digest(presented, cfg.approval_token.encode("utf-8")):
                raise HTTPException(
                    status_code=401,
                    detail="invalid or missing approval token",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        word = parse_action_decision(
            await request.body(), request.query_params.get("decision")
        )
        if word is None:
            raise HTTPException(
                status_code=422, detail='decision must be "approve" or "reject"'
            )
        # A REMOTE crew gate forwards to its owner BEFORE any local
        # lookup: this store never held it (S7).
        forwarded = _forward_remote_gate(gate_id, word, request)
        if forwarded is not None:
            return forwarded
        live_gate_or_404(gate_id)
        resolved, applied = approval_store.resolve(gate_id, _ACTION_DECISIONS[word])
        if not applied:
            raise gate_gone()
        # ntfy cannot attach a device bearer: its line records the
        # decision without a device field — a channel limitation made
        # explicit on the line itself, never inferred. A caller that
        # DOES present a paired bearer (the POST-05 /sdk/v1 surface)
        # is attributed: the envelope omits the field only when no
        # device identity rode the request (doc 02 T3).
        audit_log.record({
            "action": "approval.action",
            "pane_id": resolved.action.pane_id,
            "device": audit_device(request),
            "detail": {"decision": word, "gate_id": resolved.gate_id},
        })
        if word == "approve":
            background.add_task(run_action_replay, resolved)
        return {"ok": True, "decision": word, "state": resolved.state}

    def run_action_replay(gate: ApprovalGate) -> None:
        """Background half of an ntfy approve: the response already left."""
        try:
            replay_and_report(gate, speak=False)
            outcome = "ok"
        except Exception:  # noqa: BLE001 — no client left to receive an error
            logger.exception("ntfy approve replay failed for gate %s", gate.gate_id)
            outcome = "error"
        # The approve and its execution are decoupled in time, so the
        # retry leaves its own line with its outcome (doc 02 §4).
        audit_gate_decision("approval.replay", gate, None, extra={"outcome": outcome})

    def _spoken_receipt_valid(
        gate: ApprovalGate, speech_request_id: Optional[str]
    ) -> bool:
        """S14: «Adelante» authorizes ONLY the action whose explanation
        this request can prove.

        Proof is the speech job bound to THIS gate at THIS revision,
        COMPLETE — every segment delivered, and for segmented delivery
        every segment CONSUMED (the ack watermark reached the final seq,
        so the client played the whole explanation, not a first
        sentence) — and presented by the client that drained it. A
        presented id that does not match the binding, a revised gate, an
        incomplete job or a partly-consumed stream all fail here; the
        authoritative re-check rides the atomic approve transition in
        the store (``resolve(expect_explanation=...)``), so a PATCH can
        never slip between validation and execution.
        """
        if not speech_request_id:
            return False
        if gate.explained_speech_id != speech_request_id:
            return False
        if gate.explained_revision is None or gate.explained_revision != gate.revision:
            return False
        job = speech_jobs.get(speech_request_id)
        if job is None or job.phase != PHASE_COMPLETE:
            return False
        if job.segments is not None:
            staged = job.segments.snapshot()
            if staged and job.ack_watermark < max(seg["seq"] for seg in staged):
                return False
        return True

    def _pending_gate_turn(
        gate: ApprovalGate,
        body: "TextRequest",
        job: Optional[SpeechJob],
        degraded: Optional[str] = None,
    ) -> dict:
        """S13/B2: a voice decision raced the client's context view into
        /ask while a live gate (opened by ANOTHER client after that view)
        is pending. The turn re-explains the CURRENT action in /ask's
        response shape: the answer is the spoken restate, the approval
        payload re-arms the gate on the client, and — exactly like the
        clarify path — only a render that really happened binds an
        explanation identity, atomically revision-checked. NOTHING
        executes here: the client must still confirm through the normal
        S14 path, presenting THIS restate's receipt (the turn's own
        speech job when it drained the audio). No inherited receipt can
        exist — the previous binding stays void unless this render
        atomically replaces it at the same revision.

        VS1.1 admission parity: a turn that could NOT register a speech
        job (``degraded`` — e.g. the registry is full) keeps the exact
        text-only degraded contract the ordinary path holds: NO render
        (an unregistered, uncancellable audio job is exactly what the
        registry bound exists to prevent), NO new explanation
        authority, and the ``speech: {status: degraded, reason: …}``
        marker the client already knows. The gate stays protected —
        degradation never reopens the supersede path."""
        line = clarify_line(gate)
        audio_url = None if degraded is not None else speak_answer(line)
        cancelled = job is not None and job.cancel_requested
        explain_id: Optional[str] = None
        if audio_url and not cancelled:
            # Whose explanation identity is this? The voice turn's OWN
            # speech job (the client knows the id and may present it
            # after draining the restate), or a fresh clarify id for a
            # text-mode turn. A cancelled turn binds nothing.
            if job is not None:
                explain_id = job.id
            else:
                explain_id = f"clarify-{uuid.uuid4().hex[:16]}"
            try:
                if job is None:
                    speech_jobs.register(explain_id, uuid.uuid4().hex, gate.session_id)
                speech_jobs.mark(explain_id, PHASE_COMPLETE)
                bound = approval_store.bind_explanation(
                    gate.gate_id, explain_id, expected_revision=gate.revision
                )
                if bound is None:
                    explain_id = None  # gate changed under us: no binding
            except (DuplicateActiveJob, RegistryFull, JobAlreadyTerminal, KeyError):
                explain_id = None
        if job is not None:
            # The admitted job never leaks waiting: cancelled stays
            # cancelled; otherwise audio rendered -> complete (its
            # receipt may confirm after a full drain), else failed.
            phase = (
                PHASE_CANCELLED if cancelled
                else PHASE_COMPLETE if audio_url
                else PHASE_FAILED
            )
            _mark_phase_quietly(speech_jobs, job.id, phase)
        response = {
            "answer": line,
            "pane_id": gate.action.pane_id,
            "agent": gate.action.agent,
            "session_id": gate.session_id,
            "audio_url": audio_url,
            "approval": approval_payload(gate, cfg.approval_timeout_s),
        }
        if degraded is not None:
            # Exact ordinary-path degraded marker (VS2.4): text-only,
            # no job id — nothing was registered.
            response["speech"] = {"status": "degraded", "reason": degraded}
        elif job is not None:
            response["speech"] = {"id": job.id, "status": phase}
        return response

    def _clarify_turn(gate: ApprovalGate, line: str) -> dict:
        """The clarify response (S14): restate the CURRENT action and —
        only when the restate actually rendered — bind a FRESH speech
        identity to this revision, so the confirm word spoken after the
        client played the restate proves THIS action. A failed render
        binds nothing: an unspoken restate grants no authority, no
        matter how many times the user confirms (B6)."""
        audio_url = speak_answer(line)
        explain_speech_id = None
        if audio_url:
            explain_speech_id = f"clarify-{uuid.uuid4().hex[:16]}"
            try:
                speech_jobs.register(explain_speech_id, uuid.uuid4().hex, gate.session_id)
                speech_jobs.mark(explain_speech_id, PHASE_COMPLETE)
                bound = approval_store.bind_explanation(
                    gate.gate_id, explain_speech_id, expected_revision=gate.revision
                )
                if bound is None:
                    explain_speech_id = None  # gate changed under us: no binding
            except (DuplicateActiveJob, RegistryFull):
                explain_speech_id = None
        return {
            "decision": "clarify",
            "answer": line,
            "audio_url": audio_url,
            "explain_speech_id": explain_speech_id,
            "approval": None,
        }

    def clarify_line(gate: ApprovalGate) -> str:
        """Spoken clarify (S14): restates the CURRENT frozen action so the
        next «sí» is an informed, explicit confirmation. Product copy;
        keep speakable."""
        if gate.tool == CREATE_SESSION:
            summary = (
                f"crear un panel {gate.action.agent_kind or 'agente'} "
                f"«{gate.action.title or ''}»"
            )
            if gate.action.task:
                summary += f" con la tarea: {_clip_for_speech(gate.action.task)}"
        else:
            summary = (
                f"enviar a {gate.action.agent or 'el agente'}: "
                f"{_clip_for_speech(gate.action.text or '')}"
            )
        return (
            "Antes de confirmar: repito la acción pendiente. "
            f"Se va a {summary}. "
            "Di «sí» para confirmar o «no» para cancelar."
        )

    @app.post("/approval/{gate_id}/resolve")
    def approval_resolve(gate_id: str, request: Request, body: ResolveRequest) -> dict:
        """Voice path: maps a confirming-state STT utterance onto the gate.

        Response: ``{decision, answer, audio_url, approval}`` where decision
        is approve / reject / listen_replace / reprompt / clarify (PRD §5 +
        S14). answer + audio_url carry the report (approve) or the spoken
        re-prompt/clarify; the reject and listen_replace outcomes stay
        silent server-side. An approve word executes only with a valid
        explanation receipt — the speech job bound to this gate at this
        revision, complete and (for segments) fully consumed — checked
        atomically with the approve transition. Anything less gets a
        clarify that RESTATES the exact current action and, when that
        restate really rendered, binds its own speech identity so the
        confirm after hearing it is provable; a failed render binds
        nothing (B6).
        """
        gate = live_gate_or_404(gate_id)
        outcome = resolve_utterance(body.utterance)
        if outcome == OUTCOME_APPROVE:
            if not _spoken_receipt_valid(gate, body.speech_request_id):
                return _clarify_turn(gate, clarify_line(gate))
            # The authoritative check rides the transition itself (B8):
            # the proven (speech id, revision) pair must still be the
            # gate's binding at approve time, under the store's lock — a
            # PATCH landing between validation and here yields applied
            # False and the gate stays proposed.
            resolved, applied = approval_store.resolve(
                gate_id,
                DECISION_APPROVE,
                expect_explanation=(body.speech_request_id, gate.revision),
            )
            if not applied:
                if resolved is not None and resolved.state == PROPOSED:
                    # Raced a revision: the proven action is no longer
                    # this action — restate the CURRENT one.
                    return _clarify_turn(resolved, clarify_line(resolved))
                raise gate_gone()
            # Spoken proof carried the authority: the line states that
            # and WHICH frozen revision it executed (doc 02 §6).
            audit_gate_decision(
                "approval.resolve", resolved, audit_device(request),
                extra={"decision": "approve", "spoken": True},
            )
            turn = replay_and_report(resolved, device=audit_device(request))
            return {
                "decision": "approve",
                "answer": turn["answer"],
                "audio_url": turn["audio_url"],
                "approval": turn["approval"],
            }
        if outcome == OUTCOME_REJECT:
            resolved, applied = approval_store.resolve(gate_id, DECISION_REJECT)
            if not applied:
                raise gate_gone()
            audit_gate_decision(
                "approval.resolve", resolved, audit_device(request),
                extra={"decision": "reject"},
            )
            return {"decision": "reject", "answer": None, "audio_url": None, "approval": None}
        if outcome == OUTCOME_REPLACE_INTENT:
            # The gate stays live and untouched: the replacement text is
            # NOT in this utterance. The client runs ONE dictation round
            # and PATCHes the new text, which restarts the timer (PRD §5).
            return {"decision": "listen_replace", "answer": None, "audio_url": None, "approval": None}
        # Unknown/ambiguous: one spoken reprompt, a second auto-rejects
        # toward the safe direction (PRD §4).
        if gate.reprompt_count >= 1:
            resolved, applied = approval_store.resolve(gate_id, DECISION_REJECT)
            if not applied:
                raise gate_gone()
            audit_gate_decision(
                "approval.resolve", resolved, audit_device(request),
                extra={"decision": "reject"},
            )
            return {"decision": "reject", "answer": None, "audio_url": None, "approval": None}
        approval_store.resolve(gate_id, DECISION_REPROMPT)
        reprompt = locale_reprompt_line(call_context_store.locale())
        return {
            "decision": "reprompt",
            "answer": reprompt,
            "audio_url": speak_answer(reprompt),
            "approval": None,
        }

    @app.patch("/approval/{gate_id}")
    def approval_patch(gate_id: str, request: Request, body: ApprovalPatchRequest) -> dict:
        """Manual edit or voice re-dictation result: swaps the frozen
        editable field (text for send gates, task for create gates; the
        wire body is ``text`` either way) and restarts the timer (the
        store resets created_at)."""
        live_gate_or_404(gate_id)
        updated = approval_store.patch(gate_id, body.text)
        if updated is None:
            raise gate_gone()
        # updated.revision IS the new revision after the bump — the
        # trace says WHICH frozen text the gate now holds.
        audit_gate_decision("approval.patch", updated, audit_device(request))
        return {"ok": True, "approval": approval_payload(updated, cfg.approval_timeout_s)}

    @app.post("/tts")
    def tts(body: TextRequest) -> dict:
        out_path = new_audio_path(cfg)
        try:
            synth(cfg, body.text, out_path)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"tts failed: {exc}") from exc
        return {"audio_url": f"/audio/{out_path.name}"}

    @app.get("/audio/{name}")
    def audio(name: str) -> FileResponse:
        if not _SAFE_FILENAME.match(name) or ".." in name:
            raise HTTPException(status_code=404, detail="not found")
        path = cfg.audio_dir / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(path, media_type="audio/mpeg")

    @app.get("/pane/{pane_id}", include_in_schema=False)
    def pane_deep_link(
        pane_id: str = PathParam(max_length=MAX_SESSION_ID_CHARS),
    ) -> RedirectResponse:
        """Deep-link compatibility (S8, doc 11 fase 3): an external
        button already builds ``${URL}/pane/${pane_id}`` (the tts-plugin
        «Abrir Web»), so the brain answers it with a 302 to the PWA
        shell with that pane PRESELECTED — ``/?pane_id=<id>``, percent-
        encoded, read-classified, no state touched here. Registered
        AFTER the explicit /pane/* routes so nothing is captured."""
        from urllib.parse import quote

        if re.search(r"[\r\n]", pane_id):
            raise HTTPException(status_code=404, detail="not found")
        return RedirectResponse(
            url=f"/?pane_id={quote(pane_id, safe='')}", status_code=302
        )


    # ── the peer-side crew surface (S7) ─────────────────────────────────
    #
    # Built only when this host declared a crew: the same tools, gates
    # and audit the local routes use, served over the pinned /crew/v1/*
    # dispatcher for the lead. The handlers mirror their HTTP routes'
    # outcome mapping (the crew wire carries (status, payload) tuples);
    # a solo brain builds none of this — zero crew bytes anywhere.

    def _crew_reply_outcome(result: dict, pane_id: str) -> tuple:
        outcome = result["outcome"]
        if outcome == "delivered":
            receipt = result.get("receipt")
            body = {"ok": receipt is None or receipt.get("outcome") != "typed_not_submitted",
                    "pane_id": pane_id}
            if receipt is not None:
                body["receipt"] = receipt
            return 200, body
        if outcome == "unsupported_steer":
            # The owner's honest verdict: its pane cannot honor a steer.
            # The lead translates this status into the canonical refusal
            # its operator speaks — an ordinary send never happens.
            return 422, {"detail": "unsupported_steer"}
        if outcome == "blocked":
            return 409, {"detail": "agent_blocked"}
        if outcome == "unknown_pane":
            return 404, {"detail": "pane not found"}
        return 502, {"detail": result.get("detail") or "reply failed"}

    crew_handlers: Optional[dict] = None
    if crew_gateway is not None:
        # The relay inbox (PN-11b S1/S2): strictly validates the relayed
        # event, dedupes on its stable id, masks peer text (C4), then
        # surfaces it on THIS host's own SSE hub and push seam with the
        # authenticated peer name as `host`. It never forwards the event
        # to another host — a relay can never loop (S3).
        event_inbox = CrewEventInbox(
            getattr(watcher.hub, "publish", None) or (lambda announcement: None),
            lambda *, pane_id, label, status, text, question, host: (
                herd_notifier.transition(
                    pane_id, label, status, text=text, question=question,
                    host=host,
                )
            ),
        )

        def _h_event_relay(member, payload):
            status, body = event_inbox.accept(member, payload)
            if status == 200 and isinstance(payload, dict) \
                    and not body.get("duplicate"):
                # The host-local trail of the surfaced event — display
                # facts only, no peer text (it was never persisted here).
                audit_log.record({
                    "action": "crew.event.relay",
                    "pane_id": remote_pane_id(
                        member, str(payload.get("pane_id") or "")
                    ),
                    "detail": {
                        "host": member,
                        "status": str(payload.get("status") or ""),
                        "event_id": str(payload.get("event_id") or "")[:128],
                        "crew": True,
                    },
                })
            return status, body

        def _safe_int(raw, default):
            try:
                return int(raw)
            except (TypeError, ValueError):
                return default

        def _h_herd():
            return tools.herd()

        def _h_load(hours=None):
            try:
                return build_peer_load_payload(app.state.loadmon, hours=hours)
            except ValueError:
                return 400, {"detail": "invalid hours"}

        def _h_view(pane_id):
            return tools.agent_view(pane_id)

        def _h_history(pane_id, **query):
            return tools.history_page(
                pane_id, query.get("cursor"), _safe_int(
                    query.get("limit"), HISTORY_DEFAULT_LIMIT
                )
            )

        def _h_mirror(pane_id, **query):
            payload = tools.pane_mirror(pane_id, query.get("lines"))
            if payload is None:
                return 404, {"detail": "pane not found"}
            return payload

        def _h_reply(pane_id, text, steer=False):
            if not isinstance(text, str) or not text.strip():
                return 400, {"detail": "text is required"}
            if not isinstance(steer, bool):
                return 400, {"detail": "steer must be a boolean"}
            verified = getattr(tools, "verified_reply_to_pane", None)
            if verified is not None:
                result = verified(pane_id, text, steer=steer)
            else:
                # Pre-S12 tool doubles model a surface that cannot vouch
                # for a steer (the local route's own convention):
                # refuse — a steer never degrades into a plain reply.
                if steer:
                    return 422, {"detail": "unsupported_steer"}
                result = tools.reply_to_pane(pane_id, text)
            response = _crew_reply_outcome(result, pane_id)
            # Host-local trail of the write this peer just executed
            # (T3/S3, doc 10's host-local audit). Same line the HTTP
            # route records for a tap, plus `crew` marking the channel;
            # no `device` — the crew link carries no paired device
            # bearer (the _h_approval_action convention). The lead's
            # own trail records the proxied send; duplicates never
            # happen on one machine.
            detail = {
                "outcome": result["outcome"], "text": text, "crew": True,
            }
            if steer:
                detail["steer"] = True
            audit_log.record({
                "action": "pane.reply",
                "pane_id": pane_id,
                "detail": detail,
            })
            return response

        def _h_receipt_followup(pane_id, action, text_hint, line_hint=""):
            """Runs one draft follow-up ON this host (parity wave 2,
            S1): the lead recorded the receipt, but the terminal and the
            draft live here — the same tools the local routes run, the
            same S2 binding (the key is pressed only against the
            receipt's exact recorded line)."""
            if not isinstance(text_hint, str) or not text_hint.strip():
                return 400, {"detail": "text_hint is required"}
            if not isinstance(line_hint, str):
                return 400, {"detail": "line_hint must be a string"}
            if action == "submit":
                result = tools.submit_typed_text(pane_id, text_hint, line_hint)
            else:
                result = tools.discard_typed_text(
                    pane_id, "", text_hint, line_hint
                )
            outcome = result["outcome"]
            audit_log.record({
                "action": f"pane.receipt.{action}",
                "pane_id": pane_id,
                "detail": {"outcome": outcome, "crew": True},
            })
            if outcome == "error":
                return 502, {"detail": (
                    result.get("detail") or f"{action} failed"
                )}
            return 200, {"outcome": outcome, "detail": result.get("detail", "")}

        def _h_receipt_submit(pane_id, text_hint, line_hint=""):
            return _h_receipt_followup(
                pane_id, "submit", text_hint, line_hint
            )

        def _h_receipt_discard(pane_id, text_hint, line_hint=""):
            return _h_receipt_followup(
                pane_id, "discard", text_hint, line_hint
            )

        def _h_keys(pane_id, keys):
            if not isinstance(keys, list) or not keys:
                return 400, {"detail": "keys must be a non-empty array"}
            result = tools.send_keys_to_pane(pane_id, keys)
            outcome = result["outcome"]
            # Refusals and errors record the same way: the explicit
            # failed-attempt policy starts where the tool runs.
            audit_log.record({
                "action": "pane.keys",
                "pane_id": pane_id,
                "detail": {"outcome": outcome, "keys": keys, "crew": True},
            })
            if outcome == "sent":
                return {"ok": True, "pane_id": pane_id}
            return (404 if outcome == "unknown_pane" else 502), {
                "detail": result.get("detail") or "send-keys failed"
            }

        def _h_dialog_answer(pane_id, **payload):
            result = tools.answer_structured_dialog(
                pane_id,
                payload.get("fingerprint"),
                option=payload.get("option"),
                choices=payload.get("choices"),
                text=payload.get("text"),
            )
            outcome = result["outcome"]
            # One line per answer attempt, refusals included (T3/S3):
            # the route-level shape plus the crew channel marker.
            detail = {
                "outcome": outcome,
                "reason": result.get("reason", ""),
                "option": payload.get("option"),
                "choices": payload.get("choices"),
                "fingerprint": payload.get("fingerprint"),
                "crew": True,
            }
            if payload.get("text") is not None:
                detail["text"] = payload.get("text")
            audit_log.record({
                "action": "pane.dialog.answer",
                "pane_id": pane_id,
                "detail": detail,
            })
            if outcome == "answered":
                return {
                    "ok": True, "pane_id": pane_id,
                    "option": payload.get("option"),
                    "choices": payload.get("choices"),
                    "label": result.get("label", ""),
                }
            reason = result.get("reason", "")
            status = 404 if reason == "unknown_pane" else (
                422 if reason == "invalid_target" else (
                    409 if reason in ("changed", "no_progress", "unreachable_option")
                    else 502
                )
            )
            return status, {"detail": reason or "dialog answer failed"}

        def _h_approval_current(pane_id=None, **_query):
            session = None
            if pane_id:
                info = tools.pane_info(pane_id)
                session = (info or {}).get("session_id")
            gate = approval_store.current(session)
            return {
                "approval": (
                    approval_payload(gate, cfg.approval_timeout_s)
                    if gate is not None
                    else None
                )
            }

        def _h_approval_action(gate_id, decision):
            word = decision if decision in ("approve", "reject") else None
            if word is None:
                return 400, {"detail": "decision must be approve or reject"}
            gate = approval_store.get(gate_id)
            if gate is None or gate.state != PROPOSED:
                return 404, {"detail": "gate dead"}
            resolved, applied = approval_store.resolve(
                gate_id,
                DECISION_APPROVE if word == "approve" else DECISION_REJECT,
            )
            if not applied:
                return 404, {"detail": "gate dead"}
            audit_gate_decision(
                "approval.action", resolved, None,
                extra={"decision": word, "crew": True},
            )
            if word == "approve":
                replay_and_report(resolved, speak=False)
            return {"ok": True, "decision": word, "state": resolved.state}

        def _safe_bool(raw):
            if raw is None or raw == "":
                return None
            if isinstance(raw, bool):
                return raw
            lowered = str(raw).strip().lower()
            if lowered in ("true", "1", "yes", "on"):
                return True
            if lowered in ("false", "0", "no", "off"):
                return False
            return None

        def _h_workspace_tree(pane_id=None, path="", depth=None, **_query):
            base = _local_workspace_target(pane_id)
            if not base.get("available"):
                return {**base, "entries": [], "truncated": False}
            parsed_depth = _safe_int(depth, None) if depth not in (None, "") else None
            payload = workspace.list_tree(base["cwd"], subpath=path or "", depth=parsed_depth)
            return {**base, **payload}

        def _h_workspace_file(pane_id=None, path="", **_query):
            base = _local_workspace_target(pane_id)
            if not base.get("available"):
                return {**base, "path": path or "", "content": None}
            payload = workspace.read_file(base["cwd"], path or "")
            return {**base, **payload}

        def _h_workspace_changes(
            pane_id=None,
            ref=None,
            repo=None,
            path=None,
            view=None,
            depth=None,
            nested=None,
            **_query,
        ):
            parsed_depth = _safe_int(depth, None) if depth not in (None, "") else None
            parsed_nested = _safe_bool(nested)
            new_params = any(
                value not in (None, "") for value in (repo, path, view)
            ) or parsed_depth is not None or parsed_nested is not None
            include_repos = new_params and parsed_nested is not False
            base = _local_workspace_target(pane_id)
            if not base.get("available"):
                payload = {
                    **base,
                    "is_git_repo": False,
                    "entries": [],
                    "commits": [],
                    "diff": None,
                    "truncated": False,
                    "ref": None,
                }
                if include_repos:
                    payload["repos"] = []
                return payload
            result = workspace.git_changes(
                base["cwd"],
                ref=ref or None,
                repo=repo or None,
                path=path or None,
                view=view or None,
            )
            if include_repos:
                result["repos"] = workspace.list_repos(
                    base["cwd"],
                    depth=parsed_depth if parsed_depth is not None else workspace.DEFAULT_LIST_DEPTH,
                ).get("repos", [])
            return {**base, **result}

        def _h_workspace_image(pane_id=None, path=None, **_query):
            if not isinstance(path, str) or not path.strip():
                return 422, {"detail": "missing path"}
            base = _local_workspace_target(pane_id)
            if not base.get("available"):
                return 404, {"detail": "unknown-path"}
            result = workspace.read_image(base["cwd"], path)
            if not result.get("ok"):
                status = int(result.get("status", 404))
                if status == 413:
                    return 413, {"detail": "image too large"}
                if status == 415:
                    return 415, {"detail": "unsupported image format"}
                return 404, {"detail": "unknown-path"}
            return 200, {
                "ok": True,
                "media_type": result["media_type"],
                "size": int(result["size"]),
                "data_b64": base64.b64encode(result["data"]).decode("ascii"),
            }

        crew_handlers = {
            "herd": _h_herd,
            "load": _h_load,
            "view": _h_view,
            "history": _h_history,
            "workspace_tree": _h_workspace_tree,
            "workspace_file": _h_workspace_file,
            "workspace_changes": _h_workspace_changes,
            "workspace_image": _h_workspace_image,
            "mirror": _h_mirror,
            "reply": _h_reply,
            "keys": _h_keys,
            "receipt_submit": _h_receipt_submit,
            "receipt_discard": _h_receipt_discard,
            "dialog_answer": _h_dialog_answer,
            "approval_current": _h_approval_current,
            "approval_action": _h_approval_action,
            "event_relay": _h_event_relay,
        }
        if msg_service_ is not None and hasattr(msg_service_, "crew_handlers"):
            crew_handlers.update(msg_service_.crew_handlers())

        from .crew.enrol import JoinTokens
        from .crew.roster import CrewRoster

        def _roster_loader() -> CrewRoster:
            # The service's own discipline: a corrupt roster raises here
            # and every crew request answers the uniform 401 (fail
            # closed), never a silent solo reset.
            return load_crew_roster(cfg.state_dir)

        app.state.crew_app = create_crew_app(
            crew_handlers,
            _roster_loader,
            join_tokens=JoinTokens(cfg.state_dir),
        )
        app.state.crew_handlers = crew_handlers

    app.state.crew = crew_gateway
    app.state.mux_state_cache = mux_state_cache

    # ── the headless SDK surface (POST-05) ──────────────────────────────
    #
    # The SAME handlers the PWA routes use, re-registered under the
    # pinned /sdk/v1/* paths: parity of handler, access matrix and
    # audit holds by construction (see sdk.py). Registered here — after
    # every PWA route exists and BEFORE the static mount — so specific
    # SDK routes win registration order over the skew catch-all and
    # unknown SDK paths never fall through to StaticFiles.
    register_sdk_surface(
        app,
        herd=herd,
        view=view,
        approval_current=approval_current,
        ask=ask,
        approval_action=approval_action,
    )

    # Static PWA assets, mounted last so every API route above wins.
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")

    return app


def uvicorn_launch_kwargs(host: str, settings: Settings) -> dict:
    """The uvicorn.run() kwargs of the production entry point (B3).

    ``proxy_headers=False`` is a security property, not an optimization:
    uvicorn's default ProxyHeadersMiddleware rewrites the ASGI client
    address from client-controlled X-Forwarded-For whenever the peer is
    in the (loopback-default) trusted set — and the /pair claim limiter
    keys its peer fallback on that address (PN-12 S1: an accepted
    Tailscale identity takes its own bucket first), so with proxy-header
    trust on, a forger rotates the limiter's key with every request.
    With it off, ``scope["client"]`` is always the real transport peer.
    Consequence, deliberate: connections from a CO-LOCATED reverse proxy
    all share that proxy's transport-peer budget unless a separately
    trusted scheme is explicitly supported. The Tailscale trusted-user
    header is unaffected — the access gate reads
    ``Tailscale-User-Login`` itself, never uvicorn's proxy machinery.
    Bindings (host/port) are unchanged by this helper.
    """
    return {
        "host": host,
        "port": settings.brain_port,
        "log_config": None,
        "proxy_headers": False,
    }


def main() -> None:  # pragma: no cover - manual entrypoint
    import asyncio
    import logging
    import os

    import uvicorn

    from .config import load_settings

    # Under systemd the journal only sees what Python actually emits:
    # configure the root logger so the contract/startup INFO lines (speech
    # backend ok, etc.) reach it, not just warnings.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # uvicorn's access log echoes request lines WITH query strings, and
    # /events?device_token=… would persist the credential in the journal
    # (S11.2). The filter rewrites any device_token value out of the
    # record; log_config=None keeps uvicorn from installing its own
    # unfiltered access handler — its records propagate to the root
    # handler instead, THROUGH this filter.
    logging.getLogger("uvicorn.access").addFilter(RedactQueryToken())

    # Default loopback; override (e.g. 0.0.0.0 under WSL2 with a Windows-side
    # tailscale serve proxy) via HERDR_BRAIN_HOST.
    host = os.getenv("HERDR_BRAIN_HOST", "127.0.0.1")
    settings = load_settings()

    # Write PID file so daemon liveness checks pass (including under systemd)
    pid_file = Path(settings.state_dir) / "daemon.pid"
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
    except OSError:
        pass

    app = create_app(settings)

    # The crew listener (S7): a SECOND uvicorn server on the crew's own
    # TLS port, started ONLY when the roster declares a crew (lead or
    # peer). Solo — the default — runs exactly one server through the
    # pinned uvicorn.run contract (test_resolve B3) exactly as before.
    from . import crew_runtime

    try:
        roster = crew_runtime.load_roster(settings.state_dir)
    except Exception as exc:  # noqa: BLE001 — corrupt: serve solo, loudly
        logging.getLogger("herdr_brain.server").error(
            "crew roster unreadable — no crew listener: %s", exc
        )
        roster = None
    crew_kwargs = None
    if crew_runtime.listener_should_start(roster):
        crew_kwargs = crew_runtime.listener_kwargs(
            roster,
            settings.state_dir,
            host=os.getenv(
                crew_runtime.ENV_CREW_HOST, crew_runtime.DEFAULT_CREW_HOST
            ),
            port=settings.crew_port,
        )
        if crew_kwargs is not None:
            logging.getLogger("herdr_brain.server").info(
                "crew listener starting on %s:%s (role %s)",
                crew_kwargs["host"], crew_kwargs["port"], roster.role,
            )

    if crew_kwargs is None:
        uvicorn.run(app, **uvicorn_launch_kwargs(host, settings))
        return

    crew_app = getattr(app.state, "crew_app", None)
    if crew_app is None:  # the roster flipped after create_app read it
        uvicorn.run(app, **uvicorn_launch_kwargs(host, settings))
        return

    primary = uvicorn.Config(app, **uvicorn_launch_kwargs(host, settings))
    crew_config = uvicorn.Config(crew_app, **crew_kwargs)

    async def _serve_both() -> None:
        await asyncio.gather(
            uvicorn.Server(primary).serve(),
            uvicorn.Server(crew_config).serve(),
        )

    asyncio.run(_serve_both())


if __name__ == "__main__":  # pragma: no cover
    main()
