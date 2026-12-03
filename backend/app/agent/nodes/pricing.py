"""Pricing and Profit specialist node using deterministic Python calculations."""

from __future__ import annotations

import re

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, reply_message
from app.agent.state import AgentState
from app.agent.tools.pricing_tools import tool_calculate_pricing
from app.agent.tools.product_tools import tool_get_product


class PricingExtraction(BaseModel):
    product_name: str | None = None
    purchase_cost: float | None = None
    packaging_cost: float = 0.0
    shipping_cost: float = 0.0
    marketplace_fee_amount: float = 0.0
    marketplace_fee_percent: float = 0.0
    other_expenses: float = 0.0
    selling_price: float | None = None
    desired_margin_percent: float | None = None
    gst_percent: float = 0.0


def _heuristic_pricing(text: str) -> PricingExtraction:
    nums = [float(n) for n in re.findall(r"(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)", text.lower())]
    if len(nums) >= 2:
        return PricingExtraction(purchase_cost=nums[0], selling_price=nums[1])
    if len(nums) == 1:
        return PricingExtraction(purchase_cost=nums[0])
    return PricingExtraction()


def pricing_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    user_text = latest_user_text(state)

    parsed = extract_structured(
        "Extract pricing and profit calculation inputs from the user's message: "
        "product_name, purchase_cost, packaging_cost, shipping_cost, marketplace_fee_amount, "
        "marketplace_fee_percent, other_expenses, selling_price, desired_margin_percent, gst_percent.",
        user_text,
        PricingExtraction,
    ) or _heuristic_pricing(user_text)

    if parsed.purchase_cost is None and business_id and parsed.product_name:
        prod = tool_get_product(business_id, name=parsed.product_name)
        if prod:
            parsed.purchase_cost = prod["purchase_cost"]
            if parsed.selling_price is None and prod["selling_price"] > 0:
                parsed.selling_price = prod["selling_price"]

    if parsed.purchase_cost is None:
        return reply_message(
            "To calculate your exact profit and break-even price, please share:\n"
            "• Purchase cost\n• Packaging & shipping costs (optional)\n"
            "• Marketplace fee % or amount (optional)\n• Selling price OR desired margin %",
            user_id=user_id,
            business_id=business_id,
        )

    try:
        result = tool_calculate_pricing(parsed.model_dump(exclude={"product_name"}))
    except Exception as exc:
        return reply_message(f"Pricing calculation error: {exc}", user_id=user_id, business_id=business_id)

    msg = generate_natural_reply(
        "Present the exact calculated pricing breakdown from Context Data without modifying any numbers.",
        user_text,
        language=lang,
        context_data=result,
    )
    if not msg:
        msg = (
            "💰 *Pricing & Profit Breakdown (Deterministic):*\n"
            f"• Total Cost: ₹{result['total_cost']:.2f}\n"
            f"• Marketplace Fees: ₹{result['marketplace_fee_total']:.2f}\n"
            f"• GST Amount: ₹{result['gst_amount']:.2f}\n"
            f"• Selling Price: ₹{result['selling_price']:.2f}\n"
            f"• Gross Profit: ₹{result['gross_profit']:.2f}\n"
            f"• Estimated Net Profit: ₹{result['estimated_net_profit']:.2f} ({result['profit_margin_percent']}%)\n"
            f"• Break-even Price: ₹{result['break_even_price']:.2f}\n"
            f"• Suggested Selling Price: ₹{result['suggested_selling_price']:.2f}"
        )
    return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=result)
