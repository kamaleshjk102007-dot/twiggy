"""MCP tool: add_to_cart (uses cart_service)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.user import User
from app.services import cart_service
from app.utils.constants import normalize_diet


def add_to_cart(db: Session, user: User, *, dish_id: str, quantity: int = 1, budget_cap: int | None = None) -> dict:
    cart = cart_service.add_item(db, user, dish_id, quantity, budget_cap=budget_cap)
    added = next((i for i in cart["items"] if i["dishId"] == dish_id), None)
    message = (
        f"Added {quantity} × {added['name']} to your cart." if added else "Item added to your cart."
    )
    if cart.get("overBudget") and budget_cap is None:
        message += f" Your cart total is ₹{cart['totals']['total']}, above your default budget of ₹{cart['budget']}."
    return {
        "message": message,
        "addedDishId": dish_id,
        "cart": {
            "restaurantId": cart["restaurantId"],
            "restaurantName": cart["restaurantName"],
            "items": [
                {
                    "itemId": i["id"],
                    "dishId": i["dishId"],
                    "name": i["name"],
                    "price": i["price"],
                    "quantity": i["quantity"],
                    "isVeg": i["isVeg"],
                    "spiceLevel": i["spiceLevel"],
                }
                for i in cart["items"]
            ],
            "totals": cart["totals"],
            "totalQuantity": cart["totalQuantity"],
            "budget": cart.get("budget"),
            "overBudget": cart.get("overBudget", False),
        },
    }
