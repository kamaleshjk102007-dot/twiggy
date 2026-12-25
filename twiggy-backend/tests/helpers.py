"""Shared test helpers."""
from __future__ import annotations

import json
import re
import uuid
from typing import Callable

from sqlalchemy import select

from app.database.session import session_scope
from app.models.dish import Dish
from app.models.restaurant import Restaurant


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}+{uuid.uuid4().hex[:10]}@test.twiggy.local"


def signup(
    client,
    *,
    email: str | None = None,
    password: str = "Password123",
    full_name: str = "Test User",
    city: str = "Bengaluru",
    diet: str = "vegetarian",
    allergens: list[str] | None = None,
    address: str = "12 MG Road",
    default_budget: int = 400,
) -> dict:
    payload = {
        "email": email or unique_email(),
        "password": password,
        "fullName": full_name,
        "city": city,
        "dietaryPreference": diet,
        "allergens": allergens or [],
        "address": address,
        "defaultBudget": default_budget,
    }
    r = client.post("/api/auth/signup", json=payload)
    assert r.status_code == 201, r.text
    data = r.json()
    return {
        **data,
        "email": payload["email"],
        "password": password,
        "headers": {"Authorization": f"Bearer {data['accessToken']}"},
    }


def eval_user(
    client,
    *,
    diet: str,
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> dict:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    r = client.post("/api/eval/token", json=payload)
    assert r.status_code == 200, r.text
    data = r.json()
    return {
        "token": data["token"],
        "userId": data["userId"],
        "headers": {"Authorization": f"Bearer {data['token']}"},
    }


def menu_dishes(client, restaurant_id: str, headers: dict | None = None) -> list[dict]:
    r = client.get(f"/api/restaurants/{restaurant_id}/menu", headers=headers or {})
    assert r.status_code == 200, r.text
    data = r.json()
    dishes: list[dict] = []
    for category in data:
        dishes.extend(category.get("dishes", []))
    return dishes


def pick_open_restaurant_and_dish(
    client,
    headers: dict | None,
    city: str = "Bengaluru",
    predicate: Callable[[dict], bool] | None = None,
) -> tuple[dict, dict]:
    r = client.get(
        "/api/restaurants",
        params={"city": city, "openNow": "true"},
        headers=headers or {},
    )
    assert r.status_code == 200, r.text
    for rest in r.json():
        dishes = menu_dishes(client, rest["id"], headers=headers)
        for d in dishes:
            if predicate is None or predicate(d):
                return rest, d
    raise AssertionError(f"No matching dish found in {city}")


def db_find_dish(predicate: Callable[[Dish, Restaurant], bool], require_open: bool = True) -> dict:
    with session_scope() as db:
        rests = {r.id: r for r in db.execute(select(Restaurant)).scalars().all()}
        dishes = db.execute(select(Dish).order_by(Dish.id)).scalars().all()
        for d in dishes:
            r = rests[d.restaurant_id]
            if require_open and not r.is_open:
                continue
            if predicate(d, r):
                return {
                    "dish_id": d.id,
                    "dish_name": d.name,
                    "price": int(d.price),
                    "veg_type": d.veg_type,
                    "jain_friendly": bool(d.jain_friendly),
                    "allergens": list(d.allergens or []),
                    "restaurant_id": r.id,
                    "restaurant_name": r.name,
                    "city": r.city,
                    "is_open": bool(r.is_open),
                }
    raise AssertionError("No matching dish in dataset")


def parse_sse(text: str) -> list[dict]:
    events: list[dict] = []
    for block in text.split("\n\n"):
        for line in block.split("\n"):
            line = line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload and payload != "[DONE]":
                events.append(json.loads(payload))
    return events


def mcp_headers(token: str | None = None) -> dict:
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def mcp_rpc(
    client,
    method: str,
    params: dict | None = None,
    token: str | None = None,
    rpc_id: int = 1,
    protocol_version: str | None = None,
    extra_headers: dict[str, str] | None = None,
):
    body: dict = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
    headers = mcp_headers(token)
    # MCP 2026-07-28+ uses per-request metadata and headers instead of the
    # initialize handshake. Build that envelope even for unsupported modern
    # versions so protocol rejection can be tested over the real HTTP route.
    if protocol_version and protocol_version >= "2026-07-28":
        request_params = dict(params or {})
        request_params["_meta"] = {
            "io.modelcontextprotocol/protocolVersion": protocol_version,
            "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": "twiggy-tests", "version": "1.0"},
        }
        body["params"] = request_params
        headers["Mcp-Protocol-Version"] = protocol_version
        headers["Mcp-Method"] = method
        if method == "tools/call" and isinstance(request_params.get("name"), str):
            headers["Mcp-Name"] = request_params["name"]
    elif params is not None:
        body["params"] = params
    if extra_headers:
        headers.update(extra_headers)
    return client.post("/mcp", json=body, headers=headers)


def mcp_tool(
    client,
    token: str | None,
    name: str,
    arguments: dict | None = None,
    rpc_id: int = 1,
    protocol_version: str | None = None,
) -> dict:
    r = mcp_rpc(
        client,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
        token=token,
        rpc_id=rpc_id,
        protocol_version=protocol_version,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert "result" in data, data
    result = data["result"]
    if result.get("isError"):
        text = ((result.get("content") or [{}])[0]).get("text", "TOOL_ERROR: Tool failed.")
        match = re.search(r"\b([A-Z][A-Z0-9_]{2,}):\s*(.*)", text)
        code, message = (match.group(1), match.group(2)) if match else ("TOOL_ERROR", text)
        return {"ok": False, "error": {"code": code, "message": message or text}}
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and structured:
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    text = ((result.get("content") or [{}])[0]).get("text", "{}")
    return json.loads(text)


def approve_order(client, user: dict, preview: dict, *, extra: bool = False, address_id: str | None = None):
    payload = {
        "confirmationId": preview["confirmationId"],
        "approvedTotal": preview["total"],
        "addressId": address_id,
    }
    if extra:
        payload["extraApprovedTotal"] = preview["total"]
    response = client.post("/api/orders/approve", json=payload, headers=user["headers"])
    assert response.status_code == 200, response.text
    return response.json()
