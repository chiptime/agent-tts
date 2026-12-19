"""Bounded nested repo discovery: ``workspace.list_repos`` (P132-22 S1).

A pane inside a monorepo only sees ITS repo today; Collie discovers
nested repos with hard bounds (depth 1..4 default 2, MAX_REPOS 20,
MAX_WALK_ENTRIES 5000). The walk is BFS over real directories only —
symlinked dirs are never candidates nor descended (PN-33, same
discipline as ``list_tree``), ``IGNORED_DIRS`` are skipped so a decoy
``.git`` under ``node_modules`` is never seen, and every candidate is
verified with ``git rev-parse`` under ``GIT_TIMEOUT_S``.
"""

from __future__ import annotations

import os
import subprocess

from herdr_brain.workspace import (
    DEFAULT_LIST_DEPTH,
    GIT_TIMEOUT_S,
    MAX_LIST_DEPTH,
    MAX_REPOS,
    MAX_WALK_ENTRIES,
    list_repos,
)


def _init_repo(path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-q"], cwd=path, capture_output=True, text=True, check=True
    )


def _touch(path, name="f.txt") -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / name).write_text("x\n", encoding="utf-8")


# ── discovery: 3 nested repos, decoy skipped, root repo as "." ───────────────


def test_s1_finds_three_nested_repos(tmp_path):
    # A monorepo container (not itself a repo) with three repos at
    # depths 1 and 3 — depth counts LEVELS below the root (Collie
    # discoverRepos parity), so the deep one needs depth=3.
    _init_repo(tmp_path / "engine")
    _init_repo(tmp_path / "hosts" / "herdr" / "brain")
    _init_repo(tmp_path / "tts-plugin")
    out = list_repos(str(tmp_path), depth=3)
    assert out["available"] is True
    assert out["error"] is None
    # BFS discovery order: shallower levels first.
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["engine", "tts-plugin", "hosts/herdr/brain"]
    assert out["truncated"] is False


def test_s1_default_depth_two_stops_below_level_two(tmp_path):
    _init_repo(tmp_path / "engine")
    _init_repo(tmp_path / "hosts" / "herdr" / "brain")
    _init_repo(tmp_path / "tts-plugin")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["engine", "tts-plugin"]


def test_s1_skips_decoy_git_under_node_modules(tmp_path):
    _init_repo(tmp_path / "real")
    decoy = tmp_path / "node_modules" / "fakepkg" / ".git"
    decoy.mkdir(parents=True)
    (decoy / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["real"]


def test_s1_root_repo_is_reported_as_dot(tmp_path):
    _init_repo(tmp_path)
    _init_repo(tmp_path / "sub")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == [".", "sub"]


def test_s1_broken_git_dir_is_not_verified(tmp_path):
    # A candidate needs more than a .git entry: a fake .git dir that
    # git refuses must not be reported.
    fake = tmp_path / "fake"
    (fake / ".git").mkdir(parents=True)
    (fake / ".git" / "HEAD").write_text("garbage\n", encoding="utf-8")
    _init_repo(tmp_path / "real")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["real"]


# ── depth clamp 1..4, default 2 ──────────────────────────────────────────────


def test_s1_constants():
    assert DEFAULT_LIST_DEPTH == 2
    assert MAX_LIST_DEPTH == 4
    assert MAX_REPOS == 20
    assert MAX_WALK_ENTRIES == 5000
    assert GIT_TIMEOUT_S == 10.0


def test_s1_depth_clamped_low(tmp_path):
    _init_repo(tmp_path / "a" / "deep")
    out = list_repos(str(tmp_path), depth=0)
    assert [repo["path"] for repo in out["repos"]] == []
    out = list_repos(str(tmp_path), depth=-3)
    assert [repo["path"] for repo in out["repos"]] == []


def test_s1_depth_clamped_high_and_four_finds_deep_repo(tmp_path):
    _init_repo(tmp_path / "a" / "b" / "c" / "deep")
    out = list_repos(str(tmp_path), depth=9)
    assert [repo["path"] for repo in out["repos"]] == ["a/b/c/deep"]
    out = list_repos(str(tmp_path), depth=4)
    assert [repo["path"] for repo in out["repos"]] == ["a/b/c/deep"]
    out = list_repos(str(tmp_path), depth=3)
    assert [repo["path"] for repo in out["repos"]] == []


# ── bounds: MAX_REPOS and MAX_WALK_ENTRIES ───────────────────────────────────


def test_s1_truncated_true_past_20_repos(tmp_path):
    for i in range(MAX_REPOS + 1):
        _init_repo(tmp_path / f"repo_{i:02d}")
    out = list_repos(str(tmp_path))
    assert out["available"] is True
    assert len(out["repos"]) == MAX_REPOS
    assert out["truncated"] is True


def test_s1_exactly_20_repos_is_not_truncated(tmp_path):
    for i in range(MAX_REPOS):
        _init_repo(tmp_path / f"repo_{i:02d}")
    out = list_repos(str(tmp_path))
    assert len(out["repos"]) == MAX_REPOS
    # Nothing was cut: the cap fired only when a 21st repo verifies.
    assert out["truncated"] is False


def test_s1_walk_entry_budget_bounds_the_walk(tmp_path):
    _init_repo(tmp_path / "a_repo")
    noise = tmp_path / "noise"
    noise.mkdir()
    for i in range(MAX_WALK_ENTRIES):
        (noise / f"n_{i:04d}").mkdir()
    out = list_repos(str(tmp_path))
    assert [repo["path"] for repo in out["repos"]] == ["a_repo"]
    assert out["truncated"] is True


# ── symlinks: never candidates, never descended (PN-33) ──────────────────────


def test_s1_symlinked_dir_pointing_outside_is_ignored(tmp_path, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    _init_repo(outside / "hidden")
    _init_repo(tmp_path / "real")
    os.symlink(outside / "hidden", tmp_path / "link")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["real"]


def test_s1_symlink_to_repo_inside_root_is_not_a_candidate(tmp_path):
    _init_repo(tmp_path / "actual")
    os.symlink(tmp_path / "actual", tmp_path / "alias")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["actual"]


def test_s1_repo_below_symlinked_dir_is_not_found(tmp_path, tmp_path_factory):
    # The walk never descends a symlinked dir even when the target is
    # inside the root: outside content can never be reached (PN-33).
    outside = tmp_path_factory.mktemp("holder")
    _init_repo(outside / "moved")
    _init_repo(tmp_path / "real")
    os.symlink(outside, tmp_path / "alias")
    out = list_repos(str(tmp_path))
    paths = [repo["path"] for repo in out["repos"]]
    assert paths == ["real"]


# ── unavailable root: ordinary payload, never raises ─────────────────────────


def test_s1_missing_root_is_unavailable(tmp_path):
    out = list_repos(str(tmp_path / "nope"))
    assert out["available"] is False
    assert out["repos"] == []
    assert "no readable working directory" in out["error"]


def test_s1_empty_root_is_unavailable():
    out = list_repos("")
    assert out["available"] is False


def test_s1_file_root_is_unavailable(tmp_path):
    plain = tmp_path / "plain.txt"
    plain.write_text("x", encoding="utf-8")
    out = list_repos(str(plain))
    assert out["available"] is False


# ── a symlinked repo escaping root is refused when NAMED directly ────────────
# (S1 containment: PN-30/33 intact — the walk never follows symlinks, so a
# linked repo is never discovered; the `?repo=` refusal is covered by the
# /workspace/changes param tests.)
