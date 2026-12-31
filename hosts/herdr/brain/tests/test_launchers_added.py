"""P132-38 — Added launchers: versioned recipes, re-verification, audit.

S1: solo filas-receta; ``argv`` SIEMPRE server-side desde la tabla versionada
    (el cliente nunca manda ``argv``).
S2: re-verificación al leer descarta automáticamente cualquier fila
    irrecuperable o alterada.
S3: MAX 20; duplicado por línea rechazado; archivo corrupto lee vacío y
    bloquea escrituras sin sobreescribirlo.
S4: ``no_prompts`` hereda la reja de confirmación/política de
    ``/operator/launch``.
S5: audit en cada add/remove/rename (device + longitudes + outcome, sin
    contenido libre) + ``launchers.toml`` estrictamente inmutable.
"""

from __future__ import annotations

import hashlib
import json
import shlex
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import access, launchers_added, recipes
from herdr_brain.access import guard
from herdr_brain.config import Settings
from herdr_brain.launchers_added import (
    AddedLaunchersStore,
    CorruptStoreError,
    DuplicateLauncherError,
    InvalidLabelError,
    LauncherWriteError,
    LaunchersLimitError,
    UnknownEntryError,
)
from herdr_brain.operator_config import (
    LaunchRefusedError,
    Launcher,
    OperatorConfig,
    UnknownRowError,
    merge_launchers,
)
from herdr_brain.server import create_app
from tests.conftest import SETTINGS_KWARGS
from tests.test_operator_routes import LaunchTools, audit_lines
from tests.test_session_routes import pair_device

# ── S1: the versioned recipe table ─────────────────────────────────────────


class TestRecipeTable:
    def test_table_is_versioned_and_lists_only_evidence_backed_harnesses(self):
        assert recipes.RECIPE_TABLE_VERSION == 1
        # Each program/flag pair below was read from the CLI's own --help.
        assert set(recipes.known_harnesses()) == {
            "claude", "codex", "opencode", "pi", "antigravity",
        }

    @pytest.mark.parametrize(
        "harness, options, expected",
        [
            ("claude", {}, ("claude",)),
            ("claude", {"model": "opus"}, ("claude", "--model", "opus")),
            (
                "claude",
                {"model": "opus", "no_prompts": True},
                ("claude", "--model", "opus", "--dangerously-skip-permissions"),
            ),
            (
                "claude",
                {"no_prompts": False},
                ("claude",),
            ),
            ("codex", {"model": "gpt-5.4"},
             ("codex", "--model", "gpt-5.4")),
            (
                "codex",
                {"no_prompts": True},
                ("codex", "--dangerously-bypass-approvals-and-sandbox"),
            ),
            ("opencode", {"model": "zai-coding-plan/glm-5.4"},
             ("opencode", "--model", "zai-coding-plan/glm-5.4")),
            ("opencode", {"no_prompts": True}, ("opencode", "--auto")),
            ("pi", {"model": "anthropic/claude-opus-4-5:high"},
             ("pi", "--model", "anthropic/claude-opus-4-5:high")),
            ("antigravity", {"model": "gemini-3-pro"},
             ("agy", "--model", "gemini-3-pro")),
            (
                "antigravity",
                {"no_prompts": True, "model": "gemini-3-pro"},
                ("agy", "--model", "gemini-3-pro", "--dangerously-skip-permissions"),
            ),
        ],
    )
    def test_each_harness_builds_its_own_verified_flags(self, harness, options, expected):
        assert recipes.build_recipe_argv(harness, options) == expected

    def test_build_is_deterministic_and_independent_of_option_order(self):
        a = recipes.build_recipe_argv("claude", {"model": "opus", "no_prompts": True})
        b = recipes.build_recipe_argv("claude", {"no_prompts": True, "model": "opus"})
        assert a == b
        assert isinstance(a, tuple)
        assert all(isinstance(part, str) for part in a)

    def test_harness_name_is_only_case_and_whitespace_normalized(self):
        assert recipes.build_recipe_argv("  Claude ", {}) == ("claude",)
        # An alias never adds a harness (the PN-17 S2 discipline).
        for alias in ("agy", "oa", "omp", "claude-code"):
            with pytest.raises(recipes.RecipeError) as info:
                recipes.build_recipe_argv(alias, {})
            assert info.value.reason == "unknown_harness"

    def test_unknown_harness_is_refused(self):
        for harness in ("", "bash", "rm", "cursor", "opencode2", "gemini", None, 3, ["claude"]):
            with pytest.raises(recipes.RecipeError) as info:
                recipes.build_recipe_argv(harness, {})
            assert info.value.reason == "unknown_harness"

    def test_client_supplied_argv_or_command_is_never_an_option(self):
        for options in (
            {"argv": ["rm", "-rf", "/"]},
            {"command": "rm -rf /"},
            {"cmd": "bash"},
            {"cwd": "/"},
            {"program": "bash"},
            {"model": "opus", "extra": "x"},
        ):
            with pytest.raises(recipes.RecipeError) as info:
                recipes.build_recipe_argv("claude", options)
            assert info.value.reason == "invalid_options"

    def test_options_must_be_a_mapping(self):
        for options in (None, "model", ["model"], 1, True):
            with pytest.raises(recipes.RecipeError):
                recipes.build_recipe_argv("claude", options)

    @pytest.mark.parametrize(
        "value",
        [
            "--dangerously-skip-permissions",  # leading-dash option injection
            "-x",
            "opus; rm -rf /",
            "opus$(id)",
            "opus`id`",
            "opus|cat",
            "opus&bg",
            "opus>out",
            "opus'q",
            'opus"d',
            "a b",
            "opus\n",
            "opus\x00",
            "ópus",  # non-ASCII
            "",
            "x" * 65,
            "~root",
            "*",
        ],
    )
    def test_model_value_rejects_every_injection_shape(self, value):
        with pytest.raises(recipes.RecipeError) as info:
            recipes.build_recipe_argv("claude", {"model": value})
        assert info.value.reason == "invalid_options"

    @pytest.mark.parametrize(
        "value",
        ["opus", "claude-sonnet-4-5", "openai/gpt-5.4", "glm-4.6:high", "x" * 64, "a+b.c_d@e"],
    )
    def test_model_value_accepts_plain_model_identifiers(self, value):
        assert recipes.build_recipe_argv("claude", {"model": value}) == ("claude", "--model", value)

    def test_option_types_are_strict(self):
        for options in (
            {"model": 1},
            {"model": True},
            {"model": None},
            {"model": ["opus"]},
            {"model": {"name": "opus"}},
            {"no_prompts": "true"},
            {"no_prompts": 1},
            {"no_prompts": 0},
            {"no_prompts": None},
        ):
            with pytest.raises(recipes.RecipeError) as info:
                recipes.build_recipe_argv("claude", options)
            assert info.value.reason == "invalid_options"

    def test_no_prompts_is_not_offered_where_no_flag_was_verified(self):
        with pytest.raises(recipes.RecipeError) as info:
            recipes.build_recipe_argv("pi", {"no_prompts": True})
        assert info.value.reason == "invalid_options"
        assert recipes.build_recipe_argv("pi", {"model": "x"}) == ("pi", "--model", "x")

    def test_catalog_publishes_option_schemas_never_programs_or_flags(self):
        catalog = recipes.recipe_catalog()
        assert [row["harness"] for row in catalog] == sorted(recipes.known_harnesses())
        by_harness = {row["harness"]: row["options"] for row in catalog}
        assert by_harness["claude"] == [
            {"name": "model", "type": "string", "max_length": 64},
            {"name": "no_prompts", "type": "boolean"},
        ]
        assert [o["name"] for o in by_harness["pi"]] == ["model"]
        assert "argv" not in json.dumps(catalog)
        assert "dangerously" not in json.dumps(catalog)


# ── S2: re-verification of a persisted row ─────────────────────────────────


def _row(options=None, harness="claude", **overrides):
    """A persisted-shape row; ``argv`` is the table's rebuild unless the
    test overrides it (invalid recipes rebuild to an empty argv)."""
    opts = dict(options) if isinstance(options, dict) else options
    row = {
        "id": "added-0123456789",
        "label": "Opus",
        "harness": harness,
        "options": opts,
        "argv": [],
        "recipe_version": recipes.RECIPE_TABLE_VERSION,
    }
    row.update(overrides)
    if "argv" not in overrides:
        try:
            row["argv"] = list(recipes.build_recipe_argv(row["harness"], row["options"]))
        except recipes.RecipeError:
            row["argv"] = []
    return row


class TestReverifyEntry:
    def test_a_well_formed_row_reconstructs(self):
        assert recipes.reverify_entry(_row({"model": "opus"})) is True
        assert recipes.reverify_entry(_row(harness="antigravity", options={"no_prompts": True})) is True

    def test_tampered_argv_is_rejected(self):
        base = _row({"model": "opus"})
        for argv in (
            ["claude", "--model", "opus", "--dangerously-skip-permissions"],
            ["claude", "--model", "sonnet"],
            ["bash"],
            ["claude", "--model", "opus", ";", "rm", "-rf", "/"],
            ["claude", "--model", "opus\n"],
            [],
        ):
            assert recipes.reverify_entry({**base, "argv": argv}) is False

    def test_tampered_options_are_rejected(self):
        base = _row({"model": "opus"})
        assert recipes.reverify_entry({**base, "options": {"model": "sonnet"}}) is False
        assert recipes.reverify_entry(
            {**base, "options": {"model": "opus", "no_prompts": True}}
        ) is False

    def test_stale_or_foreign_recipe_version_is_rejected(self):
        for version in (0, 2, 99, "1", None, True):
            assert recipes.reverify_entry(_row(recipe_version=version)) is False

    def test_unknown_harness_or_option_is_rejected(self):
        assert recipes.reverify_entry(_row(harness="bash")) is False
        assert recipes.reverify_entry(_row({"argv": ["rm"]})) is False
        assert recipes.reverify_entry(_row(harness="agy")) is False  # an alias is not a table name

    def test_malformed_row_shapes_never_raise(self):
        for entry in (None, {}, [], "claude", 1,
                      _row(argv="claude"), _row(options="opus"), _row(harness=None)):
            assert recipes.reverify_entry(entry) is False


# ── S2 + S3: the store ─────────────────────────────────────────────────────


def _file(state_dir: Path) -> Path:
    return state_dir / launchers_added.ADDED_LAUNCHERS_FILE


def _write_raw(state_dir: Path, text: str) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    _file(state_dir).write_text(text, encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestAddedLaunchersStore:
    def test_missing_file_reads_empty_and_is_not_corrupt(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        assert store.list_entries() == []
        assert store.is_corrupt() is False
        assert store.launcher_rows() == ()
        assert not _file(tmp_path).exists()  # a read never creates the file

    def test_add_persists_0600_in_a_0700_dir_and_leaves_no_tmp(self, tmp_path):
        store = AddedLaunchersStore(tmp_path / "state")
        entry = store.add_entry("Opus", "claude", {"model": "opus"})
        path = _file(tmp_path / "state")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
        assert [p.name for p in path.parent.iterdir()] == [path.name]
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["v"] == 1
        assert payload["entries"] == [entry.as_row()]

    def test_stored_argv_is_exactly_the_rebuilt_recipe_argv(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        entry = store.add_entry("Yolo", "codex", {"no_prompts": True})
        assert entry.argv == recipes.build_recipe_argv("codex", {"no_prompts": True})
        assert entry.recipe_version == recipes.RECIPE_TABLE_VERSION
        assert entry.no_prompts is True
        assert entry.id.startswith("added-")
        assert [e.id for e in store.list_entries()] == [entry.id]

    def test_add_has_no_argv_parameter_at_all(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        with pytest.raises(TypeError):
            store.add_entry("X", "claude", {}, argv=["rm", "-rf", "/"])

    def test_options_are_stored_in_recipe_order_not_client_order(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        entry = store.add_entry("X", "claude", {"no_prompts": True, "model": "opus"})
        assert list(entry.as_row()["options"]) == ["model", "no_prompts"]

    def test_twenty_entries_ok_the_twenty_first_is_a_typed_refusal(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        assert launchers_added.MAX_ADDED_LAUNCHERS == 20
        for index in range(20):
            store.add_entry(f"L{index}", "claude", {"model": f"m{index}"})
        assert len(store.list_entries()) == 20
        with pytest.raises(LaunchersLimitError) as info:
            store.add_entry("One more", "codex", {})
        assert info.value.code == "launchers.limit_reached"
        assert len(store.list_entries()) == 20

    def test_duplicate_command_line_is_refused_whatever_the_label(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        store.add_entry("Opus", "claude", {"model": "opus"})
        with pytest.raises(DuplicateLauncherError) as info:
            store.add_entry("Another name", "claude", {"model": "opus"})
        assert info.value.code == "launchers.duplicate"
        # A default-valued option spells the same command line.
        with pytest.raises(DuplicateLauncherError):
            store.add_entry("Third", "claude", {"model": "opus", "no_prompts": False})
        assert len(store.list_entries()) == 1

    def test_same_value_on_another_harness_or_another_line_is_not_a_duplicate(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        store.add_entry("Claude opus", "claude", {"model": "opus"})
        store.add_entry("Codex opus", "codex", {"model": "opus"})
        store.add_entry("Claude yolo", "claude", {"model": "opus", "no_prompts": True})
        assert len(store.list_entries()) == 3

    @pytest.mark.parametrize(
        "text",
        [
            "{not json",
            "",
            "[]",
            "null",
            '{"v": 2, "entries": []}',
            '{"v": 1}',
            '{"v": 1, "entries": {}}',
            '{"v": 1, "entries": [1]}',
            json.dumps({"v": 1, "entries": [{k: v for k, v in _row().items() if k != "argv"}]}),
            json.dumps({"v": 1, "entries": [{**_row(), "extra": 1}]}),
            json.dumps({"v": 1, "entries": [{**_row(), "argv": "claude"}]}),
            json.dumps({"v": 1, "entries": [{**_row(), "recipe_version": True}]}),
            json.dumps({"v": 1, "entries": [_row(), _row(label="Twin")]}),
        ],
    )
    def test_corrupt_file_reads_empty_and_blocks_every_write_untouched(self, tmp_path, text):
        _write_raw(tmp_path, text)
        before = _sha(_file(tmp_path))
        store = AddedLaunchersStore(tmp_path)
        assert store.list_entries() == []
        assert store.launcher_rows() == ()
        assert store.is_corrupt() is True
        for call in (
            lambda: store.add_entry("X", "claude", {}),
            lambda: store.remove_entry("added-0123456789"),
            lambda: store.rename_entry("added-0123456789", "Y"),
        ):
            with pytest.raises(CorruptStoreError) as info:
                call()
            assert info.value.code == "launchers.corrupt"
        assert _sha(_file(tmp_path)) == before
        assert [p.name for p in tmp_path.iterdir()] == [_file(tmp_path).name]

    def test_unreadable_file_is_corrupt_and_blocks_writes(self, tmp_path):
        _write_raw(tmp_path, "\xff\xfe not utf-8")
        store = AddedLaunchersStore(tmp_path)
        assert store.list_entries() == []
        assert store.is_corrupt() is True
        with pytest.raises(CorruptStoreError):
            store.add_entry("X", "claude", {})

    def test_tampered_row_is_discarded_on_read_while_siblings_survive(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        first = store.add_entry("A", "claude", {"model": "a"})
        second = store.add_entry("B", "claude", {"model": "b"})
        third = store.add_entry("C", "codex", {})
        payload = json.loads(_file(tmp_path).read_text(encoding="utf-8"))
        payload["entries"][1]["argv"].append("--dangerously-skip-permissions")
        _write_raw(tmp_path, json.dumps(payload))

        assert [e.id for e in store.list_entries()] == [first.id, third.id]
        assert store.is_corrupt() is False
        with pytest.raises(UnknownEntryError):
            store.remove_entry(second.id)
        # The next write keeps the survivors and the new row only.
        fourth = store.add_entry("D", "pi", {})
        assert [e.id for e in store.list_entries()] == [first.id, third.id, fourth.id]
        assert second.id not in _file(tmp_path).read_text(encoding="utf-8")

    def test_stale_recipe_version_row_is_discarded(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        store.add_entry("A", "claude", {})
        payload = json.loads(_file(tmp_path).read_text(encoding="utf-8"))
        payload["entries"][0]["recipe_version"] = recipes.RECIPE_TABLE_VERSION + 1
        _write_raw(tmp_path, json.dumps(payload))
        assert store.list_entries() == []
        assert store.is_corrupt() is False

    def test_bad_label_or_id_in_a_row_discards_that_row_only(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        store.add_entry("A", "claude", {})
        payload = json.loads(_file(tmp_path).read_text(encoding="utf-8"))
        payload["entries"][0]["label"] = "bad\x07label"
        _write_raw(tmp_path, json.dumps(payload))
        assert store.list_entries() == []
        assert store.is_corrupt() is False

    def test_remove_and_rename(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        first = store.add_entry("A", "claude", {"model": "a"})
        second = store.add_entry("B", "claude", {"model": "b"})
        renamed = store.rename_entry(second.id, "  Renamed  ")
        assert renamed.label == "Renamed"
        assert [e.label for e in store.list_entries()] == ["A", "Renamed"]
        store.remove_entry(first.id)
        assert [e.id for e in store.list_entries()] == [second.id]
        with pytest.raises(UnknownEntryError) as info:
            store.remove_entry(first.id)
        assert info.value.code == "launchers.unknown"
        with pytest.raises(UnknownEntryError):
            store.rename_entry(first.id, "Z")

    @pytest.mark.parametrize("label", ["", "   ", "x" * 49, "a\nb", "a\x00b", "a\u2028b", "a\u202eb", None, 3, ["x"]])
    def test_label_rules_apply_on_add_and_rename(self, tmp_path, label):
        store = AddedLaunchersStore(tmp_path)
        with pytest.raises(InvalidLabelError) as info:
            store.add_entry(label, "claude", {})
        assert info.value.code == "launchers.invalid_label"
        assert not _file(tmp_path).exists()
        entry = store.add_entry("ok", "claude", {})
        with pytest.raises(InvalidLabelError):
            store.rename_entry(entry.id, label)
        assert store.list_entries()[0].label == "ok"

    def test_label_of_exactly_48_chars_is_accepted(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        assert store.add_entry("x" * 48, "claude", {}).label == "x" * 48

    def test_recipe_refusals_never_write(self, tmp_path):
        store = AddedLaunchersStore(tmp_path)
        with pytest.raises(recipes.RecipeError):
            store.add_entry("X", "bash", {})
        with pytest.raises(recipes.RecipeError):
            store.add_entry("X", "claude", {"argv": ["rm"]})
        assert not _file(tmp_path).exists()

    def test_write_failure_leaves_the_file_untouched(self, tmp_path, monkeypatch):
        store = AddedLaunchersStore(tmp_path)
        store.add_entry("A", "claude", {})
        before = _sha(_file(tmp_path))

        def boom(*_args, **_kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(launchers_added.os, "replace", boom)
        with pytest.raises(LauncherWriteError) as info:
            store.add_entry("B", "claude", {"model": "b"})
        assert info.value.code == "launchers.write_failed"
        assert _sha(_file(tmp_path)) == before
        assert [p.name for p in tmp_path.iterdir()] == [_file(tmp_path).name]

    def test_concurrent_adds_never_exceed_the_limit(self, tmp_path):
        import threading

        store = AddedLaunchersStore(tmp_path)
        outcomes: list = []
        lock = threading.Lock()

        def worker(index: int) -> None:
            try:
                store.add_entry(f"L{index}", "claude", {"model": f"m{index}"})
                result = "added"
            except LaunchersLimitError:
                result = "limit"
            except Exception as exc:  # noqa: BLE001 — recorded, asserted below
                result = exc
            with lock:
                outcomes.append(result)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(40)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert outcomes.count("added") == 20
        assert outcomes.count("limit") == 20
        assert len(store.list_entries()) == 20


# ── S4 + S5: the read-only merge into the operator allowlist ───────────────

LAUNCHERS_TOML = """
[[launchers]]
label = "Repo shell"
argv = ["bash"]

[[launchers]]
label = "Danger shell"
argv = ["bash", "-c", "echo hi"]
no_prompts = true
"""


def _launcher(row_id: str, label: str = "", no_prompts: bool = False) -> Launcher:
    label = label or row_id
    return Launcher(id=row_id, label=label, argv=(label,), cwd=None, no_prompts=no_prompts)


class TestOperatorConfigMerge:
    def test_merge_keeps_operator_rows_first_and_operator_wins_on_id(self):
        operator = (_launcher("repo"), _launcher("added-aaaaaaaaaa", "Operator twin"))
        added = (_launcher("added-aaaaaaaaaa", "Added twin"), _launcher("added-bbbbbbbbbb", "B"))
        merged = merge_launchers(operator, added)
        assert [(row.id, row.label) for row in merged] == [
            ("repo", "repo"),
            ("added-aaaaaaaaaa", "Operator twin"),
            ("added-bbbbbbbbbb", "B"),
        ]
        assert merge_launchers(operator, ()) == operator
        assert merge_launchers((), added) == added

    def test_without_an_attached_source_nothing_changes(self, tmp_path):
        (tmp_path / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        catalog = OperatorConfig(config_dir=tmp_path)
        assert [row.id for row in catalog.launchers()] == ["repo-shell", "danger-shell"]

    def test_attached_rows_ride_launchers_and_launch_plan(self, tmp_path):
        (tmp_path / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        store = AddedLaunchersStore(tmp_path / "state")
        added = store.add_entry("Opus", "claude", {"model": "opus"})
        catalog = OperatorConfig(config_dir=tmp_path)
        catalog.attach_added_launchers(store)
        assert [row.id for row in catalog.launchers()] == ["repo-shell", "danger-shell", added.id]
        plan = catalog.launch_plan(added.id)
        assert plan.argv == ("claude", "--model", "opus")
        assert plan.command_line == shlex.join(plan.argv)
        assert plan.cwd is None
        assert plan.no_prompts is False

    def test_no_prompts_added_row_requires_confirmation_like_a_toml_row(self, tmp_path):
        (tmp_path / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        store = AddedLaunchersStore(tmp_path / "state")
        yolo = store.add_entry("Yolo", "codex", {"no_prompts": True})
        plain = store.add_entry("Plain", "codex", {})
        catalog = OperatorConfig(config_dir=tmp_path)
        catalog.attach_added_launchers(store)
        # Same refusal word and class as the operator's danger-shell row.
        for row_id in (yolo.id, "danger-shell"):
            with pytest.raises(LaunchRefusedError) as info:
                catalog.launch_plan(row_id)
            assert info.value.reason == "confirmation_required"
        confirmed = catalog.launch_plan(yolo.id, confirm=True)
        assert confirmed.argv == ("codex", "--dangerously-bypass-approvals-and-sandbox")
        assert catalog.launch_plan(plain.id).argv == ("codex",)

    def test_a_tampered_added_row_no_longer_resolves(self, tmp_path):
        (tmp_path / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        store = AddedLaunchersStore(tmp_path / "state")
        added = store.add_entry("Opus", "claude", {"model": "opus"})
        catalog = OperatorConfig(config_dir=tmp_path)
        catalog.attach_added_launchers(store)
        assert catalog.launch_plan(added.id).argv == ("claude", "--model", "opus")
        payload = json.loads(_file(tmp_path / "state").read_text(encoding="utf-8"))
        payload["entries"][0]["argv"][2] = "sonnet"
        _write_raw(tmp_path / "state", json.dumps(payload))
        with pytest.raises(UnknownRowError):
            catalog.launch_plan(added.id)
        assert [row.id for row in catalog.launchers()] == ["repo-shell", "danger-shell"]

    def test_doctor_report_and_a_failing_source_never_widen(self, tmp_path):
        (tmp_path / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        catalog = OperatorConfig(config_dir=tmp_path)
        store = AddedLaunchersStore(tmp_path / "state")
        store.add_entry("Opus", "claude", {})
        catalog.attach_added_launchers(store)
        report = {r.file: r for r in catalog.check()}
        assert report["launchers.toml"].row_count == 2  # the doctor contract: TOML rows only

        class Broken:
            def launcher_rows(self):
                raise RuntimeError("boom")

        fragile = OperatorConfig(config_dir=tmp_path)
        fragile.attach_added_launchers(Broken())
        assert [row.id for row in fragile.launchers()] == ["repo-shell", "danger-shell"]

    def test_launchers_toml_is_strictly_immutable_across_every_mutation(self, tmp_path):
        toml = tmp_path / "operator" / "launchers.toml"
        toml.parent.mkdir(parents=True)
        toml.write_text(LAUNCHERS_TOML, encoding="utf-8")
        before = (toml.read_bytes(), toml.stat().st_mtime_ns, _sha(toml))
        catalog = OperatorConfig(config_dir=toml.parent)
        store = AddedLaunchersStore(tmp_path / "state")
        catalog.attach_added_launchers(store)
        _ = [row for row in catalog.launchers()]
        entry = store.add_entry("Opus", "claude", {"model": "opus"})
        _ = catalog.launch_plan(entry.id)
        store.rename_entry(entry.id, "Renamed")
        _ = catalog.launchers()
        store.remove_entry(entry.id)
        _ = catalog.launchers()
        after = (toml.read_bytes(), toml.stat().st_mtime_ns, _sha(toml))
        assert after == before
        assert [p.name for p in toml.parent.iterdir()] == ["launchers.toml"]


# ── S1..S5: the routes ─────────────────────────────────────────────────────

ADD = "/session/launchers/added"
REMOVE = "/session/launchers/added/remove"
RENAME = "/session/launchers/added/rename"


class TestAddedLaunchersRoutes:
    def make(self, tmp_path, monkeypatch, *, tools=None, audit_content="preview"):
        tools = tools or LaunchTools()
        monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
        cfg_dir = tmp_path / "operator"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        state_dir = tmp_path / "state"
        settings = Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(state_dir),
            "audio_dir": str(tmp_path / "audio"),
            "audit_content": audit_content,
        })
        app = create_app(settings=settings, operator_config=OperatorConfig(config_dir=cfg_dir))
        return TestClient(app), state_dir, tools

    # -- read ---------------------------------------------------------------

    def test_get_publishes_entries_recipes_corrupt_and_max_never_argv(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        assert client.get(ADD).json() == {
            "entries": [],
            "recipes": recipes.recipe_catalog(),
            "corrupt": False,
            "max_entries": 20,
        }
        client.post(ADD, json={"label": "Opus", "harness": "claude", "options": {"model": "opus"}})
        body = client.get(ADD).json()
        assert body["entries"] == [
            {"id": body["entries"][0]["id"], "label": "Opus", "harness": "claude",
             "options": {"model": "opus"}, "no_prompts": False}
        ]
        assert body["corrupt"] is False
        assert "argv" not in json.dumps(body["entries"])

    # -- add (S1) -----------------------------------------------------------

    def test_add_builds_the_argv_server_side(self, tmp_path, monkeypatch):
        client, state_dir, _tools = self.make(tmp_path, monkeypatch)
        resp = client.post(ADD, json={
            "label": "Yolo", "harness": "Claude", "options": {"model": "opus", "no_prompts": True},
        })
        assert resp.status_code == 200, resp.text
        entry = resp.json()["entry"]
        assert entry["label"] == "Yolo"
        assert entry["harness"] == "claude"
        assert entry["no_prompts"] is True
        stored = json.loads(_file(state_dir).read_text(encoding="utf-8"))["entries"][0]
        assert stored["argv"] == ["claude", "--model", "opus", "--dangerously-skip-permissions"]
        assert stat.S_IMODE(_file(state_dir).stat().st_mode) == 0o600

    @pytest.mark.parametrize(
        "payload",
        [
            {"label": "X", "harness": "claude", "options": {}, "argv": ["rm", "-rf", "/"]},
            {"label": "X", "harness": "claude", "options": {}, "command": "rm -rf /"},
            {"label": "X", "harness": "claude", "argv": ["bash"]},
            {"label": "X", "harness": "claude"},
            {"label": "X", "options": {}},
            {"harness": "claude", "options": {}},
            {"label": "X", "harness": "claude", "options": {}, "id": "mine"},
            {"label": 3, "harness": "claude", "options": {}},
            {"label": "X", "harness": ["claude"], "options": {}},
            {"label": "X", "harness": "claude", "options": ["model"]},
            {"label": "X", "harness": "claude", "options": None},
            {"label": "X", "harness": "claude", "options": "opus"},
            {"label": None, "harness": "claude", "options": {}},
            ["label"], "label", 7, None,
        ],
    )
    def test_add_rejects_unexpected_keys_and_types_without_echo(self, tmp_path, monkeypatch, payload):
        client, state_dir, _tools = self.make(tmp_path, monkeypatch)
        resp = client.post(ADD, json=payload)
        assert resp.status_code == 422
        assert resp.json() == {
            "detail": 'cuerpo invalido: se espera {"label": "<str>", "harness": "<str>", "options": {}}'
        }
        assert "rm -rf" not in resp.text and "bash" not in resp.text
        assert not _file(state_dir).exists()
        assert audit_lines(state_dir)[-1]["detail"] == {"outcome": "invalid_body"}

    def test_add_rejects_malformed_json_with_a_fixed_string(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        for raw in ("{label:", "", "not json", "\xff"):
            resp = client.post(ADD, content=raw, headers={"Content-Type": "application/json"})
            assert resp.status_code == 422
            assert resp.json() == {
                "detail": 'cuerpo invalido: se espera {"label": "<str>", "harness": "<str>", "options": {}}'
            }

    def test_add_typed_422s_never_echo_the_value(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        cases = [
            ({"label": "X", "harness": "rm -rf /", "options": {}}, "launchers.unknown_harness"),
            ({"label": "X", "harness": "claude", "options": {"argv": ["rm -rf /"]}},
             "launchers.invalid_options"),
            ({"label": "X", "harness": "claude", "options": {"model": "opus; rm -rf /"}},
             "launchers.invalid_options"),
            ({"label": "X", "harness": "claude", "options": {"model": "--dangerously-skip-permissions"}},
             "launchers.invalid_options"),
            ({"label": "X", "harness": "claude", "options": {"no_prompts": "yes"}},
             "launchers.invalid_options"),
            ({"label": "bad\nlabel", "harness": "claude", "options": {}}, "launchers.invalid_label"),
            ({"label": "x" * 49, "harness": "claude", "options": {}}, "launchers.invalid_label"),
        ]
        for payload, code in cases:
            resp = client.post(ADD, json=payload)
            assert resp.status_code == 422, (payload, resp.text)
            assert resp.json() == {"detail": code}
            # The typed codes are fixed strings: none of the client's
            # values (nor a fragment of one) rides the refusal.
            for secret in ("rm -rf", "opus", "dangerously", "bad\n", "xxxxx", "yes"):
                assert secret not in resp.text

    # -- S3: duplicate / limit / corrupt --------------------------------------

    def test_duplicate_and_limit_are_409_with_typed_codes(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        client.post(ADD, json={"label": "Opus", "harness": "claude", "options": {"model": "opus"}})
        resp = client.post(ADD, json={"label": "Other", "harness": "claude", "options": {"model": "opus"}})
        assert resp.status_code == 409
        assert resp.json() == {"detail": "launchers.duplicate"}
        for index in range(19):
            assert client.post(ADD, json={
                "label": f"L{index}", "harness": "claude", "options": {"model": f"m{index}"},
            }).status_code == 200
        resp = client.post(ADD, json={"label": "21", "harness": "codex", "options": {}})
        assert resp.status_code == 409
        assert resp.json() == {"detail": "launchers.limit_reached"}
        assert len(client.get(ADD).json()["entries"]) == 20

    def test_corrupt_store_reads_empty_flags_corrupt_and_refuses_every_write(self, tmp_path, monkeypatch):
        client, state_dir, _tools = self.make(tmp_path, monkeypatch)
        _write_raw(state_dir, "{broken")
        before = _sha(_file(state_dir))
        body = client.get(ADD).json()
        assert body["entries"] == [] and body["corrupt"] is True
        for path, payload in (
            (ADD, {"label": "X", "harness": "claude", "options": {}}),
            (REMOVE, {"id": "added-0123456789"}),
            (RENAME, {"id": "added-0123456789", "label": "Y"}),
        ):
            resp = client.post(path, json=payload)
            assert resp.status_code == 409
            assert resp.json() == {"detail": "launchers.corrupt"}
        assert _sha(_file(state_dir)) == before

    # -- remove / rename -----------------------------------------------------

    def test_remove_and_rename_round_trip(self, tmp_path, monkeypatch):
        client, state_dir, _tools = self.make(tmp_path, monkeypatch)
        entry_id = client.post(ADD, json={"label": "A", "harness": "claude", "options": {}}).json()["entry"]["id"]
        resp = client.post(RENAME, json={"id": entry_id, "label": "  Renamed  "})
        assert resp.status_code == 200, resp.text
        assert resp.json()["entry"]["label"] == "Renamed"
        assert client.get(ADD).json()["entries"][0]["label"] == "Renamed"
        resp = client.post(REMOVE, json={"id": entry_id})
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "id": entry_id}
        assert client.get(ADD).json()["entries"] == []
        assert json.loads(_file(state_dir).read_text(encoding="utf-8"))["entries"] == []

    def test_remove_and_rename_refuse_shapes_without_echo(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        for payload in (
            {"id": "added-0123456789", "label": "x"}, {"id": 3}, {}, {"label": "x"},
            {"id": "added-0123456789", "argv": ["rm"]}, ["added-0123456789"], None,
            {"id": "added-0123456789\n"}, {"id": "repo-shell"}, {"id": "added-012345678"},
        ):
            resp = client.post(REMOVE, json=payload)
            assert resp.status_code == 422
            assert resp.json() == {"detail": 'cuerpo invalido: se espera {"id": "<str>"}'}
        for payload in (
            {"id": "added-0123456789"}, {"id": "added-0123456789", "label": "x", "extra": 1},
            {"id": "added-0123456789", "label": 3}, {"id": 3, "label": "x"}, {}, None,
        ):
            resp = client.post(RENAME, json=payload)
            assert resp.status_code == 422
            assert resp.json() == {
                "detail": 'cuerpo invalido: se espera {"id": "<str>", "label": "<str>"}'
            }
        assert "rm" not in resp.text

    def test_unknown_entry_is_a_404_and_bad_label_a_422(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        resp = client.post(REMOVE, json={"id": "added-0123456789"})
        assert resp.status_code == 404
        assert resp.json() == {"detail": "launchers.unknown"}
        resp = client.post(RENAME, json={"id": "added-0123456789", "label": "Y"})
        assert resp.status_code == 404
        entry_id = client.post(ADD, json={"label": "A", "harness": "claude", "options": {}}).json()["entry"]["id"]
        resp = client.post(RENAME, json={"id": entry_id, "label": "   "})
        assert resp.status_code == 422
        assert resp.json() == {"detail": "launchers.invalid_label"}
        assert client.get(ADD).json()["entries"][0]["label"] == "A"

    # -- S4: the inherited /operator/launch gate ----------------------------

    def test_added_rows_list_in_operator_config_as_identity_only(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        entry_id = client.post(ADD, json={
            "label": "Yolo", "harness": "codex", "options": {"no_prompts": True},
        }).json()["entry"]["id"]
        rows = client.get("/operator/config").json()["launchers"]
        assert rows == [
            {"id": "repo-shell", "label": "Repo shell", "no_prompts": False},
            {"id": "danger-shell", "label": "Danger shell", "no_prompts": True},
            {"id": entry_id, "label": "Yolo", "no_prompts": True},
        ]
        assert "codex" not in json.dumps(rows)

    def test_no_prompts_added_row_inherits_the_operator_launch_gate(self, tmp_path, monkeypatch):
        client, _state, tools = self.make(tmp_path, monkeypatch)
        yolo = client.post(ADD, json={
            "label": "Yolo", "harness": "codex", "options": {"no_prompts": True, "model": "gpt-5.4"},
        }).json()["entry"]["id"]
        plain = client.post(ADD, json={"label": "Plain", "harness": "claude", "options": {}}).json()["entry"]["id"]

        refused = client.post("/operator/launch", json={"id": yolo})
        assert refused.status_code == 409
        assert refused.json() == {"detail": "confirmation_required"}
        assert tools.launches == []

        confirmed = client.post("/operator/launch", json={"id": yolo, "confirm": True})
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["id"] == yolo
        assert tools.launches == [
            ("Yolo", None, "codex --model gpt-5.4 --dangerously-bypass-approvals-and-sandbox")
        ]

        # A plain added row launches exactly like a plain operator row.
        assert client.post("/operator/launch", json={"id": plain}).status_code == 200
        assert tools.launches[-1] == ("Plain", None, "claude")

    def test_tampered_added_row_is_unknown_to_the_launch_route(self, tmp_path, monkeypatch):
        client, state_dir, tools = self.make(tmp_path, monkeypatch)
        entry_id = client.post(ADD, json={"label": "A", "harness": "claude", "options": {}}).json()["entry"]["id"]
        payload = json.loads(_file(state_dir).read_text(encoding="utf-8"))
        payload["entries"][0]["argv"] = ["bash"]
        _write_raw(state_dir, json.dumps(payload))
        resp = client.post("/operator/launch", json={"id": entry_id})
        assert resp.status_code == 404
        assert resp.json() == {"detail": "unknown launcher row"}
        assert tools.launches == []
        assert [row["id"] for row in client.get("/operator/config").json()["launchers"]] == [
            "repo-shell", "danger-shell",
        ]

    # -- S5: audit + launchers.toml immutability -----------------------------

    def test_every_attempt_is_audited_with_lengths_only(self, tmp_path, monkeypatch):
        client, state_dir, _tools = self.make(tmp_path, monkeypatch)
        entry_id = client.post(ADD, json={"label": "Secret label", "harness": "claude",
                                          "options": {"model": "secret-model"}}).json()["entry"]["id"]
        client.post(ADD, json={"label": "Secret label", "harness": "claude",
                              "options": {"model": "secret-model"}})
        client.post(ADD, json={"label": "X", "harness": "bash", "options": {}})
        client.post(ADD, json={"label": "X", "harness": "claude", "options": {"argv": ["rm -rf /"]}})
        client.post(RENAME, json={"id": entry_id, "label": "Another secret"})
        client.post(RENAME, json={"id": entry_id, "label": "bad\nlabel"})
        client.post(REMOVE, json={"id": entry_id})
        client.post(REMOVE, json={"id": entry_id})
        lines = [line for line in audit_lines(state_dir) if line["action"].startswith("launcher.added.")]
        assert [(line["action"], line["detail"]) for line in lines] == [
            ("launcher.added.add", {"outcome": "added", "entry_id": entry_id,
                                    "harness": "claude", "label_len": 12}),
            ("launcher.added.add", {"outcome": "duplicate", "harness": "claude", "label_len": 12}),
            ("launcher.added.add", {"outcome": "unknown_harness", "label_len": 1}),
            ("launcher.added.add", {"outcome": "invalid_options", "harness": "claude", "label_len": 1}),
            ("launcher.added.rename", {"outcome": "renamed", "entry_id": entry_id, "label_len": 14}),
            ("launcher.added.rename", {"outcome": "invalid_label", "entry_id": entry_id, "label_len": 9}),
            ("launcher.added.remove", {"outcome": "removed", "entry_id": entry_id}),
            ("launcher.added.remove", {"outcome": "unknown", "entry_id": entry_id}),
        ]
        raw = (state_dir / "audit.log").read_text(encoding="utf-8")
        assert "Secret" not in raw and "secret-model" not in raw and "rm -rf" not in raw

    def test_audit_metadata_survives_the_none_content_mode(self, tmp_path, monkeypatch):
        client, state_dir, _tools = self.make(tmp_path, monkeypatch, audit_content="none")
        client.post(ADD, json={"label": "Secret label", "harness": "claude", "options": {"model": "m"}})
        line = audit_lines(state_dir)[-1]
        assert line["action"] == "launcher.added.add"
        assert line["detail"] == {
            "outcome": "added", "entry_id": line["detail"]["entry_id"],
            "harness": "claude", "label_len": 12,
        }

    def test_audit_carries_the_paired_device_label(self, tmp_path, monkeypatch):
        tools = LaunchTools()
        monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
        cfg_dir = tmp_path / "operator"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "launchers.toml").write_text(LAUNCHERS_TOML, encoding="utf-8")
        state_dir = tmp_path / "state"
        settings = Settings(**{
            **SETTINGS_KWARGS, "state_dir": str(state_dir),
            "audio_dir": str(tmp_path / "audio"), "allow_any_host": False,
        })
        client = TestClient(create_app(settings=settings,
                                       operator_config=OperatorConfig(config_dir=cfg_dir)),
                            base_url="http://127.0.0.1")
        base = {"host": "127.0.0.1"}
        token = pair_device(client, state_dir, "pixel")
        auth = {**base, "authorization": f"Bearer {token}"}
        # Unpaired: the write route is refused before any audit or store write.
        assert client.post(ADD, json={"label": "A", "harness": "claude", "options": {}},
                           headers=base).status_code == 403
        assert not _file(state_dir).exists()
        resp = client.post(ADD, json={"label": "A", "harness": "claude", "options": {}}, headers=auth)
        assert resp.status_code == 200, resp.text
        entry_id = resp.json()["entry"]["id"]
        client.post(RENAME, json={"id": entry_id, "label": "B"}, headers=auth)
        client.post(REMOVE, json={"id": entry_id}, headers=auth)
        lines = [line for line in audit_lines(state_dir) if line["action"].startswith("launcher.added.")]
        assert [line["device"] for line in lines] == ["pixel", "pixel", "pixel"]
        assert [line["action"] for line in lines] == [
            "launcher.added.add", "launcher.added.rename", "launcher.added.remove",
        ]
        # The read is device-gated too, never exempt.
        assert client.get(ADD, headers=base).status_code == 403
        assert client.get(ADD, headers=auth).status_code == 200

    def test_launchers_toml_is_never_touched_by_the_routes(self, tmp_path, monkeypatch):
        client, _state, _tools = self.make(tmp_path, monkeypatch)
        toml = tmp_path / "operator" / "launchers.toml"
        before = (toml.read_bytes(), toml.stat().st_mtime_ns, _sha(toml))
        entry_id = client.post(ADD, json={"label": "A", "harness": "claude", "options": {}}).json()["entry"]["id"]
        client.get("/operator/config")
        client.post("/operator/launch", json={"id": entry_id})
        client.post(RENAME, json={"id": entry_id, "label": "B"})
        client.get(ADD)
        client.post(REMOVE, json={"id": entry_id})
        client.get("/operator/config")
        assert (toml.read_bytes(), toml.stat().st_mtime_ns, _sha(toml)) == before
        assert [p.name for p in toml.parent.iterdir()] == ["launchers.toml"]

    def test_write_routes_are_writes_and_the_read_is_a_device_gated_read(self):
        for path in (ADD, REMOVE, RENAME):
            assert access.classify("POST", path) == "write"
            assert access.is_device_exempt("POST", path) is False
        assert access.classify("GET", ADD) == "read"
        assert access.is_device_exempt("GET", ADD) is False
        assert access.query_token_allowed("GET", ADD) is False


def test_guard_refuses_unpaired_writes_on_every_added_launcher_route():
    class EnforcedStore:
        def enforced(self):
            return True

        def resolve_status(self, token):
            return "invalid", None

        def peek(self, token):
            return None

        def resolve(self, token):
            return None

    settings = Settings(**{**SETTINGS_KWARGS, "allow_any_host": False})
    for path in (ADD, REMOVE, RENAME):
        assert guard({"host": "127.0.0.1"}, "POST", path, settings, EnforcedStore()) == (
            None, access.DEVICE_NOT_PAIRED,
        )
        assert guard({"host": "node.tail1234.ts.net"}, "POST", path, settings, EnforcedStore()) == (
            None, access.ORIGIN_REQUIRED,
        )
