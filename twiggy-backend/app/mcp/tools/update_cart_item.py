"""User-scoped update_cart_item tool (quantity 0 removes the item)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.user import User
from app.services import cart_service


def update_cart_item(db: Session, user: User, *, item_id: str, quantity: int) -> dict:
    if quantity < 0 or quantity > 10:
        raise NotFoundError("Quantity must be between 0 and 10.", "INVALID_QUANTITY")
    cart = cart_service.update_item(db, user, item_id, quantity)
    removed = quantity == 0
    items = [
        {"itemId": i["id"], "dishId": i["dishId"], "name": i["name"], "price": i["price"], "quantity": i["quantity"]}
        for i in cart["items"]
    ]
    message = "Item removed from your cart." if removed else f"Updated quantity to {quantity}."
    if items and not removed:
        updated = next((i for i in items if i["itemId"] == item_id), None)
        if updated:
            message = f"Updated: {updated['quantity']} × {updated['name']}. New total is ₹{cart['totals']['total']}."
    elif not items:
        message = "Your cart is now empty."
    return {
        "message": message,
        "cart": {
            "restaurantId": cart["restaurantId"],
            "restaurantName": cart["restaurantName"],
            "items": items,
            "totals": cart["totals"],
            "totalQuantity": cart["totalQuantity"],
        },
        "empty": len(items) == 0,
    }
