"""Marketplace onboarding guides and verified connection helpers."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.marketplaces.shopify import verify_and_connect_shopify
from app.integrations.marketplaces.woocommerce import verify_and_connect_woocommerce
from app.models.integrations import MarketplaceConnection

MARKETPLACE_GUIDES: dict[str, dict[str, Any]] = {
    "shopify": {
        "name": "Shopify",
        "api_supported": True,
        "steps": [
            "1. Sign up at shopify.com and create your store.",
            "2. In Shopify Admin -> Settings -> Apps and sales channels -> Develop apps, create a custom app.",
            "3. Enable Admin API scopes (read_products, write_products, read_inventory, write_inventory) and install the app.",
            "4. Copy your store URL (e.g. yourstore.myshopify.com) and Admin API access token and connect via MarketPilot API/Telegram.",
        ],
    },
    "woocommerce": {
        "name": "WooCommerce",
        "api_supported": True,
        "steps": [
            "1. Set up WordPress with the WooCommerce plugin enabled.",
            "2. Go to WooCommerce -> Settings -> Advanced -> REST API -> Add key.",
            "3. Grant Read/Write permissions and generate your Consumer Key and Consumer Secret.",
            "4. Provide your store URL, Consumer Key, and Consumer Secret to verify and connect.",
        ],
    },
    "amazon": {
        "name": "Amazon Seller Central (India)",
        "api_supported": False,
        "steps": [
            "1. Register at sell.amazon.in with GSTIN (for taxable goods), PAN, bank account, and business address.",
            "2. Complete video/document KYC verification and set up shipping preferences (Easy Ship / FBA / Self-Ship).",
            "3. For API sync, apply for Amazon Selling Partner API (SP-API) developer approval.",
            "4. Meanwhile, MarketPilot can generate Amazon-ready SEO listing drafts and CSV catalogs for you.",
        ],
    },
    "flipkart": {
        "name": "Flipkart Seller Hub",
        "api_supported": False,
        "steps": [
            "1. Register at seller.flipkart.com with your mobile, email, GSTIN, PAN, and bank details.",
            "2. Complete pickup address and brand/trademark authorization if applicable.",
            "3. Use MarketPilot's listing generator to draft Flipkart titles, bullet points, and HSN/GST details.",
        ],
    },
    "ondc": {
        "name": "ONDC (Open Network for Digital Commerce)",
        "api_supported": False,
        "steps": [
            "1. Choose an ONDC-compliant Seller Network Participant (e.g., Mystore, SellerApp, Shiprocket ONDC, eSamudaay).",
            "2. Complete seller KYC, catalog upload, and delivery/logistics preferences inside your Seller NP dashboard.",
            "3. Use MarketPilot to maintain your master catalog and export CSV/Excel feeds.",
        ],
    },
    "zomato": {
        "name": "Zomato Partner",
        "api_supported": False,
        "steps": [
            "1. Register at zomato.com/partner-with-us with FSSAI license, GST/PAN, bank details, and restaurant menu.",
            "2. Complete FSSAI and menu verification with Zomato onboarding support.",
            "3. MarketPilot can help manage your menu items, food costing, and promotional WhatsApp/Instagram posts.",
        ],
    },
    "swiggy": {
        "name": "Swiggy Partner",
        "api_supported": False,
        "steps": [
            "1. Register at partner.swiggy.com with FSSAI certificate, PAN, GST (if applicable), and bank account.",
            "2. Upload menu prices and packaging charges (use MarketPilot's pricing calculator to protect margins).",
            "3. MarketPilot keeps your catalog and marketing drafts ready while Swiggy completes onboarding.",
        ],
    },
}


def get_marketplace_guide(platform: str) -> dict[str, Any]:
    key = platform.strip().lower()
    if key not in MARKETPLACE_GUIDES:
        return {
            "supported_guides": list(MARKETPLACE_GUIDES.keys()),
            "message": f"Guide not found for '{platform}'. Available guides: {', '.join(MARKETPLACE_GUIDES.keys())}.",
        }
    return MARKETPLACE_GUIDES[key]


def list_marketplace_connections(db: Session, business_id: int) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(select(MarketplaceConnection).where(MarketplaceConnection.business_id == business_id))
    )
    return [
        {
            "id": r.id,
            "marketplace": r.marketplace,
            "store_url": r.store_url,
            "account_label": r.account_label,
            "connection_status": r.connection_status,
            "verified": r.connection_status == "verified",
            "last_verified_at": r.last_verified_at.isoformat() if r.last_verified_at else None,
            "error_message": r.error_message,
        }
        for r in rows
    ]


def connect_shopify(db: Session, business_id: int, store_url: str, access_token: str, user_id: int | None = None):
    return verify_and_connect_shopify(
        db, business_id, store_url=store_url, admin_access_token=access_token, user_id=user_id
    )


def connect_woocommerce(
    db: Session,
    business_id: int,
    store_url: str,
    consumer_key: str,
    consumer_secret: str,
    user_id: int | None = None,
):
    return verify_and_connect_woocommerce(
        db,
        business_id,
        store_url=store_url,
        consumer_key=consumer_key,
        consumer_secret=consumer_secret,
        user_id=user_id,
    )
