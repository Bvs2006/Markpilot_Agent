"""Deterministic inventory tools."""

from __future__ import annotations

from typing import Any

from app.database import db_session
from app.services.inventory_service import (
    add_stock,
    check_stock,
    get_low_stock_items,
    get_out_of_stock_items,
    get_stock_history,
    record_stock_adjustment,
    reduce_stock,
    suggest_restocking_quantities,
)


def tool_check_stock(business_id: int, product_query: str | None = None) -> list[dict[str, Any]]:
    with db_session() as db:
        return check_stock(db, business_id, product_query)


def tool_add_stock(
    business_id: int, product_id: int, quantity: float, reason: str = "Restock", user_id: int | None = None
) -> dict[str, Any]:
    with db_session() as db:
        product, tx = add_stock(db, business_id, product_id, quantity, reason=reason, user_id=user_id)
        return {"product_name": product.name, "new_quantity": product.quantity, "unit": product.unit, "tx_id": tx.id}


def tool_reduce_stock(
    business_id: int, product_id: int, quantity: float, reason: str = "Sale", user_id: int | None = None
) -> dict[str, Any]:
    with db_session() as db:
        product, tx = reduce_stock(db, business_id, product_id, quantity, reason=reason, user_id=user_id)
        return {"product_name": product.name, "new_quantity": product.quantity, "unit": product.unit, "tx_id": tx.id}


def tool_adjust_stock(
    business_id: int,
    product_id: int,
    quantity_value: float,
    *,
    is_absolute: bool = False,
    reason: str = "Adjustment",
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        product, tx = record_stock_adjustment(
            db, business_id, product_id, quantity_value, is_absolute=is_absolute, reason=reason, user_id=user_id
        )
        return {"product_name": product.name, "new_quantity": product.quantity, "unit": product.unit, "tx_id": tx.id}


def tool_low_stock_items(business_id: int, threshold_override: float | None = None) -> list[dict[str, Any]]:
    with db_session() as db:
        return get_low_stock_items(db, business_id, threshold_override=threshold_override)


def tool_out_of_stock_items(business_id: int) -> list[dict[str, Any]]:
    with db_session() as db:
        return get_out_of_stock_items(db, business_id)


def tool_stock_history(business_id: int, product_id: int | None = None, limit: int = 20) -> list[dict[str, Any]]:
    with db_session() as db:
        return get_stock_history(db, business_id, product_id=product_id, limit=limit)


def tool_suggest_restocking(business_id: int) -> list[dict[str, Any]]:
    with db_session() as db:
        return suggest_restocking_quantities(db, business_id)
