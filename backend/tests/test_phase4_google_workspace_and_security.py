"""Phase 4 & 6 tests: Google OAuth security, Sheets conflict detection, Drive, Gmail, Calendar."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.database import db_session
from app.integrations.google import calendar as gcal_mod
from app.integrations.google import drive as gdrive_mod
from app.integrations.google import gmail as gmail_mod
from app.integrations.google import sheets as gsheets_mod
from app.integrations.google.credentials import (
    disconnect_google_account,
    get_google_connection_status,
    get_google_credentials,
)
from app.integrations.google.oauth import (
    _pop_pkce_verifier,
    _save_pkce_verifier,
    resolve_scopes,
    sign_oauth_state,
    verify_oauth_state,
)
from app.models.integrations import GoogleConnection
from app.schemas.product import ProductCreate
from app.services.business_service import create_business_complete, get_or_create_user_by_telegram
from app.services.product_service import add_product
from app.utils.crypto import encrypt_secret


def _create_connected_business(scopes: list[str] | None = None):
    with db_session() as db:
        u = get_or_create_user_by_telegram(db, "tg_google_1")
        biz = create_business_complete(
            db,
            u.id,
            name="Charminar Spices",
            owner_name="Salman",
            business_type="Retailer",
            city="Hyderabad",
            state="Telangana",
        )
        add_product(
            db,
            biz.id,
            ProductCreate(name="Cardamom", purchase_cost=900, selling_price=1200, quantity=8, unit="kg"),
            user_id=u.id,
        )
        conn = GoogleConnection(
            business_id=biz.id,
            google_email="salman@example.com",
            scopes_json=json.dumps(scopes or resolve_scopes()),
            encrypted_access_token=encrypt_secret("ya29.secret-access-token"),
            encrypted_refresh_token=encrypt_secret("1//secret-refresh-token"),
            token_expiry=datetime.now(timezone.utc) + timedelta(hours=1),
            status="connected",
        )
        db.add(conn)
        db.flush()
        return u.id, biz.id


def test_oauth_state_hmac_and_token_encryption():
    state = sign_oauth_state(business_id=42, user_id=7, nonce="nonce-1")
    decoded = verify_oauth_state(state)
    assert decoded["business_id"] == 42
    assert decoded["user_id"] == 7
    assert decoded["nonce"] == "nonce-1"

    with pytest.raises(ValueError):
        verify_oauth_state(state + "tampered")

    _save_pkce_verifier("nonce-1", "my-secret-code-verifier")
    assert _pop_pkce_verifier("nonce-1") == "my-secret-code-verifier"
    assert _pop_pkce_verifier("nonce-1") is None

    user_id, biz_id = _create_connected_business()
    with db_session() as db:
        raw_conn = db.query(GoogleConnection).filter_by(business_id=biz_id).one()
        assert raw_conn.encrypted_access_token != "ya29.secret-access-token"
        assert raw_conn.encrypted_refresh_token != "1//secret-refresh-token"

        status = get_google_connection_status(db, biz_id)
        assert status["connected"] is True
        assert "token" not in json.dumps(status).lower()

        disconnect_google_account(db, biz_id, user_id=user_id, revoke_remote=False)
        assert get_google_connection_status(db, biz_id)["connected"] is False
        with pytest.raises(PermissionError):
            get_google_credentials(db, biz_id)


def test_google_sheets_sync_and_conflict_detection(monkeypatch):
    user_id, biz_id = _create_connected_business()

    sheet_store = {"values": []}
    mock_svc = MagicMock()
    mock_svc.spreadsheets().create().execute.return_value = {
        "spreadsheetId": "sheet-abc",
        "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/sheet-abc",
    }
    mock_svc.spreadsheets().values().get().execute.side_effect = lambda: {"values": list(sheet_store["values"])}

    def _update(**kwargs):
        req = MagicMock()
        vals = kwargs["body"]["values"]
        sheet_store["values"] = vals
        req.execute.return_value = {"updatedRows": len(vals)}
        return req

    mock_svc.spreadsheets().values().update.side_effect = _update
    mock_svc.spreadsheets().values().clear().execute.return_value = {}
    monkeypatch.setattr(gsheets_mod, "_sheets_service", lambda _db, _bid: mock_svc)

    with db_session() as db:
        res1 = gsheets_mod.sync_products_to_sheet(db, biz_id, user_id=user_id)
        assert res1["conflict"] is False
        assert res1["synced_count"] == 1

        # Simulate external user edit in Google Sheet
        sheet_store["values"].append(["", "Manual User Row", "MAN-1", "", "", "10", "20", "5", "pcs", "", ""])
        res2 = gsheets_mod.sync_products_to_sheet(db, biz_id, user_id=user_id)
        assert res2["conflict"] is True


def test_google_drive_folders_duplicate_names_and_private_permissions(monkeypatch, tmp_path):
    user_id, biz_id = _create_connected_business()
    counter = {"id": 0}

    def _create_file(**kwargs):
        counter["id"] += 1
        req = MagicMock()
        name = kwargs["body"]["name"]
        req.execute.return_value = {
            "id": f"drv-{counter['id']}",
            "name": name,
            "mimeType": kwargs["body"].get("mimeType", "application/octet-stream"),
            "webViewLink": f"https://drive.google.com/file/d/drv-{counter['id']}",
        }
        return req

    mock_drive = MagicMock()
    mock_drive.files().create.side_effect = _create_file
    monkeypatch.setattr(gdrive_mod, "_drive_service", lambda _db, _bid: mock_drive)

    sample = tmp_path / "invoice.pdf"
    sample.write_bytes(b"%PDF-1.4 test")

    with db_session() as db:
        f1 = gdrive_mod.upload_file_to_drive(db, biz_id, sample, folder_category="Invoices", user_id=user_id)
        f2 = gdrive_mod.upload_file_to_drive(db, biz_id, sample, folder_category="Invoices", user_id=user_id)
        assert f1.name == "invoice.pdf"
        assert f2.name == "invoice_2.pdf"
        assert f1.is_public is False
        assert len(gdrive_mod.search_drive_files(db, biz_id, query="invoice")) == 2


def test_gmail_approval_gate_and_calendar_dedup(monkeypatch):
    user_id, biz_id = _create_connected_business()

    mock_gmail = MagicMock()
    mock_gmail.users().drafts().create().execute.return_value = {"id": "draft-123"}
    mock_gmail.users().drafts().send().execute.return_value = {"id": "msg-999"}
    monkeypatch.setattr(gmail_mod, "_gmail_service", lambda _db, _bid, _scope: mock_gmail)

    mock_cal = MagicMock()
    mock_cal.events().insert().execute.return_value = {"id": "ev-1", "htmlLink": "https://calendar.google.com/ev-1"}
    monkeypatch.setattr(gcal_mod, "_calendar_service", lambda _db, _bid: mock_cal)

    with db_session() as db:
        draft = gmail_mod.create_email_draft(
            db,
            biz_id,
            to_email="supplier@example.com",
            subject="50 kg Sugar Enquiry",
            body_text="Please share quote for 50 kg sugar.",
            user_id=user_id,
        )
        assert draft["status"] == "draft_pending_approval"

        with pytest.raises(PermissionError):
            gmail_mod.send_approved_email_draft(db, biz_id, draft["draft_id"], approved=False)

        sent = gmail_mod.send_approved_email_draft(db, biz_id, draft["draft_id"], approved=True, user_id=user_id)
        assert sent["sent"] is True

        dt = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
        c1 = gcal_mod.create_calendar_reminder(
            db,
            biz_id,
            summary="Check stock every Monday",
            start_time=dt,
            recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=MO",
            user_id=user_id,
        )
        c2 = gcal_mod.create_calendar_reminder(
            db,
            biz_id,
            summary="Check stock every Monday",
            start_time=dt,
            recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=MO",
            user_id=user_id,
        )
        assert c1["duplicate"] is False
        assert c2["duplicate"] is True
