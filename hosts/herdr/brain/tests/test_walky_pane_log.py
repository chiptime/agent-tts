"""The operator's read-only pane log: `WalkyService.list_for_pane`.

The pane log is the non-mutating sibling of the inbox (S13): it lists
everything addressed to a pane plus everything that pane's agent sent,
newest first, bounded by a clamped limit — and it must NEVER touch the
``read`` field or rewrite the ledger file. `GET /msg/pane` rides on it
(test_msg_routes.py holds the HTTP contract).
"""

from __future__ import annotations

import hashlib

from herdr_brain.walky import WalkyService
from herdr_brain.walky.federation import FederatedWalkyService

from tests.test_walky_store_cli import Clock, FakeMux, ids, pane


def env(pid):
    return {"HERDR_ENV": "1", "HERDR_PANE_ID": pid}


def ledger_bytes(state_dir):
    path = state_dir / "messages" / "ledger.json"
    if not path.exists():
        return b""
    return path.read_bytes()


def ledger_digest(state_dir) -> str:
    return hashlib.sha256(ledger_bytes(state_dir)).hexdigest()


def build(tmp_path, panes, clock=None):
    mux = FakeMux(panes)
    svc = WalkyService(state_dir=tmp_path, mux=mux, clock=clock or Clock(), id_factory=ids())
    return svc, mux


class TestBidirectionalNewestFirst:
    def test_lists_received_operator_sent_and_own_sends(self, tmp_path):
        clock = Clock()
        svc, _ = build(
            tmp_path,
            [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")],
            clock=clock,
        )
        alice = svc.resolve_sender(env("w1:p1"))
        first = svc.send(alice, "w2:p2#ses_b", "question for bob")
        clock.advance(2)
        note = svc.operator_send("phone", "w2:p2#ses_b", "operator note")
        clock.advance(5)
        second = svc.send(alice, "w2:p2#ses_b", "second question")

        rows = svc.list_for_pane("w2:p2")
        assert [m.id for m in rows] == [second.id, note.id, first.id]
        assert [m.created for m in rows] == sorted(
            (m.created for m in rows), reverse=True
        )
        # Received (agent + operator) and the pane's own sends all show up.
        senders = {(m.from_kind, m.from_key) for m in rows}
        assert ("agent", "w1:p1") in senders
        assert ("operator", "operator:phone") in senders

    def test_unknown_pane_is_an_honest_empty_list(self, tmp_path):
        svc, _ = build(tmp_path, [pane("w1:p1", "ses_a")])
        assert svc.list_for_pane("w9:none") == []

    def test_other_panes_do_not_leak_into_the_log(self, tmp_path):
        clock = Clock()
        svc, _ = build(
            tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b"), pane("w3:p3", "ses_c")],
            clock=clock,
        )
        alice = svc.resolve_sender(env("w1:p1"))
        svc.send(alice, "w2:p2#ses_b", "for bob only")
        assert svc.list_for_pane("w3:p3") == []


class TestLimitClamp:
    def _seed(self, tmp_path, count):
        clock = Clock()
        svc, _ = build(tmp_path, [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")], clock=clock)
        alice = svc.resolve_sender(env("w1:p1"))
        for n in range(count):
            svc.send(alice, "w2:p2#ses_b", f"message {n}")
            clock.advance(1)
        return svc

    def test_default_limit_is_50(self, tmp_path):
        svc = self._seed(tmp_path, 3)
        assert len(svc.list_for_pane("w2:p2")) == 3

    def test_limit_cuts_newest_first(self, tmp_path):
        svc = self._seed(tmp_path, 5)
        rows = svc.list_for_pane("w2:p2", limit=2)
        assert len(rows) == 2
        assert rows[0].body == "message 4"

    def test_zero_and_negative_clamp_to_one(self, tmp_path):
        svc = self._seed(tmp_path, 3)
        assert len(svc.list_for_pane("w2:p2", limit=0)) == 1
        assert len(svc.list_for_pane("w2:p2", limit=-5)) == 1

    def test_over_200_clamps_to_200(self, tmp_path):
        svc = self._seed(tmp_path, 3)
        assert len(svc.list_for_pane("w2:p2", limit=10_000)) == 3


class TestReadOnly:
    def test_read_fields_and_ledger_stay_byte_identical(self, tmp_path):
        clock = Clock()
        svc, _ = build(
            tmp_path,
            [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")],
            clock=clock,
        )
        alice = svc.resolve_sender(env("w1:p1"))
        svc.send(alice, "w2:p2#ses_b", "unread one")
        svc.operator_send("phone", "w2:p2#ses_b", "unread two")

        before = {m.id: m.read for m in svc._store.all()}
        digest_before = ledger_digest(tmp_path)

        rows = svc.list_for_pane("w2:p2")
        assert rows

        after = {m.id: m.read for m in svc._store.all()}
        assert after == before
        assert all(m.read is False for m in rows)
        assert ledger_digest(tmp_path) == digest_before

    def test_listing_after_an_inbox_read_keeps_marks_intact(self, tmp_path):
        clock = Clock()
        svc, _ = build(
            tmp_path,
            [pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")],
            clock=clock,
        )
        alice = svc.resolve_sender(env("w1:p1"))
        svc.send(alice, "w2:p2#ses_b", "already read")
        svc.inbox("w2:p2")  # the agent consumed its inbox

        digest_before = ledger_digest(tmp_path)
        rows = svc.list_for_pane("w2:p2")
        assert [m.read for m in rows] == [True]
        assert ledger_digest(tmp_path) == digest_before


class TestFederatedPaneLog:
    def test_outbox_receipts_join_the_pane_log(self, tmp_path):
        clock = Clock()
        mux = FakeMux([pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")])
        svc = FederatedWalkyService(
            tmp_path, mux=mux, gateway=None, clock=clock, id_factory=ids()
        )
        alice = svc.resolve_sender(env("w1:p1"))
        local = svc.send(alice, "w2:p2#ses_b", "local question")

        # A remote receipt the operator's send left behind (same schema,
        # stored in the crew outbox by _send on a real crew).
        from dataclasses import replace

        remote = replace(
            svc.status(local.id),
            id="beta:bm_9999999999",
            to_pane="beta:w9:p9",
            body="operator note to a remote pane",
            state="uncertain",
            reason="remote outcome unknown; do not resend",
        )
        svc._outbox.upsert(remote)
        svc._outbox.save()

        rows = svc.list_for_pane("w1:p1")
        ids_seen = [m.id for m in rows]
        assert local.id in ids_seen
        assert "beta:bm_9999999999" in ids_seen

    def test_federated_log_is_read_only_too(self, tmp_path):
        clock = Clock()
        mux = FakeMux([pane("w1:p1", "ses_a"), pane("w2:p2", "ses_b", status="working")])
        svc = FederatedWalkyService(
            tmp_path, mux=mux, gateway=None, clock=clock, id_factory=ids()
        )
        alice = svc.resolve_sender(env("w1:p1"))
        svc.send(alice, "w2:p2#ses_b", "held question")

        digest_before = ledger_digest(tmp_path)
        before = {m.id: m.read for m in svc._store.all()}

        svc.list_for_pane("w1:p1")

        assert {m.id: m.read for m in svc._store.all()} == before
        assert ledger_digest(tmp_path) == digest_before
