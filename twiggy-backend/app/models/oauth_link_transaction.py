"""Short-lived, one-use Logto account-linking transactions."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, utcnow
from app.models.user import new_uuid


class OAuthLinkTransaction(Base):
    __tablename__ = "oauth_link_transactions"
    __table_args__ = (
        UniqueConstraint("state_hash", name="uq_oauth_link_transactions_state_hash"),
        UniqueConstraint("completion_ticket_hash", name="uq_oauth_link_transactions_completion_ticket_hash"),
        CheckConstraint(
            "status IN ('pending', 'exchanging', 'verified', 'consumed', 'failed', 'cancelled')",
            name="status_values",
        ),
        Index("ix_oauth_link_transactions_user_status", "user_id", "status"),
        Index("ix_oauth_link_transactions_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    nonce_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    cookie_binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_verifier_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    verified_subject_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    completion_ticket_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
