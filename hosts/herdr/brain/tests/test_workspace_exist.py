"""Fail-closed batch existence: ``workspace.existing_paths`` (P132-40 S1-S6).

The base of the future ``POST /workspace/exist`` route (Collie parity,
``bridge/files-view.ts::existingPaths``): a batch existence answer rides
the same containment machinery as every workspace read — shape checks,
realpath containment — and finishes with ONE nofollow ``lstat``. Nothing
is ever opened: 0 bytes read, so an unreadable ``000`` file that passes
``lstat`` still reports existing, and a refused path and an absent one
cannot be told apart.
"""

from __future__ import annotations

import os

import pytest

from herdr_brain.workspace import MAX_EXIST_PATHS, existing_paths


@pytest.fixture
def ws(tmp_path):
    """A small workspace: one file, one subdir with a nested file."""
    root = tmp_path / "ws"
    root.mkdir()
    (root / "b.txt").write_text("b\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    return root


# ── S1: ≤64 paths, dedupe, requested order; >64 raises ValueError ────────────


def test_max_exist_paths_constant_is_64():
    assert MAX_EXIST_PATHS == 64


def test_s1_dedupes_existing_paths_in_requested_order(ws):
    result = existing_paths(
        str(ws),
        ["b.txt", "missing.txt", "b.txt", "src", "src", "nope.txt"],
    )
    assert result == {"exists": ["b.txt", "src"]}


def test_s1_returns_the_exact_requested_relative_strings(ws):
    result = existing_paths(str(ws), ["src/main.py"])
    assert result == {"exists": ["src/main.py"]}


def test_s1_over_limit_raises_valueerror(ws):
    paths = [f"f_{i}.txt" for i in range(MAX_EXIST_PATHS + 1)]
    with pytest.raises(ValueError):
        existing_paths(str(ws), paths)


def test_s1_exactly_at_limit_does_not_raise(ws):
    (ws / "f_0.txt").write_text("x", encoding="utf-8")
    paths = [f"f_{i}.txt" for i in range(MAX_EXIST_PATHS)]
    result = existing_paths(str(ws), paths)
    assert result == {"exists": ["f_0.txt"]}


# ── S2: symlink escape anywhere in the path → absent ─────────────────────────


def test_s2_symlink_to_file_outside_root_is_absent(ws, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret\n", encoding="utf-8")
    os.symlink(outside / "secret.txt", ws / "leak.txt")
    assert existing_paths(str(ws), ["leak.txt"]) == {"exists": []}


def test_s2_symlinked_dir_outside_root_is_absent(ws, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.csv").write_text("1\n", encoding="utf-8")
    os.symlink(outside, ws / "outsidedir")
    assert existing_paths(str(ws), ["outsidedir", "outsidedir/data.csv"]) == {
        "exists": []
    }


# ── S3: bad shapes absent without raising ────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        "../escape.txt",
        "src/../evil.txt",
        "/etc/passwd",
        "",
        "   ",
        "a\x00b",
    ],
)
def test_s3_bad_shape_is_absent_without_raising(ws, bad):
    assert existing_paths(str(ws), [bad]) == {"exists": []}


def test_s3_bad_shapes_mixed_with_good_only_answer_good(ws):
    result = existing_paths(str(ws), ["../x", "b.txt", "/abs", ""])
    assert result == {"exists": ["b.txt"]}


# ── S4: missing/invalid/None root or empty list → clean empty answer ─────────


def test_s4_none_root_is_clean():
    assert existing_paths(None, ["anything.txt"]) == {"exists": []}


def test_s4_nonexistent_root_is_clean(tmp_path):
    assert existing_paths(str(tmp_path / "nope"), ["anything.txt"]) == {
        "exists": []
    }


def test_s4_empty_root_string_is_clean():
    assert existing_paths("", ["anything.txt"]) == {"exists": []}


def test_s4_root_that_is_a_file_is_clean(tmp_path):
    plain = tmp_path / "plain.txt"
    plain.write_text("x", encoding="utf-8")
    assert existing_paths(str(plain), ["plain.txt"]) == {"exists": []}


def test_s4_empty_paths_list_is_clean(ws):
    assert existing_paths(str(ws), []) == {"exists": []}


def test_accepts_path_object_root(ws):
    assert existing_paths(ws, ["b.txt"]) == {"exists": ["b.txt"]}


# ── S5: only regular files/dirs count; final symlink or FIFO absent ──────────


def test_s5_final_symlink_to_inside_target_is_absent(ws):
    (ws / "real.txt").write_text("x", encoding="utf-8")
    os.symlink(ws / "real.txt", ws / "final_link.txt")
    assert existing_paths(str(ws), ["final_link.txt"]) == {"exists": []}


def test_s5_final_symlink_to_dir_inside_is_absent(ws):
    os.symlink(ws / "src", ws / "dir_link")
    assert existing_paths(str(ws), ["dir_link"]) == {"exists": []}


def test_s5_fifo_is_absent(ws):
    os.mkfifo(ws / "pipe")
    assert existing_paths(str(ws), ["pipe"]) == {"exists": []}


def test_s5_regular_file_and_dir_are_present(ws):
    assert existing_paths(str(ws), ["b.txt", "src"]) == {"exists": ["b.txt", "src"]}


# ── S6: 0 bytes read ─────────────────────────────────────────────────────────


def test_s6_never_opens_a_file_open_spy(ws, monkeypatch):
    def _forbidden(*args, **kwargs):
        raise AssertionError("existing_paths must never open() a path")

    monkeypatch.setattr("builtins.open", _forbidden)
    result = existing_paths(str(ws), ["b.txt", "src"])
    assert result == {"exists": ["b.txt", "src"]}


def test_s6_unreadable_file_still_reported_existing(ws):
    target = ws / "locked.txt"
    target.write_text("x", encoding="utf-8")
    os.chmod(target, 0o000)
    try:
        assert existing_paths(str(ws), ["locked.txt"]) == {
            "exists": ["locked.txt"]
        }
    finally:
        os.chmod(target, 0o644)
