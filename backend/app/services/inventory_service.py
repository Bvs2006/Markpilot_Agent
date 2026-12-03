"""Inventory tracking, alerts, stock history, and restock suggestion services."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import InventoryTransaction, Product
from app.models.user import Business
from app.services.product_service import get_product, list_products, update_product_stock


def check_stock(db: Session, business_id: int, product_query: str | None = None) -> list[dict[str, Any]]:
    """Return current stock levels for one product or the entire catalog."""
    business = db.get(Business, business_id)
    default_threshold = business.low_stock_default_threshold if business else 5.0

    if product_query:
        product = get_product(db, business_id, name=product_query, sku=product_query)
        products = [product] if product else []
    else:
        products = list_products(db, business_id)

    results: list[dict[str, Any]] = []
    for p in products:
        threshold = p.low_stock_threshold if p.low_stock_threshold is not None else default_threshold
        status = "out_of_stock" if p.quantity <= 0 else ("low_stock" if p.quantity <= threshold else "in_stock")
        results.append(
            {
                "product_id": p.id,
                "name": p.name,
                "sku": p.sku,
                "quantity": p.quantity,
                "unit": p.unit,
                "threshold": threshold,
                "status": status,
            }
        )
    return results


def add_stock(
    db: Session,
    business_id: int,
    product_id: int,
    quantity: float,
    *,
    reason: str = "Restock added",
    user_id: int | None = None,
) -> tuple[Product, InventoryTransaction]:
    """Increase stock for a product and log a restock transaction."""
    if quantity <= 0:
        raise ValueError("Restock quantity must be positive.")
    return update_product_stock(
        db,
        business_id,
        product_id,
        abs(quantity),
        transaction_type="restock",
        reason=reason,
        user_id=user_id,
    )


def reduce_stock(
    db: Session,
    business_id: int,
    product_id: int,
    quantity: float,
    *,
    reason: str = "Stock sold/reduced",
    user_id: int | None = None,
) -> tuple[Product, InventoryTransaction]:
    """Reduce stock for a product and log a sale transaction."""
    if quantity <= 0:
        raise ValueError("Reduction quantity must be positive.")
    return update_product_stock(
        db,
        business_id,
        product_id,
        -abs(quantity),
        transaction_type="sale",
        reason=reason,
        user_id=user_id,
    )


def record_stock_adjustment(
    db: Session,
    business_id: int,
    product_id: int,
    quantity_value: float,
    *,
    is_absolute: bool = False,
    reason: str = "Manual stock adjustment",
    user_id: int | None = None,
) -> tuple[Product, InventoryTransaction]:
    """Adjust stock by delta or set to an absolute count, recording an adjustment transaction."""
    product = get_product(db, business_id, product_id=product_id)
    if not product:
        raise ValueError(f"Product {product_id} not found for business {business_id}.")
    delta = round(quantity_value - product.quantity, 4) if is_absolute else float(quantity_value)
    return update_product_stock(
        db,
        business_id,
        product_id,
        delta,
        transaction_type="adjustment",
        reason=reason,
        user_id=user_id,
    )


def get_low_stock_items(
    db: Session,
    business_id: int,
    *,
    threshold_override: float | None = None,
) -> list[dict[str, Any]]:
    """Return items whose stock is > 0 and <= threshold (or <= threshold_override)."""
    items = check_stock(db, business_id)
    low = []
    for item in items:
        limit = threshold_override if threshold_override is not None else item["threshold"]
        if item["quantity"] <= limit:
            low.append({**item, "threshold": limit})
    return low


def get_out_of_stock_items(db: Session, business_id: int) -> list[dict[str, Any]]:
    """Return items with quantity <= 0."""
    return [item for item in check_stock(db, business_id) if item["quantity"] <= 0]


def get_stock_history(
    db: Session,
    business_id: int,
    *,
    product_id: int | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Retrieve chronological inventory transaction history."""
    stmt = select(InventoryTransaction).where(InventoryTransaction.business_id == business_id)
    if product_id is not None:
        stmt = stmt.where(InventoryTransaction.product_id == product_id)
    stmt = stmt.order_by(InventoryTransaction.created_at.desc(), InventoryTransaction.id.desc()).limit(limit)
    rows = list(db.scalars(stmt))
    product_names = {p.id: p.name for p in list_products(db, business_id)}
    return [
        {
            "id": tx.id,
            "product_id": tx.product_id,
            "product_name": product_names.get(tx.product_id, f"Product #{tx.product_id}"),
            "transaction_type": tx.transaction_type,
            "quantity_change": tx.quantity_change,
            "previous_quantity": tx.previous_quantity,
            "new_quantity": tx.new_quantity,
            "reason": tx.reason,
            "created_at": tx.created_at.isoformat(),
        }
        for tx in rows
    ]


def suggest_restocking_quantities(db: Session, business_id: int) -> list[dict[str, Any]]:
    """Deterministically suggest restock quantities for low/out-of-stock products."""
    business = db.get(Business, business_id)
    default_threshold = business.low_stock_default_threshold if business else 5.0
    products = list_products(db, business_id)
    suggestions: list[dict[str, Any]] = []

    for p in products:
        threshold = p.low_stock_threshold if p.low_stock_threshold is not None else default_threshold
        if p.quantity > threshold:
            continue

        sales_txs = list(
            db.scalars(
                select(InventoryTransaction).where(
                    InventoryTransaction.business_id == business_id,
                    InventoryTransaction.product_id == p.id,
                    InventoryTransaction.transaction_type == "sale",
                )
            )
        )
        total_sold = sum(abs(tx.quantity_change) for tx in sales_txs)
        target_level = max(threshold * 2.0, total_sold, 10.0)
        suggested_qty = round(max(target_level - p.quantity, threshold), 2)
        estimated_cost = round(suggested_qty * p.purchase_cost, 2)
        suggestions.append(
            {
                "product_id": p.id,
                "name": p.name,
                "current_quantity": p.quantity,
                "unit": p.unit,
                "threshold": threshold,
                "suggested_restock_quantity": suggested_qty,
                "estimated_purchase_cost": estimated_cost,
            }
        )
    return suggestions
