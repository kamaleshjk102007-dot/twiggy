from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.core.config import Settings, settings
from app.mcp import server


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
