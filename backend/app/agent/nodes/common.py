"""Shared helpers for LangGraph specialist nodes."""

from __future__ import annotations

import re

from langchain_core.messages import AIMessage

from app.agent.state import AgentState
from app.database import db_session
from app.services.business_service import get_active_business, get_or_create_user_by_telegram


def latest_user_text(state: AgentState) -> str:
    """Return the latest human message text, stripping any internal [ROUTE:...] prefix."""
    for msg in reversed(state.get("messages") or []):
        if getattr(msg, "type", "") == "human":
            text = msg.content if isinstance(msg.content, str) else str(msg.content)
            return re.sub(r"^\[ROUTE:[a-z_]+\]\s*", "", text).strip()
    return ""


def ensure_business_context(state: AgentState) -> tuple[int | None, int | None, str]:
    """Ensure user_id and business_id are resolved if available."""
    user_id = state.get("user_id")
    business_id = state.get("business_id")
    lang = state.get("selected_language") or "en"

    if user_id and not business_id:
        with db_session() as db:
            biz = get_active_business(db, user_id)
            if biz:
                business_id = biz.id
                lang = biz.preferred_language or lang
    elif not user_id and not business_id:
        with db_session() as db:
            user = get_or_create_user_by_telegram(db, "default_local_user", full_name="Seller")
            user_id = user.id
            biz = get_active_business(db, user.id)
            if biz:
                business_id = biz.id
                lang = biz.preferred_language or lang
    return user_id, business_id, lang


def reply_message(text: str, **state_updates) -> dict:
    """Standard node return payload."""
    return {"messages": [AIMessage(content=text)], **state_updates}


def no_business_prompt(lang: str) -> str:
    if lang == "te":
        return "ముందుగా మీ వ్యాపారాన్ని నమోదు చేసుకుందాం! మీ వ్యాపారం పేరు ఏమిటి?"
    if lang == "hi":
        return "चलिए पहले आपका व्यवसाय रजिस्टर करते हैं! आपके व्यवसाय का नाम क्या है?"
    return "Let's register your business first so I can store your data! What is your business name?"
