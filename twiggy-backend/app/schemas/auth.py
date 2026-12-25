from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=72)
    fullName: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=80)
    dietaryPreference: str | None = None
    allergens: list[str] | None = None
    otherAllergen: str | None = Field(default=None, max_length=120)
    defaultBudget: int | None = None


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=72)


class RefreshRequest(BaseModel):
    refreshToken: str | None = None


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    fullName: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=80)
    dietaryPreference: str | None = None
    allergens: list[str] | None = None
    otherAllergen: str | None = Field(default=None, max_length=120)
    defaultBudget: int | None = None
    addresses: list[dict[str, Any]] | None = None


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    diet: str = Field(min_length=2, max_length=20)
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=80)
    budget: int | None = None


class MessageResponse(BaseModel):
    message: str
