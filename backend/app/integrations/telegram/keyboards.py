"""Inline keyboards for the MarketPilot AI Telegram bot."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🏪 Business", callback_data="menu:business"),
                InlineKeyboardButton("📦 Products", callback_data="menu:products"),
            ],
            [
                InlineKeyboardButton("📊 Inventory", callback_data="menu:inventory"),
                InlineKeyboardButton("💰 Pricing", callback_data="menu:pricing"),
            ],
            [
                InlineKeyboardButton("📝 Listings", callback_data="menu:listing"),
                InlineKeyboardButton("📣 Marketing", callback_data="menu:marketing"),
            ],
            [
                InlineKeyboardButton("🔗 Google Workspace", callback_data="menu:google"),
                InlineKeyboardButton("📸 Instagram", callback_data="menu:instagram"),
            ],
            [
                InlineKeyboardButton("🛍️ Marketplaces", callback_data="menu:connections"),
                InlineKeyboardButton("🌐 Language (EN / TE / HI)", callback_data="menu:language"),
            ],
        ]
    )


def confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Yes, Confirm", callback_data="confirm:yes"),
                InlineKeyboardButton("❌ No, Cancel", callback_data="confirm:no"),
            ]
        ]
    )


def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("English", callback_data="lang:en"),
                InlineKeyboardButton("తెలుగు (Telugu)", callback_data="lang:te"),
                InlineKeyboardButton("हिन्दी (Hindi)", callback_data="lang:hi"),
            ]
        ]
    )


def google_menu_keyboard(auth_url: str | None = None, connected: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if auth_url and not connected:
        rows.append([InlineKeyboardButton("🔐 Connect Google Account (OAuth)", url=auth_url)])
    rows.append(
        [
            InlineKeyboardButton("🔄 Check Status", callback_data="google:status"),
            InlineKeyboardButton("🔌 Disconnect", callback_data="google:disconnect"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton("📊 Sync Products Sheet", callback_data="google:sync_sheets"),
            InlineKeyboardButton("📁 Setup Drive Folders", callback_data="google:setup_drive"),
        ]
    )
    return InlineKeyboardMarkup(rows)


def instagram_menu_keyboard(auth_url: str | None = None, connected: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if auth_url and not connected:
        rows.append([InlineKeyboardButton("📸 Connect Instagram (Meta OAuth)", url=auth_url)])
    rows.append(
        [
            InlineKeyboardButton("🔄 Check Status", callback_data="instagram:status"),
            InlineKeyboardButton("🔌 Disconnect", callback_data="instagram:disconnect"),
        ]
    )
    return InlineKeyboardMarkup(rows)
