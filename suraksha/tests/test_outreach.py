"""WhatsApp, SMS and calls through Twilio — live against a fake Twilio, and as a recorded dry run."""

import pytest

from notify import outreach
from proactive import channel


def test_phone_numbers_are_normalised_or_refused():
    assert outreach.normalize_e164("+91 98450 12345") == "+919845012345"
    assert outreach.normalize_e164("whatsapp:+919845012345") == "+919845012345"
    assert outreach.normalize_e164("919845012345") == "+919845012345"
    assert outreach.normalize_e164("12") == ""
    assert outreach.normalize_e164(None) == ""


@pytest.mark.asyncio
async def test_without_credentials_it_is_a_recorded_dry_run(seeded, repo):
    """No Twilio account: the request is built and recorded, nothing leaves, and it says so."""
    assert outreach.mode() == "dry_run"
    results = await outreach.send_message(
        "amma", to="+919845012345", body="hello", member_id="rahul", purpose="test", related_id="r1"
    )
    assert [r.status for r in results] == ["simulated"]
    assert results[0].provider_id.startswith("SIM-SM")
    rows = repo.list_outreach("amma", "2000-01-01T00:00:00Z")
    assert rows[0]["mode"] == "dry_run" and rows[0]["status"] == "simulated"
    assert rows[0]["to_masked"] != "+919845012345"  # the full number is never stored with the log


@pytest.mark.asyncio
async def test_live_whatsapp_goes_first(seeded, twilio):
    results = await outreach.send_message(
        "amma", to="+919845012345", body="Amma: please call me", member_id="rahul", purpose="test", related_id="r1"
    )
    assert [r.channel for r in results] == ["whatsapp"] and results[0].status == "queued"
    resource, form = twilio[0]
    assert resource == "Messages"
    assert form["To"] == "whatsapp:+919845012345" and form["From"] == "whatsapp:+14155238886"
    assert form["Body"] == "Amma: please call me"


@pytest.mark.asyncio
async def test_sms_is_tried_when_whatsapp_fails(seeded, twilio, monkeypatch):
    calls = []

    async def whatsapp_down(resource, form):
        calls.append(form)
        if form["To"].startswith("whatsapp:"):
            raise outreach.TwilioError("Twilio 400 63016: outside the 24h window")
        return {"sid": "SM" + "1" * 32, "status": "queued"}

    monkeypatch.setattr(outreach, "_twilio_post", whatsapp_down)
    results = await outreach.send_message(
        "amma", to="+919845012345", body="hi", member_id="rahul", purpose="test", related_id="r1"
    )
    assert [(r.channel, r.status) for r in results] == [("whatsapp", "failed"), ("sms", "queued")]
    assert outreach.summarize(results).channel == "sms"


@pytest.mark.asyncio
async def test_a_call_speaks_and_asks_for_one(seeded, twilio, monkeypatch):
    monkeypatch.setattr(outreach, "PUBLIC_API_URL", "https://api.example.org")
    result = await outreach.place_call(
        "amma",
        to="+919845012345",
        say="अम्मा को मदद चाहिए & जल्दी",
        language="hi-IN",
        member_id="rahul",
        purpose="escalation_ask",
        related_id="esc#1",
        ack_token="a.b",
    )
    assert result.channel == "voice" and result.delivered
    resource, form = twilio[0]
    assert resource == "Calls"
    twiml = form["Twiml"]
    assert '<Gather numDigits="1"' in twiml and 'language="hi-IN"' in twiml
    assert "&amp; जल्दी" in twiml  # her words cannot break the XML
    assert "1 दबाइए" in twiml
    assert "https://api.example.org/suraksha/twilio/voice/ack?t=a.b" in twiml


@pytest.mark.asyncio
async def test_a_member_without_a_number_is_skipped_not_hidden(seeded, repo):
    results = await outreach.send_message("amma", to="", body="hi", member_id="rahul", purpose="t", related_id="r")
    assert results[0].status == "skipped" and not results[0].delivered


def test_signatures_follow_twilios_algorithm(monkeypatch):
    """The example from Twilio's webhook-security documentation."""
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": "+12349013030",
        "Digits": "1234",
        "From": "+12349013030",
        "To": "+18005551212",
    }
    signature = "0/KCTR6DLpKmkAf8muzZqo1nDgQ="
    assert outreach.expected_signature(url, params, "12345") == signature
    monkeypatch.setattr(outreach, "secret", lambda name: "12345" if name == "TWILIO_AUTH_TOKEN" else "")
    assert outreach.verify_signature(url, params, signature)
    assert not outreach.verify_signature(url, {**params, "Digits": "9"}, signature)
    assert not outreach.verify_signature(url, params, None)


@pytest.mark.asyncio
async def test_a_family_message_reaches_their_phone_once(seeded, repo, pushes, twilio):
    repo.update_member("amma", "rahul", phone="+919845012345")
    first = await channel.post(
        "amma", audience="rahul", kind="family_update", body="hi", related_id="x1", reach=channel.Reach(text="hi")
    )
    again = await channel.post(
        "amma", audience="rahul", kind="family_update", body="hi", related_id="x1", reach=channel.Reach(text="hi")
    )
    assert [r["channel"] for r in first["outreach"]] == ["whatsapp"]
    assert again["outreach"] == [] and len(twilio) == 1  # a retried step never texts twice


@pytest.mark.asyncio
async def test_the_channels_a_member_allows_are_respected(seeded, repo, pushes, twilio):
    repo.update_member("amma", "ramesh", phone="+919845000004", channels=["voice"])
    sent = await channel.post(
        "amma", audience="ramesh", kind="escalation_ask", body="go", related_id="x2", reach=channel.Reach(text="go")
    )
    assert sent["outreach"] == []  # no messaging channel allowed, and no call was asked for
