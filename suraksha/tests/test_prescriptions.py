"""A photo of a prescription becomes medicine reminders — only after she says yes.

Textract and Comprehend Medical are faked with the shapes their APIs return.
"""

import base64
import importlib

import pytest
from fastapi.testclient import TestClient

from agents import companion
from core.errors import Conflict, Forbidden
from documents import medicines, prescriptions, textract
from proactive import channel, reminders

PAGE_LINES = [
    "Dr. Rao's Clinic, Indiranagar",
    "Tab Amlodipine 5mg 1-0-1 x 30 days",
    "Tab Metformin 500 mg BD after food",
    "Tab Paracetamol 650 SOS",
]


def word(i: str, text: str) -> dict:
    return {"Id": i, "BlockType": "WORD", "Text": text}


def blocks() -> list[dict]:
    """A page with three lines, a 2x2 table and one form field, as Textract describes it."""
    result: list[dict] = [{"Id": "p1", "BlockType": "PAGE"}]
    result += [{"Id": f"l{i}", "BlockType": "LINE", "Text": text} for i, text in enumerate(PAGE_LINES)]
    result += [
        word("w1", "Medicine"), word("w2", "When"), word("w3", "Thyronorm"), word("w4", "1-0-0"),
        {"Id": "c11", "BlockType": "CELL", "RowIndex": 1, "ColumnIndex": 1, "Relationships": [{"Type": "CHILD", "Ids": ["w1"]}]},
        {"Id": "c12", "BlockType": "CELL", "RowIndex": 1, "ColumnIndex": 2, "Relationships": [{"Type": "CHILD", "Ids": ["w2"]}]},
        {"Id": "c21", "BlockType": "CELL", "RowIndex": 2, "ColumnIndex": 1, "Relationships": [{"Type": "CHILD", "Ids": ["w3"]}]},
        {"Id": "c22", "BlockType": "CELL", "RowIndex": 2, "ColumnIndex": 2, "Relationships": [{"Type": "CHILD", "Ids": ["w4"]}]},
        {"Id": "t1", "BlockType": "TABLE", "Relationships": [{"Type": "CHILD", "Ids": ["c11", "c12", "c21", "c22"]}]},
        word("w5", "Patient:"), word("w6", "Kamala"), word("w7", "Sharma"),
        {"Id": "k1", "BlockType": "KEY_VALUE_SET", "EntityTypes": ["KEY"],
         "Relationships": [{"Type": "CHILD", "Ids": ["w5"]}, {"Type": "VALUE", "Ids": ["v1"]}]},
        {"Id": "v1", "BlockType": "KEY_VALUE_SET", "EntityTypes": ["VALUE"],
         "Relationships": [{"Type": "CHILD", "Ids": ["w6", "w7"]}]},
    ]  # fmt: skip
    return result


def entity(text: str, score: float = 0.97, **attrs: str) -> dict:
    return {
        "Category": "MEDICATION",
        "Type": "GENERIC_NAME",
        "Text": text,
        "Score": score,
        "Attributes": [{"Type": kind, "Text": value, "Score": 0.9} for kind, value in attrs.items()],
    }


ENTITIES = [
    entity("Amlodipine", STRENGTH="5mg", DURATION="30 days"),
    entity("Metformin", STRENGTH="500 mg", FREQUENCY="BD"),
    entity("Paracetamol", FREQUENCY="SOS"),
    entity("Thyronorm"),
    entity("Vitamin Z", score=0.4),  # too unsure to put on her reminders
]


class FakeTextract:
    """Argument names follow boto3's, which is why they are capitalised."""

    def __init__(self) -> None:
        self.polls = 0

    def analyze_document(self, Document, FeatureTypes):
        assert FeatureTypes == ["TABLES", "FORMS"] and Document["Bytes"]
        return {"Blocks": blocks()}

    def start_document_analysis(self, DocumentLocation, FeatureTypes):
        assert DocumentLocation["S3Object"]["Bucket"] == "docs-bucket"
        return {"JobId": "job-1"}

    def get_document_analysis(self, JobId, MaxResults, NextToken=None):
        self.polls += 1
        if self.polls == 1:
            return {"JobStatus": "IN_PROGRESS"}
        return {"JobStatus": "SUCCEEDED", "Blocks": blocks()}


class FakeComprehend:
    def detect_entities_v2(self, Text):
        assert "Amlodipine" in Text
        return {"Entities": ENTITIES}


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, Bucket, Key, Body, ContentType, ServerSideEncryption):
        assert ServerSideEncryption == "AES256"
        self.objects[f"{Bucket}/{Key}"] = Body


@pytest.fixture
def aws_docs(monkeypatch):
    fake_textract, s3 = FakeTextract(), FakeS3()
    monkeypatch.setattr(textract, "_textract", lambda: fake_textract)
    monkeypatch.setattr(textract, "_s3", lambda: s3)
    monkeypatch.setattr(medicines, "_comprehend", lambda: FakeComprehend())
    return fake_textract, s3


PHOTO = b"\xff\xd8\xff" + b"0" * 2048


def test_textract_blocks_become_lines_tables_and_fields():
    document = textract.parse_blocks(blocks())
    assert document.pages == 1 and document.lines[1].startswith("Tab Amlodipine")
    assert document.tables == [[["Medicine", "When"], ["Thyronorm", "1-0-0"]]]
    assert document.fields == {"Patient": "Kamala Sharma"}
    assert "Thyronorm | 1-0-0" in document.as_text()


@pytest.mark.parametrize(
    ("frequency", "line", "times", "as_needed"),
    [
        ("", "Tab Amlodipine 5mg 1-0-1 x 30 days", ["09:00", "21:00"], False),
        ("", "Thyronorm | 1-0-0", ["09:00"], False),
        ("", "Insulin ½-0-½", ["09:00", "21:00"], False),
        ("BD", "", ["09:00", "21:00"], False),
        ("TDS", "", ["08:00", "14:00", "20:00"], False),
        ("QID", "", ["08:00", "12:00", "16:00", "20:00"], False),
        ("HS", "", ["22:00"], False),
        ("once daily", "", ["09:00"], False),
        ("after breakfast and dinner", "", ["09:00", "21:00"], False),
        ("रात को सोते समय", "", ["22:00"], False),
        ("SOS", "", [], True),
        ("", "Tab Something", [], False),  # nothing readable: never guessed
    ],
)
def test_timings_are_read_the_way_indian_prescriptions_write_them(frequency, line, times, as_needed):
    got_times, _weekly, got_as_needed = medicines.schedule(frequency, line)
    assert got_times == times and got_as_needed is as_needed


def test_weekly_doses_are_recognised():
    assert medicines.schedule("once a week", "") == (["09:00"], True, False)


def test_unsure_medicine_names_are_dropped():
    found = medicines.from_entities(ENTITIES, "\n".join(PAGE_LINES))
    names = [m.name for m in found]
    assert "Vitamin Z" not in names and names[:2] == ["Amlodipine", "Metformin"]
    amlodipine = found[0]
    assert amlodipine.times == ["09:00", "21:00"] and amlodipine.strength == "5mg"


@pytest.mark.asyncio
async def test_a_photo_becomes_a_proposal_she_hears(seeded, repo, pushes, aws_docs):
    rx = await prescriptions.submit("amma", PHOTO, "image/jpeg", submitted_by="parent", submitted_by_name="Amma")
    assert rx["status"] == "pending_confirm"
    # Thyronorm comes from the table row "Thyronorm | 1-0-0" — why TABLES is requested from Textract.
    assert [m["name"] for m in rx["medicines"]] == ["Amlodipine", "Metformin", "Paracetamol", "Thyronorm"]
    asked = channel.claim("amma", "parent")
    assert asked[0]["kind"] == "prescription" and "Amlodipine" in asked[0]["body"]
    assert channel.claim("amma", "parent_watch")  # she can answer it on her wrist too
    assert reminders.active("amma") == []  # nothing is scheduled before she says yes


@pytest.mark.asyncio
async def test_her_yes_sets_daily_medicine_reminders(seeded, repo, pushes, aws_docs):
    rx = await prescriptions.submit("amma", PHOTO, "image/jpeg", submitted_by="parent", submitted_by_name="Amma")
    decided = prescriptions.confirm("amma", rx["id"], True)
    assert decided["status"] == "confirmed"
    made = reminders.active("amma")
    assert sorted((r["medicine_name"], r["time_hhmm"]) for r in made) == [
        ("Amlodipine", "09:00"),
        ("Amlodipine", "21:00"),
        ("Metformin", "09:00"),
        ("Metformin", "21:00"),
        ("Thyronorm", "09:00"),
    ]  # Paracetamol is "as needed": no reminder
    assert all(r["category"] == "medicine" and r["recurrence"] == "daily" for r in made)
    assert any("Amlodipine" in m["text"] for m in repo.list_memories("amma"))
    with pytest.raises(Conflict):
        prescriptions.confirm("amma", rx["id"], True)  # answered once


@pytest.mark.asyncio
async def test_she_can_keep_only_some_or_say_no(seeded, repo, pushes, aws_docs):
    rx = await prescriptions.submit("amma", PHOTO, "image/jpeg", submitted_by="parent", submitted_by_name="Amma")
    prescriptions.confirm("amma", rx["id"], True, keep=[1])
    assert {r["medicine_name"] for r in reminders.active("amma")} == {"Metformin"}

    second = await prescriptions.submit("amma", PHOTO, "image/jpeg", submitted_by="parent", submitted_by_name="Amma")
    assert prescriptions.confirm("amma", second["id"], False)["status"] == "declined"
    assert {r["medicine_name"] for r in reminders.active("amma")} == {"Metformin"}


@pytest.mark.asyncio
async def test_a_pdf_is_staged_in_s3_and_read_in_the_background(seeded, repo, pushes, aws_docs, monkeypatch):
    _, s3 = aws_docs
    monkeypatch.setattr(prescriptions, "DOCUMENTS_BUCKET", "docs-bucket")
    rx = await prescriptions.submit("amma", b"%PDF-1.7 ...", "application/pdf", submitted_by="parent", submitted_by_name="Amma")
    assert rx["status"] == "processing" and rx["job_id"] == "job-1"
    assert list(s3.objects) == [f"docs-bucket/prescriptions/amma/{rx['id']}.pdf"]
    assert await prescriptions.advance("amma") == 0  # Textract is still reading
    assert await prescriptions.advance("amma") == 1
    assert repo.get_prescription("amma", rx["id"])["status"] == "pending_confirm"


@pytest.mark.asyncio
async def test_a_pdf_without_a_bucket_is_refused_plainly(seeded, aws_docs):
    from core.errors import NotConfigured

    with pytest.raises(NotConfigured):
        await prescriptions.submit("amma", b"%PDF-1.7", "application/pdf", submitted_by="parent", submitted_by_name="Amma")
    with pytest.raises(Forbidden):
        await prescriptions.submit("amma", b"GIF89a", "image/gif", submitted_by="parent", submitted_by_name="Amma")


@pytest.mark.asyncio
async def test_she_can_say_yes_out_loud(seeded, repo, pushes, aws_docs, tool_ctx):
    await prescriptions.submit("amma", PHOTO, "image/jpeg", submitted_by="parent", submitted_by_name="Amma")
    ctx = tool_ctx()
    assert companion.confirm_prescription(True, ctx) == "Reminders set."
    assert ctx.invocation_state["effects"].prescription_decision == "confirmed"
    assert companion.confirm_prescription(True, ctx).startswith("Could not")  # nothing left to answer


@pytest.fixture
def client(monkeypatch, seeded, pushes, aws_docs):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)
    return TestClient(app_module.app)


def test_her_son_can_send_it_but_only_she_can_confirm(client):
    upload = {"file_base64": base64.b64encode(PHOTO).decode(), "mime_type": "image/jpeg"}
    sent = client.post("/suraksha/prescriptions", json=upload, headers={"x-dev-member": "rahul"})
    assert sent.status_code == 200, sent.text
    rx = sent.json()
    assert rx["status"] == "pending_confirm" and rx["submitted_by_name"] == "Rahul"

    note = client.get("/suraksha/proactive/pending", headers={"x-dev-member": "parent"}).json()["messages"][0]
    assert note["kind"] == "prescription" and note["body"].startswith("Rahul ने आपका पर्चा भेजा है")

    confirm = f"/suraksha/parent/prescriptions/{rx['id']}/confirm"
    assert client.post(confirm, json={"yes": True}, headers={"x-dev-member": "rahul"}).status_code == 403
    assert client.post(confirm, json={"yes": True}, headers={"x-dev-member": "parent"}).json()["status"] == "confirmed"
    assert client.get(f"/suraksha/prescriptions/{rx['id']}", headers={"x-dev-member": "priya"}).status_code == 403
