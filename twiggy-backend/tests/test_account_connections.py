"""Customer Logto linking tests using an isolated in-memory database."""
from __future__ import annotations

import base64
import hashlib
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from http.cookies import SimpleCookie

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientError
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import account_connections
from app.core.config import settings
from app.core.dependencies import get_current_user, get_db
from app.core.exceptions import register_exception_handlers
from app.core.security import hash_password
from app.database.base import Base
from app.mcp import oauth
from app.mcp.oauth import LogtoPrincipal, resolve_active_twiggy_user
from app.models.external_identity import ExternalIdentity
from app.models.oauth_link_transaction import OAuthLinkTransaction
from app.models.user import User
from app.services import logto_linking

_ORIGIN = "http://localhost:3000"
_PASSWORD = "Strong-Test-Password-123!"


@pytest.fixture
def linking_env(monkeypatch):
    monkeypatch.setattr(settings, "logto_client_id", "twiggy-linking-test-client")
    monkeypatch.setattr(settings, "logto_client_secret", SecretStr("test-client-secret-not-real"))
    monkeypatch.setattr(
        settings,
        "logto_redirect_uri",
        "http://testserver/api/auth/connections/chatgpt/callback",
    )
    monkeypatch.setattr(settings, "logto_link_scopes", "openid")
    monkeypatch.setattr(settings, "frontend_url", _ORIGIN)
    monkeypatch.setattr(settings, "app_env", "test")
    metadata = {
        "issuer": settings.logto_issuer,
        "authorization_endpoint": f"{settings.logto_issuer}/auth",
        "token_endpoint": f"{settings.logto_issuer}/token",
        "jwks_uri": settings.logto_jwks_uri,
        "id_token_signing_alg_values_supported": ["ES384"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
    }
    monkeypatch.setattr(logto_linking, "get_oidc_configuration", lambda: metadata)
    key = ec.generate_private_key(ec.SECP384R1())

    class SigningKey:
        def __init__(self, public_key):
            self.key = public_key
            self.key_id = "test-key"
            self.algorithm_name = "ES384"
            self.key_type = "EC"
            self.public_key_use = "sig"

    class MockJwksClient:
        def get_signing_key_from_jwt(self, token):
            if jwt.get_unverified_header(token).get("kid") != "test-key":
                raise PyJWKClientError("No matching test key")
            return SigningKey(key.public_key())

    monkeypatch.setattr(oauth, "_jwks_client", lambda *_args: MockJwksClient())
    monkeypatch.setattr(settings, "jwt_secret", "isolated-test-secret-for-link-encryption-0123456789")

    def mint_id_token(
        *,
        subject=None,
        nonce,
        issuer=None,
        audience=None,
        expires_delta=timedelta(minutes=5),
        signing_key=None,
        algorithm="ES384",
        kid="test-key",
    ):
        now = datetime.now(timezone.utc)
        payload = {
            "iss": issuer or settings.logto_issuer,
            "sub": subject or f"logto-sub-{uuid4().hex}",
            "aud": audience or settings.logto_client_id,
            "iat": int(now.timestamp()),
            "exp": int((now + expires_delta).timestamp()),
            "nonce": nonce,
        }
        encoded_key = key if signing_key is None else signing_key
        return jwt.encode(payload, encoded_key, algorithm=algorithm, headers={"kid": kid})

    return {"mint": mint_id_token}


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [User.__table__, ExternalIdentity.__table__, OAuthLinkTransaction.__table__]
    Base.metadata.create_all(engine, tables=tables)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def isolated_session_scope():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(account_connections, "session_scope", isolated_session_scope)
    monkeypatch.setattr(account_connections, "audit", lambda *_args, **_kwargs: None)
    user_state: dict[str, User] = {}

    def override_user():
        return user_state["current"]

    def override_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(account_connections.router)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_db] = override_db
    test_client = TestClient(app, follow_redirects=False)

    def create_user(label: str) -> User:
        user = User(
            id=str(uuid4()),
            email=f"{label}-{uuid4().hex}@example.test",
            password_hash=hash_password(_PASSWORD),
            is_active=True,
            is_eval_user=False,
        )
        with session_factory.begin() as db:
            db.add(user)
        return user

    user_state["current"] = create_user("current")
    yield {"client": test_client, "factory": session_factory, "state": user_state, "create_user": create_user}
    test_client.close()
    engine.dispose()


def start_flow(client: TestClient) -> tuple[str, str]:
    response = client.post("/api/auth/connections/chatgpt/start", headers={"Origin": _ORIGIN})
    assert response.status_code == 200, response.text
    from urllib.parse import parse_qs, urlparse

    query = parse_qs(urlparse(response.json()["authorizationUrl"]).query)
    return query["state"][0], query["nonce"][0]


def callback(client: TestClient, state: str, *, code: str = "mock-auth-code"):
    return client.get(
        "/api/auth/connections/chatgpt/callback",
        params={"code": code, "state": state},
        follow_redirects=False,
    )


def complete(client: TestClient):
    return client.post("/api/auth/connections/chatgpt/complete", headers={"Origin": _ORIGIN})


def test_successful_account_linking(client, linking_env, monkeypatch):
    api = client["client"]
    from urllib.parse import parse_qs, urlparse

    started = api.post("/api/auth/connections/chatgpt/start", headers={"Origin": _ORIGIN})
    assert started.status_code == 200
    auth_params = parse_qs(urlparse(started.json()["authorizationUrl"]).query)
    state, nonce = auth_params["state"][0], auth_params["nonce"][0]
    assert auth_params["response_type"] == ["code"]
    assert auth_params["code_challenge_method"] == ["S256"]
    assert auth_params["scope"] == ["openid"]
    assert auth_params["code_challenge"][0]
    assert "client_secret" not in started.json()["authorizationUrl"]
    with client["factory"]() as db:
        tx = db.execute(select(OAuthLinkTransaction)).scalar_one()
        verifier = logto_linking.decrypt_code_verifier(tx.code_verifier_ciphertext)
    expected_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    assert auth_params["code_challenge"] == [expected_challenge]
    token = linking_env["mint"](nonce=nonce)
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda _code, _verifier: token)

    returned = callback(api, state)
    assert returned.status_code == 303
    assert "chatgpt_link=complete" in returned.headers["location"]
    assert returned.headers.get("cache-control") == "no-store"
    assert "twiggy_logto_link_result" in returned.headers.get("set-cookie", "")
    assert "access_token" not in returned.text.lower()

    finished = complete(api)
    assert finished.status_code == 200, finished.text
    assert finished.json()["chatgpt"]["connected"] is True
    assert complete(api).status_code == 400
    with client["factory"]() as db:
        identity = db.execute(select(ExternalIdentity)).scalar_one()
        assert identity.user_id == client["state"]["current"].id
        assert identity.subject == jwt.decode(token, options={"verify_signature": False})["sub"]
    assert api.get("/api/auth/connections").json()["chatgpt"]["connected"] is True


def test_start_cookie_has_secure_cross_site_attributes_for_https_callback(
    client, linking_env, monkeypatch
):
    monkeypatch.setattr(
        settings,
        "logto_redirect_uri",
        "https://twiggy-backend.example.test/api/auth/connections/chatgpt/callback",
    )
    response = client["client"].post(
        "/api/auth/connections/chatgpt/start", headers={"Origin": _ORIGIN}
    )

    assert response.status_code == 200
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie["twiggy_logto_link"]
    assert morsel.value
    assert morsel["path"] == "/api/auth/connections/chatgpt"
    assert morsel["max-age"] == "600"
    assert morsel["secure"]
    assert morsel["httponly"]
    assert morsel["samesite"].lower() == "none"


def test_start_cookie_stays_lax_for_local_http_callback(client, linking_env):
    response = client["client"].post(
        "/api/auth/connections/chatgpt/start", headers={"Origin": _ORIGIN}
    )

    assert response.status_code == 200
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie["twiggy_logto_link"]
    assert not morsel["secure"]
    assert morsel["httponly"]
    assert morsel["samesite"].lower() == "lax"


def test_account_link_cors_allows_configured_frontend_with_credentials(client):
    response = client["client"].options(
        "/api/auth/connections/chatgpt/start",
        headers={
            "Origin": _ORIGIN,
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == _ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


def test_invalid_state_never_exchanges_or_links(client, linking_env, monkeypatch, caplog):
    api = client["client"]
    state, _nonce = start_flow(api)
    exchanged = []
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda *_args: exchanged.append(True))
    response = callback(api, f"{state}-wrong")
    assert response.status_code == 303
    assert "chatgpt_link=failed" in response.headers["location"]
    assert "category=STATE_HASH_MISMATCH" in caplog.text
    assert state not in caplog.text
    assert not exchanged
    assert api.get("/api/auth/connections").json()["chatgpt"]["connected"] is False


@pytest.mark.parametrize("cookie_header", [None, "twiggy_logto_link="])
def test_missing_or_empty_transaction_cookie_fails_with_safe_category(
    client, linking_env, caplog, cookie_header
):
    api = client["client"]
    state, _nonce = start_flow(api)
    api.cookies.clear()
    headers = {"Cookie": cookie_header} if cookie_header is not None else {}

    response = api.get(
        "/api/auth/connections/chatgpt/callback",
        params={"code": "must-not-be-logged", "state": state},
        headers=headers,
    )

    assert response.status_code == 303
    assert "chatgpt_link=failed" in response.headers["location"]
    assert "category=MISSING_TRANSACTION_COOKIE" in caplog.text
    assert "must-not-be-logged" not in caplog.text
    assert state not in caplog.text


def test_invalid_transaction_cookie_format_fails_safely(client, linking_env, caplog):
    state, _nonce = start_flow(client["client"])
    client["client"].cookies.clear()
    response = client["client"].get(
        "/api/auth/connections/chatgpt/callback",
        params={"state": state},
        headers={"Cookie": "twiggy_logto_link=malformed"},
    )

    assert response.status_code == 303
    assert "category=INVALID_COOKIE_FORMAT" in caplog.text
    assert "malformed" not in caplog.text


def test_missing_state_fails_safely(client, linking_env, caplog):
    api = client["client"]
    start_flow(api)
    response = api.get("/api/auth/connections/chatgpt/callback")

    assert response.status_code == 303
    assert "category=MISSING_STATE" in caplog.text


def test_unknown_transaction_fails_safely(client, linking_env, caplog):
    api = client["client"]
    state, _nonce = start_flow(api)
    raw_cookie = api.cookies.get("twiggy_logto_link")
    assert raw_cookie
    _transaction_id, cookie_secret = raw_cookie.split(".", 1)
    api.cookies.clear()
    response = api.get(
        "/api/auth/connections/chatgpt/callback",
        params={"state": state},
        headers={"Cookie": f"twiggy_logto_link={uuid4()}.{cookie_secret}"},
    )

    assert response.status_code == 303
    assert "category=TRANSACTION_NOT_FOUND" in caplog.text
    assert cookie_secret not in caplog.text
    assert state not in caplog.text


def test_expired_transaction_fails_safely(client, linking_env, caplog):
    api = client["client"]
    state, _nonce = start_flow(api)
    with client["factory"].begin() as db:
        tx = db.execute(select(OAuthLinkTransaction)).scalar_one()
        tx.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    response = callback(api, state)

    assert response.status_code == 303
    assert "category=TRANSACTION_EXPIRED" in caplog.text
    assert state not in caplog.text


def test_cookie_binding_mismatch_fails_safely(client, linking_env, caplog):
    api = client["client"]
    state, _nonce = start_flow(api)
    raw_cookie = api.cookies.get("twiggy_logto_link")
    assert raw_cookie
    transaction_id, _cookie_secret = raw_cookie.split(".", 1)
    replacement_secret = "x" * 43
    api.cookies.clear()

    response = api.get(
        "/api/auth/connections/chatgpt/callback",
        params={"state": state},
        headers={
            "Cookie": f"twiggy_logto_link={transaction_id}.{replacement_secret}"
        },
    )

    assert response.status_code == 303
    assert "category=COOKIE_BINDING_MISMATCH" in caplog.text
    assert replacement_secret not in caplog.text
    assert state not in caplog.text


@pytest.mark.parametrize(
    ("query", "expected_category"),
    [
        ({"error": "access_denied"}, "OAUTH_PROVIDER_ERROR"),
        ({}, "MISSING_AUTHORIZATION_CODE"),
    ],
)
def test_provider_error_and_missing_code_are_logged_safely(
    client, linking_env, caplog, query, expected_category
):
    api = client["client"]
    state, _nonce = start_flow(api)
    response = api.get(
        "/api/auth/connections/chatgpt/callback",
        params={"state": state, **query},
    )

    assert response.status_code == 303
    assert f"category={expected_category}" in caplog.text
    assert "access_denied" not in caplog.text
    assert state not in caplog.text


@pytest.mark.parametrize("failure", ["nonce", "signature", "issuer", "audience", "expired", "algorithm", "none", "kid"])
def test_invalid_id_tokens_are_rejected(client, linking_env, monkeypatch, failure):
    api = client["client"]
    state, nonce = start_flow(api)
    token_args = {"nonce": nonce}
    if failure == "nonce":
        token_args["nonce"] = "wrong-nonce"
    elif failure == "issuer":
        token_args["issuer"] = "https://other-tenant.invalid/oidc"
    elif failure == "audience":
        token_args["audience"] = "another-client-id"
    elif failure == "expired":
        token_args["expires_delta"] = timedelta(seconds=-60)
    elif failure == "signature":
        token_args["signing_key"] = ec.generate_private_key(ec.SECP384R1())
    elif failure == "algorithm":
        token_args["algorithm"] = "HS256"
        token_args["signing_key"] = "not-a-logto-signing-key-1234567890"
    elif failure == "none":
        token_args["algorithm"] = "none"
        token_args["signing_key"] = ""
    elif failure == "kid":
        token_args["kid"] = "unknown-test-key"
    token = linking_env["mint"](**token_args)
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda _code, _verifier: token)

    response = callback(api, state)
    assert response.status_code == 303
    assert "chatgpt_link=failed" in response.headers["location"]
    assert api.get("/api/auth/connections").json()["chatgpt"]["connected"] is False


def test_duplicate_logto_identity_cannot_link_to_second_customer(client, linking_env, monkeypatch):
    api = client["client"]
    first_user = client["state"]["current"]
    second_user = client["create_user"]("second")
    subject = f"already-owned-{uuid4().hex}"
    with client["factory"].begin() as db:
        oauth.link_logto_subject(db, first_user.id, subject)

    client["state"]["current"] = second_user
    state, nonce = start_flow(api)
    token = linking_env["mint"](subject=subject, nonce=nonce)
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda _code, _verifier: token)
    callback(api, state)
    response = complete(api)
    assert response.status_code == 409
    assert response.json()["code"] == "IDENTITY_ALREADY_LINKED"
    with client["factory"]() as db:
        links = db.execute(select(ExternalIdentity)).scalars().all()
        assert len(links) == 1 and links[0].user_id == first_user.id


def test_already_linked_twiggy_account_cannot_be_replaced(client, linking_env):
    api = client["client"]
    with client["factory"].begin() as db:
        oauth.link_logto_subject(db, client["state"]["current"].id, f"existing-{uuid4().hex}")
    response = api.post("/api/auth/connections/chatgpt/start", headers={"Origin": _ORIGIN})
    assert response.status_code == 409
    assert response.json()["code"] == "ACCOUNT_ALREADY_LINKED"


def test_account_switching_cancels_verification(client, linking_env, monkeypatch):
    api = client["client"]
    first = client["state"]["current"]
    second = client["create_user"]("switched")
    state, nonce = start_flow(api)
    token = linking_env["mint"](nonce=nonce)
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda _code, _verifier: token)
    callback(api, state)

    client["state"]["current"] = second
    response = complete(api)
    assert response.status_code == 409
    assert response.json()["code"] == "ACCOUNT_CHANGED"
    with client["factory"]() as db:
        assert db.execute(select(ExternalIdentity)).scalars().all() == []
        tx = db.execute(select(OAuthLinkTransaction)).scalar_one()
        assert tx.status == "cancelled"
        assert tx.user_id == first.id
        assert tx.verified_subject_ciphertext is None


def test_csrf_origin_is_rejected_and_completion_requires_cookie(client, linking_env):
    api = client["client"]
    blocked = api.post(
        "/api/auth/connections/chatgpt/start",
        headers={"Origin": "https://attacker.invalid"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "ORIGIN_NOT_ALLOWED"
    no_cookie = api.post("/api/auth/connections/chatgpt/complete", headers={"Origin": _ORIGIN})
    assert no_cookie.status_code == 400
    assert no_cookie.json()["code"] == "LINK_VERIFICATION_EXPIRED"


def test_link_start_requires_an_authenticated_twiggy_user(client, linking_env):
    api = client["client"]
    override = api.app.dependency_overrides.pop(get_current_user)
    try:
        response = api.post("/api/auth/connections/chatgpt/start", headers={"Origin": _ORIGIN})
    finally:
        api.app.dependency_overrides[get_current_user] = override
    assert response.status_code == 401


def test_unlink_requires_password_reauthentication(client, linking_env):
    api = client["client"]
    user = client["state"]["current"]
    with client["factory"].begin() as db:
        oauth.link_logto_subject(db, user.id, f"unlink-{uuid4().hex}")
    wrong = api.request(
        "DELETE",
        "/api/auth/connections/chatgpt",
        json={"password": "WrongPassword123"},
        headers={"Origin": _ORIGIN},
    )
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "REAUTHENTICATION_REQUIRED"
    success = api.request(
        "DELETE",
        "/api/auth/connections/chatgpt",
        json={"password": _PASSWORD},
        headers={"Origin": _ORIGIN},
    )
    assert success.status_code == 200
    assert success.json()["chatgpt"]["connected"] is False
    assert api.get("/api/auth/connections").json()["chatgpt"]["connected"] is False


def test_two_customers_have_separate_connection_states(client, linking_env, monkeypatch):
    api = client["client"]
    first = client["state"]["current"]
    second = client["create_user"]("independent")

    state_a, nonce_a = start_flow(api)
    token_a = linking_env["mint"](nonce=nonce_a)
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda _code, _verifier: token_a)
    callback(api, state_a)
    assert complete(api).status_code == 200
    api.cookies.clear()

    client["state"]["current"] = second
    state_b, nonce_b = start_flow(api)
    token_b = linking_env["mint"](nonce=nonce_b)
    monkeypatch.setattr(logto_linking, "exchange_authorization_code", lambda _code, _verifier: token_b)
    callback(api, state_b)
    assert complete(api).status_code == 200

    client["state"]["current"] = first
    assert api.get("/api/auth/connections").json()["chatgpt"]["connected"] is True
    client["state"]["current"] = second
    assert api.get("/api/auth/connections").json()["chatgpt"]["connected"] is True
    with client["factory"]() as db:
        links = db.execute(select(ExternalIdentity).order_by(ExternalIdentity.user_id)).scalars().all()
        assert len(links) == 2
        assert links[0].subject != links[1].subject


def test_logto_customer_identity_cannot_resolve_to_another_customer(client, linking_env):
    first = client["state"]["current"]
    second = client["create_user"]("isolated")
    first_subject = f"first-{uuid4().hex}"
    second_subject = f"second-{uuid4().hex}"
    with client["factory"].begin() as db:
        oauth.link_logto_subject(db, first.id, first_subject)
        oauth.link_logto_subject(db, second.id, second_subject)

    with client["factory"]() as db:
        first_resolved = resolve_active_twiggy_user(
            db, LogtoPrincipal(settings.logto_issuer, first_subject, frozenset(), {})
        )
        second_resolved = resolve_active_twiggy_user(
            db, LogtoPrincipal(settings.logto_issuer, second_subject, frozenset(), {})
        )
        assert first_resolved.id == first.id
        assert second_resolved.id == second.id
        assert first_resolved.id != second_resolved.id
