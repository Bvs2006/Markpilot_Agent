"""Phase 3 & 5 tests: Deterministic pricing, grounded listings, and multilingual marketing drafts."""

from __future__ import annotations

from app.agent.graph import invoke_agent
from app.database import db_session
from app.schemas.pricing import PricingInput
from app.schemas.product import ProductCreate
from app.services.business_service import create_business_complete, get_or_create_user_by_telegram
from app.services.listing_service import list_product_listings
from app.services.marketing_service import list_social_posts
from app.services.pricing_service import calculate_pricing
from app.services.product_service import add_product


def test_deterministic_pricing_math():
    res = calculate_pricing(
        PricingInput(
            purchase_cost=100.0,
            packaging_cost=10.0,
            shipping_cost=40.0,
            marketplace_fee_percent=10.0,
            other_expenses=5.0,
            selling_price=250.0,
            desired_margin_percent=25.0,
        )
    )
    # fixed = 100 + 10 + 40 + 5 = 155; fee = 250 * 0.10 = 25; total_cost = 180
    assert res.total_cost == 180.0
    assert res.marketplace_fee_total == 25.0
    assert res.gross_profit == 150.0
    assert res.estimated_net_profit == 70.0
    assert res.profit_margin_percent == 28.0
    assert res.break_even_price == round(155.0 / 0.90, 2)
    assert res.suggested_selling_price == round(155.0 / 0.65, 2)


def test_listing_and_marketing_drafts_require_approval():
    with db_session() as db:
        u = get_or_create_user_by_telegram(db, "tg_mkt_1")
        biz = create_business_complete(
            db,
            u.id,
            name="Godavari Pickles",
            owner_name="Lakshmi",
            business_type="Food Manufacturer",
            city="Rajahmundry",
            state="Andhra Pradesh",
        )
        add_product(
            db,
            biz.id,
            ProductCreate(
                name="Avakaya Mango Pickle",
                brand="Godavari Homemade",
                category="Pickles",
                purchase_cost=120.0,
                selling_price=240.0,
                quantity=25.0,
                unit="jar",
                hsn_code="2001",
            ),
            user_id=u.id,
        )
        user_id, biz_id = u.id, biz.id

    tid = "thread-mkt-1"
    r1 = invoke_agent(
        "Create Amazon listing for Avakaya Mango Pickle",
        thread_id=tid,
        user_id=user_id,
        business_id=biz_id,
    )
    assert r1["intent"] == "listing"
    assert r1["pending_action"]["type"] == "approve_listing"

    r2 = invoke_agent("Yes", thread_id=tid, user_id=user_id, business_id=biz_id)
    assert "approved" in r2["reply"].lower()
    with db_session() as db:
        listings = list_product_listings(db, biz_id)
        assert len(listings) == 1
        assert listings[0].status == "approved"

    r3 = invoke_agent(
        "Create Instagram promotion in Telugu",
        thread_id=tid,
        user_id=user_id,
        business_id=biz_id,
    )
    assert r3["intent"] == "marketing"
    assert r3["selected_language"] == "te"
    assert r3["pending_action"]["type"] == "approve_social_post"
    with db_session() as db:
        posts = list_social_posts(db, biz_id)
        assert len(posts) == 1
        assert posts[0].status == "draft"
        assert posts[0].language == "te"
