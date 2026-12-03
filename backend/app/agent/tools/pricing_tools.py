"""Deterministic pricing and profit tools."""

from __future__ import annotations

from typing import Any

from app.schemas.pricing import PricingInput
from app.services.pricing_service import calculate_pricing


def tool_calculate_pricing(payload: dict[str, Any]) -> dict[str, Any]:
    result = calculate_pricing(PricingInput(**payload))
    return result.model_dump()
