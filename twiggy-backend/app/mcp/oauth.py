"""Logto access-token validation and external user resolution for MCP."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from jwt import PyJWKClient
from jwt.exceptions import (
    DecodeError,
    ExpiredSignatureError,
    ImmatureSignatureError,
    InvalidAlgorithmError,
    InvalidAudienceError,
    InvalidIssuedAtError,
    InvalidIssuerError,
    InvalidSignatureError,
    MissingRequiredClaimError,
    PyJWKClientConnectionError,
    PyJWKClientError,
    PyJWTError,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.external_identity import ExternalIdentity
from app.models.user import User

# Keep these token profiles separate. Controlled API-resource testing verified
# ES384 access tokens against the matching Logto JWKS key; retain RS256 for
# compatibility. The shared verifier still enforces the matching key algorithm
# and RSA/EC key profile for each token.
LOGTO_MCP_ACCESS_TOKEN_ALGORITHMS = ("RS256", "ES384")
LOGTO_ID_TOKEN_ALGORITHMS = ("ES384",)
MCP_TOOL_SCOPES: dict[str, str] = {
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


class MCPAuthenticationError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 401,
        *,
        diagnostic_reason: str = "AUTHENTICATION_REJECTED",
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        # This value is always a fixed internal category. Never put token data,
        # claim values, or exception text here.
        self.diagnostic_reason = diagnostic_reason


@dataclass(frozen=True)
class LogtoPrincipal:
    issuer: str
    subject: str
    scopes: frozenset[str]
    claims: dict[str, Any]


@lru_cache(maxsize=4)
def _jwks_client(uri: str, cache_seconds: int, timeout_seconds: float) -> PyJWKClient:
    return PyJWKClient(
        uri,
        cache_keys=True,
        cache_jwk_set=True,
        lifespan=cache_seconds,
        timeout=timeout_seconds,
    )


def _get_logto_signing_key(
    token: str,
    *,
    allowed_algorithms: tuple[str, ...],
    error_code: str,
    error_message: str,
):
    """Select a configured JWKS key by kid and enforce its algorithm profile.

    The JWT header is untrusted until signature verification. Its algorithm is
    used only as an early allowlist check; the key must independently match the
    server-side algorithm policy before jwt.decode verifies the signature.
    """
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        kid = header.get("kid")
        if (
            not isinstance(algorithm, str)
            or algorithm not in allowed_algorithms
        ):
            raise MCPAuthenticationError(
                error_code, error_message, diagnostic_reason="TOKEN_ALGORITHM_REJECTED"
            )
        if not isinstance(kid, str) or not kid:
            raise MCPAuthenticationError(error_code, error_message, diagnostic_reason="TOKEN_KID_MISSING")

        signing_jwk = _jwks_client(
            settings.logto_jwks_uri,
            settings.logto_jwks_cache_seconds,
            settings.logto_jwks_timeout_seconds,
        ).get_signing_key_from_jwt(token)
        if (
            signing_jwk.key_id != kid
            or signing_jwk.algorithm_name != algorithm
            or signing_jwk.public_key_use not in (None, "sig")
        ):
            raise MCPAuthenticationError(error_code, error_message)

        key = signing_jwk.key
        if algorithm == "ES384":
            compatible_key = (
                signing_jwk.key_type == "EC"
                and getattr(getattr(key, "curve", None), "name", None) == "secp384r1"
            )
        elif algorithm == "RS256":
            compatible_key = signing_jwk.key_type == "RSA" and getattr(key, "key_size", 0) >= 2048
        else:
            # Keep this branch fail-closed if a future allowlist is expanded.
            compatible_key = False
        if not compatible_key:
            raise MCPAuthenticationError(
                error_code, error_message, diagnostic_reason="JWKS_KEY_PROFILE_MISMATCH"
            )
        return key
    except MCPAuthenticationError:
        raise
    except PyJWKClientConnectionError as exc:
        raise MCPAuthenticationError(
            error_code, error_message, diagnostic_reason="JWKS_UNAVAILABLE"
        ) from exc
    except PyJWKClientError as exc:
        raise MCPAuthenticationError(
            error_code, error_message, diagnostic_reason="JWKS_KEY_NOT_FOUND"
        ) from exc
    except (PyJWTError, ValueError, TypeError, AttributeError) as exc:
        reason = "TOKEN_MALFORMED" if isinstance(exc, DecodeError) else "TOKEN_HEADER_INVALID"
        raise MCPAuthenticationError(error_code, error_message, diagnostic_reason=reason) from exc


def validate_logto_access_token(token: str) -> LogtoPrincipal:
    """Validate a Logto API access token without trusting unverified claims."""
    if not token or len(token) > 16_384:
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The access token is invalid.", diagnostic_reason="TOKEN_SIZE_INVALID"
        )
    try:
        key = _get_logto_signing_key(
            token,
            allowed_algorithms=LOGTO_MCP_ACCESS_TOKEN_ALGORITHMS,
            error_code="TOKEN_INVALID",
            error_message="The access token is invalid or expired.",
        )
        claims = jwt.decode(
            token,
            key,
            algorithms=list(LOGTO_MCP_ACCESS_TOKEN_ALGORITHMS),
            issuer=settings.logto_issuer,
            audience=settings.mcp_oauth_resource,
            options={"require": ["iss", "sub", "aud", "exp", "iat"]},
        )
    except MCPAuthenticationError:
        raise
    except PyJWKClientConnectionError as exc:
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The access token is invalid or expired.", diagnostic_reason="JWKS_UNAVAILABLE"
        ) from exc
    except PyJWKClientError as exc:
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The access token is invalid or expired.", diagnostic_reason="JWKS_KEY_NOT_FOUND"
        ) from exc
    except PyJWTError as exc:
        if isinstance(exc, InvalidSignatureError):
            reason = "TOKEN_SIGNATURE_INVALID"
        elif isinstance(exc, InvalidIssuerError):
            reason = "TOKEN_ISSUER_MISMATCH"
        elif isinstance(exc, InvalidAudienceError):
            reason = "TOKEN_AUDIENCE_MISMATCH"
        elif isinstance(exc, ExpiredSignatureError):
            reason = "TOKEN_EXPIRED"
        elif isinstance(exc, ImmatureSignatureError):
            reason = "TOKEN_NOT_YET_VALID"
        elif isinstance(exc, InvalidIssuedAtError):
            reason = "TOKEN_ISSUED_AT_INVALID"
        elif isinstance(exc, MissingRequiredClaimError):
            reason = "TOKEN_REQUIRED_CLAIM_MISSING"
        elif isinstance(exc, InvalidAlgorithmError):
            reason = "TOKEN_ALGORITHM_REJECTED"
        elif isinstance(exc, DecodeError):
            reason = "TOKEN_MALFORMED"
        else:
            reason = "TOKEN_CLAIMS_INVALID"
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The access token is invalid or expired.", diagnostic_reason=reason
        ) from exc
    except (ValueError, TypeError) as exc:
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The access token is invalid or expired.", diagnostic_reason="TOKEN_CLAIMS_INVALID"
        ) from exc

    subject = claims.get("sub")
    raw_scope = claims.get("scope")
    if not isinstance(subject, str) or not subject or not isinstance(raw_scope, str):
        reason = "TOKEN_SUBJECT_INVALID" if not isinstance(subject, str) or not subject else "TOKEN_SCOPE_MISSING"
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The token is not a Logto API access token.", diagnostic_reason=reason
        )
    scopes = frozenset(scope for scope in raw_scope.split() if scope)
    if not scopes:
        raise MCPAuthenticationError(
            "TOKEN_INVALID", "The token has no API permissions.", diagnostic_reason="TOKEN_SCOPE_MISSING"
        )
    return LogtoPrincipal(issuer=settings.logto_issuer, subject=subject, scopes=scopes, claims=claims)


def validate_logto_id_token(token: str, expected_nonce_hash: str) -> str:
    """Verify a Logto OIDC ID token for the account-linking client.

    The nonce is compared by digest so the raw nonce never needs to be stored
    in the database. This verifier is intentionally separate from MCP access
    token validation because the expected audience is the web client ID.
    """
    client_id = settings.logto_client_id.strip()
    if not token or len(token) > 16_384 or not client_id:
        raise MCPAuthenticationError("ID_TOKEN_INVALID", "The Logto identity response is invalid.")
    try:
        key = _get_logto_signing_key(
            token,
            allowed_algorithms=LOGTO_ID_TOKEN_ALGORITHMS,
            error_code="ID_TOKEN_INVALID",
            error_message="The Logto identity response is invalid.",
        )
        claims = jwt.decode(
            token,
            key,
            algorithms=list(LOGTO_ID_TOKEN_ALGORITHMS),
            issuer=settings.logto_issuer,
            audience=client_id,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
        )
    except MCPAuthenticationError:
        raise
    except (PyJWKClientError, PyJWTError, ValueError, TypeError) as exc:
        raise MCPAuthenticationError("ID_TOKEN_INVALID", "The Logto identity response is invalid.") from exc

    audience = claims.get("aud")
    if isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != client_id:
        raise MCPAuthenticationError("ID_TOKEN_INVALID", "The Logto identity response is invalid.")
    if claims.get("azp") is not None and claims.get("azp") != client_id:
        raise MCPAuthenticationError("ID_TOKEN_INVALID", "The Logto identity response is invalid.")
    nonce = claims.get("nonce")
    subject = claims.get("sub")
    if (
        not isinstance(nonce, str)
        or not hmac.compare_digest(hashlib.sha256(nonce.encode("utf-8")).hexdigest(), expected_nonce_hash)
        or not isinstance(subject, str)
        or not subject
        or len(subject) > 255
    ):
        raise MCPAuthenticationError("ID_TOKEN_INVALID", "The Logto identity response is invalid.")
    return subject


def resolve_active_twiggy_user(db: Session, principal: LogtoPrincipal) -> User:
    """Resolve only an explicit issuer+subject link to an active Twiggy user."""
    identity = db.execute(
        select(ExternalIdentity).where(
            ExternalIdentity.issuer == principal.issuer,
            ExternalIdentity.subject == principal.subject,
        )
    ).scalar_one_or_none()
    if identity is None:
        raise MCPAuthenticationError(
            "IDENTITY_NOT_LINKED",
            "This Logto account is not linked to a Twiggy user.",
            status_code=403,
            diagnostic_reason="IDENTITY_NOT_LINKED",
        )
    user = db.get(User, identity.user_id)
    if user is None or not user.is_active:
        raise MCPAuthenticationError(
            "USER_DISABLED", "This Twiggy account is not active.", status_code=403, diagnostic_reason="USER_DISABLED"
        )
    return user


def link_logto_subject(db: Session, user_id: str, subject: str) -> ExternalIdentity:
    """Explicit operator operation; no email-based account association is performed."""
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 255:
        raise MCPAuthenticationError("INVALID_SUBJECT", "A valid Logto subject is required.", 400)
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.is_eval_user:
        raise MCPAuthenticationError("USER_NOT_LINKABLE", "An active non-evaluation Twiggy user is required.", 400)
    existing_subject = db.execute(
        select(ExternalIdentity).where(
            ExternalIdentity.issuer == settings.logto_issuer,
            ExternalIdentity.subject == subject,
        )
    ).scalar_one_or_none()
    if existing_subject is not None:
        if existing_subject.user_id == user_id:
            return existing_subject
        raise MCPAuthenticationError("IDENTITY_ALREADY_LINKED", "This Logto subject is already linked.", 409)
    existing_user = db.execute(
        select(ExternalIdentity).where(
            ExternalIdentity.issuer == settings.logto_issuer,
            ExternalIdentity.user_id == user_id,
        )
    ).scalar_one_or_none()
    if existing_user is not None:
        raise MCPAuthenticationError("USER_ALREADY_LINKED", "This Twiggy user already has a Logto identity.", 409)
    identity = ExternalIdentity(issuer=settings.logto_issuer, subject=subject, user_id=user_id)
    db.add(identity)
    db.flush()
    return identity
