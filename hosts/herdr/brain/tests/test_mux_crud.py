"""Mux CRUD port: rename/close tab·pane and split — recorded-mock matrix (P132-30).

Every declared capability cell cites first-hand, READ-ONLY CLI probes
recorded in this file (2026-12-19, this host): ``herdr tab/pane --help``,
``herdr tab rename -h``, ``herdr api schema --json`` (the precedented RPC
shape channel), ``herdr --skill`` (read-only doc), ``tmux list-commands``
and ``zellij action --help``. No test here ever spawns a real multiplexer
command: the client rides a recorded runner and the adapters canned
runners — 0 live mux probes, exactly like the existing mux suites.

Contracts under test (S1–S5 of P132-30):
- S1 evidence discipline: a new cell without recorded evidence cannot be
  declared (``Capabilities`` refuses to build).
- S2 honest refusal: an adapter lacking a verb refuses ``MuxRefusal`` and
  never approximates.
- S3 composite routing: prefix-routed, refusals name the child.
- S4 zellij never declares ``split_pane``; herdr stays CLI argv-only.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from herdr_brain.herdr import HerdrClient, HerdrError
from herdr_brain.mux import (
    CAPABILITY_NAMES,
    Capabilities,
    CompositeMux,
    HerdrMuxAdapter,
    MuxRefusal,
    TmuxAdapter,
    ZellijAdapter,
)

# ---------------------------------------------------------------------------
# Recorded probe evidence (read-only, this host, 2026-12-19)
# ---------------------------------------------------------------------------

#: ``herdr tab --help`` command list (the CRUD verbs among them).
HERDR_TAB_VERBS = """
  list    List tabs
  create  Create a tab
  get     Show a tab
  focus   Focus a tab
  rename  Rename a tab
  close   Close a tab
"""

#: ``herdr pane --help`` command list (the CRUD verbs among them).
HERDR_PANE_VERBS = """
  rename                Rename a pane
  split                 Split a pane
  close                 Close a pane
"""

#: ``herdr tab rename -h`` — the ONE verb whose exact argv the CLI prints.
HERDR_TAB_RENAME_USAGE = "Usage: herdr tab rename <TAB_ID> <LABEL>..."

#: ``herdr api schema --json`` request param shapes (recorded 2026-12-19).
HERDR_RPC_SHAPES = {
    "tab.rename": {"tab_id": "required", "label": "required"},
    "tab.close": {"tab_id": "required"},
    "pane.rename": {"pane_id": "required", "label": "nullable"},
    "pane.close": {"pane_id": "required"},
    "pane.split": {"direction": "required: right|down", "focus": "default false"},
}

#: ``herdr --skill`` documented split invocation (read-only doc evidence):
#: direction right|down, --no-focus, result under .result.pane.
HERDR_SKILL_SPLIT = (
    "herdr pane split --current --direction right --cwd \"$PWD\" --no-focus"
)

#: ``tmux list-commands`` filtered to the CRUD verbs (this host).
TMUX_LIST_COMMANDS = [
    "rename-window (renamew) [-t target-window] new-name",
    "kill-window (killw) [-a] [-f filter] [-t target-window]",
    "select-pane (selectp) [-DdeLlMmRUZ] [-T title] [-t target-pane]",
    "kill-pane (killp) [-a] [-f filter] [-t target-pane]",
    "split-window (splitw) [-bdefhIklPvWZ] ... [-t target-pane] ...",
]

#: ``zellij action --help`` usage lines (this host).
ZELLIJ_ACTION_USAGES = {
    "rename-tab-by-id": "Usage: zellij action rename-tab-by-id <ID> <NAME>",
    "close-tab-by-id": "Usage: zellij action close-tab-by-id <ID>",
    "rename-pane": "Usage: zellij action rename-pane [OPTIONS] <NAME>  (-p, --pane-id)",
}

NEW_CELLS = ("rename_tab", "close_tab", "rename_pane", "close_pane", "split_pane")


# ---------------------------------------------------------------------------
# S1 — capability cells and the evidence invariant
# ---------------------------------------------------------------------------


class TestCapabilityCells:
    def test_the_five_crud_cells_exist_in_the_vocabulary(self):
        for cell in NEW_CELLS:
            assert cell in CAPABILITY_NAMES

    @pytest.mark.parametrize("cell", NEW_CELLS)
    def test_declaring_a_new_cell_without_evidence_is_refused(self, cell):
        with pytest.raises(ValueError, match="probe evidence"):
            Capabilities(supported=frozenset({cell}), evidence={}, facts={})

    def test_herdr_declares_every_crud_cell_with_probe_evidence(self):
        evidence = HerdrMuxAdapter(_ClientDouble()).capabilities().evidence
        expected_verb = {
            "rename_tab": "tab rename",
            "close_tab": "tab close",
            "rename_pane": "pane rename",
            "close_pane": "pane close",
            "split_pane": "pane split",
        }
        for cell, verb in expected_verb.items():
            assert cell in evidence
            assert verb in evidence[cell], (
                f"cell {cell} must name the recorded CLI verb {verb!r}"
            )

    def test_herdr_split_evidence_names_the_no_focus_and_rpc_channels(self):
        evidence = HerdrMuxAdapter(_ClientDouble()).capabilities().evidence
        assert "--no-focus" in evidence["split_pane"]
        assert "api schema" in evidence["split_pane"]

    def test_tmux_crud_evidence_names_the_tmux_verbs(self):
        evidence = TmuxAdapter(bin_path="tmux-test").capabilities().evidence
        expected_verb = {
            "rename_tab": "rename-window",
            "close_tab": "kill-window",
            "rename_pane": "select-pane",
            "close_pane": "kill-pane",
            "split_pane": "split-window",
        }
        for cell, verb in expected_verb.items():
            assert verb in evidence[cell]

    def test_zellij_declares_three_crud_cells_and_never_split(self):
        caps = ZellijAdapter(bin_path="zellij-test").capabilities()
        assert caps.supports("rename_tab")
        assert caps.supports("close_tab")
        assert caps.supports("rename_pane")
        # S4: split is honestly NOT declared, and neither is close_pane
        # (outside the brief's named zellij verbs).
        assert not caps.supports("split_pane")
        assert not caps.supports("close_pane")
        evidence = caps.evidence
        assert "rename-tab-by-id" in evidence["rename_tab"]
        assert "close-tab-by-id" in evidence["close_tab"]
        assert "rename-pane" in evidence["rename_pane"]

    def test_recorded_probe_constants_match_the_pinned_shapes(self):
        # The evidence strings above point at THIS file's recorded probes;
        # keep the pins honest: the exact argv shapes they claim.
        assert HERDR_TAB_RENAME_USAGE == "Usage: herdr tab rename <TAB_ID> <LABEL>..."
        assert "rename" in HERDR_TAB_VERBS and "close" in HERDR_TAB_VERBS
        assert "split" in HERDR_PANE_VERBS
        assert "tab_id" in HERDR_RPC_SHAPES["tab.rename"]
        assert "direction" in HERDR_RPC_SHAPES["pane.split"]
        assert "--no-focus" in HERDR_SKILL_SPLIT
        assert any(line.startswith("rename-window") for line in TMUX_LIST_COMMANDS)
        assert ZELLIJ_ACTION_USAGES["close-tab-by-id"].startswith(
            "Usage: zellij action close-tab-by-id"
        )


# ---------------------------------------------------------------------------
# S2/S4 — HerdrClient CRUD wrappers: argv-only, guarded, no raw socket
# ---------------------------------------------------------------------------


class RecordedRunner:
    """Records every invocation; answers from a canned result list."""

    def __init__(self, results):
        self.results = list(results)
        self.calls: list = []

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        code, stdout, stderr = result
        return subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr=stderr)


def _no_spawn_runner():
    def run(cmd, **kwargs):
        raise AssertionError(f"a guard must refuse before any CLI call: {cmd}")

    return run


def _split_envelope(pane_id: str = "w1:p2") -> str:
    """Success envelope shaped like the documented ``pane split`` result
    (``herdr --skill``: the new pane rides ``.result.pane``)."""
    return json.dumps(
        {
            "id": "cli:pane:split",
            "result": {
                "type": "pane_created",
                "pane": {"pane_id": pane_id, "agent_status": "unknown"},
            },
        }
    )


class TestHerdrClientCrud:
    def _client(self, runner) -> HerdrClient:
        settings = _settings_with_bin("herdr-fake")
        return HerdrClient(settings, runner=runner)

    def test_rename_tab_rides_the_verified_positional_argv(self):
        runner = RecordedRunner([(0, "", "")])
        self._client(runner).rename_tab("w1:t1", "build")
        assert runner.calls == [["herdr-fake", "tab", "rename", "w1:t1", "build"]]

    def test_close_tab_rides_the_target_positional_argv(self):
        runner = RecordedRunner([(0, "", "")])
        self._client(runner).close_tab("w1:t1")
        assert runner.calls == [["herdr-fake", "tab", "close", "w1:t1"]]

    def test_rename_pane_rides_the_target_positional_argv(self):
        runner = RecordedRunner([(0, "", "")])
        self._client(runner).rename_pane("w1:p1", "ops")
        assert runner.calls == [["herdr-fake", "pane", "rename", "w1:p1", "ops"]]

    def test_close_pane_rides_the_target_positional_argv(self):
        runner = RecordedRunner([(0, "", "")])
        self._client(runner).close_pane("w1:p1")
        assert runner.calls == [["herdr-fake", "pane", "close", "w1:p1"]]

    def test_split_pane_targets_the_pane_without_stealing_focus(self):
        runner = RecordedRunner([(0, _split_envelope("w1:p2"), "")])
        result = self._client(runner).split_pane("w1:p1", "right")
        assert runner.calls == [
            [
                "herdr-fake", "pane", "split",
                "--pane", "w1:p1", "--direction", "right", "--no-focus",
            ]
        ]
        assert result == {"pane_id": "w1:p2"}

    def test_split_pane_down_rides_the_schema_direction(self):
        runner = RecordedRunner([(0, _split_envelope(), "")])
        result = self._client(runner).split_pane("w1:p1", "down")
        assert "--direction" in runner.calls[0]
        assert "down" in runner.calls[0]
        assert result == {"pane_id": "w1:p2"}

    def test_split_pane_rejects_an_unknown_direction_before_any_spawn(self):
        with pytest.raises(HerdrError, match="direction"):
            HerdrClient(
                _settings_with_bin("herdr-fake"), runner=_no_spawn_runner()
            ).split_pane("w1:p1", "left")

    def test_split_pane_unparseable_envelope_raises(self):
        runner = RecordedRunner([(0, "not json at all", "")])
        with pytest.raises(HerdrError, match="unparseable"):
            self._client(runner).split_pane("w1:p1", "right")

    @pytest.mark.parametrize(
        "call",
        [
            lambda c: c.rename_tab("", "x"),
            lambda c: c.rename_tab("w1:t1", "  "),
            lambda c: c.close_tab(""),
            lambda c: c.rename_pane("", "x"),
            lambda c: c.rename_pane("w1:p1", ""),
            lambda c: c.close_pane(""),
        ],
        ids=[
            "rename_tab empty id",
            "rename_tab blank label",
            "close_tab empty id",
            "rename_pane empty id",
            "rename_pane empty label",
            "close_pane empty id",
        ],
    )
    def test_empty_guards_refuse_before_any_spawn(self, call):
        with pytest.raises(HerdrError):
            call(HerdrClient(_settings_with_bin("herdr-fake"), runner=_no_spawn_runner()))

    def test_cli_failure_raises_herdr_error(self):
        runner = RecordedRunner([(1, "", "boom: no such tab")])
        with pytest.raises(HerdrError, match="boom"):
            self._client(runner).close_tab("w1:t1")


class _ClientDouble:
    """Minimal client double: the herdr adapter delegates verbatim."""

    def __init__(self, split_result=None):
        self.calls: list = []
        self.split_result = split_result

    def _record(self, name, args):
        self.calls.append((name, args))
        return None

    def rename_tab(self, tab_id, label):
        return self._record("rename_tab", (tab_id, label))

    def close_tab(self, tab_id):
        return self._record("close_tab", (tab_id,))

    def rename_pane(self, pane_id, label):
        return self._record("rename_pane", (pane_id, label))

    def close_pane(self, pane_id):
        return self._record("close_pane", (pane_id,))

    def split_pane(self, pane_id, direction):
        self._record("split_pane", (pane_id, direction))
        return self.split_result


class TestHerdrAdapterCrudDelegation:
    SENTINEL = {"pane_id": "w1:p2"}

    def test_delegates_verbatim_and_returns_the_client_value(self):
        client = _ClientDouble(split_result=self.SENTINEL)
        adapter = HerdrMuxAdapter(client)
        assert adapter.rename_tab("w1:t1", "b") is None
        assert adapter.close_tab("w1:t1") is None
        assert adapter.rename_pane("w1:p1", "o") is None
        assert adapter.close_pane("w1:p1") is None
        assert adapter.split_pane("w1:p1", "right") is self.SENTINEL
        assert client.calls == [
            ("rename_tab", ("w1:t1", "b")),
            ("close_tab", ("w1:t1",)),
            ("rename_pane", ("w1:p1", "o")),
            ("close_pane", ("w1:p1",)),
            ("split_pane", ("w1:p1", "right")),
        ]


# ---------------------------------------------------------------------------
# S2 — tmux adapter: argv-only CRUD behind the version guard
# ---------------------------------------------------------------------------


def _tmux(results, version="3.8") -> TmuxAdapter:
    return TmuxAdapter(bin_path="tmux-test", runner=RecordedRunner(results), known_version=version)


def _tmux_noversion() -> TmuxAdapter:
    return TmuxAdapter(bin_path="tmux-test", runner=_no_spawn_runner(), known_version="3.6")


class TestTmuxCrud:
    def test_rename_tab_rides_rename_window(self):
        adapter = _tmux([(0, "", "")])
        adapter.rename_tab("@9", "build")
        assert adapter._run.calls == [["tmux-test", "rename-window", "-t", "@9", "build"]]

    def test_close_tab_rides_kill_window(self):
        adapter = _tmux([(0, "", "")])
        adapter.close_tab("@9")
        assert adapter._run.calls == [["tmux-test", "kill-window", "-t", "@9"]]

    def test_rename_pane_rides_select_pane_title(self):
        adapter = _tmux([(0, "", "")])
        adapter.rename_pane("%3", "ops")
        assert adapter._run.calls == [["tmux-test", "select-pane", "-t", "%3", "-T", "ops"]]

    def test_close_pane_rides_kill_pane(self):
        adapter = _tmux([(0, "", "")])
        adapter.close_pane("%3")
        assert adapter._run.calls == [["tmux-test", "kill-pane", "-t", "%3"]]

    @pytest.mark.parametrize(
        "direction,flag",
        [("right", "-h"), ("down", "-v")],
        ids=["right splits horizontally", "down splits vertically"],
    )
    def test_split_pane_does_not_steal_focus_and_reports_the_new_pane(
        self, direction, flag
    ):
        adapter = _tmux([(0, "%7\n", "")])
        result = adapter.split_pane("%3", direction)
        assert adapter._run.calls == [
            [
                "tmux-test", "split-window", "-d", flag,
                "-P", "-F", "#{pane_id}", "-t", "%3",
            ]
        ]
        assert result == {"pane_id": "%7"}

    def test_split_pane_rejects_an_unknown_direction_before_any_spawn(self):
        with pytest.raises(MuxRefusal) as excinfo:
            _tmux([]).split_pane("%3", "left")
        assert excinfo.value.reason == "refused"

    @pytest.mark.parametrize(
        "call",
        [
            lambda a: a.rename_tab("@9", "  "),
            lambda a: a.rename_pane("%3", ""),
            lambda a: a.rename_tab("", "x"),
            lambda a: a.close_tab(""),
            lambda a: a.close_pane(""),
            lambda a: a.split_pane("", "right"),
        ],
        ids=[
            "rename_tab blank label",
            "rename_pane empty label",
            "rename_tab empty id",
            "close_tab empty id",
            "close_pane empty id",
            "split_pane empty id",
        ],
    )
    def test_empty_guards_refuse_before_any_spawn(self, call):
        with pytest.raises(MuxRefusal):
            call(_tmux([]))

    def test_old_tmux_refuses_the_crud_writes_fail_closed(self):
        # PN-04: below 3.7 every WRITE refuses naming the trap — the CRUD
        # surfaces are writes and ride the same guard.
        for call in (
            lambda a: a.rename_tab("@9", "x"),
            lambda a: a.close_tab("@9"),
            lambda a: a.rename_pane("%3", "x"),
            lambda a: a.close_pane("%3"),
            lambda a: a.split_pane("%3", "right"),
        ):
            with pytest.raises(MuxRefusal) as excinfo:
                call(_tmux_noversion())
            assert excinfo.value.reason == "refused"
            assert "3.7" in str(excinfo.value)

    def test_gone_window_maps_to_the_gone_reason(self):
        adapter = _tmux([(1, "", "can't find window @9")])
        with pytest.raises(MuxRefusal) as excinfo:
            adapter.close_tab("@9")
        assert excinfo.value.reason == "gone"

    def test_crud_success_returns_none(self):
        adapter = _tmux([(0, "", ""), (0, "", ""), (0, "", "")])
        assert adapter.rename_tab("@9", "x") is None
        assert adapter.close_tab("@9") is None
        assert adapter.rename_pane("%3", "y") is None


# ---------------------------------------------------------------------------
# S2/S4 — zellij adapter: three verbs, split honestly refused
# ---------------------------------------------------------------------------


def _zellij(results) -> ZellijAdapter:
    return ZellijAdapter(bin_path="zellij-test", runner=RecordedRunner(results))


def _zellij_nospawn() -> ZellijAdapter:
    return ZellijAdapter(bin_path="zellij-test", runner=_no_spawn_runner())


class TestZellijCrud:
    def test_rename_tab_rides_rename_tab_by_id(self):
        adapter = _zellij([(0, "", "")])
        adapter.rename_tab("3", "ops")
        assert adapter._run.calls == [
            ["zellij-test", "action", "rename-tab-by-id", "3", "ops"]
        ]

    def test_close_tab_rides_close_tab_by_id(self):
        adapter = _zellij([(0, "", "")])
        adapter.close_tab("3")
        assert adapter._run.calls == [["zellij-test", "action", "close-tab-by-id", "3"]]

    def test_rename_pane_targets_the_pane_by_id(self):
        adapter = _zellij([(0, "", "")])
        adapter.rename_pane("3", "ops")
        assert adapter._run.calls == [
            ["zellij-test", "action", "rename-pane", "--pane-id", "3", "ops"]
        ]

    def test_split_pane_refuses_unsupported_and_never_spawns(self):
        with pytest.raises(MuxRefusal) as excinfo:
            _zellij_nospawn().split_pane("3", "right")
        assert excinfo.value.reason == "unsupported"
        assert excinfo.value.capability == "split_pane"

    def test_close_pane_refuses_unsupported_outside_the_briefed_verbs(self):
        with pytest.raises(MuxRefusal) as excinfo:
            _zellij_nospawn().close_pane("3")
        assert excinfo.value.reason == "unsupported"
        assert excinfo.value.capability == "close_pane"

    @pytest.mark.parametrize(
        "call",
        [
            lambda a: a.rename_tab("3", ""),
            lambda a: a.rename_pane("3", "  "),
            lambda a: a.rename_tab("", "x"),
            lambda a: a.close_tab(""),
        ],
        ids=["rename_tab empty label", "rename_pane blank label",
             "rename_tab empty id", "close_tab empty id"],
    )
    def test_empty_guards_refuse_before_any_spawn(self, call):
        with pytest.raises(MuxRefusal):
            call(_zellij([]))

    def test_zellij_honesty_edge_is_documented_on_the_write(self):
        # The unknown-id exit-0 edge (live-pinned on 0.45.1) applies to
        # these writes too: the docstring must carry it, tests pin the
        # documented behavior — the exit code alone claims nothing.
        assert "exit 0" in ZellijAdapter.rename_tab.__doc__ or "silently" in (
            ZellijAdapter.rename_tab.__doc__ or ""
        )


# ---------------------------------------------------------------------------
# S3 — CompositeMux: prefix routing, child-named refusals, split re-prefixing
# ---------------------------------------------------------------------------


class _CrudFake:
    """Child double that records routed CRUD calls and can refuse."""

    def __init__(self, cells=("pane_grid",), refuse: str | None = None):
        self.calls: list = []
        self.refuse = refuse
        self.caps = Capabilities(
            supported=frozenset(cells),
            evidence={c: f"evidence {c}" for c in cells},
            facts={},
        )

    def capabilities(self):
        return self.caps

    def probe(self):
        from herdr_brain.mux import MuxProbe

        return MuxProbe(True, "fake")

    def list_agents(self):
        return []

    def _hit(self, name, args):
        self.calls.append((name, args))
        if self.refuse == name:
            raise MuxRefusal(
                "unsupported", name,
                f"the {name} surface is not part of this adapter's verified surface",
            )
        if name == "split_pane":
            return {"pane_id": "%7"}
        return None

    def rename_tab(self, tab_id, label):
        return self._hit("rename_tab", (tab_id, label))

    def close_tab(self, tab_id):
        return self._hit("close_tab", (tab_id,))

    def rename_pane(self, pane_id, label):
        return self._hit("rename_pane", (pane_id, label))

    def close_pane(self, pane_id):
        return self._hit("close_pane", (pane_id,))

    def split_pane(self, pane_id, direction):
        return self._hit("split_pane", (pane_id, direction))


def _composite(tmux_refuse=None, zellij_refuse=None) -> CompositeMux:
    return CompositeMux(
        {
            "herdr": _CrudFake(cells=NEW_CELLS),
            "tmux": _CrudFake(cells=NEW_CELLS, refuse=tmux_refuse),
            "zellij": _CrudFake(cells=("rename_tab", "close_tab", "rename_pane"),
                                refuse=zellij_refuse),
        }
    )


class TestCompositeCrudRouting:
    @pytest.mark.parametrize(
        "method,composite_id,local_id,extra",
        [
            ("rename_tab", "tmux:@9", "@9", ("build",)),
            ("close_tab", "tmux:@9", "@9", ()),
            ("rename_pane", "tmux:%3", "%3", ("ops",)),
            ("close_pane", "tmux:%3", "%3", ()),
            ("split_pane", "tmux:%3", "%3", ("right",)),
            ("rename_tab", "zellij:3", "3", ("ops",)),
            ("close_tab", "zellij:3", "3", ()),
            ("rename_pane", "zellij:3", "3", ("ops",)),
        ],
    )
    def test_prefixed_ids_route_to_the_named_child_with_local_ids(
        self, method, composite_id, local_id, extra
    ):
        composite = _composite()
        getattr(composite, method)(composite_id, *extra)
        child = composite._children[composite_id.split(":", 1)[0]]
        assert child.calls == [(method, (local_id, *extra))]
        assert composite._children["herdr"].calls == []

    @pytest.mark.parametrize(
        "method,args",
        [
            ("rename_tab", ("w1:t1", "build")),
            ("close_tab", ("w1:t1",)),
            ("rename_pane", ("w1:p1", "ops")),
            ("close_pane", ("w1:p1",)),
            ("split_pane", ("w1:p1", "right")),
        ],
    )
    def test_bare_ids_route_to_the_herdr_child(self, method, args):
        composite = _composite()
        result = getattr(composite, method)(*args)
        assert composite._children["herdr"].calls == [(method, args)]
        assert composite._children["tmux"].calls == []
        # The herdr child answers split with its own bare pane id and the
        # composite adds no prefix to herdr results.
        if method == "split_pane":
            assert result == {"pane_id": "%7"}
        else:
            assert result is None

    def test_split_result_gets_the_origin_prefix_back(self):
        composite = _composite()
        result = composite.split_pane("tmux:%3", "right")
        assert result == {"pane_id": "tmux:%7"}

    @pytest.mark.parametrize(
        "method,composite_id,local_id,extra",
        [
            ("rename_tab", "zellij:3", "3", ("ops",)),
            ("close_tab", "zellij:3", "3", ()),
            ("rename_pane", "zellij:3", "3", ("ops",)),
        ],
    )
    def test_zellij_crud_routes_and_herdr_stays_untouched(
        self, method, composite_id, local_id, extra
    ):
        composite = _composite()
        getattr(composite, method)(composite_id, *extra)
        assert composite._children["zellij"].calls == [(method, (local_id, *extra))]

    def test_child_refusal_names_the_child_adapter(self):
        composite = _composite(zellij_refuse="split_pane")
        with pytest.raises(MuxRefusal) as excinfo:
            composite.split_pane("zellij:3", "right")
        assert excinfo.value.reason == "unsupported"
        assert "zellij" in str(excinfo.value)

    def test_refused_bare_id_without_herdr_child_names_the_gap(self):
        composite = CompositeMux({"tmux": _CrudFake(cells=NEW_CELLS)})
        with pytest.raises(MuxRefusal) as excinfo:
            composite.rename_tab("w1:t1", "build")
        assert excinfo.value.reason == "refused"
        assert "herdr" in str(excinfo.value)

    def test_herdr_refusal_also_names_the_child(self):
        composite = _composite()
        composite._children["herdr"].refuse = "split_pane"
        with pytest.raises(MuxRefusal) as excinfo:
            composite.split_pane("w1:p1", "right")
        assert "herdr" in str(excinfo.value)


def _settings_with_bin(bin_name: str):
    from herdr_brain.config import Settings
    from tests.conftest import SETTINGS_KWARGS

    return Settings(**{**SETTINGS_KWARGS, "herdr_bin": bin_name})
