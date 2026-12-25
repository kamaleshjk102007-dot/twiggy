"""MCP tool: track_order (uses order_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.user import User
from app.services import order_service


def track_order(db: Session, user: User, *, order_id: str | None = None) -> dict:
    try:
        order = order_service.track_order(db, user, order_id)
    except AppError:
        raise
    summary_data = order_service.order_summary_for_tool(order)
    status = order["status"].replace("_", " ").lower()
    summary = (
        f"Order #{order['orderNumber']} from {order['restaurantName']} is {status}"
        + (f" and should arrive in about {order['etaMinutes']} minutes." if order["etaMinutes"] else ".")
    )
    return {
        "order": summary_data,
        "tracking": order.get("tracking"),
        "summary": summary,
        "note": "Courier positions are simulated by the backend order simulator, not real GPS.",
    }
