"""Unit tests for the herdr CLI wrapper.

Safety: every subprocess invocation is mocked. No test ever talks to a real
Herdr server or writes into a real agent session.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from herdr_brain.config import Settings
from herdr_brain.herdr import (
    AgentInfo,
    HerdrClient,
    HerdrError,
    PaneInfo,
    WorkspaceInfo,
    parse_agent_list,
    parse_pane_list,
    parse_workspace_list,
    pick_active,
    sanitize_prompt_text,
)
from herdr_brain.mux import HerdrMuxAdapter

NDJSON_LINE = json.dumps(
    {
        "id": "cli:agent:list",
        "result": {
            "agents": [
                {
                    "agent": "opencode",
                    "agent_session": {
                        "agent": "opencode",
                        "kind": "id",
                        "source": "herdr:opencode",
                        "value": "ses_aaaa",
                    },
                    "agent_status": "idle",
                    "cwd": "/tmp/a",
                    "focused": False,
                    "pane_id": "w1:p1",
                    "terminal_title_stripped": "First",
                },
                {
                    "agent": "claude",
                    "agent_session": {
                        "agent": "claude",
                        "kind": "id",
                        "source": "herdr:claude",
                        "value": "0f1e2d3c-1111-2222-3333-444455556666",
                    },
                    "agent_status": "working",
                    "cwd": "/tmp/b",
                    "focused": True,
                    "pane_id": "w1:p2",
                    "terminal_title_stripped": "Focused",
                },
            ]
        },
        "type": "agent_list",
    }
)


def make_settings(**overrides) -> Settings:
    base = dict(
        herdr_bin="herdr-fake",
        glm_api_key=None,
        glm_base_url="https://example.invalid/",
        glm_model="glm-5",
        tts_home="/tmp/herdr-brain-test-tts",
        tts_bin="/tmp/herdr-brain-test-tts/bin/herdr-tts",
        tts_voice="elvira",
        tts_rate="+0%",
        tts_timeout_s=10,
        audio_dir="/tmp/audio",
        prompt_timeout_ms=5_000,
        max_tool_rounds=4,
        approval_timeout_s=60,
        screen_lines=40,
        stt_model="small",
        stt_device="auto",
        stt_compute="auto",
        stt_warmup=False,  # tests: never start the warmup thread / touch the model
    )
    base.update(overrides)
    return Settings(**base)


class FakeRunner:
    """Records invocations and returns canned results."""

    def __init__(self, results):
        self.results = list(results)
        self.calls: list = []

    def __call__(self, cmd, **kwargs):
        self.calls.append({"cmd": cmd, **kwargs})
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(cmd, result[0], stdout=result[1], stderr=result[2])


class TestParseAgentList:
    def test_parses_ndjson_line(self):
        agents = parse_agent_list(NDJSON_LINE + "\n")
        assert len(agents) == 2
        assert agents[0] == AgentInfo(
            pane_id="w1:p1",
            agent="opencode",
            status="idle",
            session_kind="id",
            session_value="ses_aaaa",
            cwd="/tmp/a",
            title="First",
            focused=False,
        )
        assert agents[1].focused is True

    def test_tolerates_noise_lines(self):
        agents = parse_agent_list("garbage\n" + NDJSON_LINE + "\nnot json {\n")
        assert len(agents) == 2

    def test_empty_output(self):
        assert parse_agent_list("") == []


class TestPickActive:
    def test_prefers_focused(self):
        agents = parse_agent_list(NDJSON_LINE)
        assert pick_active(agents).pane_id == "w1:p2"

    def test_falls_back_to_working_then_first(self):
        first = AgentInfo("p1", "opencode", "idle", "id", "ses_1", "/c", "A", False)
        second = AgentInfo("p2", "opencode", "working", "id", "ses_2", "/c", "B", False)
        third = AgentInfo("p3", "opencode", "done", "id", "ses_3", "/c", "C", False)
        assert pick_active([first, second, third]).pane_id == "p2"
        assert pick_active([first, third]).pane_id == "p1"

    def test_none_when_empty(self):
        assert pick_active([]) is None


class TestSanitizePromptText:
    def test_strips_newlines(self):
        assert sanitize_prompt_text("line one\nline two\r\nline three\r") == "line one line two line three"

    def test_collapses_whitespace(self):
        assert sanitize_prompt_text("  a   b  ") == "a b"


class TestHerdrClient:
    def test_list_agents_builds_expected_command(self):
        runner = FakeRunner(results=[(0, NDJSON_LINE, "")])
        client = HerdrClient(make_settings(), runner=runner)
        agents = client.list_agents()
        assert [a.pane_id for a in agents] == ["w1:p1", "w1:p2"]
        assert runner.calls[0]["cmd"][:3] == ["herdr-fake", "agent", "list"]

    def test_nonzero_exit_raises(self):
        runner = FakeRunner(results=[(1, "", "boom")])
        client = HerdrClient(make_settings(), runner=runner)
        with pytest.raises(HerdrError, match="boom"):
            client.list_agents()

    def test_missing_binary_raises(self):
        runner = FakeRunner(results=[FileNotFoundError("nope")])
        client = HerdrClient(make_settings(), runner=runner)
        with pytest.raises(HerdrError, match="failed to execute"):
            client.list_agents()

    def test_read_screen_clamps_lines_and_sets_flags(self):
        runner = FakeRunner(results=[(0, "screen text", "")])
        client = HerdrClient(make_settings(), runner=runner)
        text = client.read_screen("w1:p2", n_lines=500)
        assert text == "screen text"
        cmd = runner.calls[0]["cmd"]
        assert cmd == [
            "herdr-fake", "agent", "read", "w1:p2",
            "--source", "visible",
            "--lines", "60",
            "--format", "text",
        ]

    def test_read_screen_can_keep_the_styling(self):
        """``as_ansi`` is how the selection of a dialog survives the read."""
        runner = FakeRunner(results=[(0, "styled", "")])
        client = HerdrClient(make_settings(), runner=runner)

        assert client.read_screen("w1:p2", as_ansi=True) == "styled"

        assert runner.calls[0]["cmd"][-2:] == ["--format", "ansi"]

    def test_send_prompt_sanitizes_and_uses_verified_flags(self):
        runner = FakeRunner(results=[(0, "submitted", "")])
        client = HerdrClient(make_settings(), runner=runner)
        result = client.send_prompt("w1:p2", "run the tests\nplease", timeout_ms=4_000)
        cmd = runner.calls[0]["cmd"]
        assert cmd[:5] == ["herdr-fake", "agent", "prompt", "w1:p2", "run the tests please"]
        assert cmd[5:] == ["--wait", "--until", "done", "--timeout", "4000"]
        assert result == {"ok": True, "status": "done", "output": "submitted"}

    def test_send_prompt_rejects_empty_text(self):
        client = HerdrClient(make_settings(), runner=FakeRunner(results=[]))
        with pytest.raises(HerdrError, match="empty"):
            client.send_prompt("p1", "   \n")

    def test_send_text_types_the_sanitized_line_without_enter(self):
        # The typing half of the free-text recipe: one literal argv, no
        # submit flag and no Enter step — a newline in the text would
        # commit the field early.
        runner = FakeRunner(results=[(0, "", "")])
        client = HerdrClient(make_settings(), runner=runner)
        client.send_text("w1:p2", "usa la\nrama   main")
        assert runner.calls[0]["cmd"] == [
            "herdr-fake", "pane", "send-text", "w1:p2", "usa la rama main",
        ]

    def test_send_prompt_reports_done_on_a_clean_exit(self):
        runner = FakeRunner(results=[(0, "submitted", "")])
        client = HerdrClient(make_settings(), runner=runner)
        result = client.send_prompt("p1", "hello")
        assert result == {"ok": True, "status": "done", "output": "submitted"}

    @pytest.mark.parametrize(
        ("code", "expected_status"),
        [
            ("agent_blocked", "blocked"),
            ("agent_prompt_stalled", "stalled"),
            ("timeout", "timeout"),
        ],
    )
    def test_send_prompt_reads_a_submission_outcome_from_the_error_envelope(
        self, code, expected_status
    ):
        """herdr reports these on STDERR with exit 1 (verified on 0.9.1).

        ``herdr agent prompt --wait`` exits non-zero with an EMPTY stdout
        and ``{"error": {"code": ...}}`` on stderr when the caller timeout
        expires — after the prompt was already written to the pane. Reading
        the exit code as the verdict turns a delivered prompt into a failure
        and invites a resend that duplicates it.
        """
        envelope = json.dumps(
            {"error": {"code": code, "message": "nope"}, "id": "cli:agent:prompt"}
        )
        runner = FakeRunner(results=[(1, "", envelope)])
        client = HerdrClient(make_settings(), runner=runner)
        result = client.send_prompt("p1", "hello")
        assert result["status"] == expected_status
        assert result["ok"] is False

    def test_send_prompt_still_raises_on_an_unrelated_cli_error(self):
        envelope = json.dumps(
            {"error": {"code": "agent_not_found", "message": "gone"}, "id": "cli:agent:prompt"}
        )
        runner = FakeRunner(results=[(1, "", envelope)])
        client = HerdrClient(make_settings(), runner=runner)
        with pytest.raises(HerdrError, match="agent_not_found"):
            client.send_prompt("p1", "hello")

    def test_send_prompt_raises_when_the_error_carries_no_envelope(self):
        """A non-zero exit with unparseable stderr must stay a FAILURE.

        Only a recognized code turns an exit into a submission outcome; a
        crash whose stderr is plain text (or empty) must never be reported
        as a delivered prompt, which would invite the resend this whole
        fix exists to prevent.
        """
        runner = FakeRunner(results=[(1, "", "herdr exploded")])
        client = HerdrClient(make_settings(), runner=runner)
        with pytest.raises(HerdrError, match="herdr exploded"):
            client.send_prompt("p1", "hello")

    def test_send_prompt_defaults_to_done_when_a_clean_exit_has_no_output(self):
        """Exit 0 with empty stdout keeps the legacy default (``done``)."""
        runner = FakeRunner(results=[(0, "", "")])
        client = HerdrClient(make_settings(), runner=runner)
        assert client.send_prompt("p1", "hello") == {"ok": True, "status": "done", "output": ""}


class TestSendKeys:
    """The dialog surface: ``herdr agent send-keys`` (see herdr --skill).

    ``agent prompt`` refuses an agent waiting at a dialogue, so its dialog is
    answered with logical keys. herdr validates every key before writing.
    """

    def test_passes_each_key_as_its_own_argv(self):
        runner = FakeRunner(results=[(0, "", "")])
        client = HerdrClient(make_settings(), runner=runner)

        result = client.send_keys("w1:p2", ["right", "enter"])

        assert runner.calls[0]["cmd"] == [
            "herdr-fake", "agent", "send-keys", "w1:p2", "right", "enter",
        ]
        assert result["ok"] is True

    @pytest.mark.parametrize("keys", [["ctrl+c"], ["y"], ["u"], ["enter", "rm -rf /"], ["ENTER"]])
    def test_refuses_a_key_outside_the_allowlist_without_running_anything(self, keys):
        runner = FakeRunner(results=[])
        client = HerdrClient(make_settings(), runner=runner)

        with pytest.raises(HerdrError, match="unsupported key"):
            client.send_keys("w1:p2", keys)

        assert runner.calls == []

    @pytest.mark.parametrize(
        "key",
        ["shift+tab", "f1", "f5", "f12", "alt+f1", "alt+f12"],
    )
    def test_pn20_grammar_rides_the_preset_door_not_the_dialog_door(self, key):
        """PN-20 S2: names proven accepted by the LIVE dialect (S1 probes,
        2026-12-14, herdr 0.9.1) ride ``send_preset_keys`` — the preset
        door — with the exact production argv. The DIALOG door stays
        closed to them: ``send_keys`` still refuses what it always
        refused, because the mux adapters, recipes and menu_hints derive
        from the dialog set and their translation was never probed."""
        preset_runner = FakeRunner(results=[(0, "", "")])
        preset_client = HerdrClient(make_settings(), runner=preset_runner)
        assert preset_client.send_preset_keys("w1:p2", [key])["ok"] is True
        assert preset_runner.calls[0]["cmd"] == [
            "herdr-fake", "agent", "send-keys", "w1:p2", key,
        ]

        dialog_runner = FakeRunner(results=[])
        dialog_client = HerdrClient(make_settings(), runner=dialog_runner)
        with pytest.raises(HerdrError, match="unsupported key"):
            dialog_client.send_keys("w1:p2", [key])
        assert dialog_runner.calls == []

    @pytest.mark.parametrize("keys", [["S-Tab"], ["shifttab"], ["f13"], ["shift+enter"]])
    def test_pn20_dialect_rejected_or_unprobed_names_stay_out(self, keys):
        """PN-20 S1: the live dialect rejected ``S-Tab`` and ``shifttab``
        verbatim (``invalid_key``); ``f13`` and ``shift+enter`` were never
        probed, so they were never admitted. The preset guard refuses all
        of them BEFORE any CLI run — admission is the dialect's decision,
        not ours."""
        runner = FakeRunner(results=[])
        client = HerdrClient(make_settings(), runner=runner)

        with pytest.raises(HerdrError, match="unsupported key"):
            client.send_preset_keys("w1:p2", keys)

        assert runner.calls == []

    def test_refuses_an_empty_key_sequence(self):
        runner = FakeRunner(results=[])
        client = HerdrClient(make_settings(), runner=runner)

        with pytest.raises(HerdrError, match="empty"):
            client.send_keys("w1:p2", [])

        assert runner.calls == []

    def test_refuses_more_keys_than_the_cap(self):
        runner = FakeRunner(results=[])
        client = HerdrClient(make_settings(), runner=runner)

        with pytest.raises(HerdrError, match="too many keys"):
            client.send_keys("w1:p2", ["enter"] * 50)

        assert runner.calls == []

    def test_reports_a_cli_failure_without_raising(self):
        runner = FakeRunner(results=[(1, "", "agent_not_found")])
        client = HerdrClient(make_settings(), runner=runner)

        result = client.send_keys("w9:p9", ["enter"])

        assert result["ok"] is False
        assert "agent_not_found" in result["error"]


# ── workspaces (parity-f7c S1b: the folder picker lists EVERY space) ──

WORKSPACE_NDJSON = json.dumps(
    {
        "id": "cli:workspace:list",
        "result": {
            "type": "workspace_list",
            "workspaces": [
                # Deliberately unsorted: the CLI's own order must not
                # leak through list_workspaces (sorted by number).
                {
                    "workspace_id": "w11",
                    "label": "minibuch",
                    "number": 3,
                    "pane_count": 2,
                    "tab_count": 2,
                    "focused": False,
                    "agent_status": "idle",
                    "active_tab_id": "w11:t1",
                },
                {
                    "workspace_id": "w1",
                    "label": "main",
                    "number": 1,
                    "pane_count": 4,
                    "tab_count": 4,
                    "focused": True,
                    "agent_status": "working",
                    "active_tab_id": "w1:t2",
                },
                {
                    # A workspace with NO live pane: still listed (L11).
                    "workspace_id": "w9",
                    "label": "scratch",
                    "number": 2,
                    "pane_count": 0,
                    "tab_count": 1,
                    "focused": False,
                    "agent_status": "unknown",
                    "active_tab_id": None,
                },
            ],
        },
    }
)


def tab_created_envelope(tab_id: str = "w2:t1", pane_id: str = "w2:p1") -> str:
    """A success envelope shaped like the pinned tab_created variant."""
    return json.dumps(
        {
            "id": "cli:tab:create",
            "result": {
                "type": "tab_created",
                "tab": {"tab_id": tab_id, "workspace_id": "w2"},
                "root_pane": {"pane_id": pane_id},
            },
        }
    )


class TestParseWorkspaceList:
    def test_parses_ndjson_line(self):
        workspaces = parse_workspace_list(WORKSPACE_NDJSON + "\n")
        assert len(workspaces) == 3
        assert workspaces[1] == WorkspaceInfo(
            workspace_id="w1",
            label="main",
            number=1,
            focused=True,
        )
        # The CLI order is preserved by the parser (like parse_agent_list);
        # the SORT lives in list_workspaces.
        assert [w.workspace_id for w in workspaces] == ["w11", "w1", "w9"]

    def test_tolerates_noise_lines(self):
        workspaces = parse_workspace_list("garbage\n" + WORKSPACE_NDJSON + "\nnot json {\n")
        assert len(workspaces) == 3

    def test_empty_output(self):
        assert parse_workspace_list("") == []


class TestListWorkspaces:
    def test_builds_expected_command_sorted_by_number(self):
        runner = FakeRunner(results=[(0, WORKSPACE_NDJSON, "")])
        client = HerdrClient(make_settings(), runner=runner)
        workspaces = client.list_workspaces()
        assert [w.workspace_id for w in workspaces] == ["w1", "w9", "w11"]
        assert runner.calls[0]["cmd"][:3] == ["herdr-fake", "workspace", "list"]

    def test_nonzero_exit_raises(self):
        runner = FakeRunner(results=[(1, "", "workspace boom")])
        client = HerdrClient(make_settings(), runner=runner)
        with pytest.raises(HerdrError, match="workspace boom"):
            client.list_workspaces()


class TestCreateTabWorkspace:
    def test_workspace_flag_appended_when_given(self):
        runner = FakeRunner(results=[(0, tab_created_envelope(), "")])
        client = HerdrClient(make_settings(), runner=runner)
        created = client.create_tab("Build", cwd="/repo", workspace_id="w2")
        assert created == {"tab_id": "w2:t1", "pane_id": "w2:p1"}
        assert runner.calls[0]["cmd"] == [
            "herdr-fake", "tab", "create", "--label", "Build",
            "--cwd", "/repo", "--workspace", "w2",
        ]

    def test_no_workspace_flag_without_the_argument(self):
        runner = FakeRunner(results=[(0, tab_created_envelope(), "")])
        client = HerdrClient(make_settings(), runner=runner)
        client.create_tab("Build")
        assert runner.calls[0]["cmd"] == [
            "herdr-fake", "tab", "create", "--label", "Build",
        ]


class TestHerdrMuxAdapterWorkspaceSurface:
    """The adapter delegation for the S1b workspace surface.

    Lives here (not in test_mux_contract.py) because the mux-contract
    suite is outside this task's edit surfaces; the signature sync
    adapter↔client stays pinned by its existing
    test_signatures_match_herdr_client_exactly.
    """

    def test_create_tab_passes_the_workspace_through_to_the_cli(self):
        runner = FakeRunner(results=[(0, tab_created_envelope(), "")])
        adapter = HerdrMuxAdapter(HerdrClient(make_settings(), runner=runner))
        created = adapter.create_tab("Build", cwd="/repo", workspace_id="w2")
        assert created == {"tab_id": "w2:t1", "pane_id": "w2:p1"}
        assert runner.calls[0]["cmd"][-2:] == ["--workspace", "w2"]

    def test_without_a_workspace_the_delegation_keeps_the_legacy_shape(self):
        # The pre-S1b call shape: a client double with the two-argument
        # signature must keep working (the RecordingClient discipline).
        runner = FakeRunner(results=[(0, tab_created_envelope(), "")])
        adapter = HerdrMuxAdapter(HerdrClient(make_settings(), runner=runner))
        adapter.create_tab("Build")
        assert runner.calls[0]["cmd"] == [
            "herdr-fake", "tab", "create", "--label", "Build",
        ]

    def test_list_workspaces_delegates(self):
        runner = FakeRunner(results=[(0, WORKSPACE_NDJSON, "")])
        adapter = HerdrMuxAdapter(HerdrClient(make_settings(), runner=runner))
        assert [w.workspace_id for w in adapter.list_workspaces()] == [
            "w1", "w9", "w11",
        ]


# ── panes (parity-f7c T5b: EVERY pane carries a cwd, not just agents) ──

PANE_NDJSON = json.dumps(
    {
        "id": "cli:pane:list",
        "result": {
            "type": "pane_list",
            "panes": [
                {
                    # A plain shell pane — the L11 gap: workspaces whose
                    # panes never started an agent still resolve a cwd.
                    "pane_id": "w9:p1",
                    "cwd": "/tmp/plain",
                    "foreground_cwd": "/tmp/plain",
                    "focused": False,
                    "title": "shell",
                },
                {
                    "pane_id": "w9:p2",
                    "cwd": "/tmp/agent",
                    "foreground_cwd": "/tmp/agent",
                    "focused": True,
                    "title": "claude",
                },
            ],
        },
    }
)


class TestParsePaneList:
    def test_parses_ndjson_line(self):
        panes = parse_pane_list(PANE_NDJSON + "\n")
        assert panes == [
            PaneInfo(pane_id="w9:p1", cwd="/tmp/plain", focused=False),
            PaneInfo(pane_id="w9:p2", cwd="/tmp/agent", focused=True),
        ]

    def test_tolerates_noise_lines(self):
        panes = parse_pane_list("garbage\n" + PANE_NDJSON + "\nnot json {\n")
        assert len(panes) == 2

    def test_empty_output(self):
        assert parse_pane_list("") == []


class TestListPanes:
    def test_builds_expected_command(self):
        runner = FakeRunner(results=[(0, PANE_NDJSON, "")])
        client = HerdrClient(make_settings(), runner=runner)
        panes = client.list_panes()
        assert [p.pane_id for p in panes] == ["w9:p1", "w9:p2"]
        assert runner.calls[0]["cmd"][:3] == ["herdr-fake", "pane", "list"]

    def test_nonzero_exit_raises(self):
        runner = FakeRunner(results=[(1, "", "pane boom")])
        client = HerdrClient(make_settings(), runner=runner)
        with pytest.raises(HerdrError, match="pane boom"):
            client.list_panes()


class TestDialogRecipeKeys:
    """The narrow letter channel (T10/S3): a footer-named lowercase
    letter is a DIALOG recipe key — allowed ONLY on the guarded
    dialog-recipe surface, never on the plain send_keys the raw
    POST /pane/keys route rides."""

    def test_the_recipe_surface_sends_a_footer_letter(self):
        runner = FakeRunner(results=[(0, "", "")])
        client = HerdrClient(make_settings(), runner=runner)

        result = client.send_recipe_keys("w1:p2", ["u"])

        assert runner.calls[0]["cmd"] == [
            "herdr-fake", "agent", "send-keys", "w1:p2", "u",
        ]
        assert result["ok"] is True

    def test_the_recipe_surface_keeps_the_rest_of_the_closed_set(self):
        runner = FakeRunner(results=[(0, "", "")])
        client = HerdrClient(make_settings(), runner=runner)

        assert client.send_recipe_keys("w1:p2", ["enter", "esc"])["ok"] is True

    @pytest.mark.parametrize("keys", [["ENTER"], ["rm -rf /"], ["ctrl+1"], ["1x"]])
    def test_the_recipe_surface_still_refuses_everything_outside_the_dialect(self, keys):
        runner = FakeRunner(results=[])
        client = HerdrClient(make_settings(), runner=runner)

        with pytest.raises(HerdrError, match="unsupported key"):
            client.send_recipe_keys("w1:p2", keys)

        assert runner.calls == []

    def test_the_recipe_surface_refuses_an_empty_sequence_and_the_cap(self):
        runner = FakeRunner(results=[])
        client = HerdrClient(make_settings(), runner=runner)

        with pytest.raises(HerdrError, match="empty"):
            client.send_recipe_keys("w1:p2", [])
        with pytest.raises(HerdrError, match="too many keys"):
            client.send_recipe_keys("w1:p2", ["u"] * 50)
