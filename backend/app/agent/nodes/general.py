"""General Business Assistant fallback node."""

from __future__ import annotations

from app.agent.llm import generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, reply_message
from app.agent.state import AgentState


def general_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    user_text = latest_user_text(state)

    msg = generate_natural_reply(
        "Answer the user's general business question helpfully and concisely. "
        "Remember you are MarketPilot AI for Indian SMBs. Never claim a tool action ran if none did, and never invent business metrics.",
        user_text,
        language=lang,
        context_data={"business_id": business_id},
    )
    if not msg:
        msg = (
            "Hello! I am MarketPilot AI. I can help you manage your products, inventory, pricing, "
            "marketplace listings, marketing drafts, and optional Google Workspace integrations. "
            "Use /help to see all commands or tell me what you'd like to do!"
        )
    return reply_message(msg, user_id=user_id, business_id=business_id)
