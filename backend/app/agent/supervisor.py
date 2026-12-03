"""LangGraph supervisor intent detection and specialist routing."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from app.agent.llm import extract_structured
from app.agent.state import AgentState
from app.database import db_session
from app.services.business_service import get_active_business

SpecialistIntent = Literal[
    "onboarding",
    "business",
    "product",
    "inventory",
    "pricing",
    "listing",
    "marketing",
    "google_workspace",
    "marketplace",
    "general",
]

VALID_INTENTS: set[str] = {
    "onboarding",
    "business",
    "product",
    "inventory",
    "pricing",
    "listing",
    "marketing",
    "google_workspace",
    "marketplace",
    "general",
}


class IntentClassification(BaseModel):
    intent: SpecialistIntent
    language: Literal["en", "te", "hi"] = "en"


YES_WORDS = {"yes", "y", "confirm", "approve", "ok", "okay", "proceed", "ha", "haan", "avunu", "అవును", "हाँ", "हां"}
NO_WORDS = {"no", "n", "cancel", "stop", "reject", "dont", "don't", "vaddu", "వద్దు", "नहीं", "ना"}


def detect_confirmation(text: str) -> str | None:
    clean = re.sub(r"[^\w\s\u0C00-\u0C7F\u0900-\u097F]", "", text.strip().lower())
    tokens = set(clean.split())
    if clean in YES_WORDS or (tokens & YES_WORDS and not (tokens & NO_WORDS)):
        return "approved"
    if clean in NO_WORDS or (tokens & NO_WORDS):
        return "rejected"
    return None


def _heuristic_intent(text: str) -> SpecialistIntent | None:
    low = text.lower()
    # Explicit slash command hints or strong domain signals
    if any(k in low for k in ["google sheet", "spreadsheet", "sheets", "google drive", "drive lo", "gmail", "email", "mail draft", "calendar", "remind me", "reminder", "google workspace", "connect google", "disconnect google"]):
        return "google_workspace"
    if any(k in low for k in ["profit", "margin", "break-even", "breakeven", "calculate price", "selling price", "packaging cost", "shipping cost", "pricing"]):
        return "pricing"
    if any(k in low for k in ["low stock", "low-stock", "out of stock", "running low", "stock history", "restock", "check stock", "add stock", "reduce stock", "stock entha", "inventory"]):
        return "inventory"
    if any(k in low for k in ["listing", "amazon listing", "flipkart listing", "seo title", "bullet points"]):
        return "listing"
    if any(k in low for k in ["instagram", "facebook", "whatsapp", "youtube", "linkedin", "marketing", "campaign", "poster", "hashtags", "promotional", "promotion", "festival offer"]):
        return "marketing"
    if any(k in low for k in ["shopify", "woocommerce", "amazon seller", "flipkart seller", "ondc", "zomato", "swiggy", "marketplace"]):
        return "marketplace"
    if any(k in low for k in ["add ", "product", "products", "catalog", "catalogue", "price of", "update price", "delete ", "remove ", "export", "csv", "excel", "below ₹", "below rs", "chupinchu"]):
        # Distinguish "add 10 kg rice" / product commands from business info
        if "business" in low and not any(w in low for w in ["product", "catalog", "export"]):
            return "business"
        return "product"
    if any(k in low for k in ["business info", "business summary", "business report", "daily report", "today's tasks", "tasks today", "complete today", "update my business", "my business", "onboarding", "register business"]):
        return "business"
    return None


def _detect_language_hint(text: str, current_lang: str) -> str:
    low = text.lower()
    if any("\u0c00" <= ch <= "\u0c7f" for ch in text) or "in telugu" in low or "telugu lo" in low:
        return "te"
    if any("\u0900" <= ch <= "\u097f" for ch in text) or "in hindi" in low or "hindi mein" in low:
        return "hi"
    if any(w in low for w in ["chupinchu", "entha", "undi", "chey", "pettu", "na shop", "naa"]):
        return "te"
    if "in english" in low:
        return "en"
    return current_lang or "en"


def supervisor_node(state: AgentState) -> dict:
    """Determine intent, handle pending approvals, and route to the appropriate specialist."""
    messages = state.get("messages") or []
    last_text = ""
    for msg in reversed(messages):
        if getattr(msg, "type", "") == "human":
            last_text = msg.content if isinstance(msg.content, str) else str(msg.content)
            break

    user_id = state.get("user_id")
    business_id = state.get("business_id")
    current_lang = state.get("selected_language") or "en"

    # Refresh business context from DB when available
    business_incomplete = False
    if user_id and not business_id:
        with db_session() as db:
            biz = get_active_business(db, user_id)
            if biz:
                business_id = biz.id
                current_lang = biz.preferred_language or current_lang
                business_incomplete = not biz.onboarding_completed
    elif business_id:
        with db_session() as db:
            from app.models.user import Business

            biz = db.get(Business, business_id)
            if biz:
                business_incomplete = not biz.onboarding_completed
                current_lang = biz.preferred_language or current_lang

    selected_language = _detect_language_hint(last_text, current_lang)

    # 1. Check pending confirmation/approval first
    pending_action = state.get("pending_action")
    if pending_action:
        decision = detect_confirmation(last_text)
        if decision:
            target_node = pending_action.get("owner_node", state.get("current_intent") or "general")
            if target_node not in VALID_INTENTS:
                target_node = "general"
            return {
                "business_id": business_id,
                "selected_language": selected_language,
                "approval_status": decision,
                "current_intent": target_node,
            }

    # 2. Check explicit route override passed via command shortcuts (e.g. [ROUTE:pricing])
    route_match = re.match(r"^\[ROUTE:([a-z_]+)\]\s*(.*)$", last_text, re.DOTALL)
    if route_match:
        forced = route_match.group(1)
        if forced in VALID_INTENTS:
            return {
                "business_id": business_id,
                "selected_language": selected_language,
                "current_intent": forced,
                "approval_status": None,
            }

    # 3. Continue onboarding if business is incomplete and message isn't an explicit other domain request
    heuristic = _heuristic_intent(last_text)
    if business_incomplete and heuristic is None:
        return {
            "business_id": business_id,
            "selected_language": selected_language,
            "current_intent": "onboarding",
            "approval_status": None,
        }
    if any(k in last_text.lower() for k in ["onboard", "register my business", "setup business", "start onboarding"]):
        return {
            "business_id": business_id,
            "selected_language": selected_language,
            "current_intent": "onboarding",
            "approval_status": None,
        }

    if heuristic:
        return {
            "business_id": business_id,
            "selected_language": selected_language,
            "current_intent": heuristic,
            "approval_status": None,
        }

    # 4. LLM-based intent classification via Groq
    classified = extract_structured(
        "Classify the user's message into one MarketPilot AI specialist intent: "
        "onboarding (business setup/registration), business (business summary, profile update, daily report, today tasks), "
        "product (add/update/delete/list/search/export products), inventory (stock checks, restock, reduce stock, low stock, stock history), "
        "pricing (calculate cost, margin, profit, break-even, selling price), listing (Amazon/Flipkart/Shopify/WooCommerce listing drafts), "
        "marketing (social media posts, WhatsApp promos, hashtags, festival campaigns), "
        "google_workspace (Google Sheets, Google Drive, Gmail drafts/search, Google Calendar reminders, Google OAuth), "
        "marketplace (connecting/registering on Shopify, WooCommerce, Amazon, Flipkart, ONDC, Zomato, Swiggy), "
        "general (greetings, general advice, unclear queries).",
        last_text,
        IntentClassification,
    )
    intent: str = classified.intent if classified else "general"
    return {
        "business_id": business_id,
        "selected_language": selected_language,
        "current_intent": intent,
        "approval_status": None,
    }


def route_to_specialist(state: AgentState) -> str:
    """Conditional edge function returning the target specialist node name."""
    intent = state.get("current_intent") or "general"
    return intent if intent in VALID_INTENTS else "general"
