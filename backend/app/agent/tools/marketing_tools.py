"""Marketing draft and campaign tools."""

from __future__ import annotations

import json
from typing import Any

from app.database import db_session
from app.integrations.social.instagram import (
    disconnect_instagram_account,
    get_instagram_connection_status,
    publish_instagram_post,
)
from app.services.marketing_service import (
    approve_social_post,
    create_campaign_draft,
    create_social_post_draft,
    list_campaigns,
    list_social_posts,
)


def _serialize_post(post) -> dict[str, Any]:
    return {
        "id": post.id,
        "platform": post.platform,
        "language": post.language,
        "audience": post.audience,
        "tone": post.tone,
        "content": post.content,
        "hashtags": json.loads(post.hashtags_json),
        "poster_concept": post.poster_concept,
        "status": post.status,
    }


def tool_create_social_post_draft(business_id: int, user_id: int | None = None, **kwargs: Any) -> dict[str, Any]:
    with db_session() as db:
        post = create_social_post_draft(db, business_id, user_id=user_id, **kwargs)
        return _serialize_post(post)


def tool_create_campaign_draft(business_id: int, title: str, user_id: int | None = None, **kwargs: Any) -> dict[str, Any]:
    with db_session() as db:
        c = create_campaign_draft(db, business_id, title=title, user_id=user_id, **kwargs)
        return {
            "id": c.id,
            "title": c.title,
            "goal": c.goal,
            "platform": c.platform,
            "language": c.language,
            "status": c.status,
        }


def tool_approve_social_post(business_id: int, post_id: int, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        return _serialize_post(approve_social_post(db, business_id, post_id, user_id=user_id))


def tool_list_marketing_drafts(business_id: int) -> dict[str, Any]:
    with db_session() as db:
        posts = [_serialize_post(p) for p in list_social_posts(db, business_id)]
        campaigns = [
            {"id": c.id, "title": c.title, "platform": c.platform, "language": c.language, "status": c.status}
            for c in list_campaigns(db, business_id)
        ]
        return {"posts": posts, "campaigns": campaigns}


def tool_instagram_status(business_id: int) -> dict[str, Any]:
    with db_session() as db:
        return get_instagram_connection_status(db, business_id)


def tool_disconnect_instagram(business_id: int, user_id: int | None = None) -> dict[str, Any]:
    with db_session() as db:
        return disconnect_instagram_account(db, business_id, user_id=user_id)


def tool_publish_instagram_post(
    business_id: int,
    post_id: int,
    *,
    image_url: str,
    approved: bool,
    user_id: int | None = None,
) -> dict[str, Any]:
    with db_session() as db:
        return publish_instagram_post(
            db, business_id, post_id, image_url=image_url, approved=approved, user_id=user_id
        )
