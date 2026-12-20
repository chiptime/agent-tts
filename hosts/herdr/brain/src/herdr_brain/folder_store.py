"""Folder favourites and roots-bounded folder browsing (P132-35a): a pure,
standalone mirror of Collie ``bridge/folders.ts`` + ``folder-browse.ts``
with Brain's stricter guarantee.

Two independent pieces live here and neither imports the server:

1. :class:`FolderFavouritesStore` keeps the folders the operator starred::

       <state_dir>/folder-favourites.json
       {"v": 1, "favourites": ["/srv/app", ...]}

   STRINGS, NEVER PATHS: nothing here opens, stats or resolves a stored
   folder. The server offered it, the file holds it, the phone gets it
   back, and the only operations on it are string equality and one
   trailing slash dropped. A folder that no longer exists stays until the
   operator unstars it. A star is only accepted for a string the caller
   says was already OFFERED (roots + recents), never an invented one, and
   at most :data:`MAX_FAVOURITES` are kept: the next one is a typed
   refusal, never a silent drop. The state dir is 0700 and the file 0600,
   written with tmp + fsync + chmod + ``os.replace``. A file that does not
   parse, or has another shape, reads as no favourites and is NOT
   rewritten by a read; the next explicit write supersedes it.

2. :func:`complete_folders` / :func:`browse_folders` list the sub-folders
   of ONE folder, by name. Unlike Collie (which bounds to ``$HOME``), the
   bound here is the UNION of the configured roots, on real paths: the
   target is resolved with ``os.path.realpath`` and must lie inside at
   least one resolved root. An empty root list refuses everything, and a
   root of ``/`` is ignored (it would be the whole disk).

   ONE REFUSAL: a missing path, a file, a path outside the roots, a
   symlink leading out, a ``..`` segment, a control character, a relative
   path, an unreadable folder and a non-string all raise the SAME
   :class:`UnknownPathError`, so nothing the caller sees tells them apart
   (no existence oracle outside the roots). Symlinked entries are listed
   only when they resolve to a folder inside the union, and are listed
   under their own name. Dot-folders are left out unless the fragment
   itself starts with a dot; ``.git`` is never listed. Directory reads are
   bounded (:data:`MAX_SCAN_ENTRIES` entries examined,
   :data:`MAX_SCAN_MATCHES` matches kept) before sorting, and a hit on any
   cap sets ``truncated``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Iterable, List, Optional

#: Favourites kept, in starred order. A thirteenth is refused.
MAX_FAVOURITES = 12

#: Rows one completion answers, at most.
MAX_COMPLETE = 30

#: Rows one browse answers, at most.
MAX_BROWSE = 200

#: Longest folder string accepted anywhere (Linux ``PATH_MAX``).
MAX_FOLDER_CHARS = 4096

#: Directory entries examined by one listing before the read stops.
MAX_SCAN_ENTRIES = 20_000

#: Matching folders collected by one listing before the read stops.
MAX_SCAN_MATCHES = 5_000

#: File name of the favourites file inside the state dir.
FAVOURITES_FILE = "folder-favourites.json"

_FILE_VERSION = 1

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class FolderStoreError(Exception):
    """Base class for folder-store refusals; ``code`` is the catalogued word."""

    code = "folders.error"


class FolderUnknownError(FolderStoreError):
    """A star for a string that was not offered (or cannot be a folder)."""

    code = "folders.unknown"


class FavouritesFullError(FolderStoreError):
    """The store already holds MAX_FAVOURITES favourites."""

    code = "favourites_full"


class FolderWriteError(FolderStoreError):
    """The atomic write failed; the file is left exactly as it was."""

    code = "folders.write_failed"


class UnknownPathError(FolderStoreError):
    """The one refusal of complete/browse, whatever the real reason."""

    code = "unknown-path"

    def __init__(self) -> None:
        super().__init__("unknown-path")


# -- strings ------------------------------------------------------------------


def _trim_slash(folder: str) -> str:
    """One trailing slash dropped (never the root's)."""
    return folder[:-1] if len(folder) > 1 and folder.endswith("/") else folder


def _usable_folder(raw: object) -> Optional[str]:
    """``raw`` as a favourites entry, or None. Pure string checks only."""
    if not isinstance(raw, str):
        return None
    folder = _trim_slash(raw)
    if not folder or len(folder) > MAX_FOLDER_CHARS:
        return None
    if _CONTROL_RE.search(folder) is not None:
        return None
    return folder


def _entries_of(raw: object) -> List[str]:
    """Usable, first-seen strings of one persisted array (capped)."""
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    for item in raw:
        folder = _usable_folder(item)
        if folder is not None and folder not in out:
            out.append(folder)
        if len(out) >= MAX_FAVOURITES:
            break
    return out


# -- favourites -----------------------------------------------------------------


class FolderFavouritesStore:
    """Strings-only favourites under ``state_dir`` (see module docstring).

    Every call reads the file afresh and every mutation writes before it
    answers, so a failed write leaves the file (and the answer the caller
    last saw) exactly as it was.
    """

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = Path(state_dir)
        self.path = self.state_dir / FAVOURITES_FILE
        self._lock = threading.Lock()

    # -- reads ----------------------------------------------------------------

    def load(self) -> List[str]:
        """The favourites in starred order. Corrupt, wrong-shape or
        foreign-version files read as empty and are never rewritten."""
        try:
            raw = self.path.read_text(encoding="utf-8")
            payload = json.loads(raw)
        except (OSError, UnicodeDecodeError, ValueError):
            return []
        if not isinstance(payload, dict) or payload.get("v") != _FILE_VERSION:
            return []
        return _entries_of(payload.get("favourites"))

    def list(self) -> List[str]:
        """Alias of :meth:`load`: a copy of the favourites, starred order."""
        return self.load()

    # -- writes ---------------------------------------------------------------

    def star(
        self,
        path: str,
        *,
        starred: bool,
        offered_paths: Iterable[str],
    ) -> List[str]:
        """Star (``True``) or unstar (``False``) one folder string.

        Star: only a string already in ``offered_paths`` joins the list
        (otherwise :class:`FolderUnknownError`); a favourite starred again
        changes nothing; the thirteenth distinct one raises
        :class:`FavouritesFullError`. Unstar: removes ``path`` when present
        and is a silent no-op (no write) when absent. Answers the favourites
        after the call.
        """
        with self._lock:
            current = self.load()
            folder = _usable_folder(path)
            if not starred:
                if folder is None or folder not in current:
                    return current
                rest = [item for item in current if item != folder]
                self._write(rest)
                return rest
            if folder is None:
                raise FolderUnknownError("not a folder string")
            if folder in current:
                return current
            offered = {
                trimmed
                for trimmed in (_usable_folder(item) for item in offered_paths)
                if trimmed is not None
            }
            if folder not in offered:
                raise FolderUnknownError("folder was not offered")
            if len(current) >= MAX_FAVOURITES:
                raise FavouritesFullError(
                    f"already holds {MAX_FAVOURITES} favourites"
                )
            updated = [*current, folder]
            self._write(updated)
            return updated

    def _write(self, favourites: List[str]) -> None:
        """tmp + fsync + chmod 0600 + ``os.replace``; no tmp left behind."""
        tmp_name: Optional[str] = None
        try:
            self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(self.state_dir, 0o700)
            fd, tmp_name = tempfile.mkstemp(
                dir=self.state_dir, prefix=".folder-favourites.", suffix=".tmp"
            )
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                os.fchmod(fh.fileno(), 0o600)
                json.dump(
                    {"v": _FILE_VERSION, "favourites": favourites},
                    fh,
                    ensure_ascii=False,
                )
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.path)
            tmp_name = None
        except OSError as exc:
            raise FolderWriteError("favourites write failed") from exc
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass


# -- roots-bounded browsing -------------------------------------------------------


def _real_roots(roots: object) -> List[str]:
    """The resolved, deduplicated roots. Strings, ``PathLike`` or objects
    with a ``.path``; relative, empty, odd and ``/`` roots are dropped."""
    try:
        items = list(roots)  # type: ignore[call-overload]
    except TypeError:
        return []
    out: List[str] = []
    for item in items:
        raw = getattr(item, "path", item)
        try:
            text = os.fspath(raw)
        except TypeError:
            continue
        if not isinstance(text, str) or not text or _CONTROL_RE.search(text):
            continue
        if not os.path.isabs(text):
            continue
        try:
            real = os.path.realpath(text)
        except (OSError, ValueError):
            continue
        if real == os.sep or real in out:
            continue
        out.append(real)
    return out


def _inside(real: str, real_roots: List[str]) -> bool:
    """Whether ``real`` equals or lies below at least one resolved root."""
    for root in real_roots:
        try:
            if os.path.commonpath([real, root]) == root:
                return True
        except ValueError:
            continue
    return False


def _checked_text(raw: object) -> str:
    """The input as written when it may be a path at all; else refuse."""
    if not isinstance(raw, str) or not raw or len(raw) > MAX_FOLDER_CHARS:
        raise UnknownPathError()
    if _CONTROL_RE.search(raw) is not None or not os.path.isabs(raw):
        raise UnknownPathError()
    if ".." in raw.split("/"):
        raise UnknownPathError()
    return raw


def _contained_dir(folder: str, real_roots: List[str]) -> str:
    """Real path of ``folder`` when it is a directory inside the union."""
    try:
        real = os.path.realpath(folder)
        if not _inside(real, real_roots) or not os.path.isdir(real):
            raise UnknownPathError()
    except (OSError, ValueError):
        raise UnknownPathError() from None
    return real


def _is_git(entry_real: str) -> bool:
    """Whether an entry named ``.git`` exists (never followed)."""
    return os.path.lexists(os.path.join(entry_real, ".git"))


def _list_folders(
    real: str,
    shown: str,
    fragment: str,
    real_roots: List[str],
    *,
    contains: bool,
    cap: int,
    with_git: bool,
) -> dict:
    """Sub-folders of ``real`` whose names match ``fragment`` (case-folded).

    ``contains`` ranks names that start with the fragment first, then the
    ones that merely contain it; otherwise only prefix matches are kept.
    ``shown`` is the spelling the caller asked with: rows are reported
    under it and under their own name, never under a symlink target.
    """
    needle = fragment.casefold()
    dots = fragment.startswith(".")
    found: List[tuple] = []
    more = False
    examined = 0
    try:
        with os.scandir(real) as listing:
            for entry in listing:
                examined += 1
                if examined > MAX_SCAN_ENTRIES:
                    more = True
                    break
                name = entry.name
                if name == ".git" or (name.startswith(".") and not dots):
                    continue
                folded = name.casefold()
                if not (needle in folded if contains else folded.startswith(needle)):
                    continue
                try:
                    if entry.is_symlink():
                        link = True
                    elif entry.is_dir(follow_symlinks=False):
                        link = False
                    else:
                        continue
                except OSError:
                    continue
                if len(found) >= MAX_SCAN_MATCHES:
                    more = True
                    break
                found.append((name, link))
    except OSError:
        raise UnknownPathError() from None

    kept = []
    for name, link in found:
        at = os.path.join(real, name)
        if link:
            try:
                target = os.path.realpath(at)
                if not _inside(target, real_roots) or not os.path.isdir(target):
                    continue
            except (OSError, ValueError):
                continue
            kept.append((name, target))
        else:
            kept.append((name, at))

    def rank(item: tuple) -> tuple:
        folded = item[0].casefold()
        late = 1 if contains and not folded.startswith(needle) else 0
        return (late, folded, item[0])

    kept.sort(key=rank)
    rows = []
    for name, entry_real in kept[:cap]:
        row = {"name": name, "path": os.path.join(shown, name)}
        if with_git:
            row["is_git"] = _is_git(entry_real)
        rows.append(row)
    return {"folders": rows, "truncated": more or len(kept) > cap}


def complete_folders(query: str, roots: Iterable) -> dict:
    """Typeahead for one folder field, bounded to the union of ``roots``.

    ``query`` is an ABSOLUTE path split at its last ``/``: the part before
    it is the folder to list (it must exist and lie inside the union; there
    is no walk up) and the part after it the name fragment. Names that
    start with the fragment come first, then names that contain it; at most
    :data:`MAX_COMPLETE` rows of ``{"name", "path"}``. Every refusal is
    :class:`UnknownPathError`.
    """
    text = _checked_text(query)
    real_roots = _real_roots(roots)
    if not real_roots:
        raise UnknownPathError()
    folder_text, _, fragment = text.rpartition("/")
    shown = os.path.normpath(folder_text or "/")
    real = _contained_dir(shown, real_roots)
    listed = _list_folders(
        real, shown, fragment, real_roots, contains=True, cap=MAX_COMPLETE, with_git=False
    )
    return listed


def browse_folders(path: str, roots: Iterable) -> dict:
    """The sub-folders of ``path``, bounded to the union of ``roots``.

    Answers ``{"path", "parent", "folders", "truncated"}``: ``path`` as
    asked (normalised), ``parent`` its parent when that is inside the union
    (else ``None``), and at most :data:`MAX_BROWSE` rows of
    ``{"name", "path", "is_git"}`` sorted by name. Every refusal is
    :class:`UnknownPathError`.
    """
    text = _checked_text(path)
    real_roots = _real_roots(roots)
    if not real_roots:
        raise UnknownPathError()
    shown = os.path.normpath(text)
    real = _contained_dir(shown, real_roots)
    listed = _list_folders(
        real, shown, "", real_roots, contains=False, cap=MAX_BROWSE, with_git=True
    )
    parent: Optional[str] = None
    if shown != os.sep:
        candidate = os.path.dirname(shown)
        try:
            if _inside(os.path.realpath(candidate), real_roots):
                parent = candidate
        except (OSError, ValueError):
            parent = None
    return {"path": shown, "parent": parent, **listed}
