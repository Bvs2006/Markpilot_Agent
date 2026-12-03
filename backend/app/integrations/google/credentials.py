"""Encrypted Google credential loading, refreshing, status, and revocation."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.google.oauth import is_google_oauth_configured
from app.models.integrations import GoogleConnection
from app.services.audit_service import log_audit
from app.utils.crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)


def get_google_connection_status(db: Session, business_id: int) -> dict[str, Any]:
    """Return non-sensitive Google connection status for a business."""
    conn = db.scalar(select(GoogleConnection).where(GoogleConnection.business_id == business_id))
    oauth_configured = is_google_oauth_configured()
    if not conn or conn.status != "connected":
        return {
            "connected": False,
            "status": conn.status if conn else "disconnected",
            "google_email": None,
            "scopes": [],
            "oauth_configured": oauth_configured,
        }

    return {
        "connected": True,
        "status": conn.status,
        "google_email": conn.google_email,
        "scopes": json.loads(conn.scopes_json or "[]"),
        "oauth_configured": oauth_configured,
    }


def get_google_credentials(
    db: Session,
    business_id: int,
    *,
    required_scope: str | None = None,
) -> Credentials:
    """Load, decrypt, and refresh Google OAuth credentials for a business."""
    conn = db.scalar(select(GoogleConnection).where(GoogleConnection.business_id == business_id))
    if not conn or conn.status != "connected":
        raise PermissionError(
            "Google Workspace is not connected for this business. Connect via /google or use CSV/Excel options."
        )

    scopes = json.loads(conn.scopes_json or "[]")
    if required_scope and required_scope not in scopes:
        raise PermissionError(
            f"Connected Google account does not include required scope '{required_scope}'. Re-authorize via /google."
        )

    settings = get_settings()
    access_token = decrypt_secret(conn.encrypted_access_token)
    refresh_token = decrypt_secret(conn.encrypted_refresh_token)
    expiry = conn.token_expiry
    if expiry and expiry.tzinfo is not None:
        expiry = expiry.astimezone(timezone.utc).replace(tzinfo=None)

    creds = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.google_client_id or None,
        client_secret=settings.google_client_secret or None,
        scopes=scopes,
        expiry=expiry,
    )

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        conn.encrypted_access_token = encrypt_secret(creds.token)
        conn.token_expiry = (
            creds.expiry.replace(tzinfo=timezone.utc) if creds.expiry and creds.expiry.tzinfo is None else creds.expiry
        )
        db.flush()

    return creds


def disconnect_google_account(
    db: Session,
    business_id: int,
    *,
    user_id: int | None = None,
    revoke_remote: bool = True,
) -> dict[str, Any]:
    """Revoke tokens (if available) and clear stored Google credentials."""
    conn = db.scalar(select(GoogleConnection).where(GoogleConnection.business_id == business_id))
    if not conn:
        return {"disconnected": True, "was_connected": False}

    token_to_revoke = decrypt_secret(conn.encrypted_refresh_token) or decrypt_secret(conn.encrypted_access_token)
    revoked_remotely = False
    if revoke_remote and token_to_revoke:
        try:
            resp = httpx.post(
                "https://oauth2.googleapis.com/revoke",
                params={"token": token_to_revoke},
                headers={"content-type": "application/x-www-form-urlencoded"},
                timeout=8.0,
            )
            revoked_remotely = resp.status_code in (200, 400)
        except Exception:
            logger.warning("Remote Google token revocation failed; clearing local credentials anyway.")

    conn.encrypted_access_token = None
    conn.encrypted_refresh_token = None
    conn.token_expiry = None
    conn.scopes_json = "[]"
    conn.status = "disconnected"

    log_audit(
        db,
        action="google_disconnected",
        entity_type="google_connection",
        entity_id=business_id,
        business_id=business_id,
        user_id=user_id,
        details={"revoked_remotely": revoked_remotely},
    )
    db.flush()
    return {"disconnected": True, "was_connected": True, "revoked_remotely": revoked_remotely}
