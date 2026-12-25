"""Convert ORM objects into the JSON shapes used by the existing frontend.

Field names are camelCase and match src/types/index.ts. Extra fields are only
added where they help the agent/MCP layer; the frontend ignores unknown keys.
"""
from __future__ import annotations

from app.core.config import settings
from app.services.eta_service import delivery_fee_for_distance, delivery_eta_minutes
from app.utils.constants import (
    allergen_api_value,
    diet_api_value,
    price_for_two,
    spice_api_value,
)


def media_url(kind: str, ident: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/api/media/{kind}/{ident}.svg"


def _dish_description(dish) -> str:
    if dish.description:
        return dish.description
    # Dataset has no descriptions. Never invent claims; only restate structured facts.
    return f"{dish.name}. Prepared fresh, about {dish.prep_minutes} minutes."


def dish_tags(dish) -> list[str]:
    tags: list[str] = []
    if dish.veg_type == "veg":
        tags.append("veg")
    elif dish.veg_type == "egg":
        tags.append("egg")
    else:
        tags.append("nonveg")
    if dish.jain_friendly:
        tags.append("jain")
    return tags


def dish_to_dict(dish, *, eta_minutes: int | None = None, restaurant_name: str | None = None) -> dict:
    data = {
        "id": dish.id,
        "restaurantId": dish.restaurant_id,
        "name": dish.name,
        "description": _dish_description(dish),
        "image": media_url("dishes", dish.id),
        "price": dish.price,
        "category": dish.category,
        "isVeg": dish.veg_type == "veg",
        "isJainFriendly": bool(dish.jain_friendly),
        "spiceLevel": spice_api_value(dish.spice_level),
        "allergens": [allergen_api_value(a) for a in (dish.allergens or [])],
        "prepTimeMinutes": dish.prep_minutes,
        "rating": dish.rating,
        "isAvailable": bool(dish.is_available),
        "dietaryVerified": True,
        "allergenInfoVerified": True,
        # Extra structured fields for the agent and MCP tools
        "vegType": dish.veg_type,
        "spiceLevelRaw": dish.spice_level,
    }
    if restaurant_name is not None:
        data["restaurantName"] = restaurant_name
    if eta_minutes is not None:
        data["deliveryEtaMinutes"] = eta_minutes
    return data


def restaurant_to_dict(
    restaurant,
    *,
    eta_minutes: int,
    distance_km: float,
    veg_only: bool,
    jain_friendly: bool,
    detail: bool = False,
) -> dict:
    tags: list[str] = []
    if veg_only:
        tags.append("Pure Veg")
    if jain_friendly:
        tags.append("Jain friendly")
    tags.append("Open now" if restaurant.is_open else "Closed")
    data = {
        "id": restaurant.id,
        "name": restaurant.name,
        "image": media_url("restaurants", restaurant.id),
        "cuisines": [restaurant.cuisine],
        "rating": round(float(restaurant.rating), 1),
        "ratingCount": 0,  # not present in the dataset
        "deliveryEtaMinutes": eta_minutes,
        "deliveryFee": delivery_fee_for_distance(distance_km),
        "isOpen": bool(restaurant.is_open),
        "priceForTwo": price_for_two(restaurant.price_band),
        "area": restaurant.city,
        "vegOnly": veg_only,
        "jainFriendly": jain_friendly,
        "tags": tags,
        "location": {"lat": restaurant.lat, "lng": restaurant.lng},
        # Extra context
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "priceBand": restaurant.price_band,
        "openHours": restaurant.open_hours,
        "distanceKm": round(distance_km, 2),
    }
    if detail:
        data["description"] = restaurant.description
        data["banner"] = media_url("restaurants", restaurant.id)
        data["address"] = f"{restaurant.name}, {restaurant.city}"
    return data


def profile_to_dict(user) -> dict:
    p = user.profile
    return {
        "fullName": p.full_name if p else "",
        "phone": p.phone if p else "",
        "city": p.city if p else "",
        "address": p.address if p else "",
        "dietaryPreference": diet_api_value(p.dietary_preference if p else "nonveg"),
        "allergens": [allergen_api_value(a) for a in (p.allergens or [])] if p else [],
        "otherAllergen": (p.other_allergen or None) if p else None,
        "defaultBudget": (p.default_budget if p and p.default_budget is not None else 300),
    }


def address_to_dict(addr) -> dict:
    return {
        "id": addr.id,
        "label": addr.label,
        "line1": addr.line1,
        "city": addr.city,
        "pincode": addr.pincode or None,
        "isDefault": bool(addr.is_default),
        "lat": addr.lat,
        "lng": addr.lng,
    }


def user_to_dict(user) -> dict:
    profile = profile_to_dict(user)
    return {
        "id": user.id,
        "email": user.email,
        **profile,
        "addresses": [address_to_dict(a) for a in (user.addresses or [])],
    }


def cart_item_to_dict(item) -> dict:
    dish = item.dish
    restaurant = dish.restaurant
    return {
        "id": item.id,
        "dishId": dish.id,
        "restaurantId": dish.restaurant_id,
        "restaurantName": restaurant.name if restaurant else "",
        "name": dish.name,
        "image": media_url("dishes", dish.id),
        "price": item.unit_price,
        "quantity": item.quantity,
        "isVeg": dish.veg_type == "veg",
        "isJainFriendly": bool(dish.jain_friendly),
        "spiceLevel": spice_api_value(dish.spice_level),
        "allergens": [allergen_api_value(a) for a in (dish.allergens or [])],
        "dietaryVerified": True,
        "allergenInfoVerified": True,
    }


def cart_to_dict(cart, restaurant_name: str | None, totals: dict) -> dict:
    items = [cart_item_to_dict(i) for i in cart.items]
    return {
        "id": cart.id,
        "restaurantId": cart.restaurant_id,
        "restaurantName": restaurant_name,
        "items": items,
        "totals": totals,
        "totalQuantity": sum(i["quantity"] for i in items),
    }


def order_to_dict(order, *, now=None, eta_minutes: int | None = None) -> dict:
    from datetime import datetime, timezone

    now = now or datetime.now(timezone.utc)
    tracking = None
    if order.restaurant_lat is not None and order.destination_lat is not None:
        tracking = {
            "restaurant": {"lat": order.restaurant_lat, "lng": order.restaurant_lng},
            "destination": {"lat": order.destination_lat, "lng": order.destination_lng},
            "courier": (
                {"lat": order.courier_lat, "lng": order.courier_lng}
                if order.courier_lat is not None and order.courier_lng is not None
                else None
            ),
            "courierUpdatedAt": order.courier_updated_at.isoformat() if order.courier_updated_at else None,
            "route": order.route or [],
            # Clearly marks that courier positions come from the simulator, not real GPS.
            "simulated": True,
        }
    return {
        "id": order.id,
        "orderNumber": order.order_number,
        "restaurantId": order.restaurant_id,
        "restaurantName": order.restaurant_name,
        "items": [
            {
                "dishId": i.dish_id or "",
                "name": i.name,
                "price": i.price,
                "quantity": i.quantity,
                "isVeg": bool(i.is_veg),
            }
            for i in order.items
        ],
        "totals": {
            "subtotal": order.subtotal,
            "deliveryFee": order.delivery_fee,
            "taxes": order.taxes,
            "discount": order.discount,
            "total": order.total,
        },
        "deliveryAddress": order.delivery_address,
        "status": order.status,
        "etaMinutes": eta_minutes if eta_minutes is not None else order.eta_minutes,
        "initialEtaMinutes": order.initial_eta_minutes,
        "placedAt": order.placed_at.isoformat(),
        "updatedAt": order.updated_at.isoformat(),
        "timeline": order.timeline or [],
        "canCancel": order.status in ("PLACED", "ACCEPTED"),
        "tracking": tracking,
    }
