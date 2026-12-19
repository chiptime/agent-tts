"""The mux port contract: refusal shape, capability declarations, herdr composition.

The herdr adapter is the specification: every method delegates verbatim to
the HerdrClient it wraps, so observed behavior (results, exceptions,
arguments) is byte-identical and today's callers keep working unchanged.
"""

from __future__ import annotations

import dataclasses
import inspect

import pytest

from herdr_brain.herdr import AgentInfo, HerdrClient, HerdrError
from herdr_brain.mux import (
    CAPABILITY_NAMES,
    REFUSAL_REASONS,
    Capabilities,
    CompositeMux,
    HerdrMuxAdapter,
    MuxAdapter,
    MuxRefusal,
    TmuxAdapter,
    ZellijAdapter,
)

AGENT = AgentInfo(
    pane_id="w1:p9",
    agent="opencode",
    status="working",
    session_kind="id",
    session_value="ses_test0000session",
    cwd="/repo",
    title="OpenCode",
    focused=True,
)

# Unique sentinel objects: delegation must return the very same value the
# client produced, not an equal-looking copy.
SCREEN_RESULT = "screen body"
KEYS_RESULT = {"ok": True, "error": ""}
PROMPT_RESULT = {"ok": True, "status": "done", "output": "did it"}
TAB_RESULT = {"tab_id": "w2:t1", "pane_id": "w2:p1"}
START_RESULT = "w2:p1"
SPLIT_RESULT = {"pane_id": "w2:p2"}


class RecordingClient:
    """HerdrClient double that records every call's bound arguments."""

    def __init__(self, fail_with: BaseException | None = None):
        self.calls: list = []
        self.fail_with = fail_with

    def _record(self, name, args):
        self.calls.append((name, args))
        if self.fail_with is not None:
            raise self.fail_with

    def list_agents(self):
        self._record("list_agents", ())
        return [AGENT]

    def active_agent(self):
        self._record("active_agent", ())
        return AGENT

    def read_screen(
        self, pane_id, n_lines=None, source="visible", as_ansi=False
    ):
        self._record("read_screen", (pane_id, n_lines, source, as_ansi))
        return SCREEN_RESULT

    def send_keys(self, pane_id, keys):
        self._record("send_keys", (pane_id, tuple(keys)))
        return KEYS_RESULT

    def pane_run(self, pane_id, command):
        self._record("pane_run", (pane_id, command))
        return None

    def send_prompt(self, pane_id, text, timeout_ms=None):
        self._record("send_prompt", (pane_id, text, timeout_ms))
        return PROMPT_RESULT

    def send_text(self, pane_id, text):
        self._record("send_text", (pane_id, text))
        return None

    def create_tab(self, label, cwd=None):
        self._record("create_tab", (label, cwd))
        return TAB_RESULT

    def start_agent(self, name, kind, pane_id, timeout_ms=None):
        self._record("start_agent", (name, kind, pane_id, timeout_ms))
        return START_RESULT

    def agent_wait(self, pane_id, until="idle", timeout_ms=15_000):
        self._record("agent_wait", (pane_id, until, timeout_ms))
        return None

    def rename_tab(self, tab_id, label):
        self._record("rename_tab", (tab_id, label))
        return None

    def close_tab(self, tab_id):
        self._record("close_tab", (tab_id,))
        return None

    def rename_pane(self, pane_id, label):
        self._record("rename_pane", (pane_id, label))
        return None

    def close_pane(self, pane_id):
        self._record("close_pane", (pane_id,))
        return None

    def split_pane(self, pane_id, direction):
        self._record("split_pane", (pane_id, direction))
        return SPLIT_RESULT


# (name, adapter call, recorded bound arguments, expected result)
DELEGATION_CASES = [
    ("list_agents", lambda a: a.list_agents(), ("list_agents", ()), [AGENT]),
    ("active_agent", lambda a: a.active_agent(), ("active_agent", ()), AGENT),
    (
        "read_screen defaults",
        lambda a: a.read_screen("w1:p9"),
        ("read_screen", ("w1:p9", None, "visible", False)),
        SCREEN_RESULT,
    ),
    (
        "read_screen explicit",
        lambda a: a.read_screen("w1:p9", 30, "recent", True),
        ("read_screen", ("w1:p9", 30, "recent", True)),
        SCREEN_RESULT,
    ),
    (
        "send_keys",
        lambda a: a.send_keys("w1:p9", ["enter"]),
        ("send_keys", ("w1:p9", ("enter",))),
        KEYS_RESULT,
    ),
    (
        "pane_run",
        lambda a: a.pane_run("w1:p9", "oa '/my repo'"),
        ("pane_run", ("w1:p9", "oa '/my repo'")),
        None,
    ),
    (
        "send_prompt explicit timeout",
        lambda a: a.send_prompt("w1:p9", "hi", 1000),
        ("send_prompt", ("w1:p9", "hi", 1000)),
        PROMPT_RESULT,
    ),
    (
        "send_prompt default timeout",
        lambda a: a.send_prompt("w1:p9", "hi"),
        ("send_prompt", ("w1:p9", "hi", None)),
        PROMPT_RESULT,
    ),
    (
        "send_text",
        lambda a: a.send_text("w1:p9", "usa la rama main"),
        ("send_text", ("w1:p9", "usa la rama main")),
        None,
    ),
    (
        "create_tab with cwd",
        lambda a: a.create_tab("Build", "/repo"),
        ("create_tab", ("Build", "/repo")),
        TAB_RESULT,
    ),
    (
        "create_tab default cwd",
        lambda a: a.create_tab("Build"),
        ("create_tab", ("Build", None)),
        TAB_RESULT,
    ),
    (
        "start_agent default timeout",
        lambda a: a.start_agent("build", "opencode", "w2:p1"),
        ("start_agent", ("build", "opencode", "w2:p1", None)),
        START_RESULT,
    ),
    (
        "agent_wait defaults",
        lambda a: a.agent_wait("w2:p1"),
        ("agent_wait", ("w2:p1", "idle", 15_000)),
        None,
    ),
    (
        "agent_wait explicit",
        lambda a: a.agent_wait("w2:p1", until="done", timeout_ms=5000),
        ("agent_wait", ("w2:p1", "done", 5000)),
        None,
    ),
    (
        "rename_tab",
        lambda a: a.rename_tab("w1:t1", "build"),
        ("rename_tab", ("w1:t1", "build")),
        None,
    ),
    (
        "close_tab",
        lambda a: a.close_tab("w1:t1"),
        ("close_tab", ("w1:t1",)),
        None,
    ),
    (
        "rename_pane",
        lambda a: a.rename_pane("w1:p1", "ops"),
        ("rename_pane", ("w1:p1", "ops")),
        None,
    ),
    (
        "close_pane",
        lambda a: a.close_pane("w1:p1"),
        ("close_pane", ("w1:p1",)),
        None,
    ),
    (
        "split_pane",
        lambda a: a.split_pane("w1:p1", "right"),
        ("split_pane", ("w1:p1", "right")),
        SPLIT_RESULT,
    ),
]


@pytest.mark.parametrize(
    "name,call,recorded,expected", DELEGATION_CASES, ids=[c[0] for c in DELEGATION_CASES]
)
def test_herdr_adapter_delegates_verbatim(name, call, recorded, expected):
    client = RecordingClient()
    adapter = HerdrMuxAdapter(client)
    result = call(adapter)
    assert result == expected
    assert client.calls == [recorded]


@pytest.mark.parametrize(
    "call",
    [
        lambda a: a.read_screen("w1:p9"),
        lambda a: a.send_prompt("w1:p9", "hi"),
        lambda a: a.agent_wait("w2:p1"),
        lambda a: a.list_agents(),
    ],
    ids=["read_screen", "send_prompt", "agent_wait", "list_agents"],
)
def test_herdr_adapter_propagates_the_same_exception_instance(call):
    boom = HerdrError("cli exploded")
    adapter = HerdrMuxAdapter(RecordingClient(fail_with=boom))
    with pytest.raises(HerdrError) as excinfo:
        call(adapter)
    assert excinfo.value is boom


API_METHODS = [
    "list_agents",
    "active_agent",
    "read_screen",
    "send_keys",
    "pane_run",
    "send_prompt",
    "send_text",
    "create_tab",
    "start_agent",
    "agent_wait",
    "rename_tab",
    "close_tab",
    "rename_pane",
    "close_pane",
    "split_pane",
]


@pytest.mark.parametrize("method", API_METHODS)
def test_signatures_match_herdr_client_exactly(method):
    # Drop-in proof: the adapter's signature IS the client's signature.
    assert inspect.signature(getattr(HerdrMuxAdapter, method)) == inspect.signature(
        getattr(HerdrClient, method)
    )


def _no_spawn_runner():
    """A runner that fails the test if ANY multiplexer CLI is spawned."""

    def run(cmd, **kwargs):
        raise AssertionError(
            f"an unsupported send_text must refuse before any CLI call: {cmd}"
        )

    return run


class TestSendTextSurface:
    """Literal typing WITHOUT Enter is herdr's pinned dialog surface.

    The free-text and search-first picker recipes ride it. parity wave 2
    S5 (operator choice «Admitir») opened it on tmux over the exact
    private-buffer path; the lead extended it to zellij (fleet
    parity-w2) over ``write-chars`` without the Enter ride. Both type
    and never submit.
    """

    def test_tmux_types_over_the_exact_path_without_enter(self):
        calls: list = []

        def run(cmd, **kwargs):
            calls.append(list(cmd))
            import subprocess

            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        # The recorded 3.8 behavior (PN-04 S1): the version guard's cache
        # is pre-seeded so the port contract pins the SAME argv sequence.
        TmuxAdapter(bin_path="tmux-test", runner=run, known_version="3.8").send_text(
            "w1:p9", "hi;"
        )
        load, paste, delete = calls
        buffer_name = load[3]
        # The exact bytes ride stdin (checked by the adapter unit suite);
        # here the port contract: the payload never rides argv, and the
        # paste invocation carries NO submit tail.
        assert load == ["tmux-test", "load-buffer", "-b", buffer_name, "-"]
        assert paste == [
            "tmux-test", "paste-buffer", "-d", "-S", "-b", buffer_name,
            "-t", "w1:p9",
        ]
        assert delete == ["tmux-test", "delete-buffer", "-b", buffer_name]
        assert not any("hi;" in " ".join(c) for c in calls)

    def test_zellij_types_one_literal_element_without_enter(self):
        calls: list = []

        def run(cmd, **kwargs):
            calls.append(list(cmd))
            import subprocess

            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        ZellijAdapter(bin_path="zellij-test", runner=run).send_text("w1:p9", "hi;")
        # ONE call: the exact bytes as ONE argv element, NO submit ride.
        assert calls == [
            ["zellij-test", "action", "write-chars", "--pane-id", "w1:p9", "hi;"]
        ]


def _tmux() -> TmuxAdapter:
    return TmuxAdapter(bin_path="tmux-test")


def _zellij() -> ZellijAdapter:
    return ZellijAdapter(bin_path="zellij-test")


@pytest.mark.parametrize(
    "factory", [lambda: HerdrMuxAdapter(RecordingClient()), _tmux, _zellij],
    ids=["herdr", "tmux", "zellij"],
)
def test_every_adapter_satisfies_the_port_protocol(factory):
    assert isinstance(factory(), MuxAdapter)


def test_composite_satisfies_the_port_protocol():
    # The composite (HERDR_BRAIN_MUX list) routes over real adapters;
    # with a herdr child it must satisfy the port like every one of
    # them, so consumers keep taking whatever create_mux returns.
    child = HerdrMuxAdapter(RecordingClient())
    assert isinstance(CompositeMux({"herdr": child}), MuxAdapter)


def test_bare_herdr_client_is_not_a_mux_adapter(settings):
    # No capabilities(): the concrete client alone does not speak the port.
    assert not isinstance(HerdrClient(settings), MuxAdapter)


class TestRefusal:
    def test_reason_vocabulary_is_closed(self):
        assert REFUSAL_REASONS == frozenset(
            {"unsupported", "gone", "refused", "unreachable"}
        )

    def test_refusal_is_a_herdr_error_so_callers_keep_degrading(self):
        # Today's callers degrade through `except HerdrError`; the refusal
        # must flow through that same net untouched.
        try:
            raise MuxRefusal("unsupported", "agent_start", "tmux cannot start agents")
        except HerdrError as exc:
            assert isinstance(exc, MuxRefusal)
            assert "unsupported" in str(exc)
            assert "agent_start" in str(exc)
            assert "tmux cannot start agents" in str(exc)

    @pytest.mark.parametrize("reason", ["maybe", "", "Unsupported", "gone "])
    def test_unknown_reason_is_rejected(self, reason):
        with pytest.raises(ValueError, match="unknown refusal reason"):
            MuxRefusal(reason, "keys")

    def test_fields_expose_reason_capability_detail(self):
        refusal = MuxRefusal("gone", "pane_grid", "pane %9 vanished")
        assert refusal.reason == "gone"
        assert refusal.capability == "pane_grid"
        assert refusal.detail == "pane %9 vanished"


class TestCapabilities:
    def test_claiming_without_probe_evidence_is_rejected(self):
        with pytest.raises(ValueError, match="probe evidence"):
            Capabilities(
                supported=frozenset({"keys"}), evidence={}, facts={}
            )

    def test_unknown_capability_name_is_rejected(self):
        with pytest.raises(ValueError, match="unknown capability"):
            Capabilities(
                supported=frozenset({"telepathy"}),
                evidence={"telepathy": "guessed"},
                facts={},
            )

    def test_supports_and_fact_helpers(self):
        caps = Capabilities(
            supported=frozenset({"keys"}),
            evidence={"keys": "pinned by fixture"},
            facts={"spaces": "many"},
        )
        assert caps.supports("keys") is True
        assert caps.supports("tabs") is False
        assert caps.fact("spaces") == "many"
        assert caps.fact("topology_latency") == ""  # absent facts default to ""

    def test_capabilities_are_immutable(self):
        caps = Capabilities(
            supported=frozenset({"keys"}), evidence={"keys": "x"}, facts={}
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            caps.supported = frozenset({"tabs"})  # type: ignore[misc]


class TestHerdrCapabilityMatrix:
    def test_herdr_declares_the_full_matrix_with_evidence(self):
        caps = HerdrMuxAdapter(RecordingClient()).capabilities()
        assert caps.supported == frozenset(CAPABILITY_NAMES)
        assert caps.fact("topology_latency") == "push"
        assert caps.fact("spaces") == "many"
        for name in CAPABILITY_NAMES:
            assert caps.evidence[name], f"cell {name} claims support without evidence"
