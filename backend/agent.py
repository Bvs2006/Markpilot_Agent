"""Compatibility wrapper exposing the MarketPilot supervisor graph."""

from __future__ import annotations

from app.agent.graph import get_marketpilot_graph, invoke_agent

marketpilot_graph = get_marketpilot_graph()


def get_agent_response(user_message: str, history=None, thread_id: str = "legacy-default") -> str:
    """Invoke the persistent supervisor-based MarketPilot LangGraph agent."""
    result = invoke_agent(user_message, thread_id=thread_id)
    return result["reply"]
