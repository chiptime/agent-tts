"""Parity: the PWA destructive guard and its server-side twin agree.

Two analyzers classify the same shell lines and MUST answer identically:
``static/destructive.js`` (``DestructiveGuard.isDestructiveInput``, the
second tap before the PWA sends a typed reply) and
``herdr_brain.approval_lexicon.destructive_text_reason`` (the voice path,
which has no second tap and refuses instead). Nothing else automated that
equivalence: this module feeds ONE shared corpus
(``tests/fixtures/destructive_parity_cases.json``) to both and pins
agreement — destructive yes/no AND the exact reason string where both
expose one — plus the rule catalog itself (same names, same reasons, same
order).

The JS half runs under ``node`` (the same runtime ``node --test
tests/js/`` uses) in a subprocess, loading ``destructive.js`` through a
CommonJS ``require`` exactly the way ``tests/js/destructive.test.js``
does. The suite skips with a clear reason only when ``node`` is missing.

A case marked ``known_divergence`` in the fixture records a REALISTIC
disagreement (S2 of PC-09): it runs under ``xfail(strict=True)`` and
asserts both recorded verdicts — a divergence that stops holding (or a
new one that is not recorded) fails loudly, and the divergence is a
product question for the lead, never a reason to touch product code here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from herdr_brain.approval_lexicon import (
    _DESTRUCTIVE_RULES,
    destructive_text_reason,
)

TESTS_DIR = Path(__file__).resolve().parent
GUARD_JS = TESTS_DIR.parent / "src" / "herdr_brain" / "static" / "destructive.js"
CASES_JSON = TESTS_DIR / "fixtures" / "destructive_parity_cases.json"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None,
    reason="node not on PATH: the JS half of the destructive-parity suite cannot run",
)


def load_cases() -> list[dict]:
    return json.loads(CASES_JSON.read_text(encoding="utf-8"))["cases"]


def parity_params() -> list:
    """One param per corpus case; recorded divergences run xfail-strict."""
    params = []
    for case in load_cases():
        marks = []
        if case.get("known_divergence") is not None:
            marks.append(
                pytest.mark.xfail(
                    strict=True,
                    reason=(
                        f"known divergence on {case['id']}: recorded verdicts "
                        "live in the fixture; resolving it is a product decision"
                    ),
                )
            )
        params.append(pytest.param(case, id=case["id"], marks=marks))
    return params


class NodeGuard:
    """Runs the PWA analyzer under ``node`` in a subprocess.

    The module is loaded through a CommonJS ``require`` of the same file
    ``tests/js/destructive.test.js`` loads, so the exact served analyzer
    (not a copy, not an eval) answers the corpus. Cases ride stdin as one
    JSON array; verdicts come back as one JSON array in the same order.
    """

    _SCRIPT = (
        "const guard = require(process.argv[1]);"
        "const texts = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "process.stdout.write(JSON.stringify(texts.map(guard.isDestructiveInput)));"
    )
    _CATALOG_SCRIPT = (
        "const guard = require(process.argv[1]);"
        "process.stdout.write(JSON.stringify("
        "guard.DESTRUCTIVE_RULES.map((rule) => ({name: rule.name, reason: rule.reason}))));"
    )

    def _run(self, script: str, stdin_text: str | None) -> str:
        proc = subprocess.run(
            ["node", "-e", script, str(GUARD_JS)],
            input=stdin_text,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=True,
        )
        return proc.stdout

    def verdicts(self, texts: list[str]) -> list:
        out = self._run(self._SCRIPT, json.dumps(texts))
        verdicts = json.loads(out)
        assert len(verdicts) == len(texts), "node returned a misaligned verdict array"
        return verdicts

    def catalog(self) -> list[dict]:
        return json.loads(self._run(self._CATALOG_SCRIPT, None))


@pytest.fixture(scope="module")
def node_guard() -> NodeGuard:
    return NodeGuard()


@pytest.fixture(scope="module")
def js_verdicts(node_guard: NodeGuard) -> dict[str, object]:
    """Every corpus verdict from ONE node process, keyed by case id."""
    cases = load_cases()
    verdicts = node_guard.verdicts([case["text"] for case in cases])
    return {case["id"]: verdict for case, verdict in zip(cases, verdicts)}


@pytest.fixture(scope="module")
def js_catalog(node_guard: NodeGuard) -> list[dict]:
    return node_guard.catalog()


class TestCorpusIntegrity:
    """The shared corpus is well-formed before it is trusted."""

    def test_case_ids_are_unique_and_texts_are_strings(self):
        cases = load_cases()
        assert len({case["id"] for case in cases}) == len(cases)
        for case in cases:
            assert isinstance(case["text"], str), case["id"]
            assert isinstance(case["family"], str) and case["family"], case["id"]
            expect = case.get("expect")
            assert expect in (None, "flagged", "benign"), (
                f"{case['id']}: expect must be 'flagged' or 'benign', got {expect!r}"
            )

    def test_the_spec_named_case_families_are_all_present(self):
        """PC-09 S1: rm -rf variants, redirects to system paths,
        quoting/escaping, and benign lookalikes must all be in the corpus."""
        families = {case["family"] for case in load_cases()}
        for required in ("rm-recursive", "redirect", "quoting", "lookalike-benign"):
            assert required in families, required


@pytest.mark.parametrize("case", parity_params())
class TestVerdictParity:
    """Both analyzers answer the same verdict for every shared case."""

    def test_verdicts_are_identical(self, case: dict, js_verdicts):
        js = js_verdicts[case["id"]]
        py = destructive_text_reason(case["text"])
        divergence = case.get("known_divergence")
        if divergence is not None:
            # S2: a recorded divergence must hold EXACTLY as written down.
            # The strict xfail marks this param; these asserts pin both
            # verdicts so a drift on either side fails the run.
            assert js == divergence["js"], case["id"]
            assert py == divergence["python"], case["id"]
            assert js != py, case["id"]
            return
        assert js == py, (
            f"{case['id']} ({case['text']!r}): the PWA analyzer said {js!r} "
            f"but the Python twin said {py!r}"
        )


def expectation_params() -> list:
    """One param per corpus case that pins 'expect' (PN-35): those lock
    the verdict BOTH analyzers must give, so a normalization that flips
    a verdict fails loudly instead of drifting silently."""
    return [
        pytest.param(case, id=case["id"])
        for case in load_cases()
        if case.get("expect") is not None
    ]


@pytest.mark.parametrize("case", expectation_params())
class TestRecordedExpectations:
    """A pinned expectation is truth, not just parity: both analyzers
    must answer exactly what the case records ('flagged' or 'benign')."""

    def test_both_analyzers_match_the_recorded_expectation(
        self, case: dict, js_verdicts
    ):
        expect = case["expect"]
        js = js_verdicts[case["id"]]
        py = destructive_text_reason(case["text"])
        if expect == "flagged":
            assert js is not None and py is not None, (
                f"{case['id']} ({case['text']!r}): expected flagged, "
                f"js={js!r} py={py!r}"
            )
        else:  # 'benign' (validated by TestCorpusIntegrity)
            assert js is None and py is None, (
                f"{case['id']} ({case['text']!r}): expected benign, "
                f"js={js!r} py={py!r}"
            )


class TestRuleCatalogParity:
    """The two analyzers are the same rules, not merely the same verdicts:
    same names, same user-facing reasons, same priority order."""

    def test_rule_catalogs_match_in_order_name_and_reason(self, js_catalog):
        # _DESTRUCTIVE_RULES is the lexicon's private catalog; parity is
        # exactly the thing this suite exists to pin, so the structural
        # comparison reads it directly.
        py_catalog = [
            {"name": name, "reason": reason}
            for name, reason, _test in _DESTRUCTIVE_RULES
        ]
        assert js_catalog == py_catalog

    def test_both_catalogs_carry_at_least_the_pinned_rules(self, js_catalog):
        names = [rule["name"] for rule in js_catalog]
        for expected in (
            "rm-recursive",
            "git-force-push",
            "sudo",
            "force-flag",
            "dd-raw-write",
            "mkfs",
            "redirect-system-path",
        ):
            assert expected in names, expected
