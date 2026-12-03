"""Pydantic validation schemas for business onboarding and management."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


SupportedLanguage = Literal["en", "te", "hi"]


class BusinessCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    owner_name: str = Field(..., min_length=1, max_length=255)
    business_type: str = Field(..., min_length=1, max_length=128)
    city: str = Field(..., min_length=1, max_length=128)
    state: str = Field(..., min_length=1, max_length=128)
    preferred_language: SupportedLanguage = "en"
    currency: str = Field(default="INR", min_length=1, max_length=16)
    description: str | None = None
    gst_registered: bool = False
    gstin: str | None = Field(default=None, max_length=32)


class BusinessUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    owner_name: str | None = Field(default=None, min_length=1, max_length=255)
    business_type: str | None = Field(default=None, min_length=1, max_length=128)
    city: str | None = Field(default=None, min_length=1, max_length=128)
    state: str | None = Field(default=None, min_length=1, max_length=128)
    preferred_language: SupportedLanguage | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=16)
    description: str | None = None
    gst_registered: bool | None = None
    gstin: str | None = Field(default=None, max_length=32)
    low_stock_default_threshold: float | None = Field(default=None, ge=0)


class BusinessOut(BaseModel):
    id: int
    owner_user_id: int
    name: str
    owner_name: str
    business_type: str
    city: str
    state: str
    preferred_language: str
    currency: str
    description: str | None
    gst_registered: bool
    gstin: str | None
    onboarding_completed: bool
    low_stock_default_threshold: float
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
