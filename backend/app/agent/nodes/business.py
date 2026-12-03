"""Business Management specialist node (info, updates, summaries, reports, daily tasks)."""

from __future__ import annotations

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.business_tools import (
    tool_daily_business_report,
    tool_get_business_info,
    tool_today_tasks,
    tool_update_business_info,
)


class BusinessUpdateExtraction(BaseModel):
    action: str = "summary"  # info | update | summary | daily_report | today_tasks
    name: str | None = None
    owner_name: str | None = None
    business_type: str | None = None
    city: str | None = None
    state: str | None = None
    preferred_language: str | None = None
    currency: str | None = None
    description: str | None = None
    gst_registered: bool | None = None
    gstin: str | None = None


def _heuristic_business_action(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ["task", "complete today", "todo", "to-do"]):
        return "today_tasks"
    if any(k in low for k in ["daily report", "business report", "report"]):
        return "daily_report"
    if any(k in low for k in ["update", "change", "edit"]):
        return "update"
    if any(k in low for k in ["info", "details", "profile"]):
        return "info"
    return "summary"


def business_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)
    parsed = extract_structured(
        "Determine the user's business management request: "
        "action='info' (show business profile), 'update' (update business fields), "
        "'summary' (show business summary), 'daily_report' (create daily business report), "
        "or 'today_tasks' (what tasks to complete today). Extract any updated field values.",
        user_text,
        BusinessUpdateExtraction,
    )
    action = parsed.action if parsed else _heuristic_business_action(user_text)

    if action == "update" and parsed:
        updates = parsed.model_dump(exclude={"action"}, exclude_none=True)
        if not updates:
            return reply_message(
                "Please specify which business details you would like to update (e.g., city, name, description, GSTIN, or language).",
                user_id=user_id,
                business_id=business_id,
            )
        updated = tool_update_business_info(business_id, updates, user_id=user_id)
        lang = updated.get("preferred_language", lang)
        msg = generate_natural_reply(
            "Confirm the updated business details concisely.",
            user_text,
            language=lang,
            context_data=updated,
        ) or f"Updated business profile: {updated['name']} ({updated['city']}, {updated['state']})."
        return reply_message(msg, user_id=user_id, business_id=business_id, selected_language=lang, tool_results=updated)

    if action == "today_tasks":
        tasks = tool_today_tasks(business_id)
        data = {"tasks": tasks}
        msg = generate_natural_reply(
            "List today's prioritized tasks from the database clearly.",
            user_text,
            language=lang,
            context_data=data,
        )
        if not msg:
            lines = [f"• [{t['priority'].upper()}] {t['task']}" for t in tasks]
            msg = "📋 *Today's Tasks:*\n" + "\n".join(lines)
        return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=data)

    if action == "daily_report":
        report = tool_daily_business_report(business_id)
        msg = generate_natural_reply(
            "Present the daily business report strictly from Context Data without inventing sales figures.",
            user_text,
            language=lang,
            context_data=report,
        )
        if not msg:
            s = report["summary"]
            msg = (
                f"📊 *Daily Business Report ({report['report_date']})*\n"
                f"Business: {s['name'] or 'Unnamed'}\n"
                f"Active Products: {s['total_products']} | Total Stock Units: {s['total_stock_units']}\n"
                f"Inventory Cost Value: {s['currency']} {s['inventory_cost_value']:.2f}\n"
                f"Low-Stock Alerts: {s['low_stock_count']} | Out-of-Stock: {s['out_of_stock_count']}\n"
                f"Today's Stock Movements: {report['todays_inventory_transactions']}\n"
                f"Draft Listings: {s['draft_listings_count']} | Draft Marketing Posts: {s['draft_posts_count']}"
            )
        return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=report)

    summary = tool_get_business_info(business_id)
    msg = generate_natural_reply(
        "Present the business profile and summary strictly using the real stored Context Data.",
        user_text,
        language=lang,
        context_data=summary,
    )
    if not msg:
        msg = (
            f"🏪 *{summary['name'] or 'Your Business'}*\n"
            f"Owner: {summary['owner_name'] or '-'}\n"
            f"Type: {summary['business_type'] or '-'}\n"
            f"Location: {summary['city'] or '-'}, {summary['state'] or '-'}\n"
            f"Language: {summary['preferred_language']} | Currency: {summary['currency']}\n"
            f"GST Registered: {'Yes' if summary['gst_registered'] else 'No'}\n"
            f"Products: {summary['total_products']} | Low Stock: {summary['low_stock_count']} | "
            f"Google Connected: {'Yes' if summary['google_connected'] else 'No'}"
        )
    return reply_message(msg, user_id=user_id, business_id=business_id, tool_results=summary)
