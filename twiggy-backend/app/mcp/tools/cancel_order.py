"""MCP tool: cancel_order (uses order_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.user import User
from app.services import order_service


def cancel_order(db: Session, user: User, *, order_id: str | None = None) -> dict:
    if not order_id:
        latest = order_service.list_orders(db, user, limit=1)
        if not latest:
            raise NotFoundError("You have no orders to cancel.", "NO_ORDERS")
        order_id = latest[0]["id"]
    order = order_service.cancel_order(db, user, order_id)
    return {
        "order": order_service.order_summary_for_tool(order),
        "summary": f"Order #{order['orderNumber']} has been cancelled.",
    }
