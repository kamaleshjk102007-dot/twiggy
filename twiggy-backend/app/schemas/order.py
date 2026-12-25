from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class OrderPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    addressId: str | None = None


class CreateOrderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    confirmationId: str | None = None
    addressId: str | None = None
    # Retained for API compatibility. Order creation ignores this field; the
    # server requires a persisted approval created by /approve.
    extraApproved: bool = False


class OrderApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    confirmationId: str
    approvedTotal: int = Field(ge=0)
    extraApprovedTotal: int | None = Field(default=None, ge=0)
    addressId: str | None = None


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")


class GenieChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    conversationId: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
