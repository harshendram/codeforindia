"""Long-term memory: what she tells Suraksha is kept, found again, and forgotten when she asks."""

import importlib
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from agents import companion
from core import clock
from memory import rank
from memory import store as memory


def test_hindi_words_are_kept_whole():
    """Splitting on \\w would cut "गोली" at its vowel sign; it must survive as one word."""
    assert {"बीपी", "गोली"} <= rank.tokens("बीपी की गोली")
    assert "की" not in rank.tokens("बीपी की गोली")  # a stop word
    assert rank.overlap("Aarav's exam is on Monday", "when is aarav's exam") > 0


def test_the_relevant_memory_comes_first(seeded):
    memory.remember("amma", "Spare key is with Sunita aunty", category="place")
    memory.remember("amma", "Likes filter coffee without sugar", category="preference")
    memory.remember("amma", "Allergic to penicillin", category="health", importance=3)
    best = memory.recall("amma", "where is my spare key")
    assert best[0]["text"] == "Spare key is with Sunita aunty"


def test_saying_it_twice_keeps_one_memory(seeded, repo):
    _, first = memory.remember("amma", "Aarav has an exam on Monday", category="event")
    _, second = memory.remember("amma", "Aarav has an exam on Monday!", category="event", importance=3)
    assert first and not second
    rows = repo.list_memories("amma")
    assert len(rows) == 1 and rows[0]["importance"] == 3


def test_a_dated_event_drops_out_after_its_day(seeded, monkeypatch):
    memory.remember("amma", "Doctor visit at Manipal", category="event", until="2026-09-19")
    assert memory.listing("amma") and memory.coming_up("amma", {"2026-09-19"}) == ["Doctor visit at Manipal"]
    later = clock.now() + timedelta(days=3)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert memory.listing("amma") == []


def test_forgetting_by_her_words(seeded):
    memory.remember("amma", "Spare key is with Sunita aunty", category="place")
    forgotten = memory.forget("amma", "the spare key")
    assert forgotten["status"] == "forgotten" and memory.listing("amma") == []
    assert memory.forget("amma", "something never said") is None


def test_too_short_is_refused(seeded):
    with pytest.raises(ValueError):
        memory.remember("amma", "ok")


def test_the_companion_sees_what_matters_for_this_turn(seeded):
    memory.remember("amma", "Grandson Aarav has an exam on Monday", category="event", until="2026-09-21")
    block = memory.context_block("amma", "Aarav ka exam kab hai?")
    assert "Aarav" in block and "on 2026-09-21" in block
    assert memory.context_block("amma", "") != "(nothing yet)"


def test_the_remember_tool_records_its_effect(seeded, tool_ctx):
    ctx = tool_ctx()
    assert companion.remember("Her knee hurts when it rains", ctx, category="health", importance=3) == "Remembered."
    assert ctx.invocation_state["effects"].memories_saved[0]["category"] == "health"
    assert "knee" in companion.recall_memory("knee", ctx)
    assert companion.forget_memory("knee", ctx) == "Forgotten."


@pytest.fixture
def client(monkeypatch, seeded):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)
    return TestClient(app_module.app)


def test_she_can_see_and_delete_every_memory(client):
    saved, _ = memory.remember("amma", "Spare key is with Sunita aunty", category="place")
    listed = client.get("/suraksha/parent/memories", headers={"x-dev-member": "parent"}).json()["memories"]
    assert [m["id"] for m in listed] == [saved["id"]]
    assert client.delete(f"/suraksha/parent/memories/{saved['id']}", headers={"x-dev-member": "parent"}).status_code == 200
    assert client.get("/suraksha/parent/memories", headers={"x-dev-member": "parent"}).json()["memories"] == []


def test_family_cannot_read_her_memories(client):
    memory.remember("amma", "Spare key is with Sunita aunty", category="place")
    assert client.get("/suraksha/parent/memories", headers={"x-dev-member": "rahul"}).status_code == 403
