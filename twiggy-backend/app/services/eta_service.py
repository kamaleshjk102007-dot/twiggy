"""Deterministic distance, delivery fee and ETA calculations.

Travel time assumes a fixed city speed of 20 km/h (3 minutes per km, rounded up).
This is deterministic and testable; it does not call an external routing API.
"""
from __future__ import annotations

import math

from app.utils.constants import CITY_CENTERS

CITY_SPEED_KMH = 20.0
HANDOVER_MINUTES = 0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0088
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def travel_minutes(distance_km: float) -> int:
    if distance_km <= 0:
        return 0
    return int(math.ceil((distance_km / CITY_SPEED_KMH) * 60))


def delivery_eta_minutes(prep_minutes: int, distance_km: float) -> int:
    return int(prep_minutes) + travel_minutes(distance_km) + HANDOVER_MINUTES


def delivery_fee_for_distance(distance_km: float) -> int:
    """Delivery fee policy (the dataset has no fee field)."""
    if distance_km <= 3:
        return 19
    if distance_km <= 6:
        return 29
    return 39


def city_center(city: str | None) -> tuple[float, float] | None:
    if not city:
        return None
    return CITY_CENTERS.get(city.strip().lower())


def resolve_destination(city: str | None, addresses: list | None = None, default_address=None):
    """Return (lat, lng, source) for the user's delivery point.

    Preference: explicit address coordinates -> city centre -> None.
    """
    candidates = []
    if default_address is not None:
        candidates.append(default_address)
    if addresses:
        defaults = [a for a in addresses if getattr(a, "is_default", False)]
        candidates.extend(defaults)
        candidates.extend(addresses)
    for addr in candidates:
        if addr is not None and addr.lat is not None and addr.lng is not None:
            return float(addr.lat), float(addr.lng), "address"
    center = city_center(city)
    if center:
        return center[0], center[1], "city_center"
    return None, None, "unknown"


def estimate_delivery(dest: tuple[float | None, float | None], restaurant_lat: float, restaurant_lng: float):
    """Distance in km between destination and a restaurant (0 if unknown)."""
    dlat, dlng = dest
    if dlat is None or dlng is None:
        return 0.0
    return haversine_km(dlat, dlng, restaurant_lat, restaurant_lng)
