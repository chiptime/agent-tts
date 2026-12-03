"""Safe synchronization of local skills to configured AI harness targets (POST-12).

Catalog source: ``HERDR_BRAIN_SKILLS_DIR`` (default ``~/.config/herdr-brain/skills``).
Targets: ``HERDR_BRAIN_SKILLS_TARGETS`` (comma-separated ``name=path`` pairs;
defaults to ``claude=~/.claude/skills`` and ``opencode=$XDG_CONFIG_HOME/opencode/skills``).

Security and safety invariants:
- Reject symlinks (including ancestor symlinks), special files, path traversal,
  invalid UTF-8, and invalid ``SKILL.md`` frontmatter in the catalog before any
  target write or deletion.
- Enforce ``^[a-z0-9][a-z0-9-]*$`` for skill directory names and frontmatter
  ``name``, requiring exact equality between them.
- Sidecar manifest lives beside each skill directory at
  ``<target>/.<skill>.herdr-brain-sync.json`` and is never overwritten if foreign.
- Never follow, overwrite, or delete user symlinks or foreign files/directories.
- ``--force`` only allows overwriting previously managed files that are still in
  the catalog; it never deletes externally modified managed files or symlinks.
- Disallow overlapping catalog/target/state paths and duplicate target roots.
- Use descriptor-relative ``O_NOFOLLOW`` operations for target reads/writes/unlinks
  and hash the exact copied bytes.
- ``--dry-run`` performs zero filesystem writes and reports per-file actions.
- Unconditionally mask secrets (C1) before serialization or printing.

Concurrent sync invocations using the same state directory are serialized by an
advisory flock. An unrelated process running as the same user can still replace
a path between verification and unlink; POSIX has no inode-conditional unlink,
so such external concurrent mutation is outside this userspace threat model.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import secrets as py_secrets
import stat
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import secrets_mask

SIDECAR_SUFFIX = ".herdr-brain-sync.json"
SIDECAR_VERSION = 1
SIDECAR_MANAGED_BY = "herdr-brain"
STATUS_FILENAME = "skills-sync-status.json"
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

SKILLS_USAGE = """usage: herdr-brain skills <verb> [args]

  sync [--dry-run] [--target NAME] [--force]
                      sync skills from HERDR_BRAIN_SKILLS_DIR to configured
                      harness targets (HERDR_BRAIN_SKILLS_TARGETS)
  status              show the last recorded skills sync summary

Exit: 0 ok, 1 failure/conflict, 2 usage."""


class SkillsSyncError(ValueError):
    """Raised when catalog, target config, or path validation fails."""


@dataclass(frozen=True)
class SkillFile:
    relpath: str
    sha256: str
    content: bytes


@dataclass(frozen=True)
class SkillEntry:
    name: str
    source_dir: Path
    files: Dict[str, SkillFile]


@dataclass
class TargetSyncResult:
    target: str
    path: str
    created: List[str] = field(default_factory=list)
    updated: List[str] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    file_actions: List[Dict[str, str]] = field(default_factory=list)
    conflicts: List[Dict[str, str]] = field(default_factory=list)


def _mask_unconditional(text: str) -> str:
    """Unconditional C1 secret masking before serialization or output."""
    return secrets_mask.mask_text(text)


def _mask(text: str, environ: dict | None = None) -> str:
    return _mask_unconditional(text)


def _mask_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return _mask_unconditional(obj)
    if isinstance(obj, list):
        return [_mask_obj(item) for item in obj]
    if isinstance(obj, dict):
        return {_mask_obj(k): _mask_obj(v) for k, v in obj.items()}
    return obj


def _sidecar_name(skill_name: str) -> str:
    return f".{skill_name}{SIDECAR_SUFFIX}"


def _home_dir(environ: dict) -> Path:
    raw = str(environ.get("HOME", "") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home()


def _config_home(environ: dict) -> Path:
    raw = str(environ.get("XDG_CONFIG_HOME", "") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return _home_dir(environ) / ".config"


def _validate_segment(segment: str, *, kind: str = "path segment") -> str:
    if not segment or segment in (".", ".."):
        raise SkillsSyncError(f"invalid {kind}: {segment!r}")
    if "/" in segment or "\\" in segment or "\x00" in segment:
        raise SkillsSyncError(f"invalid {kind} (path separator): {segment!r}")
    if any(ord(ch) < 32 for ch in segment):
        raise SkillsSyncError(f"invalid {kind} (control character): {segment!r}")
    return segment


def _validate_skill_name(name: str, *, kind: str = "skill name") -> str:
    if not name or not SKILL_NAME_RE.match(name):
        raise SkillsSyncError(
            f"invalid {kind} {name!r}: must match {SKILL_NAME_RE.pattern}"
        )
    return name


def _assert_no_symlink_ancestors(path: Path, *, kind: str) -> None:
    """Verify no existing ancestor component (including path itself) is a symlink."""
    abs_path = Path(os.path.abspath(str(path)))
    chain = [abs_path, *abs_path.parents]
    for ancestor in reversed(chain):
        try:
            st = os.lstat(ancestor)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise SkillsSyncError(f"cannot inspect {kind} ancestor {ancestor}: {exc}") from exc
        if stat.S_ISLNK(st.st_mode):
            raise SkillsSyncError(f"{kind} must not traverse a symlink: {ancestor}")


def _require_nofollow_support() -> int:
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if not nofollow:
        raise SkillsSyncError("OS does not support O_NOFOLLOW for safe descriptor operations")
    return nofollow


def resolve_catalog_dir(environ: dict) -> Path:
    override = str(environ.get("HERDR_BRAIN_SKILLS_DIR", "") or "").strip()
    path = Path(override).expanduser() if override else _config_home(environ) / "herdr-brain" / "skills"
    _assert_no_symlink_ancestors(path, kind="skills catalog directory")
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise SkillsSyncError(f"skills catalog directory is unavailable: {path} ({exc})") from exc
    if stat.S_ISLNK(st.st_mode):
        raise SkillsSyncError(f"skills catalog directory must not be a symlink: {path}")
    if not stat.S_ISDIR(st.st_mode):
        raise SkillsSyncError(f"skills catalog path is not a directory: {path}")
    return path


def resolve_targets(environ: dict) -> Dict[str, Path]:
    raw = str(environ.get("HERDR_BRAIN_SKILLS_TARGETS", "") or "").strip()
    if not raw:
        return {
            "claude": _home_dir(environ) / ".claude" / "skills",
            "opencode": _config_home(environ) / "opencode" / "skills",
        }
    targets: Dict[str, Path] = {}
    for item in raw.split(","):
        part = item.strip()
        if not part:
            raise SkillsSyncError("empty entry in HERDR_BRAIN_SKILLS_TARGETS")
        name, sep, path_str = part.partition("=")
        name = name.strip()
        path_str = path_str.strip()
        if not sep or not name or not path_str:
            raise SkillsSyncError(f"invalid target specification {part!r}; expected name=path")
        _validate_segment(name, kind="target name")
        if any(ch.isspace() for ch in name):
            raise SkillsSyncError(f"invalid target name (whitespace): {name!r}")
        if name in targets:
            raise SkillsSyncError(f"duplicate target name in HERDR_BRAIN_SKILLS_TARGETS: {name!r}")
        targets[name] = Path(path_str).expanduser()
    return targets


def filter_targets(targets: Dict[str, Path], selected: Optional[List[str]]) -> Dict[str, Path]:
    if not selected:
        return dict(targets)
    filtered: Dict[str, Path] = {}
    for name in selected:
        if name not in targets:
            raise SkillsSyncError(
                f"unknown target {name!r} (configured: {', '.join(targets.keys())})"
            )
        filtered[name] = targets[name]
    return filtered


def _paths_overlap(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def _validate_target_and_layout(
    catalog_dir: Path,
    selected_targets: Dict[str, Path],
    state_dir: Path,
) -> None:
    _assert_no_symlink_ancestors(state_dir, kind="state directory")
    catalog_abs = Path(os.path.abspath(str(catalog_dir)))
    state_abs = Path(os.path.abspath(str(state_dir)))
    if _paths_overlap(catalog_abs, state_abs):
        raise SkillsSyncError(f"catalog and state directories must not overlap: {catalog_abs} vs {state_abs}")

    seen_targets: List[Tuple[str, Path]] = []
    for name, target_root in selected_targets.items():
        _assert_no_symlink_ancestors(target_root, kind=f"target {name!r} directory")
        try:
            st = os.lstat(target_root)
            if stat.S_ISLNK(st.st_mode):
                raise SkillsSyncError(f"target directory must not be a symlink: {target_root}")
            if not stat.S_ISDIR(st.st_mode):
                raise SkillsSyncError(f"target path is not a directory: {target_root}")
        except FileNotFoundError:
            pass
        target_abs = Path(os.path.abspath(str(target_root)))
        if _paths_overlap(catalog_abs, target_abs):
            raise SkillsSyncError(
                f"target {name!r} overlaps with catalog directory: {target_abs}"
            )
        if _paths_overlap(state_abs, target_abs):
            raise SkillsSyncError(
                f"target {name!r} overlaps with state directory: {target_abs}"
            )
        for other_name, other_abs in seen_targets:
            if _paths_overlap(target_abs, other_abs):
                raise SkillsSyncError(
                    f"target {name!r} ({target_abs}) overlaps with target {other_name!r} ({other_abs})"
                )
        seen_targets.append((name, target_abs))


def _parse_frontmatter(text: str, skill_path: Path, dir_name: str) -> Dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillsSyncError(f"{skill_path}: missing opening '---' frontmatter fence")
    end_idx: Optional[int] = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise SkillsSyncError(f"{skill_path}: missing closing '---' frontmatter fence")
    meta: Dict[str, str] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, val = line.partition(":")
        if not sep:
            raise SkillsSyncError(f"{skill_path}: malformed frontmatter line")
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        meta[key] = val
    fm_name = _validate_skill_name(meta.get("name", ""), kind="frontmatter 'name'")
    if fm_name != dir_name:
        raise SkillsSyncError(
            f"{skill_path}: frontmatter 'name' ({fm_name!r}) must match directory name ({dir_name!r})"
        )
    desc = meta.get("description", "").strip()
    if not desc:
        raise SkillsSyncError(f"{skill_path}: frontmatter 'description' must be non-empty")
    return meta


def _read_regular_nofollow_fd(dir_fd: int, filename: str, label: Path) -> bytes:
    nofollow = _require_nofollow_support()
    try:
        fd = os.open(filename, os.O_RDONLY | nofollow, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SkillsSyncError(f"symlinks are not allowed in skills catalog: {label}") from exc
        raise SkillsSyncError(f"cannot open catalog file {label}: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SkillsSyncError(f"special file is not allowed in skills catalog: {label}")
        chunks: List[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _open_dir_nofollow_fd(dir_fd: int, dirname: str, label: Path) -> int:
    nofollow = _require_nofollow_support()
    flags = os.O_RDONLY | os.O_DIRECTORY | nofollow
    try:
        return os.open(dirname, flags, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SkillsSyncError(f"symlinks are not allowed in skills catalog: {label}") from exc
        raise SkillsSyncError(f"cannot open catalog directory {label}: {exc}") from exc


def _collect_skill_files(skill_dir: Path, skill_fd: int, catalog_real: Path) -> Dict[str, SkillFile]:
    files: Dict[str, SkillFile] = {}

    def _walk(current: Path, current_fd: int) -> None:
        entries = sorted(os.scandir(current), key=lambda e: e.name)
        for entry in entries:
            _validate_segment(entry.name, kind="skill entry")
            if entry.name.endswith(SIDECAR_SUFFIX):
                raise SkillsSyncError(
                    f"reserved sidecar suffix {SIDECAR_SUFFIX!r} is not allowed in source: {entry.path}"
                )
            entry_path = Path(entry.path)
            st = os.lstat(entry_path)
            if stat.S_ISLNK(st.st_mode):
                raise SkillsSyncError(f"symlinks are not allowed in skills catalog: {entry_path}")
            real_entry = entry_path.resolve(strict=True)
            try:
                real_entry.relative_to(catalog_real)
            except ValueError as exc:
                raise SkillsSyncError(f"path escapes skills catalog root: {entry_path}") from exc
            if stat.S_ISDIR(st.st_mode):
                sub_fd = _open_dir_nofollow_fd(current_fd, entry.name, entry_path)
                try:
                    _walk(entry_path, sub_fd)
                finally:
                    os.close(sub_fd)
            elif stat.S_ISREG(st.st_mode):
                relpath = entry_path.relative_to(skill_dir).as_posix()
                content = _read_regular_nofollow_fd(current_fd, entry.name, entry_path)
                digest = hashlib.sha256(content).hexdigest()
                files[relpath] = SkillFile(relpath=relpath, sha256=digest, content=content)
            else:
                raise SkillsSyncError(f"special file is not allowed in skills catalog: {entry_path}")

    _walk(skill_dir, skill_fd)
    return files


def load_catalog(catalog_dir: Path) -> Dict[str, SkillEntry]:
    nofollow = _require_nofollow_support()
    catalog_real = catalog_dir.resolve(strict=True)
    skills: Dict[str, SkillEntry] = {}
    cat_fd = os.open(str(catalog_dir), os.O_RDONLY | os.O_DIRECTORY | nofollow)
    try:
        entries = sorted(os.scandir(catalog_dir), key=lambda e: e.name)
        for entry in entries:
            entry_path = Path(entry.path)
            st = os.lstat(entry_path)
            if stat.S_ISLNK(st.st_mode):
                raise SkillsSyncError(f"symlinks are not allowed in skills catalog: {entry_path}")
            if not stat.S_ISDIR(st.st_mode):
                raise SkillsSyncError(f"non-directory entry in skills catalog: {entry_path}")
            _validate_skill_name(entry.name, kind="skill directory")
            skill_fd = _open_dir_nofollow_fd(cat_fd, entry.name, entry_path)
            try:
                skill_md = entry_path / "SKILL.md"
                try:
                    md_bytes = _read_regular_nofollow_fd(skill_fd, "SKILL.md", skill_md)
                except SkillsSyncError as exc:
                    raise SkillsSyncError(f"skill directory missing valid SKILL.md: {entry_path} ({exc})") from exc
                try:
                    content = md_bytes.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise SkillsSyncError(f"{skill_md}: invalid UTF-8 content") from exc
                _parse_frontmatter(content, skill_md, entry.name)
                files = _collect_skill_files(entry_path, skill_fd, catalog_real)
                skills[entry.name] = SkillEntry(name=entry.name, source_dir=entry_path, files=files)
            finally:
                os.close(skill_fd)
    finally:
        os.close(cat_fd)
    return skills


def _atomic_write_bytes_fd(dir_fd: int, leaf_name: str, data: bytes, mode: int = 0o644) -> None:
    nofollow = _require_nofollow_support()
    tmp_name = f".{leaf_name}.{os.getpid()}.{py_secrets.token_hex(4)}.tmp"
    fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
        mode,
        dir_fd=dir_fd,
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, leaf_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def _create_new_sidecar_fd(dir_fd: int, leaf_name: str, payload: dict, mode: int = 0o644) -> None:
    nofollow = _require_nofollow_support()
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(leaf_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow, mode, dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.unlink(leaf_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def _create_new_file_fd(
    parent_fd: int, leaf_name: str, data: bytes, mode: int = 0o644
) -> Tuple[bool, Optional[str]]:
    nofollow = _require_nofollow_support()
    tmp_name = f".{leaf_name}.{os.getpid()}.{py_secrets.token_hex(4)}.tmp"
    fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
        mode,
        dir_fd=parent_fd,
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(tmp_name, leaf_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        except FileExistsError:
            return False, "destination appeared during sync"
        except OSError as exc:
            return False, f"cannot link new file during sync: {exc}"
        return True, None
    finally:
        try:
            os.unlink(tmp_name, dir_fd=parent_fd)
        except OSError:
            pass


def _write_existing_managed_file_fd(
    parent_fd: int, leaf_name: str, expected_hash: str, new_content: bytes
) -> Tuple[bool, Optional[str]]:
    nofollow = _require_nofollow_support()
    try:
        fd = os.open(leaf_name, os.O_RDWR | nofollow, dir_fd=parent_fd)
    except FileNotFoundError:
        return False, "destination disappeared during sync"
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return False, "user symlink appeared during sync"
        if exc.errno == errno.EISDIR:
            return False, "directory appeared at file destination during sync"
        return False, f"cannot open destination during sync: {exc}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return False, "non-regular file appeared during sync"
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            digest.update(chunk)
        if digest.hexdigest() != expected_hash:
            return False, "destination modified during sync"
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        view = memoryview(new_content)
        written = 0
        while written < len(new_content):
            written += os.write(fd, view[written:])
        os.fsync(fd)
        return True, None
    finally:
        os.close(fd)


def _unlink_verified_regular_fd(
    parent_fd: int, leaf_name: str, recorded_hash: str
) -> Tuple[str, Optional[str]]:
    """Verify leaf_name is a regular non-symlink file matching recorded_hash, then unlink.

    Returns (status, reason) where status is 'deleted', 'missing', or 'conflict'.
    """
    nofollow = _require_nofollow_support()
    try:
        fd = os.open(leaf_name, os.O_RDONLY | nofollow, dir_fd=parent_fd)
    except FileNotFoundError:
        return "missing", None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return "conflict", "user symlink appeared before deletion"
        if exc.errno == errno.EISDIR:
            return "conflict", "directory appeared before deletion"
        return "conflict", f"cannot inspect file before deletion: {exc}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "conflict", "non-regular file appeared before deletion"
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            digest.update(chunk)
        if digest.hexdigest() != recorded_hash:
            return "conflict", "file modified before deletion"
    finally:
        os.close(fd)
    try:
        os.unlink(leaf_name, dir_fd=parent_fd)
    except FileNotFoundError:
        return "missing", None
    except OSError as exc:
        return "conflict", f"cannot unlink file: {exc}"
    return "deleted", None
def _atomic_write_json_fd(dir_fd: int, leaf_name: str, payload: dict, mode: int = 0o644) -> None:
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes_fd(dir_fd, leaf_name, raw, mode=mode)


def _ensure_dir_chain_fd(root_fd: int, parts: Tuple[str, ...]) -> int:
    """Open or create subdirectories relative to root_fd without following symlinks."""
    nofollow = _require_nofollow_support()
    cur_fd = os.dup(root_fd)
    try:
        for part in parts:
            try:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | nofollow, dir_fd=cur_fd)
            except FileNotFoundError:
                os.mkdir(part, mode=0o755, dir_fd=cur_fd)
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | nofollow, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd
    except BaseException:
        os.close(cur_fd)
        raise


def _ensure_target_root_fd(target_root: Path) -> int:
    nofollow = _require_nofollow_support()
    _assert_no_symlink_ancestors(target_root, kind="target directory")
    target_root.mkdir(parents=True, exist_ok=True)
    return os.open(str(target_root), os.O_RDONLY | os.O_DIRECTORY | nofollow)


def _open_rel_parent_ro(root_fd: int, parts: Tuple[str, ...]) -> Optional[int]:
    nofollow = _require_nofollow_support()
    cur_fd = os.dup(root_fd)
    try:
        for part in parts:
            try:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | nofollow, dir_fd=cur_fd)
            except FileNotFoundError:
                os.close(cur_fd)
                return None
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd
    except BaseException:
        os.close(cur_fd)
        raise


def _inspect_file_fd(parent_fd: int, leaf: str) -> Tuple[str, Optional[str]]:
    """Inspect a file relative to parent_fd without following symlinks.

    Returns (kind, sha256_or_none) where kind is one of:
    'missing', 'symlink', 'non_regular', 'regular'.
    """
    nofollow = _require_nofollow_support()
    try:
        fd = os.open(leaf, os.O_RDONLY | nofollow, dir_fd=parent_fd)
    except FileNotFoundError:
        return "missing", None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return "symlink", None
        if exc.errno == errno.EISDIR:
            return "non_regular", None
        raise SkillsSyncError(f"cannot inspect destination {leaf!r}: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "non_regular", None
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            digest.update(chunk)
        return "regular", digest.hexdigest()
    finally:
        os.close(fd)


def _read_sidecar_fd(
    target_root_fd: int, skill_name: str
) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    sidecar_leaf = _sidecar_name(skill_name)
    nofollow = _require_nofollow_support()
    try:
        fd = os.open(sidecar_leaf, os.O_RDONLY | nofollow, dir_fd=target_root_fd)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return None, "foreign/symlink sidecar exists and will not be overwritten"
        return None, f"cannot open sidecar: {exc}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "foreign non-regular sidecar exists and will not be overwritten"
        raw = os.read(fd, 1_048_576)
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, "foreign or corrupt sidecar exists and will not be overwritten"
    finally:
        os.close(fd)

    if not isinstance(data, dict) or data.get("managed_by") != SIDECAR_MANAGED_BY:
        return None, "foreign sidecar exists and will not be overwritten"
    if data.get("version") != SIDECAR_VERSION:
        return None, "unsupported sidecar version"
    if data.get("skill") != skill_name:
        return None, "sidecar skill name mismatch"
    files = data.get("files")
    if not isinstance(files, dict):
        return None, "sidecar missing files map"
    cleaned: Dict[str, str] = {}
    for rel, digest in files.items():
        if not isinstance(rel, str) or not isinstance(digest, str):
            return None, "invalid sidecar file entry"
        parts = rel.split("/")
        for part in parts:
            if not part or part in (".", "..") or "\\" in part or "\x00" in part:
                return None, f"invalid relpath in sidecar: {rel!r}"
        cleaned[rel] = digest
    return cleaned, None


def _prune_empty_dirs(skill_target: Path, relpaths: List[str]) -> None:
    dirs = set()
    for rel in relpaths:
        parent = Path(rel).parent
        while parent != Path("."):
            dirs.add(parent)
            parent = parent.parent
    for rel_dir in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        candidate = skill_target / rel_dir
        try:
            st = os.lstat(candidate)
            if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) and not any(candidate.iterdir()):
                candidate.rmdir()
        except OSError:
            pass


def _sync_skill_to_target(
    skill: SkillEntry,
    target_root: Path,
    *,
    dry_run: bool,
    force: bool,
    _on_preflight_done: Optional[Any] = None,
) -> Tuple[str, List[Dict[str, str]], Optional[str]]:
    skill_target = target_root / skill.name
    actions: List[Dict[str, str]] = []

    target_root_exists = target_root.exists()
    target_fd: Optional[int] = None
    if target_root_exists:
        target_fd = os.open(
            str(target_root),
            os.O_RDONLY | os.O_DIRECTORY | _require_nofollow_support(),
        )
    try:
        sidecar_files: Optional[Dict[str, str]] = None
        if target_fd is not None:
            sidecar_files, sidecar_err = _read_sidecar_fd(target_fd, skill.name)
            if sidecar_err is not None:
                return "conflict", actions, f"{skill.name}: {sidecar_err}"

        try:
            st = os.lstat(skill_target)
            skill_exists = True
        except FileNotFoundError:
            st = None
            skill_exists = False

        if skill_exists:
            if stat.S_ISLNK(st.st_mode):
                return "conflict", actions, f"{skill.name}: target skill directory is a symlink"
            if not stat.S_ISDIR(st.st_mode):
                return "conflict", actions, f"{skill.name}: target path exists and is not a directory"
            if sidecar_files is None:
                return (
                    "conflict",
                    actions,
                    f"{skill.name}: foreign skill directory exists without sync sidecar",
                )

        # Pre-flight safety checks
        to_write: List[Tuple[SkillFile, str]] = []  # (sfile, "copy"|"update")
        to_remove: List[Tuple[str, str]] = []  # (relpath, recorded_hash)
        preserved_managed: Dict[str, str] = {}
        expected_disk_hashes: Dict[str, Optional[str]] = {}

        skill_fd: Optional[int] = None
        if skill_exists and target_fd is not None:
            skill_fd = _open_dir_nofollow_fd(target_fd, skill.name, skill_target)

        try:
            for relpath, sfile in skill.files.items():
                if skill_fd is not None:
                    rel_parts = Path(relpath).parts
                    parent_fd = _open_rel_parent_ro(skill_fd, rel_parts[:-1])
                    if parent_fd is None:
                        kind, disk_hash = "missing", None
                    else:
                        try:
                            kind, disk_hash = _inspect_file_fd(parent_fd, rel_parts[-1])
                        finally:
                            os.close(parent_fd)
                else:
                    kind, disk_hash = "missing", None

                if kind == "symlink":
                    return "conflict", actions, f"{skill.name}/{relpath}: user symlink exists at destination"
                if kind == "non_regular":
                    return "conflict", actions, f"{skill.name}/{relpath}: non-regular file exists at destination"
                if kind == "regular":
                    if sidecar_files is None or relpath not in sidecar_files:
                        return "conflict", actions, f"{skill.name}/{relpath}: foreign file exists at destination"
                    if disk_hash == sfile.sha256:
                        continue
                    if disk_hash != sidecar_files[relpath] and not force:
                        return (
                            "conflict",
                            actions,
                            f"{skill.name}/{relpath}: managed file modified locally (use --force to overwrite)",
                        )
                    expected_disk_hashes[relpath] = disk_hash
                    to_write.append((sfile, "update"))
                else:
                    expected_disk_hashes[relpath] = None
                    to_write.append((sfile, "copy"))

            if sidecar_files is not None and skill_fd is not None:
                for relpath, recorded_hash in sidecar_files.items():
                    if relpath in skill.files:
                        continue
                    rel_parts = Path(relpath).parts
                    parent_fd = _open_rel_parent_ro(skill_fd, rel_parts[:-1])
                    if parent_fd is None:
                        continue
                    try:
                        kind, disk_hash = _inspect_file_fd(parent_fd, rel_parts[-1])
                    finally:
                        os.close(parent_fd)
                    if kind == "symlink":
                        # Preserve user symlink and keep path in manifest
                        preserved_managed[relpath] = recorded_hash
                        continue
                    if kind != "regular":
                        continue
                    # Never delete externally modified managed files, even with --force
                    if disk_hash == recorded_hash:
                        to_remove.append((relpath, recorded_hash))
                    else:
                        preserved_managed[relpath] = recorded_hash
        finally:
            if skill_fd is not None:
                os.close(skill_fd)
    finally:
        if target_fd is not None:
            os.close(target_fd)

    for sfile, act in to_write:
        actions.append({"action": act, "path": f"{skill.name}/{sfile.relpath}"})
    for relpath, _ in to_remove:
        actions.append({"action": "delete", "path": f"{skill.name}/{relpath}"})

    if not skill_exists:
        status = "created"
    elif to_write or to_remove:
        status = "updated"
    else:
        status = "unchanged"

    if dry_run:
        return status, actions, None

    if _on_preflight_done is not None:
        _on_preflight_done(skill.name)

    # Execute mutations using descriptor-relative nofollow operations
    root_fd = _ensure_target_root_fd(target_root)
    skill_created_now = False
    live_manifest: Dict[str, str] = {}
    mutated = False
    try:
        current_sidecar, sidecar_err = _read_sidecar_fd(root_fd, skill.name)
        if sidecar_err is not None:
            return "conflict", [], f"{skill.name}: {sidecar_err}"

        if not skill_exists:
            if current_sidecar is not None:
                return "conflict", [], f"{skill.name}: sidecar appeared during sync"
            try:
                _create_new_sidecar_fd(
                    root_fd,
                    _sidecar_name(skill.name),
                    {
                        "version": SIDECAR_VERSION,
                        "managed_by": SIDECAR_MANAGED_BY,
                        "skill": skill.name,
                        "files": {},
                    },
                    mode=0o644,
                )
            except FileExistsError:
                return "conflict", [], f"{skill.name}: sidecar appeared during sync"
            try:
                os.mkdir(skill.name, mode=0o755, dir_fd=root_fd)
            except FileExistsError:
                try:
                    os.unlink(_sidecar_name(skill.name), dir_fd=root_fd)
                except OSError:
                    pass
                return "conflict", [], f"{skill.name}: foreign directory appeared during sync"
            skill_created_now = True
            live_manifest = {}
        else:
            if current_sidecar is None:
                return "conflict", [], f"{skill.name}: foreign skill directory exists without sync sidecar"
            live_manifest = dict(current_sidecar)

        skill_fd = _open_dir_nofollow_fd(root_fd, skill.name, skill_target)
        try:
            for sfile, _ in to_write:
                rel_parts = Path(sfile.relpath).parts
                parent_fd = _ensure_dir_chain_fd(skill_fd, rel_parts[:-1])
                try:
                    expected_hash = expected_disk_hashes.get(sfile.relpath)
                    if expected_hash is None:
                        ok, write_err = _create_new_file_fd(
                            parent_fd, rel_parts[-1], sfile.content, mode=0o644
                        )
                    else:
                        ok, write_err = _write_existing_managed_file_fd(
                            parent_fd, rel_parts[-1], expected_hash, sfile.content
                        )
                    if not ok:
                        return "conflict", [], f"{skill.name}/{sfile.relpath}: {write_err}"
                    live_manifest[sfile.relpath] = sfile.sha256
                    mutated = True
                finally:
                    os.close(parent_fd)

            removed_rels: List[str] = []
            for relpath, recorded_hash in to_remove:
                rel_parts = Path(relpath).parts
                parent_fd = _open_rel_parent_ro(skill_fd, rel_parts[:-1])
                if parent_fd is None:
                    live_manifest.pop(relpath, None)
                    mutated = True
                    continue
                try:
                    del_status, del_err = _unlink_verified_regular_fd(
                        parent_fd, rel_parts[-1], recorded_hash
                    )
                    if del_status == "deleted":
                        live_manifest.pop(relpath, None)
                        mutated = True
                        removed_rels.append(relpath)
                    elif del_status == "missing":
                        live_manifest.pop(relpath, None)
                        mutated = True
                    else:
                        live_manifest[relpath] = recorded_hash
                        mutated = True
                        return "conflict", [], f"{skill.name}/{relpath}: {del_err}"
                finally:
                    os.close(parent_fd)

            if removed_rels:
                _prune_empty_dirs(skill_target, removed_rels)
        finally:
            os.close(skill_fd)
            if skill_created_now or mutated:
                live_manifest.update(preserved_managed)
                _atomic_write_json_fd(
                    root_fd,
                    _sidecar_name(skill.name),
                    {
                        "version": SIDECAR_VERSION,
                        "managed_by": SIDECAR_MANAGED_BY,
                        "skill": skill.name,
                        "files": live_manifest,
                    },
                    mode=0o644,
                )
    finally:
        os.close(root_fd)

    return status, actions, None


def _prune_removed_skills(
    target_root: Path,
    active_skills: Dict[str, SkillEntry],
    *,
    dry_run: bool,
    _on_preflight_done: Optional[Any] = None,
) -> Tuple[List[str], List[Dict[str, str]], List[Dict[str, str]]]:
    removed: List[str] = []
    file_actions: List[Dict[str, str]] = []
    conflicts: List[Dict[str, str]] = []
    if not target_root.exists() or not target_root.is_dir():
        return removed, file_actions, conflicts

    nofollow = _require_nofollow_support()
    root_fd = os.open(str(target_root), os.O_RDONLY | os.O_DIRECTORY | nofollow)
    try:
        for entry in sorted(os.scandir(target_root), key=lambda e: e.name):
            if not entry.name.startswith(".") or not entry.name.endswith(SIDECAR_SUFFIX):
                continue
            skill_name = entry.name[1 : -len(SIDECAR_SUFFIX)]
            if not SKILL_NAME_RE.match(skill_name) or skill_name in active_skills:
                continue

            sidecar_files, err = _read_sidecar_fd(root_fd, skill_name)
            if err is not None:
                conflicts.append({"skill": skill_name, "reason": f"{skill_name}: {err}"})
                continue
            if sidecar_files is None:
                continue

            skill_dir = target_root / skill_name
            try:
                st = os.lstat(skill_dir)
                dir_exists = True
            except FileNotFoundError:
                st = None
                dir_exists = False

            if dir_exists and (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)):
                conflicts.append(
                    {"skill": skill_name, "reason": f"{skill_name}: target skill path is a symlink or non-directory"}
                )
                continue

            to_remove: List[Tuple[str, str]] = []
            preserved: Dict[str, str] = {}
            if dir_exists:
                skill_fd = _open_dir_nofollow_fd(root_fd, skill_name, skill_dir)
                try:
                    for relpath, recorded_hash in sidecar_files.items():
                        rel_parts = Path(relpath).parts
                        parent_fd = _open_rel_parent_ro(skill_fd, rel_parts[:-1])
                        if parent_fd is None:
                            continue
                        try:
                            kind, disk_hash = _inspect_file_fd(parent_fd, rel_parts[-1])
                        finally:
                            os.close(parent_fd)
                        if kind == "symlink":
                            preserved[relpath] = recorded_hash
                            continue
                        if kind != "regular":
                            continue
                        # Never delete externally modified managed files, even with --force
                        if disk_hash == recorded_hash:
                            to_remove.append((relpath, recorded_hash))
                        else:
                            preserved[relpath] = recorded_hash
                finally:
                    os.close(skill_fd)

            for relpath, _ in to_remove:
                file_actions.append({"action": "delete", "path": f"{skill_name}/{relpath}"})

            if to_remove or (not preserved and not dir_exists):
                removed.append(skill_name)
            elif not preserved and dir_exists and not any(skill_dir.iterdir()):
                removed.append(skill_name)

            if dry_run:
                continue

            if _on_preflight_done is not None:
                _on_preflight_done(skill_name)

            removed_rels: List[str] = []
            if dir_exists:
                skill_fd = _open_dir_nofollow_fd(root_fd, skill_name, skill_dir)
                try:
                    for relpath, recorded_hash in to_remove:
                        rel_parts = Path(relpath).parts
                        parent_fd = _open_rel_parent_ro(skill_fd, rel_parts[:-1])
                        if parent_fd is None:
                            continue
                        try:
                            del_status, del_err = _unlink_verified_regular_fd(
                                parent_fd, rel_parts[-1], recorded_hash
                            )
                            if del_status == "deleted":
                                removed_rels.append(relpath)
                            elif del_status == "conflict":
                                preserved[relpath] = recorded_hash
                                conflicts.append(
                                    {"skill": skill_name, "reason": f"{skill_name}/{relpath}: {del_err}"}
                                )
                        finally:
                            os.close(parent_fd)
                finally:
                    os.close(skill_fd)

                if removed_rels:
                    _prune_empty_dirs(skill_dir, removed_rels)

            has_remaining_entries = dir_exists and any(skill_dir.iterdir())
            if preserved or has_remaining_entries:
                _atomic_write_json_fd(
                    root_fd,
                    _sidecar_name(skill_name),
                    {
                        "version": SIDECAR_VERSION,
                        "managed_by": SIDECAR_MANAGED_BY,
                        "skill": skill_name,
                        "files": preserved,
                    },
                    mode=0o644,
                )
            else:
                if dir_exists:
                    try:
                        os.rmdir(skill_name, dir_fd=root_fd)
                    except OSError:
                        pass
                if not dir_exists or not skill_dir.exists():
                    try:
                        os.unlink(_sidecar_name(skill_name), dir_fd=root_fd)
                    except FileNotFoundError:
                        pass
    finally:
        os.close(root_fd)

    return removed, file_actions, conflicts


def _status_path(state_dir: Path) -> Path:
    return state_dir / STATUS_FILENAME


def run_sync(
    environ: dict,
    state_dir: Path,
    *,
    dry_run: bool = False,
    targets_filter: Optional[List[str]] = None,
    force: bool = False,
    _on_preflight_done: Optional[Any] = None,
) -> Tuple[int, dict]:
    if dry_run:
        return _run_sync(environ, state_dir, dry_run=True, targets_filter=targets_filter,
                         force=force, _on_preflight_done=_on_preflight_done)

    import fcntl

    catalog = resolve_catalog_dir(environ)
    targets = filter_targets(resolve_targets(environ), targets_filter)
    _validate_target_and_layout(catalog, targets, state_dir)
    _assert_no_symlink_ancestors(state_dir, kind="state directory")
    state_dir.mkdir(parents=True, exist_ok=True)
    state_fd = os.open(str(state_dir), os.O_RDONLY | os.O_DIRECTORY | _require_nofollow_support())
    try:
        lock_fd = os.open("skills-sync.lock", os.O_RDWR | os.O_CREAT | _require_nofollow_support(),
                          0o600, dir_fd=state_fd)
        try:
            if not stat.S_ISREG(os.fstat(lock_fd).st_mode):
                raise SkillsSyncError("skills sync lock is not a regular file")
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                return _run_sync(environ, state_dir, targets_filter=targets_filter,
                                 force=force, _on_preflight_done=_on_preflight_done)
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
    finally:
        os.close(state_fd)


def _run_sync(
    environ: dict,
    state_dir: Path,
    *,
    dry_run: bool = False,
    targets_filter: Optional[List[str]] = None,
    force: bool = False,
    _on_preflight_done: Optional[Any] = None,
) -> Tuple[int, dict]:
    catalog_dir = resolve_catalog_dir(environ)
    all_targets = resolve_targets(environ)
    selected_targets = filter_targets(all_targets, targets_filter)
    _validate_target_and_layout(catalog_dir, selected_targets, state_dir)

    skills = load_catalog(catalog_dir)

    target_reports: List[dict] = []
    has_conflicts = False

    for target_name, target_root in selected_targets.items():
        res = TargetSyncResult(target=target_name, path=str(target_root))
        for skill in skills.values():
            outcome, actions, reason = _sync_skill_to_target(
                skill,
                target_root,
                dry_run=dry_run,
                force=force,
                _on_preflight_done=_on_preflight_done,
            )
            res.file_actions.extend(actions)
            if outcome == "created":
                res.created.append(skill.name)
            elif outcome == "updated":
                res.updated.append(skill.name)
            elif outcome == "unchanged":
                res.unchanged.append(skill.name)
            elif outcome == "conflict":
                has_conflicts = True
                res.conflicts.append(
                    {"skill": skill.name, "reason": reason or "conflict"}
                )

        removed, prune_actions, prune_conflicts = _prune_removed_skills(
            target_root,
            skills,
            dry_run=dry_run,
            _on_preflight_done=_on_preflight_done,
        )
        res.removed.extend(removed)
        res.file_actions.extend(prune_actions)
        for conflict in prune_conflicts:
            has_conflicts = True
            res.conflicts.append(
                {
                    "skill": conflict["skill"],
                    "reason": conflict["reason"],
                }
            )

        target_reports.append(
            {
                "target": res.target,
                "path": res.path,
                "created": res.created,
                "updated": res.updated,
                "unchanged": res.unchanged,
                "removed": res.removed,
                "file_actions": res.file_actions,
                "conflicts": res.conflicts,
            }
        )

    raw_summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "force": force,
        "ok": not has_conflicts,
        "catalog_dir": str(catalog_dir),
        "skills": {
            name: {rel: sf.sha256 for rel, sf in entry.files.items()}
            for name, entry in skills.items()
        },
        "targets": target_reports,
    }
    summary = _mask_obj(raw_summary)

    if not dry_run:
        _assert_no_symlink_ancestors(state_dir, kind="state directory")
        state_dir.mkdir(parents=True, exist_ok=True)
        nofollow = _require_nofollow_support()
        state_fd = os.open(str(state_dir), os.O_RDONLY | os.O_DIRECTORY | nofollow)
        try:
            _atomic_write_json_fd(state_fd, STATUS_FILENAME, summary, mode=0o600)
        finally:
            os.close(state_fd)

    return (1 if has_conflicts else 0), summary


def read_status(state_dir: Path) -> Optional[dict]:
    path = _status_path(state_dir)
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise SkillsSyncError(f"status file is not a regular non-symlink file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SkillsSyncError(f"corrupt skills sync status file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SkillsSyncError(f"invalid skills sync status format in {path}")
    return _mask_obj(data)


def format_sync_report(summary: dict, environ: dict | None = None) -> str:
    prefix = "[dry-run] " if summary.get("dry_run") else ""
    lines = [
        f"{prefix}skills sync: catalog={summary['catalog_dir']} ({len(summary['skills'])} skill(s))"
    ]
    for tgt in summary.get("targets", []):
        parts = []
        for key in ("created", "updated", "unchanged", "removed"):
            items = tgt.get(key, [])
            if items:
                parts.append(f"{key}={','.join(items)}")
        summary_str = " ".join(parts) if parts else "no-changes"
        lines.append(f"  {tgt['target']} ({tgt['path']}): {summary_str}")
        if summary.get("dry_run"):
            for act in tgt.get("file_actions", []):
                lines.append(f"    {act['action']}: {act['path']}")
        for conflict in tgt.get("conflicts", []):
            lines.append(f"    CONFLICT: {conflict['reason']}")
    return _mask_unconditional("\n".join(lines))


def format_status_report(summary: Optional[dict], environ: dict | None = None) -> str:
    if summary is None:
        return "skills status: no sync recorded yet"
    state_label = "ok" if summary.get("ok") else "conflicts"
    lines = [
        f"skills status: {state_label} at {summary.get('timestamp', 'unknown')} "
        f"(catalog={summary.get('catalog_dir', 'unknown')}, "
        f"{len(summary.get('skills', {}))} skill(s))"
    ]
    for tgt in summary.get("targets", []):
        parts = []
        for key in ("created", "updated", "unchanged", "removed"):
            items = tgt.get(key, [])
            if items:
                parts.append(f"{key}={','.join(items)}")
        summary_str = " ".join(parts) if parts else "no-changes"
        lines.append(f"  {tgt['target']} ({tgt['path']}): {summary_str}")
        for conflict in tgt.get("conflicts", []):
            lines.append(f"    CONFLICT: {conflict['reason']}")
    return _mask_unconditional("\n".join(lines))
