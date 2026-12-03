"""Phase 7 & 8 tests: Marketplace verification, FastAPI routes, and Telegram 18-command wiring."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.api.routes.business import (
    add_product_endpoint,
    calculate_pricing_endpoint,
    create_business_endpoint,
    low_stock_endpoint,
)
from app.api.routes.google import google_status
from app.api.routes.health import health_check
from app.api.routes.instagram import instagram_status
from app.database import db_session
from app.integrations.marketplaces import shopify as shopify_mod
from app.integrations.marketplaces import woocommerce as woo_mod
from app.integrations.social import instagram as ig_mod
from app.integrations.telegram.bot import BotInstanceLock, build_telegram_app, configure_bot_logging
from app.integrations.telegram.formatting import format_for_telegram_html
from app.main import create_app
from app.models.marketing import SocialAccount
from app.schemas.business import BusinessCreate
from app.schemas.pricing import PricingInput
from app.schemas.product import ProductCreate
from app.services.business_service import create_business_complete, get_or_create_user_by_telegram
from app.services.marketing_service import create_social_post_draft


def test_marketplace_real_verification_only_on_200(monkeypatch):
    with db_session() as db:
        u = get_or_create_user_by_telegram(db, "tg_mktp_1")
        biz = create_business_complete(
            db,
            u.id,
            name="Deccan Crafts",
            owner_name="Meera",
            business_type="Handicrafts",
            city="Warangal",
            state="Telangana",
        )
        biz_id = biz.id

    bad_resp = MagicMock(status_code=401)
    monkeypatch.setattr(shopify_mod.httpx, "get", lambda *_a, **_kw: bad_resp)
    with db_session() as db:
        fail = shopify_mod.verify_and_connect_shopify(
            db, biz_id, store_url="deccan-crafts", admin_access_token="bad_token"
        )
        assert fail["connected"] is False

    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = {"shop": {"name": "Deccan Crafts Store"}}
    monkeypatch.setattr(shopify_mod.httpx, "get", lambda *_a, **_kw: ok_resp)
    with db_session() as db:
        ok = shopify_mod.verify_and_connect_shopify(
            db, biz_id, store_url="deccan-crafts", admin_access_token="shpat_valid"
        )
        assert ok["connected"] is True
        assert ok["shop_name"] == "Deccan Crafts Store"

    woo_ok = MagicMock(status_code=200)
    monkeypatch.setattr(woo_mod.httpx, "get", lambda *_a, **_kw: woo_ok)
    with db_session() as db:
        w_res = woo_mod.verify_and_connect_woocommerce(
            db, biz_id, store_url="https://deccancrafts.in", consumer_key="ck", consumer_secret="cs"
        )
        assert w_res["connected"] is True


def test_fastapi_endpoints():
    fastapi_app = create_app()
    paths = set(fastapi_app.openapi()["paths"].keys())
    assert {
        "/health",
        "/api/google/status",
        "/api/google/connect",
        "/api/google/callback",
        "/api/google/disconnect",
        "/api/instagram/status",
        "/api/instagram/connect",
        "/api/instagram/callback",
        "/api/instagram/disconnect",
        "/api/instagram/publish",
        "/api/businesses",
        "/api/businesses/{business_id}/products",
        "/api/businesses/{business_id}/inventory/low-stock",
        "/api/pricing/calculate",
        "/api/chat",
    }.issubset(paths)

    assert health_check()["status"] == "ok"

    with db_session() as db:
        biz = create_business_endpoint(
            BusinessCreate(
                name="Amaravati Sweets",
                owner_name="Prasad",
                business_type="Bakery & Sweets",
                city="Vijayawada",
                state="Andhra Pradesh",
            ),
            owner_telegram_id="api_owner_test",
            db=db,
        )
        biz_id = biz.id

        prod = add_product_endpoint(
            biz_id,
            ProductCreate(
                name="Kaju Katli",
                purchase_cost=400,
                selling_price=700,
                quantity=4,
                unit="kg",
            ),
            db=db,
        )
        assert prod.name == "Kaju Katli"

        low = low_stock_endpoint(biz_id, threshold=None, db=db)
        assert low["items"][0]["name"] == "Kaju Katli"

        g_stat = google_status(business_id=biz_id, db=db)
        assert g_stat["connected"] is False

    pricing = calculate_pricing_endpoint(
        PricingInput(purchase_cost=400, packaging_cost=20, selling_price=700)
    )
    assert pricing.estimated_net_profit == 280.0


def test_telegram_app_registers_all_18_commands():
    tg_app = build_telegram_app()
    cmd_names = set()
    for handler in tg_app.handlers[0]:
        if hasattr(handler, "commands"):
            cmd_names.update(handler.commands)
    expected_18 = {
        "start",
        "help",
        "business",
        "products",
        "addproduct",
        "inventory",
        "listing",
        "pricing",
        "marketing",
        "campaign",
        "instagram",
        "google",
        "drive",
        "sheets",
        "gmail",
        "calendar",
        "connections",
        "status",
        "reset",
    }
    assert expected_18.issubset(cmd_names)


def test_bot_single_instance_lock_and_log_suppression(tmp_path):
    import logging

    configure_bot_logging()
    assert logging.getLogger("httpx").level == logging.WARNING

    lock_file = tmp_path / ".telegram_bot.lock"
    lock1 = BotInstanceLock(lock_file)
    lock2 = BotInstanceLock(lock_file)
    lock1.acquire()
    try:
        with pytest.raises(RuntimeError, match="already running"):
            lock2.acquire()
    finally:
        lock1.release()

    lock2.acquire()
    lock2.release()


def test_telegram_html_formatting():
    raw = "### Business Summary\n- **Store:** Sri Sai & Sons\n- *Price:* ₹120 < ₹150\n`SKU-01`"
    html_out = format_for_telegram_html(raw)
    assert "<b>Business Summary</b>" in html_out
    assert "• <b>Store:</b> Sri Sai &amp; Sons" in html_out
    assert "• <b>Price:</b> ₹120 &lt; ₹150" in html_out
    assert "<code>SKU-01</code>" in html_out


def test_instagram_oauth_encryption_and_approval_gated_publish(monkeypatch):
    monkeypatch.setenv("META_APP_ID", "meta-app-123")
    monkeypatch.setenv("META_APP_SECRET", "meta-secret-xyz")
    import app.config as cfg

    cfg.get_settings.cache_clear()

    with db_session() as db:
        u = get_or_create_user_by_telegram(db, "tg_ig_1")
        biz = create_business_complete(
            db,
            u.id,
            name="Kaveri Boutique",
            owner_name="Divya",
            business_type="Clothing",
            city="Hyderabad",
            state="Telangana",
        )
        post = create_social_post_draft(
            db,
            biz.id,
            platform="instagram",
            language="en",
            content="New festive saree collection!",
            user_id=u.id,
        )
        user_id, biz_id, post_id = u.id, biz.id, post.id

    auth_url = ig_mod.build_instagram_auth_url(biz_id, user_id)
    assert "facebook.com" in auth_url and "instagram_content_publish" in auth_url
    state_val = auth_url.split("state=")[1].split("&")[0]
    from urllib.parse import unquote

    state_decoded = unquote(state_val)

    def _mock_get(url, params=None, timeout=12.0):
        resp = MagicMock(status_code=200)
        if url.endswith("/oauth/access_token"):
            if params and params.get("grant_type") == "fb_exchange_token":
                resp.json.return_value = {"access_token": "long_lived_ig_token"}
            else:
                resp.json.return_value = {"access_token": "short_ig_token"}
        elif url.endswith("/me/accounts"):
            resp.json.return_value = {
                "data": [
                    {
                        "id": "page_1",
                        "name": "Kaveri Boutique Page",
                        "instagram_business_account": {"id": "ig_17841", "username": "kaveriboutique"},
                    }
                ]
            }
        return resp

    def _mock_post(url, data=None, timeout=15.0):
        resp = MagicMock(status_code=200)
        if url.endswith("/media"):
            resp.json.return_value = {"id": "creation_900"}
        elif url.endswith("/media_publish"):
            resp.json.return_value = {"id": "media_901"}
        return resp

    monkeypatch.setattr(ig_mod.httpx, "get", _mock_get)
    monkeypatch.setattr(ig_mod.httpx, "post", _mock_post)

    with db_session() as db:
        acc = ig_mod.exchange_code_and_connect_instagram(db, code="auth_code_1", state=state_decoded)
        assert acc.encrypted_access_token != "long_lived_ig_token"

        stat = instagram_status(business_id=biz_id, db=db)
        assert stat["connected"] is True
        assert stat["username"] == "kaveriboutique"
        assert "token" not in str(stat).lower()

        with pytest.raises(PermissionError):
            ig_mod.publish_instagram_post(
                db, biz_id, post_id, image_url="https://example.com/saree.jpg", approved=False
            )

        pub = ig_mod.publish_instagram_post(
            db, biz_id, post_id, image_url="https://example.com/saree.jpg", approved=True, user_id=user_id
        )
        assert pub["published"] is True
        assert pub["ig_media_id"] == "media_901"

        ig_mod.disconnect_instagram_account(db, biz_id, user_id=user_id)
        assert ig_mod.get_instagram_connection_status(db, biz_id)["connected"] is False
