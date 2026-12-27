from __future__ import annotations

import json
import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.core.config import Settings, settings
from app.mcp import server
from app.mcp.oauth import MCP_TOOL_SCOPES
from tests.helpers import mcp_headers, mcp_rpc


RENDER_RESOURCE = "https://twiggy-backend-n1g5.onrender.com/mcp"
RENDER_METADATA = "https://twiggy-backend-n1g5.onrender.com/.well-known/oauth-protected-resource/mcp"


def test_mcp_resource_defaults_to_render_and_allows_explicit_override(monkeypatch):
    monkeypatch.delenv("MCP_OAUTH_RESOURCE", raising=False)
    assert Settings(_env_file=None).mcp_oauth_resource == RENDER_RESOURCE

    override = "https://mcp.example.test/mcp"
    monkeypatch.setenv("MCP_OAUTH_RESOURCE", override)
    assert Settings(_env_file=None).mcp_oauth_resource == override


def test_protected_resource_metadata_uses_configured_resource(monkeypatch):
    from app.main import oauth_protected_resource_metadata_for_mcp

    monkeypatch.setattr(settings, "mcp_oauth_resource", RENDER_RESOURCE)
    metadata = oauth_protected_resource_metadata_for_mcp()

    assert metadata["resource"] == RENDER_RESOURCE
    assert metadata["authorization_servers"] == [settings.logto_issuer]


def test_all_tools_are_discoverable_with_their_exact_oauth_scopes():
    tools = asyncio.run(server.mcp.list_tools())
    by_name = {tool.name: tool for tool in tools}

    assert set(by_name) == set(MCP_TOOL_SCOPES)
    for name, required_scope in MCP_TOOL_SCOPES.items():
        assert by_name[name].meta["securitySchemes"] == [{"type": "oauth2", "scopes": [required_scope]}]
        assert by_name[name].input_schema["type"] == "object"


async def _request_middleware(monkeypatch, method: str, *, authorization: str | None = None):
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    monkeypatch.setattr(settings, "mcp_oauth_resource", RENDER_RESOURCE)
    monkeypatch.setattr(settings, "mcp_auth_rate_limit_per_minute", 0)
    downstream_called = False

    async def unused_downstream(scope, receive, send):
        nonlocal downstream_called
        downstream_called = True

    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method}).encode()
    received = False

    async def receive():
        nonlocal received
        if received:
            return {"type": "http.request", "body": b"", "more_body": False}
        received = True
        return {"type": "http.request", "body": body, "more_body": False}

    sent = []

    async def send(message):
        sent.append(message)

    headers = [(b"content-type", b"application/json")]
    if authorization is not None:
        headers.append((b"authorization", authorization.encode("latin-1")))
    middleware = server.McpAuthMiddleware(unused_downstream)
    await middleware(
        {
            "type": "http",
            "method": "POST",
            "path": "/mcp",
            "headers": headers,
            "client": ("127.0.0.1", 12345),
        },
        receive,
        send,
    )
    start = next(message for message in sent if message["type"] == "http.response.start")
    response_headers = {key.decode().lower(): value.decode() for key, value in start["headers"]}
    return start["status"], response_headers, downstream_called


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["initialize", "tools/list", "tools/call", "notifications/initialized"])
async def test_missing_bearer_gets_metadata_challenge_without_oauth_error(monkeypatch, method):
    status, headers, downstream_called = await _request_middleware(monkeypatch, method)

    assert status == 401
    assert f'resource_metadata="{RENDER_METADATA}"' in headers["www-authenticate"]
    assert 'error="' not in headers["www-authenticate"]
    assert "error_description=" not in headers["www-authenticate"]
    assert downstream_called is False


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["initialize", "tools/list"])
async def test_invalid_bearer_keeps_invalid_token_challenge(monkeypatch, method):
    def reject_token(_token):
        raise server.MCPAuthenticationError("TOKEN_INVALID", "Invalid access token.")

    monkeypatch.setattr(server, "validate_logto_access_token", reject_token)
    status, headers, downstream_called = await _request_middleware(
        monkeypatch, method, authorization="Bearer test-invalid-token"
    )

    assert status == 401
    assert f'resource_metadata="{RENDER_METADATA}"' in headers["www-authenticate"]
    assert 'error="invalid_token"' in headers["www-authenticate"]
    assert 'error_description="Invalid access token."' in headers["www-authenticate"]
    assert downstream_called is False


@pytest.mark.asyncio
async def test_valid_bearer_still_reaches_mcp_with_resolved_identity(monkeypatch):
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    monkeypatch.setattr(settings, "mcp_oauth_resource", RENDER_RESOURCE)
    monkeypatch.setattr(settings, "mcp_auth_rate_limit_per_minute", 0)
    monkeypatch.setattr(
        server,
        "validate_logto_access_token",
        lambda _token: SimpleNamespace(scopes=frozenset({"restaurants:read"})),
    )
    monkeypatch.setattr(server, "session_scope", lambda: nullcontext(object()))
    monkeypatch.setattr(
        server,
        "resolve_active_twiggy_user",
        lambda _db, _principal: SimpleNamespace(id="linked-test-user"),
    )

    delivered_user_ids = []
    sent = []

    async def downstream(_scope, _receive, send):
        delivered_user_ids.append(server.current_user_id.get())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await server.McpAuthMiddleware(downstream)(
        {
            "type": "http",
            "method": "POST",
            "path": "/mcp",
            "headers": [(b"authorization", b"Bearer valid-test-token")],
            "client": ("127.0.0.1", 12345),
        },
        receive,
        send,
    )

    assert delivered_user_ids == ["linked-test-user"]
    assert sent[0]["status"] == 200


@pytest.mark.asyncio
async def test_auth_rejection_logs_only_fixed_token_reason(monkeypatch, caplog):
    caplog.set_level("INFO", logger="twiggy.mcp")
    bearer = "synthetic-access-token-must-not-appear-in-logs"

    def reject(_token):
        raise server.MCPAuthenticationError(
            "TOKEN_INVALID",
            "The token claims must not be logged either.",
            diagnostic_reason="TOKEN_AUDIENCE_MISMATCH",
        )

    monkeypatch.setattr(server, "validate_logto_access_token", reject)
    status, headers, _ = await _request_middleware(monkeypatch, "tools/list", authorization=f"Bearer {bearer}")

    assert status == 401
    assert 'error="invalid_token"' in headers["www-authenticate"]
    assert "MCP authentication rejected reason=TOKEN_AUDIENCE_MISMATCH" in caplog.text
    assert bearer not in caplog.text
    assert "token claims must not be logged" not in caplog.text


@pytest.mark.asyncio
async def test_missing_bearer_logs_only_missing_category(monkeypatch, caplog):
    caplog.set_level("INFO", logger="twiggy.mcp")
    status, _, _ = await _request_middleware(monkeypatch, "initialize")

    assert status == 401
    assert "MCP authentication rejected reason=BEARER_MISSING" in caplog.text
    assert "authorization" not in caplog.text.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["IDENTITY_NOT_LINKED", "USER_DISABLED"])
async def test_identity_rejections_log_only_fixed_reason(monkeypatch, caplog, reason):
    caplog.set_level("INFO", logger="twiggy.mcp")
    monkeypatch.setattr(server, "validate_logto_access_token", lambda _token: SimpleNamespace(scopes=frozenset()))

    def reject_identity(_db, _principal):
        raise server.MCPAuthenticationError(reason, "Sensitive identity details must not be logged.", 403,
                                            diagnostic_reason=reason)

    monkeypatch.setattr(server, "resolve_active_twiggy_user", reject_identity)
    status, headers, _ = await _request_middleware(monkeypatch, "tools/list", authorization="Bearer synthetic-token")

    assert status == 403
    assert 'error="access_denied"' in headers["www-authenticate"]
    assert f"MCP authentication rejected reason={reason}" in caplog.text
    assert "synthetic-token" not in caplog.text
    assert "Sensitive identity details" not in caplog.text


def test_insufficient_scope_logs_only_scope_category(monkeypatch, caplog):
    caplog.set_level("INFO", logger="twiggy.mcp")
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    reset = server.set_mcp_identity("synthetic-user", frozenset({"restaurants:read"}))
    try:
        result = server._run("add_to_cart", {})
    finally:
        server.reset_mcp_identity(reset)

    assert result.is_error is True
    assert "MCP authentication rejected reason=SCOPE_INSUFFICIENT" in caplog.text
    assert "synthetic-user" not in caplog.text


def test_tool_level_invalid_token_challenge_is_preserved(monkeypatch):
    monkeypatch.setattr(settings, "mcp_oauth_resource", RENDER_RESOURCE)
    reset = server.set_mcp_identity(None, frozenset(), ("TOKEN_INVALID", "Invalid access token.", 401))
    try:
        result = server._authentication_tool_error()
    finally:
        server.reset_mcp_identity(reset)

    challenge = result.meta["mcp/www_authenticate"][0]
    assert f'resource_metadata="{RENDER_METADATA}"' in challenge
    assert 'error="invalid_token"' in challenge
    assert 'error_description="The Logto access token is invalid or expired."' in challenge


def test_tool_level_missing_token_challenge_omits_oauth_error_parameters(monkeypatch):
    monkeypatch.setattr(settings, "mcp_oauth_resource", RENDER_RESOURCE)
    reset = server.set_mcp_identity(None, frozenset(), ("UNAUTHORIZED", "Sign in to continue.", 401))
    try:
        result = server._authentication_tool_error()
    finally:
        server.reset_mcp_identity(reset)

    challenge = result.meta["mcp/www_authenticate"][0]
    assert f'resource_metadata="{RENDER_METADATA}"' in challenge
    assert "error=" not in challenge
    assert "error_description=" not in challenge


@pytest.mark.parametrize("tool_name", ["add_to_cart", "place_order", "cancel_order"])
def test_restaurant_scope_cannot_call_cart_or_order_tools(monkeypatch, tool_name):
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    reset = server.set_mcp_identity("synthetic-user", frozenset({"restaurants:read"}))
    try:
        result = server._run(tool_name, {})
    finally:
        server.reset_mcp_identity(reset)

    assert result.is_error is True
    challenge = result.meta["mcp/www_authenticate"][0]
    assert 'error="insufficient_scope"' in challenge
    assert f'scope="{MCP_TOOL_SCOPES[tool_name]}"' in challenge


@pytest.mark.parametrize("tool_name", ["search_restaurants", "get_menu"])
def test_restaurant_scope_allows_read_tools_without_database_access(monkeypatch, tool_name):
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    monkeypatch.setattr(settings, "mcp_read_rate_limit_per_minute", 0)
    monkeypatch.setattr(server, "session_scope", lambda: nullcontext(object()))
    monkeypatch.setattr(
        server.auth_service,
        "load_user",
        lambda _db, user_id: SimpleNamespace(id=user_id, is_active=True),
    )
    monkeypatch.setattr(server, "execute_tool", lambda _db, _user, name, _args: {"tool": name})
    reset = server.set_mcp_identity("synthetic-user", frozenset({"restaurants:read"}))
    try:
        result = server._run(tool_name, {})
    finally:
        server.reset_mcp_identity(reset)

    assert result == {"tool": tool_name}


def test_streamable_http_lifecycle_headers_and_read_only_call(client, monkeypatch):
    monkeypatch.setattr(settings, "mcp_auth_mode", "local")
    monkeypatch.setattr(settings, "mcp_auth_rate_limit_per_minute", 0)
    monkeypatch.setattr(server, "session_scope", lambda: nullcontext(object()))
    monkeypatch.setattr(
        server,
        "authenticate_bearer",
        lambda _db, token: SimpleNamespace(id="synthetic-http-user") if token else None,
    )
    monkeypatch.setattr(
        server.auth_service,
        "load_user",
        lambda _db, user_id: SimpleNamespace(id=user_id, is_active=True),
    )
    monkeypatch.setattr(server, "execute_tool", lambda _db, _user, name, _arguments: {"tool": name, "count": 1})
    token = "synthetic-http-token"
    version = "2025-03-26"

    initialized = mcp_rpc(
        client,
        "initialize",
        {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
        token=token,
    )
    assert initialized.status_code == 200
    assert initialized.headers["content-type"].startswith("application/json")
    assert initialized.json()["result"]["protocolVersion"] == version
    assert "mcp-session-id" not in initialized.headers

    notify_headers = mcp_headers(token)
    notify_headers["Mcp-Protocol-Version"] = version
    notification = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=notify_headers,
    )
    assert notification.status_code == 202

    ping = mcp_rpc(client, "ping", {}, token=token, extra_headers={"Mcp-Protocol-Version": version})
    assert ping.status_code == 200
    assert ping.headers["content-type"].startswith("application/json")
    assert ping.json()["result"] == {}

    listing = mcp_rpc(client, "tools/list", {}, token=token, extra_headers={"Mcp-Protocol-Version": version})
    assert listing.status_code == 200
    assert listing.headers["content-type"].startswith("application/json")
    assert set(tool["name"] for tool in listing.json()["result"]["tools"]) == set(MCP_TOOL_SCOPES)

    read_call = mcp_rpc(
        client,
        "tools/call",
        {"name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
        token=token,
        extra_headers={"Mcp-Protocol-Version": version},
    )
    assert read_call.status_code == 200
    assert read_call.json()["result"]["structuredContent"] == {"tool": "search_restaurants", "count": 1}

    invalid_content_type = client.post(
        "/mcp",
        content='{"jsonrpc":"2.0","id":9,"method":"ping"}',
        headers={**mcp_headers(token), "Content-Type": "text/plain"},
    )
    assert invalid_content_type.status_code == 400
    assert invalid_content_type.text == "Invalid Content-Type header"

    invalid_accept = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 10, "method": "ping"},
        headers={**mcp_headers(token), "Accept": "text/event-stream"},
    )
    assert invalid_accept.status_code == 406

    malformed = client.post(
        "/mcp",
        content="{not-json",
        headers=mcp_headers(token),
    )
    assert malformed.status_code == 400

    unsupported = mcp_rpc(
        client,
        "ping",
        {},
        token=token,
        protocol_version="2026-08-01",
    )
    assert unsupported.status_code == 400

    # This SDK instance is configured stateless: it does not issue session IDs,
    # and non-POST methods are explicitly rejected without needing a session.
    get_response = client.get("/mcp", headers={**mcp_headers(token), "Accept": "text/event-stream"})
    delete_response = client.delete("/mcp", headers=mcp_headers(token))
    assert get_response.status_code == 405
    assert delete_response.status_code == 405
