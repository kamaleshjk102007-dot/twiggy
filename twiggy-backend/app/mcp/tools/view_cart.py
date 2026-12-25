"""MCP tool: view_cart (uses cart_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.user import User
from app.services import cart_service


def view_cart(db: Session, user: User, **_: object) -> dict:
    cart = cart_service.cart_view(db, user)
    items = [
        {
            "itemId": i["id"],
            "dishId": i["dishId"],
            "restaurantId": i["restaurantId"],
            "name": i["name"],
            "price": i["price"],
            "quantity": i["quantity"],
            "isVeg": i["isVeg"],
            "spiceLevel": i["spiceLevel"],
            "allergens": i["allergens"],
        }
        for i in cart["items"]
    ]
    if not items:
        summary = "Your cart is empty."
    else:
        lines = ", ".join(f"{i['quantity']} × {i['name']} (₹{i['price'] * i['quantity']})" for i in items)
        summary = (
            f"Your cart from {cart['restaurantName']}: {lines}. "
            f"Total ₹{cart['totals']['total']} including delivery and taxes."
        )
    return {
        "cartId": cart["id"],
        "restaurantId": cart["restaurantId"],
        "restaurantName": cart["restaurantName"],
        "items": items,
        "totals": cart["totals"],
        "totalQuantity": cart["totalQuantity"],
        "budget": cart.get("budget"),
        "overBudget": cart.get("overBudget", False),
        "empty": len(items) == 0,
        "summary": summary,
    }
