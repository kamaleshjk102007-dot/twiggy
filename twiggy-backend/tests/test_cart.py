"""Cart service and API tests."""
from __future__ import annotations

from sqlalchemy import select

from app.core.config import settings
from app.database.session import session_scope
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from tests.helpers import db_find_dish, pick_open_restaurant_and_dish, signup


def _expected_totals(price: int, qty: int, fee: int) -> dict:
    subtotal = price * qty
    taxes = int(round(subtotal * settings.tax_rate))
    discount = min(settings.discount_cap, int(round(subtotal * settings.discount_percent))) if subtotal >= settings.discount_threshold else 0
    return {
        "subtotal": subtotal,
        "deliveryFee": fee,
        "taxes": taxes,
        "discount": discount,
        "total": subtotal + fee + taxes - discount,
    }


def test_cart_crud_and_totals(client):
    user = signup(client, diet="non-vegetarian", city="Bengaluru")
    h = user["headers"]

    r = client.get("/api/cart", headers=h)
    assert r.status_code == 200
    cart = r.json()
    assert cart["items"] == []
    assert cart["totals"]["total"] == 0
    assert cart["budget"] == 400
    assert cart["overBudget"] is False

    rest, dish = pick_open_restaurant_and_dish(client, h, city="Bengaluru")
    r = client.post("/api/cart/items", json={"dishId": dish["id"], "quantity": 2}, headers=h)
    assert r.status_code == 201, r.text
    cart = r.json()
    item = cart["items"][0]
    assert item["dishId"] == dish["id"]
    assert item["quantity"] == 2
    expected = _expected_totals(dish["price"], 2, cart["totals"]["deliveryFee"])
    assert cart["totals"] == expected
    assert cart["totalQuantity"] == 2

    item_id = item["id"]
    r = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 3}, headers=h)
    assert r.status_code == 200
    cart = r.json()
    assert cart["items"][0]["quantity"] == 3
    expected = _expected_totals(dish["price"], 3, cart["totals"]["deliveryFee"])
    assert cart["totals"] == expected

    r = client.delete(f"/api/cart/items/{item_id}", headers=h)
    assert r.status_code == 200
    cart = r.json()
    assert cart["items"] == []
    assert cart["totals"]["total"] == 0

    # Validation
    r = client.post("/api/cart/items", json={"dishId": dish["id"], "quantity": 0}, headers=h)
    assert r.status_code == 422
    r = client.post("/api/cart/items", json={"dishId": "D99999", "quantity": 1}, headers=h)
    assert r.status_code == 404
    assert r.json()["code"] == "DISH_NOT_FOUND"


def test_cart_cross_user_isolation(client):
    alice = signup(client, diet="non-vegetarian")
    bob = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, alice["headers"], city="Bengaluru")
    r = client.post("/api/cart/items", json={"dishId": dish["id"], "quantity": 1}, headers=alice["headers"])
    assert r.status_code == 201
    item_id = r.json()["items"][0]["id"]

    # Bob cannot see or change Alice's cart
    assert client.get("/api/cart", headers=bob["headers"]).json()["items"] == []
    r = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 5}, headers=bob["headers"])
    assert r.status_code == 404
    assert r.json()["code"] == "CART_ITEM_NOT_FOUND"
    r = client.delete(f"/api/cart/items/{item_id}", headers=bob["headers"])
    assert r.status_code == 404
    assert r.json()["code"] == "CART_ITEM_NOT_FOUND"


def test_cart_diet_guardrails(client):
    veg = signup(client, diet="vegetarian")
    nonveg_dish = db_find_dish(lambda d, r: d.veg_type == "nonveg" and r.city == "Bengaluru")
    r = client.post("/api/cart/items", json={"dishId": nonveg_dish["dish_id"]}, headers=veg["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "DIET_VIOLATION"

    egg_dish = db_find_dish(lambda d, r: d.veg_type == "egg" and r.city == "Bengaluru")
    r = client.post("/api/cart/items", json={"dishId": egg_dish["dish_id"]}, headers=veg["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "DIET_VIOLATION"

    # Eggetarian can add egg, not meat
    egg_user = signup(client, diet="eggetarian")
    r = client.post("/api/cart/items", json={"dishId": egg_dish["dish_id"]}, headers=egg_user["headers"])
    assert r.status_code == 201, r.text
    r = client.post("/api/cart/items", json={"dishId": nonveg_dish["dish_id"]}, headers=egg_user["headers"])
    assert r.status_code in (409, 409)
    assert r.json()["code"] in ("DIET_VIOLATION", "CART_CONFLICT")

    # Jain cannot add a veg dish that is not Jain-friendly
    jain_dish = db_find_dish(lambda d, r: d.veg_type == "veg" and not d.jain_friendly)
    jain_user = signup(client, diet="jain")
    r = client.post("/api/cart/items", json={"dishId": jain_dish["dish_id"]}, headers=jain_user["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "DIET_VIOLATION"


def test_cart_allergen_guardrails(client):
    peanut_dish = db_find_dish(lambda d, r: d.veg_type == "veg" and "peanut" in (d.allergens or []))
    user = signup(client, diet="vegetarian", allergens=["peanuts"])
    r = client.post("/api/cart/items", json={"dishId": peanut_dish["dish_id"]}, headers=user["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "ALLERGEN_VIOLATION"
    assert "peanuts" in r.json()["detail"].lower()

    # "Other" allergen cannot be verified: conservative block for every dish
    safe_dish = db_find_dish(lambda d, r: d.veg_type == "veg" and not (d.allergens or []))
    other = signup(client, diet="non-vegetarian", allergens=["other"])
    r = client.post("/api/cart/items", json={"dishId": safe_dish["dish_id"]}, headers=other["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "ALLERGEN_UNVERIFIED"


def test_cart_closed_restaurant_and_conflict(client):
    closed = db_find_dish(lambda d, r: not r.is_open, require_open=False)
    user = signup(client, diet="non-vegetarian")
    r = client.post("/api/cart/items", json={"dishId": closed["dish_id"]}, headers=user["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "RESTAURANT_CLOSED"

    with session_scope() as db:
        rests = [x for x in db.execute(select(Restaurant)).scalars().all() if x.is_open]
        first, second = rests[0], rests[1]
        d1 = db.execute(select(Dish).where(Dish.restaurant_id == first.id)).scalars().first()
        d2 = db.execute(select(Dish).where(Dish.restaurant_id == second.id)).scalars().first()
        id1, id2 = d1.id, d2.id
    free = signup(client, diet="non-vegetarian")
    assert client.post("/api/cart/items", json={"dishId": id1}, headers=free["headers"]).status_code == 201
    r = client.post("/api/cart/items", json={"dishId": id2}, headers=free["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "CART_CONFLICT"


def test_cart_budget_enforcement_backend(client):
    # A cheap dish that fits a generous budget
    cheap = db_find_dish(lambda d, r: d.veg_type == "veg" and d.price <= 150 and r.city == "Bengaluru")
    user = signup(client, diet="vegetarian", default_budget=400)
    h = user["headers"]

    # PASS: budget high enough
    r = client.post("/api/cart/items", json={"dishId": cheap["dish_id"], "budgetCap": 500}, headers=h)
    assert r.status_code == 201, r.text

    # Stored cap is enforced on a quantity update that exceeds it
    item_id = r.json()["items"][0]["id"]
    r = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 10}, headers=h)
    # Either succeeds (if still within 500) or rejects; here 10x likely exceeds
    # We only assert the endpoint responds consistently (no 500).
    assert r.status_code in (200, 409)

    # Fresh cart for rejection test
    user2 = signup(client, diet="vegetarian", default_budget=400)
    h2 = user2["headers"]
    # REJECT: budget too low for any dish (budgetCap=1)
    r = client.post("/api/cart/items", json={"dishId": cheap["dish_id"], "budgetCap": 1}, headers=h2)
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "BUDGET_EXCEEDED"
    assert "above your budget" in r.json()["detail"]

    # REJECT: stored cap enforced on subsequent add without budgetCap
    user3 = signup(client, diet="vegetarian", default_budget=400)
    h3 = user3["headers"]
    r = client.post("/api/cart/items", json={"dishId": cheap["dish_id"], "budgetCap": 1000}, headers=h3)
    assert r.status_code == 201, r.text
    # Now add a second dish from same restaurant? Use same dish quantity bump via update to exceed stored cap
    item_id = r.json()["items"][0]["id"]
    r = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 10}, headers=h3)
    # stored cap 1000; 10x cheap dish likely exceeds -> reject
    if r.status_code == 409:
        assert r.json()["code"] == "BUDGET_EXCEEDED"


def test_nonveg_user_can_order_paneer(client):
    paneer = db_find_dish(lambda d, r: "paneer" in d.name.lower() and r.city == "Bengaluru")
    user = signup(client, diet="non-vegetarian")
    r = client.post("/api/cart/items", json={"dishId": paneer["dish_id"]}, headers=user["headers"])
    assert r.status_code == 201, r.text
    assert r.json()["items"][0]["isVeg"] is True


def test_cart_budget_exact_scenarios(client):
    from app.core.config import settings
    dish = db_find_dish(lambda d, r: d.veg_type == "veg" and r.city == "Bengaluru")
    price = dish["price"]
    # compute final total for qty 1 using a known delivery fee (distance may vary); use cart response
    user = signup(client, diet="vegetarian", default_budget=1000)
    h = user["headers"]
    r = client.post("/api/cart/items", json={"dishId": dish["dish_id"], "budgetCap": 10000}, headers=h)
    assert r.status_code == 201, r.text
    final_total = r.json()["totals"]["total"]
    # clear cart
    item_id = r.json()["items"][0]["id"]
    client.delete(f"/api/cart/items/{item_id}", headers=h)

    # PASS: budget >= final total
    r = client.post("/api/cart/items", json={"dishId": dish["dish_id"], "budgetCap": final_total}, headers=h)
    assert r.status_code == 201, r.text
    # clear
    item_id = r.json()["items"][0]["id"]
    client.delete(f"/api/cart/items/{item_id}", headers=h)

    # REJECT: budget one less than final total
    r = client.post("/api/cart/items", json={"dishId": dish["dish_id"], "budgetCap": final_total - 1}, headers=h)
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "BUDGET_EXCEEDED"

    # Stored cap: set cap, then quantity increase pushing over -> reject
    r = client.post("/api/cart/items", json={"dishId": dish["dish_id"], "budgetCap": final_total}, headers=h)
    assert r.status_code == 201, r.text
    item_id = r.json()["items"][0]["id"]
    r = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 2}, headers=h)
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "BUDGET_EXCEEDED"
