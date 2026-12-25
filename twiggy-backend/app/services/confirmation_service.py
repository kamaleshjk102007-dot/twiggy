"""Secure order confirmation tokens.

Properties:
- Cryptographically random (256 bits from secrets.token_urlsafe).
- Only a SHA-256 hash is stored in the database.
- Bound to one user, one cart fingerprint (restaurant + dish ids + quantities
  + prices) and the calculated total.
- Expires after CONFIRMATION_TTL_MINUTES.
- Single use: marked used inside the order-creation transaction.
- Invalidated when the cart changes (cart_service invalidates active rows).
- A confirmation belonging to another user is rejected.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.models.confirmation import OrderConfirmation
from app.models.order_approval import OrderApproval
from app.models.user import new_uuid

CONFIRMATION_PREFIX = "cfm_"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_confirmation(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def invalidate_active(db: Session, user_id: str) -> None:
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


def create_confirmation(
    db: Session,
    *,
    user_id: str,
    restaurant_id: str | None,
    cart_fingerprint: str,
    cart_id: str | None,
    address_id: str | None,
    address_fingerprint: str,
    totals: dict,
    requires_extra_approval: bool,
) -> str:
    """Create a fresh confirmation and return the raw id (shown once)."""
    invalidate_active(db, user_id)
    raw = CONFIRMATION_PREFIX + secrets.token_urlsafe(32)
    row = OrderConfirmation(
        id=new_uuid(),
        confirmation_hash=hash_confirmation(raw),
        user_id=user_id,
        restaurant_id=restaurant_id,
        cart_fingerprint=cart_fingerprint,
        cart_id=cart_id,
        address_id=address_id,
        address_fingerprint=address_fingerprint,
        subtotal=int(totals["subtotal"]),
        delivery_fee=int(totals["deliveryFee"]),
        taxes=int(totals["taxes"]),
        discount=int(totals["discount"]),
        total=int(totals["total"]),
        requires_extra_approval=bool(requires_extra_approval),
        status="active",
        expires_at=_now() + timedelta(minutes=settings.confirmation_ttl_minutes),
    )
    db.add(row)
    db.flush()
    return raw


def preview_lookup(db: Session, user_id: str, raw: str | None) -> OrderConfirmation | None:
    """Read-only lookup for display. Returns only active, non-expired rows for this user."""
    if not raw:
        return None
    row = db.execute(
        select(OrderConfirmation).where(
            OrderConfirmation.confirmation_hash == hash_confirmation(raw),
            OrderConfirmation.user_id == user_id,
        )
    ).scalar_one_or_none()
    if row is None or row.status != "active" or row.expires_at <= _now():
        return None
    return row


def lock_confirmation(
    db: Session,
    *,
    user_id: str,
    raw: str | None,
) -> OrderConfirmation:
    """Lock a user's confirmation and validate its state and expiry."""
    if not raw or not isinstance(raw, str) or not raw.strip():
        raise AppError("A confirmation ID is required to place an order.", 400, "MISSING_CONFIRMATION")
    raw = raw.strip()
    token_hash = hash_confirmation(raw)

    row = db.execute(
        select(OrderConfirmation).where(OrderConfirmation.confirmation_hash == token_hash).with_for_update()
    ).scalar_one_or_none()

    # Unknown token and token from another user get the same response
    if row is None or not hmac.compare_digest(row.user_id, user_id):
        raise AppError(
            "This confirmation is invalid. Please review your order again.",
            409,
            "INVALID_CONFIRMATION",
        )

    if row.status == "used":
        raise AppError(
            "This confirmation has already been used to place an order.",
            409,
            "CONFIRMATION_USED",
        )
    if row.status == "expired" or row.expires_at <= _now():
        if row.status == "active":
            row.status = "expired"
        raise AppError(
            "This confirmation has expired. Please review your order again.",
            409,
            "EXPIRED_CONFIRMATION",
        )
    if row.status == "invalidated":
        raise AppError(
            "Your cart changed after the preview. Please review it again.",
            409,
            "CART_CHANGED",
        )
    if row.status != "active":
        raise AppError("This confirmation cannot be used.", 409, "INVALID_CONFIRMATION")

    return row


def validate_snapshot(
    row: OrderConfirmation,
    *,
    cart_id: str,
    restaurant_id: str,
    cart_fingerprint: str,
    address_id: str | None,
    address_fingerprint: str,
    totals: dict,
    requires_extra_approval: bool,
) -> None:
    """Ensure the current database state still matches the preview exactly."""
    if (
        row.cart_id != cart_id
        or row.restaurant_id != restaurant_id
        or not hmac.compare_digest(row.cart_fingerprint, cart_fingerprint)
    ):
        raise AppError(
            "Your cart changed after the preview. Please review it again.",
            409,
            "CART_CHANGED",
        )
    if row.address_id != address_id or not row.address_fingerprint or not hmac.compare_digest(
        row.address_fingerprint, address_fingerprint
    ):
        raise AppError(
            "Your delivery address changed after the preview. Please review the order again.",
            409,
            "ADDRESS_CHANGED",
        )
    expected = {
        "subtotal": row.subtotal,
        "deliveryFee": row.delivery_fee,
        "taxes": row.taxes,
        "discount": row.discount,
        "total": row.total,
    }
    if any(int(expected[key]) != int(totals[key]) for key in expected):
        raise AppError(
            "The order total changed after the preview. Please review it again.",
            409,
            "CONFIRMATION_MISMATCH",
        )
    if row.requires_extra_approval is not bool(requires_extra_approval):
        raise AppError(
            "The order approval threshold changed after the preview. Please review it again.",
            409,
            "CONFIRMATION_MISMATCH",
        )


def record_approval(
    db: Session,
    *,
    confirmation: OrderConfirmation,
    approved_total: int,
    extra_approved_total: int | None,
    approval_channel: str,
) -> OrderApproval:
    """Persist an explicit approval for a validated, current preview."""
    if int(approved_total) != int(confirmation.total):
        raise AppError(
            "The approved total does not match the preview. Please review the bill again.",
            409,
            "APPROVAL_TOTAL_MISMATCH",
        )
    if confirmation.requires_extra_approval:
        if extra_approved_total is None or int(extra_approved_total) != int(confirmation.total):
            raise AppError(
                f"Orders above ₹{settings.approval_threshold} need separate approval for the full total.",
                400,
                "EXTRA_APPROVAL_REQUIRED",
            )
    elif extra_approved_total is not None:
        raise AppError("Extra charge approval is not required for this order.", 400, "UNEXPECTED_EXTRA_APPROVAL")

    existing = db.execute(
        select(OrderApproval)
        .where(OrderApproval.confirmation_id == confirmation.id)
        .with_for_update()
    ).scalar_one_or_none()
    if existing is not None:
        if existing.status == "active" and existing.expires_at > _now():
            return existing
        raise AppError("This order approval can no longer be used.", 409, "ORDER_APPROVAL_INVALID")

    row = OrderApproval(
        id=new_uuid(),
        confirmation_id=confirmation.id,
        user_id=confirmation.user_id,
        cart_id=confirmation.cart_id or "",
        restaurant_id=confirmation.restaurant_id or "",
        cart_fingerprint=confirmation.cart_fingerprint,
        address_id=confirmation.address_id,
        address_fingerprint=confirmation.address_fingerprint or "",
        subtotal=confirmation.subtotal,
        delivery_fee=confirmation.delivery_fee,
        taxes=confirmation.taxes,
        discount=confirmation.discount,
        total=confirmation.total,
        extra_charge_approved=extra_approved_total is not None,
        approval_channel=approval_channel,
        status="active",
        approved_at=_now(),
        expires_at=confirmation.expires_at,
    )
    db.add(row)
    db.flush()
    return row


def lock_and_validate_approval(
    db: Session,
    *,
    confirmation: OrderConfirmation,
    cart_id: str,
    restaurant_id: str,
    cart_fingerprint: str,
    address_id: str | None,
    address_fingerprint: str,
    totals: dict,
    requires_extra_approval: bool,
) -> OrderApproval:
    validate_snapshot(
        confirmation,
        cart_id=cart_id,
        restaurant_id=restaurant_id,
        cart_fingerprint=cart_fingerprint,
        address_id=address_id,
        address_fingerprint=address_fingerprint,
        totals=totals,
        requires_extra_approval=requires_extra_approval,
    )
    row = db.execute(
        select(OrderApproval)
        .where(OrderApproval.confirmation_id == confirmation.id, OrderApproval.user_id == confirmation.user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise AppError(
            "Approve the final order preview before placing the order.",
            409,
            "ORDER_APPROVAL_REQUIRED",
        )
    if row.status == "consumed":
        raise AppError("This order approval has already been used.", 409, "ORDER_APPROVAL_USED")
    if row.status != "active" or row.expires_at <= _now():
        if row.status == "active":
            row.status = "expired"
        raise AppError("This order approval has expired. Review the order again.", 409, "ORDER_APPROVAL_EXPIRED")
    approval_snapshot = (
        row.cart_id == cart_id
        and row.restaurant_id == restaurant_id
        and row.address_id == address_id
        and hmac.compare_digest(row.cart_fingerprint, cart_fingerprint)
        and hmac.compare_digest(row.address_fingerprint, address_fingerprint)
        and row.subtotal == int(totals["subtotal"])
        and row.delivery_fee == int(totals["deliveryFee"])
        and row.taxes == int(totals["taxes"])
        and row.discount == int(totals["discount"])
        and row.total == int(totals["total"])
    )
    if not approval_snapshot:
        raise AppError("The approved order changed. Review it and approve again.", 409, "ORDER_APPROVAL_MISMATCH")
    if requires_extra_approval and not row.extra_charge_approved:
        raise AppError(
            f"Orders above ₹{settings.approval_threshold} need separate approval for the full total.",
            400,
            "EXTRA_APPROVAL_REQUIRED",
        )
    return row


def mark_used(row: OrderConfirmation, order_id: str, now: datetime | None = None) -> None:
    row.status = "used"
    row.used_at = now or _now()
    row.order_id = order_id


def mark_approval_used(row: OrderApproval, order_id: str, now: datetime | None = None) -> None:
    row.status = "consumed"
    row.consumed_at = now or _now()
    row.order_id = order_id
