"""PN-39 probes: macOS daemon-failure candidates exercised deterministically on Linux.

The macOS engine job fails intermittently inside ``test_daemon.py`` (PN-31
zone; 1-in-10 runs, job duration 15m1s, log expired). PN-39's ranked
diagnosis (``odd/tasks/pn-39-macos-engine-daemon.md``) concluded no defect
is provable on Linux, so per S3 these probes PIN the contracts that make
each candidate unable to hang the suite, instead of changing engine code:

- The AF_UNIX bind failure a >104-byte socket path raises on macOS (Linux
  simulates it with a >108-byte path, same non-EADDRINUSE OSError branch)
  must fail FAST and LOUD, never hang (``ipc.server_socket`` warning,
  daemon exit rc 1).
- A playback worker that wedges forever inside synthesis must be cut by
  the queue watchdog, and the blocking play's reply — parked on the
  timeout-less ``waiter.event.wait()`` — must arrive via the manager's
  finalize hook, releasing the client instead of hanging it forever.
- A worker that unwinds LATE (after the watchdog already finalized its
  item) must be ignored by the id guard and still free the session.
- A queued play that never dispatches must be released by shutdown's
  stranded-waiter refusal, never hang.

RED/GREEN exception (stated per the brief): no deterministic RED state
exists for any of these on Linux — the suite is green and every guarantee
above already holds — so these are pinning probes (GREEN by construction),
not defect fixes. Engine code is untouched (S4).

Budgets here are generous lower bounds on trouble, never assert-latency
gates: a probe fails when a bounded join EXPIRES, which only happens on a
true hang.
"""

import threading
import time
import types

import pytest

from agent_tts import audio, constants, ipc, ownership
from agent_tts.audio import AudioSession
from agent_tts.daemon import Daemon, ProviderCache


@pytest.fixture
def channel(tmp_path, monkeypatch):
    """Isolates the transient channel files into a tmp dir (daemon-suite pattern)."""
    paths = {
        "lock": str(tmp_path / "playing.lock"),
        "pid": str(tmp_path / "current.pid"),
        "sock": str(tmp_path / "player.sock"),
        "port": str(tmp_path / "agent-tts-ipc.port"),
    }
    monkeypatch.setattr(audio, "LOCK_FILE", paths["lock"])
    monkeypatch.setattr(audio, "PID_FILE", paths["pid"])
    monkeypatch.setattr(audio, "IPC_SOCKET", paths["sock"])
    monkeypatch.setattr(constants, "IPC_PORT_FILE", paths["port"])
    monkeypatch.setattr(ipc, "IPC_PORT_FILE", paths["port"])
    monkeypatch.setattr(ownership, "IPC_PORT_FILE", paths["port"])
    monkeypatch.setenv("AGENT_TTS_PORT_FILE", paths["port"])
    yield paths
    audio.cleanup_locks()


class StubEngine:
    """Minimal provider stand-in: records calls, returns non-empty audio."""

    def __init__(self):
        self.calls = []

    async def synthesize(self, text, voice=None, rate=None, volume=None, pitch=None, stop_checker=None):
        self.calls.append({"text": text, "voice": voice})
        return b"stub-audio"


class _WedgeEngine:
    """Provider stand-in whose synthesize never returns until released.

    This is the worst case behind candidate C2: a playback worker parked
    inside synthesis, emitting no progress token, forever.
    """

    def __init__(self):
        self.calls = []
        self.blocker = threading.Event()

    async def synthesize(self, text, voice=None, rate=None, volume=None, pitch=None, stop_checker=None):
        self.calls.append({"text": text, "voice": voice})
        self.blocker.wait()  # a true wedge: no exception, no result, no token
        return b"stub-audio"


def _fake_play(gate=None, deadline_sec: float = 30.0):
    """AudioSession.play replacement that blocks until stop/gate, bounded."""

    def play(self, decoded):
        self.state["status"] = "playing"
        self.state["playing"] = True
        deadline = time.monotonic() + deadline_sec
        while (
            not self.state["stop"]
            and (gate is None or not gate.is_set())
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        self.state["status"] = "stopped"

    return play


def _install_decode_stub(monkeypatch):
    """Fakes cli.miniaudio.decode (the stub engine's bytes are not real audio)."""
    import array

    import agent_tts.cli as cli_mod

    class FakeDecoded:
        sample_rate = 24000
        nchannels = 1
        duration = 0.01
        samples = array.array("h", [0] * 240)

    monkeypatch.setattr(cli_mod, "miniaudio", types.SimpleNamespace(decode=lambda data: FakeDecoded()))


def _start_daemon_with_engine(channel, monkeypatch, engine, **daemon_kwargs) -> Daemon:
    """Builds and runs an in-process daemon over the given engine instance."""
    _install_decode_stub(monkeypatch)
    cache = ProviderCache(factory=lambda **kwargs: engine)
    d = Daemon(socket_path=channel["sock"], provider_cache=cache, **daemon_kwargs)
    monkeypatch.setattr(AudioSession, "play", _fake_play())
    thread = threading.Thread(target=d.run, daemon=True)
    thread.start()
    d._test_thread = thread
    d._test_engine = engine
    from agent_tts import ipc as ipc_mod

    deadline = time.monotonic() + 5.0
    reply = None
    while time.monotonic() < deadline:
        reply = ipc_mod.send_ipc_command("ping", socket_path=channel["sock"])
        if reply and reply.startswith("pong"):
            return d
        time.sleep(0.02)
    raise AssertionError(f"daemon never answered ping: {reply!r}")


def _play_async(d: Daemon, payload: dict):
    """Runs one blocking play off the caller's thread; returns (box, thread)."""
    import json

    box = []

    def run():
        box.append(d.handle_command(f"play {json.dumps(payload)}"))

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return box, t


def _wait_session_registered(d: Daemon, timeout_sec: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        with d._lock:
            if d.active_session is not None:
                return
        time.sleep(0.02)


def _stop_daemon(d: Daemon) -> None:
    d.request_shutdown()
    thread = getattr(d, "_test_thread", None)
    if thread is not None:
        thread.join(timeout=5.0)


# --- C3: overlong socket path (macOS AF_UNIX 104-byte limit) ------------------------


def test_overlong_socket_path_fails_fast_and_loud(channel, capsys):
    """A socket path past the AF_UNIX sun_path limit fails fast and loud.

    macOS raises on paths over 104 bytes (Linux over 108): this probe uses
    a >108-byte path to exercise the IDENTICAL bind-failure branch
    (``ipc.server_socket`` non-EADDRINUSE OSError). The contract: the
    daemon prints the bind warning, exits rc 1 within the join bound, and
    never hangs the suite. On macOS CI the same shape arrives as a fast
    ERROR with ``ipc: cannot bind control socket ...`` in the log — the
    candidate predicts a fast failure, never a hang.
    """
    long_path = str(channel["sock"])[:-len("player.sock")] + ("x" * 150) + "player.sock"
    assert len(long_path) > 108

    # cli registers SIGINT/SIGTERM handlers at import time, which only the
    # main thread may do (same pattern as the daemon suite): import it HERE
    # so run()'s lazy import in the daemon thread finds the cached module.
    import agent_tts.cli as _cli_registered  # noqa: F401

    d = Daemon(socket_path=long_path)
    thread = threading.Thread(target=d.run, daemon=True)
    thread.start()
    thread.join(timeout=10.0)
    assert not thread.is_alive(), (
        "an overlong socket path must fail fast (loud bind warning + rc 1), "
        "never hang the suite — but the daemon run() never returned"
    )
    err = capsys.readouterr().err
    assert "cannot bind control socket" in err
    assert "could not expose the control channel" in err


# --- C2: wedged worker -> watchdog cut -> blocking play released --------------------


def test_wedged_synth_is_cut_by_watchdog_and_releases_the_blocking_play(
    channel, monkeypatch
):
    """A playback worker wedged inside synthesis cannot hang its blocking play.

    The play handler parks on ``waiter.event.wait()`` (no timeout of its
    own). The watchdog must cut the silent session at the configured
    wedged timeout and the manager's finalize hook must release the
    waiter, so the play replies ``ok=false error=watchdog ...`` within the
    bounded join. Predicted log on macOS if this contract broke: no pytest
    summary at all (true hang); with it, the job can never wedge here.
    """
    engine = _WedgeEngine()
    d = _start_daemon_with_engine(channel, monkeypatch, engine, wedged_timeout_sec=0.3)
    try:
        box, play_thread = _play_async(d, {"text": "wedge", "label": "wedge"})
        _wait_session_registered(d)
        play_thread.join(timeout=30.0)
        assert not play_thread.is_alive(), (
            "a wedged playback must be cut by the watchdog (wedged_timeout_sec=0.3 "
            "+ 1.0s supervisor ticks) and release the blocking play — the play "
            "handler is still parked on waiter.event.wait() with no reply"
        )
        assert box and box[0].startswith("ok=false error=watchdog"), box
    finally:
        engine.blocker.set()  # let the wedged worker unwind (its late report is ignored)
        _stop_daemon(d)


def test_late_worker_finish_after_watchdog_cut_is_ignored_and_frees_the_session(
    channel, monkeypatch
):
    """Forced slow ``on_finished``: the late unwind changes nothing.

    After the watchdog finalized the wedged item (FAILED), the worker's
    eventual natural finish must be ignored (id guard: first finalize
    wins), the waiter must NOT be re-released with a second outcome, and
    the session must leave ``_sessions`` — no leaked speaker, no double
    accounting.
    """
    engine = _WedgeEngine()
    d = _start_daemon_with_engine(channel, monkeypatch, engine, wedged_timeout_sec=0.3)
    try:
        box, play_thread = _play_async(d, {"text": "late", "label": "late"})
        _wait_session_registered(d)
        play_thread.join(timeout=30.0)
        assert box and box[0].startswith("ok=false error=watchdog"), box
        snap = d.queue_manager.snapshot()
        assert snap.failed_count == 1
        assert snap.wedged_count == 1
        assert snap.completed_count == 0

        # Now the wedge releases: the worker unwinds naturally, minutes of
        # logic later in real terms, and its late report must be a no-op.
        engine.blocker.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            with d._lock:
                if not d._sessions:
                    break
            time.sleep(0.02)
        with d._lock:
            assert not d._sessions, "late unwind never freed its session"
        snap = d.queue_manager.snapshot()
        assert snap.completed_count == 0  # the late finish did not re-account
        assert snap.failed_count == 1 and snap.wedged_count == 1
        assert box == [box[0]]  # exactly one reply was ever delivered
    finally:
        engine.blocker.set()
        _stop_daemon(d)


# --- C2 (missing-wakeup class): shutdown releases a never-dispatched play -----------


def test_shutdown_releases_a_queued_never_dispatched_play(channel, monkeypatch):
    """A queued (never dispatched) blocking play must not outlive shutdown.

    While the first play holds the speaker, a second play parks on its
    waiter as pending. Shutdown must refuse it deterministically
    (``ok=false error=daemon shutting down``) via the stranded-waiter
    release, and the active play must answer ``status=stopped`` — both
    within the bounded joins. A missed wakeup here would park both client
    threads forever (the exact shape of a CI hang with no summary line).
    """
    engine = StubEngine()
    gate = threading.Event()
    _install_decode_stub(monkeypatch)
    cache = ProviderCache(factory=lambda **kwargs: engine)
    d = Daemon(socket_path=channel["sock"], provider_cache=cache)
    monkeypatch.setattr(AudioSession, "play", _fake_play(gate=gate))
    thread = threading.Thread(target=d.run, daemon=True)
    thread.start()
    d._test_thread = thread
    d._test_engine = engine
    from agent_tts import ipc as ipc_mod

    deadline = time.monotonic() + 5.0
    reply = None
    while time.monotonic() < deadline:
        reply = ipc_mod.send_ipc_command("ping", socket_path=channel["sock"])
        if reply and reply.startswith("pong"):
            break
        time.sleep(0.02)
    assert reply and reply.startswith("pong"), reply

    try:
        box1, play_thread1 = _play_async(d, {"text": "holder", "label": "holder"})
        _wait_session_registered(d)
        box2, play_thread2 = _play_async(d, {"text": "queued", "label": "queued"})

        d.request_shutdown()
        play_thread1.join(timeout=10.0)
        play_thread2.join(timeout=10.0)
        assert not play_thread1.is_alive(), "shutdown never released the active play"
        assert not play_thread2.is_alive(), (
            "shutdown never released the queued never-dispatched play — a stranded "
            "waiter parked forever (missing wakeup)"
        )
        assert box1 == ["status=stopped"], box1
        assert box2 == ["ok=false error=daemon shutting down"], box2
    finally:
        gate.set()
        _stop_daemon(d)
