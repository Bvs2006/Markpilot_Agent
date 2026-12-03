"""Pydantic schemas for deterministic pricing and profit calculations."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PricingInput(BaseModel):
    purchase_cost: float = Field(..., ge=0)
    packaging_cost: float = Field(default=0.0, ge=0)
    shipping_cost: float = Field(default=0.0, ge=0)
    marketplace_fee_amount: float = Field(default=0.0, ge=0)
    marketplace_fee_percent: float = Field(default=0.0, ge=0, lt=100)
    other_expenses: float = Field(default=0.0, ge=0)
    selling_price: float | None = Field(default=None, ge=0)
    desired_margin_percent: float | None = Field(default=None, ge=0, lt=100)
    gst_percent: float = Field(default=0.0, ge=0, le=100)


class PricingResult(BaseModel):
    total_cost: float
    marketplace_fee_total: float
    gst_amount: float
    selling_price: float
    gross_profit: float
    estimated_net_profit: float
    profit_margin_percent: float
    break_even_price: float
    suggested_selling_price: float
