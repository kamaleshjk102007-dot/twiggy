"""MCP tool: record a user's explicit approval of an order preview."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.user import User
from app.services import order_service


def approve_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    approved_total: int,
    extra_approved_total: int | None = None,
    address_id: str | None = None,
) -> dict:
    return order_service.approve_order(
        db,
        user,
        confirmation_id=confirmation_id,
        approved_total=approved_total,
        extra_approved_total=extra_approved_total,
        address_id=address_id,
        approval_channel="mcp",
    )
