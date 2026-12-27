"""Authenticated customer account connections for ChatGPT / Logto."""
from __future__ import annotations

import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.dependencies import CurrentUser, DbSession
from app.core.exceptions import AppError, ForbiddenError
from app.core.rate_limit import limiter
from app.core.security import verify_password
from app.database.session import session_scope
from app.mcp.oauth import MCPAuthenticationError, link_logto_subject, validate_logto_id_token
from app.models.external_identity import ExternalIdentity
from app.models.oauth_link_transaction import OAuthLinkTransaction
from app.schemas.account_connections import UnlinkChatGPTRequest
from app.services import logto_linking
from app.services.audit_service import audit

router = APIRouter(prefix="/api/auth/connections", tags=["account connections"])

logger = logging.getLogger("twiggy.account_connections")

_START_COOKIE = "twiggy_logto_link"
_RESULT_COOKIE = "twiggy_logto_link_result"
_COOKIE_PATH = "/api/auth/connections/chatgpt"
_TRANSACTION_TTL_SECONDS = 600


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _expired(value: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value <= _now()


def _secure_cookie() -> bool:
    return urlparse(settings.logto_redirect_uri).scheme.lower() == "https"


def _link_cookie_samesite() -> str:
    # The browser starts linking from a different site (for example,
    # localhost:3000 -> *.onrender.com). Cross-site fetches require None;
    # Secure is enabled alongside it for HTTPS callbacks. Keep local HTTP
    # development on Lax because browsers reject SameSite=None without Secure.
    return "none" if _secure_cookie() else "lax"


def _set_link_cookie(response: Response, name: str, value: str) -> None:
    response.set_cookie(
        name,
        value,
        max_age=_TRANSACTION_TTL_SECONDS,
        path=_COOKIE_PATH,
        secure=_secure_cookie(),
        httponly=True,
        samesite=_link_cookie_samesite(),
    )


def _clear_link_cookie(response: Response, name: str) -> None:
    response.delete_cookie(
        name,
        path=_COOKIE_PATH,
        secure=_secure_cookie(),
        httponly=True,
        samesite=_link_cookie_samesite(),
    )


def _log_callback_rejection(category: str) -> None:
    """Log only fixed callback failure categories; never include request data."""
    logger.warning("Logto account-link callback rejected category=%s", category)


def _require_browser_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    allowed = {value.rstrip("/") for value in settings.allowed_origins}
    if not origin or origin.rstrip("/") not in allowed:
        raise ForbiddenError(
            "This account connection request came from an untrusted origin.",
            "ORIGIN_NOT_ALLOWED",
        )


def _frontend_result(result: str) -> RedirectResponse:
    target = (
        f"{settings.frontend_url.rstrip('/')}/profile?"
        f"{urlencode({'chatgpt_link': result})}"
    )
    response = RedirectResponse(
        target,
        status_code=303,
        headers={"Cache-Control": "no-store"},
    )
    _clear_link_cookie(response, _START_COOKIE)
    return response


def _cookie_pair(value: str | None) -> tuple[str, str] | None:
    if not value or "." not in value:
        return None

    transaction_id, secret = value.split(".", 1)

    if not transaction_id or len(secret) < 32:
        return None

    return transaction_id, secret


@router.get("")
def get_account_connections(user: CurrentUser, db: DbSession):
    identity = db.execute(
        select(ExternalIdentity).where(
            ExternalIdentity.issuer == settings.logto_issuer,
            ExternalIdentity.user_id == user.id,
        )
    ).scalar_one_or_none()

    return JSONResponse(
        {
            "chatgpt": {
                "connected": identity is not None,
                "connectedAt": identity.created_at.isoformat() if identity else None,
            }
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post("/chatgpt/start")
def start_chatgpt_link(request: Request, user: CurrentUser, db: DbSession):
    _require_browser_origin(request)
    limiter.check(f"account-link-start:{user.id}", 10)

    try:
        logto_linking.require_client_configuration()

        db.execute(
            delete(OAuthLinkTransaction).where(
                OAuthLinkTransaction.expires_at < _now() - timedelta(days=1)
            )
        )

        linked = db.execute(
            select(ExternalIdentity).where(
                ExternalIdentity.issuer == settings.logto_issuer,
                ExternalIdentity.user_id == user.id,
            )
        ).scalar_one_or_none()

        if linked is not None:
            raise AppError(
                "This Twiggy account is already connected to a Logto identity.",
                409,
                "ACCOUNT_ALREADY_LINKED",
            )

        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        cookie_secret = secrets.token_urlsafe(32)

        code_verifier, code_challenge = logto_linking.new_pkce_pair()

        db.commit()

        authorization_url = logto_linking.create_authorization_url(
            state=state,
            nonce=nonce,
            code_challenge=code_challenge,
        )

        transaction = OAuthLinkTransaction(
            user_id=user.id,
            state_hash=logto_linking.hash_link_secret(state),
            nonce_hash=logto_linking.hash_link_secret(nonce),
            cookie_binding_hash=logto_linking.hash_link_secret(cookie_secret),
            code_verifier_ciphertext=logto_linking.encrypt_code_verifier(
                code_verifier
            ),
            status="pending",
            expires_at=_now() + timedelta(seconds=_TRANSACTION_TTL_SECONDS),
        )

        db.add(transaction)
        db.commit()

        response = JSONResponse(
            {"authorizationUrl": authorization_url},
            headers={"Cache-Control": "no-store"},
        )

        _set_link_cookie(
            response,
            _START_COOKIE,
            f"{transaction.id}.{cookie_secret}",
        )

        return response

    except logto_linking.LogtoLinkConfigurationError as exc:
        db.rollback()
        raise AppError(
            "ChatGPT account linking is temporarily unavailable.",
            503,
            "LINKING_UNAVAILABLE",
        ) from exc


@router.get("/chatgpt/callback", include_in_schema=False)
def chatgpt_link_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    raw_cookie = request.cookies.get(_START_COOKIE)
    if raw_cookie is None or raw_cookie == "":
        _log_callback_rejection("MISSING_TRANSACTION_COOKIE")
        return _frontend_result("failed")

    cookie = _cookie_pair(raw_cookie)
    if cookie is None:
        _log_callback_rejection("INVALID_COOKIE_FORMAT")
        return _frontend_result("failed")

    if not state:
        _log_callback_rejection("MISSING_STATE")
        return _frontend_result("failed")
    if len(state) > 256:
        _log_callback_rejection("INVALID_STATE_FORMAT")
        return _frontend_result("failed")

    transaction_id, cookie_secret = cookie

    tx = None
    code_verifier = None

    with session_scope() as db:
        tx = db.execute(
            select(OAuthLinkTransaction)
            .where(OAuthLinkTransaction.id == transaction_id)
            .with_for_update()
        ).scalar_one_or_none()

        if tx is None:
            _log_callback_rejection("TRANSACTION_NOT_FOUND")
            return _frontend_result("failed")
        if tx.status != "pending":
            _log_callback_rejection("TRANSACTION_NOT_PENDING")
            return _frontend_result("failed")
        if _expired(tx.expires_at):
            _log_callback_rejection("TRANSACTION_EXPIRED")
            return _frontend_result("failed")
        if not hmac.compare_digest(
            tx.state_hash,
            logto_linking.hash_link_secret(state),
        ):
            _log_callback_rejection("STATE_HASH_MISMATCH")
            return _frontend_result("failed")
        if not hmac.compare_digest(
            tx.cookie_binding_hash,
            logto_linking.hash_link_secret(cookie_secret),
        ):
            _log_callback_rejection("COOKIE_BINDING_MISMATCH")
            return _frontend_result("failed")

        if error:
            _log_callback_rejection("OAUTH_PROVIDER_ERROR")
            tx.status = "failed"
            tx.code_verifier_ciphertext = ""
            db.commit()

            return _frontend_result(
                "cancelled" if error == "access_denied" else "failed"
            )

        if not code:
            _log_callback_rejection("MISSING_AUTHORIZATION_CODE")
            tx.status = "failed"
            tx.code_verifier_ciphertext = ""
            db.commit()
            return _frontend_result("failed")

        if len(code) > 4096:
            _log_callback_rejection("INVALID_AUTHORIZATION_CODE")
            tx.status = "failed"
            tx.code_verifier_ciphertext = ""
            db.commit()
            return _frontend_result("failed")

        try:
            code_verifier = logto_linking.decrypt_code_verifier(
                tx.code_verifier_ciphertext
            )
        except logto_linking.LogtoLinkConfigurationError:
            logger.error(
                "Logto account-link transaction PKCE verifier decryption failed"
            )
            tx.status = "failed"
            db.commit()
            return _frontend_result("failed")

        tx.status = "exchanging"
        db.commit()

    # Stage 1: Exchange authorization code for an ID token.
    try:
        id_token = logto_linking.exchange_authorization_code(
            code,
            code_verifier,
        )
    except logto_linking.LogtoLinkConfigurationError:
        logger.exception(
            "Logto account-link authorization-code exchange failed"
        )

        with session_scope() as db:
            failed = db.get(OAuthLinkTransaction, transaction_id)

            if failed is not None and failed.status == "exchanging":
                failed.status = "failed"
                failed.code_verifier_ciphertext = ""
                db.commit()

        return _frontend_result("failed")

    # Stage 2: Verify the ID token signature, issuer, audience and nonce.
    try:
        subject = validate_logto_id_token(id_token, tx.nonce_hash)
    except MCPAuthenticationError:
        logger.exception(
            "Logto account-link ID-token validation failed"
        )

        with session_scope() as db:
            failed = db.get(OAuthLinkTransaction, transaction_id)

            if failed is not None and failed.status == "exchanging":
                failed.status = "failed"
                failed.code_verifier_ciphertext = ""
                db.commit()

        return _frontend_result("failed")

    # Stage 3: Create a one-time completion ticket.
    completion_ticket = secrets.token_urlsafe(32)

    with session_scope() as db:
        verified = db.execute(
            select(OAuthLinkTransaction)
            .where(OAuthLinkTransaction.id == transaction_id)
            .with_for_update()
        ).scalar_one_or_none()

        if (
            verified is None
            or verified.status != "exchanging"
            or _expired(verified.expires_at)
        ):
            return _frontend_result("failed")

        verified.verified_subject_ciphertext = (
            logto_linking.encrypt_verified_subject(subject)
        )
        verified.completion_ticket_hash = (
            logto_linking.hash_link_secret(completion_ticket)
        )
        verified.code_verifier_ciphertext = ""
        verified.status = "verified"

        db.commit()

    response = _frontend_result("complete")

    _set_link_cookie(
        response,
        _RESULT_COOKIE,
        f"{transaction_id}.{completion_ticket}",
    )

    return response


@router.post("/chatgpt/complete")
def complete_chatgpt_link(request: Request, user: CurrentUser):
    _require_browser_origin(request)
    limiter.check(f"account-link-complete:{user.id}", 10)

    cookie = _cookie_pair(request.cookies.get(_RESULT_COOKIE))

    if cookie is None:
        raise AppError(
            "The account-linking verification expired. Start again.",
            400,
            "LINK_VERIFICATION_EXPIRED",
        )

    transaction_id, completion_ticket = cookie

    response = JSONResponse(
        {"chatgpt": {"connected": True}},
        headers={"Cache-Control": "no-store"},
    )

    with session_scope() as db:
        tx = db.execute(
            select(OAuthLinkTransaction)
            .where(OAuthLinkTransaction.id == transaction_id)
            .with_for_update()
        ).scalar_one_or_none()

        if (
            tx is None
            or tx.status != "verified"
            or _expired(tx.expires_at)
            or tx.verified_subject_ciphertext is None
            or tx.completion_ticket_hash is None
            or not hmac.compare_digest(
                tx.completion_ticket_hash,
                logto_linking.hash_link_secret(completion_ticket),
            )
        ):
            _clear_link_cookie(response, _RESULT_COOKIE)

            raise AppError(
                "The account-linking verification expired. Start again.",
                400,
                "LINK_VERIFICATION_EXPIRED",
            )

        if not hmac.compare_digest(tx.user_id, user.id):
            tx.status = "cancelled"
            tx.completion_ticket_hash = None
            tx.verified_subject_ciphertext = None
            db.commit()

            _clear_link_cookie(response, _RESULT_COOKIE)

            return JSONResponse(
                {
                    "detail": (
                        "Your Twiggy account changed during verification. "
                        "Start again."
                    ),
                    "code": "ACCOUNT_CHANGED",
                },
                status_code=409,
                headers={"Cache-Control": "no-store"},
            )

        try:
            subject = logto_linking.decrypt_verified_subject(
                tx.verified_subject_ciphertext
            )

            identity = link_logto_subject(db, user.id, subject)

            audit(
                db,
                action="identity.logto_linked",
                entity_type="external_identity",
                entity_id=identity.id,
                user_id=user.id,
                meta={"issuer": settings.logto_issuer},
            )

            tx.status = "consumed"
            tx.completion_ticket_hash = None
            tx.verified_subject_ciphertext = None
            tx.consumed_at = _now()

            db.commit()

        except MCPAuthenticationError as exc:
            tx.status = "failed"
            tx.completion_ticket_hash = None
            tx.verified_subject_ciphertext = None
            db.commit()

            return JSONResponse(
                {"detail": exc.message, "code": exc.code},
                status_code=409 if exc.status_code == 409 else exc.status_code,
                headers={"Cache-Control": "no-store"},
            )

        except logto_linking.LogtoLinkConfigurationError:
            tx.status = "failed"
            tx.completion_ticket_hash = None
            tx.verified_subject_ciphertext = None
            db.commit()

            return JSONResponse(
                {
                    "detail": (
                        "The account-linking verification expired. "
                        "Start again."
                    ),
                    "code": "LINK_VERIFICATION_INVALID",
                },
                status_code=400,
                headers={"Cache-Control": "no-store"},
            )

        except IntegrityError:
            db.rollback()

            with session_scope() as cleanup_db:
                failed = cleanup_db.get(
                    OAuthLinkTransaction,
                    transaction_id,
                )

                if failed is not None:
                    failed.status = "failed"
                    failed.completion_ticket_hash = None
                    failed.verified_subject_ciphertext = None
                    cleanup_db.commit()

            return JSONResponse(
                {
                    "detail": (
                        "This Logto identity or Twiggy account "
                        "is already connected."
                    ),
                    "code": "IDENTITY_ALREADY_LINKED",
                },
                status_code=409,
                headers={"Cache-Control": "no-store"},
            )

    _clear_link_cookie(response, _RESULT_COOKIE)

    return response


@router.delete("/chatgpt")
def unlink_chatgpt(
    request: Request,
    payload: UnlinkChatGPTRequest,
    user: CurrentUser,
    db: DbSession,
):
    _require_browser_origin(request)
    limiter.check(f"account-link-unlink:{user.id}", 5)

    if not verify_password(payload.password, user.password_hash):
        raise AppError(
            "Password confirmation failed.",
            401,
            "REAUTHENTICATION_REQUIRED",
        )

    identity = db.execute(
        select(ExternalIdentity)
        .where(
            ExternalIdentity.issuer == settings.logto_issuer,
            ExternalIdentity.user_id == user.id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if identity is None:
        raise AppError(
            "This Twiggy account is not connected.",
            404,
            "ACCOUNT_NOT_LINKED",
        )

    audit(
        db,
        action="identity.logto_unlinked",
        entity_type="external_identity",
        entity_id=identity.id,
        user_id=user.id,
        meta={"issuer": settings.logto_issuer},
    )

    db.delete(identity)

    db.execute(
        update(OAuthLinkTransaction)
        .where(
            OAuthLinkTransaction.user_id == user.id,
            OAuthLinkTransaction.status.in_(
                ("pending", "exchanging", "verified")
            ),
        )
        .values(
            status="cancelled",
            verified_subject_ciphertext=None,
            completion_ticket_hash=None,
            code_verifier_ciphertext="",
        )
    )

    db.commit()

    return JSONResponse(
        {"chatgpt": {"connected": False, "connectedAt": None}},
        headers={"Cache-Control": "no-store"},
    )
