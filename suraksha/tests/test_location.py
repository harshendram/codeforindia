"""Her children share where they are, so a fall rings whoever is actually nearest — and only a
distance is kept, never their coordinates."""

import importlib

import pytest
from fastapi.testclient import TestClient

from core import nearby

HOME = {"lat": 12.9719, "lng": 77.6412}  # Indiranagar, Bengaluru


@pytest.fixture
def home(seeded, repo):
    repo.put_profile("amma", {**seeded, "home": HOME})
    return repo


def test_distance_is_great_circle():
    # Indiranagar to Whitefield is roughly 12 km as the crow flies.
    assert 10 < nearby.haversine_km(12.9719, 77.6412, 12.9698, 77.7500) < 13


def test_a_shared_location_becomes_a_distance_only(home):
    location = nearby.report_location("amma", "rahul", 12.9800, 77.6400, accuracy_m=25)
    assert location["distance_km"] == pytest.approx(0.9, abs=0.2)
    stored = home.get_member("amma", "rahul")["current_location"]
    assert set(stored) == {"distance_km", "accuracy_m", "updated_at"}  # no coordinates kept
    assert nearby.nearest_family("amma")["id"] == "rahul"


def test_without_her_home_set_nothing_is_guessed(seeded):
    with pytest.raises(ValueError):
        nearby.report_location("amma", "rahul", 12.98, 77.64)


@pytest.fixture
def client(monkeypatch, home):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)
    return TestClient(app_module.app)


def test_children_share_from_the_family_app(client):
    res = client.post("/suraksha/family/location", json={"lat": 12.98, "lng": 77.64}, headers={"x-dev-member": "rahul"})
    assert res.status_code == 200 and res.json()["distance_km"] < 2


def test_only_children_share_and_never_the_parent(client):
    body = {"lat": 12.98, "lng": 77.64}
    assert client.post("/suraksha/family/location", json=body, headers={"x-dev-member": "sunita"}).status_code == 403
    assert client.post("/suraksha/family/location", json=body, headers={"x-dev-member": "parent"}).status_code == 403
