"""OAuth helpers for customer-initiated Logto account linking."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

from app.core.config import settings
from app.mcp.oauth import LOGTO_ID_TOKEN_ALGORITHMS

_VERIFIER_AAD = b"twiggy-logto-link-pkce-v1"
_SUBJECT_AAD = b"twiggy-logto-link-subject-v1"


class LogtoLinkConfigurationError(Exception):
    """The confidential Logto web client is missing or incompatible settings."""


def require_client_configuration() -> tuple[str, str, str, list[str]]:
    client_id = settings.logto_client_id.strip()
    client_secret = settings.logto_client_secret.get_secret_value()
    redirect_uri = settings.logto_redirect_uri.strip()
    scopes = list(dict.fromkeys(settings.logto_link_scopes.split()))
    if not client_id or not client_secret or not redirect_uri:
        raise LogtoLinkConfigurationError("Logto account linking is not configured.")
    parsed_redirect = httpx.URL(redirect_uri)
    if (
        parsed_redirect.scheme not in {"http", "https"}
        or not parsed_redirect.host
        or parsed_redirect.path != "/api/auth/connections/chatgpt/callback"
        or parsed_redirect.query
        or parsed_redirect.fragment
        or parsed_redirect.username
        or parsed_redirect.password
    ):
        raise LogtoLinkConfigurationError("The Logto callback URL is invalid.")
    if settings.is_production and parsed_redirect.scheme != "https":
        raise LogtoLinkConfigurationError("The Logto callback URL must use HTTPS in production.")
    if "openid" not in scopes:
        raise LogtoLinkConfigurationError("Logto account linking requires the openid scope.")
    if "email" in scopes:
        raise LogtoLinkConfigurationError("The email scope is not used for account linking.")
    if (
        settings.jwt_secret == "dev-only-secret-change-me-in-production-please-0123456789"
        or len(settings.jwt_secret) < 32
    ):
        raise LogtoLinkConfigurationError("A strong Twiggy JWT_SECRET is required for account linking.")
    return client_id, client_secret, redirect_uri, scopes


@lru_cache(maxsize=4)
def get_oidc_configuration() -> dict[str, Any]:
    """Read and validate Logto OIDC discovery metadata for the configured issuer."""
    issuer = settings.logto_issuer.rstrip("/")
    discovery_url = f"{issuer}/.well-known/openid-configuration"
    try:
        with httpx.Client(timeout=settings.logto_jwks_timeout_seconds, follow_redirects=False) as client:
            response = client.get(discovery_url, headers={"Accept": "application/json"})
            response.raise_for_status()
            metadata = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LogtoLinkConfigurationError("Logto discovery is unavailable.") from exc

    if not isinstance(metadata, dict) or metadata.get("issuer") != settings.logto_issuer:
        raise LogtoLinkConfigurationError("Logto discovery issuer does not match configuration.")
    for endpoint_name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        endpoint = metadata.get(endpoint_name)
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise LogtoLinkConfigurationError("Logto discovery has an invalid endpoint.")
    if metadata["jwks_uri"] != settings.logto_jwks_uri:
        raise LogtoLinkConfigurationError("Logto discovery JWKS URI does not match configuration.")
    id_token_algorithms = metadata.get("id_token_signing_alg_values_supported")
    if not isinstance(id_token_algorithms, list) or not set(LOGTO_ID_TOKEN_ALGORITHMS).intersection(
        id_token_algorithms
    ):
        raise LogtoLinkConfigurationError("Logto does not advertise an allowed ID-token signing algorithm.")
    methods = metadata.get("code_challenge_methods_supported")
    if not isinstance(methods, list) or "S256" not in methods:
        raise LogtoLinkConfigurationError("Logto does not advertise PKCE S256 support.")
    auth_methods = metadata.get("token_endpoint_auth_methods_supported")
    if isinstance(auth_methods, list) and "client_secret_basic" not in auth_methods:
        raise LogtoLinkConfigurationError("Logto does not advertise client_secret_basic authentication.")
    return metadata


def create_authorization_url(*, state: str, nonce: str, code_challenge: str) -> str:
    client_id, _client_secret, redirect_uri, scopes = require_client_configuration()
    metadata = get_oidc_configuration()
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "login",
        }
    )
    separator = "&" if "?" in metadata["authorization_endpoint"] else "?"
    return f"{metadata['authorization_endpoint']}{separator}{query}"


def exchange_authorization_code(code: str, code_verifier: str) -> str:
    client_id, client_secret, redirect_uri, _scopes = require_client_configuration()
    metadata = get_oidc_configuration()
    try:
        with httpx.Client(timeout=settings.logto_jwks_timeout_seconds, follow_redirects=False) as client:
            response = client.post(
                metadata["token_endpoint"],
                auth=(client_id, client_secret),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": code_verifier,
                },
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            token_response = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LogtoLinkConfigurationError("Logto authorization-code exchange failed.") from exc
    if not isinstance(token_response, dict) or not isinstance(token_response.get("id_token"), str):
        raise LogtoLinkConfigurationError("Logto did not return an identity token.")
    return token_response["id_token"]


def hash_link_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _verifier_key() -> bytes:
    # Domain-separate this key from the existing Twiggy JWT signing key.
    return hashlib.sha256(("twiggy:logto-link-verifier:" + settings.jwt_secret).encode("utf-8")).digest()


def _encrypt_link_value(value: str, aad: bytes, encoding: str) -> str:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_verifier_key()).encrypt(nonce, value.encode(encoding), aad)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def _decrypt_link_value(ciphertext: str, aad: bytes, encoding: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
        if len(raw) < 29:
            raise ValueError("short ciphertext")
        return AESGCM(_verifier_key()).decrypt(raw[:12], raw[12:], aad).decode(encoding)
    except (InvalidTag, ValueError, UnicodeError) as exc:
        raise LogtoLinkConfigurationError("The linking transaction could not be verified.") from exc


def encrypt_code_verifier(verifier: str) -> str:
    return _encrypt_link_value(verifier, _VERIFIER_AAD, "ascii")


def decrypt_code_verifier(ciphertext: str) -> str:
    return _decrypt_link_value(ciphertext, _VERIFIER_AAD, "ascii")


def encrypt_verified_subject(subject: str) -> str:
    return _encrypt_link_value(subject, _SUBJECT_AAD, "utf-8")


def decrypt_verified_subject(ciphertext: str) -> str:
    return _decrypt_link_value(ciphertext, _SUBJECT_AAD, "utf-8")


def new_pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge
