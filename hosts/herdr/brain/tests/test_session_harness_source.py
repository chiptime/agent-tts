"""One harness source of truth for the PWA session routes (W3-U3),
with the PN-17 S2 availability split.

``GET /session/roots`` PUBLISHES the sheet's OFFER: the registry's
canonical names minus a harness THIS HOST cannot start (opencode
without its ``oa`` entry point). ``POST /session/new`` and
``POST /session/resume`` VALIDATE against the REGISTRY alone
(``resolve_launch_harness``), so the acceptance contract never moves
with the offer: the sheet simply never promises a launch the host
cannot start, and resume keeps working exactly as today.

Re-pinned for PN-17 (lead condition 1 — every changed pin named):
- ``test_closed_list_is_the_registry_canonical_names`` → split into
  ``test_offered_list_is_the_registry_names_when_opencode_can_start``
  (injected available ⇒ the offer IS the closed registry list) and
  ``test_unstartable_opencode_is_absent_and_the_other_names_stay``
  (injected unavailable ⇒ opencode absent, every other name stays).
- ``test_opencode_is_listed`` → superseded by that pair (its assertion
  lives in the available-variant).
- ``test_both_routes_read_the_one_seam`` →
  ``test_the_offer_moves_without_moving_acceptance``: patching the
  offer moves only ``/session/roots``; acceptance stays registry-bound,
  so an unknown name is still refused and a registry-known name is
  still accepted even when the offer lacks it.
- NEW: the default probe's fail-closed contract, driven by a STUBBED
  runner (missing shell, non-zero exit, unusable output, timeout,
  runner error, runs once per process) — never the real zsh on the
  operator's files — plus the isolated-HOME equivalence test.

No test here depends on whether the operator's real shell defines
``oa``: every availability answer is injected (PN-17 lead condition 2).
"""

from __future__ import annotations

import subprocess

import pytest

from herdr_brain import session_launcher
from herdr_brain.transcript_readers.registry import (
    HARNESS_ALIASES,
    default_registry,
)

from tests.test_session_routes import make_client, pin_opencode_probe, opencode_probe


@pytest.fixture
def stubbed_runner(monkeypatch):
    """Stub the DEFAULT probe's runner: no real zsh, no operator files.

    Yields a setter taking (which_answer, runner); the cache is cleared
    on the way in and on the way out so no stubbed answer leaks.
    """
    import shutil

    def set_runner(which_answer, runner):
        monkeypatch.setattr(shutil, "which", lambda name: which_answer)
        monkeypatch.setattr(session_launcher, "_run_probe_command", runner)
        session_launcher.opencode_shell_launchable.cache_clear()

    yield set_runner
    session_launcher.opencode_shell_launchable.cache_clear()


class TestSessionLauncherSeam:
    def test_offered_list_is_the_registry_names_when_opencode_can_start(
        self, opencode_probe
    ):
        """(1a, 1c) Injected available: the offer IS the closed registry
        list — the canonical names, sorted, nothing added."""
        opencode_probe(True)
        assert list(session_launcher.launchable_harnesses()) == (
            default_registry().harnesses()
        )

    def test_unstartable_opencode_is_absent_and_the_other_names_stay(
        self, opencode_probe
    ):
        """(1a) Injected unavailable: the sheet never offers opencode,
        every other registry name stays offered, order stays sorted."""
        opencode_probe(False)
        listed = list(session_launcher.launchable_harnesses())
        assert "opencode" not in listed
        expected = [n for n in default_registry().harnesses() if n != "opencode"]
        assert listed == expected

    def test_resolve_normalizes_case_and_whitespace(self):
        assert session_launcher.resolve_launch_harness("  OpenCode ") == "opencode"

    def test_resolve_follows_the_registry_not_the_offer(self, opencode_probe):
        """(1b) The offer shrinks; acceptance does not: a registry-known
        harness still resolves while the sheet does not offer it."""
        opencode_probe(False)
        assert "opencode" not in session_launcher.launchable_harnesses()
        assert session_launcher.resolve_launch_harness("opencode") == "opencode"

    def test_resolve_refuses_unknown_names_exactly_as_today(self, opencode_probe):
        """(1b) Registry-bound: a name the registry does not know is
        refused whatever the offer says — resume and the acceptance
        contract are unchanged."""
        opencode_probe(True)
        assert session_launcher.resolve_launch_harness("zzz") is None

    @pytest.mark.parametrize("raw", ["oa", "omp", "agy", "gemini", "", "  ", None])
    def test_resolve_refuses_aliases_and_unknowns(self, raw):
        assert session_launcher.resolve_launch_harness(raw) is None

    def test_resolve_never_touches_the_probe(self, monkeypatch):
        """Condition 3: the probe is evaluated lazily, only when the
        harness list is requested — never on the acceptance path."""
        def forbidden(*_a, **_k):
            raise AssertionError("resolve_launch_harness must not probe")

        monkeypatch.setattr(session_launcher, "opencode_shell_launchable", forbidden)
        assert session_launcher.resolve_launch_harness("opencode") == "opencode"


class TestDefaultProbeFailsClosed:
    """The production probe never raises and answers unavailable on any
    error, driven by a stubbed runner (lead condition 2)."""

    def test_missing_shell_is_unavailable(self, stubbed_runner):
        stubbed_runner(None, lambda argv: (0, "oa: function"))
        assert session_launcher.opencode_shell_launchable() is False

    def test_nonzero_exit_is_unavailable(self, stubbed_runner):
        stubbed_runner("/usr/bin/zsh", lambda argv: (1, ""))
        assert session_launcher.opencode_shell_launchable() is False

    def test_unusable_output_is_unavailable(self, stubbed_runner):
        stubbed_runner("/usr/bin/zsh", lambda argv: (0, ""))
        assert session_launcher.opencode_shell_launchable() is False
        stubbed_runner("/usr/bin/zsh", lambda argv: (0, "something: function"))
        assert session_launcher.opencode_shell_launchable() is False

    def test_usable_answer_is_available(self, stubbed_runner):
        stubbed_runner("/usr/bin/zsh", lambda argv: (0, "oa: function\n"))
        assert session_launcher.opencode_shell_launchable() is True

    def test_timeout_is_unavailable_and_never_raises(self, stubbed_runner):
        def slow(argv):
            raise subprocess.TimeoutExpired(cmd=argv[0], timeout=5)

        stubbed_runner("/usr/bin/zsh", slow)
        assert session_launcher.opencode_shell_launchable() is False

    def test_runner_error_is_unavailable_and_never_raises(self, stubbed_runner):
        def boom(argv):
            raise OSError("exec format error")

        stubbed_runner("/usr/bin/zsh", boom)
        assert session_launcher.opencode_shell_launchable() is False

    def test_the_probe_runs_once_per_process(self, stubbed_runner):
        calls = []

        def runner(argv):
            calls.append(argv)
            return (0, "oa: function")

        stubbed_runner("/usr/bin/zsh", runner)
        assert session_launcher.opencode_shell_launchable() is True
        assert session_launcher.opencode_shell_launchable() is True
        assert len(calls) == 1, "the cache must answer repeats, not the shell"

    def test_isolated_home_offer_matches_the_fake(self, monkeypatch, opencode_probe):
        """Under the mandatory isolated HOME (no .zshrc) the REAL default
        probe must answer unavailable, and the offer logic must land in
        exactly the same place as an injected fake(False). The real zsh
        here reads only the throwaway HOME — never the operator's files."""
        session_launcher.opencode_shell_launchable.cache_clear()
        real = session_launcher.opencode_shell_launchable()
        assert real is False, "an isolated HOME cannot define the oa function"
        opencode_probe(False)
        with_fake = session_launcher.launchable_harnesses()
        monkeypatch.setattr(
            session_launcher, "opencode_shell_launchable", lambda: real
        )
        session_launcher.launchable_harnesses.cache_clear()
        with_real = session_launcher.launchable_harnesses()
        expected = tuple(
            n for n in default_registry().harnesses() if n != "opencode"
        )
        assert with_real == with_fake == expected


class TestRoutesAgreeOnTheClosedList:
    def test_every_listed_harness_is_accepted_by_post(
        self, tmp_path, monkeypatch, opencode_probe
    ):
        opencode_probe(True)
        client, tools = make_client(tmp_path, monkeypatch)
        listed = client.get("/session/roots").json()["harnesses"]
        assert "opencode" in listed
        root = str(tmp_path / "work")
        for name in listed:
            resp = client.post("/session/new", json={"harness": name, "cwd": root})
            assert resp.status_code == 200, (name, resp.text)
        assert [call["agent_kind"] for call in tools.calls] == listed

    def test_the_sheet_offer_drops_opencode_without_moving_acceptance(
        self, tmp_path, monkeypatch, opencode_probe
    ):
        """(1b) Injected unavailable: the offer lacks opencode while the
        launch route still accepts it — the server contract (C5) never
        moved; only the offer did."""
        opencode_probe(False)
        client, tools = make_client(tmp_path, monkeypatch)
        root = str(tmp_path / "work")
        listed = client.get("/session/roots").json()["harnesses"]
        assert "opencode" not in listed
        assert "claude" in listed
        accepted = client.post(
            "/session/new", json={"harness": "opencode", "cwd": root}
        )
        assert accepted.status_code == 200
        assert [call["agent_kind"] for call in tools.calls] == ["opencode"]

    def test_resume_of_opencode_still_passes_acceptance_when_not_offered(
        self, tmp_path, monkeypatch, opencode_probe
    ):
        """S3 guard: with opencode absent from the offer, a resume still
        gets PAST the harness gate — its refusal is the session lookup's
        (unknown_session), never the coupled-list unknown_harness."""
        opencode_probe(False)
        client, _ = make_client(tmp_path, monkeypatch)
        resp = client.post(
            "/session/resume", json={"harness": "opencode", "session_id": "abc"}
        )
        assert resp.status_code == 422
        assert resp.json() == {"detail": "unknown_session"}

    @pytest.mark.parametrize("alias", sorted(HARNESS_ALIASES) + ["gemini", "bash"])
    def test_unlisted_names_are_refused_by_post(
        self, tmp_path, monkeypatch, opencode_probe, alias
    ):
        opencode_probe(False)
        client, tools = make_client(tmp_path, monkeypatch)
        assert alias not in client.get("/session/roots").json()["harnesses"]
        resp = client.post(
            "/session/new", json={"harness": alias, "cwd": str(tmp_path / "work")}
        )
        assert resp.status_code == 422
        assert resp.json() == {"detail": "unknown_harness"}
        assert tools.calls == []

    def test_unlisted_names_are_refused_by_resume(self, tmp_path, monkeypatch):
        client, tools = make_client(tmp_path, monkeypatch)
        resp = client.post(
            "/session/resume", json={"harness": "oa", "session_id": "abc"}
        )
        assert resp.status_code == 422
        assert resp.json() == {"detail": "unknown_harness"}
        assert tools.resume_calls == []

    def test_the_offer_moves_without_moving_acceptance(
        self, tmp_path, monkeypatch
    ):
        """(1b) A wholesale patch of the OFFER moves /session/roots
        only: an unknown name is refused by the registry exactly as
        today, and a registry-known name absent from the patched offer
        is still accepted."""
        monkeypatch.setattr(
            session_launcher, "launchable_harnesses", lambda: ("claude", "zzz")
        )
        client, tools = make_client(tmp_path, monkeypatch)
        root = str(tmp_path / "work")
        assert client.get("/session/roots").json()["harnesses"] == ["claude", "zzz"]
        refused = client.post("/session/new", json={"harness": "zzz", "cwd": root})
        assert refused.status_code == 422
        assert refused.json() == {"detail": "unknown_harness"}
        accepted = client.post(
            "/session/new", json={"harness": "opencode", "cwd": root}
        )
        assert accepted.status_code == 200
        assert [call["agent_kind"] for call in tools.calls] == ["opencode"]
