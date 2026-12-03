"""Entrypoint to run MarketPilot AI (FastAPI backend + Telegram bot)."""

from __future__ import annotations

from run import start_all


def main() -> None:
    start_all()


if __name__ == "__main__":
    main()
