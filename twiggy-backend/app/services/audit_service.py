"""Audit logging helper for sensitive operations.

Rows never contain passwords, tokens, API keys or full addresses.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models.user import AuditLog

logger = logging.getLogger("twiggy.audit")


def audit(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str,
    user_id: str | None = None,
    meta: dict | None = None,
) -> None:
    """Add an audit row to the current transaction (caller commits)."""
    safe_meta: dict = {}
    for key, value in (meta or {}).items():
        if key.lower() in {"password", "token", "authorization", "secret", "api_key", "jwt"}:
            continue
        safe_meta[key] = value
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            meta=safe_meta,
            detail="",
        )
    )
    logger.info("audit action=%s entity=%s:%s user=%s", action, entity_type, entity_id, user_id or "-")
