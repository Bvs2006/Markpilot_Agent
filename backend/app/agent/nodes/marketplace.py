"""Marketplace Connection Assistant specialist node."""

from __future__ import annotations

from pydantic import BaseModel

from app.agent.llm import extract_structured
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.marketplace_tools import (
    tool_connect_shopify,
    tool_connect_woocommerce,
    tool_get_marketplace_guide,
    tool_list_marketplace_connections,
)


class MarketplaceExtraction(BaseModel):
    action: str = "guide"  # guide | status | connect_shopify | connect_woocommerce
    platform: str = "shopify"
    store_url: str | None = None
    access_token: str | None = None
    consumer_key: str | None = None
    consumer_secret: str | None = None


def marketplace_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)
    parsed = extract_structured(
        "Extract marketplace connection intent: action ('guide', 'status', 'connect_shopify', 'connect_woocommerce'), "
        "platform ('shopify', 'woocommerce', 'amazon', 'flipkart', 'ondc', 'zomato', 'swiggy'), and credentials if explicitly given.",
        user_text,
        MarketplaceExtraction,
    )
    if not parsed:
        low = user_text.lower()
        plat = next(
            (p for p in ["shopify", "woocommerce", "amazon", "flipkart", "ondc", "zomato", "swiggy"] if p in low),
            "shopify",
        )
        act = "status" if any(k in low for k in ["status", "connected", "connections"]) else "guide"
        parsed = MarketplaceExtraction(action=act, platform=plat)

    if parsed.action == "status":
        conns = tool_list_marketplace_connections(business_id)
        if not conns:
            return reply_message(
                "🛍️ No marketplaces are currently connected or verified.\n"
                "We support real API verification for *Shopify* and *WooCommerce*, plus official onboarding guides for Amazon, Flipkart, ONDC, Zomato, and Swiggy.",
                tool_results={"connections": []},
            )
        lines = [
            f"• *{c['marketplace'].title()}*: {c['connection_status']} ({c['store_url'] or '-'})"
            for c in conns
        ]
        return reply_message("🛍️ *Marketplace Connections:*\n" + "\n".join(lines), tool_results={"connections": conns})

    if parsed.action == "connect_shopify" and parsed.store_url and parsed.access_token:
        res = tool_connect_shopify(business_id, parsed.store_url, parsed.access_token, user_id=user_id)
        if res["connected"]:
            return reply_message(f"✅ Verified & connected Shopify store: *{res['shop_name']}* ({res['store_url']}).", tool_results=res)
        return reply_message(f"❌ Could not verify Shopify connection: {res['error']}", tool_results=res)

    if parsed.action == "connect_woocommerce" and parsed.store_url and parsed.consumer_key and parsed.consumer_secret:
        res = tool_connect_woocommerce(
            business_id, parsed.store_url, parsed.consumer_key, parsed.consumer_secret, user_id=user_id
        )
        if res["connected"]:
            return reply_message(f"✅ Verified & connected WooCommerce store: {res['store_url']}.", tool_results=res)
        return reply_message(f"❌ Could not verify WooCommerce connection: {res['error']}", tool_results=res)

    guide = tool_get_marketplace_guide(parsed.platform)
    if "steps" not in guide:
        return reply_message(guide["message"], tool_results=guide)
    steps_text = "\n".join(guide["steps"])
    return reply_message(
        f"🛍️ *{guide['name']} Setup Guide:*\n{steps_text}",
        tool_results=guide,
    )
