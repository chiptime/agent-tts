"""Folder store (P132-35a): strings-only favourites (0600 atomic, max 12,
offered-only star) plus roots-bounded ``complete_folders`` /
``browse_folders`` with ONE uniform ``unknown-path`` refusal.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from herdr_brain import folder_store
from herdr_brain.folder_store import (
    MAX_BROWSE,
    MAX_COMPLETE,
    MAX_FAVOURITES,
    FavouritesFullError,
    FolderFavouritesStore,
    FolderUnknownError,
    FolderWriteError,
    UnknownPathError,
    browse_folders,
    complete_folders,
)

# ── helpers ──────────────────────────────────────────────────────────────────


def make_store(tmp_path: Path) -> FolderFavouritesStore:
    return FolderFavouritesStore(tmp_path / "state")


def fav_file(tmp_path: Path) -> Path:
    return tmp_path / "state" / "folder-favourites.json"


def names(answer: dict) -> list:
    return [row["name"] for row in answer["folders"]]


@pytest.fixture
def tree(tmp_path: Path) -> dict:
    """``root/`` with projects, plus ``outside/`` that no root covers."""
    real = tmp_path.resolve()
    root = real / "root"
    outside = real / "outside"
    for sub in ("alpha/.git", "alpine", "beta", ".hidden", "zeta"):
        (root / sub).mkdir(parents=True)
    (root / "file.txt").write_text("x")
    (outside / "secret").mkdir(parents=True)
    (outside / "secret" / "deep").mkdir()
    return {"root": root, "outside": outside, "base": real}


# ── constants ────────────────────────────────────────────────────────────────


def test_constants_match_the_brief():
    assert MAX_FAVOURITES == 12
    assert MAX_COMPLETE == 30
    assert MAX_BROWSE == 200


def test_error_codes_are_the_catalogued_words():
    assert FolderUnknownError.code == "folders.unknown"
    assert FavouritesFullError.code == "favourites_full"
    assert UnknownPathError.code == "unknown-path"
    assert isinstance(FolderUnknownError("x"), folder_store.FolderStoreError)


# ── S1: favourites rules ─────────────────────────────────────────────────────


def test_star_accepts_an_offered_path(tmp_path):
    store = make_store(tmp_path)
    got = store.star("/srv/app", starred=True, offered_paths=["/srv/app", "/srv/x"])
    assert got == ["/srv/app"]
    assert store.list() == ["/srv/app"]
    assert json.loads(fav_file(tmp_path).read_text())["favourites"] == ["/srv/app"]


def test_star_refuses_an_unoffered_path_and_writes_nothing(tmp_path):
    store = make_store(tmp_path)
    with pytest.raises(FolderUnknownError) as err:
        store.star("/etc", starred=True, offered_paths=["/srv/app"])
    assert err.value.code == "folders.unknown"
    assert not fav_file(tmp_path).exists()


def test_star_offered_comparison_ignores_one_trailing_slash(tmp_path):
    store = make_store(tmp_path)
    assert store.star("/srv/app/", starred=True, offered_paths=["/srv/app"]) == ["/srv/app"]


@pytest.mark.parametrize("bad", ["", "a\nb", "x\x00y", "/p" + "a" * 4100, 7, None])
def test_star_refuses_unusable_strings_even_when_offered(tmp_path, bad):
    store = make_store(tmp_path)
    with pytest.raises(FolderUnknownError):
        store.star(bad, starred=True, offered_paths=[bad])
    assert not fav_file(tmp_path).exists()


def test_thirteenth_distinct_favourite_is_refused(tmp_path):
    store = make_store(tmp_path)
    offered = [f"/srv/p{i}" for i in range(13)]
    for path in offered[:12]:
        store.star(path, starred=True, offered_paths=offered)
    with pytest.raises(FavouritesFullError) as err:
        store.star(offered[12], starred=True, offered_paths=offered)
    assert err.value.code == "favourites_full"
    assert store.list() == offered[:12]


def test_restarring_a_favourite_is_idempotent_even_when_full(tmp_path):
    store = make_store(tmp_path)
    offered = [f"/srv/p{i}" for i in range(12)]
    for path in offered:
        store.star(path, starred=True, offered_paths=offered)
    before = fav_file(tmp_path).read_bytes()
    assert store.star("/srv/p3", starred=True, offered_paths=[]) == offered
    assert fav_file(tmp_path).read_bytes() == before


def test_unstar_removes_and_is_idempotent(tmp_path):
    store = make_store(tmp_path)
    offered = ["/a", "/b"]
    store.star("/a", starred=True, offered_paths=offered)
    store.star("/b", starred=True, offered_paths=offered)
    assert store.star("/a", starred=False, offered_paths=[]) == ["/b"]
    assert store.star("/a", starred=False, offered_paths=[]) == ["/b"]
    assert store.list() == ["/b"]


def test_unstar_of_an_absent_path_does_not_create_the_file(tmp_path):
    store = make_store(tmp_path)
    assert store.star("/never", starred=False, offered_paths=[]) == []
    assert not fav_file(tmp_path).exists()


def test_favourites_keep_starred_order(tmp_path):
    store = make_store(tmp_path)
    offered = ["/c", "/a", "/b"]
    for path in offered:
        store.star(path, starred=True, offered_paths=offered)
    assert store.list() == ["/c", "/a", "/b"]


# ── S3: strings-only ─────────────────────────────────────────────────────────


def test_load_and_list_never_touch_the_filesystem_for_stored_paths(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    store.star("/definitely/not/there", starred=True, offered_paths=["/definitely/not/there"])
    seen = []
    real_stat = os.stat
    real_lstat = os.lstat

    def spy_stat(path, *args, **kwargs):
        seen.append(os.fspath(path))
        return real_stat(path, *args, **kwargs)

    def spy_lstat(path, *args, **kwargs):
        seen.append(os.fspath(path))
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", spy_stat)
    monkeypatch.setattr(os, "lstat", spy_lstat)
    monkeypatch.setattr(os.path, "exists", lambda p: seen.append(str(p)) or True)
    monkeypatch.setattr(os.path, "isdir", lambda p: seen.append(str(p)) or True)
    monkeypatch.setattr(os.path, "realpath", lambda p, **k: seen.append(str(p)) or p)
    fresh = make_store(tmp_path)
    assert fresh.load() == ["/definitely/not/there"]
    assert fresh.list() == ["/definitely/not/there"]
    assert not [p for p in seen if "definitely" in p]


def test_star_never_stats_the_starred_path(tmp_path, monkeypatch):
    seen = []
    real_stat = os.stat

    def spy_stat(path, *args, **kwargs):
        seen.append(os.fspath(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", spy_stat)
    store = make_store(tmp_path)
    store.star("/gone/forever", starred=True, offered_paths=["/gone/forever"])
    assert not [p for p in seen if "gone" in p]


# ── S4: 0600 atomic, corrupt-safe ────────────────────────────────────────────


def test_file_is_0600_in_a_0700_dir_with_no_tmp_leftover(tmp_path):
    store = make_store(tmp_path)
    store.star("/a", starred=True, offered_paths=["/a"])
    state = tmp_path / "state"
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    assert stat.S_IMODE(fav_file(tmp_path).stat().st_mode) == 0o600
    assert sorted(p.name for p in state.iterdir()) == ["folder-favourites.json"]


def test_write_uses_atomic_replace(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    calls = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: calls.append((Path(a), Path(b))) or real_replace(a, b))
    store.star("/a", starred=True, offered_paths=["/a"])
    assert len(calls) == 1
    assert calls[0][1] == fav_file(tmp_path)
    assert calls[0][0] != fav_file(tmp_path)


def test_failed_write_raises_leaves_no_tmp_and_keeps_old_content(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    store.star("/a", starred=True, offered_paths=["/a", "/b"])

    def boom(src, dst):
        raise OSError("disk says no")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(FolderWriteError):
        store.star("/b", starred=True, offered_paths=["/a", "/b"])
    monkeypatch.undo()
    assert store.list() == ["/a"]
    assert sorted(p.name for p in (tmp_path / "state").iterdir()) == ["folder-favourites.json"]


@pytest.mark.parametrize(
    "payload",
    [
        "{not json",
        "[]",
        '"a string"',
        "null",
        '{"v": 1}',
        '{"v": 1, "favourites": "nope"}',
        '{"v": 2, "favourites": ["/a"]}',
        "\xff\xfe binary",
    ],
)
def test_corrupt_or_wrong_shape_reads_empty_without_rewriting(tmp_path, payload):
    state = tmp_path / "state"
    state.mkdir()
    target = state / "folder-favourites.json"
    target.write_bytes(payload.encode("latin-1", "replace") if payload.startswith("\xff") else payload.encode())
    before = target.read_bytes()
    store = make_store(tmp_path)
    assert store.load() == []
    assert store.list() == []
    assert store.star("/never", starred=False, offered_paths=[]) == []
    assert target.read_bytes() == before


def test_corrupt_file_recovers_on_the_next_explicit_write(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "folder-favourites.json").write_text("{broken")
    store = make_store(tmp_path)
    assert store.star("/a", starred=True, offered_paths=["/a"]) == ["/a"]
    assert store.list() == ["/a"]


def test_hand_edited_rows_are_coerced_without_touching_the_disk(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    rows = ["/a/", "/a", 7, "", "bad\npath", "/b", None, *[f"/p{i}" for i in range(20)]]
    (state / "folder-favourites.json").write_text(json.dumps({"v": 1, "favourites": rows}))
    got = make_store(tmp_path).list()
    assert got[:2] == ["/a", "/b"]
    assert len(got) == MAX_FAVOURITES
    assert len(set(got)) == len(got)


# ── S2: containment & zero oracle ────────────────────────────────────────────


def refused(call) -> UnknownPathError:
    with pytest.raises(UnknownPathError) as err:
        call()
    assert err.value.code == "unknown-path"
    return err.value


def test_browse_lists_only_directories_with_is_git(tree):
    root = tree["root"]
    got = browse_folders(str(root), [str(root)])
    assert names(got) == ["alpha", "alpine", "beta", "zeta"]
    by_name = {row["name"]: row for row in got["folders"]}
    assert by_name["alpha"]["is_git"] is True
    assert by_name["beta"]["is_git"] is False
    assert by_name["alpha"]["path"] == str(root / "alpha")
    assert got["truncated"] is False
    assert got["path"] == str(root)


def test_browse_hides_dot_folders(tree):
    got = browse_folders(str(tree["root"]), [str(tree["root"])])
    assert ".hidden" not in names(got)


def test_browse_parent_is_none_at_the_root_and_set_below(tree):
    root = tree["root"]
    assert browse_folders(str(root), [str(root)])["parent"] is None
    assert browse_folders(str(root / "alpha"), [str(root)])["parent"] == str(root)


def test_browse_accepts_roots_as_objects_and_pathlikes(tree):
    root = tree["root"]
    assert names(browse_folders(str(root), [SimpleNamespace(path=str(root))]))[0] == "alpha"
    assert names(browse_folders(str(root), [root]))[0] == "alpha"


def test_all_refusals_are_the_same_error(tree):
    root, outside = tree["root"], tree["outside"]
    roots = [str(root)]
    (root / "esc_dir").symlink_to(outside / "secret")
    (root / "esc_file").symlink_to(outside / "secret" / "deep")
    (root / "dangling").symlink_to(tree["base"] / "nowhere")
    cases = [
        str(outside / "secret"),  # exists, outside roots
        str(tree["base"] / "nowhere"),  # missing, outside roots
        str(root / "missing"),  # missing, inside roots
        str(root / "file.txt"),  # a file, not a directory
        str(root / "esc_dir"),  # symlink out of the union
        str(root / "esc_dir" / "deep"),  # below a symlink out
        str(root / "dangling"),
        str(root / ".." / "outside" / "secret"),  # relative escape
        str(root) + "/../outside",
        "relative/path",
        "",
        "~",
        "~/x",
        str(root) + "\x00",
        str(root) + "\n",
        str(root) + "\r/alpha",
        str(root) + "/\x1b[0m",
        "/",
        "/" + "a" * 5000,
    ]
    messages = set()
    for text in cases:
        messages.add(str(refused(lambda t=text: browse_folders(t, roots))))
        # complete lists the folder before the last "/" (the fragment never refuses)
        messages.add(str(refused(lambda t=text: complete_folders(t + "/x", roots))))
    refused(lambda: complete_folders("", roots))
    refused(lambda: complete_folders("relative", roots))
    assert messages == {"unknown-path"}


def test_non_string_input_is_the_same_refusal(tree):
    roots = [str(tree["root"])]
    for bad in (None, 3, b"/x", ["/x"]):
        refused(lambda b=bad: browse_folders(b, roots))
        refused(lambda b=bad: complete_folders(b, roots))


def test_empty_or_unusable_roots_fail_closed(tree):
    root = tree["root"]
    refused(lambda: browse_folders(str(root), []))
    refused(lambda: complete_folders(str(root) + "/", []))
    refused(lambda: browse_folders(str(root), ["", "relative", "/", None]))
    refused(lambda: browse_folders(str(root), [str(tree["base"] / "nope")]))


def test_a_root_of_slash_does_not_open_the_whole_disk(tree):
    refused(lambda: browse_folders(str(tree["outside"]), ["/"]))


def test_browse_never_lists_a_symlink_that_escapes_the_union(tree):
    root, outside = tree["root"], tree["outside"]
    (root / "esc").symlink_to(outside / "secret")
    (root / "inner").symlink_to(root / "beta")
    got = browse_folders(str(root), [str(root)])
    assert "esc" not in names(got)
    assert "inner" in names(got)
    assert {r["name"]: r["path"] for r in got["folders"]}["inner"] == str(root / "inner")


def test_symlink_into_another_root_of_the_union_is_allowed(tree):
    root, outside = tree["root"], tree["outside"]
    (root / "tounion").symlink_to(outside / "secret")
    roots = [str(root), str(outside)]
    assert "tounion" in names(browse_folders(str(root), roots))
    assert names(browse_folders(str(root / "tounion"), roots)) == ["deep"]


def test_browsing_a_symlink_to_a_file_or_dangling_is_refused_and_unlisted(tree):
    root = tree["root"]
    (root / "tofile").symlink_to(root / "file.txt")
    (root / "dangling").symlink_to(tree["base"] / "gone")
    got = browse_folders(str(root), [str(root)])
    assert "tofile" not in names(got)
    assert "dangling" not in names(got)


def test_complete_never_lists_outside_the_union(tree):
    root, outside = tree["root"], tree["outside"]
    (root / "esc").symlink_to(outside / "secret")
    roots = [str(root)]
    refused(lambda: complete_folders(str(root / "esc") + "/", roots))
    refused(lambda: complete_folders(str(outside) + "/se", roots))
    got = complete_folders(str(root) + "/", roots)
    assert "esc" not in names(got)


def test_is_git_never_follows_a_dot_git_symlink(tree, monkeypatch):
    root, outside = tree["root"], tree["outside"]
    (root / "beta" / ".git").symlink_to(outside / "secret")
    (root / "zeta" / ".git").symlink_to(tree["base"] / "nowhere")  # dangling
    real_stat = os.stat
    followed = []

    def spy_stat(path, *args, **kwargs):
        if str(path).endswith("/.git") and kwargs.get("follow_symlinks", True):
            followed.append(str(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", spy_stat)
    got = browse_folders(str(root), [str(root)])
    flags = {r["name"]: r["is_git"] for r in got["folders"]}
    assert flags["beta"] is True and flags["zeta"] is True  # an entry named .git exists
    assert not followed


def test_is_git_for_a_worktree_style_dot_git_file(tree):
    root = tree["root"]
    (root / "beta" / ".git").write_text("gitdir: elsewhere")
    got = browse_folders(str(root), [str(root)])
    assert {r["name"]: r["is_git"] for r in got["folders"]}["beta"] is True


# ── complete ─────────────────────────────────────────────────────────────────


def test_complete_matches_prefix_then_contains_sorted(tree):
    root = tree["root"]
    (root / "my-alp").mkdir()
    got = complete_folders(str(root) + "/al", [str(root)])
    assert names(got) == ["alpha", "alpine", "my-alp"]
    assert got["truncated"] is False
    assert got["folders"][0]["path"] == str(root / "alpha")


def test_complete_with_trailing_slash_lists_the_folder_without_dot_dirs(tree):
    root = tree["root"]
    assert names(complete_folders(str(root) + "/", [str(root)])) == ["alpha", "alpine", "beta", "zeta"]


def test_complete_dot_fragment_includes_hidden_but_never_dot_git(tree):
    root = tree["root"]
    (root / ".git").mkdir()
    got = complete_folders(str(root) + "/.", [str(root)])
    assert names(got) == [".hidden"]


def test_complete_is_case_insensitive(tree):
    root = tree["root"]
    assert names(complete_folders(str(root) + "/AL", [str(root)])) == ["alpha", "alpine"]


def test_complete_of_a_missing_folder_is_the_uniform_refusal(tree):
    root = tree["root"]
    refused(lambda: complete_folders(str(root / "ghost") + "/x", [str(root)]))


def test_complete_has_no_git_bit(tree):
    root = tree["root"]
    assert set(complete_folders(str(root) + "/al", [str(root)])["folders"][0]) == {"name", "path"}


# ── S5: caps ─────────────────────────────────────────────────────────────────


def test_complete_caps_at_30_and_flags_truncated(tmp_path):
    root = tmp_path.resolve() / "many"
    for i in range(MAX_COMPLETE + 5):
        (root / f"proj{i:03d}").mkdir(parents=True)
    got = complete_folders(str(root) + "/proj", [str(root)])
    assert len(got["folders"]) == MAX_COMPLETE
    assert got["truncated"] is True
    assert names(got) == [f"proj{i:03d}" for i in range(MAX_COMPLETE)]


def test_complete_exactly_at_the_cap_is_not_truncated(tmp_path):
    root = tmp_path.resolve() / "many"
    for i in range(MAX_COMPLETE):
        (root / f"proj{i:03d}").mkdir(parents=True)
    got = complete_folders(str(root) + "/", [str(root)])
    assert len(got["folders"]) == MAX_COMPLETE
    assert got["truncated"] is False


def test_browse_caps_at_200_and_flags_truncated(tmp_path):
    root = tmp_path.resolve() / "many"
    for i in range(MAX_BROWSE + 3):
        (root / f"d{i:04d}").mkdir(parents=True)
    got = browse_folders(str(root), [str(root)])
    assert len(got["folders"]) == MAX_BROWSE
    assert got["truncated"] is True
    assert got["folders"][0]["name"] == "d0000"
    assert got["folders"][-1]["name"] == f"d{MAX_BROWSE - 1:04d}"


def test_directory_bomb_stops_the_scan(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "bomb"
    root.mkdir()
    for i in range(12):
        (root / f"f{i}").mkdir()
    monkeypatch.setattr(folder_store, "MAX_SCAN_ENTRIES", 5)
    got = browse_folders(str(root), [str(root)])
    assert got["truncated"] is True
    assert len(got["folders"]) <= 5


def test_matches_scan_bound_flags_truncated(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "bomb"
    root.mkdir()
    for i in range(12):
        (root / f"f{i:02d}").mkdir()
    monkeypatch.setattr(folder_store, "MAX_SCAN_MATCHES", 4)
    got = complete_folders(str(root) + "/f", [str(root)])
    assert got["truncated"] is True
    assert len(got["folders"]) == 4


def test_scandir_failure_is_the_uniform_refusal(tree, monkeypatch):
    def boom(path):
        raise PermissionError("nope")

    monkeypatch.setattr(os, "scandir", boom)
    refused(lambda: browse_folders(str(tree["root"]), [str(tree["root"])]))


def test_trailing_slash_in_browse_path_is_normalised(tree):
    root = tree["root"]
    got = browse_folders(str(root) + "/alpha/", [str(root)])
    assert got["path"] == str(root / "alpha")
    assert got["parent"] == str(root)
