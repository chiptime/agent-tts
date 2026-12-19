"""Tests for ``herdr_brain.worktree_service`` (P132-33a, Q18).

Covers the hardened pure worktree engine: read-only ``plan_worktree``
(S1), typed refusals (S2), real worktree creation + half-done ``existed``
recovery (S3), timeout/failure cleanup of only-what-this-call-created
(S4), and the per-target in-flight lock (S5). Real temporary git repos
are built inside pytest's isolated ``tmp_path``; subprocess timeouts and
half-done states are simulated with an injected fake runner (mirroring
the codebase's ``runner`` injection convention).
"""

from __future__ import annotations

import os
import stat
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from herdr_brain import worktree_service as wts
from herdr_brain.worktree_service import (
    branch_slug,
    create_worktree,
    parse_worktree_list,
    plan_worktree,
)


# ── helpers ────────────────────────────────────────────────────────────────


def git(*args: str, cwd) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "git",
            "-c", "user.email=test@example.com",
            "-c", "user.name=test",
            *args,
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def rr(tmp_path) -> SimpleNamespace:
    """A configured root plus a real git repo living inside it."""
    root = tmp_path / "roots" / "main"
    root.mkdir(parents=True)
    repo = root / "proj"
    repo.mkdir()
    assert git("init", "-b", "main", cwd=repo).returncode == 0
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    assert git("add", ".", cwd=repo).returncode == 0
    assert git("commit", "-m", "init", cwd=repo).returncode == 0
    return SimpleNamespace(root=root, repo=repo, roots=[str(root)])


@pytest.fixture(autouse=True)
def sandbox_tmp_prefix(tmp_path, monkeypatch):
    """Point the forbidden-tmp policy at a sandbox prefix.

    pytest's own ``tmp_path`` lives under the real ``/tmp``; the production
    policy refuses ``/tmp`` and ``/var/tmp`` unconditionally (module default
    of ``TMP_FORBIDDEN``). Every test runs against a sandbox prefix instead,
    and ``test_real_tmp_prefix_refused`` pins the production default.
    """
    monkeypatch.setattr(
        wts, "TMP_FORBIDDEN", (str(tmp_path / "forbidden-tmp"),)
    )


@pytest.fixture
def forbidden_tmp(tmp_path) -> Path:
    p = tmp_path / "forbidden-tmp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def sibling_target(repo: Path, slug: str) -> Path:
    """The Q18 (b) sibling target: <repo-parent>/<repo-name>-worktrees/<slug>."""
    return repo.parent / (repo.name + "-worktrees") / slug


def tree_snapshot(base: Path) -> dict:
    """Every path under ``base`` with lstat facts — a full side-effect witness."""
    snap: dict = {}
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        for name in dirnames + filenames:
            p = os.path.join(dirpath, name)
            try:
                st = os.lstat(p)
            except OSError:
                snap[p] = None
                continue
            snap[p] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return snap


def git_state(repo: Path) -> str:
    refs = git("for-each-ref", cwd=repo).stdout
    wts_list = git("worktree", "list", "--porcelain", cwd=repo).stdout
    return refs + wts_list


def _git_tail(argv: list) -> list:
    """The git subcommand tail: everything after the leading ``-c`` pairs."""
    i = 1
    while i < len(argv) and argv[i] == "-c":
        i += 2
    return argv[i:]


def _cp(stdout: str = "", stderr: str = "", returncode: int = 0):
    proc = subprocess.CompletedProcess(args=[], returncode=returncode)
    proc.stdout = stdout
    proc.stderr = stderr
    return proc


def fake_git(handlers, record: list):
    """A subprocess.run-compatible fake.

    ``handlers`` is an ordered list of ``(prefix_tuple, handler)``; the
    handler receives ``(argv, kwargs)`` and returns a CompletedProcess or
    raises (e.g. TimeoutExpired). Unmatched calls run real subprocess.
    """
    def run(argv, **kwargs):
        record.append(list(argv))
        tail = _git_tail(argv)
        for prefix, handler in handlers:
            if tuple(tail[: len(prefix)]) == tuple(prefix):
                out = handler(argv, kwargs)
                if isinstance(out, Exception):
                    raise out
                return out
        return subprocess.run(argv, **kwargs)

    return run


def timeout_exc(argv, kwargs):
    return subprocess.TimeoutExpired(cmd=" ".join(argv), timeout=kwargs.get("timeout"))


def record_calls(runner, record: list):
    def run(argv, **kwargs):
        record.append(list(argv))
        return runner(argv, **kwargs)

    return run


def call_record(record: list) -> list:
    """Just the git tails of every recorded argv."""
    return [_git_tail(a) for a in record]


# ── branch_slug ────────────────────────────────────────────────────────────


class TestBranchSlug:
    def test_matches_collie_slug(self):
        assert branch_slug("feat/x-y") == "feat-x-y"

    def test_lowercases_and_collapses(self):
        assert branch_slug("P132_33A_big") == "p132-33a-big"

    def test_trims_dashes(self):
        assert branch_slug("--odd--branch--") == "odd-branch"

    def test_empty_slug_for_punctuation_only(self):
        assert branch_slug("///") == ""


# ── parse_worktree_list ────────────────────────────────────────────────────


class TestParseWorktreeList:
    def test_basic_block(self):
        blocks = parse_worktree_list(
            "worktree /repo\nHEAD abc123\nbranch refs/heads/main\n\n"
        )
        assert len(blocks) == 1
        assert blocks[0].path == "/repo"
        assert blocks[0].branch == "refs/heads/main"
        assert not (blocks[0].bare or blocks[0].locked or blocks[0].prunable)

    def test_path_with_spaces(self):
        blocks = parse_worktree_list("worktree /some dir with spaces/wt\nbranch refs/heads/x\n\n")
        assert blocks[0].path == "/some dir with spaces/wt"

    def test_flags(self):
        blocks = parse_worktree_list(
            "worktree /a\nbranch refs/heads/x\nlocked reason here\nprunable\n\n"
            "worktree /b\nbare\n\n"
            "worktree /c\ndetached\n\n"
        )
        assert blocks[0].locked is True and blocks[0].prunable is True
        assert blocks[1].bare is True
        assert blocks[2].branch is None

    def test_block_with_unknown_line_dropped(self):
        # A path that held a newline: git repeats the tail as an unknown line.
        blocks = parse_worktree_list(
            "worktree /ok\nbranch refs/heads/x\n\n"
            "worktree /we\nird\nbranch refs/heads/y\n\n"
        )
        assert [b.path for b in blocks] == ["/ok"]


# ── S1: plan_worktree is read-only and computes the Q18 target ─────────────


class TestPlanHappyPaths:
    def test_default_sibling_target(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", roots=rr.roots)
        assert res["ok"] is True
        assert res["reason"] is None
        assert Path(res["repo_root"]) == rr.repo.resolve()
        assert res["current_branch"] == "main"
        assert res["default_branch"] == "main"  # no origin → falls back to current
        assert res["branch"] == "feat/one"
        assert res["slug"] == "feat-one"
        assert res["policy"] == "sibling"
        assert Path(res["target"]) == sibling_target(rr.repo, "feat-one")
        assert res["existed"] is False

    def test_explicit_parent_under_root_policy_root(self, rr, tmp_path):
        extras = rr.root / "extras"
        extras.mkdir()
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(extras), roots=rr.roots)
        assert res["ok"] is True
        assert res["policy"] == "root"
        assert Path(res["target"]) == extras / "feat-one"

    def test_plan_is_read_only(self, rr, tmp_path, forbidden_tmp):
        extras = rr.root / "extras"
        extras.mkdir()
        before_tree = tree_snapshot(tmp_path)
        before_state = git_state(rr.repo)

        results = [
            plan_worktree(str(rr.repo), "feat/one", roots=rr.roots),
            plan_worktree(str(rr.repo), "feat/two", parent=str(extras), roots=rr.roots),
            plan_worktree(str(rr.repo), "feat/one", parent=str(forbidden_tmp / "x"), roots=rr.roots),
            plan_worktree(str(rr.repo), "bad..branch", roots=rr.roots),
        ]
        assert [r["ok"] for r in results] == [True, True, False, False]

        assert tree_snapshot(tmp_path) == before_tree, "plan touched the filesystem"
        assert git_state(rr.repo) == before_state, "plan touched git state"
        assert not sibling_target(rr.repo, "feat-one").exists()
        assert not (extras / "feat-two").exists()

    def test_default_branch_from_origin(self, tmp_path):
        root = tmp_path / "roots" / "main"
        root.mkdir(parents=True)
        seed = tmp_path / "seed"
        seed.mkdir()
        assert git("init", "-b", "main", cwd=seed).returncode == 0
        (seed / "f.txt").write_text("x\n", encoding="utf-8")
        assert git("add", ".", cwd=seed).returncode == 0
        assert git("commit", "-m", "init", cwd=seed).returncode == 0
        bare = tmp_path / "origin.git"
        assert git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path).returncode == 0
        assert git("remote", "add", "origin", str(bare), cwd=seed).returncode == 0
        assert git("push", "-u", "origin", "main", cwd=seed).returncode == 0
        work = root / "cloned"
        assert git("clone", str(bare), str(work), cwd=root).returncode == 0

        res = plan_worktree(str(work), "feat/one", roots=[str(root)])
        assert res["ok"] is True
        assert res["default_branch"] == "main"

    def test_plan_target_already_same_worktree_is_ok(self, rr):
        target = sibling_target(rr.repo, "feat-one")
        target.parent.mkdir(parents=True)
        add = git("worktree", "add", "--quiet", "-b", "feat/one", "--", str(target), cwd=rr.repo)
        assert add.returncode == 0, add.stderr
        res = plan_worktree(str(rr.repo), "feat/one", roots=rr.roots)
        assert res["ok"] is True
        assert res["existed"] is True
        assert Path(res["target"]) == target

    def test_plan_in_reachable_worktree_cwd(self, rr):
        """A cwd inside an existing worktree still resolves a repo + plan."""
        target = sibling_target(rr.repo, "feat-one")
        target.parent.mkdir(parents=True)
        assert git("worktree", "add", "--quiet", "-b", "feat/one", "--", str(target), cwd=rr.repo).returncode == 0
        res = plan_worktree(str(target), "feat/two", roots=rr.roots)
        # repo-parent is the -worktrees dir (inside the root) → sibling allowed
        assert res["ok"] is True
        assert Path(res["repo_root"]) == target.resolve()


class TestPlanFailures:
    def test_non_repo_cwd(self, tmp_path):
        plain = tmp_path / "plain"
        plain.mkdir()
        res = plan_worktree(str(plain), "feat/one", roots=[str(tmp_path)])
        assert res["ok"] is False
        assert res["reason"] == "worktree.repo_unavailable"

    def test_missing_cwd(self):
        res = plan_worktree("/definitely/not/here", "feat/one", roots=[])
        assert res["ok"] is False
        assert res["reason"] == "worktree.repo_unavailable"

    def test_empty_cwd(self):
        res = plan_worktree("", "feat/one", roots=[])
        assert res["ok"] is False
        assert res["reason"] == "worktree.repo_unavailable"

    def test_no_roots_configured_refuses(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", roots=())
        assert res["ok"] is False
        assert res["reason"] == "worktree.folder_outside_roots"

    def test_git_binary_missing(self, rr):
        def no_git(argv, **kwargs):
            raise FileNotFoundError("git missing")

        res = plan_worktree(str(rr.repo), "feat/one", roots=rr.roots, runner=no_git)
        assert res["ok"] is False
        assert res["reason"] == "worktree.repo_unavailable"

    def test_invalid_branch_empty(self, rr):
        assert plan_worktree(str(rr.repo), "", roots=rr.roots)["reason"] == "worktree.invalid_branch"

    def test_invalid_branch_dotdot(self, rr):
        assert plan_worktree(str(rr.repo), "bad..name", roots=rr.roots)["reason"] == "worktree.invalid_branch"

    def test_invalid_branch_leading_dash(self, rr):
        assert plan_worktree(str(rr.repo), "-lead", roots=rr.roots)["reason"] == "worktree.invalid_branch"

    def test_invalid_branch_space(self, rr):
        assert plan_worktree(str(rr.repo), "feat one", roots=rr.roots)["reason"] == "worktree.invalid_branch"

    def test_invalid_branch_non_string(self, rr):
        assert plan_worktree(str(rr.repo), 5, roots=rr.roots)["reason"] == "worktree.invalid_branch"

    def test_invalid_base_unknown_ref(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", base="does-not-exist", roots=rr.roots)
        assert res["ok"] is False
        assert res["reason"] == "worktree.invalid_base"

    def test_invalid_base_leading_dash(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", base="-evil", roots=rr.roots)
        assert res["reason"] == "worktree.invalid_base"

    def test_valid_base_ok(self, rr):
        assert git("branch", "feat/one", cwd=rr.repo).returncode == 0
        res = plan_worktree(str(rr.repo), "feat/two", base="feat/one", roots=rr.roots)
        assert res["ok"] is True
        assert res["base"] == "feat/one"


# ── S2: typed refusals on the folder rule (plan AND create) ────────────────


class TestFolderRefusals:
    def test_dotdot_in_parent_refused_never_resolved(self, rr):
        sneaky = f"{rr.root / 'extras'}/../elsewhere"
        (rr.root / "extras").mkdir()
        res = plan_worktree(str(rr.repo), "feat/one", parent=sneaky, roots=rr.roots)
        assert res["ok"] is False
        assert res["reason"] == "worktree.folder_invalid"
        assert not (rr.root / "elsewhere").exists()

    def test_control_char_in_parent(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", parent=f"{rr.root}/ex\nt", roots=rr.roots)
        assert res["reason"] == "worktree.folder_invalid"

    def test_relative_parent(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", parent="extras", roots=rr.roots)
        assert res["reason"] == "worktree.folder_invalid"

    def test_nonexistent_parent(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(rr.root / "nope"), roots=rr.roots)
        assert res["reason"] == "worktree.folder_missing"

    def test_tmp_parent(self, rr, forbidden_tmp):
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(forbidden_tmp), roots=rr.roots)
        assert res["reason"] == "worktree.folder_tmp"

    def test_forbidden_tmp_child(self, rr, forbidden_tmp):
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(forbidden_tmp / "deep"), roots=rr.roots)
        assert res["reason"] == "worktree.folder_tmp"

    def test_forbidden_tmp_nonexistent_child_still_tmp(self, rr, forbidden_tmp):
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(forbidden_tmp / "brain-wt"), roots=rr.roots)
        assert res["reason"] == "worktree.folder_tmp"

    def test_real_tmp_prefix_refused(self, rr, monkeypatch):
        # The production policy: real /tmp and /var/tmp are never worktree homes.
        monkeypatch.setattr(wts, "TMP_FORBIDDEN", ("/tmp", "/var/tmp"))
        assert plan_worktree(str(rr.repo), "feat/one", parent="/tmp", roots=rr.roots)["reason"] == "worktree.folder_tmp"
        assert plan_worktree(str(rr.repo), "feat/one", parent="/var/tmp", roots=rr.roots)["reason"] == "worktree.folder_tmp"
        assert plan_worktree(str(rr.repo), "feat/one", parent="/var/tmp/brain-wt", roots=rr.roots)["reason"] == "worktree.folder_tmp"

    def test_symlink_parent_escape(self, rr, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        link = rr.root / "link"
        link.symlink_to(outside)
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(link), roots=rr.roots)
        assert res["reason"] == "worktree.folder_link"

    def test_parent_outside_roots(self, rr, tmp_path):
        outsider = tmp_path / "outsider"
        outsider.mkdir()
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(outsider), roots=rr.roots)
        assert res["reason"] == "worktree.folder_outside_roots"

    def test_etc_parent_outside_roots(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", parent="/etc", roots=rr.roots)
        assert res["reason"] == "worktree.folder_outside_roots"

    def test_dot_segment_under_base(self, rr):
        hidden = rr.root / ".hidden"
        hidden.mkdir()
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(hidden), roots=rr.roots)
        assert res["reason"] == "worktree.folder_hidden"

    def test_dot_segment_deeper_under_base(self, rr):
        pair = rr.root / "a" / ".b"
        pair.mkdir(parents=True)
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(pair), roots=rr.roots)
        assert res["reason"] == "worktree.folder_hidden"

    def test_default_target_hidden_repo_parent(self, rr):
        shady = rr.root / ".shady"
        shady.mkdir()
        repo = shady / "proj"
        repo.mkdir()
        assert git("init", "-b", "main", cwd=repo).returncode == 0
        (repo / "f").write_text("x\n", encoding="utf-8")
        assert git("add", ".", cwd=repo).returncode == 0
        assert git("commit", "-m", "i", cwd=repo).returncode == 0
        res = plan_worktree(str(repo), "feat/one", roots=rr.roots)
        assert res["reason"] == "worktree.folder_hidden"

    def test_parent_inside_repo_refused_even_under_root(self, rr):
        pkg = rr.repo / "packages"
        pkg.mkdir()
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(pkg), roots=rr.roots)
        assert res["reason"] == "worktree.folder_in_repo"

    def test_repo_root_itself_as_parent_refused(self, rr):
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(rr.repo), roots=rr.roots)
        assert res["reason"] == "worktree.folder_in_repo"

    def test_foreign_existing_dir_at_target(self, rr):
        extras = rr.root / "extras"
        taken = extras / "feat-one"
        taken.mkdir(parents=True)
        (taken / "data.txt").write_text("not a worktree\n", encoding="utf-8")
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(extras), roots=rr.roots)
        assert res["ok"] is False
        assert res["reason"] == "worktree.target_exists"

    def test_dangling_symlink_at_target_counts_existing(self, rr):
        extras = rr.root / "extras"
        extras.mkdir()
        dangling = extras / "feat-one"
        dangling.symlink_to(rr.root / "nowhere-at-all")
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(extras), roots=rr.roots)
        assert res["ok"] is False
        assert res["reason"] == "worktree.target_exists"

    def test_symlink_to_real_dir_at_target_refused(self, rr):
        extras = rr.root / "extras"
        extras.mkdir()
        realdir = rr.root / "realdir"
        realdir.mkdir()
        (extras / "feat-one").symlink_to(realdir)
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(extras), roots=rr.roots)
        assert res["reason"] == "worktree.target_exists"

    def test_file_at_target(self, rr):
        extras = rr.root / "extras"
        extras.mkdir()
        (extras / "feat-one").write_text("just a file\n", encoding="utf-8")
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(extras), roots=rr.roots)
        assert res["reason"] == "worktree.target_exists"

    def test_worktree_of_another_repo_at_target(self, rr, tmp_path):
        extras = rr.root / "extras"
        extras.mkdir()
        other = tmp_path / "other-repo"
        other.mkdir()
        assert git("init", "-b", "main", cwd=other).returncode == 0
        (other / "f").write_text("x\n", encoding="utf-8")
        assert git("add", ".", cwd=other).returncode == 0
        assert git("commit", "-m", "i", cwd=other).returncode == 0
        foreign = extras / "feat-one"
        add = git("worktree", "add", "--quiet", "-b", "feat/one", "--", str(foreign), cwd=other)
        assert add.returncode == 0, add.stderr
        res = plan_worktree(str(rr.repo), "feat/one", parent=str(extras), roots=rr.roots)
        assert res["ok"] is False
        assert res["reason"] == "worktree.target_exists"

    def test_locked_worktree_at_target(self, rr):
        target = sibling_target(rr.repo, "feat-one")
        target.parent.mkdir(parents=True)
        assert git("worktree", "add", "--quiet", "-b", "feat/one", "--", str(target), cwd=rr.repo).returncode == 0
        assert git("worktree", "lock", str(target), cwd=rr.repo).returncode == 0
        res = plan_worktree(str(rr.repo), "feat/one", roots=rr.roots)
        assert res["ok"] is False
        assert res["reason"] == "worktree.target_exists"
        assert "locked" in res["detail"]

    def test_default_target_refused_when_repo_parent_outside_roots(self, tmp_path):
        repo = tmp_path / "lonely" / "proj"
        repo.mkdir(parents=True)
        assert git("init", "-b", "main", cwd=repo).returncode == 0
        (repo / "f").write_text("x\n", encoding="utf-8")
        assert git("add", ".", cwd=repo).returncode == 0
        assert git("commit", "-m", "i", cwd=repo).returncode == 0
        root = tmp_path / "roots" / "unrelated"
        root.mkdir(parents=True)
        res = plan_worktree(str(repo), "feat/one", roots=[str(root)])
        assert res["ok"] is False
        assert res["reason"] == "worktree.folder_outside_roots"


# ── S3: create_worktree for real + existed recovery ────────────────────────


class TestCreateReal:
    def test_creates_real_worktree(self, rr):
        target = sibling_target(rr.repo, "feat-one")
        res = create_worktree(str(rr.repo), "feat/one", roots=rr.roots)
        assert res["ok"] is True, res
        assert res["existed"] is False
        assert Path(res["target"]) == target
        assert (target / ".git").is_file()
        head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=target)
        assert head.stdout.strip() == "feat/one"
        listing = git("branch", "--list", "feat/one", cwd=rr.repo)
        assert "feat/one" in listing.stdout
        assert target.parent.name == "proj-worktrees"

    def test_create_with_base_branch(self, rr):
        assert git("branch", "feat/base", cwd=rr.repo).returncode == 0
        res = create_worktree(str(rr.repo), "feat/child", base="feat/base", roots=rr.roots)
        assert res["ok"] is True, res
        target = Path(res["target"])
        child_tip = git("rev-parse", "feat/child", cwd=rr.repo).stdout.strip()
        base_tip = git("rev-parse", "feat/base", cwd=rr.repo).stdout.strip()
        assert child_tip == base_tip
        head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=target)
        assert head.stdout.strip() == "feat/child"

    def test_second_call_existed_true_without_re_add(self, rr):
        record: list = []
        first = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, runner=fake_git([], record)
        )
        assert first["ok"] is True and first["existed"] is False
        adds_first = [t for t in call_record(record) if t[:2] == ["worktree", "add"]]
        assert len(adds_first) == 1
        # The add argv is argv-only and guards the path with "--".
        assert "--" in adds_first[0]
        assert adds_first[0][adds_first[0].index("--") + 1] == str(sibling_target(rr.repo, "feat-one"))

        record.clear()
        second = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, runner=fake_git([], record)
        )
        assert second["ok"] is True
        assert second["existed"] is True
        assert not any(
            t[:2] == ["worktree", "add"] for t in call_record(record)
        ), "second call re-ran git worktree add"

    def test_all_calls_argv_only_git(self, rr):
        record: list = []
        create_worktree(str(rr.repo), "feat/one", roots=rr.roots, runner=fake_git([], record))
        for argv in record:
            assert argv[0] == "git"

    def test_create_refuses_when_plan_refuses(self, rr, forbidden_tmp):
        before = git_state(rr.repo)
        cases = [
            dict(parent=str(forbidden_tmp / "x")),
            dict(parent=str(rr.repo / "packages")),
        ]
        (rr.repo / "packages").mkdir()
        for kwargs in cases:
            res = create_worktree(str(rr.repo), "feat/one", roots=rr.roots, **kwargs)
            assert res["ok"] is False
            assert res["reason"] in ("worktree.folder_tmp", "worktree.folder_in_repo")
        assert plan_worktree(str(rr.repo), "bad..b", roots=rr.roots)["reason"] == "worktree.invalid_branch"
        res = create_worktree(str(rr.repo), "bad..b", roots=rr.roots)
        assert res["reason"] == "worktree.invalid_branch"
        assert git_state(rr.repo) == before
        assert not list(rr.repo.parent.glob("proj-worktrees/*"))


# ── S4: timeout / failure cleanup of only what this call created ───────────


class TestTimeoutCleanup:
    def _setup(self, rr):
        target = sibling_target(rr.repo, "feat-one")
        return target

    def test_timeout_cleans_checkout_and_branch(self, rr):
        target = self._setup(rr)
        record: list = []
        handlers = [
            (["worktree", "add"], timeout_exc),
            (["worktree", "remove"], lambda a, k: _cp()),
            (["branch"], lambda a, k: _cp()),
        ]
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, timeout_s=0.5,
            runner=fake_git(handlers, record),
        )
        assert res["ok"] is False
        assert res["reason"] == "worktree.create_failed"
        assert "removed" in res["detail"]
        tails = call_record(record)
        assert ["worktree", "remove", "--force", "--force", "--", str(target)] in tails
        assert ["branch", "-D", "--", "feat/one"] in tails
        # Nothing real was ever created (fake answered add/remove).
        assert not target.exists()
        assert git("branch", "--list", "feat/one", cwd=rr.repo).stdout.strip() == ""

    def test_timeout_never_deletes_preexisting_directory(self, rr):
        target = self._setup(rr)
        created_mid_call = []

        def hijack_list(argv, kwargs):
            # Simulate the target appearing between validation and add (TOCTOU).
            target.mkdir(parents=True, exist_ok=True)
            created_mid_call.append(True)
            return subprocess.run(argv, **kwargs)

        record: list = []
        handlers = [
            (["worktree", "list"], hijack_list),
            (["worktree", "add"], timeout_exc),
        ]
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, timeout_s=0.5,
            runner=fake_git(handlers, record),
        )
        assert res["ok"] is False
        assert created_mid_call
        tails = call_record(record)
        assert not any(t[:2] == ["worktree", "remove"] for t in tails), "removed a pre-existing dir"
        assert not any(t[:1] == ["branch"] for t in tails)
        assert target.is_dir(), "pre-existing directory was deleted"
        target.rmdir()

    def test_timeout_remove_failure_reports_and_skips_branch_delete(self, rr):
        target = self._setup(rr)
        record: list = []
        handlers = [
            (["worktree", "add"], timeout_exc),
            (["worktree", "remove"], lambda a, k: _cp(stderr="error: unable to remove", returncode=1)),
            (["branch"], lambda a, k: _cp()),
        ]
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, timeout_s=0.5,
            runner=fake_git(handlers, record),
        )
        assert res["ok"] is False
        assert "could not be removed" in res["detail"]
        tails = call_record(record)
        assert not any(t[:1] == ["branch"] for t in tails)

    def test_timeout_branch_delete_failure_reports_branch_left(self, rr):
        target = self._setup(rr)
        record: list = []
        handlers = [
            (["worktree", "add"], timeout_exc),
            (["worktree", "remove"], lambda a, k: _cp()),
            (["branch"], lambda a, k: _cp(returncode=1, stderr="error: branch not found")),
        ]
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, timeout_s=0.5,
            runner=fake_git(handlers, record),
        )
        assert res["ok"] is False
        assert "branch" in res["detail"] and "stayed" in res["detail"]

    def test_failed_add_cleans_locked_half_done(self, rr):
        target = self._setup(rr)
        porcelain_locked = f"worktree {target}\nbranch refs/heads/feat/one\nlocked\n\n"
        list_calls = []

        def list_handler(argv, kwargs):
            list_calls.append(True)
            if len(list_calls) == 1:
                return _cp()  # pre-add match: absent
            return _cp(stdout=porcelain_locked)  # post-failure match: locked half-done

        record: list = []
        handlers = [
            (["worktree", "add"], lambda a, k: _cp(returncode=128, stderr="fatal: could not checkout")),
            (["worktree", "list"], list_handler),
            (["worktree", "remove"], lambda a, k: _cp()),
            (["branch"], lambda a, k: _cp()),
        ]
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots,
            runner=fake_git(handlers, record),
        )
        assert res["ok"] is False
        assert res["reason"] == "worktree.create_failed"
        assert "removed" in res["detail"]
        tails = call_record(record)
        assert ["worktree", "remove", "--force", "--force", "--", str(target)] in tails
        assert ["branch", "-D", "--", "feat/one"] in tails

    def test_failed_add_without_half_done_reports_git_error(self, rr):
        record: list = []
        handlers = [
            (["worktree", "add"], lambda a, k: _cp(returncode=128, stderr="fatal: a branch named feat/one already exists\n")),
        ]
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots,
            runner=fake_git(handlers, record),
        )
        assert res["ok"] is False
        assert "already exists" in res["detail"]
        tails = call_record(record)
        assert not any(t[:2] == ["worktree", "remove"] for t in tails)


# ── S5: per-target in-flight lock ──────────────────────────────────────────


class TestInFlightLock:
    def test_waiter_returns_first_outcome_when_target_absent(self, rr):
        target = sibling_target(rr.repo, "feat-one")
        slot = wts._Slot()
        wts._IN_FLIGHT[str(target)] = slot
        try:
            timer = threading.Timer(
                0.3,
                lambda: (
                    setattr(slot, "outcome", {"ok": False, "reason": wts.CREATE_FAILED, "detail": "boom"}),
                    slot.event.set(),
                ),
            )
            timer.start()
            res = create_worktree(str(rr.repo), "feat/one", roots=rr.roots)
            assert res["ok"] is False
            assert res["detail"] == "boom"
        finally:
            wts._IN_FLIGHT.pop(str(target), None)
            slot.event.set()
        assert str(target) not in wts._IN_FLIGHT

    def test_concurrent_creates_serialize_second_existed(self, rr):
        target = sibling_target(rr.repo, "feat-one")
        started = threading.Event()

        def slow_add(argv, **kwargs):
            if _git_tail(argv)[:2] == ["worktree", "add"]:
                started.set()
                time.sleep(0.5)
            return subprocess.run(argv, **kwargs)

        results: dict = {}

        def worker_a():
            results["a"] = create_worktree(str(rr.repo), "feat/one", roots=rr.roots, runner=slow_add)

        a = threading.Thread(target=worker_a)
        a.start()
        # Wait until A actually holds the in-flight slot, then start B.
        deadline = time.time() + 10
        while str(target) not in wts._IN_FLIGHT and time.time() < deadline:
            time.sleep(0.02)
        assert str(target) in wts._IN_FLIGHT, "A never claimed the slot"

        b_started = time.time()

        def worker_b():
            results["b"] = create_worktree(str(rr.repo), "feat/one", roots=rr.roots)

        b = threading.Thread(target=worker_b)
        b.start()
        a.join(timeout=30)
        b.join(timeout=30)
        assert not a.is_alive() and not b.is_alive()

        assert results["a"]["ok"] is True and results["a"]["existed"] is False
        assert results["b"]["ok"] is True, results["b"]
        assert results["b"]["existed"] is True
        listing = git("worktree", "list", "--porcelain", cwd=rr.repo).stdout
        assert listing.count(f"worktree {target}") == 1
        assert str(target) not in wts._IN_FLIGHT

    def test_slot_released_after_internal_failure(self, rr):
        record: list = []
        handlers = [
            (["worktree", "add"], lambda a, k: (_ for _ in ()).throw(OSError("disk gone"))),
        ]
        target = sibling_target(rr.repo, "feat-one")
        res = create_worktree(
            str(rr.repo), "feat/one", roots=rr.roots, runner=fake_git(handlers, record)
        )
        assert res["ok"] is False
        assert str(target) not in wts._IN_FLIGHT
        # A retry with a working git now succeeds cleanly.
        retry = create_worktree(str(rr.repo), "feat/one", roots=rr.roots)
        assert retry["ok"] is True, retry
