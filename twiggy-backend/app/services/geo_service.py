"""Geocoding helper for user-entered addresses and route fetching via OSRM."""
from __future__ import annotations

import hashlib
import logging

import httpx

from app.services.eta_service import city_center

logger = logging.getLogger("twiggy.geo")

OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{lng1},{lat1};{lng2},{lat2}"


def geocode_address(line1: str, city: str) -> tuple[float | None, float | None]:
    """Deterministic approximate coordinates for a free-text address.

    The dataset has no geocoder. If the city is known, the address is placed at
    a stable small offset around the city centre derived from a hash of the
    address text. This is an approximation used for distance/ETA and is not a
    verified real-world location.
    """
    center = city_center(city)
    if center is None:
        return None, None
    text = f"{line1.strip().lower()}|{city.strip().lower()}"
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    # offsets of roughly +/- 3 km
    dlat = ((digest[0] / 255.0) - 0.5) * 0.054
    dlng = ((digest[1] / 255.0) - 0.5) * 0.054
    return round(center[0] + dlat, 5), round(center[1] + dlng, 5)


def fetch_route(origin: tuple[float, float], dest: tuple[float, float]) -> list[dict]:
    """Road route from the public OSRM demo server, with a straight-line fallback."""
    lat1, lng1 = origin
    lat2, lng2 = dest
    try:
        url = OSRM_URL.format(lng1=lng1, lat1=lat1, lng2=lng2, lat2=lat2)
        with httpx.Client(timeout=2.5) as client:
            resp = client.get(url, params={"overview": "full", "geometries": "geojson"})
        if resp.status_code == 200:
            data = resp.json()
            coords = (((data.get("routes") or [None])[0] or {}).get("geometry") or {}).get("coordinates")
            if isinstance(coords, list) and len(coords) > 1:
                points = [{"lat": float(c[1]), "lng": float(c[0])} for c in coords if len(c) >= 2]
                # Keep the payload small for storage
                if len(points) > 200:
                    step = len(points) / 200
                    points = [points[int(i * step)] for i in range(200)] + [points[-1]]
                return points
    except Exception as exc:  # noqa: BLE001
        logger.info("OSRM route unavailable (%s); using fallback route", type(exc).__name__)
    return [
        {"lat": lat1, "lng": lng1},
        {"lat": round((lat1 + lat2) / 2 + 0.002, 5), "lng": round((lng1 + lng2) / 2 - 0.002, 5)},
        {"lat": lat2, "lng": lng2},
    ]
