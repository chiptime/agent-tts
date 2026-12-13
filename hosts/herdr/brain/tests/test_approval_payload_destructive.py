"""PN-06 S4: ``approval_payload`` gains the optional ``destructive_reason``.

Additive only: the field appears EXACTLY when the gate's action text is
destructive under the SAME server-side classifier the guard already uses
(``approval_lexicon.destructive_text_reason`` — no second classifier),
and a non-destructive gate's payload is byte-identical to before (the
key is absent, not null). Existing consumers keep working unchanged.
"""

from __future__ import annotations

from herdr_brain.approval import ApprovalGateStore
from herdr_brain.approval_lexicon import destructive_text_reason
from herdr_brain.server import approval_payload


def test_destructive_send_gate_carries_the_reason():
    store = ApprovalGateStore()
    gate = store.propose(
        "s1", text="sudo rm -rf /var/log", pane_id="w1:p1", agent="opencode",
    )
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert payload["destructive_reason"] == destructive_text_reason("sudo rm -rf /var/log")
    assert payload["destructive_reason"] == "rm -r (borrado recursivo)"


def test_non_destructive_send_payload_is_unchanged():
    store = ApprovalGateStore()
    gate = store.propose(
        "s1", text="corre los tests", timeout_ms=300000,
        pane_id="w1:p9", agent="opencode",
    )
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert payload == {
        "gate_id": gate.gate_id,
        "tool": "send_to_session",
        "pane_id": "w1:p9",
        "agent": "opencode",
        "text": "corre los tests",
        "timeout_ms": 300000,
        "expires_in_s": 60,
    }
    assert "destructive_reason" not in payload


def test_create_gate_classifies_the_task_text():
    store = ApprovalGateStore()
    gate = store.propose(
        "s1", text="", tool="create_session",
        agent_kind="opencode", title="Limpieza", task="git push --force origin main",
        cwd="/repo",
    )
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert payload["destructive_reason"] == "git push --force (reescribe el historial)"


def test_create_gate_without_destructive_task_is_unchanged():
    store = ApprovalGateStore()
    gate = store.propose(
        "s1", text="", tool="create_session",
        agent_kind="opencode", title="Refactor", task="corre lint",
        cwd="/repo",
    )
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert "destructive_reason" not in payload


def test_stop_gate_marker_never_classifies_destructive():
    store = ApprovalGateStore()
    gate = store.propose("s1", text="", pane_id="w1:p2", agent="claude", tool="stop_agent")
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert payload["text"] == "⏹ detener el turno en curso"
    assert "destructive_reason" not in payload


def test_switch_gate_marker_never_classifies_destructive():
    store = ApprovalGateStore()
    gate = store.propose(
        "s1", text="", pane_id="w1:p2", agent="claude",
        tool="switch_model", task="opus",
    )
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert "destructive_reason" not in payload


def test_resume_gate_classifies_the_task_text():
    store = ApprovalGateStore()
    gate = store.propose(
        "s1", text="", agent="claude", tool="resume_session",
        agent_kind="claude", title="", task="mkfs.ext4 /dev/sda1",
    )
    payload = approval_payload(gate, 60, now=gate.created_at)
    assert payload["destructive_reason"] == "mkfs (formatea un sistema de ficheros)"
