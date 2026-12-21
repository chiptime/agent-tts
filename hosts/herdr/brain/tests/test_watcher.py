"""Watcher unit tests: transitions, baseline silence, debounce, digests.

Subprocess is never real; TTS is a fake renderer writing dummy bytes.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from herdr_brain.config import Settings
from herdr_brain.herdr import AgentInfo
from herdr_brain.watcher import (
    ANNOUNCEMENT_PREFIX,
    FALLBACK_DETAIL,
    AgentWatcher,
    AnnouncementHub,
    agent_label,
    clip_detail,
)


def make_agent(pane="w1:p1", value="ses_watch000001", status="working", focused=True, cwd="/repo"):
    return AgentInfo(
        pane_id=pane, agent="opencode", status=status, session_kind="id",
        session_value=value, cwd=cwd, title="Watched", focused=focused,
    )


def fake_tts(fail=False):
    def _render(settings, text, out_path):
        if fail:
            raise RuntimeError("no tts")
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"ID3")
        return out_path

    return _render


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class TestHub:
    def test_subscribe_publish_receive(self):
        hub = AnnouncementHub()
        _, q = hub.subscribe()
        hub.publish({"text": "hi"})
        assert q.get_nowait() == {"text": "hi"}

    def test_unsubscribe_stops_delivery(self):
        hub = AnnouncementHub()
        sub_id, q = hub.subscribe()
        hub.unsubscribe(sub_id)
        hub.publish({"text": "hi"})
        assert q.empty()

    def test_full_queue_drops_oldest(self):
        hub = AnnouncementHub(max_queue=2)
        _, q = hub.subscribe()
        for i in range(4):
            hub.publish({"n": i})
        assert q.get_nowait()["n"] == 2
        assert q.get_nowait()["n"] == 3


class TestDigestText:
    def test_returns_full_text_when_within_cap(self):
        assert clip_detail("Dos cosas. Y una más.", 300) == "Dos cosas. Y una más."

    def test_truncates_at_last_sentence_end_within_cap(self):
        text = "Frase uno. Frase dos. Frase tres."
        assert clip_detail(text, 20) == "Frase uno."

    def test_hard_cuts_single_sentence_exceeding_cap(self):
        clipped = clip_detail("larga " * 60, 300)
        assert len(clipped) == 300
        assert clipped.endswith("...")

    def test_collapses_whitespace_and_newlines(self):
        assert clip_detail("linea uno\nlinea dos", 300) == "linea uno linea dos"

    def test_none_for_empty(self):
        assert clip_detail(None, 300) is None
        assert clip_detail("  \n ", 300) is None

    def test_label_uses_cwd_basename(self):
        agent = make_agent(cwd="/home/bruno/Code/personal/compare-prices")
        assert agent_label(agent) == "opencode compare-prices"

    def test_done_announcement_with_transcript_detail(
        self, settings, make_stub, active_agent, monkeypatch, tmp_path
    ):
        import sqlite3

        db = tmp_path / "opencode.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INT, data TEXT)")
        conn.execute("CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, time_created INT, data TEXT)")
        conn.execute(
            "INSERT INTO message VALUES ('m1', ?, 1, ?)",
            (active_agent.session_value, json_dump_role("assistant")),
        )
        conn.execute(
            "INSERT INTO part VALUES ('m1-p1', 'm1', ?, 1, ?)",
            (active_agent.session_value, json_dump_text("Migración aplicada. Quedan pruebas.")),
        )
        conn.commit()
        conn.close()
        monkeypatch.setenv("OPENCODE_DB", str(db))

        agent = make_agent(value=active_agent.session_value, status="working")
        stub = make_stub(agents=[agent])
        clock = FakeClock()
        spoken = []

        def recording_tts(settings, text, out_path):
            spoken.append(text)
            return fake_tts()(settings, text, out_path)

        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=recording_tts, clock=clock)
        watcher.poll_once()  # baseline

        stub._agents = [make_agent(value=active_agent.session_value, status="done")]
        produced = watcher.poll_once()
        assert len(produced) == 1
        ann = produced[0]
        assert ann["type"] == "transition"
        assert ann["status"] == "done"
        assert ann["label"] == "opencode repo"
        assert ann["text"] == "opencode repo terminó: Migración aplicada. Quedan pruebas."
        assert ann["audio_url"] and ann["audio_url"].startswith("/audio/ann-")
        # Audio/visual parity: the spoken announcement IS the SSE text payload.
        assert spoken == [ann["text"]]

    def test_blocked_announcement_uses_pending_excerpt(self, settings, make_stub):
        stub = make_stub(agents=[make_agent(status="working")], screen="Do you want to allow this? (y/n)")
        spoken = []

        def recording_tts(settings, text, out_path):
            spoken.append(text)
            return fake_tts()(settings, text, out_path)

        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=recording_tts, clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="blocked")]
        produced = watcher.poll_once()
        assert produced[0]["text"] == (
            "opencode repo necesita tu atención: Do you want to allow this? (y/n)"
        )
        # Audio/visual parity: the spoken announcement IS the SSE text payload.
        assert spoken == [produced[0]["text"]]

    def test_done_detail_truncates_at_sentence_boundary(self, settings, make_stub):
        full = " ".join(f"Frase {i} con contenido." for i in range(20))
        stub = make_stub(agents=[make_agent(status="working")], screen=full)
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        produced = watcher.poll_once()
        detail = produced[0]["text"].split(": ", 1)[1]
        assert len(detail) <= 300
        assert len(detail) > 200  # carries far more than the old 120-char clip
        assert detail.endswith(".")  # cut at a sentence end, not mid-word
        assert full.startswith(detail)

    def test_done_detail_hard_cuts_single_long_sentence(self, settings, make_stub):
        stub = make_stub(agents=[make_agent(status="working")], screen="palabra " * 60)
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        produced = watcher.poll_once()
        detail = produced[0]["text"].split(": ", 1)[1]
        assert len(detail) == 300
        assert detail.endswith("...")

    def test_detail_cap_is_configurable(self, settings, make_stub):
        settings = Settings(**{**settings.__dict__, "announce_max_chars": 50})
        stub = make_stub(
            agents=[make_agent(status="working")],
            screen="Frase corta. " + "palabra " * 20,
        )
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        produced = watcher.poll_once()
        detail = produced[0]["text"].split(": ", 1)[1]
        assert detail == "Frase corta."

    def test_fallback_detail_when_all_reads_fail(self, settings, make_stub):
        stub = make_stub(agents=[make_agent(status="working")], fail_screen=True)
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        produced = watcher.poll_once()
        assert produced[0]["text"].endswith(FALLBACK_DETAIL)
        assert produced[0]["audio_url"] is None or produced[0]["audio_url"].startswith("/audio/")

    def test_tts_failure_keeps_text_event(self, settings, make_stub):
        stub = make_stub(agents=[make_agent(status="working")], screen="allow? (y/n)")
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(fail=True), clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="blocked")]
        produced = watcher.poll_once()
        assert produced[0]["audio_url"] is None
        assert "(y/n)" in produced[0]["text"]


def json_dump_role(role):
    import json

    return json.dumps({"role": role})


def json_dump_text(text):
    import json

    return json.dumps({"type": "text", "text": text})


class TestTransitions:
    def test_baseline_is_silent_even_if_already_done(self, settings, make_stub):
        stub = make_stub(agents=[make_agent(status="done")])
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        assert watcher.poll_once() == []

    def test_working_to_done_announces_once(self, settings, make_stub):
        agent = make_agent(status="working")
        stub = make_stub(agents=[agent])
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        watcher.poll_once()

        stub._agents = [make_agent(status="done")]
        assert len(watcher.poll_once()) == 1
        # Same status again: no new announcement.
        assert watcher.poll_once() == []

    def test_idle_transitions_are_skipped(self, settings, make_stub):
        agent = make_agent(status="working")
        stub = make_stub(agents=[agent])
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        watcher.poll_once()
        stub._agents = [make_agent(status="idle")]
        assert watcher.poll_once() == []

    def test_debounce_still_guards_flapping_without_new_work(self, settings, make_stub):
        """The debounce window survives (S6a kept it for flaps): a pane
        that flickers done → idle → done inside 60 s, WITHOUT going back
        to work, is re-announced only after the window elapses."""
        clock = FakeClock()
        agent = make_agent(status="working")
        stub = make_stub(agents=[agent])
        watcher = AgentWatcher(
            settings, herdr=stub, tts_renderer=fake_tts(), clock=clock
        )
        watcher.poll_once()

        stub._agents = [make_agent(status="done")]
        assert len(watcher.poll_once()) == 1

        # Flicker back to idle, then to done again within the window.
        clock.advance(10)
        stub._agents = [make_agent(status="idle")]
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        assert watcher.poll_once() == []

        # After the debounce window the same transition announces again.
        clock.advance(61)
        stub._agents = [make_agent(status="idle")]
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        assert len(watcher.poll_once()) == 1

    def test_a_new_turns_done_announces_again_inside_the_window(
        self, settings, make_stub
    ):
        """S6(a): the pane went back to WORK between the two dones, so
        the second done is a NEW turn's outcome — the 60 s debounce must
        not swallow it."""
        clock = FakeClock()
        stub = make_stub(agents=[make_agent(status="working")])
        watcher = AgentWatcher(
            settings, herdr=stub, tts_renderer=fake_tts(), clock=clock
        )
        watcher.poll_once()

        stub._agents = [make_agent(status="done")]
        assert len(watcher.poll_once()) == 1

        clock.advance(10)
        stub._agents = [make_agent(status="working")]
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        assert len(watcher.poll_once()) == 1

    def test_herdr_failure_is_silent(self, settings, make_stub):
        stub = make_stub(agents=[])

        def boom():
            raise RuntimeError("list down")

        stub.list_agents = boom
        watcher = AgentWatcher(settings, herdr=stub, tts_renderer=fake_tts(), clock=FakeClock())
        assert watcher.poll_once() == []


class TestCleanup:
    def test_old_announcement_mp3s_removed(self, settings, make_stub, tmp_path):
        audio_dir = tmp_path / "audio"
        audio_dir.mkdir()
        settings = Settings(**{**settings.__dict__, "audio_dir": str(audio_dir)})
        old = audio_dir / f"{ANNOUNCEMENT_PREFIX}old.mp3"
        old.write_bytes(b"x")
        aged = time.time() - 7200
        import os

        os.utime(old, (aged, aged))
        chat = audio_dir / "chatanswer.mp3"
        chat.write_bytes(b"x")
        os.utime(chat, (aged, aged))

        watcher = AgentWatcher(
            settings, herdr=make_stub(agents=[make_agent(status="done")]),
            tts_renderer=fake_tts(), clock=FakeClock(),
        )
        watcher.poll_once()
        watcher.poll_once()

        assert not old.exists()
        assert chat.exists()  # chat audio is never touched


class TestAnnouncementHtml:
    def test_attaches_rendered_html_when_renderer_succeeds(
        self, settings, make_stub, monkeypatch
    ):
        from herdr_brain.transcripts import Turn

        monkeypatch.setattr(
            "herdr_brain.watcher.read_turns",
            lambda agent, sid, n: [Turn("assistant", "**Resumen:** listo y `ok`.")],
        )
        stub = make_stub(agents=[make_agent(status="working")])
        rendered_inputs = []

        def fake_html(text: str) -> str:
            rendered_inputs.append(text)
            return "<p><strong>Resumen:</strong> listo y <code>ok</code>.</p>"

        watcher = AgentWatcher(
            settings,
            herdr=stub,
            tts_renderer=fake_tts(),
            clock=FakeClock(),
            html_renderer=fake_html,
        )
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        produced = watcher.poll_once()
        assert len(produced) == 1
        assert rendered_inputs == [produced[0]["text"]]
        assert produced[0]["html"] == "<p><strong>Resumen:</strong> listo y <code>ok</code>.</p>"

    def test_html_renderer_failure_degrades_fail_soft(
        self, settings, make_stub, monkeypatch
    ):
        from herdr_brain.transcripts import Turn

        monkeypatch.setattr(
            "herdr_brain.watcher.read_turns",
            lambda agent, sid, n: [Turn("assistant", "**Resumen:** listo.")],
        )
        stub = make_stub(agents=[make_agent(status="working")])

        def broken_html(text: str) -> str:
            raise RuntimeError("renderer down")

        watcher = AgentWatcher(
            settings,
            herdr=stub,
            tts_renderer=fake_tts(),
            clock=FakeClock(),
            html_renderer=broken_html,
        )
        watcher.poll_once()
        stub._agents = [make_agent(status="done")]
        produced = watcher.poll_once()
        assert len(produced) == 1
        assert "html" not in produced[0]
        assert "**Resumen:**" in produced[0]["text"]
