"""Phase 1 tests: 16 models, onboarding flow, persistent checkpointing, and business summaries."""

from __future__ import annotations

from sqlalchemy import inspect

import app.database as db_mod
from app.agent.graph import build_marketpilot_graph, invoke_agent
from app.agent.memory.checkpointer import SQLiteCheckpointSaver
from app.config import get_settings
from app.database import db_session
from app.services.business_service import (
    create_business_complete,
    generate_daily_business_report,
    get_or_create_user_by_telegram,
    get_today_tasks,
)


def test_all_16_tables_exist():
    tables = set(inspect(db_mod.engine).get_table_names())
    expected = {
        "users",
        "businesses",
        "business_members",
        "products",
        "inventory_transactions",
        "product_listings",
        "marketing_campaigns",
        "social_accounts",
        "social_posts",
        "marketplace_connections",
        "google_connections",
        "google_files",
        "google_spreadsheets",
        "google_calendar_events",
        "conversations",
        "audit_logs",
    }
    assert expected.issubset(tables)


def test_step_by_step_onboarding_and_persistence():
    tid = "thread-onboard-1"
    r1 = invoke_agent("start onboarding", thread_id=tid, telegram_id="tg100", route_hint="onboarding")
    assert "business name" in r1["reply"].lower()

    answers = [
        "Sri Sai Kirana",
        "Ramesh Rao",
        "Grocery Store",
        "Hyderabad",
        "Telangana",
        "Telugu",
        "skip",
        "skip",
        "no",
    ]
    last = None
    for ans in answers:
        last = invoke_agent(ans, thread_id=tid, telegram_id="tg100")

    assert last is not None
    assert last["selected_language"] == "te"
    assert "Google Workspace" in last["reply"]

    # Verify DB persistence and isolation
    with db_session() as db:
        user = get_or_create_user_by_telegram(db, "tg100")
        assert user.active_business_id == last["business_id"]

    # Simulate restart by creating a new SQLiteCheckpointSaver against the same DB file
    cp_path = get_settings().checkpoint_db_path
    saver2 = SQLiteCheckpointSaver(cp_path)
    graph2 = build_marketpilot_graph(saver2)
    state_snapshot = graph2.get_state({"configurable": {"thread_id": tid}})
    assert state_snapshot.values["business_id"] == last["business_id"]
    assert len(state_snapshot.values["messages"]) >= 18
    saver2.close()


def test_daily_report_and_today_tasks_no_fabricated_revenue():
    with db_session() as db:
        u = get_or_create_user_by_telegram(db, "tg200")
        biz = create_business_complete(
            db,
            u.id,
            name="Deccan Bakery",
            owner_name="Anitha",
            business_type="Bakery",
            city="Vijayawada",
            state="Andhra Pradesh",
        )
        report = generate_daily_business_report(db, biz.id)
        tasks = get_today_tasks(db, biz.id)
        assert report["summary"]["total_products"] == 0
        assert "No sales revenue is fabricated" in report["note"]
        assert any("Add your first products" in t["task"] for t in tasks)
