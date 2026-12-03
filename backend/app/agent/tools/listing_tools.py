"""Listing draft tools."""

from __future__ import annotations

import json
from typing import Any

from app.database import db_session
from app.services.listing_service import approve_listing_draft, create_listing_draft, list_product_listings


def _serialize_listing(item) -> dict[str, Any]:
    return {
        "id": item.id,
        "product_id": item.product_id,
        "marketplace": item.marketplace,
        "seo_title": item.seo_title,
        "description": item.description,
        "features": json.loads(item.features_json),
        "bullet_points": json.loads(item.bullet_points_json),
        "search_keywords": json.loads(item.search_keywords_json),
        "category_suggestion": item.category_suggestion,
        "attributes": json.loads(item.attributes_json),
        "status": item.status,
    }


def tool_create_listing_draft(
    business_id: int, product_id: int, marketplace: str, user_id: int | None = None, **kwargs: Any
) -> dict[str, Any]:
    with db_session() as db:
        listing = create_listing_draft(db, business_id, product_id, marketplace, user_id=user_id, **kwargs)
        return _serialize_listing(listing)


def tool_approve_listing_draft(business_id: int, listing_id: int, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        listing = approve_listing_draft(db, business_id, listing_id, user_id=user_id)
        return _serialize_listing(listing)


def tool_list_listings(business_id: int, product_id: int | None = None) -> list[dict[str, Any]]:
    with db_session() as db:
        return [_serialize_listing(x) for x in list_product_listings(db, business_id, product_id=product_id)]
