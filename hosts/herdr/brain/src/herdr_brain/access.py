"""Access gate for the brain's HTTP surface (doc 01 §2-§5, S11).

The brain answers one phone over one tailnet, and every guard here
exists because that perimeter alone is not an identity. Three
independent doors compose by AND on every WRITE route — and, once
pairing is enforced, on READS too (S11), minus the shell/bootstrap
exemptions that must answer before any credential can exist:

1. ``check_access`` — Host allowlist (fail-closed, anti DNS-rebinding),
   Origin same-origin rule (anti CSRF) and the optional Tailscale
   identity check. Applies to EVERY route; reads need no Origin.
2. ``device_auth`` — the optional proxy device header/allowlist
   (``HERDR_BRAIN_DEVICE_HEADER``), for deployments behind a trusted
   reverse proxy. Off by default.
3. Device pairing — enforced exactly when ``paired-devices.json`` is
   non-empty: the request must carry the bearer token of a paired,
   unexpired device (``device_token`` query parameter on the two
   headerless GET transports, see ``query_token_allowed``).

Each refusal carries its own 403 text (doc 01 §5), so the PWA can tell
"this device holds no credential" (offer pairing) from "this host is
not allowed" (an operator problem).

Default Host allowlist (L5 in odd/tasks/parity-f1-security.md):
loopback forms, any ``*.ts.net`` name (MagicDNS names are issued only
inside the tailnet, and the phone's ``https://<node>.ts.net:8443``
access must keep working with no new configuration), the hosts of the
configured allowed origins, and ``HERDR_BRAIN_ALLOWED_HOSTS``.
``HERDR_BRAIN_ALLOW_ANY_HOST=1`` is the warned opt-out.
"""

from __future__ import annotations

import re
from typing import Mapping, Optional, Protocol
from urllib.parse import urlsplit

# Loopback forms with or without a port. ``::1`` appears both bare and
# bracketed depending on the client library.
_LOOPBACK_HOST = re.compile(
    r"^(localhost|127\.0\.0\.1|\[::1\]|::1)(:\d+)?$", re.IGNORECASE
)
# Any MagicDNS name: <machine>.<tailnet>.ts.net, with any port. A bare
# ``ts.net`` or an embedded suffix (evil.ts.net.evil.example) must not
# match, hence the anchored structure.
_TSNET_HOST = re.compile(
    r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*\.ts\.net(:\d+)?$",
    re.IGNORECASE,
)

# Distinct 403 texts per gate (doc 01 §5). The PWA matches
# DEVICE_NOT_PAIRED verbatim to offer the pairing flow.
HOST_NOT_ALLOWED = "host no permitido"
CROSS_ORIGIN = "origin cruzado"
ORIGIN_REQUIRED = "origin requerido"
BAD_ORIGIN = "origin no válido"
IDENTITY_REQUIRED = "identidad requerida"
IDENTITY_NOT_TRUSTED = "identidad no confiable"
DEVICE_NOT_AUTHORISED = "dispositivo no autorizado"
DEVICE_NOT_PAIRED = "dispositivo no emparejado"
# S11: a token that matched a paired device whose deadline has passed.
# Distinct from NOT_PAIRED on purpose: the fix is re-pairing (or the
# operator extending the deadline), and the PWA says which.
DEVICE_EXPIRED = "dispositivo caducado"
# POST-11: a token whose hash sits in a revocation tombstone. Its 403
# carries the PURGE DIRECTIVE (the middleware adds "purge": true and
# the X-Herdr-Purge header): the credential did not merely go missing —
# the operator revoked this device, so the PWA must wipe its local
# caches/storage/push before offering re-pairing. The directive is
# born here, in the auth flow — never from page content, so an
# interposing page cannot forge it.
DEVICE_REVOKED = "dispositivo revocado"
# The refusals whose 403 the middleware upgrades with the purge
# directive. Only the revoked text belongs: "not paired" and "expired"
# keep their bodies byte-identical to S11.
PURGE_REFUSALS = frozenset({DEVICE_REVOKED})


def _strip_port(host: str) -> str:
    """``node.example:8443`` → ``node.example``; bracketed IPv6 keeps its
    brackets so ``[::1]:8441`` → ``[::1]``."""
    if host.startswith("["):
        end = host.find("]")
        if end != -1:
            return host[: end + 1]
        return host
    return host.split(":", 1)[0]


def is_loopback_host(host: str) -> bool:
    return bool(_LOOPBACK_HOST.match(host or ""))


def is_tsnet_host(host: str) -> bool:
    return bool(_TSNET_HOST.match(host or ""))


class AccessConfig(Protocol):
    """The Settings fields this gate reads (structural, for tests)."""

    allowed_hosts: tuple
    allowed_origins: tuple
    allow_any_host: bool
    trusted_user: str
    trusted_user_optional: bool
    device_header: str
    device_allowlist: tuple


def is_host_allowed(host: str, cfg: AccessConfig) -> bool:
    """Whether the request's Host header is one the brain answers to:
    a loopback form, a ``*.ts.net`` name, an explicit
    ``HERDR_BRAIN_ALLOWED_HOSTS`` entry (bare or with any port), or the
    host of a configured allowed origin. Pure, exported for tests."""
    if not host:
        return False
    if is_loopback_host(host):
        return True
    if is_tsnet_host(host):
        return True
    bare = _strip_port(host)
    for entry in cfg.allowed_hosts:
        if host == entry or bare == _strip_port(entry):
            return True
    for origin in cfg.allowed_origins:
        parsed = urlsplit(origin if "//" in origin else f"https://{origin}")
        origin_host = parsed.netloc or parsed.path
        if origin_host and (host == origin_host or bare == _strip_port(origin_host)):
            return True
    return False


def check_access(
    headers: Mapping[str, str], level: str, cfg: AccessConfig
) -> Optional[str]:
    """The Host/Origin/identity gate, or None when the request passes.

    - Host allowlist, ALWAYS ON and BEFORE any Origin logic, so a
      rebinding request (Host==Origin==evil.example) never reaches it.
      ``cfg.allow_any_host`` is the operator's explicit opt-out.
    - Same-origin only: an Origin, when present, must match the Host,
      be loopback (dev-server pages driving a loopback brain), or be
      explicitly allowed. Browsers omit Origin on same-origin GETs (so
      the poll passes) and send it on POSTs.
    - Origin required for writes: a state-changing request (or the
      ``/pair`` bootstrap, which hands out write credentials — T4 B2)
      with no Origin is trusted only from loopback (curl on the host) —
      or under ``allow_any_host``, which has already accepted the host
      hole. Browsers always send Origin on fetch POSTs, so a missing
      Origin on a remote write is a non-browser or Origin-stripped
      request.
    - Tailscale identity: when a trusted user is configured, the
      request must carry a matching ``Tailscale-User-Login``. A missing
      header is rejected too (fail-closed: `tailscale serve` injects no
      Tailscale-User-* for tagged nodes); ``trusted_user_optional`` is
      the escape for host-local development.
    """
    host = headers.get("host", "")

    if not cfg.allow_any_host and not is_host_allowed(host, cfg):
        return HOST_NOT_ALLOWED

    origin = headers.get("origin")
    if origin:
        origin_host = (urlsplit(origin).netloc or "") if "//" in origin else ""
        if not origin_host:
            return BAD_ORIGIN
        allowed = (
            origin_host == host
            or is_loopback_host(origin_host)
            or origin in cfg.allowed_origins
        )
        if not allowed:
            return CROSS_ORIGIN
    elif level in ("write", "pair") and not (
        is_loopback_host(host) or cfg.allow_any_host
    ):
        # A write — or the /pair bootstrap, which mints a write
        # credential — with no Origin from a non-loopback Host isn't a
        # real browser request: refuse (T4 B2).
        return ORIGIN_REQUIRED

    if cfg.trusted_user:
        login = headers.get("tailscale-user-login")
        if login:
            if login != cfg.trusted_user:
                return IDENTITY_NOT_TRUSTED
        elif not cfg.trusted_user_optional:
            # Fail closed: an absent header is not "a loopback caller" —
            # it is any tagged node on the tailnet.
            return IDENTITY_REQUIRED
    return None


def device_auth(headers: Mapping[str, str], cfg: AccessConfig) -> dict:
    """Optional per-device authorisation through a header a trusted
    upstream proxy injects (``HERDR_BRAIN_DEVICE_HEADER``). Matrix:

    - feature off (no header configured) → not enforced, fully
      authorised (today's behaviour);
    - header absent → read-only: configuring the header is the operator
      asserting the proxy sets it on every request, and a request
      without one did not come through that proxy. No loopback
      exemption — a loopback peer says nothing about the caller;
    - header present and allowlisted → authorised, attributed;
    - header present, unlisted (or the ``unknown`` sentinel) →
      read-only.
    """
    if not cfg.device_header:
        return {"enforced": False, "device": None, "authorized": True}
    raw = headers.get(cfg.device_header.lower())
    device = raw.strip() if isinstance(raw, str) and raw.strip() else None
    if not device:
        return {"enforced": True, "device": None, "authorized": False}
    authorized = device != "unknown" and device in tuple(cfg.device_allowlist)
    return {"enforced": True, "device": device, "authorized": authorized}


# ── route classification (doc 01 §4) ─────────────────────────────────────────

# Writes: routes that type into a terminal, mutate the call state, or
# manage credentials. Everything else is read-only at the access level.
_WRITE_RULES = (
    ("POST", re.compile(r"^/pane/reply$")),
    ("POST", re.compile(r"^/pane/keys$")),
    ("POST", re.compile(r"^/pane/dialog/answer$")),
    ("POST", re.compile(r"^/pane/permission/reply$")),
    # parity-f7e S3: answering a held Claude hook permission decides a
    # gated tool call — a write behind the device gate and the audit
    # log, exactly like the pane permission replies it rides with. GET
    # /hook/permissions stays a read (masked previews, device-gated
    # once pairing is enforced, never exempt).
    ("POST", re.compile(r"^/hook/permissions/[^/]+/answer$")),
    # S12 verified sends: the submit/discard follow-ups type keys into a
    # real terminal, and the interrupt stops a live turn — writes, gated
    # and audited like the replies they finish. GET /pane/receipts stays
    # a read (device-gated once pairing is enforced, never exempt).
    ("POST", re.compile(r"^/pane/stop$")),
    ("POST", re.compile(r"^/pane/receipt/[^/]+/(submit|discard)$")),
    # P132-14b: a pane attachment writes a file into the brain's state
    # dir for an agent to read — a persisted write behind the same
    # Origin + device gate and audit line as the replies it accompanies.
    ("POST", re.compile(r"^/pane/upload$")),
    # P132-46b: pinning and unpinning a message mutates the persisted
    # per-session pins file — writes behind the same Origin + device
    # gate and audit line as the other pane writes. GET
    # /pane/<id>/pins stays a read (masked text, device-gated once
    # pairing is enforced, never exempt). One path segment for the pane
    # and one for the pin: nested look-alikes keep reading as reads.
    ("POST", re.compile(r"^/pane/[^/]+/pins$")),
    ("DELETE", re.compile(r"^/pane/[^/]+/pins/[^/]+$")),
    # P132-31: mux tab/pane CRUD write routes — destructive close and
    # rename mutations behind Origin + device pairing and audited as
    # tab.close / tab.rename / pane.close / pane.rename. Single segment
    # id only: nested look-alikes keep reading as reads.
    ("POST", re.compile(r"^/tab/[^/]+/(close|rename)$")),
    ("POST", re.compile(r"^/pane/[^/]+/(close|rename)$")),
    ("POST", re.compile(r"^/approval/[^/]+/(approve|reject|resolve)$")),
    ("PATCH", re.compile(r"^/approval/[^/]+$")),
    ("POST", re.compile(r"^/devices/revoke$")),
    # P132-57: approving a 1-of-3 pair request enrols a new device —
    # Origin + paired device bearer enforced. GET /pair/approve/{id}
    # stays a device-gated read (never exempt).
    ("POST", re.compile(r"^/pair/approve/[^/]+$")),
    # S5 web push: subscribing/unsubscribing changes which phones the
    # brain may wake, a transport test IS a delivery, and snooze /
    # cache-watch mutate persisted push state — all behind Origin +
    # device pairing and the audit log. GET /push/subscriptions (P132-62a)
    # is NOT here: it only reads, so it stays a device-gated read like
    # the snooze/cache-watch GETs (never exempt; unpaired → 403).
    ("POST", re.compile(r"^/push/(subscribe|unsubscribe|test|snooze|cache-watch)$")),
    # S13 operator messages: the send types into a real pane (through
    # the walky delivery gate). The inbox read stays a read.
    ("POST", re.compile(r"^/msg/send$")),
    # P132-02: the operator's hold exits. Cancel withdraws the
    # operator's own in-flight message; drop releases any held message
    # for a pane into the agent's inbox, never typed. Both mutate the
    # persisted ledger — writes behind the same Origin + device gate
    # and the audit log as the send that created the message. The msg
    # reads stay reads and are never device-exempt.
    ("POST", re.compile(r"^/msg/(cancel|drop)$")),
    # P132-04: operator broadcast fans out operator_send to every
    # active pane (or one validated host) — a write behind the same
    # Origin + device gate and audit trail as /msg/send.
    ("POST", re.compile(r"^/msg/broadcast$")),
    # P132-68: per-pane walky silencing persists off.json (0600) — a
    # write behind the same Origin + device gate and audit trail.
    ("POST", re.compile(r"^/msg/off$")),
    # S3 operator surfaces: a launch executes an allowlisted row in a
    # fresh shell tab, a preset types keys into a live pane — both are
    # writes behind the device gate and the audit log, exactly like the
    # manual reply/keys routes they ride. GET /operator/config stays a
    # read (labels, never secrets — the operator authored them).
    ("POST", re.compile(r"^/operator/(launch|preset)$")),
    # parity-f7c S1: a PWA session launch runs the same create_session
    # the voice gate replays — it types a task into a real terminal, so
    # it is a write behind the device gate and the audit log. GET
    # /session/roots stays a read (labels and paths the operator
    # authored themselves).
    ("POST", re.compile(r"^/session/new$")),
    # parity-f7c S3: resuming a past conversation types a verified
    # resume argv into a real terminal tab — the same write treatment.
    ("POST", re.compile(r"^/session/resume$")),
    # P132-35b: starring or unstarring a folder mutates the persisted
    # folder-favourites.json (0600) — write behind the Origin + device
    # gate and audited as session.folders.star. The folder reads
    # (/session/roots, /session/folders, /complete, /browse) stay reads
    # and are never device-exempt.
    ("POST", re.compile(r"^/session/folders/star$")),
    # P132-33b: creating a git worktree (and optionally launching an
    # agent inside it) mutates disk and git state — write behind the
    # Origin + device gate and audited as session.worktree. GET
    # /session/worktree/plan stays a read and is never device-exempt.
    ("POST", re.compile(r"^/session/worktree$")),
    # P132-38: adding, removing or renaming an added launcher mutates the
    # persisted launchers-added.json (0600) — a row the operator can then
    # launch through /operator/launch — so it is a write behind the same
    # Origin + paired device bearer and the audit log. Exact paths only:
    # GET /session/launchers/added stays a device-gated read (never
    # exempt) and nested look-alikes keep reading as reads.
    ("POST", re.compile(r"^/session/launchers/added(/remove|/rename)?$")),
    # parity-f7f S4: focusing a herdr workspace changes the operator's
    # REAL active workspace — a write behind the device gate and the
    # audit log, exactly like the launches whose workspace targeting it
    # complements. GET /session/roots (which publishes the spaces and
    # the mux summary) stays a read.
    ("POST", re.compile(r"^/workspace/focus$")),
    ("POST", re.compile(r"^/ask$")),
    # POST-05 /sdk/v1: the headless SDK surface re-registers the SAME
    # handlers under versioned paths. These entries keep the write
    # classification (Origin rules, device gate) identical on the SDK
    # paths — pinned to v1 on purpose: a new version opts IN, it cannot
    # inherit the hole. The ntfy device exemption stays anchored to
    # ^/approval/... (see _DEVICE_EXEMPT_RULES): a scripted decision
    # carries the full device credential, never a bypass.
    ("POST", re.compile(r"^/sdk/v1/ask$")),
    ("POST", re.compile(r"^/sdk/v1/approval/[^/]+/action$")),
    ("POST", re.compile(r"^/transcribe$")),
    ("POST", re.compile(r"^/reset$")),
    # P132-08b: rewriting the operator's alert thresholds replaces
    # load-alerts.toml — a persisted write behind the same Origin +
    # device gate and audit line as the other config mutations. GET
    # /load/alerts stays a read (device-gated once pairing is enforced).
    ("PUT", re.compile(r"^/load/alerts$")),
    # POST-04 themes: importing or deleting a theme file under the
    # brain's config dir mutates operator state — writes behind the
    # device gate and the audit log. GET /themes* stays a read (catalog
    # plus documents the operator authored themselves).
    ("POST", re.compile(r"^/themes/import$")),
    ("DELETE", re.compile(r"^/themes/[^/]+$")),
    # POST-14: wiping the sent-line log (GET /sent stays a read,
    # device-gated once pairing is enforced like every other read).
    ("DELETE", re.compile(r"^/sent$")),
    # P132-06: forgetting ONE sent-log entry by its stable id — the same
    # mutation class as the wipe, so the same write + device gates.
    ("DELETE", re.compile(r"^/sent/entry$")),
    # PC-04 (doc 01 L12): starting or ending a call mutates state — the
    # per-call history record (start_call/finalize) and the server-side
    # active-call holder — so both routes take the write gate (write
    # Origin rule, device gate) like every other call-state surface.
    # POST /call/context stays a read: it only restores UI context (L4).
    # The persisted call record is the trace the call leaves; audit.log
    # lines stay handler-side, like for every other write.
    ("POST", re.compile(r"^/call/start$")),
    ("POST", re.compile(r"^/call/end$")),
    # PC-04b (D8): resuming a past call reopens its record and makes it
    # the server-side ACTIVE call — the same mutation class as start/end,
    # so it rides the same write gate and the audit trail. The call
    # reads (GET /calls, GET /calls/{id}, POST /call/context) stay reads.
    ("POST", re.compile(r"^/calls/[^/]+/resume$")),
    ("GET", re.compile(r"^/call/stream$")),
    ("WEBSOCKET", re.compile(r"^/call/stream$")),
)


def classify(method: str, path: str) -> str:
    """``"write"`` for device-gated routes, ``"pair"`` for the pairing
    bootstrap (write-level Host/Origin rules, deliberately no device
    gates), ``"read"`` for everything else — including ``POST
    /call/context`` (only restores UI context, L4), ``POST /tts`` (the
    PWA's local echo), ``POST /approval/{id}/action`` (keeps
    HERDR_BRAIN_APPROVAL_TOKEN because ntfy cannot attach a bearer) and
    the speech transport (job-token authenticated, unchanged)."""
    if method == "POST" and path in ("/pair", "/pair/request"):
        return "pair"
    if method == "DELETE" and re.match(r"^/pair/request/[^/]+$", path):
        return "pair"
    if path == "/call/stream":
        return "write"
    for route_method, pattern in _WRITE_RULES:
        if method == route_method and pattern.match(path):
            return "write"
    return "read"


# ── the S11 read gate ─────────────────────────────────────────────────────────
#
# Once pairing is enforced, READS carry the device requirement too —
# except the surfaces that must answer before any credential can exist
# or that hold credentials of their own. The PWA shell is one of them:
# it has to LOAD before it can offer the pairing flow. StaticFiles
# serves any file in static/, so assets are exempted by shape (name +
# asset suffix at the root), not by an exact list that would silently
# gate the next file someone drops in. The tts-plugin's notification
# «Abrir Web» deep link (PN-34) is another: a notification tap is a
# top-level navigation that cannot carry the device bearer, and the
# route it hits is a pure redirect to this shell — the same 302
# whether or not the pane exists — so exempting it reveals nothing the
# shell itself would not answer.
_DEVICE_EXEMPT_RULES = (
    ("GET", re.compile(r"^/health$")),
    ("GET", re.compile(r"^/(index\.html)?$")),
    ("GET", re.compile(
        r"^/[A-Za-z0-9][A-Za-z0-9._-]*"
        r"\.(js|css|svg|png|ico|webp|jpe?g|gif|woff2?|ttf|webmanifest|map)$"
    )),
    # The i18n dictionaries sit one directory down (static/i18n/<locale>.js)
    # and are loaded by <script> tags, which cannot send a bearer. Exactly
    # that one shape: no nesting, no other directory, no other suffix.
    ("GET", re.compile(r"^/i18n/[A-Za-z0-9][A-Za-z0-9_-]*\.js\Z")),
    # PN-34: the deep link GET /pane/<pane_id> (a 302 to /?pane_id=<id>),
    # with the id's own validation from the route (server.py
    # pane_deep_link): one path segment (a path parameter cannot hold
    # '/'), 1..MAX_SESSION_ID_CHARS characters, no CR/LF (what the
    # handler refuses), GET only. The lookahead carves out the three
    # fixed single-segment reads the router registers BEFORE the deep
    # link (/pane/receipts, /pane/models, /pane/permission): its
    # wildcard only ever sees what those routes leave behind, so they
    # stay gated reads — a pane id matching one of their names never
    # reaches the redirect handler either. \Z, not $: no trailing
    # newline slips through.
    ("GET", re.compile(
        r"^/pane/(?!receipts\Z|models\Z|permission\Z)[^/\r\n]{1,128}\Z"
    )),
    ("POST", re.compile(r"^/approval/[^/]+/action$")),  # ntfy: its own token
    (None, re.compile(r"^/speech/[^/]+/(next|cancel)$")),  # job-token bound
    ("POST", re.compile(r"^/pair$")),  # the bootstrap itself (defence in depth)
    ("POST", re.compile(r"^/pair/request$")),  # P132-57: unpaired device asks to join
    ("GET", re.compile(r"^/pair/request/[^/]+$")),  # gated by x-brain-pair-poll header
    ("DELETE", re.compile(r"^/pair/request/[^/]+$")),  # gated by Origin + x-brain-pair-poll
    (None, re.compile(r"^/call/stream$")),  # first-message device-token auth (PRD-03 / D9)
)


def is_device_exempt(method: str, path: str) -> bool:
    """Whether this route NEVER demands the device credential, however
    enforcement stands. ``method=None`` rules match any method."""
    for rule_method, pattern in _DEVICE_EXEMPT_RULES:
        if rule_method is not None and method != rule_method:
            continue
        if pattern.match(path):
            return True
    return False


# EventSource and <audio src> cannot send headers: exactly these two
# GET transports may carry the device token as a ``device_token`` query
# parameter instead (S11.2) — never any other route, never a write.
_QUERY_TOKEN_ROUTES = (
    ("GET", re.compile(r"^/events$")),
    ("GET", re.compile(r"^/audio/[^/]+$")),
)


def query_token_allowed(method: str, path: str) -> bool:
    """Whether this request may present the device credential in the
    query string. Confined by an allowlist, not denied by a list of
    writes: a new route opts IN, it cannot inherit the hole."""
    for route_method, pattern in _QUERY_TOKEN_ROUTES:
        if method == route_method and pattern.match(path):
            return True
    return False


class PairingGate(Protocol):
    """The pairing dependency, structurally: the questions the request
    path asks."""

    def enforced(self) -> bool: ...

    def resolve_status(self, token: Optional[str]) -> tuple: ...

    def peek(self, token: Optional[str]) -> Optional[dict]: ...


def guard(
    headers: Mapping[str, str],
    method: str,
    path: str,
    cfg: AccessConfig,
    pairing: Optional[PairingGate],
    query_token: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """The combined gate used by the middleware. Returns
    ``(device_label, refusal_text)`` — exactly one of the two is set.

    On success the device label (None when no paired bearer was
    presented) is exposed to handlers as ``request.state.device`` for
    the audit log (T3).

    ``query_token`` is the ``device_token`` query parameter the caller
    extracted; the guard accepts it as a credential only on the two
    headerless GET transports (see ``query_token_allowed``) and a
    header bearer always wins when both are present.

    Under enforcement (S11) every route demands the device credential
    except the exemptions of ``is_device_exempt`` — the write routes of
    doc 01 §4 AND the reads: an unpaired client's 403 is the signal
    that opens the PWA's pairing flow."""
    level = classify(method, path)

    refusal = check_access(headers, level, cfg)
    if refusal is not None:
        return None, refusal

    if level == "write" and pairing is not None:
        header_gate = device_auth(headers, cfg)
        if not header_gate["authorized"]:
            return None, DEVICE_NOT_AUTHORISED

    status, device = "invalid", None
    if pairing is not None:
        from .pairing import bearer_token

        token = bearer_token(headers.get)
        if not token and query_token and query_token_allowed(method, path):
            token = query_token
        if token:
            if level == "pair":
                # B4: the bootstrap is device-exempt, so the bearer is
                # resolved only for the audit line's attribution — and
                # READ-ONLY (``peek``): a refused (429) pair request
                # must leave the registry byte-identical, with no
                # lastSeenAt stamp on a valid credential.
                device = pairing.peek(token)
            else:
                status, device = pairing.resolve_status(token)

    needs_device = (
        pairing is not None
        and pairing.enforced()
        and not is_device_exempt(method, path)
        and (level in ("write", "read"))
    )
    if needs_device and status == "expired":
        # The device IS known — its credential simply ran out. Saying
        # "not paired" here would hide the one thing the operator set
        # up on purpose (S11.3).
        return None, DEVICE_EXPIRED
    if needs_device and status == "revoked":
        # POST-11: the credential was REVOKED — its hash survives in a
        # tombstone. Distinct from "expired" on purpose: there is
        # nothing to re-pair INTO yet without purging first, and the
        # 403 must tell the PWA to wipe its local state (the middleware
        # reads PURGE_REFUSALS to add the directive).
        return None, DEVICE_REVOKED
    if needs_device and device is None:
        # Distinct from DEVICE_NOT_AUTHORISED on purpose: "not
        # authorised" is the operator's proxy allowlist, "not paired"
        # is this device's own missing credential — fixed in completely
        # different places.
        return None, DEVICE_NOT_PAIRED

    label = device["label"] if device else None
    return label, None
