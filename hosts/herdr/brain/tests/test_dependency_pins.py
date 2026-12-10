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

The dev toolchain versions are the proven-green main-venv set from
``odd/roadmaps/parity-close/research/PC-01-e2e.md`` (PC-01 Q5): exacting
them keeps every checkout on the same verified set. The runtime guard
pins the ``av`` floor: ``av==18.1.0`` is yanked on PyPI (memory bug when
decoding audio), so the brain must never resolve it.
"""

from __future__ import annotations

import re
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest

PYPROJECT_PATH = Path(__file__).resolve().parents[1] / "pyproject.toml"

# Exact dev-extra contract this test environment is verified against.
# Keys must cover EVERY requirement declared in the ``dev`` extra (the
# completeness assertion below fails on any undeclared addition).
EXPECTED_DEV_PINS = {
    "pytest": "==9.1.1",
    "coverage": "==7.16.2",
    "pytest-playwright": "==0.7.2",
    "playwright": "==1.65.3",
}

# Runtime requirements this service is verified against (floor guards,
# not a complete runtime table): every listed name must be declared in
# ``project.dependencies`` with EXACTLY this specifier.
EXPECTED_RUNTIME_FLOORS = {
    "av": ">=18.1.1",
}

_REQUIREMENT_RE = re.compile(r"^(?P<name>[A-Za-z0-9._-]+)\s*(?P<spec>.*)$")


def _read_dev_extra() -> dict[str, str]:
    """Return ``{requirement name: version specifiers}`` from pyproject.toml."""
    return _read_requirements(data_key="optional-dependencies", extra_key="dev")


def _read_runtime_dependencies() -> dict[str, str]:
    """Return ``{requirement name: version specifiers}`` for runtime deps."""
    return _read_requirements(data_key=None, extra_key=None)


def _read_requirements(data_key: str | None, extra_key: str | None) -> dict[str, str]:
    with PYPROJECT_PATH.open("rb") as fh:
        data = tomllib.load(fh)
    if data_key is None:
        requirements_list = data["project"]["dependencies"]
    else:
        requirements_list = data["project"][data_key][extra_key]
    requirements: dict[str, str] = {}
    for requirement in requirements_list:
        match = _REQUIREMENT_RE.match(requirement.strip())
        assert match is not None, f"unparseable requirement: {requirement!r}"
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


@pytest.mark.parametrize(
    "package",
    [name for name in sorted(EXPECTED_DEV_PINS) if name != "playwright"],
)
def test_installed_version_matches_exact_pin(package: str):
    """Guard the installed version of every exact pin not already covered
    by ``test_installed_playwright_matches_pin`` (which keeps its own
    Playwright-specific message)."""
    spec = EXPECTED_DEV_PINS[package]
    assert spec.startswith("=="), (
        f"{package} is no longer exact-pinned (spec {spec!r}); this guard "
        "only covers `==` pins, so update tests/test_dependency_pins.py "
        "deliberately"
    )
    expected = spec.removeprefix("==")
    installed = version(package)
    hint = (
        " and reinstall browsers "
        "(uv run --extra dev python -m playwright install chromium)"
        if package == "playwright"
        else ""
    )
    assert installed == expected, (
        f"running environment has {package} {installed}, but "
        f"pyproject.toml pins {package}{spec}; re-sync the environment "
        f"(uv sync --extra dev){hint}"
    )


def test_runtime_dependencies_declare_expected_floors():
    declared = _read_runtime_dependencies()
    for name, spec in EXPECTED_RUNTIME_FLOORS.items():
        assert declared.get(name) == spec, (
            f"runtime dependencies must declare {name}{spec} exactly "
            f"(declared: {declared.get(name)!r}); av==18.1.0 is yanked on "
            "PyPI (memory bug when decoding audio), so the floor "
            "av>=18.1.1 must stay in pyproject.toml"
        )


def _version_tuple(version_str: str) -> tuple[int, ...]:
    """Parse a version string into a comparable tuple of ints."""
    parts = re.findall(r"\d+", version_str)
    assert parts, f"unparseable version: {version_str!r}"
    return tuple(int(part) for part in parts)


def test_installed_av_satisfies_declared_floor():
    """Durable probe: the running venv's av must satisfy the floor declared
    in pyproject.toml. Deliberately fails in the main service venv (av
    18.1.0) until the operator applies the upgrade step recorded in
    ``odd/tasks/pc-05-deps-dev.md``."""
    declared = _read_runtime_dependencies()
    spec = declared.get("av")
    assert spec is not None and spec.startswith(">="), (
        "runtime dependencies must declare an av floor (av>=18.1.1); "
        "av==18.1.0 is yanked on PyPI (memory bug when decoding audio)"
    )
    floor = _version_tuple(spec.removeprefix(">="))
    installed_version = version("av")
    installed = _version_tuple(installed_version)
    assert installed >= floor, (
        f"running environment has av {installed_version}, which does not "
        f"satisfy the declared floor av{spec}; av==18.1.0 is yanked on PyPI "
        "(memory bug when decoding audio), so upgrade the service venv "
        "OFF-HOURS from the main checkout with: "
        'uv pip install --python .venv/bin/python "av==18.1.1" '
        "then restart the service "
        "(systemctl --user restart herdr-brain.service). "
        "Never uv sync / uv run in the main checkout."
    )
