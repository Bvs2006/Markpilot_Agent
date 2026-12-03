"""WooCommerce REST API verification and connection management."""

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


def verify_and_connect_woocommerce(
    db: Session,
    business_id: int,
    *,
    store_url: str,
    consumer_key: str,
    consumer_secret: str,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Verify WooCommerce REST API credentials before marking the connection verified."""
    clean_url = store_url.strip().rstrip("/")
    if not clean_url.startswith(("http://", "https://")):
        clean_url = f"https://{clean_url}"
    endpoint = f"{clean_url}/wp-json/wc/v3/products"

    conn = db.scalar(
        select(MarketplaceConnection).where(
            MarketplaceConnection.business_id == business_id,
            MarketplaceConnection.marketplace == "woocommerce",
        )
    )
    if not conn:
        conn = MarketplaceConnection(business_id=business_id, marketplace="woocommerce")
        db.add(conn)

    conn.store_url = clean_url
    try:
        resp = httpx.get(
            endpoint,
            params={"per_page": 1},
            auth=(consumer_key, consumer_secret),
            timeout=10.0,
        )
        if resp.status_code == 200:
            conn.account_label = clean_url
            conn.encrypted_credentials = encrypt_secret(
                json.dumps({"consumer_key": consumer_key, "consumer_secret": consumer_secret})
            )
            conn.connection_status = "verified"
            conn.last_verified_at = datetime.now(timezone.utc)
            conn.error_message = None
            log_audit(
                db,
                action="woocommerce_verified",
                entity_type="marketplace_connection",
                entity_id=conn.id,
                business_id=business_id,
                user_id=user_id,
                details={"store_url": clean_url},
            )
            db.flush()
            return {"connected": True, "marketplace": "woocommerce", "store_url": clean_url}

        conn.connection_status = "error"
        conn.error_message = f"WooCommerce verification failed (HTTP {resp.status_code})."
        db.flush()
        return {"connected": False, "marketplace": "woocommerce", "error": conn.error_message}
    except Exception as exc:
        conn.connection_status = "error"
        conn.error_message = f"Could not reach WooCommerce store: {exc}"
        db.flush()
        return {"connected": False, "marketplace": "woocommerce", "error": conn.error_message}
