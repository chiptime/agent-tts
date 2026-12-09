"""Fail-closed pins for the Herdr Brain test environment.

Playwright only entered the project as a transitive dependency of
``pytest-playwright`` (``>=0.5,<0.8``), which resolves different versions
over time: checkouts synced at different moments ran different Playwright
versions (main venv 1.63.0 vs fresh worktrees 1.65.3), enough to change
browser behavior. The ``dev`` extra must therefore declare an EXACT
``playwright==X.Y.Z`` pin, and the environment running the tests must
actually have that version installed — a stale venv (e.g. an older
checkout's) must fail loudly here instead of silently running the browser
suites against a different Playwright.

The pin table is deliberately explicit and complete, like
``EXPECTED_DIGESTS`` in ``tests/browser/test_karaoke_harness.py``: a new
or changed dev requirement must update this file on purpose.
"""

from __future__ import annotations

import re
import tomllib
from importlib.metadata import version
from pathlib import Path

PYPROJECT_PATH = Path(__file__).resolve().parents[1] / "pyproject.toml"

# Exact dev-extra contract this test environment is verified against.
# Keys must cover EVERY requirement declared in the ``dev`` extra (the
# completeness assertion below fails on any undeclared addition).
EXPECTED_DEV_PINS = {
    "pytest": ">=8.0",
    "coverage": ">=7.6,<8",
    "pytest-playwright": ">=0.5,<0.8",
    "playwright": "==1.65.3",
}

_REQUIREMENT_RE = re.compile(r"^(?P<name>[A-Za-z0-9._-]+)\s*(?P<spec>.*)$")


def _read_dev_extra() -> dict[str, str]:
    """Return ``{requirement name: version specifiers}`` from pyproject.toml."""
    with PYPROJECT_PATH.open("rb") as fh:
        data = tomllib.load(fh)
    requirements: dict[str, str] = {}
    for requirement in data["project"]["optional-dependencies"]["dev"]:
        match = _REQUIREMENT_RE.match(requirement.strip())
        assert match is not None, f"unparseable dev requirement: {requirement!r}"
        requirements[match.group("name")] = match.group("spec").strip()
    return requirements


def test_dev_extra_declares_expected_pins():
    declared = _read_dev_extra()
    assert declared == EXPECTED_DEV_PINS, (
        "dev extra drifted from EXPECTED_DEV_PINS "
        f"(declared: {declared}); update tests/test_dependency_pins.py "
        "deliberately when a pin really changes"
    )


def test_installed_playwright_matches_pin():
    expected = EXPECTED_DEV_PINS["playwright"].removeprefix("==")
    installed = version("playwright")
    assert installed == expected, (
        f"running environment has playwright {installed}, but "
        f"pyproject.toml pins {expected}; re-sync the environment "
        "(uv sync --extra dev) and reinstall browsers "
        "(uv run --extra dev python -m playwright install chromium)"
    )
