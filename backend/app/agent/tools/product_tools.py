"""Deterministic product management tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.database import db_session
from app.schemas.product import ProductCreate, ProductUpdate
from app.services.product_service import (
    add_product,
    delete_product,
    export_products_csv,
    get_product,
    import_products_csv,
    list_products,
    search_products,
    update_product,
    update_product_stock,
)


def _serialize_product(p) -> dict[str, Any]:
    return {
        "id": p.id,
        "business_id": p.business_id,
        "name": p.name,
        "description": p.description,
        "sku": p.sku,
        "category": p.category,
        "purchase_cost": p.purchase_cost,
        "selling_price": p.selling_price,
        "quantity": p.quantity,
        "unit": p.unit,
        "low_stock_threshold": p.low_stock_threshold,
        "brand": p.brand,
        "image_url": p.image_url,
        "gst_rate": p.gst_rate,
        "hsn_code": p.hsn_code,
    }


def tool_add_product(business_id: int, data: dict[str, Any], user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        p = add_product(db, business_id, ProductCreate(**data), user_id=user_id)
        return _serialize_product(p)


def tool_update_product(
    business_id: int, product_id: int, updates: dict[str, Any], user_id: int | None = None
) -> dict[str, Any]:
    with db_session() as db:
        p = update_product(db, business_id, product_id, ProductUpdate(**updates), user_id=user_id)
        return _serialize_product(p)


def tool_delete_product(business_id: int, product_id: int, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        p = delete_product(db, business_id, product_id, user_id=user_id)
        return {"deleted": True, "product_id": p.id, "name": p.name}


def tool_get_product(
    business_id: int, *, product_id: int | None = None, name: str | None = None, sku: str | None = None
) -> dict[str, Any] | None:
    with db_session() as db:
        p = get_product(db, business_id, product_id=product_id, name=name, sku=sku)
        return _serialize_product(p) if p else None


def tool_list_products(business_id: int, **filters: Any) -> list[dict[str, Any]]:
    with db_session() as db:
        return [_serialize_product(p) for p in list_products(db, business_id, **filters)]


def tool_search_products(business_id: int, **filters: Any) -> list[dict[str, Any]]:
    with db_session() as db:
        return [_serialize_product(p) for p in search_products(db, business_id, **filters)]


def tool_update_product_stock(
    business_id: int,
    product_id: int,
    quantity_change: float,
    *,
    transaction_type: str = "adjustment",
    reason: str = "Stock update",
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        p, tx = update_product_stock(
            db,
            business_id,
            product_id,
            quantity_change,
            transaction_type=transaction_type,
            reason=reason,
            user_id=user_id,
        )
        return {"product": _serialize_product(p), "transaction_id": tx.id, "new_quantity": tx.new_quantity}


def tool_import_products_csv(business_id: int, file_path: str | Path, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        return import_products_csv(db, business_id, file_path, user_id=user_id)


def tool_export_products_csv(business_id: int, file_format: str = "csv") -> str:
    with db_session() as db:
        path = export_products_csv(db, business_id, file_format=file_format)
        return str(path)
