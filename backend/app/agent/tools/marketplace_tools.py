"""Marketplace connection and guidance tools."""

from __future__ import annotations

from typing import Any

from app.database import db_session
from app.services.marketplace_service import (
    connect_shopify,
    connect_woocommerce,
    get_marketplace_guide,
    list_marketplace_connections,
)


def tool_get_marketplace_guide(platform: str) -> dict[str, Any]:
    return get_marketplace_guide(platform)


def tool_list_marketplace_connections(business_id: int) -> list[dict[str, Any]]:
    with db_session() as db:
        return list_marketplace_connections(db, business_id)


def tool_connect_shopify(business_id: int, store_url: str, access_token: str, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        return connect_shopify(db, business_id, store_url, access_token, user_id=user_id)


def tool_connect_woocommerce(
    business_id: int,
    store_url: str,
    consumer_key: str,
    consumer_secret: str,
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        return connect_woocommerce(db, business_id, store_url, consumer_key, consumer_secret, user_id=user_id)
