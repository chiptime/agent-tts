"""PN-12 S2: the stop verification window is per harness.

One table (``STOP_WINDOWS_MS``) declared in ``send_receipts.py`` with
today's 3000 ms envelope as the default; ``stop_window_ms`` is its only
reader, and ``tools.stop_pane`` waits exactly that window for the pane's
state. The closed outcome set, the classification and the HTTP contract
are untouched: a harness that flips within its window is ``stopped``,
one that provably keeps running is not stopped, and one that cannot be
confirmed within its window keeps the existing honest ``unverified``.
"""

from __future__ import annotations

import pytest

from herdr_brain.send_receipts import (
    STOP_WINDOWS_MS,
    VERIFIED_STOP_WAIT_MS,
    stop_window_ms,
)


# ── the table and its lookup ──────────────────────────────────────────────────


def test_the_table_declares_only_measured_harness_windows():
    """Every entry names a harness with an interrupt recipe, and claude
    is the only harness whose state flip was observed exceeding the
    shared envelope (PC-06c-t4-live row 1, 2026-12-10)."""
    assert set(STOP_WINDOWS_MS) == {"claude"}
    assert STOP_WINDOWS_MS["claude"] > VERIFIED_STOP_WAIT_MS


def test_the_default_stays_todays_envelope():
    assert VERIFIED_STOP_WAIT_MS == 3_000
    assert stop_window_ms("") == 3_000


@pytest.mark.parametrize(
    "harness", ["codex", "opencode", "pi", "agy", "antigravity",
                "kiro", "muse", "omp", "gemini", "unknown-harness"]
)
def test_every_harness_without_an_entry_gets_the_default(harness):
    assert stop_window_ms(harness) == VERIFIED_STOP_WAIT_MS


def test_claude_gets_its_own_window():
    assert stop_window_ms("claude") == STOP_WINDOWS_MS["claude"]


# ── tools.stop_pane consults the table ────────────────────────────────────────

from tests.test_send_receipts import ScriptedMux, _agent, _tools  # noqa: E402


def test_a_claude_pane_waits_the_claude_window():
    mux = ScriptedMux(
        [_agent(agent="claude", status="working")],
        screens=["work"],
        statuses=("working", "idle"),
    )
    result = _tools(mux).stop_pane("w1:p2")
    assert result["outcome"] == "stopped"
    assert mux.wait_calls == [("w1:p2", "idle", STOP_WINDOWS_MS["claude"])]


def test_a_harness_without_an_entry_waits_the_default():
    mux = ScriptedMux(
        [_agent(agent="codex", status="working")],
        screens=["work"],
        statuses=("working", "idle"),
    )
    result = _tools(mux).stop_pane("w1:p2")
    assert result["outcome"] == "stopped"
    assert mux.wait_calls == [("w1:p2", "idle", VERIFIED_STOP_WAIT_MS)]
