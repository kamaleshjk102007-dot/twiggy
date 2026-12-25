"""Order endpoints (all require an authenticated user)."""
from __future__ import annotations

from fastapi import APIRouter, status

from app.core.dependencies import CurrentUser, DbSession
from app.schemas.order import CancelOrderRequest, CreateOrderRequest, OrderApprovalRequest, OrderPreviewRequest
from app.services import order_service

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview")
def preview_order(payload: OrderPreviewRequest | None = None, user: CurrentUser = None, db: DbSession = None):
    address_id = payload.addressId if payload else None
    return order_service.preview_order(db, user, address_id)


@router.post("/approve")
def approve_order(payload: OrderApprovalRequest, user: CurrentUser, db: DbSession):
    """Record the authenticated user's explicit approval for a shown preview."""
    return order_service.approve_order(
        db,
        user,
        confirmation_id=payload.confirmationId,
        approved_total=payload.approvedTotal,
        extra_approved_total=payload.extraApprovedTotal,
        address_id=payload.addressId,
        approval_channel="website",
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_order(payload: CreateOrderRequest, user: CurrentUser, db: DbSession):
    return order_service.create_order(
        db,
        user,
        confirmation_id=payload.confirmationId,
        address_id=payload.addressId,
    )


@router.get("")
def list_orders(user: CurrentUser, db: DbSession):
    return order_service.list_orders(db, user)


@router.get("/{order_id}")
def get_order(order_id: str, user: CurrentUser, db: DbSession):
    return order_service.get_order(db, user, order_id)


@router.post("/{order_id}/cancel")
def cancel_order(order_id: str, user: CurrentUser, db: DbSession, payload: CancelOrderRequest | None = None):
    return order_service.cancel_order(db, user, order_id)
