"""She asks Suraksha to tell someone something — in any words — and it actually reaches them.

"Rahul ko WhatsApp kar do ki shaam ko phone kare", "tell Priya I'll call her tonight", "बेटे को बोलो
एयरपोर्ट पहुँचकर फ़ोन करे": the companion agent turns each into one send_message_to_family call, the
message lands in their app and on their WhatsApp, and what she hears says which route it took.
"""

import pytest

from agents import companion, orchestrator
from agents.schemas import CompanionReply
from policy import consent
from policy.hook import ConsentGuard


@pytest.fixture
def phones(seeded, repo):
    repo.update_member("amma", "rahul", phone="+919845012345", name_hi="राहुल")
    repo.update_member("amma", "sunita", phone="+919845012346")
    return repo


@pytest.mark.asyncio
async def test_the_message_reaches_his_app_and_his_whatsapp(phones, pushes, twilio, tool_ctx):
    ctx = tool_ctx(tool_use_id="tu-relay")
    said = await companion.send_message_to_family("rahul", "Please call me when you land.", ctx)
    assert "by whatsapp" in said
    resource, form = twilio[0]
    assert resource == "Messages" and form["To"] == "whatsapp:+919845012345"
    assert form["Body"] == "Amma (via Suraksha): Please call me when you land."
    waiting = phones.claim_pending_messages("amma", "rahul")
    assert waiting[0]["body"] == "Please call me when you land."
    sent = ctx.invocation_state["effects"].messages_sent[0]
    assert sent["via"] == "whatsapp" and sent["member_name_hi"] == "राहुल"


@pytest.mark.asyncio
async def test_without_twilio_it_is_still_delivered_and_recorded(phones, pushes, tool_ctx):
    """Dry run: the app message is real, the WhatsApp is recorded as simulated, never claimed as sent."""
    ctx = tool_ctx()
    await companion.send_message_to_family("rahul", "Call me tonight.", ctx)
    sent = ctx.invocation_state["effects"].messages_sent[0]
    assert sent["outreach_status"] == "simulated"
    assert phones.list_outreach("amma", "2000-01-01T00:00:00Z")[0]["mode"] == "dry_run"


@pytest.mark.asyncio
async def test_she_can_message_her_neighbour_about_everyday_things(phones, pushes, twilio, tool_ctx):
    said = await companion.send_message_to_family("sunita", "Come for chai at 5?", tool_ctx())
    assert "Sunita" in said


@pytest.mark.asyncio
async def test_someone_outside_her_roster_is_refused(phones, tool_ctx):
    ctx = tool_ctx()
    assert (await companion.send_message_to_family("ramesh", "hello", ctx)).startswith("Could not")
    assert ctx.invocation_state["effects"].messages_sent == []


def test_her_privacy_rule_still_applies_to_her_own_messages(phones):
    """The guard asks Cedar about the recipient: a neighbour never gets her health, even from her."""
    guard = ConsentGuard("amma", requested_by="Suraksha::companion")
    from types import SimpleNamespace

    event = SimpleNamespace(
        tool_use={
            "name": "send_message_to_family",
            "toolUseId": "t1",
            "input": {"member_id": "sunita", "topic": "health", "message": "BP"},
        },
        invocation_state={"principal": ("Parent", "amma"), "parent_id": "amma"},
        cancel_tool=False,
    )
    guard.before_tool(event)
    assert event.cancel_tool  # Neighbour + health: no rule allows it


def test_what_she_hears_names_the_route(phones):
    effects = companion.RunEffects(messages_sent=[{"member_name": "Rahul", "member_name_hi": "राहुल", "via": "whatsapp"}])
    reply = CompanionReply(say="और कुछ?", language="hi-IN")
    say = orchestrator._compose_say(reply, effects, {"name": "Amma"})
    assert say == "ठीक है, मैंने राहुल को WhatsApp पर संदेश भेज दिया है। और कुछ?"
    effects.messages_sent[0]["via"] = "app"
    assert "Suraksha पर" in orchestrator._compose_say(reply, effects, {"name": "Amma"})


@pytest.mark.asyncio
async def test_a_relay_is_a_normal_turn_through_the_companion(phones, pushes, monkeypatch):
    """No keyword script: whatever she says goes to the companion, which decides to call the tool."""

    async def fake_respond(parent_id, text, **kwargs):
        effects = companion.RunEffects(
            messages_sent=[
                {"member_id": "rahul", "member_name": "Rahul", "member_name_hi": "राहुल", "msg_id": "m1", "via": "whatsapp"}
            ]
        )
        return CompanionReply(say="", language="hi-IN"), effects, type("G", (), {"denied_tools": []})()

    async def no_judge(*args, **kwargs):
        return None

    monkeypatch.setattr(orchestrator.companion, "respond", fake_respond)
    monkeypatch.setattr(orchestrator, "_judge_or_none", no_judge)
    result = await orchestrator.on_parent_turn("amma", "राहुल को बोल दो शाम को फ़ोन करे", source="text")
    assert result["say"] == "ठीक है, मैंने राहुल को WhatsApp पर संदेश भेज दिया है।"
    assert result["messages_sent"][0]["member_id"] == "rahul"
    assert result["pending_rule"] is None and consent.pending_rule("amma") is None
