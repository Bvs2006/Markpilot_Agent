"""Pytest fixtures isolating SQLite DB, checkpoints, and disabling live network LLM calls during unit tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Use an isolated temporary SQLite DB, checkpoint DB, and Fernet key per test."""
    from cryptography.fernet import Fernet

    db_path = tmp_path / "test_marketpilot.db"
    cp_path = tmp_path / "test_checkpoints.db"
    upload_dir = tmp_path / "uploads"
    export_dir = tmp_path / "exports"
    upload_dir.mkdir()
    export_dir.mkdir()

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("CHECKPOINT_DB_PATH", cp_path.as_posix())
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:TEST_TOKEN")
    monkeypatch.setenv("GROQ_API_KEY", "test_groq_key")
    monkeypatch.setenv("MARKETPILOT_DISABLE_LLM", "1")

    # Reset cached settings and rebind database engine/checkpointer to tmp_path
    import app.config as cfg
    import app.database as db_mod
    import app.agent.graph as graph_mod
    import app.agent.llm as llm_mod

    cfg.get_settings.cache_clear()
    settings = cfg.get_settings()
    settings.upload_dir = upload_dir
    settings.export_dir = export_dir

    db_mod.engine = db_mod._make_engine(settings.database_url)
    db_mod.SessionLocal.configure(bind=db_mod.engine)
    db_mod.init_db(db_mod.engine)

    graph_mod._checkpointer = None
    graph_mod._graph = None
    llm_mod.get_llm.cache_clear()

    # Prevent tests from making real Groq network calls; deterministic fallbacks handle extraction & replies
    monkeypatch.setattr(llm_mod, "extract_structured", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(llm_mod, "generate_natural_reply", lambda *_args, **_kwargs: "")

    yield

    if graph_mod._checkpointer is not None:
        graph_mod._checkpointer.close()
        graph_mod._checkpointer = None
        graph_mod._graph = None
    db_mod.engine.dispose()
