"""Compiled LangGraph supervisor workflow with persistent SQLite checkpointing."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.graph import END, START, StateGraph

from app.agent.memory.checkpointer import SQLiteCheckpointSaver
from app.agent.nodes.business import business_node
from app.agent.nodes.general import general_node
from app.agent.nodes.google_workspace import google_workspace_node
from app.agent.nodes.inventory import inventory_node
from app.agent.nodes.listing import listing_node
from app.agent.nodes.marketing import marketing_node
from app.agent.nodes.marketplace import marketplace_node
from app.agent.nodes.onboarding import onboarding_node
from app.agent.nodes.pricing import pricing_node
from app.agent.nodes.product import product_node
from app.agent.state import AgentState
from app.agent.supervisor import route_to_specialist, supervisor_node
from app.database import db_session, init_db
from app.models.system import Conversation
from app.services.business_service import get_active_business, get_or_create_user_by_telegram


def build_marketpilot_graph(checkpointer: SQLiteCheckpointSaver | None = None):
    """Build and compile the supervisor-based MarketPilot LangGraph."""
    builder = StateGraph(AgentState)

    builder.add_node("supervisor", supervisor_node)
    builder.add_node("onboarding", onboarding_node)
    builder.add_node("business", business_node)
    builder.add_node("product", product_node)
    builder.add_node("inventory", inventory_node)
    builder.add_node("pricing", pricing_node)
    builder.add_node("listing", listing_node)
    builder.add_node("marketing", marketing_node)
    builder.add_node("google_workspace", google_workspace_node)
    builder.add_node("marketplace", marketplace_node)
    builder.add_node("general", general_node)

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route_to_specialist,
        {
            "onboarding": "onboarding",
            "business": "business",
            "product": "product",
            "inventory": "inventory",
            "pricing": "pricing",
            "listing": "listing",
            "marketing": "marketing",
            "google_workspace": "google_workspace",
            "marketplace": "marketplace",
            "general": "general",
        },
    )

    for node_name in [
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
    ]:
        builder.add_edge(node_name, END)

    saver = checkpointer or SQLiteCheckpointSaver()
    return builder.compile(checkpointer=saver)


_checkpointer: SQLiteCheckpointSaver | None = None
_graph = None


def get_marketpilot_graph():
    """Return singleton compiled MarketPilot graph with persistent SQLite checkpointer."""
    global _checkpointer, _graph
    if _graph is None:
        init_db()
        _checkpointer = SQLiteCheckpointSaver()
        _graph = build_marketpilot_graph(_checkpointer)
    return _graph


def invoke_agent(
    user_message: str,
    *,
    thread_id: str = "default-thread",
    telegram_id: str | None = None,
    username: str | None = None,
    full_name: str | None = None,
    user_id: int | None = None,
    business_id: int | None = None,
    route_hint: str | None = None,
) -> dict[str, Any]:
    """Execute one turn through the persistent supervisor graph and record Conversation metadata."""
    init_db()
    with db_session() as db:
        if telegram_id and not user_id:
            user = get_or_create_user_by_telegram(db, telegram_id, username=username, full_name=full_name)
            user_id = user.id
        if user_id and not business_id:
            biz = get_active_business(db, user_id)
            if biz:
                business_id = biz.id

    text_input = f"[ROUTE:{route_hint}] {user_message}" if route_hint else user_message
    graph = get_marketpilot_graph()
    config = {"configurable": {"thread_id": thread_id}}

    payload: dict[str, Any] = {"messages": [HumanMessage(content=text_input)]}
    if user_id is not None:
        payload["user_id"] = user_id
    if business_id is not None:
        payload["business_id"] = business_id

    result = graph.invoke(payload, config=config)

    # Persist Conversation tracking record in primary DB
    with db_session() as db:
        from sqlalchemy import select

        uid = result.get("user_id") or user_id
        if uid:
            conv = db.scalar(select(Conversation).where(Conversation.thread_id == thread_id))
            if not conv:
                conv = Conversation(user_id=uid, thread_id=thread_id)
                db.add(conv)
            conv.business_id = result.get("business_id") or business_id
            conv.last_intent = result.get("current_intent")
            conv.selected_language = result.get("selected_language") or "en"

    last_msg = result["messages"][-1]
    reply_text = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content)
    return {
        "reply": reply_text,
        "intent": result.get("current_intent"),
        "business_id": result.get("business_id"),
        "user_id": result.get("user_id"),
        "selected_language": result.get("selected_language"),
        "pending_action": result.get("pending_action"),
        "tool_results": result.get("tool_results"),
    }


def reset_thread(thread_id: str) -> None:
    """Clear checkpoint state for a conversation thread."""
    get_marketpilot_graph()
    if _checkpointer:
        _checkpointer.delete_thread(thread_id)
