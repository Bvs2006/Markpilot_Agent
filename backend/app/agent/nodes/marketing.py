"""Marketing Assistant specialist node (multilingual drafts, campaigns, and Instagram publishing)."""

from __future__ import annotations

import re

from pydantic import BaseModel

from app.agent.llm import extract_structured, generate_natural_reply
from app.agent.nodes.common import ensure_business_context, latest_user_text, no_business_prompt, reply_message
from app.agent.state import AgentState
from app.agent.tools.marketing_tools import (
    tool_approve_social_post,
    tool_create_campaign_draft,
    tool_create_social_post_draft,
    tool_disconnect_instagram,
    tool_instagram_status,
    tool_list_marketing_drafts,
    tool_publish_instagram_post,
)
from app.agent.tools.product_tools import tool_get_product
from app.integrations.social.instagram import build_instagram_auth_url, is_instagram_oauth_configured


class MarketingExtraction(BaseModel):
    operation: str = "post"  # post | campaign | list | connect_instagram | instagram_status | disconnect_instagram | publish_instagram
    platform: str = "instagram"
    language: str | None = None
    audience: str | None = None
    tone: str = "friendly"
    product_name: str | None = None
    occasion: str | None = None
    campaign_title: str | None = None
    post_id: int | None = None
    image_url: str | None = None


def marketing_node(state: AgentState) -> dict:
    user_id, business_id, lang = ensure_business_context(state)
    if not business_id:
        return reply_message(no_business_prompt(lang), user_id=user_id, current_intent="onboarding")

    user_text = latest_user_text(state)
    pending = state.get("pending_action")
    approval = state.get("approval_status")
    if pending and pending.get("owner_node") == "marketing":
        if pending.get("type") == "approve_social_post":
            if approval == "approved":
                res = tool_approve_social_post(business_id, int(pending["post_id"]), user_id=user_id)
                ig_stat = tool_instagram_status(business_id)
                extra = ""
                if res["platform"] == "instagram":
                    if ig_stat["connected"]:
                        extra = (
                            f"\n\n📸 Connected Instagram: **@{ig_stat['username']}**.\n"
                            f"To publish live, send: `Publish instagram post {res['id']} with image https://...`"
                        )
                    else:
                        extra = "\n\nUse /instagram anytime to connect your Instagram Business account."
                return reply_message(
                    f"✅ Approved marketing draft #{res['id']} for {res['platform'].title()} ({res['language']}).{extra}",
                    pending_action=None,
                    approval_status=None,
                    tool_results=res,
                )
            if approval == "rejected":
                return reply_message(
                    "Kept the marketing content as a draft. No message was published or sent.",
                    pending_action=None,
                    approval_status=None,
                )

        if pending.get("type") == "publish_instagram_post":
            if approval == "approved":
                try:
                    res = tool_publish_instagram_post(
                        business_id,
                        int(pending["post_id"]),
                        image_url=pending["image_url"],
                        approved=True,
                        user_id=user_id,
                    )
                    return reply_message(
                        f"🚀 **Published to Instagram!**\n"
                        f"• **Account:** @{res['username']}\n"
                        f"• **Media ID:** `{res['ig_media_id']}`\n"
                        f"• **Post Draft:** #{res['post_id']}",
                        pending_action=None,
                        approval_status=None,
                        tool_results=res,
                    )
                except Exception as exc:
                    return reply_message(
                        f"❌ Instagram publish failed: {exc}",
                        pending_action=None,
                        approval_status=None,
                        error_message=str(exc),
                    )
            if approval == "rejected":
                return reply_message(
                    "Cancelled publishing. Your Instagram post remains saved locally.",
                    pending_action=None,
                    approval_status=None,
                )

    parsed = extract_structured(
        "Extract marketing request parameters: operation ('post', 'campaign', 'list', 'connect_instagram', "
        "'instagram_status', 'disconnect_instagram', 'publish_instagram'), "
        "platform ('instagram', 'facebook', 'whatsapp', 'youtube', 'linkedin'), "
        "language ('en', 'te', 'hi'), audience, tone, product_name, occasion, campaign_title, post_id, image_url.",
        user_text,
        MarketingExtraction,
    )
    if not parsed:
        low = user_text.lower()
        plat = next((p for p in ["whatsapp", "facebook", "youtube", "linkedin", "instagram"] if p in low), "instagram")
        req_lang = "te" if "telugu" in low else ("hi" if "hindi" in low else lang)
        url_match = re.search(r"(https?://\S+)", user_text)
        id_match = re.search(r"(?:post|draft)\s*#?(\d+)", low)

        if "disconnect" in low and "instagram" in low:
            op = "disconnect_instagram"
        elif ("connect" in low or "link" in low or "oauth" in low) and "instagram" in low:
            op = "connect_instagram"
        elif ("status" in low or "connected" in low) and "instagram" in low:
            op = "instagram_status"
        elif "publish" in low and "instagram" in low:
            op = "publish_instagram"
        elif "campaign" in low:
            op = "campaign"
        elif "list" in low or "show drafts" in low:
            op = "list"
        else:
            op = "post"

        parsed = MarketingExtraction(
            operation=op,
            platform=plat,
            language=req_lang,
            post_id=int(id_match.group(1)) if id_match else None,
            image_url=url_match.group(1) if url_match else None,
        )

    op = parsed.operation

    if op == "disconnect_instagram":
        res = tool_disconnect_instagram(business_id, user_id=user_id)
        return reply_message("🔌 Disconnected your Instagram account.", user_id=user_id, business_id=business_id, tool_results=res)

    if op == "connect_instagram":
        if not is_instagram_oauth_configured():
            return reply_message(
                "ℹ️ **Instagram OAuth is not configured on this server yet.**\n\n"
                "• **Required in `.env`:** `META_APP_ID` and `META_APP_SECRET` (with `META_REDIRECT_URI` added in your Meta Developer App).\n"
                "• **Requirement:** Your Instagram Professional (Business/Creator) account must be linked to a Facebook Page.\n"
                "• **Meanwhile:** You can still generate Instagram drafts, hashtags, and poster concepts here!",
                user_id=user_id,
                business_id=business_id,
                tool_results={"oauth_configured": False},
            )
        auth_url = build_instagram_auth_url(business_id, user_id or 0)
        return reply_message(
            f"📸 **Connect Instagram Business Account**\n\nAuthorize securely via Meta OAuth 2.0:\n{auth_url}",
            user_id=user_id,
            business_id=business_id,
            tool_results={"auth_url": auth_url},
        )

    if op == "instagram_status":
        stat = tool_instagram_status(business_id)
        if stat["connected"]:
            return reply_message(
                f"📸 **Instagram Connected**\n• **Account:** @{stat['username']}\n• **Page:** {stat.get('page_name') or '-'}",
                user_id=user_id,
                business_id=business_id,
                tool_results=stat,
            )
        return reply_message(
            "📸 Instagram is **not connected** yet. Use /instagram to connect via Meta OAuth 2.0.",
            user_id=user_id,
            business_id=business_id,
            tool_results=stat,
        )

    if op == "publish_instagram":
        stat = tool_instagram_status(business_id)
        if not stat["connected"]:
            return reply_message(
                "Instagram is not connected yet. Use /instagram to connect your Instagram Business account first.",
                user_id=user_id,
                business_id=business_id,
            )
        drafts = tool_list_marketing_drafts(business_id)["posts"]
        ig_drafts = [d for d in drafts if d["platform"] == "instagram"]
        target_id = parsed.post_id or (ig_drafts[0]["id"] if ig_drafts else None)
        if not target_id:
            return reply_message("No Instagram post draft found. Create one first (e.g., 'Create Instagram promotion').")
        if not parsed.image_url:
            return reply_message(
                f"Instagram Graph API requires a public `https://` image URL to publish draft #{target_id}.\n"
                f"Send: `Publish instagram post {target_id} with image https://example.com/photo.jpg`"
            )
        return reply_message(
            f"🚀 Ready to publish Instagram draft **#{target_id}** to **@{stat['username']}** using image:\n`{parsed.image_url}`\n\n"
            "Reply **Yes** to confirm publishing, or **No** to cancel.",
            user_id=user_id,
            business_id=business_id,
            pending_action={
                "type": "publish_instagram_post",
                "post_id": target_id,
                "image_url": parsed.image_url,
                "owner_node": "marketing",
            },
            approval_status="pending",
        )

    target_lang = parsed.language or lang
    if "telugu" in user_text.lower():
        target_lang = "te"
    elif "hindi" in user_text.lower():
        target_lang = "hi"

    if op == "list":
        drafts = tool_list_marketing_drafts(business_id)
        return reply_message(
            f"📣 Saved Marketing Drafts: {len(drafts['posts'])} post(s), {len(drafts['campaigns'])} campaign(s).",
            user_id=user_id,
            business_id=business_id,
            tool_results=drafts,
        )

    product = tool_get_product(business_id, name=parsed.product_name) if parsed.product_name else None

    if op == "campaign":
        camp = tool_create_campaign_draft(
            business_id,
            title=parsed.campaign_title or f"{parsed.occasion or 'Business'} Campaign",
            goal=f"Promote products on {parsed.platform}",
            platform=parsed.platform,
            language=target_lang,
            target_audience=parsed.audience,
            tone=parsed.tone,
            user_id=user_id,
        )
        post = tool_create_social_post_draft(
            business_id,
            platform=parsed.platform,
            language=target_lang,
            audience=parsed.audience,
            tone=parsed.tone,
            product_id=product["id"] if product else None,
            campaign_id=camp["id"],
            occasion=parsed.occasion,
            user_id=user_id,
        )
    else:
        ai_copy = generate_natural_reply(
            f"Write ONLY the ready-to-post {parsed.platform} promotional copy in language code '{target_lang}' "
            f"(tone: {parsed.tone}, audience: {parsed.audience or 'customers'}, occasion: {parsed.occasion or 'general'}). "
            "Do not invent certifications or fake discounts.",
            user_text,
            language=target_lang,
            context_data={"product": product} if product else {},
        )
        post = tool_create_social_post_draft(
            business_id,
            platform=parsed.platform,
            language=target_lang,
            audience=parsed.audience,
            tone=parsed.tone,
            content=ai_copy or None,
            product_id=product["id"] if product else None,
            occasion=parsed.occasion,
            user_id=user_id,
        )

    tags = " ".join(post["hashtags"])
    msg = (
        f"📣 **Saved {post['platform'].title()} Draft (#{post['id']}, Language: {post['language'].upper()})**\n\n"
        f"{post['content']}\n\n"
        f"**Hashtags:** {tags}\n"
        f"**Poster Concept:** {post['poster_concept']}\n\n"
        "Status: **Draft** (Nothing is published automatically. Reply **Yes** to approve this draft.)"
    )
    return reply_message(
        msg,
        user_id=user_id,
        business_id=business_id,
        selected_language=target_lang,
        pending_action={"type": "approve_social_post", "post_id": post["id"], "owner_node": "marketing"},
        approval_status="pending",
        tool_results=post,
    )
