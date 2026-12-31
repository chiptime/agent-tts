"""Tests for access gate classification and guards on /call/stream (T1)."""

from __future__ import annotations

import pytest

from herdr_brain import access
from herdr_brain.config import Settings
from tests.conftest import SETTINGS_KWARGS


def gate_settings(**overrides) -> Settings:
    kwargs = {**SETTINGS_KWARGS, "allow_any_host": False}
    kwargs.update(overrides)
    return Settings(**kwargs)


def test_call_stream_is_classified_as_write():
    """PRD-03 /call/stream is a write-level route requiring same-origin and host validation."""
    assert access.classify("GET", "/call/stream") == "write"
    assert access.classify("WEBSOCKET", "/call/stream") == "write"


def test_call_stream_is_device_exempt_at_http_handshake():
    """Device auth token travels in the first WebSocket frame, not the HTTP handshake."""
    assert access.is_device_exempt("GET", "/call/stream") is True
    assert access.is_device_exempt("WEBSOCKET", "/call/stream") is True


def test_call_stream_enforces_host_allowlist():
    cfg = gate_settings()
    # Loopback and *.ts.net are allowed
    assert access.check_access({"host": "localhost"}, "write", cfg) is None
    assert access.check_access({"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"}, "write", cfg) is None

    # Unallowed host fails closed
    assert access.check_access({"host": "evil.example"}, "write", cfg) == access.HOST_NOT_ALLOWED


def test_call_stream_enforces_origin_on_remote_host():
    cfg = gate_settings()
    # Missing origin on remote host
    assert access.check_access({"host": "node.tail1234.ts.net"}, "write", cfg) == access.ORIGIN_REQUIRED
    # Cross origin on remote host
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://evil.example"},
        "write",
        cfg,
    ) == access.CROSS_ORIGIN


def test_call_stream_guard_passes_for_valid_handshake():
    cfg = gate_settings()
    label, refusal = access.guard(
        {"host": "localhost", "origin": "http://localhost"},
        "GET",
        "/call/stream",
        cfg,
        pairing=None,
    )
    assert refusal is None


def test_call_start_and_end_are_classified_as_writes():
    """PC-04 (doc 01 L12): starting or ending a call mutates state — the
    per-call history record and the server-side active-call holder — so
    both routes take the write gate (Origin rule, device gate) exactly
    like the other call-state surface /call/stream already has. The
    context restore only mirrors UI state: still a read."""
    assert access.classify("POST", "/call/start") == "write"
    assert access.classify("POST", "/call/end") == "write"
    assert access.classify("POST", "/call/context") == "read"


def test_call_routes_follow_the_write_matrix():
    """The two call routes are POST-only, never device-exempt, and take
    the write Origin rule from a remote host — like every other write."""
    cfg = gate_settings()
    for method, path in (("POST", "/call/start"), ("POST", "/call/end")):
        assert access.is_device_exempt(method, path) is False
        level = access.classify(method, path)
        # a remote caller with no Origin is not a browser: refused
        assert access.check_access({"host": "node.tail1234.ts.net"}, level, cfg) == (
            access.ORIGIN_REQUIRED
        )
        # the PWA's real shape — same-origin browser POST — passes
        assert access.check_access(
            {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
            level,
            cfg,
        ) is None
    # the routes are POST-only: a GET must not inherit the write
    assert access.classify("GET", "/call/start") == "read"
    assert access.classify("GET", "/call/end") == "read"


def test_call_resume_is_classified_as_write():
    """PC-04b (D8): resuming a past call reopens its record and makes it
    the server-side ACTIVE call — the same mutation class as start/end —
    so it takes the write gate. The context restore and the call reads
    stay reads."""
    assert access.classify("POST", "/calls/call-1/resume") == "write"
    assert access.classify("POST", "/call/context") == "read"
    assert access.classify("GET", "/calls/call-1") == "read"
    assert access.is_device_exempt("POST", "/calls/call-1/resume") is False
    # the write matrix from a remote host, like every other write
    cfg = gate_settings()
    level = access.classify("POST", "/calls/call-1/resume")
    assert access.check_access({"host": "node.tail1234.ts.net"}, level, cfg) == (
        access.ORIGIN_REQUIRED
    )
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        level,
        cfg,
    ) is None


def test_theme_routes_follow_the_write_matrix():
    """POST-04: importing/deleting a theme file mutates the brain's
    config dir — writes behind the device gate and the audit log. The
    catalog reads stay reads and never become device-exempt."""
    assert access.classify("POST", "/themes/import") == "write"
    assert access.classify("DELETE", "/themes/mi-tema") == "write"
    assert access.classify("DELETE", "/themes/alto-contraste-sol") == "write"
    assert access.classify("GET", "/themes") == "read"
    assert access.classify("GET", "/themes/claro") == "read"
    for method, path in (
        ("GET", "/themes"),
        ("GET", "/themes/claro"),
        ("POST", "/themes/import"),
        ("DELETE", "/themes/mi-tema"),
    ):
        assert access.is_device_exempt(method, path) is False
    # the import route is POST-only: a GET must not inherit the write
    assert access.classify("GET", "/themes/import") == "read"


def test_msg_hold_exits_follow_the_write_matrix():
    """P132-02 S5: the operator's hold exits mutate the persisted
    ledger — writes behind the same Origin + device gate as the send
    that created the message. The reads stay reads and none of the
    msg routes ever becomes device-exempt."""
    assert access.classify("POST", "/msg/cancel") == "write"
    assert access.classify("POST", "/msg/drop") == "write"
    assert access.classify("POST", "/msg/send") == "write"
    assert access.classify("POST", "/msg/broadcast") == "write"
    assert access.classify("POST", "/msg/off") == "write"
    # method confusion must not inherit the write
    assert access.classify("GET", "/msg/cancel") == "read"
    assert access.classify("GET", "/msg/drop") == "read"
    assert access.classify("GET", "/msg/broadcast") == "read"
    assert access.classify("GET", "/msg/off") == "read"
    assert access.classify("DELETE", "/msg/drop") == "read"
    assert access.classify("DELETE", "/msg/off") == "read"
    assert access.is_device_exempt("POST", "/msg/broadcast") is False
    assert access.is_device_exempt("POST", "/msg/off") is False
    # path confusion must not inherit it either
    assert access.classify("POST", "/msg/canceled") == "read"
    assert access.classify("POST", "/msg/drop/all") == "read"
    assert access.classify("POST", "/msg/off/all") == "read"
    assert access.classify("POST", "/msg/offset") == "read"
    for method, path in (
        ("POST", "/msg/send"),
        ("POST", "/msg/cancel"),
        ("POST", "/msg/drop"),
        ("POST", "/msg/off"),
        ("GET", "/msg/off"),
        ("GET", "/msg/inbox"),
        ("GET", "/msg/who"),
        ("GET", "/msg/pane"),
    ):
        assert access.is_device_exempt(method, path) is False
    # the Origin rule the routes inherit is the write rule's own
    cfg = gate_settings()
    level = access.classify("POST", "/msg/cancel")
    assert access.check_access({"host": "node.tail1234.ts.net"}, level, cfg) == (
        access.ORIGIN_REQUIRED
    )
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        level,
        cfg,
    ) is None
    level = access.classify("POST", "/msg/drop")
    assert access.check_access({"host": "node.tail1234.ts.net"}, level, cfg) == (
        access.ORIGIN_REQUIRED
    )
    level = access.classify("POST", "/msg/off")
    assert access.check_access({"host": "node.tail1234.ts.net"}, level, cfg) == (
        access.ORIGIN_REQUIRED
    )


def test_sent_entry_delete_follows_the_write_matrix():
    """P132-06: forgetting ONE sent-log entry mutates the log exactly like
    the wipe — write gate, device gate, never device-exempt. The wipe and
    the reads keep their classification."""
    assert access.classify("DELETE", "/sent/entry") == "write"
    assert access.classify("DELETE", "/sent") == "write"
    assert access.classify("GET", "/sent") == "read"
    assert access.classify("DELETE", "/sent/entry/extra") == "read"
    assert access.is_device_exempt("DELETE", "/sent/entry") is False
    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED


def test_load_alerts_put_follows_the_write_matrix():
    """P132-08b: rewriting the operator's alert thresholds persists a
    file — write gate (Origin + device), never device-exempt; only PUT
    on the exact path. GET stays a read, and the neighbouring /load
    reads keep their classification."""
    assert access.classify("PUT", "/load/alerts") == "write"
    assert access.is_device_exempt("PUT", "/load/alerts") is False
    assert access.classify("GET", "/load/alerts") == "read"
    assert access.classify("POST", "/load/alerts") == "read"
    assert access.classify("PUT", "/load/alerts/extra") == "read"
    assert access.classify("PUT", "/load") == "read"
    assert access.classify("GET", "/load") == "read"
    assert access.classify("GET", "/load/history") == "read"
    assert access.classify("GET", "/load/census") == "read"
    assert access.is_device_exempt("GET", "/load/census") is False
    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        "write",
        cfg,
    ) is None


def test_pane_upload_follows_the_write_matrix():
    """P132-14b: a pane attachment persists a file for an agent to read —
    write gate (Origin + device), never device-exempt; only POST on the
    exact path, so look-alikes and reads keep their classification."""
    assert access.classify("POST", "/pane/upload") == "write"
    assert access.classify("GET", "/pane/upload") == "read"
    assert access.classify("POST", "/pane/upload/extra") == "read"
    assert access.classify("POST", "/pane/uploads") == "read"
    assert access.is_device_exempt("POST", "/pane/upload") is False
    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        "write",
        cfg,
    ) is None
    # the neighbours the new rule must not disturb
    assert access.classify("POST", "/pane/reply") == "write"
    assert access.classify("POST", "/pane/keys") == "write"
    assert access.classify("GET", "/pane/receipts") == "read"


@pytest.mark.parametrize(
    "path",
    [
        "/history/w1:p1/subagents",
        "/history/w1:p1/subagent/a1b2c3d4e5f60718",
        # look-alikes that must never earn a shell/static exemption
        "/history/x.js/subagents",
        "/history/w1:p1/subagent/a1b2c3d4e5f60718.js",
        "/history/w1:p1/subagent/..",
    ],
)
def test_subagent_routes_are_device_gated_reads(path):
    """P132-48b S5: the subagent reads are plain reads — never writes,
    never device-exempt — so once pairing is enforced they demand the
    device credential, and without enforcement they stay open."""
    assert access.classify("GET", path) == "read"
    assert access.is_device_exempt("GET", path) is False
    cfg = gate_settings()

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    label, refusal = access.guard({"host": "127.0.0.1"}, "GET", path, cfg, EnforcedStore())
    assert label is None
    assert refusal == "dispositivo no emparejado"


def test_the_plain_history_read_keeps_its_classification():
    assert access.classify("GET", "/history") == "read"
    assert access.is_device_exempt("GET", "/history") is False


def test_pane_pins_follow_the_write_matrix():
    """P132-46b: pinning and unpinning mutate persisted per-session state —
    write gate (Origin + device), never device-exempt. Only POST on
    ``/pane/<id>/pins`` and DELETE on ``/pane/<id>/pins/<pin>``: the list
    read, look-alikes and nested paths keep their classification."""
    assert access.classify("POST", "/pane/w1:p9/pins") == "write"
    assert access.classify("DELETE", "/pane/w1:p9/pins/abc_-123") == "write"
    assert access.classify("GET", "/pane/w1:p9/pins") == "read"
    assert access.classify("GET", "/pane/w1:p9/pins/abc") == "read"
    assert access.classify("POST", "/pane/w1:p9/pins/abc") == "read"
    assert access.classify("DELETE", "/pane/w1:p9/pins") == "read"
    assert access.classify("POST", "/pane/w1:p9/pinsx") == "read"
    assert access.classify("POST", "/pane/w1:p9/pins/abc/extra") == "read"
    assert access.classify("POST", "/pane//pins") == "read"
    for method, path in (
        ("POST", "/pane/w1:p9/pins"),
        ("DELETE", "/pane/w1:p9/pins/abc"),
        ("GET", "/pane/w1:p9/pins"),
    ):
        assert access.is_device_exempt(method, path) is False
    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED
    # the neighbours the new rules must not disturb
    assert access.classify("POST", "/pane/upload") == "write"
    assert access.classify("POST", "/pane/reply") == "write"
    assert access.is_device_exempt("GET", "/pane/w1:p9") is True


def test_crew_status_is_a_device_gated_read_like_herd():
    """P132-09b S4: the crew census is a plain read — never a write, never
    device-exempt — so once pairing is enforced it demands the device
    credential exactly like ``/herd``; look-alikes earn no exemption."""
    for path in ("/crew/status", "/herd"):
        assert access.classify("GET", path) == "read"
        assert access.is_device_exempt("GET", path) is False
    for path in ("/crew/status/", "/crew/status.js", "/crew/statusx", "/crew/v1/herd"):
        assert access.is_device_exempt("GET", path) is False
    assert access.classify("POST", "/crew/status") == "read"  # no write rule: the route 405s
    cfg = gate_settings()

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    herd = access.guard({"host": "127.0.0.1"}, "GET", "/herd", cfg, EnforcedStore())
    census = access.guard({"host": "127.0.0.1"}, "GET", "/crew/status", cfg, EnforcedStore())
    assert census == herd == (None, "dispositivo no emparejado")


def test_operator_claude_commands_is_a_device_gated_read_like_config_and_herd():
    """P132-17b S4: GET /operator/claude-commands is a plain read — never
    a write, never device-exempt, never query-token-allowed — so once
    pairing is enforced it demands the device credential exactly like
    ``/operator/config`` and ``/herd``."""
    for path in ("/operator/claude-commands", "/operator/config", "/herd"):
        assert access.classify("GET", path) == "read"
        assert access.is_device_exempt("GET", path) is False
        assert access.query_token_allowed("GET", path) is False
    for method in ("POST", "PUT", "DELETE"):
        assert access.classify(method, "/operator/claude-commands") == "read"
    cfg = gate_settings()

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    herd = access.guard({"host": "127.0.0.1"}, "GET", "/herd", cfg, EnforcedStore())
    op_cfg = access.guard({"host": "127.0.0.1"}, "GET", "/operator/config", cfg, EnforcedStore())
    cmds = access.guard({"host": "127.0.0.1"}, "GET", "/operator/claude-commands", cfg, EnforcedStore())
    assert cmds == op_cfg == herd == (None, "dispositivo no emparejado")


def test_folder_routes_follow_the_write_and_read_matrix():
    """P132-35b S1/S4: POST /session/folders/star mutates persisted
    favourites — write gate (Origin + device), never device-exempt.
    All folder read routes stay device-gated reads."""
    assert access.classify("POST", "/session/folders/star") == "write"
    assert access.is_device_exempt("POST", "/session/folders/star") is False
    # method and path confusion must not inherit the write rule
    assert access.classify("GET", "/session/folders/star") == "read"
    assert access.classify("DELETE", "/session/folders/star") == "read"
    assert access.classify("POST", "/session/folders/star/extra") == "read"
    assert access.classify("POST", "/session/folders") == "read"

    for path in (
        "/session/roots",
        "/session/folders",
        "/session/folders/complete",
        "/session/folders/browse",
    ):
        assert access.classify("GET", path) == "read"
        assert access.is_device_exempt("GET", path) is False

    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        "write",
        cfg,
    ) is None

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    for method, path in (
        ("GET", "/session/roots"),
        ("GET", "/session/folders"),
        ("GET", "/session/folders/complete"),
        ("GET", "/session/folders/browse"),
        ("POST", "/session/folders/star"),
    ):
        label, refusal = access.guard(
            {"host": "127.0.0.1"}, method, path, cfg, EnforcedStore()
        )
        assert label is None
        assert refusal == access.DEVICE_NOT_PAIRED


def test_worktree_routes_follow_the_write_and_read_matrix():
    """P132-33b S1/S5: POST /session/worktree creates git worktrees and
    optionally launches an agent — write gate (Origin + device), never
    device-exempt. GET /session/worktree/plan stays a device-gated read."""
    assert access.classify("POST", "/session/worktree") == "write"
    assert access.is_device_exempt("POST", "/session/worktree") is False
    # method and path confusion must not inherit the write rule
    assert access.classify("GET", "/session/worktree") == "read"
    assert access.classify("DELETE", "/session/worktree") == "read"
    assert access.classify("POST", "/session/worktree/plan") == "read"
    assert access.classify("POST", "/session/worktree/extra") == "read"

    assert access.classify("GET", "/session/worktree/plan") == "read"
    assert access.is_device_exempt("GET", "/session/worktree/plan") is False

    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        "write",
        cfg,
    ) is None

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    for method, path in (
        ("GET", "/session/worktree/plan"),
        ("POST", "/session/worktree"),
    ):
        label, refusal = access.guard(
            {"host": "127.0.0.1"}, method, path, cfg, EnforcedStore()
        )
        assert label is None
        assert refusal == access.DEVICE_NOT_PAIRED


def test_mux_crud_routes_are_classified_as_write_and_not_exempt():
    """P132-31 S1: all 4 tab/pane CRUD routes are POST-only writes behind
    Origin + device pairing, never device-exempt."""
    cfg = gate_settings()
    for path in (
        "/tab/tab-1/close",
        "/tab/tab-1/rename",
        "/pane/pane-1/close",
        "/pane/pane-1/rename",
        "/pane/tmux:%251/close",
    ):
        assert access.classify("POST", path) == "write"
        assert access.is_device_exempt("POST", path) is False
        assert access.check_access({"host": "node.tail1234.ts.net"}, "write", cfg) == (
            access.ORIGIN_REQUIRED
        )
        assert access.check_access(
            {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
            "write",
            cfg,
        ) is None
        for other_method in ("GET", "PUT", "DELETE"):
            assert access.classify(other_method, path) == "read"
    # Nested look-alikes must not match single-segment rules.
    assert access.classify("POST", "/tab/a/b/close") == "read"
    assert access.classify("POST", "/pane/a/b/rename") == "read"


def test_push_snooze_and_cache_watch_follow_the_write_and_read_matrix():
    """P132-60b S5: POST /push/snooze and POST /push/cache-watch are
    write-classified (Origin + device pairing, never exempt); GET routes
    are device-gated reads (never exempt)."""
    cfg = gate_settings()
    for path in ("/push/snooze", "/push/cache-watch"):
        assert access.classify("POST", path) == "write"
        assert access.is_device_exempt("POST", path) is False
        assert access.classify("GET", path) == "read"
        assert access.is_device_exempt("GET", path) is False
        assert access.classify("DELETE", path) == "read"
        assert access.classify("PUT", path) == "read"
        assert access.classify("POST", f"{path}/extra") == "read"
        assert access.check_access(
            {"host": "node.tail1234.ts.net"}, "write", cfg
        ) == access.ORIGIN_REQUIRED
        assert access.check_access(
            {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
            "write",
            cfg,
        ) is None

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    for method, path in (
        ("GET", "/push/snooze"),
        ("POST", "/push/snooze"),
        ("GET", "/push/cache-watch"),
        ("POST", "/push/cache-watch"),
    ):
        label, refusal = access.guard(
            {"host": "127.0.0.1"}, method, path, cfg, EnforcedStore()
        )
        assert label is None
        assert refusal == access.DEVICE_NOT_PAIRED


def test_push_subscriptions_is_a_device_gated_read_never_exempt():
    """P132-62a S2: GET /push/subscriptions is a device-gated read — never
    device-exempt, never write-classified and never a query-string token
    route — so an unpaired device gets 403 once pairing is enforced."""
    cfg = gate_settings()
    path = "/push/subscriptions"
    assert access.classify("GET", path) == "read"
    assert access.is_device_exempt("GET", path) is False
    assert access.query_token_allowed("GET", path) is False
    # Reads need no Origin (browsers omit it on same-origin GETs).
    assert access.check_access({"host": "node.tail1234.ts.net"}, "read", cfg) is None

    # No other method becomes a write or an exemption through this path.
    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD"):
        assert access.classify(method, path) == "read"
        assert access.is_device_exempt(method, path) is False
        assert access.query_token_allowed(method, path) is False

    # Look-alikes stay reads and never inherit an exemption either.
    for lookalike in (
        "/push/subscriptions/x",
        "/push/subscription",
        "/push/subscriptions.json",
        "/push/subscriptions/",
    ):
        assert access.classify("GET", lookalike) == "read"
        assert access.is_device_exempt("GET", lookalike) is False

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    label, refusal = access.guard(
        {"host": "127.0.0.1"}, "GET", path, cfg, EnforcedStore()
    )
    assert label is None
    assert refusal == access.DEVICE_NOT_PAIRED
    # A query-string bearer changes nothing on this route.
    label, refusal = access.guard(
        {"host": "127.0.0.1"}, "GET", path, cfg, EnforcedStore(), query_token="tok"
    )
    assert refusal == access.DEVICE_NOT_PAIRED
    """P132-26a S5: GET /workspace/image is a device-gated read, never
    device-exempt, and never accepts query-string tokens."""
    cfg = gate_settings()
    assert access.classify("GET", "/workspace/image") == "read"
    assert access.is_device_exempt("GET", "/workspace/image") is False
    assert access.query_token_allowed("GET", "/workspace/image") is False

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    label, refusal = access.guard(
        {"host": "127.0.0.1"}, "GET", "/workspace/image", cfg, EnforcedStore()
    )
    assert label is None
    assert refusal == access.DEVICE_NOT_PAIRED


def test_pair_request_and_approve_follow_access_matrix():
    """P132-57 S9: pair-request routes are device-exempt (open to unpaired
    devices with Host/Origin guards on POST/DELETE), while pair-approve
    GET is a device-gated read and POST is in _WRITE_RULES."""
    cfg = gate_settings()
    assert access.classify("POST", "/pair/request") == "pair"
    assert access.is_device_exempt("POST", "/pair/request") is True
    assert access.classify("DELETE", "/pair/request/abc123") == "pair"
    assert access.is_device_exempt("DELETE", "/pair/request/abc123") is True
    assert access.classify("GET", "/pair/request/abc123") == "read"
    assert access.is_device_exempt("GET", "/pair/request/abc123") is True

    # Remote POST/DELETE without Origin must be refused
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "pair", cfg
    ) == access.ORIGIN_REQUIRED

    # Approve routes are NEVER exempt
    assert access.classify("GET", "/pair/approve/abc123") == "read"
    assert access.is_device_exempt("GET", "/pair/approve/abc123") is False
    assert access.classify("POST", "/pair/approve/abc123") == "write"
    assert access.is_device_exempt("POST", "/pair/approve/abc123") is False
    assert access.classify("POST", "/pair/approve/a/b") == "read"
    assert access.query_token_allowed("GET", "/pair/request/abc123") is False
    assert access.query_token_allowed("GET", "/pair/approve/abc123") is False

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    for method, path in (
        ("GET", "/pair/approve/abc123"),
        ("POST", "/pair/approve/abc123"),
    ):
        headers = {"host": "127.0.0.1"}
        if method == "POST":
            headers["origin"] = "http://127.0.0.1"
        label, refusal = access.guard(headers, method, path, cfg, EnforcedStore())
        assert label is None
        assert refusal == access.DEVICE_NOT_PAIRED


def test_added_launcher_routes_follow_the_write_and_read_matrix():
    """P132-38 S1/S5: POST /session/launchers/added{,/remove,/rename}
    persist launcher rows — write gate (Origin + paired device bearer),
    never device-exempt. GET /session/launchers/added stays a device-gated
    read and never accepts a query-string token."""
    for path in (
        "/session/launchers/added",
        "/session/launchers/added/remove",
        "/session/launchers/added/rename",
    ):
        assert access.classify("POST", path) == "write"
        assert access.is_device_exempt("POST", path) is False
        # method and path confusion must not inherit the write rule
        assert access.classify("GET", path) == "read"
        assert access.classify("DELETE", path) == "read"
        assert access.classify("PUT", path) == "read"
    assert access.classify("POST", "/session/launchers/added/extra") == "read"
    assert access.classify("POST", "/session/launchers/added/remove/extra") == "read"
    assert access.classify("POST", "/session/launchers") == "read"
    assert access.classify("POST", "/session/launchers/addedX") == "read"

    assert access.classify("GET", "/session/launchers/added") == "read"
    assert access.is_device_exempt("GET", "/session/launchers/added") is False
    assert access.query_token_allowed("GET", "/session/launchers/added") is False

    cfg = gate_settings()
    assert access.check_access(
        {"host": "node.tail1234.ts.net"}, "write", cfg
    ) == access.ORIGIN_REQUIRED
    assert access.check_access(
        {"host": "node.tail1234.ts.net", "origin": "https://node.tail1234.ts.net"},
        "write",
        cfg,
    ) is None

    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    for method, path in (
        ("GET", "/session/launchers/added"),
        ("POST", "/session/launchers/added"),
        ("POST", "/session/launchers/added/remove"),
        ("POST", "/session/launchers/added/rename"),
    ):
        label, refusal = access.guard(
            {"host": "127.0.0.1"}, method, path, cfg, EnforcedStore()
        )
        assert label is None
        assert refusal == access.DEVICE_NOT_PAIRED


