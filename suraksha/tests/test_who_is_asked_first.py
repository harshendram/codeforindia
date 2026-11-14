"""Who Suraksha asks when she may be hurt: the people who can reach her, not the people who love her.

A son in Pune cannot pick her up off the floor. On a critical alert the guard downstairs and the
neighbour are asked first, and her children are told at the same moment — informed, not deployed.
"""

import pytest

from escalation import steps
from policy import consent
from store.repo import get_repo


@pytest.fixture
def escalating(repo):
    def make(severity: str = "critical", kind: str = "fall"):
        alert = {"id": "alert-1", "kind": kind, "created_at": "2026-09-18T16:27:00Z", "status": "escalating"}
        repo.put_alert("amma", alert)
        esc = {
            "id": "esc-1",
            "alert_id": "alert-1",
            "severity": severity,
            "status": "running",
            "timeline": [],
            "contacted": [],
            "token_version": 0,
        }
        repo.put_escalation("amma", esc)
        return esc

    return make


async def test_a_critical_fall_asks_the_guard_before_the_children(seeded, repo, pushes, escalating):
    escalating()
    plan = await steps.init({"parent_id": "amma", "esc_id": "esc-1"})

    assert plan["contacts"][:2] == ["ramesh", "sunita"]  # on site, in order
    assert plan["contacts"][2:] == ["rahul", "priya"]  # family after, not instead


async def test_the_children_are_told_at_once_that_someone_is_going(seeded, repo, pushes, escalating):
    escalating()
    await steps.init({"parent_id": "amma", "esc_id": "esc-1"})

    told = [p for p in pushes if p["type"] == "escalation_informed"]
    assert {p["audience"] for p in told} == {"rahul", "priya"}
    assert "Ramesh" in told[0]["body"]  # by name: they know who is at her door
    assert "go now" in told[0]["body"]


async def test_a_quieter_alert_still_starts_with_her_children(seeded, repo, pushes, escalating):
    """A missed morning is not an emergency: it does not send a stranger to her door."""
    escalating(severity="medium", kind="no_wake")
    plan = await steps.init({"parent_id": "amma", "esc_id": "esc-1"})

    assert plan["contacts"] == ["rahul", "priya"]
    assert not [p for p in pushes if p["type"] == "escalation_informed"]


async def test_the_guard_is_asked_as_a_guard_and_only_in_an_emergency(seeded, repo):
    """Cedar sees Guard::"ramesh", not a family member, and only opens for a critical alert."""
    emergency = consent.authorize(
        "amma",
        principal=("Guard", "ramesh"),
        action="contact_guard",
        topic="safety",
        requested_by="Suraksha::coordinator",
        context={"severity": "critical"},
    )
    ordinary_day = consent.authorize(
        "amma",
        principal=("Guard", "ramesh"),
        action="contact_guard",
        topic="safety",
        requested_by="Suraksha::coordinator",
        context={"severity": "medium"},
    )
    her_health = consent.authorize(
        "amma",
        principal=("Guard", "ramesh"),
        action="read_alerts",
        topic="health",
        requested_by="Suraksha::coordinator",
        context={"severity": "critical"},
    )
    assert emergency.allowed
    assert not ordinary_day.allowed
    assert not her_health.allowed  # he is told where to go, never what is wrong with her


async def test_the_guard_may_be_told_where_she_lives(seeded, repo):
    where = consent.authorize(
        "amma",
        principal=("Guard", "ramesh"),
        action="read_alerts",
        topic="location",
        requested_by="Suraksha::coordinator",
        context={"severity": "critical"},
    )
    assert where.allowed


async def test_every_one_of_those_decisions_is_in_her_audit_log(seeded, repo, pushes, escalating):
    escalating()
    await steps.init({"parent_id": "amma", "esc_id": "esc-1"})

    rows = get_repo().list_audit("amma")
    assert any(r["principal_id"] == "rahul" and r["decision"] == "allow" for r in rows)
