"""FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.business import router as business_router
from app.api.routes.google import router as google_router
from app.api.routes.health import router as health_router
from app.api.routes.instagram import router as instagram_router
from app.config import get_settings
from app.database import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
    app.include_router(health_router)
    app.include_router(google_router)
    app.include_router(instagram_router)
    app.include_router(business_router)
    return app


app = create_app()
