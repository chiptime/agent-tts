"""Shared fixtures for herdr-brain tests."""

from __future__ import annotations

import os
import tempfile
import warnings
from pathlib import Path

import pytest

from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo, HerdrError, sanitize_prompt_text

# Stub speech-backend SURFACE: the brain consumes herdr-tts only through
# its CLI contract, so tests materialize a stub bin/herdr-tts that answers
# --contract-version and writes a fake MP3 for --render-text.
TTS_STUB_ROOT = Path("/tmp/herdr-brain-test-tts")

SETTINGS_KWARGS = dict(
    herdr_bin="herdr-fake",
    glm_api_key="test-key",
    glm_base_url="https://example.invalid/",
    glm_model="glm-5",
    tts_home=str(TTS_STUB_ROOT),
    tts_bin=str(TTS_STUB_ROOT / "bin/herdr-tts"),
    tts_voice="elvira",
    tts_rate="+0%",
    tts_timeout_s=10,
    audio_dir="/tmp/herdr-brain-test-audio",
    prompt_timeout_ms=5_000,
    max_tool_rounds=4,
    approval_timeout_s=60,
    screen_lines=40,
    stt_model="small",
    stt_device="auto",
    stt_compute="auto",
    stt_warmup=False,  # tests: never start the warmup thread / touch the model
    # Access gate stance (F1 security): the TestClient transport's
    # Host ("testserver") is not a real routable host, so the legacy
    # suite rides the documented HERDR_BRAIN_ALLOW_ANY_HOST opt-out —
    # same precedent as stt_warmup=False. The gate itself is pinned with
    # its own Settings (allow_any_host=False) in test_access_gate.py and
    # test_pairing_api.py.
    allow_any_host=True,
    # Pairing state stays off the real HOME: the store is built from
    # Settings on every create_app call.
    state_dir="/tmp/herdr-brain-test-state",
)

_STUB_BIN = """#!/bin/sh
# herdr-tts surface stub (session fixture) — contract v1.
if [ "${1:-}" = "--contract-version" ]; then
  echo 1
  exit 0
fi
if [ "${1:-}" = "--render-text" ]; then
  out="$2"
  printf 'ID3-stub-mp3' > "$out"
  exit 0
fi
# --render-html INPUT OUTPUT --map MAP (reader-pipeline/anchors@1).
# Env switches keep one stub covering the whole reader failure matrix:
#   STUB_RENDER_EXIT — exit N before writing any output (exit 2 per the
#                     upstream contract writes NEITHER output file)
#   STUB_RENDER_HANG — sleep N seconds (timeout probe)
#   STUB_BAD_MAP=1  — write an unparseable sidecar
if [ "${1:-}" = "--render-html" ]; then
  in="$2"; out="$3"; map="$5"
  if [ -n "${STUB_RENDER_EXIT:-}" ]; then exit "$STUB_RENDER_EXIT"; fi
  if [ -n "${STUB_RENDER_HANG:-}" ]; then sleep "$STUB_RENDER_HANG"; fi
  printf '<p><span class="tts-sent" data-sent-idx="0" data-para-idx="0" id="tts-sent-0">%s</span></p>' "$(cat "$in")" > "$out"
  if [ "${STUB_BAD_MAP:-}" = "1" ]; then
    printf 'not json{' > "$map"
  else
    printf '{"version":1,"contract":"reader-pipeline/anchors@1","alignment":"exact","total_sents":1,"total_paras":1,"engine":{"lang":"es","max_chars":0,"summarize":false,"lexicon_fp":"stub"},"sentences":[]}' > "$map"
  fi
  exit 0
fi
exit 2
"""


def _materialize_tts_backend_stubs() -> None:
    """Materializes the stub herdr-tts surface CLI once per session.

    Runs at conftest import time instead of as an autouse fixture: the
    isolated browser harness asserts that NO speech-backend fixture is in
    its fixture closure (tests/browser/test_karaoke_harness.py), and an
    autouse fixture would leak into every test, browser ones included.
    Left in /tmp on purpose: harmless and reused across sessions.
    """
    bin_dir = TTS_STUB_ROOT / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    stub = bin_dir / "herdr-tts"
    stub.write_text(_STUB_BIN)
    stub.chmod(0o755)


_materialize_tts_backend_stubs()


def _sandbox_announcement_render(settings, text, out_path):
    """PN-41 phantom-exec guard: the sandbox announcement renderer.

    ``create_app`` wires ``tts_renderer or render_mp3`` into THREE
    background announcer threads (the agent watcher, the tts-daemon
    watcher and the load monitor). On a host without a live herdr-tts
    daemon — the CI runner, where ``/tmp/herdr-tts-daemon.pid`` never
    exists — the daemon watcher's first poll (10 s after boot) warns
    that the daemon is down and RENDERS the warning through the REAL
    global ``subprocess.run``, asynchronously, in whichever test is
    running then. ``test_serve_never_executes_anything`` recorded
    exactly such a stray spawn on CI (run 49314126582: argv head
    ``/tmp/herdr-brain-test-tts/...``, tail ``elvira``). This double
    replaces ``herdr_brain.server.render_mp3`` per test (same hook seam
    as the ai-quotas neutralization below): byte-identical output to the
    stub's ``--render-text`` contract, zero spawns. Direct
    ``herdr_brain.tts.render_mp3`` unit tests are unaffected — they
    import from ``tts``, not ``server``.

    The missing-backend contract stays honest (TestTtsBackendContract):
    with no CLI at ``settings.tts_bin`` the double raises the SAME
    TTSError contract detail the real render raises on OSError, so
    ``speak_answer`` degrades to a text-only answer exactly as before.
    """
    from herdr_brain.tts import TTSError, _contract_detail

    bin_path = getattr(settings, "tts_bin", None)
    if bin_path is None or not Path(bin_path).is_file():
        raise TTSError(_contract_detail(
            f"cannot execute {bin_path}: the sandbox render never spawns "
            "and the configured herdr-tts surface CLI is missing"
        ))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(b"ID3-stub-mp3")
    return out_path

ACTIVE_AGENT = AgentInfo(
    pane_id="w1:p9",
    agent="opencode",
    status="working",
    session_kind="id",
    session_value="ses_test0000session",
    cwd="/repo",
    title="OpenCode",
    focused=True,
)


class StubHerdr:
    """HerdrClient test double: canned agents, screen and prompt results."""

    def __init__(self, agents=None, screen="screen body", prompt=None, fail_screen=False, keys=None):
        self._agents = agents or []
        self._screen = screen
        self._screen_ansi = "\x1b[48;2;60;60;60mAllow once\x1b[0m Allow always Reject"
        self._prompt = prompt or {"ok": True, "status": "done", "output": "did it"}
        self._fail_screen = fail_screen
        self._keys = keys or {"ok": True, "error": ""}
        self.screen_calls: list = []
        self.prompt_calls: list = []
        self.key_calls: list = []

    def list_agents(self):
        return list(self._agents)

    def active_agent(self):
        from herdr_brain.herdr import pick_active

        return pick_active(self._agents)

    def read_screen(self, pane_id, n_lines=None, source="visible", as_ansi=False):
        self.screen_calls.append(
            {"pane_id": pane_id, "n_lines": n_lines, "source": source, "as_ansi": as_ansi}
        )
        if self._fail_screen:
            raise HerdrError("read failed")
        if as_ansi:
            return self._screen_ansi
        return self._screen

    def send_prompt(self, pane_id, text, timeout_ms=None):
        # Mirrors the real HerdrClient contract: newlines never reach the pane.
        self.prompt_calls.append(
            {"pane_id": pane_id, "text": sanitize_prompt_text(text), "timeout_ms": timeout_ms}
        )
        return self._prompt

    def send_keys(self, pane_id, keys):
        # Mirrors the real contract: one entry per key, no free text.
        self.key_calls.append({"pane_id": pane_id, "keys": list(keys)})
        return self._keys


@pytest.fixture
def settings(tmp_path) -> Settings:
    # The state dir (pairing + the audit log) is per test: the audit
    # trail now appends on every write route, so the shared fixed /tmp
    # path would couple tests through one audit.log.
    return Settings(**{**SETTINGS_KWARGS, "state_dir": str(tmp_path / "state")})


@pytest.fixture
def active_agent() -> AgentInfo:
    return ACTIVE_AGENT


@pytest.fixture
def make_stub():
    """Factory for StubHerdr doubles."""

    def _make(**kwargs):
        kwargs.setdefault("agents", [ACTIVE_AGENT])
        return StubHerdr(**kwargs)

    return _make


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    """Never let tests touch the real transcript stores on this machine.

    A protocol hook instead of an autouse fixture: the isolated browser
    harness asserts that no hermetic-store fixture is in its closure
    (tests/browser/test_karaoke_harness.py), and those tests never read
    transcript stores, so they are skipped here.
    """
    if "browser" in item.path.parts:
        return (yield)
    with tempfile.TemporaryDirectory(prefix="herdr-brain-hermetic-") as root:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("OPENCODE_DB", str(Path(root) / "nonexistent-opencode.db"))
            patch.setenv("CLAUDE_PROJECTS_ROOT", str(Path(root) / "nonexistent-claude"))
            # Never spawn the real engine `last-model` CLI (parity F7a S3).
            patch.setenv("HERDR_BRAIN_PANE_MODEL", "off")
            # POST-02: never run the host's real ai-quotas CLI from a
            # test boot (network + ~8s subprocess per create_app);
            # quota tests inject their own runner/binary instead.
            patch.setattr("herdr_brain.quotas.ai_quotas_binary", lambda: None)
            # PN-41: never let the background announcer threads spawn the
            # real herdr-tts surface mid-suite (the phantom exec recorded
            # by test_serve_never_executes_anything on CI). Byte-identical
            # sandbox render; direct tts.render_mp3 tests unaffected.
            patch.setattr(
                "herdr_brain.server.render_mp3", _sandbox_announcement_render
            )
            # Never sample real /proc, read the host's load-alerts.toml
            # or write a real history from the suite (POST-01 isolation).
            patch.setenv("HERDR_BRAIN_LOADMON", "off")
            return (yield)


# ── PN-23/S3: repair-and-fail-loud guard for the operator's daemon.pid ──
#
# Some tests run the server entrypoint for real; without HERDR_BRAIN_STATE_DIR
# isolation such a test rewrites the operator's live
# ~/.local/state/herdr-brain/daemon.pid with the pytest PID (incident
# 2026-12-13). The guard snapshots the real pid file at session start (when it
# exists) and at session end repairs any SESSION-made change, then fails the
# session naming this guard. Restore happens BEFORE the failure: the
# operator's state comes first, the red suite second.
#
# Correction 1 (verifier blocker): the guard repairs ONLY a change made by the
# test session itself. When the current PID belongs to a live process that is
# neither this session nor one of its descendants, the write came from someone
# else (the real service starting or restarting mid-run): the guard leaves the
# file untouched and only warns — a repair that could overwrite a legitimate
# newer PID file is the exact corruption this milestone exists to fix.

_STATE_GUARD_KEY = pytest.StashKey()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _ppid_of(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("PPid:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _descendant_of(pid: int, ancestor: int) -> bool:
    """Walks the /proc PPid chain; False when parentage cannot be proven.

    Unprovable parentage (no /proc, e.g. macOS) answers False: the pid then
    reads as an external live write and is left untouched — the guard must
    never clobber a possibly legitimate service write.
    """
    seen: set[int] = set()
    current = pid
    while current and current not in seen:
        if current == ancestor:
            return True
        seen.add(current)
        current = _ppid_of(current)
    return False


class RealStatePidGuard:
    """Snapshot/classify/restore semantics for the real daemon.pid.

    A pid file that did not exist at session start is never created or
    removed: an appearance mid-session may be the live service starting,
    and the guard must never damage live state. check_and_restore() returns
    None (clean), ("warning", message) for an external live write left
    alone, or ("leak", message) for a session-made change the guard repaired
    (or could not read safely).
    """

    PID_REL = Path(".local") / "state" / "herdr-brain" / "daemon.pid"

    def __init__(self) -> None:
        self.path: Path | None = None
        self.content: bytes | None = None
        self.mtime_ns: int | None = None

    def snapshot(self) -> None:
        self.path = Path.home() / self.PID_REL
        try:
            self.content = self.path.read_bytes()
            self.mtime_ns = self.path.stat().st_mtime_ns
        except OSError:
            self.content = None
            self.mtime_ns = None

    def _read_current(self) -> tuple[bytes | None, int | None]:
        """(bytes, mtime_ns) of the current file; (None, None) when missing.

        Raises OSError (e.g. PermissionError) when unreadable — callers
        decide; the guard itself never writes blind.
        """
        try:
            return self.path.read_bytes(), self.path.stat().st_mtime_ns
        except FileNotFoundError:
            return None, None

    def _classify(self) -> tuple[str, str, bytes | None]:
        """(kind, message, leaking_bytes) from the current file state.

        kind: "clean" | "external" | "unreadable" | "changed" | "deleted".
        leaking_bytes is the exact content the repair may still compare
        against (None for a deletion — repair then only recreates while the
        file is still missing).
        """
        mine = os.getpid()
        try:
            current, current_mtime = self._read_current()
        except OSError as exc:
            return (
                "unreadable",
                (
                    f"the real state pid file {self.path} could not be read at "
                    f"session end ({exc}); no repair attempted — the guard "
                    "never writes blind"
                ),
                None,
            )
        if current is None:
            return (
                "deleted",
                (
                    f"the real state pid file {self.path} was deleted during "
                    "this test session and was restored; suspected leak: a "
                    "test ran the server entrypoint without "
                    "HERDR_BRAIN_STATE_DIR/HOME isolation (PN-23)"
                ),
                None,
            )
        if current == self.content and current_mtime == self.mtime_ns:
            return ("clean", "", None)
        pid = None
        try:
            pid = int(current.decode("utf-8", "replace").split("\n", 1)[0].strip())
        except ValueError:
            pid = None
        external = (
            pid is not None
            and pid > 0
            and pid != mine
            and not _descendant_of(pid, mine)
            and _alive(pid)
        )
        if external:
            return (
                "external",
                (
                    f"the real state pid file {self.path} changed during the "
                    f"session (pid {pid}) but the pid belongs to a live "
                    "external process — left untouched; likely the real "
                    "service starting or restarting during the run"
                ),
                None,
            )
        now = current.decode("utf-8", "replace").strip()
        return (
            "changed",
            (
                f"the real state pid file {self.path} changed during this test "
                f"session (now {now!r}, pid {pid if pid is not None else 'unparseable'}) "
                "and was restored; suspected leak: a test ran the server "
                "entrypoint without HERDR_BRAIN_STATE_DIR/HOME isolation (PN-23)"
            ),
            current,
        )

    def _repair(self, leaking_bytes: bytes | None) -> bool:
        """Compare-then-write: restore the snapshot ONLY while the file still
        holds exactly the classified content (or is still missing when a
        deletion was classified). Returns True when the repair landed."""
        try:
            current = self.path.read_bytes()
        except FileNotFoundError:
            current = None
        except OSError:
            return False
        if leaking_bytes is not None:
            if current != leaking_bytes:
                return False
        elif current is not None:
            return False  # classified a deletion, but a file appeared: re-evaluate
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_bytes(self.content)
            os.utime(self.path, ns=(self.mtime_ns, self.mtime_ns))
            return True
        except OSError:
            return False

    def check_and_restore(self) -> tuple[str, str] | None:
        """Classifies the current pid file and repairs session-made leaks.

        Returns None when the file is unchanged, ("warning", message) when a
        live external process made the change (left untouched), and
        ("leak", message) when a session-made change was repaired (or the
        file was unreadable / kept racing — never repaired blind). Bounded:
        at most three check/repair rounds, then it fails WITHOUT writing.
        """
        if self.path is None or self.content is None or self.mtime_ns is None:
            return None  # did not exist at session start: stay inert
        for _ in range(3):
            kind, message, leaking_bytes = self._classify()
            if kind == "clean":
                return None
            if kind == "external":
                return ("warning", message)
            if kind == "unreadable":
                return ("leak", message)  # clear failure, no write attempt
            if self._repair(leaking_bytes):
                return ("leak", message)
        return (
            "leak",
            (
                f"the real state pid file {self.path} kept changing between "
                "check and repair; repair skipped after 3 rounds (the guard "
                "never writes blind) — suspected leak: a test ran the server "
                "entrypoint without HERDR_BRAIN_STATE_DIR/HOME isolation (PN-23)"
            ),
        )


def pytest_sessionstart(session: pytest.Session) -> None:
    guard = RealStatePidGuard()
    guard.snapshot()
    session.config.stash[_STATE_GUARD_KEY] = guard


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    guard = session.config.stash.get(_STATE_GUARD_KEY, None)
    if guard is None:
        return
    result = guard.check_and_restore()
    if result is None:
        return
    kind, message = result
    if kind == "warning":
        # An external live write: visible, named, but the session stays green.
        warnings.warn("test-state-isolation-guard: " + message)
        return
    # Run last so the normal summary still prints; _pytest.main's
    # wrap_session turns this into exit code 1 and writes the message
    # to stderr — a repair first, a loud failure second.
    raise pytest.exit.Exception(
        "test-state-isolation-guard: " + message, returncode=1
    )
