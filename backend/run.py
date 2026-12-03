"""Unified runner for MarketPilot AI (FastAPI backend + Telegram bot)."""

from __future__ import annotations

import argparse
import socket
import threading

import uvicorn

from app.config import get_settings
from app.database import init_db
from app.integrations.telegram.bot import run_telegram_bot


def _is_port_available(host: str, port: int) -> bool:
    check_host = "127.0.0.1" if host == "0.0.0.0" else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        return sock.connect_ex((check_host, port)) != 0


def run_api() -> None:
    from app.main import app as fastapi_app

    settings = get_settings()
    uvicorn.run(fastapi_app, host=settings.api_host, port=settings.api_port, reload=False)


def start_all() -> None:
    """Start both FastAPI (for API & Google OAuth callbacks) and the Telegram bot."""
    init_db()
    settings = get_settings()
    if not _is_port_available(settings.api_host, settings.api_port):
        print("====================================")
        print(f"ERROR: Port {settings.api_port} is already in use by another process!")
        print("Google OAuth callbacks require MarketPilot's FastAPI server to own that port.")
        print(
            f"Either stop the process using port {settings.api_port}, or set API_PORT / APP_BASE_URL / "
            "GOOGLE_REDIRECT_URI in .env to a free port."
        )
        print("====================================")
    else:
        print(f"Starting MarketPilot FastAPI server on http://127.0.0.1:{settings.api_port} ...")
        api_thread = threading.Thread(target=run_api, daemon=True)
        api_thread.start()
    run_telegram_bot()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MarketPilot AI backend services.")
    parser.add_argument(
        "--mode",
        choices=["all", "bot", "api"],
        default="all",
        help="Run Telegram bot + FastAPI ('all'), Telegram bot only ('bot'), or FastAPI only ('api').",
    )
    args = parser.parse_args()

    init_db()
    settings = get_settings()
    if args.mode == "api":
        if not _is_port_available(settings.api_host, settings.api_port):
            print(f"ERROR: Port {settings.api_port} is already in use!")
            raise SystemExit(1)
        run_api()
    elif args.mode == "bot":
        run_telegram_bot()
    else:
        start_all()


if __name__ == "__main__":
    main()
