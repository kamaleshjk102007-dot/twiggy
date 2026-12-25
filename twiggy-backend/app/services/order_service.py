"""Order preview, creation, listing, detail and cancellation services."""
from __future__ import annotations

import math
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationAppError
from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.order import Order, OrderItem
from app.models.payment import Payment
from app.models.restaurant import Restaurant
from app.models.user import new_uuid
from app.services import cart_service, confirmation_service, safety_service
from app.services.audit_service import audit
from app.services.destination import (
    Destination,
    destination_from_address,
    distance_km,
    select_address,
)
from app.services.eta_service import delivery_eta_minutes, travel_minutes
from app.services.geo_service import fetch_route
from app.utils.serializers import order_to_dict
from app.workers.order_simulator import advance_order


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_cart_items(db: Session, user, *, lock: bool = False) -> tuple[Cart, list[CartItem]]:
    cart = cart_service.get_or_create_cart(db, user.id, lock=lock)
    items = list(
        db.execute(
            select(CartItem)
            .options(selectinload(CartItem.dish).selectinload(Dish.restaurant))
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.created_at, CartItem.id)
        )
        .scalars()
        .all()
    )
    return cart, items


def _verify_items(items: list[CartItem], user) -> Restaurant:
    """Re-check every cart line against live restaurant/dish data and profile safety."""
    if not items:
        raise AppError("Your cart is empty.", 400, "EMPTY_CART")
    restaurant = items[0].dish.restaurant
    profile = user.profile
    diet = profile.dietary_preference if profile else "nonveg"
    allergens = profile.allergens if profile else []
    for item in items:
        dish = item.dish
        if dish.restaurant_id != restaurant.id:
            raise ConflictError("Your cart has items from different restaurants.", "CART_CONFLICT")
        if not dish.is_available:
            raise ConflictError(f"{dish.name} is not available right now.", "DISH_UNAVAILABLE")
        decision = safety_service.full_dish_check(
            diet=diet,
            profile_allergens=allergens,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=bool(dish.jain_friendly),
            dish_allergens=dish.allergens or [],
        )
        if not decision.allowed:
            raise ConflictError(f"{dish.name}: {decision.reason}", "SAFETY_VIOLATION")
    if not restaurant.is_open:
        raise ConflictError("This restaurant is closed right now.", "RESTAURANT_CLOSED")
    return restaurant


def _order_eta(items: list[CartItem], restaurant: Restaurant, dest: Destination) -> int:
    prep = max((i.dish.prep_minutes for i in items), default=20)
    dist = distance_km(dest, restaurant)
    return delivery_eta_minutes(int(prep), dist)


def _resolve_destination(db: Session, user, address_id: str | None) -> Destination:
    profile = user.profile
    fallback_city = profile.city if profile else ""
    if address_id:
        address = select_address(user, address_id)
        if address is None:
            raise NotFoundError("Address not found.", "ADDRESS_NOT_FOUND")
        return destination_from_address(address, fallback_city)
    address = select_address(user)
    if address is None:
        raise AppError(
            "Add a delivery address in your profile before previewing or placing an order.",
            400,
            "ADDRESS_REQUIRED",
        )
    return destination_from_address(address, fallback_city)


def _destination_fingerprint(dest: Destination) -> str:
    snapshot = {
        "addressId": dest.address_id,
        "addressText": dest.address_text,
        "city": dest.city,
        "lat": dest.lat,
        "lng": dest.lng,
    }
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _current_order_snapshot(db: Session, user, address_id: str | None, *, lock: bool):
    cart, items = _load_cart_items(db, user, lock=lock)
    restaurant = _verify_items(items, user)
    dest = _resolve_destination(db, user, address_id)
    totals = cart_service.compute_totals(items, distance_km(dest, restaurant))
    return {
        "cart": cart,
        "items": items,
        "restaurant": restaurant,
        "destination": dest,
        "totals": totals,
        "requires_extra": totals["total"] > settings.approval_threshold,
        "cart_fingerprint": cart_service.cart_fingerprint(restaurant.id, items),
        "address_fingerprint": _destination_fingerprint(dest),
    }


def preview_order(db: Session, user, address_id: str | None = None) -> dict:
    cart, items = _load_cart_items(db, user)
    if not items:
        db.rollback()
        raise AppError("Your cart is empty.", 400, "EMPTY_CART")
    restaurant = _verify_items(items, user)
    dest = _resolve_destination(db, user, address_id)
    dist = distance_km(dest, restaurant)
    totals = cart_service.compute_totals(items, dist)
    eta = _order_eta(items, restaurant, dest)
    requires_extra = totals["total"] > settings.approval_threshold
    fingerprint = cart_service.cart_fingerprint(restaurant.id, items)
    raw_confirmation = confirmation_service.create_confirmation(
        db,
        user_id=user.id,
        restaurant_id=restaurant.id,
        cart_fingerprint=fingerprint,
        cart_id=cart.id,
        address_id=dest.address_id,
        address_fingerprint=_destination_fingerprint(dest),
        totals=totals,
        requires_extra_approval=requires_extra,
    )
    db.commit()
    return {
        **totals,
        "items": [
            {
                "dishId": i.dish_id,
                "name": i.dish.name,
                "price": i.unit_price,
                "quantity": i.quantity,
                "isVeg": i.dish.veg_type == "veg",
            }
            for i in items
        ],
        "restaurantId": restaurant.id,
        "restaurantName": restaurant.name,
        "addressId": dest.address_id,
        "deliveryAddress": dest.address_text,
        "estimatedArrival": (_now() + timedelta(minutes=eta)).isoformat(),
        "etaMinutes": eta,
        "requiresExtraApproval": requires_extra,
        "approvalThreshold": settings.approval_threshold,
        "confirmationId": raw_confirmation,
    }


def approve_order(
    db: Session,
    user,
    *,
    confirmation_id: str | None,
    approved_total: int,
    extra_approved_total: int | None = None,
    address_id: str | None = None,
    approval_channel: str = "website",
) -> dict:
    """Record explicit user approval against a fresh server-computed snapshot."""
    try:
        snapshot = _current_order_snapshot(db, user, address_id, lock=True)
        confirmation = confirmation_service.lock_confirmation(
            db,
            user_id=user.id,
            raw=confirmation_id,
        )
        confirmation_service.validate_snapshot(
            confirmation,
            cart_id=snapshot["cart"].id,
            restaurant_id=snapshot["restaurant"].id,
            cart_fingerprint=snapshot["cart_fingerprint"],
            address_id=snapshot["destination"].address_id,
            address_fingerprint=snapshot["address_fingerprint"],
            totals=snapshot["totals"],
            requires_extra_approval=snapshot["requires_extra"],
        )
        approval = confirmation_service.record_approval(
            db,
            confirmation=confirmation,
            approved_total=approved_total,
            extra_approved_total=extra_approved_total,
            approval_channel=approval_channel,
        )
        audit(
            db,
            action="order.approved",
            entity_type="order_confirmation",
            entity_id=confirmation.id,
            user_id=user.id,
            meta={
                "total": approval.total,
                "extraChargeApproved": approval.extra_charge_approved,
                "channel": approval.approval_channel,
            },
        )
        db.commit()
        return {
            "confirmationId": confirmation_id,
            "approvedAt": approval.approved_at.isoformat(),
            "total": approval.total,
            "extraChargeApproved": approval.extra_charge_approved,
            "expiresAt": approval.expires_at.isoformat(),
            "status": approval.status,
        }
    except AppError:
        db.rollback()
        raise


def _generate_order_number(db: Session) -> str:
    for _ in range(10):
        candidate = f"TWG{secrets.randbelow(900000) + 100000}"
        exists = db.execute(select(Order.id).where(Order.order_number == candidate)).first()
        if not exists:
            return candidate
    raise AppError("Could not create an order number. Please try again.", 500, "ORDER_NUMBER_FAILED")


def create_order(
    db: Session,
    user,
    *,
    confirmation_id: str | None,
    address_id: str | None = None,
) -> dict:
    if not confirmation_id or not str(confirmation_id).strip():
        raise AppError("A confirmation ID is required to place an order.", 400, "MISSING_CONFIRMATION")

    try:
        snapshot = _current_order_snapshot(db, user, address_id, lock=True)
        cart = snapshot["cart"]
        items = snapshot["items"]
        restaurant = snapshot["restaurant"]
        dest = snapshot["destination"]
        totals = snapshot["totals"]
        requires_extra = snapshot["requires_extra"]

        confirmation = confirmation_service.lock_confirmation(
            db,
            user_id=user.id,
            raw=confirmation_id,
        )
        approval = confirmation_service.lock_and_validate_approval(
            db,
            confirmation=confirmation,
            cart_id=cart.id,
            restaurant_id=restaurant.id,
            cart_fingerprint=snapshot["cart_fingerprint"],
            address_id=dest.address_id,
            address_fingerprint=snapshot["address_fingerprint"],
            totals=totals,
            requires_extra_approval=requires_extra,
        )

        now = _now()
        eta = _order_eta(items, restaurant, dest)
        origin = (restaurant.lat, restaurant.lng)
        route: list[dict] = []
        if dest.lat is not None and dest.lng is not None:
            route = fetch_route(origin, (dest.lat, dest.lng))

        address_text = dest.address_text or f"{dest.city or restaurant.city}"
        order = Order(
            id=new_uuid(),
            order_number=_generate_order_number(db),
            user_id=user.id,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            status="PLACED",
            subtotal=totals["subtotal"],
            delivery_fee=totals["deliveryFee"],
            taxes=totals["taxes"],
            discount=totals["discount"],
            total=totals["total"],
            eta_minutes=eta,
            initial_eta_minutes=eta,
            delivery_address=address_text,
            delivery_address_id=dest.address_id,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            destination_lat=dest.lat,
            destination_lng=dest.lng,
            route=route,
            courier_lat=None,
            courier_lng=None,
            courier_updated_at=None,
            courier_simulated=True,
            timeline=[{"status": "PLACED", "at": now.isoformat(), "note": "Order placed."}],
            placed_at=now,
            updated_at=now,
        )
        order.items = [
            OrderItem(
                dish_id=i.dish_id,
                name=i.dish.name,
                price=i.unit_price,
                quantity=i.quantity,
                is_veg=i.dish.veg_type == "veg",
            )
            for i in items
        ]
        db.add(order)
        db.flush()

        # Payment record only. No gateway is integrated; status stays PENDING.
        db.add(
            Payment(
                order_id=order.id,
                amount=order.total,
                currency="INR",
                method="cash_on_delivery",
                gateway_reference=None,
                status="PENDING",
            )
        )

        confirmation_service.mark_used(confirmation, order.id, now)
        confirmation_service.mark_approval_used(approval, order.id, now)

        # Empty the cart (inside the same transaction)
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        cart.updated_at = now

        audit(
            db,
            action="order.placed",
            entity_type="order",
            entity_id=order.id,
            user_id=user.id,
            meta={
                "orderNumber": order.order_number,
                "restaurantId": restaurant.id,
                "total": order.total,
                "itemCount": len(items),
                "extraApproved": bool(approval.extra_charge_approved),
            },
        )
        db.commit()
        return order_to_dict(order, now=now, eta_minutes=eta)
    except AppError as exc:
        # Keep the expired-state transition, undo everything else
        if exc.code == "EXPIRED_CONFIRMATION":
            db.commit()
        else:
            db.rollback()
        raise


def _load_owned_order(db: Session, user_id: str, order_id: str, *, lock: bool = False) -> Order:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.user_id == user_id)
    )
    if lock:
        stmt = stmt.with_for_update()
    order = db.execute(stmt).scalar_one_or_none()
    if order is None:
        # Same response whether the order is missing or belongs to someone else
        raise NotFoundError("Order not found.", "ORDER_NOT_FOUND")
    return order


def get_order(db: Session, user, order_id: str) -> dict:
    order = _load_owned_order(db, user.id, order_id)
    now = _now()
    if advance_order(order, now):
        db.commit()
    return order_to_dict(order, now=now)


def list_orders(db: Session, user, limit: int = 50) -> list[dict]:
    orders = list(
        db.execute(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user.id)
            .order_by(Order.placed_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    now = _now()
    changed = False
    for order in orders:
        if advance_order(order, now):
            changed = True
    if changed:
        db.commit()
    return [order_to_dict(o, now=now) for o in orders]


def track_order(db: Session, user, order_id: str | None = None) -> dict:
    """Track one order (defaults to the most recent)."""
    if order_id:
        return get_order(db, user, order_id)
    orders = list_orders(db, user, limit=1)
    if not orders:
        raise NotFoundError("You have no orders yet.", "NO_ORDERS")
    return orders[0]


def cancel_order(db: Session, user, order_id: str) -> dict:
    try:
        order = _load_owned_order(db, user.id, order_id, lock=True)
        now = _now()
        if order.status == "CANCELLED":
            raise ConflictError("This order has already been cancelled.", "NOT_CANCELLABLE")
        if order.status not in ("PLACED", "ACCEPTED"):
            raise ConflictError(
                "This order can no longer be cancelled. It is already being prepared or on its way.",
                "NOT_CANCELLABLE",
            )
        order.status = "CANCELLED"
        order.cancelled_at = now
        order.updated_at = now
        order.eta_minutes = 0
        timeline = list(order.timeline or [])
        timeline.append({"status": "CANCELLED", "at": now.isoformat(), "note": "Order cancelled."})
        order.timeline = timeline
        audit(
            db,
            action="order.cancelled",
            entity_type="order",
            entity_id=order.id,
            user_id=user.id,
            meta={"orderNumber": order.order_number},
        )
        db.commit()
        return order_to_dict(order, now=now, eta_minutes=0)
    except AppError:
        db.rollback()
        raise


def order_summary_for_tool(order_dict: dict) -> dict:
    """Compact tracking payload for MCP / agent tool results."""
    tracking = order_dict.get("tracking") or {}
    return {
        "orderId": order_dict["id"],
        "orderNumber": order_dict["orderNumber"],
        "restaurantName": order_dict["restaurantName"],
        "status": order_dict["status"],
        "etaMinutes": order_dict["etaMinutes"],
        "initialEtaMinutes": order_dict.get("initialEtaMinutes"),
        "total": order_dict["totals"]["total"],
        "itemCount": sum(i["quantity"] for i in order_dict["items"]),
        "canCancel": order_dict["canCancel"],
        "placedAt": order_dict["placedAt"],
        "timeline": order_dict["timeline"],
        "courier": tracking.get("courier"),
        "courierSimulated": True if tracking else None,
        "routePoints": len(tracking.get("route") or []),
    }


def count_orders(db: Session) -> int:
    return int(db.execute(select(func.count(Order.id))).scalar_one())
