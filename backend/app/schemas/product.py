"""Pydantic validation schemas for products and inventory."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ProductCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    sku: str | None = Field(default=None, max_length=128)
    category: str | None = Field(default=None, max_length=128)
    purchase_cost: float = Field(default=0.0, ge=0)
    selling_price: float = Field(default=0.0, ge=0)
    quantity: float = Field(default=0.0, ge=0)
    unit: str = Field(default="pcs", min_length=1, max_length=32)
    low_stock_threshold: float | None = Field(default=None, ge=0)
    brand: str | None = Field(default=None, max_length=128)
    image_url: str | None = Field(default=None, max_length=512)
    gst_rate: float | None = Field(default=None, ge=0, le=100)
    hsn_code: str | None = Field(default=None, max_length=32)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    sku: str | None = Field(default=None, max_length=128)
    category: str | None = Field(default=None, max_length=128)
    purchase_cost: float | None = Field(default=None, ge=0)
    selling_price: float | None = Field(default=None, ge=0)
    unit: str | None = Field(default=None, min_length=1, max_length=32)
    low_stock_threshold: float | None = Field(default=None, ge=0)
    brand: str | None = Field(default=None, max_length=128)
    image_url: str | None = Field(default=None, max_length=512)
    gst_rate: float | None = Field(default=None, ge=0, le=100)
    hsn_code: str | None = Field(default=None, max_length=32)


class ProductOut(BaseModel):
    id: int
    business_id: int
    name: str
    description: str | None
    sku: str | None
    category: str | None
    purchase_cost: float
    selling_price: float
    quantity: float
    unit: str
    low_stock_threshold: float | None
    brand: str | None
    image_url: str | None
    gst_rate: float | None
    hsn_code: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class StockAdjustmentRequest(BaseModel):
    quantity_change: float
    transaction_type: str = Field(default="adjustment", pattern="^(restock|sale|adjustment|initial)$")
    reason: str = Field(default="Manual stock update", max_length=255)
