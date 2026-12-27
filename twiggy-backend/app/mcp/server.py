"""MCP server: Streamable HTTP at POST /mcp with Bearer auth.

Exposes ten tools, including cart updates and a separate approval action:
  search_restaurants, get_menu, add_to_cart, view_cart,
  preview_order, approve_order, place_order, track_order, cancel_order

Every tool calls the same tool router / commerce services as the REST API and
the Genie agent. The authenticated user comes from the Bearer access token.
"""
from __future__ import annotations

import json
import logging
from typing import Annotated, Any, Literal

import anyio
from pydantic import Field
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from app.agent.tool_router import MCP_TOOLS, TOOL_BY_NAME, execute_tool
from app.core.config import settings
from app.core.dependencies import authenticate_bearer
from app.core.exceptions import AppError
from app.core.rate_limit import limiter
from app.database.session import session_scope
from app.mcp.auth import (
    current_mcp_auth_failure,
    current_mcp_scopes,
    current_user_id,
    reset_mcp_identity,
    set_mcp_identity,
)
from app.mcp.oauth import (
    MCPAuthenticationError,
    MCP_TOOL_SCOPES,
    resolve_active_twiggy_user,
    validate_logto_access_token,
)
from app.services import auth_service

logger = logging.getLogger("twiggy.mcp")

_AUTH_DIAGNOSTIC_REASONS = frozenset(
    {
        "AUTHENTICATION_REJECTED",
        "BEARER_MISSING",
        "LOCAL_TOKEN_INVALID",
        "TOKEN_SIZE_INVALID",
        "TOKEN_MALFORMED",
        "TOKEN_HEADER_INVALID",
        "TOKEN_ALGORITHM_REJECTED",
        "TOKEN_KID_MISSING",
        "JWKS_UNAVAILABLE",
        "JWKS_KEY_NOT_FOUND",
        "JWKS_KEY_PROFILE_MISMATCH",
        "TOKEN_SIGNATURE_INVALID",
        "TOKEN_ISSUER_MISMATCH",
        "TOKEN_AUDIENCE_MISMATCH",
        "TOKEN_EXPIRED",
        "TOKEN_NOT_YET_VALID",
        "TOKEN_ISSUED_AT_INVALID",
        "TOKEN_REQUIRED_CLAIM_MISSING",
        "TOKEN_CLAIMS_INVALID",
        "TOKEN_SUBJECT_INVALID",
        "TOKEN_SCOPE_MISSING",
        "IDENTITY_NOT_LINKED",
        "USER_DISABLED",
        "SCOPE_INSUFFICIENT",
    }
)


def _log_auth_rejection(reason: str) -> None:
    """Log only a fixed category; never log credentials, claims, or exceptions."""
    category = reason if reason in _AUTH_DIAGNOSTIC_REASONS else "AUTHENTICATION_REJECTED"
    logger.info("MCP authentication rejected reason=%s", category)


def _rate_check(key: str, limit: int) -> None:
    if limit > 0:
        limiter.check(key, limit)


def _oauth_security_meta(tool_name: str) -> dict:
    return {"securitySchemes": [{"type": "oauth2", "scopes": [MCP_TOOL_SCOPES[tool_name]]}]}


def _resource_metadata_url() -> str:
    resource = settings.mcp_oauth_resource.rstrip("/")
    return f"{resource.split('/mcp', 1)[0]}/.well-known/oauth-protected-resource/mcp"


def _oauth_challenge(
    error: str | None = None,
    description: str | None = None,
    required_scope: str | None = None,
) -> str:
    def quote(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")

    fields = [f'Bearer resource_metadata="{_resource_metadata_url()}"']
    if error is not None:
        fields.append(f'error="{quote(error)}"')
    if description is not None:
        fields.append(f'error_description="{quote(description)}"')
    if required_scope:
        fields.append(f'scope="{quote(required_scope)}"')
    return ", ".join(fields)


def _oauth_tool_error(
    error: str | None,
    description: str,
    *,
    required_scope: str | None = None,
) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=f"AUTH_REQUIRED: {description}")],
        isError=True,
        # RFC 6750 omits OAuth error parameters when no bearer credential was
        # supplied. Keep the human-readable explanation in tool content only.
        _meta={
            "mcp/www_authenticate": [
                _oauth_challenge(error, description if error is not None else None, required_scope)
            ]
        },
    )


def _authentication_tool_error(required_scope: str | None = None) -> CallToolResult:
    if required_scope:
        return _oauth_tool_error(
            "insufficient_scope",
            f"The {required_scope} permission is required for this tool.",
            required_scope=required_scope,
        )

    failure = current_mcp_auth_failure.get()
    code = failure[0] if failure else "UNAUTHORIZED"
    if code == "UNAUTHORIZED":
        return _oauth_tool_error(None, "A Logto access token is required.")
    if code in {"IDENTITY_NOT_LINKED", "USER_DISABLED"}:
        return _oauth_tool_error("access_denied", "This Logto identity is not linked to an active Twiggy account.")
    if code == "TOKEN_INVALID":
        return _oauth_tool_error("invalid_token", "The Logto access token is invalid or expired.")
    return _oauth_tool_error("invalid_token", "A Logto access token is required.")


async def _mcp_method_from_request(scope, receive):
    """Read and replay a legacy JSON-RPC request to identify tools/call."""
    if scope.get("method", "").upper() != "POST":
        return None, receive

    messages: list[dict] = []
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        messages.append(message)
        if message.get("type") != "http.request":
            break
        chunk = message.get("body", b"")
        chunks.append(chunk)
        size += len(chunk)
        if size > 1_048_576 or not message.get("more_body", False):
            break

    method = None
    if size <= 1_048_576:
        try:
            request = json.loads(b"".join(chunks))
            method = request.get("method") if isinstance(request, dict) else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass

    async def replay_receive():
        if messages:
            return messages.pop(0)
        return await receive()

    return method, replay_receive

mcp = MCPServer(
    "twiggy",
    instructions=(
        "Twiggy food ordering tools. Authenticate locally with a Twiggy access token as a Bearer token. "
        "In Logto mode, authenticate with a Logto access token. All prices, fees, safety checks and "
        "confirmation ids are calculated by the backend."
    ),
)


def _run(name: str, arguments: dict) -> dict[str, Any] | CallToolResult:
    user_id = current_user_id.get()
    if not user_id:
        if settings.mcp_auth_mode.lower() == "logto":
            return _authentication_tool_error()
        raise ToolError("UNAUTHORIZED: Sign in to continue.")
    required_scope = MCP_TOOL_SCOPES[name]
    if settings.mcp_auth_mode.lower() == "logto" and required_scope not in current_mcp_scopes.get():
        _log_auth_rejection("SCOPE_INSUFFICIENT")
        return _authentication_tool_error(required_scope)
    with session_scope() as db:
        user = auth_service.load_user(db, user_id)
        if user is None or not user.is_active:
            if settings.mcp_auth_mode.lower() == "logto":
                return _oauth_tool_error("access_denied", "This Twiggy account is not active.")
            raise ToolError("UNAUTHORIZED: Sign in to continue.")
        try:
            read_tools = {"search_restaurants", "get_menu"}
            write_tools = {"add_to_cart", "update_cart_item", "preview_order", "approve_order", "place_order", "track_order", "cancel_order"}
            if name in read_tools:
                _rate_check(f"mcp-read:{user.id}:{name}", settings.mcp_read_rate_limit_per_minute)
            elif name in write_tools:
                _rate_check(f"mcp-write:{user.id}:{name}", settings.mcp_write_rate_limit_per_minute)
            if name in {"place_order", "cancel_order"}:
                _rate_check(f"mcp-order:{user.id}:{name}", settings.mcp_order_rate_limit_per_minute)
            return execute_tool(db, user, name, arguments)
        except AppError as exc:
            db.rollback()
            raise ToolError(f"{exc.code}: {exc.message}") from exc
        except Exception:  # noqa: BLE001
            db.rollback()
            # Database and provider exceptions can include submitted values or
            # connection diagnostics. Keep both the log and client response
            # free of exception text and traceback context.
            logger.error("MCP tool %s failed (internal error)", name)
            raise ToolError("TOOL_ERROR: The action could not be completed.") from None


@mcp.tool(
    name="search_restaurants",
    description=TOOL_BY_NAME["search_restaurants"].description,
    annotations=ToolAnnotations(title="Search restaurants", read_only_hint=True, idempotent_hint=True, open_world_hint=False),
    meta=_oauth_security_meta("search_restaurants"),
    structured_output=True,
)
def search_restaurants(
    query: Annotated[str | None, Field(description="Optional words in the restaurant name, cuisine, or description.", max_length=120)] = None,
    cuisine: Annotated[str | None, Field(description="Cuisine name, such as South Indian or Pizza.", max_length=80)] = None,
    city: Annotated[str | None, Field(description="City name. Defaults to the signed-in user's saved city.", max_length=80)] = None,
    vegOnly: Annotated[bool | None, Field(description="When true, return vegetarian restaurants only.")] = None,
    jainFriendly: Annotated[bool | None, Field(description="When true, prefer restaurants with Jain-friendly dishes.")] = None,
    openNow: Annotated[bool, Field(description="Return open restaurants only. Defaults to true.")] = True,
    maxPrice: Annotated[int | None, Field(description="Maximum dish price in INR.", ge=0, le=100000)] = None,
    minRating: Annotated[float | None, Field(description="Minimum restaurant rating from 0 to 5.", ge=0, le=5)] = None,
    maxEta: Annotated[int | None, Field(description="Maximum delivery estimate in minutes.", ge=1, le=600)] = None,
    sort: Annotated[Literal["rating", "eta", "price", "popular"] | None, Field(description="Sort by rating, eta, price, or popularity.")] = None,
    limit: Annotated[int, Field(description="Maximum number of results (1 to 20).", ge=1, le=20)] = 8,
) -> dict[str, Any]:
    return _run(
        "search_restaurants",
        {
            "query": query,
            "cuisine": cuisine,
            "city": city,
            "vegOnly": vegOnly,
            "jainFriendly": jainFriendly,
            "openNow": openNow,
            "maxPrice": maxPrice,
            "minRating": minRating,
            "maxEta": maxEta,
            "sort": sort,
            "limit": limit,
        },
    )


@mcp.tool(
    name="get_menu",
    description=TOOL_BY_NAME["get_menu"].description,
    annotations=ToolAnnotations(title="Get restaurant menu", read_only_hint=True, idempotent_hint=True, open_world_hint=False),
    meta=_oauth_security_meta("get_menu"),
    structured_output=True,
)
def get_menu(
    restaurantId: Annotated[str, Field(description="Restaurant id returned by search_restaurants.", min_length=1, max_length=16)],
    query: Annotated[str | None, Field(description="Optional words that must appear in dish names.", max_length=120)] = None,
    category: Annotated[str | None, Field(description="Optional menu category.", max_length=80)] = None,
    maxPrice: Annotated[int | None, Field(description="Maximum dish price in INR.", ge=0, le=100000)] = None,
    spiceMin: Annotated[int | None, Field(description="Minimum spice level: 0 mild through 3 very spicy.", ge=0, le=3)] = None,
    spiceMax: Annotated[int | None, Field(description="Maximum spice level: 0 mild through 3 very spicy.", ge=0, le=3)] = None,
    limit: Annotated[int, Field(description="Maximum number of dishes (1 to 60).", ge=1, le=60)] = 50,
    recommendQuery: Annotated[str | None, Field(description="Optional words to use when selecting recommendation cards.", max_length=120)] = None,
    recommendBudget: Annotated[int | None, Field(description="Maximum recommendation total, including estimated fees and taxes, in INR.", ge=0, le=100000)] = None,
    recommendQuantity: Annotated[int, Field(description="Quantity used for recommendation budget calculations.", ge=1, le=10)] = 1,
    recommendSpiceMin: Annotated[int | None, Field(description="Minimum recommendation spice level from 0 to 3.", ge=0, le=3)] = None,
    recommendSpiceMax: Annotated[int | None, Field(description="Maximum recommendation spice level from 0 to 3.", ge=0, le=3)] = None,
    recommendDiet: Annotated[Literal["veg", "jain", "eggetarian", "nonveg"] | None, Field(description="Optional diet for recommendations.")] = None,
    recommendAllergens: Annotated[list[str] | None, Field(description="Additional allergens to exclude from recommendations.", max_length=30)] = None,
) -> dict[str, Any]:
    return _run(
        "get_menu",
        {
            "restaurantId": restaurantId,
            "query": query,
            "category": category,
            "maxPrice": maxPrice,
            "spiceMin": spiceMin,
            "spiceMax": spiceMax,
            "limit": limit,
            "recommendQuery": recommendQuery,
            "recommendBudget": recommendBudget,
            "recommendQuantity": recommendQuantity,
            "recommendSpiceMin": recommendSpiceMin,
            "recommendSpiceMax": recommendSpiceMax,
            "recommendDiet": recommendDiet,
            "recommendAllergens": recommendAllergens,
        },
    )


@mcp.tool(
    name="add_to_cart",
    description=TOOL_BY_NAME["add_to_cart"].description,
    annotations=ToolAnnotations(title="Add dish to cart", read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False),
    meta=_oauth_security_meta("add_to_cart"),
    structured_output=True,
)
def add_to_cart(
    dishId: Annotated[str, Field(description="Dish id returned by get_menu.", min_length=1, max_length=16)],
    quantity: Annotated[int, Field(description="Number of servings to add (1 to 10).", ge=1, le=10)] = 1,
    budgetCap: Annotated[int | None, Field(description="Hard maximum cart total in INR. The backend checks current database prices and rejects an over-budget change.", ge=0, le=100000)] = None,
) -> dict[str, Any]:
    return _run("add_to_cart", {"dishId": dishId, "quantity": quantity, "budgetCap": budgetCap})


@mcp.tool(
    name="view_cart",
    description=TOOL_BY_NAME["view_cart"].description,
    annotations=ToolAnnotations(title="View cart", read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False),
    meta=_oauth_security_meta("view_cart"),
    structured_output=True,
)
def view_cart() -> dict[str, Any]:
    return _run("view_cart", {})


@mcp.tool(
    name="update_cart_item",
    description=TOOL_BY_NAME["update_cart_item"].description,
    annotations=ToolAnnotations(title="Update cart item", read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False),
    meta=_oauth_security_meta("update_cart_item"),
    structured_output=True,
)
def update_cart_item(
    itemId: Annotated[str, Field(description="Cart item id returned by view_cart.", min_length=1, max_length=36)],
    quantity: Annotated[int, Field(description="New quantity, from 0 to 10. Use 0 to remove the item.", ge=0, le=10)],
) -> dict[str, Any]:
    return _run("update_cart_item", {"itemId": itemId, "quantity": quantity})


@mcp.tool(
    name="preview_order",
    description=TOOL_BY_NAME["preview_order"].description,
    annotations=ToolAnnotations(title="Preview order", read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False),
    meta=_oauth_security_meta("preview_order"),
    structured_output=True,
)
def preview_order(
    addressId: Annotated[str | None, Field(description="Optional saved delivery address id. Defaults to the user's default address.", max_length=36)] = None,
) -> dict[str, Any]:
    return _run("preview_order", {"addressId": addressId})


@mcp.tool(
    name="approve_order",
    description=TOOL_BY_NAME["approve_order"].description,
    annotations=ToolAnnotations(title="Approve order preview", read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False),
    meta=_oauth_security_meta("approve_order"),
    structured_output=True,
)
def approve_order(
    confirmationId: Annotated[str, Field(description="Current confirmation id returned by preview_order.", min_length=20, max_length=80)],
    approvedTotal: Annotated[int, Field(description="Exact final amount in INR that the user approved.", ge=0, le=1000000)],
    extraApprovedTotal: Annotated[int | None, Field(description="For a high-value order only, exact total separately approved by the user.", ge=0, le=1000000)] = None,
    addressId: Annotated[str | None, Field(description="The saved delivery address used in the preview.", max_length=36)] = None,
) -> dict[str, Any]:
    return _run("approve_order", {
        "confirmationId": confirmationId,
        "approvedTotal": approvedTotal,
        "extraApprovedTotal": extraApprovedTotal,
        "addressId": addressId,
    })


@mcp.tool(
    name="place_order",
    description=TOOL_BY_NAME["place_order"].description,
    annotations=ToolAnnotations(title="Place approved order", read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False),
    meta=_oauth_security_meta("place_order"),
    structured_output=True,
)
def place_order(
    confirmationId: Annotated[str, Field(description="Confirmation id for a preview already approved by approve_order.", min_length=20, max_length=80)],
    addressId: Annotated[str | None, Field(description="The saved address used in the preview, when selected explicitly.", max_length=36)] = None,
) -> dict[str, Any]:
    return _run(
        "place_order",
        {"confirmationId": confirmationId, "addressId": addressId},
    )


@mcp.tool(
    name="track_order",
    description=TOOL_BY_NAME["track_order"].description,
    annotations=ToolAnnotations(title="Track order", read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False),
    meta=_oauth_security_meta("track_order"),
    structured_output=True,
)
def track_order(orderId: Annotated[str | None, Field(description="Order id. Defaults to the most recent order.", max_length=36)] = None) -> dict[str, Any]:
    return _run("track_order", {"orderId": orderId})


@mcp.tool(
    name="cancel_order",
    description=TOOL_BY_NAME["cancel_order"].description,
    annotations=ToolAnnotations(title="Cancel order", read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False),
    meta=_oauth_security_meta("cancel_order"),
    structured_output=True,
)
def cancel_order(orderId: Annotated[str | None, Field(description="Order id. Defaults to the most recent order.", max_length=36)] = None) -> dict[str, Any]:
    return _run("cancel_order", {"orderId": orderId})


# Existing MCP tools remain available, including cart updates. approve_order is
# the separately recorded approval step required before place_order.
assert sorted(t.name for t in MCP_TOOLS) == sorted(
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


class McpAuthMiddleware:
    """Validate MCP bearer tokens and route OAuth challenges to their protocol layer."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in (scope.get("headers") or [])
        }
        client = scope.get("client") or ("unknown", 0)
        try:
            _rate_check(f"mcp-auth:{client[0]}", settings.mcp_auth_rate_limit_per_minute)
        except AppError as exc:
            body = json.dumps({"detail": exc.message, "code": exc.code}).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": exc.status_code,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"retry-after", b"60"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        auth = headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        user_id: str | None = None
        scopes: frozenset[str] = frozenset()
        auth_error = MCPAuthenticationError(
            "UNAUTHORIZED", "Sign in to continue.", diagnostic_reason="BEARER_MISSING"
        )
        mode = settings.mcp_auth_mode.lower()
        if token and mode == "logto":
            try:
                principal = await anyio.to_thread.run_sync(validate_logto_access_token, token)
                with session_scope() as db:
                    user = resolve_active_twiggy_user(db, principal)
                    user_id = user.id
                scopes = principal.scopes
            except MCPAuthenticationError as exc:
                auth_error = exc
        elif token and mode == "local":
            with session_scope() as db:
                user = authenticate_bearer(db, token)
                if user is not None:
                    user_id = user.id
                    # Local tokens are accepted only in non-production/test mode.
                    scopes = frozenset(MCP_TOOL_SCOPES.values())
                else:
                    auth_error = MCPAuthenticationError(
                        "UNAUTHORIZED", "Sign in to continue.", diagnostic_reason="LOCAL_TOKEN_INVALID"
                    )

        if mode == "logto":
            if not user_id:
                _log_auth_rejection(auth_error.diagnostic_reason)
            # Keep discovery/listing protected by an HTTP challenge, while a
            # tools/call request reaches the handler and gets an MCP result
            # with ChatGPT's required mcp/www_authenticate metadata.
            request_method = headers.get("mcp-method")
            replay_receive = receive
            if not user_id and scope.get("method", "").upper() == "POST":
                # The routing header is untrusted input. Use the JSON-RPC body
                # method for auth decisions so a forged `Mcp-Method: tools/call`
                # cannot expose tools/list without a bearer token.
                request_method, replay_receive = await _mcp_method_from_request(scope, receive)
            if not user_id and (not token or request_method != "tools/call"):
                failure = auth_error
                challenge_error = "invalid_token" if token else None
                if failure.code in {"IDENTITY_NOT_LINKED", "USER_DISABLED"}:
                    challenge_error = "access_denied"
                challenge = _oauth_challenge(
                    challenge_error,
                    failure.message if challenge_error is not None else None,
                )
                body = json.dumps({"detail": failure.message, "code": failure.code}).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": failure.status_code,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"www-authenticate", challenge.encode("latin-1")),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

            failure_context = None if user_id else (auth_error.code, auth_error.message, auth_error.status_code)
            reset_tokens = set_mcp_identity(user_id, scopes, failure_context)
            try:
                await self.app(scope, replay_receive, send)
            finally:
                reset_mcp_identity(reset_tokens)
            return

        if not user_id:
            _log_auth_rejection(auth_error.diagnostic_reason)
            body = json.dumps({"detail": auth_error.message, "code": auth_error.code}).encode("utf-8")
            challenge = f'Bearer resource_metadata="{_resource_metadata_url()}"'
            if token:
                challenge += ', error="invalid_token"'
            if auth_error.status_code != 401:
                challenge = f'Bearer resource_metadata="{_resource_metadata_url()}"'
            await send(
                {
                    "type": "http.response.start",
                    "status": auth_error.status_code,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"www-authenticate", challenge.encode("latin-1")),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        reset_tokens = set_mcp_identity(user_id, scopes)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_mcp_identity(reset_tokens)


raw_mcp_app = mcp.streamable_http_app(
    json_response=True,
    stateless_http=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=settings.mcp_allowed_hosts,
        allowed_origins=settings.mcp_allowed_origins,
    ),
)
mcp_http_app = McpAuthMiddleware(raw_mcp_app)
