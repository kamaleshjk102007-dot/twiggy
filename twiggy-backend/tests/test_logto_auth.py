"""Logto resource-server verification and explicit Twiggy identity mapping."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.exceptions import PyJWKClientError

from app.core.config import settings
from app.database.session import session_scope
from app.mcp import oauth
from app.mcp.oauth import LogtoPrincipal, link_logto_subject, resolve_active_twiggy_user, validate_logto_access_token
from app.models.user import User
from tests.helpers import db_find_dish, mcp_rpc, mcp_tool, signup


def _assert_chatgpt_auth_challenge(response, expected_error: str, expected_scope: str | None = None) -> str:
    result = response.json()["result"]
    assert result["isError"] is True
    challenge_values = result["_meta"]["mcp/www_authenticate"]
    assert isinstance(challenge_values, list) and len(challenge_values) == 1
    challenge = challenge_values[0]
    assert 'resource_metadata="https://twiggy-backend-n1g5.onrender.com/.well-known/oauth-protected-resource/mcp"' in challenge
    assert f'error="{expected_error}"' in challenge
    assert 'error_description="' in challenge
    if expected_scope:
        assert f'scope="{expected_scope}"' in challenge
    return challenge


@pytest.fixture
def logto_tokens(monkeypatch):
    rsa_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ec_private_key = ec.generate_private_key(ec.SECP384R1())
    wrong_profile_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class SigningKey:
        def __init__(self, key, key_id, algorithm_name, key_type, public_key_use="sig"):
            self.key = key
            self.key_id = key_id
            self.algorithm_name = algorithm_name
            self.key_type = key_type
            self.public_key_use = public_key_use

    signing_keys = {
        "mock-rsa-key": SigningKey(rsa_private_key.public_key(), "mock-rsa-key", "RS256", "RSA"),
        "mock-ec-key": SigningKey(ec_private_key.public_key(), "mock-ec-key", "ES384", "EC"),
        # Deliberately inconsistent JWK profile: ES384 metadata with an RSA key.
        "wrong-profile-key": SigningKey(
            wrong_profile_private_key.public_key(), "wrong-profile-key", "ES384", "EC"
        ),
    }

    class MockJwksClient:
        def get_signing_key_from_jwt(self, token):
            kid = jwt.get_unverified_header(token).get("kid")
            if kid not in signing_keys:
                raise PyJWKClientError("No matching test key")
            return signing_keys[kid]

    monkeypatch.setattr(oauth, "_jwks_client", lambda *_args: MockJwksClient())

    def mint(
        *,
        subject="logto-user-1",
        issuer=None,
        audience=None,
        scopes="restaurants:read",
        expires_delta=timedelta(minutes=5),
        not_before=None,
        key=None,
        algorithm="RS256",
        kid=None,
    ):
        now = datetime.now(timezone.utc)
        payload = {
            "iss": issuer or settings.logto_issuer,
            "sub": subject,
            "aud": audience or settings.mcp_oauth_resource,
            "iat": int(now.timestamp()),
            "exp": int((now + expires_delta).timestamp()),
            "scope": scopes,
        }
        if not_before is not None:
            payload["nbf"] = int(not_before.timestamp())
        if kid is None:
            kid = "mock-ec-key" if algorithm == "ES384" else "mock-rsa-key"
        if key is None:
            signing_key = ec_private_key if algorithm == "ES384" else rsa_private_key
        else:
            signing_key = key
        return jwt.encode(payload, signing_key, algorithm=algorithm, headers={"kid": kid, "typ": "JWT"})

    return mint


def test_logto_access_token_checks_signature_issuer_audience_expiry_and_nbf(logto_tokens):
    valid = validate_logto_access_token(logto_tokens())
    assert valid.subject == "logto-user-1"
    assert "restaurants:read" in valid.scopes

    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other_ec_key = ec.generate_private_key(ec.SECP384R1())
    invalid = [
        logto_tokens(key=other_key),
        logto_tokens(key=other_ec_key, algorithm="ES384"),
        logto_tokens(issuer="https://other-tenant.example/oidc"),
        logto_tokens(audience="https://wrong-api.example/mcp"),
        logto_tokens(expires_delta=timedelta(seconds=-1)),
        logto_tokens(not_before=datetime.now(timezone.utc) + timedelta(minutes=2)),
        logto_tokens(scopes=""),
        logto_tokens(audience="twiggy-chatgpt-client", scopes="openid email"),  # an ID token is not an API token
        logto_tokens(algorithm="HS256", key="not-a-logto-signing-key-1234567890"),
        logto_tokens(algorithm="none", key=""),
        logto_tokens(kid="unknown-test-key"),
        logto_tokens(algorithm="ES384", kid="wrong-profile-key"),
    ]
    for token in invalid:
        with pytest.raises(oauth.MCPAuthenticationError):
            validate_logto_access_token(token)


def test_logto_es384_access_token_is_accepted_with_matching_jwks_profile(logto_tokens):
    principal = validate_logto_access_token(logto_tokens(algorithm="ES384"))

    assert principal.subject == "logto-user-1"
    assert principal.issuer == settings.logto_issuer
    assert principal.scopes == frozenset({"restaurants:read"})


def test_logto_jwks_client_is_cached(monkeypatch):
    oauth._jwks_client.cache_clear()


def test_protected_resource_metadata_is_public_and_matches_logto_configuration(client):
    response = client.get("/.well-known/oauth-protected-resource/mcp")
    assert response.status_code == 200
    assert response.json() == {
        "resource": settings.mcp_oauth_resource,
        "authorization_servers": [settings.logto_issuer],
        "scopes_supported": settings.mcp_oauth_scopes,
        "bearer_methods_supported": ["header"],
    }
    assert client.get("/.well-known/oauth-protected-resource").status_code == 200
    first = oauth._jwks_client(settings.logto_jwks_uri, 300, 5.0)
    second = oauth._jwks_client(settings.logto_jwks_uri, 300, 5.0)
    assert first is second
    oauth._jwks_client.cache_clear()


def test_identity_mapping_is_exact_and_never_email_based(client):
    first = signup(client)
    second = signup(client)
    subject = f"exact-logto-subject-{uuid4().hex}"
    with session_scope() as db:
        identity = link_logto_subject(db, first["user"]["id"], subject)
        db.commit()
        assert identity.issuer == settings.logto_issuer
        assert identity.subject == subject
        principal = LogtoPrincipal(settings.logto_issuer, subject, frozenset(), {})
        assert resolve_active_twiggy_user(db, principal).id == first["user"]["id"]
        with pytest.raises(oauth.MCPAuthenticationError) as missing:
            resolve_active_twiggy_user(
                db, LogtoPrincipal(settings.logto_issuer, second["email"], frozenset(), {})
            )
        assert missing.value.code == "IDENTITY_NOT_LINKED"

        # A subject cannot silently move to another user, and one user cannot
        # receive a second Logto subject under the same issuer.
        with pytest.raises(oauth.MCPAuthenticationError) as stolen:
            link_logto_subject(db, second["user"]["id"], subject)
        assert stolen.value.code == "IDENTITY_ALREADY_LINKED"
        with pytest.raises(oauth.MCPAuthenticationError) as duplicate:
            link_logto_subject(db, first["user"]["id"], f"second-logto-subject-{uuid4().hex}")
        assert duplicate.value.code == "USER_ALREADY_LINKED"


def test_mcp_logto_identity_and_tool_scope_enforcement(client, monkeypatch, logto_tokens):
    from app.core.config import settings as app_settings

    user = signup(client)
    subject = f"logto-user-{uuid4().hex}"
    with session_scope() as db:
        link_logto_subject(db, user["user"]["id"], subject)
        db.commit()
    monkeypatch.setattr(app_settings, "mcp_auth_mode", "logto")

    read_token = logto_tokens(subject=subject, scopes="restaurants:read")
    search = mcp_rpc(
        client,
        "tools/call",
        {"name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
        token=read_token,
        protocol_version="2026-07-28",
    )
    assert search.status_code == 200, search.text
    assert search.json()["result"]["structuredContent"]

    denied = mcp_rpc(
        client,
        "tools/call",
        {"name": "add_to_cart", "arguments": {"dishId": db_find_dish(lambda d, r: True)["dish_id"]}},
        token=read_token,
        protocol_version="2026-07-28",
    )
    assert denied.status_code == 200, denied.text
    _assert_chatgpt_auth_challenge(denied, "insufficient_scope", "cart:write")


def test_missing_invalid_and_expired_logto_tokens_return_tool_challenges(client, monkeypatch, logto_tokens):
    from app.core.config import settings as app_settings

    monkeypatch.setattr(app_settings, "mcp_auth_mode", "logto")

    unauthenticated_list = mcp_rpc(
        client, "tools/list", {}, token=None, protocol_version="2026-07-28"
    )
    assert unauthenticated_list.status_code == 401
    header = unauthenticated_list.headers["www-authenticate"]
    assert "resource_metadata=\"" in header
    assert 'error="' not in header
    assert 'error_description="' not in header

    unauthenticated_tool_call = mcp_rpc(
        client,
        "tools/call",
        {"name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
        token=None,
        protocol_version="2026-07-28",
    )
    assert unauthenticated_tool_call.status_code == 401
    assert "resource_metadata=\"" in unauthenticated_tool_call.headers["www-authenticate"]
    assert 'error="' not in unauthenticated_tool_call.headers["www-authenticate"]

    cases = [
        ("not-a-jwt", "invalid_token"),
        (logto_tokens(expires_delta=timedelta(seconds=-10)), "invalid_token"),
    ]
    for token, expected_error in cases:
        response = mcp_rpc(
            client,
            "tools/call",
            {"name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
            token=token,
            protocol_version="2026-07-28",
        )
        assert response.status_code == 200, response.text
        _assert_chatgpt_auth_challenge(response, expected_error)

    invalid_list = mcp_rpc(client, "tools/list", {}, token="not-a-jwt")
    assert invalid_list.status_code == 401
    assert 'error="invalid_token"' in invalid_list.headers["www-authenticate"]
    assert 'error_description="' in invalid_list.headers["www-authenticate"]


def test_unmapped_and_disabled_logto_users_are_rejected(client, monkeypatch, logto_tokens):
    from app.core.config import settings as app_settings

    user = signup(client)
    subject = f"disabled-logto-user-{uuid4().hex}"
    with session_scope() as db:
        link_logto_subject(db, user["user"]["id"], subject)
        user_model = db.get(User, user["user"]["id"])
        user_model.is_active = False
        db.commit()
    monkeypatch.setattr(app_settings, "mcp_auth_mode", "logto")

    disabled = mcp_rpc(client, "tools/list", {}, token=logto_tokens(subject=subject), protocol_version="2026-07-28")
    assert disabled.status_code == 403
    assert disabled.json()["code"] == "USER_DISABLED"
    assert 'error="access_denied"' in disabled.headers["www-authenticate"]
    assert 'error_description="' in disabled.headers["www-authenticate"]

    unmapped_token = logto_tokens(subject=f"not-linked-{uuid4().hex}")
    unmapped = mcp_rpc(client, "tools/list", {}, token=unmapped_token, protocol_version="2026-07-28")
    assert unmapped.status_code == 403
    assert unmapped.json()["code"] == "IDENTITY_NOT_LINKED"

    tool_call = mcp_rpc(
        client,
        "tools/call",
        {"name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
        token=unmapped_token,
        protocol_version="2026-07-28",
    )
    assert tool_call.status_code == 200, tool_call.text
    _assert_chatgpt_auth_challenge(tool_call, "access_denied")


def test_production_logto_mode_rejects_twiggy_local_tokens(client, monkeypatch):
    from app.core.config import settings as app_settings

    user = signup(client)
    monkeypatch.setattr(app_settings, "mcp_auth_mode", "logto")
    response = mcp_rpc(client, "tools/list", {}, token=user["accessToken"])
    assert response.status_code == 401
    assert response.json()["code"] == "TOKEN_INVALID"
    assert 'error="invalid_token"' in response.headers["www-authenticate"]
    assert 'error_description="' in response.headers["www-authenticate"]


def test_logto_tokens_keep_users_isolated_across_mcp_calls(client, monkeypatch, logto_tokens):
    from app.core.config import settings as app_settings

    alice = signup(client)
    bob = signup(client)
    alice_sub = f"logto-alice-{uuid4().hex}"
    bob_sub = f"logto-bob-{uuid4().hex}"
    with session_scope() as db:
        link_logto_subject(db, alice["user"]["id"], alice_sub)
        link_logto_subject(db, bob["user"]["id"], bob_sub)
        db.commit()
    monkeypatch.setattr(app_settings, "mcp_auth_mode", "logto")

    dish_a = db_find_dish(lambda d, r: r.city == "Bengaluru" and d.veg_type == "veg")
    dish_b = db_find_dish(
        lambda d, r: r.city == "Bengaluru" and d.veg_type == "veg" and d.id != dish_a["dish_id"]
    )
    alice_token = logto_tokens(subject=alice_sub, scopes="cart:write cart:read")
    bob_token = logto_tokens(subject=bob_sub, scopes="cart:write cart:read")

    alice_added = mcp_tool(client, alice_token, "add_to_cart", {"dishId": dish_a["dish_id"]})
    bob_added = mcp_tool(client, bob_token, "add_to_cart", {"dishId": dish_b["dish_id"]})
    assert alice_added.get("cart", {}).get("items"), alice_added
    assert bob_added.get("cart", {}).get("items"), bob_added
    alice_cart = mcp_tool(client, alice_token, "view_cart", {})
    bob_cart = mcp_tool(client, bob_token, "view_cart", {})
    assert [item["dishId"] for item in alice_cart["items"]] == [dish_a["dish_id"]]
    assert [item["dishId"] for item in bob_cart["items"]] == [dish_b["dish_id"]]
