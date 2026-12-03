"""Google Drive agent tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.database import db_session
from app.integrations.google.drive import (
    download_drive_file,
    ensure_business_folder_structure,
    search_drive_files,
    upload_file_to_drive,
)


def tool_ensure_drive_folders(business_id: int, user_id: int | None = None) -> dict[str, str]:
    with db_session() as db:
        folders = ensure_business_folder_structure(db, business_id, user_id=user_id)
        return {name: f.drive_file_id for name, f in folders.items()}


def tool_upload_to_drive(
    business_id: int,
    local_path: str | Path,
    folder_category: str = "Reports",
    product_id: int | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        rec = upload_file_to_drive(
            db, business_id, local_path, folder_category=folder_category, product_id=product_id, user_id=user_id
        )
        return {
            "drive_file_id": rec.drive_file_id,
            "name": rec.name,
            "folder_category": rec.folder_category,
            "web_view_link": rec.web_view_link,
            "is_public": rec.is_public,
        }


def tool_search_drive(business_id: int, query: str | None = None) -> list[dict[str, Any]]:
    with db_session() as db:
        files = search_drive_files(db, business_id, query=query)
        return [
            {
                "drive_file_id": f.drive_file_id,
                "name": f.name,
                "folder_category": f.folder_category,
                "web_view_link": f.web_view_link,
                "is_public": f.is_public,
            }
            for f in files
        ]


def tool_download_drive_file(business_id: int, drive_file_id: str) -> str:
    with db_session() as db:
        return str(download_drive_file(db, business_id, drive_file_id))
