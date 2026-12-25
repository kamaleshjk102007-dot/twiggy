"""MCP tool: place_order (uses order_service + confirmation_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.mcp.tools.common import build_confirmation
from app.models.user import User
from app.services import order_service


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    address_id: str | None = None,
) -> dict:
    order = order_service.create_order(
        db,
        user,
        confirmation_id=confirmation_id,
        address_id=address_id,
    )
    preview_like = {
        "confirmationId": confirmation_id,
        "restaurantName": order["restaurantName"],
        "items": order["items"],
        "subtotal": order["totals"]["subtotal"],
        "deliveryFee": order["totals"]["deliveryFee"],
        "taxes": order["totals"]["taxes"],
        "discount": order["totals"]["discount"],
        "total": order["totals"]["total"],
        "deliveryAddress": order["deliveryAddress"],
        "estimatedArrival": order["placedAt"],
        "requiresExtraApproval": False,
        "approvalThreshold": settings.approval_threshold,
    }
    confirmation = build_confirmation(preview_like, placed_order_id=order["id"])
    summary = (
        f"Order #{order['orderNumber']} placed at {order['restaurantName']}. "
        f"Total ₹{order['totals']['total']}. Estimated delivery in about {order['etaMinutes']} minutes."
    )
    return {
        "order": order,
        "orderSummary": order_service.order_summary_for_tool(order),
        "confirmation": confirmation,
        "summary": summary,
    }
