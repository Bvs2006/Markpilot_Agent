"""Deterministic business management tools backed by SQLite."""

from __future__ import annotations

from typing import Any

from app.database import db_session
from app.services.business_service import (
    generate_daily_business_report,
    get_active_business,
    get_business_summary,
    get_today_tasks,
    update_business_profile,
)


def tool_get_business_info(business_id: int) -> dict[str, Any]:
    with db_session() as db:
        return get_business_summary(db, business_id)


def tool_update_business_info(business_id: int, updates: dict[str, Any], user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        biz = update_business_profile(db, business_id, updates, user_id=user_id)
        return {
            "business_id": biz.id,
            "name": biz.name,
            "owner_name": biz.owner_name,
            "business_type": biz.business_type,
            "city": biz.city,
            "state": biz.state,
            "preferred_language": biz.preferred_language,
            "currency": biz.currency,
            "description": biz.description,
            "gst_registered": biz.gst_registered,
            "gstin": biz.gstin,
        }


def tool_daily_business_report(business_id: int) -> dict[str, Any]:
    with db_session() as db:
        return generate_daily_business_report(db, business_id)


def tool_today_tasks(business_id: int) -> list[dict[str, str]]:
    with db_session() as db:
        return get_today_tasks(db, business_id)


def tool_get_user_business(user_id: int) -> dict[str, Any] | None:
    with db_session() as db:
        biz = get_active_business(db, user_id)
        if not biz:
            return None
        return get_business_summary(db, biz.id)
