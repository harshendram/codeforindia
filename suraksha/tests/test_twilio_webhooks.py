"""Answers that come back from phones: a WhatsApp YES, a press of 1, a note, a delivery receipt.

Every webhook is signed by Twilio and checked; an unsigned request changes nothing.
"""

import importlib
import json
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from escalation import service, steps, tokens
from notify import outreach

RAHUL_PHONE = "+919845012345"
TOKEN = "test-token"


@pytest.fixture
def client(monkeypatch, seeded, repo, pushes, sfn, twilio):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)
    repo.update_member("amma", "rahul", phone=RAHUL_PHONE)
    return TestClient(app_module.app)


def signed_post(client, path: str, params: dict[str, str], *, query: str = ""):
    url = f"http://testserver{path}{'?' + query if query else ''}"
    signature = outreach.expected_signature(url, params, TOKEN)
    return client.post(
        f"{path}{'?' + query if query else ''}",
        content=urlencode(params),
        headers={"content-type": "application/x-www-form-urlencoded", "x-twilio-signature": signature},
    )


async def asking_rahul(repo) -> tuple[str, dict]:
    alert = {"id": "al1", "created_at": "2026-09-18T03:30:00Z", "kind": "no_wake", "status": "investigating"}
    repo.put_alert("amma", alert)
    esc = await service.start("amma", alert, "high")
    state = await steps.init({"parent_id": "amma", "esc_id": esc["id"]})
    await steps.ask_contact({**state, "token": "tok-rahul"})
    return esc["id"], state


@pytest.mark.asyncio
async def test_a_high_severity_ask_messages_and_rings(client, repo, twilio, monkeypatch):
    monkeypatch.setattr(outreach, "PUBLIC_API_URL", "https://api.example.org")
    await asking_rahul(repo)
    resources = [resource for resource, _ in twilio]
    assert resources == ["Calls", "Messages"]
    call, message = twilio[0][1], twilio[1][1]
    assert call["To"] == RAHUL_PHONE and "/suraksha/twilio/voice/ack?t=" in call["Twiml"]
    assert "Reply YES" in message["Body"] and "/family/respond/" in message["Body"]


@pytest.mark.asyncio
async def test_a_whatsapp_yes_accepts_the_ask(client, repo, sfn):
    await asking_rahul(repo)
    res = signed_post(client, "/suraksha/twilio/inbound", {"From": f"whatsapp:{RAHUL_PHONE}", "Body": "Yes, coming"})
    assert res.status_code == 200 and "on your way" in res.text
    assert sfn.success == [("tok-rahul", json.dumps({"decision": "accept"}))]


@pytest.mark.asyncio
async def test_pressing_one_on_the_call_accepts_the_ask(client, repo, sfn):
    esc_id, _ = await asking_rahul(repo)
    esc = repo.get_escalation("amma", esc_id)
    token = tokens.sign("amma", esc_id, "rahul", int(esc["token_version"]))
    res = signed_post(client, "/suraksha/twilio/voice/ack", {"Digits": "1", "CallSid": "CA1"}, query=urlencode({"t": token}))
    assert res.status_code == 200 and "<Say" in res.text
    assert sfn.success == [("tok-rahul", json.dumps({"decision": "accept"}))]


@pytest.mark.asyncio
async def test_any_other_key_does_not_accept(client, repo, sfn):
    esc_id, _ = await asking_rahul(repo)
    token = tokens.sign("amma", esc_id, "rahul", 1)
    signed_post(client, "/suraksha/twilio/voice/ack", {"Digits": "2"}, query=urlencode({"t": token}))
    assert sfn.success == []


def test_anything_else_they_write_reaches_her_as_a_note(client):
    res = signed_post(client, "/suraksha/twilio/inbound", {"From": RAHUL_PHONE, "Body": "Call you at 7, Amma"})
    assert "Passed on" in res.text
    notes = client.get("/suraksha/proactive/pending", headers={"x-dev-member": "parent"}).json()["messages"]
    assert notes[0]["kind"] == "family_note" and notes[0]["body"] == "Call you at 7, Amma"
    assert notes[0]["data"]["from_name"] == "Rahul"


def test_strangers_get_no_reply(client, repo):
    res = signed_post(client, "/suraksha/twilio/inbound", {"From": "+919999999999", "Body": "hello"})
    assert res.status_code == 200 and res.text == "<Response/>"


def test_an_unsigned_request_is_refused(client):
    res = client.post(
        "/suraksha/twilio/inbound",
        content=urlencode({"From": RAHUL_PHONE, "Body": "YES"}),
        headers={"content-type": "application/x-www-form-urlencoded", "x-twilio-signature": "forged"},
    )
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_delivery_receipts_are_recorded(client, repo):
    results = await outreach.send_message("amma", to=RAHUL_PHONE, body="hi", member_id="rahul", purpose="test", related_id="r1")
    sid = results[0].provider_id
    res = signed_post(client, "/suraksha/twilio/status", {"MessageSid": sid, "MessageStatus": "delivered"}, query="p=amma")
    assert res.status_code == 204
    rows = repo.list_outreach("amma", "2000-01-01T00:00:00Z")
    assert rows[-1]["delivery_status"] == "delivered"
