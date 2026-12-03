"""Marketplace product listing draft service grounded strictly in stored product data."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product, ProductListing
from app.models.user import Business
from app.services.audit_service import log_audit
from app.services.product_service import get_product

SUPPORTED_LISTING_MARKETPLACES = {"amazon", "flipkart", "shopify", "woocommerce"}


def create_listing_draft(
    db: Session,
    business_id: int,
    product_id: int,
    marketplace: str,
    *,
    seo_title: str | None = None,
    description: str | None = None,
    features: list[str] | None = None,
    bullet_points: list[str] | None = None,
    search_keywords: list[str] | None = None,
    category_suggestion: str | None = None,
    attributes: dict[str, Any] | None = None,
    user_id: int | None = None,
) -> ProductListing:
    """Create and persist a marketplace listing draft from actual product fields."""
    mkt = marketplace.strip().lower()
    if mkt not in SUPPORTED_LISTING_MARKETPLACES:
        raise ValueError(
            f"Unsupported listing marketplace '{marketplace}'. Choose from: {', '.join(sorted(SUPPORTED_LISTING_MARKETPLACES))}."
        )

    product = get_product(db, business_id, product_id=product_id)
    if not product:
        raise ValueError(f"Product {product_id} not found for business {business_id}.")

    business = db.get(Business, business_id)
    currency = business.currency if business else "INR"

    base_brand = f"{product.brand} " if product.brand else ""
    computed_title = seo_title or f"{base_brand}{product.name} ({product.unit})".strip()
    if product.category and product.category.lower() not in computed_title.lower():
        computed_title = f"{computed_title} - {product.category}"

    desc_parts = [
        product.description or f"{product.name} offered by {business.name if business and business.name else 'our store'}."
    ]
    if product.brand:
        desc_parts.append(f"Brand: {product.brand}.")
    desc_parts.append(f"Unit Pack: {product.unit}.")
    desc_parts.append(f"Listed Price: {currency} {product.selling_price:.2f}.")
    if product.hsn_code:
        desc_parts.append(f"HSN Code: {product.hsn_code}.")
    computed_desc = description or " ".join(desc_parts)

    computed_features = features or [
        f"Product Name: {product.name}",
        f"Unit: {product.unit}",
        *([f"Brand: {product.brand}"] if product.brand else []),
        *([f"Category: {product.category}"] if product.category else []),
        *([f"SKU: {product.sku}"] if product.sku else []),
    ]

    computed_bullets = bullet_points or [
        f"Available from {business.name if business and business.name else 'Verified Seller'} ({business.city or 'India'})",
        f"Standard Pack Unit: {product.unit}",
        f"Price: {currency} {product.selling_price:.2f}",
        *([f"Category: {product.category}"] if product.category else []),
        *([f"GST Rate: {product.gst_rate}%"] if product.gst_rate is not None else []),
    ]

    kw_set = [product.name.lower()]
    if product.brand:
        kw_set.append(product.brand.lower())
    if product.category:
        kw_set.append(product.category.lower())
    kw_set.append(f"buy {product.name.lower()} online")
    computed_keywords = search_keywords or list(dict.fromkeys(kw_set))

    computed_category = category_suggestion or product.category or "General Merchandise"
    computed_attrs = attributes or {
        "marketplace": mkt,
        "sku": product.sku,
        "brand": product.brand,
        "unit": product.unit,
        "price": product.selling_price,
        "currency": currency,
        "hsn_code": product.hsn_code,
        "gst_rate": product.gst_rate,
        "stock_available": product.quantity,
    }

    listing = ProductListing(
        business_id=business_id,
        product_id=product.id,
        marketplace=mkt,
        seo_title=computed_title[:500],
        description=computed_desc,
        features_json=json.dumps(computed_features, ensure_ascii=False),
        bullet_points_json=json.dumps(computed_bullets, ensure_ascii=False),
        search_keywords_json=json.dumps(computed_keywords, ensure_ascii=False),
        category_suggestion=computed_category,
        attributes_json=json.dumps(computed_attrs, ensure_ascii=False),
        status="draft",
    )
    db.add(listing)
    db.flush()

    log_audit(
        db,
        action="listing_draft_created",
        entity_type="product_listing",
        entity_id=listing.id,
        business_id=business_id,
        user_id=user_id,
        details={"product_id": product.id, "marketplace": mkt},
    )
    db.flush()
    return listing


def approve_listing_draft(
    db: Session,
    business_id: int,
    listing_id: int,
    *,
    user_id: int | None = None,
) -> ProductListing:
    """Mark a draft listing as approved by the business owner."""
    listing = db.scalar(
        select(ProductListing).where(
            ProductListing.id == listing_id,
            ProductListing.business_id == business_id,
        )
    )
    if not listing:
        raise ValueError(f"Listing {listing_id} not found for business {business_id}.")
    listing.status = "approved"
    log_audit(
        db,
        action="listing_approved",
        entity_type="product_listing",
        entity_id=listing.id,
        business_id=business_id,
        user_id=user_id,
        details={"marketplace": listing.marketplace},
    )
    db.flush()
    return listing


def list_product_listings(
    db: Session,
    business_id: int,
    *,
    product_id: int | None = None,
    marketplace: str | None = None,
) -> list[ProductListing]:
    """List saved listing drafts for a business."""
    stmt = select(ProductListing).where(ProductListing.business_id == business_id)
    if product_id is not None:
        stmt = stmt.where(ProductListing.product_id == product_id)
    if marketplace:
        stmt = stmt.where(ProductListing.marketplace == marketplace.strip().lower())
    return list(db.scalars(stmt.order_by(ProductListing.created_at.desc())))
