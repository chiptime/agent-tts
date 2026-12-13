"""Notification coordinator: one slot per herd, retracted when handled.

Decision logic only — an injectable clock and an injectable sink; the
service wires the sink to encrypted fan-out. The cycle a notification
lives through (doc 08):

- **Coalesce**: transitions arriving inside a short window become ONE
  summary per kind (``blocked``, ``done`` and ``error`` never share a title), the
  agent named when alone, counted when several.
- **Cancel**: a pane handled inside the window never reaches the phone.
- **Retract**: once delivered, a handled pane retracts — the slot
  closes (``kind: cleared``) or is replaced by a summary of whoever
  still needs the operator.

Copy is Spanish and lives here, next to the decisions that use it.
"""

from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

#: Collapse key for the herd slot (10 chars: base64url-safe, and a
#: length Apple's base64 decoding accepts — see sender.topic_sendable).
HERD_TAG = "brain-herd"
#: Collapse key for transport tests.
TEST_TAG = "brain-test"

#: Payload contract version.
PAYLOAD_VERSION = 1

#: Statuses the coordinator reacts to (the watcher's announcement set).
HANDLED_STATUSES = ("blocked", "done", "error")


@dataclass
class _Transition:
    pane_id: str
    label: str
    status: str
    text: Optional[str] = None
    question: Optional[str] = None
    gate_id: Optional[str] = None


def _gate_actions(gate_id: str) -> List[dict]:
    """Buttons a live gate adds; the gate id rides inside each action."""
    return [
        {"action": "approve", "title": "Aprobar", "gate": gate_id},
        {"action": "reject", "title": "Rechazar", "gate": gate_id},
    ]


def _summary_payload(transition: _Transition) -> dict:
    """The single-agent notification: named, with the blocking question."""
    payload: dict = {
        "v": PAYLOAD_VERSION,
        "kind": transition.status,
        "pane_id": transition.pane_id,
        "title": None,  # filled by copy below
        "body": None,
        "tag": HERD_TAG,
    }
    if transition.status == "blocked":
        payload["title"] = f"{transition.label} está bloqueado"
        payload["body"] = transition.question or transition.text or "Necesita tu decisión."
        if transition.question:
            payload["question"] = transition.question
        if transition.gate_id:
            payload["actions"] = _gate_actions(transition.gate_id)
    elif transition.status == "error":
        # The watcher passes the error message in the question slot.
        payload["title"] = f"{transition.label} se detuvo por un error"
        payload["body"] = transition.question or transition.text or "Se detuvo por un error."
    else:
        payload["title"] = f"{transition.label} terminó"
        payload["body"] = transition.text or "Tarea terminada."
    return payload


def _plural_payload(status: str, transitions: List[_Transition]) -> dict:
    """The multi-agent summary: counted title, agents listed in the body."""
    labels = [t.label for t in transitions]
    count = len(transitions)
    if status == "blocked":
        title = f"{count} agentes bloqueados"
        body = "Te necesitan: " + ", ".join(labels)
    elif status == "error":
        title = f"{count} agentes se detuvieron por un error"
        body = "Con error: " + ", ".join(labels)
    else:
        title = f"{count} agentes terminaron"
        body = "Terminaron: " + ", ".join(labels)
    return {
        "v": PAYLOAD_VERSION,
        "kind": status,
        "pane_id": None,
        "title": title,
        "body": body,
        "tag": HERD_TAG,
    }


def _cleared_payload(transition: _Transition) -> dict:
    return {
        "v": PAYLOAD_VERSION,
        "kind": "cleared",
        "pane_id": transition.pane_id,
        "title": "Resuelto",
        "body": f"{transition.label} ya no necesita tu atención.",
        "tag": HERD_TAG,
    }


Sink = Callable[[dict, str], None]


def cache_tag(pane_id: str) -> str:
    """One collapse key per pane: parallel cold panes must not
    overwrite each other in the phone's drawer. ``bc-`` + 5 chars of
    base64url digest = 8 chars, a length ``topic_sendable`` accepts."""
    digest = hashlib.sha256(str(pane_id).encode("utf-8")).digest()
    return "bc-" + base64.urlsafe_b64encode(digest).decode("ascii")[:5]


def cache_warn_payload(label: str, idle_s: float, expires_in_s: float) -> dict:
    """The cache warning's payload, wording pinned by tests: an honest
    countdown inside the margin; COLD wording instead of the absurd
    "caduca en menos de 0 s" when the cliff is already behind."""
    minutes = int(idle_s // 60)
    if expires_in_s > 0:
        body = (
            f"{label} lleva {minutes} min sin actividad; su contexto "
            f"caduca en menos de {int(expires_in_s)} s."
        )
    else:
        body = f"{label} lleva {minutes} min sin actividad; su contexto ya está frío."
    return {
        "v": 1,
        "kind": "cache-warn",
        "pane_id": None,
        "title": "Contexto caliente a punto de caducar",
        "body": body,
        "tag": None,  # the caller stamps its per-pane tag
    }


#: Tracked-send notifications (parity-f7g S7): one collapse key per
#: pane, so a newer send's outcome replaces the older one in the phone's
#: drawer. Same one-key-per-slot rule as :func:`cache_tag` — the herd
#: slot (:data:`HERD_TAG`) stays reserved for watcher transitions.
def send_tag(pane_id: str) -> str:
    digest = hashlib.sha256(f"send:{pane_id}".encode("utf-8")).digest()
    return "bs-" + base64.urlsafe_b64encode(digest).decode("ascii")[:5]


def send_track_payload(pane_id: str, label: str, state: str, error: Optional[dict] = None) -> Optional[dict]:
    """The tracked-send notification's payload, or None for states that
    never push (done/blocked ride the watcher's announcements; unknown
    words are not invented here). Copy follows the existing push style."""
    if state == "error":
        message = (error or {}).get("message") or (error or {}).get("name") or ""
        title = f"El envío a {label} falló"
        body = str(message).strip() or "El agente se detuvo con un error."
    elif state == "no_start":
        title = f"El envío a {label} no arrancó"
        body = "El agente no empezó a trabajar en 15 s; revisa el pane."
    elif state == "stalled":
        title = f"El envío a {label} parece colgado"
        body = "Lleva 3 min trabajando sin actividad nueva."
    else:
        return None
    return {
        "v": PAYLOAD_VERSION,
        "kind": f"send-{state}",
        "pane_id": pane_id,
        "title": title,
        "body": body,
        "tag": None,  # stamped by send_track
    }


# -- approval gates (PN-10) ----------------------------------------------------

#: Payload kind of an open gate's push. A NEW kind on purpose: the
#: watcher's herd slot and the gate pushes are different facts. The
#: Service Worker renders unknown kinds verbatim and reads the actions
#: kind-agnostically, so its tap contract is unchanged.
GATE_KIND = "gate"


def gate_tag(gate_id: str) -> str:
    """One collapse key per gate: a re-send for the same gate replaces,
    it never stacks, and its retraction lands on the same slot.
    ``bg-`` + 5 chars of base64url digest = 8 chars, a length
    ``topic_sendable`` accepts (the same rules as :func:`cache_tag`)."""
    digest = hashlib.sha256(f"gate:{gate_id}".encode("utf-8")).digest()
    return "bg-" + base64.urlsafe_b64encode(digest).decode("ascii")[:5]


def gate_proposed_payload(
    gate_id: str,
    tool: str,
    summary: str,
    pane_id: Optional[str] = None,
    agent: Optional[str] = None,
) -> dict:
    """One open gate's payload: display facts ONLY.

    The gate id, the tool, the masked-and-bounded summary and the pane
    id when one exists — never a device bearer, approval token, speech
    token or request id (the Service Worker holds no credentials; its
    tap only opens ``/?gate=<id>``). ``summary`` must arrive already
    masked and bounded from the facade; the sender masks again on the
    wire as defence in depth."""
    body = f"{agent or 'el agente'} · {tool}"
    if summary:
        body += f": {summary}"
    return {
        "v": PAYLOAD_VERSION,
        "kind": GATE_KIND,
        "gate_id": gate_id,
        "tool": tool,
        "pane_id": pane_id,
        "title": "Aprobación pendiente",
        "body": body,
        "tag": gate_tag(gate_id),
        "actions": _gate_actions(gate_id),
    }


def gate_closed_payload(gate_id: str) -> dict:
    """Retract one gate's push: same per-gate slot, ``cleared`` kind —
    the way attention notifications are retracted today. The gate id is
    a display fact (the tap deep link), never a credential."""
    return {
        "v": PAYLOAD_VERSION,
        "kind": "cleared",
        "gate_id": gate_id,
        "pane_id": None,
        "title": "Aprobación resuelta",
        "body": "La aprobación pendiente ya fue resuelta.",
        "tag": gate_tag(gate_id),
    }


class NotificationCoordinator:
    """Owns the pending→outstanding lifecycle; emits (payload, topic)."""

    def __init__(
        self,
        window_s: float = 2.0,
        clock: Callable[[], float] = time.time,
        sink: Sink = lambda payload, topic: None,
    ):
        self._window_s = window_s
        self._clock = clock
        self._sink = sink
        self._pending: Dict[str, _Transition] = {}
        self._window_start: Optional[float] = None
        self._outstanding: Dict[str, Dict[str, _Transition]] = {
            status: {} for status in HANDLED_STATUSES
        }

    # -- intake -------------------------------------------------------------

    def transition(
        self,
        pane_id: str,
        label: str,
        status: str,
        text: Optional[str] = None,
        question: Optional[str] = None,
        gate_id: Optional[str] = None,
        now: Optional[float] = None,
    ) -> None:
        """Queues a watcher transition; the first one opens the window."""
        if status not in HANDLED_STATUSES:
            return
        current = self._clock() if now is None else now
        self._pending[pane_id] = _Transition(
            pane_id=pane_id,
            label=label,
            status=status,
            text=text,
            question=question,
            gate_id=gate_id,
        )
        if self._window_start is None:
            self._window_start = current

    def handled(
        self, pane_id: str, label: Optional[str] = None, now: Optional[float] = None
    ) -> None:
        """A pane stopped needing the operator — cancel or retract."""
        pending = self._pending.pop(pane_id, None)
        if pending is not None:
            if not self._pending:
                self._window_start = None
            return  # cancelled inside the window: the phone never knew
        for status, panes in self._outstanding.items():
            transition = panes.pop(pane_id, None)
            if transition is None:
                continue
            if panes:
                # Others still need attention: replace, don't close.
                self._sink(
                    _plural_payload(status, list(panes.values())),
                    HERD_TAG,
                )
            else:
                self._sink(_cleared_payload(transition), HERD_TAG)
            return

    # -- flushing -----------------------------------------------------------

    def send_track(self, pane_id: str, label: str, state: str, error: Optional[dict] = None) -> None:
        """One tracked-send fact (parity-f7g S7), dispatched IMMEDIATELY.

        Deliberately outside the coalescing window: that window exists
        to fold a flurry of HERD transitions into summaries, while a
        tracked send is one per-pane fact per send. Tag rules stay the
        coordinator's own: one collapse key per logical slot, here the
        pane's latest tracked send (:func:`send_tag`).
        """
        payload = send_track_payload(pane_id, label, state, error=error)
        if payload is None:
            return
        payload["tag"] = send_tag(pane_id)
        self._sink(payload, payload["tag"])

    def tick(self, now: Optional[float] = None) -> List[dict]:
        """Sends every window that has elapsed; returns what went out."""
        if not self._pending:
            return []
        current = self._clock() if now is None else now
        if self._window_start is None or current - self._window_start < self._window_s:
            return []
        sent: List[dict] = []
        by_status: Dict[str, List[_Transition]] = {}
        for transition in self._pending.values():
            by_status.setdefault(transition.status, []).append(transition)
        for status, transitions in by_status.items():
            if len(transitions) == 1:
                payload = _summary_payload(transitions[0])
            else:
                payload = _plural_payload(status, transitions)
            self._outstanding[status].update(
                {t.pane_id: t for t in transitions}
            )
            self._sink(payload, HERD_TAG)
            sent.append(payload)
        self._pending.clear()
        self._window_start = None
        return sent
