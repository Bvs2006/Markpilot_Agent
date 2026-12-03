"""Typed LangGraph agent state definition for MarketPilot AI."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """Persistent typed state tracked across turns via SQLite checkpointing."""

    messages: Annotated[list[AnyMessage], add_messages]
    user_id: int | None
    business_id: int | None
    selected_language: str
    current_intent: str
    selected_product_id: int | None
    pending_action: dict[str, Any] | None
    approval_status: str | None
    connected_google_services: list[str]
    tool_results: dict[str, Any]
    error_message: str | None
