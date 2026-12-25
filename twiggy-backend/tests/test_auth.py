"""Auth, profile and eval-token tests."""
from __future__ import annotations

from app.core.config import settings
from app.core.security import create_access_token, decode_access_token
from tests.helpers import eval_user, signup, unique_email


def test_expired_access_token_is_rejected():
    token = create_access_token("expired-user", expires_minutes=-1)
    assert decode_access_token(token) is None


def test_signup_login_me(client):
    user = signup(client, diet="vegetarian", allergens=["peanuts"], city="Bengaluru", default_budget=350)
    assert user["accessToken"]
    assert user["refreshToken"]
    assert user["user"]["dietaryPreference"] == "vegetarian"
    assert user["user"]["allergens"] == ["peanuts"]
    assert user["user"]["defaultBudget"] == 350
    assert user["user"]["addresses"][0]["line1"] == "12 MG Road"

    r = client.get("/api/auth/me", headers=user["headers"])
    assert r.status_code == 200
    me = r.json()
    assert me["id"] == user["user"]["id"]
    assert me["email"] == user["email"]
    assert "passwordHash" not in me
    assert "password" not in me

    # Duplicate email is rejected
    r = client.post(
        "/api/auth/signup",
        json={
            "email": user["email"],
            "password": "Password123",
            "fullName": "Other Name",
        },
    )
    assert r.status_code == 409
    assert r.json()["code"] == "EMAIL_TAKEN"

    # Login
    r = client.post("/api/auth/login", json={"email": user["email"], "password": "Password123"})
    assert r.status_code == 200
    assert r.json()["user"]["id"] == user["user"]["id"]

    r = client.post("/api/auth/login", json={"email": user["email"], "password": "WrongPass123"})
    assert r.status_code == 401
    assert r.json()["code"] == "INVALID_CREDENTIALS"

    r = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "WrongPass123"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Email or password is incorrect."


def test_auth_required_and_error_shape(client):
    r = client.get("/api/auth/me")
    assert r.status_code == 401
    body = r.json()
    assert set(body.keys()) == {"detail", "code"}
    assert body["code"] == "UNAUTHORIZED"

    r = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401
    assert r.json()["code"] == "TOKEN_INVALID"


def test_refresh_rotation_and_logout(client):
    user = signup(client)
    old_refresh = user["refreshToken"]

    r = client.post("/api/auth/refresh", json={"refreshToken": old_refresh})
    assert r.status_code == 200
    refreshed = r.json()
    assert refreshed["accessToken"]
    new_refresh = refreshed["refreshToken"]
    assert new_refresh != old_refresh

    # Old refresh token cannot be reused after rotation
    r = client.post("/api/auth/refresh", json={"refreshToken": old_refresh})
    assert r.status_code == 401
    assert r.json()["code"] == "INVALID_REFRESH"

    # Logout revokes the current refresh token
    r = client.post("/api/auth/logout", json={"refreshToken": new_refresh})
    assert r.status_code == 200
    r = client.post("/api/auth/refresh", json={"refreshToken": new_refresh})
    assert r.status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {refreshed['accessToken']}"}).status_code == 401
    assert client.get("/api/auth/me", headers=user["headers"]).status_code == 401


def test_forgot_password_does_not_reveal_accounts(client):
    user = signup(client)
    r1 = client.post("/api/auth/forgot-password", json={"email": user["email"]})
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["message"]
    assert "devResetToken" in body1  # development-only helper

    r2 = client.post("/api/auth/forgot-password", json={"email": unique_email("missing")})
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["message"] == body1["message"]
    assert "devResetToken" not in body2

    r3 = client.post("/api/auth/forgot-password", json={"email": "not-an-email"})
    assert r3.status_code == 422


def test_patch_profile_and_addresses(client):
    user = signup(client, city="Bengaluru", address="12 MG Road")
    payload = {
        "fullName": "Asha Rao",
        "city": "Mumbai",
        "dietaryPreference": "jain",
        "allergens": ["gluten", "dairy"],
        "defaultBudget": 500,
        "addresses": [
            {"label": "Home", "line1": "9 Residency Road", "city": "Bengaluru", "isDefault": True},
            {"label": "Work", "line1": "Bandra Kurla Complex", "city": "Mumbai", "isDefault": False},
        ],
    }
    r = client.patch("/api/auth/me", json=payload, headers=user["headers"])
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["fullName"] == "Asha Rao"
    assert me["dietaryPreference"] == "jain"
    assert set(me["allergens"]) == {"gluten", "dairy"}
    assert me["defaultBudget"] == 500
    assert len(me["addresses"]) == 2
    home = next(a for a in me["addresses"] if a["label"] == "Home")
    work = next(a for a in me["addresses"] if a["label"] == "Work")
    assert home["isDefault"] is True
    assert work["isDefault"] is False
    # Approximate coordinates assigned for known cities
    assert home["lat"] is not None and home["lng"] is not None
    assert work["lat"] is not None and work["lng"] is not None

    # Persisted
    r = client.get("/api/auth/me", headers=user["headers"])
    assert r.json()["fullName"] == "Asha Rao"
    assert len(r.json()["addresses"]) == 2

    # Invalid allergen rejected
    r = client.patch("/api/auth/me", json={"allergens": ["unicorn"]}, headers=user["headers"])
    assert r.status_code == 422


def test_eval_token_creates_fresh_isolated_users(client):
    first = eval_user(client, diet="veg", allergens=["peanut"], city="Pune", budget=400)
    second = eval_user(client, diet="veg", allergens=["peanut"], city="Pune", budget=400)
    assert first["userId"] != second["userId"]
    assert first["token"] != second["token"]

    me = client.get("/api/auth/me", headers=first["headers"]).json()
    assert me["dietaryPreference"] == "vegetarian"
    assert me["allergens"] == ["peanuts"]
    assert me["city"] == "Pune"
    assert me["defaultBudget"] == 400

    nj = eval_user(client, diet="nonveg", city="Chennai")
    me_nj = client.get("/api/auth/me", headers=nj["headers"]).json()
    assert me_nj["dietaryPreference"] == "non-vegetarian"

    j = eval_user(client, diet="jain", city="Mumbai")
    assert client.get("/api/auth/me", headers=j["headers"]).json()["dietaryPreference"] == "jain"

    e = eval_user(client, diet="eggetarian", city="Delhi")
    assert client.get("/api/auth/me", headers=e["headers"]).json()["dietaryPreference"] == "eggetarian"

    # Adversarial inputs
    r = client.post("/api/eval/token", json={"diet": "keto", "allergens": [], "city": "Pune"})
    assert r.status_code == 422
    r = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": ""})
    assert r.status_code == 422
    r = client.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": -5})
    assert r.status_code == 422


def test_rate_limit_on_sensitive_endpoint(client):
    original = settings.auth_rate_limit_per_minute
    settings.auth_rate_limit_per_minute = 2
    try:
        from app.core.rate_limit import limiter

        limiter.reset()
        payload = {"email": "ratelimit@example.com", "password": "WrongPass123"}
        assert client.post("/api/auth/login", json=payload).status_code == 401
        assert client.post("/api/auth/login", json=payload).status_code == 401
        r = client.post("/api/auth/login", json=payload)
        assert r.status_code == 429
        assert r.json()["code"] == "RATE_LIMITED"
        assert set(r.json().keys()) == {"detail", "code"}
    finally:
        settings.auth_rate_limit_per_minute = original
