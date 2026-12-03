"""Product Listing specialist node (grounded draft generation with approval gate)."""

from __future__ import annotations

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.listing_tools import (
    tool_approve_listing_draft,
    tool_create_listing_draft,
    tool_list_listings,
)
from app.agent.tools.product_tools import tool_get_product, tool_list_products


class ListingExtraction(BaseModel):
    operation: str = "create"  # create | list | approve
    product_name: str | None = None
    marketplace: str = "amazon"


def listing_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)
    pending = state.get("pending_action")
    approval = state.get("approval_status")
    if pending and pending.get("type") == "approve_listing":
        if approval == "approved":
            res = tool_approve_listing_draft(business_id, int(pending["listing_id"]), user_id=user_id)
            return reply_message(
                f"✅ Listing draft #{res['id']} for *{res['marketplace'].title()}* is now marked *approved* (ready to publish once marketplace store is connected).",
                pending_action=None,
                approval_status=None,
                tool_results=res,
            )
        if approval == "rejected":
            return reply_message(
                "Okay, kept the listing as a draft without approving.",
                pending_action=None,
                approval_status=None,
            )

    parsed = extract_structured(
        "Extract product listing request: operation ('create', 'list', or 'approve'), "
        "product_name, and marketplace ('amazon', 'flipkart', 'shopify', 'woocommerce').",
        user_text,
        ListingExtraction,
    )
    if not parsed:
        low = user_text.lower()
        mkt = next((m for m in ["flipkart", "shopify", "woocommerce", "amazon"] if m in low), "amazon")
        is_list_req = any(k in low for k in ["show my listing", "show listing", "list listing", "saved listing"])
        parsed = ListingExtraction(operation="list" if is_list_req else "create", marketplace=mkt)

    if parsed.operation == "list":
        drafts = tool_list_listings(business_id)
        if not drafts:
            return reply_message("No listing drafts created yet. Say e.g. 'Create an Amazon listing for Rice'.", user_id=user_id, business_id=business_id)
        lines = [f"• #{d['id']} [{d['marketplace'].upper()}] {d['seo_title']} ({d['status']})" for d in drafts[:10]]
        return reply_message("📝 *Saved Listing Drafts:*\n" + "\n".join(lines), user_id=user_id, business_id=business_id, tool_results={"listings": drafts})

    product = None
    if parsed.product_name:
        product = tool_get_product(business_id, name=parsed.product_name)
    elif state.get("selected_product_id"):
        product = tool_get_product(business_id, product_id=state["selected_product_id"])
    else:
        products = tool_list_products(business_id)
        if len(products) == 1:
            product = products[0]

    if not product:
        return reply_message(
            "Which product should I draft the listing for? Please share the product name from your catalog.",
            user_id=user_id,
            business_id=business_id,
        )

    # Optionally enrich SEO copy strictly from stored product facts via Groq
    draft = tool_create_listing_draft(
        business_id,
        product["id"],
        parsed.marketplace,
        user_id=user_id,
    )
    msg = generate_natural_reply(
        "Present the saved marketplace listing draft from Context Data and ask the user for approval before publishing. Do not invent certifications or specs.",
        user_text,
        language=lang,
        context_data=draft,
    )
    if not msg:
        bullets = "\n".join(f"  - {b}" for b in draft["bullet_points"])
        msg = (
            f"📝 *Saved {draft['marketplace'].title()} Listing Draft (#{draft['id']})*\n"
            f"*Title:* {draft['seo_title']}\n"
            f"*Category:* {draft['category_suggestion']}\n"
            f"*Description:* {draft['description']}\n"
            f"*Bullets:*\n{bullets}\n"
            f"*Keywords:* {', '.join(draft['search_keywords'])}\n\n"
            "Reply *Yes* to approve this listing draft, or tell me what to adjust."
        )
    return reply_message(
        msg,
        user_id=user_id,
        business_id=business_id,
        selected_product_id=product["id"],
        pending_action={"type": "approve_listing", "listing_id": draft["id"], "owner_node": "listing"},
        approval_status="pending",
        tool_results=draft,
    )
