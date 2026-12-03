"""Google Calendar agent tools."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.database import db_session
from app.integrations.google.calendar import (
    cancel_calendar_event,
    create_calendar_reminder,
    list_upcoming_events,
)


def tool_create_calendar_reminder(
    business_id: int,
    summary: str,
    start_time: datetime,
    end_time: datetime | None = None,
    description: str = "",
    recurrence_rule: str | None = None,
    event_type: str = "reminder",
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        return create_calendar_reminder(
            db,
            business_id,
            summary=summary,
            start_time=start_time,
            end_time=end_time,
            description=description,
            recurrence_rule=recurrence_rule,
            event_type=event_type,
            user_id=user_id,
        )


def tool_list_upcoming_events(business_id: int, max_results: int = 10) -> list[dict[str, Any]]:
    with db_session() as db:
        return list_upcoming_events(db, business_id, max_results=max_results)


def tool_cancel_calendar_event(business_id: int, google_event_id: str, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        return cancel_calendar_event(db, business_id, google_event_id, user_id=user_id)
