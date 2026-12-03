"""Application configuration for MarketPilot AI."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BACKEND_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)

DATA_DIR = BACKEND_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
EXPORT_DIR = DATA_DIR / "exports"


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)


_ensure_dirs()


class Settings(BaseModel):
    """Typed runtime configuration loaded from environment variables."""

    app_name: str = "MarketPilot AI"
    telegram_bot_token: str = Field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    groq_api_key: str = Field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = Field(default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"))

    database_url: str = Field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            f"sqlite:///{(DATA_DIR / 'marketpilot.db').as_posix()}",
        )
    )
    checkpoint_db_path: str = Field(
        default_factory=lambda: os.getenv(
            "CHECKPOINT_DB_PATH",
            (DATA_DIR / "checkpoints.db").as_posix(),
        )
    )
    encryption_key: str = Field(default_factory=lambda: os.getenv("ENCRYPTION_KEY", ""))
    secret_key_file: str = Field(default_factory=lambda: (DATA_DIR / ".fernet.key").as_posix())

    api_host: str = Field(default_factory=lambda: os.getenv("API_HOST", "0.0.0.0"))
    api_port: int = Field(default_factory=lambda: int(os.getenv("API_PORT", "8000")))
    app_base_url: str = Field(default_factory=lambda: os.getenv("APP_BASE_URL", "http://localhost:8000"))

    google_client_id: str = Field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = Field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))
    google_redirect_uri: str = Field(
        default_factory=lambda: os.getenv(
            "GOOGLE_REDIRECT_URI",
            "http://localhost:8000/api/google/callback",
        )
    )

    meta_app_id: str = Field(default_factory=lambda: os.getenv("META_APP_ID", ""))
    meta_app_secret: str = Field(default_factory=lambda: os.getenv("META_APP_SECRET", ""))
    meta_redirect_uri: str = Field(
        default_factory=lambda: os.getenv("META_REDIRECT_URI", "")
        or f"{os.getenv('APP_BASE_URL', 'http://localhost:8000').rstrip('/')}/api/instagram/callback"
    )
    meta_graph_version: str = Field(default_factory=lambda: os.getenv("META_GRAPH_VERSION", "v21.0"))

    data_dir: Path = DATA_DIR
    upload_dir: Path = UPLOAD_DIR
    export_dir: Path = EXPORT_DIR


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
