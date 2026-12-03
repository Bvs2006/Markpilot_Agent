"""Google OAuth 2.0 endpoints (connect, callback, status, disconnect)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.integrations.google.credentials import disconnect_google_account, get_google_connection_status
from app.integrations.google.oauth import (
    build_google_auth_url,
    exchange_code_and_store_tokens,
    is_google_oauth_configured,
)

router = APIRouter(prefix="/api/google", tags=["google"])


@router.get("/status")
def google_status(business_id: int = Query(...), db: Session = Depends(get_db)):
    return get_google_connection_status(db, business_id)


@router.get("/connect")
def google_connect(
    business_id: int = Query(...),
    user_id: int = Query(0),
    features: str | None = Query(None),
):
    if not is_google_oauth_configured():
        raise HTTPException(
            status_code=400,
            detail="Google OAuth is not configured on the server. Use CSV/Excel exports instead.",
        )
    feat_list = [f.strip() for f in features.split(",") if f.strip()] if features else None
    url = build_google_auth_url(business_id, user_id, features=feat_list)
    return {"authorization_url": url}


@router.get("/callback", response_class=HTMLResponse)
def google_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: Session = Depends(get_db),
):
    try:
        conn = exchange_code_and_store_tokens(db, code=code, state=state)
        db.commit()
        email_label = conn.google_email or "your Google account"
        return HTMLResponse(
            f"<html><body><h2>MarketPilot AI</h2>"
            f"<p>Connected {email_label} successfully! You can return to Telegram now.</p>"
            f"</body></html>"
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Google OAuth callback failed: {exc}") from exc


@router.post("/disconnect")
def google_disconnect(
    business_id: int = Query(...),
    user_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    res = disconnect_google_account(db, business_id, user_id=user_id)
    db.commit()
    return res
