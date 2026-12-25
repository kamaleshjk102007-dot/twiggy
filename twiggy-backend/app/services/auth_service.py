"""Authentication, profile and evaluation-token services."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppError, ConflictError, UnauthorizedError, ValidationAppError
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    verify_password,
)
from app.models.address import Address
from app.models.user import PasswordResetToken, RefreshToken, User, UserProfile, new_uuid
from app.services.audit_service import audit
from app.utils.constants import normalize_allergen, normalize_allergens, normalize_diet

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_BCRYPT_MAX = 72


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_password(password: str) -> None:
    if not isinstance(password, str) or len(password) < 8:
        raise ValidationAppError("Password must be at least 8 characters.")
    if len(password.encode("utf-8")) > _BCRYPT_MAX:
        raise ValidationAppError("Password must be at most 72 bytes.")


def load_user(db: Session, user_id: str) -> User | None:
    return db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.addresses))
        .where(User.id == user_id)
    ).scalar_one_or_none()


def load_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.addresses))
        .where(func.lower(User.email) == normalize_email(email))
    ).scalar_one_or_none()


def _issue_tokens(db: Session, user: User) -> dict:
    access = create_access_token(user.id)
    raw_refresh = new_opaque_token(48)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw_refresh),
            expires_at=_now() + timedelta(days=_refresh_days()),
        )
    )
    return {"accessToken": access, "refreshToken": raw_refresh}


def _refresh_days() -> int:
    from app.core.config import settings

    return settings.refresh_token_expire_days


def _clean_allergens(raw: Any) -> tuple[list[str], str | None]:
    """Returns (canonical_allergens, error)."""
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], "allergens must be a list"
    codes: list[str] = []
    for value in raw:
        code = normalize_allergen(str(value))
        if code is None:
            return [], f"Unknown allergen '{value}'."
        if code not in codes:
            codes.append(code)
    return codes, None


def _parse_budget(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        raise ValidationAppError("defaultBudget must be a whole number.")
    if num < 0 or num > 100000:
        raise ValidationAppError("defaultBudget must be between 0 and 100000.")
    return num


def signup(db: Session, payload: dict) -> dict:
    email = normalize_email(payload.get("email", ""))
    password = payload.get("password", "")
    full_name = (payload.get("fullName") or "").strip()
    if not EMAIL_RE.match(email):
        raise ValidationAppError("Enter a valid email address.")
    validate_password(password)
    if len(full_name) < 2:
        raise ValidationAppError("Enter your full name.")
    if load_user_by_email(db, email):
        raise ConflictError("An account with this email already exists.", "EMAIL_TAKEN")

    allergens, err = _clean_allergens(payload.get("allergens"))
    if err:
        raise ValidationAppError(err)
    diet = normalize_diet(payload.get("dietaryPreference"), default="nonveg")

    user = User(id=new_uuid(), email=email, password_hash=hash_password(password))
    user.profile = UserProfile(
        full_name=full_name[:120],
        phone=(payload.get("phone") or "")[:20],
        city=(payload.get("city") or "")[:80],
        address=(payload.get("address") or "")[:300],
        dietary_preference=diet,
        allergens=allergens,
        other_allergen=(payload.get("otherAllergen") or "")[:120],
        default_budget=_parse_budget(payload.get("defaultBudget")) if payload.get("defaultBudget") is not None else 300,
    )
    db.add(user)
    db.flush()

    line1 = (payload.get("address") or "").strip()
    city = (payload.get("city") or "").strip()
    if line1:
        db.add(
            Address(
                user_id=user.id,
                label="Home",
                line1=line1[:300],
                city=city[:80] or "Unknown",
                is_default=True,
            )
        )
    audit(db, action="auth.signup", entity_type="user", entity_id=user.id, user_id=user.id)
    tokens = _issue_tokens(db, user)
    db.commit()
    user = load_user(db, user.id)
    return {**tokens, "user": user}


def login(db: Session, email: str, password: str) -> dict:
    email = normalize_email(email)
    if not email or not password:
        raise ValidationAppError("Email and password are required.")
    user = load_user_by_email(db, email)
    if not user or not verify_password(password, user.password_hash):
        # Same message for unknown email and wrong password
        raise UnauthorizedError("Email or password is incorrect.", "INVALID_CREDENTIALS")
    if not user.is_active:
        raise UnauthorizedError("This account is disabled.", "ACCOUNT_DISABLED")
    user_id = user.id
    tokens = _issue_tokens(db, user)
    db.commit()
    return {**tokens, "user": load_user(db, user_id)}


def refresh(db: Session, raw_refresh_token: str | None) -> dict:
    if not raw_refresh_token:
        raise UnauthorizedError("Refresh token is required.", "INVALID_REFRESH")
    token_hash = hash_token(raw_refresh_token)
    row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    ).scalar_one_or_none()
    now = _now()
    if not row or row.revoked_at is not None or row.expires_at <= now:
        raise UnauthorizedError("Session expired. Please sign in again.", "INVALID_REFRESH")
    user = load_user(db, row.user_id)
    if not user or not user.is_active:
        raise UnauthorizedError("Session expired. Please sign in again.", "INVALID_REFRESH")
    # Rotate: revoke old, issue new
    row.revoked_at = now
    access = create_access_token(user.id)
    new_raw = new_opaque_token(48)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(new_raw),
            expires_at=now + timedelta(days=_refresh_days()),
        )
    )
    db.commit()
    return {"accessToken": access, "refreshToken": new_raw, "user": user}


def logout(db: Session, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_refresh_token))
    ).scalar_one_or_none()
    if row:
        now = _now()
        if row.revoked_at is None:
            row.revoked_at = now
        user = db.get(User, row.user_id)
        if user is not None:
            # Access tokens carry second-resolution iat claims. Advancing one
            # second reliably invalidates every access token issued pre-logout.
            user.tokens_valid_after = now + timedelta(seconds=1)
        db.commit()


def forgot_password(db: Session, email: str) -> dict:
    """Always returns the same message so account existence is not revealed.

    No email provider is configured; in non-production the reset token is
    returned to the caller for development and testing only.
    """
    from app.core.config import settings

    email = normalize_email(email)
    if not EMAIL_RE.match(email):
        raise ValidationAppError("Enter a valid email address.")
    message = "If an account exists for this email, a reset link is on its way."
    user = load_user_by_email(db, email)
    reset_token = None
    if user:
        reset_token = new_opaque_token(32)
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(reset_token),
                expires_at=_now() + timedelta(minutes=30),
            )
        )
        audit(db, action="auth.forgot_password", entity_type="user", entity_id=user.id, user_id=user.id)
        db.commit()
    result: dict = {"message": message}
    # Development-only aid: no mail provider is wired yet.
    if reset_token and not settings.is_production:
        result["devResetToken"] = reset_token
    return result


def update_profile(db: Session, user: User, payload: dict) -> User:
    profile = user.profile or UserProfile(user_id=user.id)
    if user.profile is None:
        user.profile = profile

    if "fullName" in payload and payload["fullName"] is not None:
        name = str(payload["fullName"]).strip()
        if len(name) < 2:
            raise ValidationAppError("Enter your full name.")
        profile.full_name = name[:120]
    if "phone" in payload and payload["phone"] is not None:
        phone = str(payload["phone"]).strip()
        if phone and not re.match(r"^[+0-9()\-\s]{6,20}$", phone):
            raise ValidationAppError("Enter a valid phone number.")
        profile.phone = phone[:20]
    if "address" in payload and payload["address"] is not None:
        profile.address = str(payload["address"]).strip()[:300]
    if "city" in payload and payload["city"] is not None:
        profile.city = str(payload["city"]).strip()[:80]
    if "dietaryPreference" in payload and payload["dietaryPreference"] is not None:
        profile.dietary_preference = normalize_diet(payload["dietaryPreference"], default=profile.dietary_preference)
    if "allergens" in payload and payload["allergens"] is not None:
        allergens, err = _clean_allergens(payload["allergens"])
        if err:
            raise ValidationAppError(err)
        profile.allergens = allergens
    if "otherAllergen" in payload and payload["otherAllergen"] is not None:
        profile.other_allergen = str(payload["otherAllergen"]).strip()[:120]
    if "defaultBudget" in payload and payload["defaultBudget"] is not None:
        budget = _parse_budget(payload["defaultBudget"])
        if budget is not None and budget > 0:
            profile.default_budget = budget

    if "addresses" in payload and isinstance(payload["addresses"], list):
        from app.services.geo_service import geocode_address

        incoming = payload["addresses"]
        existing_by_id = {a.id: a for a in user.addresses}
        final_addrs: list[Address] = []
        default_assigned = False
        for raw in incoming:
            if not isinstance(raw, dict):
                continue
            aid = raw.get("id")
            line1 = str(raw.get("line1") or "").strip()
            city = str(raw.get("city") or profile.city or "").strip()
            if not line1:
                continue
            lat = raw.get("lat") if isinstance(raw.get("lat"), (int, float)) else None
            lng = raw.get("lng") if isinstance(raw.get("lng"), (int, float)) else None
            if lat is None or lng is None:
                lat, lng = geocode_address(line1, city)
            is_default = bool(raw.get("isDefault")) and not default_assigned
            if is_default:
                default_assigned = True
            if aid and aid in existing_by_id:
                addr = existing_by_id[aid]
                if addr in final_addrs:
                    continue
                addr.label = str(raw.get("label") or addr.label)[:40]
                addr.line1 = line1[:300]
                addr.city = city[:80] or addr.city
                addr.pincode = (str(raw.get("pincode"))[:10] if raw.get("pincode") else None)
                addr.lat = float(lat) if lat is not None else addr.lat
                addr.lng = float(lng) if lng is not None else addr.lng
                addr.is_default = is_default
                final_addrs.append(addr)
            else:
                addr = Address(
                    user_id=user.id,
                    label=str(raw.get("label") or "Home")[:40],
                    line1=line1[:300],
                    city=city[:80] or "Unknown",
                    pincode=(str(raw.get("pincode"))[:10] if raw.get("pincode") else None),
                    lat=float(lat) if lat is not None else None,
                    lng=float(lng) if lng is not None else None,
                    is_default=is_default,
                )
                db.add(addr)
                db.flush()
                final_addrs.append(addr)
                user.addresses.append(addr)
        for aid, addr in existing_by_id.items():
            if addr not in final_addrs:
                if addr in user.addresses:
                    user.addresses.remove(addr)
                db.delete(addr)
        if final_addrs and not any(a.is_default for a in final_addrs):
            final_addrs[0].is_default = True
        if final_addrs:
            default_addr = next(a for a in final_addrs if a.is_default)
            profile.address = default_addr.line1
            profile.city = default_addr.city

    if "address" in payload and payload["address"] is not None and not payload.get("addresses"):
        profile.address = str(payload["address"]).strip()[:300]

    db.flush()
    # Ensure a default address exists when the user has a saved address line
    if not any(a.is_default for a in user.addresses) and user.addresses:
        user.addresses[0].is_default = True
    if profile.address and not user.addresses:
        db.add(
            Address(
                user_id=user.id,
                label="Home",
                line1=profile.address[:300],
                city=profile.city[:80] or "Unknown",
                is_default=True,
            )
        )
    audit(db, action="profile.updated", entity_type="user", entity_id=user.id, user_id=user.id)
    db.commit()
    return load_user(db, user.id)


def create_eval_user(db: Session, *, diet: str, allergens: list[str], city: str, budget: int | None) -> dict:
    """POST /api/eval/token contract: fresh isolated user per request."""
    if not diet or normalize_diet(diet, default="") == "":
        raise ValidationAppError("diet must be one of veg, jain, eggetarian, nonveg.")
    canonical_diet = normalize_diet(diet, default="")
    if not canonical_diet:
        raise ValidationAppError("diet must be one of veg, jain, eggetarian, nonveg.")
    codes, err = _clean_allergens(allergens or [])
    if err:
        raise ValidationAppError(err)
    city_clean = (city or "").strip()
    if not city_clean:
        raise ValidationAppError("city is required.")
    if budget is not None:
        if not isinstance(budget, int) or isinstance(budget, bool) or budget < 0 or budget > 1000000:
            raise ValidationAppError("budget must be a non-negative whole number.")
    user_id = new_uuid()
    suffix = secrets.token_hex(4)
    user = User(
        id=user_id,
        email=f"eval+{user_id[:8]}-{suffix}@eval.twiggy.local",
        password_hash=hash_password(new_opaque_token(24)),
        is_eval_user=True,
    )
    user.profile = UserProfile(
        full_name="Eval User",
        phone="",
        city=city_clean[:80],
        address="",
        dietary_preference=canonical_diet,
        allergens=codes,
        other_allergen="",
        default_budget=budget,
    )
    db.add(user)
    db.flush()
    address = Address(
        user_id=user_id,
        label="Home",
        line1="",
        city=city_clean[:80],
        is_default=True,
    )
    db.add(address)
    audit(db, action="eval.user_created", entity_type="user", entity_id=user_id, user_id=user_id,
          meta={"diet": canonical_diet, "city": city_clean})
    tokens = _issue_tokens(db, user)
    db.commit()
    return {"token": tokens["accessToken"], "userId": user_id}


def count_users(db: Session) -> int:
    return int(db.execute(select(func.count(User.id))).scalar_one())
