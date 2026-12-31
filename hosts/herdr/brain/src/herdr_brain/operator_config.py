"""Operator-authored rows: quick replies, commands, key presets, launchers.

Four TOML files under the brain's config directory (default
``~/.config/herdr-brain``, overridable via ``HERDR_BRAIN_CONFIG_DIR``)
turn the operator's own habits into panel surfaces:

* ``quick-replies.toml`` — one-tap phrases for the reply dock, sent
  verbatim through the existing reply path;
* ``commands.toml`` — the slash palette for agent panes;
* ``keys.toml`` — labelled presets that may only draw keys from the
  existing send-key allowlist (same budget as a dialog answer);
* ``launchers.toml`` — the ONLY executable surface: an allowlist of
  exact argv rows. A client NAMES a row by its id and never supplies a
  command line; rows carrying control characters are skipped, not
  sanitized — an embedded newline could type a second line the operator
  never reviewed.
* ``roots.toml`` — the allowed cwd roots a PWA-launched session may
  start in (doc 03 §2); path rows stored resolved, fail-closed at the
  launch route when unconfigured. Not a dock surface: it stays out of
  the ``config check`` report.

Validation is row by row, pure and total: a malformed row is discarded
with one reported reason (file, row, reason) while its healthy siblings
keep serving. An unparsable dock file keeps its last valid rows, if any;
a missing or unreadable file clears that surface. Files reload by mtime
on the next request — one cheap ``stat`` per surface under a lock.

Added launchers (P132-38, ``launchers_added.py``) are a SEPARATE store
under the state dir. They merge into the launcher allowlist READ-ONLY
through :meth:`OperatorConfig.attach_added_launchers`: ``launchers()`` then
answers the TOML rows followed by the added rows, so an added row launches
through the unchanged ``launch_plan`` gate (``no_prompts`` included) and
nothing here ever writes ``launchers.toml``. The ``config check`` report
keeps counting TOML rows only.
"""

from __future__ import annotations

import logging
import os
import shlex
import threading
import tomllib
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Dict, NamedTuple, Optional, Protocol, Tuple

from .herdr import MAX_SEND_KEYS, PRESET_KEY_ALLOWLIST

logger = logging.getLogger(__name__)

#: Directory override for the four operator files; empty or unset falls
#: back to the XDG config home (same convention as ``config.env``).
ENV_CONFIG_DIR = "HERDR_BRAIN_CONFIG_DIR"

#: Directory name under the XDG config home.
CONFIG_DIRNAME = "herdr-brain"

FILE_QUICK_REPLIES = "quick-replies.toml"
FILE_COMMANDS = "commands.toml"
FILE_KEYS = "keys.toml"
FILE_LAUNCHERS = "launchers.toml"
FILE_ROOTS = "roots.toml"

TABLE_REPLIES = "replies"
TABLE_COMMANDS = "commands"
TABLE_KEYS = "keys"
TABLE_LAUNCHERS = "launchers"
TABLE_ROOTS = "roots"


# ── rows and reports ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Issue:
    """One validation finding: a skipped row, or a whole broken file.

    ``row`` is ``0`` for file-level problems and otherwise the 1-based
    ordinal of the row inside its ``[[table]]`` array.
    """

    file: str
    row: int
    reason: str

    def describe(self) -> str:
        where = self.file if self.row == 0 else f"{self.file} row {self.row}"
        return f"{where}: {self.reason}"


@dataclass(frozen=True)
class QuickReply:
    """A one-tap phrase for the reply dock."""

    id: str
    label: str
    text: str
    scope: str  # "" = global


@dataclass(frozen=True)
class Command:
    """A slash palette entry; the command text starts with ``/`` and may
    keep a trailing space as an argument hint (the composer then stays
    on ``/cmd `` instead of sending). PN-20: ``confirm`` marks a row the
    operator wants ALWAYS confirmed before it sends — additive, plain
    rows load and behave exactly as before."""

    id: str
    label: str
    command: str
    scope: str
    confirm: bool = False


@dataclass(frozen=True)
class KeyPreset:
    """A labelled sequence over the existing send-key allowlist.
    PN-20: ``danger`` marks a row the dock arms before it sends —
    additive, plain rows keep today's one-tap behavior."""

    id: str
    label: str
    keys: Tuple[str, ...]
    scope: str
    danger: bool = False


@dataclass(frozen=True)
class Launcher:
    """One allowlisted argv row. Launchers start shells only."""

    id: str
    label: str
    argv: Tuple[str, ...]
    cwd: Optional[str]
    no_prompts: bool


@dataclass(frozen=True)
class Root:
    """One allowed working-directory root for the PWA "New" sheet.

    ``path`` is stored RESOLVED (symlinks and ``..`` collapsed by
    :func:`Path.resolve`) so the launch route's containment check
    compares like with like; ``label`` is the operator's optional
    display name (``""`` when absent)."""

    path: str
    label: str


@dataclass(frozen=True)
class LaunchPlan:
    """The exact execution a launcher row resolves to.

    ``command_line`` is the shell-quoting of ``argv`` for the one place
    it is ever needed: typing the line into a fresh shell tab. It is
    derived ONLY from operator-authored argv — never from client input.
    """

    row_id: str
    label: str
    argv: Tuple[str, ...]
    cwd: Optional[str]
    command_line: str
    no_prompts: bool


@dataclass(frozen=True)
class PaneConfig:
    """The three dock surfaces resolved for one pane's agent family."""

    quick_replies: Tuple[QuickReply, ...]
    commands: Tuple[Command, ...]
    key_presets: Tuple[KeyPreset, ...]


@dataclass(frozen=True)
class FileReport:
    """Per-file outcome for ``herdr-brain config check``."""

    file: str
    surface: str
    present: bool
    row_count: int
    issues: Tuple[Issue, ...]


# ── refusals ─────────────────────────────────────────────────────────────


class OperatorConfigError(RuntimeError):
    """Base class for operator-config refusals."""


class UnknownRowError(OperatorConfigError):
    """No validated row carries the requested id."""


class LaunchRefusedError(OperatorConfigError):
    """The row exists but may not run as asked (``reason`` says why)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


# ── field helpers ────────────────────────────────────────────────────────


def _has_control_characters(value: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in value)


# Match Collie's typed-line policy without stripping or rewriting argv.
# The extras are line/paragraph separators and Unicode Bidi_Control.
_TYPED_LINE_FORBIDDEN = frozenset(
    "\u2028\u2029\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)


def _slugify(label: str) -> str:
    """A stable id derived from a label: lowercase ascii alphanumerics
    joined by single dashes (``Daily standup`` → ``daily-standup``)."""
    cleaned = "".join(
        char if ("a" <= char <= "z") or ("0" <= char <= "9") else "-"
        for char in label.lower()
    )
    return "-".join(part for part in cleaned.split("-") if part)


def _text_field(row: dict, name: str) -> Tuple[Optional[str], Optional[str]]:
    """A scalar string field, or the reason it is unusable."""
    value = row.get(name)
    if value is None:
        return None, f"missing {name}"
    if not isinstance(value, str):
        return None, f"{name} must be a string"
    if not value.strip():
        return None, f"{name} must not be empty"
    if _has_control_characters(value):
        return None, f"{name} must not contain control characters"
    return value, None


# the per-surface builder: (row, candidate_id, label, scope) -> (row_obj, reason)
Builder = Callable[[dict, str, str, str], Tuple[Optional[object], Optional[str]]]


def _validated_rows(
    doc: object,
    *,
    table: str,
    file_name: str,
    allowed_fields: frozenset,
    build: Builder,
) -> Tuple[tuple, Tuple[Issue, ...]]:
    """Walks one ``[[table]]`` array: every row that fails anywhere is
    skipped with exactly one reason; survivors get a unique stable id.

    Row ordinals are the 1-based position inside the array, so a report
    names the row the operator will see when they open the file."""
    if not isinstance(doc, dict):
        return (), (Issue(file_name, 0, "document must be a table"),)
    raw = doc.get(table)
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        return (), (Issue(file_name, 0, f"[[{table}]] must be an array of tables"),)

    rows: list = []
    issues: list = []
    used_ids: set = set()
    for ordinal, row in enumerate(raw, start=1):
        if not isinstance(row, dict):
            issues.append(Issue(file_name, ordinal, "row must be a table"))
            continue
        unknown = sorted(set(row) - allowed_fields)
        if unknown:
            issues.append(Issue(file_name, ordinal, f"unknown field {unknown[0]!r}"))
            continue
        label, reason = _text_field(row, "label")
        if reason:
            issues.append(Issue(file_name, ordinal, reason))
            continue
        label = label.strip()
        scope = ""
        if "scope" in allowed_fields and row.get("scope") is not None:
            scope_value, reason = _text_field(row, "scope")
            if reason:
                issues.append(Issue(file_name, ordinal, reason))
                continue
            scope = scope_value.strip().lower()
        explicit = row.get("id") is not None
        row_id: Optional[str] = None
        if explicit:
            candidate, reason = _text_field(row, "id")
            if reason:
                issues.append(Issue(file_name, ordinal, reason))
                continue
            row_id = candidate.strip()
            if row_id in used_ids:
                issues.append(Issue(file_name, ordinal, f"duplicate id {row_id!r}"))
                continue
        else:
            row_id = _slugify(label) or f"row-{ordinal}"
        built, reason = build(row, row_id, label, scope)
        if built is None or reason:
            issues.append(Issue(file_name, ordinal, reason or "invalid row"))
            continue
        if not explicit and row_id in used_ids:
            # Two rows share a label: disambiguate deterministically
            # (``daily-standup`` then ``daily-standup-2``).
            suffix = 2
            while f"{row_id}-{suffix}" in used_ids:
                suffix += 1
            built = replace(built, id=f"{row_id}-{suffix}")  # type: ignore[arg-type]
            row_id = built.id  # type: ignore[attr-defined]
        used_ids.add(row_id)
        rows.append(built)
    return tuple(rows), tuple(issues)


# ── pure per-surface validators ─────────────────────────────────────────


def validate_quick_replies(
    doc: object, file_name: str = FILE_QUICK_REPLIES
) -> Tuple[Tuple[QuickReply, ...], Tuple[Issue, ...]]:
    """``[[replies]]`` — label + one verbatim phrase."""

    def build(row: dict, row_id: str, label: str, scope: str):
        text, reason = _text_field(row, "text")
        if reason:
            return None, reason
        return QuickReply(id=row_id, label=label, text=text, scope=scope), None

    return _validated_rows(
        doc,
        table=TABLE_REPLIES,
        file_name=file_name,
        allowed_fields=frozenset({"id", "label", "text", "scope"}),
        build=build,
    )


def validate_commands(
    doc: object, file_name: str = FILE_COMMANDS
) -> Tuple[Tuple[Command, ...], Tuple[Issue, ...]]:
    """``[[commands]]`` — label + slash text for agent panes."""

    def build(row: dict, row_id: str, label: str, scope: str):
        command, reason = _text_field(row, "command")
        if reason:
            return None, reason
        if not command.startswith("/"):
            return None, "command must start with '/'"
        confirm = row.get("confirm", False)
        if not isinstance(confirm, bool):
            return None, "confirm must be a boolean"
        return Command(id=row_id, label=label, command=command, scope=scope,
                       confirm=confirm), None

    return _validated_rows(
        doc,
        table=TABLE_COMMANDS,
        file_name=file_name,
        allowed_fields=frozenset({"id", "label", "command", "scope", "confirm"}),
        build=build,
    )


def _normalize_preset_key(raw: str) -> str:
    """Normalize reference spellings; the send allowlist still decides admission."""
    *modifiers, base = raw.strip().lower().split("+")
    if base == "escape":
        base = "esc"
    return "+".join([*dict.fromkeys(mod.strip() for mod in modifiers), base])


def validate_keys(
    doc: object, file_name: str = FILE_KEYS
) -> Tuple[Tuple[KeyPreset, ...], Tuple[Issue, ...]]:
    """``[[keys]]`` — presets that MUST stay inside the preset send-key
    allowlist (the dialog set plus the PN-20 live-probed harness
    grammar) and its key budget (the dialog-answer discipline)."""

    def build(row: dict, row_id: str, label: str, scope: str):
        keys = row.get("keys")
        if keys is None:
            return None, "missing keys"
        if not isinstance(keys, list) or not keys:
            return None, "keys must be a non-empty array of key names"
        normalized = []
        for raw in keys:
            key = _normalize_preset_key(raw) if isinstance(raw, str) else None
            if key not in PRESET_KEY_ALLOWLIST:
                return None, f"key {raw!r} is outside the send-key allowlist"
            normalized.append(key)
        if len(keys) > MAX_SEND_KEYS:
            return None, f"keys must use at most {MAX_SEND_KEYS} keys"
        danger = row.get("danger", False)
        if not isinstance(danger, bool):
            return None, "danger must be a boolean"
        return KeyPreset(id=row_id, label=label, keys=tuple(normalized), scope=scope,
                         danger=danger), None

    return _validated_rows(
        doc,
        table=TABLE_KEYS,
        file_name=file_name,
        allowed_fields=frozenset({"id", "label", "keys", "scope", "danger"}),
        build=build,
    )


def validate_launchers(
    doc: object, file_name: str = FILE_LAUNCHERS
) -> Tuple[Tuple[Launcher, ...], Tuple[Issue, ...]]:
    """``[[launchers]]`` — the argv allowlist. An array of strings only:
    a shell command line (a plain string) is rejected by shape, control
    characters are rejected by content, and ``cwd`` must be absolute
    here while its existence is a launch-time refusal."""

    def build(row: dict, row_id: str, label: str, scope: str):
        argv = row.get("argv")
        if argv is None:
            return None, "missing argv"
        if not isinstance(argv, list) or not argv:
            return None, (
                "argv must be a non-empty array of strings (never a shell command line)"
            )
        for part in argv:
            if not isinstance(part, str) or not part:
                return None, "argv must contain only non-empty strings"
            if _has_control_characters(part) or not _TYPED_LINE_FORBIDDEN.isdisjoint(part):
                return None, "argv must not contain control characters or line/paragraph separators"
        cwd = None
        if row.get("cwd") is not None:
            cwd_value, reason = _text_field(row, "cwd")
            if reason:
                return None, reason
            if not os.path.isabs(cwd_value):
                return None, "cwd must be an absolute path"
            cwd = cwd_value
        no_prompts = row.get("no_prompts", False)
        if not isinstance(no_prompts, bool):
            return None, "no_prompts must be a boolean"
        return (
            Launcher(id=row_id, label=label, argv=tuple(argv), cwd=cwd,
                     no_prompts=no_prompts),
            None,
        )

    return _validated_rows(
        doc,
        table=TABLE_LAUNCHERS,
        file_name=file_name,
        allowed_fields=frozenset({"id", "label", "argv", "cwd", "no_prompts"}),
        build=build,
    )


def validate_roots(
    doc: object, file_name: str = FILE_ROOTS
) -> Tuple[Tuple[Root, ...], Tuple[Issue, ...]]:
    """``[[roots]]`` — the allowed cwd roots for a PWA-launched session.

    Path-first rows (``label`` is optional, no id, no scope): a row
    needs one ABSOLUTE, control-character-free string. Paths are stored
    resolved so the same spelling cannot sneak past the launch check
    through a symlink or ``..``; two rows that resolve to the same
    directory are a duplicate (the first survives). Same row-by-row
    discipline as the four dock files: a malformed row is discarded
    with one reason while its healthy siblings keep serving."""

    if not isinstance(doc, dict):
        return (), (Issue(file_name, 0, "document must be a table"),)
    raw = doc.get(TABLE_ROOTS)
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        return (), (
            Issue(file_name, 0, f"[[{TABLE_ROOTS}]] must be an array of tables"),
        )

    rows: list[Root] = []
    issues: list[Issue] = []
    seen: set[str] = set()
    for ordinal, row in enumerate(raw, start=1):
        if not isinstance(row, dict):
            issues.append(Issue(file_name, ordinal, "row must be a table"))
            continue
        unknown = sorted(set(row) - {"path", "label"})
        if unknown:
            issues.append(Issue(file_name, ordinal, f"unknown field {unknown[0]!r}"))
            continue
        path_value, reason = _text_field(row, "path")
        if reason:
            issues.append(Issue(file_name, ordinal, reason))
            continue
        path_value = path_value.strip()
        if not os.path.isabs(path_value):
            issues.append(Issue(file_name, ordinal, "path must be an absolute path"))
            continue
        label = ""
        if row.get("label") is not None:
            label_value, reason = _text_field(row, "label")
            if reason:
                issues.append(Issue(file_name, ordinal, reason))
                continue
            label = label_value.strip()
        resolved = str(Path(path_value).expanduser().resolve())
        if resolved in seen:
            issues.append(Issue(file_name, ordinal, "duplicate root"))
            continue
        seen.add(resolved)
        rows.append(Root(path=resolved, label=label))
    return tuple(rows), tuple(issues)


# ── config directory ─────────────────────────────────────────────────────


def default_config_dir(environ: Optional[Dict[str, str]] = None) -> Path:
    """Explicit ``HERDR_BRAIN_CONFIG_DIR`` → XDG config home →
    ``~/.config/herdr-brain`` (the directory ``config.env`` lives in)."""
    env = os.environ if environ is None else environ
    override = str(env.get(ENV_CONFIG_DIR, "")).strip()
    if override:
        return Path(override).expanduser()
    xdg = str(env.get("XDG_CONFIG_HOME", "")).strip()
    if xdg:
        return Path(xdg).expanduser() / CONFIG_DIRNAME
    home = str(env.get("HOME", "")).strip()
    base = Path(home).expanduser() if home else Path.home()
    return base / ".config" / CONFIG_DIRNAME


# ── the mtime-cached store ───────────────────────────────────────────────


class _CacheEntry(NamedTuple):
    signature: object  # (st_mtime_ns, st_size, st_ino) | None | ("stat-error",)
    rows: tuple
    issues: Tuple[Issue, ...]


def _stat_signature(path: Path):
    """The cheap per-request probe: a missing file is its own (stable)
    signature, so an absent file is cached as empty without re-statting
    beyond the one stat this already is."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    except OSError:
        return ("stat-error",)
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _load_surface(path: Path, file_name: str, validate) -> Tuple[Optional[tuple], Tuple[Issue, ...]]:
    """Read and validate one file. Only a parse failure returns None rows."""
    try:
        with path.open("rb") as handle:
            doc = tomllib.load(handle)
    except FileNotFoundError:
        return (), ()
    except OSError as exc:
        return (), (Issue(file_name, 0, f"cannot read the file: {exc}"),)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        return None, (Issue(file_name, 0, f"invalid TOML: {exc}"),)
    return validate(doc, file_name=file_name)


_SURFACES = (
    ("quick_replies", FILE_QUICK_REPLIES, validate_quick_replies),
    ("commands", FILE_COMMANDS, validate_commands),
    ("key_presets", FILE_KEYS, validate_keys),
    ("launchers", FILE_LAUNCHERS, validate_launchers),
)

# The roots surface rides the same mtime cache but deliberately stays
# OUT of _SURFACES: that tuple drives the ``config check`` /
# doctor report, whose contract covers the four DOCK files (doc 06).
# Roots is launch configuration (doc 03 §2), not a dock row file.
_SURFACE_ROOTS = ("roots", FILE_ROOTS, validate_roots)

_ALL_SURFACES = _SURFACES + (_SURFACE_ROOTS,)


# ── added launchers: the READ-ONLY merge (P132-38) ─────────────────────────


class AddedLaunchersSource(Protocol):
    """What an attached added-launcher store contributes (structural):
    verified rows already in the allowlist shape. ``launcher_rows`` never
    raises for a corrupt or missing file — it answers fewer rows."""

    def launcher_rows(self) -> Tuple[Launcher, ...]: ...  # pragma: no cover


def merge_launchers(
    operator_rows: Tuple[Launcher, ...], added_rows: Tuple[Launcher, ...]
) -> Tuple[Launcher, ...]:
    """The TOML rows first, then the added rows they do not shadow.

    Pure. An operator row always wins an id collision, so an added row can
    never replace something the operator authored; a duplicate inside
    ``added_rows`` is dropped the same way (first one kept)."""
    merged = list(operator_rows)
    seen = {row.id for row in merged}
    for row in added_rows:
        if row.id in seen:
            continue
        seen.add(row.id)
        merged.append(row)
    return tuple(merged)


class OperatorConfig:
    """Thread-safe, mtime-cached view of the four operator files.

    One ``stat`` per surface per request; a changed signature reloads
    and re-validates that file alone under the lock. Returned rows are
    immutable, so readers never need the lock."""

    def __init__(self, config_dir: Optional[Path | str] = None,
                 environ: Optional[Dict[str, str]] = None) -> None:
        if config_dir is not None:
            self._dir = Path(config_dir).expanduser()
        else:
            self._dir = default_config_dir(environ)
        self._lock = threading.Lock()
        self._cache: Dict[str, _CacheEntry] = {}
        self._reload_counts: Dict[str, int] = {name: 0 for name, _, _ in _ALL_SURFACES}
        self._added_launchers: Optional[AddedLaunchersSource] = None

    @property
    def config_dir(self) -> Path:
        return self._dir

    def attach_added_launchers(self, source: AddedLaunchersSource) -> None:
        """Attach the added-launcher store (P132-38) — the same
        attach-after-construction seam the tools use, so injected catalogs
        keep their plain behavior until the composition root attaches the
        store. Read-only on ``launchers.toml`` by construction: the source
        only ADDS rows to what :meth:`launchers` answers."""
        self._added_launchers = source

    def reload_counts(self) -> Dict[str, int]:
        """Reloads served per surface — test observability for the
        stat-cache discipline (unchanged files must not reload)."""
        return dict(self._reload_counts)

    def _surface(self, surface_name: str) -> Tuple[tuple, Tuple[Issue, ...]]:
        file_name, validate = next(
            (name_file, fn)
            for name, name_file, fn in _ALL_SURFACES
            if name == surface_name
        )
        path = self._dir / file_name
        with self._lock:
            signature = _stat_signature(path)
            entry = self._cache.get(surface_name)
            if entry is not None and entry.signature == signature:
                return entry.rows, entry.issues
            rows, issues = _load_surface(path, file_name, validate)
            if rows is None:
                # The three dock catalogs hold their last valid rows through
                # a parse failure: an operator mid-edit keeps their buttons.
                # Launchers and roots are authorization surfaces and fail
                # closed, so a valid removal edit the reload never observed
                # cannot be outlived by a stale authorization row.
                if file_name in (FILE_LAUNCHERS, FILE_ROOTS):
                    rows = ()
                else:
                    rows = entry.rows if entry is not None else ()
                    if rows:
                        issue = issues[0]
                        issues = (
                            replace(
                                issue,
                                reason=f"{issue.reason}; keeping the last valid catalog",
                            ),
                        )
            # Cache the failed signature too, so polling never repeats a warning.
            self._cache[surface_name] = _CacheEntry(signature, rows, issues)
            self._reload_counts[surface_name] += 1
            for issue in issues:
                logger.warning("operator config: %s", issue.describe())
            return rows, issues

    # -- full catalogs (scope attached) ---------------------------------

    def quick_replies(self) -> Tuple[QuickReply, ...]:
        return self._surface("quick_replies")[0]

    def commands(self) -> Tuple[Command, ...]:
        return self._surface("commands")[0]

    def key_presets(self) -> Tuple[KeyPreset, ...]:
        return self._surface("key_presets")[0]

    def launchers(self) -> Tuple[Launcher, ...]:
        """The validated ``launchers.toml`` rows, then — when a store is
        attached — the verified added rows (P132-38, read-only merge).
        A source that cannot answer adds nothing: the TOML rows keep
        serving exactly as before."""
        rows = self._surface("launchers")[0]
        source = self._added_launchers
        if source is None:
            return rows
        try:
            added = tuple(source.launcher_rows())
        except Exception:  # noqa: BLE001 — fail-closed: no rows from a broken source
            logger.warning("added launchers unreadable — serving operator rows only")
            return rows
        return merge_launchers(rows, added)

    def roots(self) -> Tuple[Root, ...]:
        """The allowed cwd roots for the PWA "New" sheet (doc 03 §2)."""
        return self._surface("roots")[0]

    def roots_issues(self) -> Tuple[Issue, ...]:
        """The roots surface's validation issues. ``config check`` keeps
        reporting the four DOCK files (doctor's contract); roots is
        launch configuration and surfaces its own issues here."""
        return self._surface("roots")[1]

    # -- resolution for one pane -----------------------------------------

    def for_pane(self, agent_family: str) -> PaneConfig:
        """The effective dock for one agent family.

        Scoped rows REPLACE the global ones for their family (an empty
        scoped result falls back to the global catalog); families are
        matched case-insensitively and ``shell`` is a family like any
        other."""
        family = (agent_family or "").strip().lower()

        def resolve(rows):
            scoped = tuple(row for row in rows if row.scope == family)
            if scoped:
                return scoped
            return tuple(row for row in rows if row.scope == "")

        return PaneConfig(
            quick_replies=resolve(self.quick_replies()),
            commands=resolve(self.commands()),
            key_presets=resolve(self.key_presets()),
        )

    # -- launch resolution -------------------------------------------------

    def launcher(self, row_id: str) -> Launcher:
        """The validated launcher row an id names — the allowlist lookup."""
        for row in self.launchers():
            if row.id == row_id:
                return row
        raise UnknownRowError(f"unknown launcher row {row_id!r}")

    def launch_plan(self, row_id: str, confirm: bool = False) -> LaunchPlan:
        """The exact argv/cwd a row resolves to, or a refusal.

        Refused, never guessed: an unknown id, a ``no_prompts`` row
        without the explicit confirmation, and a configured cwd that no
        longer exists all raise before anything is executed."""
        row = self.launcher(row_id)
        if row.no_prompts and not confirm:
            raise LaunchRefusedError(
                "confirmation_required",
                f"launcher row {row_id!r} sets no_prompts; launch it with an "
                "explicit confirmation",
            )
        if row.cwd is not None and not Path(row.cwd).is_dir():
            raise LaunchRefusedError("cwd_missing", f"cwd {row.cwd} does not exist")
        return LaunchPlan(
            row_id=row.id,
            label=row.label,
            argv=row.argv,
            cwd=row.cwd,
            command_line=shlex.join(row.argv),
            no_prompts=row.no_prompts,
        )

    # -- the config-check report -------------------------------------------

    def check(self) -> Tuple[FileReport, ...]:
        """One report per file: presence, healthy row count and every
        issue — the shape the ``config check`` CLI verb prints."""
        reports = []
        for surface_name, file_name, _validate in _SURFACES:
            rows, issues = self._surface(surface_name)
            reports.append(
                FileReport(
                    file=file_name,
                    surface=surface_name,
                    present=_stat_signature(self._dir / file_name) is not None,
                    row_count=len(rows),
                    issues=issues,
                )
            )
        return tuple(reports)
