"""Restaurant and menu endpoints."""
from __future__ import annotations

import re

from fastapi import APIRouter, Query

from app.core.dependencies import DbSession, OptionalUser
from app.core.exceptions import NotFoundError
from app.services import menu_service, restaurant_service
from app.services.media_service import dish_svg, restaurant_svg

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])
media_router = APIRouter(prefix="/api/media", tags=["media"])

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


@router.get("")
def list_restaurants(
    db: DbSession,
    user: OptionalUser = None,
    q: str | None = Query(default=None, max_length=120),
    city: str | None = Query(default=None, max_length=80),
    cuisine: str | None = Query(default=None, max_length=80),
    vegOnly: bool = False,
    jainFriendly: bool = False,
    openNow: bool = False,
    maxPrice: int | None = Query(default=None, ge=0, le=100000),
    minRating: float | None = Query(default=None, ge=0, le=5),
    maxEta: int | None = Query(default=None, ge=1, le=600),
    sort: str | None = Query(default=None, pattern="^(rating|eta|price|popular)$"),
):
    if user is None:
        user = _AnonymousUser()
    return restaurant_service.list_restaurants(
        db,
        user,
        q=q,
        city=city,
        cuisine=cuisine,
        veg_only=vegOnly,
        jain_friendly=jainFriendly,
        open_now=openNow,
        max_price=maxPrice,
        min_rating=minRating,
        max_eta=maxEta,
        sort=sort,
    )


@router.get("/{restaurant_id}")
def get_restaurant(restaurant_id: str, db: DbSession, user: OptionalUser = None):
    if user is None:
        user = _AnonymousUser()
    return restaurant_service.get_restaurant(db, user, restaurant_id)


@router.get("/{restaurant_id}/menu")
def get_menu(restaurant_id: str, db: DbSession, user: OptionalUser = None):
    if user is None:
        user = _AnonymousUser()
    return menu_service.menu_categories(db, user, restaurant_id)


@media_router.get("/{kind}/{ident}.svg")
def media_svg(kind: str, ident: str, db: DbSession):
    if kind not in ("restaurants", "dishes") or not _ID_RE.match(ident):
        raise NotFoundError("Image not found.", "MEDIA_NOT_FOUND")
    if kind == "restaurants":
        r = restaurant_service.get_restaurant_or_404(db, ident)
        body = restaurant_svg(r.id, r.name, r.cuisine)
    else:
        from app.models.dish import Dish

        dish = db.get(Dish, ident)
        if dish is None:
            raise NotFoundError("Image not found.", "MEDIA_NOT_FOUND")
        body = dish_svg(dish.id, dish.name, dish.veg_type == "veg")
    from fastapi.responses import Response

    return Response(
        content=body,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


class _AnonymousUser:
    """Minimal user-like object for anonymous catalog browsing."""

    id = ""
    addresses: list = []
    profile = None
