"""Instagram Graph API OAuth 2.0 connection and approval-gated publishing."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.google.oauth import sign_oauth_state, verify_oauth_state
from app.models.marketing import SocialAccount, SocialPost
from app.services.audit_service import log_audit
from app.utils.crypto import decrypt_secret, encrypt_secret

INSTAGRAM_SCOPES = [
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
]


def is_instagram_oauth_configured() -> bool:
    settings = get_settings()
    return bool(settings.meta_app_id and settings.meta_app_secret)


def build_instagram_auth_url(business_id: int, user_id: int = 0) -> str:
    """Build Meta OAuth 2.0 authorization URL for Instagram Business/Creator accounts."""
    settings = get_settings()
    if not is_instagram_oauth_configured():
        raise RuntimeError(
            "Instagram OAuth is not configured (META_APP_ID / META_APP_SECRET missing). "
            "You can still generate Instagram post drafts and hashtags locally."
        )

    state = sign_oauth_state(business_id, user_id)
    params = urlencode(
        {
            "client_id": settings.meta_app_id,
            "redirect_uri": settings.meta_redirect_uri,
            "scope": ",".join(INSTAGRAM_SCOPES),
            "response_type": "code",
            "state": state,
        }
    )
    return f"https://www.facebook.com/{settings.meta_graph_version}/dialog/oauth?{params}"


def _parse_account_handle(raw_handle: str) -> dict[str, str]:
    try:
        data = json.loads(raw_handle)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"username": raw_handle}


def exchange_code_and_connect_instagram(db: Session, code: str, state: str) -> SocialAccount:
    """Exchange Meta OAuth code for long-lived token and discover linked Instagram Business account."""
    parsed = verify_oauth_state(state)
    business_id = int(parsed["business_id"])
    user_id = int(parsed["user_id"])

    settings = get_settings()
    if not is_instagram_oauth_configured():
        raise RuntimeError("META_APP_ID / META_APP_SECRET missing.")

    base = f"https://graph.facebook.com/{settings.meta_graph_version}"

    # 1. Exchange code for short-lived user token
    token_resp = httpx.get(
        f"{base}/oauth/access_token",
        params={
            "client_id": settings.meta_app_id,
            "client_secret": settings.meta_app_secret,
            "redirect_uri": settings.meta_redirect_uri,
            "code": code,
        },
        timeout=12.0,
    )
    if token_resp.status_code != 200:
        raise ValueError(f"Meta OAuth token exchange failed (HTTP {token_resp.status_code}).")
    short_token = token_resp.json().get("access_token")
    if not short_token:
        raise ValueError("Meta OAuth did not return an access token.")

    # 2. Upgrade to long-lived user access token (~60 days)
    long_resp = httpx.get(
        f"{base}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": settings.meta_app_id,
            "client_secret": settings.meta_app_secret,
            "fb_exchange_token": short_token,
        },
        timeout=12.0,
    )
    access_token = (
        long_resp.json().get("access_token") if long_resp.status_code == 200 else None
    ) or short_token

    # 3. Discover Facebook Pages with a linked Instagram Business/Creator Account
    pages_resp = httpx.get(
        f"{base}/me/accounts",
        params={
            "fields": "id,name,instagram_business_account{id,username}",
            "access_token": access_token,
        },
        timeout=12.0,
    )
    if pages_resp.status_code != 200:
        raise ValueError(f"Failed to list Facebook Pages (HTTP {pages_resp.status_code}).")

    ig_account: dict[str, str] | None = None
    page_name = ""
    for page in pages_resp.json().get("data", []):
        ig = page.get("instagram_business_account")
        if ig and ig.get("id"):
            ig_account = ig
            page_name = page.get("name", "")
            break

    if not ig_account:
        raise ValueError(
            "No Instagram Business/Creator account was found linked to your Facebook Pages. "
            "Link your Instagram Professional account to a Facebook Page and retry."
        )

    account_meta = {
        "ig_user_id": str(ig_account["id"]),
        "username": str(ig_account.get("username") or ig_account["id"]),
        "page_name": page_name,
    }

    record = db.scalar(
        select(SocialAccount).where(
            SocialAccount.business_id == business_id,
            SocialAccount.platform == "instagram",
        )
    )
    if not record:
        record = SocialAccount(business_id=business_id, platform="instagram", account_handle="")
        db.add(record)

    record.account_handle = json.dumps(account_meta)
    record.encrypted_access_token = encrypt_secret(access_token)
    record.status = "connected"

    log_audit(
        db,
        action="instagram_connected",
        entity_type="social_account",
        entity_id=business_id,
        business_id=business_id,
        user_id=user_id,
        details={"username": account_meta["username"], "ig_user_id": account_meta["ig_user_id"]},
    )
    db.flush()
    return record


def get_instagram_connection_status(db: Session, business_id: int) -> dict[str, Any]:
    """Return non-sensitive Instagram connection status for a business."""
    record = db.scalar(
        select(SocialAccount).where(
            SocialAccount.business_id == business_id,
            SocialAccount.platform == "instagram",
        )
    )
    oauth_configured = is_instagram_oauth_configured()
    if not record or record.status != "connected" or not record.encrypted_access_token:
        return {
            "connected": False,
            "status": record.status if record else "disconnected",
            "username": None,
            "ig_user_id": None,
            "oauth_configured": oauth_configured,
        }

    meta = _parse_account_handle(record.account_handle)
    return {
        "connected": True,
        "status": record.status,
        "username": meta.get("username"),
        "ig_user_id": meta.get("ig_user_id"),
        "page_name": meta.get("page_name"),
        "oauth_configured": oauth_configured,
    }


def disconnect_instagram_account(
    db: Session, business_id: int, *, user_id: int | None = None
) -> dict[str, Any]:
    """Clear stored encrypted Instagram token and mark disconnected."""
    record = db.scalar(
        select(SocialAccount).where(
            SocialAccount.business_id == business_id,
            SocialAccount.platform == "instagram",
        )
    )
    if not record:
        return {"disconnected": True, "was_connected": False}

    record.encrypted_access_token = None
    record.status = "disconnected"
    log_audit(
        db,
        action="instagram_disconnected",
        entity_type="social_account",
        entity_id=record.id,
        business_id=business_id,
        user_id=user_id,
    )
    db.flush()
    return {"disconnected": True, "was_connected": True}


def publish_instagram_post(
    db: Session,
    business_id: int,
    post_id: int,
    *,
    image_url: str,
    approved: bool = False,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Publish an approved SocialPost to Instagram using the 2-step Graph API media flow."""
    if not approved:
        raise PermissionError("Explicit user approval is required before publishing to Instagram.")

    if not image_url or not image_url.strip().lower().startswith(("http://", "https://")):
        raise ValueError("Instagram Graph API requires a publicly reachable http(s) image_url to publish.")

    post = db.scalar(
        select(SocialPost).where(
            SocialPost.id == post_id,
            SocialPost.business_id == business_id,
            SocialPost.platform == "instagram",
        )
    )
    if not post:
        raise ValueError(f"Instagram post draft #{post_id} not found for business {business_id}.")

    account = db.scalar(
        select(SocialAccount).where(
            SocialAccount.business_id == business_id,
            SocialAccount.platform == "instagram",
            SocialAccount.status == "connected",
        )
    )
    if not account or not account.encrypted_access_token:
        raise PermissionError("Instagram Business account is not connected for this business.")

    access_token = decrypt_secret(account.encrypted_access_token)
    meta = _parse_account_handle(account.account_handle)
    ig_user_id = meta.get("ig_user_id")
    if not ig_user_id:
        raise ValueError("Stored Instagram account metadata is missing ig_user_id. Please reconnect.")

    hashtags = json.loads(post.hashtags_json or "[]")
    caption = post.content.strip()
    if hashtags:
        caption = f"{caption}\n\n{' '.join(hashtags)}"

    settings = get_settings()
    base = f"https://graph.facebook.com/{settings.meta_graph_version}"

    # Step 1: Create media container
    create_resp = httpx.post(
        f"{base}/{ig_user_id}/media",
        data={
            "image_url": image_url.strip(),
            "caption": caption[:2200],
            "access_token": access_token,
        },
        timeout=15.0,
    )
    if create_resp.status_code != 200:
        raise RuntimeError(f"Instagram media container creation failed (HTTP {create_resp.status_code}).")
    creation_id = create_resp.json().get("id")
    if not creation_id:
        raise RuntimeError("Instagram Graph API did not return a creation_id.")

    # Step 2: Publish media container
    publish_resp = httpx.post(
        f"{base}/{ig_user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": access_token},
        timeout=15.0,
    )
    if publish_resp.status_code != 200:
        raise RuntimeError(f"Instagram media_publish failed (HTTP {publish_resp.status_code}).")

    media_id = publish_resp.json().get("id")
    post.status = "published"
    log_audit(
        db,
        action="instagram_post_published",
        entity_type="social_post",
        entity_id=post.id,
        business_id=business_id,
        user_id=user_id,
        details={"ig_media_id": media_id, "username": meta.get("username")},
    )
    db.flush()
    return {
        "published": True,
        "post_id": post.id,
        "ig_media_id": media_id,
        "username": meta.get("username"),
    }
