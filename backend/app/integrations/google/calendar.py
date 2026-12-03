"""Google Calendar integration with duplicate reminder prevention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from googleapiclient.discovery import build
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.google.credentials import get_google_credentials
from app.models.integrations import GoogleCalendarEvent
from app.services.audit_service import log_audit

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"


def _calendar_service(db: Session, business_id: int):
    creds = get_google_credentials(db, business_id, required_scope=CALENDAR_SCOPE)
    return build("calendar", "v3", credentials=creds)


def create_calendar_reminder(
    db: Session,
    business_id: int,
    *,
    summary: str,
    start_time: datetime,
    end_time: datetime | None = None,
    description: str = "",
    recurrence_rule: str | None = None,
    event_type: str = "reminder",
    user_id: int | None = None,
) -> dict[str, Any]:
    """Create a Google Calendar event if no identical active reminder exists."""
    start_utc = start_time if start_time.tzinfo else start_time.replace(tzinfo=timezone.utc)
    end_utc = end_time if end_time else (start_utc + timedelta(minutes=30))
    if not end_utc.tzinfo:
        end_utc = end_utc.replace(tzinfo=timezone.utc)

    duplicate = db.scalar(
        select(GoogleCalendarEvent).where(
            GoogleCalendarEvent.business_id == business_id,
            GoogleCalendarEvent.summary.ilike(summary.strip()),
            GoogleCalendarEvent.status == "confirmed",
            GoogleCalendarEvent.start_time == start_utc,
            GoogleCalendarEvent.recurrence_rule == recurrence_rule,
        )
    )
    if duplicate:
        return {
            "duplicate": True,
            "event_id": duplicate.google_event_id,
            "summary": duplicate.summary,
            "start_time": duplicate.start_time.isoformat(),
            "message": "A matching calendar reminder already exists.",
        }

    service = _calendar_service(db, business_id)
    body: dict[str, Any] = {
        "summary": summary.strip(),
        "description": description,
        "start": {"dateTime": start_utc.isoformat(), "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": end_utc.isoformat(), "timeZone": "Asia/Kolkata"},
    }
    if recurrence_rule:
        body["recurrence"] = [recurrence_rule]

    created = service.events().insert(calendarId="primary", body=body).execute()
    record = GoogleCalendarEvent(
        business_id=business_id,
        google_event_id=created["id"],
        summary=summary.strip(),
        description=description,
        start_time=start_utc,
        end_time=end_utc,
        recurrence_rule=recurrence_rule,
        event_type=event_type,
        status="confirmed",
    )
    db.add(record)
    db.flush()

    log_audit(
        db,
        action="calendar_event_created",
        entity_type="google_calendar_event",
        entity_id=record.id,
        business_id=business_id,
        user_id=user_id,
        details={"google_event_id": created["id"], "summary": summary, "recurrence": recurrence_rule},
    )
    return {
        "duplicate": False,
        "event_id": record.google_event_id,
        "summary": record.summary,
        "start_time": record.start_time.isoformat(),
        "recurrence_rule": record.recurrence_rule,
        "html_link": created.get("htmlLink"),
    }


def list_upcoming_events(db: Session, business_id: int, *, max_results: int = 10) -> list[dict[str, Any]]:
    """List upcoming confirmed calendar events from Google Calendar."""
    service = _calendar_service(db, business_id)
    now_iso = datetime.now(timezone.utc).isoformat()
    events_res = (
        service.events()
        .list(calendarId="primary", timeMin=now_iso, maxResults=max_results, singleEvents=True, orderBy="startTime")
        .execute()
    )
    items = events_res.get("items", [])
    return [
        {
            "event_id": ev.get("id"),
            "summary": ev.get("summary", "(No title)"),
            "start": ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date"),
            "html_link": ev.get("htmlLink"),
        }
        for ev in items
    ]


def cancel_calendar_event(
    db: Session,
    business_id: int,
    google_event_id: str,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Cancel an authorized calendar event owned by the business."""
    record = db.scalar(
        select(GoogleCalendarEvent).where(
            GoogleCalendarEvent.business_id == business_id,
            GoogleCalendarEvent.google_event_id == google_event_id,
        )
    )
    if not record:
        raise PermissionError("Calendar event not found or not owned by this business.")

    service = _calendar_service(db, business_id)
    service.events().delete(calendarId="primary", eventId=google_event_id).execute()
    record.status = "cancelled"
    log_audit(
        db,
        action="calendar_event_cancelled",
        entity_type="google_calendar_event",
        entity_id=record.id,
        business_id=business_id,
        user_id=user_id,
    )
    db.flush()
    return {"cancelled": True, "event_id": google_event_id}
