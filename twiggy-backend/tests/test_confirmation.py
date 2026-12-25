"""Confirmation token security tests: hashing, binding, expiry, single-use."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.database.session import session_scope
from app.models.confirmation import OrderConfirmation
from app.models.order_approval import OrderApproval
from app.models.order import Order
from app.models.payment import Payment
from app.models.restaurant import Restaurant
from tests.helpers import approve_order, db_find_dish, pick_open_restaurant_and_dish, signup


def _add_item(client, user, dish_id: str, quantity: int = 1):
    r = client.post("/api/cart/items", json={"dishId": dish_id, "quantity": quantity}, headers=user["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def _preview(client, user):
    r = client.post("/api/orders/preview", json={}, headers=user["headers"])
    assert r.status_code == 200, r.text
    return r.json()


def _place(client, user, confirmation_id: str | None, extra_approved: bool | None = None):
    payload: dict = {}
    if confirmation_id is not None:
        payload["confirmationId"] = confirmation_id
    if extra_approved is not None:
        payload["extraApproved"] = extra_approved
    return client.post("/api/orders", json=payload, headers=user["headers"])


def test_confirmation_is_random_hashed_and_bound(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)
    cfm = preview["confirmationId"]
    assert cfm.startswith("cfm_")
    assert len(cfm) >= 40
    assert preview["requiresExtraApproval"] is False

    with session_scope() as db:
        row = db.execute(
            select(OrderConfirmation)
            .where(OrderConfirmation.user_id == user["user"]["id"])
            .order_by(OrderConfirmation.created_at.desc())
        ).scalars().first()
        assert row is not None
        assert row.confirmation_hash != cfm
        assert len(row.confirmation_hash) == 64
        assert row.status == "active"
        assert row.total == preview["total"]
        assert row.cart_fingerprint
        assert row.expires_at > datetime.now(timezone.utc)
        # Raw token never stored anywhere in the row
        assert cfm not in str(row.__dict__)


def test_place_order_marks_confirmation_used_and_is_single_use(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)
    cfm = preview["confirmationId"]

    approve_order(client, user, preview)
    r = _place(client, user, cfm)
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["totals"]["total"] == preview["total"]
    assert client.get("/api/cart", headers=user["headers"]).json()["items"] == []

    with session_scope() as db:
        row = db.execute(
            select(OrderConfirmation).where(OrderConfirmation.order_id == order["id"])
        ).scalars().first()
        assert row is not None
        assert row.status == "used"
        assert row.used_at is not None
        approval = db.execute(select(OrderApproval).where(OrderApproval.order_id == order["id"])).scalar_one()
        assert approval.status == "consumed"
        assert approval.user_id == user["user"]["id"]
        assert approval.cart_fingerprint
        assert approval.address_fingerprint
        assert approval.total == preview["total"]

    # Reusing the same confirmation id with a new cart is rejected
    _add_item(client, user, dish["id"])
    r = _place(client, user, cfm)
    assert r.status_code == 409
    assert r.json()["code"] == "CONFIRMATION_USED"
    orders = client.get("/api/orders", headers=user["headers"]).json()
    assert len(orders) == 1


def test_cart_change_invalidates_confirmation(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    cart = _add_item(client, user, dish["id"])
    item_id = cart["items"][0]["id"]
    preview = _preview(client, user)
    cfm = preview["confirmationId"]

    r = client.patch(f"/api/cart/items/{item_id}", json={"quantity": 2}, headers=user["headers"])
    assert r.status_code == 200

    r = _place(client, user, cfm)
    assert r.status_code == 409
    assert r.json()["code"] == "CART_CHANGED"

    fresh = _preview(client, user)
    assert fresh["confirmationId"] != cfm
    approve_order(client, user, fresh)
    r = _place(client, user, fresh["confirmationId"])
    assert r.status_code == 201


def test_address_change_after_approval_rejects_order(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)
    approve_order(client, user, preview)

    changed = client.patch(
        "/api/auth/me",
        json={
            "addresses": [
                {"label": "Home", "line1": "99 New Road", "city": "Bengaluru", "isDefault": True}
            ]
        },
        headers=user["headers"],
    )
    assert changed.status_code == 200, changed.text
    placed = _place(client, user, preview["confirmationId"])
    assert placed.status_code == 409
    assert placed.json()["code"] == "ADDRESS_CHANGED"
    assert client.get("/api/orders", headers=user["headers"]).json() == []


def test_expired_confirmation_rejected(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)
    with session_scope() as db:
        row = db.execute(
            select(OrderConfirmation)
            .where(OrderConfirmation.user_id == user["user"]["id"])
            .order_by(OrderConfirmation.created_at.desc())
        ).scalars().first()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    r = _place(client, user, preview["confirmationId"])
    assert r.status_code == 409
    assert r.json()["code"] == "EXPIRED_CONFIRMATION"
    with session_scope() as db:
        row = db.execute(
            select(OrderConfirmation).where(OrderConfirmation.user_id == user["user"]["id"])
        ).scalars().first()
        assert row.status == "expired"


def test_expired_recorded_approval_rejected(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)
    approve_order(client, user, preview)

    with session_scope() as db:
        approval = db.execute(
            select(OrderApproval).where(OrderApproval.user_id == user["user"]["id"])
        ).scalar_one()
        approval.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    response = _place(client, user, preview["confirmationId"])
    assert response.status_code == 409
    assert response.json()["code"] == "ORDER_APPROVAL_EXPIRED"
    assert client.get("/api/orders", headers=user["headers"]).json() == []


def test_concurrent_order_submission_creates_one_order(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)
    approve_order(client, user, preview)

    def submit_order():
        return _place(client, user, preview["confirmationId"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: submit_order(), range(2)))

    assert sum(response.status_code == 201 for response in responses) == 1
    assert len(client.get("/api/orders", headers=user["headers"]).json()) == 1


def test_cross_user_confirmation_rejected(client):
    alice = signup(client, diet="non-vegetarian")
    bob = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, alice["headers"])
    _add_item(client, alice, dish["id"])
    preview = _preview(client, alice)
    approve_order(client, alice, preview)

    # Bob has his own cart but tries Alice's confirmation id
    _add_item(client, bob, dish["id"])
    r = _place(client, bob, preview["confirmationId"])
    assert r.status_code == 409
    assert r.json()["code"] == "INVALID_CONFIRMATION"
    assert client.get("/api/orders", headers=bob["headers"]).json() == []
    assert len(client.get("/api/cart", headers=bob["headers"]).json()["items"]) == 1

    # Alice's confirmation still works for Alice
    r = _place(client, alice, preview["confirmationId"])
    assert r.status_code == 201


def test_missing_invalid_and_mismatched_confirmation(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])

    r = _place(client, user, None)
    assert r.status_code == 400
    assert r.json()["code"] == "MISSING_CONFIRMATION"

    r = _place(client, user, "cfm_definitely-not-a-real-token")
    assert r.status_code == 409
    assert r.json()["code"] == "INVALID_CONFIRMATION"

    preview = _preview(client, user)
    with session_scope() as db:
        row = db.execute(
            select(OrderConfirmation)
            .where(OrderConfirmation.user_id == user["user"]["id"], OrderConfirmation.status == "active")
        ).scalars().first()
        row.total = int(row.total) + 50
        db.commit()
    r = _place(client, user, preview["confirmationId"])
    assert r.status_code == 409
    assert r.json()["code"] == "CONFIRMATION_MISMATCH"


def test_over_2000_requires_extra_approval_and_creates_pending_payment(client):
    expensive = db_find_dish(lambda d, r: d.veg_type == "nonveg" and d.price >= 300)
    user = signup(client, diet="non-vegetarian")
    _add_item(client, user, expensive["dish_id"], quantity=10)
    preview = _preview(client, user)
    assert preview["total"] > 2000
    assert preview["requiresExtraApproval"] is True
    assert preview["approvalThreshold"] == 2000

    # A direct place call and its legacy caller-supplied boolean are not approval.
    r = _place(client, user, preview["confirmationId"], extra_approved=True)
    assert r.status_code == 409
    assert r.json()["code"] == "ORDER_APPROVAL_REQUIRED"

    missing_extra = client.post(
        "/api/orders/approve",
        json={"confirmationId": preview["confirmationId"], "approvedTotal": preview["total"]},
        headers=user["headers"],
    )
    assert missing_extra.status_code == 400
    assert missing_extra.json()["code"] == "EXTRA_APPROVAL_REQUIRED"

    r = client.post(
        "/api/orders/approve",
        json={
            "confirmationId": preview["confirmationId"],
            "approvedTotal": preview["total"],
            "extraApprovedTotal": preview["total"] - 1,
        },
        headers=user["headers"],
    )
    assert r.status_code == 400
    assert r.json()["code"] == "EXTRA_APPROVAL_REQUIRED"

    r = client.post(
        "/api/orders/approve",
        json={
            "confirmationId": preview["confirmationId"],
            "approvedTotal": preview["total"],
            "extraApprovedTotal": preview["total"],
        },
        headers=user["headers"],
    )
    assert r.status_code == 200, r.text
    r = _place(client, user, preview["confirmationId"])
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["totals"]["total"] > 2000
    assert order["status"] == "PLACED"

    with session_scope() as db:
        payment = db.execute(select(Payment).where(Payment.order_id == order["id"])).scalars().first()
        assert payment is not None
        assert payment.status == "PENDING"
        assert payment.method == "cash_on_delivery"
        assert payment.amount == order["totals"]["total"]
        row = db.execute(
            select(OrderConfirmation).where(OrderConfirmation.order_id == order["id"])
        ).scalars().first()
        assert row is not None and row.status == "used"


def test_atomic_order_creation_when_restaurant_closes(client):
    user = signup(client, diet="non-vegetarian")
    rest, dish = pick_open_restaurant_and_dish(client, user["headers"])
    _add_item(client, user, dish["id"])
    preview = _preview(client, user)

    with session_scope() as db:
        r = db.get(Restaurant, rest["id"])
        r.is_open = False
        db.commit()
    try:
        resp = _place(client, user, preview["confirmationId"])
        assert resp.status_code == 409
        assert resp.json()["code"] == "RESTAURANT_CLOSED"

        with session_scope() as db:
            count = db.execute(
                select(func.count(Order.id)).where(Order.user_id == user["user"]["id"])
            ).scalar_one()
            assert count == 0
            row = db.execute(
                select(OrderConfirmation).where(OrderConfirmation.user_id == user["user"]["id"])
                .order_by(OrderConfirmation.created_at.desc())
            ).scalars().first()
            assert row.status == "active"
        # Cart is untouched after the failed atomic order attempt
        assert len(client.get("/api/cart", headers=user["headers"]).json()["items"]) == 1
    finally:
        with session_scope() as db:
            r = db.get(Restaurant, rest["id"])
            r.is_open = True
            db.commit()


def test_totals_tax_and_discount_rules(client):
    dish_row = db_find_dish(lambda d, r: d.price >= 310 and d.veg_type == "nonveg")
    qty = 1 if dish_row["price"] >= 600 else 2
    user = signup(client, diet="non-vegetarian")
    _add_item(client, user, dish_row["dish_id"], quantity=qty)
    preview = _preview(client, user)

    subtotal = dish_row["price"] * qty
    assert subtotal >= 600
    assert preview["subtotal"] == subtotal
    assert preview["taxes"] == int(round(subtotal * 0.05))
    assert preview["discount"] == min(100, int(round(subtotal * 0.10)))
    assert preview["total"] == subtotal + preview["deliveryFee"] + preview["taxes"] - preview["discount"]
