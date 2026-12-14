"""BrainTools.send_keys_to_pane: answering a blocked agent's dialog.

``herdr agent prompt`` refuses an agent waiting at an approval or question
dialog, so that dialog is answered with logical keys. This is the second
narrow write path: no LLM, no gate, and a closed key allowlist.
"""

from __future__ import annotations

from herdr_brain.herdr import AgentInfo, HerdrError
from herdr_brain.tools import BrainTools


def _blocked_agent() -> AgentInfo:
    return AgentInfo(
        pane_id="w1:p2",
        agent="opencode",
        status="blocked",
        session_kind="id",
        session_value="ses_blocked",
        cwd="/repo",
        title="Blocked",
        focused=True,
    )


def test_sends_the_keys_to_the_exact_pane(settings, make_stub):
    stub = make_stub(agents=[_blocked_agent()])
    tools = BrainTools(settings, herdr=stub)

    result = tools.send_keys_to_pane("w1:p2", ["right", "enter"])

    assert result["outcome"] == "sent"
    assert result["pane_id"] == "w1:p2"
    assert stub.key_calls == [{"pane_id": "w1:p2", "keys": ["right", "enter"]}]
    # A key press is not a prompt: the text path must stay untouched.
    assert stub.prompt_calls == []


def test_unknown_pane_is_never_redirected_to_the_focused_one(settings, make_stub):
    stub = make_stub()  # only the focused w1:p9 exists
    tools = BrainTools(settings, herdr=stub)

    result = tools.send_keys_to_pane("w9:p9", ["enter"])

    assert result["outcome"] == "unknown_pane"
    assert stub.key_calls == []


def test_cli_failure_is_reported_not_raised(settings, make_stub):
    stub = make_stub(
        agents=[_blocked_agent()], keys={"ok": False, "error": "agent_not_found"}
    )
    tools = BrainTools(settings, herdr=stub)

    result = tools.send_keys_to_pane("w1:p2", ["enter"])

    assert result["outcome"] == "error"
    assert "agent_not_found" in result["detail"]


def test_list_failure_is_reported_not_raised(settings, make_stub):
    class Failing(type(make_stub())):
        def list_agents(self):
            raise HerdrError("no herdr")

    result = BrainTools(settings, herdr=Failing()).send_keys_to_pane("w1:p2", ["enter"])

    assert result["outcome"] == "error"


def test_a_refused_key_list_is_reported_not_raised(settings, make_stub):
    class Refusing(type(make_stub())):
        def send_keys(self, pane_id, keys):
            raise HerdrError("unsupported key(s): ctrl+c")

    stub = Refusing(agents=[_blocked_agent()])

    result = BrainTools(settings, herdr=stub).send_keys_to_pane("w1:p2", ["ctrl+c"])

    assert result["outcome"] == "error"
    assert "unsupported key" in result["detail"]


def test_preset_flag_rides_the_preset_door_never_the_dialog_door(settings, make_stub):
    """PN-20 (seam #2, lead-adjudicated): ``preset=True`` routes to
    ``send_preset_keys`` exactly like ``recipe=True`` routes to
    ``send_recipe_keys`` — the dialog surface sees NOTHING, so the
    probed harness grammar can never leak into the dialog door."""
    class PresetCapable(type(make_stub())):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.preset_calls = []
            self.preset_result = {"ok": True, "error": ""}

        def send_preset_keys(self, pane_id, keys):
            self.preset_calls.append({"pane_id": pane_id, "keys": list(keys)})
            return self.preset_result

    stub = PresetCapable(agents=[_blocked_agent()])

    result = BrainTools(settings, herdr=stub).send_keys_to_pane(
        "w1:p2", ["shift+tab"], preset=True
    )

    assert result["outcome"] == "sent"
    assert stub.preset_calls == [{"pane_id": "w1:p2", "keys": ["shift+tab"]}]
    assert stub.key_calls == [], "the dialog door must see nothing"


def test_without_the_preset_flag_the_dialog_door_serves_as_always(settings, make_stub):
    """A plain send_keys_to_pane call (dialog answering) keeps routing
    through send_keys — the preset flag is opt-in, never inferred."""
    stub = make_stub(agents=[_blocked_agent()])

    result = BrainTools(settings, herdr=stub).send_keys_to_pane("w1:p2", ["enter"])

    assert result["outcome"] == "sent"
    assert stub.key_calls == [{"pane_id": "w1:p2", "keys": ["enter"]}]
