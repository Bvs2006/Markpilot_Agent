"""Gmail agent tools."""

from __future__ import annotations

from typing import Any

from app.database import db_session
from app.integrations.google.gmail import create_email_draft, search_business_emails, send_approved_email_draft


def tool_create_email_draft(
    business_id: int,
    to_email: str,
    subject: str,
    body_text: str,
    email_type: str = "general",
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        return create_email_draft(
            db,
            business_id,
            to_email=to_email,
            subject=subject,
            body_text=body_text,
            email_type=email_type,
            user_id=user_id,
        )


def tool_send_approved_email_draft(
    business_id: int, draft_id: str, approved: bool, user_id: int | None = None
) -> dict[str, Any]:
    with db_session() as db:
        return send_approved_email_draft(db, business_id, draft_id, approved=approved, user_id=user_id)


def tool_search_emails(business_id: int, query: str = "", max_results: int = 10) -> list[dict[str, Any]]:
    with db_session() as db:
        return search_business_emails(db, business_id, query=query, max_results=max_results)
