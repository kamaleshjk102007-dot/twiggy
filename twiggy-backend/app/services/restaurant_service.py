"""Restaurant listing, search and detail services."""
from __future__ import annotations

from sqlalchemy import Integer, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationAppError
from app.services.destination import Destination, distance_km, resolve_for_user
from app.services.eta_service import delivery_eta_minutes
from app.utils.serializers import restaurant_to_dict

DEFAULT_PREP_MINUTES = 20


def restaurant_aggregates(db: Session, restaurant_ids: list[str] | None = None) -> dict[str, dict]:
    from app.models.dish import Dish

    stmt = select(
        Dish.restaurant_id,
        func.coalesce(func.avg(Dish.prep_minutes), DEFAULT_PREP_MINUTES),
        func.min(Dish.price),
        func.count(Dish.id),
        func.coalesce(func.sum(func.cast(Dish.veg_type != "veg", Integer)), 0),
        func.coalesce(func.sum(func.cast(Dish.jain_friendly.is_(True), Integer)), 0),
        func.coalesce(func.max(Dish.prep_minutes), DEFAULT_PREP_MINUTES),
    ).group_by(Dish.restaurant_id)
    if restaurant_ids is not None:
        stmt = stmt.where(Dish.restaurant_id.in_(restaurant_ids))
    out: dict[str, dict] = {}
    for rid, avg_prep, min_price, total, nonveg, jain, max_prep in db.execute(stmt).all():
        out[rid] = {
            "avg_prep": float(avg_prep or DEFAULT_PREP_MINUTES),
            "max_prep": int(max_prep or DEFAULT_PREP_MINUTES),
            "min_price": int(min_price) if min_price is not None else None,
            "total_dishes": int(total or 0),
            "nonveg_count": int(nonveg or 0),
            "jain_count": int(jain or 0),
        }
    return out


def _restaurant_bundle(restaurant, agg: dict, dest: Destination) -> dict:
    dist = distance_km(dest, restaurant)
    prep = agg.get("avg_prep", DEFAULT_PREP_MINUTES)
    eta = delivery_eta_minutes(int(round(prep)), dist)
    total = agg.get("total_dishes", 0)
    return {
        "dict": restaurant_to_dict(
            restaurant,
            eta_minutes=eta,
            distance_km=dist,
            veg_only=(total > 0 and agg.get("nonveg_count", 0) == 0),
            jain_friendly=agg.get("jain_count", 0) > 0,
        ),
        "eta": eta,
        "distance": dist,
        "agg": agg,
        "vegOnly": (total > 0 and agg.get("nonveg_count", 0) == 0),
        "jainFriendly": agg.get("jain_count", 0) > 0,
    }


def list_restaurants(
    db: Session,
    user,
    *,
    q: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    jain_friendly: bool = False,
    open_now: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    sort: str | None = None,
) -> list[dict]:
    from app.models.restaurant import Restaurant

    if max_price is not None and (max_price < 0 or max_price > 100000):
        raise ValidationAppError("maxPrice must be between 0 and 100000.")
    if min_rating is not None and not 0 <= min_rating <= 5:
        raise ValidationAppError("minRating must be between 0 and 5.")
    if max_eta is not None and not 1 <= max_eta <= 600:
        raise ValidationAppError("maxEta must be between 1 and 600.")

    dest = resolve_for_user(user)
    stmt = select(Restaurant)
    if city:
        stmt = stmt.where(func.lower(Restaurant.city) == city.strip().lower())
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if open_now:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    restaurants = list(db.execute(stmt).scalars().all())
    aggs = restaurant_aggregates(db, [r.id for r in restaurants])

    query = (q or "").strip().lower()
    bundles: list[dict] = []
    for r in restaurants:
        agg = aggs.get(r.id, {})
        b = _restaurant_bundle(r, agg, dest)
        d = b["dict"]
        if veg_only and not b["vegOnly"]:
            continue
        if jain_friendly and not b["jainFriendly"]:
            continue
        if max_price is not None:
            min_p = agg.get("min_price")
            if min_p is None or min_p > max_price:
                continue
        if max_eta is not None and b["eta"] > max_eta:
            continue
        if query:
            hay = f"{r.name} {r.cuisine} {r.city} {r.description}".lower()
            if query not in hay:
                continue
        bundles.append(b)

    if sort == "eta":
        bundles.sort(key=lambda b: (b["eta"], -b["dict"]["rating"], b["dict"]["id"]))
    elif sort == "price":
        bundles.sort(key=lambda b: (b["dict"]["priceForTwo"], -b["dict"]["rating"], b["dict"]["id"]))
    elif sort == "rating":
        bundles.sort(key=lambda b: (-b["dict"]["rating"], b["eta"], b["dict"]["id"]))
    else:  # popular/default
        bundles.sort(key=lambda b: (-b["dict"]["rating"], b["eta"], b["dict"]["id"]))
    return [b["dict"] for b in bundles]


def get_restaurant(db: Session, user, restaurant_id: str) -> dict:
    from app.models.restaurant import Restaurant
    from app.utils.serializers import restaurant_to_dict as _r2d

    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise NotFoundError("Restaurant not found.", "RESTAURANT_NOT_FOUND")
    dest = resolve_for_user(user)
    agg = restaurant_aggregates(db, [restaurant.id]).get(restaurant.id, {})
    b = _restaurant_bundle(restaurant, agg, dest)
    return _r2d(
        restaurant,
        eta_minutes=b["eta"],
        distance_km=b["distance"],
        veg_only=b["vegOnly"],
        jain_friendly=b["jainFriendly"],
        detail=True,
    )


def get_restaurant_or_404(db: Session, restaurant_id: str):
    from app.models.restaurant import Restaurant

    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise NotFoundError("Restaurant not found.", "RESTAURANT_NOT_FOUND")
    return restaurant
