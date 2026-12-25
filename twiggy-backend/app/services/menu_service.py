"""Menu retrieval and grouping."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mcp.tools.common import profile_context
from app.services import safety_service
from app.services.destination import distance_km, resolve_for_user
from app.services.eta_service import delivery_eta_minutes
from app.services.restaurant_service import get_restaurant_or_404, restaurant_aggregates
from app.utils.constants import category_sort_key
from app.utils.serializers import dish_to_dict, media_url


def restaurant_eta_for_user(db: Session, user, restaurant) -> int:
    dest = resolve_for_user(user)
    dist = distance_km(dest, restaurant)
    agg = restaurant_aggregates(db, [restaurant.id]).get(restaurant.id, {})
    return delivery_eta_minutes(int(round(agg.get("avg_prep", 20))), dist)


def menu_categories(db: Session, user, restaurant_id: str) -> list[dict]:
    from app.models.dish import Dish

    restaurant = get_restaurant_or_404(db, restaurant_id)
    eta = restaurant_eta_for_user(db, user, restaurant)
    dishes = list(
        db.execute(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.rating.desc(), Dish.id))
        .scalars()
        .all()
    )
    # Apply the user's saved diet and allergen rules to the public menu endpoint
    # exactly like the agent/MCP get_menu tool. Anonymous visitors see the full menu.
    ctx = profile_context(user)
    groups: dict[str, list[dict]] = {}
    for dish in dishes:
        if getattr(user, "id", ""):
            decision = safety_service.full_dish_check(
                diet=ctx["diet"],
                profile_allergens=ctx["allergens"],
                dish_veg_type=dish.veg_type,
                dish_jain_friendly=bool(dish.jain_friendly),
                dish_allergens=dish.allergens or [],
            )
            if not decision.allowed:
                continue
        data = dish_to_dict(dish, eta_minutes=eta, restaurant_name=restaurant.name)
        groups.setdefault(dish.category, []).append(data)

    categories = []
    for name in sorted(groups, key=category_sort_key):
        categories.append(
            {
                "id": name.lower().replace(" & ", "-").replace(" ", "-"),
                "name": name,
                "image": media_url("restaurants", restaurant.id),
                "dishes": groups[name],
            }
        )
    return categories
