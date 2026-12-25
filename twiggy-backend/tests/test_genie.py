"""Genie chat and SSE streaming tests (rules provider)."""
from __future__ import annotations

from tests.helpers import eval_user, parse_sse, signup


def test_chat_requires_auth_and_valid_message(client):
    r = client.post("/api/genie/chat", json={"message": "hello"})
    assert r.status_code == 401
    assert r.json()["code"] == "UNAUTHORIZED"

    user = signup(client)
    r = client.post("/api/genie/chat", json={"message": ""}, headers=user["headers"])
    assert r.status_code == 422
    body = r.json()
    assert set(body.keys()) == {"detail", "code"}

    r = client.post("/api/genie/chat/stream", json={"message": "hello"})
    assert r.status_code == 401


def test_stream_and_non_stream_order_flow(client):
    user = signup(client, diet="vegetarian", allergens=["peanuts"], city="Bengaluru")
    h = user["headers"]

    r = client.post("/api/genie/chat", json={"message": "show me my cart"}, headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "empty" in data["content"].lower()
    assert [t["name"] for t in data["toolExecutions"]] == ["view_cart"]
    conv = data["conversationId"]
    assert conv

    message = (
        "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"
    )
    r = client.post("/api/genie/chat/stream", json={"conversationId": conv, "message": message}, headers=h)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    types = [e["type"] for e in events]

    assert types[0] == "start"
    assert events[0]["conversationId"] == conv
    assert events[0]["messageId"]
    assert "tool_start" in types and "tool_end" in types
    assert "token" in types
    assert types[-1] == "done"

    tool_starts = [e for e in events if e["type"] == "tool_start"]
    tool_names = [e["name"] for e in tool_starts]
    assert "search_restaurants" in tool_names
    assert "get_menu" in tool_names
    assert "add_to_cart" in tool_names
    assert "preview_order" in tool_names
    assert "place_order" not in tool_names
    tool_ends = [e for e in events if e["type"] == "tool_end"]
    assert all(e["status"] == "success" for e in tool_ends)
    assert all("durationMs" in e for e in tool_ends)

    text = "".join(e["text"] for e in events if e["type"] == "token")
    assert "shall i place the order" in text.lower()
    assert "peanuts" in text.lower()

    recs = [e for e in events if e["type"] == "recommendations"]
    assert recs and recs[-1]["items"]
    for rec in recs[-1]["items"]:
        assert rec["isVeg"] is True
        assert "peanuts" not in rec["allergens"]

    confirmations = [e for e in events if e["type"] == "confirmation"]
    assert confirmations
    conf = confirmations[-1]["confirmation"]
    assert conf["id"].startswith("cfm_")
    assert conf["totals"]["total"] <= 300
    assert conf["requiresExtraApproval"] is False
    assert conf["approvalThreshold"] == 2000
    for key in ("restaurantName", "items", "deliveryAddress", "estimatedArrival"):
        assert key in conf

    # Approve in a follow-up message
    r = client.post("/api/genie/chat", json={"conversationId": conv, "message": "yes"}, headers=h)
    assert r.status_code == 200, r.text
    approved = r.json()
    assert "order #" in approved["content"].lower()
    assert "place_order" in [t["name"] for t in approved["toolExecutions"]]
    assert approved["confirmation"]["placedOrderId"]

    orders = client.get("/api/orders", headers=h).json()
    assert len(orders) == 1
    assert orders[0]["totals"]["total"] <= 300
    for item in orders[0]["items"]:
        assert item["isVeg"] is True


def test_stream_unknown_conversation_emits_error_event(client):
    user = signup(client)
    r = client.post(
        "/api/genie/chat/stream",
        json={"conversationId": "00000000-0000-0000-0000-000000000000", "message": "hello"},
        headers=user["headers"],
    )
    assert r.status_code == 200
    events = parse_sse(r.text)
    assert events[-1]["type"] == "error"
    assert "not found" in events[-1]["message"].lower()


def test_ambiguous_request_gets_one_clarifying_question(client):
    user = eval_user(client, diet="veg", allergens=[], city="Delhi")
    r = client.post("/api/genie/chat", json={"message": "something nice"}, headers=user["headers"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["content"].count("?") == 1
    assert data["toolExecutions"] == []
    assert data["confirmation"] is None
    assert data["recommendations"] == []
    assert client.get("/api/cart", headers=user["headers"]).json()["items"] == []

    # "make it two" with an empty cart must ask for clarification
    user2 = eval_user(client, diet="veg", allergens=[], city="Pune")
    r = client.post("/api/genie/chat", json={"message": "make it two"}, headers=user2["headers"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert "?" in data["content"]
    assert [t["name"] for t in data["toolExecutions"]] == ["view_cart"]


def test_track_and_cancel_via_agent(client):
    fresh = eval_user(client, diet="veg", allergens=[], city="Mumbai")
    r = client.post("/api/genie/chat", json={"message": "a vegetarian dinner without dairy under 350"}, headers=fresh["headers"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["confirmation"] is not None
    conv = data["conversationId"]

    r = client.post("/api/genie/chat", json={"conversationId": conv, "message": "yes"}, headers=fresh["headers"])
    assert r.status_code == 200, r.text
    assert "order #" in r.json()["content"].lower()

    r = client.post("/api/genie/chat", json={"conversationId": conv, "message": "track my order"}, headers=fresh["headers"])
    assert r.status_code == 200, r.text
    tracked = r.json()
    assert "order #" in tracked["content"].lower()
    assert "simulated" in tracked["content"].lower()
    assert "track_order" in [t["name"] for t in tracked["toolExecutions"]]

    r = client.post("/api/genie/chat", json={"conversationId": conv, "message": "cancel my order"}, headers=fresh["headers"])
    assert r.status_code == 200, r.text
    cancelled = r.json()
    assert "cancelled" in cancelled["content"].lower()
    orders = client.get("/api/orders", headers=fresh["headers"]).json()
    assert orders[0]["status"] == "CANCELLED"


def test_recommendations_match_request_and_explicit_budget_is_not_warned(client):
    user = eval_user(client, diet="nonveg", allergens=[], city="Bengaluru", budget=100)
    r = client.post(
        "/api/genie/chat",
        json={"message": "order a paneer dish under 400"},
        headers=user["headers"],
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["confirmation"] is not None
    # The user gave an explicit budget of ₹400, so the ₹100 default budget must not be raised as a warning.
    assert "default budget" not in data["content"].lower()
    recs = data["recommendations"]
    assert recs, data
    for rec in recs:
        assert "paneer" in rec["name"].lower()
        assert rec["price"] <= 400
        assert rec["image"].startswith("http") and "/api/media/dishes/" in rec["image"]


def test_genie_asks_for_address_before_preview(client):
    from tests.helpers import unique_email

    r = client.post(
        "/api/auth/signup",
        json={"email": unique_email("genie-noaddr"), "password": "Password123", "fullName": "No Address"},
    )
    assert r.status_code == 201, r.text
    h = {"Authorization": f"Bearer {r.json()['accessToken']}"}
    r = client.post(
        "/api/genie/chat",
        json={"message": "order something spicy under 300 that arrives in 30 minutes"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["confirmation"] is None
    assert "delivery address" in data["content"].lower()
    assert client.get("/api/orders", headers=h).json() == []


def test_provider_rate_limit_surfaces_clear_error(client, monkeypatch):
    from app.core.exceptions import AppError
    from app.agent import genie_agent

    class FakeProvider:
        def generate(self, messages, tools, context=None):
            raise AppError("The AI service is rate-limited right now. Please try again in a moment.", 502, "AI_RATE_LIMITED")

    monkeypatch.setattr(genie_agent, "get_provider", lambda: FakeProvider())
    user = signup(client)
    r = client.post("/api/genie/chat", json={"message": "hello"}, headers=user["headers"])
    assert r.status_code == 502, r.text
    assert r.json()["code"] == "AI_RATE_LIMITED"


def test_order_persists_after_provider_failure(client, monkeypatch):
    from app.core.exceptions import AppError
    from app.agent import genie_agent

    # Place an order directly through the API so it is committed.
    user = signup(client, diet="non-vegetarian")
    from tests.helpers import pick_open_restaurant_and_dish
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    client.post("/api/cart/items", json={"dishId": dish["id"]}, headers=user["headers"])
    preview = client.post("/api/orders/preview", json={}, headers=user["headers"]).json()
    approval = client.post(
        "/api/orders/approve",
        json={"confirmationId": preview["confirmationId"], "approvedTotal": preview["total"]},
        headers=user["headers"],
    )
    assert approval.status_code == 200, approval.text
    r = client.post("/api/orders", json={"confirmationId": preview["confirmationId"]}, headers=user["headers"])
    assert r.status_code == 201, r.text
    assert len(client.get("/api/orders", headers=user["headers"]).json()) == 1

    # Simulate an AI provider failure on the next chat turn.
    class FailingProvider:
        def generate(self, messages, tools, context=None):
            raise AppError("boom", 502, "AI_PROVIDER_ERROR")

    monkeypatch.setattr(genie_agent, "get_provider", lambda: FailingProvider())
    r = client.post("/api/genie/chat", json={"message": "track my order"}, headers=user["headers"])
    assert r.status_code == 502
    # The previously placed order must still exist (provider failure did not roll it back).
    assert len(client.get("/api/orders", headers=user["headers"]).json()) == 1


def test_cart_persists_after_provider_failure(client, monkeypatch):
    from app.core.exceptions import AppError
    from app.agent import genie_agent

    user = signup(client, diet="non-vegetarian")
    from tests.helpers import pick_open_restaurant_and_dish
    _, dish = pick_open_restaurant_and_dish(client, user["headers"])
    client.post("/api/cart/items", json={"dishId": dish["id"]}, headers=user["headers"])
    assert len(client.get("/api/cart", headers=user["headers"]).json()["items"]) == 1

    class FailingProvider:
        def generate(self, messages, tools, context=None):
            raise AppError("boom", 502, "AI_PROVIDER_ERROR")

    monkeypatch.setattr(genie_agent, "get_provider", lambda: FailingProvider())
    r = client.post("/api/genie/chat", json={"message": "show my cart"}, headers=user["headers"])
    assert r.status_code == 502
    assert len(client.get("/api/cart", headers=user["headers"]).json()["items"]) == 1
