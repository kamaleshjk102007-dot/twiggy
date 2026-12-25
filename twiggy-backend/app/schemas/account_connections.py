from __future__ import annotations

from pydantic import BaseModel, Field


class UnlinkChatGPTRequest(BaseModel):
    password: str = Field(min_length=8, max_length=72)
