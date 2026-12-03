"""Business Onboarding specialist node (step-by-step in English, Telugu, or Hindi)."""

from __future__ import annotations

from app.agent.nodes.common import latest_user_text, reply_message
from app.agent.state import AgentState
from app.database import db_session
from app.models.user import Business
from app.services.business_service import (
    ONBOARDING_STEPS,
    OPTIONAL_ONBOARDING_STEPS,
    normalize_language,
    start_or_get_draft_business,
    update_business_profile,
)

STEP_PROMPTS = {
    "name": {
        "en": "Welcome to MarketPilot AI! Let's set up your business.\n\n1/9: What is your *business name*?",
        "te": "MarketPilot AI కు స్వాగతం! మీ వ్యాపారాన్ని సెట్ చేద్దాం.\n\n1/9: మీ వ్యాపారం పేరు ఏమిటి?",
        "hi": "MarketPilot AI में आपका स्वागत है! आइए आपका व्यवसाय सेट करें।\n\n1/9: आपके व्यवसाय का नाम क्या है?",
    },
    "owner_name": {
        "en": "2/9: Great! What is the *owner's name*?",
        "te": "2/9: బాగుంది! వ్యాపార యజమాని పేరు ఏమిటి?",
        "hi": "2/9: बढ़िया! व्यवसाय के मालिक का नाम क्या है?",
    },
    "business_type": {
        "en": "3/9: What *type of business* is it? (e.g., grocery store, bakery, restaurant, manufacturer, online seller)",
        "te": "3/9: ఇది ఏ రకమైన వ్యాపారం? (ఉదా: కిరాణా షాప్, బేకరీ, రెస్టారెంట్, ఆన్‌లైన్ అమ్మకాలు)",
        "hi": "3/9: यह किस प्रकार का व्यवसाय है? (जैसे: किराना स्टोर, बेकरी, रेस्टोरेंट, ऑनलाइन विक्रेता)",
    },
    "city": {
        "en": "4/9: Which *city* is your business located in?",
        "te": "4/9: మీ వ్యాపారం ఏ నగరంలో ఉంది?",
        "hi": "4/9: आपका व्यवसाय किस शहर में स्थित है?",
    },
    "state": {
        "en": "5/9: Which *state* is that in? (e.g., Telangana, Andhra Pradesh, Maharashtra)",
        "te": "5/9: అది ఏ రాష్ట్రంలో ఉంది?",
        "hi": "5/9: यह किस राज्य में है?",
    },
    "preferred_language": {
        "en": "6/9: Which *preferred language* would you like? (English, Telugu, or Hindi — or say 'skip' for English)",
        "te": "6/9: మీకు ఏ భాష కావాలి? (English, Telugu, లేదా Hindi — లేదా 'skip' అనండి)",
        "hi": "6/9: आप कौन-सी भाषा पसंद करेंगे? (English, Telugu, या Hindi — या 'skip' कहें)",
    },
    "currency": {
        "en": "7/9: Which *currency* do you use? (Default is INR — say 'skip' to keep INR)",
        "te": "7/9: మీరు ఏ కరెన్సీ ఉపయోగిస్తారు? (డిఫాల్ట్ INR — కొనసాగించడానికి 'skip' అనండి)",
        "hi": "7/9: आप कौन-सी मुद्रा उपयोग करते हैं? (डिफ़ॉल्ट INR — रखने के लिए 'skip' कहें)",
    },
    "description": {
        "en": "8/9: Please share a short *business description* (optional — say 'skip' to skip).",
        "te": "8/9: మీ వ్యాపారం గురించి చిన్న వివరణ ఇవ్వండి (ఐచ్ఛికం — వదిలేయడానికి 'skip' అనండి).",
        "hi": "8/9: अपने व्यवसाय का संक्षिप्त विवरण दें (वैकल्पिक — छोड़ने के लिए 'skip' कहें)।",
    },
    "gst_registered": {
        "en": "9/9: Is your business *GST registered*? Reply Yes/No (or provide your GSTIN, or say 'skip').",
        "te": "9/9: మీ వ్యాపారానికి GST నమోదు ఉందా? Yes/No లేదా GSTIN చెప్పండి (లేదా 'skip').",
        "hi": "9/9: क्या आपका व्यवसाय GST पंजीकृत है? हाँ/नहीं या GSTIN बताएं (या 'skip')।",
    },
}


def _is_skip(text: str) -> bool:
    return text.strip().lower() in {"skip", "next", "leave", "none", "pass", "వద్దు", "छोड़ें"}


def _completion_message(business: Business, lang: str) -> str:
    if lang == "te":
        return (
            f"✅ మీ వ్యాపారం '{business.name}' ({business.city}, {business.state}) విజయవంతంగా నమోదైంది!\n\n"
            "తరువాత మీరు ఐచ్ఛికంగా Google Workspace (Sheets, Drive, Gmail, Calendar) కనెక్ట్ చేయాలనుకుంటున్నారా? "
            "(/google ఉపయోగించండి లేదా 'skip' చేసి ఉత్పత్తులను జోడించడం ప్రారంభించండి — Google లేకుండా కూడా MarketPilot పూర్తిగా పనిచేస్తుంది.)"
        )
    if lang == "hi":
        return (
            f"✅ आपका व्यवसाय '{business.name}' ({business.city}, {business.state}) सफलतापूर्वक पंजीकृत हो गया है!\n\n"
            "क्या आप वैकल्पिक रूप से Google Workspace (Sheets, Drive, Gmail, Calendar) कनेक्ट करना चाहेंगे? "
            "(/google का उपयोग करें या सीधे अपने उत्पाद जोड़ना शुरू करें — MarketPilot बिना Google के भी काम करता है।)"
        )
    return (
        f"✅ Business onboarding complete! '{business.name}' ({business.city}, {business.state}) is saved.\n\n"
        "Would you like to optionally connect *Google Workspace* (Sheets, Drive, Gmail, Calendar)?\n"
        "Use /google anytime to connect, or skip this and start adding products right away — MarketPilot works fully without Google."
    )


def onboarding_node(state: AgentState) -> dict:
    """Guide the user one question at a time through business onboarding."""
    user_text = latest_user_text(state)
    user_id = state.get("user_id")
    lang = state.get("selected_language") or "en"

    with db_session() as db:
        if not user_id:
            from app.services.business_service import get_or_create_user_by_telegram

            user = get_or_create_user_by_telegram(db, "default_local_user", full_name="Seller")
            user_id = user.id

        business = start_or_get_draft_business(db, user_id)
        lang = business.preferred_language or lang
        current_step = business.onboarding_step or "name"

        if business.onboarding_completed and current_step not in ONBOARDING_STEPS:
            return reply_message(
                _completion_message(business, lang),
                user_id=user_id,
                business_id=business.id,
                selected_language=lang,
            )

        # If the user just started onboarding with a greeting/trigger phrase, prompt the current step
        trigger_phrases = {"/start", "onboard", "register", "register my business", "setup business", "start onboarding", "start"}
        if user_text.lower() in trigger_phrases or (current_step == "name" and not business.name and not user_text):
            prompt = STEP_PROMPTS[current_step].get(lang, STEP_PROMPTS[current_step]["en"])
            return reply_message(prompt, user_id=user_id, business_id=business.id, selected_language=lang)

        # Save user's answer for current_step
        skip = _is_skip(user_text)
        if skip and current_step not in OPTIONAL_ONBOARDING_STEPS:
            return reply_message(
                f"This field is needed for your business profile. {STEP_PROMPTS[current_step].get(lang, STEP_PROMPTS[current_step]['en'])}",
                user_id=user_id,
                business_id=business.id,
                selected_language=lang,
            )

        updates: dict = {}
        if current_step == "preferred_language":
            updates["preferred_language"] = "en" if skip else normalize_language(user_text)
            lang = updates["preferred_language"]
        elif current_step == "currency":
            updates["currency"] = "INR" if skip else user_text.strip().upper()[:16]
        elif current_step == "description":
            updates["description"] = None if skip else user_text.strip()
        elif current_step == "gst_registered":
            if skip:
                updates["gst_registered"] = False
            else:
                low = user_text.lower()
                if low in {"no", "n", "not registered", "false", "నहीं", "नहीं", "లేదూ", "లేదు"}:
                    updates["gst_registered"] = False
                elif low in {"yes", "y", "true", "అవును", "हाँ", "हां"}:
                    updates["gst_registered"] = True
                else:
                    # User may have entered a GSTIN directly
                    updates["gst_registered"] = True
                    if len(user_text.strip()) >= 10:
                        updates["gstin"] = user_text.strip().upper()
        else:
            updates[current_step] = user_text.strip()

        idx = ONBOARDING_STEPS.index(current_step)
        if idx + 1 < len(ONBOARDING_STEPS):
            next_step = ONBOARDING_STEPS[idx + 1]
            updates["onboarding_step"] = next_step
            updated_biz = update_business_profile(db, business.id, updates, user_id=user_id)
            prompt = STEP_PROMPTS[next_step].get(lang, STEP_PROMPTS[next_step]["en"])
            return reply_message(
                prompt,
                user_id=user_id,
                business_id=updated_biz.id,
                selected_language=lang,
                tool_results={"onboarding_step": next_step},
            )

        updates["onboarding_step"] = None
        updates["onboarding_completed"] = True
        updated_biz = update_business_profile(db, business.id, updates, user_id=user_id)
        return reply_message(
            _completion_message(updated_biz, lang),
            user_id=user_id,
            business_id=updated_biz.id,
            selected_language=lang,
            tool_results={"onboarding_completed": True, "business_id": updated_biz.id},
        )
