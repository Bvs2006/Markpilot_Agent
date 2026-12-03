"""Instagram Graph API OAuth 2.0 and publishing FastAPI endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.integrations.social.instagram import (
    build_instagram_auth_url,
    disconnect_instagram_account,
    exchange_code_and_connect_instagram,
    get_instagram_connection_status,
    is_instagram_oauth_configured,
    publish_instagram_post,
)

router = APIRouter(prefix="/api/instagram", tags=["instagram"])


class InstagramPublishRequest(BaseModel):
    business_id: int
    post_id: int
    image_url: str
    approved: bool = False


@router.get("/status")
def instagram_status(business_id: int = Query(...), db: Session = Depends(get_db)):
    return get_instagram_connection_status(db, business_id)


@router.get("/connect")
def instagram_connect(business_id: int = Query(...), user_id: int = Query(0)):
    if not is_instagram_oauth_configured():
        raise HTTPException(
            status_code=400,
            detail="Instagram OAuth is not configured on the server (META_APP_ID / META_APP_SECRET missing).",
        )
    return {"authorization_url": build_instagram_auth_url(business_id, user_id)}


@router.get("/callback", response_class=HTMLResponse)
def instagram_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: Session = Depends(get_db),
):
    try:
        account = exchange_code_and_connect_instagram(db, code=code, state=state)
        db.commit()
        status = get_instagram_connection_status(db, account.business_id)
        handle = status.get("username") or "Instagram"
        return HTMLResponse(
            f"<html><body><h2>MarketPilot AI</h2>"
            f"<p>Connected Instagram account <b>@{handle}</b> successfully! You can return to Telegram now.</p>"
            f"</body></html>"
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Instagram OAuth callback failed: {exc}") from exc


@router.post("/disconnect")
def instagram_disconnect(
    business_id: int = Query(...),
    user_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    res = disconnect_instagram_account(db, business_id, user_id=user_id)
    db.commit()
    return res


@router.post("/publish")
def instagram_publish(payload: InstagramPublishRequest, db: Session = Depends(get_db)):
    try:
        res = publish_instagram_post(
            db,
            payload.business_id,
            payload.post_id,
            image_url=payload.image_url,
            approved=payload.approved,
        )
        db.commit()
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
