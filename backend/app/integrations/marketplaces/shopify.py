"""Shopify Admin API verification and connection management."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.integrations import MarketplaceConnection
from app.services.audit_service import log_audit
from app.utils.crypto import encrypt_secret


def normalize_shopify_domain(store_url: str) -> str:
    clean = store_url.strip().lower().replace("https://", "").replace("http://", "").rstrip("/")
    if "." not in clean:
        clean = f"{clean}.myshopify.com"
    return clean


def verify_and_connect_shopify(
    db: Session,
    business_id: int,
    *,
    store_url: str,
    admin_access_token: str,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Verify Shopify store credentials against the Shopify Admin API before marking connected."""
    domain = normalize_shopify_domain(store_url)
    endpoint = f"https://{domain}/admin/api/2024-10/shop.json"

    conn = db.scalar(
        select(MarketplaceConnection).where(
            MarketplaceConnection.business_id == business_id,
            MarketplaceConnection.marketplace == "shopify",
        )
    )
    if not conn:
        conn = MarketplaceConnection(business_id=business_id, marketplace="shopify")
        db.add(conn)

    conn.store_url = f"https://{domain}"
    try:
        resp = httpx.get(
            endpoint,
            headers={"X-Shopify-Access-Token": admin_access_token, "Accept": "application/json"},
            timeout=10.0,
        )
        if resp.status_code == 200:
            shop_data = resp.json().get("shop", {})
            conn.account_label = shop_data.get("name", domain)
            conn.encrypted_credentials = encrypt_secret(json.dumps({"access_token": admin_access_token}))
            conn.connection_status = "verified"
            conn.last_verified_at = datetime.now(timezone.utc)
            conn.error_message = None
            log_audit(
                db,
                action="shopify_verified",
                entity_type="marketplace_connection",
                entity_id=conn.id,
                business_id=business_id,
                user_id=user_id,
                details={"domain": domain, "shop_name": conn.account_label},
            )
            db.flush()
            return {"connected": True, "marketplace": "shopify", "shop_name": conn.account_label, "store_url": conn.store_url}

        conn.connection_status = "error"
        conn.error_message = f"Shopify verification failed (HTTP {resp.status_code})."
        db.flush()
        return {"connected": False, "marketplace": "shopify", "error": conn.error_message}
    except Exception as exc:
        conn.connection_status = "error"
        conn.error_message = f"Could not reach Shopify store: {exc}"
        db.flush()
        return {"connected": False, "marketplace": "shopify", "error": conn.error_message}
