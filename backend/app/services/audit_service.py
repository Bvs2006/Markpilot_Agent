"""Audit logging helper service."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.system import AuditLog


def log_audit(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str | int | None = None,
    business_id: int | None = None,
    user_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Persist an audit log entry for traceability."""
    entry = AuditLog(
        business_id=business_id,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details_json=json.dumps(details or {}, default=str),
    )
    db.add(entry)
    db.flush()
    return entry
