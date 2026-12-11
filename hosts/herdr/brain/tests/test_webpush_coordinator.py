"""Notification coordinator: coalescing, cancellation, retraction (S5).

Pure decision logic with an injectable clock and sink — no transport,
no store. The window: transitions pile up for a few seconds, then ONE
summary per kind goes out; a pane handled inside the window never
reaches the phone; handled after delivery retracts (a ``cleared`` slot
or a replacing summary when others still need the operator).
"""

from __future__ import annotations

import pytest

from herdr_brain.webpush.coordinator import (
    NotificationCoordinator,
    cache_tag,
    cache_warn_payload,
    gate_closed_payload,
    gate_proposed_payload,
    gate_tag,
    send_tag,
)
from herdr_brain.webpush.sender import topic_sendable

WINDOW = 2.0


@pytest.fixture()
def captured():
    events = []

    def sink(payload, topic):
        events.append({"payload": payload, "topic": topic})

    return events, sink


def _tick_at(clock):
    return lambda now: clock.__setitem__("now", now)


def test_single_blocked_agent_is_named_with_question(captured):
    events, sink = captured
    clock = {"now": 100.0}
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: clock["now"], sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿Desplegar a producción?", now=100.0)
    coord.tick(now=100.0 + WINDOW + 0.1)
    assert len(events) == 1
    payload = events[0]["payload"]
    assert payload["v"] == 1
    assert payload["kind"] == "blocked"
    assert payload["pane_id"] == "p1"
    assert "claude-1" in payload["title"]
    assert payload["question"] == "¿Desplegar a producción?"
    assert payload["body"] == "¿Desplegar a producción?"
    assert payload["tag"] == "brain-herd"
    assert events[0]["topic"] == "brain-herd"


def test_two_blocked_agents_coalesce_into_plural(captured):
    events, sink = captured
    clock = {"now": 100.0}
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: clock["now"], sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", now=100.0)
    coord.transition("p2", "codex-2", "blocked", question="¿B?", now=100.5)
    coord.tick(now=100.0 + WINDOW + 0.1)
    assert len(events) == 1
    payload = events[0]["payload"]
    assert payload["kind"] == "blocked"
    assert payload["pane_id"] is None
    assert "2" in payload["title"]
    assert "claude-1" in payload["body"] and "codex-2" in payload["body"]
    assert "question" not in payload  # plural summaries carry no single question


def test_handled_inside_window_cancels_the_notification(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", now=100.0)
    coord.handled("p1", "claude-1", now=100.5)
    coord.tick(now=100.0 + WINDOW + 1.0)
    assert events == []


def test_handled_after_delivery_retracts_with_cleared(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", now=100.0)
    coord.tick(now=100.0 + WINDOW + 0.1)
    coord.handled("p1", "claude-1", now=105.0)
    assert len(events) == 2
    cleared = events[1]["payload"]
    assert cleared["kind"] == "cleared"
    assert cleared["pane_id"] == "p1"
    assert cleared["tag"] == "brain-herd"
    assert events[1]["topic"] == "brain-herd"


def test_partial_retraction_replaces_the_summary(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", now=100.0)
    coord.transition("p2", "codex-2", "blocked", question="¿B?", now=100.5)
    coord.tick(now=100.0 + WINDOW + 0.1)
    coord.handled("p1", "claude-1", now=105.0)
    assert len(events) == 2
    replacement = events[1]["payload"]
    assert replacement["kind"] == "blocked"
    assert "codex-2" in replacement["body"]
    assert "claude-1" not in replacement["body"]
    # The last pane handled closes the slot entirely.
    coord.handled("p2", "codex-2", now=106.0)
    assert events[2]["payload"]["kind"] == "cleared"


def test_done_and_blocked_never_share_one_summary(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", now=100.0)
    coord.transition("p2", "codex-2", "done", text="lista la prueba", now=100.5)
    coord.tick(now=100.0 + WINDOW + 0.1)
    kinds = {e["payload"]["kind"] for e in events}
    assert kinds == {"blocked", "done"}
    done_payload = next(e["payload"] for e in events if e["payload"]["kind"] == "done")
    assert "codex-2" in done_payload["title"]
    assert done_payload["body"] == "lista la prueba"


def test_gate_adds_approve_reject_actions(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", gate_id="g-7", now=100.0)
    coord.tick(now=100.0 + WINDOW + 0.1)
    actions = events[0]["payload"]["actions"]
    assert [a["action"] for a in actions] == ["approve", "reject"]
    assert all(a["gate"] == "g-7" for a in actions)
    assert actions[0]["title"] == "Aprobar"
    assert actions[1]["title"] == "Rechazar"


def test_new_transition_after_flush_reopens_window(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "claude-1", "blocked", question="¿A?", now=100.0)
    coord.tick(now=100.0 + WINDOW + 0.1)
    assert len(events) == 1
    coord.transition("p2", "codex-2", "done", text="fin", now=104.0)
    coord.tick(now=104.0 + WINDOW + 0.1)
    assert len(events) == 2


def test_tick_without_pending_sends_nothing(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.tick(now=200.0)
    assert events == []


def test_single_error_agent_says_it_stopped_with_the_error(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition(
        "p1", "opencode repo", "error",
        text="opencode repo se detuvo por un error: The usage limit has been reached",
        question="The usage limit has been reached", now=100.0,
    )
    coord.tick(now=100.0 + WINDOW + 0.1)
    payload = events[0]["payload"]
    assert payload["kind"] == "error"
    assert payload["pane_id"] == "p1"
    assert payload["title"] == "opencode repo se detuvo por un error"
    assert payload["body"] == "The usage limit has been reached"


def test_several_error_agents_coalesce_and_retract(captured):
    events, sink = captured
    coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
    coord.transition("p1", "a", "error", question="x", now=100.0)
    coord.transition("p2", "b", "error", question="y", now=100.0)
    coord.tick(now=100.0 + WINDOW + 0.1)
    assert events[0]["payload"]["title"] == "2 agentes se detuvieron por un error"
    assert events[0]["payload"]["body"] == "Con error: a, b"
    coord.handled("p1")
    coord.handled("p2")
    assert events[-1]["payload"]["kind"] == "cleared"


class TestCacheWarnPayload:
    """The cache warning's wording, pinned where it is built (the
    tick sends it verbatim): an honest countdown inside the margin,
    and COLD wording instead of the absurd "caduca en menos de 0 s"."""

    def test_counts_down_inside_the_margin(self):
        payload = cache_warn_payload("opencode repo", idle_s=240.0, expires_in_s=60.0)
        assert payload["kind"] == "cache-warn"
        assert payload["pane_id"] is None or isinstance(payload["pane_id"], str)
        assert "opencode repo lleva 4 min sin actividad" in payload["body"]
        assert "caduca en menos de 60 s" in payload["body"]

    def test_says_cold_instead_of_a_zero_second_countdown(self):
        payload = cache_warn_payload("opencode repo", idle_s=400.0, expires_in_s=0.0)
        assert "ya está frío" in payload["body"]
        assert "0 s" not in payload["body"]

    def test_minutes_floor_like_a_clock_would(self):
        payload = cache_warn_payload("claude-1", idle_s=359.0, expires_in_s=0.0)
        assert "lleva 5 min sin actividad" in payload["body"]


class TestCacheTag:
    def test_one_collapse_key_per_pane(self):
        assert cache_tag("w1:p1") != cache_tag("w2:p2")

    def test_stable_and_sendable(self):
        tag = cache_tag("w14:p2")
        assert tag == cache_tag("w14:p2")
        assert topic_sendable(tag)


# ── parity-f7g S7: tracked-send notifications ────────────────────────────────


class TestSendTrack:
    """One tracked-send fact per dispatch: no coalescing window (the
    window folds HERD flurries; a send is one per-pane fact), one
    collapse key per pane so a newer send replaces the older one."""

    def test_error_says_the_send_failed_with_the_message(self, captured):
        events, sink = captured
        coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
        coord.send_track(
            "w1:p1", "opencode repo", "error",
            error={"name": "APIError", "message": "usage limit reached"},
        )
        assert len(events) == 1  # immediate: no tick() needed
        payload = events[0]["payload"]
        assert payload["v"] == 1
        assert payload["kind"] == "send-error"
        assert payload["pane_id"] == "w1:p1"
        assert payload["title"] == "El envío a opencode repo falló"
        assert payload["body"] == "usage limit reached"
        assert payload["tag"] == send_tag("w1:p1")
        assert events[0]["topic"] == send_tag("w1:p1")

    def test_error_without_a_message_still_says_something(self, captured):
        events, sink = captured
        coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
        coord.send_track("w1:p1", "opencode repo", "error", error=None)
        assert events[0]["payload"]["body"]  # never an empty push body

    def test_no_start_names_the_fifteen_second_rule(self, captured):
        events, sink = captured
        coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
        coord.send_track("w1:p1", "claude repo", "no_start")
        payload = events[0]["payload"]
        assert payload["kind"] == "send-no_start"
        assert payload["title"] == "El envío a claude repo no arrancó"
        assert "15 s" in payload["body"]

    def test_stalled_names_the_three_minute_quiet(self, captured):
        events, sink = captured
        coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
        coord.send_track("w1:p1", "claude repo", "stalled")
        payload = events[0]["payload"]
        assert payload["kind"] == "send-stalled"
        assert payload["title"] == "El envío a claude repo parece colgado"
        assert "3 min" in payload["body"]

    def test_unknown_states_never_push(self, captured):
        events, sink = captured
        coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
        coord.send_track("w1:p1", "claude repo", "done")
        coord.send_track("w1:p1", "claude repo", "pane_gone")
        assert events == []

    def test_send_track_never_opens_the_herd_window(self, captured):
        events, sink = captured
        coord = NotificationCoordinator(window_s=WINDOW, clock=lambda: 100.0, sink=sink)
        coord.send_track("w1:p1", "claude repo", "stalled")
        # A later herd transition still coalesces on its own window.
        coord.transition("w1:p1", "claude repo", "done", text="fin", now=100.0)
        coord.tick(now=100.0 + WINDOW + 0.1)
        kinds = [e["payload"]["kind"] for e in events]
        assert kinds == ["send-stalled", "done"]

    def test_send_tags_follow_the_coordinators_slot_rules(self):
        assert send_tag("w1:p1") != send_tag("w2:p2")
        assert send_tag("w1:p1") == send_tag("w1:p1")
        assert send_tag("w1:p1") != cache_tag("w1:p1")  # its own slot
        assert topic_sendable(send_tag("w9:p9"))


class TestGatePushPayloads:
    """PN-10 S3: the gate push carries display facts only.

    The gate id, the tool, the (already masked and bounded) summary, the
    pane id when one exists, and the two actions bound to the gate id.
    No device bearer, approval token, speech token or request id. The
    Service Worker contract stays: a tap only focuses or opens
    ``/?gate=<id>`` — these helpers add no field the worker would act on.
    """

    FORBIDDEN_KEYS = {"token", "request_id", "speech_request_id", "authorization", "device"}

    def test_gate_proposed_payload_carries_display_facts_only(self):
        payload = gate_proposed_payload(
            "abc123def456",
            "send_to_session",
            "corre los tests",
            pane_id="w7:p4",
            agent="opencode",
        )
        assert set(payload) == {
            "v", "kind", "gate_id", "tool", "pane_id",
            "title", "body", "tag", "actions",
        }
        assert not (set(payload) & self.FORBIDDEN_KEYS)
        assert payload["kind"] == "gate"
        assert payload["gate_id"] == "abc123def456"
        assert payload["tool"] == "send_to_session"
        assert payload["pane_id"] == "w7:p4"
        assert payload["tag"] == gate_tag("abc123def456")
        assert "opencode" in payload["body"] and "corre los tests" in payload["body"]
        # The two actions, bound to the gate id — the SW tap deep link.
        assert payload["actions"] == [
            {"action": "approve", "title": "Aprobar", "gate": "abc123def456"},
            {"action": "reject", "title": "Rechazar", "gate": "abc123def456"},
        ]

    def test_gate_proposed_payload_without_pane_or_agent(self):
        payload = gate_proposed_payload("abc123def456", "create_session", "prepara el release")
        assert payload["pane_id"] is None
        assert "create_session" in payload["body"]
        assert "prepara el release" in payload["body"]

    def test_gate_tag_is_sendable_and_per_gate(self):
        assert topic_sendable(gate_tag("abc123def456"))
        assert gate_tag("abc123def456") == gate_tag("abc123def456")  # re-send replaces
        assert gate_tag("abc123def456") != gate_tag("other456789ab")
        assert gate_tag("abc123def456") != cache_tag("abc123def456")  # its own slot
        assert gate_tag("abc123def456") != send_tag("abc123def456")

    def test_gate_closed_payload_reuses_the_gate_tag_without_credentials(self):
        payload = gate_closed_payload("abc123def456")
        assert set(payload) <= {
            "v", "kind", "gate_id", "pane_id", "title", "body", "tag",
        }
        assert not (set(payload) & self.FORBIDDEN_KEYS)
        assert payload["kind"] == "cleared"
        assert payload["tag"] == gate_tag("abc123def456")  # same slot: replaces
