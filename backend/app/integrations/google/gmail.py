"""Gmail integration for drafting, searching, summarizing, and approval-gated sending."""

from __future__ import annotations

import base64
from email.message import EmailMessage
from typing import Any

from googleapiclient.discovery import build
from sqlalchemy.orm import Session

from app.integrations.google.credentials import get_google_credentials
from app.services.audit_service import log_audit

GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


def _gmail_service(db: Session, business_id: int, required_scope: str):
    creds = get_google_credentials(db, business_id, required_scope=required_scope)
    return build("gmail", "v1", credentials=creds)


def create_email_draft(
    db: Session,
    business_id: int,
    *,
    to_email: str,
    subject: str,
    body_text: str,
    email_type: str = "general",
    user_id: int | None = None,
) -> dict[str, Any]:
    """Create a Gmail draft (never auto-sends without explicit user approval)."""
    service = _gmail_service(db, business_id, GMAIL_COMPOSE_SCOPE)
    msg = EmailMessage()
    msg["To"] = to_email.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body_text)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    created = service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    draft_id = created.get("id")

    log_audit(
        db,
        action="gmail_draft_created",
        entity_type="gmail_draft",
        entity_id=draft_id,
        business_id=business_id,
        user_id=user_id,
        details={"to": to_email, "subject": subject, "email_type": email_type},
    )
    return {
        "draft_id": draft_id,
        "to": to_email,
        "subject": subject,
        "body": body_text,
        "status": "draft_pending_approval",
    }


def send_approved_email_draft(
    db: Session,
    business_id: int,
    draft_id: str,
    *,
    approved: bool,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Send an existing Gmail draft ONLY when approved=True."""
    if not approved:
        raise PermissionError("Explicit user approval is required before sending any email.")

    service = _gmail_service(db, business_id, GMAIL_COMPOSE_SCOPE)
    sent = service.users().drafts().send(userId="me", body={"id": draft_id}).execute()
    log_audit(
        db,
        action="gmail_draft_sent",
        entity_type="gmail_message",
        entity_id=sent.get("id"),
        business_id=business_id,
        user_id=user_id,
        details={"draft_id": draft_id},
    )
    return {"sent": True, "message_id": sent.get("id"), "draft_id": draft_id}


def search_business_emails(
    db: Session,
    business_id: int,
    *,
    query: str = "",
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Search authorized business Gmail messages."""
    service = _gmail_service(db, business_id, GMAIL_READONLY_SCOPE)
    resp = service.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    messages = resp.get("messages", [])
    results: list[dict[str, Any]] = []
    for m in messages:
        detail = (
            service.users()
            .messages()
            .get(userId="me", id=m["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"])
            .execute()
        )
        headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
        results.append(
            {
                "id": m["id"],
                "from": headers.get("From", ""),
                "subject": headers.get("Subject", ""),
                "date": headers.get("Date", ""),
                "snippet": detail.get("snippet", ""),
            }
        )
    return results
