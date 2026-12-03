"""Product catalog CRUD, search, and CSV/Excel import/export services."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.product import InventoryTransaction, Product
from app.schemas.product import ProductCreate, ProductUpdate
from app.services.audit_service import log_audit


def add_product(
    db: Session,
    business_id: int,
    data: ProductCreate | dict[str, Any],
    *,
    user_id: int | None = None,
) -> Product:
    """Validate and create a new product, recording initial stock in InventoryTransaction."""
    validated = data if isinstance(data, ProductCreate) else ProductCreate(**data)

    if validated.sku:
        existing_sku = db.scalar(
            select(Product).where(
                Product.business_id == business_id,
                Product.sku == validated.sku,
                Product.is_active.is_(True),
            )
        )
        if existing_sku:
            raise ValueError(f"A product with SKU '{validated.sku}' already exists.")

    product = Product(
        business_id=business_id,
        name=validated.name.strip(),
        description=validated.description,
        sku=validated.sku.strip() if validated.sku else None,
        category=validated.category.strip() if validated.category else None,
        purchase_cost=float(validated.purchase_cost),
        selling_price=float(validated.selling_price),
        quantity=float(validated.quantity),
        unit=validated.unit.strip(),
        low_stock_threshold=validated.low_stock_threshold,
        brand=validated.brand.strip() if validated.brand else None,
        image_url=validated.image_url,
        gst_rate=validated.gst_rate,
        hsn_code=validated.hsn_code.strip() if validated.hsn_code else None,
        is_active=True,
    )
    db.add(product)
    db.flush()

    if product.quantity > 0:
        db.add(
            InventoryTransaction(
                business_id=business_id,
                product_id=product.id,
                transaction_type="initial",
                quantity_change=product.quantity,
                previous_quantity=0.0,
                new_quantity=product.quantity,
                reason="Initial product stock",
                performed_by_user_id=user_id,
            )
        )

    log_audit(
        db,
        action="product_added",
        entity_type="product",
        entity_id=product.id,
        business_id=business_id,
        user_id=user_id,
        details={"name": product.name, "quantity": product.quantity, "unit": product.unit},
    )
    db.flush()
    return product


def get_product(
    db: Session,
    business_id: int,
    *,
    product_id: int | None = None,
    name: str | None = None,
    sku: str | None = None,
) -> Product | None:
    """Retrieve a single active product isolated by business_id."""
    stmt = select(Product).where(Product.business_id == business_id, Product.is_active.is_(True))
    if product_id is not None:
        return db.scalar(stmt.where(Product.id == product_id))
    if sku:
        found = db.scalar(stmt.where(Product.sku.ilike(sku.strip())))
        if found:
            return found
    if name:
        clean = name.strip()
        exact = db.scalar(stmt.where(Product.name.ilike(clean)))
        if exact:
            return exact
        return db.scalar(stmt.where(Product.name.ilike(f"%{clean}%")))
    return None


def list_products(
    db: Session,
    business_id: int,
    *,
    category: str | None = None,
    max_price: float | None = None,
    min_price: float | None = None,
    max_stock: float | None = None,
) -> list[Product]:
    """List active products for a business with optional filters."""
    stmt = select(Product).where(Product.business_id == business_id, Product.is_active.is_(True))
    if category:
        stmt = stmt.where(Product.category.ilike(f"%{category.strip()}%"))
    if max_price is not None:
        stmt = stmt.where(Product.selling_price <= max_price)
    if min_price is not None:
        stmt = stmt.where(Product.selling_price >= min_price)
    if max_stock is not None:
        stmt = stmt.where(Product.quantity <= max_stock)
    stmt = stmt.order_by(Product.name.asc())
    return list(db.scalars(stmt))


def search_products(
    db: Session,
    business_id: int,
    *,
    query: str | None = None,
    max_price: float | None = None,
    min_price: float | None = None,
    max_stock: float | None = None,
) -> list[Product]:
    """Search products by text query and numeric price/stock criteria."""
    stmt = select(Product).where(Product.business_id == business_id, Product.is_active.is_(True))
    if query:
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Product.name.ilike(pattern),
                Product.description.ilike(pattern),
                Product.sku.ilike(pattern),
                Product.category.ilike(pattern),
                Product.brand.ilike(pattern),
            )
        )
    if max_price is not None:
        stmt = stmt.where(Product.selling_price <= max_price)
    if min_price is not None:
        stmt = stmt.where(Product.selling_price >= min_price)
    if max_stock is not None:
        stmt = stmt.where(Product.quantity <= max_stock)
    stmt = stmt.order_by(Product.name.asc())
    return list(db.scalars(stmt))


def update_product(
    db: Session,
    business_id: int,
    product_id: int,
    updates: ProductUpdate | dict[str, Any],
    *,
    user_id: int | None = None,
) -> Product:
    """Update product fields with Pydantic validation."""
    product = get_product(db, business_id, product_id=product_id)
    if not product:
        raise ValueError(f"Product {product_id} not found for business {business_id}.")

    validated = updates if isinstance(updates, ProductUpdate) else ProductUpdate(**updates)
    payload = validated.model_dump(exclude_unset=True)
    for field, val in payload.items():
        if isinstance(val, str):
            val = val.strip()
        setattr(product, field, val)

    log_audit(
        db,
        action="product_updated",
        entity_type="product",
        entity_id=product.id,
        business_id=business_id,
        user_id=user_id,
        details=payload,
    )
    db.flush()
    return product


def delete_product(
    db: Session,
    business_id: int,
    product_id: int,
    *,
    user_id: int | None = None,
) -> Product:
    """Soft-delete a product while preserving inventory transaction audit history."""
    product = get_product(db, business_id, product_id=product_id)
    if not product:
        raise ValueError(f"Product {product_id} not found for business {business_id}.")

    product.is_active = False
    log_audit(
        db,
        action="product_deleted",
        entity_type="product",
        entity_id=product.id,
        business_id=business_id,
        user_id=user_id,
        details={"name": product.name},
    )
    db.flush()
    return product


def update_product_stock(
    db: Session,
    business_id: int,
    product_id: int,
    quantity_change: float,
    *,
    transaction_type: str = "adjustment",
    reason: str = "Stock update",
    user_id: int | None = None,
) -> tuple[Product, InventoryTransaction]:
    """Modify product stock and always create an InventoryTransaction record."""
    product = get_product(db, business_id, product_id=product_id)
    if not product:
        raise ValueError(f"Product {product_id} not found for business {business_id}.")

    previous_qty = float(product.quantity)
    new_qty = round(previous_qty + float(quantity_change), 4)
    if new_qty < 0:
        raise ValueError(
            f"Insufficient stock for '{product.name}': current {previous_qty} {product.unit}, requested change {quantity_change}."
        )

    product.quantity = new_qty
    tx = InventoryTransaction(
        business_id=business_id,
        product_id=product.id,
        transaction_type=transaction_type,
        quantity_change=float(quantity_change),
        previous_quantity=previous_qty,
        new_quantity=new_qty,
        reason=reason,
        performed_by_user_id=user_id,
    )
    db.add(tx)
    log_audit(
        db,
        action="stock_updated",
        entity_type="product",
        entity_id=product.id,
        business_id=business_id,
        user_id=user_id,
        details={
            "transaction_type": transaction_type,
            "quantity_change": quantity_change,
            "previous_quantity": previous_qty,
            "new_quantity": new_qty,
            "reason": reason,
        },
    )
    db.flush()
    return product, tx


def export_products_csv(
    db: Session,
    business_id: int,
    *,
    output_path: str | Path | None = None,
    file_format: str = "csv",
) -> Path:
    """Export active products for a business to CSV or Excel (.xlsx)."""
    products = list_products(db, business_id)
    rows = [
        {
            "product_id": p.id,
            "name": p.name,
            "sku": p.sku or "",
            "category": p.category or "",
            "brand": p.brand or "",
            "description": p.description or "",
            "purchase_cost": p.purchase_cost,
            "selling_price": p.selling_price,
            "quantity": p.quantity,
            "unit": p.unit,
            "low_stock_threshold": p.low_stock_threshold if p.low_stock_threshold is not None else "",
            "gst_rate": p.gst_rate if p.gst_rate is not None else "",
            "hsn_code": p.hsn_code or "",
        }
        for p in products
    ]
    df = pd.DataFrame(
        rows,
        columns=[
            "product_id",
            "name",
            "sku",
            "category",
            "brand",
            "description",
            "purchase_cost",
            "selling_price",
            "quantity",
            "unit",
            "low_stock_threshold",
            "gst_rate",
            "hsn_code",
        ],
    )

    ext = "xlsx" if file_format.lower() in {"xlsx", "excel"} else "csv"
    if output_path is None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_path = get_settings().export_dir / f"products_biz_{business_id}_{ts}.{ext}"
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    if ext == "xlsx":
        df.to_excel(target, index=False, engine="openpyxl")
    else:
        df.to_csv(target, index=False)
    return target


def _safe_float(val: Any, default: float | None = 0.0) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)) or str(val).strip() == "":
        return default
    return float(val)


def _safe_str(val: Any) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    return s if s else None


def import_products_csv(
    db: Session,
    business_id: int,
    file_path: str | Path,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Validate and import products from CSV or Excel (.xlsx/.xls) without silent duplicates."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Import file not found: {path}")

    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(path, engine="openpyxl" if suffix == ".xlsx" else None)
    else:
        df = pd.read_csv(path)

    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    if "name" not in df.columns and "product_name" in df.columns:
        df = df.rename(columns={"product_name": "name"})

    if "name" not in df.columns:
        raise ValueError("Spreadsheet must contain a 'name' (or 'product_name') column.")

    created = 0
    updated = 0
    errors: list[str] = []

    for idx, row in df.iterrows():
        row_num = int(idx) + 2
        name = _safe_str(row.get("name"))
        if not name:
            errors.append(f"Row {row_num}: missing product name.")
            continue

        try:
            sku = _safe_str(row.get("sku"))
            purchase_cost = _safe_float(row.get("purchase_cost", row.get("purchase_price")), 0.0) or 0.0
            selling_price = _safe_float(row.get("selling_price", row.get("price")), 0.0) or 0.0
            quantity = _safe_float(row.get("quantity", row.get("stock")), 0.0) or 0.0
            unit = _safe_str(row.get("unit")) or "pcs"
            category = _safe_str(row.get("category"))
            brand = _safe_str(row.get("brand"))
            description = _safe_str(row.get("description"))
            low_stock_threshold = _safe_float(row.get("low_stock_threshold"), None)
            gst_rate = _safe_float(row.get("gst_rate"), None)
            hsn_code = _safe_str(row.get("hsn_code"))

            existing = None
            if sku:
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
                        "description": description,
                        "low_stock_threshold": low_stock_threshold,
                        "gst_rate": gst_rate,
                        "hsn_code": hsn_code,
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
                        reason=f"Imported from {path.name}",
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
                        description=description,
                        purchase_cost=purchase_cost,
                        selling_price=selling_price,
                        quantity=quantity,
                        unit=unit,
                        low_stock_threshold=low_stock_threshold,
                        gst_rate=gst_rate,
                        hsn_code=hsn_code,
                    ),
                    user_id=user_id,
                )
                created += 1
        except Exception as exc:
            errors.append(f"Row {row_num} ({name}): {exc}")

    return {"created": created, "updated": updated, "errors": errors, "total_rows": len(df)}
