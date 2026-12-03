"""Business onboarding, profile management, summaries, and daily tasks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.integrations import GoogleCalendarEvent, GoogleConnection, MarketplaceConnection
from app.models.marketing import MarketingCampaign, SocialPost
from app.models.product import InventoryTransaction, Product, ProductListing
from app.models.user import Business, BusinessMember, User
from app.services.audit_service import log_audit

ONBOARDING_STEPS = [
    "name",
    "owner_name",
    "business_type",
    "city",
    "state",
    "preferred_language",
    "currency",
    "description",
    "gst_registered",
]

OPTIONAL_ONBOARDING_STEPS = {"description", "gst_registered", "currency", "preferred_language"}


def normalize_language(value: str | None) -> str:
    """Normalize user language input to 'en', 'te', or 'hi'."""
    if not value:
        return "en"
    v = value.strip().lower()
    if v in {"te", "telugu", "తెలుగు"} or "telugu" in v or "తెలుగు" in v:
        return "te"
    if v in {"hi", "hindi", "हिन्दी", "हिंदी"} or "hindi" in v or "हिन्दी" in v:
        return "hi"
    return "en"


def get_or_create_user_by_telegram(
    db: Session,
    telegram_id: str,
    username: str | None = None,
    full_name: str | None = None,
) -> User:
    """Fetch existing user by Telegram ID or create a new record."""
    user = db.scalar(select(User).where(User.telegram_id == str(telegram_id)))
    if user:
        changed = False
        if username and user.username != username:
            user.username = username
            changed = True
        if full_name and not user.full_name:
            user.full_name = full_name
            changed = True
        if changed:
            db.flush()
        return user

    user = User(
        telegram_id=str(telegram_id),
        username=username,
        full_name=full_name,
        preferred_language="en",
    )
    db.add(user)
    db.flush()
    return user


def get_active_business(db: Session, user_id: int) -> Business | None:
    """Return the active business for a user, enforcing membership isolation."""
    user = db.get(User, user_id)
    if not user:
        return None
    if user.active_business_id:
        member = db.scalar(
            select(BusinessMember).where(
                BusinessMember.business_id == user.active_business_id,
                BusinessMember.user_id == user_id,
            )
        )
        if member:
            return db.get(Business, user.active_business_id)

    member = db.scalar(
        select(BusinessMember)
        .where(BusinessMember.user_id == user_id)
        .order_by(BusinessMember.id.asc())
    )
    if member:
        user.active_business_id = member.business_id
        db.flush()
        return db.get(Business, member.business_id)
    return None


def start_or_get_draft_business(db: Session, user_id: int) -> Business:
    """Ensure a user has an active Business record to hold onboarding progress."""
    existing = get_active_business(db, user_id)
    if existing:
        return existing

    business = Business(
        owner_user_id=user_id,
        name="",
        owner_name="",
        business_type="",
        city="",
        state="",
        preferred_language="en",
        currency="INR",
        onboarding_completed=False,
        onboarding_step="name",
    )
    db.add(business)
    db.flush()

    membership = BusinessMember(business_id=business.id, user_id=user_id, role="owner")
    db.add(membership)
    user = db.get(User, user_id)
    if user:
        user.active_business_id = business.id
    db.flush()
    return business


def create_business_complete(
    db: Session,
    owner_user_id: int,
    *,
    name: str,
    owner_name: str,
    business_type: str,
    city: str,
    state: str,
    preferred_language: str = "en",
    currency: str = "INR",
    description: str | None = None,
    gst_registered: bool = False,
    gstin: str | None = None,
) -> Business:
    """Create a complete business profile directly (e.g. via API or tests)."""
    lang = normalize_language(preferred_language)
    business = Business(
        owner_user_id=owner_user_id,
        name=name.strip(),
        owner_name=owner_name.strip(),
        business_type=business_type.strip(),
        city=city.strip(),
        state=state.strip(),
        preferred_language=lang,
        currency=currency.strip().upper(),
        description=description.strip() if description else None,
        gst_registered=gst_registered,
        gstin=gstin.strip().upper() if gstin else None,
        onboarding_completed=True,
        onboarding_step=None,
    )
    db.add(business)
    db.flush()

    db.add(BusinessMember(business_id=business.id, user_id=owner_user_id, role="owner"))
    user = db.get(User, owner_user_id)
    if user:
        user.active_business_id = business.id
        user.preferred_language = lang
    log_audit(
        db,
        action="business_created",
        entity_type="business",
        entity_id=business.id,
        business_id=business.id,
        user_id=owner_user_id,
        details={"name": business.name, "city": business.city},
    )
    db.flush()
    return business


def update_business_profile(
    db: Session,
    business_id: int,
    updates: dict[str, Any],
    user_id: int | None = None,
) -> Business:
    """Update validated business fields."""
    business = db.get(Business, business_id)
    if not business:
        raise ValueError(f"Business {business_id} not found.")

    allowed = {
        "name",
        "owner_name",
        "business_type",
        "city",
        "state",
        "preferred_language",
        "currency",
        "description",
        "gst_registered",
        "gstin",
        "low_stock_default_threshold",
        "onboarding_completed",
        "onboarding_step",
    }
    applied: dict[str, Any] = {}
    for key, val in updates.items():
        if key not in allowed:
            continue
        if key == "preferred_language" and val is not None:
            val = normalize_language(str(val))
            owner = db.get(User, business.owner_user_id)
            if owner:
                owner.preferred_language = val
        elif key == "currency" and val is not None:
            val = str(val).strip().upper()
        elif isinstance(val, str):
            val = val.strip()
        setattr(business, key, val)
        applied[key] = val

    log_audit(
        db,
        action="business_updated",
        entity_type="business",
        entity_id=business.id,
        business_id=business.id,
        user_id=user_id,
        details=applied,
    )
    db.flush()
    return business


def get_business_summary(db: Session, business_id: int) -> dict[str, Any]:
    """Build a strictly grounded summary from actual stored database records."""
    business = db.get(Business, business_id)
    if not business:
        raise ValueError(f"Business {business_id} not found.")

    products = list(
        db.scalars(select(Product).where(Product.business_id == business_id, Product.is_active.is_(True)))
    )
    total_products = len(products)
    total_stock_units = round(sum(p.quantity for p in products), 2)
    inventory_cost_value = round(sum(p.purchase_cost * p.quantity for p in products), 2)
    inventory_retail_value = round(sum(p.selling_price * p.quantity for p in products), 2)

    low_stock_items = []
    out_of_stock_items = []
    for p in products:
        threshold = p.low_stock_threshold if p.low_stock_threshold is not None else business.low_stock_default_threshold
        if p.quantity <= 0:
            out_of_stock_items.append({"id": p.id, "name": p.name, "quantity": p.quantity, "unit": p.unit})
        elif p.quantity <= threshold:
            low_stock_items.append(
                {"id": p.id, "name": p.name, "quantity": p.quantity, "unit": p.unit, "threshold": threshold}
            )

    listings_count = len(list(db.scalars(select(ProductListing).where(ProductListing.business_id == business_id))))
    draft_listings_count = len(
        list(
            db.scalars(
                select(ProductListing).where(
                    ProductListing.business_id == business_id,
                    ProductListing.status == "draft",
                )
            )
        )
    )
    draft_posts_count = len(
        list(
            db.scalars(
                select(SocialPost).where(SocialPost.business_id == business_id, SocialPost.status == "draft")
            )
        )
    )
    campaigns_count = len(
        list(db.scalars(select(MarketingCampaign).where(MarketingCampaign.business_id == business_id)))
    )

    google_conn = db.scalar(select(GoogleConnection).where(GoogleConnection.business_id == business_id))
    google_connected = bool(google_conn and google_conn.status == "connected")

    verified_marketplaces = [
        m.marketplace
        for m in db.scalars(
            select(MarketplaceConnection).where(
                MarketplaceConnection.business_id == business_id,
                MarketplaceConnection.connection_status == "verified",
            )
        )
    ]

    return {
        "business_id": business.id,
        "name": business.name,
        "owner_name": business.owner_name,
        "business_type": business.business_type,
        "city": business.city,
        "state": business.state,
        "preferred_language": business.preferred_language,
        "currency": business.currency,
        "gst_registered": business.gst_registered,
        "gstin": business.gstin,
        "onboarding_completed": business.onboarding_completed,
        "total_products": total_products,
        "total_stock_units": total_stock_units,
        "inventory_cost_value": inventory_cost_value,
        "inventory_retail_value": inventory_retail_value,
        "low_stock_count": len(low_stock_items),
        "out_of_stock_count": len(out_of_stock_items),
        "low_stock_items": low_stock_items,
        "out_of_stock_items": out_of_stock_items,
        "listings_count": listings_count,
        "draft_listings_count": draft_listings_count,
        "draft_posts_count": draft_posts_count,
        "campaigns_count": campaigns_count,
        "google_connected": google_connected,
        "verified_marketplaces": verified_marketplaces,
    }


def generate_daily_business_report(db: Session, business_id: int) -> dict[str, Any]:
    """Generate a daily operational report using actual stored data only."""
    summary = get_business_summary(db, business_id)
    now = datetime.now(timezone.utc)
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)

    todays_txs = list(
        db.scalars(
            select(InventoryTransaction).where(
                InventoryTransaction.business_id == business_id,
                InventoryTransaction.created_at >= start_of_day,
            )
        )
    )
    restock_events = sum(1 for tx in todays_txs if tx.transaction_type == "restock")
    sale_events = sum(1 for tx in todays_txs if tx.transaction_type == "sale")
    adjustment_events = sum(1 for tx in todays_txs if tx.transaction_type == "adjustment")

    upcoming_events = list(
        db.scalars(
            select(GoogleCalendarEvent).where(
                GoogleCalendarEvent.business_id == business_id,
                GoogleCalendarEvent.status == "confirmed",
                GoogleCalendarEvent.start_time >= start_of_day,
            )
        )
    )

    return {
        "report_date": now.date().isoformat(),
        "summary": summary,
        "todays_inventory_transactions": len(todays_txs),
        "todays_restock_events": restock_events,
        "todays_sale_events": sale_events,
        "todays_adjustment_events": adjustment_events,
        "upcoming_calendar_events": [
            {
                "summary": ev.summary,
                "start_time": ev.start_time.isoformat(),
                "event_type": ev.event_type,
            }
            for ev in upcoming_events
        ],
        "note": "All figures are computed from recorded products and inventory transactions. No sales revenue is fabricated.",
    }


def get_today_tasks(db: Session, business_id: int) -> list[dict[str, str]]:
    """Derive actionable daily tasks from real database state."""
    summary = get_business_summary(db, business_id)
    tasks: list[dict[str, str]] = []

    if not summary["onboarding_completed"]:
        tasks.append({"priority": "high", "task": "Complete your business profile onboarding."})

    if summary["total_products"] == 0:
        tasks.append({"priority": "high", "task": "Add your first products or upload a CSV/Excel catalog."})

    if summary["out_of_stock_count"] > 0:
        names = ", ".join(item["name"] for item in summary["out_of_stock_items"][:5])
        tasks.append({"priority": "high", "task": f"Restock out-of-stock items: {names}."})

    if summary["low_stock_count"] > 0:
        names = ", ".join(item["name"] for item in summary["low_stock_items"][:5])
        tasks.append({"priority": "medium", "task": f"Review low-stock items: {names}."})

    if summary["draft_listings_count"] > 0:
        tasks.append(
            {
                "priority": "medium",
                "task": f"Review and approve {summary['draft_listings_count']} draft marketplace listing(s).",
            }
        )

    if summary["draft_posts_count"] > 0:
        tasks.append(
            {
                "priority": "low",
                "task": f"Review {summary['draft_posts_count']} draft marketing post(s).",
            }
        )

    if not summary["google_connected"]:
        tasks.append(
            {
                "priority": "low",
                "task": "Optionally connect Google Workspace (/google) for Sheets, Drive, Gmail, and Calendar sync.",
            }
        )

    now = datetime.now(timezone.utc)
    events = list(
        db.scalars(
            select(GoogleCalendarEvent).where(
                GoogleCalendarEvent.business_id == business_id,
                GoogleCalendarEvent.status == "confirmed",
                GoogleCalendarEvent.start_time >= now.replace(hour=0, minute=0, second=0, microsecond=0),
            )
        )
    )
    for ev in events[:5]:
        tasks.append({"priority": "medium", "task": f"Calendar reminder: {ev.summary} ({ev.start_time.isoformat()})."})

    if not tasks:
        tasks.append({"priority": "low", "task": "Inventory and drafts look up to date! Consider creating a promotional post."})

    return tasks
