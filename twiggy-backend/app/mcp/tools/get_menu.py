"""MCP tool: get_menu (uses menu_service, dish data and safety_service)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mcp.tools.common import UNTRUSTED_NOTE, profile_context
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.core.config import settings
from app.services import safety_service
from app.services.destination import distance_km, resolve_for_user
from app.services.eta_service import delivery_eta_minutes, delivery_fee_for_distance
from app.services.menu_service import restaurant_eta_for_user
from app.services.restaurant_service import get_restaurant_or_404
from app.utils.constants import (
    allergen_api_value,
    normalize_allergens,
    normalize_diet,
    spice_api_value,
)
from app.utils.serializers import dish_to_dict, media_url


def _recommendation(dish: Dish, restaurant: Restaurant, eta: int) -> dict:
    return {
        "dishId": dish.id,
        "name": dish.name,
        "image": media_url("dishes", dish.id),
        "restaurantId": restaurant.id,
        "restaurantName": restaurant.name,
        "price": dish.price,
        "spiceLevel": spice_api_value(dish.spice_level),
        "deliveryEtaMinutes": eta,
        "isVeg": dish.veg_type == "veg",
        "isJainFriendly": bool(dish.jain_friendly),
        "allergens": [allergen_api_value(a) for a in (dish.allergens or [])],
        "dietaryVerified": True,
        "allergenInfoVerified": True,
    }


def get_menu(
    db: Session,
    user: User,
    *,
    restaurant_id: str,
    query: str | None = None,
    category: str | None = None,
    max_price: int | None = None,
    spice_min: int | None = None,
    spice_max: int | None = None,
    limit: int = 50,
    recommend_query: str | None = None,
    recommend_budget: int | None = None,
    recommend_quantity: int = 1,
    recommend_spice_min: int | None = None,
    recommend_spice_max: int | None = None,
    recommend_diet: str | None = None,
    recommend_allergens: list[str] | None = None,
) -> dict:
    """Return the restaurant's menu filtered by the user's diet and allergens.

    Dishes that conflict with the user's dietary preference or allergens are
    removed and counted in blockedCount. Unknown allergen data is treated as
    unsafe by safety_service.
    """
    restaurant = get_restaurant_or_404(db, restaurant_id)
    ctx = profile_context(user)
    eta = restaurant_eta_for_user(db, user, restaurant)
    dest = resolve_for_user(user)
    dist = distance_km(dest, restaurant)

    dishes = list(
        db.execute(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.rating.desc(), Dish.id))
        .scalars()
        .all()
    )

    q = (query or "").strip().lower()
    tokens = [t for t in q.replace(",", " ").split() if len(t) >= 2]

    blocked = 0
    safe: list[Dish] = []
    blocked_rows: list[dict] = []
    for dish in dishes:
        decision = safety_service.full_dish_check(
            diet=ctx["diet"],
            profile_allergens=ctx["allergens"],
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=bool(dish.jain_friendly),
            dish_allergens=dish.allergens or [],
        )
        if decision.allowed:
            safe.append(dish)
        else:
            blocked += 1
            name_low = dish.name.lower()
            blocked_rows.append(
                {
                    "name": dish.name,
                    "reason": decision.code,
                    "message": decision.reason,
                    "matchedQuery": bool(tokens and sum(1 for t in tokens if t in name_low) >= max(1, (len(tokens) + 1) // 2)),
                }
            )
    cat = (category or "").strip().lower()
    filtered: list[Dish] = []
    for dish in safe:
        if max_price is not None and dish.price > max_price:
            continue
        api_spice = spice_api_value(dish.spice_level)
        if spice_min is not None and api_spice < spice_min:
            continue
        if spice_max is not None and api_spice > spice_max:
            continue
        if cat and cat not in dish.category.lower():
            continue
        if tokens and not all(tok in dish.name.lower() for tok in tokens):
            continue
        filtered.append(dish)

    limit = max(1, min(int(limit or 50), 60))
    filtered = filtered[:limit]

    dish_dicts = [dish_to_dict(d, eta_minutes=eta, restaurant_name=restaurant.name) for d in filtered]
    groups: dict[str, list[dict]] = {}
    for d in dish_dicts:
        groups.setdefault(d["category"], []).append(d)

    # Recommendations follow the request's own constraints (keywords, budget, spice,
    # diet and allergens) without changing the full dish list used for alternatives.
    rec_pool = list(filtered)
    rec_diet = normalize_diet(recommend_diet, default=ctx["diet"]) if recommend_diet else ctx["diet"]
    rec_allergens = list(dict.fromkeys(list(ctx["allergens"]) + normalize_allergens(recommend_allergens or [])))
    if recommend_diet or recommend_allergens:
        rec_pool = [
            d for d in rec_pool
            if safety_service.full_dish_check(
                diet=rec_diet,
                profile_allergens=rec_allergens,
                dish_veg_type=d.veg_type,
                dish_jain_friendly=bool(d.jain_friendly),
                dish_allergens=d.allergens or [],
            ).allowed
        ]
    rec_tokens = [t for t in (recommend_query or "").lower().replace(",", " ").split() if len(t) >= 2]
    if rec_tokens:
        strict = [d for d in rec_pool if all(tok in d.name.lower() for tok in rec_tokens)]
        rec_pool = strict if strict else [d for d in rec_pool if any(tok in d.name.lower() for tok in rec_tokens)]
    if recommend_budget is not None:
        qty = max(1, int(recommend_quantity or 1))
        rec_fee = delivery_fee_for_distance(dist)

        def _rec_total(price: int) -> int:
            sub = int(price) * qty
            tax = int(round(sub * settings.tax_rate))
            disc = min(settings.discount_cap, int(round(sub * settings.discount_percent))) if sub >= settings.discount_threshold else 0
            return sub + rec_fee + tax - disc

        rec_pool = [d for d in rec_pool if _rec_total(d.price) <= recommend_budget]
    if recommend_spice_min is not None or recommend_spice_max is not None:
        def _spice_ok(d: Dish) -> bool:
            lvl = spice_api_value(d.spice_level)
            if recommend_spice_min is not None and lvl < recommend_spice_min:
                return False
            if recommend_spice_max is not None and lvl > recommend_spice_max:
                return False
            return True

        spiced = [d for d in rec_pool if _spice_ok(d)]
        if spiced:
            rec_pool = spiced
        elif recommend_spice_min == 2 and recommend_spice_max is None:
            milder = [d for d in rec_pool if spice_api_value(d.spice_level) >= 1]
            if milder:
                rec_pool = milder
    recommendations = [_recommendation(d, restaurant, eta) for d in rec_pool[:3]]
    # Blocked examples let the agent explain refused dishes and offer safe alternatives.
    blocked_rows.sort(key=lambda r: (not r["matchedQuery"], r["name"]))
    blocked_examples = blocked_rows[:15]
    return {
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "cuisine": restaurant.cuisine,
            "city": restaurant.city,
            "isOpen": bool(restaurant.is_open),
            "etaMinutes": eta,
            "deliveryFee": delivery_fee_for_distance(dist),
            "description": restaurant.description,
        },
        "count": len(dish_dicts),
        "blockedCount": blocked,
        "blockedExamples": blocked_examples,
        "dishes": dish_dicts,
        "categories": [{"name": name, "dishes": items} for name, items in groups.items()],
        "recommendations": recommendations,
        "note": UNTRUSTED_NOTE,
    }
