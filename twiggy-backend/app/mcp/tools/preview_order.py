"""MCP tool: preview_order (uses order_service + confirmation_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.mcp.tools.common import build_confirmation
from app.models.user import User
from app.services import order_service


def preview_order(db: Session, user: User, *, address_id: str | None = None) -> dict:
    preview = order_service.preview_order(db, user, address_id)
    confirmation = build_confirmation(preview)
    extra = ""
    if preview["requiresExtraApproval"]:
        extra = (
            f" This total is above ₹{preview['approvalThreshold']}, so the user must explicitly "
            "approve the extra charge before the order can be placed."
        )
    summary = (
        f"{preview['restaurantName']}: "
        + ", ".join(f"{i['quantity']} × {i['name']}" for i in preview["items"])
        + f". Subtotal ₹{preview['subtotal']}, delivery ₹{preview['deliveryFee']}, taxes ₹{preview['taxes']}"
        + (f", discount −₹{preview['discount']}" if preview["discount"] else "")
        + f". Total ₹{preview['total']}. Deliver to {preview['deliveryAddress']}.{extra}"
    )
    return {
        **preview,
        "confirmation": confirmation,
        "summary": summary,
    }
