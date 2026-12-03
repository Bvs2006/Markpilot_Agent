"""Telegram bot command, callback, text, file, image, and voice handlers."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, Conflict
from telegram.ext import ContextTypes

from app.agent.graph import invoke_agent, reset_thread
from app.config import get_settings
from app.database import db_session, init_db
from app.integrations.google.credentials import disconnect_google_account, get_google_connection_status
from app.integrations.google.drive import upload_file_to_drive
from app.integrations.google.oauth import build_google_auth_url, is_google_oauth_configured
from app.integrations.social.instagram import (
    build_instagram_auth_url,
    disconnect_instagram_account,
    get_instagram_connection_status,
    is_instagram_oauth_configured,
)
from app.integrations.telegram.formatting import format_for_telegram_html
from app.integrations.telegram.keyboards import (
    confirmation_keyboard,
    google_menu_keyboard,
    instagram_menu_keyboard,
    language_keyboard,
    main_menu_keyboard,
)
from app.services.business_service import (
    get_active_business,
    get_or_create_user_by_telegram,
    update_business_profile,
)
from app.services.marketplace_service import list_marketplace_connections
from app.services.product_service import import_products_csv

logger = logging.getLogger(__name__)


def _thread_id(update: Update) -> str:
    uid = update.effective_user.id if update.effective_user else "anon"
    return f"tg-{uid}"


def _ensure_tg_context(update: Update) -> tuple[int, int | None]:
    init_db()
    tg_user = update.effective_user
    with db_session() as db:
        user = get_or_create_user_by_telegram(
            db,
            str(tg_user.id),
            username=tg_user.username,
            full_name=tg_user.full_name,
        )
        biz = get_active_business(db, user.id)
        return user.id, (biz.id if biz else None)


async def _send_long_reply(update: Update, text: str, reply_markup=None) -> None:
    max_len = 3800
    msg = update.effective_message
    if not msg:
        return
    chunks = [text[i : i + max_len] for i in range(0, len(text), max_len)] or ["Done."]
    for idx, chunk in enumerate(chunks):
        markup = reply_markup if idx == len(chunks) - 1 else None
        html_chunk = format_for_telegram_html(chunk)
        try:
            await msg.reply_text(html_chunk, parse_mode=ParseMode.HTML, reply_markup=markup)
        except BadRequest:
            await msg.reply_text(chunk, reply_markup=markup)


async def _run_agent_and_reply(
    update: Update,
    text: str,
    *,
    route_hint: str | None = None,
) -> None:
    tg_user = update.effective_user
    if not tg_user:
        return
    if update.effective_chat:
        await update.effective_chat.send_action(ChatAction.TYPING)

    res = await asyncio.to_thread(
        invoke_agent,
        text,
        thread_id=_thread_id(update),
        telegram_id=str(tg_user.id),
        username=tg_user.username,
        full_name=tg_user.full_name,
        route_hint=route_hint,
    )
    markup = confirmation_keyboard() if res.get("pending_action") else None
    await _send_long_reply(update, res["reply"], reply_markup=markup)


async def start_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    _user_id, business_id = _ensure_tg_context(update)
    welcome = (
        "🤖 *Welcome to MarketPilot AI!*\n\n"
        "Your intelligent business operations assistant for Indian SMBs.\n"
        "Use the quick menu below or just chat naturally in English, తెలుగు (Telugu), or हिन्दी (Hindi).\n\n"
        "Use /help anytime to view all commands."
    )
    await _send_long_reply(update, welcome, reply_markup=main_menu_keyboard())
    if not business_id:
        await _run_agent_and_reply(update, "start onboarding", route_hint="onboarding")


async def help_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    help_text = (
        "🤖 *MarketPilot AI — Commands & Shortcuts*\n\n"
        "/start — Start assistant & onboarding\n"
        "/help — Show all commands\n"
        "/business — View or manage your business summary\n"
        "/products — View your product catalog\n"
        "/addproduct — Add a new product\n"
        "/inventory — Check stock & low-stock alerts\n"
        "/listing — Draft marketplace listings (Amazon/Flipkart/Shopify/WooCommerce)\n"
        "/pricing — Calculate costs, profit, margin & break-even price\n"
        "/marketing — Create social/WhatsApp marketing drafts\n"
        "/campaign — Plan a marketing campaign\n"
        "/instagram — Connect Instagram Business account (optional)\n"
        "/google — Connect or manage Google Workspace (optional)\n"
        "/drive — Manage Google Drive business folders & uploads\n"
        "/sheets — Create or sync Google Sheets\n"
        "/gmail — Draft or search business emails\n"
        "/calendar — Schedule reminders & view upcoming tasks\n"
        "/connections — View Google & marketplace connections\n"
        "/status — View system & business status\n"
        "/reset — Reset conversation state\n\n"
        "💡 *Tip:* You can also upload CSV/Excel files to import products, send product photos/invoices, or send voice notes!"
    )
    await _send_long_reply(update, help_text, reply_markup=main_menu_keyboard())


async def reset_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await asyncio.to_thread(reset_thread, _thread_id(update))
    await update.effective_message.reply_text(
        "🔄 Conversation state has been reset. Your saved business and product records remain intact."
    )


async def business_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Show my business summary", route_hint="business")


async def products_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Show my products", route_hint="product")


async def addproduct_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args_text = " ".join(context.args) if context.args else ""
    prompt = f"Add {args_text}" if args_text else "I want to add a product. Tell me the format like: Add 10 kg Rice at ₹60 per kg"
    await _run_agent_and_reply(update, prompt, route_hint="product")


async def inventory_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Show current inventory and low stock items", route_hint="inventory")


async def listing_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args_text = " ".join(context.args) if context.args else "Show or create a marketplace product listing draft"
    await _run_agent_and_reply(update, args_text, route_hint="listing")


async def pricing_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args_text = " ".join(context.args) if context.args else "Help me calculate product pricing and profit"
    await _run_agent_and_reply(update, args_text, route_hint="pricing")


async def marketing_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args_text = " ".join(context.args) if context.args else "Create a promotional marketing post draft"
    await _run_agent_and_reply(update, args_text, route_hint="marketing")


async def campaign_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args_text = " ".join(context.args) if context.args else "Plan a marketing campaign draft"
    await _run_agent_and_reply(update, args_text, route_hint="marketing")


async def google_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id, business_id = _ensure_tg_context(update)
    if not business_id:
        await _run_agent_and_reply(update, "start onboarding", route_hint="onboarding")
        return

    with db_session() as db:
        status = get_google_connection_status(db, business_id)

    auth_url = None
    if not status["connected"] and is_google_oauth_configured():
        auth_url = build_google_auth_url(business_id, user_id)

    msg = (
        f"🔗 *Google Workspace Status:* {'Connected (' + str(status['google_email']) + ')' if status['connected'] else 'Not Connected (Optional)'}\n"
        "Never enter passwords or OTPs here. Use the OAuth button below when configured."
    )
    await _send_long_reply(
        update,
        msg,
        reply_markup=google_menu_keyboard(auth_url=auth_url, connected=status["connected"]),
    )


async def drive_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Check Google Drive business folders", route_hint="google_workspace")


async def sheets_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Google Sheets status and sync", route_hint="google_workspace")


async def gmail_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Help me draft or search business emails in Gmail", route_hint="google_workspace")


async def calendar_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Show upcoming Google Calendar events", route_hint="google_workspace")


async def instagram_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id, business_id = _ensure_tg_context(update)
    if not business_id:
        await _run_agent_and_reply(update, "start onboarding", route_hint="onboarding")
        return

    with db_session() as db:
        status = get_instagram_connection_status(db, business_id)

    auth_url = None
    if not status["connected"] and is_instagram_oauth_configured():
        auth_url = build_instagram_auth_url(business_id, user_id)

    if status["connected"]:
        msg = (
            f"📸 **Instagram Status:** Connected (`@{status['username']}`)\n"
            f"• **Facebook Page:** {status.get('page_name') or '-'}\n"
            "Say `Publish instagram post <id> with image https://...` after approving a draft."
        )
    elif is_instagram_oauth_configured():
        msg = (
            "📸 **Instagram Status:** Not Connected (Optional)\n"
            "Tap below to connect your Instagram Professional (Business/Creator) account via Meta OAuth 2.0."
        )
    else:
        msg = (
            "📸 **Instagram Status:** OAuth not configured in `.env` (`META_APP_ID` / `META_APP_SECRET`).\n"
            "You can still generate Instagram captions, hashtags, and poster concepts via `/marketing`."
        )

    await _send_long_reply(
        update,
        msg,
        reply_markup=instagram_menu_keyboard(auth_url=auth_url, connected=status["connected"]),
    )


async def connections_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    _user_id, business_id = _ensure_tg_context(update)
    if not business_id:
        await _run_agent_and_reply(update, "start onboarding", route_hint="onboarding")
        return

    with db_session() as db:
        g_status = get_google_connection_status(db, business_id)
        ig_status = get_instagram_connection_status(db, business_id)
        mkts = list_marketplace_connections(db, business_id)

    mkt_lines = (
        "\n".join(f"• {m['marketplace'].title()}: {m['connection_status']}" for m in mkts)
        if mkts
        else "• None connected yet (Shopify & WooCommerce API verification available)"
    )
    text = (
        f"🔌 *Connections Overview*\n\n"
        f"*Google Workspace:* {'Connected (' + str(g_status['google_email']) + ')' if g_status['connected'] else 'Not connected (optional)'}\n"
        f"*Instagram:* {'Connected (@' + str(ig_status['username']) + ')' if ig_status['connected'] else 'Not connected (optional)'}\n\n"
        f"*Marketplaces:*\n{mkt_lines}"
    )
    await _send_long_reply(update, text)


async def status_command(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run_agent_and_reply(update, "Show my daily business report", route_hint="business")


async def handle_callback_query(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()
    data = query.data

    if data == "confirm:yes":
        await _run_agent_and_reply(update, "yes")
        return
    if data == "confirm:no":
        await _run_agent_and_reply(update, "no")
        return
    if data.startswith("lang:"):
        lang_code = data.split(":", 1)[1]
        user_id, business_id = _ensure_tg_context(update)
        if business_id:
            with db_session() as db:
                update_business_profile(db, business_id, {"preferred_language": lang_code}, user_id=user_id)
        names = {"en": "English", "te": "తెలుగు (Telugu)", "hi": "हिन्दी (Hindi)"}
        await query.message.reply_text(f"🌐 Preferred language updated to {names.get(lang_code, lang_code)}.")
        return
    if data == "menu:language":
        await query.message.reply_text("Choose your preferred language:", reply_markup=language_keyboard())
        return
    if data == "menu:business":
        await _run_agent_and_reply(update, "Show my business summary", route_hint="business")
        return
    if data == "menu:products":
        await _run_agent_and_reply(update, "Show my products", route_hint="product")
        return
    if data == "menu:inventory":
        await _run_agent_and_reply(update, "Check inventory and low stock items", route_hint="inventory")
        return
    if data == "menu:pricing":
        await _run_agent_and_reply(update, "Help me calculate pricing and profit", route_hint="pricing")
        return
    if data == "menu:listing":
        await _run_agent_and_reply(update, "Show my marketplace listings", route_hint="listing")
        return
    if data == "menu:marketing":
        await _run_agent_and_reply(update, "Create a promotional marketing post", route_hint="marketing")
        return
    if data == "menu:google":
        await google_command(update, _context)
        return
    if data == "menu:instagram":
        await instagram_command(update, _context)
        return
    if data == "instagram:status":
        await _run_agent_and_reply(update, "Check instagram status", route_hint="marketing")
        return
    if data == "instagram:disconnect":
        _user_id, business_id = _ensure_tg_context(update)
        if business_id:
            with db_session() as db:
                disconnect_instagram_account(db, business_id)
        await query.message.reply_text("🔌 Disconnected Instagram.")
        return
    if data == "menu:connections":
        await connections_command(update, _context)
        return
    if data == "google:status":
        await _run_agent_and_reply(update, "Check Google Workspace status", route_hint="google_workspace")
        return
    if data == "google:disconnect":
        _user_id, business_id = _ensure_tg_context(update)
        if business_id:
            with db_session() as db:
                disconnect_google_account(db, business_id)
        await query.message.reply_text("🔌 Disconnected Google Workspace.")
        return
    if data == "google:sync_sheets":
        await _run_agent_and_reply(update, "Add my products to Google Sheets", route_hint="google_workspace")
        return
    if data == "google:setup_drive":
        await _run_agent_and_reply(update, "Setup Google Drive folders", route_hint="google_workspace")
        return


async def handle_text_message(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip()
    if not text:
        return
    await _run_agent_and_reply(update, text)


async def handle_document_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if not msg or not msg.document:
        return
    user_id, business_id = _ensure_tg_context(update)
    if not business_id:
        await msg.reply_text("Please complete business onboarding first (/start) before uploading files.")
        return

    doc = msg.document
    filename = doc.file_name or f"upload_{doc.file_unique_id}"
    target = get_settings().upload_dir / f"biz_{business_id}_{filename}"
    tg_file = await context.bot.get_file(doc.file_id)
    await tg_file.download_to_drive(custom_path=str(target))

    suffix = Path(filename).suffix.lower()
    if suffix in {".csv", ".xlsx", ".xls"}:
        with db_session() as db:
            res = import_products_csv(db, business_id, target, user_id=user_id)
        reply = (
            f"📥 Imported `{filename}`:\n"
            f"• Created: {res['created']}\n"
            f"• Updated: {res['updated']}\n"
            f"• Errors: {len(res['errors'])}"
        )
        if res["errors"]:
            reply += "\n" + "\n".join(res["errors"][:5])
        with db_session() as db:
            g_status = get_google_connection_status(db, business_id)
            if g_status["connected"]:
                try:
                    uploaded = upload_file_to_drive(
                        db, business_id, target, folder_category="Imports and Exports", user_id=user_id
                    )
                    reply += f"\n☁️ Also backed up to Google Drive: {uploaded.web_view_link or uploaded.name}"
                except Exception as exc:
                    logger.warning("Drive backup skipped: %s", exc)
        await msg.reply_text(reply)
        return

    # Invoice / general document upload
    with db_session() as db:
        g_status = get_google_connection_status(db, business_id)
        if g_status["connected"]:
            try:
                uploaded = upload_file_to_drive(db, business_id, target, folder_category="Invoices", user_id=user_id)
                await msg.reply_text(
                    f"☁️ Uploaded `{uploaded.name}` to Google Drive (`Invoices/`).\nLink: {uploaded.web_view_link or uploaded.drive_file_id}"
                )
                return
            except Exception as exc:
                await msg.reply_text(f"Saved `{filename}` locally, but Drive upload failed: {exc}")
                return
    await msg.reply_text(f"📄 Saved `{filename}` locally. Connect /google anytime to sync documents to Google Drive.")


async def handle_photo_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if not msg or not msg.photo:
        return
    user_id, business_id = _ensure_tg_context(update)
    if not business_id:
        await msg.reply_text("Please complete business onboarding first (/start) before uploading product images.")
        return

    photo = msg.photo[-1]
    target = get_settings().upload_dir / f"biz_{business_id}_photo_{photo.file_unique_id}.jpg"
    tg_file = await context.bot.get_file(photo.file_id)
    await tg_file.download_to_drive(custom_path=str(target))

    with db_session() as db:
        g_status = get_google_connection_status(db, business_id)
        if g_status["connected"]:
            try:
                uploaded = upload_file_to_drive(
                    db, business_id, target, folder_category="Product Images", user_id=user_id
                )
                await msg.reply_text(
                    f"🖼️ Saved product image to Google Drive (`Product Images/`).\nLink: {uploaded.web_view_link or uploaded.drive_file_id}"
                )
                return
            except Exception as exc:
                await msg.reply_text(f"Image saved locally at `{target.name}`, but Drive upload failed: {exc}")
                return
    await msg.reply_text(
        f"🖼️ Product image saved locally (`{target.name}`). Connect /google anytime to upload product photos to Google Drive."
    )


async def handle_voice_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if not msg or not msg.voice:
        return
    settings = get_settings()
    if not settings.groq_api_key:
        await msg.reply_text("Voice transcription requires GROQ_API_KEY. Please send your request as text.")
        return

    _user_id, business_id = _ensure_tg_context(update)
    target = settings.upload_dir / f"voice_{business_id or 'anon'}_{msg.voice.file_unique_id}.ogg"
    tg_file = await context.bot.get_file(msg.voice.file_id)
    await tg_file.download_to_drive(custom_path=str(target))

    try:
        from groq import Groq

        def _transcribe() -> str:
            client = Groq(api_key=settings.groq_api_key)
            with open(target, "rb") as audio_file:
                tr = client.audio.transcriptions.create(
                    file=(target.name, audio_file.read()),
                    model="whisper-large-v3-turbo",
                )
            return tr.text

        transcript = await asyncio.to_thread(_transcribe)
        await msg.reply_text(f"🎙️ Heard: \"{transcript}\"")
        await _run_agent_and_reply(update, transcript)
    except Exception as exc:
        logger.warning("Voice transcription failed: %s", exc)
        await msg.reply_text(
            "Sorry, I couldn't transcribe that voice message right now. Please type your request instead."
        )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, Conflict):
        logger.warning(
            "Telegram polling conflict (409): another bot instance is polling with the same token. "
            "Ensure only one MarketPilot bot process is running."
        )
        return
    logger.error("Telegram application error", exc_info=context.error)
