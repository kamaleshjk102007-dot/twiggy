"""Request-scoped user context for MCP tool calls."""
from __future__ import annotations

from contextvars import ContextVar

current_user_id: ContextVar[str | None] = ContextVar("twiggy_mcp_user_id", default=None)
current_mcp_scopes: ContextVar[frozenset[str]] = ContextVar("twiggy_mcp_scopes", default=frozenset())
current_mcp_auth_failure: ContextVar[tuple[str, str, int] | None] = ContextVar(
    "twiggy_mcp_auth_failure", default=None
)


def set_current_user_id(user_id: str | None):
    return current_user_id.set(user_id)


def set_mcp_identity(
    user_id: str | None,
    scopes: set[str] | frozenset[str],
    auth_failure: tuple[str, str, int] | None = None,
):
    return (
        current_user_id.set(user_id),
        current_mcp_scopes.set(frozenset(scopes)),
        current_mcp_auth_failure.set(auth_failure),
    )


def reset_mcp_identity(tokens) -> None:
    user_token, scope_token, failure_token = tokens
    current_user_id.reset(user_token)
    current_mcp_scopes.reset(scope_token)
    current_mcp_auth_failure.reset(failure_token)


def reset_current_user_id(token) -> None:
    current_user_id.reset(token)


def get_current_user_id() -> str | None:
    return current_user_id.get()
