"""Marketing content & campaign draft service supporting English, Telugu, and Hindi."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.marketing import MarketingCampaign, SocialPost
from app.models.user import Business
from app.services.audit_service import log_audit
from app.services.business_service import normalize_language
from app.services.product_service import get_product

SUPPORTED_PLATFORMS = {"instagram", "facebook", "whatsapp", "youtube", "linkedin"}


def _default_hashtags(business_name: str, product_name: str | None, city: str | None, platform: str) -> list[str]:
    tags = ["#MarketPilot", "#SupportLocal", "#IndianBusiness"]
    if business_name:
        clean = "".join(ch for ch in business_name if ch.isalnum())
        if clean:
            tags.append(f"#{clean}")
    if product_name:
        clean_p = "".join(ch for ch in product_name if ch.isalnum())
        if clean_p:
            tags.append(f"#{clean_p}")
    if city:
        clean_c = "".join(ch for ch in city if ch.isalnum())
        if clean_c:
            tags.append(f"#{clean_c}")
    if platform == "whatsapp":
        return tags[:3]
    return list(dict.fromkeys(tags))


def create_social_post_draft(
    db: Session,
    business_id: int,
    *,
    platform: str = "instagram",
    language: str = "en",
    audience: str | None = None,
    tone: str = "friendly",
    content: str | None = None,
    hashtags: list[str] | None = None,
    poster_concept: str | None = None,
    product_id: int | None = None,
    campaign_id: int | None = None,
    occasion: str | None = None,
    user_id: int | None = None,
) -> SocialPost:
    """Create and persist a marketing post draft; requires approval before publishing."""
    plat = platform.strip().lower()
    if plat not in SUPPORTED_PLATFORMS:
        plat = "instagram"
    lang = normalize_language(language)

    business = db.get(Business, business_id)
    if not business:
        raise ValueError(f"Business {business_id} not found.")

    product = get_product(db, business_id, product_id=product_id) if product_id else None
    biz_name = business.name or "Our Store"
    city = business.city or ""
    prod_text = f"{product.name} ({business.currency} {product.selling_price:.2f}/{product.unit})" if product else "our latest products"
    occasion_text = f" - {occasion}" if occasion else ""

    if not content:
        if lang == "te":
            content = (
                f"{biz_name}{occasion_text} నుండి ప్రత్యేక ఆఫర్! "
                f"మా వద్ద నాణ్యమైన {prod_text} అందుబాటులో ఉంది. "
                f"ఈ రోజే ఆర్డర్ చేయండి లేదా మా స్టోర్ ({city or 'మీ నగరం'}) ను సందర్శించండి!"
            )
        elif lang == "hi":
            content = (
                f"{biz_name}{occasion_text} की ओर से खास पेशकश! "
                f"हमारे यहाँ ताज़ा और बेहतरीन {prod_text} उपलब्ध है। "
                f"आज ही ऑर्डर करें या हमारी दुकान ({city or 'आपके शहर'}) पर पधारें!"
            )
        else:
            content = (
                f"Fresh from {biz_name}{occasion_text}! "
                f"Explore {prod_text} crafted for {audience or 'our valued customers'}. "
                f"Message us today or visit us in {city or 'town'} to order!"
            )

    computed_tags = hashtags or _default_hashtags(biz_name, product.name if product else None, city, plat)
    computed_poster = poster_concept or (
        f"Visual Poster Concept ({lang.upper()}): Clean showcase of {product.name if product else biz_name} "
        f"with warm Indian retail colors, clear price badge"
        + (f" ({business.currency} {product.selling_price:.2f}/{product.unit})" if product else "")
        + f", store name '{biz_name}', and contact CTA."
    )

    post = SocialPost(
        business_id=business_id,
        campaign_id=campaign_id,
        product_id=product.id if product else None,
        platform=plat,
        language=lang,
        audience=audience or "Local & online shoppers",
        tone=tone,
        content=content,
        hashtags_json=json.dumps(computed_tags, ensure_ascii=False),
        poster_concept=computed_poster,
        status="draft",
    )
    db.add(post)
    db.flush()

    log_audit(
        db,
        action="social_post_draft_created",
        entity_type="social_post",
        entity_id=post.id,
        business_id=business_id,
        user_id=user_id,
        details={"platform": plat, "language": lang},
    )
    db.flush()
    return post


def create_campaign_draft(
    db: Session,
    business_id: int,
    *,
    title: str,
    goal: str | None = None,
    platform: str = "instagram",
    language: str = "en",
    target_audience: str | None = None,
    tone: str = "festive",
    poster_concept: str | None = None,
    scheduled_for: datetime | None = None,
    user_id: int | None = None,
) -> MarketingCampaign:
    """Create and persist a marketing campaign draft."""
    lang = normalize_language(language)
    plat = platform.strip().lower() if platform else "instagram"
    campaign = MarketingCampaign(
        business_id=business_id,
        title=title.strip(),
        goal=goal,
        platform=plat,
        language=lang,
        target_audience=target_audience,
        tone=tone,
        poster_concept=poster_concept,
        status="draft",
        scheduled_for=scheduled_for,
    )
    db.add(campaign)
    db.flush()

    log_audit(
        db,
        action="campaign_draft_created",
        entity_type="marketing_campaign",
        entity_id=campaign.id,
        business_id=business_id,
        user_id=user_id,
        details={"title": campaign.title, "platform": plat, "language": lang},
    )
    db.flush()
    return campaign


def approve_social_post(
    db: Session,
    business_id: int,
    post_id: int,
    *,
    user_id: int | None = None,
) -> SocialPost:
    """Approve a draft social post (explicit approval gate)."""
    post = db.scalar(select(SocialPost).where(SocialPost.id == post_id, SocialPost.business_id == business_id))
    if not post:
        raise ValueError(f"Social post {post_id} not found for business {business_id}.")
    post.status = "approved"
    log_audit(
        db,
        action="social_post_approved",
        entity_type="social_post",
        entity_id=post.id,
        business_id=business_id,
        user_id=user_id,
    )
    db.flush()
    return post


def list_social_posts(db: Session, business_id: int) -> list[SocialPost]:
    """List saved marketing post drafts for a business."""
    return list(
        db.scalars(
            select(SocialPost).where(SocialPost.business_id == business_id).order_by(SocialPost.created_at.desc())
        )
    )


def list_campaigns(db: Session, business_id: int) -> list[MarketingCampaign]:
    """List marketing campaigns for a business."""
    return list(
        db.scalars(
            select(MarketingCampaign)
            .where(MarketingCampaign.business_id == business_id)
            .order_by(MarketingCampaign.created_at.desc())
        )
    )
