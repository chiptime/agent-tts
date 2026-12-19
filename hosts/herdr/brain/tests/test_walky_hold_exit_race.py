"""P132-02 correction: hold exits must exclude an in-progress delivery.

``operator_cancel`` and ``drop`` read-check-write a message's state. If
``tick`` is mid-delivery for the same message (it already decided to type
it), a hold exit that completes in that window reports success while the
header is still typed afterwards. Every state-changing path therefore has
to take the same operation lock ``tick`` holds, in every configuration:
plain solo service, federated service without a gateway, and federated
service with a gateway but no crew.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from herdr_brain.walky import WalkyRefusal, WalkyService
from herdr_brain.walky.federation import FederatedWalkyService
from tests.test_walky_inbox import Clock, FakeMux, ids, pane

DEVICE = "phone-altan"
HELD_PANE = "w2:p2"
HELD_ADDRESS = "w2:p2#ses_b"


class BlockingMux(FakeMux):
    """A mux whose screen read parks the delivery mid-tick until released."""

    def __init__(self, panes) -> None:
        super().__init__(panes)
        self.block = False
        self.entered = threading.Event()
        self.release = threading.Event()

    def read_screen(self, pane_id, n_lines=None, source="visible", as_ansi=False):
        if self.block:
            self.entered.set()
            assert self.release.wait(timeout=10), "test never released the delivery"
        return ""


class NoCrewGateway:
    """A gateway whose roster says: no crew (solo behind the federated class)."""

    def roster(self):
        return SimpleNamespace(has_crew=False)


def _plain(tmp_path, mux, clock):
    return WalkyService(state_dir=tmp_path, mux=mux, clock=clock, id_factory=ids())


def _federated_no_gateway(tmp_path, mux, clock):
    return FederatedWalkyService(
        tmp_path, mux=mux, gateway=None, clock=clock, id_factory=ids()
    )


def _federated_no_crew(tmp_path, mux, clock):
    return FederatedWalkyService(
        tmp_path, mux=mux, gateway=NoCrewGateway(), clock=clock, id_factory=ids()
    )


FACTORIES = [
    pytest.param(_plain, id="solo-plain"),
    pytest.param(_federated_no_gateway, id="federated-gateway-none"),
    pytest.param(_federated_no_crew, id="federated-no-crew"),
]

EXITS = [
    pytest.param(
        lambda svc, mid: svc.drop(HELD_PANE, mid, device=DEVICE),
        "msg.drop",
        "waiting_in_inbox",
        id="drop",
    ),
    pytest.param(
        lambda svc, mid: svc.operator_cancel(DEVICE, mid),
        "msg.cancel",
        "canceled",
        id="operator-cancel",
    ),
]


def read_audit(tmp_path) -> list:
    path = tmp_path / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _race_exit_against_delivery(factory, tmp_path, exit_call):
    """Park a tick right before typing, fire the hold exit from another
    thread, then release. Returns what each side observed."""
    clock = Clock()
    mux = BlockingMux([pane(HELD_PANE, "ses_b", status="working")])
    svc = factory(tmp_path, mux, clock)
    msg = svc.operator_send(DEVICE, HELD_ADDRESS, "held note from the operator")
    assert svc.status(msg.id).state == "held"

    mux.panes[0] = pane(HELD_PANE, "ses_b", status="idle")
    clock.advance(10)
    mux.block = True

    outcome = {}

    def run_tick():
        svc.tick()

    def run_exit():
        try:
            outcome["result"] = exit_call(svc, msg.id)
        except WalkyRefusal as exc:
            outcome["refusal"] = str(exc)

    tick_thread = threading.Thread(target=run_tick, daemon=True)
    tick_thread.start()
    assert mux.entered.wait(timeout=10), "tick never reached the screen read"

    exit_thread = threading.Thread(target=run_exit, daemon=True)
    exit_thread.start()
    exit_thread.join(timeout=0.5)
    finished_during_delivery = not exit_thread.is_alive()

    mux.release.set()
    tick_thread.join(timeout=10)
    exit_thread.join(timeout=10)
    assert not tick_thread.is_alive() and not exit_thread.is_alive()
    return svc, mux, msg, outcome, finished_during_delivery


@pytest.mark.parametrize("factory", FACTORIES)
@pytest.mark.parametrize("exit_call,audit_action,exit_state", EXITS)
def test_hold_exit_cannot_complete_while_delivery_is_in_progress(
    tmp_path, factory, exit_call, audit_action, exit_state
):
    svc, mux, msg, outcome, finished_during_delivery = _race_exit_against_delivery(
        factory, tmp_path, exit_call
    )

    # The exit waited for the delivery instead of interleaving with it.
    assert not finished_during_delivery

    # Because delivery won, the exit is refused honestly and nothing is
    # reported as taken back while the header sits in the pane.
    assert len(mux.typed) == 1
    assert svc.status(msg.id).state == "typed"
    assert "already typed" in outcome.get("refusal", "").lower()
    assert "result" not in outcome
    assert [e for e in read_audit(tmp_path) if e["action"] == audit_action] == []


@pytest.mark.parametrize("factory", FACTORIES)
@pytest.mark.parametrize("exit_call,audit_action,exit_state", EXITS)
def test_hold_exit_before_delivery_still_wins_and_never_types(
    tmp_path, factory, exit_call, audit_action, exit_state
):
    """Triangulation: the lock does not change the exit-first outcome."""
    clock = Clock()
    mux = BlockingMux([pane(HELD_PANE, "ses_b", status="working")])
    svc = factory(tmp_path, mux, clock)
    msg = svc.operator_send(DEVICE, HELD_ADDRESS, "held note from the operator")

    result = exit_call(svc, msg.id)
    assert result

    mux.panes[0] = pane(HELD_PANE, "ses_b", status="idle")
    clock.advance(10)
    svc.tick()
    assert svc.status(msg.id).state == exit_state
    assert mux.typed == []
    assert len([e for e in read_audit(tmp_path) if e["action"] == audit_action]) == 1
