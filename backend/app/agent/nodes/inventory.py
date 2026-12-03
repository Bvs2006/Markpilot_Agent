"""Inventory Management specialist node."""

from __future__ import annotations

import re

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.inventory_tools import (
    tool_add_stock,
    tool_adjust_stock,
    tool_check_stock,
    tool_low_stock_items,
    tool_out_of_stock_items,
    tool_reduce_stock,
    tool_stock_history,
    tool_suggest_restocking,
)
from app.agent.tools.product_tools import tool_get_product


class InventoryExtraction(BaseModel):
    operation: str = "check"  # check | add_stock | reduce_stock | adjust_stock | low_stock | out_of_stock | history | restock_suggest
    product_name: str | None = None
    quantity: float | None = None
    threshold: float | None = None
    reason: str | None = None


def _heuristic_inventory(text: str) -> InventoryExtraction:
    low = text.lower()
    if any(k in low for k in ["out of stock", "zero stock", "finished"]):
        return InventoryExtraction(operation="out_of_stock")
    if any(k in low for k in ["history", "transactions", "movements"]):
        return InventoryExtraction(operation="history")
    if any(k in low for k in ["suggest restock", "restock suggestion", "how much to order"]):
        return InventoryExtraction(operation="restock_suggest")
    thresh_match = re.search(r"(?:less than|below|under)\s*(\d+(?:\.\d+)?)", low)
    if any(k in low for k in ["running low", "low stock", "low-stock"]) or thresh_match:
        return InventoryExtraction(
            operation="low_stock",
            threshold=float(thresh_match.group(1)) if thresh_match else None,
        )
    stock_q = re.search(r"([a-zA-Z0-9\s]+?)\s+stock\s*(?:entha|how much|check)?", low)
    if stock_q and "add" not in low and "reduce" not in low:
        return InventoryExtraction(operation="check", product_name=stock_q.group(1).strip())
    return InventoryExtraction(operation="check")


def inventory_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)
    parsed = extract_structured(
        "Extract inventory management intent: "
        "operation in {'check', 'add_stock', 'reduce_stock', 'adjust_stock', 'low_stock', 'out_of_stock', 'history', 'restock_suggest'}. "
        "Handle Indian English/Telugu/Hindi like 'Rice stock entha undi?' (check, product_name='Rice'), "
        "'Which products are running low?' (low_stock), 'Show products with less than 5 kg stock' (low_stock, threshold=5).",
        user_text,
        InventoryExtraction,
    ) or _heuristic_inventory(user_text)

    op = parsed.operation.lower()

    if op in {"add_stock", "reduce_stock", "adjust_stock"}:
        if not parsed.product_name or parsed.quantity is None:
            return reply_message(
                "Please mention the product name and quantity, e.g., 'Add stock 15 kg Rice' or 'Reduce stock 2 kg Sugar'.",
                user_id=user_id,
                business_id=business_id,
            )
        product = tool_get_product(business_id, name=parsed.product_name)
        if not product:
            return reply_message(
                f"Product '{parsed.product_name}' not found in your catalog.",
                user_id=user_id,
                business_id=business_id,
            )
        try:
            if op == "add_stock":
                res = tool_add_stock(
                    business_id, product["id"], parsed.quantity, reason=parsed.reason or "Restock", user_id=user_id
                )
            elif op == "reduce_stock":
                res = tool_reduce_stock(
                    business_id, product["id"], parsed.quantity, reason=parsed.reason or "Sale", user_id=user_id
                )
            else:
                res = tool_adjust_stock(
                    business_id,
                    product["id"],
                    parsed.quantity,
                    is_absolute=True,
                    reason=parsed.reason or "Manual adjustment",
                    user_id=user_id,
                )
        except Exception as exc:
            return reply_message(f"Could not update stock: {exc}", user_id=user_id, business_id=business_id)

        msg = generate_natural_reply(
            "Confirm the stock change and new balance from Context Data.",
            user_text,
            language=lang,
            context_data=res,
        ) or f"📦 Updated *{res['product_name']}* stock to {res['new_quantity']} {res['unit']} (Transaction #{res['tx_id']})."
        return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=res)

    if op == "low_stock":
        items = tool_low_stock_items(business_id, threshold_override=parsed.threshold)
        data = {"low_stock_items": items}
        msg = generate_natural_reply(
            "Return a clear list of low-stock items strictly from Context Data.",
            user_text,
            language=lang,
            context_data=data,
        )
        if not msg:
            if not items:
                msg = "✅ No products are currently below their low-stock threshold."
            else:
                lines = [f"• *{i['name']}*: {i['quantity']} {i['unit']} (threshold: {i['threshold']})" for i in items]
                msg = "⚠️ *Low-Stock Products:*\n" + "\n".join(lines)
        return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=data)

    if op == "out_of_stock":
        items = tool_out_of_stock_items(business_id)
        data = {"out_of_stock_items": items}
        if not items:
            return reply_message("✅ No products are out of stock right now.", user_id=user_id, business_id=business_id, tool_results=data)
        lines = [f"• *{i['name']}* (0 {i['unit']})" for i in items]
        return reply_message("🚨 *Out-of-Stock Products:*\n" + "\n".join(lines), user_id=user_id, business_id=business_id, tool_results=data)

    if op == "history":
        prod = tool_get_product(business_id, name=parsed.product_name) if parsed.product_name else None
        hist = tool_stock_history(business_id, product_id=prod["id"] if prod else None)
        data = {"history": hist}
        if not hist:
            return reply_message("No inventory transactions recorded yet.", user_id=user_id, business_id=business_id, tool_results=data)
        lines = [
            f"• {h['product_name']}: {h['transaction_type']} ({h['quantity_change']:+g}) -> {h['new_quantity']} ({h['reason']})"
            for h in hist[:15]
        ]
        return reply_message("📜 *Recent Stock History:*\n" + "\n".join(lines), user_id=user_id, business_id=business_id, tool_results=data)

    if op == "restock_suggest":
        suggestions = tool_suggest_restocking(business_id)
        data = {"restock_suggestions": suggestions}
        if not suggestions:
            return reply_message("✅ All products are sufficiently stocked.", user_id=user_id, business_id=business_id, tool_results=data)
        lines = [
            f"• *{s['name']}*: current {s['current_quantity']} {s['unit']} -> suggest ordering {s['suggested_restock_quantity']} {s['unit']} (est. cost ₹{s['estimated_purchase_cost']:.2f})"
            for s in suggestions
        ]
        return reply_message("🛒 *Restocking Suggestions:*\n" + "\n".join(lines), user_id=user_id, business_id=business_id, tool_results=data)

    stock_items = tool_check_stock(business_id, product_query=parsed.product_name)
    data = {"stock": stock_items}
    msg = generate_natural_reply(
        "Report the exact inventory quantities from Context Data.",
        user_text,
        language=lang,
        context_data=data,
    )
    if not msg:
        if not stock_items:
            msg = "No matching stock records found."
        else:
            lines = [f"• *{s['name']}*: {s['quantity']} {s['unit']} ({s['status']})" for s in stock_items[:25]]
            msg = "📊 *Current Inventory:*\n" + "\n".join(lines)
    return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=data)
