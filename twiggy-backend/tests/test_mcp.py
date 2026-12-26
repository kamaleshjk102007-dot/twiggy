"""MCP Streamable HTTP tests: auth, tool list, commerce flow, safety."""
from __future__ import annotations

import pytest
from mcp.types import LATEST_PROTOCOL_VERSION

from tests.helpers import (
    db_find_dish,
    eval_user,
    mcp_rpc,
    mcp_tool,
    pick_open_restaurant_and_dish,
    signup,
)

EXPECTED_TOOLS = sorted(
    [
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "update_cart_item",
        "preview_order",
        "approve_order",
        "place_order",
        "track_order",
        "cancel_order",
    ]
)


def test_mcp_requires_bearer_auth(client):
    r = mcp_rpc(client, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "0.1"}})
    assert r.status_code == 401
    body = r.json()
    assert body["code"] == "UNAUTHORIZED"
    assert "detail" in body
    assert "resource_metadata=\"" in r.headers["www-authenticate"]
    assert "/.well-known/oauth-protected-resource/mcp\"" in r.headers["www-authenticate"]

    r = mcp_rpc(client, "tools/list", token="not-a-valid-token")
    assert r.status_code == 401
    assert 'error="invalid_token"' in r.headers["www-authenticate"]


def test_mcp_auth_routing_uses_json_rpc_body_not_untrusted_method_header(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    response = mcp_rpc(
        client,
        "tools/list",
        {},
        token=None,
        protocol_version=LATEST_PROTOCOL_VERSION,
        extra_headers={"Mcp-Method": "tools/call", "Mcp-Name": "search_restaurants"},
    )

    assert response.status_code == 401
    assert "resource_metadata=\"" in response.headers["www-authenticate"]


def test_mcp_internal_tool_failure_does_not_log_or_return_exception_details(monkeypatch, caplog):
    from contextlib import contextmanager
    from types import SimpleNamespace

    from mcp.server.mcpserver.exceptions import ToolError

    from app.mcp import server
    from app.mcp.auth import reset_mcp_identity, set_mcp_identity

    sensitive_marker = "private-driver-detail-should-not-escape"

    @contextmanager
    def fake_session_scope():
        yield SimpleNamespace(rollback=lambda: None)

    def fail_with_sensitive_details(*_args, **_kwargs):
        raise RuntimeError(sensitive_marker)

    monkeypatch.setattr(server, "session_scope", fake_session_scope)
    monkeypatch.setattr(
        server.auth_service,
        "load_user",
        lambda _db, user_id: SimpleNamespace(id=user_id, is_active=True),
    )
    monkeypatch.setattr(server, "execute_tool", fail_with_sensitive_details)
    monkeypatch.setattr(server.settings, "mcp_auth_mode", "local")
    monkeypatch.setattr(server.settings, "mcp_write_rate_limit_per_minute", 0)

    context_tokens = set_mcp_identity("test-user", frozenset())
    try:
        with caplog.at_level("ERROR", logger="twiggy.mcp"):
            with pytest.raises(ToolError) as error:
                server._run("add_to_cart", {})
    finally:
        reset_mcp_identity(context_tokens)

    assert "TOOL_ERROR" in str(error.value)
    assert sensitive_marker not in str(error.value)
    assert sensitive_marker not in caplog.text
    assert "Traceback" not in caplog.text


def test_mcp_registry_keeps_all_tools_and_marks_order_approval_as_destructive():
    import asyncio

    from app.mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    by_name = {tool.name: tool for tool in tools}

    assert sorted(by_name) == EXPECTED_TOOLS
    assert by_name["search_restaurants"].annotations.read_only_hint is True
    assert by_name["get_menu"].annotations.read_only_hint is True
    assert by_name["approve_order"].annotations.destructive_hint is True
    assert by_name["place_order"].annotations.destructive_hint is True
    assert by_name["cancel_order"].annotations.destructive_hint is True


def test_mcp_lists_existing_tools_and_separate_approval_tool(client):
    user = signup(client, diet="non-vegetarian")
    r = mcp_rpc(
        client,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0.1"},
        },
        token=user["accessToken"],
    )
    assert r.status_code == 200, r.text
    init = r.json()["result"]
    assert init["serverInfo"]["name"] == "twiggy"
    assert init["protocolVersion"] == "2025-03-26"
    assert isinstance(init["capabilities"].get("tools"), dict)

    r = mcp_rpc(client, "tools/list", token=user["accessToken"], rpc_id=2)
    assert r.status_code == 200, r.text
    names = sorted(t["name"] for t in r.json()["result"]["tools"])
    assert names == EXPECTED_TOOLS
    listed = {t["name"]: t for t in r.json()["result"]["tools"]}
    assert "budgetCap" in listed["add_to_cart"]["inputSchema"]["properties"]
    assert listed["add_to_cart"]["inputSchema"]["properties"]["quantity"]["minimum"] == 1
    assert listed["add_to_cart"]["inputSchema"]["properties"]["quantity"]["maximum"] == 10
    assert listed["search_restaurants"]["annotations"]["readOnlyHint"] is True
    assert listed["preview_order"]["annotations"]["readOnlyHint"] is False
    assert listed["preview_order"]["annotations"]["destructiveHint"] is False
    assert listed["approve_order"]["annotations"]["destructiveHint"] is True
    assert listed["place_order"]["annotations"]["destructiveHint"] is True
    assert listed["cancel_order"]["annotations"]["destructiveHint"] is True
    expected_scopes = {
        "search_restaurants": "restaurants:read",
        "get_menu": "restaurants:read",
        "view_cart": "cart:read",
        "add_to_cart": "cart:write",
        "update_cart_item": "cart:write",
        "preview_order": "orders:preview",
        "approve_order": "orders:approve",
        "place_order": "orders:place",
        "track_order": "orders:track",
        "cancel_order": "orders:cancel",
    }
    assert {
        name: listed[name]["_meta"]["securitySchemes"]
        for name in EXPECTED_TOOLS
    } == {
        name: [{"type": "oauth2", "scopes": [scope]}]
        for name, scope in expected_scopes.items()
    }


def test_mcp_modern_discovery_and_tool_listing(client):
    user = signup(client, diet="non-vegetarian")
    discovery = mcp_rpc(
        client,
        "server/discover",
        {},
        token=user["accessToken"],
        rpc_id=3,
        protocol_version=LATEST_PROTOCOL_VERSION,
    )
    assert discovery.status_code == 200, discovery.text
    result = discovery.json()["result"]
    assert LATEST_PROTOCOL_VERSION in result["supportedVersions"]

    listing = mcp_rpc(
        client,
        "tools/list",
        {},
        token=user["accessToken"],
        rpc_id=4,
        protocol_version=LATEST_PROTOCOL_VERSION,
    )
    assert listing.status_code == 200, listing.text
    assert sorted(tool["name"] for tool in listing.json()["result"]["tools"]) == EXPECTED_TOOLS

    call = mcp_rpc(
        client,
        "tools/call",
        {"name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
        token=user["accessToken"],
        rpc_id=5,
        protocol_version=LATEST_PROTOCOL_VERSION,
    )
    assert call.status_code == 200, call.text
    tool_result = call.json()["result"]
    assert isinstance(tool_result.get("structuredContent"), dict)
    assert isinstance(tool_result.get("content"), list)
    structured = tool_result["structuredContent"]
    if set(structured) == {"result"}:
        structured = structured["result"]
    assert structured["count"] > 0


def test_mcp_rejects_unsupported_modern_protocol(client):
    user = signup(client)
    response = mcp_rpc(
        client,
        "tools/list",
        {},
        token=user["accessToken"],
        protocol_version="2026-08-01",
    )
    assert response.status_code == 400, response.text
    assert "protocol" in response.text.lower()


def test_mcp_rejects_malformed_http_and_modern_header_mismatch(client):
    user = signup(client)
    malformed = client.post(
        "/mcp",
        content="{not-json",
        headers={
            "Authorization": f"Bearer {user['accessToken']}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
    )
    assert malformed.status_code == 400, malformed.text

    mismatch = mcp_rpc(
        client,
        "tools/list",
        {},
        token=user["accessToken"],
        protocol_version=LATEST_PROTOCOL_VERSION,
        extra_headers={"Mcp-Method": "tools/call"},
    )
    assert mismatch.status_code == 400, mismatch.text


def test_mcp_host_origin_and_auth_rate_limits(client, monkeypatch):
    from app.core.config import settings
    from app.core.rate_limit import limiter

    user = signup(client)
    bad_host = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "Authorization": f"Bearer {user['accessToken']}",
            "Accept": "application/json, text/event-stream",
            "Host": "untrusted.example:8000",
        },
    )
    assert bad_host.status_code in {400, 421}, bad_host.text

    bad_origin = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "Authorization": f"Bearer {user['accessToken']}",
            "Accept": "application/json, text/event-stream",
            "Origin": "https://untrusted.example",
        },
    )
    assert bad_origin.status_code == 403, bad_origin.text

    limiter.reset()
    monkeypatch.setattr(settings, "mcp_auth_rate_limit_per_minute", 1)
    first = mcp_rpc(client, "tools/list", token=user["accessToken"])
    assert first.status_code == 200, first.text
    second = mcp_rpc(client, "tools/list", token=user["accessToken"], rpc_id=2)
    assert second.status_code == 429, second.text
    assert second.headers.get("retry-after") == "60"


@pytest.mark.parametrize("protocol_version", ["2025-03-26", LATEST_PROTOCOL_VERSION])
def test_mcp_full_order_flow(client, protocol_version):
    user = signup(client, diet="non-vegetarian")
    token = user["accessToken"]
    if protocol_version == LATEST_PROTOCOL_VERSION:
        discovery = mcp_rpc(client, "server/discover", {}, token=token, rpc_id=9, protocol_version=protocol_version)
        assert discovery.status_code == 200, discovery.text
        assert protocol_version in discovery.json()["result"]["supportedVersions"]
    else:
        initialize = mcp_rpc(
            client,
            "initialize",
            {"protocolVersion": protocol_version, "capabilities": {}, "clientInfo": {"name": "pytest", "version": "0.1"}},
            token=token,
        )
        assert initialize.status_code == 200, initialize.text
        assert initialize.json()["result"]["protocolVersion"] == protocol_version
    _, dish = pick_open_restaurant_and_dish(client, user["headers"], city="Bengaluru")

    search = mcp_tool(client, token, "search_restaurants", {"city": "Bengaluru", "openNow": True}, rpc_id=10, protocol_version=protocol_version)
    assert search["count"] > 0
    rest = search["restaurants"][0]

    menu = mcp_tool(client, token, "get_menu", {"restaurantId": rest["id"]}, rpc_id=11, protocol_version=protocol_version)
    assert menu["count"] > 0
    assert menu["recommendations"]
    for rec in menu["recommendations"]:
        assert rec["image"].startswith("http") and "/api/media/dishes/" in rec["image"]
    dish_id = menu["dishes"][0]["id"]

    added = mcp_tool(client, token, "add_to_cart", {"dishId": dish_id, "quantity": 1}, rpc_id=12, protocol_version=protocol_version)
    assert added["cart"]["items"]

    cart = mcp_tool(client, token, "view_cart", {}, rpc_id=13, protocol_version=protocol_version)
    assert len(cart["items"]) == 1

    preview = mcp_tool(client, token, "preview_order", {}, rpc_id=14, protocol_version=protocol_version)
    assert preview["confirmationId"].startswith("cfm_")
    assert preview["total"] > 0

    # A confirmation id alone cannot place an order.
    blocked = mcp_rpc(
        client,
        "tools/call",
        {"name": "place_order", "arguments": {"confirmationId": preview["confirmationId"]}},
        token=token,
        rpc_id=15,
        protocol_version=protocol_version,
    ).json()["result"]
    assert blocked["isError"] is True
    assert "ORDER_APPROVAL_REQUIRED" in blocked["content"][0]["text"]

    approval = mcp_tool(
        client,
        token,
        "approve_order",
        {"confirmationId": preview["confirmationId"], "approvedTotal": preview["total"]},
        rpc_id=16,
        protocol_version=protocol_version,
    )
    assert approval["status"] == "active"

    placed = mcp_tool(client, token, "place_order", {"confirmationId": preview["confirmationId"]}, rpc_id=17, protocol_version=protocol_version)
    assert placed["order"]["orderNumber"].startswith("TWG")
    order_id = placed["order"]["id"]

    tracked = mcp_tool(client, token, "track_order", {}, rpc_id=18, protocol_version=protocol_version)
    assert tracked["order"]["orderId"] == order_id
    assert tracked["tracking"]["simulated"] is True
    assert "simulated" in tracked["note"].lower()

    cancelled = mcp_tool(client, token, "cancel_order", {}, rpc_id=19, protocol_version=protocol_version)
    assert "cancelled" in cancelled["summary"].lower()

    orders = client.get("/api/orders", headers=user["headers"]).json()
    assert orders[0]["status"] == "CANCELLED"


def test_mcp_safety_and_single_use(client):
    user = eval_user(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    token = user["token"]

    peanut_dish = db_find_dish(lambda d, r: d.veg_type == "veg" and "peanut" in (d.allergens or []))
    res = mcp_tool(client, token, "add_to_cart", {"dishId": peanut_dish["dish_id"]}, rpc_id=20)
    assert res["ok"] is False
    assert res["error"]["code"] == "ALLERGEN_VIOLATION"

    nonveg_dish = db_find_dish(lambda d, r: d.veg_type == "nonveg")
    res = mcp_tool(client, token, "add_to_cart", {"dishId": nonveg_dish["dish_id"]}, rpc_id=21)
    assert res["ok"] is False
    assert res["error"]["code"] == "DIET_VIOLATION"

    _, dish = pick_open_restaurant_and_dish(client, user["headers"], city="Bengaluru")
    res = mcp_tool(client, token, "add_to_cart", {"dishId": dish["id"]}, rpc_id=22)
    assert "cart" in res and res.get("ok") is not False
    preview = mcp_tool(client, token, "preview_order", {}, rpc_id=23)
    mcp_tool(
        client,
        token,
        "approve_order",
        {"confirmationId": preview["confirmationId"], "approvedTotal": preview["total"]},
        rpc_id=24,
    )
    placed = mcp_tool(client, token, "place_order", {"confirmationId": preview["confirmationId"]}, rpc_id=25)
    assert placed.get("order")

    # Reuse the same confirmation id after adding a new item
    assert mcp_tool(client, token, "add_to_cart", {"dishId": dish["id"]}, rpc_id=26).get("cart")
    reuse = mcp_tool(client, token, "place_order", {"confirmationId": preview["confirmationId"]}, rpc_id=27)
    assert reuse["ok"] is False
    assert reuse["error"]["code"] == "CONFIRMATION_USED"


def test_mcp_budget_cap_uses_backend_prices(client):
    user = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, user["headers"], city="Bengaluru")
    rejected = mcp_tool(
        client,
        user["accessToken"],
        "add_to_cart",
        {"dishId": dish["id"], "quantity": 1, "budgetCap": 1},
        rpc_id=40,
    )
    assert rejected["ok"] is False
    assert rejected["error"]["code"] == "BUDGET_EXCEEDED"
    assert client.get("/api/cart", headers=user["headers"]).json()["items"] == []


def test_mcp_update_cart_item_changes_and_removes_only_owned_item(client):
    owner = signup(client, diet="non-vegetarian")
    other = signup(client, diet="non-vegetarian")
    _, dish = pick_open_restaurant_and_dish(client, owner["headers"], city="Bengaluru")
    added = mcp_tool(client, owner["accessToken"], "add_to_cart", {"dishId": dish["id"]}, rpc_id=41)
    item_id = added["cart"]["items"][0]["itemId"]

    updated = mcp_tool(
        client,
        owner["accessToken"],
        "update_cart_item",
        {"itemId": item_id, "quantity": 2},
        rpc_id=42,
    )
    assert updated["cart"]["items"][0]["quantity"] == 2

    denied = mcp_tool(
        client,
        other["accessToken"],
        "update_cart_item",
        {"itemId": item_id, "quantity": 3},
        rpc_id=43,
    )
    assert denied["ok"] is False
    assert denied["error"]["code"] == "CART_ITEM_NOT_FOUND"

    removed = mcp_tool(
        client,
        owner["accessToken"],
        "update_cart_item",
        {"itemId": item_id, "quantity": 0},
        rpc_id=44,
    )
    assert removed["empty"] is True
    assert removed["cart"]["items"] == []


def test_mcp_high_value_order_requires_recorded_extra_approval(client):
    from tests.helpers import db_find_dish

    user = signup(client, diet="non-vegetarian")
    dish = db_find_dish(lambda d, r: d.veg_type == "nonveg" and d.price >= 300)
    added = mcp_tool(
        client,
        user["accessToken"],
        "add_to_cart",
        {"dishId": dish["dish_id"], "quantity": 10},
        rpc_id=50,
    )
    assert added["cart"]["items"]
    preview = mcp_tool(client, user["accessToken"], "preview_order", {}, rpc_id=51)
    assert preview["requiresExtraApproval"] is True

    missing_extra = mcp_tool(
        client,
        user["accessToken"],
        "approve_order",
        {"confirmationId": preview["confirmationId"], "approvedTotal": preview["total"]},
        rpc_id=52,
    )
    assert missing_extra["ok"] is False
    assert missing_extra["error"]["code"] == "EXTRA_APPROVAL_REQUIRED"

    approval = mcp_tool(
        client,
        user["accessToken"],
        "approve_order",
        {
            "confirmationId": preview["confirmationId"],
            "approvedTotal": preview["total"],
            "extraApprovedTotal": preview["total"],
        },
        rpc_id=53,
    )
    assert approval["extraChargeApproved"] is True
    placed = mcp_tool(
        client,
        user["accessToken"],
        "place_order",
        {"confirmationId": preview["confirmationId"]},
        rpc_id=54,
    )
    assert placed["order"]["totals"]["total"] > 2000


def test_mcp_cross_user_confirmation_rejected(client):
    alice = eval_user(client, diet="nonveg", city="Bengaluru")
    bob = eval_user(client, diet="nonveg", city="Bengaluru")
    _, dish = pick_open_restaurant_and_dish(client, alice["headers"], city="Bengaluru")
    mcp_tool(client, alice["token"], "add_to_cart", {"dishId": dish["id"]}, rpc_id=30)
    preview = mcp_tool(client, alice["token"], "preview_order", {}, rpc_id=31)
    mcp_tool(
        client,
        alice["token"],
        "approve_order",
        {"confirmationId": preview["confirmationId"], "approvedTotal": preview["total"]},
        rpc_id=32,
    )

    mcp_tool(client, bob["token"], "add_to_cart", {"dishId": dish["id"]}, rpc_id=33)
    res = mcp_tool(client, bob["token"], "place_order", {"confirmationId": preview["confirmationId"]}, rpc_id=34)
    assert res["ok"] is False
    assert res["error"]["code"] == "INVALID_CONFIRMATION"
    assert client.get("/api/orders", headers=bob["headers"]).json() == []
