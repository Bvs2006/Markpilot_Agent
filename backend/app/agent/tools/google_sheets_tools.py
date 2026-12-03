"""Google Sheets agent tools."""

from __future__ import annotations

from typing import Any

from app.database import db_session
from app.integrations.google.credentials import get_google_connection_status
from app.integrations.google.sheets import (
    create_specialized_sheet,
    create_spreadsheet,
    import_products_from_sheet,
    read_spreadsheet_data,
    sync_products_to_sheet,
)


def tool_sheets_status(business_id: int) -> dict[str, Any]:
    with db_session() as db:
        return get_google_connection_status(db, business_id)


def tool_create_sheet(business_id: int, sheet_type: str = "product_catalog", user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        return create_specialized_sheet(db, business_id, sheet_type=sheet_type, user_id=user_id)


def tool_sync_products_to_sheet(
    business_id: int,
    spreadsheet_id: str | None = None,
    force_overwrite: bool = False,
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        return sync_products_to_sheet(
            db, business_id, spreadsheet_id=spreadsheet_id, force_overwrite=force_overwrite, user_id=user_id
        )


def tool_read_sheet(business_id: int, spreadsheet_id: str, range_name: str = "A1:Z100") -> list[list[Any]]:
    with db_session() as db:
        return read_spreadsheet_data(db, business_id, spreadsheet_id, range_name=range_name)


def tool_import_from_sheet(
    business_id: int, spreadsheet_id: str, tab_name: str = "Products", user_id: int | None = None
) -> dict[str, Any]:
    with db_session() as db:
        return import_products_from_sheet(db, business_id, spreadsheet_id, tab_name=tab_name, user_id=user_id)


def tool_create_custom_sheet(
    business_id: int, title: str, headers: list[str] | None = None, user_id: int | None = None
) -> dict[str, Any]:
    with db_session() as db:
        record = create_spreadsheet(db, business_id, title=title, headers=headers, user_id=user_id)
        return {
            "spreadsheet_id": record.spreadsheet_id,
            "title": record.title,
            "spreadsheet_url": record.spreadsheet_url,
        }
