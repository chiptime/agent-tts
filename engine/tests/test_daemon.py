"""Daemon core tests (AT-04): commands, dispatch, provider cache, lifecycle.

The daemon is exercised in-process against an isolated channel (same
pattern as the ownership suite): the dispatch, the play pipeline, and the
orderly shutdown all run through the production code paths. Playback is
faked at the session boundary (AudioSession.play) and at the synthesis
boundary (a stub engine factory), so no audio device or network provider
is needed.
"""

import json
import threading
import time
from unittest import mock

import pytest

from ipc_test_support import assert_channel_closed

import agent_tts.daemon as daemon_mod
import agent_tts.ipc as ipc
from agent_tts import audio, constants, ownership
from agent_tts.audio import AudioSession
from agent_tts.daemon import Daemon, ProviderCache, _inject_daemon_fields
from agent_tts.queue_manager import Policy, Priority, QueueManager
from tests.ipc_test_support import channel_endpoint


@pytest.fixture
def channel(tmp_path, monkeypatch):
    """Isolates the transient channel files into a tmp dir (ownership-suite pattern)."""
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


def _fake_play(decoded_to_stop: bool = True):
    """Returns an AudioSession.play replacement that blocks until stopped."""

    def play(self, decoded):
        self.state["status"] = "playing"
        self.state["playing"] = True
        deadline = time.monotonic() + 5.0
        while not self.state["stop"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.state["status"] = "stopped"

    return play


def _wait_for_ping(channel, timeout_sec: float = 5.0) -> str:
    deadline = time.monotonic() + timeout_sec
    last = None
    while time.monotonic() < deadline:
        last = ipc.send_ipc_command("ping", socket_path=channel["sock"])
        if last and last.startswith("pong"):
            return last
        time.sleep(0.02)
    return last


def _start_daemon(channel, monkeypatch, target_env=None, **daemon_kwargs) -> Daemon:
    """Builds and runs an in-process daemon with stubbed synthesis/playback."""
    import array
    import types

    import agent_tts.cli as cli_mod

    if target_env is not None:
        monkeypatch.setenv("AGENT_TTS_PLAYBACK", target_env)

    class FakeDecoded:
        sample_rate = 24000
        nchannels = 1
        duration = 0.01
        samples = array.array("h", [0] * 240)

    # cli.miniaudio.decode is faked: the stub engine's bytes are not real
    # audio, and the real session.play is faked one layer above anyway.
    monkeypatch.setattr(cli_mod, "miniaudio", types.SimpleNamespace(decode=lambda data: FakeDecoded()))

    stub_engine = StubEngine()
    cache = ProviderCache(factory=lambda **kwargs: stub_engine)
    d = Daemon(socket_path=channel["sock"], provider_cache=cache, **daemon_kwargs)
    monkeypatch.setattr(AudioSession, "play", _fake_play())
    thread = threading.Thread(target=d.run, daemon=True)
    thread.start()
    reply = _wait_for_ping(channel)
    assert reply and reply.startswith("pong"), f"daemon never answered ping: {reply!r}"
    d._test_thread = thread
    d._test_engine = stub_engine
    return d


def _stop_daemon(d: Daemon) -> None:
    d.request_shutdown()
    thread = getattr(d, "_test_thread", None)
    if thread is not None:
        thread.join(timeout=5.0)


def _play_async(d: Daemon, payload: dict):
    """Runs handle_command('play ...') on a thread; returns (reply_box, thread)."""
    box = []

    def run():
        box.append(d.handle_command(f"play {json.dumps(payload)}"))

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return box, t


# PN-39 (S3) true-hang budget: a blocking play parks on ``waiter.event.wait()``
# (daemon.py), which has no timeout of its own. Every finalize path releases
# it (worker finally, watchdog cut at the 30 s default wedged timeout,
# shutdown refusal), so a healthy reply lands in seconds. This budget is
# deliberately >2x the watchdog so it can only ever trip on a true hang
# (kernel-level stall on a CI runner), never on a slow machine — and when it
# trips it fails LOUD with the queue state instead of hanging CI forever.
PLAY_TRUE_HANG_BUDGET_SEC = 60.0


def _handle_command_bounded(d: Daemon, command: str, budget: float = PLAY_TRUE_HANG_BUDGET_SEC) -> str:
    """One ``d.handle_command(...)`` off the main thread, bounded (PN-39 S3)."""

    def call():
        return d.handle_command(command)

    box = []

    def run():
        box.append(call())

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout=budget)
    if t.is_alive():
        snap = d.queue_manager.snapshot()
        raise AssertionError(
            f"daemon command {command.split(maxsplit=1)[0]!r} never replied within "
            f"{budget:.0f}s (true-hang bound; a wedged item is cut by the watchdog "
            f"at the daemon's wedged timeout, so only a real hang trips this). "
            f"queue_len={snap.queue_len} active={'yes' if snap.active else 'no'} "
            f"failed_count={snap.failed_count} wedged_count={snap.wedged_count} "
            f"last_error={snap.last_error!r} "
            f"failed={[(v.id, v.error) for v in snap.failed]}"
        )
    return box[0]


def _send_play_bounded(payload: dict, socket_path: str, budget: float = PLAY_TRUE_HANG_BUDGET_SEC):
    """One blocking ``send_play`` off the main thread, bounded (PN-39 S3).

    ``send_play`` reads the reply with no socket timeout by design
    (blocking play semantics); this wrapper only bounds the TEST's wait
    and turns a forever-hang into a loud failure.
    """
    from agent_tts.daemon import send_play

    def call():
        return send_play(payload, socket_path=socket_path)

    box = []

    def run():
        box.append(call())

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout=budget)
    if t.is_alive():
        raise AssertionError(
            f"send_play never replied within {budget:.0f}s (true-hang bound, PN-39): "
            "the daemon-side play never finalized; see the queue snapshot in the "
            "daemon's stderr trace lines"
        )
    return box[0]


def _wait_session_registered(d: Daemon, timeout_sec: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        with d._lock:
            if d.active_session is not None:
                return
        time.sleep(0.02)


# --- ping (RF-AT-04-3) ---------------------------------------------------------------


def test_ping_answers_version_and_uptime(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        reply = ipc.send_ipc_command("ping", socket_path=channel["sock"])
        from agent_tts import __version__

        assert reply.startswith("pong ")
        assert f"version={__version__}" in reply
        assert "uptime=" in reply
    finally:
        _stop_daemon(d)


def test_ping_uptime_grows(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        first = ipc.send_ipc_command("ping", socket_path=channel["sock"])
        time.sleep(1.2)
        second = ipc.send_ipc_command("ping", socket_path=channel["sock"])
        up1 = int(first.split("uptime=")[1])
        up2 = int(second.split("uptime=")[1])
        assert up2 > up1
    finally:
        _stop_daemon(d)


# --- status (US-AT-04-3) -------------------------------------------------------------


def test_idle_status_reports_idle_uptime_provider_and_target(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        reply = ipc.send_ipc_command("status", socket_path=channel["sock"])
        assert reply.startswith("status=idle ")
        assert "uptime=" in reply
        assert "provider=none" in reply  # nothing synthesized yet
        assert "playback=local" in reply
    finally:
        _stop_daemon(d)


def test_status_during_playback_extends_session_status_with_uptime(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        box, play_thread = _play_async(d, {"text": "hello world", "voice": "elvira"})
        _wait_session_registered(d)

        reply = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            reply = ipc.send_ipc_command("status", socket_path=channel["sock"])
            if reply and "status=playing" in reply:
                break
            time.sleep(0.02)
        # Daemon fields extend the session payload without reshaping it:
        # legacy prefix intact, uptime injected before the free-text field.
        assert reply and reply.startswith("status=playing")
        assert "provider=edge" in reply  # session metadata still present
        assert "uptime=" in reply
        if " text=" in reply:
            head, text_value = reply.split(" text=", 1)
            assert "uptime=" in head  # injected before the free-text field

        # End the playback: the blocking play replies done.
        ipc.send_ipc_command("stop", socket_path=channel["sock"])
        play_thread.join(timeout=5.0)
        assert box == ["status=stopped"]
    finally:
        _stop_daemon(d)


# --- play (RF-AT-04-3, RNF-AT-04-5) ---------------------------------------------------


def test_play_runs_pipeline_and_replies_done(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        reply = _handle_command_bounded(
            d,
            "play " + json.dumps({"text": "hola mundo", "voice": "elvira", "rate": "+20%"}),
        )
        assert reply == "status=done"
        # The cached engine served the synthesis with the payload options.
        assert d._test_engine.calls == [{"text": "hola mundo", "voice": "elvira"}]
        # After playback the daemon is idle again (session unregistered).
        with d._lock:
            assert d.active_session is None
    finally:
        _stop_daemon(d)


def test_play_error_replies_err_and_keeps_daemon_alive(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        # Broken JSON payload: explicit typed error, daemon still answers pings.
        assert d.handle_command("play {not json").startswith("ok=false error=invalid play payload")
        # Missing text and file.
        assert d.handle_command("play {}").startswith("ok=false error=play requires")
        assert ipc.send_ipc_command("ping", socket_path=channel["sock"]).startswith("pong")
    finally:
        _stop_daemon(d)


def test_play_failure_replies_err(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)

    def failing_speech(*args, **kwargs):
        raise RuntimeError("synthesis exploded")

    with mock.patch.object(d._cli, "_play_speech", side_effect=failing_speech):
        reply = _handle_command_bounded(d, "play " + json.dumps({"text": "boom"}))
    assert reply == "ok=false error=synthesis exploded"
    with d._lock:
        assert d.active_session is None
        assert d._inflight == 0
    _stop_daemon(d)


def test_play_no_play_mode_synthesizes_without_session(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    builds = []
    real_build = d._cli._build_playback_session

    def recording_build(playback, label, **kwargs):
        builds.append((playback, label))
        return real_build(playback, label, **kwargs)

    with mock.patch.object(d._cli, "_build_playback_session", side_effect=recording_build):
        reply = _handle_command_bounded(
            d,
            "play " + json.dumps({"text": "solo síntesis", "no_play": True, "provider": "edge"}),
        )
    assert reply == "status=done"
    assert builds == []  # no playback session is built in no-play mode
    assert d._test_engine.calls and d._test_engine.calls[0]["text"] == "solo síntesis"
    _stop_daemon(d)


def test_play_with_file_plays_through_session(channel, monkeypatch, tmp_path):
    import struct
    import wave

    wav_path = tmp_path / "clip.wav"
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(struct.pack("<h", 0) * 2400)  # 0.1 s silence

    d = _start_daemon(channel, monkeypatch)
    played = {}

    def recording_play(self, decoded):
        played["frames"] = len(decoded.samples)
        played["sample_rate"] = decoded.sample_rate
        played["nchannels"] = decoded.nchannels
        self.state["status"] = "playing"

    monkeypatch.setattr(AudioSession, "play", recording_play)
    try:
        reply = _handle_command_bounded(d, "play " + json.dumps({"file": str(wav_path)}))
        assert reply == "status=done"
        # miniaudio.decode converts to its standard format (44.1 kHz
        # stereo): assert the 0.1 s duration survived, not a frame count.
        duration = played["frames"] / float(played["sample_rate"] * played["nchannels"])
        assert duration == pytest.approx(0.1, abs=0.01)
    finally:
        monkeypatch.setattr(AudioSession, "play", _fake_play())
        _stop_daemon(d)


def _write_silent_wav(tmp_path, frames: int = 2400):
    """Writes a 0.1 s silent WAV (same shape as the file-play test above)."""
    import struct
    import wave

    wav_path = tmp_path / "clip.wav"
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(struct.pack("<h", 0) * frames)
    return str(wav_path)


def test_play_file_with_unavailable_remote_target_falls_back_to_local(
    channel, monkeypatch, capsys, tmp_path
):
    """B6: a delegated replay keeps the documented local fallback.

    --play-file routes through the daemon; when the remote target is
    unavailable (wsl-ps without powershell.exe), the legacy in-process
    replay path warned once and played locally (tests/test_play_file_target.py,
    README replay section). The delegated path must honor the same
    contract instead of a hard ERR reply.
    """
    import agent_tts.cli as cli_mod

    wav_path = _write_silent_wav(tmp_path)
    monkeypatch.setattr(cli_mod, "is_wsl_ps_available", lambda: False)
    d = _start_daemon(channel, monkeypatch, target_env="wsl-ps")
    played = []

    def recording_play(self, decoded):
        played.append(type(self).__name__)
        self.state["status"] = "playing"

    monkeypatch.setattr(AudioSession, "play", recording_play)
    try:
        reply = _handle_command_bounded(d, "play " + json.dumps({"file": wav_path}))
        assert reply == "status=done"
        # The local session carried the audio, not a remote one.
        assert played == ["AudioSession"]
        assert "falling back to local playback" in capsys.readouterr().err
    finally:
        monkeypatch.setattr(AudioSession, "play", _fake_play())
        _stop_daemon(d)


def test_speak_with_unavailable_remote_target_stays_a_clear_error(
    channel, monkeypatch, capsys
):
    """B6 boundary: the replay fallback must not soften the speak path.

    A forced wsl-ps target without powershell.exe keeps the documented
    clear-error contract (README wsl-ps section) on text plays.
    """
    import agent_tts.cli as cli_mod

    monkeypatch.setattr(cli_mod, "is_wsl_ps_available", lambda: False)
    d = _start_daemon(channel, monkeypatch, target_env="wsl-ps")
    try:
        reply = d.handle_command("play " + json.dumps({"text": "hola"}))
        assert reply == "ok=false error=playback target unavailable (exit 1)"
        with d._lock:
            assert d.active_session is None
    finally:
        _stop_daemon(d)


# --- CONF-1: large delegated payloads over the real IPC framing ------------------------


def test_large_play_payload_round_trips_through_the_channel(channel, monkeypatch):
    """A >= 1 MB delegated play crosses the socket complete, not truncated."""
    d = _start_daemon(channel, monkeypatch)
    try:
        big_text = "a" * (1024 * 1024)
        reply = _send_play_bounded({"text": big_text, "no_play": True}, socket_path=channel["sock"])
        assert reply == "status=done"
        # The daemon synthesized the FULL text: framing did not drop bytes.
        assert d._test_engine.calls and d._test_engine.calls[0]["text"] == big_text
    finally:
        _stop_daemon(d)


def test_oversized_play_payload_beyond_hard_cap_fails_clearly(channel, monkeypatch):
    """Beyond the documented hard cap the reply is a clear error, never a
    silent truncation that surfaces as an invalid-JSON parse failure.

    Framing v2 (A2''=B1''): the cap is enforced in the client before any
    wire write, so the size error is immediate and typed."""
    d = _start_daemon(channel, monkeypatch)
    try:
        from agent_tts.daemon import send_play

        from agent_tts.ipc import MAX_PAYLOAD

        runaway = "b" * (MAX_PAYLOAD + 2048)
        reply = send_play({"text": runaway, "no_play": True}, socket_path=channel["sock"])
        assert reply is not None and reply.startswith("ERR: command too large"), reply
    finally:
        _stop_daemon(d)


# --- CONF-2 -> D4: concurrent play queues, the active one stays controllable ------------


def test_second_concurrent_play_queues_and_first_stays_controllable(channel, monkeypatch):
    """D4 (approved behavior change, BLOQUE 1.3): a plain play never
    rejects with busy — it enters the queue as working/queue and waits.
    The FIRST playback remains the controllable one until it ends; the
    second dispatches only after the first finalized (RF-AT-08-6)."""
    d = _start_daemon(channel, monkeypatch)
    try:
        box, play_thread = _play_async(d, {"text": "primera", "label": "primera"})
        _wait_session_registered(d)

        # A second play while audio is active: QUEUED (D4), never an
        # error and never a supersede — its reply arrives when ITS
        # playback ends.
        box2, play_thread2 = _play_async(d, {"text": "segunda", "label": "segunda"})

        # The FIRST playback is still the controllable one.
        reply = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            reply = ipc.send_ipc_command("pause", socket_path=channel["sock"])
            if reply and "status=paused" in reply:
                break
            time.sleep(0.02)
        assert reply and "status=paused" in reply

        ipc.send_ipc_command("stop", socket_path=channel["sock"])
        play_thread.join(timeout=5.0)
        assert box == ["status=stopped"]

        # Now the second item owns the speaker; stop it to end the test.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            with d._lock:
                active = d.active_session
            if active is not None:
                break
            time.sleep(0.02)
        ipc.send_ipc_command("stop", socket_path=channel["sock"])
        play_thread2.join(timeout=5.0)
        assert not play_thread2.is_alive(), "queued play must reply, not hang"
        assert box2 == ["status=stopped"]
    finally:
        _stop_daemon(d)


def test_no_play_request_does_not_displace_active_playback(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        box, play_thread = _play_async(d, {"text": "audio activo"})
        _wait_session_registered(d)

        # A synthesis-only request while audio plays must not orphan the
        # active session's control: active_session is not clobbered.
        assert _handle_command_bounded(
            d, "play " + json.dumps({"text": "solo texto", "no_play": True})
        ) == "status=done"

        # stop still controls the ORIGINAL playback; it cannot lie.
        ipc.send_ipc_command("stop", socket_path=channel["sock"])
        play_thread.join(timeout=2.0)
        assert box == ["status=stopped"]
    finally:
        _stop_daemon(d)


def test_shutdown_stops_all_inflight_sessions(channel):
    """Shutdown stops every tracked in-flight session, not just active_session."""
    d = Daemon(socket_path=channel["sock"])
    stopped = []

    class FakeSession:
        def stop(self):
            stopped.append(self)

    a, b = FakeSession(), FakeSession()
    with d._lock:
        d._sessions.update([a, b])
        d.active_session = a
    d._shutdown()
    assert set(stopped) == {a, b}


@pytest.mark.parametrize("manager_first", [True, False], ids=["manager-first", "registration-first"])
def test_play_registering_during_shutdown_is_refused_not_orphaned(channel, monkeypatch, manager_first):
    """RS-1: a play registering while _shutdown drains cannot escape the stop.

    _shutdown snapshots _sessions once: a play whose session registers
    after the snapshot but before the drain check used to run to
    completion without ever receiving stop. Registration is now refused
    with a deterministic error once shutdown has started.
    """
    import types

    d = Daemon(
        socket_path=channel["sock"],
        provider_cache=ProviderCache(factory=lambda **kw: StubEngine()),
    )
    builder_entered = threading.Event()
    release_builder = threading.Event()
    manager_finalized = threading.Event()
    handoffs = []
    stopped = []
    real_finalize = d.queue_manager._finalize_hook

    def observed_finalize(item, outcome, error):
        real_finalize(item, outcome, error)
        manager_finalized.set()
        if manager_first:
            # Force the manager's waiter release BEFORE registration refusal.
            release_builder.set()

    monkeypatch.setattr(d.queue_manager, "_finalize_hook", observed_finalize)

    class Early:
        def stop(self):
            stopped.append(self)
            if not manager_first:
                # _shutdown has set its flag and snapshotted the early session.
                # Hold it here until the builder returns and registration fails.
                release_builder.set()
                handoffs.append(manager_finalized.wait(timeout=10.0))

    class Late:
        def __init__(self):
            self.state = {"stop": False}

        def stop(self):
            stopped.append(self)

    with d._lock:
        d._sessions.add(Early())

    late = Late()
    played = []

    def fake_build(target, label, **kw):
        builder_entered.set()
        assert release_builder.wait(timeout=10.0), "builder was never released"
        return late

    async def fake_play_speech(session, text, **kw):
        played.append(bool(session.state.get("stop")))

    d._cli = types.SimpleNamespace(
        _build_playback_session=fake_build, _play_speech=fake_play_speech
    )

    replies = []

    def run_play():
        replies.append(d.handle_command("play " + json.dumps({"text": "tarde"})))

    play_thread = threading.Thread(target=run_play, daemon=True)
    play_thread.start()
    try:
        assert builder_entered.wait(timeout=10.0), "play never reached session construction"
        d._shutdown()
        play_thread.join(timeout=10.0)
        assert not play_thread.is_alive(), "shutdown refusal never replied"
        assert manager_finalized.is_set()
        assert all(handoffs), "registration refusal was not acknowledged"
        # Both real finalization orderings must preserve the same refusal.
        assert replies == ["ok=false error=daemon shutting down"]
        assert played == []
        assert len(stopped) == 1  # only the pre-snapshot session existed
    finally:
        release_builder.set()
        play_thread.join(timeout=10.0)
        d.queue_manager.shutdown()


@pytest.mark.parametrize("registered,shutting_down,outcome,error,expected", [
    (False, True, "stopped", None, ("failed", "daemon shutting down")),
    (True, True, "stopped", None, ("stopped", None)),
    (False, False, "stopped", None, ("stopped", None)),
    (False, True, "failed", "actual failure", ("failed", "actual failure")),
    (True, True, "failed", "actual failure", ("failed", "actual failure")),
])
def test_shutdown_finalize_changes_only_unregistered_stops(channel, registered, shutting_down, outcome, error, expected):
    import types
    from agent_tts.queue_manager import PlaybackOutcome

    d = Daemon(socket_path=channel["sock"])
    waiter = daemon_mod._QueueWaiter()
    session = object() if registered else None
    d._shutting_down = shutting_down
    d._dispatched_items[1] = {"session": session, "worker": None, "waiter": waiter}
    if registered:
        d._sessions.add(session)
        d.active_session = session
    try:
        d._on_manager_finalize(types.SimpleNamespace(id=1), PlaybackOutcome(outcome), error)
        assert waiter.event.is_set()
        assert (waiter.outcome.value, waiter.error) == expected
        assert d.active_session is None
        assert d._sessions == set()
        # A duplicate manager report cannot overwrite the first outcome.
        d._on_manager_finalize(types.SimpleNamespace(id=1), PlaybackOutcome.STOPPED, None)
        assert (waiter.outcome.value, waiter.error) == expected
    finally:
        d.queue_manager.shutdown()


def test_shutdown_command_stops_inflight_playback(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    box, play_thread = _play_async(d, {"text": "larga"})
    _wait_session_registered(d)
    try:
        ipc.send_ipc_command("shutdown", socket_path=channel["sock"])
        d._test_thread.join(timeout=5.0)
        play_thread.join(timeout=5.0)
        assert box == ["status=stopped"]
    finally:
        _stop_daemon(d)


# --- SOS-1/B5: the request's provider/voice/winhost endpoint reach the session ---------


def test_play_status_reports_requested_provider_and_voice(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        box, play_thread = _play_async(
            d, {"text": "hola", "provider": "piper", "voice": "es-ES-AlvaroNeural"}
        )
        _wait_session_registered(d)
        reply = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            reply = ipc.send_ipc_command("status", socket_path=channel["sock"])
            if reply and "status=playing" in reply:
                break
            time.sleep(0.02)
        # The session metadata mirrors what the request asked for, not the
        # daemon's inherited environment/defaults.
        assert reply and "provider=piper" in reply, reply
        assert "voice=es-ES-AlvaroNeural" in reply, reply

        ipc.send_ipc_command("stop", socket_path=channel["sock"])
        play_thread.join(timeout=5.0)
        assert box == ["status=stopped"]
    finally:
        _stop_daemon(d)


@pytest.mark.parametrize("target", ["wsl-ps", "winhost"])
def test_play_status_reports_requested_provider_and_voice_for_remote_targets(
    channel, monkeypatch, target
):
    """RS-2 (SOS-1/B5): daemon status honors provider/voice for remote targets too.

    The pipeline is faked at _play_speech: what is under test is the
    session metadata the daemon constructs (through the real
    _build_playback_session) and surfaces over IPC.
    """
    import agent_tts.cli as cli_mod

    monkeypatch.setattr(cli_mod, "is_wsl_ps_available", lambda: True)

    async def fake_play_speech(session, text, **kw):
        deadline = time.monotonic() + 5.0
        while not session.state.get("stop") and time.monotonic() < deadline:
            time.sleep(0.02)

    d = _start_daemon(channel, monkeypatch)
    try:
        with mock.patch.object(d._cli, "_play_speech", fake_play_speech):
            box, play_thread = _play_async(
                d,
                {
                    "text": "remoto",
                    "playback": target,
                    "provider": "piper",
                    "voice": "es-ES-AlvaroNeural",
                },
            )
            _wait_session_registered(d)
            reply = None
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                reply = ipc.send_ipc_command("status", socket_path=channel["sock"])
                if reply and "status=" in reply and "ERR" not in reply:
                    break
                time.sleep(0.02)
            assert reply and "provider=piper" in reply, reply
            assert "voice=es-ES-AlvaroNeural" in reply, reply

            ipc.send_ipc_command("stop", socket_path=channel["sock"])
            play_thread.join(timeout=5.0)
            assert box == ["status=stopped"]
    finally:
        _stop_daemon(d)


def test_build_playback_session_forwards_provider_voice_to_remote_sessions(monkeypatch):
    """RS-2: the requested provider/voice reach the remote session objects."""
    import agent_tts.cli as cli_mod
    from agent_tts.powershell_playback import PowershellSession
    from agent_tts.winhost_client import RemoteAudioSession

    for var in ("AGENT_TTS_PROVIDER", "AGENT_TTS_VOICE", "TTS_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cli_mod, "is_wsl_ps_available", lambda: True)

    ps = cli_mod._build_playback_session(
        "wsl-ps", "L", provider="piper", voice="es-ES-AlvaroNeural"
    )
    assert isinstance(ps, PowershellSession)
    assert ps.provider == "piper"
    assert ps.voice == "es-ES-AlvaroNeural"

    remote = cli_mod._build_playback_session(
        "winhost", "L", provider="elevenlabs", voice="rachel"
    )
    assert isinstance(remote, RemoteAudioSession)
    assert remote.provider == "elevenlabs"
    assert remote.voice == "rachel"


def test_play_winhost_endpoint_crosses_ipc_boundary(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    builds = []
    real_build = d._cli._build_playback_session

    def recording_build(playback, label, **kwargs):
        builds.append((playback, kwargs))
        return real_build(playback, label, **kwargs)

    try:
        with mock.patch.object(d._cli, "_build_playback_session", side_effect=recording_build):
            _handle_command_bounded(
                d,
                "play "
                + json.dumps(
                    {
                        "text": "remoto",
                        "playback": "winhost",
                        "winhost_host": "192.0.2.10",
                        "winhost_port": 7799,
                        "no_play": False,
                    }
                ),
            )
            _handle_command_bounded(
                d,
                "play " + json.dumps({"text": "sin endpoint", "playback": "local"}),
            )
        # The daemon passed the client's winhost endpoint into session
        # construction as an env overlay the remote session resolves
        # against (candidate_hosts honors the explicit host).
        winhost_kwargs = builds[0][1]
        assert "AGENT_TTS_WINHOST_HOST" in winhost_kwargs["env"]
        assert winhost_kwargs["env"]["AGENT_TTS_WINHOST_HOST"] == "192.0.2.10"
        assert winhost_kwargs["env"]["AGENT_TTS_WINHOST_PORT"] == "7799"
        from agent_tts.playback_target import candidate_hosts

        assert candidate_hosts(winhost_kwargs["env"]) == ["192.0.2.10"]
        # Without endpoint values in the payload there is no overlay: the
        # daemon's own environment resolves as before.
        assert builds[1][1]["env"] is None
    finally:
        _stop_daemon(d)


# --- RF-AT-04-6: playback target at startup and per request --------------------------


def test_playback_target_resolved_at_startup_from_env(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch, target_env="winhost")
    builds = []

    def fake_build(playback, label, **kwargs):
        builds.append(playback)
        session = AudioSession(label=label)
        return session

    with mock.patch.object(d._cli, "_build_playback_session", side_effect=fake_build):
        # No explicit target in the payload: the startup target applies.
        _handle_command_bounded(d, "play " + json.dumps({"text": "uno"}))
        assert builds == ["winhost"]
        # An event can force the target (RF-AT-04-6).
        _handle_command_bounded(d, "play " + json.dumps({"text": "dos", "playback": "local"}))
        assert builds == ["winhost", "local"]
    _stop_daemon(d)


def test_invalid_requested_target_fails_open_to_local(channel, monkeypatch, capsys):
    d = Daemon(socket_path=channel["sock"])
    assert d._request_target("bogus-target") == "local"
    assert "falling back to local playback" in capsys.readouterr().err


# --- Existing commands over the active session (RF-AT-04-2) ---------------------------


def test_existing_commands_delegate_to_active_session(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        box, play_thread = _play_async(d, {"text": "texto largo"})
        _wait_session_registered(d)
        # pause delegates and returns the session status (plus daemon uptime).
        reply = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            reply = ipc.send_ipc_command("pause", socket_path=channel["sock"])
            if reply and "status=paused" in reply:
                break
            time.sleep(0.02)
        assert reply and "status=paused" in reply and "uptime=" in reply

        ipc.send_ipc_command("stop", socket_path=channel["sock"])
        play_thread.join(timeout=5.0)
        assert box == ["status=stopped"]
    finally:
        _stop_daemon(d)


def test_idle_commands_without_session_answer_clearly(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        sock = channel["sock"]
        # A3: control commands against an idle daemon are typed errors
        # (ok=false), never payload-shaped text.
        assert ipc.send_ipc_command("pause", socket_path=sock) == "ok=false error=no active playback session"
        assert ipc.send_ipc_command("seek +10", socket_path=sock) == "ok=false error=no active playback session"
        # stop is idempotent silence: the user's goal already holds.
        assert ipc.send_ipc_command("stop", socket_path=sock) == "status=stopped"
    finally:
        _stop_daemon(d)


# --- shutdown (RF-AT-04-3) and channel cleanup (RF-AT-04-1) ---------------------------


def test_shutdown_command_stops_daemon_and_frees_channel(channel, monkeypatch):
    import os

    d = _start_daemon(channel, monkeypatch)
    endpoint = channel_endpoint(channel)
    assert os.path.exists(endpoint)
    assert os.path.exists(channel["pid"])
    with open(channel["pid"]) as f:
        assert f.read() == str(__import__("os").getpid())  # PID_FILE: informational marker (RF-AT-04-1)

    reply = ipc.send_ipc_command("shutdown", socket_path=channel["sock"])
    assert reply and reply.startswith("ok")

    d._test_thread.join(timeout=5.0)
    # Orderly exit frees the channel: socket and pid markers are gone.
    assert_channel_closed(endpoint)
    assert not os.path.exists(channel["pid"])
    assert not os.path.exists(channel["lock"])


# --- Provider cache (RNF-AT-04-5) -----------------------------------------------------


class _ModelSessionEngine(StubEngine):
    """A stub provider that claims resident in-process model memory (kokoro's shape)."""

    retains_model_session = True


def test_provider_cache_reuses_instance_per_configuration():
    built = []

    def factory(**kwargs):
        engine = StubEngine()
        built.append(kwargs)
        return engine

    cache = ProviderCache(factory=factory)
    a = cache.get(provider_name="edge")
    b = cache.get(provider_name="edge")
    assert a is b
    assert built == [{"provider_name": "edge", "openai_key": None, "openai_base_url": None,
                      "openai_model": None, "eleven_key": None, "eleven_model": None,
                      "piper_model": None}]

    # A different configuration gets its own instance without evicting.
    c = cache.get(provider_name="openai", openai_key="sk-x")
    assert c is not a
    assert cache.last_name == "openai"
    assert cache.get(provider_name="edge") is a


def test_provider_cache_evicts_idle_model_session_after_ttl():
    """Issue #1: a resident-model provider (kokoro) is dropped after its idle window."""
    built = []

    def factory(**kwargs):
        engine = _ModelSessionEngine()
        built.append(engine)
        return engine

    cache = ProviderCache(factory=factory, model_idle_evict_sec=0.05)
    first = cache.get(provider_name="kokoro")
    assert cache.get(provider_name="kokoro") is first  # warm while in use
    time.sleep(0.08)  # outlive the idle window
    second = cache.get(provider_name="kokoro")
    assert second is not first
    assert len(built) == 2  # the reload is the explicit cost of eviction
    assert len(cache._instances) == 1  # the stale instance did not linger
    assert first not in cache._instances.values()


def test_provider_cache_never_evicts_non_model_providers():
    """Subprocess/HTTP providers hold no model memory: they stay cached forever."""
    built = []

    def factory(**kwargs):
        engine = StubEngine()
        built.append(engine)
        return engine

    cache = ProviderCache(factory=factory, model_idle_evict_sec=0.02)
    first = cache.get(provider_name="edge")
    time.sleep(0.08)
    assert cache.get(provider_name="edge") is first
    assert len(built) == 1


def test_provider_cache_last_use_resets_the_model_idle_clock():
    """The idle window counts from the LAST use, not from construction."""
    cache = ProviderCache(factory=lambda **kwargs: _ModelSessionEngine(), model_idle_evict_sec=0.10)
    first = cache.get(provider_name="kokoro")
    time.sleep(0.06)
    assert cache.get(provider_name="kokoro") is first  # refreshed: still warm
    time.sleep(0.06)
    assert cache.get(provider_name="kokoro") is first  # 0.12 s since first, 0.06 s since last
    time.sleep(0.14)
    assert cache.get(provider_name="kokoro") is not first  # quiet past the window: evicted


# --- PN-31 S3: request-less daemon lets go ---------------------------------------------


def test_provider_cache_sweep_evicts_without_requests():
    """The idle sweep runs with zero requests: the loop calls it directly.

    The eviction used to happen only inside get(), so a daemon that no
    one spoke to kept the model resident forever. An injected clock lets
    this test lapse the idle window without a single get() in between.
    """
    built = []

    def factory(**kwargs):
        engine = _ModelSessionEngine()
        built.append(engine)
        return engine

    clock = [1000.0]
    cache = ProviderCache(factory=factory, model_idle_evict_sec=600.0, clock=lambda: clock[0])
    first = cache.get(provider_name="kokoro")
    assert built == [first]
    clock[0] += 601.0  # idle window lapses with NO requests
    cache.sweep()
    second = cache.get(provider_name="kokoro")
    assert second is not first  # evicted: the reload is the explicit cost
    assert built == [first, second]


def test_provider_cache_sweep_keeps_warm_instances_and_honors_explicit_now():
    """Inside the window the sweep keeps the instance; the clock is injectable."""

    def factory(provider_name, **kwargs):
        if provider_name == "kokoro":
            return _ModelSessionEngine()
        return StubEngine()  # subprocess/HTTP-like: no resident model

    clock = [1000.0]
    cache = ProviderCache(factory=factory, model_idle_evict_sec=600.0, clock=lambda: clock[0])
    model = cache.get(provider_name="kokoro")
    edge = cache.get(provider_name="edge")  # no resident model: never swept
    cache.sweep(now=clock[0] + 100.0)  # inside the window
    assert cache.get(provider_name="kokoro") is model
    assert cache.get(provider_name="edge") is edge
    cache.sweep(now=clock[0] + 700.0)  # past the window
    assert cache.get(provider_name="kokoro") is not model
    assert cache.get(provider_name="edge") is edge  # subprocess-like: kept


def test_daemon_main_loop_sweeps_cache_and_exits_on_idle_without_requests(monkeypatch):
    """The run() loop sweeps the cache and idles out with a cached provider.

    Full loop over a faked channel: no request ever arrives, the injected
    clock lapses the idle window, the daemon exits orderly (rc 0) and the
    loop's sweep released the resident model.
    """
    # cli registers SIGINT/SIGINT handlers at import time, which only the
    # main thread may do: import it HERE (main thread) so run()'s lazy
    # import in the daemon thread finds the cached module (the lifecycle
    # suite gets this for free from earlier imports in the same process).
    import agent_tts.cli as _cli_registered  # noqa: F401

    started_servers = []
    stopped_servers = []

    class FakeServer:
        def __init__(self, command_handler, socket_path):
            self.command_handler = command_handler
            self.server_sock = object()
            started_servers.append(self)

        def start(self):
            pass

        def stop(self):
            stopped_servers.append(self)

    built = []

    def factory(**kwargs):
        engine = _ModelSessionEngine()
        built.append(engine)
        return engine

    clock_now = [10_000.0]
    cache = ProviderCache(factory=factory, model_idle_evict_sec=600.0, clock=lambda: clock_now[0])
    cached = cache.get(provider_name="kokoro")

    d = Daemon(
        socket_path="/nonexistent/pn31.sock",
        # Production shape: the provider window (600 s) is much shorter
        # than the daemon's idle timeout, so the loop sweep releases the
        # model WHILE the daemon lives, well before the daemon itself
        # idles out.
        idle_timeout_sec=5_000.0,
        provider_cache=cache,
        clock=lambda: clock_now[0],
    )
    monkeypatch.setattr(daemon_mod, "IPCServer", FakeServer)
    monkeypatch.setattr(daemon_mod, "_write_player_locks", lambda: None)
    monkeypatch.setattr(daemon_mod, "owns_channel", lambda: True)
    monkeypatch.setattr(daemon_mod, "cleanup_locks", lambda: None)

    done = []
    thread = threading.Thread(target=lambda: done.append(d.run()), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and thread.is_alive():
        clock_now[0] += 100.0  # advance the injected idle clock: no requests
        time.sleep(0.01)
    thread.join(timeout=1.0)
    assert not thread.is_alive(), "daemon did not idle out on the injected clock"
    assert done == [0]  # orderly idle exit
    assert cached not in cache._instances.values()  # the loop sweep let it go
    assert built == [cached]  # and no reload ever happened (no requests)
    assert stopped_servers == started_servers  # channel freed exactly once


def test_idle_exit_logs_an_explicit_marker(monkeypatch, capsys):
    """PN-31 S4: the daemon says WHY it exited (explicit marker, rc stays 0).

    The idle exit must be recognizable in the daemon log as deliberate:
    a supervisor (or systemd Restart=on-failure) reads a clean exit as
    "do not relaunch". The marker names the timeout and lands on stderr
    after the channel is freed, so the log reads in causal order.
    """
    import agent_tts.cli as _cli_registered  # noqa: F401

    class FakeServer:
        def __init__(self, command_handler, socket_path):
            self.server_sock = object()

        def start(self):
            pass

        def stop(self):
            pass

    clock_now = [100.0]
    d = Daemon(
        socket_path="/nonexistent/pn31.sock",
        idle_timeout_sec=500.0,
        provider_cache=ProviderCache(factory=lambda **kwargs: StubEngine()),
        clock=lambda: clock_now[0],
    )
    monkeypatch.setattr(daemon_mod, "IPCServer", FakeServer)
    monkeypatch.setattr(daemon_mod, "_write_player_locks", lambda: None)
    monkeypatch.setattr(daemon_mod, "owns_channel", lambda: True)
    monkeypatch.setattr(daemon_mod, "cleanup_locks", lambda: None)

    done = []
    thread = threading.Thread(target=lambda: done.append(d.run()), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and thread.is_alive():
        clock_now[0] += 100.0
        time.sleep(0.01)
    thread.join(timeout=1.0)
    assert not thread.is_alive()
    assert done == [0]  # orderly: a clean exit code, never an error
    err = capsys.readouterr().err
    assert "idle exit after 500s without requests" in err


def test_shutdown_exit_does_not_claim_idle(monkeypatch, capsys):
    """A shutdown-command exit stays silent about idleness (PN-31 S4 contrast)."""
    import agent_tts.cli as _cli_registered  # noqa: F401

    class FakeServer:
        def __init__(self, command_handler, socket_path):
            self.server_sock = object()

        def start(self):
            pass

        def stop(self):
            pass

    clock_now = [100.0]
    d = Daemon(
        socket_path="/nonexistent/pn31.sock",
        idle_timeout_sec=5000.0,
        provider_cache=ProviderCache(factory=lambda **kwargs: StubEngine()),
        clock=lambda: clock_now[0],
    )
    monkeypatch.setattr(daemon_mod, "IPCServer", FakeServer)
    monkeypatch.setattr(daemon_mod, "_write_player_locks", lambda: None)
    monkeypatch.setattr(daemon_mod, "owns_channel", lambda: True)
    monkeypatch.setattr(daemon_mod, "cleanup_locks", lambda: None)

    thread = threading.Thread(target=d.run, daemon=True)
    thread.start()
    d.request_shutdown()
    thread.join(timeout=5.0)
    assert not thread.is_alive()
    assert "idle exit" not in capsys.readouterr().err


def test_play_file_releases_decoded_pcm_after_buffer_load(channel, monkeypatch, tmp_path):
    """Issue #1: file replay sustains only the session buffer.

    play() drops its decoded reference once the buffer owns the PCM, and
    _play_file passes it as an unbound expression — neither holds a stale
    strong reference to a potentially whole-digest PCM after load. (The
    encoded bytes release with the decode helper's frame by construction.)
    """
    import gc
    import weakref

    path = tmp_path / "clip.wav"
    import array as array_mod

    from agent_tts.wav import pcm_to_wav

    path.write_bytes(pcm_to_wav(array_mod.array("h", [7] * 2400), 24000, 1, 2))

    decoded_boxes = []

    def fake_play(self, decoded):
        # Keep ONLY a weak reference: a strong ref here would pin the PCM.
        decoded_boxes.append(weakref.ref(decoded))
        self._load_decoded_locked(decoded)
        self.state["status"] = "playing"

    monkeypatch.setattr(AudioSession, "play", fake_play)
    session = AudioSession(label="file-mem")
    Daemon._play_file(session, str(path))
    gc.collect()
    # The decoded PCM: play() dropped it; _play_file never bound it.
    assert decoded_boxes[0]() is None
    # Behavior unchanged: the session buffer still holds the audio
    # (miniaudio may resample, so assert loaded-and-consistent, not exact).
    assert session.total_frames > 0
    assert session.total_frames == len(session.raw_bytes) // session.frame_size
    assert session._buffer_loaded


def test_daemon_reuses_warm_engine_across_plays(channel, monkeypatch):
    d = _start_daemon(channel, monkeypatch)
    try:
        _handle_command_bounded(d, "play " + json.dumps({"text": "primera"}))
        _handle_command_bounded(d, "play " + json.dumps({"text": "segunda"}))
        # One stub engine instance served both plays (cache hit).
        assert len(d.providers._instances) == 1
        assert [c["text"] for c in d._test_engine.calls] == ["primera", "segunda"]
    finally:
        _stop_daemon(d)


# --- Reply field injection -------------------------------------------------------------


def test_inject_daemon_fields_keeps_free_text_field_last():
    base = "status=playing pos=1.00 total=9.00 text=Hola mundo con espacios"
    out = _inject_daemon_fields(base, " uptime=42")
    assert out == "status=playing pos=1.00 total=9.00 uptime=42 text=Hola mundo con espacios"


def test_inject_daemon_fields_appends_without_free_text():
    assert _inject_daemon_fields("status=stopped", " uptime=7") == "status=stopped uptime=7"


# --- Queue manager mount point (BLOQUE 1.3 / AT-08, hito Cola) -------------------------


def test_daemon_constructs_the_queue_manager_at_the_mount_point():
    """T2 seam: the manager sits above the active-session slot from startup.

    The play path is intentionally unchanged in this unit (the IPC
    enqueue command lands in T3); what must hold today is that the mount
    point BLOQUE 1.2 reserved is occupied by a healthy, idle manager.
    """
    d = Daemon(socket_path="unused.sock")
    assert isinstance(d.queue_manager, QueueManager)
    snap = d.queue_manager.snapshot()
    assert snap.queue_len == 0
    assert snap.active is None
    assert d.active_session is None  # the session slot below the manager


def test_shutdown_closes_the_queue_manager():
    """Daemon teardown stops the manager's supervisor with it."""
    d = Daemon(socket_path="unused.sock")
    d._shutdown()
    with pytest.raises(RuntimeError):
        d.queue_manager.enqueue(priority=Priority.DONE, policy=Policy.QUEUE)
