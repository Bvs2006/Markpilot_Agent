"""Google Drive integration with structured business folders and private permissions."""

from __future__ import annotations

import io
import mimetypes
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.google.credentials import get_google_credentials
from app.models.integrations import GoogleFile
from app.services.audit_service import log_audit

DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"

FOLDER_STRUCTURE = [
    "Business Profile",
    "Products",
    "Product Images",
    "Invoices",
    "Reports",
    "Marketing",
    "Marketplace Listings",
    "Imports and Exports",
]


def _drive_service(db: Session, business_id: int):
    creds = get_google_credentials(db, business_id, required_scope=DRIVE_SCOPE)
    return build("drive", "v3", credentials=creds)


def _find_or_create_folder(
    db: Session,
    service: Any,
    business_id: int,
    name: str,
    *,
    parent_id: str | None = None,
    category: str = "MarketPilot",
) -> GoogleFile:
    stmt = select(GoogleFile).where(
        GoogleFile.business_id == business_id,
        GoogleFile.mime_type == "application/vnd.google-apps.folder",
        GoogleFile.name == name,
        GoogleFile.parent_folder_id == parent_id,
    )
    existing = db.scalar(stmt)
    if existing:
        return existing

    metadata: dict[str, Any] = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if parent_id:
        metadata["parents"] = [parent_id]

    created = service.files().create(body=metadata, fields="id, name, webViewLink").execute()
    folder_record = GoogleFile(
        business_id=business_id,
        drive_file_id=created["id"],
        name=name,
        mime_type="application/vnd.google-apps.folder",
        folder_category=category,
        parent_folder_id=parent_id,
        web_view_link=created.get("webViewLink"),
        is_public=False,
    )
    db.add(folder_record)
    db.flush()
    return folder_record


def ensure_business_folder_structure(
    db: Session,
    business_id: int,
    *,
    user_id: int | None = None,
) -> dict[str, GoogleFile]:
    """Create MarketPilot/ and standard subfolders in Drive, keeping private permissions."""
    service = _drive_service(db, business_id)
    root = _find_or_create_folder(db, service, business_id, "MarketPilot", parent_id=None, category="Root")
    folders: dict[str, GoogleFile] = {"MarketPilot": root}
    for sub in FOLDER_STRUCTURE:
        folders[sub] = _find_or_create_folder(
            db, service, business_id, sub, parent_id=root.drive_file_id, category=sub
        )

    log_audit(
        db,
        action="drive_folders_ensured",
        entity_type="google_file",
        entity_id=root.drive_file_id,
        business_id=business_id,
        user_id=user_id,
        details={"root_folder_id": root.drive_file_id},
    )
    return folders


def _resolve_unique_filename(db: Session, business_id: int, filename: str, parent_folder_id: str) -> str:
    existing_names = set(
        db.scalars(
            select(GoogleFile.name).where(
                GoogleFile.business_id == business_id,
                GoogleFile.parent_folder_id == parent_folder_id,
            )
        )
    )
    if filename not in existing_names:
        return filename
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 2
    while f"{stem}_{counter}{suffix}" in existing_names:
        counter += 1
    return f"{stem}_{counter}{suffix}"


def upload_file_to_drive(
    db: Session,
    business_id: int,
    local_path: str | Path,
    *,
    folder_category: str = "Reports",
    product_id: int | None = None,
    user_id: int | None = None,
) -> GoogleFile:
    """Upload a local file into the appropriate MarketPilot Drive folder (private by default)."""
    path = Path(local_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    folders = ensure_business_folder_structure(db, business_id, user_id=user_id)
    target_folder = folders.get(folder_category, folders["MarketPilot"])

    unique_name = _resolve_unique_filename(db, business_id, path.name, target_folder.drive_file_id)
    mime_type, _ = mimetypes.guess_type(str(path))
    mime_type = mime_type or "application/octet-stream"

    service = _drive_service(db, business_id)
    media = MediaFileUpload(str(path), mimetype=mime_type, resumable=False)
    created = (
        service.files()
        .create(
            body={"name": unique_name, "parents": [target_folder.drive_file_id]},
            media_body=media,
            fields="id, name, mimeType, webViewLink",
        )
        .execute()
    )

    record = GoogleFile(
        business_id=business_id,
        drive_file_id=created["id"],
        name=created.get("name", unique_name),
        mime_type=created.get("mimeType", mime_type),
        folder_category=folder_category,
        parent_folder_id=target_folder.drive_file_id,
        web_view_link=created.get("webViewLink"),
        product_id=product_id,
        is_public=False,
    )
    db.add(record)
    db.flush()

    log_audit(
        db,
        action="drive_file_uploaded",
        entity_type="google_file",
        entity_id=record.id,
        business_id=business_id,
        user_id=user_id,
        details={"drive_file_id": record.drive_file_id, "folder": folder_category, "name": record.name},
    )
    db.flush()
    return record


def search_drive_files(db: Session, business_id: int, query: str | None = None) -> list[GoogleFile]:
    """Search files tracked for the authorized business."""
    stmt = select(GoogleFile).where(
        GoogleFile.business_id == business_id,
        GoogleFile.mime_type != "application/vnd.google-apps.folder",
    )
    if query:
        stmt = stmt.where(GoogleFile.name.ilike(f"%{query.strip()}%"))
    return list(db.scalars(stmt.order_by(GoogleFile.created_at.desc())))


def download_drive_file(db: Session, business_id: int, drive_file_id: str) -> Path:
    """Download an authorized file owned by the business."""
    record = db.scalar(
        select(GoogleFile).where(
            GoogleFile.business_id == business_id,
            GoogleFile.drive_file_id == drive_file_id,
        )
    )
    if not record:
        raise PermissionError("File not found or not authorized for this business.")

    service = _drive_service(db, business_id)
    request = service.files().get_media(fileId=drive_file_id)
    target_path = get_settings().upload_dir / f"drive_{business_id}_{record.name}"
    fh = io.FileIO(str(target_path), "wb")
    downloader = MediaIoBaseDownload(fh, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    fh.close()
    return target_path
