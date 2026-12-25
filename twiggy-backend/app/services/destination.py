"""Resolve the delivery destination for a user and distance to restaurants."""
from __future__ import annotations

from dataclasses import dataclass

from app.services.eta_service import city_center, haversine_km
from app.services.geo_service import geocode_address

# Assumed in-city delivery distance when the user's location is unknown or in
# another city. Keeps fees and ETAs deterministic instead of guessing.
DEFAULT_IN_CITY_KM = 3.0


@dataclass(frozen=True)
class Destination:
    lat: float | None
    lng: float | None
    city: str
    address_text: str
    address_id: str | None
    source: str  # address | address_city | city_center | unknown


def _norm_city(city: str | None) -> str:
    return (city or "").strip().lower()


def select_address(user, address_id: str | None = None):
    addrs = list(user.addresses or [])
    if address_id:
        for a in addrs:
            if a.id == address_id:
                return a
        return None
    for a in addrs:
        if a.is_default:
            return a
    return addrs[0] if addrs else None


def resolve_for_user(user, address=None) -> Destination:
    if address is None:
        address = select_address(user)
    profile = user.profile
    city = (address.city if address and address.city else (profile.city if profile else "")) or ""
    address_text = ""
    if address is not None:
        address_text = ", ".join(p for p in [address.line1, address.city] if p)
        if address.lat is not None and address.lng is not None:
            return Destination(float(address.lat), float(address.lng), city or address.city, address_text,
                               address.id, "address")
        if address.line1:
            lat, lng = geocode_address(address.line1, address.city)
            if lat is not None and lng is not None:
                return Destination(lat, lng, city or address.city, address_text, address.id, "address_city")
    if profile and profile.address:
        address_text = address_text or ", ".join(p for p in [profile.address, profile.city] if p)
        lat, lng = geocode_address(profile.address, profile.city)
        if lat is not None and lng is not None:
            return Destination(lat, lng, city, address_text, address.id if address else None, "address_city")
    center = city_center(city)
    if center:
        return Destination(center[0], center[1], city, address_text or city, address.id if address else None,
                           "city_center")
    return Destination(None, None, city, address_text, address.id if address else None, "unknown")


def distance_km(dest: Destination, restaurant) -> float:
    """Deterministic delivery distance from the user to a restaurant."""
    same_city = _norm_city(dest.city) == _norm_city(restaurant.city)
    if same_city and dest.lat is not None and dest.lng is not None:
        return round(max(0.5, haversine_km(dest.lat, dest.lng, restaurant.lat, restaurant.lng)), 2)
    # Unknown or different city: assume a typical in-city delivery.
    return DEFAULT_IN_CITY_KM


def destination_from_address(address, fallback_city: str = "") -> Destination:
    city = (address.city if address else "") or fallback_city
    if address is not None:
        text = ", ".join(p for p in [address.line1, address.city] if p)
        if address.lat is not None and address.lng is not None:
            return Destination(float(address.lat), float(address.lng), city, text, address.id, "address")
        lat, lng = geocode_address(address.line1, address.city)
        if lat is not None and lng is not None:
            return Destination(lat, lng, city, text, address.id, "address_city")
    center = city_center(city)
    if center:
        return Destination(center[0], center[1], city, city or "City centre", None, "city_center")
    return Destination(None, None, city, city, None, "unknown")
