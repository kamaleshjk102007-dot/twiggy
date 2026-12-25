"""Auth endpoints: /api/auth/* and /api/eval/token."""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, Request, status

from app.core.config import settings
from app.core.dependencies import CurrentUser, DbSession
from app.core.exceptions import AppError, ForbiddenError
from app.core.rate_limit import auth_rate_limit
from app.schemas.auth import (
    EvalTokenRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    SignupRequest,
)
from app.services import auth_service
from app.utils.serializers import user_to_dict

router = APIRouter(prefix="/api/auth", tags=["auth"])
eval_router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, db: DbSession):
    auth_rate_limit(request, "signup")
    result = auth_service.signup(db, payload.model_dump())
    return {
        "accessToken": result["accessToken"],
        "refreshToken": result["refreshToken"],
        "user": user_to_dict(result["user"]),
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request, db: DbSession):
    auth_rate_limit(request, "login")
    result = auth_service.login(db, payload.email, payload.password)
    return {
        "accessToken": result["accessToken"],
        "refreshToken": result["refreshToken"],
        "user": user_to_dict(result["user"]),
    }


@router.post("/refresh")
def refresh(payload: RefreshRequest, request: Request, db: DbSession):
    auth_rate_limit(request, "refresh")
    result = auth_service.refresh(db, payload.refreshToken)
    return {
        "accessToken": result["accessToken"],
        "refreshToken": result["refreshToken"],
        "user": user_to_dict(result["user"]),
    }


@router.post("/logout", response_model=MessageResponse)
def logout(payload: RefreshRequest | None = None, db: DbSession = None):
    raw = payload.refreshToken if payload else None
    auth_service.logout(db, raw)
    return {"message": "Signed out."}


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: DbSession):
    auth_rate_limit(request, "forgot")
    return auth_service.forgot_password(db, payload.email)


@router.get("/me")
def get_me(user: CurrentUser):
    return user_to_dict(user)


@eval_router.post("/token")
def eval_token(
    payload: EvalTokenRequest,
    request: Request,
    db: DbSession,
    x_eval_secret: str | None = Header(default=None, alias="X-Eval-Secret"),
):
    """Create a fresh isolated user and return a bearer token.

    If EVAL_TOKEN_SECRET is configured, the X-Eval-Secret header must match it.
    """
    if settings.is_production and not settings.eval_token_secret:
        raise AppError("Eval-token issuance is disabled because EVAL_TOKEN_SECRET is not configured.", 503, "EVAL_DISABLED")
    if settings.eval_token_secret:
        if not x_eval_secret or not hmac.compare_digest(x_eval_secret, settings.eval_token_secret):
            raise ForbiddenError("A valid X-Eval-Secret header is required.", "EVAL_SECRET_REQUIRED")
    auth_rate_limit(request, "eval")
    result = auth_service.create_eval_user(
        db,
        diet=payload.diet,
        allergens=payload.allergens or [],
        city=payload.city,
        budget=payload.budget,
    )
    return {"token": result["token"], "tokenType": "Bearer", "userId": result["userId"]}
