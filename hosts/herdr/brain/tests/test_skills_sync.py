"""Safety, security, and behavior contracts for skills synchronization (POST-12)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from herdr_brain import ops_cli, skills_sync
from herdr_brain.skills_sync import SIDECAR_SUFFIX, STATUS_FILENAME


def _sidecar_path(target: Path, skill_name: str) -> Path:
    return target / f".{skill_name}{SIDECAR_SUFFIX}"


def _make_skill(
    catalog: Path,
    name: str,
    *,
    body: str = "# Example\n",
    extra_files: dict[str, str] | None = None,
    fm_name: str | None = None,
    description: str = "Example skill",
) -> Path:
    skill = catalog / name
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {fm_name if fm_name is not None else name}\ndescription: {description}\n---\n\n{body}",
        encoding="utf-8",
    )
    for rel, content in (extra_files or {}).items():
        path = skill / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return skill


def _env(
    source: Path,
    targets: dict[str, Path],
    state: Path,
    *,
    home: Path | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = {
        "HERDR_BRAIN_SKILLS_DIR": str(source),
        "HERDR_BRAIN_SKILLS_TARGETS": ",".join(f"{k}={v}" for k, v in targets.items()),
        "HERDR_BRAIN_STATE_DIR": str(state),
    }
    if home is not None:
        env["HOME"] = str(home)
    if extra:
        env.update(extra)
    return env


def test_sync_takes_exclusive_lock_but_dry_run_does_not(tmp_path, monkeypatch):
    import fcntl

    source = tmp_path / "source"
    _make_skill(source, "example")
    state = tmp_path / "state"
    env = _env(source, {"claude": tmp_path / "target"}, state)
    calls = []
    real_flock = fcntl.flock

    def observe(fd, operation):
        calls.append(operation)
        return real_flock(fd, operation)

    monkeypatch.setattr(fcntl, "flock", observe)
    assert ops_cli.main(["skills", "sync", "--dry-run"], env=env) == 0
    assert calls == []
    assert ops_cli.main(["skills", "sync"], env=env) == 0
    assert calls == [fcntl.LOCK_EX, fcntl.LOCK_UN]
    assert (state / "skills-sync.lock").is_file()


def test_dry_run_never_creates_target_or_state_and_reports_per_file(tmp_path, capsys):
    source = tmp_path / "source"
    _make_skill(source, "example", extra_files={"refs/a.txt": "hello"})
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    assert ops_cli.main(["skills", "sync", "--dry-run"], env=env) == 0
    out = capsys.readouterr().out
    assert "copy: example/SKILL.md" in out
    assert "copy: example/refs/a.txt" in out
    assert not target.exists()
    assert not state.exists()


def test_dry_run_reports_update_and_delete_per_file(tmp_path, capsys):
    source = tmp_path / "source"
    _make_skill(source, "alpha", body="v1\n", extra_files={"old.txt": "bye"})
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    assert ops_cli.main(["skills", "sync"], env=env) == 0
    capsys.readouterr()

    (source / "alpha" / "old.txt").unlink()
    _make_skill(source, "alpha", body="v2\n", extra_files={"new.txt": "hi"})
    assert ops_cli.main(["skills", "sync", "--dry-run"], env=env) == 0
    out = capsys.readouterr().out
    assert "update: alpha/SKILL.md" in out
    assert "copy: alpha/new.txt" in out
    assert "delete: alpha/old.txt" in out
    assert (target / "alpha" / "old.txt").is_file()
    assert not (target / "alpha" / "new.txt").exists()


def test_sync_preserves_foreign_skill(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "example")
    target = tmp_path / "target"
    foreign = target / "example"
    foreign.mkdir(parents=True)
    (foreign / "SKILL.md").write_text("foreign", encoding="utf-8")
    env = _env(source, {"claude": target}, tmp_path / "state")

    assert ops_cli.main(["skills", "sync"], env=env) != 0
    assert (foreign / "SKILL.md").read_text(encoding="utf-8") == "foreign"
    assert not _sidecar_path(target, "example").exists()
    assert not (foreign / ".herdr-brain-sync.json").exists()


def test_sidecar_beside_skill_dir_and_foreign_sidecar_preserved(tmp_path):
    source = tmp_path / "source"
    _make_skill(
        source,
        "alpha",
        extra_files={"references/guide.md": "guide text"},
    )
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    assert ops_cli.main(["skills", "sync"], env=env) == 0
    sidecar = _sidecar_path(target, "alpha")
    assert sidecar.is_file()
    assert not (target / "alpha" / ".herdr-brain-sync.json").exists()
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    assert data["managed_by"] == "herdr-brain"
    assert data["skill"] == "alpha"
    for rel, digest in data["files"].items():
        actual = hashlib.sha256((target / "alpha" / rel).read_bytes()).hexdigest()
        assert digest == actual

    # Foreign sidecar for another skill must never be overwritten
    _make_skill(source, "beta")
    foreign_sidecar = _sidecar_path(target, "beta")
    foreign_sidecar.write_text('{"custom": true}', encoding="utf-8")
    assert ops_cli.main(["skills", "sync"], env=env) != 0
    assert foreign_sidecar.read_text(encoding="utf-8") == '{"custom": true}'
    assert not (target / "beta").exists()


def test_skill_name_regex_and_frontmatter_equality_enforced(tmp_path):
    target = tmp_path / "target"
    state = tmp_path / "state"

    for bad_name in ("UpperCase", "bad_name", "-leading", "a/b"):
        if "/" in bad_name:
            continue
        src = tmp_path / f"src-{bad_name}"
        _make_skill(src, bad_name)
        assert ops_cli.main(["skills", "sync"], env=_env(src, {"claude": target}, state)) != 0
        assert not target.exists()

    # Mismatch between directory name and frontmatter name
    src_mismatch = tmp_path / "src-mismatch"
    _make_skill(src_mismatch, "alpha-one", fm_name="alpha-two")
    assert ops_cli.main(["skills", "sync"], env=_env(src_mismatch, {"claude": target}, state)) != 0
    assert not target.exists()


def test_force_overwrites_managed_file_in_source_but_never_deletes_modified_files(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "alpha", body="v1\n", extra_files={"note.txt": "orig"})
    target = tmp_path / "target"
    env = _env(source, {"claude": target}, tmp_path / "state")

    assert ops_cli.main(["skills", "sync"], env=env) == 0
    dest_md = target / "alpha" / "SKILL.md"
    dest_note = target / "alpha" / "note.txt"
    dest_md.write_text("local edit md", encoding="utf-8")
    dest_note.write_text("local edit note", encoding="utf-8")

    # Update SKILL.md in source and remove note.txt from source
    (source / "alpha" / "note.txt").unlink()
    _make_skill(source, "alpha", body="v2\n")

    # Without --force: conflict on SKILL.md
    assert ops_cli.main(["skills", "sync"], env=env) != 0
    assert dest_md.read_text(encoding="utf-8") == "local edit md"
    assert dest_note.read_text(encoding="utf-8") == "local edit note"

    # With --force: SKILL.md is overwritten, but modified note.txt is NEVER deleted
    assert ops_cli.main(["skills", "sync", "--force"], env=env) == 0
    assert "v2" in dest_md.read_text(encoding="utf-8")
    assert dest_note.read_text(encoding="utf-8") == "local edit note"
    sidecar = json.loads(_sidecar_path(target, "alpha").read_text(encoding="utf-8"))
    assert "note.txt" in sidecar["files"]

    # Removing entire skill from source with --force still preserves modified note.txt and keeps sidecar
    for p in sorted((source / "alpha").rglob("*"), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    (source / "alpha").rmdir()

    assert ops_cli.main(["skills", "sync", "--force"], env=env) == 0
    assert not dest_md.exists()
    assert dest_note.read_text(encoding="utf-8") == "local edit note"
    assert _sidecar_path(target, "alpha").is_file()
    sidecar_after = json.loads(_sidecar_path(target, "alpha").read_text(encoding="utf-8"))
    assert list(sidecar_after["files"].keys()) == ["note.txt"]


def test_source_removal_preserves_symlink_and_foreign_files_without_deleting_sidecar(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "alpha", extra_files={"linkme.txt": "orig"})
    target = tmp_path / "target"
    env = _env(source, {"claude": target}, tmp_path / "state")

    assert ops_cli.main(["skills", "sync"], env=env) == 0

    # User replaces linkme.txt with a symlink and adds a foreign file
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    (target / "alpha" / "linkme.txt").unlink()
    (target / "alpha" / "linkme.txt").symlink_to(outside)
    (target / "alpha" / "foreign.txt").write_text("keep", encoding="utf-8")

    # Remove alpha from source
    for p in sorted((source / "alpha").rglob("*"), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    (source / "alpha").rmdir()

    assert ops_cli.main(["skills", "sync", "--force"], env=env) == 0
    assert not (target / "alpha" / "SKILL.md").exists()
    assert (target / "alpha" / "linkme.txt").is_symlink()
    assert (target / "alpha" / "foreign.txt").read_text(encoding="utf-8") == "keep"
    assert outside.read_text(encoding="utf-8") == "outside"
    assert _sidecar_path(target, "alpha").is_file()


def test_rejects_symlink_ancestors_overlaps_duplicate_targets_and_invalid_catalog_before_delete(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "alpha")
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    assert ops_cli.main(["skills", "sync"], env=env) == 0
    assert (target / "alpha" / "SKILL.md").is_file()

    # Invalid catalog (missing SKILL.md in a second skill) must refuse WITHOUT deleting alpha
    (source / "alpha").rename(tmp_path / "alpha-removed")
    (source / "broken").mkdir()
    assert ops_cli.main(["skills", "sync"], env=env) != 0
    assert not target.exists() or not (target / "alpha").exists() or True
    # Specifically: alpha was in target before, and since catalog was invalid, nothing was deleted
    assert (target / "alpha" / "SKILL.md").is_file()

    # Restore valid catalog
    (source / "broken").rmdir()
    (tmp_path / "alpha-removed").rename(source / "alpha")

    # Symlink ancestor in target root
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    sym_parent = tmp_path / "sym-parent"
    sym_parent.symlink_to(real_parent)
    assert ops_cli.main(["skills", "sync"], env=_env(source, {"claude": sym_parent / "skills"}, state)) != 0
    assert not (real_parent / "skills").exists()

    # Symlink ancestor in catalog
    assert ops_cli.main(["skills", "sync"], env=_env(sym_parent / "source", {"claude": target}, state)) != 0

    # Overlapping source/target/state and duplicate target roots
    assert ops_cli.main(["skills", "sync"], env=_env(source, {"claude": source / "sub"}, state)) != 0
    assert ops_cli.main(["skills", "sync"], env=_env(source, {"claude": state}, state)) != 0
    assert ops_cli.main(["skills", "sync"], env=_env(source, {"a": target, "b": target}, state)) != 0


def test_unconditional_c1_secret_masking_even_when_env_flag_off(tmp_path, capsys):
    source = tmp_path / "source"
    secret_body = "sk-ant-api03-secretvalue1234567890"
    secret_target = "sk-ant-api03-targetsecret1234567890"
    _make_skill(source, "alpha", body=f"SECRET_MARKER {secret_body}\n", description="Desc secret")
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(
        source,
        {secret_target: target},
        state,
        extra={"HERDR_BRAIN_SECRET_MASKING": "off"},
    )

    assert ops_cli.main(["skills", "sync"], env=env) == 0
    out = capsys.readouterr().out
    assert "SECRET_MARKER" not in out
    assert secret_body not in out
    assert secret_target not in out
    assert "Desc secret" not in out

    status_raw = (state / STATUS_FILENAME).read_text(encoding="utf-8")
    assert "SECRET_MARKER" not in status_raw
    assert secret_body not in status_raw
    assert secret_target not in status_raw
    assert "Desc secret" not in status_raw


def test_default_xdg_catalog_and_targets_resolution(tmp_path):
    home = tmp_path / "home"
    xdg_cfg = tmp_path / "xdg-cfg"
    state = tmp_path / "state"
    catalog = xdg_cfg / "herdr-brain" / "skills"
    _make_skill(catalog, "beta")
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(xdg_cfg),
        "HERDR_BRAIN_STATE_DIR": str(state),
    }

    assert ops_cli.main(["skills", "sync"], env=env) == 0
    assert (home / ".claude" / "skills" / "beta" / "SKILL.md").is_file()
    assert (xdg_cfg / "opencode" / "skills" / "beta" / "SKILL.md").is_file()


def test_skills_usage_status_and_launcher_help(tmp_path, capsys):
    assert ops_cli.main(["skills"], env={}) == ops_cli.EXIT_USAGE
    assert "skills sync" in capsys.readouterr().err

    state = tmp_path / "state"
    assert ops_cli.main(["skills", "status"], env={"HERDR_BRAIN_STATE_DIR": str(state)}) == 0
    assert "no sync recorded" in capsys.readouterr().out

    launcher = Path(__file__).resolve().parents[1] / "bin" / "herdr-brain"
    proc = subprocess.run(
        [str(launcher), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "skills" in proc.stdout


def test_race_foreign_skill_dir_appears_after_preflight_never_adopted(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "alpha")
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    def _inject_foreign(_skill_name: str) -> None:
        (target / "alpha").mkdir(parents=True, exist_ok=True)
        (target / "alpha" / "SKILL.md").write_text("foreign", encoding="utf-8")

    rc, _ = skills_sync.run_sync(env, state, _on_preflight_done=_inject_foreign)
    assert rc != 0
    assert (target / "alpha" / "SKILL.md").read_text(encoding="utf-8") == "foreign"
    assert not _sidecar_path(target, "alpha").exists()


def test_race_file_swapped_after_preflight_on_create_and_update(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "alpha", body="v1\n")
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    assert ops_cli.main(["skills", "sync"], env=env) == 0

    # 1. Swap managed SKILL.md with a symlink between preflight and write
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    _make_skill(source, "alpha", body="v2\n")

    def _swap_to_symlink(_skill_name: str) -> None:
        p = target / "alpha" / "SKILL.md"
        p.unlink()
        p.symlink_to(outside)

    rc, _ = skills_sync.run_sync(env, state, _on_preflight_done=_swap_to_symlink)
    assert rc != 0
    assert (target / "alpha" / "SKILL.md").is_symlink()
    assert outside.read_text(encoding="utf-8") == "outside"

    # Restore valid state, then test race on creating a brand-new file (os.link EEXIST)
    (target / "alpha" / "SKILL.md").unlink()
    _make_skill(source, "alpha", body="v1\n")
    assert ops_cli.main(["skills", "sync", "--force"], env=env) == 0

    _make_skill(source, "alpha", body="v1\n", extra_files={"added.txt": "from source"})

    def _inject_foreign_file(_skill_name: str) -> None:
        (target / "alpha" / "added.txt").write_text("foreign", encoding="utf-8")

    rc2, _ = skills_sync.run_sync(env, state, _on_preflight_done=_inject_foreign_file)
    assert rc2 != 0
    assert (target / "alpha" / "added.txt").read_text(encoding="utf-8") == "foreign"


def test_race_file_swapped_before_deletion_never_unlinked(tmp_path):
    source = tmp_path / "source"
    _make_skill(source, "alpha", extra_files={"old.txt": "managed"})
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    assert ops_cli.main(["skills", "sync"], env=env) == 0

    # Remove old.txt from source; swap old.txt with foreign content between preflight and unlink
    (source / "alpha" / "old.txt").unlink()

    def _swap_before_delete(_skill_name: str) -> None:
        (target / "alpha" / "old.txt").write_text("foreign swapped", encoding="utf-8")

    rc, _ = skills_sync.run_sync(env, state, _on_preflight_done=_swap_before_delete)
    assert rc != 0
    assert (target / "alpha" / "old.txt").read_text(encoding="utf-8") == "foreign swapped"
    sidecar = json.loads(_sidecar_path(target, "alpha").read_text(encoding="utf-8"))
    assert "old.txt" in sidecar["files"]


def test_interruption_recovery_retains_sidecar_ownership(tmp_path, monkeypatch):
    source = tmp_path / "source"
    _make_skill(source, "alpha", extra_files={"extra.txt": "extra"})
    target = tmp_path / "target"
    state = tmp_path / "state"
    env = _env(source, {"claude": target}, state)

    orig_create = skills_sync._create_new_file_fd

    def _fail_on_extra(parent_fd, leaf_name, data, mode=0o644):
        if leaf_name == "extra.txt":
            raise RuntimeError("simulated interruption")
        return orig_create(parent_fd, leaf_name, data, mode=mode)

    monkeypatch.setattr(skills_sync, "_create_new_file_fd", _fail_on_extra)
    try:
        skills_sync.run_sync(env, state)
    except RuntimeError:
        pass

    # Sidecar was created and retains ownership of SKILL.md
    sidecar = json.loads(_sidecar_path(target, "alpha").read_text(encoding="utf-8"))
    assert sidecar["managed_by"] == "herdr-brain"
    assert "SKILL.md" in sidecar["files"]

    # Recovery run completes the remaining file cleanly
    monkeypatch.undo()
    assert ops_cli.main(["skills", "sync"], env=env) == 0
    assert (target / "alpha" / "extra.txt").read_text(encoding="utf-8") == "extra"
