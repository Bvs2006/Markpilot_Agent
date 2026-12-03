"""Groq LLM initialization and structured output helpers."""

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from typing import Any, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@lru_cache(maxsize=1)
def get_llm() -> ChatGroq:
    """Return configured ChatGroq client."""
    settings = get_settings()
    if not settings.groq_api_key:
        raise ValueError("GROQ_API_KEY is missing from .env")
    return ChatGroq(
        model=settings.groq_model,
        api_key=settings.groq_api_key,
        temperature=0.2,
    )


def _extract_json_block(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", text, re.DOTALL)
        if brace:
            text = brace.group(1)
    return json.loads(text)


def extract_structured(system_prompt: str, user_text: str, schema: type[T]) -> T | None:
    """Ask Groq to extract structured JSON matching a Pydantic model; returns None on failure."""
    if os.getenv("MARKETPILOT_DISABLE_LLM") == "1":
        return None
    try:
        llm = get_llm()
        fields_desc = json.dumps(schema.model_json_schema(), indent=2)
        prompt = (
            f"{system_prompt}\n\n"
            f"Return ONLY valid JSON matching this JSON Schema (no extra text):\n{fields_desc}"
        )
        resp = llm.invoke([SystemMessage(content=prompt), HumanMessage(content=user_text)])
        content = resp.content if isinstance(resp.content, str) else str(resp.content)
        parsed = _extract_json_block(content)
        return schema(**parsed)
    except Exception as exc:
        logger.warning("Structured LLM extraction failed (%s); falling back to deterministic parser.", exc)
        return None


def generate_natural_reply(
    instruction: str,
    user_text: str,
    *,
    language: str = "en",
    context_data: dict[str, Any] | None = None,
) -> str:
    """Generate a grounded natural-language response via Groq in the selected language."""
    if os.getenv("MARKETPILOT_DISABLE_LLM") == "1":
        return ""
    lang_map = {"en": "English", "te": "Telugu", "hi": "Hindi"}
    target_lang = lang_map.get(language, "English")
    context_json = json.dumps(context_data or {}, ensure_ascii=False, default=str)
    system = (
        "You are MarketPilot AI, an honest, practical business assistant for Indian SMBs. "
        f"Respond in {target_lang}. "
        "FORMATTING RULES (for Telegram): "
        "1. Start with a short emoji + **Title** line. "
        "2. Organize details cleanly using bullet points (• **Label:** Value) or numbered steps — NEVER use Markdown tables or ### headings. "
        "3. Group related items under clear **Section** subheadings with a blank line between sections. "
        "4. End with a brief **Next Step** or confirmation question when appropriate. "
        "CRITICAL GROUNDING RULES: "
        "1. Rely ONLY on the provided Context Data. Never invent sales, revenue, certifications, or actions not in Context Data. "
        "2. Keep responses concise, accurate, and easy to scan on mobile. "
        "3. Never expose API keys, tokens, or secrets."
    )
    prompt = f"Instruction: {instruction}\nUser Message: {user_text}\nContext Data: {context_json}"
    try:
        llm = get_llm()
        resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=prompt)])
        return resp.content if isinstance(resp.content, str) else str(resp.content)
    except Exception as exc:
        logger.warning("Groq reply generation failed (%s); using deterministic fallback.", exc)
        return ""
