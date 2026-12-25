"""Server-recorded approval for one immutable order preview."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, utcnow
from app.models.user import new_uuid


class OrderApproval(Base):
    """User action recorded against the full order preview snapshot.

    One approval row is allowed per confirmation. It is consumed atomically
    with order creation and cannot authorize another order.
    """

    __tablename__ = "order_approvals"
    __table_args__ = (
        Index("ix_order_approvals_user_status", "user_id", "status"),
        Index("ix_order_approvals_cart", "cart_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    confirmation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order_confirmations.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    cart_id: Mapped[str] = mapped_column(String(36), nullable=False)
    restaurant_id: Mapped[str] = mapped_column(String(16), nullable=False)
    cart_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    address_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    address_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_fee: Mapped[int] = mapped_column(Integer, nullable=False)
    taxes: Mapped[int] = mapped_column(Integer, nullable=False)
    discount: Mapped[int] = mapped_column(Integer, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    extra_charge_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_channel: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    order_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
