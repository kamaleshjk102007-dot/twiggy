"""Cart endpoints (all require an authenticated user)."""
from __future__ import annotations

from fastapi import APIRouter, status

from app.core.dependencies import CurrentUser, DbSession
from app.schemas.cart import AddCartItemRequest, UpdateCartItemRequest
from app.services import cart_service

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("")
def get_cart(user: CurrentUser, db: DbSession):
    return cart_service.cart_view(db, user)


@router.post("/items", status_code=status.HTTP_201_CREATED)
def add_item(payload: AddCartItemRequest, user: CurrentUser, db: DbSession):
    return cart_service.add_item(db, user, payload.dishId, payload.quantity, budget_cap=payload.budgetCap)


@router.patch("/items/{item_id}")
def update_item(item_id: str, payload: UpdateCartItemRequest, user: CurrentUser, db: DbSession):
    return cart_service.update_item(db, user, item_id, payload.quantity)


@router.delete("/items/{item_id}")
def delete_item(item_id: str, user: CurrentUser, db: DbSession):
    return cart_service.remove_item(db, user, item_id)
