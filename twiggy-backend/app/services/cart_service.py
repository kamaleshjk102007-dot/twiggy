"""Cart services. All totals are computed on the server from database prices."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationAppError
from app.models.cart import Cart, CartItem
from app.models.confirmation import OrderConfirmation
from app.models.order_approval import OrderApproval
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import new_uuid
from app.services import safety_service
from app.services.destination import distance_km, resolve_for_user
from app.services.eta_service import delivery_fee_for_distance
from app.utils.constants import normalize_allergens
from app.utils.serializers import cart_to_dict

MAX_ITEM_QUANTITY = 10


def _now() -> datetime:
    return datetime.now(timezone.utc)


def compute_totals(items, distance_km_value: float) -> dict:
    subtotal = sum(int(i.unit_price) * int(i.quantity) for i in items)
    delivery_fee = delivery_fee_for_distance(distance_km_value) if items else 0
    taxes = int(round(subtotal * settings.tax_rate))
    discount = 0
    if subtotal >= settings.discount_threshold:
        discount = min(settings.discount_cap, int(round(subtotal * settings.discount_percent)))
    total = subtotal + delivery_fee + taxes - discount
    return {
        "subtotal": subtotal,
        "deliveryFee": delivery_fee,
        "taxes": taxes,
        "discount": discount,
        "total": total,
    }


def cart_fingerprint(restaurant_id: str | None, items) -> str:
    parts = sorted(f"{i.dish_id}:{i.quantity}:{i.unit_price}" for i in items)
    raw = f"{restaurant_id or ''}|" + "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def invalidate_active_confirmations(db: Session, user_id: str) -> None:
    active_ids = select(OrderConfirmation.id).where(
        OrderConfirmation.user_id == user_id,
        OrderConfirmation.status == "active",
    )
    db.execute(
        update(OrderApproval)
        .where(OrderApproval.confirmation_id.in_(active_ids), OrderApproval.status == "active")
        .values(status="invalidated")
    )
    db.execute(
        update(OrderConfirmation)
        .where(OrderConfirmation.user_id == user_id, OrderConfirmation.status == "active")
        .values(status="invalidated")
    )


def get_or_create_cart(db: Session, user_id: str, *, lock: bool = False) -> Cart:
    stmt = select(Cart).where(Cart.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    cart = db.execute(stmt).scalar_one_or_none()
    if cart is None:
        db.execute(
            pg_insert(Cart)
            .values(id=new_uuid(), user_id=user_id)
            .on_conflict_do_nothing(index_elements=[Cart.user_id])
        )
        db.flush()
        stmt = select(Cart).where(Cart.user_id == user_id)
        if lock:
            stmt = stmt.with_for_update()
        cart = db.execute(stmt).scalar_one()
    return cart


def load_cart(db: Session, user_id: str) -> Cart:
    """Cart with items, dishes and restaurants loaded."""
    cart = get_or_create_cart(db, user_id)
    db.refresh(cart)
    return db.execute(
        select(Cart)
        .options(
            selectinload(Cart.items)
            .selectinload(CartItem.dish)
            .selectinload(Dish.restaurant),
        )
        .where(Cart.id == cart.id)
    ).scalar_one()


def _distance_for_cart(user, restaurant) -> float:
    if restaurant is None:
        return 0.0
    dest = resolve_for_user(user)
    return distance_km(dest, restaurant)


def cart_view(db: Session, user) -> dict:
    """Serialized cart + context used by the API and the agent tools."""
    cart = load_cart(db, user.id)
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    if not cart.items:
        cart.restaurant_id = None
    distance = _distance_for_cart(user, restaurant) if cart.items else 0.0
    totals = compute_totals(cart.items, distance)
    data = cart_to_dict(cart, restaurant.name if restaurant else None, totals)
    profile = user.profile
    default_budget = (profile.default_budget if profile else None)
    effective_budget = default_budget
    if cart.budget_cap is not None and (effective_budget is None or cart.budget_cap < effective_budget):
        effective_budget = cart.budget_cap
    data["budget"] = default_budget
    data["budgetCap"] = cart.budget_cap
    data["overBudget"] = bool(effective_budget is not None and totals["total"] > effective_budget)
    if cart.items:
        db.commit()  # persist restaurant_id reset / ensure cart row exists
    else:
        db.commit()
    return data


def _load_dish_and_restaurant(db: Session, dish_id: str) -> tuple[Dish, Restaurant]:
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise NotFoundError("Dish not found.", "DISH_NOT_FOUND")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise NotFoundError("Restaurant not found.", "RESTAURANT_NOT_FOUND")
    return dish, restaurant


def _enforce_dish_safety(user, dish: Dish) -> None:
    profile = user.profile
    diet = profile.dietary_preference if profile else "nonveg"
    allergens = profile.allergens if profile else []
    decision = safety_service.full_dish_check(
        diet=diet,
        profile_allergens=allergens,
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=bool(dish.jain_friendly),
        dish_allergens=dish.allergens or [],
    )
    if not decision.allowed:
        raise ConflictError(decision.reason, decision.code)


def _reload_cart(db: Session, cart_id: str) -> Cart:
    db.expire_all()
    return db.execute(
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.dish).selectinload(Dish.restaurant))
        .where(Cart.id == cart_id)
    ).scalar_one()


def add_item(
    db: Session,
    user,
    dish_id: str,
    quantity: int = 1,
    *,
    budget_cap: int | None = None,
) -> dict:
    if not dish_id:
        raise ValidationAppError("dishId is required.")
    if not isinstance(quantity, int) or quantity < 1:
        raise ValidationAppError("Quantity must be at least 1.")
    if quantity > MAX_ITEM_QUANTITY:
        raise ValidationAppError(f"Quantity must be between 1 and {MAX_ITEM_QUANTITY}.")

    dish, restaurant = _load_dish_and_restaurant(db, dish_id)
    if not restaurant.is_open:
        raise ConflictError("This restaurant is closed right now.", "RESTAURANT_CLOSED")
    if not dish.is_available:
        raise ConflictError("This dish is not available right now.", "DISH_UNAVAILABLE")
    _enforce_dish_safety(user, dish)

    cart = get_or_create_cart(db, user.id, lock=True)
    # Persist any explicitly provided budget cap so later turns enforce it even if
    # the caller (LLM) forgets to pass budgetCap again.
    if budget_cap is not None:
        cart.budget_cap = int(budget_cap)
    effective_cap = budget_cap if budget_cap is not None else cart.budget_cap
    existing_items = list(db.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all())
    if existing_items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
        other = db.get(Restaurant, cart.restaurant_id)
        raise ConflictError(
            f"Your cart has items from {other.name if other else 'another restaurant'}. "
            f"Clear the cart to order from {restaurant.name}.",
            "CART_CONFLICT",
        )

    existing = next((i for i in existing_items if i.dish_id == dish.id), None)
    if existing is not None:
        existing.quantity = min(MAX_ITEM_QUANTITY, existing.quantity + quantity)
        existing.unit_price = dish.price
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=min(MAX_ITEM_QUANTITY, quantity),
                unit_price=dish.price,
            )
        )
    cart.restaurant_id = restaurant.id
    cart.updated_at = _now()
    db.flush()

    invalidate_active_confirmations(db, user.id)
    if effective_cap is not None:
        items = list(db.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all())
        totals = compute_totals(items, _distance_for_cart(user, restaurant))
        if totals["total"] > effective_cap:
            db.rollback()
            raise ConflictError(
                f"That would make your order ₹{totals['total']}, above your budget of ₹{effective_cap}.",
                "BUDGET_EXCEEDED",
            )

    cart_id = cart.id
    db.commit()
    return _serialize_after_change(db, user, cart_id)


def update_item(db: Session, user, item_id: str, quantity: int) -> dict:
    if not isinstance(quantity, int) or quantity < 0:
        raise ValidationAppError("Quantity must be between 1 and 10.")
    if quantity > MAX_ITEM_QUANTITY:
        raise ValidationAppError(f"Quantity must be between 1 and {MAX_ITEM_QUANTITY}.")

    cart = get_or_create_cart(db, user.id, lock=True)
    item = db.execute(
        select(CartItem).where(CartItem.id == item_id, CartItem.cart_id == cart.id)
    ).scalar_one_or_none()
    if item is None:
        # Never reveal items that belong to another user
        raise NotFoundError("Cart item not found.", "CART_ITEM_NOT_FOUND")

    if quantity == 0:
        db.execute(delete(CartItem).where(CartItem.id == item.id))
    else:
        dish, restaurant = _load_dish_and_restaurant(db, item.dish_id)
        if not restaurant.is_open:
            raise ConflictError("This restaurant is closed right now.", "RESTAURANT_CLOSED")
        if not dish.is_available:
            raise ConflictError("This dish is not available right now.", "DISH_UNAVAILABLE")
        _enforce_dish_safety(user, dish)
        item.quantity = quantity
        item.unit_price = dish.price
        item.updated_at = _now()
    cart.updated_at = _now()
    db.flush()

    remaining = list(db.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all())
    if not remaining:
        cart.restaurant_id = None
    invalidate_active_confirmations(db, user.id)
    if remaining and cart.budget_cap is not None:
        totals = compute_totals(remaining, _distance_for_cart(user, db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None))
        if totals["total"] > cart.budget_cap:
            db.rollback()
            raise ConflictError(
                f"That would make your order ₹{totals['total']}, above your budget of ₹{cart.budget_cap}.",
                "BUDGET_EXCEEDED",
            )
    cart_id = cart.id
    db.commit()
    return _serialize_after_change(db, user, cart_id)


def remove_item(db: Session, user, item_id: str) -> dict:
    cart = get_or_create_cart(db, user.id, lock=True)
    item = db.execute(
        select(CartItem).where(CartItem.id == item_id, CartItem.cart_id == cart.id)
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Cart item not found.", "CART_ITEM_NOT_FOUND")
    db.execute(delete(CartItem).where(CartItem.id == item.id))
    cart.updated_at = _now()
    db.flush()
    remaining = list(db.execute(select(CartItem).where(CartItem.cart_id == cart.id)).scalars().all())
    if not remaining:
        cart.restaurant_id = None
    invalidate_active_confirmations(db, user.id)
    cart_id = cart.id
    db.commit()
    return _serialize_after_change(db, user, cart_id)


def clear_cart(db: Session, user) -> None:
    cart = get_or_create_cart(db, user.id, lock=True)
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.updated_at = _now()
    invalidate_active_confirmations(db, user.id)


def _serialize_after_change(db: Session, user, cart_id: str) -> dict:
    cart = _reload_cart(db, cart_id)
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    distance = _distance_for_cart(user, restaurant) if cart.items else 0.0
    totals = compute_totals(cart.items, distance)
    data = cart_to_dict(cart, restaurant.name if restaurant else None, totals)
    profile = user.profile
    default_budget = profile.default_budget if profile else None
    effective_budget = default_budget
    if cart.budget_cap is not None and (effective_budget is None or cart.budget_cap < effective_budget):
        effective_budget = cart.budget_cap
    data["budget"] = default_budget
    data["budgetCap"] = cart.budget_cap
    data["overBudget"] = bool(effective_budget is not None and totals["total"] > effective_budget)
    return data


def safety_report_for_cart(user, items) -> dict:
    """Summary of allergen/diet flags currently in the cart (used by preview)."""
    profile = user.profile
    allergens = normalize_allergens(profile.allergens if profile else [])
    return {"diet": profile.dietary_preference if profile else "nonveg", "allergens": allergens}
