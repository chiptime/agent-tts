"""Hardened, self-contained git worktree engine (P132-33a, Q18).

Two entry points, both payload dicts that NEVER raise and never touch
``server.py`` wiring (route registration lands in P132-33b):

- :func:`plan_worktree` is 100% read-only. It resolves the git repo,
  validates the branch, computes the target folder and either returns
  repo metadata plus the target path or a typed refusal reason. It never
  creates a directory, a branch, or any git state — the tree and the
  refs are byte-identical before and after a plan.
- :func:`create_worktree` re-runs ALL of the plan's validation and then,
  and only then, runs ``git worktree add``. It holds a per-target
  in-flight lock, recovers a half-done create (``existed: True``), and
  cleans up a timed-out or half-registered add — but only the checkout
  and branch THIS call created, never a pre-existing folder or branch.

The Q18 Brain-native folder policy (stricter than Collie's): the target
is allowed ONLY under

  (a) an existing configured root in ``roots``, or
  (b) ``<repo-parent>/<repo-name>-worktrees/<slug>`` where
      ``<repo-parent>`` is inside a configured root

(the CodeGraph sibling pattern). ``/tmp`` and ``/var/tmp`` are never
worktree homes (:data:`TMP_FORBIDDEN`).

Refusals are typed, in order, and fail closed:

- the string itself: control characters, ``..`` segments (refused,
  never resolved), non-absolute parents, oversized input
  (``worktree.folder_invalid``);
- the forbidden prefixes (``worktree.folder_tmp``);
- existence: missing parent (``worktree.folder_missing``), symlink
  escape in the parent chain (``worktree.folder_link``), dot-segments
  below the allowed base (``worktree.folder_hidden``);
- containment: outside ``(a) ∪ (b)`` (``worktree.folder_outside_roots``),
  inside the repo itself (``worktree.folder_in_repo``);
- the target: an existing foreign directory, a file, a dangling or
  regular symlink (``worktree.target_exists`` — ``os.lstat``, so a
  dangling link counts as existing), or an existing git worktree in any
  other state (another branch, locked, prunable, bare, main);
- names: invalid branch (``worktree.invalid_branch`` via ``git
  check-ref-format --branch``), invalid base ref
  (``worktree.invalid_base``), unreadable repo
  (``worktree.repo_unavailable``).

Git is reached argv-only (``shell=False``, ``--`` before paths, bounded
timeouts, hook/credential/transport hardening, scrubbed ``GIT_*``
environment) — a path is a value, never part of a shell line. The
branch and base are validated before they ever touch an argv.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

# ── typed refusal reasons ──────────────────────────────────────────────────

REPO_UNAVAILABLE = "worktree.repo_unavailable"
INVALID_BRANCH = "worktree.invalid_branch"
INVALID_BASE = "worktree.invalid_base"
FOLDER_INVALID = "worktree.folder_invalid"
FOLDER_MISSING = "worktree.folder_missing"
FOLDER_LINK = "worktree.folder_link"
FOLDER_TMP = "worktree.folder_tmp"
FOLDER_HIDDEN = "worktree.folder_hidden"
FOLDER_IN_REPO = "worktree.folder_in_repo"
FOLDER_OUTSIDE_ROOTS = "worktree.folder_outside_roots"
TARGET_EXISTS = "worktree.target_exists"
CREATE_FAILED = "worktree.create_failed"

# ── budgets ────────────────────────────────────────────────────────────────

#: Bounded timeout for one read-only git call (repo resolve, ref checks).
GIT_READ_TIMEOUT_S = 10.0

#: Bounded timeout for the ``worktree list`` read before an add.
WORKTREE_LIST_TIMEOUT_S = 10.0

#: How long one ``git worktree add`` may run (a large checkout writes
#: many files). Tests shorten it via ``timeout_s``.
WORKTREE_ADD_TIMEOUT_S = 60.0

#: Bounded timeout for the cleanup of a checkout a failed add left.
WORKTREE_CLEANUP_TIMEOUT_S = 15.0

#: Longest parent folder string accepted (Linux's ``PATH_MAX``).
MAX_PARENT_CHARS = 4096

#: Longest branch name accepted (a ref is not a folder name contest).
MAX_BRANCH_CHARS = 200

#: Prefixes that are never worktree homes, whatever the roots say.
TMP_FORBIDDEN: Tuple[str, ...] = ("/tmp", "/var/tmp")

# ── git hardening ──────────────────────────────────────────────────────────

# argv-only, no hooks, no credential helper, no auto-gc mid-add.
_GIT_HARDENING: Tuple[str, ...] = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "credential.helper=",
    "-c", "gc.auto=0",
)

#: A ref-shape guard for the ``base`` argument before git ever sees it.
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._~^/@{}:-]{1,200}$")

Runner = Callable[..., subprocess.CompletedProcess]


class _GitResult:
    """One finished (or failed-to-start, or timed-out) git call."""

    __slots__ = ("code", "stdout", "stderr", "timed_out", "error")

    def __init__(self, code: Optional[int] = None, stdout: str = "",
                 stderr: str = "", timed_out: bool = False,
                 error: Optional[str] = None) -> None:
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out
        self.error = error

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.error is None and self.code == 0


def _run_git(args: List[str], *, cwd, runner: Runner,
             timeout: float) -> _GitResult:
    """Run one git call argv-only with hardening and a scrubbed env.

    ``shell=False`` always; ``GIT_*`` environment entries are dropped so
    a stray ``GIT_DIR`` can never redirect this module's git; prompts are
    disabled so a credential-hungry git fails instead of hanging.
    """
    argv = ["git", *_GIT_HARDENING, *args]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"
    try:
        proc = runner(
            argv,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return _GitResult(timed_out=True)
    except (OSError, subprocess.SubprocessError) as exc:
        return _GitResult(error=str(exc))
    if not isinstance(proc, subprocess.CompletedProcess):
        return _GitResult(error="the git runner returned an unexpected result")
    return _GitResult(
        code=getattr(proc, "returncode", 1),
        stdout=getattr(proc, "stdout", "") or "",
        stderr=getattr(proc, "stderr", "") or "",
    )


def _refuse(reason: str, detail: str, target=None) -> dict:
    out = {"ok": False, "reason": reason, "detail": detail}
    if target is not None:
        out["target"] = str(target)
    return out


def _first_sentence(stderr: str) -> Optional[str]:
    """Git's failure sentence: the first non-empty line, tags stripped."""
    for line in (stderr or "").splitlines():
        stripped = line.strip()
        if stripped:
            return re.sub(r"^(?:fatal|error):\s*", "", stripped)
    return None


# ── string helpers ─────────────────────────────────────────────────────────


def branch_slug(branch: str) -> str:
    """The folder name for a branch: lowercase, every run of characters
    that are not ASCII letters or digits becomes one ``-``, no ``-`` at
    either end, capped so no single component exceeds a filename budget.
    ``feat/x-y`` → ``feat-x-y``."""
    slug = re.sub(r"[^a-z0-9]+", "-", branch.lower()).strip("-")
    slug = slug[:200]
    return slug.strip("-")


def _has_control_char(text: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def _expand_home(raw: str, home: str) -> str:
    """``~`` and ``~/x`` against ``home``; anything else unchanged (a
    ``~otheruser`` spelling is never expanded)."""
    if raw == "~":
        return home
    if raw.startswith("~/"):
        return os.path.join(home, raw[2:])
    return raw


def _is_tmp_path(abs_str: str) -> bool:
    return any(
        abs_str == prefix or abs_str.startswith(prefix + os.sep)
        for prefix in TMP_FORBIDDEN
    )


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _containing_root(resolved: Path, roots) -> Optional[Path]:
    """The resolved configured root that contains (or equals) ``resolved``,
    or None. A root that does not exist can contain nothing real."""
    for root in roots:
        if not isinstance(root, (str, Path)) or not str(root).strip():
            continue
        try:
            root_path = Path(str(root)).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        if not root_path.is_dir():
            continue
        if resolved == root_path or root_path in resolved.parents:
            return root_path
    return None


def _hidden_error(resolved: Path, base: Path) -> Optional[str]:
    """A dot-segment below the allowed base is refused: it keeps out
    every dotdir and every ``.git`` from the client's steering."""
    try:
        rel = resolved.relative_to(base)
    except ValueError:
        return None
    if any(part.startswith(".") for part in rel.parts):
        return FOLDER_HIDDEN
    return None


# ── repo resolution ────────────────────────────────────────────────────────


def _resolve_repo(cwd, runner: Runner) -> Optional[dict]:
    """The repo behind ``cwd``: root, current branch, default branch.

    Default branch comes from ``refs/remotes/origin/HEAD`` when the repo
    has one, falling back to the current branch. Everything is a read
    with a bounded timeout; a missing git, a timeout or a non-repo are
    all the same ordinary "no repo" answer.
    """
    if not isinstance(cwd, str) or not cwd.strip():
        return None
    probe = _run_git(["rev-parse", "--show-toplevel"], cwd=cwd,
                     runner=runner, timeout=GIT_READ_TIMEOUT_S)
    if not probe.ok:
        return None
    toplevel = probe.stdout.strip()
    if not toplevel or not Path(toplevel).is_dir():
        return None
    repo_root = Path(os.path.realpath(toplevel))

    cur = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root,
                   runner=runner, timeout=GIT_READ_TIMEOUT_S)
    current = cur.stdout.strip() if cur.ok and cur.stdout.strip() else None

    default: Optional[str] = None
    db = _run_git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                  cwd=repo_root, runner=runner, timeout=GIT_READ_TIMEOUT_S)
    if db.ok:
        name = db.stdout.strip()
        if name:
            default = name.split("/", 1)[1] if "/" in name else name
    if default is None:
        default = current
    return {
        "repo_root": repo_root,
        "current_branch": current,
        "default_branch": default,
    }


# ── name validation ────────────────────────────────────────────────────────


def _validate_branch(branch, repo_root: Path,
                     runner: Runner) -> Tuple[Optional[Tuple[str, str]], Optional[dict]]:
    """``git check-ref-format --branch`` is the authority. Returns
    ``((normalized_branch, slug), None)`` or ``(None, refusal)``."""
    if not isinstance(branch, str) or not branch or len(branch) > MAX_BRANCH_CHARS:
        return None, _refuse(
            INVALID_BRANCH, "the branch must be a short, non-empty git branch name")
    check = _run_git(["check-ref-format", "--branch", branch], cwd=repo_root,
                     runner=runner, timeout=GIT_READ_TIMEOUT_S)
    if not check.ok:
        return None, _refuse(
            INVALID_BRANCH, "git rejected this branch name (check-ref-format)")
    normalized = check.stdout.strip() or branch
    slug = branch_slug(normalized)
    if not slug:
        return None, _refuse(
            INVALID_BRANCH, "this branch name has no usable folder slug")
    return (normalized, slug), None


def _validate_base(base, repo_root: Path,
                   runner: Runner) -> Tuple[Optional[str], Optional[dict]]:
    """``None``/empty means "cut from HEAD"; anything else must look like
    a ref and name a commit in this repo. Returns ``(ref, None)`` or
    ``(None, refusal)``; the ref is ``""`` for the HEAD default."""
    if base is None:
        return "", None
    if not isinstance(base, str):
        return None, _refuse(INVALID_BASE, "the base must be a git ref string")
    trimmed = base.strip()
    if not trimmed:
        return "", None
    if trimmed.startswith("-") or not _SAFE_REF_RE.match(trimmed):
        return None, _refuse(
            INVALID_BASE, "the base does not look like a safe git ref")
    check = _run_git(["rev-parse", "--verify", "--quiet", f"{trimmed}^{{commit}}"],
                     cwd=repo_root, runner=runner, timeout=GIT_READ_TIMEOUT_S)
    if not check.ok:
        return None, _refuse(
            INVALID_BASE, "the base does not name a commit in this repository")
    return trimmed, None


# ── worktree listing / matching ────────────────────────────────────────────


class WorktreeBlock:
    """One entry of ``git worktree list --porcelain``. ``branch`` is the
    full ref (``refs/heads/x``), ``None`` for a detached HEAD or bare."""

    __slots__ = ("path", "branch", "bare", "locked", "prunable")

    def __init__(self, path: str, branch: Optional[str], bare: bool,
                 locked: bool, prunable: bool) -> None:
        self.path = path
        self.branch = branch
        self.bare = bare
        self.locked = locked
        self.prunable = prunable


def parse_worktree_list(porcelain: str) -> List[WorktreeBlock]:
    """Every entry of a porcelain listing, in order.

    The newline form: a line that starts no known field is the tail of a
    path that held a newline, so its entry is dropped, and a chunk after
    a blank line that does not start ``worktree `` drops the entry
    before it. A folder with a newline in its name therefore never
    matches.
    """
    blocks: List[WorktreeBlock] = []
    for chunk in porcelain.split("\n\n"):
        lines = [line for line in chunk.split("\n") if line != ""]
        if not lines:
            continue
        if not lines[0].startswith("worktree "):
            if blocks:
                blocks.pop()
            continue
        block = WorktreeBlock(
            path=lines[0][len("worktree "):],
            branch=None, bare=False, locked=False, prunable=False,
        )
        valid = True
        for line in lines[1:]:
            if line.startswith("HEAD ") or line == "detached":
                continue
            if line.startswith("branch "):
                block.branch = line[len("branch "):]
                continue
            if line == "bare":
                block.bare = True
                continue
            if line == "locked" or line.startswith("locked "):
                block.locked = True
                continue
            if line == "prunable" or line.startswith("prunable "):
                block.prunable = True
                continue
            valid = False
            break
        if valid:
            blocks.append(block)
    return blocks


class _Match:
    """What git lists at a folder, against the branch a create asks for."""

    __slots__ = ("kind", "branch")

    def __init__(self, kind: str, branch: Optional[str] = None) -> None:
        self.kind = kind
        self.branch = branch


def _short_branch_name(ref: Optional[str]) -> Optional[str]:
    prefix = "refs/heads/"
    if ref is None or not ref.startswith(prefix):
        return ref
    return ref[len(prefix):]


def _worktree_match(target: Path, repo_root: Path, branch: str,
                    runner: Runner) -> Optional[_Match]:
    """``None`` when git could not answer; a :class:`_Match` otherwise:

    ``absent`` — no entry for the folder, or the folder is not on disk;
    ``same`` — a linked worktree on that branch, finished (not locked,
    not prunable, not bare);
    ``other-branch`` / ``locked`` / ``prunable`` / ``bare`` / ``main``.
    """
    run = _run_git(["worktree", "list", "--porcelain"], cwd=repo_root,
                   runner=runner, timeout=WORKTREE_LIST_TIMEOUT_S)
    if not run.ok:
        return None
    blocks = parse_worktree_list(run.stdout)
    try:
        target_real = os.path.realpath(target)
        main_real = os.path.realpath(repo_root)
    except OSError:
        return _Match("absent")
    for block in blocks:
        try:
            block_real = os.path.realpath(block.path)
        except OSError:
            continue
        if block_real != target_real:
            continue
        if target_real == main_real:
            return _Match("main")
        if block.bare:
            return _Match("bare")
        if block.prunable:
            return _Match("prunable")
        if block.locked:
            return _Match("locked")
        if block.branch == f"refs/heads/{branch}":
            return _Match("same")
        return _Match("other-branch", _short_branch_name(block.branch))
    return _Match("absent")


def _target_exists_detail(match: _Match) -> str:
    """The one sentence a ``worktree.target_exists`` refusal carries."""
    if match.kind == "other-branch":
        if match.branch is None:
            return "that folder holds a detached checkout"
        return f"that folder holds branch {match.branch}"
    if match.kind == "locked":
        return "that worktree entry is locked (a create may still be running)"
    if match.kind == "prunable":
        return "git lists that folder as prunable"
    if match.kind == "bare":
        return "git lists that folder as a bare repository"
    if match.kind == "main":
        return "that folder is the repository's own checkout"
    return "that folder is not available"


def _target_verdict(target: Path, repo_root: Path, branch: str,
                    runner: Runner) -> Tuple[str, Optional[dict]]:
    """The verdict on a target that already exists: ``("ok", None)`` when
    it is the same finished worktree of THIS repo on this branch, reached
    through no link; ``("refuse", outcome)`` otherwise; ``("absent", None)``
    when nothing (a dangling link included) sits there — ``os.lstat``,
    never a stat through a link."""
    try:
        entry = os.lstat(target)
    except FileNotFoundError:
        return ("absent", None)
    except OSError:
        return ("refuse", _refuse(
            TARGET_EXISTS, "the target folder exists but cannot be inspected"))
    if stat.S_ISLNK(entry.st_mode):
        return ("refuse", _refuse(
            TARGET_EXISTS,
            "a symlink sits at the target folder; a worktree is reached through no link",
            target=target))
    if not stat.S_ISDIR(entry.st_mode):
        return ("refuse", _refuse(
            TARGET_EXISTS, "a file sits at the target folder", target=target))
    if os.path.realpath(target) != os.path.abspath(target):
        return ("refuse", _refuse(
            FOLDER_LINK, "the target folder is reached through a symlink",
            target=target))
    match = _worktree_match(target, repo_root, branch, runner)
    if match is None:
        return ("refuse", _refuse(
            CREATE_FAILED, "git could not list the worktrees of this repository"))
    if match.kind == "same":
        return ("ok", None)
    if match.kind == "absent":
        return ("refuse", _refuse(
            TARGET_EXISTS,
            "that folder exists and is not a worktree of this repository",
            target=target))
    return ("refuse", _refuse(
        TARGET_EXISTS, _target_exists_detail(match), target=target))


# ── target computation (the Q18 folder policy) ─────────────────────────────


def _resolve_explicit_parent(parent, roots, home: str) -> Tuple[Optional[Path], Optional[dict]]:
    """Rules on a client-supplied parent folder, in order: the string
    itself (control chars, ``..`` refused — never resolved —, absolute),
    the forbidden tmp prefixes, existence as a real directory, symlink
    escapes, then containment inside a configured root and dot-segments
    below it. Returns ``(resolved_parent, None)`` or ``(None, refusal)``."""
    if not isinstance(parent, str):
        return None, _refuse(
            FOLDER_INVALID, "the parent folder must be a path string")
    raw = parent.strip()
    if not raw or len(raw) > MAX_PARENT_CHARS or _has_control_char(raw):
        return None, _refuse(
            FOLDER_INVALID,
            "the parent folder is empty, too long, or holds control characters")
    # On the string as SENT: joining or resolving would quietly eat a '..'.
    if any(seg == ".." for seg in re.split(r"[\\/]+", raw)):
        return None, _refuse(
            FOLDER_INVALID, "the parent folder must not hold a '..' segment")
    expanded = _expand_home(raw, home)
    if not os.path.isabs(expanded):
        return None, _refuse(
            FOLDER_INVALID, "the parent folder must be an absolute path")
    abs_parent = os.path.abspath(expanded)
    if _is_tmp_path(abs_parent):
        return None, _refuse(
            FOLDER_TMP, "worktrees are never created under /tmp or /var/tmp")
    real = os.path.realpath(abs_parent)
    if not os.path.isdir(real):
        return None, _refuse(
            FOLDER_MISSING, "the parent folder does not exist or is not a directory")
    if real != abs_parent:
        return None, _refuse(
            FOLDER_LINK, "the parent folder is reached through a symlink")
    resolved = Path(real)
    base = _containing_root(resolved, roots)
    if base is None:
        return None, _refuse(
            FOLDER_OUTSIDE_ROOTS, "the parent folder is outside every configured root")
    hidden = _hidden_error(resolved, base)
    if hidden is not None:
        return None, _refuse(
            hidden, "folders below a configured root must not hold dot-segments")
    return resolved, None


def _compute_sibling_target(repo_root: Path, slug: str,
                            roots) -> Tuple[Optional[Path], Optional[dict]]:
    """The (b) CodeGraph sibling target: ``<repo-parent>/<repo-name>
    -worktrees/<slug>``, allowed only when ``<repo-parent>`` is inside a
    configured root. Strictly read-only — the ``-worktrees`` folder may
    not exist yet; if it does it must be a real directory, no link,
    because git would create it otherwise."""
    repo_parent = repo_root.parent
    if _is_tmp_path(str(repo_parent)):
        return None, _refuse(
            FOLDER_TMP, "worktrees are never created under /tmp or /var/tmp")
    base = _containing_root(repo_parent, roots)
    if base is None:
        return None, _refuse(
            FOLDER_OUTSIDE_ROOTS,
            "the repository's parent folder is outside every configured root")
    hidden = _hidden_error(repo_parent, base)
    if hidden is not None:
        return None, _refuse(
            hidden, "folders below a configured root must not hold dot-segments")
    repo_name = repo_root.name
    if repo_name.startswith("."):
        return None, _refuse(
            FOLDER_HIDDEN, "a repository in a dot-folder gets no sibling worktrees")
    worktrees_dir = repo_parent / f"{repo_name}-worktrees"
    if os.path.lexists(worktrees_dir):
        try:
            entry = os.lstat(worktrees_dir)
        except OSError:
            return None, _refuse(
                FOLDER_LINK, "the '<repo>-worktrees' folder cannot be inspected")
        if not stat.S_ISDIR(entry.st_mode) or os.path.realpath(worktrees_dir) != str(worktrees_dir):
            return None, _refuse(
                FOLDER_LINK,
                "the '<repo>-worktrees' folder exists but is not a real directory")
    return worktrees_dir / slug, None


# ── plan_worktree ──────────────────────────────────────────────────────────


def plan_worktree(cwd, branch, *, base=None, parent=None, roots=(),
                  runner: Optional[Runner] = None) -> dict:
    """The read-only worktree plan for ``branch`` cut from ``cwd``.

    On success::

        {"ok": True, "reason": None, "detail": None,
         "repo_root", "default_branch", "current_branch",
         "branch", "base", "slug", "target", "policy", "existed"}

    ``policy`` is ``"root"`` (rule a) or ``"sibling"`` (rule b);
    ``existed`` is True when the target already is this repo's finished
    worktree on this branch (the create then only opens it). On refusal::

        {"ok": False, "reason": "<typed code>", "detail": "<sentence>"}

    This function creates nothing — no directory, no branch, no git
    state.
    """
    run = runner if runner is not None else subprocess.run
    repo = _resolve_repo(cwd, run)
    if repo is None:
        return _refuse(
            REPO_UNAVAILABLE, "the working directory is not a readable git repository")
    repo_root: Path = repo["repo_root"]

    branch_res = _validate_branch(branch, repo_root, run)
    if branch_res[1] is not None:
        return branch_res[1]
    normalized, slug = branch_res[0]

    base_res = _validate_base(base, repo_root, run)
    if base_res[1] is not None:
        return base_res[1]
    base_ref: str = base_res[0]

    home = os.path.expanduser("~")
    if parent is not None:
        parent_path, err = _resolve_explicit_parent(parent, roots, home)
        if err is not None:
            return err
        target = parent_path / slug
        policy = "root"
    else:
        target, err = _compute_sibling_target(repo_root, slug, roots)
        if err is not None:
            return err
        policy = "sibling"

    if _is_within(target, repo_root):
        return _refuse(
            FOLDER_IN_REPO, "the target folder sits inside the repository itself",
            target=target)

    verdict_kind, verdict_refusal = _target_verdict(target, repo_root, normalized, run)
    if verdict_kind == "refuse":
        return verdict_refusal
    existed_same = verdict_kind == "ok"

    return {
        "ok": True,
        "reason": None,
        "detail": None,
        "repo_root": str(repo_root),
        "default_branch": repo["default_branch"],
        "current_branch": repo["current_branch"],
        "branch": normalized,
        "base": base_ref or None,
        "slug": slug,
        "target": str(target),
        "policy": policy,
        "existed": existed_same,
    }


# ── the per-target in-flight lock ──────────────────────────────────────────


class _Slot:
    """One create in flight for a target: a release event plus the
    outcome the waiter re-checks against git."""

    __slots__ = ("event", "outcome")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.outcome: Optional[dict] = None


_IN_FLIGHT: Dict[str, _Slot] = {}
_IN_FLIGHT_GUARD = threading.Lock()
_IN_FLIGHT_WAIT_S = WORKTREE_ADD_TIMEOUT_S + WORKTREE_CLEANUP_TIMEOUT_S + 10.0


def _claim_target(target: str) -> Optional[_Slot]:
    """Claim the target for this create, or return the slot already in
    flight. No await/sleep between read and write, so two creates cannot
    both start one."""
    with _IN_FLIGHT_GUARD:
        existing = _IN_FLIGHT.get(target)
        if existing is not None:
            return existing
        _IN_FLIGHT[target] = _Slot()
        return None


def _release_target(target: str, outcome: dict) -> None:
    with _IN_FLIGHT_GUARD:
        slot = _IN_FLIGHT.pop(target, None)
    if slot is not None:
        slot.outcome = outcome
        slot.event.set()


# ── create_worktree ────────────────────────────────────────────────────────


def _cleanup_half_done(target: Path, branch: str, repo_root: Path,
                       runner: Runner) -> Tuple[bool, bool]:
    """Best-effort removal of a half-made checkout this call created:
    ``worktree remove --force --force`` (locked entries need the double
    force), then ``branch -D`` — only after the checkout is gone, since a
    checked-out branch cannot go. Returns ``(checkout_removed,
    branch_removed)``."""
    removed = _run_git(
        ["worktree", "remove", "--force", "--force", "--", str(target)],
        cwd=repo_root, runner=runner, timeout=WORKTREE_CLEANUP_TIMEOUT_S)
    if not removed.ok:
        return (False, False)
    dropped = _run_git(
        ["branch", "-D", "--", branch],
        cwd=repo_root, runner=runner, timeout=WORKTREE_CLEANUP_TIMEOUT_S)
    return (True, dropped.ok)


def _timeout_outcome(target: Path, branch: str, repo_root: Path,
                     existed_before: bool, timeout_s: float,
                     runner: Runner) -> dict:
    seconds = f"{timeout_s:g}"
    if existed_before:
        return _refuse(
            CREATE_FAILED,
            f"git worktree add did not finish within {seconds} s; the pre-existing folder was left untouched",
            target=target)
    removed, branch_gone = _cleanup_half_done(target, branch, repo_root, runner)
    if not removed:
        return _refuse(
            CREATE_FAILED,
            f"git worktree add took longer than {seconds} s; the half-made checkout at {target} could not be removed",
            target=target)
    if not branch_gone:
        return _refuse(
            CREATE_FAILED,
            f"git worktree add took longer than {seconds} s; the half-made checkout was removed; branch {branch} stayed behind",
            target=target)
    return _refuse(
        CREATE_FAILED,
        f"git worktree add took longer than {seconds} s; the half-made checkout and its branch were removed",
        target=target)


def _create_at(plan: dict, timeout_s: float, runner: Runner) -> dict:
    """The check and the add for one target, run once at a time under the
    in-flight lock."""
    target = Path(plan["target"])
    repo_root = Path(plan["repo_root"])
    branch: str = plan["branch"]
    base: Optional[str] = plan["base"]

    match = _worktree_match(target, repo_root, branch, runner)
    if match is None:
        return _refuse(CREATE_FAILED, "git could not list the worktrees of this repository")
    if match.kind == "same":
        return {"ok": True, "reason": None, "detail": None,
                "target": str(target), "branch": branch, "existed": True}
    if match.kind != "absent":
        return _refuse(TARGET_EXISTS, _target_exists_detail(match), target=target)

    existed_before = os.path.lexists(target)
    # ``--no-track``: a branch cut from a remote ref gets no upstream, so a
    # later push names its own. ``--`` keeps the path a path.
    args = ["worktree", "add", "--quiet", "--no-track", "-b", branch,
            "--", str(target)]
    if base:
        args.append(base)
    run = _run_git(args, cwd=repo_root, runner=runner, timeout=timeout_s)

    if run.timed_out:
        # ``worktree add -b`` refuses an existing branch before it writes
        # anything, so a timeout means this call made the branch.
        return _timeout_outcome(target, branch, repo_root, existed_before,
                                timeout_s, runner)
    if run.error:
        return _refuse(
            CREATE_FAILED, f"git worktree add failed to run: {run.error}",
            target=target)
    if run.code != 0:
        # A killed add can leave a registered, locked or prunable entry.
        # Clean it only when nothing was there before this call.
        if not existed_before:
            half = _worktree_match(target, repo_root, branch, runner)
            if half is not None and half.kind in ("locked", "prunable"):
                removed, branch_gone = _cleanup_half_done(
                    target, branch, repo_root, runner)
                if removed and branch_gone:
                    sentence = "the half-made checkout and its branch were removed"
                elif removed:
                    sentence = f"the half-made checkout was removed; branch {branch} stayed behind"
                else:
                    sentence = f"the half-made checkout at {target} could not be removed"
                return _refuse(
                    CREATE_FAILED, f"git worktree add failed; {sentence}",
                    target=target)
        sentence = _first_sentence(run.stderr) or (
            f"git worktree add exited with code {run.code}")
        return _refuse(CREATE_FAILED, sentence, target=target)

    return {"ok": True, "reason": None, "detail": None,
            "target": str(target), "branch": branch, "existed": False}


def _after_in_flight(plan: dict, slot: _Slot, runner: Runner) -> dict:
    """The answer for a create that found another one in flight for its
    target: wait for it, then ask git again. The finished checkout on
    this branch opens (``existed``); another state is refused; nothing
    there is the first create's failure."""
    target = Path(plan["target"])
    repo_root = Path(plan["repo_root"])
    branch: str = plan["branch"]
    match = _worktree_match(target, repo_root, branch, runner)
    if match is not None and match.kind == "same":
        return {"ok": True, "reason": None, "detail": None,
                "target": str(target), "branch": branch, "existed": True}
    if match is not None and match.kind != "absent":
        return _refuse(TARGET_EXISTS, _target_exists_detail(match), target=target)
    first = slot.outcome
    if isinstance(first, dict):
        if not first.get("ok"):
            return {"ok": False, "reason": first.get("reason"),
                    "detail": first.get("detail")}
        return _refuse(
            CREATE_FAILED, "the worktree another create made in that folder is gone",
            target=target)
    return _refuse(
        CREATE_FAILED, "another create for this target did not finish in time",
        target=target)


def create_worktree(cwd, branch, *, base=None, parent=None, roots=(),
                    timeout_s: Optional[float] = None,
                    runner: Optional[Runner] = None) -> dict:
    """Create the worktree the plan describes, hardened.

    Re-runs ALL validation (the plan is a preview, not a promise), holds
    the per-target in-flight lock, recovers a half-done create with
    ``existed: True``, and cleans up only what this call created on a
    timeout or a half-registered failure. Never raises.

    On success::

        {"ok": True, "reason": None, "detail": None,
         "target", "branch", "existed": bool}
    """
    run = runner if runner is not None else subprocess.run
    if timeout_s is None:
        timeout_s = WORKTREE_ADD_TIMEOUT_S
    try:
        timeout_s = max(1.0, min(float(timeout_s), 3600.0))
    except (TypeError, ValueError):
        timeout_s = WORKTREE_ADD_TIMEOUT_S

    plan = plan_worktree(cwd, branch, base=base, parent=parent, roots=roots,
                         runner=run)
    if not plan.get("ok"):
        refusal = {"ok": False, "reason": plan.get("reason"),
                   "detail": plan.get("detail")}
        if plan.get("target"):
            refusal["target"] = plan["target"]
        return refusal

    target: str = plan["target"]
    slot = _claim_target(target)
    if slot is not None:
        slot.event.wait(_IN_FLIGHT_WAIT_S)
        return _after_in_flight(plan, slot, run)
    try:
        outcome = _create_at(plan, timeout_s, run)
    except Exception as exc:  # the lock must always be released
        outcome = _refuse(CREATE_FAILED, f"git worktree creation failed: {exc}")
    finally:
        _release_target(target, outcome)
    return outcome


__all__ = [
    "CREATE_FAILED",
    "FOLDER_HIDDEN",
    "FOLDER_IN_REPO",
    "FOLDER_INVALID",
    "FOLDER_LINK",
    "FOLDER_MISSING",
    "FOLDER_OUTSIDE_ROOTS",
    "FOLDER_TMP",
    "GIT_READ_TIMEOUT_S",
    "INVALID_BASE",
    "INVALID_BRANCH",
    "MAX_BRANCH_CHARS",
    "MAX_PARENT_CHARS",
    "REPO_UNAVAILABLE",
    "TARGET_EXISTS",
    "TMP_FORBIDDEN",
    "WORKTREE_ADD_TIMEOUT_S",
    "WORKTREE_CLEANUP_TIMEOUT_S",
    "WORKTREE_LIST_TIMEOUT_S",
    "branch_slug",
    "create_worktree",
    "parse_worktree_list",
    "plan_worktree",
]
