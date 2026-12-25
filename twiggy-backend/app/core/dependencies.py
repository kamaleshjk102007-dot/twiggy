"""Shared FastAPI dependencies."""
from __future__ import annotations

from datetime import timezone
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.exceptions import UnauthorizedError
from app.core.security import decode_access_token
from app.database.session import get_db
from app.models.user import User
from app.services import auth_service

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token from /api/auth/login or /api/eval/token")

DbSession = Annotated[Session, Depends(get_db)]


def _user_from_credentials(db: Session, credentials: HTTPAuthorizationCredentials | None) -> User | None:
    if credentials is None or not credentials.credentials:
        return None
    claims = decode_access_token(credentials.credentials)
    if not claims:
        return None
    user = auth_service.load_user(db, str(claims.get("sub", "")))
    if user is None or not user.is_active or not _access_token_current(user, claims):
        return None
    return user


def _access_token_current(user: User, claims: dict) -> bool:
    valid_after = user.tokens_valid_after
    if valid_after is None:
        return True
    if valid_after.tzinfo is None:
        valid_after = valid_after.replace(tzinfo=timezone.utc)
    return int(claims.get("iat", 0)) >= int(valid_after.timestamp())


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    if credentials is None:
        raise UnauthorizedError("Sign in to continue.", "UNAUTHORIZED")
    claims = decode_access_token(credentials.credentials)
    if not claims:
        raise UnauthorizedError("Session expired. Please sign in again.", "TOKEN_INVALID")
    user = auth_service.load_user(db, str(claims.get("sub", "")))
    if user is None or not user.is_active or not _access_token_current(user, claims):
        raise UnauthorizedError("Session expired. Please sign in again.", "TOKEN_INVALID")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_optional_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User | None:
    return _user_from_credentials(db, credentials)


OptionalUser = Annotated[User | None, Depends(get_optional_user)]


def authenticate_bearer(db: Session, token: str | None) -> User | None:
    """Used by the MCP transport and SSE endpoints (raw token string)."""
    if not token:
        return None
    claims = decode_access_token(token)
    if not claims:
        return None
    user = auth_service.load_user(db, str(claims.get("sub", "")))
    if user is None or not user.is_active or not _access_token_current(user, claims):
        return None
    return user
