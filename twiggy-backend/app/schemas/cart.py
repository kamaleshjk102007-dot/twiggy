from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AddCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    dishId: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=10)
    budgetCap: int | None = Field(default=None, ge=1)


class UpdateCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    quantity: int = Field(ge=0, le=10)
