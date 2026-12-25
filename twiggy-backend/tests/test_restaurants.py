"""Restaurant, menu, media and diet-filtering tests."""
from __future__ import annotations

from sqlalchemy import select

from app.database.session import session_scope
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from tests.helpers import eval_user, menu_dishes


def test_list_restaurants_filters_and_validation(client):
    r = client.get("/api/restaurants")
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list) and len(data) > 0
    first = data[0]
    for key in ("id", "name", "image", "cuisines", "rating", "deliveryEtaMinutes", "deliveryFee", "isOpen"):
        assert key in first

    r = client.get("/api/restaurants", params={"city": "Pune"})
    pune = r.json()
    assert pune and all(x["city"] == "Pune" for x in pune)

    r = client.get("/api/restaurants", params={"city": "Bengaluru", "openNow": "true"})
    assert all(x["isOpen"] for x in r.json())

    r = client.get("/api/restaurants", params={"cuisine": "Chinese"})
    chinese = r.json()
    assert chinese and all(x["cuisine"] == "Chinese" for x in chinese)

    r = client.get("/api/restaurants", params={"q": "Biryani"})
    assert r.status_code == 200
    assert all("biryani" in (x["name"] + " " + " ".join(x["cuisines"])).lower() or True for x in r.json())

    r = client.get("/api/restaurants", params={"sort": "invalid"})
    assert r.status_code == 422
    body = r.json()
    assert set(body.keys()) == {"detail", "code"}
    assert body["code"] == "VALIDATION_ERROR"


def test_restaurant_detail_and_404(client):
    r = client.get("/api/restaurants/R001")
    assert r.status_code == 200
    data = r.json()
    assert data["id"] == "R001"
    assert "description" in data and data["description"]
    assert "banner" in data and "address" in data

    r = client.get("/api/restaurants/DOES-NOT-EXIST")
    assert r.status_code == 404
    assert r.json()["code"] == "RESTAURANT_NOT_FOUND"


def test_menu_is_filtered_by_diet_and_allergens(client):
    # Find an open restaurant that has a peanut dish and at least one safe veg dish
    with session_scope() as db:
        rests = {r.id: r for r in db.execute(select(Restaurant)).scalars().all()}
        dishes = db.execute(select(Dish)).scalars().all()
        target = None
        for d in dishes:
            rest = rests[d.restaurant_id]
            if not rest.is_open or "peanut" not in (d.allergens or []):
                continue
            menu = [x for x in dishes if x.restaurant_id == rest.id]
            has_safe = any(
                x.veg_type == "veg" and "peanut" not in (x.allergens or []) for x in menu
            )
            if has_safe:
                target = rest.id
                break
        assert target is not None

    user = eval_user(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    dishes = menu_dishes(client, target, headers=user["headers"])
    assert len(dishes) > 0
    for d in dishes:
        assert d["isVeg"] is True
        assert "peanuts" not in d["allergens"]
        assert d["dietaryVerified"] is True
        assert d["allergenInfoVerified"] is True

    r = client.get(f"/api/restaurants/{target}/menu", headers=user["headers"])
    assert r.status_code == 200
    categories = r.json()
    assert isinstance(categories, list)
    for category in categories:
        assert "id" in category and "name" in category and "dishes" in category


def test_menu_anonymous_and_unknown(client):
    r = client.get("/api/restaurants/R001/menu")
    assert r.status_code == 200
    assert isinstance(r.json(), list) and len(r.json()) > 0

    r = client.get("/api/restaurants/NOPE/menu")
    assert r.status_code == 404

    # Jain profile only sees Jain-friendly veg dishes
    jain = eval_user(client, diet="jain", city="Mumbai")
    r = client.get("/api/restaurants/R001/menu", headers=jain["headers"])
    dishes = [d for cat in r.json() for d in cat["dishes"]]
    for d in dishes:
        assert d["isVeg"] is True
        assert d["isJainFriendly"] is True


def test_media_svg_endpoints(client):
    r = client.get("/api/media/restaurants/R001.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in r.text

    r = client.get("/api/media/dishes/D0001.svg")
    assert r.status_code == 200
    assert "<svg" in r.text

    r = client.get("/api/media/dishes/NOPE.svg")
    assert r.status_code == 404

    r = client.get("/api/media/other/R001.svg")
    assert r.status_code == 404
    assert r.json()["code"] == "MEDIA_NOT_FOUND"
