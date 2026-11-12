"""Run the Suraksha API locally with no AWS account: an in-memory DynamoDB (moto) and a seeded day.

    pip install -r requirements-dev.txt
    python scripts/demo_local.py            # API on http://localhost:8002
    cd ../web && npm run dev                 # NEXT_PUBLIC_SURAKSHA_API_URL=http://localhost:8002

Everything here is demo data, created at start-up and gone when the process stops: Amma's profile and
family, her medicines, a morning conversation, a few memories, a privacy rule, a prescription her son
sent, a fall she answered two days ago and a week of medicine adherence. The web app's dev identity
switcher ("viewing as") picks the parent tablet or a family member.

Pages that only read state (tablet, family home, privacy, impact, timeline) work fully. Talking to
the companion needs a model: set OPENAI_API_KEY (or AWS credentials for Bedrock) in the environment.
Outreach runs as a recorded dry run.
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.update(
    {
        "AWS_ACCESS_KEY_ID": "demo",
        "AWS_SECRET_ACCESS_KEY": "demo",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
        "SURAKSHA_TABLE": "SurakshaDemo",
        "SURAKSHA_DEV_TOOLS": "1",
        "SURAKSHA_SECRET_NAME": "",
        "SURAKSHA_STATE_MACHINE_ARN": "",
        "SURAKSHA_OUTREACH_MODE": "dry_run",
        "SURAKSHA_HMAC_SECRET": os.getenv("SURAKSHA_HMAC_SECRET", "local-demo-hmac"),
        "SURAKSHA_DEVICE_KEY": os.getenv("SURAKSHA_DEVICE_KEY", "local-demo-device-key"),
        "CORS_ORIGINS": os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"),
    }
)

import boto3  # noqa: E402
import uvicorn  # noqa: E402
from moto import mock_aws  # noqa: E402

PORT = int(os.getenv("SURAKSHA_PORT", "8002"))


def create_table() -> None:
    boto3.resource("dynamodb", region_name="us-east-1").create_table(
        TableName="SurakshaDemo",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in ("pk", "sk", "gsi1pk", "gsi1sk")],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "gsi1",
                "KeySchema": [
                    {"AttributeName": "gsi1pk", "KeyType": "HASH"},
                    {"AttributeName": "gsi1sk", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )


def seed_day() -> None:
    """A believable day for Amma, written through the same code paths the product uses."""
    from core import clock
    from core.ids import new_id
    from memory import store as memory
    from policy import consent
    from proactive import reminders
    from seed import seed_data  # scripts/seed.py: this file's own folder is on sys.path
    from store.repo import get_repo

    seed_data()
    repo = get_repo()
    now = clock.now()
    today = clock.local_date(now)

    def at(hhmm: str, day: str = today) -> str:
        return clock.iso(clock.at_local(day, hhmm))

    repo.update_day("amma", today, wake_at=at("06:52"), checkin_at=at("08:11"), mood="calm")

    # Her medicines: the morning BP tablet taken; the evening sugar tablet still to come.
    for reminder in reminders.active("amma"):
        if reminder.get("time_hhmm") == "09:00":
            reminders.mark_taken("amma", reminder["id"], source="watch_voice")
    for days_back in range(1, 8):
        day = clock.days_ago(days_back, now)
        for reminder in reminders.active("amma"):
            if reminder.get("category") != "medicine":
                continue
            missed = days_back == 4 and reminder.get("time_hhmm") == "20:00"
            repo.put_adherence(
                "amma",
                day,
                reminder["id"],
                {"status": "missed" if missed else "taken", "at": at("09:05", day), "category": "medicine"},
            )

    for speaker, text, hhmm, extra in (
        ("suraksha", "सुप्रभात अम्मा। कल आप थोड़ी थकी हुई थीं — आज कैसा लग रहा है?", "07:30", {"agent": "proactive:morning"}),
        ("parent", "आज ठीक हूँ बेटा। बस घुटने में थोड़ा दर्द है।", "08:11", {"source": "voice"}),
        ("suraksha", "आराम से चलिएगा। मैं यहीं हूँ, कुछ चाहिए तो बताइए।", "08:11", {"agent": "companion"}),
        ("parent", "हाँ, बीपी की गोली ले ली।", "09:02", {"source": "watch_voice"}),
        ("suraksha", "बहुत अच्छा, मैंने लिख लिया कि आपने बीपी की गोली ले ली।", "09:02", {"agent": "companion_wrist"}),
        ("parent", "राहुल को WhatsApp कर दो कि शाम को फ़ोन करे।", "11:40", {"source": "voice"}),
        ("suraksha", "ठीक है, मैंने राहुल को WhatsApp पर संदेश भेज दिया है।", "11:40", {"agent": "companion"}),
    ):
        repo._put(
            "amma",
            f"TURN#{at(hhmm)}#{new_id()}",
            {
                "id": new_id(),
                "speaker": speaker,
                "text": text,
                "at": at(hhmm),
                "ttl": clock.epoch(now + timedelta(days=30)),
                **extra,
            },
        )

    memory.remember(
        "amma",
        "Grandson Aarav has his board exam on Monday",
        category="event",
        importance=2,
        until=clock.local_date(now + timedelta(days=(7 - now.weekday()) % 7 or 7)),
    )
    memory.remember("amma", "The spare house key is with Sunita aunty", category="place", importance=2)
    memory.remember("amma", "Prefers phone calls from family after 7 pm", category="preference", importance=1)
    memory.remember("amma", "Knee pain on cold mornings", category="health", importance=3)

    rule = consent.propose_rule("amma", audience="priya", topic="health", except_emergency=True, language="hi-IN", source="voice")
    consent.confirm_rule("amma", rule["id"], True)
    for member in ("rahul", "priya"):
        consent.authorize(
            "amma",
            principal=("Family", member),
            action="view_dashboard",
            topic="routine",
            requested_by=f"Family::{member}",
            summary="Opened the family dashboard",
        )
    consent.authorize(
        "amma",
        principal=("Family", "priya"),
        action="read_day_log",
        topic="health",
        requested_by="Family::priya",
        summary="Asked whether she felt unwell this week",
    )

    repo.update_member("amma", "rahul", current_location={"distance_km": 2.1, "updated_at": clock.iso(now)})

    fall_day = clock.days_ago(2, now)
    repo.put_alert(
        "amma",
        {
            "id": new_id(),
            "created_at": at("16:20", fall_day),
            "kind": "fall",
            "status": "resolved",
            "tier": 1,
            "resolution": "parent_okay:fall_answer",
            "gate": [],
            "judgment": None,
        },
    )
    esc_day = clock.days_ago(5, now)
    esc_id = new_id()
    repo.put_alert(
        "amma",
        {
            "id": new_id(),
            "created_at": at("08:05", esc_day),
            "kind": "no_wake",
            "status": "resolved",
            "tier": 2,
            "escalation_id": esc_id,
            "gate": [],
            "judgment": None,
        },
    )
    repo.put_escalation("amma", {
        "id": esc_id, "alert_id": "", "severity": "high", "status": "resolved", "created_at": at("08:20", esc_day),
        "responder": "rahul", "contacted": ["rahul"],
        "timeline": [
            {"at": at("08:20", esc_day), "event": "started"},
            {"at": at("08:24", esc_day), "event": "accepted", "member": "rahul"},
            {"at": at("08:41", esc_day), "event": "arrived", "by": "rahul"},
        ],
    })  # fmt: skip

    repo.put_prescription("amma", {
        "id": new_id(), "status": "pending_confirm", "submitted_by": "rahul", "submitted_by_name": "Rahul",
        "created_at": clock.iso(now - timedelta(minutes=20)), "mime_type": "image/jpeg",
        "medicines": [
            {"name": "Amlodipine", "strength": "5 mg", "frequency": "1-0-1", "times": ["09:00", "21:00"], "as_needed": False},
            {"name": "Metformin", "strength": "500 mg", "frequency": "BD after food",
             "times": ["09:00", "21:00"], "as_needed": False},
            {"name": "Paracetamol", "strength": "650 mg", "frequency": "SOS", "times": [], "as_needed": True},
        ],
    })  # fmt: skip

    for purpose, channel in (("family_update", "whatsapp"), ("escalation_ask", "voice"), ("escalation_ask", "whatsapp")):
        repo.put_outreach("amma", {"id": new_id(), "at": clock.iso(now - timedelta(days=1)), "member_id": "rahul",
                                   "purpose": purpose, "channel": channel, "status": "simulated", "mode": "dry_run",
                                   "provider": "twilio", "related_id": new_id(), "to_masked": "+91…01"})  # fmt: skip


def main() -> None:
    with mock_aws():
        create_table()
        seed_day()
        import app as api

        print(f"Suraksha demo API on http://localhost:{PORT} (in-memory data; Ctrl+C to stop)")
        uvicorn.run(api.app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
