"""Google OAuth 2.0 least-privilege authorization flow and state verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Iterable

from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.integrations import GoogleConnection
from app.services.audit_service import log_audit
from app.utils.crypto import decrypt_secret, encrypt_secret

BASE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]

FEATURE_SCOPES = {
    "sheets": ["https://www.googleapis.com/auth/spreadsheets"],
    "drive": ["https://www.googleapis.com/auth/drive.file"],
    "gmail": [
        "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/gmail.readonly",
    ],
    "calendar": ["https://www.googleapis.com/auth/calendar.events"],
}


def is_google_oauth_configured() -> bool:
    settings = get_settings()
    return bool(settings.google_client_id and settings.google_client_secret)


def resolve_scopes(features: Iterable[str] | None = None) -> list[str]:
    """Return least-privilege scopes for requested features (or all core Workspace features)."""
    scopes = list(BASE_SCOPES)
    selected = list(features) if features else ["sheets", "drive", "gmail", "calendar"]
    for feat in selected:
        for sc in FEATURE_SCOPES.get(feat.lower(), []):
            if sc not in scopes:
                scopes.append(sc)
    return scopes


def _signing_secret() -> bytes:
    settings = get_settings()
    raw = settings.google_client_secret or settings.telegram_bot_token or "marketpilot-state-secret"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _pkce_db_path() -> str:
    return get_settings().checkpoint_db_path


def _save_pkce_verifier(nonce: str, code_verifier: str) -> None:
    encrypted = encrypt_secret(code_verifier) or ""
    with sqlite3.connect(_pkce_db_path()) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS oauth_pkce_verifiers (nonce TEXT PRIMARY KEY, verifier TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO oauth_pkce_verifiers (nonce, verifier) VALUES (?, ?)",
            (nonce, encrypted),
        )


def _pop_pkce_verifier(nonce: str) -> str | None:
    with sqlite3.connect(_pkce_db_path()) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS oauth_pkce_verifiers (nonce TEXT PRIMARY KEY, verifier TEXT NOT NULL)"
        )
        row = conn.execute("SELECT verifier FROM oauth_pkce_verifiers WHERE nonce = ?", (nonce,)).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM oauth_pkce_verifiers WHERE nonce = ?", (nonce,))
        return decrypt_secret(row[0])


def sign_oauth_state(business_id: int, user_id: int, nonce: str | None = None) -> str:
    """Create an HMAC-signed OAuth state token bound to business_id and user_id."""
    payload = json.dumps(
        {
            "business_id": business_id,
            "user_id": user_id,
            "nonce": nonce or secrets.token_urlsafe(12),
            "ts": int(datetime.now(timezone.utc).timestamp()),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    b64_payload = base64.urlsafe_b64encode(payload).decode("ascii")
    sig = hmac.new(_signing_secret(), b64_payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64_payload}.{sig}"


def verify_oauth_state(state_token: str) -> dict[str, int | str]:
    """Verify HMAC signature and decode OAuth state."""
    if "." not in state_token:
        raise ValueError("Invalid OAuth state format.")
    b64_payload, sig = state_token.rsplit(".", 1)
    expected = hmac.new(_signing_secret(), b64_payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("OAuth state signature verification failed.")
    data = json.loads(base64.urlsafe_b64decode(b64_payload.encode("ascii")).decode("utf-8"))
    return {
        "business_id": int(data["business_id"]),
        "user_id": int(data["user_id"]),
        "nonce": str(data.get("nonce", "")),
    }


def _client_config() -> dict:
    settings = get_settings()
    if not is_google_oauth_configured():
        raise RuntimeError(
            "Google OAuth is not configured (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET missing). "
            "You can still use CSV/Excel exports and all local MarketPilot features."
        )
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_redirect_uri],
        }
    }


def build_google_auth_url(
    business_id: int,
    user_id: int,
    *,
    features: Iterable[str] | None = None,
) -> str:
    """Generate a Google OAuth 2.0 consent URL with offline access and incremental scopes."""
    settings = get_settings()
    scopes = resolve_scopes(features)
    flow = Flow.from_client_config(_client_config(), scopes=scopes, redirect_uri=settings.google_redirect_uri)
    nonce = secrets.token_urlsafe(12)
    state = sign_oauth_state(business_id, user_id, nonce=nonce)
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    if flow.code_verifier:
        _save_pkce_verifier(nonce, flow.code_verifier)
    return auth_url


def exchange_code_and_store_tokens(db: Session, code: str, state: str) -> GoogleConnection:
    """Exchange authorization code for tokens and persist encrypted credentials."""
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    parsed = verify_oauth_state(state)
    business_id = int(parsed["business_id"])
    user_id = int(parsed["user_id"])
    nonce = str(parsed.get("nonce", ""))
    code_verifier = _pop_pkce_verifier(nonce) if nonce else None

    settings = get_settings()
    flow = Flow.from_client_config(
        _client_config(),
        scopes=resolve_scopes(),
        redirect_uri=settings.google_redirect_uri,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )
    flow.fetch_token(code=code)
    creds = flow.credentials

    google_email = None
    try:
        from googleapiclient.discovery import build

        oauth2_svc = build("oauth2", "v2", credentials=creds)
        user_info = oauth2_svc.userinfo().get().execute()
        google_email = user_info.get("email")
    except Exception:
        google_email = None

    conn = db.scalar(select(GoogleConnection).where(GoogleConnection.business_id == business_id))
    if not conn:
        conn = GoogleConnection(business_id=business_id)
        db.add(conn)

    conn.google_email = google_email
    conn.scopes_json = json.dumps(list(creds.scopes or []))
    conn.encrypted_access_token = encrypt_secret(creds.token)
    if creds.refresh_token:
        conn.encrypted_refresh_token = encrypt_secret(creds.refresh_token)
    conn.token_expiry = creds.expiry.replace(tzinfo=timezone.utc) if creds.expiry and creds.expiry.tzinfo is None else creds.expiry
    conn.status = "connected"

    log_audit(
        db,
        action="google_connected",
        entity_type="google_connection",
        entity_id=business_id,
        business_id=business_id,
        user_id=user_id,
        details={"email": google_email, "scopes_count": len(list(creds.scopes or []))},
    )
    db.flush()
    return conn
