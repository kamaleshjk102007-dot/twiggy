"""MCP tool: search_restaurants (uses restaurant_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.mcp.tools.common import UNTRUSTED_NOTE, profile_context
from app.models.user import User
from app.services import restaurant_service


def search_restaurants(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool | None = None,
    jain_friendly: bool | None = None,
    open_now: bool = True,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    sort: str | None = None,
    limit: int = 8,
) -> dict:
    ctx = profile_context(user)
    diet = ctx["diet"]
    # Dishes are filtered by diet in get_menu/cart; for Jain users prefer restaurants with Jain dishes.
    if diet == "jain":
        jain_friendly = True
    effective_city = city if city is not None else (ctx["city"] or None)

    results = restaurant_service.list_restaurants(
        db,
        user,
        q=query,
        city=effective_city,
        cuisine=cuisine,
        veg_only=bool(veg_only),
        jain_friendly=bool(jain_friendly),
        open_now=open_now,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        sort=sort or "rating",
    )
    limit = max(1, min(int(limit or 8), 20))
    restaurants = [
        {
            "id": r["id"],
            "name": r["name"],
            "cuisine": r["cuisine"],
            "city": r["city"],
            "rating": r["rating"],
            "deliveryEtaMinutes": r["deliveryEtaMinutes"],
            "deliveryFee": r["deliveryFee"],
            "priceForTwo": r["priceForTwo"],
            "isOpen": r["isOpen"],
            "vegOnly": r["vegOnly"],
            "jainFriendly": r["jainFriendly"],
            "tags": r["tags"],
            "openHours": r["openHours"],
            "description": r.get("description") or "",
            "distanceKm": r["distanceKm"],
        }
        for r in results[:limit]
    ]
    return {
        "count": len(results),
        "returned": len(restaurants),
        "filters": {
            "query": query,
            "city": effective_city,
            "cuisine": cuisine,
            "openNow": open_now,
            "maxPrice": max_price,
            "maxEta": max_eta,
            "vegOnly": bool(veg_only),
            "jainFriendly": bool(jain_friendly),
        },
        "restaurants": restaurants,
        "note": UNTRUSTED_NOTE,
    }
