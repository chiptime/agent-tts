"""Inbox read/mark, replies and cancel semantics."""

from __future__ import annotations

import json

import pytest

from herdr_brain.herdr import AgentInfo
from herdr_brain.walky import MessageNotFound, WalkyRefusal, WalkyService


class Clock:
    def __init__(self, start: float = 1_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeMux:
    def __init__(self, panes) -> None:
        self.panes = list(panes)
        self.typed: list = []

    def list_agents(self):
        return list(self.panes)

    def read_screen(self, pane_id, n_lines=None, source="visible", as_ansi=False):
        return ""

    def pane_run(self, pane_id, command):
        self.typed.append((pane_id, command))


def pane(pid, token, status="idle", harness="opencode", title="pane title"):
    return AgentInfo(pid, harness, status, "id" if token else "", token, "/repo", title, False)


def ids(start=1):
    n = start

    def factory():
        nonlocal n
        mid = f"bm_{n:010d}"
        n += 1
        return mid

    return factory


def build(tmp_path, panes, clock=None):
    mux = FakeMux(panes)
    svc = WalkyService(state_dir=tmp_path, mux=mux, clock=clock or Clock(), id_factory=ids())
    return svc, mux


def env(pid):
    return {"HERDR_ENV": "1", "HERDR_PANE_ID": pid}


# -- inbox ----------------------------------------------------------------------


def test_inbox_lists_unread_then_marks_read(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b")])
    alice = svc.resolve_sender(env("w1:p1"))
    svc.send(alice, "w2:p2#ses_b", "first")
    svc.send(alice, "w2:p2#ses_b", "second")

    listed = svc.inbox("w2:p2")
    assert [m.body for m in listed] == ["first", "second"]
    assert svc.inbox("w2:p2") == []  # both marked read by the listing


def test_inbox_single_id_reads_full_body(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b")])
    alice = svc.resolve_sender(env("w1:p1"))
    svc.send(alice, "w2:p2#ses_b", "the full\nbody")
    msg = svc.inbox("w2:p2", "bm_0000000001")
    assert msg.body == "the full\nbody"
    assert svc.inbox("w2:p2") == []


def test_inbox_only_shows_my_pane(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b")])
    alice = svc.resolve_sender(env("w1:p1"))
    svc.send(alice, "w2:p2#ses_b", "for bob")
    assert svc.inbox("w1:p1") == []
    with pytest.raises(MessageNotFound):
        svc.inbox("w1:p1", "bm_0000000001")


def test_status_of_unknown_id_raises(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a")])
    with pytest.raises(MessageNotFound):
        svc.status("bm_deadbeef00")


# -- replies ---------------------------------------------------------------------


def test_reply_goes_to_the_sender_and_carries_the_chain(tmp_path):
    svc, mux = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b")])
    alice = svc.resolve_sender(env("w1:p1"))
    bob = svc.resolve_sender(env("w2:p2"))
    original = svc.send(alice, "w2:p2#ses_b", "question for bob")

    answer = svc.reply(bob, original.id, "here is the answer")
    assert answer.hops == 1
    assert answer.to_pane == "w1:p1"
    assert svc.status(answer.id).state == "typed"
    assert mux.typed[1][0] == "w1:p1"


def test_reply_only_to_messages_addressed_to_me(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b")])
    alice = svc.resolve_sender(env("w1:p1"))
    bob = svc.resolve_sender(env("w2:p2"))
    original = svc.send(alice, "w2:p2#ses_b", "for bob only")
    with pytest.raises(WalkyRefusal) as exc:
        svc.reply(alice, original.id, "alice butting in")
    assert "your inbox" in str(exc.value).lower()


def test_reply_to_operator_message_is_refused(tmp_path):
    svc, _ = build(tmp_path, [pane("w2:p2", "ses_b")])
    svc.operator_send("phone-altan", "w2:p2#ses_b", "from the operator")
    bob = svc.resolve_sender(env("w2:p2"))
    with pytest.raises(WalkyRefusal) as exc:
        svc.reply(bob, "bm_0000000001", "trying to answer")
    assert "operator" in str(exc.value).lower()


# -- cancel ----------------------------------------------------------------------


def test_cancel_own_held_message(tmp_path):
    clock = Clock()
    svc, mux = build(
        tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")], clock=clock
    )
    alice = svc.resolve_sender(env("w1:p1"))
    msg = svc.send(alice, "w2:p2#ses_b", "take this back")
    outcome = svc.cancel("w1:p1", msg.id)
    assert "canceled" in outcome.lower()

    mux.panes[1] = pane("w2:p2", "ses_b", status="idle")
    clock.advance(10)
    svc.tick()
    assert svc.status(msg.id).state == "canceled"
    assert mux.typed == []


def test_cancel_after_typing_is_refused(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b")])
    alice = svc.resolve_sender(env("w1:p1"))
    msg = svc.send(alice, "w2:p2#ses_b", "already delivered")
    with pytest.raises(WalkyRefusal) as exc:
        svc.cancel("w1:p1", msg.id)
    assert "already typed" in str(exc.value).lower()


def test_cancel_only_your_own_message(tmp_path):
    svc, _ = build(
        tmp_path,
        [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working"), pane("w3:p3", "ses_c")],
    )
    alice = svc.resolve_sender(env("w1:p1"))
    msg = svc.send(alice, "w2:p2#ses_b", "not yours")
    with pytest.raises(WalkyRefusal) as exc:
        svc.cancel("w3:p3", msg.id)
    assert "your own" in str(exc.value).lower()


def test_cancel_unknown_id_raises(tmp_path):
    svc, _ = build(tmp_path, [pane("w1:p1", "ses_a")])
    with pytest.raises(MessageNotFound):
        svc.cancel("w1:p1", "bm_deadbeef00")


# -- operator cancel / drop (P132-02) ------------------------------------------


def read_audit(tmp_path) -> list:
    path = tmp_path / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def held_operator_message(tmp_path, clock=None, device="phone-altan"):
    """An operator message held against a busy receiver, plus its service."""
    clock = clock or Clock()
    svc, mux = build(
        tmp_path, [pane("w2:p2", "ses_b", status="working")], clock=clock
    )
    msg = svc.operator_send(device, "w2:p2#ses_b", "held note from the operator")
    assert svc.status(msg.id).state == "held"
    return svc, mux, msg, clock


def test_operator_cancel_own_held_message(tmp_path):
    svc, mux, msg, clock = held_operator_message(tmp_path)
    outcome = svc.operator_cancel("phone-altan", msg.id)
    assert "canceled" in outcome.lower()

    record = svc.status(msg.id)
    assert record.state == "canceled"
    assert record.reason  # a clean, recorded reason (S1)
    # The message is dead: a later tick with an idle receiver never types it.
    mux.panes[0] = pane("w2:p2", "ses_b", status="idle")
    clock.advance(10)
    svc.tick()
    assert svc.status(msg.id).state == "canceled"
    assert mux.typed == []

    cancel_lines = [e for e in read_audit(tmp_path) if e["action"] == "msg.cancel"]
    assert len(cancel_lines) == 1
    assert cancel_lines[0]["device"] == "phone-altan"  # S1: device identity
    assert "held note" not in json.dumps(cancel_lines[0])  # never the body


def test_operator_cancel_queued_message(tmp_path):
    """queued is in IN_FLIGHT: the existing cancel contract covers it."""
    svc, _, msg, _ = held_operator_message(tmp_path)
    record = svc.status(msg.id)
    record.state = "queued"
    svc._store.upsert(record)
    outcome = svc.operator_cancel("phone-altan", msg.id)
    assert "canceled" in outcome.lower()
    assert svc.status(msg.id).state == "canceled"


def test_operator_cancel_refuses_another_device(tmp_path):
    svc, _, msg, _ = held_operator_message(tmp_path)
    with pytest.raises(WalkyRefusal) as exc:
        svc.operator_cancel("phone-other", msg.id)
    assert "your own" in str(exc.value).lower()
    assert svc.status(msg.id).state == "held"  # untouched


def test_operator_cancel_refuses_agent_message(tmp_path):
    svc, _, _, _ = held_operator_message(tmp_path)
    svc._mux.panes.append(pane("w3:p3", "ses_c"))
    alice = svc.resolve_sender(env("w3:p3"))
    agent_msg = svc.send(alice, "w2:p2#ses_b", "from the agent")
    with pytest.raises(WalkyRefusal) as exc:
        svc.operator_cancel("phone-altan", agent_msg.id)
    assert "your own" in str(exc.value).lower()


def test_operator_cancel_typed_is_refused(tmp_path):
    svc, mux, msg, _ = held_operator_message(tmp_path)
    mux.panes[0] = pane("w2:p2", "ses_b", status="idle")
    svc.tick()
    assert svc.status(msg.id).state == "typed"
    with pytest.raises(WalkyRefusal) as exc:
        svc.operator_cancel("phone-altan", msg.id)
    assert "already typed" in str(exc.value).lower()


def test_drop_moves_held_to_waiting_in_inbox(tmp_path):
    svc, mux, msg, clock = held_operator_message(tmp_path)
    outcome = svc.drop("w2:p2", msg.id, device="phone-altan")
    assert "inbox" in outcome.lower()

    record = svc.status(msg.id)
    assert record.state == "waiting_in_inbox"
    assert record.reason == "dropped by the operator"
    # S3: the agent still sees it in its inbox read...
    listed = svc.inbox("w2:p2")
    assert [m.id for m in listed] == [msg.id]
    # ...but tick will never type it, even with the receiver idle.
    mux.panes[0] = pane("w2:p2", "ses_b", status="idle")
    clock.advance(10)
    svc.tick()
    assert svc.status(msg.id).state == "waiting_in_inbox"
    assert mux.typed == []

    drop_lines = [e for e in read_audit(tmp_path) if e["action"] == "msg.drop"]
    assert len(drop_lines) == 1
    assert drop_lines[0]["device"] == "phone-altan"
    assert drop_lines[0]["pane_id"] == "w2:p2"
    assert drop_lines[0]["detail"]["id"] == msg.id
    assert "held note" not in json.dumps(drop_lines[0])  # never the body


def test_drop_refuses_a_typed_message(tmp_path):
    svc, mux, msg, _ = held_operator_message(tmp_path)
    mux.panes[0] = pane("w2:p2", "ses_b", status="idle")
    svc.tick()
    assert svc.status(msg.id).state == "typed"
    with pytest.raises(WalkyRefusal) as exc:
        svc.drop("w2:p2", msg.id, device="phone-altan")
    assert "already typed" in str(exc.value).lower()


def test_drop_refuses_non_held_states(tmp_path):
    svc, _, msg, _ = held_operator_message(tmp_path)
    for state in ("waiting_in_inbox", "canceled", "refused"):
        record = svc.status(msg.id)
        record.state = state
        svc._store.upsert(record)
        with pytest.raises(WalkyRefusal) as exc:
            svc.drop("w2:p2", msg.id, device="phone-altan")
        assert state in str(exc.value)


def test_drop_refuses_mismatched_pane(tmp_path):
    svc, _, msg, _ = held_operator_message(tmp_path)
    with pytest.raises(WalkyRefusal) as exc:
        svc.drop("w9:elsewhere", msg.id, device="phone-altan")
    assert "pane" in str(exc.value).lower()
    assert svc.status(msg.id).state == "held"  # untouched


def test_drop_unknown_id_raises(tmp_path):
    svc, _, _, _ = held_operator_message(tmp_path)
    with pytest.raises(MessageNotFound):
        svc.drop("w2:p2", "bm_deadbeef00", device="phone-altan")
