"""Google Workspace Assistant specialist node (OAuth, Sheets, Drive, Gmail, Calendar)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.calendar_tools import (
    tool_create_calendar_reminder,
    tool_list_upcoming_events,
)
from app.agent.tools.gmail_tools import (
    tool_create_email_draft,
    tool_search_emails,
    tool_send_approved_email_draft,
)
from app.agent.tools.google_drive_tools import (
    tool_ensure_drive_folders,
    tool_search_drive,
    tool_upload_to_drive,
)
from app.agent.tools.google_sheets_tools import (
    tool_create_sheet,
    tool_sheets_status,
    tool_sync_products_to_sheet,
)
from app.agent.tools.product_tools import tool_export_products_csv
from app.config import get_settings
from app.database import db_session
from app.integrations.google.credentials import disconnect_google_account, get_google_connection_status
from app.integrations.google.oauth import build_google_auth_url, is_google_oauth_configured


class GoogleWorkspaceExtraction(BaseModel):
    service: str = "status"  # oauth | status | disconnect | sheets | drive | gmail | calendar
    action: str = "status"
    sheet_type: str = "product_catalog"
    to_email: str | None = None
    email_subject: str | None = None
    email_body: str | None = None
    search_query: str | None = None
    reminder_summary: str | None = None
    recurrence_rule: str | None = None
    days_ahead: int = 1


def _heuristic_google(text: str) -> GoogleWorkspaceExtraction:
    low = text.lower()
    if "disconnect" in low:
        return GoogleWorkspaceExtraction(service="oauth", action="disconnect")
    if "connect" in low or "oauth" in low or "authorize" in low:
        return GoogleWorkspaceExtraction(service="oauth", action="connect")
    if any(k in low for k in ["sheet", "spreadsheet"]):
        action = "sync" if any(k in low for k in ["save", "add my products", "export", "sync"]) else "create"
        stype = "inventory_report" if "inventory" in low else ("sales" if "sales" in low else "product_catalog")
        return GoogleWorkspaceExtraction(service="sheets", action=action, sheet_type=stype)
    if "drive" in low or "folder" in low or "upload" in low:
        action = "search" if ("search" in low or "find" in low) else "setup_folders"
        return GoogleWorkspaceExtraction(service="drive", action=action)
    if any(k in low for k in ["gmail", "email", "mail"]):
        action = "search" if ("search" in low or "summarize" in low or "check" in low) else "draft"
        return GoogleWorkspaceExtraction(service="gmail", action=action)
    if any(k in low for k in ["calendar", "remind", "reminder", "schedule", "upcoming"]):
        if any(k in low for k in ["upcoming", "show", "list", "tasks"]):
            return GoogleWorkspaceExtraction(service="calendar", action="list")
        rrule = "RRULE:FREQ=WEEKLY;BYDAY=MO" if "every monday" in low else None
        return GoogleWorkspaceExtraction(
            service="calendar",
            action="create",
            reminder_summary=text,
            recurrence_rule=rrule,
        )
    return GoogleWorkspaceExtraction(service="status", action="status")


def _next_weekday(weekday: int = 0) -> datetime:
    now = datetime.now(timezone.utc).replace(hour=9, minute=0, second=0, microsecond=0)
    days = (weekday - now.weekday()) % 7
    if days == 0:
        days = 7
    return now + timedelta(days=days)


def google_workspace_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)
    pending = state.get("pending_action")
    approval = state.get("approval_status")

    # Handle confirmation-gated Google actions
    if pending and pending.get("owner_node") == "google_workspace":
        ptype = pending.get("type")
        if ptype == "send_gmail_draft":
            if approval == "approved":
                try:
                    res = tool_send_approved_email_draft(
                        business_id, pending["draft_id"], approved=True, user_id=user_id
                    )
                    return reply_message(
                        f"✉️ Email sent! (Message ID: `{res['message_id']}`)",
                        pending_action=None,
                        approval_status=None,
                        tool_results=res,
                    )
                except Exception as exc:
                    return reply_message(f"Could not send email: {exc}", pending_action=None, approval_status=None)
            if approval == "rejected":
                return reply_message(
                    "Kept the email in Gmail Drafts without sending.",
                    pending_action=None,
                    approval_status=None,
                )

        if ptype == "confirm_create_sheet":
            if approval == "approved":
                try:
                    res = tool_create_sheet(business_id, sheet_type=pending.get("sheet_type", "product_catalog"), user_id=user_id)
                    return reply_message(
                        f"📊 Created Google Sheet: *{res.get('title', 'Product Catalog')}*\nLink: {res.get('spreadsheet_url')}",
                        pending_action=None,
                        approval_status=None,
                        tool_results=res,
                    )
                except Exception as exc:
                    return reply_message(f"Could not create Google Sheet: {exc}", pending_action=None, approval_status=None)
            if approval == "rejected":
                return reply_message("Cancelled creating Google Sheet.", pending_action=None, approval_status=None)

        if ptype == "confirm_overwrite_sheet":
            if approval == "approved":
                res = tool_sync_products_to_sheet(
                    business_id,
                    spreadsheet_id=pending.get("spreadsheet_id"),
                    force_overwrite=True,
                    user_id=user_id,
                )
                return reply_message(
                    f"✅ Synced {res['synced_count']} products to Google Sheet: {res.get('spreadsheet_url')}",
                    pending_action=None,
                    approval_status=None,
                    tool_results=res,
                )
            if approval == "rejected":
                return reply_message(
                    "Sync cancelled so your manual Google Sheet edits remain untouched.",
                    pending_action=None,
                    approval_status=None,
                )

    parsed = extract_structured(
        "Extract Google Workspace request: "
        "service in {'oauth', 'status', 'sheets', 'drive', 'gmail', 'calendar'}, "
        "action (connect, disconnect, status, create, sync, setup_folders, search, draft, list), "
        "sheet_type ('product_catalog', 'business', 'inventory_report', 'sales', 'purchases', 'summary'), "
        "to_email, email_subject, email_body, search_query, reminder_summary, recurrence_rule (e.g. RRULE:FREQ=WEEKLY;BYDAY=MO).",
        user_text,
        GoogleWorkspaceExtraction,
    ) or _heuristic_google(user_text)

    status = tool_sheets_status(business_id)
    settings = get_settings()

    if parsed.service == "oauth" and parsed.action == "disconnect":
        with db_session() as db:
            res = disconnect_google_account(db, business_id, user_id=user_id)
        return reply_message(
            "🔌 Disconnected Google Workspace and cleared stored tokens. MarketPilot continues to work with local database and CSV/Excel exports.",
            connected_google_services=[],
            tool_results=res,
        )

    if parsed.service == "oauth" and parsed.action == "connect":
        if not is_google_oauth_configured():
            csv_path = tool_export_products_csv(business_id, file_format="xlsx")
            return reply_message(
                "ℹ️ Google OAuth (`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`) is not configured on this server yet.\n"
                "Do not ever share your Google password or OTP here.\n"
                f"In the meantime, you can use CSV/Excel exports anytime — I generated a fresh catalog file for you at `{csv_path}`.",
                tool_results={"oauth_configured": False, "fallback_export": csv_path},
            )
        auth_url = build_google_auth_url(business_id, user_id or 0)
        return reply_message(
            "🔐 Connect your Google account securely via official OAuth 2.0 (never share passwords here):\n"
            f"{auth_url}\n\n"
            f"(Or open `{settings.app_base_url}/api/google/connect?business_id={business_id}&user_id={user_id}`)",
            tool_results={"auth_url": auth_url},
        )

    if parsed.service == "status" and parsed.action == "status":
        if status["connected"]:
            return reply_message(
                f"✅ Google Workspace is *connected* (`{status['google_email']}`).\n"
                f"Granted scopes: {len(status['scopes'])}\n"
                "You can manage Sheets, Drive folders/uploads, Gmail drafts, and Calendar reminders.",
                connected_google_services=["sheets", "drive", "gmail", "calendar"],
                tool_results=status,
            )
        msg = "ℹ️ Google Workspace is currently *not connected* (optional).\n"
        if status["oauth_configured"]:
            auth_url = build_google_auth_url(business_id, user_id or 0)
            msg += f"Authorize securely via OAuth 2.0: {auth_url}"
        else:
            msg += "Google OAuth client credentials are not configured on this server; CSV/Excel exports are ready to use instead."
        return reply_message(msg, connected_google_services=[], tool_results=status)

    # For Workspace operations, require an active Google connection or offer CSV/Excel fallback
    if not status["connected"]:
        fallback_msg = (
            "Google Workspace is not connected for your business yet, so I cannot access your Google account.\n"
        )
        if status["oauth_configured"]:
            auth_url = build_google_auth_url(business_id, user_id or 0)
            fallback_msg += f"Connect safely via OAuth 2.0 here: {auth_url}\n"
        else:
            fallback_msg += "Google OAuth is not configured on this server yet.\n"
        csv_path = tool_export_products_csv(business_id, file_format="csv")
        fallback_msg += f"As an offline alternative, I exported your current catalog to CSV: `{csv_path}`."
        return reply_message(fallback_msg, tool_results={"connected": False, "fallback_csv": csv_path})

    try:
        if parsed.service == "sheets":
            if parsed.action == "create" and "create" in user_text.lower() and "sync" not in user_text.lower():
                return reply_message(
                    "I can create a Google Sheet with product name, SKU, purchase price, selling price, quantity, and unit. Shall I create it? (Reply Yes/No)",
                    pending_action={
                        "type": "confirm_create_sheet",
                        "sheet_type": parsed.sheet_type,
                        "owner_node": "google_workspace",
                    },
                    approval_status="pending",
                )
            res = tool_sync_products_to_sheet(business_id, user_id=user_id)
            if res.get("conflict"):
                return reply_message(
                    f"⚠️ {res['message']}\nReply *Yes* if you want to overwrite the sheet with database data, or *No* to cancel.",
                    pending_action={
                        "type": "confirm_overwrite_sheet",
                        "spreadsheet_id": res["spreadsheet_id"],
                        "owner_node": "google_workspace",
                    },
                    approval_status="pending",
                    tool_results=res,
                )
            return reply_message(
                f"📊 Your product catalog ({res['synced_count']} items) has been synced to Google Sheets!\nLink: {res.get('spreadsheet_url')}",
                tool_results=res,
            )

        if parsed.service == "drive":
            if parsed.action == "search":
                files = tool_search_drive(business_id, query=parsed.search_query)
                if not files:
                    return reply_message("No matching files found in your MarketPilot Drive folders.", tool_results={"files": []})
                lines = [f"• {f['name']} ({f['folder_category']}) — {f.get('web_view_link') or f['drive_file_id']}" for f in files]
                return reply_message("📁 *Google Drive Files:*\n" + "\n".join(lines), tool_results={"files": files})
            folders = tool_ensure_drive_folders(business_id, user_id=user_id)
            return reply_message(
                f"📁 Verified your private *MarketPilot/* Google Drive folder structure ({len(folders)} folders ready). "
                "Send any photo, invoice, or CSV/Excel file here in Telegram to upload it directly to Drive!",
                tool_results={"folders": folders},
            )

        if parsed.service == "gmail":
            if parsed.action == "search":
                emails = tool_search_emails(business_id, query=parsed.search_query or "")
                if not emails:
                    return reply_message("No matching business emails found.", tool_results={"emails": []})
                summary_text = generate_natural_reply(
                    "Summarize these matching emails concisely from Context Data.",
                    user_text,
                    language=lang,
                    context_data={"emails": emails},
                )
                if not summary_text:
                    summary_text = "\n".join(f"• *{e['subject']}* (From: {e['from']})" for e in emails[:5])
                return reply_message(summary_text, tool_results={"emails": emails})

            to_addr = parsed.to_email or "supplier@example.com"
            subj = parsed.email_subject or "Business Enquiry from MarketPilot"
            body = parsed.email_body or generate_natural_reply(
                "Write a polite, concise business email body matching the user's request.",
                user_text,
                language=lang,
            ) or user_text
            draft = tool_create_email_draft(
                business_id,
                to_email=to_addr,
                subject=subj,
                body_text=body,
                user_id=user_id,
            )
            return reply_message(
                f"✉️ Created Gmail Draft (`{draft['draft_id']}`):\n"
                f"*To:* {draft['to']}\n*Subject:* {draft['subject']}\n\n{draft['body']}\n\n"
                "Reply *Yes* to approve sending this email, or *No* to keep it only as a draft.",
                pending_action={"type": "send_gmail_draft", "draft_id": draft["draft_id"], "owner_node": "google_workspace"},
                approval_status="pending",
                tool_results=draft,
            )

        if parsed.service == "calendar":
            if parsed.action == "list":
                events = tool_list_upcoming_events(business_id)
                if not events:
                    return reply_message("📅 No upcoming events found on your Google Calendar.", tool_results={"events": []})
                lines = [f"• {e['summary']} — {e['start']}" for e in events]
                return reply_message("📅 *Upcoming Calendar Events:*\n" + "\n".join(lines), tool_results={"events": events})

            start_dt = _next_weekday(0) if "monday" in user_text.lower() else (datetime.now(timezone.utc) + timedelta(days=parsed.days_ahead))
            rrule = parsed.recurrence_rule or ("RRULE:FREQ=WEEKLY;BYDAY=MO" if "every monday" in user_text.lower() else None)
            created = tool_create_calendar_reminder(
                business_id,
                summary=parsed.reminder_summary or "MarketPilot Stock & Business Check",
                start_time=start_dt,
                description=f"Created by MarketPilot AI from request: {user_text}",
                recurrence_rule=rrule,
                user_id=user_id,
            )
            if created.get("duplicate"):
                return reply_message(f"ℹ️ {created['message']} ({created['summary']})", tool_results=created)
            return reply_message(
                f"📅 Scheduled Google Calendar reminder: *{created['summary']}* starting {created['start_time']}"
                + (f" (Recurrence: `{created['recurrence_rule']}`)" if created.get("recurrence_rule") else ""),
                tool_results=created,
            )
    except Exception as exc:
        return reply_message(f"Google Workspace operation failed: {exc}", error_message=str(exc))

    return reply_message("How can I help with Google Sheets, Drive, Gmail, or Calendar?", tool_results=status)
