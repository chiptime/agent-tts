"""Read-only workspace explorer for agent panes (W3-P2, doc 13 §1).

Every pane carries a cwd (``AgentInfo.cwd``): this module inspects THAT
directory strictly read-only — a bounded file tree, a size-capped file
read, and the pane workspace's git status + diff. Three invariants hold
everywhere:

1. **Never escape the pane cwd.** Every path a caller names is resolved
   against the pane root and refused unless the REAL (symlink-followed)
   location stays inside it; ``..`` components are rejected before any
   filesystem access, absolute paths too, and symlinked directories are
   listed but never descended into.
2. **Reads are bounded.** The tree walk caps entries and depth, the file
   read caps bytes (64 KB), and the git diff caps output — a huge repo or
   a huge diff can never balloon the payload the PWA or the voice LLM
   receives.
3. **Never raises.** Every function returns a payload dict with
   ``available``/``error`` fields; a missing cwd, an unreadable file, a
   git failure or a timeout are ordinary answers, so the REST layer and
   the voice tool can pass the same shape through without mapping
   exceptions.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .secrets_mask import mask_text

#: Hard cap for a single file read (S1): 64 KB, with a truncation flag.
MAX_FILE_BYTES = 64 * 1024

#: Hard cap for a single raster image served by ``read_image`` /
#: ``GET /workspace/image`` (P132-26a S3): 16 MiB, checked via ``stat()``
#: before opening the file and re-checked on read against concurrent growth.
MAX_IMAGE_BYTES = 16 * 1024 * 1024

#: Upper bound on the text a mask pass runs over (P132-22 S2): the
#: mask-before-truncate rule needs the pre-truncation text, but a
#: multi-megabyte file or diff must not balloon regex cost. The window
#: always covers everything the served caps keep (64 KB / 256 KB), so
#: every byte that leaves is masked.
MASK_WINDOW_BYTES = 1024 * 1024

#: Hard caps for the tree walk: a pane workspace can be huge (node_modules
#: in a monorepo), so the walk stops at these bounds and says so.
MAX_TREE_ENTRIES = 5000
MAX_TREE_DEPTH = 16

#: Hard cap for git diff output (S2): a dirty workspace with a rewritten
#: file can produce megabytes of diff; 256 KB is plenty to review changes.
DIFF_MAX_BYTES = 256 * 1024

#: Subprocess budget for the git reads (S2). A hung git is an ordinary
#: unavailable answer, never a hung endpoint.
GIT_TIMEOUT_S = 10.0

#: Directories never descended into: VCS internals, package caches and
#: build outputs are noise for "what is in my workspace" and the usual
#: source of the huge-tree problem the caps exist for.
IGNORED_DIRS = frozenset({
    ".git", ".hg", ".svn",
    "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".venv", "venv", ".tox", ".eggs",
    "dist", "build", ".next", ".turbo", ".cache",
    ".idea", ".vscode", ".gradle", "target",
    ".runtime", ".agy-diagnostics", ".agy-attachments", ".codegraph",
    ".atl", ".coverage", ".opencode", ".herdr",
})


def _runner() -> Callable:
    return subprocess.run


def resolve_pane_root(cwd: str) -> Optional[Path]:
    """The pane cwd as a real, existing directory — or None.

    A pane whose cwd is empty, missing or no longer a directory has no
    explorable workspace; the caller answers ``available: False`` instead
    of guessing a folder (the resume_session rule: guessing is never an
    option).
    """
    if not cwd or not cwd.strip():
        return None
    try:
        root = Path(cwd).expanduser().resolve()
    except OSError:
        return None
    if not root.is_dir():
        return None
    return root


def _containment_error(root: Path, rel_path: str) -> Optional[str]:
    """Why ``rel_path`` is refused, or None when it is acceptable shape.

    Pure shape checks BEFORE any filesystem access: non-empty, relative,
    no ``..`` component, no NUL byte. Symlink escapes are caught later by
    the realpath containment check in :func:`read_file` — a name that
    passes here can still resolve outside the root through a symlink.
    """
    if not rel_path or not rel_path.strip():
        return "empty path"
    if "\x00" in rel_path:
        return "invalid path"
    candidate = Path(rel_path)
    if candidate.is_absolute() or rel_path.startswith("/"):
        return "absolute paths are not allowed"
    parts = candidate.parts
    if any(part == ".." for part in parts):
        return "path traversal is not allowed"
    return None


def _realpath_outside_error(root: Path, rel_path: str) -> Optional[str]:
    """Why ``root / rel_path`` is refused as a realpath escape, or None.

    THE containment check every filesystem-touching path rides
    (:func:`read_file`, the content-search fallback in
    :func:`search_workspace`): the REAL (symlink-followed) location of
    ``root / rel_path`` must stay inside the resolved pane root, so a
    name that only looks inside through a chain of links resolves out
    here and is refused with the answer ``read_file`` has always
    given. Never write a second containment check — call this one.
    """
    try:
        candidate = (root / rel_path).resolve()
        root_real = root.resolve()
    except OSError:
        return "unresolvable workspace root"
    inside = candidate == root_real or root_real in candidate.parents
    if not inside:
        return "path escapes the workspace (symlink or traversal)"
    return None


def list_tree(cwd: str, subpath: str = "", depth: Optional[int] = None) -> dict:
    """Bounded file tree of the pane cwd, size and mtime included (S1).

    Returns ``{cwd, available, entries, truncated, error?}``. Entries are
    ``{path, type, size, mtime}`` with workspace-relative posix paths,
    directories first then files, alphabetical inside each group.
    Symlinked directories are listed (type ``dir``) but never descended
    into — a symlink to anywhere could otherwise carry the walk outside
    the pane cwd; the entry's size/mtime come from ``lstat`` (the link
    itself, never the outside target). Symlinked FILES are listed as
    plain ``file`` entries; whoever opens one must ride the shared
    realpath containment (:func:`_realpath_outside_error`) like
    :func:`read_file` and the search fallback do. Hidden files ARE
    listed (dotfiles are workspace files too); only
    :data:`IGNORED_DIRS` names are skipped.

    If ``subpath`` is given, only descendants of that directory are listed.
    If ``depth`` is given, traversal stops at that relative depth limit.
    """
    root = resolve_pane_root(cwd)
    if root is None:
        return {
            "cwd": cwd or "",
            "available": False,
            "entries": [],
            "truncated": False,
            "error": "the pane has no readable working directory",
        }

    start_rel = ""
    if subpath and subpath.strip():
        shape_err = _containment_error(root, subpath)
        if shape_err is not None:
            return {
                "cwd": str(root),
                "available": False,
                "entries": [],
                "truncated": False,
                "error": shape_err,
            }
        clean_sub = subpath.strip("/\\")
        candidate = (root / clean_sub).resolve()
        if not candidate.is_dir() or not (candidate == root or root in candidate.parents):
            return {
                "cwd": str(root),
                "available": False,
                "entries": [],
                "truncated": False,
                "error": "directory not found or outside workspace",
            }
        start_rel = clean_sub

    entries: List[Dict] = []
    truncated = False
    max_depth = depth if (depth is not None and depth > 0) else MAX_TREE_DEPTH
    try:
        from collections import deque
        queue = deque([(start_rel, 0)])  # (rel_dir, cur_depth)
        while queue:
            rel_dir, cur_depth = queue.popleft()
            dirpath = os.path.join(root, rel_dir) if rel_dir else str(root)
            try:
                scandir_items = list(os.scandir(dirpath))
            except OSError:
                continue

            subdirs = []
            files = []
            for item in scandir_items:
                if item.name in IGNORED_DIRS:
                    continue
                try:
                    is_symlink = item.is_symlink()
                    # A symlinked directory is a dir entry (the honest
                    # type the docstring promises) that is never
                    # descended into below; only a REAL directory is
                    # queued for the walk.
                    is_dir = item.is_dir(follow_symlinks=False) or item.is_dir()
                except OSError:
                    continue
                if is_dir:
                    subdirs.append((item.name, is_symlink))
                else:
                    files.append(item.name)

            subdirs.sort(key=lambda x: x[0])
            files.sort()
            prefix = "" if not rel_dir else rel_dir + "/"

            for name, is_symlink in subdirs:
                if len(entries) >= MAX_TREE_ENTRIES:
                    truncated = True
                    break
                full = os.path.join(dirpath, name)
                try:
                    stat = os.lstat(full)
                except OSError:
                    continue
                entries.append({
                    "path": prefix + name,
                    "type": "dir",
                    "size": 0,
                    "mtime": stat.st_mtime,
                })
                if not is_symlink:
                    if (cur_depth + 1) < max_depth:
                        queue.append((prefix + name, cur_depth + 1))
                    elif depth is None:
                        truncated = True

            if truncated:
                break

            for name in files:
                if len(entries) >= MAX_TREE_ENTRIES:
                    truncated = True
                    break
                full = os.path.join(dirpath, name)
                try:
                    stat = os.lstat(full)
                except OSError:
                    continue
                entries.append({
                    "path": prefix + name,
                    "type": "file",
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                })

            if truncated:
                break

        def _sort_key(entry: dict) -> list:
            parts = entry["path"].split("/")
            is_dir = entry["type"] == "dir"
            key = []
            for part in parts[:-1]:
                key.append((0, part))
            key.append((0 if is_dir else 1, parts[-1]))
            return key

        entries.sort(key=_sort_key)
        return {
            "cwd": str(root),
            "available": True,
            "entries": entries,
            "truncated": truncated,
            "error": None,
        }
    except OSError as exc:
        return {
            "cwd": str(root),
            "available": False,
            "entries": [],
            "truncated": False,
            "error": f"workspace tree unavailable: {exc}",
        }


def read_file(cwd: str, rel_path: str, cap: int = MAX_FILE_BYTES) -> dict:
    """Size-capped, traversal-safe read of ONE workspace file (S1).

    ``rel_path`` is workspace-relative. The guard is two-layered: shape
    checks (``..``, absolute, empty, NUL) refuse BEFORE the filesystem,
    then the realpath containment check refuses anything that resolves
    outside the pane root — which is exactly what a symlink pointing out
    of the workspace does. A symlink that resolves INSIDE the root is an
    ordinary file. Text is decoded UTF-8 with replacement; a NUL sniff in
    the head marks the file binary and its bytes are never served.

    Returns ``{path, size, mtime, truncated, binary, content, error?}``;
    ``content`` is capped at ``cap`` bytes with ``truncated`` saying so.
    Outbound rule (AGENTS.md): ``content`` passes ``mask_text`` BEFORE
    the byte cut, so a secret in the kept portion never leaves unmasked —
    including one straddling the cap, which a truncate-first order would
    leak cut in half. The mask runs over a bounded window
    (:data:`MASK_WINDOW_BYTES`) that always covers what the cap keeps.
    """
    root = resolve_pane_root(cwd)
    if root is None:
        return {
            "path": rel_path or "",
            "available": False,
            "content": None,
            "error": "the pane has no readable working directory",
        }
    shape_error = _containment_error(root, rel_path)
    if shape_error is not None:
        return {
            "path": rel_path,
            "available": False,
            "content": None,
            "error": shape_error,
        }

    escape_error = _realpath_outside_error(root, rel_path)
    if escape_error is not None:
        return {
            "path": rel_path,
            "available": False,
            "content": None,
            "error": escape_error,
        }
    candidate = (root / rel_path).resolve()
    if not candidate.is_file():
        return {
            "path": rel_path,
            "available": False,
            "content": None,
            "error": "not a readable file",
        }
    try:
        stat = candidate.stat()
        with open(candidate, "rb") as handle:
            head = handle.read(8192)
            if b"\x00" in head:
                return {
                    "path": rel_path,
                    "available": True,
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                    "binary": True,
                    "truncated": False,
                    "content": None,
                    "error": "binary file: content not served",
                }
            handle.seek(0)
            raw = handle.read(MASK_WINDOW_BYTES)
    except OSError as exc:
        return {
            "path": rel_path,
            "available": False,
            "content": None,
            "error": f"read failed: {exc}",
        }
    truncated = len(raw) > cap
    text = raw.decode("utf-8", errors="replace")
    masked = mask_text(text)
    # Byte-truncate the masked text (the cap is a byte bound, as before):
    # a multi-byte character cut mid-sequence degrades to the same
    # replacement character the old byte slice produced.
    content = masked.encode("utf-8", errors="replace")[:cap].decode(
        "utf-8", errors="replace"
    )
    return {
        "path": rel_path,
        "available": True,
        "size": stat.st_size,
        "mtime": stat.st_mtime,
        "binary": False,
        "truncated": truncated,
        "content": content,
        "error": None,
    }


def _sniff_image_mime(head: bytes) -> Optional[str]:
    """Raster MIME type inferred strictly from magic bytes, or None.

    File extensions are never trusted. SVG is intentionally excluded
    (P132-26a S4): SVG text is read via :func:`read_file` and rendered
    as a sandboxed blob in ``<img>``, never served as raw bytes here.
    """
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"BM"):
        return "image/bmp"
    if head.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    return None


def read_image(cwd: str, rel_path: str) -> dict:
    """Fail-closed raster image read for ``GET /workspace/image`` (P132-26a).

    Containment (``resolve_pane_root``, :func:`_containment_error`,
    :func:`_realpath_outside_error`) and ``stat()`` regular-file + size
    checks all run BEFORE ``open()``:

    - Missing root/file, traversal, absolute path, NUL, symlink escape,
      directory, or special file → uniform ``{ok: False, status: 404,
      error: "unknown-path"}``.
    - File size ``> MAX_IMAGE_BYTES`` → ``{ok: False, status: 413,
      error: "image too large", size, limit}`` without opening or
      reading a single byte.
    - Non-matching magic bytes (including SVG, HTML, text, empty file)
      → ``{ok: False, status: 415, error: "unsupported image format"}``.
    - Valid raster → ``{ok: True, status: 200, media_type, data, size}``.
    """
    refused = {"ok": False, "status": 404, "error": "unknown-path"}
    root = resolve_pane_root(cwd)
    if root is None:
        return dict(refused)
    if _containment_error(root, rel_path) is not None:
        return dict(refused)
    if _realpath_outside_error(root, rel_path) is not None:
        return dict(refused)

    candidate = (root / rel_path).resolve()
    try:
        st = candidate.stat()
    except OSError:
        return dict(refused)
    if not stat.S_ISREG(st.st_mode):
        return dict(refused)
    if st.st_size > MAX_IMAGE_BYTES:
        return {
            "ok": False,
            "status": 413,
            "error": "image too large",
            "size": st.st_size,
            "limit": MAX_IMAGE_BYTES,
        }

    try:
        with open(candidate, "rb") as handle:
            data = handle.read(MAX_IMAGE_BYTES + 1)
    except OSError:
        return dict(refused)

    if len(data) > MAX_IMAGE_BYTES:
        return {
            "ok": False,
            "status": 413,
            "error": "image too large",
            "size": len(data),
            "limit": MAX_IMAGE_BYTES,
        }

    media_type = _sniff_image_mime(data[:16])
    if media_type is None:
        return {
            "ok": False,
            "status": 415,
            "error": "unsupported image format",
        }

    return {
        "ok": True,
        "status": 200,
        "media_type": media_type,
        "data": data,
        "size": len(data),
    }


def _parse_status_line(line: str) -> Optional[Dict[str, str]]:
    """One ``git status --porcelain`` line → ``{status, path}``.

    The first two columns are the index/worktree codes; the rest is the
    path (rename lines carry ``old -> new`` and report the NEW path — the
    one that exists in the worktree now).
    """
    if not line or len(line) < 4:
        return None
    status = line[:2]
    path = line[3:]
    if " -> " in path:
        path = path.rsplit(" -> ", 1)[1]
    path = path.strip().strip('"')
    if not path:
        return None
    return {"status": status.strip() or "?", "path": path}


def _is_safe_ref(ref: str) -> bool:
    """True if ``ref`` looks like a plausible git commit SHA, tag or branch.

    Refuses anything starting with a dash (option injection) and any
    character outside the standard git ref set.
    """
    if not ref or len(ref) > 100 or ref.startswith("-"):
        return False
    import re
    return bool(re.match(r"^[a-zA-Z0-9_.~^/@{}-]+$", ref))


def _changes_refusal(cwd_str: str, error: str) -> dict:
    """The ordinary ``available: False`` payload for a refused changes
    request: same shape as every git-failure answer, never a raise."""
    return {
        "cwd": cwd_str,
        "available": False,
        "is_git_repo": False,
        "entries": [],
        "commits": [],
        "diff": None,
        "truncated": False,
        "ref": None,
        "error": error,
    }


def git_changes(
    cwd: str,
    runner: Optional[Callable] = None,
    ref: Optional[str] = None,
    repo: Optional[str] = None,
    path: Optional[str] = None,
    view: Optional[str] = None,
) -> dict:
    """``git status`` + ``git diff`` inside the pane cwd (S1/S2/S3).

    Runs the git CLI read-only in the pane's workspace: ``--porcelain``
    status entries, then the diff of tracked changes (against HEAD, or
    for a specific commit if ``ref`` is passed), plus recent commits for
    quick inspection when the worktree is clean. Output is capped at
    :data:`DIFF_MAX_BYTES` with a ``truncated`` flag; every git failure,
    a non-repo workspace and a timeout are ordinary payloads:
    ``{cwd, available, is_git_repo, entries, commits, diff, truncated, ref, error?}``.

    Additive scoping (S3), all optional:

    - ``repo``: a contained subrepo under the pane cwd (``"."`` is the
      pane root itself). Shape checks and the shared
      :func:`_realpath_outside_error` containment run before any git
      call, so a symlinked repo that escapes the root — or a traversal —
      answers the ordinary refusal (PN-30/33).
    - ``path``: serve the diff for ONLY that file (relative to the
      effective repo cwd, ``--``-separated so a dash-leading name is
      never option injection); the response carries the echoed
      ``path``. Status and commits stay whole.
    - ``view``: only ``"commit"`` is accepted, and it requires ``ref``
      (the commit's diff); anything else is refused honestly.

    A call with none of the new params keeps the exact legacy payload —
    existing callers are the contract.
    """
    root = resolve_pane_root(cwd)
    if root is None:
        return {
            "cwd": cwd or "",
            "available": False,
            "is_git_repo": False,
            "entries": [],
            "commits": [],
            "diff": None,
            "truncated": False,
            "ref": None,
            "error": "the pane has no readable working directory",
        }

    view_clean = (view or "").strip()
    if view_clean and view_clean != "commit":
        return _changes_refusal(str(root), "unsupported view (only commit is served)")
    if view_clean == "commit" and not (ref and ref.strip()):
        return _changes_refusal(str(root), "view=commit requires ref")

    repo_clean = (repo or "").strip()
    if repo_clean in ("", "."):
        work_root = root
    else:
        shape = _containment_error(root, repo_clean)
        if shape is not None:
            return _changes_refusal(str(root), shape)
        escape = _realpath_outside_error(root, repo_clean)
        if escape is not None:
            return _changes_refusal(str(root), escape)
        candidate = (root / repo_clean).resolve()
        if not candidate.is_dir():
            return _changes_refusal(
                str(root), "repository not found or outside workspace"
            )
        work_root = candidate

    path_clean = (path or "").strip()
    pathspec: Optional[str] = None
    if path_clean:
        shape = _containment_error(work_root, path_clean)
        if shape is not None:
            return _changes_refusal(str(work_root), shape)
        pathspec = path_clean

    run = runner or _runner()

    def _git(*args: str) -> subprocess.CompletedProcess:
        return run(
            ["git", "-c", "core.quotepath=false", *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            cwd=str(work_root),
        )

    try:
        probe = _git("rev-parse", "--is-inside-work-tree")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _git_failure(work_root, exc)
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return {
            "cwd": str(work_root),
            "available": True,
            "is_git_repo": False,
            "entries": [],
            "commits": [],
            "diff": None,
            "truncated": False,
            "ref": None,
            "error": None,
        }
    try:
        status = _git("status", "--porcelain")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _git_failure(work_root, exc)
    entries: List[Dict[str, str]] = []
    for line in status.stdout.splitlines():
        parsed = _parse_status_line(line)
        if parsed is not None:
            entries.append(parsed)

    commits: List[Dict[str, str]] = []
    try:
        log = _git("log", "-n", "8", "--format=%h|%an|%cr|%s")
        if log.returncode == 0:
            for line in log.stdout.splitlines():
                parts = line.split("|", 3)
                if len(parts) == 4:
                    commits.append({
                        "sha": parts[0].strip(),
                        "author": parts[1].strip(),
                        "time": parts[2].strip(),
                        "message": parts[3].strip(),
                    })
    except (OSError, subprocess.TimeoutExpired, AssertionError):
        pass

    diff_text = ""
    truncated = False
    target_ref = ref if (ref and _is_safe_ref(ref)) else None
    try:
        if target_ref is not None:
            diff_args = ["show", "-m", "--first-parent", target_ref]
        else:
            head = _git("rev-parse", "--verify", "--quiet", "HEAD")
            diff_args = ["diff", "HEAD"] if head.returncode == 0 else ["diff"]
        if pathspec is not None:
            diff_args += ["--", pathspec]
        diff = _git(*diff_args)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _git_failure(work_root, exc, entries=entries, commits=commits)
    if diff.returncode == 0:
        if len(diff.stdout) > DIFF_MAX_BYTES:
            truncated = True
        # Outbound rule (AGENTS.md): mask BEFORE truncating, so a secret
        # in the kept portion — including a multiline PEM over the joined
        # diff — never leaves unmasked. The mask window is bounded
        # (:data:`MASK_WINDOW_BYTES`) and always covers what the cap
        # keeps; the truncated flag still reflects the full git output.
        window = diff.stdout[:MASK_WINDOW_BYTES]
        diff_text = mask_text(window).encode("utf-8", errors="replace")[
            :DIFF_MAX_BYTES
        ].decode("utf-8", errors="replace")
    result = {
        "cwd": str(work_root),
        "available": True,
        "is_git_repo": True,
        "entries": entries,
        "commits": commits,
        "diff": diff_text,
        "truncated": truncated,
        "ref": target_ref,
        "error": None,
    }
    if pathspec is not None:
        result["path"] = pathspec
    return result


def _git_failure(
    root: Path,
    exc: Exception,
    entries: Optional[List] = None,
    commits: Optional[List] = None,
) -> dict:
    return {
        "cwd": str(root),
        "available": False,
        "is_git_repo": None,
        "entries": entries or [],
        "commits": commits or [],
        "diff": None,
        "truncated": False,
        "ref": None,
        "error": f"git unavailable: {exc}",
    }


def search_workspace(
    cwd: str,
    query: str,
    mode: str = "filename",
    limit: int = 50,
    runner: Optional[Callable] = None,
) -> dict:
    """Search files by name or text content in the workspace (VS Code style).

    Modes:
      - 'filename': match query against relative file paths and basenames.
      - 'content': match query against text lines inside workspace files (git grep).

    Symlinks never leak outside the pane root (PN-33): the non-git
    content fallback opens only entries whose REAL location stays
    inside the root (the shared :func:`_realpath_outside_error`
    containment), and the filename search answers each entry's own
    ``lstat`` — it never stats through a link to the outside, so
    outside size/mtime cannot surface. Git panes search through git,
    which does not follow symlinks.
    """
    root = resolve_pane_root(cwd)
    if root is None:
        return {
            "cwd": cwd or "",
            "available": False,
            "query": query,
            "mode": mode,
            "results": [],
            "truncated": False,
            "error": "the pane has no readable working directory",
        }

    q = (query or "").strip()
    if not q:
        return {
            "cwd": str(root),
            "available": True,
            "query": "",
            "mode": mode,
            "results": [],
            "truncated": False,
            "error": None,
        }

    run = runner or _runner()

    def _run_git(*args: str) -> subprocess.CompletedProcess:
        return run(
            ["git", "-c", "core.quotepath=false", *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            cwd=str(root),
        )

    results: List[Dict] = []
    truncated = False
    cap = max(1, min(limit, 200))

    try:
        is_git = False
        try:
            probe = _run_git("rev-parse", "--is-inside-work-tree")
            is_git = (probe.returncode == 0 and probe.stdout.strip() == "true")
        except (subprocess.SubprocessError, OSError):
            is_git = False

        if mode == "content":
            if is_git:
                res = _run_git("grep", "--untracked", "-n", "-I", "-i", "-m", "10", "-e", q, "--")
                if res.returncode in (0, 1):
                    for line in res.stdout.splitlines():
                        if len(results) >= cap:
                            truncated = True
                            break
                        parts = line.split(":", 2)
                        if len(parts) >= 3:
                            rel_path, lineno_str, snippet = parts[0], parts[1], parts[2]
                            if any(part in IGNORED_DIRS for part in rel_path.split("/")):
                                continue
                            try:
                                lineno = int(lineno_str)
                            except ValueError:
                                lineno = 1
                            results.append({
                                "path": rel_path,
                                "name": os.path.basename(rel_path),
                                "line": lineno,
                                # Outbound rule: mask BEFORE the cut.
                                "snippet": mask_text(snippet.strip())[:140],
                            })
            else:
                tree = list_tree(str(root))
                for entry in tree.get("entries", []):
                    if entry["type"] != "file":
                        continue
                    if len(results) >= cap:
                        truncated = True
                        break
                    # The shared realpath containment: a symlinked
                    # "file" (or a link chain) that resolves outside
                    # the pane root is never opened, so outside
                    # content can never surface as a snippet (PN-33).
                    if _realpath_outside_error(root, entry["path"]) is not None:
                        continue
                    full_p = root / entry["path"]
                    try:
                        with open(full_p, "r", encoding="utf-8", errors="replace") as f:
                            for idx, f_line in enumerate(f, 1):
                                if q.lower() in f_line.lower():
                                    results.append({
                                        "path": entry["path"],
                                        "name": os.path.basename(entry["path"]),
                                        "line": idx,
                                        # Outbound rule: mask BEFORE the cut.
                                        "snippet": mask_text(f_line.strip())[:140],
                                    })
                                    if len(results) >= cap:
                                        truncated = True
                                        break
                    except OSError:
                        continue
        else:
            q_lower = q.lower()
            all_files: List[str] = []
            if is_git:
                res = _run_git("ls-files", "--cached", "--others", "--exclude-standard")
                if res.returncode == 0:
                    all_files = res.stdout.splitlines()
            if not all_files:
                tree = list_tree(str(root))
                all_files = [e["path"] for e in tree.get("entries", []) if e["type"] == "file"]

            for rel_path in all_files:
                if len(results) >= cap:
                    truncated = True
                    break
                if any(part in IGNORED_DIRS for part in rel_path.split("/")):
                    continue
                basename = os.path.basename(rel_path)
                if q_lower in basename.lower() or q_lower in rel_path.lower():
                    full_p = root / rel_path
                    size = 0
                    mtime = 0.0
                    try:
                        # lstat, never stat: a symlink's own metadata is
                        # the honest answer; stat would follow the link
                        # to the outside and leak its size/mtime (PN-33).
                        st = full_p.lstat()
                        size = st.st_size
                        mtime = st.st_mtime
                    except OSError:
                        pass
                    results.append({
                        "path": rel_path,
                        "name": basename,
                        "size": size,
                        "mtime": mtime,
                    })

        return {
            "cwd": str(root),
            "available": True,
            "query": q,
            "mode": mode,
            "results": results,
            "truncated": truncated,
            "error": None,
        }
    except Exception as exc:
        return {
            "cwd": str(root),
            "available": False,
            "query": q,
            "mode": mode,
            "results": [],
            "truncated": False,
            "error": f"search failed: {exc}",
        }


#: Hard cap for one batch existence check (P132-40, Collie ADR 0088
#: parity): the most paths a single ``existing_paths`` call may name.
#: More is a refused request (``ValueError`` → future HTTP 400), not a cut.
MAX_EXIST_PATHS = 64


#: Nested repo discovery bounds (P132-22 S1, Collie ``bridge/changes.ts``
#: parity): the walk descends at most :data:`MAX_LIST_DEPTH` levels below
#: the pane cwd (clamped, default :data:`DEFAULT_LIST_DEPTH`), examines at
#: most :data:`MAX_WALK_ENTRIES` entries, and reports at most
#: :data:`MAX_REPOS` repos — a huge workspace can never balloon the
#: discovery payload.
MAX_REPOS = 20
MAX_WALK_ENTRIES = 5000
MAX_LIST_DEPTH = 4
DEFAULT_LIST_DEPTH = 2


def list_repos(
    cwd: str,
    depth: Optional[int] = DEFAULT_LIST_DEPTH,
    runner: Optional[Callable] = None,
) -> dict:
    """Bounded discovery of nested git repos under the pane cwd (S1).

    Returns ``{cwd, available, repos, truncated, error?}`` where ``repos``
    lists ``{path}`` entries with workspace-relative posix paths, the pane
    root itself reported as ``"."`` when it verifies as a repo. The walk
    is a bounded BFS over REAL directories only: symlinked directories are
    never candidates and never descended into (the ``list_tree``
    discipline — outside content can never surface through a link,
    PN-33), :data:`IGNORED_DIRS` are skipped so a decoy ``.git`` under
    ``node_modules`` is never seen, and ``depth`` is clamped to
    ``1..MAX_LIST_DEPTH``. A directory becomes a repo when it carries a
    ``.git`` entry that is not itself a symlink (a worktree pointer file
    is a repo too) AND ``git rev-parse --is-inside-work-tree`` — run with
    the shared :data:`GIT_TIMEOUT_S` budget — verifies it, so a fake
    ``.git`` is refused. ``truncated`` says which bound fired.

    Every failure is an ordinary payload; a missing cwd answers
    ``available: False`` exactly like every other workspace read.
    """
    root = resolve_pane_root(cwd)
    if root is None:
        return {
            "cwd": cwd or "",
            "available": False,
            "repos": [],
            "truncated": False,
            "error": "the pane has no readable working directory",
        }
    walk_depth = min(
        max(1, depth if depth is not None else DEFAULT_LIST_DEPTH),
        MAX_LIST_DEPTH,
    )
    run = runner or _runner()

    def _verified(candidate: Path) -> bool:
        try:
            proc = run(
                ["git", "-c", "core.quotepath=false",
                 "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                text=True,
                timeout=GIT_TIMEOUT_S,
                cwd=str(candidate),
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return proc.returncode == 0 and proc.stdout.strip() == "true"

    repos: List[Dict] = []
    truncated = False
    entries_seen = 0
    from collections import deque
    queue = deque([("", 0)])  # (rel_dir, cur_depth)
    while queue:
        rel_dir, cur_depth = queue.popleft()
        dirpath = os.path.join(root, rel_dir) if rel_dir else str(root)
        git_entry = os.path.join(dirpath, ".git")
        try:
            git_is_link = os.path.islink(git_entry)
        except OSError:
            git_is_link = True
        if os.path.lexists(git_entry) and not git_is_link and _verified(Path(dirpath)):
            if len(repos) >= MAX_REPOS:
                # A candidate past the cap verified: information was
                # cut, and the flag says so. Exactly-at-cap walks end
                # with every repo listed and truncated False.
                truncated = True
                break
            repos.append({"path": rel_dir if rel_dir else "."})
        try:
            items = list(os.scandir(dirpath))
        except OSError:
            continue
        prefix = "" if not rel_dir else rel_dir + "/"
        for item in sorted(items, key=lambda it: it.name):
            if item.name in IGNORED_DIRS:
                continue
            entries_seen += 1
            if entries_seen > MAX_WALK_ENTRIES:
                truncated = True
                break
            try:
                if item.is_symlink() or not item.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if cur_depth < walk_depth:
                queue.append((prefix + item.name, cur_depth + 1))
        if truncated:
            break

    return {
        "cwd": str(root),
        "available": True,
        "repos": repos,
        "truncated": truncated,
        "error": None,
    }


def _path_exists_under(root: Path, rel_path: str) -> bool:
    """True when ``rel_path`` names a real file/dir inside ``root``.

    The fail-closed core of :func:`existing_paths` (P132-40): shape
    refusals first (:func:`_containment_error` — ``..``, absolute,
    empty, NUL — before any filesystem access), then the shared realpath
    containment (:func:`_realpath_outside_error` — a symlink anywhere in
    the path that resolves outside the real root is absent, PN-33), then
    ONE nofollow ``lstat`` on the joined path: only ``S_ISREG`` or
    ``S_ISDIR`` count. A final symlink (even one pointing inside the
    root), FIFO, socket or device is absent. Nothing is opened — 0 bytes
    read — so an unreadable ``000``-permission file that passes ``lstat``
    still reports existing.
    """
    if not isinstance(rel_path, str):
        return False
    if _containment_error(root, rel_path) is not None:
        return False
    if _realpath_outside_error(root, rel_path) is not None:
        return False
    try:
        entry = os.lstat(root / rel_path)
    except OSError:
        return False
    return stat.S_ISREG(entry.st_mode) or stat.S_ISDIR(entry.st_mode)


def existing_paths(
    root: str | Path | None,
    paths: Sequence[str],
) -> dict:
    """Fail-closed batch existence under a workspace root (P132-40).

    Answers ``{"exists": [...]}`` with the requested relative strings
    that name a regular file or a directory under ``root``, deduplicated
    in input order and echoed exactly as asked. The guard is the same
    two-layered containment every workspace read rides (see
    :func:`_path_exists_under`), and the final check is one nofollow
    ``lstat`` — nothing is ever opened and no byte is read.

    More than :data:`MAX_EXIST_PATHS` paths raises ``ValueError`` (the
    future REST route maps it to HTTP 400). Every other bad input is an
    ordinary answer, never an error: a missing, invalid or unavailable
    root (``None``, empty, nonexistent, not a directory) and an empty
    list all return ``{"exists": []}`` — an absent path and a refused
    one cannot be told apart, exactly like a read that refuses.
    """
    if len(paths) > MAX_EXIST_PATHS:
        raise ValueError(
            f"too many paths: {len(paths)} > {MAX_EXIST_PATHS}"
        )
    if root is None:
        return {"exists": []}
    resolved_root = resolve_pane_root(str(root))
    if resolved_root is None:
        return {"exists": []}

    asked: List[str] = []
    for raw in paths:
        if not isinstance(raw, str) or raw in asked:
            continue
        asked.append(raw)

    return {
        "exists": [
            rel_path
            for rel_path in asked
            if _path_exists_under(resolved_root, rel_path)
        ]
    }


__all__ = [
    "DEFAULT_LIST_DEPTH",
    "DIFF_MAX_BYTES",
    "GIT_TIMEOUT_S",
    "MASK_WINDOW_BYTES",
    "MAX_EXIST_PATHS",
    "MAX_FILE_BYTES",
    "MAX_IMAGE_BYTES",
    "MAX_LIST_DEPTH",
    "MAX_REPOS",
    "MAX_TREE_DEPTH",
    "MAX_TREE_ENTRIES",
    "MAX_WALK_ENTRIES",
    "existing_paths",
    "git_changes",
    "list_repos",
    "list_tree",
    "read_file",
    "read_image",
    "resolve_pane_root",
    "search_workspace",
]
