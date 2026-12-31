"""Versioned, server-side-only launcher recipes (P132-38, Q16).

An added launcher is a RECIPE row: ``{harness, options}``. The command it
runs is never sent by a client — it is rebuilt here, from a closed table,
every time it is stored, listed or launched. The client may only pick a
harness from the table and fill in the options the table declares for it;
any other key, any other shape, is refused. There is no free-text launcher
and no ``argv`` option on purpose (Q16 default: recipes-only).

The table carries only harnesses whose program and flags were read from the
CLI's own ``--help`` on this machine (probed 2026-12-31, evidence strings
below). A harness without that evidence is simply not offered — never an
assumed flag.

The one free-text value, ``model``, is checked against :data:`_MODEL_RE`:
an ASCII letter or digit first (so a value can never be read as a flag),
then only characters no shell reads specially, never whitespace, control
characters or non-ASCII. ``no_prompts`` is a real bool and maps to the
harness's own "skip every permission prompt" flag — the dangerous one, so
launching such a row rides the ``/operator/launch`` confirmation gate.

:data:`RECIPE_TABLE_VERSION` is stored with every persisted row;
:func:`reverify_entry` rebuilds the expected argv from the row's own
``{harness, options}`` and compares it byte for byte with the stored one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Tuple

#: Bump when a recipe changes shape; rows built under another version are
#: discarded on read (they no longer reconstruct).
RECIPE_TABLE_VERSION = 1

#: Longest ``model`` value accepted anywhere.
MAX_MODEL_CHARS = 64

#: See the module docstring: no leading dash, no whitespace, no shell
#: metacharacter, no control character, no Unicode. ``\Z`` (not ``$``) so a
#: trailing newline can never slip through.
_MODEL_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,63}\Z")

#: The closed set of refusal reasons (route codes are ``launchers.<reason>``).
RECIPE_REASONS = ("unknown_harness", "invalid_options")


class RecipeError(ValueError):
    """A recipe refusal; ``reason`` is one of :data:`RECIPE_REASONS`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class OptionSpec:
    """One declared option: its name, its type and the argv it emits.

    A ``bool`` option emits ``flag`` alone when true (nothing when false);
    a ``str`` option emits ``flag`` followed by its validated value.
    """

    name: str
    kind: type
    flag: str
    evidence: str


@dataclass(frozen=True)
class Recipe:
    """One harness: the program a fresh shell runs and its options, in the
    order they are emitted (so the argv never depends on client key order)."""

    harness: str
    program: str
    options: Tuple[OptionSpec, ...]
    evidence: str


def _model(program: str, evidence: str) -> OptionSpec:
    return OptionSpec(name="model", kind=str, flag="--model", evidence=f"{program} --help: {evidence}")


def _no_prompts(program: str, flag: str, evidence: str) -> OptionSpec:
    return OptionSpec(name="no_prompts", kind=bool, flag=flag, evidence=f"{program} --help: {evidence}")


RECIPES: Mapping[str, Recipe] = {
    "claude": Recipe(
        harness="claude",
        program="claude",
        options=(
            _model("claude", "'--model <model> Model for the current session'"),
            _no_prompts(
                "claude", "--dangerously-skip-permissions",
                "'--dangerously-skip-permissions Bypass all permission checks.'",
            ),
        ),
        evidence="claude --help (probed 2026-12-31)",
    ),
    "codex": Recipe(
        harness="codex",
        program="codex",
        options=(
            _model("codex", "'-m, --model <MODEL> Model the agent should use'"),
            _no_prompts(
                "codex", "--dangerously-bypass-approvals-and-sandbox",
                "'--dangerously-bypass-approvals-and-sandbox Skip all confirmation "
                "prompts and execute commands without sandboxing.'",
            ),
        ),
        evidence="codex --help (probed 2026-12-31)",
    ),
    "opencode": Recipe(
        harness="opencode",
        program="opencode",
        options=(
            _model(
                "opencode",
                "'-m, --model model to use in the format of provider/model'",
            ),
            _no_prompts(
                "opencode", "--auto",
                "'--auto auto-approve permissions that are not explicitly denied "
                "(dangerous!)'",
            ),
        ),
        evidence="opencode --help (probed 2026-12-31)",
    ),
    "pi": Recipe(
        harness="pi",
        program="pi",
        options=(
            _model(
                "pi",
                "'--model <pattern> Model pattern or ID (supports \"provider/id\" "
                "and optional \":<thinking>\")'",
            ),
            # No skip-permissions flag was verified for pi: ``--approve`` only
            # trusts project-local files, which is a different promise. The
            # option is deliberately not offered here.
        ),
        evidence="pi --help (probed 2026-12-31)",
    ),
    "antigravity": Recipe(
        harness="antigravity",
        program="agy",
        options=(
            _model("agy", "'--model Model for the current CLI session'"),
            _no_prompts(
                "agy", "--dangerously-skip-permissions",
                "'--dangerously-skip-permissions Auto-approve all tool permission "
                "requests without prompting'",
            ),
        ),
        evidence="agy --help (probed 2026-12-31)",
    ),
}


def known_harnesses() -> Tuple[str, ...]:
    """The recipe table's harness names, sorted (the closed offer)."""
    return tuple(sorted(RECIPES))


def canonical_harness(raw: object) -> Optional[str]:
    """The table's name for ``raw``, or None. Only surrounding whitespace
    and letter case are normalized; an alias never adds a harness."""
    if not isinstance(raw, str):
        return None
    name = raw.strip().lower()
    return name if name in RECIPES else None


def resolve_recipe(
    harness: object, options: object
) -> Tuple[str, Mapping[str, Any], Tuple[str, ...]]:
    """``(harness, canonical options, argv)`` for a valid recipe, or
    :class:`RecipeError`.

    The returned options keep only the keys the client sent, in the
    table's order; the argv is built from them in that same order, so two
    clients sending the same recipe in different key order store the same
    row. Pure: nothing here reads or writes anything.
    """
    name = canonical_harness(harness)
    if name is None:
        raise RecipeError("unknown_harness")
    if not isinstance(options, Mapping):
        raise RecipeError("invalid_options")
    recipe = RECIPES[name]
    declared = {spec.name: spec for spec in recipe.options}
    if not set(options.keys()) <= set(declared):
        raise RecipeError("invalid_options")
    canonical: dict = {}
    argv: List[str] = [recipe.program]
    for spec in recipe.options:
        if spec.name not in options:
            continue
        value = options[spec.name]
        if spec.kind is bool:
            if not isinstance(value, bool):
                raise RecipeError("invalid_options")
            if value:
                argv.append(spec.flag)
        else:
            if not isinstance(value, str) or _MODEL_RE.match(value) is None:
                raise RecipeError("invalid_options")
            argv.extend((spec.flag, value))
        canonical[spec.name] = value
    return name, canonical, tuple(argv)


def build_recipe_argv(harness: object, options: object) -> Tuple[str, ...]:
    """The exact argv a recipe runs — built here, never by the client."""
    return resolve_recipe(harness, options)[2]


def reverify_entry(entry: object) -> bool:
    """Whether a persisted row still reconstructs byte for byte.

    True only when the row's ``recipe_version`` is the current one and
    :func:`build_recipe_argv` rebuilds exactly the stored ``argv`` from the
    row's own ``{harness, options}``. Anything else — a tampered argv, a
    swapped model, a stale version, a shape that is not even a row — is
    False, and never an exception: a persisted row is data, not code.
    """
    try:
        if not isinstance(entry, Mapping):
            return False
        version = entry.get("recipe_version")
        if isinstance(version, bool) or version != RECIPE_TABLE_VERSION:
            return False
        argv = entry.get("argv")
        if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv):
            return False
        return tuple(argv) == build_recipe_argv(entry.get("harness"), entry.get("options"))
    except (RecipeError, TypeError, AttributeError):
        return False


def recipe_catalog() -> List[dict]:
    """What a client may choose: per harness, the option names and types.
    Deliberately silent about programs and flags — those stay server-side
    (the argv never crosses a read route)."""
    catalog: List[dict] = []
    for name in known_harnesses():
        options: List[dict] = []
        for spec in RECIPES[name].options:
            if spec.kind is bool:
                options.append({"name": spec.name, "type": "boolean"})
            else:
                options.append(
                    {"name": spec.name, "type": "string", "max_length": MAX_MODEL_CHARS}
                )
        catalog.append({"harness": name, "options": options})
    return catalog
