"""Deterministic Python pricing and profit calculation service (no LLM arithmetic)."""

from __future__ import annotations

from app.schemas.pricing import PricingInput, PricingResult


def calculate_pricing(data: PricingInput) -> PricingResult:
    """Calculate total cost, profits, margin, break-even price, and suggested selling price."""
    fixed_cost = (
        float(data.purchase_cost)
        + float(data.packaging_cost)
        + float(data.shipping_cost)
        + float(data.marketplace_fee_amount)
        + float(data.other_expenses)
    )
    fee_rate = float(data.marketplace_fee_percent) / 100.0
    gst_rate = float(data.gst_percent) / 100.0

    # Break-even where: price - (fixed_cost + price * fee_rate + price * gst_rate) = 0
    denominator_be = 1.0 - fee_rate - gst_rate
    if denominator_be <= 0:
        raise ValueError("Combined marketplace fee % and GST % must be less than 100%.")
    break_even_price = round(fixed_cost / denominator_be, 2)

    if data.desired_margin_percent is not None:
        margin_rate = float(data.desired_margin_percent) / 100.0
        denominator_target = 1.0 - fee_rate - gst_rate - margin_rate
        if denominator_target <= 0:
            raise ValueError("Combined fee %, GST %, and desired margin % must be less than 100%.")
        suggested_selling_price = round(fixed_cost / denominator_target, 2)
    else:
        # Default healthy 20% net margin recommendation if no desired margin specified
        default_margin = 0.20
        denom = 1.0 - fee_rate - gst_rate - default_margin
        suggested_selling_price = round(fixed_cost / denom, 2) if denom > 0 else round(break_even_price * 1.2, 2)

    active_selling_price = float(data.selling_price) if data.selling_price is not None else suggested_selling_price
    marketplace_fee_total = round(float(data.marketplace_fee_amount) + active_selling_price * fee_rate, 2)
    gst_amount = round(active_selling_price * gst_rate, 2)
    total_cost = round(
        float(data.purchase_cost)
        + float(data.packaging_cost)
        + float(data.shipping_cost)
        + float(data.other_expenses)
        + marketplace_fee_total,
        2,
    )
    gross_profit = round(active_selling_price - float(data.purchase_cost), 2)
    estimated_net_profit = round(active_selling_price - total_cost - gst_amount, 2)
    profit_margin_percent = (
        round((estimated_net_profit / active_selling_price) * 100.0, 2) if active_selling_price > 0 else 0.0
    )

    return PricingResult(
        total_cost=total_cost,
        marketplace_fee_total=marketplace_fee_total,
        gst_amount=gst_amount,
        selling_price=round(active_selling_price, 2),
        gross_profit=gross_profit,
        estimated_net_profit=estimated_net_profit,
        profit_margin_percent=profit_margin_percent,
        break_even_price=break_even_price,
        suggested_selling_price=suggested_selling_price,
    )
