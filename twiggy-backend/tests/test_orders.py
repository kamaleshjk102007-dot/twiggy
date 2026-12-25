"""Order lifecycle, audit trail, access control and simulator tests."""
from __future__ import annotations

from datetime import timedelta, timezone

from sqlalchemy import select

from app.core.config import settings
from app.database.session import session_scope
from app.models.order import Order
from app.models.payment import Payment
from app.models.user import AuditLog
from app.workers.order_simulator import advance_order
from tests.helpers import approve_order, pick_open_restaurant_and_dish, signup, unique_email


def _create_order(client, user, quantity: int = 1) -> dict:
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    r = client.post("/api/cart/items", json={"dishId": dish["id"], "quantity": quantity}, headers=user["headers"])
    assert r.status_code == 201, r.text
    r = client.post("/api/orders/preview", json={}, headers=user["headers"])
    assert r.status_code == 200, r.text
    preview = r.json()
    approve_order(client, user, preview)
    r = client.post("/api/orders", json={"confirmationId": preview["confirmationId"]}, headers=user["headers"])
    assert r.status_code == 201, r.text
    return r.json()


def test_preview_empty_cart(client):
    user = signup(client, diet="non-vegetarian")
    r = client.post("/api/orders/preview", json={}, headers=user["headers"])
    assert r.status_code == 400
    assert r.json()["code"] == "EMPTY_CART"


def test_order_requires_saved_address(client):
    # Signup like the frontend does: no address or city.
    r = client.post(
        "/api/auth/signup",
        json={"email": unique_email("noaddr"), "password": "Password123", "fullName": "No Address"},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    h = {"Authorization": f"Bearer {data['accessToken']}"}
    _, dish = pick_open_restaurant_and_dish(client, h)
    r = client.post("/api/cart/items", json={"dishId": dish["id"], "quantity": 1}, headers=h)
    assert r.status_code == 201, r.text

    r = client.post("/api/orders/preview", json={}, headers=h)
    assert r.status_code == 400
    assert r.json()["code"] == "ADDRESS_REQUIRED"
    r = client.post("/api/orders", json={"confirmationId": "cfm_placeholder"}, headers=h)
    assert r.status_code == 400
    assert r.json()["code"] == "ADDRESS_REQUIRED"
    assert client.get("/api/orders", headers=h).json() == []

    # Adding an address unlocks preview and ordering.
    r = client.patch(
        "/api/auth/me",
        json={"addresses": [{"label": "Home", "line1": "12 MG Road", "city": "Bengaluru", "isDefault": True}]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    preview = client.post("/api/orders/preview", json={}, headers=h)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["deliveryAddress"].startswith("12 MG Road")


def test_order_lifecycle_tracking_and_audit(client):
    user = signup(client, diet="non-vegetarian")
    order = _create_order(client, user)
    assert order["orderNumber"].startswith("TWG")
    assert order["status"] == "PLACED"
    assert order["canCancel"] is True
    assert order["items"] and order["totals"]["total"] > 0
    assert order["timeline"][0]["status"] == "PLACED"
    tracking = order["tracking"]
    assert tracking is not None
    assert tracking["simulated"] is True
    assert tracking["restaurant"] and tracking["destination"]
    assert tracking["courier"] is None
    assert isinstance(tracking["route"], list)

    # Order is listed and readable
    listed = client.get("/api/orders", headers=user["headers"]).json()
    assert any(o["id"] == order["id"] for o in listed)
    detail = client.get(f"/api/orders/{order['id']}", headers=user["headers"])
    assert detail.status_code == 200
    assert detail.json()["id"] == order["id"]

    # Payment row is PENDING (no fake capture)
    with session_scope() as db:
        payment = db.execute(select(Payment).where(Payment.order_id == order["id"])).scalars().first()
        assert payment is not None and payment.status == "PENDING"

    # Cancel while PLACED
    r = client.post(f"/api/orders/{order['id']}/cancel", headers=user["headers"])
    assert r.status_code == 200, r.text
    cancelled = r.json()
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["canCancel"] is False
    assert cancelled["etaMinutes"] == 0
    assert cancelled["timeline"][-1]["status"] == "CANCELLED"

    # Cancelling again is rejected
    r = client.post(f"/api/orders/{order['id']}/cancel", headers=user["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "NOT_CANCELLABLE"

    # Payment is not marked refunded or captured
    with session_scope() as db:
        payment = db.execute(select(Payment).where(Payment.order_id == order["id"])).scalars().first()
        assert payment.status == "PENDING"

        actions = [
            row.action
            for row in db.execute(
                select(AuditLog).where(AuditLog.entity_id == order["id"])
            ).scalars().all()
        ]
        assert "order.placed" in actions
        assert "order.cancelled" in actions
        # Audit metadata must not contain secrets
        rows = db.execute(select(AuditLog).where(AuditLog.entity_id == order["id"])).scalars().all()
        for row in rows:
            assert "password" not in str(row.meta).lower()


def test_cross_user_order_access_is_denied(client):
    alice = signup(client, diet="non-vegetarian")
    bob = signup(client, diet="non-vegetarian")
    order = _create_order(client, alice)

    r = client.get(f"/api/orders/{order['id']}", headers=bob["headers"])
    assert r.status_code == 404
    assert r.json()["code"] == "ORDER_NOT_FOUND"
    r = client.post(f"/api/orders/{order['id']}/cancel", headers=bob["headers"])
    assert r.status_code == 404
    assert client.get("/api/orders", headers=bob["headers"]).json() == []


def test_cancel_blocked_after_preparing(client):
    user = signup(client, diet="non-vegetarian")
    order = _create_order(client, user)
    with session_scope() as db:
        row = db.get(Order, order["id"])
        row.status = "PREPARING"
        db.commit()
    r = client.post(f"/api/orders/{order['id']}/cancel", headers=user["headers"])
    assert r.status_code == 409
    assert r.json()["code"] == "NOT_CANCELLABLE"
    with session_scope() as db:
        assert db.get(Order, order["id"]).status == "PREPARING"


def test_order_simulator_progression_and_simulated_courier(client):
    user = signup(client, diet="non-vegetarian")
    order = _create_order(client, user)
    with session_scope() as db:
        row = db.execute(select(Order).where(Order.id == order["id"])).scalars().one()
        placed_at = row.placed_at
        if placed_at.tzinfo is None:
            placed_at = placed_at.replace(tzinfo=timezone.utc)
        eta_seconds = float(row.initial_eta_minutes) * 60.0
        scale = float(settings.order_time_scale)
        restaurant_pos = (row.restaurant_lat, row.restaurant_lng)
        destination_pos = (row.destination_lat, row.destination_lng)

        def advance(frac: float) -> None:
            now = placed_at + timedelta(seconds=(frac * eta_seconds) / scale)
            advance_order(row, now, scale=scale)
            db.commit()

        assert row.status == "PLACED"
        assert row.courier_lat is None

        advance(0.10)
        assert row.status == "ACCEPTED"
        assert row.courier_simulated is True
        assert row.courier_lat == restaurant_pos[0] and row.courier_lng == restaurant_pos[1]

        advance(0.50)
        assert row.status == "OUT_FOR_DELIVERY"
        assert row.courier_lat is not None and row.courier_lng is not None
        assert row.courier_simulated is True
        moved = abs(row.courier_lat - restaurant_pos[0]) + abs(row.courier_lng - restaurant_pos[1])
        assert moved > 0

        advance(1.00)
        assert row.status == "DELIVERED"
        assert row.courier_lat == destination_pos[0] and row.courier_lng == destination_pos[1]
        assert row.eta_minutes == 0
        statuses = [t["status"] for t in row.timeline]
        assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        assert row.courier_simulated is True

    r = client.get(f"/api/orders/{order['id']}", headers=user["headers"])
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "DELIVERED"
    assert data["tracking"]["simulated"] is True
    assert data["tracking"]["courier"] is not None
    assert data["canCancel"] is False
