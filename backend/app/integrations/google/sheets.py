"""Google Sheets integration with conflict detection and database-first synchronization."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from googleapiclient.discovery import build
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.google.credentials import get_google_credentials
from app.models.integrations import GoogleSpreadsheet
from app.models.user import Business
from app.schemas.product import ProductCreate
from app.services.audit_service import log_audit
from app.services.business_service import get_business_summary
from app.services.inventory_service import check_stock
from app.services.product_service import add_product, get_product, list_products, update_product, update_product_stock

SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"

CATALOG_HEADERS = [
    "product_id",
    "name",
    "sku",
    "category",
    "brand",
    "purchase_cost",
    "selling_price",
    "quantity",
    "unit",
    "gst_rate",
    "hsn_code",
]


def _sheets_service(db: Session, business_id: int):
    creds = get_google_credentials(db, business_id, required_scope=SHEETS_SCOPE)
    return build("sheets", "v4", credentials=creds)


def _rows_checksum(rows: list[list[Any]]) -> str:
    payload = json.dumps(rows, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def create_spreadsheet(
    db: Session,
    business_id: int,
    *,
    title: str,
    sheet_type: str = "product_catalog",
    headers: list[str] | None = None,
    tab_name: str = "Data",
    user_id: int | None = None,
) -> GoogleSpreadsheet:
    """Create a Google Spreadsheet and persist its reference for the business."""
    service = _sheets_service(db, business_id)
    body = {
        "properties": {"title": title},
        "sheets": [{"properties": {"title": tab_name}}],
    }
    created = service.spreadsheets().create(body=body).execute()
    spreadsheet_id = created["spreadsheetId"]
    spreadsheet_url = created.get("spreadsheetUrl")

    if headers:
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"{tab_name}!A1",
            valueInputOption="USER_ENTERED",
            body={"values": [headers]},
        ).execute()

    record = GoogleSpreadsheet(
        business_id=business_id,
        spreadsheet_id=spreadsheet_id,
        title=title,
        sheet_type=sheet_type,
        spreadsheet_url=spreadsheet_url,
        last_synced_at=datetime.now(timezone.utc),
        sync_metadata_json=json.dumps({"tab_name": tab_name, "checksum": _rows_checksum([headers] if headers else [])}),
    )
    db.add(record)
    db.flush()

    log_audit(
        db,
        action="google_sheet_created",
        entity_type="google_spreadsheet",
        entity_id=record.id,
        business_id=business_id,
        user_id=user_id,
        details={"spreadsheet_id": spreadsheet_id, "sheet_type": sheet_type, "title": title},
    )
    db.flush()
    return record


def read_spreadsheet_data(
    db: Session,
    business_id: int,
    spreadsheet_id: str,
    *,
    range_name: str = "A1:Z500",
) -> list[list[Any]]:
    """Read values from an authorized business spreadsheet."""
    tracked = db.scalar(
        select(GoogleSpreadsheet).where(
            GoogleSpreadsheet.business_id == business_id,
            GoogleSpreadsheet.spreadsheet_id == spreadsheet_id,
        )
    )
    if not tracked:
        raise PermissionError("Spreadsheet is not linked to this business.")

    service = _sheets_service(db, business_id)
    res = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=range_name).execute()
    return res.get("values", [])


def sync_products_to_sheet(
    db: Session,
    business_id: int,
    *,
    spreadsheet_id: str | None = None,
    force_overwrite: bool = False,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Export database products to Google Sheets with conflict detection."""
    business = db.get(Business, business_id)
    biz_name = business.name if business and business.name else f"Business {business_id}"

    if spreadsheet_id:
        record = db.scalar(
            select(GoogleSpreadsheet).where(
                GoogleSpreadsheet.business_id == business_id,
                GoogleSpreadsheet.spreadsheet_id == spreadsheet_id,
            )
        )
        if not record:
            raise PermissionError("Spreadsheet does not belong to this business.")
    else:
        record = db.scalar(
            select(GoogleSpreadsheet).where(
                GoogleSpreadsheet.business_id == business_id,
                GoogleSpreadsheet.sheet_type == "product_catalog",
            )
        )
        if not record:
            record = create_spreadsheet(
                db,
                business_id,
                title=f"{biz_name} - Product Catalog",
                sheet_type="product_catalog",
                headers=CATALOG_HEADERS,
                tab_name="Products",
                user_id=user_id,
            )

    meta = json.loads(record.sync_metadata_json or "{}")
    tab_name = meta.get("tab_name", "Products")
    service = _sheets_service(db, business_id)

    # Conflict check against external manual edits
    existing_res = (
        service.spreadsheets().values().get(spreadsheetId=record.spreadsheet_id, range=f"{tab_name}!A1:K1000").execute()
    )
    existing_rows = existing_res.get("values", [])
    last_checksum = meta.get("checksum")
    if (
        not force_overwrite
        and len(existing_rows) > 1
        and last_checksum
        and _rows_checksum(existing_rows) != last_checksum
    ):
        return {
            "conflict": True,
            "spreadsheet_id": record.spreadsheet_id,
            "spreadsheet_url": record.spreadsheet_url,
            "message": (
                "External edits detected in the Google Sheet since last sync. "
                "Confirm overwrite or import sheet changes first to avoid losing manual edits."
            ),
        }

    products = list_products(db, business_id)
    rows: list[list[Any]] = [CATALOG_HEADERS]
    for p in products:
        rows.append(
            [
                p.id,
                p.name,
                p.sku or "",
                p.category or "",
                p.brand or "",
                p.purchase_cost,
                p.selling_price,
                p.quantity,
                p.unit,
                p.gst_rate if p.gst_rate is not None else "",
                p.hsn_code or "",
            ]
        )

    service.spreadsheets().values().clear(
        spreadsheetId=record.spreadsheet_id, range=f"{tab_name}!A1:K1000"
    ).execute()
    service.spreadsheets().values().update(
        spreadsheetId=record.spreadsheet_id,
        range=f"{tab_name}!A1",
        valueInputOption="USER_ENTERED",
        body={"values": rows},
    ).execute()

    record.last_synced_at = datetime.now(timezone.utc)
    record.sync_metadata_json = json.dumps({"tab_name": tab_name, "checksum": _rows_checksum(rows)})
    db.flush()

    return {
        "conflict": False,
        "synced_count": len(products),
        "spreadsheet_id": record.spreadsheet_id,
        "spreadsheet_url": record.spreadsheet_url,
    }


def import_products_from_sheet(
    db: Session,
    business_id: int,
    spreadsheet_id: str,
    *,
    tab_name: str = "Products",
    user_id: int | None = None,
) -> dict[str, Any]:
    """Import and validate product rows from a linked Google Sheet without silent duplicates."""
    rows = read_spreadsheet_data(db, business_id, spreadsheet_id, range_name=f"{tab_name}!A1:K1000")
    if len(rows) < 2:
        return {"created": 0, "updated": 0, "errors": ["No product rows found in sheet."]}

    headers = [str(h).strip().lower().replace(" ", "_") for h in rows[0]]
    created = 0
    updated = 0
    errors: list[str] = []

    for idx, row in enumerate(rows[1:], start=2):
        row_map = {headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))}
        name = str(row_map.get("name", "")).strip()
        if not name:
            errors.append(f"Row {idx}: missing product name.")
            continue
        try:
            pid_raw = str(row_map.get("product_id", "")).strip()
            sku = str(row_map.get("sku", "")).strip() or None
            purchase_cost = float(row_map.get("purchase_cost") or 0.0)
            selling_price = float(row_map.get("selling_price") or 0.0)
            quantity = float(row_map.get("quantity") or 0.0)
            unit = str(row_map.get("unit") or "pcs").strip()
            category = str(row_map.get("category", "")).strip() or None
            brand = str(row_map.get("brand", "")).strip() or None

            existing = None
            if pid_raw.isdigit():
                existing = get_product(db, business_id, product_id=int(pid_raw))
            if not existing and sku:
                existing = get_product(db, business_id, sku=sku)
            if not existing:
                existing = get_product(db, business_id, name=name)

            if existing:
                update_product(
                    db,
                    business_id,
                    existing.id,
                    {
                        "purchase_cost": purchase_cost,
                        "selling_price": selling_price,
                        "unit": unit,
                        "category": category,
                        "brand": brand,
                    },
                    user_id=user_id,
                )
                delta = round(quantity - existing.quantity, 4)
                if delta != 0:
                    update_product_stock(
                        db,
                        business_id,
                        existing.id,
                        delta,
                        transaction_type="adjustment",
                        reason="Imported from Google Sheets",
                        user_id=user_id,
                    )
                updated += 1
            else:
                add_product(
                    db,
                    business_id,
                    ProductCreate(
                        name=name,
                        sku=sku,
                        category=category,
                        brand=brand,
                        purchase_cost=purchase_cost,
                        selling_price=selling_price,
                        quantity=quantity,
                        unit=unit,
                    ),
                    user_id=user_id,
                )
                created += 1
        except Exception as exc:
            errors.append(f"Row {idx} ({name}): {exc}")

    return {"created": created, "updated": updated, "errors": errors}


def create_specialized_sheet(
    db: Session,
    business_id: int,
    sheet_type: str,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Create business, inventory report, sales, purchase, or summary Google Sheets."""
    business = db.get(Business, business_id)
    biz_name = business.name if business and business.name else f"Business {business_id}"
    stype = sheet_type.lower().strip()

    templates: dict[str, tuple[str, list[str], list[list[Any]]]] = {
        "business": (
            f"{biz_name} - Business Profile",
            ["Field", "Value"],
            [
                ["Business Name", biz_name],
                ["Owner", business.owner_name if business else ""],
                ["Type", business.business_type if business else ""],
                ["City", business.city if business else ""],
                ["State", business.state if business else ""],
                ["Currency", business.currency if business else "INR"],
                ["GST Registered", "Yes" if (business and business.gst_registered) else "No"],
            ],
        ),
        "inventory_report": (
            f"{biz_name} - Inventory Report",
            ["Product ID", "Name", "SKU", "Quantity", "Unit", "Threshold", "Status"],
            [
                [
                    item["product_id"],
                    item["name"],
                    item["sku"] or "",
                    item["quantity"],
                    item["unit"],
                    item["threshold"],
                    item["status"],
                ]
                for item in check_stock(db, business_id)
            ],
        ),
        "sales": (
            f"{biz_name} - Sales Tracker",
            ["Date", "Invoice No", "Customer", "Product", "Quantity", "Unit Price", "Total", "Payment Status"],
            [],
        ),
        "purchases": (
            f"{biz_name} - Purchase Tracker",
            ["Date", "Supplier", "Product", "Quantity", "Unit Cost", "Total Cost", "Notes"],
            [],
        ),
        "summary": (
            f"{biz_name} - Business Summary",
            ["Metric", "Value"],
            [[k, str(v)] for k, v in get_business_summary(db, business_id).items() if not isinstance(v, list)],
        ),
    }

    if stype not in templates:
        stype = "product_catalog"
        return sync_products_to_sheet(db, business_id, user_id=user_id)

    title, headers, data_rows = templates[stype]
    record = create_spreadsheet(
        db,
        business_id,
        title=title,
        sheet_type=stype,
        headers=headers,
        tab_name="Sheet1",
        user_id=user_id,
    )
    if data_rows:
        service = _sheets_service(db, business_id)
        all_rows = [headers, *data_rows]
        service.spreadsheets().values().update(
            spreadsheetId=record.spreadsheet_id,
            range="Sheet1!A1",
            valueInputOption="USER_ENTERED",
            body={"values": all_rows},
        ).execute()
        record.sync_metadata_json = json.dumps({"tab_name": "Sheet1", "checksum": _rows_checksum(all_rows)})
        db.flush()

    return {
        "spreadsheet_id": record.spreadsheet_id,
        "title": record.title,
        "sheet_type": record.sheet_type,
        "spreadsheet_url": record.spreadsheet_url,
    }
