"""Profile endpoint. PATCH /api/auth/me is the backend-confirmed profile update path."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.dependencies import CurrentUser, DbSession
from app.schemas.auth import ProfileUpdateRequest
from app.services import auth_service
from app.utils.serializers import user_to_dict

router = APIRouter(prefix="/api/auth", tags=["profile"])


@router.patch("/me")
def update_me(payload: ProfileUpdateRequest, user: CurrentUser, db: DbSession):
    """Update the authenticated user's profile (fields are optional).

    - dietaryPreference accepts vegetarian | non-vegetarian | jain | eggetarian
      (or veg | nonveg).
    - allergens accepts peanuts | dairy | gluten | soy | shellfish | egg |
      tree_nut | tree_nut | other.
    - addresses replaces the saved address list when provided; entries without
      coordinates get deterministic approximate coordinates in a known city.
    """
    data = payload.model_dump(exclude_unset=True)
    updated = auth_service.update_profile(db, user, data)
    return user_to_dict(updated)
