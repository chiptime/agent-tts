"""Added launchers: recipe-only rows persisted under the state dir (P132-38).

    <state_dir>/launchers-added.json
    {"v": 1, "entries": [
      {"id": "added-0123456789", "label": "Opus", "harness": "claude",
       "options": {"model": "opus"}, "argv": ["claude", "--model", "opus"],
       "recipe_version": 1}]}

Every row is a RECIPE (:mod:`herdr_brain.recipes`): the client sent
``{label, harness, options}`` and the ``argv`` was built server-side from
the versioned table. Nothing here accepts an argv. The operator's own
``launchers.toml`` is a different file and is never opened for writing by
this module — added rows merge into the launcher allowlist READ-ONLY, as
:class:`~herdr_brain.operator_config.Launcher` rows through
:meth:`AddedLaunchersStore.launcher_rows`.

Discipline, in order:

* **Re-verified on read (S2).** Every structurally valid row is handed to
  :func:`herdr_brain.recipes.reverify_entry`; one that no longer
  reconstructs its exact command line (tampered, stale recipe version,
  unknown harness or option, bad label or id) is skipped while its healthy
  siblings keep serving. The store is NOT corrupt for that.
* **Fail-closed on a corrupt file (S3).** Malformed JSON, a foreign
  version, or a wrong shape reads as EMPTY and marks the store corrupt;
  while corrupt, every mutation is a typed :class:`CorruptStoreError` and
  the file is left byte-identical. Nothing ever overwrites a file it could
  not understand — the operator fixes or removes it by hand.
* **Bounded and deduplicated (S3).** At most :data:`MAX_ADDED_LAUNCHERS`
  rows; a row whose canonical argv equals an existing one is a typed
  :class:`DuplicateLauncherError`, whatever its label.
* **Private and atomic.** State dir 0700, file 0600, tmp + fsync +
  ``os.replace``, serialized behind a lock; a failed write leaves the file
  exactly as it was and no tmp behind.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, List, Mapping, Tuple

from . import recipes
from .operator_config import Launcher

#: Added launchers kept, in added order. A twenty-first is refused.
MAX_ADDED_LAUNCHERS = 20

#: Longest label accepted (the tab title the mux shows).
MAX_LABEL_CHARS = 48

#: File name of the store inside the state dir.
ADDED_LAUNCHERS_FILE = "launchers-added.json"

#: Schema version of the file itself (the per-row recipe version is separate).
_FILE_VERSION = 1

#: Ids are minted here and only here: this exact shape, nothing else
#: (``\Z`` so a trailing newline never slips through).
ENTRY_ID_RE = re.compile(r"\Aadded-[0-9a-f]{10}\Z")

_ENTRY_KEYS = frozenset({"id", "label", "harness", "options", "argv", "recipe_version"})

# The typed-line policy of operator_config's argv rows: line/paragraph
# separators and Bidi controls never render in a tab title.
_LABEL_FORBIDDEN = frozenset(
    "\u2028\u2029\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)


class LaunchersAddedError(Exception):
    """Base class for added-launcher refusals; ``code`` is the typed word."""

    code = "launchers.error"


class InvalidLabelError(LaunchersAddedError):
    """The label is empty, too long, not a string or carries control chars."""

    code = "launchers.invalid_label"


class DuplicateLauncherError(LaunchersAddedError):
    """An existing row already runs the same command line."""

    code = "launchers.duplicate"


class LaunchersLimitError(LaunchersAddedError):
    """The store already holds :data:`MAX_ADDED_LAUNCHERS` rows."""

    code = "launchers.limit_reached"


class CorruptStoreError(LaunchersAddedError):
    """The file cannot be understood; writes are blocked until it is fixed."""

    code = "launchers.corrupt"


class UnknownEntryError(LaunchersAddedError):
    """No verified row carries the requested id."""

    code = "launchers.unknown"


class LauncherWriteError(LaunchersAddedError):
    """The atomic write failed; the file is left exactly as it was."""

    code = "launchers.write_failed"


@dataclass(frozen=True)
class AddedLauncher:
    """One verified recipe row. ``argv`` is always the table's rebuild."""

    id: str
    label: str
    harness: str
    options: Mapping[str, Any]
    argv: Tuple[str, ...]
    recipe_version: int

    @property
    def no_prompts(self) -> bool:
        return bool(self.options.get("no_prompts", False))

    def as_row(self) -> dict:
        """The persisted shape (exactly :data:`_ENTRY_KEYS`)."""
        return {
            "id": self.id,
            "label": self.label,
            "harness": self.harness,
            "options": dict(self.options),
            "argv": list(self.argv),
            "recipe_version": self.recipe_version,
        }

    def as_launcher(self) -> Launcher:
        """The operator-allowlist shape: a shell launcher with no cwd."""
        return Launcher(
            id=self.id,
            label=self.label,
            argv=self.argv,
            cwd=None,
            no_prompts=self.no_prompts,
        )


def sanitize_label(raw: object) -> str:
    """The label as stored: stripped, non-empty, at most
    :data:`MAX_LABEL_CHARS`, free of control characters. Anything else is
    :class:`InvalidLabelError` — a label is never sanitized into shape."""
    if not isinstance(raw, str):
        raise InvalidLabelError("label must be a string")
    label = raw.strip()
    if not label:
        raise InvalidLabelError("label must not be empty")
    if len(label) > MAX_LABEL_CHARS:
        raise InvalidLabelError(f"label must not exceed {MAX_LABEL_CHARS} characters")
    if any(unicodedata.category(char) == "Cc" for char in label) or not _LABEL_FORBIDDEN.isdisjoint(label):
        raise InvalidLabelError("label must not contain control characters")
    return label


def valid_entry_id(raw: object) -> bool:
    """Whether ``raw`` has the exact shape ids are minted with."""
    return isinstance(raw, str) and ENTRY_ID_RE.match(raw) is not None


def _mint_id() -> str:
    """A fresh id in the one shape :data:`ENTRY_ID_RE` accepts (50 random bits)."""
    return f"added-{secrets.token_hex(5)}"


def _structural_rows(payload: object) -> Tuple[List[dict], bool]:
    """``(rows, corrupt)``: the whole file is one schema; any deviation
    (foreign version, wrong shape, a malformed or duplicated row) makes
    the FILE corrupt, so nothing can be written over it."""
    if not isinstance(payload, dict) or set(payload) != {"v", "entries"}:
        return [], True
    version = payload["v"]
    if isinstance(version, bool) or not isinstance(version, int) or version != _FILE_VERSION:
        return [], True
    entries = payload["entries"]
    if not isinstance(entries, list):
        return [], True
    seen: set = set()
    for row in entries:
        if not isinstance(row, dict) or set(row) != _ENTRY_KEYS:
            return [], True
        recipe_version = row["recipe_version"]
        if not (
            isinstance(row["id"], str)
            and isinstance(row["label"], str)
            and isinstance(row["harness"], str)
            and isinstance(row["options"], dict)
            and isinstance(row["argv"], list)
            and all(isinstance(part, str) for part in row["argv"])
            and isinstance(recipe_version, int)
            and not isinstance(recipe_version, bool)
        ):
            return [], True
        if row["id"] in seen:
            return [], True
        seen.add(row["id"])
    return entries, False


def _verified(rows: List[dict]) -> List[AddedLauncher]:
    """The rows that still reconstruct (S2); the others are skipped."""
    out: List[AddedLauncher] = []
    for row in rows:
        if not valid_entry_id(row["id"]):
            continue
        try:
            label = sanitize_label(row["label"])
        except InvalidLabelError:
            continue
        if not recipes.reverify_entry(row):
            continue
        try:
            _name, options, _argv = recipes.resolve_recipe(row["harness"], row["options"])
        except recipes.RecipeError:
            continue  # unreachable after reverify; kept for totality
        out.append(
            AddedLauncher(
                id=row["id"],
                label=label,
                harness=row["harness"],
                options=options,
                argv=tuple(row["argv"]),
                recipe_version=row["recipe_version"],
            )
        )
    return out


class AddedLaunchersStore:
    """The state-dir store (see module docstring).

    Every call reads the file afresh and every mutation writes before it
    answers, so a failed write leaves the file — and the answer the caller
    last saw — exactly as they were. Reads never raise and never create
    the file; mutations raise the typed errors above.
    """

    def __init__(self, state_dir: Path | str) -> None:
        self.state_dir = Path(state_dir)
        self.path = self.state_dir / ADDED_LAUNCHERS_FILE
        self._lock = threading.Lock()

    # -- reads ----------------------------------------------------------------

    def _read(self) -> Tuple[List[dict], bool]:
        """``(raw rows, corrupt)``; a missing file is empty, not corrupt."""
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return [], False
        except (OSError, UnicodeDecodeError):
            return [], True
        try:
            payload = json.loads(raw)
        except ValueError:
            return [], True
        return _structural_rows(payload)

    def snapshot(self) -> Tuple[List[AddedLauncher], bool]:
        """``(verified entries, corrupt)`` from ONE read of the file."""
        rows, corrupt = self._read()
        if corrupt:
            return [], True
        return _verified(rows), False

    def load(self) -> List[AddedLauncher]:
        """The verified entries in added order; EMPTY while corrupt (S3)."""
        return self.snapshot()[0]

    def list_entries(self) -> List[AddedLauncher]:
        """A copy of :meth:`load`, in added order."""
        return self.load()

    def is_corrupt(self) -> bool:
        return self.snapshot()[1]

    def launcher_rows(self) -> Tuple[Launcher, ...]:
        """The verified entries as allowlist rows for the read-only merge."""
        return tuple(entry.as_launcher() for entry in self.load())

    # -- writes -------------------------------------------------------------

    def add_entry(self, label: object, harness: object, options: object) -> AddedLauncher:
        """Append one recipe row and answer it.

        Validation happens before anything is read or written: the label
        (:class:`InvalidLabelError`) and the recipe
        (:class:`herdr_brain.recipes.RecipeError`) must both stand. Then a
        corrupt store refuses, a row with the same command line is a
        duplicate, and a full store is at its limit — in that order, so
        the answer names the most specific reason.
        """
        clean_label = sanitize_label(label)
        name, canonical, argv = recipes.resolve_recipe(harness, options)
        with self._lock:
            rows, corrupt = self._read()
            if corrupt:
                raise CorruptStoreError("launchers-added.json is corrupt")
            current = _verified(rows)
            if any(entry.argv == argv for entry in current):
                raise DuplicateLauncherError("an added launcher runs the same command line")
            if len(current) >= MAX_ADDED_LAUNCHERS:
                raise LaunchersLimitError(
                    f"already holds {MAX_ADDED_LAUNCHERS} added launchers"
                )
            entry = AddedLauncher(
                id=self._fresh_id(current),
                label=clean_label,
                harness=name,
                options=canonical,
                argv=argv,
                recipe_version=recipes.RECIPE_TABLE_VERSION,
            )
            self._write([item.as_row() for item in current] + [entry.as_row()])
            return entry

    def remove_entry(self, entry_id: str) -> None:
        """Remove one verified row; an id that is not there (or no longer
        reconstructs) is :class:`UnknownEntryError`."""
        with self._lock:
            rows, corrupt = self._read()
            if corrupt:
                raise CorruptStoreError("launchers-added.json is corrupt")
            current = _verified(rows)
            remaining = [item for item in current if item.id != entry_id]
            if len(remaining) == len(current):
                raise UnknownEntryError("no such added launcher")
            self._write([item.as_row() for item in remaining])

    def rename_entry(self, entry_id: str, label: object) -> AddedLauncher:
        """Relabel one verified row (the recipe is untouched) and answer it."""
        clean_label = sanitize_label(label)
        with self._lock:
            rows, corrupt = self._read()
            if corrupt:
                raise CorruptStoreError("launchers-added.json is corrupt")
            current = _verified(rows)
            index = next((i for i, item in enumerate(current) if item.id == entry_id), None)
            if index is None:
                raise UnknownEntryError("no such added launcher")
            renamed = replace(current[index], label=clean_label)
            updated = [*current[:index], renamed, *current[index + 1:]]
            self._write([item.as_row() for item in updated])
            return renamed

    # -- helpers -------------------------------------------------------------

    def _fresh_id(self, current: List[AddedLauncher]) -> str:
        taken = {item.id for item in current}
        candidate = _mint_id()
        while candidate in taken:
            candidate = _mint_id()
        return candidate

    def _write(self, rows: List[dict]) -> None:
        """tmp + fsync + 0600 + ``os.replace``; no tmp left behind."""
        tmp_name: Optional[str] = None
        try:
            self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(self.state_dir, 0o700)
            fd, tmp_name = tempfile.mkstemp(
                dir=self.state_dir, prefix=".launchers-added.", suffix=".tmp"
            )
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                os.fchmod(fh.fileno(), 0o600)
                json.dump(
                    {"v": _FILE_VERSION, "entries": rows}, fh, ensure_ascii=False
                )
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.path)
            tmp_name = None
            self._fsync_dir()
        except OSError as exc:
            raise LauncherWriteError("launchers-added write failed") from exc
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def _fsync_dir(self) -> None:
        """Best effort: make the rename itself durable too."""
        try:
            fd = os.open(self.state_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)
