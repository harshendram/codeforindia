"""Who is closest to her right now.

The roster says where her children live. A fall asks a different question: where are they at this
minute. Rahul's home is in Pune, but if he is two kilometres away this evening then he, not the
name that happens to be first in the list, is the one who can be at her door.

Family members opt in to sharing their location from the family app (`POST /suraksha/family/
location`). Only the distance to her home is kept — never their coordinates — and a reading older
than `LOCATION_STALE_MIN` is not trusted, because "two kilometres away at lunchtime" says nothing
about tonight. The guard downstairs reports none, which is why he is the fallback, not the nearest.
"""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

from config import LOCATION_STALE_MIN
from core import clock
from store.repo import get_repo

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def report_location(parent_id: str, member_id: str, lat: float, lng: float, accuracy_m: float | None = None) -> dict[str, Any]:
    """A family member's phone says where it is. Stored as a distance from her home, nothing more."""
    repo = get_repo()
    home = (repo.get_profile(parent_id) or {}).get("home") or {}
    if "lat" not in home or "lng" not in home:
        raise ValueError("her home location is not set up yet")
    distance = haversine_km(float(home["lat"]), float(home["lng"]), lat, lng)
    location = {
        "distance_km": round(distance, 2),
        "accuracy_m": round(accuracy_m) if accuracy_m is not None else None,
        "updated_at": clock.iso(clock.now()),
    }
    repo.update_member(parent_id, member_id, current_location=location)
    return location


def is_fresh(location: dict[str, Any]) -> bool:
    try:
        updated = clock.parse_iso(location["updated_at"])
    except (KeyError, TypeError, ValueError):
        return False
    return clock.now() - updated <= timedelta(minutes=LOCATION_STALE_MIN)


def nearest_family(parent_id: str) -> dict[str, Any] | None:
    """The child whose phone is closest to her, or None if nobody has shared a recent location."""
    nearest: dict[str, Any] | None = None
    for member in get_repo().list_members(parent_id):
        if member.get("role") != "child":
            continue
        location = member.get("current_location") or {}
        km = location.get("distance_km")
        if km is None or not is_fresh(location):
            continue
        found = {**member, "distance_km": float(km), "place": location.get("place", "")}
        if nearest is None or found["distance_km"] < nearest["distance_km"]:
            nearest = found
    return nearest


def how_far(distance_km: float, language: str) -> str:
    """A distance she can picture ("2 किलोमीटर"), not a decimal."""
    if distance_km < 1:
        metres = round(distance_km * 10) * 100
        return f"{metres} मीटर" if language == "hi-IN" else f"{metres} metres"
    km = round(distance_km)
    return f"{km} किलोमीटर" if language == "hi-IN" else f"{km} km"
