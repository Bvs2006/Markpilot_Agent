"""Telegram Application builder, single-instance lock, and polling runner."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import IO

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from app.config import get_settings
from app.database import init_db
from app.integrations.telegram.handlers import (
    addproduct_command,
    business_command,
    calendar_command,
    campaign_command,
    connections_command,
    drive_command,
    error_handler,
    gmail_command,
    google_command,
    handle_callback_query,
    handle_document_upload,
    handle_photo_upload,
    handle_text_message,
    handle_voice_message,
    help_command,
    instagram_command,
    inventory_command,
    listing_command,
    marketing_command,
    pricing_command,
    products_command,
    reset_command,
    sheets_command,
    start_command,
    status_command,
)

logger = logging.getLogger(__name__)


class BotInstanceLock:
    """File-based single-instance lock preventing concurrent Telegram getUpdates polling."""

    def __init__(self, lock_path: Path | None = None) -> None:
        settings = get_settings()
        self.lock_path = Path(lock_path or (settings.data_dir / ".telegram_bot.lock"))
        self._fp: IO[str] | None = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fp = open(self.lock_path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt

                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fp.seek(0)
            fp.truncate()
            fp.write(str(os.getpid()))
            fp.flush()
            self._fp = fp
        except OSError as exc:
            fp.close()
            raise RuntimeError(
                "Another MarketPilot Telegram bot instance is already running locally. "
                "Stop the existing instance before starting a new one."
            ) from exc

    def release(self) -> None:
        if self._fp is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fp.close()
            self._fp = None


def configure_bot_logging() -> None:
    """Configure logging and suppress httpx INFO URL logs that would include the bot token."""
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.INFO,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def build_telegram_app() -> Application:
    """Create and configure the Telegram Application with all 18 commands and rich handlers."""
    settings = get_settings()
    if not settings.telegram_bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN is missing. Check your .env file.")

    init_db()
    app = Application.builder().token(settings.telegram_bot_token).build()

    commands = [
        ("start", start_command),
        ("help", help_command),
        ("business", business_command),
        ("products", products_command),
        ("addproduct", addproduct_command),
        ("inventory", inventory_command),
        ("listing", listing_command),
        ("pricing", pricing_command),
        ("marketing", marketing_command),
        ("campaign", campaign_command),
        ("instagram", instagram_command),
        ("google", google_command),
        ("drive", drive_command),
        ("sheets", sheets_command),
        ("gmail", gmail_command),
        ("calendar", calendar_command),
        ("connections", connections_command),
        ("status", status_command),
        ("reset", reset_command),
    ]
    for name, fn in commands:
        app.add_handler(CommandHandler(name, fn))

    app.add_handler(CallbackQueryHandler(handle_callback_query))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document_upload))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo_upload))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice_message))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    app.add_error_handler(error_handler)
    return app


def run_telegram_bot() -> None:
    """Start the Telegram bot in polling mode under a single-instance lock."""
    configure_bot_logging()
    lock = BotInstanceLock()
    lock.acquire()
    try:
        app = build_telegram_app()
        print("====================================")
        print("       MARKETPILOT AI BOT")
        print("====================================")
        print("Telegram bot is running...")
        print("Waiting for seller messages...")
        print("Press Ctrl+C to stop.")
        print("====================================")
        app.run_polling(drop_pending_updates=True)
    finally:
        lock.release()
