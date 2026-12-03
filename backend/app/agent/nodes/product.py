"""Product Management specialist node (CRUD, search, CSV/Excel export, destructive confirmations)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.product_tools import (
    tool_add_product,
    tool_delete_product,
    tool_export_products_csv,
    tool_get_product,
    tool_list_products,
    tool_search_products,
    tool_update_product,
)


class ProductIntentExtraction(BaseModel):
    operation: str = "list"  # add | update | delete | get | list | search | export
    name: str | None = None
    description: str | None = None
    sku: str | None = None
    category: str | None = None
    purchase_cost: float | None = None
    selling_price: float | None = None
    quantity: float | None = None
    unit: str | None = None
    brand: str | None = None
    gst_rate: float | None = None
    hsn_code: str | None = None
    search_query: str | None = None
    max_price: float | None = None
    min_price: float | None = None
    export_format: str = "csv"


def _heuristic_parse_product(text: str) -> ProductIntentExtraction:
    low = text.lower()
    if "export" in low:
        fmt = "xlsx" if ("excel" in low or "xlsx" in low) else "csv"
        return ProductIntentExtraction(operation="export", export_format=fmt)

    below_match = re.search(r"(?:below|under|less than)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)", low)
    if below_match:
        return ProductIntentExtraction(operation="search", max_price=float(below_match.group(1)))

    # e.g. "Update the price of sugar to ₹50"
    upd_match = re.search(
        r"update\s+(?:the\s+)?price\s+(?:of\s+)?([a-zA-Z0-9\s]+?)\s+to\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)",
        low,
    )
    if upd_match:
        return ProductIntentExtraction(
            operation="update",
            name=upd_match.group(1).strip().title(),
            selling_price=float(upd_match.group(2)),
        )

    # e.g. "Delete sugar" / "Remove rice"
    del_match = re.search(r"(?:delete|remove)\s+(?:product\s+)?([a-zA-Z0-9\s]+)$", low)
    if del_match:
        return ProductIntentExtraction(operation="delete", name=del_match.group(1).strip())

    # e.g. "Add 10 kg rice" or "Add Premium Basmati Rice at ₹120 per kg"
    add_qty = re.search(
        r"add\s+(\d+(?:\.\d+)?)\s*(kg|g|l|ltr|ml|pcs|pack|packs|box|boxes|dozen)?\s+([a-zA-Z0-9\s]+?)(?:\s+(?:at|@)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?))?$",
        low,
    )
    if add_qty:
        return ProductIntentExtraction(
            operation="add",
            quantity=float(add_qty.group(1)),
            unit=add_qty.group(2) or "pcs",
            name=add_qty.group(3).strip().title(),
            selling_price=float(add_qty.group(4)) if add_qty.group(4) else 0.0,
        )

    add_price = re.search(
        r"add\s+([a-zA-Z0-9\s]+?)\s+(?:at|@)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)(?:\s*(?:per|/)\s*([a-zA-Z]+))?$",
        low,
    )
    if add_price:
        return ProductIntentExtraction(
            operation="add",
            name=add_price.group(1).strip().title(),
            selling_price=float(add_price.group(2)),
            unit=add_price.group(3) or "pcs",
            quantity=0.0,
        )

    if any(k in low for k in ["show", "list", "catalog", "catalogue", "products", "chupinchu"]):
        return ProductIntentExtraction(operation="list")

    return ProductIntentExtraction(operation="search", search_query=text.strip())


def product_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)

    # Handle pending destructive delete confirmation first
    pending = state.get("pending_action")
    approval = state.get("approval_status")
    if pending and pending.get("type") == "delete_product":
        if approval == "approved":
            res = tool_delete_product(business_id, int(pending["product_id"]), user_id=user_id)
            return reply_message(
                f"🗑️ Deleted product '{res['name']}' from your active catalog.",
                pending_action=None,
                approval_status=None,
                tool_results=res,
            )
        if approval == "rejected":
            return reply_message(
                "Cancelled product deletion. Your catalog remains unchanged.",
                pending_action=None,
                approval_status=None,
            )

    parsed = extract_structured(
        "Extract the product management intent and fields from the user's message (English, Telugu, or Hindi). "
        "Operations: 'add', 'update', 'delete', 'get', 'list', 'search', 'export'. "
        "For 'Add 10 kg rice', operation='add', name='Rice', quantity=10, unit='kg'. "
        "For 'Add Premium Basmati Rice at ₹120 per kg', operation='add', name='Premium Basmati Rice', selling_price=120, unit='kg'. "
        "For 'Na shop lo products chupinchu', operation='list'. "
        "For 'Find products below ₹100', operation='search', max_price=100.",
        user_text,
        ProductIntentExtraction,
    )
    if not parsed:
        parsed = _heuristic_parse_product(user_text)

    op = parsed.operation.lower()

    if op == "add":
        if not parsed.name:
            return reply_message(
                "Please provide the product name (and optional price/quantity/unit), e.g., 'Add 10 kg Rice at ₹60 per kg'.",
                user_id=user_id,
                business_id=business_id,
            )
        payload: dict[str, Any] = {
            "name": parsed.name,
            "description": parsed.description,
            "sku": parsed.sku,
            "category": parsed.category,
            "purchase_cost": parsed.purchase_cost if parsed.purchase_cost is not None else 0.0,
            "selling_price": parsed.selling_price if parsed.selling_price is not None else 0.0,
            "quantity": parsed.quantity if parsed.quantity is not None else 0.0,
            "unit": parsed.unit or "pcs",
            "brand": parsed.brand,
            "gst_rate": parsed.gst_rate,
            "hsn_code": parsed.hsn_code,
        }
        try:
            created = tool_add_product(business_id, payload, user_id=user_id)
        except Exception as exc:
            return reply_message(f"Could not add product: {exc}", user_id=user_id, business_id=business_id)

        msg = generate_natural_reply(
            "Confirm the newly added product clearly using Context Data.",
            user_text,
            language=lang,
            context_data=created,
        ) or (
            f"✅ Added *{created['name']}* — {created['quantity']} {created['unit']} "
            f"(Selling price: ₹{created['selling_price']:.2f}/{created['unit']})."
        )
        return reply_message(
            msg,
            user_id=user_id,
            business_id=business_id,
            selected_product_id=created["id"],
            tool_results=created,
        )

    if op == "update":
        target = None
        if parsed.name:
            target = tool_get_product(business_id, name=parsed.name)
        elif state.get("selected_product_id"):
            target = tool_get_product(business_id, product_id=state["selected_product_id"])
        if not target:
            return reply_message(
                f"I couldn't find product '{parsed.name or ''}' in your catalog. Use /products to view existing items.",
                user_id=user_id,
                business_id=business_id,
            )
        updates = {
            k: v
            for k, v in {
                "selling_price": parsed.selling_price,
                "purchase_cost": parsed.purchase_cost,
                "unit": parsed.unit,
                "category": parsed.category,
                "brand": parsed.brand,
                "description": parsed.description,
                "sku": parsed.sku,
                "gst_rate": parsed.gst_rate,
                "hsn_code": parsed.hsn_code,
            }.items()
            if v is not None
        }
        if not updates:
            return reply_message(
                f"What would you like to update for *{target['name']}*? (e.g., selling price, purchase cost, category, or GST)",
                user_id=user_id,
                business_id=business_id,
                selected_product_id=target["id"],
            )
        updated = tool_update_product(business_id, target["id"], updates, user_id=user_id)
        msg = generate_natural_reply(
            "Confirm the product update using Context Data.",
            user_text,
            language=lang,
            context_data=updated,
        ) or f"✅ Updated *{updated['name']}*: Selling price ₹{updated['selling_price']:.2f}/{updated['unit']}."
        return reply_message(msg, user_id=user_id, business_id=business_id, selected_product_id=updated["id"], tool_results=updated)

    if op == "delete":
        target = tool_get_product(business_id, name=parsed.name) if parsed.name else None
        if not target:
            return reply_message(
                f"I couldn't find '{parsed.name or 'that product'}' in your catalog.",
                user_id=user_id,
                business_id=business_id,
            )
        return reply_message(
            f"⚠️ Are you sure you want to delete *{target['name']}* (ID #{target['id']}, stock: {target['quantity']} {target['unit']})? Reply Yes to confirm or No to cancel.",
            user_id=user_id,
            business_id=business_id,
            pending_action={"type": "delete_product", "product_id": target["id"], "owner_node": "product"},
            approval_status="pending",
        )

    if op == "export":
        path = tool_export_products_csv(business_id, file_format=parsed.export_format)
        return reply_message(
            f"📁 Exported your product catalog to `{path}`.",
            user_id=user_id,
            business_id=business_id,
            tool_results={"export_path": path},
        )

    if op == "search" and (parsed.search_query or parsed.max_price is not None or parsed.min_price is not None):
        items = tool_search_products(
            business_id,
            query=parsed.search_query,
            max_price=parsed.max_price,
            min_price=parsed.min_price,
        )
    else:
        items = tool_list_products(business_id, category=parsed.category)

    if not items:
        return reply_message(
            "No matching products found in your catalog yet. Try adding one like: 'Add 10 kg Rice at ₹60 per kg'.",
            user_id=user_id,
            business_id=business_id,
            tool_results={"products": []},
        )

    msg = generate_natural_reply(
        "List the matching products clearly with name, quantity, unit, and selling price from Context Data.",
        user_text,
        language=lang,
        context_data={"products": items},
    )
    if not msg:
        lines = [
            f"• *{p['name']}* — {p['quantity']} {p['unit']} | Sell: ₹{p['selling_price']:.2f}"
            for p in items[:30]
        ]
        msg = "📦 *Your Products:*\n" + "\n".join(lines)
    return reply_message(msg, user_id=user_id, business_id=business_id, tool_results={"products": items})
